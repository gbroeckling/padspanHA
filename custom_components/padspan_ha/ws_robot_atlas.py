# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The robot vacuum's card on the Atlas (robot contracts §4.9, §4.10, §7, §20, §24; robot_driver_plan §14).

Two commands open to every logged-in user, as Home Assistant's own vacuum controls are (the owner, 2026-11-27: "anyone
at the screen"), behind the Robot vacuum add-on:

    robot_vacuum_atlas  what the card shows: the robot's state, a room location run going, the presets and what may be
                        pressed now. Kept STATE_TTL_S, so several screens polling cost one robot read. Never refused
                        for the robot: one that cannot be read hides the card ("shown": false).
    robot_vacuum_clean  start a preset, Pause, or Dock. A preset starts only with confirm: true, the screen's own
                        confirm ("a stray tap on a wall screen must not send the robot off": Full house's question, a
                        group's press, Go after rooms were picked, 2026-12-04); Pause and Dock are the safe direction
                        and ask nothing. Dock during a room location run ends the run, through the
                        engine's own stop, which sends the robot home.

A preset is Full house, one room, or a group an administrator saved (robot_presets.py; vacuum_robot_set). The rooms
(the owner, 2026-12-03: "Card lists every room itself") are every room the robot cleans from here, the choices the
card's preset editor offers (robot_presets.room_presets), never stored: each starts as a saved group of that one room
does, once it is still one of the robot's rooms (else room_gone), and a saved group of just that room is not listed
again. Several rooms picked on the card start together (the owner, 2026-12-04: "choose multiple rooms and then hit
go"): preset_id "rooms" with their room_ids, at most PRESET_ROOMS_MAX, each held to the same rule (one gone: room_gone,
nothing cleaned), cleaned as one group of them in the order picked (robot_presets.picked). A group holds the robot's
own rooms,
or PadSpan's rooms, cleaned as the robot's own where each has one, else as zones; on a robot through Home Assistant
that does neither but has Home Assistant's own room cleaning, as Home Assistant's areas of those names, the first time
for its kind only with the screen's OK (2026-12-01, _clean_areas). Every preset
starts only from the robot's dock, charging there, with RUN_MIN_BATTERY % or more (the field rule, plan §13: the owner's
P10 once mapped from an unpowered dock and died away from it). A group cleaned as zones depends on the frame the robot's
map was linked in, and the owner's P10 makes its map again on every run (plan §16), so its map is checked first: a
moved dock (or rooms) refuses map_changed.

Every robot is reached through its driver (vacuum_run.driver_for), never from here.
"""

from __future__ import annotations

import functools
import time

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DATA_FABRIC, DOMAIN
from . import robot_presets as rp
from . import vacuum_import as vi
from . import vacuum_run as vr
from . import robot_fleet as rf
from .quiet_errors import note as _quiet_error
from .robot_fleet import ROBOT, robot_known
from .util import AddressRefused
from .ws_common import id_text
from .ws_vacuum import _refused, _store

STATE_TTL_S = 2.0                # one robot read for every screen polling within this
POLL_S = 5                       # the card reads this often
ROOMS_EVERY_S = 30.0             # a Valetudo robot's own rooms read for the card's room buttons at most this often
DATA_ATLAS = "robot_atlas"       # hass.data[DOMAIN][DATA_ATLAS]: {"ts": monotonic, "answer": the last read}; an added
                                 # robot's under DATA_ATLAS + ":<id>" (robot_fleet.py)
# Every code robot_vacuum_clean sends (tests/fixtures/robot/atlas_errors.json): the card words each.
ATLAS_CODES = ("addon_required", "no_robot", "busy", "no_preset", "robot_busy", "not_supported", "preset_stale",
               "auth", "refused", "unreachable", "bad_login", "address_refused", "ha_refused", "unavailable",
               "robot_silent", "map_changed", "no_map",
               "not_confirmed", "not_charging", "battery_low_run", "too_many_zones", "no_zones",
               # A group cleaned through Home Assistant's own room cleaning (robot_presets.plan_areas, 2026-12-01).
               "areas_untested", "area_unknown", "areas_not_mapped", "areas_no_service",
               # One tied to a room the robot no longer has: Home Assistant would leave it out (brief 2026-12-05 item 8).
               "areas_stale",
               # A room button whose room the robot no longer has (2026-12-03).
               "room_gone",
               # Its "New cleans start as" mode can't be set now (robot_ha.set_start_mode, 2026-12-14): not started.
               "mode_not_set")
# A robot's map that no longer carries the link's frame, however its driver says it: one word on the Atlas; and one
# with no map at all yet (a Dreame robot that has not mapped, plan §13) is the Atlas's no_map.
FRAME_CODES = ("map_changed", "no_dock", "map_unknown", "map_other_robot", "map_saved_frame")
NO_MAP_CODES = ("map_not_ready",)
CLEAN_REFUSED = {
    "robot_busy": "The robovac is busy: pause or dock it first",
    "not_charging": "A clean starts only with the robovac charging on its dock: check that the dock has power and the "
                    "robovac sits on it",
    "battery_low_run": f"A clean starts only with the robovac at {vr.RUN_MIN_BATTERY} % or more: let it charge first",
}


def _has_robot(vs: vi.VacuumStore) -> bool:
    """A robot is set up: its Valetudo address, or a vacuum picked in Home Assistant."""
    return bool(vr.robot_base(vs)) or str((vs.data.get("robot") or {}).get("entity") or "").startswith("vacuum.")


def _rooms_flat(hass: HomeAssistant) -> dict:
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    return fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}


def _link(vs: vi.VacuumStore) -> dict | None:
    return vs.data.get("link") if isinstance(vs.data.get("link"), dict) else None


def _key(rid: str | None) -> str:
    return DATA_ATLAS if rid in (None, "", rf.FIRST) else f"{DATA_ATLAS}:{rid}"


def forget(hass: HomeAssistant, rid: str | None = None) -> None:
    """A robot's kept answer dropped (after a press, or the robot removed)."""
    hass.data.get(DOMAIN, {}).pop(_key(rid), None)


async def _segments_kept(vs: vi.VacuumStore, drv, fresh: bool, ask: bool) -> list[dict] | None:
    """The robot's own rooms. A Valetudo robot's cost a request, so the card's read asks for them at most every
    ROOMS_EVERY_S, and only while it could start a clean (ask); they are kept on its store in memory, and a read in
    flight leaves the last answer as it is until it ends (another screen's read meanwhile is given that one). A failed
    read: no room buttons until the next. A start (fresh) asks now, and keeps what it got for the card. Every other
    kind reads them with no I/O, each time. RobotError and the like when the read failed."""
    if not isinstance(drv, vr.ValetudoRestDriver):
        return await drv.segments()
    memo = getattr(vs, "_atlas_segments", None)
    if not isinstance(memo, dict):
        memo = vs._atlas_segments = {"at": None, "segs": None, "ok": False, "busy": False}
    now = time.monotonic()
    due = memo["at"] is None or now - memo["at"] >= ROOMS_EVERY_S
    if fresh or (ask and due and not memo["busy"]):
        memo["at"], memo["busy"] = now, True          # a failed read waits ROOMS_EVERY_S too
        try:
            segs = await drv.segments()
        except Exception:
            memo.update(segs=None, ok=False)
            raise
        finally:
            memo["busy"] = False
        memo.update(segs=segs, ok=True)
        return segs
    if not memo["ok"]:
        raise vr.RobotError("refused", "The robovac's rooms could not be read")
    return memo["segs"]


async def _rooms(hass: HomeAssistant, vs: vi.VacuumStore, drv, lk: dict | None, *, fresh: bool = False,
                 ask: bool = True) -> tuple[list[dict], list[dict] | None]:
    """The robot's room buttons (robot_presets.room_presets), and its own rooms they came from (segment_rooms' answer;
    None: not read). fresh: read now (a start); else as the card reads (_segments_kept; ask: it may ask the robot).
    Raises what the read raised."""
    rooms_flat = _rooms_flat(hass)
    segs = None
    if drv.can_rooms():
        got = await _segments_kept(vs, drv, fresh, ask)
        segs = None if got is None else rp.segment_rooms(got, lk, rooms_flat, drv.segment_key,
                                                         same_map=drv.links_map_now(lk))
    # Through Home Assistant's areas: only those one of the robot's rooms is tied to there (brief 2026-12-05 item 3).
    areas = drv.can_areas()
    return rp.room_presets(segs, lk, rooms_flat, can_rooms=drv.can_rooms(), can_zones=rp.can_zones(drv, lk),
                           areas=drv.areas() if areas else None, scope=drv.segments_map(),
                           mapping=drv.area_mapping() if areas else False), segs


async def _room_now(hass: HomeAssistant, vs: vi.VacuumStore, drv, pid: str) -> tuple[dict, str]:
    """The room button pressed, as one of the robot's rooms now, and the id its clean is noted under: a saved preset of
    just that room by that name where there is one (its Beacon program history and progress go on as before), else
    the button's. Refused room_gone unless the button's id is one of the robot's rooms now, by its kind, its map, its
    id and its name: never a room other than the one the button named."""
    await drv.capabilities()
    lk = _link(vs)
    rooms, segs = await _rooms(hass, vs, drv, lk, fresh=True)
    preset = next((r for r in rooms if r["id"] == pid), None)
    if preset is None:
        raise vr.RunRefused("room_gone", "That room is no longer one of the robovac's rooms")
    twin = next((p["id"] for p in rp.stored(vs) if rp.listed(p, drv, lk) and rp.same_room(p, [preset], segs)), None)
    return preset, twin or pid


async def _rooms_now(hass: HomeAssistant, vs: vi.VacuumStore, drv, ids: list[str]) -> dict:
    """The rooms picked on the card (Go, 2026-12-04), as one clean (robot_presets.picked), in the order picked. The
    robot read once, and every id held to _room_now's rule: refused room_gone, nothing cleaned, unless each is one of
    the robot's rooms now."""
    await drv.capabilities()
    rooms, _segs = await _rooms(hass, vs, drv, _link(vs), fresh=True)
    by_id = {r["id"]: r for r in rooms}
    if any(i not in by_id for i in ids):
        raise vr.RunRefused("room_gone", "That room is no longer one of the robovac's rooms")
    return rp.picked([by_id[i] for i in ids])


def _count_started(hass: HomeAssistant, preset: dict) -> None:
    """Rooms picked on the card started together, a room button (or one room picked), or a group an administrator
    saved."""
    if int(preset.get("picked") or 1) > 1:
        vi.count_event(hass, "robot_atlas:started_rooms")
    elif str(preset.get("id") or "").startswith(rp.ROOM_ID):
        vi.count_event(hass, "robot_atlas:started_room")
    else:
        vi.count_event(hass, "robot_atlas:started_group")


async def _read(hass: HomeAssistant, rid: str | None = None) -> dict:
    vs = await rf.store_for(hass, rid)
    if not _has_robot(vs):
        return {"shown": False, "why": "no_robot"}
    drv = vr.driver_for(hass, vs)
    try:
        drv.ready()
    except vr.RunRefused:
        return {"shown": False, "why": "not_ready"}
    st = await drv.state()
    try:
        await drv.capabilities()
    except (vr.RobotError, AddressRefused, vi.VacuumImportError):
        pass                     # not known: a group counts as offered, and its start asks again
    eng = vr.engine(hass, vs)
    going = eng.running or eng._starting
    cur = eng.current if eng.running and isinstance(eng.current, dict) else {}
    lk = _link(vs)
    block = rp.status_block(drv, vs, lk)
    status, btn = st.get("status"), drv.buttons()
    start = not going and status in ("docked", "idle") and block["can_start"]
    # Every room it cleans from here, a button each (the owner, 2026-12-03), the robot asked only while it could start
    # one; a failed read: none this time.
    try:
        rooms, segs = await _rooms(hass, vs, drv, lk, ask=start)
    except (vr.RunRefused, vr.RobotError, AddressRefused, vi.VacuumImportError):
        rooms, segs = [], None
    except Exception:  # noqa: BLE001 — the card still shows; the error is counted
        _quiet_error("ws_robot_atlas:rooms")
        rooms, segs = [], None
    # A saved group of one room that is a button already is not listed twice (the editor keeps it).
    named = [p for p in block["list"] if rp.listed(p, drv, lk) and rp.same_room(p, rooms, segs) is None]
    from .robot_beacon import atlas_block as _beacon_block  # noqa: PLC0415
    from .robot_progress import progress as _progress  # noqa: PLC0415
    # How far the clean has got (robot_progress.py): only while it cleans or holds a clean paused, and only with a
    # number PadSpan can stand by; else no such key (the fixtures' answers).
    if not going:
        try:
            await drv.job_refresh(st)    # a Valetudo robot's clean statistics, at most every vr.STATS_EVERY_S
        except (vr.RobotError, AddressRefused, vi.VacuumImportError):
            pass
    prog = None if going else _progress(hass, vs, drv)
    resp = {"shown": True, "kind": drv.kind,
            "state": {"status": status, "battery": st.get("battery"), "charging": st.get("charging")},
            "run": {"spot": int(cur.get("spot") or 0), "spots": int(cur.get("spots") or 0),
                    "at_room": str(cur.get("at_room") or "")} if going else None,
            "presets": ([{"id": "full"}] if block["can_start"] else [])
            + [{"id": r["id"], "name": r["name"], "rooms": 1, "room": True} for r in rooms]
            + [{"id": p["id"], "name": p["name"], "rooms": rp.size(p)} for p in named],
            "can": {"start": start, "rooms": start and bool(rooms or named),
                    "pause": not going and status in ("cleaning", "moving") and btn["pause"],
                    "home": True if going else status in ("cleaning", "moving", "paused") and btn["home"]},
            "poll_s": POLL_S,
            "beacon": _beacon_block(hass, vs)}
    if prog:
        resp["progress"] = prog
    # It stopped on an error in a clean, and what PadSpan did (robot_home.py): until it cleans again.
    from .robot_home import seen as _trouble  # noqa: PLC0415
    if trouble := _trouble(vs, status):
        resp["trouble"] = dict(trouble)
    # A room clean sent through Home Assistant a minute ago that hasn't shown as cleaning (robot_progress.unstarted).
    from .robot_progress import unstarted as _unstarted  # noqa: PLC0415
    if not going and _unstarted(vs):
        resp["unstarted"] = True
        mark = vs._robot_job
        if not mark.get("told"):
            mark["told"] = True
            drv.count("area_unstarted")
    # Its Home Assistant vacuum, where it has one: the card finds the robot's own vacuum-or-mop setting on its device
    # (views/robovac_mode.js; the owner, 2026-12-08). Through Home Assistant its driver's; else the one picked or linked.
    ent = getattr(drv, "entity_id", None) or str((vs.data.get("robot") or {}).get("entity") or "")         or str((lk or {}).get("vacuum_entity") or "")
    if isinstance(ent, str) and ent.startswith("vacuum."):
        resp["entity"] = ent
    # "New cleans start as", where the owner picked one: the card says so under its Vacuum and Mop chips.
    from .robot_ha import start_mode_of  # noqa: PLC0415
    if callable(getattr(drv, "set_start_mode", None)) and (mode := start_mode_of(vs)) != "last":
        resp["start_mode"] = mode
    return resp


async def atlas_read(hass: HomeAssistant, rid: str | None = None) -> dict:
    """The card's answer for one robot (none named: robot 1), kept STATE_TTL_S. A robot that cannot be read:
    {"shown": false, "why": "unreadable"}."""
    dom = hass.data.setdefault(DOMAIN, {})
    kept = dom.get(_key(rid))
    now = time.monotonic()
    if kept and now - kept["ts"] < STATE_TTL_S:
        return kept["answer"]
    try:
        answer = await _read(hass, rid)
    except (vr.RunRefused, vr.RobotError, AddressRefused, vi.VacuumImportError):
        answer = {"shown": False, "why": "unreadable"}
    except rf.UnknownRobot:
        answer = {"shown": False, "why": "no_robot"}
    except Exception:  # noqa: BLE001 — the card hides; the error is counted
        _quiet_error("ws_robot_atlas:read")
        answer = {"shown": False, "why": "unreadable"}
    dom[_key(rid)] = {"ts": now, "answer": answer}
    return answer


async def fleet_read(hass: HomeAssistant, rid: str | None = None) -> dict:
    """atlas_read for the robot asked for; with two robots or more (robot_fleet.py), also which robot it is ("robot")
    and every robot's name and status ("robots": [{id, name, shown, status}], each robot's own kept read), so the
    Atlas can show the one that is cleaning and name them. One robot: atlas_read's answer as it always was."""
    answer = await atlas_read(hass, rid)
    if not rf.several(hass):
        return answer
    # The others never asked from here (review 2026-12-01: read one after another, an unreachable robot held the asked
    # robot's answer up for its timeouts): what PadSpan knows of them already (robot_fleet.status_now: a screen's kept
    # read of it, else its Home Assistant vacuum's state); "shown" only from a kept read.
    me = rid or rf.FIRST
    out = []
    for vs in rf.loaded(hass):
        r = {"id": rf.rid_of(vs), "name": rf.name_of(hass, vs)}
        if r["id"] == me:
            out.append({**r, "shown": answer.get("shown") is True, "status": (answer.get("state") or {}).get("status")})
            continue
        kept = (hass.data.get(DOMAIN, {}).get(_key(r["id"])) or {}).get("answer")
        out.append({**r, "shown": kept.get("shown") is True if isinstance(kept, dict) else None,
                    "status": rf.status_now(hass, vs)})
    return {**answer, "robot": me, "robots": out}


@websocket_api.websocket_command({"type": "padspan_ha/robot_vacuum_atlas", **ROBOT})
@websocket_api.async_response
@robot_known
async def ws_robot_vacuum_atlas(hass: HomeAssistant, connection, msg) -> None:
    """The Atlas's robot card: any logged-in user, as Home Assistant's own vacuum state is."""
    if _refused(hass, connection, msg):
        return
    connection.send_result(msg["id"], await fleet_read(hass, msg.get("robot")))


async def _clean(hass: HomeAssistant, vs: vi.VacuumStore, msg: dict, context) -> None:
    """robot_vacuum_clean's rules, in order (contracts §4.10, §24.5). Raises the refusal."""
    from .robot_beacon import note_sent as _beacon_note  # noqa: PLC0415
    from .robot_progress import note_start as _progress_start  # noqa: PLC0415
    if not _has_robot(vs):
        raise vr.RunRefused("no_robot", "No robovac is set up")
    drv = vr.driver_for(hass, vs)
    drv.ready()
    eng = vr.engine(hass, vs)
    action = msg["action"]
    if action.startswith("beacon_"):
        # The Beacon improvement program's closed actions (robot_beacon.py; contracts §21.6.7): never refused for its state.
        from .robot_beacon import async_act as _beacon_act  # noqa: PLC0415
        await _beacon_act(hass, vs, action, context=context)
        return
    if eng.running and action == "home":
        eng.stop()                    # the run ends "stopped"; its _finish sends the robot home; its points stay
        vi.count_event(hass, "robot_atlas:run_stopped")
        return
    if eng.running or eng._starting:
        raise vr.RunRefused("busy", "A room location run has the robovac now")
    if action == "preset":
        if msg.get("confirm") is not True:
            raise vr.RunRefused("not_confirmed", "Starting a clean needs the screen's confirm first")
        pid = str(msg.get("preset_id") or "")
        # The rooms picked on the card, then Go (2026-12-04): room button ids only, each once, in the order picked;
        # one alone is that room's button.
        ids = list(dict.fromkeys(str(i) for i in msg.get("room_ids") or []))
        if (pid == rp.PICKED) != bool(ids):
            raise vr.RunRefused("no_preset", "That preset is gone")
        if any(not i.startswith(rp.ROOM_ID) for i in ids):
            raise vr.RunRefused("room_gone", "That room is no longer one of the robovac's rooms")
        if len(ids) == 1:
            pid = ids[0]
        note = pid                        # the id the clean is noted under (Beacon program, progress)
        if pid == rp.PICKED:
            # Several: every one of the robot's rooms now, cleaned as one group of them, in the order picked.
            preset = await _rooms_now(hass, vs, drv, ids)
            note = preset["id"]
        elif pid.startswith(rp.ROOM_ID):
            # A room button: one of the robot's rooms now, cleaned as a saved group of that one room is.
            preset, note = await _room_now(hass, vs, drv, pid)
        else:
            preset = None if pid == "full" else rp.find(vs, pid)
            if preset is None and pid != "full":
                raise vr.RunRefused("no_preset", "That preset is gone")
        bad = drv.clean_refusal(await drv.state())
        if bad:
            raise vr.RunRefused(bad, CLEAN_REFUSED.get(bad, "The robovac cannot start a clean now"))
        # "New cleans start as" (robot_ha.apply_start_mode): the robot set to the mode its owner picked, before any of
        # the ways below sends it out; refused, the clean is not started (the owner, 2026-12-14: "mopping only when
        # choosen").
        from .robot_ha import apply_start_mode  # noqa: PLC0415
        await apply_start_mode(drv, vs, context=context, picked=msg.get("mode_picked"))
        if preset is None:
            if not drv.can_start():
                raise vr.RunRefused("not_supported", "This robovac can't do that from here")
            await drv.start(context=context)
            _beacon_note(hass, vs, "preset", how="full")
            _progress_start(vs, "full")
            vi.count_event(hass, "robot_atlas:started_full")
            return
        if pid.startswith(rp.ROOM_ID) or pid == rp.PICKED:
            vs._room_started = preset     # its name for the clean's progress (robot_presets.find)
        await drv.capabilities()
        lk, rooms_flat = _link(vs), _rooms_flat(hass)
        if "rooms" in preset and drv.can_areas():
            await _clean_areas(hass, vs, drv, preset, rooms_flat, msg, context, note)
            return
        segs = None
        if drv.can_rooms():
            # A saved group of its rooms that holds each one's floor is held to it (robot_presets.room_changed: a
            # split, a join or a new map numbered the same): its rooms read from its map, which has their floors.
            segs = await drv.segments(await drv.plan_map() if rp.holds_area(preset) else None)
        plan = await hass.async_add_executor_job(functools.partial(
            rp.plan_clean, preset, lk, rooms_flat,
            None if segs is None else rp.segment_rooms(segs, lk, rooms_flat, drv.segment_key,
                                                       same_map=drv.links_map_now(lk)),
            can_rooms=drv.can_rooms(), can_zones=drv.can_zones(), frames=drv.frames, most=drv.max_zones))
        if plan["how"] == "rooms":
            await drv.clean_rooms(plan["ids"], context=context)
            _beacon_note(hass, vs, "preset", how="rooms", preset_id=note)
            _progress_start(vs, note)
        else:
            # Zones are in the frame the link was made in: the robot's map must still be that one (plan §16): its
            # driver's dock (and rooms) rule, then the whole-frame check of a link onto kept rooms, RL's
            # vacuum_run.frame_moved (contracts §23.6).
            moved = drv.check_link(lk)
            if not moved:
                vmap = await drv.plan_map()
                moved = await drv.map_changed(lk, vmap)
                if not moved:
                    moved = await vr.frame_moved(hass, lk, vmap)
            if moved:
                vi.count_event(hass, "robot_atlas:frame_moved")
                raise vr.RunRefused(moved, vr.MAP_REFUSED.get(moved, vr.MAP_AGAIN))
            await drv.clean_zones(plan["rects"], context=context)
            _beacon_note(hass, vs, "preset", how="zones", preset_id=note)
            _progress_start(vs, note)
            vi.count_event(hass, "robot_atlas:started_zones")
        _count_started(hass, preset)
        return
    status = (await drv.state()).get("status")
    if status not in (("cleaning", "moving") if action == "pause" else ("cleaning", "moving", "paused")):
        raise vr.RunRefused("robot_busy", "The robovac is not cleaning or on its way now")
    await drv.control(action, context=context)
    _beacon_note(hass, vs, action)


async def _clean_areas(hass: HomeAssistant, vs: vi.VacuumStore, drv, preset: dict, rooms_flat: dict, msg: dict,
                       context, note: str) -> None:
    """A group of PadSpan's rooms through Home Assistant's own room cleaning (robot_presets.plan_areas; the owner,
    2026-12-01: "Build it, ask once"). Checked before anything is sent; then, the first time for this kind of robot,
    refused areas_untested unless the press carries the screen's OK (ok_areas), which is kept for that kind
    (robot.ok_area_kinds), as a room location run's one OK is (vacuum_run.RunEngine, ok_kinds). note: the id the
    clean is noted under (_clean)."""
    from .robot_beacon import note_sent as _beacon_note  # noqa: PLC0415
    from .robot_progress import note_start as _progress_start  # noqa: PLC0415
    try:
        plan = rp.plan_areas(preset, rooms_flat, drv.areas(), drv.area_mapping())
    except vr.RunRefused as exc:
        if exc.code == "area_unknown":
            drv.count("area_unknown")
        elif exc.code == "areas_not_mapped":
            drv.count("area_not_mapped")
        raise
    # The robot's rooms as Home Assistant has them now, asked at the press: an area tied to one it no longer has would be
    # left out by Home Assistant without a word (rp.stale_areas). Not read (none, or the read failed): sent as before.
    segs = await drv.area_segments() if hasattr(drv, "area_segments") else None
    if rp.stale_areas(plan["ids"], drv.area_mapping(), segs):
        drv.count("area_stale")
        raise vr.RunRefused("areas_stale", "A room of that preset is tied in Home Assistant to a room the robovac no longer "
                                           "has on its map, so Home Assistant would leave it out: tie its rooms again "
                                           "on the robovac's card or in Home Assistant")
    robot = vs.data.setdefault("robot", {"url": ""})
    kinds = robot.get("ok_area_kinds")
    ok = [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else []
    kind = drv.area_kind() if hasattr(drv, "area_kind") else drv.kind
    if kind not in ok:
        if msg.get("ok_areas") is not True:
            raise vr.RunRefused("areas_untested", "PadSpan has not cleaned rooms through Home Assistant on a robovac of "
                                                  "this kind yet: confirm once to go ahead")
        robot["ok_area_kinds"] = ok + [kind]
        await vs.async_save()
        drv.count("area_ok")
    await drv.clean_areas(plan["ids"], context=context)
    _beacon_note(hass, vs, "preset", how="rooms", preset_id=note)
    _progress_start(vs, note, via="areas")
    _count_started(hass, preset)


def _refuse(hass: HomeAssistant, connection, msg, code: str, text: str) -> None:
    """One refusal: counted, and sent with one of ATLAS_CODES (a map problem as map_changed or no_map)."""
    vi.count_event(hass, "robot_atlas:refused")
    if code in FRAME_CODES:
        code = "map_changed"
    elif code in NO_MAP_CODES:
        code = "no_map"
    elif code not in ATLAS_CODES:
        code = "refused"
    connection.send_error(msg["id"], code, text)


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_vacuum_clean",
    **ROBOT,
    vol.Required("action"): vol.In(("preset", "pause", "home", "beacon_skip", "beacon_bypass", "beacon_unbypass",
                                    "beacon_tag_back")),
    vol.Optional("preset_id"): id_text,
    # preset_id "rooms": the room buttons picked on the card, in the order picked, started together (Go, 2026-12-04).
    vol.Optional("room_ids"): vol.All([id_text], vol.Length(min=1, max=rp.PRESET_ROOMS_MAX)),
    vol.Optional("confirm", default=False): bool,
    # The screen's one OK for the first group of rooms cleaned through Home Assistant on this kind of robot.
    vol.Optional("ok_areas", default=False): bool,
    # Vacuum, Mop or both pressed on this card just before: this clean's mode (robot_ha.apply_start_mode, MODE_KINDS).
    vol.Optional("mode_picked"): vol.In(("vacuum", "mop", "then", "both")),
})
@websocket_api.async_response
@robot_known
async def ws_robot_vacuum_clean(hass: HomeAssistant, connection, msg) -> None:
    """Start a preset (with the screen's confirm), Pause or Dock: any logged-in user, as Home Assistant's own vacuum
    controls are. Answers {"ok": true} and a fresh robot_vacuum_atlas answer."""
    if _refused(hass, connection, msg):
        return
    vs = await _store(hass, msg)
    try:
        await _clean(hass, vs, msg, connection.context(msg))
    except (vr.RunRefused, vr.RobotError) as exc:
        _refuse(hass, connection, msg, exc.code, str(exc))
        return
    except AddressRefused as exc:
        _refuse(hass, connection, msg, "address_refused", str(exc))
        return
    except vi.VacuumImportError as exc:
        _refuse(hass, connection, msg, "refused", str(exc))
        return
    except Exception:  # noqa: BLE001 — said to the screen, and counted
        _quiet_error("ws_robot_atlas:act")
        exc = vr.RobotError("refused", "The robovac could not be reached from here")
        _refuse(hass, connection, msg, exc.code, str(exc))
        return
    finally:
        forget(hass, msg.get("robot"))
    connection.send_result(msg["id"], {"ok": True, **await fleet_read(hass, msg.get("robot"))})


WS_COMMANDS = (ws_robot_vacuum_atlas, ws_robot_vacuum_clean)
