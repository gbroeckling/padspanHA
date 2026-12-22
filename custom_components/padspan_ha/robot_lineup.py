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
                     kept. Confident (verdict: score, inside, a clear margin over any other floor, every floor of the
                     house with rooms, and agreeing with the link it would replace where that is asked): committed as
                     the import's keep_rooms commit is (ws_vacuum.commit_candidate: the robot's map added as a plan
                     picture, the earlier one kept), recorded in lk["auto_linked"] with the link it replaced, so the
                     card can undo it. Not confident: the fit kept here (vs._lineup) for the card to show, with Link
                     it; Mapping's own import stays for placing it by hand.
    async_link       the suggestion shown, linked by the owner's press.
    async_make_floor no floor has rooms yet: the robot's map made into a floor that has no plan and no room (the
                     import's empty-floor commit); the house's floors are Home Assistant's (the model's), so with more
                     than one the card asks which.
    async_undo       an automatic line-up undone: the link it replaced put back (or none), and its seeding taken back.
    async_after_mapping  PadSpan's own mapping run (Map this floor's mark) back on its dock, once the camera shows a
                     saved map other than the one it showed when Map this floor was pressed: the same line-up, with
                     no press, linked only where it agrees with the robot's link there was (its dock within
                     NEAR_DOCK_M and turned within NEAR_TURN_DEG); a run whose dock did not move made no new frame,
                     and its link only takes the new saved map. Retried while the mark lives, until a read succeeds.
    status_of        the status's driver.setup.lineup: where the line-up stands, for the card. No I/O.

A temporary map (map_count 0, made again every run) is never linked from here: the step waits for the saved map. None
of it while the robot is mapping or cleaning or the Beacon program's clean is open. Calibration is never touched. An
administrator's (ws_robot_setup.py).
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any

from .const import DATA_FABRIC, DATA_MAPS, DATA_MODEL, DEFAULT_FLOOR_ID, DOMAIN
from . import robot_presets as rp
from . import vacuum_import as vi
from . import vacuum_run as vr
from . import ws_vacuum as wsv
from .quiet_errors import note as _quiet_error

AUTO_SCORE = 0.5            # a fit linked with no press: its score at least this...
AUTO_INSIDE = 0.85          # ...this much of the floor it reached inside a room...
AUTO_MARGIN = 0.15          # ...and this far ahead of the best fit on any other floor
NEAR_DOCK_M = 0.3           # where it must agree with a link: its dock within this of that link's...
NEAR_TURN_DEG = 3.0         # ...and its dock's heading turned at most this from it
# Read failures an automatic line-up tries again on the next tick (a saved map shown a little late, a robot still
# finishing its clean); anything else ends its try for the run.
RETRY = ("map_not_ready", "map_unknown", "map_not_saved", "robot_busy", "unavailable")


def _rooms_flat(hass) -> dict:
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    return fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}


def house_floors(hass) -> list[dict]:
    """The house's floors as the model keeps them from Home Assistant's floor registry ({id, name}), in their order;
    the floors the rooms are on where the model has none (a model not loaded)."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    got = mdl.floors() if mdl is not None and hasattr(mdl, "floors") else []
    out = [{"id": str(f["id"]), "name": str(f.get("name") or f["id"])} for f in got if isinstance(f, dict) and f.get("id")]
    if not out:
        ids = sorted({str(g.get("floor_id") or DEFAULT_FLOOR_ID) for g in _rooms_flat(hass).values() if isinstance(g, dict)})
        out = [{"id": i, "name": i} for i in ids or [DEFAULT_FLOOR_ID]]
    return out


def _floors_with_rooms(hass) -> set[str]:
    return {str(g.get("floor_id") or DEFAULT_FLOOR_ID) for g in _rooms_flat(hass).values() if isinstance(g, dict)}


def _empty_floors(hass) -> list[dict]:
    """The house's floors with no plan picture and no room (the import's empty-floor rule, ws_vacuum._floor_is_empty):
    where the robot's map can be made into the floor."""
    dom = hass.data.get(DOMAIN, {})
    ms, fab = dom.get(DATA_MAPS), dom.get(DATA_FABRIC)
    if ms is None:
        return []
    rooms = _floors_with_rooms(hass)
    return [f for f in house_floors(hass) if f["id"] not in rooms and wsv._floor_is_empty(ms, fab, f["id"])]


def _world_dock(to_m: list[float], pose: dict) -> tuple[float, float, float | None]:
    """A dock pose (robot units, heading in degrees) through a link's to_m: its place in world metres and its heading
    there (None without one), so two links in different frames of the same robot can be compared."""
    x, y = vi._apply(to_m, float(pose["x"]), float(pose["y"]))
    a = pose.get("a")
    if not isinstance(a, (int, float)):
        return x, y, None
    c, s = math.cos(math.radians(float(a))), math.sin(math.radians(float(a)))
    return x, y, math.degrees(math.atan2(float(to_m[3]) * c + float(to_m[4]) * s, float(to_m[0]) * c + float(to_m[1]) * s))


def agrees(lk: dict | None, to_m: list[float], dock: dict | None) -> bool:
    """A new link (to_m, from a map whose dock pose is `dock`) against the robot's link `lk`, whatever made it (the
    import, a line-up, or the line-up from its dock while PadSpan's mapping run went): the dock where each puts it
    within NEAR_DOCK_M, and its heading there within NEAR_TURN_DEG. False when either cannot say (no dock pose with a
    heading): a link that cannot be compared is never replaced with no press."""
    was = lk.get("dock_pose") if isinstance(lk, dict) else None
    old = lk.get("to_m") if isinstance(lk, dict) else None
    if not (isinstance(was, dict) and isinstance(dock, dict) and isinstance(old, list) and len(old) == 6):
        return False
    try:
        x0, y0, a0 = _world_dock(old, was)
        x1, y1, a1 = _world_dock(to_m, dock)
    except (KeyError, TypeError, ValueError):
        return False
    if a0 is None or a1 is None:
        return False
    return math.dist((x0, y0), (x1, y1)) <= NEAR_DOCK_M and abs((a1 - a0 + 180.0) % 360.0 - 180.0) <= NEAR_TURN_DEG


def verdict(got: dict, cand: dict, compare: dict | None = None, every_floor_has_rooms: bool = True) -> str | None:
    """None when the line-up may be linked with no press; else why not: "no_fit" (no clear place on any floor),
    "weak" (under AUTO_SCORE or AUTO_INSIDE), "unclear" (another floor fits within AUTO_MARGIN), "floor_empty" (a floor
    of the house has no rooms, so the robot's own floor may be that one), "far" (it does not agree with `compare`, the
    link it must agree with). Pure."""
    fit = got.get("fit")
    if not isinstance(fit, dict):
        return "no_fit"
    score, inside = float(fit.get("score") or 0.0), float(fit.get("inside") or 0.0)
    if score < AUTO_SCORE or inside < AUTO_INSIDE:
        return "weak"
    if got.get("second") is not None and score - float(got["second"]) < AUTO_MARGIN:
        return "unclear"
    if not every_floor_has_rooms:
        return "floor_empty"
    if compare is not None and not agrees(compare, vi.compose_fit(cand["to_m"], fit), cand.get("dock_pose")):
        return "far"
    return None


async def _read(hass, drv) -> dict:
    """The robot's live map camera as a candidate (the preview's reader), its refusals in the card's codes."""
    cam = drv.map_camera()
    if not cam:
        raise vr.RobotError("map_unknown", "PadSpan can't find the robovac's map camera in Home Assistant")
    try:
        return await wsv.read_camera(hass, cam)
    except vi.MapNotReady as exc:
        raise vr.RobotError("map_not_ready", str(exc)) from exc
    except vi.VacuumImportError as exc:
        raise vr.RobotError("map_unknown", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — a camera that cannot be read now says so
        _quiet_error("robot_lineup:read")
        raise vr.RobotError("map_unknown", "PadSpan couldn't read the robovac's map camera: try again in a minute") from exc


async def _free(hass, vs, drv) -> None:
    """Refused while the robot maps or cleans, or the Beacon program's clean is still open (its readings are in the
    link's frame until it ends)."""
    if not hasattr(drv, "saved_map_id"):
        raise vr.RobotError("not_supported", "This robovac has no setup steps through PadSpan")
    if drv.mapping_now() == "mapping":
        raise vr.RunRefused("robot_busy", "The robovac is mapping: let it finish and dock first")
    if (await drv.state()).get("status") not in ("docked", "idle"):
        raise vr.RunRefused("robot_busy", "The robovac is cleaning or on its way: let it finish and dock first")
    from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module's neighbours
    if getattr(beacon_for(vs), "o", None) is not None:
        raise vr.RunRefused("robot_busy", "The Beacon improvement program is still finishing the robovac's clean: "
                                          "try again once it is back on its dock")


async def _saved(hass, vs, drv) -> str:
    await _free(hass, vs, drv)
    saved = drv.saved_map_id()
    if not saved:
        raise vr.RunRefused("map_not_saved", "The robovac has no saved map yet: let a mapping run end on its dock first")
    return saved


def _mine(drv, lk: dict | None) -> dict | None:
    return lk if isinstance(lk, dict) and drv.check_link(lk) is None else None


async def async_lineup(hass, vs: vi.VacuumStore, drv, *, compare: dict | None = None) -> dict:
    """The line-up step: worked out on the robot's saved map, linked when confident (verdict), else kept for the card
    to show. compare: the link it must agree with (an automatic line-up after PadSpan's mapping run); a press compares
    with the line-up PadSpan made from the dock for this saved map, where there is one. {"done": "linked" |
    "suggested" | "make_floor" | "no_rooms", "why": verdict's word or None}."""
    saved = await _saved(hass, vs, drv)
    if not _floors_with_rooms(hass):
        vs._lineup = None
        return {"done": "make_floor" if _empty_floors(hass) else "no_rooms", "why": None}
    cand = await _read(hass, drv)
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    got = await hass.async_add_executor_job(vi.lineup_fit, cand, _rooms_flat(hass), innermost_on(hass))
    lk = _mine(drv, vs.data.get("link"))
    if compare is None and lk and isinstance(lk.get("anchored"), dict) and str(lk.get("robot_map_id") or "") == saved:
        compare = lk
    every = {f["id"] for f in house_floors(hass)} <= _floors_with_rooms(hass)
    why = verdict(got, cand, compare, every)
    if got.get("floor_id"):
        cand["floor"], cand["fit"] = {"id": got["floor_id"], "empty": False}, got["fit"]
    if why is None:
        _out, before = await wsv.commit_candidate(hass, vs, cand, floor_id=got["floor_id"], keep=True,
                                                  vacuum_entity=drv.entity_id, turn_on=True)
        fit = got["fit"]
        vs.data["link"]["auto_linked"] = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                          "floor_id": got["floor_id"], "score": fit.get("score"),
                                          "inside": fit.get("inside"),
                                          "before": {k: v for k, v in before.items() if k != "auto_linked"} if before else None}
        await vs.async_save()
        vs._lineup = None
        vi.count_event(hass, "robot_link:auto_linked")
        return {"done": "linked", "why": None}
    vs._lineup = {"cand": cand, "got": got, "map": saved, "why": why, "at": time.time()}
    vi.count_event(hass, "robot_link:lineup_suggested")
    return {"done": "suggested", "why": why}


async def async_link(hass, vs: vi.VacuumStore, drv) -> dict:
    """The suggestion the card showed, linked by the owner's press (its fit as shown; Mapping places one by hand)."""
    saved = await _saved(hass, vs, drv)
    sug = getattr(vs, "_lineup", None)
    if not isinstance(sug, dict) or sug.get("map") != saved or not (sug["got"] or {}).get("fit"):
        raise vr.RunRefused("no_fit", "Line the robovac's map up again: the fit shown is for another map, or has gone")
    await wsv.commit_candidate(hass, vs, sug["cand"], floor_id=sug["got"]["floor_id"], keep=True,
                               vacuum_entity=drv.entity_id, turn_on=True)
    vs._lineup = None
    vi.count_event(hass, "robot_link:lineup_pressed")
    return {"done": "linked"}


async def async_make_floor(hass, vs: vi.VacuumStore, drv, floor_id: str | None = None) -> dict:
    """No floor has rooms yet: the robot's saved map made into a floor with no plan and no room, its rooms with it,
    and the robot linked (the import's empty-floor commit). With more than one such floor, the one the owner picked."""
    await _saved(hass, vs, drv)
    floors = [f["id"] for f in _empty_floors(hass)] if not _floors_with_rooms(hass) else []
    if not floors:
        raise vr.RunRefused("no_fit", "Your house already has rooms or a plan on this floor: line the robovac's map up "
                                      "with them instead")
    if floor_id is None and len(floors) == 1:
        floor_id = floors[0]
    if floor_id not in floors:
        raise vr.RunRefused("no_floor", "Pick the floor the robovac's map is of")
    cand = await _read(hass, drv)
    await wsv.commit_candidate(hass, vs, cand, floor_id=floor_id, keep=False, name="Robovac map",
                               include_rooms=True, vacuum_entity=drv.entity_id, turn_on=True)
    vs._lineup = None
    vi.count_event(hass, "robot_link:floor_made")
    return {"done": "linked"}


async def async_undo(hass, vs: vi.VacuumStore, drv) -> dict:
    """An automatic line-up undone (the card's Undo): the link it replaced put back, or none where there was none; the
    floor reached its seeding added taken back, and the link put back seeds again from its own saved map on its next
    clean. The plan picture it added stays (never deleted)."""
    from .robot_beacon import async_unseed  # noqa: PLC0415 — it imports this module's neighbours
    await _free(hass, vs, drv)
    lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None
    auto = lk.get("auto_linked") if lk else None
    if not isinstance(auto, dict):
        raise vr.RunRefused("no_link", "There is no automatic line-up to undo")
    await async_unseed(hass, lk.get("floor_id"))
    before = dict(auto["before"]) if isinstance(auto.get("before"), dict) else None
    if before is not None:
        before.pop("seeded", None)
    vs.data["link"] = before
    vs._lineup = None
    await vs.async_save()
    vs.start()
    vi.count_event(hass, "robot_link:auto_undone")
    return {"done": "undone"}


def _same_frame(lk: dict, before: dict | None, now: dict | None) -> bool:
    """The robot's dock as it was when Map this floor was pressed and as it is now, through the link: the same within
    robot_dreame.anchor_link's rule, so its new map is in the frame the link was made in. False when either is not
    known."""
    from .robot_dreame import anchor_link  # noqa: PLC0415 — it imports this module's neighbours
    if not (isinstance(before, dict) and isinstance(now, dict) and before.get("a") is not None and now.get("a") is not None):
        return False
    return anchor_link({"dock_pose": before, "to_m": lk.get("to_m")}, now, None, "") is None


async def async_after_mapping(hass, vs: vi.VacuumStore, drv, mark: dict) -> None:
    """PadSpan's own mapping run (mark: vs._mapping_run, Map this floor's, with the saved map and dock pose it showed
    then), the robot back on its dock: once its camera shows a saved map other than that one, its saved map lined up
    with no press, once a run. With a link of this robot there already: a dock that did not move made no new frame, so
    the link only takes the new saved map; else the line-up is linked only where it agrees with that link (agrees).
    A read that fails (its saved map not shown yet, the camera not ready, the robot or the program still busy) is
    tried again on the next tick while the mark lives. Never raises."""
    try:
        if mark.get("lined") or not hasattr(drv, "saved_map_id"):
            return
        if time.time() - float(mark.get("at") or 0) > vi.MAPPING_MARK_S:
            return
        saved = drv.saved_map_id()
        if not saved or saved == mark.get("saved_before"):
            return                              # its new map not saved yet, or not shown yet: the next tick looks again
        lk = _mine(drv, vs.data.get("link"))
        if lk and not isinstance(lk.get("anchored"), dict) and _same_frame(lk, mark.get("pose_before"), drv.charger_pose()):
            # Mapped again in the same frame: the link stands, and takes the new saved map and its rooms.
            st = hass.states.get(drv.map_camera() or "")
            attrs, _ = vi.plain_attrs(st.attributes) if st else ({}, False)
            lk["robot_map_id"], lk["robot_rooms"] = saved, vi.room_centres(attrs)
            mark["lined"] = True
            await vs.async_save()
            return
        await async_lineup(hass, vs, drv, compare=lk)
        mark["lined"] = True
    except (vr.RunRefused, vr.RobotError) as exc:
        if exc.code not in RETRY:
            mark["lined"] = True                 # said on the card: its line-up step stays the next thing
    except Exception:  # noqa: BLE001 — the card's step stays for a press
        _quiet_error("robot_lineup:after_mapping")
        mark["lined"] = True


def status_of(hass, vs: vi.VacuumStore, drv, setup: dict, lk: dict | None) -> dict | None:
    """driver.setup.lineup (no I/O): {state: "wait_saved" (no saved map yet) | "needed" (a saved map, no link from it,
    or the robot showing another map) | "suggested" (a line-up the owner confirms) | "linked" | "make_floor" (no
    floor has rooms: make one from the robot's map) | "no_rooms" (none has rooms, and every floor has a plan already),
    relink: a link there already, auto: {at, floor_id, score, inside} of an automatic line-up the card can undo,
    suggestion: {floor_id, score, inside, why, matches, outline_m, dock_m, rooms} for "suggested", floors: the floors
    the map can be made into for "make_floor" ([{id, name}]; the card asks which when there are more than one)}."""
    if not hasattr(drv, "saved_map_id"):
        return None
    saved = drv.saved_map_id() if setup.get("map") == "saved" else None
    mine = _mine(drv, lk)
    auto = mine.get("auto_linked") if mine and isinstance(mine.get("auto_linked"), dict) else None
    out: dict[str, Any] = {"state": "wait_saved", "relink": bool(lk), "suggestion": None, "floors": None,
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
    if mine and str(mine.get("robot_map_id") or "") == saved and not setup.get("map_differs"):
        out["state"] = "linked"
    elif not _floors_with_rooms(hass):
        empty = _empty_floors(hass)
        out["state"], out["floors"] = ("make_floor", empty) if empty else ("no_rooms", None)
    else:
        out["state"] = "needed"
    return out
