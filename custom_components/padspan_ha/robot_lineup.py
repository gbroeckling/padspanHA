# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The robot card's guided line-up (the owner, 2026-11-30: a new owner crossed Mapping → Layout → Import from a robot
vacuum, then the robot's card, and a robot linked from a map it had not saved was silently wrong once it saved one in
a new frame, turned 90° on the owner's P10).

The card's Setup lines the robot's SAVED map up with the floor itself, between Map this floor and Name the rooms:

    async_lineup     the robot's live map camera read as the import preview reads it (ws_vacuum.read_camera), fitted
                     to every floor that has rooms at once (vacuum_import.lineup_fit, the preview's own fit), the best
                     kept. Confident (CONFIDENT: score, inside, a clear margin over any other floor, and, over a link
                     lined up from the dock while PadSpan's own mapping run went, within NEAR_DOCK_M / NEAR_TURN_DEG
                     of it): committed as the import's keep_rooms commit is (ws_vacuum.commit_candidate: the robot's
                     map added as a plan picture, the earlier one kept), recorded in lk["auto_linked"] with the link
                     it replaced, so the card can undo it. Not confident: the fit kept here (vs._lineup) for the card
                     to show, with Link it; Mapping's own import stays for placing it by hand.
    async_link       the suggestion shown, linked by the owner's press.
    async_make_floor no floor has rooms yet: the robot's map made into the floor (the import's empty-floor commit).
    async_undo       an automatic line-up undone: the link it replaced put back (or none), and its seeding taken back.
    async_after_mapping  PadSpan's own mapping run (Map this floor's mark) back on its dock with its map saved: the
                     same line-up, with no press (VacuumStore's tick, or the card's status read while there is no link
                     and so no tick).
    status_of        the status's driver.setup.lineup: where the line-up stands, for the card. No I/O.

A temporary map (map_count 0, made again every run) is never linked from here: the step waits for the saved map.
Calibration is never touched. An administrator's (ws_robot_setup.py).
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any

from .const import DATA_FABRIC, DATA_MAPS, DEFAULT_FLOOR_ID, DOMAIN
from . import robot_presets as rp
from . import vacuum_import as vi
from . import vacuum_run as vr
from . import ws_vacuum as wsv
from .quiet_errors import note as _quiet_error

AUTO_SCORE = 0.5            # a fit linked with no press: its score at least this...
AUTO_INSIDE = 0.85          # ...this much of the floor it reached inside a room...
AUTO_MARGIN = 0.15          # ...and this far ahead of the best fit on any other floor
NEAR_DOCK_M = 0.3           # over a link lined up from its dock this run: its dock within this of that link's...
NEAR_TURN_DEG = 3.0         # ...and turned at most this from it
# What an automatic line-up keeps of the link it replaced (lk["auto_linked"]["before"]): all of it, but its own record.
_NOT_KEPT = ("auto_linked",)


def _rooms_flat(hass) -> dict:
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    return fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}


def _turn_deg(to_m: list[float]) -> float:
    return math.degrees(math.atan2(float(to_m[3]), float(to_m[0])))


def near_anchor(lk: dict | None, to_m: list[float], dock: dict | None) -> bool | None:
    """A new link's to_m against the link lined up from the robot's dock (robot_dreame.anchor_link, lk["anchored"]):
    the dock (robot units, {x, y}) where both put it within NEAR_DOCK_M, and turned within NEAR_TURN_DEG. None when
    there is no such link, or no dock, to compare with."""
    if not isinstance(lk, dict) or not isinstance(lk.get("anchored"), dict) or not isinstance(dock, dict):
        return None
    old = lk.get("to_m")
    if not (isinstance(old, list) and len(old) == 6):
        return None
    x, y = float(dock["x"]), float(dock["y"])
    turn = abs((_turn_deg(to_m) - _turn_deg(old) + 180.0) % 360.0 - 180.0)
    return math.dist(vi._apply(to_m, x, y), vi._apply(old, x, y)) <= NEAR_DOCK_M and turn <= NEAR_TURN_DEG


def verdict(got: dict, cand: dict, lk: dict | None, saved_id: str) -> str | None:
    """None when the line-up may be linked with no press; else why not: "no_fit" (no clear place on any floor),
    "weak" (under AUTO_SCORE or AUTO_INSIDE), "unclear" (another floor fits within AUTO_MARGIN), "far" (off the link
    lined up from its dock for this saved map). Pure."""
    fit = got.get("fit")
    if not isinstance(fit, dict):
        return "no_fit"
    score, inside = float(fit.get("score") or 0.0), float(fit.get("inside") or 0.0)
    if score < AUTO_SCORE or inside < AUTO_INSIDE:
        return "weak"
    if got.get("second") is not None and score - float(got["second"]) < AUTO_MARGIN:
        return "unclear"
    if isinstance(lk, dict) and str(lk.get("robot_map_id") or "") == saved_id:
        if near_anchor(lk, vi.compose_fit(cand["to_m"], fit), cand.get("dock_pose")) is False:
            return "far"
    return None


def _no_rooms_yet(hass) -> bool:
    """No floor has a room drawn (the house not drawn yet)."""
    return not any(isinstance(g, dict) for g in _rooms_flat(hass).values())


def _empty_floor(hass) -> str | None:
    """The floor the robot's map can be made into when no floor has rooms: the default floor, while it has no plan
    picture and no room (the import's empty-floor rule, ws_vacuum._floor_is_empty), else None."""
    dom = hass.data.get(DOMAIN, {})
    ms, fab = dom.get(DATA_MAPS), dom.get(DATA_FABRIC)
    return DEFAULT_FLOOR_ID if ms is not None and wsv._floor_is_empty(ms, fab, DEFAULT_FLOOR_ID) else None


async def _read(hass, drv) -> dict:
    """The robot's live map camera as a candidate (the preview's reader), its refusals in the card's codes."""
    cam = drv.map_camera()
    if not cam:
        raise vr.RobotError("map_unknown", "PadSpan can't find the robot's map camera in Home Assistant")
    try:
        return await wsv.read_camera(hass, cam)
    except vi.MapNotReady as exc:
        raise vr.RobotError("map_not_ready", str(exc)) from exc
    except vi.VacuumImportError as exc:
        raise vr.RobotError("map_unknown", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — a camera that cannot be read now says so
        _quiet_error("robot_lineup:read")
        raise vr.RobotError("map_unknown", "PadSpan couldn't read the robot's map camera: try again in a minute") from exc


def _saved(drv) -> str:
    if not hasattr(drv, "saved_map_id"):
        raise vr.RobotError("not_supported", "This robot has no setup steps through PadSpan")
    if drv.mapping_now() == "mapping":
        raise vr.RunRefused("robot_busy", "The robot is mapping: let it finish and dock first")
    saved = drv.saved_map_id()
    if not saved:
        raise vr.RunRefused("map_not_saved", "The robot has no saved map yet: let a mapping run end on its dock first")
    return saved


async def async_lineup(hass, vs: vi.VacuumStore, drv) -> dict:
    """The line-up step: worked out on the robot's saved map, linked when confident (verdict), else kept for the card
    to show. {"done": "linked" | "suggested" | "make_floor" | "no_rooms", "why": verdict's word or None}."""
    saved = _saved(drv)
    if _no_rooms_yet(hass):
        vs._lineup = None
        return {"done": "make_floor" if _empty_floor(hass) else "no_rooms", "why": None}
    cand = await _read(hass, drv)
    got = await hass.async_add_executor_job(vi.lineup_fit, cand, _rooms_flat(hass))
    lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None
    why = verdict(got, cand, lk, saved)
    if got.get("floor_id"):
        cand["floor"], cand["fit"] = {"id": got["floor_id"], "empty": False}, got["fit"]
    if why is None:
        before = {k: v for k, v in lk.items() if k not in _NOT_KEPT} if lk else None
        await wsv.commit_candidate(hass, vs, cand, floor_id=got["floor_id"], keep=True,
                                   vacuum_entity=drv.entity_id, turn_on=True)
        fit = got["fit"]
        vs.data["link"]["auto_linked"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                          "floor_id": got["floor_id"], "score": fit.get("score"),
                                          "inside": fit.get("inside"), "before": before}
        await vs.async_save()
        vs._lineup = None
        vi.count_event(hass, "robot_link:auto_linked")
        return {"done": "linked", "why": None}
    vs._lineup = {"cand": cand, "got": got, "map": saved, "why": why, "at": time.time()}
    vi.count_event(hass, "robot_link:lineup_suggested")
    return {"done": "suggested", "why": why}


async def async_link(hass, vs: vi.VacuumStore, drv) -> dict:
    """The suggestion the card showed, linked by the owner's press (its fit as shown; Mapping places one by hand)."""
    saved = _saved(drv)
    sug = getattr(vs, "_lineup", None)
    if not isinstance(sug, dict) or sug.get("map") != saved or not (sug["got"] or {}).get("fit"):
        raise vr.RunRefused("no_fit", "Line the robot's map up again: the fit shown is for another map, or has gone")
    await wsv.commit_candidate(hass, vs, sug["cand"], floor_id=sug["got"]["floor_id"], keep=True,
                               vacuum_entity=drv.entity_id, turn_on=True)
    vs._lineup = None
    vi.count_event(hass, "robot_link:lineup_pressed")
    return {"done": "linked"}


async def async_make_floor(hass, vs: vi.VacuumStore, drv) -> dict:
    """No floor has rooms yet: the robot's saved map made into the floor, its rooms with it, and the robot linked
    (the import's empty-floor commit)."""
    _saved(drv)
    floor = _empty_floor(hass) if _no_rooms_yet(hass) else None
    if floor is None:
        raise vr.RunRefused("no_fit", "Your house already has rooms or a plan on this floor: line the robot's map up "
                                      "with them instead")
    cand = await _read(hass, drv)
    await wsv.commit_candidate(hass, vs, cand, floor_id=floor, keep=False, name="Robot vacuum map",
                               include_rooms=True, vacuum_entity=drv.entity_id, turn_on=True)
    vs._lineup = None
    vi.count_event(hass, "robot_link:floor_made")
    return {"done": "linked"}


async def async_undo(hass, vs: vi.VacuumStore) -> dict:
    """An automatic line-up undone (the card's Undo): the link it replaced put back, or none where there was none; the
    floor reached its seeding added taken back. The plan picture it added stays (never deleted)."""
    from .robot_beacon import async_unseed  # noqa: PLC0415 — it imports this module's neighbours
    lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None
    auto = lk.get("auto_linked") if lk else None
    if not isinstance(auto, dict):
        raise vr.RunRefused("no_link", "There is no automatic line-up to undo")
    await async_unseed(hass, lk)
    vs.data["link"] = auto.get("before") if isinstance(auto.get("before"), dict) else None
    vs._lineup = None
    await vs.async_save()
    vs.start()
    vi.count_event(hass, "robot_link:auto_undone")
    return {"done": "undone"}


async def async_after_mapping(hass, vs: vi.VacuumStore, drv, mark: dict) -> None:
    """PadSpan's own mapping run (mark: vs._mapping_run, Map this floor's), the robot back on its dock with its map
    saved: the line-up worked out with no press, once a run. Only once the run was seen mapping, or the robot shows a
    saved map other than the one it showed when Map this floor was pressed, so the map from before the run is never
    lined up for it. Never raises."""
    try:
        saved = drv.saved_map_id() if hasattr(drv, "saved_map_id") else None
        if not saved or mark.get("lined") or not (mark.get("seen") or saved != mark.get("saved_before")):
            return
        if time.time() - float(mark.get("at") or 0) > vi.MAPPING_MARK_S:
            return
        mark["lined"] = True
        await async_lineup(hass, vs, drv)
    except (vr.RunRefused, vr.RobotError):
        return                                   # said on the card: its line-up step stays the next thing
    except Exception:  # noqa: BLE001 — the card's step stays for a press
        _quiet_error("robot_lineup:after_mapping")


def status_of(hass, vs: vi.VacuumStore, drv, setup: dict, lk: dict | None) -> dict | None:
    """driver.setup.lineup (no I/O): {state: "wait_saved" (no saved map yet) | "needed" (a saved map, no link from it,
    or the robot showing another map) | "suggested" (a line-up the owner confirms) | "linked" | "make_floor" (no
    floor has rooms: make one from the robot's map) | "no_rooms" (none has rooms, and the floor has a plan already),
    relink: a link there already, auto: {at, floor_id, score, inside} of an automatic line-up the card can undo,
    suggestion: {floor_id, score, inside, why, matches, outline_m, dock_m, rooms} for "suggested"}."""
    if not hasattr(drv, "saved_map_id"):
        return None
    saved = drv.saved_map_id() if setup.get("map") == "saved" else None
    mine = isinstance(lk, dict) and drv.check_link(lk) is None
    auto = lk.get("auto_linked") if mine and isinstance(lk.get("auto_linked"), dict) else None
    out: dict[str, Any] = {"state": "wait_saved", "relink": bool(lk), "suggestion": None,
                           "auto": {k: auto.get(k) for k in ("at", "floor_id", "score", "inside")} if auto else None}
    if not saved or setup.get("mapping"):
        return out
    sug = getattr(vs, "_lineup", None)
    if isinstance(sug, dict) and sug.get("map") == saved and (sug["got"] or {}).get("fit"):
        got, fit = sug["got"], sug["got"]["fit"]
        keep = ("type", "points_m", "cx_m", "cy_m", "r_m", "floor_id")
        out["state"] = "suggested"
        out["suggestion"] = {"floor_id": got["floor_id"], "score": fit.get("score"), "inside": fit.get("inside"),
                             "why": sug["why"], "matches": list(fit.get("matches") or []),
                             "outline_m": fit.get("outline_m") or [], "dock_m": fit.get("dock_m"),
                             "rooms": {n: {k: g[k] for k in keep if k in g}
                                       for n, g in rp.floor_rooms(_rooms_flat(hass), got["floor_id"]).items()}}
        return out
    if mine and str(lk.get("robot_map_id") or "") == saved and not setup.get("map_differs"):
        out["state"] = "linked"
    elif _no_rooms_yet(hass):
        out["state"] = "make_floor" if _empty_floor(hass) else "no_rooms"
    else:
        out["state"] = "needed"
    return out
