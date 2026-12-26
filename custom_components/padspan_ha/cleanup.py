# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The Cleanup card's side in Home Assistant: suspected bad points in the old fabric and the receivers worked out in
the background (radio_check.py), and the owner's careful changes to them (the owner, 2026-12-11: "If one calibration the
existed before comes up very bad 4 times add it to a list called cleanup, and add a button that allows a review of
suspected bad points in old fabric", "This needs to be done on a seperate card and very carefully. Put safeguards in
place", "Put that card in both locations", and the radio check "in the background").

The check (async_check): calibration's points, the receivers' places, the rooms and walls, the robot's spots (its
room runs' points and kept stops, the Beacon program's readings) into radio_check.check, then vacuum_findings
cleanup_points with the receivers it doubts as suspects (radio first: a point is never blamed for a radio). A receiver
is listed only when two of the three tests agree or one is very strong; one that a single test doubts is never shown
anywhere, and only keeps points from being blamed. Off the event loop; kept until any of its inputs changes; worked out
again after every clean (schedule) and when the card asks.

The safeguards, each the owner's to press, one point or receiver at a time (ws_cleanup.py, admins only):
  - nothing happens by itself; Keep it (a point) and It's placed right (a receiver) take it off the list until new
    evidence (CLEANUP_STRIKES more strikes; a different verdict);
  - async_preview: exactly what the change does and its before/after, the change tried in memory: what live positions
    would do over the whole house (fabric_judge.py, the one test everything here is judged by), and how many of the
    robot's readings near the point the fingerprint match places within RIGHT_M; "worse" when either is;
  - a backup before every change (calibration, or the map for a receiver); no backup, no change;
  - a portable beacon's stay at one spot is one row and one change, however many points it left there;
  - an Undo for each change, putting the points back exactly as they were (its weight, its place, the whole point, or a
    receiver's readings set aside), kept for the last UNDO_KEPT changes;
  - a point the owner placed by hand says so, and the card asks twice.
"What the robot found" and Find mistakes show this same list of receivers and points (one_check), never one of their own.
State in the vacuum store (robot 1's): "cleanup": {"dismissed": {row id: strikes}, "radios_ok": {source: kind},
"undo": [...], "aside": {source: {"before", "readings"}}}.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import statistics
import time
from typing import Any

from .calibration_store import is_lidar_walk_point, is_owner_point, is_robot_point
from .const import DATA_CALIBRATION, DATA_FABRIC, DATA_MODEL, DOMAIN
from .quiet_errors import note as _quiet_error

DATA_KEPT = "cleanup_kept"              # hass.data[DOMAIN]: (the inputs' key, the result)
ACTIONS = ("keep", "less", "move", "delete")
RADIO_ACTIONS = ("move", "aside", "right")
UNDO_KEPT = 20
RIGHT_M = 1.5                           # "placed right" in the before/after check
NEAR_M = 5.0                            # the robot's readings this near a point are the check's
CHECK_MAX = 40                          # at most this many readings in one check
LESS = 0.5                              # Count it less: its weight halved...
LESS_MIN = 0.1                          # ...never below calibration's own floor
LIDAR_WALK = "lidar_walk"               # a row that is a LiDAR walk (lidar_walk.walks_of): the owner's to remove


class CleanupRefused(Exception):
    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code


def _vs(hass):
    from . import vacuum_import as vi  # noqa: PLC0415
    return hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM)


def state(vs) -> dict:
    st = vs.data.setdefault("cleanup", {}) if vs is not None else {}
    for k, v in (("dismissed", {}), ("radios_ok", {}), ("undo", []), ("aside", {})):
        if not isinstance(st.get(k), type(v)):
            st[k] = v
    return st


async def _inputs(hass, vs) -> dict:
    from . import robot_beacon_store as BS  # noqa: PLC0415
    from . import vacuum_findings as vf  # noqa: PLC0415
    from . import vacuum_use as vu  # noqa: PLC0415
    from .robot_beacon import clean_owners  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    cal, mdl, fab = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL), dom.get(DATA_FABRIC)
    if cal is None or mdl is None:
        raise CleanupRefused("not_ready", "PadSpan is still loading")
    points = cal.list_points()
    # The robot's spots: its calibration points and its room runs' kept stops, and below the Beacon program's readings
    # that are not calibration points (vacuum_findings.readings_beside): each spot once.
    runs = [p for p in points if is_robot_point(p.get("label"))]
    runs += vu.stops_as_points((vs.data.get("runs") or []) if vs is not None else [], {str(p.get("id")) for p in points}, points)
    try:
        records = await (await BS.store_for(hass)).async_records()
    except Exception:  # noqa: BLE001 — no Beacon records: the room runs' alone
        _quiet_error("cleanup:records")
        records = []
    # "program": every one of them, for the receiver check, which reads the pauses as a test of their own.
    program = vf.beacon_points(records)
    from .fabric_refresh import innermost_on  # noqa: PLC0415
    return {"points": points, "positions": mdl.scanner_positions_m() or {}, "rooms": dict(fab.rooms_flat() or {}) if fab else {},
            "walls": mdl.rf_barriers_m() or [], "runs": runs, "pauses": vf.readings_beside(points, program),
            "program": program, "cleans": frozenset(c["id"] for c in clean_owners(hass)),
            "innermost": innermost_on(hass),      # rooms named as live positions name them
            # The walls' proven correction (positioning_wall_materials), which spatial_site adds to the walls judged.
            "wall_fix": getattr(dom.get("presence_coordinator"), "_wall_fix", None)}


def _key(inp: dict, st: dict) -> str:
    """What the check depends on, as one hash: the points (a pinned beacon's copies of one spot don't count each), the
    receivers' places, the walls and their learnt correction, the robot's spots, the owner's answers, the room rule."""
    from .fabric_refresh import points_hash  # noqa: PLC0415
    h = hashlib.sha1(points_hash(inp["points"]).encode())
    h.update(json.dumps([inp["positions"], inp["walls"], [(s.get("id"), s.get("x_m"), s.get("y_m")) for s in inp["runs"] + inp["program"]],
                         st.get("dismissed"), st.get("radios_ok"), inp["innermost"], inp.get("wall_fix")],
                        sort_keys=True, default=str).encode())
    return h.hexdigest()[:16]


def _work(inp: dict, dismissed: dict, radios_ok: dict, site: Any, kind: str, excluded: frozenset) -> dict:
    from . import radio_check as rc  # noqa: PLC0415
    from . import vacuum_findings as vf  # noqa: PLC0415
    radios = rc.check(inp["points"], inp["positions"], inp["rooms"], inp["runs"], inp["program"], site, kind=kind,
                      excluded=excluded, cleans=inp["cleans"], innermost=inp["innermost"])
    named = radios["radios"]
    # A receiver the owner said is placed right is no suspect, and is not listed while its verdict stays the same.
    shown = [r for r in named if radios_ok.get(r["source"]) != r["kind"]]
    suspects = {r["source"] for r in shown} | (set(radios.get("doubted") or ()) - set(radios_ok))
    from .calibration_store import receiver_at  # noqa: PLC0415
    ats = {str(s): a for s, p in (inp["positions"] or {}).items() if (a := receiver_at(p)) is not None}
    pts = vf.cleanup_points(inp["points"], inp["runs"] + inp["pauses"], suspects, dismissed, ats=ats)
    for r in shown:
        r["explains"] = pts["by_radio"].get(r["source"], 0)
    return {"radios": shown, "points": pts["points"], "spots": radios["spots"], "ts": time.time(),
            "one_test": len(set(radios.get("doubted") or ()) - {r["source"] for r in named})}


def _count(hass, out: dict) -> None:
    """What the receivers' check says, for the opt-in report, once a day each."""
    from .vacuum_import import count_event_daily  # noqa: PLC0415
    if any(len(r["agree"]) > 1 for r in out["radios"]):
        count_event_daily(hass, "radio_check:named_two")
    if any(len(r["agree"]) == 1 for r in out["radios"]):
        count_event_daily(hass, "radio_check:named_strong")
    if out["one_test"]:
        count_event_daily(hass, "radio_check:one_test")


async def async_check(hass, force: bool = False) -> dict:
    """The card's list: {"radios", "points", "spots", "ts", "undo": the last changes, newest first}. Worked out off
    the event loop, kept until an input changes."""
    vs = _vs(hass)
    st = state(vs)
    inp = await _inputs(hass, vs)
    key = _key(inp, st)
    dom = hass.data.setdefault(DOMAIN, {})
    kept = dom.get(DATA_KEPT)
    if force or not kept or kept[0] != key:
        out = await hass.async_add_executor_job(_work, inp, dict(st["dismissed"]), dict(st["radios_ok"]), *_site(hass, inp))
        dom[DATA_KEPT] = (key, out)
        _count(hass, out)
    else:
        out = kept[1]
    from .lidar_walk import walks_of  # noqa: PLC0415
    return {**out, "walks": walks_of(inp["points"]),
            "undo": [{k: u.get(k) for k in ("id", "at", "kind", "action", "label", "n", "source", "done", "walk")}
                     for u in reversed(st["undo"])][:UNDO_KEPT]}


def points_listed(hass) -> int:
    """How many suspected points the last check found, its receivers aside: 0 before a check, or where the card can
    change nothing (no Robot vacuum add-on). Works nothing out (the Overview's location line, location_truth_store.py)."""
    from . import vacuum_import as vi  # noqa: PLC0415
    kept = hass.data.get(DOMAIN, {}).get(DATA_KEPT)
    return len(kept[1].get("points") or []) if kept and vi.licensed(hass) else 0


def _site(hass, inp: dict) -> tuple[Any, str, frozenset]:
    """(the solver's inputs, the kind of radio model in use, the receivers left out), for what is judged by live
    positions; no site without a running coordinator. The site as live positions are solved: with what they use of
    the drawn house's shape (house_shape.py), so Cleanup and the Radio check judge with what runs."""
    from . import fabric_refresh as fr  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    coord, cal = dom.get("presence_coordinator"), dom.get(DATA_CALIBRATION)
    if not hasattr(coord, "spatial_site"):
        return None, "visits", frozenset()
    return coord.spatial_site(list(inp["positions"]), walls=inp["walls"], shaped=True), fr.in_use(cal), cal.excluded_sources()


def schedule(hass) -> None:
    """After a clean: the check worked out again in the background, so the card has it when opened."""
    async def _go():
        try:
            await async_check(hass, force=True)
        except Exception:  # noqa: BLE001 — the card works it out when opened
            _quiet_error("cleanup:schedule")
    try:
        hass.async_create_task(_go())
    except Exception:  # noqa: BLE001
        _quiet_error("cleanup:schedule_task")


def _find(out: dict, pid: str, action: str | None = None) -> dict:
    """A listed row: a suspected point, or a LiDAR walk (lidar_walk.walks_of), which only Delete it takes."""
    p = next((x for x in [*(out.get("points") or []), *(out.get("walks") or [])] if x["id"] == pid), None)
    if p is None:
        raise CleanupRefused("not_listed", "That point is no longer on the Cleanup list")
    if action is not None and p.get("kind") == LIDAR_WALK and action != "delete":
        raise CleanupRefused("bad_action", "Unknown change")
    return p


def _changed(points: list[dict], action: str, row: dict) -> list[dict]:
    """The row's points as the change would leave them ([]: deleted)."""
    if action == "delete":
        return []
    to = row.get("to")
    if action == "move" and not to:
        raise CleanupRefused("no_place", "The robovac's readings give this point no place on its floor to move to")
    out = []
    for p in points:
        q = dict(p)
        if action == "less":
            q["weight"] = max(LESS_MIN, float(p.get("weight") or 1.0) * LESS)
        else:
            q["x_m"], q["y_m"] = float(to["x_m"]), float(to["y_m"])
        out.append(q)
    return out


def _members(points: list[dict], row: dict) -> list[dict]:
    ids = set(row.get("ids") or [row["id"]])
    got = [p for p in points if str(p.get("id")) in ids]
    if not got:
        raise CleanupRefused("not_listed", "That point is no longer in calibration")
    return got


def _judged(hass, inp: dict, points: list[dict], leave: set[str], moved: dict | None = None):
    """What live positions would do with a change, as a function for the executor: fabric_judge.compared() of the house
    as it is and as it would be, with the radio model positions use now. None without a running coordinator."""
    from . import fabric_judge as fj  # noqa: PLC0415
    site, kind, excluded = _site(hass, inp)
    if site is None:
        return lambda: None
    rooms = fj.rooms(inp["rooms"], inp["innermost"])

    def work():
        kw = {"readings": inp["pauses"], "kinds": (kind,), "excluded": excluded, "leave": leave}
        before = fj.judge(inp["points"], site, rooms, **kw)
        return fj.compared(before, fj.judge(points, fj.moved_receivers(site, moved) if moved else site, rooms, **kw), kind)
    return work


def _placed_right(cal, spots: list[dict], points: list[dict]) -> tuple[int, float | None]:
    """How many of these robot readings PadSpan's fingerprint match places within RIGHT_M with these points, and the
    median error."""
    errs = []
    for s in spots:
        q = {str(r.get("source")): float(r.get("mean_rssi")) for r in s.get("scanner_readings") or []
             if isinstance(r, dict) and r.get("source") and isinstance(r.get("mean_rssi"), (int, float))}
        if len(q) < 3:
            continue
        try:
            got = cal.knn_locate(q, points=points)
        except Exception:  # noqa: BLE001 — a reading that can't be placed is left out of the check
            _quiet_error("cleanup:knn")
            got = None
        if not got or not isinstance(got.get("x_m"), (int, float)):
            continue
        same = str(got.get("floor_id") or s.get("floor_id") or "") == str(s.get("floor_id") or "")
        errs.append(math.dist((got["x_m"], got["y_m"]), (s["x_m"], s["y_m"])) if same else math.inf)
    right = sum(1 for e in errs if e <= RIGHT_M)
    fin = [e for e in errs if math.isfinite(e)]
    return right, (round(statistics.median(fin), 2) if fin else None)


async def async_preview(hass, pid: str, action: str) -> dict:
    """What a change to a listed row does, before anything is written: {"action", "point", "n" (its points), "to",
    "owner", "live" (fabric_judge.compared), "checked", "before": {"right", "median_m"}, "after": {...}, "worse"}."""
    if action not in ("less", "move", "delete"):
        raise CleanupRefused("bad_action", "Unknown change")
    out = await async_check(hass)
    row = _find(out, pid, action)
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    inp = await _inputs(hass, _vs(hass))
    points = _members(inp["points"], row)
    changed = _changed(points, action, row)
    near = [s for s in inp["runs"] + inp["pauses"] if str(s.get("floor_id") or "") == row["floor_id"]
            and math.dist((s["x_m"], s["y_m"]), (row["x_m"], row["y_m"])) <= NEAR_M]
    for sp in row.get("spots") or []:                      # and the spots that struck it, wherever they are
        near += [s for s in inp["runs"] + inp["pauses"] if s.get("floor_id") == sp["floor_id"]
                 and math.dist((s["x_m"], s["y_m"]), (sp["x_m"], sp["y_m"])) <= 0.3]
    spots = list({id(s): s for s in near}.values())[:CHECK_MAX]
    ids = {str(p.get("id")) for p in points}
    after_pts = [p for p in inp["points"] if str(p.get("id")) not in ids] + changed
    live = _judged(hass, inp, after_pts, ids)

    def _both():
        # Matched as the live match is (CalibrationStore.match_view), before and after.
        return (_placed_right(cal, spots, cal.match_view(inp["points"])), _placed_right(cal, spots, cal.match_view(after_pts)),
                live())
    (b_right, b_med), (a_right, a_med), lv = await hass.async_add_executor_job(_both)
    return {"action": action, "point": {k: row.get(k) for k in ("id", "label", "room", "floor_id", "x_m", "y_m", "weight", "collected_at")},
            "n": len(points), "to": ({"x_m": changed[0]["x_m"], "y_m": changed[0]["y_m"]} if action == "move" else None),
            "weight_to": (changed[0]["weight"] if action == "less" else None),
            # Placed by hand: the owner's own, but not a LiDAR walk's (where the phone's AR session was).
            "owner": any(is_owner_point(p.get("label")) and not is_lidar_walk_point(p) for p in points), "live": lv,
            "checked": len(spots), "before": {"right": b_right, "median_m": b_med},
            "after": {"right": a_right, "median_m": a_med}, "worse": a_right < b_right or bool(lv and lv["worse"])}


async def async_radio_preview(hass, source: str) -> dict:
    """What moving a listed receiver to where its signal fits does to live positions: {"source", "to", "live", "worse"}."""
    out = await async_check(hass)
    r = next((x for x in out.get("radios") or [] if x["source"] == source), None)
    if r is None:
        raise CleanupRefused("not_listed", "That receiver is no longer on the Cleanup list")
    to = r.get("found")
    if not to or not isinstance(to.get("x_m"), (int, float)):
        raise CleanupRefused("no_place", "The robovac's readings give this receiver no place to move to")
    inp = await _inputs(hass, _vs(hass))
    lv = await hass.async_add_executor_job(_judged(hass, inp, inp["points"], set(), {source: to}))
    return {"source": source, "to": to, "live": lv, "worse": bool(lv and lv["worse"])}


async def _backup(hass, note: str, keys: list[str]) -> str | None:
    from .ws_backup import _auto_backup  # noqa: PLC0415
    return await _auto_backup(hass, note, keys, slot="cleanup", slot_keep=5)


async def async_act(hass, pid: str, action: str, gate=None) -> dict:
    """The owner's change to one listed point (after the card's preview and confirm): keep, less, move or delete,
    each after a calibration backup, each with its Undo. gate(): the Robot vacuum add-on's (ws_cleanup), asked for a
    change to a suspected point (its evidence is the robot's), never for keep or a LiDAR walk's removal (the owner's
    own walk): told by the listed row's kind."""
    from .const import CALIBRATION_STORE_KEY  # noqa: PLC0415
    from . import vacuum_import as vi  # noqa: PLC0415
    if action not in ACTIONS:
        raise CleanupRefused("bad_action", "Unknown change")
    vs = _vs(hass)
    st = state(vs)
    out = await async_check(hass)
    row = _find(out, pid, action)
    walk = row.get("kind") == LIDAR_WALK
    if gate is not None and action != "keep" and not walk:
        gate()
    if action == "keep":
        uid = _answered(st, {"kind": "point", "action": "keep", "row": pid, "label": row.get("label") or "",
                             "was": st["dismissed"].get(pid)})
        st["dismissed"][pid] = int(row["strikes"])
        await vs.async_save()
        vi.count_event(hass, "robot_cleanup:point_kept")
        hass.data.get(DOMAIN, {}).pop(DATA_KEPT, None)
        return {"done": "keep", "undo": uid}
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    snaps = copy.deepcopy(_members(cal.list_points(), row))
    changed = _changed(snaps, action, row)
    if not await _backup(hass, "Before a point was changed on the Cleanup card", [CALIBRATION_STORE_KEY]):
        raise CleanupRefused("backup_failed", "Calibration could not be backed up, so nothing was changed")
    if action == "less":
        await cal.async_set_weights({str(p["id"]): p["weight"] for p in changed})
        vi.count_event(hass, "robot_cleanup:point_less")
    elif action == "move":
        await cal.async_move_points({str(p["id"]): (p["x_m"], p["y_m"]) for p in changed})
        vi.count_event(hass, "robot_cleanup:point_moved")
    else:
        await cal.async_delete_points({str(p["id"]) for p in snaps})
        if not walk:
            vi.count_event(hass, "robot_cleanup:point_deleted")
        else:
            vi.count_event(hass, "robot_cleanup:walk_removed")     # a LiDAR walk (telemetry.IPHONE_APP_EVENTS)
    uid = f"cu_{os.urandom(4).hex()}"
    st["undo"].append({"id": uid, "at": time.time(), "kind": "point", "action": action, "label": row.get("label") or "",
                       "n": len(snaps), "points": snaps, "done": False, **({"walk": True} if walk else {})})
    st["undo"] = st["undo"][-UNDO_KEPT:]
    await vs.async_save()
    hass.data.get(DOMAIN, {}).pop(DATA_KEPT, None)
    return {"done": action, "undo": uid}


def _answered(st: dict, entry: dict) -> str:
    """An answer that only takes a row off the list (Keep it, It's placed right) is the owner's change like any
    other: listed under "Your changes" with its Undo, which puts the row back as it was answered before."""
    uid = f"cu_{os.urandom(4).hex()}"
    st["undo"].append({"id": uid, "at": time.time(), "done": False, **entry})
    st["undo"] = st["undo"][-UNDO_KEPT:]
    return uid


async def async_radio_act(hass, source: str, action: str) -> dict:
    """The owner's change for one listed receiver: move it where it fits (after a map backup), set its readings from
    before the change aside (after a calibration backup; kept, put back by Undo), or it's placed right."""
    from .const import CALIBRATION_STORE_KEY, FABRIC_STORE_KEY  # noqa: PLC0415
    from . import vacuum_import as vi  # noqa: PLC0415
    if action not in RADIO_ACTIONS:
        raise CleanupRefused("bad_action", "Unknown change")
    vs = _vs(hass)
    st = state(vs)
    out = await async_check(hass)
    r = next((x for x in out.get("radios") or [] if x["source"] == source), None)
    if r is None:
        raise CleanupRefused("not_listed", "That receiver is no longer on the Cleanup list")
    dom = hass.data.get(DOMAIN, {})
    uid = f"cu_{os.urandom(4).hex()}"
    if action == "right":
        uid = _answered(st, {"kind": "radio", "action": "right", "source": source, "label": r.get("name") or source,
                             "was": st["radios_ok"].get(source)})
        st["radios_ok"][source] = r["kind"]
        await vs.async_save()
        vi.count_event(hass, "robot_cleanup:radio_right")
        dom.pop(DATA_KEPT, None)
        return {"done": "right", "undo": uid}
    if action == "move":
        to = r.get("found")
        if not to or not isinstance(to.get("x_m"), (int, float)):
            raise CleanupRefused("no_place", "The robovac's readings give this receiver no place to move to")
        mdl = dom.get(DATA_MODEL)
        was = dict((mdl.scanner_positions_m() or {}).get(source) or {})
        if not await _backup(hass, "Before a receiver was moved on the Cleanup card", [FABRIC_STORE_KEY]):
            raise CleanupRefused("backup_failed", "The map could not be backed up, so nothing was changed")
        await mdl.async_set_scanner_position_m(source, to["x_m"], to["y_m"], was.get("z_m", 2.4), to.get("floor_id") or was.get("floor_id"),
                                              was.get("map_id"))
        st["undo"].append({"id": uid, "at": time.time(), "kind": "radio", "action": "move", "source": source,
                           "label": r.get("name") or source, "from": was, "done": False})
        vi.count_event(hass, "robot_cleanup:radio_moved")
    else:
        since = r.get("since") or {}
        before = since.get("before")
        if not before:
            raise CleanupRefused("no_date", "This receiver has no date its readings changed from")
        cal = dom.get(DATA_CALIBRATION)
        if not await _backup(hass, "Before a receiver's older readings were set aside on the Cleanup card", [CALIBRATION_STORE_KEY]):
            raise CleanupRefused("backup_failed", "Calibration could not be backed up, so nothing was changed")
        put = await cal.async_set_aside(source, before)
        kept = st["aside"].setdefault(source, {"before": before, "readings": {}})
        kept["readings"].update(put)
        st["undo"].append({"id": uid, "at": time.time(), "kind": "radio", "action": "aside", "source": source,
                           "label": r.get("name") or source, "readings": put, "done": False})
        vi.count_event(hass, "robot_cleanup:radio_aside")
    st["undo"] = st["undo"][-UNDO_KEPT:]
    await vs.async_save()
    dom.pop(DATA_KEPT, None)
    return {"done": action, "undo": uid}


async def async_undo(hass, uid: str) -> dict:
    """One change put back exactly: a point's weight or place, a deleted point whole, a receiver's place, readings set
    aside. Never twice."""
    from . import vacuum_import as vi  # noqa: PLC0415
    vs = _vs(hass)
    st = state(vs)
    u = next((x for x in st["undo"] if x.get("id") == uid), None)
    if u is None:
        raise CleanupRefused("not_found", "That change is no longer in the list")
    if u.get("done"):
        raise CleanupRefused("undone", "That change was undone already")
    dom = hass.data.get(DOMAIN, {})
    cal, mdl = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL)
    if u["action"] in ("keep", "right"):        # an answer: the row is back on the list (or as answered before it)
        answers, key = (st["dismissed"], u.get("row")) if u["action"] == "keep" else (st["radios_ok"], u.get("source"))
        if u.get("was") is None:
            answers.pop(key, None)
        else:
            answers[key] = u["was"]
    elif u["kind"] == "point":
        was_pts = u["points"]
        here = {str(x.get("id")) for x in cal.list_points()}
        still = [p for p in was_pts if str(p.get("id")) in here]
        if u["action"] == "delete":
            if not await cal.async_restore_points(was_pts):
                raise CleanupRefused("not_found", "That point is back already")
        elif not still:
            raise CleanupRefused("not_found", "That point is no longer in calibration")
        elif u["action"] == "less":
            await cal.async_set_weights({str(p["id"]): float(p.get("weight") or 1.0) for p in still})
        else:
            await cal.async_move_points({str(p["id"]): (float(p["x_m"]), float(p["y_m"])) for p in still})
    elif u["action"] == "move":
        was = u.get("from") or {}
        if not isinstance(was.get("x_m"), (int, float)):
            raise CleanupRefused("not_found", "That receiver had no place before")
        await mdl.async_set_scanner_position_m(u["source"], was["x_m"], was["y_m"], was.get("z_m", 2.4), was.get("floor_id"),
                                              was.get("map_id"))
    else:
        await cal.async_put_back(u.get("readings") or {})
        kept = st["aside"].get(u["source"]) or {}
        for pid in (u.get("readings") or {}):
            (kept.get("readings") or {}).pop(pid, None)
        if not kept.get("readings"):
            st["aside"].pop(u["source"], None)
    u["done"] = True
    await vs.async_save()
    dom.pop(DATA_KEPT, None)
    vi.count_event(hass, "robot_cleanup:undone")
    return {"done": "undone"}


# ── one check, every card ─────────────────────────────────────────────────────

async def one_check(hass, vs, found: dict) -> dict:
    """The robot card's "What the robot found" and Find mistakes with this list's receivers and suspected points in
    place of their own (the owner, 2026-12-11: one check, both cards: they named different receivers). found:
    vacuum_findings' answer. A receiver or point answered here (placed right, Keep it) is off every card."""
    out = await async_check(hass)
    radios = [_as_finding(r) for r in out["radios"]]
    named = {r["source"] for r in out["radios"]}
    was = [f for f in found.get("findings") or [] if f["source"] not in named]
    got = {**found, "findings": [f for f in radios if f["kind"] != "changed"],
           "fine": sorted([f for f in found.get("fine") or [] if f.get("source") not in named]
                          + [{"source": f["source"], "name": f.get("name") or f["source"], "spots": f.get("spots")} for f in was],
                          key=lambda f: str(f.get("name") or ""))}
    if found.get("found") is None:
        return got
    rest = [f for f in found["found"] if f["group"] != "placement" and f["kind"] != "cal_pull"
            and not (f["group"] == "operation" and f.get("source") in named)]
    points = [{"id": f"cu_{p['id']}", "kind": "cal_pull", "group": "calibration", "floor_id": p["floor_id"],
               "at": {"x_m": p["x_m"], "y_m": p["y_m"]}, "label_room": p["room"], "label": p["label"], "points": p["ids"],
               "confidence": "medium", "evidence": {"points": len(p["ids"]), "spots": p["strikes"], "away_m": p["away_m"],
                                                    "other_floor": p["other_floor"]}} for p in out["points"]]
    return {**got, "found": radios + rest + points}


def _as_finding(r: dict) -> dict:
    """A receiver of the check in the cards' own shape (vacuum_findings.find_mistakes)."""
    by = [k for k in ("fits", "pauses") if k in (r.get("agree") or ())]       # the numbers of a test that said so
    test = (r.get("tests") or {}).get(by[0]) or {} if by else {}
    return {**{k: test.get(k) for k in ("spots", "rms_before", "rms_after", "strong", "strongest_dbm")}, "source": r["source"],
            "name": r["name"], "id": f"cu_{r['source']}", "group": "placement",
            "kind": {"misplaced": "moved"}.get(r["kind"], r["kind"]), "placed": r.get("placed") or {}, "found": r.get("found") or {},
            "since": r.get("since"), "confidence": "high" if len(r.get("agree") or ()) >= 2 else "medium"}
