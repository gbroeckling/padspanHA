# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""A robot running Valetudo at its address: its rooms named from PadSpan's, split and joined first where the owner
chooses, as the Dreame family's are (robot_dreame.DreameDriver.name_plan and rename_segments; brief 2026-12-05 item 2;
the owner, 2026-11-29: "Make sure the add on is able to name rooms in the robovac memory … from existing mapping").

Valetudo (master of 2026-11-21, backend/lib/webserver/capabilityRouters):

    PUT /api/v2/robot/capabilities/MapSegmentEditCapability
        {"action": "split_segment", "segment_id": "1", "pA": {"x", "y"}, "pB": {"x", "y"}}   the map's centimetres
        {"action": "join_segments", "segment_a_id": "4", "segment_b_id": "5"}
    PUT /api/v2/robot/capabilities/MapSegmentRenameCapability  {"action": "rename_segment", "segment_id", "name"}

Each is offered and sent only where the robot's capability list has it (GET /api/v2/robot/capabilities): naming
needs MapSegmentRenameCapability, a split or a join MapSegmentEditCapability. Valetudo's own map editor edits a docked
robot only (frontend SegmentActions.tsx: "Editing segments requires the robot to be docked"), and so does this. A
refusal comes back as HTTP 500 with the robot's own sentence (CapabilityRouter.sendErrorResponse), put in a code here
(refused_as): two rooms that don't touch (Dreame's error 1, Viomi's "must be adjacent"), a split line whose ends don't
meet the room's walls (Dreame 5), a part too small (Dreame 6, Viomi), anything else map_edit_failed.

Its rooms are matched to PadSpan's by the floor they share (robot_names.plan, unchanged), from the map it sends
(robot_dreame.json_rooms reads that shape: each segment layer's pixels, in its centimetres, the link's units for format
"valetudo"). Each split and join is read back on its map before the next (as DreameDriver._edit). Valetudo drops a
room's name on a split or join and may number its rooms again (Valetudo #1635), so the names go last, and every room
no split or join touched is followed by its floor (follow), never by its old id. The rooms a split or join made are
named after the PadSpan room each lies in on the map read back.

Valetudo keeps no backup of the robot's map, so nothing is backed up or promised: the card says how to undo first
(a join undoes a split, a split a join, and a name can be changed back), in Valetudo's own editor. After PadSpan's own
edits the link's room_match (and robot_rooms, where it has them) hold the robot's rooms as they are now, each room it
named under the name sent (its map shows a new name a read or so later).

Every request is the REST driver's (vacuum_run.ValetudoRestDriver: plan_map, state, capabilities, edit_map).
"""

from __future__ import annotations

import asyncio
from typing import Any

from . import robot_names as rn
from . import vacuum_import as vi
from . import vacuum_run as vr
from .const import DATA_FABRIC, DOMAIN
from .quiet_errors import note as _quiet_error
from .robot_dreame import json_rooms
from .robot_presets import floor_rooms, link_floor

NAME_MAX = 23            # a room name sent at most this long: Roborock's limit in Valetudo (RoborockMapSegmentRename…)
EDIT_WAIT_S = 60.0       # a split or join shows on its map within this, or is said not to have
EDIT_POLL_S = 2.0        # its map read this often meanwhile
FOLLOW_SHARE = 0.8       # a room is the one on the new map holding this much of its floor or more

# The robot's own sentence for a refusal (Valetudo's capabilities for Dreame, Roborock, Viomi and Midea), by what it
# says, as a code the card words (views/robovac_works.js REFUSED_MORE); anything else is map_edit_failed.
SAID = (("adjacent", "not_adjacent"),
        ("connected with a wall", "split_not_at_wall"),
        ("too small", "split_too_small"))
WORDS = {
    "not_adjacent": "Those rooms don't touch on the robovac's map, so it can't merge them",
    "split_not_at_wall": "The robovac refused the split: both ends of the line have to meet the walls around that room",
    "split_too_small": "The robovac refused the split: one of the two parts would be too small",
    "map_edit_failed": "The robovac refused that change to its map",
}


def refused_as(exc: vr.RobotError) -> vr.RobotError:
    """A change the robot refused, as one of SAID's codes by its own sentence (exc.said, vacuum_run.robot_call); a
    robot not answering, or asking for its login, stays as it is."""
    if exc.code != "refused":
        return exc
    said = str(getattr(exc, "said", None) or "").lower()
    code = next((c for k, c in SAID if k in said), "map_edit_failed")
    return vr.RobotError(code, WORDS[code])


def linked(lk: Any) -> bool:
    """Its map imported from Valetudo (the link's units its centimetres) onto a floor."""
    return isinstance(lk, dict) and lk.get("format") == "valetudo" and link_floor(lk) is not None


def can_of(caps: list[str] | None) -> dict[str, bool] | None:
    """What its Valetudo can change on its map, from its capability list; None when that is not known."""
    if caps is None:
        return None
    edit = vr.EDIT_CAP in caps
    return {"split": edit, "join": edit, "rename": vr.RENAME_CAP in caps}


def _rooms_flat(hass) -> dict:
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    return fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}


def plan_of(vmap: dict, lk: dict, rooms_flat: dict, innermost: bool = False) -> list[dict]:
    """Each of its rooms with its answer (robot_names.plan: one, split, several, none), from its map's segment
    layers. Pure, for the executor; [] for a map with no rooms. innermost: positioning_innermost_room."""
    ids = {s["id"]: s["name"] for s in vr.segments_of(vmap)}
    got = json_rooms(vmap, ids, True) if ids else None
    if not got:
        return []
    return rn.plan(got[0], lk["to_m"], floor_rooms(rooms_flat, link_floor(lk)), got[1], innermost)


def _floors(vmap: dict) -> dict[str, set[tuple[int, int]]]:
    """Each of its rooms' floor, as its map's grid pixels."""
    out: dict[str, set[tuple[int, int]]] = {}
    for lay in vmap.get("layers") or [] if isinstance(vmap, dict) else []:
        md = lay.get("metaData") if isinstance(lay, dict) and isinstance(lay.get("metaData"), dict) else {}
        if lay.get("type") == "segment" and md.get("segmentId") not in (None, ""):
            out[str(md["segmentId"])[:40]] = set(vi._layer_pixels(lay))
    return out


def follow(floor: set, now: dict[str, set]) -> str | None:
    """The room on the map now that holds FOLLOW_SHARE of that floor or more, else None (split, or gone)."""
    if not floor:
        return None
    best = max(now.items(), key=lambda kv: (len(floor & kv[1]), kv[0]), default=None)
    return best[0] if best and len(floor & best[1]) >= FOLLOW_SHARE * len(floor) else None


def _split_line(lk: dict, rooms: dict, a: str, b: str) -> dict | None:
    """PadSpan's wall between rooms a and b (robot_names.wall_between) as Valetudo's pA and pB, in its centimetres,
    through the link turned round."""
    inv = vi.invert(lk.get("to_m"))
    wall = rn.wall_between(rooms[a], rooms[b]) if a in rooms and b in rooms and inv is not None else None
    if wall is None:
        return None
    (x1, y1), (x2, y2) = (vi._apply(inv, x, y) for x, y in wall)
    return {"pA": {"x": round(x1), "y": round(y1)}, "pB": {"x": round(x2), "y": round(y2)}}


async def name_plan(drv: vr.ValetudoRestDriver, lk: Any, vmap: Any) -> list[dict]:
    """Its rooms matched to PadSpan's on the map just read: [] without a link of its map, or on a map whose dock is not
    where it was linked (vacuum_run.map_check; the card says it moved)."""
    if not linked(lk) or not isinstance(vmap, dict) or vr.map_check(lk, vmap):
        return []
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    return await drv.hass.async_add_executor_job(plan_of, vmap, lk, _rooms_flat(drv.hass), innermost_on(drv.hass))


async def setup_block(drv: vr.ValetudoRestDriver, lk: Any, vmap: Any, moved: str | None) -> dict | None:
    """The status's setup for a robot running Valetudo at its address (ws_vacuum._robot_status: there is no driver
    block there): None unless its Valetudo can rename rooms, by its capability list as last read (no request: the
    Atlas card's read keeps it, at most once an hour, as the presets' can_rooms); else {can: {split, join, rename}},
    and on a read with the rooms (vmap: the map it read) its rooms matched to PadSpan's (names, [] while its map has
    moved: moved, the card's map check) and names_from ("map", None for none)."""
    can = can_of(drv._caps())
    if not can or not can["rename"]:
        return None
    out: dict[str, Any] = {"can": can}
    if vmap is not None:
        names = [] if moved else await name_plan(drv, lk, vmap)
        out["names"], out["names_from"] = names, "map" if names else None
    return out


async def _docked(drv: vr.ValetudoRestDriver) -> None:
    if (await drv.state()).get("status") != "docked":
        raise vr.RunRefused("robot_busy", "The robovac is busy: Valetudo changes its rooms only while it is docked")


async def _put(drv: vr.ValetudoRestDriver, path: str, body: dict) -> None:
    try:
        await drv.edit_map(path, body)
    except vr.RobotError as exc:
        raise refused_as(exc) from exc


async def _edited(drv: vr.ValetudoRestDriver, before: set[str], grew: int) -> dict:
    """Its map read until the change shows (its rooms other than before: one more for a split, one fewer for a
    join), then that map. Not shown within EDIT_WAIT_S: map_edit_unseen, and nothing more is sent."""
    waited = 0.0
    while True:
        vmap = await drv.plan_map()
        now = set(_floors(vmap))
        if now != before and len(now) == len(before) + grew:
            return vmap
        if waited >= EDIT_WAIT_S:
            drv.count("map_edit_unseen")
            raise vr.RunRefused("map_edit_unseen", "The robovac has not shown that change on its map: read its rooms "
                                                   "again in a minute, or make it in Valetudo")
        await asyncio.sleep(EDIT_POLL_S)
        waited += EDIT_POLL_S


def _changed() -> vr.RunRefused:
    return vr.RunRefused("rooms_changed", "The robovac's rooms no longer match as shown: read its rooms again")


async def rename_segments(drv: vr.ValetudoRestDriver, names: list[dict], *, splits=(), merges=()) -> None:
    """Name its rooms from PadSpan's, splitting and joining first where the owner chose to, all checked before anything
    is sent: its map imported from Valetudo (no_map); each change one its Valetudo has (not_supported); the robot
    docked (robot_busy, checked again before each change); its map with rooms (map_not_saved), the rooms asked still
    on it (segment_gone), its map still where it was linked (vacuum_run.MAP_REFUSED's codes), and each split and join
    still the match's (rooms_changed). Each split goes along PadSpan's wall between the room's two largest parts, each
    join two rooms at a time in an order where each touches what is joined so far, each read back on its map before
    the next (_edited). Then the names: each room asked for, followed by its floor; the rooms the splits and joins made,
    after the PadSpan room each lies in on the map now; each NAME_MAX long at most. A room asked for that can't be
    followed any more is not named, and said (rooms_changed) once the rest are. Counted: segment_split, segment_merged,
    segment_renamed, map_edit_unseen. The link's rooms are made the robot's rooms now after any change sent."""
    hass, lk = drv.hass, drv.vs.data.get("link")
    if not linked(lk):
        raise vr.RunRefused("no_map", "Import the robovac's map from Valetudo first")
    await drv.capabilities()
    can = can_of(drv._caps()) or {"split": False, "join": False, "rename": False}
    splits, merges = [str(i) for i in splits], [[str(i) for i in g] for g in merges]
    touched = set(splits) | {i for g in merges for i in g}
    named = {str(n["segment_id"]): str(n["name"]) for n in names if str(n["segment_id"]) not in touched}
    if (splits and not can["split"]) or (merges and not can["join"]) or (named and not can["rename"]):
        raise vr.RunRefused("not_supported", "The robovac's Valetudo can't make that change to its rooms")
    await _docked(drv)
    vmap = await drv.plan_map()
    floors = _floors(vmap)
    if not floors:
        raise vr.RunRefused("map_not_saved", "The robovac's map has no rooms yet, so they cannot be named: let it finish "
                                             "mapping on its dock")
    asked = [str(n.get("segment_id")) for n in names] + sorted(touched)
    if not asked or any(i not in floors for i in asked):
        raise vr.RunRefused("segment_gone", "That room is no longer on the robovac's map: read its rooms again")
    moved = vr.map_check(lk, vmap) or await vr.frame_moved(hass, lk, vmap)
    if moved:
        raise vr.RunRefused(moved, vr.MAP_REFUSED.get(moved, vr.MAP_AGAIN))
    rooms_flat = _rooms_flat(hass)
    lines: dict[str, dict | None] = {}
    if touched:
        plan = {e["segment_id"]: e for e in await hass.async_add_executor_job(plan_of, vmap, lk, rooms_flat)}
        here = floor_rooms(rooms_flat, link_floor(lk))
        lines = {i: _split_line(lk, here, *plan[i]["rooms"][:2]) for i in splits
                 if i in plan and plan[i]["case"] == "split" and plan[i]["wall"]}
        ok = len(lines) == len(splits) and all(lines.values()) and all(
            len(g) >= 2 and all(i in plan and plan[i]["case"] == "several" and plan[i]["merge"] for i in g)
            and set(g) == set(plan[g[0]]["group"]) for g in merges)
        if not ok:
            raise _changed()
        merges = [plan[g[0]]["merge_order"] for g in merges]       # each joined with rooms it touches
    left = {i: px for i, px in floors.items() if i not in touched}  # the rooms no split or join touches
    sent, told = False, {}                                          # told: each name sent, by its room
    try:
        for i in splits:
            await _docked(drv)
            now = _floors(vmap)
            sid = follow(floors[i], now)
            if sid is None:
                raise _changed()
            await _put(drv, vr.EDIT_PATH, {"action": "split_segment", "segment_id": sid, **lines[i]})
            sent = True
            vmap = await _edited(drv, set(now), 1)
            drv.count("segment_split")
        for g in merges:
            keep = set(floors[g[0]])
            for other in g[1:]:
                await _docked(drv)
                now = _floors(vmap)
                a, b = follow(keep, now), follow(floors[other], now)
                if a is None or b is None or a == b:
                    raise _changed()
                await _put(drv, vr.EDIT_PATH, {"action": "join_segments", "segment_a_id": a, "segment_b_id": b})
                sent = True
                vmap = await _edited(drv, set(now), -1)
                drv.count("segment_merged")
                keep |= floors[other]
        now = _floors(vmap)
        where = {i: follow(px, now) for i, px in left.items()}
        out = {where[i]: name for i, name in named.items() if where.get(i)}
        lost = [i for i in named if not where.get(i)]
        fresh = set(now) - {v for v in where.values() if v}
        if fresh and can["rename"]:
            again = {e["segment_id"]: e for e in await hass.async_add_executor_job(plan_of, vmap, lk, rooms_flat)}
            for i in sorted(fresh, key=lambda k: (len(k), k)):
                e = again.get(i)
                if e and e["case"] in ("one", "several") and e["room"]:
                    n, name = 2, e["room"]
                    while name in out.values():
                        name, n = f"{e['room']} {n}", n + 1
                    out[i] = name
        if out:
            await _docked(drv)
        for sid, name in out.items():
            name = name.strip()[:NAME_MAX]
            await _put(drv, vr.RENAME_PATH, {"action": "rename_segment", "segment_id": sid, "name": name})
            sent, told[sid] = True, name
            drv.count("segment_renamed")
        if lost:
            raise _changed()
    finally:
        if sent:
            await _refresh_link(drv, lk, rooms_flat, told)


async def _refresh_link(drv: vr.ValetudoRestDriver, lk: dict, rooms_flat: dict, told: dict[str, str]) -> None:
    """After PadSpan's own changes, the link's rooms are the robot's rooms now: room_match each of them with the
    PadSpan room it lies in (robot_names.plan's room; "" for none) under the name its map gives it now, or for a room
    named here the name sent (told: Valetudo's renameSegment asks for a new map without waiting for it, so the map read
    now mostly has the old names), and robot_rooms each one's middle, where the link keeps them. Its map read once
    more; one that can't be read leaves them as they were (the matches go by name meanwhile:
    robot_presets.segment_rooms)."""
    try:
        vmap = await drv.plan_map()
        segs = vr.segments_of(vmap)
        if isinstance(lk.get("room_match"), list):
            room = {e["segment_id"]: e["room"] for e in await drv.hass.async_add_executor_job(plan_of, vmap, lk, rooms_flat)}
            lk["room_match"] = [{"segment_id": s["id"], "robot_name": told.get(s["id"]) or s["name"],
                                 "room": room.get(s["id"], "")} for s in segs]
        if isinstance(lk.get("robot_rooms"), dict):
            ps = float(vmap.get("pixelSize") or 5)
            lk["robot_rooms"] = {k: [round((sum(x for x, _ in px) / len(px) + 0.5) * ps, 1),
                                     round((sum(y for _, y in px) / len(px) + 0.5) * ps, 1)]
                                 for k, px in _floors(vmap).items() if px}
        await drv.vs.async_save()
    except Exception:  # noqa: BLE001 — run from a finally: never hides what the robot answered to the change itself
        _quiet_error("robot_valetudo_names:refresh")

