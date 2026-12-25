# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Keeping the location fabric in step with itself: the one place that makes the radio model again.

The owner, 2026-12-11: "Make sure we are not patching everywhere, and that we have a cohesive strategy around enhancing
the location fabric". Live positions are solved with the receivers' places and the radio model made from them and the
calibration points. The model was only made when somebody pressed Recalculate or opened Health, so the robot's points,
Apply to earlier runs, Cleanup's changes and a moved receiver changed the points and not the positions: on the owner's
house it was 18 days old.

Nothing that changes calibration, a receiver or a wall calls anything here. watch() looks, once per LOOK_S from the
coordinator's poll, at what the model is made from (signature: every point's place and weight, the receivers' places,
the walls, the receivers left out), and when that has changed and then stood still for SETTLE_S it makes the model
again: every kind judged by the one test (fabric_judge.py, in the executor), the best kept only if it is clearly
better than the kind in use, else the same kind made again. So any new way to change the fabric is covered without
being told. A pinned beacon's own points every ten minutes are copies of one spot: only their number passing COPY_STEPS
makes the model again.

With positioning_floor_choice on the same run also asks what this house should weigh a floor by
(floor_choice.judge): "floors", beside the rest. Off, that is neither worked out nor kept. The same for the floors
charged only where they are, the rooms' raises and devices' heights, and the stairs as the way between floors
(house_shape.py: "floor_loss", "heights", "stairs", each only while its choice is on, "shape" what they were worked
out from). The radio model and the floor choice made with the ones the test chose are kept apart, "shaped": {"rx",
"level", "house", "floors"}: "rx", "level", "house" and "floors" stay the ones made and judged without them, so a choice
switched off, or an older PadSpan reading the store, finds what goes with the site it solves with (CalibrationStore
path_loss_by_source(shaped), house_shape.floors_answer). A choice switched off makes the model again, as any other
change of what it came from. With positioning_wall_materials on it first asks whether a correction per class of wall
places this house better (materials.judge, on spots held out of it): "materials". Where it does, the corrected walls
are the ones every kind is judged and the model is made with (the house's shape judged on top of them), as live
positions then use them. Off, the walls are as drawn and nothing is kept. With positioning_innermost_room on, a spot's
room is the smallest outline holding it, as live positions name it.
With positioning_room_connections on it also asks whether the rooms' connections (room_graph.judge) make the room vote
better than its 8 m rule: "connections", with the links' signature it judged (and the house's outdoor rooms, while
positioning_outdoor_rooms is on: the vote's outdoor rule decides a move into or out of them); links or outdoor rooms
changed since are asked about again. A house with no calibration spots runs too while that is on, for its robovac's
spots: the radio model there stays as it was (too few), the walls' correction, the house's shape and the floor choice
are not judged, and only the connections are.

What is in use is kept in the calibration store beside the points it came from, "radio": {"kind", "sig", "made",
"since", "visits", "scores", "before"} and, for the visits kinds, "rx", "level" and "house". It is worked out from the
points and never instead of them: no point is changed here. "since" is when the guesses last changed for good (another
kind, a receiver or a wall moved, or an offset or slope by SHIFT_DB or SHIFT_N): the robot's room corrections
(robot_tighten.py) are learnt only from readings after it, as one learnt before would push the same way twice.

Houses with too few spots to test (fabric_judge.deciding) keep exactly what they had.
"""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any

from . import fabric_judge as fj
from . import floor_choice as fc
from . import house_shape as hs
from . import materials as mat
from . import radio_model as rm
from . import room_graph as rg
from .calibration_store import is_beacon_auto_point
from .const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

DATA_STATE = "fabric_refresh"     # hass.data[DOMAIN]: {"looked", "points": (changes, hash), "sig", "sig_at", "busy"}
LOOK_S = 30.0
SETTLE_S = 60.0
FIRST_S = 180.0                   # after a start, the house settles first
RETRY_S = 3600.0                  # a try that failed is not made again before this
COPY_STEPS = (3, 20)              # a pinned beacon's points at one spot: few, some, plenty
SHIFT_DB = 3.0
SHIFT_N = 0.3
VISITS_KINDS = ("visits", "visits_robot")


def radio(hass) -> dict[str, Any]:
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    r = (getattr(cal, "data", None) or {}).get("radio")
    return r if isinstance(r, dict) else {}


def floors_on(hass) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get("positioning_floor_choice") is True


def materials_on(hass) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get("positioning_wall_materials") is True


def innermost_on(hass) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get("positioning_innermost_room") is True


def outdoor_rooms(hass, mdl: Any) -> frozenset[str]:
    """The house's outdoor rooms the live vote reads while positioning_outdoor_rooms is on (presence_coordinator
    _read_room_rules); none while off, or where they cannot be worked out (as there)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if mdl is None or (getattr(st, "data", None) or {}).get("positioning_outdoor_rooms") is not True:
        return frozenset()
    try:
        return frozenset(mdl.outdoor_rooms())
    except Exception:  # noqa: BLE001
        _quiet_error("fabric_refresh:outdoor_rooms")
        return frozenset()


def _links(hass) -> list[dict] | None:
    """The stored room connections while positioning_room_connections is on, else None."""
    from . import room_connections as rc  # noqa: PLC0415 - its websocket commands import this module's radio()
    return rc.stored(hass)["links"] if rc.on(hass) else None


def vote(coord: Any) -> tuple[int, int]:
    """The house's room vote now, (window, majority), as the live vote sizes it (presence_rules.vote_size): its Room
    Change Delay at its poll."""
    from .presence_rules import room_change_delay_s, vote_size  # noqa: PLC0415
    st = getattr(coord.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    return vote_size(room_change_delay_s(st), coord.update_interval.total_seconds())


def live_poll(coord: Any, mappings: bool = True) -> rg.LivePoll:
    """What the live vote reads beside a reading to name a poll's room (room_graph.LivePoll), as the coordinator reads
    it now (presence_coordinator._smooth_room): the receivers' rooms and floors (mappings: False, the switches only),
    the fingerprint match once calibration has presence_rules.KNN_MIN_POINTS points, preferred where
    positioning_pick_better found it better, the random forest in its place where chosen and trained, and
    adaptive_floor_detection."""
    from .presence_rules import KNN_MIN_POINTS  # noqa: PLC0415
    dom = coord.hass.data.get(DOMAIN, {})
    st = getattr(dom.get(DATA_SETTINGS), "data", None) or {}
    cal, mdl = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL)
    fp = len((getattr(cal, "data", None) or {}).get("points") or []) >= KNN_MIN_POINTS
    s2a, s2f = mdl.get_scanner_mappings() if mappings and hasattr(mdl, "get_scanner_mappings") else ({}, {})
    return rg.LivePoll(source_area=s2a, source_floor=s2f, fingerprints=fp,
                       prefer_fingerprints=st.get("positioning_pick_better") is True
                       and getattr(coord, "_preferred_method", None) == "knn",
                       forest=fp and (st.get("positioning_algorithm") or "knn") == "rf" and bool(getattr(cal, "rf_trained", False)),
                       floor_loss=bool(st.get("adaptive_floor_detection", False)))


def poll_kept(p: rg.LivePoll) -> dict[str, bool]:
    """The switches of a LivePoll a verdict was judged with, kept with it: another answer to any is another test."""
    return {k: bool(getattr(p, k)) for k in ("fingerprints", "prefer_fingerprints", "forest", "floor_loss")}


def _connections_judged(coord: Any) -> bool:
    """Off, or the links in store, the outdoor rooms, the room vote and what the vote reads beside a reading are the
    ones the house's test last judged with. A verdict stored before the test replayed each spot's poll as live has it
    (v0.38.370 to 372: no "poll") was a different test's answer, and is judged again."""
    hass = coord.hass
    links = _links(hass)
    if links is None:
        return True
    v = radio(hass).get("connections") or {}
    return v.get("sig") == rg.signature(links) and (v.get("outdoor") or []) == sorted(
        outdoor_rooms(hass, hass.data.get(DOMAIN, {}).get(DATA_MODEL))) and v.get("vote") == list(vote(coord)) \
        and v.get("poll") == poll_kept(live_poll(coord, mappings=False))


def since(hass) -> float:
    """When PadSpan's guesses last changed for good, as a time; 0.0 when never known."""
    v = radio(hass).get("since")
    return float(v) if isinstance(v, (int, float)) else 0.0


def points_hash(points: list[dict]) -> str:
    """Every point's place and weight; a pinned beacon's points by spot and how many (COPY_STEPS)."""
    h = hashlib.sha1()
    auto: dict[tuple, int] = {}
    for p in points:
        if is_beacon_auto_point(p.get("label")):
            k = (p.get("device_id"), p.get("x_m"), p.get("y_m"), p.get("floor_id"), p.get("weight"))
            auto[k] = auto.get(k, 0) + 1
            continue
        h.update(repr((p.get("id"), p.get("x_m"), p.get("y_m"), p.get("floor_id"), p.get("weight"),
                       [(r.get("source"), r.get("mean_rssi")) for r in p.get("scanner_readings") or () if isinstance(r, dict)])).encode())
    for k in sorted(auto, key=repr):
        h.update(repr((k, sum(1 for s in COPY_STEPS if auto[k] >= s))).encode())
    return h.hexdigest()[:12]


def _geo_hash(mdl: Any, excluded: frozenset[str], materials: bool = False, innermost: bool = False) -> str:
    """The receivers, the walls and what is left out. materials (positioning_wall_materials): each wall's material too,
    so one relabelled learns its class again; innermost (positioning_innermost_room): the rooms spots are judged in
    change, so turning it on or off makes the model again. Both off: the hash it always was."""
    pos = {s: (v.get("x_m"), v.get("y_m"), v.get("z_m"), v.get("floor_id"))
           for s, v in (mdl.scanner_positions_m() or {}).items() if isinstance(v, dict)}
    walls = sorted(repr((b.get("id"), b.get("points_m"), b.get("attenuation_dbm"), b.get("floor_id"))
                        + ((b.get("material"),) if materials else ()))
                   for b in (mdl.rf_barriers_m() or []) if isinstance(b, dict))
    key: tuple = (sorted(pos.items()), walls, sorted(excluded))
    if innermost:
        key += ("innermost",)
    return hashlib.sha1(repr(key).encode()).hexdigest()[:12]


def signature(st: dict, cal: Any, mdl: Any, hass: Any = None) -> str:
    """What the model is made from, as "<points>.<geometry>" (the geometry with the choices that change it, from hass).
    The points are read again only when the store says they changed."""
    changes = getattr(cal, "_rf_changes", 0)
    kept = st.get("points")
    points = cal.data.get("points") or []
    if not kept or kept[0] != (changes, len(points)):
        kept = st["points"] = ((changes, len(points)), points_hash(points))
    on = (materials_on(hass), innermost_on(hass)) if hass is not None else (False, False)
    return f"{kept[1]}.{_geo_hash(mdl, cal.excluded_sources(), *on)}"


def watch(coord: Any) -> None:
    """From the coordinator after each poll. Cheap, and never raises into it."""
    try:
        hass = coord.hass
        dom = hass.data.setdefault(DOMAIN, {})
        now = time.monotonic()
        st = dom.setdefault(DATA_STATE, {"from": now})
        if st.get("busy") or now - st.get("looked", -LOOK_S) < LOOK_S or now - st["from"] < FIRST_S:
            return
        st["looked"] = now
        cal, mdl = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL)
        points = cal.data.get("points") if cal is not None else None
        if cal is None or mdl is None or points is None or not (points or _links(hass) is not None):
            return
        sig = signature(st, cal, mdl, hass)
        # The house_shape choices switched on: what their answers were worked out from ("" with all of them off).
        extra = shape_sig(hass, mdl)
        r = radio(hass)
        # The wall correction kept exactly while its switch is on: turned off, the model is made again without it. A
        # house with no calibration spots judges neither it nor the floors, only the connections.
        if (sig == r.get("sig") and ("floors" in r or not floors_on(hass) or not points)
                and (r.get("shape") or "") == extra and (("materials" in r) == materials_on(hass) or not points)
                and _connections_judged(coord)):
            st["sig"] = sig + extra
            return
        if sig + extra != st.get("sig"):
            st["sig"], st["sig_at"] = sig + extra, now
            return
        if now - st.setdefault("sig_at", now) < SETTLE_S or now - st.get("failed", -RETRY_S) < RETRY_S:
            return
        st["busy"] = True
        hass.async_create_background_task(_run(coord, st, sig), "padspan_ha radio model")
    except Exception:  # noqa: BLE001 - positions go on with the model they have
        _quiet_error("fabric_refresh:watch")


async def _run(coord: Any, st: dict, sig: str) -> None:
    try:
        await async_make(coord, sig)
        st.pop("failed", None)
    except Exception as err:  # noqa: BLE001 - as watch()
        st["failed"] = time.monotonic()
        _quiet_error("fabric_refresh:make")
        _LOGGER.debug("Radio model: %s", err)
    finally:
        st["busy"] = False


async def _readings(hass) -> list[dict]:
    """The Beacon program's exact spots that are not calibration points, tested only (fabric_judge); none without it."""
    try:
        from . import robot_beacon_store as BS  # noqa: PLC0415
        from . import vacuum_findings as vf  # noqa: PLC0415
        cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        points = list(cal.data.get("points") or []) if cal is not None else []
        records = await (await BS.store_for(hass)).async_records()
        return await hass.async_add_executor_job(lambda: vf.readings_beside(points, vf.beacon_points(records)))
    except Exception:  # noqa: BLE001 - the owner's spots alone
        _quiet_error("fabric_refresh:readings")
        return []


def shape_sig(hass, mdl: Any) -> str:
    """What the house_shape choices switched on are worked out from, cheaply, from the event loop: "" with all off.
    The 3D file is read only where it is already loaded (house_shape.async_inputs loads it for the run)."""
    st = getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    on = hs.wanted(st)
    if not on:
        return ""
    try:
        from .const import DATA_HOUSE3D  # noqa: PLC0415
        pieces = (getattr(hass.data.get(DOMAIN, {}).get(DATA_HOUSE3D), "data", None) or {}).get("pieces") or {}
        from .presence_rules import room_change_delay_s  # noqa: PLC0415
        from .device_heights import clean  # noqa: PLC0415
        # The same inputs house_shape.async_inputs reads for the run, so the same answer is asked for once.
        inp = hs.Inputs(geometry=mdl.room_geometry_m() or {}, room_meta=dict(mdl.room_meta() or {}),
                        bases=dict(mdl.floor_base_elevations_m() or {}), stack=dict(mdl.floor_stack_index() or {}), pieces=pieces,
                        carried_m=hs.carried_m(st), classes=clean(st.get("device_heights")),
                        robots=hs.robot_tags(hass), window_s=room_change_delay_s(st), on=on)
        return "." + inp.sig()
    except Exception:  # noqa: BLE001 - asked again on the next look
        _quiet_error("fabric_refresh:shape_sig")
        return ".?"


async def _cleans(hass) -> list:
    """The robovac's cleans as PadSpan showed them (house_shape.stairs_polls), for the stairs gate's test; none
    without the Beacon program."""
    try:
        from . import robot_beacon_store as BS  # noqa: PLC0415
        records = await (await BS.store_for(hass)).async_records()
        return await hass.async_add_executor_job(hs.stairs_polls, records)
    except Exception:  # noqa: BLE001 - nothing to judge the gate on
        _quiet_error("fabric_refresh:cleans")
        return []


def in_use(cal: Any) -> str:
    """The kind positions use now."""
    k = (cal.data.get("radio") or {}).get("kind")
    return k if k in fj.KINDS else ("lines" if cal.path_loss_by_source() else "default")


def work(points: list[dict], site: Any, geometry: dict, readings: list[dict], excluded: frozenset[str], current: str,
         floors: bool = False, shape: hs.Inputs | None = None, cleans: list | None = None, materials: bool = False,
         innermost: bool = False, links: list[dict] | None = None, outdoor: frozenset[str] = frozenset(),
         room_vote: tuple[int, int] = rg.VOTE, poll: rg.LivePoll | None = None) -> dict:
    """Judged and made, off the event loop, on copies only. floors: what to weigh a floor by as well; shape: the
    house_shape choices switched on (None: none), cleans their robovac cleans (house_shape.stairs_polls). materials:
    whether a correction per class of wall is proven first (site: the walls as drawn). innermost: rooms by the smallest
    outline. links: the rooms' connections to judge as well (None: not asked), outdoor the house's outdoor rooms the
    vote reads (outdoor_rooms), kept with the answer, as are the room vote replayed (room_vote: vote()) and what the
    vote reads beside a reading (poll: live_poll(), its switches). No calibration
    spots: no radio model, wall correction, house shape or floor choice to judge (too few, as it was), the connections
    still on the robovac's spots."""
    room_at = fj.rooms(geometry, innermost)
    walls = mat.judge(points, site, room_at, readings=readings, excluded=excluded) if materials and points else None
    if walls is not None and walls["use"]:
        site = mat.with_corrections(site, walls["corr"])
    res = fj.judge(points, site, room_at, readings=readings, excluded=excluded) if points else {}
    kind, why = fj.choose(res, current)
    out: dict[str, Any] = {"kind": kind, "why": why, "by": fj.deciding(res),
                           "scores": {s: v.get(kind) for s, v in res.items()}, "before": {s: v.get(current) for s, v in res.items()}}
    if walls is not None:
        out["materials"] = walls
    shaped = site
    if shape is not None and shape.on and points:
        got, shaped = hs.judge_all(points, site, geometry, readings, excluded, kind, shape, res, cleans, room_at=room_at)
        out.update(got)
    if kind in VISITS_KINDS and why != "too_few":
        vs = [v for v in rm.visits(points, excluded) if kind == "visits_robot" or not v["robot"]]

        def made(s: Any) -> dict[str, Any]:
            tm = rm.terms(vs, s)
            model = rm.solve(rm.cells(vs, tm), s)
            return {"rx": {src: [*v, rm.r_squared(vs, tm, model, src)] for src, v in model["rx"].items()},
                    "level": model["level"], "house": model["house"]}
        out.update(visits=len(vs), **made(site))
        if shaped is not site:
            out["shaped"] = made(shaped)
    if floors and points:
        # Each judged with the site it goes with: "floors" the plain one, "shaped" the one with the house's shape.
        out["floors"] = fc.judge(points, site, geometry, kind=kind, readings=readings, excluded=excluded)
        if shaped is not site:
            out.setdefault("shaped", {})["floors"] = fc.judge(points, shaped, geometry, kind=kind, readings=readings,
                                                              excluded=excluded)
    if links is not None:
        # With the site and the rooms live positions use (the walls' correction, the house's shape, innermost rooms).
        # And its outdoor rule: a move into or out of the outdoors is decided before the graph is asked.
        out["connections"] = rg.judge(points, shaped, geometry, links, kind=kind, readings=readings, excluded=excluded,
                                      room_at=room_at, outdoor=outdoor, vote=room_vote, live=poll)
        if outdoor:
            out["connections"]["outdoor"] = sorted(outdoor)
        out["connections"]["vote"] = list(room_vote)
        out["connections"]["poll"] = poll_kept(poll or rg.LivePoll())
    return out


def moved_on(old: dict, new: dict, geo_changed: bool) -> bool:
    """Whether guesses change for good: another kind, the map under the receivers, what a floor is weighed by, or an
    offset or slope by much."""
    if geo_changed or old.get("kind") != new.get("kind"):
        return True
    # What positions use: the ones made with the house's shape where that was used ("shaped").
    if bool(hs.floors_answer(old, "shaped" in old).get("use")) != bool(hs.floors_answer(new, "shaped" in new).get("use")):
        return True
    if bool((old.get("connections") or {}).get("use")) != bool((new.get("connections") or {}).get("use")):
        return True
    for k in ("floor_loss", "heights"):     # house_shape.py: the solver's heights or floors' loss, used or not
        a, b = old.get(k) or {}, new.get(k) or {}
        if bool(a.get("use")) != bool(b.get("use")) or (b.get("use") and a.get("db") != b.get("db")):
            return True
    a, b = mat.in_use(True, old) or {}, mat.in_use(True, new) or {}
    if any(abs(a.get(c, 0.0) - b.get(c, 0.0)) >= SHIFT_DB for c in set(a) | set(b)):
        return True
    o, n = hs.made_with(old, True), hs.made_with(new, True)
    a, b = o.get("rx") or {}, n.get("rx") or {}
    for s in set(a) & set(b):
        if max(a[s][2], b[s][2]) >= rm.MIN_SENDER and (
                abs(a[s][0] + o["house"] - b[s][0] - n["house"]) >= SHIFT_DB or abs(a[s][1] - b[s][1]) >= SHIFT_N):
            return True
    return False


async def async_make(coord: Any, sig: str | None = None) -> dict:
    """The model made again from what is there now, kept, and everything after it in the fabric told."""
    hass = coord.hass
    dom = hass.data[DOMAIN]
    cal, mdl = dom[DATA_CALIBRATION], dom[DATA_MODEL]
    sig = sig or signature(dom.setdefault(DATA_STATE, {"from": time.monotonic()}), cal, mdl, hass)
    old, current = dict(cal.data.get("radio") or {}), in_use(cal)
    excluded = cal.excluded_sources()
    walls_on = materials_on(hass)
    # With the wall correction on, the walls exactly as drawn: it is learnt and proven from those (materials.judge).
    site = (coord.spatial_site(list(mdl.scanner_positions_m() or {}), walls=mdl.rf_barriers_m() or [], learned=False)
            if walls_on else coord.spatial_site(list(mdl.scanner_positions_m() or {}), walls=mdl.rf_barriers_m() or []))
    points = list(cal.data.get("points") or [])
    geometry = dict(mdl.room_geometry_m() or {})
    shape = await hs.async_inputs(hass, mdl)
    cleans = await _cleans(hass) if shape is not None and "stairs" in shape.on else None
    links = _links(hass)
    got = await hass.async_add_executor_job(work, points, site, geometry, await _readings(hass), excluded, current,
                                            floors_on(hass), shape, cleans, walls_on, innermost_on(hass), links,
                                            outdoor_rooms(hass, mdl), vote(coord) if links is not None else rg.VOTE,
                                            live_poll(coord) if links is not None else None)
    if cal.data.get("points") is None or dom.get(DATA_CALIBRATION) is not cal:
        return {}
    geo_changed = bool(old.get("sig")) and str(old["sig"]).split(".")[-1] != sig.split(".")[-1]
    now = time.time()
    new = {**got, "sig": sig, "made": now}
    if shape is not None:
        new["shape"] = "." + shape.sig()
    if got["why"] == "too_few":         # as it was: its numbers too
        new.update({k: old[k] for k in ("rx", "level", "house", "visits") if k in old})
    new["since"] = now if moved_on({"kind": current, **old}, new, geo_changed) else old.get("since")
    points_changed = bool(old.get("sig")) and str(old["sig"]).split(".")[0] != sig.split(".")[0]
    if got["kind"] == "lines" and (got["why"] != "too_few" or points_changed):
        # The same lines Recalculate draws, brought up to date: also in a house with too few spots to test, once its
        # points have changed (some removed, say): lines of points no longer there are nobody's.
        new_lines = await hass.async_add_executor_job(cal.path_loss_lines)
        cal.data.setdefault("model", {})["path_loss"] = new_lines
    cal.data["radio"] = new
    if got["kind"] in VISITS_KINDS and got["why"] != "too_few":
        cal.data.setdefault("model", {})["path_loss"] = cal.path_loss_shown(cal.data["model"].get("path_loss") or {})
    await cal.store.async_save(cal.data)
    _count(hass, got)
    if new["since"] == now:
        from . import robot_tighten  # noqa: PLC0415
        await robot_tighten.async_fabric_changed(hass)
    return new


def _count(hass, got: dict) -> None:
    """The opt-in report: which kind the test chose, once a day each; never a score, a place or a receiver."""
    from . import vacuum_import as vi  # noqa: PLC0415
    if got["why"] == "too_few":
        vi.count_event_daily(hass, "radio_model:too_few")
    elif got["kind"] == "visits":
        vi.count_event_daily(hass, "radio_model:visits")
    elif got["kind"] == "visits_robot":
        vi.count_event_daily(hass, "radio_model:visits_robot")
    elif got["kind"] == "lines":
        vi.count_event_daily(hass, "radio_model:lines")
    else:
        vi.count_event_daily(hass, "radio_model:default")
    why = hs.floors_answer(got, "shaped" in got).get("why")     # the one that goes with the site positions use
    if why == "better":
        vi.count_event_daily(hass, "floor_choice:better")
    elif why == "kept":
        vi.count_event_daily(hass, "floor_choice:kept")
    elif why == "too_few":
        vi.count_event_daily(hass, "floor_choice:too_few")
    hs.count_judged(hass, got)
    walls = got.get("materials")
    if isinstance(walls, dict):
        from .telemetry import wall_fix_words  # noqa: PLC0415
        for w in wall_fix_words(walls):
            vi.count_event_daily(hass, w)
    why = (got.get("connections") or {}).get("why")
    if why == "better":
        vi.count_event_daily(hass, "room_connections:better")
    elif why == "kept":
        vi.count_event_daily(hass, "room_connections:kept")
    elif why == "too_few":
        vi.count_event_daily(hass, "room_connections:too_few")


def summary(hass) -> dict[str, Any] | None:
    """For the Calibration page: what is in use, what it was made from, and the test's answer before and after."""
    r = radio(hass)
    if not r.get("made"):
        return None
    out = {k: r.get(k) for k in ("kind", "why", "by", "made", "visits", "scores", "before")}
    on = hs.wanted(getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})
    floors = hs.floors_answer(r, hs.site_chosen(r, on))     # the one that goes with the site positions use
    if floors_on(hass) and floors:
        out["floors"] = {k: floors.get(k) for k in ("use", "why", "spots", "today", "house")}
    for k in on:        # house_shape.py, each only while its choice is on
        if isinstance(r.get(k), dict):
            out[k] = {f: r[k].get(f) for f in ("use", "why", "db", "learnt", "from_fit", "with_floor_loss", "polls",
                                               "cleans", "days", "fixed", "held", "crossings", "before", "after")
                      if f in r[k]}
    if materials_on(hass) and isinstance(r.get("materials"), dict):
        out["materials"] = {k: r["materials"].get(k) for k in ("use", "why", "corr", "before", "after")}
    if _links(hass) is not None and isinstance(r.get("connections"), dict):
        out["connections"] = {k: r["connections"].get(k) for k in ("use", "why", "moves", "before", "after")}
    return out
