# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Lofts found in a room scan, suggested on its plan (the owner's ask, 2026-12-21: "identifying the two lofts in that
space ... build that intelligence").

At the scan's upload (ws_maps.ws_maps_scan_create) loft_finder reads the heights the scan keeps and what it finds is
kept on the scan's record (maps store, `scan`), in the scan picture's fractions as its rooms are:
  lofts       [{n, outline, floor_m, edges [{a, b, railing_seen}], over, confidence, evidence, area_m2, state}]: state
              "open" (asked), "kept" (with `kept`: what Keep wrote, for its Undo) or "not_a_loft"
  rises       {to_m, outline}: how high the room below rises where no loft covers it
  loft_hints  [{level_m, why}]: a level the scan suggests but can't outline, or [{underside_m, why}]: where its walls
              stop under something (loft_finder's hints; nothing is offered for one yet)
  lofts_pose  [origin_x_m, origin_y_m, rotation_rad, scale_x_m, scale_y_m, shear_rad] (POSE_KEYS): where the upload
              left the scan, so a line-up since can be told
Nothing is written to the house then. A picture cut, turned or extended since takes the lofts asked or set aside with
it (maps_store._scan_stale): their places are on the picture. A kept one stays for its Undo. The scan's Library row (views/scan_lofts.js) shows a card for a scan with lofts:
each drawn over the scan, its height (to check with a tape), Keep and Not a loft.

Keep, for one loft, after a PadSpan backup:
  the room    the loft's outline, placed on the house by the scan's OWN placement (its map_transforms record: the same
              line-up as everything else of the scan), on the floor of the house at the loft's height: the floor whose
              base (ModelStore.floor_base_elevations_m) is within FLOOR_TOL_M of the scan's floor's base plus the
              loft's height. A room already drawn there covering most of it (EXISTING_SHARE) is that loft: no second
              room is made. No floor at that height: Keep is not offered and the card says how to add one (a new
              floor changes the stack every other floor's height and positioning read, so PadSpan never makes one).
  its edges   each open edge an Open (Loft) signal wall on that floor (0 dB), with a railing (rail "glass") where the
              scan saw one and none where it didn't (rail "none", the Open edge tool's start); an edge that is already
              a signal wall there is left as it is.
  the rise    each room on the scan's floor mostly in the open part (RISES_SHARE of it) gets the height the tall walls
              say (room_meta height_m, Live Aboard's "Rises to"), unless it already has that much.
Keep needs the scan lined up with the house first (_lined_up): moved since its upload (a line-up, a correction), or
placed on its room at upload with no doubt about which way round, or brought to a floor with no rooms (its frame is
then the floor's) and going to a floor with none either. Undo puts back what Keep wrote, each thing only while it is
still as Keep left it (a room changed since: reshaped, its settings or neighbours set, a receiver or a calibration point
put in it, stays and is said); the backup is the way back for the rest. Not a loft hides one; its Undo asks again.
One loft a place (2026-12-27): where two scans of one place show the same loft (two files of one capture, or two
captures of one room: scan_history.answers_now), one card offers it (the one answered, else the newest scan's, where
the place's lofts found together are laid too) and the other says which scan offers it; Keep's own check for a room
already there stays. The room's name is the one the card shows (in the panel's language: the card sends its words for "<room> loft"), made
unlike every room's and the scan's other lofts'.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
import os
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from . import loft_finder as LF
from . import roomplan_import as RP
from .const import (DATA_CALIBRATION, DATA_FABRIC, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY, MAPS_STORE_KEY,
                    MODEL_STORE_KEY)
from .presence_rules import is_outdoor_floor
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

# A floor of the house is at the loft's height when its base is as near as the finder's own resolution of a level
# (loft_finder.LEVEL_GAP: two of its estimates further apart are two levels); the room drawn there covering most of the
# loft (over half: no two rooms can) is the loft; a room below rises when most of it (over half its floor) is open.
FLOOR_TOL_M = LF.LEVEL_GAP
EXISTING_SHARE = LF.MOST
RISES_SHARE = LF.MOST
SAME_EDGE_M = 0.3           # a signal wall whose ends are this near an edge's is that edge already
BARRIER_SAID = ("name", "material", "attenuation_dbm", "rail", "floor_id")   # an edge changed in any of these since: left
LOFTS_MAX = 8               # lofts kept on a scan's record
NAME_MAX = 60
_LOCK = "scan_lofts_lock"


class Refused(Exception):
    """Why nothing was done: a code (the card says each in the panel's language) and a sentence."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra

    def answer(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message": str(self), **self.extra}


# ── At the upload: what the finder found, in the scan picture's fractions ───────────────────────────────────────────
def _frac(frame: dict[str, Any], p) -> list[float]:
    """A point of the scan (its own plan metres) on its picture, as plan_frame put everything else of it."""
    t, (x0, y0) = float(frame.get("turn_rad") or 0.0), frame.get("shift_m") or (0.0, 0.0)
    c, s = math.cos(t), math.sin(t)
    x, y = p[0] * c - p[1] * s - x0, p[0] * s + p[1] * c - y0
    return [round(x / frame["across_m"], 4), round(y / frame["down_m"], 4)]


def scan_record(parsed: dict[str, Any], frame: dict[str, Any] | None) -> dict[str, Any]:
    """Pure. What loft_finder finds in a parsed scan, for its record: {lofts, rises, loft_hints}, each only when there
    is one; {} for a file with no heights (a DXF, an old scan) or nothing found."""
    if not frame or not isinstance(parsed.get("scan3d"), dict) or not frame.get("across_m") or not frame.get("down_m"):
        return {}
    got = LF.find_lofts(parsed["scan3d"])
    out: dict[str, Any] = {}
    lofts = []
    for i, lf in enumerate(got["lofts"][:LOFTS_MAX]):
        lofts.append({"n": i + 1, "outline": [_frac(frame, p) for p in lf["outline_m"]], "floor_m": lf["floor_m"],
                      "edges": [{"a": _frac(frame, e["a_m"]), "b": _frac(frame, e["b_m"]), "railing_seen": bool(e["railing_seen"])}
                                for e in lf["open_edges"]],
                      "over": lf["over"], "confidence": lf["confidence"], "evidence": list(lf["evidence"]), "area_m2": lf["area_m2"],
                      "state": "open"})
    if lofts:
        out["lofts"] = lofts
    if got["rises"]:
        out["rises"] = {"to_m": got["rises"]["to_m"], "outline": [_frac(frame, p) for p in got["rises"]["outline_m"]]}
    if got["hints"]:
        out["loft_hints"] = [dict(h) for h in got["hints"][:LOFTS_MAX]]
    return out


POSE_KEYS = ("origin_x_m", "origin_y_m", "rotation_rad", "scale_x_m", "scale_y_m", "shear_rad")


def pose(t: Any) -> list[float] | None:
    """A placement as it stands (origin, turn, scales, lean: every coordinate of it), to tell later whether the scan
    was lined up since: a line-up may change any of them."""
    try:
        return [round(float(t.get(k) or 0), 6) for k in POSE_KEYS]
    except (AttributeError, TypeError, ValueError):
        return None


def count_import(hass: HomeAssistant, parsed: dict[str, Any], rec: dict[str, Any]) -> None:
    """The usage report at the upload (telemetry.SCAN_LOFTS_EVENTS): a Full Dataset ZIP read, the lofts found (a band),
    a hint with no loft, or a scan whose heights were read and showed neither. Counts only."""
    n = len(rec.get("lofts") or [])
    words = (["dataset"] if parsed.get("dataset") else []) + ([f"found_{n if n < 3 else '3up'}"] if n else []) \
        + (["hint"] if not n and rec.get("loft_hints") else []) \
        + (["nothing_found"] if not n and not rec.get("loft_hints") and isinstance(parsed.get("scan3d"), dict) else [])
    _report(hass, words)


def _report(hass: HomeAssistant, words: list[str]) -> None:
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in words:
            bump(hass, "scan_lofts:" + w)
    except Exception:  # noqa: BLE001 — the report never stops a scan or a Keep
        _quiet_error("scan_lofts:report")


# ── Where a loft goes in the house ──────────────────────────────────────────────────────────────────────────────────
def _stores(hass: HomeAssistant) -> tuple[Any, Any, Any]:
    dom = hass.data.get(DOMAIN, {})
    return dom.get(DATA_MAPS), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)


def _scan(ms: Any, map_id: str) -> dict[str, Any]:
    m = ms.get_map(map_id) if ms is not None else None
    if not isinstance(m, dict) or m.get("kind") != "scan" or not isinstance(m.get("scan"), dict):
        raise Refused("not_scan", "That room scan isn't there any more.")
    return m


def _loft(m: dict[str, Any], n: int) -> dict[str, Any]:
    lf = next((x for x in m["scan"].get("lofts") or [] if isinstance(x, dict) and x.get("n") == n), None)
    if lf is None:
        raise Refused("no_loft", "That loft isn't in this scan.")
    return lf


def _lined_up(m: dict[str, Any], t: Any, rooms_there: bool = False) -> bool:
    """The scan sits where it belongs in the house: moved since its upload (a line-up, a correction); or placed on its
    room at upload with no doubt which way round (not fits_both_ways, not turn_unsure: scan_correct._turn_unsure's
    question); or brought to a floor with no rooms, its frame then the floor's, while no rooms are drawn anywhere it
    would have to line up with (`rooms_there`: on the loft's floor, or on its own floor other than on the scan itself).
    One left where the upload put it with a doubt, or nowhere, is not."""
    if not isinstance(t, dict) or not all(isinstance(t.get(k), (int, float)) and t[k] > 0 for k in ("scale_x_m", "scale_y_m")):
        return False
    sc, now = m["scan"], pose(t)
    was = sc.get("lofts_pose") if isinstance(sc.get("lofts_pose"), list) else None
    if now is None:
        return False
    if was is None:                                       # never recorded: moved off where a new plan starts
        was = [0.0, 0.0, 0.0, now[3], now[4], now[5]]
    if any(abs(a - float(b)) > 1e-5 for a, b in zip(now, was)):
        return True
    placed = sc.get("placed")
    if isinstance(placed, dict):
        return bool(placed.get("fit")) and not placed.get("fits_both_ways") and not placed.get("turn_unsure")
    return "placed" in sc and placed is None and not rooms_there


def _world(mdl: Any, map_id: str, pts: list) -> list[list[float]]:
    """Points of the scan's picture in the house's metres, by the scan's own placement (the one evaluation of it,
    fabric_truth.placement_metres, as scan_correct takes a room's outline from a scan)."""
    t = mdl.map_transform(map_id)
    if not isinstance(t, dict):
        raise Refused("not_lined_up", "Line the scan up with its plan first.")
    return [[round(w[0], 3), round(w[1], 3)] for w in (fabric_truth.placement_metres(t, float(p[0]), float(p[1])) for p in pts)]


def _floors(hass: HomeAssistant) -> list[dict[str, Any]]:
    from .starter_house import house_floors  # noqa: PLC0415
    return [f for f in house_floors(hass) if isinstance(f, dict) and f.get("id")]


def _target(hass: HomeAssistant, mdl: Any, floor_id: str, floor_m: float) -> dict[str, Any]:
    """The floor of the house at the loft's height: {floor_id, floor}; else {why: "no_floor", above: {floor, height_m}
    (the next floor up and how far above the scan's floor it is), or None}."""
    bases = mdl.floor_base_elevations_m() or {}
    names = {str(f["id"]): str(f.get("name") or f["id"]) for f in _floors(hass) if not is_outdoor_floor(f["id"])}
    base0 = float(bases.get(floor_id, 0.0))
    want = base0 + float(floor_m)
    near = sorted((abs(float(b) - want), fid) for fid, b in bases.items() if fid != floor_id and fid in names)
    if near and near[0][0] <= FLOOR_TOL_M:
        return {"floor_id": near[0][1], "floor": names[near[0][1]]}
    up = sorted((float(b), fid) for fid, b in bases.items() if fid in names and float(b) > base0 + 0.05)
    return {"why": "no_floor", "above": {"floor": names[up[0][1]], "height_m": round(up[0][0] - base0, 2)} if up else None}


def _samples(P: list) -> list[tuple[float, float]]:
    return RP._room_samples([tuple(p) for p in P])  # noqa: SLF001 — the plan's own ~400 points inside an outline


def _share(pts: list, P: list) -> float:
    return sum(1 for p in pts if LF.inside(p, P)) / len(pts) if pts and len(P) >= 3 else 0.0


def _poly_rooms(mdl: Any, floor_id: str) -> dict[str, list]:
    return {n: [list(p[:2]) for p in g.get("points_m") or []] for n, g in (mdl.room_geometry_m() or {}).items()
            if isinstance(g, dict) and g.get("type", "poly") == "poly" and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == floor_id
            and len(g.get("points_m") or []) >= 3}


def _existing(mdl: Any, floor_id: str, outline: list) -> str | None:
    """A room already drawn on that floor covering most of the loft: the loft is that room."""
    pts = _samples(outline)
    best = max(((_share(pts, P), n) for n, P in _poly_rooms(mdl, floor_id).items()), default=(0.0, None))
    return best[1] if best[0] >= EXISTING_SHARE else None


def _taken(mdl: Any) -> set[str]:
    return {str(n).strip().lower() for n in list(mdl.room_geometry_m() or {}) + list(mdl.room_meta() or {})}


def _name_for(mdl: Any, lf: dict[str, Any], also: set[str] | None = None, base: str | None = None) -> str:
    """A name for the loft's room no room has (nor any in `also`, names offered for the scan's other lofts): `base` (the
    card's words for it, in the panel's language), else "<the scan's label for the room under it> loft", else "Loft";
    a number after it where that is taken."""
    base = " ".join(str(base or "").split())[:NAME_MAX - 3] or (f"{lf['over']} loft" if lf.get("over") else "Loft")
    taken, name, k = _taken(mdl) | {n.lower() for n in also or ()}, base, 1
    while name.lower() in taken:
        k += 1
        name = f"{base} {k}"
    return name


def _rises_rooms(mdl: Any, m: dict[str, Any], floor_id: str) -> tuple[float | None, list[str]]:
    """How high the room below rises, and the rooms on the scan's floor mostly in its open part (inside the scan's
    room, under none of its lofts)."""
    r = m["scan"].get("rises")
    if not isinstance(r, dict) or not r.get("to_m") or len(r.get("outline") or []) < 3:
        return None, []
    room = _world(mdl, m["id"], r["outline"])
    lofts = [_world(mdl, m["id"], lf["outline"]) for lf in m["scan"].get("lofts") or [] if len(lf.get("outline") or []) >= 3]
    out = []
    for n, P in _poly_rooms(mdl, floor_id).items():
        pts = _samples(P)
        open_part = [p for p in pts if LF.inside(p, room) and not any(LF.inside(p, L) for L in lofts)]
        if pts and len(open_part) / len(pts) >= RISES_SHARE:
            out.append(n)
    return float(r["to_m"]), sorted(out)


def _plan(hass: HomeAssistant, m: dict[str, Any], lf: dict[str, Any], also: set[str] | None = None, base: str | None = None) -> dict[str, Any]:
    """What Keep would do with one loft, worked out from the house as it is: {floor_id, floor, room, existing, rises_m,
    rises_rooms} or {why: "not_lined_up" | "no_floor" | "no_outline", above}."""
    _ms, mdl, _fab = _stores(hass)
    t = mdl.map_transform(m["id"])
    if not _lined_up(m, t):
        return {"why": "not_lined_up"}
    if len(lf.get("outline") or []) < 3:
        return {"why": "no_outline"}
    floor_id = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
    tgt = _target(hass, mdl, floor_id, float(lf["floor_m"]))
    if tgt.get("why"):
        return tgt
    own = set(m.get("room_bounds") or {})
    if not _lined_up(m, t, bool(_poly_rooms(mdl, tgt["floor_id"])) or any(n not in own for n in _poly_rooms(mdl, floor_id))):
        return {"why": "not_lined_up"}
    outline = _world(mdl, m["id"], lf["outline"])
    existing = _existing(mdl, tgt["floor_id"], outline)
    to_m, below = _rises_rooms(mdl, m, floor_id)
    meta = mdl.room_meta() or {}
    rises = [n for n in below if not (isinstance((meta.get(n) or {}).get("height_m"), (int, float)) and meta[n]["height_m"] >= to_m - 0.05)]
    return {**tgt, "room": existing or _name_for(mdl, lf, also, base), "existing": bool(existing), "outline_m": outline,
            "rises_m": to_m if rises else None, "rises_rooms": rises}


def _offers(hass: HomeAssistant, m: dict[str, Any], bases: dict | None, heard: dict | None = None) -> dict[Any, dict[str, Any]]:
    """What Keep would do with each loft still asked, by its n, the names offered in order and unlike each other
    (`bases`: the card's words for each loft's name, by n). A loft another scan of its place offers (`heard`: _place) is
    not offered here: {why: "same_place", same}."""
    out: dict[Any, dict[str, Any]] = {}
    offered: set[str] = set()
    for lf in m["scan"].get("lofts") or []:
        if not isinstance(lf, dict) or (lf.get("state") or "open") != "open":
            continue
        said = (heard or {}).get(lf.get("n")) or {}
        if said and not said.get("speaker"):
            out[lf.get("n")] = {"why": "same_place", "same": said.get("with")}
            continue
        try:
            p = _plan(hass, m, lf, offered, (bases or {}).get(str(lf.get("n"))))
        except Refused as err:
            p = {"why": err.code}
        if p.get("room") and not p.get("existing"):
            offered.add(p["room"])
        out[lf.get("n")] = p
    return out


async def _place(hass: HomeAssistant, m: dict[str, Any]) -> dict[Any, dict]:
    """This scan's lofts as its place hears them (scan_history.answers_now: one loft a place, offered on one card): {n:
    {speaker, with {map_id, n}, ...}}."""
    from . import scan_history as SH  # noqa: PLC0415
    return (await SH.answers_now(hass, m["id"], str(m.get("floor_id") or DEFAULT_FLOOR_ID), "lofts"))[0]


def _same_as(ms: Any, w: Any) -> dict[str, Any]:
    """The scan whose card offers a loft another scan of its place shows too: {map_id, n, name}."""
    w = w if isinstance(w, dict) else {}
    return {"map_id": w.get("map_id"), "n": w.get("n"), "name": str((ms.get_map(w.get("map_id")) or {}).get("name") or "")}


async def preview(hass: HomeAssistant, map_id: str, bases: dict | None = None) -> dict[str, Any]:
    """The card's facts for one scan's lofts, worked out from the house as it is now: {ok, lined_up, lofts [{n, state,
    floor, room, existing, why, above, kept, same}], rises {to_m, rooms}}. `bases`: the card's words for each loft's name.
    A loft another scan of the place offers (one loft a place) says which (same: {map_id, n, name})."""
    ms, mdl, _fab = _stores(hass)
    if ms is None or mdl is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL))
    m = _scan(ms, map_id)
    offers = _offers(hass, m, bases, await _place(hass, m))
    out = []
    rises: dict[str, Any] | None = None
    for lf in m["scan"].get("lofts") or []:
        if not isinstance(lf, dict):
            continue
        row: dict[str, Any] = {"n": lf.get("n"), "state": lf.get("state") or "open"}
        if row["state"] == "kept":
            k = lf.get("kept") or {}
            row["kept"] = {"room": k.get("room"), "floor": k.get("floor"), "made": bool(k.get("made")), "edges": len(k.get("barriers") or []),
                           "rises": sorted(k.get("heights") or {})}
        elif row["state"] == "open":
            p = offers.get(lf.get("n")) or {}
            row.update({k: p[k] for k in ("why", "above", "floor", "room", "existing") if k in p})
            if p.get("why") == "same_place":
                row.pop("why")
                row["same"] = _same_as(ms, p.get("same"))
            if p.get("rises_m") and rises is None:
                rises = {"to_m": p["rises_m"], "rooms": p["rises_rooms"]}
        out.append(row)
    mine = [p for p in offers.values() if p.get("why") != "same_place"]
    lined = not any(p.get("why") == "not_lined_up" for p in mine) if mine else _lined_up(m, mdl.map_transform(map_id))
    return {"ok": True, "lined_up": lined, "lofts": out, "rises": rises}


# ── Keep, Not a loft, Undo ──────────────────────────────────────────────────────────────────────────────────────────
def _lock(hass: HomeAssistant) -> asyncio.Lock:
    dom = hass.data.setdefault(DOMAIN, {})
    if not isinstance(dom.get(_LOCK), asyncio.Lock):
        dom[_LOCK] = asyncio.Lock()
    return dom[_LOCK]


def _invalidate(hass: HomeAssistant) -> None:
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("scan_lofts:invalidate")


def _same(a: Any, b: Any) -> bool:
    try:
        return len(a) == len(b) and all(abs(float(p[0]) - float(q[0])) < 1e-3 and abs(float(p[1]) - float(q[1])) < 1e-3 for p, q in zip(a, b))
    except (TypeError, ValueError, IndexError):
        return False


def _barrier(fab: Any, bid: str) -> dict | None:
    return next((b for b in fab.rf_barriers_m() if b.get("id") == bid), None)


def _edge_there(fab: Any, floor_id: str, a: list, b: list) -> bool:
    for bar in fab.rf_barriers_m():
        pts = bar.get("points_m") or []
        if str(bar.get("floor_id") or DEFAULT_FLOOR_ID) != floor_id or len(pts) != 2:
            continue
        if any(math.dist(p, a) <= SAME_EDGE_M and math.dist(q, b) <= SAME_EDGE_M for p, q in ((pts[0], pts[1]), (pts[1], pts[0]))):
            return True
    return False


async def keep(hass: HomeAssistant, map_id: str, n: int, name: str | None = None) -> dict[str, Any]:
    """Keep one loft (see the module's words): {ok, room, floor, made, edges, rises, backup_id}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, fab = _stores(hass)
    if ms is None or mdl is None or fab is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL, DATA_FABRIC))
    m = _scan(ms, map_id)
    lf = _loft(m, n)
    if (lf.get("state") or "open") != "open":
        raise Refused("decided", "This loft was already kept or set aside: Undo it first.")
    if name is not None and not name.strip():
        raise Refused("name_empty", "Give the loft's room a name.")
    named = name is not None
    heard = await _place(hass, m)
    if heard.get(n) and not heard[n].get("speaker"):
        raise Refused("same_place", "Another scan of this place shows this loft too: answer it on that scan's card.", same=_same_as(ms, heard[n].get("with")))
    p = _plan(hass, m, lf) if named else (_offers(hass, m, None, heard).get(n) or {"why": "not_lined_up"})
    if p.get("why") == "not_lined_up":
        _report(hass, ["refused_not_lined_up"])
        raise Refused("not_lined_up", "Line the scan up with its plan first, so the loft lands where it is in the house.")
    if p.get("why") == "no_outline":
        raise Refused("no_loft", "That loft isn't in this scan.")
    if p.get("why"):
        _report(hass, ["refused_no_floor"])
        raise Refused("no_floor", "No floor of the house is at this loft's height.", above=p.get("above"))
    room = p["room"]
    if not p["existing"] and named:
        room = " ".join(name.split())[:NAME_MAX]
        if room.lower() in _taken(mdl):
            _report(hass, ["refused_name"])
            raise Refused("name_taken", "There is already a room with that name. Pick another.")
    backup_id = await _auto_backup(hass, f"Before keeping a loft from the room scan '{m.get('name') or ''}'",
                                   [FABRIC_STORE_KEY, MODEL_STORE_KEY, MAPS_STORE_KEY])
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    fl = p["floor_id"]
    kept: dict[str, Any] = {"room": room, "floor_id": fl, "floor": p["floor"], "made": False, "outline_m": p["outline_m"],
                            "barriers": [], "heights": {}, "backup_id": backup_id, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        if not p["existing"]:
            await mdl.async_ensure_rooms([room])
            mdl.data["room_meta"][room]["floor_id"] = fl
            mdl.data.setdefault("room_adjacency", {}).setdefault(room, [])
            await mdl.store.async_save(mdl.data)
            kept["made"], kept["meta"] = True, copy.deepcopy(mdl.data["room_meta"][room])
            res = await fab.async_correct_room(fl, room, {"type": "poly", "points_m": p["outline_m"]}, committed_by="correction")
            if not res.get("ok"):
                raise RuntimeError(str(res.get("error") or "room"))
        bars = []
        for e in lf.get("edges") or []:
            a, b = _world(mdl, map_id, [e["a"]])[0], _world(mdl, map_id, [e["b"]])[0]
            if _edge_there(fab, fl, a, b):
                continue
            bars.append({"id": f"bar_{os.urandom(4).hex()}", "name": f"Open edge — {room}", "material": "open", "attenuation_dbm": 0,
                         "rail": "glass" if e.get("railing_seen") else "none", "floor_id": fl, "points_m": [a, b]})
        if bars:
            kept["barriers"] = [b["id"] for b in bars]
            kept["barrier_points"] = {b["id"]: b["points_m"] for b in bars}
            kept["barrier_records"] = {b["id"]: {k: v for k, v in b.items() if k in BARRIER_SAID} for b in bars}
            await fab.async_spatial_update(set_barriers=bars, op="scan_loft_edges")
        if p.get("rises_m"):
            kept["rises_m"] = p["rises_m"]
            meta = mdl.room_meta() or {}
            for r in p["rises_rooms"]:
                kept["heights"][r] = (meta.get(r) or {}).get("height_m")
                ok, _v = await mdl.async_set_room_height(r, p["rises_m"])
                if not ok:
                    kept["heights"].pop(r, None)
        lf["state"], lf["kept"] = "kept", kept
        await ms.store.async_save(ms.data)
    except Exception:
        _LOGGER.exception("PadSpan: keeping a loft from a room scan failed; putting back what it wrote")
        await _put_back(hass, kept)
        lf.pop("kept", None)
        lf["state"] = "open"
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The loft couldn't be kept, so what was written was put back.") from None
    _invalidate(hass)
    _report(hass, ["kept", f"kept_{lf.get('confidence')}"])
    return {"ok": True, "room": room, "floor": p["floor"], "made": kept["made"], "edges": len(kept["barriers"]),
            "rises": sorted(kept["heights"]), "rises_m": kept.get("rises_m"), "backup_id": backup_id}


async def _put_back(hass: HomeAssistant, kept: dict[str, Any]) -> tuple[int, int]:
    """What Keep wrote taken away again, each only while it is still as Keep left it: (put back, left as it is)."""
    _ms, mdl, fab = _stores(hass)
    done = left = 0
    for bid in kept.get("barriers") or []:
        bar = _barrier(fab, bid)
        if bar is None:
            continue
        said = (kept.get("barrier_records") or {}).get(bid) or {}
        if _same(bar.get("points_m"), (kept.get("barrier_points") or {}).get(bid)) and all(
                bar.get(k) == v for k, v in said.items() if k not in ("points_m", "attenuation_dbm")) and \
                float(bar.get("attenuation_dbm") or 0) == float(said.get("attenuation_dbm") or 0):
            await fab.async_spatial_update(remove_barrier_ids=[bid], op="scan_loft_edges_undo")
            done += 1
        else:
            left += 1
    meta = mdl.room_meta() or {}
    for r, was in (kept.get("heights") or {}).items():
        if (meta.get(r) or {}).get("height_m") == kept.get("rises_m"):
            await mdl.async_set_room_height(r, was)
            done += 1
        else:
            left += 1
    room = kept.get("room")
    if kept.get("made") and room:
        geo = (mdl.room_geometry_m() or {}).get(room)
        if geo is None or not _room_changed(hass, mdl, room, geo, kept):
            await mdl.async_remove_room(room)
            done += 1
        else:
            left += 1
    return done, left


def _room_changed(hass: HomeAssistant, mdl: Any, room: str, geo: dict, kept: dict[str, Any]) -> bool:
    """The room Keep made, changed since: reshaped; its settings (height, colour, floor) or neighbours set; a receiver
    or a calibration point put in it. Then Undo leaves it."""
    if not _same(geo.get("points_m"), kept.get("outline_m")):
        return True
    if "meta" in kept and (mdl.room_meta() or {}).get(room) != kept["meta"]:
        return True
    adj = mdl.data.get("room_adjacency") or {}
    if adj.get(room) or any(isinstance(v, list) and room in v for k, v in adj.items() if k != room):
        return True
    if any(isinstance(v, dict) and v.get("room") == room for v in (mdl.data.get("scanners") or {}).values()):
        return True
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    return any(isinstance(q, dict) and q.get("room") == room for q in ((getattr(cal, "data", None) or {}).get("points") or []))


async def not_a_loft(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Set one loft aside: nothing in the house changes, the card stops asking."""
    ms, _mdl, _fab = _stores(hass)
    if ms is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS))
    m = _scan(ms, map_id)
    lf = _loft(m, n)
    if (lf.get("state") or "open") != "open":
        raise Refused("decided", "This loft was already kept or set aside: Undo it first.")
    heard = await _place(hass, m)
    if heard.get(n) and not heard[n].get("speaker"):
        raise Refused("same_place", "Another scan of this place shows this loft too: answer it on that scan's card.", same=_same_as(ms, heard[n].get("with")))
    lf["state"] = "not_a_loft"
    await ms.store.async_save(ms.data)
    _report(hass, ["not_a_loft", f"not_a_loft_{lf.get('confidence')}"])
    return {"ok": True}


async def undo(hass: HomeAssistant, map_id: str, n: int) -> dict[str, Any]:
    """Undo one loft's Keep (what it wrote, each while still as it left it) or its Not a loft: {ok, put_back,
    left_as_is}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    ms, mdl, fab = _stores(hass)
    if ms is None or mdl is None or fab is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MAPS, DATA_MODEL, DATA_FABRIC))
    m = _scan(ms, map_id)
    lf = _loft(m, n)
    state = lf.get("state") or "open"
    if state == "open":
        raise Refused("nothing", "There is nothing to undo for this loft.")
    done = left = 0
    if state == "kept":
        backup_id = await _auto_backup(hass, f"Before undoing a loft kept from the room scan '{m.get('name') or ''}'",
                                       [FABRIC_STORE_KEY, MODEL_STORE_KEY, MAPS_STORE_KEY])
        if not backup_id:
            raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
        done, left = await _put_back(hass, copy.deepcopy(lf.get("kept") or {}))
        _invalidate(hass)
        _report(hass, ["undone"])
    lf.pop("kept", None)
    lf["state"] = "open"
    if len(lf.get("outline") or []) < 3:                  # its picture changed since: nothing to ask again, it goes
        m["scan"]["lofts"] = [x for x in m["scan"].get("lofts") or [] if x is not lf]
    await ms.store.async_save(ms.data)
    return {"ok": True, "put_back": done, "left_as_is": left}


# ══ Websocket ══════════════════════════════════════════════════════════════════
_LOFT_N = vol.All(int, vol.Range(min=1, max=LOFTS_MAX))


async def _answer(connection, msg, work) -> None:
    try:
        res = await work()
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/scan_lofts_preview", vol.Required("map_id"): str,
                                  vol.Optional("bases"): vol.Schema({vol.All(str, vol.Length(max=4)): vol.All(str, vol.Length(max=120))})})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_lofts_preview(hass: HomeAssistant, connection, msg) -> None:
    """The lofts found in a room scan and what Keep would do with each: the floor it goes on and its room, or why not."""
    async def work() -> dict[str, Any]:
        return await preview(hass, msg["map_id"], msg.get("bases"))
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_lofts_keep", vol.Required("map_id"): str, vol.Required("loft"): _LOFT_N,
                                  vol.Optional("name"): vol.All(str, vol.Length(max=120))})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_lofts_keep(hass: HomeAssistant, connection, msg) -> None:
    """Keep a loft from a room scan, after a backup: its room on the floor at its height, its open edges, the room below's height."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await keep(hass, msg["map_id"], msg["loft"], msg.get("name"))
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_lofts_not", vol.Required("map_id"): str, vol.Required("loft"): _LOFT_N})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_lofts_not(hass: HomeAssistant, connection, msg) -> None:
    """Set a loft a room scan suggested aside (Not a loft): nothing in the house changes."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await not_a_loft(hass, msg["map_id"], msg["loft"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/scan_lofts_undo", vol.Required("map_id"): str, vol.Required("loft"): _LOFT_N})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_lofts_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo a loft's Keep (what it wrote, while still as it left it) or its Not a loft."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await undo(hass, msg["map_id"], msg["loft"])
    await _answer(connection, msg, work)


WS_COMMANDS = (ws_scan_lofts_preview, ws_scan_lofts_keep, ws_scan_lofts_not, ws_scan_lofts_undo)
