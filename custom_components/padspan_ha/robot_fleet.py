# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Several robot vacuums in one house (the owner, 2026-12-01, by form: up to MAX_ROBOTS).

Robot 1 is the robot every house had before: its store stays padspan_ha.vacuum (vacuum_import.VACUUM_STORE_KEY) and
its Valetudo login padspan_ha.vacuum_auth, untouched, so nothing of an existing house moves or migrates. Robots 2 to 5
each get a VacuumStore of their own with two files of their own, padspan_ha.vacuum.<id> and padspan_ha.vacuum_auth.<id>:
their own link, presets, Beacon program switches, room location runs, Wi-Fi readings, furniture, findings, Valetudo
address and login. Which robots were added (their id, the Home Assistant vacuum or the Valetudo address each was added
with, and its name then) is kept in robot 1's store data, "fleet". A request that names no robot is robot 1's, so an
older panel, a wall page or an automation does exactly what it did.

One Robot vacuum add-on (or PadSpan Pro) covers every robot in the house: nothing here is gated per robot, nothing
costs more.

What stays the house's rather than a robot's: the Beacon program's readings (robot_beacon_store: they describe the
house's receivers, whichever robot carried its tag there) and the room corrections made from them (robot_tighten,
applied while any robot's switch is on). Each robot's program has its own switch, open outing and reading; every
record and outing an added robot makes names it ("robot_id"; none: robot 1), so its card shows its own
last clean and counts, asks "Is the tag still on the robot?" only about its own cleans and answers only those, and
its pause forecasts come from its own cleans. Each robot needs its own tag.

With one robot nothing here shows: no tabs, the words "Robot vacuum", no "vacuums" in the snapshot, the same requests.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import time
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol

from .const import DOMAIN
from . import vacuum_import as vi
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_once

_LOGGER = logging.getLogger(__name__)

MAX_ROBOTS = 5
FIRST = "1"
ROBOT_IDS = tuple(str(i) for i in range(1, MAX_ROBOTS + 1))
DATA_FLEET = "vacuum_fleet"            # hass.data[DOMAIN][DATA_FLEET]: {robot id: VacuumStore} for robots 2..5
DATA_LOCK = "vacuum_fleet_lock"        # hass.data[DOMAIN][DATA_LOCK]: one add or remove at a time
NAME_MAX = 40
FRESH_POLLS = 3                        # a kept Atlas read says what a robot does for this many of its polls
# Every robot command's own key (ws_vacuum, ws_robot_*): absent is robot 1.
ROBOT = {vol.Optional("robot"): vol.In(ROBOT_IDS)}
UNKNOWN_CODE = "unknown_robot"
UNKNOWN_MESSAGE = "That robovac is no longer set up in PadSpan: close its card and open it again"


class UnknownRobot(Exception):
    """A robot id that is not one of this house's robots (removed meanwhile, or never added)."""


class FleetRefused(Exception):
    """Adding or removing a robot refused, with a code the card words."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code


def store_key(rid: str) -> str:
    """A robot's store file: robot 1's is the one every house had."""
    return vi.VACUUM_STORE_KEY if rid == FIRST else f"{vi.VACUUM_STORE_KEY}.{rid}"


def auth_key(rid: str) -> str:
    """A robot's Valetudo login file (never in a backup, as robot 1's is not)."""
    return vi.AUTH_STORE_KEY if rid == FIRST else f"{vi.AUTH_STORE_KEY}.{rid}"


def rid_of(vs: Any) -> str:
    """The robot a store is: robot 1 for a store made before the fleet (and the tests' stores)."""
    rid = getattr(vs, "robot_id", FIRST)
    return rid if rid in ROBOT_IDS else FIRST


# ── the stores ─────────────────────────────────────────────────────────────────────────────────────────────────────

async def first(hass) -> vi.VacuumStore:
    """Robot 1's store, loaded once by whoever asks first (safe_store.async_load_once): a call in the first seconds of
    a start and the start's own load (__init__._init_vacuum) get the same one."""
    async def make() -> vi.VacuumStore:
        vs = vi.VacuumStore(hass)
        await vs.async_load()
        return vs
    return await async_load_once(hass, vi.DATA_VACUUM, make)


def entries_of(vs1: Any) -> list[dict]:
    """The robots added after robot 1, as robot 1's store keeps them: each {id, entity_id, url, name}, a readable id
    once, at most MAX_ROBOTS - 1 of them."""
    raw = (getattr(vs1, "data", None) or {}).get("fleet") if vs1 is not None else None
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        rid = str(e.get("id") or "") if isinstance(e, dict) else ""
        if rid in ROBOT_IDS and rid != FIRST and rid not in seen and len(out) < MAX_ROBOTS - 1:
            seen.add(rid)
            out.append({"id": rid, "entity_id": str(e.get("entity_id") or ""), "url": str(e.get("url") or ""),
                        "name": str(e.get("name") or "")[:NAME_MAX]})
    return out


def entries(hass) -> list[dict]:
    """entries_of robot 1's store as loaded now ([] before it loads). No I/O."""
    return entries_of(hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM))


def several(hass) -> bool:
    """Two robots or more: only then does anything of the fleet show."""
    return bool(entries(hass))


def loaded(hass) -> list[vi.VacuumStore]:
    """Every robot's store loaded now, robot 1 first, then in the order they were added. No I/O."""
    dom = hass.data.get(DOMAIN, {})
    out = [dom[vi.DATA_VACUUM]] if dom.get(vi.DATA_VACUUM) is not None else []
    fleet = dom.get(DATA_FLEET) or {}
    out += [fleet[e["id"]] for e in entries(hass) if fleet.get(e["id"]) is not None]
    return out


async def _load(hass, rid: str) -> vi.VacuumStore:
    """An added robot's store, loaded and reading, once by whoever asks first (the start's async_start_all, a call of
    the panel's): one instance, and one reading it."""
    async def make() -> vi.VacuumStore:
        vs = vi.VacuumStore(hass, rid)
        await vs.async_load()
        vs.start()
        return vs
    return await async_load_once(hass, rid, make, within=DATA_FLEET)


async def store_for(hass, rid: str | None = None) -> vi.VacuumStore:
    """The store of the robot a request names; none named: robot 1. A robot not in the house: UnknownRobot."""
    if rid in (None, "", FIRST):
        return await first(hass)
    vs1 = await first(hass)
    if rid not in {e["id"] for e in entries_of(vs1)}:
        raise UnknownRobot(rid)
    return await _load(hass, rid)


async def known(hass, rid: str | None) -> bool:
    if rid in (None, "", FIRST):
        return True
    return rid in {e["id"] for e in entries_of(await first(hass))}


def robot_known(func):
    """A websocket handler's guard (innermost, on the coroutine): a request for a robot not in the house is refused
    UNKNOWN_CODE before the handler runs, so the handlers' store_for never meets one."""
    @functools.wraps(func)
    async def wrapper(hass, connection, msg):
        if not await known(hass, msg.get("robot")):
            connection.send_error(msg["id"], UNKNOWN_CODE, UNKNOWN_MESSAGE)
            return
        await func(hass, connection, msg)
    return wrapper


async def async_start_all(hass) -> None:
    """Setup: every added robot's store loaded and reading (VacuumStore.start), after robot 1's. One that cannot be
    loaded is said in the log and left out until the next start."""
    for e in entries(hass):
        try:
            await _load(hass, e["id"])
        except Exception:  # noqa: BLE001 — the other robots go on
            _quiet_error("robot_fleet:load")
            _LOGGER.warning("PadSpan: robot %s's store could not be loaded", e["id"], exc_info=True)


def stop_all(hass) -> None:
    """Unload: every added robot stops reading, and its store goes from memory (robot 1's is __init__'s)."""
    for vs in (hass.data.get(DOMAIN, {}).pop(DATA_FLEET, None) or {}).values():
        try:
            vs.stop()
        except Exception:  # noqa: BLE001 — unloading goes on
            _quiet_error("robot_fleet:stop")


# ── names ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def entity_of(vs: Any) -> str:
    """The robot's own Home Assistant vacuum: the one picked, else its link's. "" when neither."""
    data = getattr(vs, "data", None) or {}
    eid = str((data.get("robot") or {}).get("entity") or "")
    lk = data.get("link") if isinstance(data.get("link"), dict) else {}
    eid = eid or str(lk.get("vacuum_entity") or "")
    return eid if eid.startswith("vacuum.") else ""


def name_of(hass, vs: Any) -> str:
    """What a robot is called beside the others: its Home Assistant vacuum's own name as it is now (a rename there
    follows), else the name it was added with, else "Robot <id>"."""
    rid = rid_of(vs)
    eid = entity_of(vs)
    st = hass.states.get(eid) if eid and hasattr(hass, "states") else None
    name = str(((getattr(st, "attributes", None) or {}).get("friendly_name")) or "").strip() if st is not None else ""
    if not name:
        name = next((e["name"] for e in entries(hass) if e["id"] == rid), "")
    return (name or f"Robovac {rid}")[:NAME_MAX]


def _host(url: str) -> str:
    try:
        return urlsplit(url).hostname or url
    except ValueError:
        return url


# ── what the panel reads ───────────────────────────────────────────────────────────────────────────────────────────

def robots(hass) -> list[dict]:
    """Every robot loaded, robot 1 first: {id, name}. No I/O."""
    return [{"id": rid_of(vs), "name": name_of(hass, vs)} for vs in loaded(hass)]


def status_now(hass, vs: Any) -> str | None:
    """What a robot is doing as far as PadSpan knows without asking it: its Atlas card's last read while that is fresh
    (ws_robot_atlas, within FRESH_POLLS of its polls: review round 2, an old one said "cleaning" for hours), else its
    Home Assistant vacuum's state, else None."""
    from .ws_robot_atlas import POLL_S, _key  # noqa: PLC0415 — it imports ws_vacuum, which imports this module
    kept = hass.data.get(DOMAIN, {}).get(_key(rid_of(vs)))
    fresh = isinstance(kept, dict) and time.monotonic() - float(kept.get("ts") or 0) <= FRESH_POLLS * POLL_S
    st = ((kept or {}).get("answer") or {}).get("state") if fresh else None
    if isinstance(st, dict) and st.get("status"):
        return str(st["status"])
    eid = entity_of(vs)
    ha = hass.states.get(eid) if eid and hasattr(hass, "states") else None
    return str(ha.state) if ha is not None and ha.state not in ("unknown", "unavailable") else None


def fleet_block(hass) -> dict:
    """The robot card's and the Mapping block's {"fleet": [{id, name, status}]} with two robots or more (their tabs,
    and the round button's choice of the one cleaning); {} with one, so its answer is as it always was. No I/O."""
    if not several(hass):
        return {}
    return {"fleet": [{"id": rid_of(vs), "name": name_of(hass, vs), "status": status_now(hass, vs)}
                      for vs in loaded(hass)]}


def choices(hass) -> list[dict]:
    """Home Assistant's vacuums not yet one of the house's robots, to add (robot_ha.vacuum_entities, each with its
    kind and tier)."""
    from .robot_ha import vacuum_entities  # noqa: PLC0415 — robot_ha builds on vacuum_run
    taken = {entity_of(vs) for vs in loaded(hass)} | {e["entity_id"] for e in entries(hass)}
    return [v for v in vacuum_entities(hass) if v.get("entity_id") not in taken]


def snapshot_vacuums(hass) -> list[dict] | None:
    """The live snapshot's "vacuums": every robot with a live spot (vacuum_import.live_position), each with its robot
    id and name; None with one robot (the snapshot stays as it was: "vacuum" alone). Counts the house's robots once
    a day (robot_drv:fleet_2 .. fleet_5) while there are two or more."""
    if not several(hass):
        return None
    _count_size(hass)
    out = []
    for vs in loaded(hass):
        live = vi.live_position(hass, vs)
        if live:
            out.append({**live, "robot": rid_of(vs), "name": name_of(hass, vs)})
    return out


def tag_robots(hass, robots: list[dict | None], objects: Any) -> None:
    """Each robot's spot in the live snapshot (robots: its "vacuum" and "vacuums" entries, robot 1 where one names no
    robot) gets the key of its own tag among objects (the snapshot's list) as "tag_key", while that tag rides on it: the
    tag named (tag_of), found as positions find a robovac's tag (device_heights.find), and no "tag came off" alarm
    standing (robot_beacon.tag_is_off). The panel draws that tag as the robot, not as a second thing beside it. No I/O."""
    want = [v for v in robots if isinstance(v, dict)]
    if not want:
        return
    from .device_heights import find  # noqa: PLC0415
    from .robot_beacon import tag_is_off  # noqa: PLC0415 — it imports this module's vacuum_import
    by_rid = {rid_of(vs): vs for vs in loaded(hass)}
    objs = {str(o["key"]): o for o in (objects or []) if isinstance(o, dict) and o.get("key")}
    for v in want:
        vs = by_rid.get(str(v.get("robot") or FIRST))
        tag = tag_of(vs) if vs is not None else ""
        got = find(objs, tag) if tag and not tag_is_off(vs) else None
        if got is not None:
            v["tag_key"] = got[0]


def _count_size(hass) -> None:
    n = len(loaded(hass))
    if n == 2:
        vi.robot_count_daily(hass, "fleet_2")
    elif n == 3:
        vi.robot_count_daily(hass, "fleet_3")
    elif n == 4:
        vi.robot_count_daily(hass, "fleet_4")
    elif n >= 5:
        vi.robot_count_daily(hass, "fleet_5")


# ── adding and removing ────────────────────────────────────────────────────────────────────────────────────────────

def same_url(a: str, b: str) -> bool:
    return bool(a) and a.rstrip("/").lower() == b.rstrip("/").lower()


def _lock(hass) -> asyncio.Lock:
    """One add or remove at a time (review 2026-12-01: two quick adds picked the same id, and the second deleted the
    first's new store)."""
    dom = hass.data.setdefault(DOMAIN, {})
    lk = dom.get(DATA_LOCK)
    if lk is None:
        lk = dom[DATA_LOCK] = asyncio.Lock()
    return lk


def _blank(hass, rid: str) -> vi.VacuumStore:
    return vi.VacuumStore(hass, rid)


def _matches(data: Any, eid: str, url: str) -> bool:
    """A store's data is of this robot: its Home Assistant vacuum, or its Valetudo address."""
    if not isinstance(data, dict):
        return False
    robot = data.get("robot") if isinstance(data.get("robot"), dict) else {}
    lk = data.get("link") if isinstance(data.get("link"), dict) else {}
    if eid:
        return eid in (str(robot.get("entity") or ""), str(lk.get("vacuum_entity") or ""))
    return same_url(str(robot.get("url") or ""), url)


async def async_add(hass, *, entity_id: str = "", url: str = "") -> dict:
    """Add a robot: one of Home Assistant's vacuums not yet the house's, or a robot running Valetudo at its address
    (its login, if Valetudo asks for one, is then given on its own card, as robot 1's is). Its store is made, saved
    and reading; robot 1's store keeps it in "fleet". A store left under a free id by this same robot (dropped from
    the list by a restore, say) is taken back as it is, settings and all; any other left there is deleted first.
    Refused (FleetRefused) at MAX_ROBOTS, for a robot already there, or for what is neither. Its entry {id,
    entity_id, url, name}."""
    async with _lock(hass):
        return await _add(hass, entity_id.strip(), url.strip().rstrip("/"))


async def _add(hass, eid: str, url: str) -> dict:
    from . import vacuum_run as vr  # noqa: PLC0415 — it imports this module's neighbours
    vs1 = await first(hass)
    have = entries_of(vs1)
    if 1 + len(have) >= MAX_ROBOTS:
        vi.robot_count(hass, "fleet_full")
        raise FleetRefused("fleet_full", f"PadSpan takes up to {MAX_ROBOTS} robovacs in a house")
    if bool(eid) == bool(url):
        raise FleetRefused("invalid", "Pick one of Home Assistant's vacuums, or give a Valetudo address")
    stores = loaded(hass)
    if eid:
        if not eid.startswith("vacuum.") or hass.states.get(eid) is None:
            raise FleetRefused("not_vacuum", "Pick one of Home Assistant's vacuum entities")
        if any(entity_of(vs) == eid for vs in stores) or any(e["entity_id"] == eid for e in have):
            raise FleetRefused("already_added", "That robovac is already set up in PadSpan")
    else:
        try:
            vi.valetudo_map_url(url)
        except vi.VacuumImportError as exc:
            raise FleetRefused("invalid", str(exc)) from exc
        if "@" in urlsplit(url).netloc:
            raise FleetRefused("bad_login", "Put the user and password in their own boxes, not in the address")
        if any(same_url(vr.robot_base(vs), url) for vs in stores) or any(same_url(e["url"], url) for e in have):
            raise FleetRefused("already_added", "That robovac is already set up in PadSpan")
    free = [i for i in ROBOT_IDS if i != FIRST and i not in {e["id"] for e in have}]
    fleet = hass.data.setdefault(DOMAIN, {}).setdefault(DATA_FLEET, {})
    # This robot's own store, left under a free id: taken back. Else the first free id, emptied.
    rid, kept, empty = free[0], None, []
    for i in free:
        if fleet.get(i) is not None:
            continue                     # a store still in memory is never one left behind
        data = await _blank(hass, i).store.async_load()
        if _matches(data, eid, url):
            rid, kept = i, data
            break
        if data is None:
            empty.append(i)
    if kept is None and empty:
        rid = empty[0]                   # an id with no files first: another robot's leftovers stay (review round 2)
    if eid:
        st = hass.states.get(eid)
        name = str(((getattr(st, "attributes", None) or {}).get("friendly_name")) or "").strip() or eid.split(".", 1)[1]
    else:
        name = _host(url)
    entry = {"id": rid, "entity_id": eid, "url": url, "name": name[:NAME_MAX], "added": int(time.time())}
    old = fleet.pop(rid, None)
    if old is not None:
        await _retire(hass, old)
    vs = _blank(hass, rid)
    if kept is not None:
        await vs.async_load()                # its settings, and its login, as they were
    else:
        # A new robot under this id: nothing of one before it (its files, its Beacon history, its kept Atlas read;
        # review round 3).
        await _forget_history(hass, rid)
        await _remove_files(vs)
        vs.data = vi._default_data()
        vs.data["robot"] = {"url": "", "entity": eid} if eid else {"url": url}
        await vs.async_save()
    fleet[rid] = vs
    vs1.data["fleet"] = [*have, entry]
    await vs1.async_save()
    vs.start()
    vi.robot_count(hass, "robot_added")
    return {k: entry[k] for k in ("id", "entity_id", "url", "name")}


async def _forget_history(hass, rid: str) -> None:
    """What PadSpan kept of a robot under this id outside its store: its Beacon history (outings,
    counts: robot_beacon.forget_robot, the manifest saved only where that changed something, so a house that never
    used the program gets no file; review round 3) and its kept Atlas read."""
    try:
        from . import robot_beacon as rb  # noqa: PLC0415
        from . import robot_beacon_store as BS  # noqa: PLC0415
        bst = await BS.store_for(hass)
        if rb.forget_robot(bst.data, rid):
            await bst.async_save_manifest()
    except Exception:  # noqa: BLE001 — the removal or the add stands
        _quiet_error("robot_fleet:beacon_forget")
    from .ws_robot_atlas import forget as _atlas_forget  # noqa: PLC0415 — it imports ws_vacuum, which imports this
    _atlas_forget(hass, rid)


async def _remove_files(vs: vi.VacuumStore) -> None:
    for st in (getattr(vs, "store", None), getattr(vs, "auth_store", None)):
        rm = getattr(st, "async_remove", None)
        if rm is not None:
            try:
                await rm()
            except Exception:  # noqa: BLE001 — a file not there is the point
                _quiet_error("robot_fleet:remove_file")


async def _retire(hass, vs: vi.VacuumStore) -> None:
    """A robot's store done with for good (removed, a factory reset): its room location run ended; a Beacon reading
    going resumed and its outing written, as unload does (review 2026-12-01: stop() alone left the reading's task to
    save after the files went); its reads stopped; no save of it lands from now on (VacuumStore.gone); its two files
    deleted (each Store's own remove also drops a save it had waiting)."""
    from . import vacuum_run as vr  # noqa: PLC0415 — it imports this module's neighbours
    await vr.async_shutdown_run(hass, vs)
    bk = getattr(vs, "_beacon", None)
    if bk is not None:
        try:
            await bk.async_shutdown()
        except Exception:  # noqa: BLE001 — the removal goes on
            _quiet_error("robot_fleet:beacon_shutdown")
    vs.stop()
    vs.gone = True
    await _remove_files(vs)


async def async_remove(hass, rid: str) -> None:
    """Remove an added robot (_retire): its line taken out of robot 1's "fleet", and the room corrections looked at
    again (they apply while any robot left has the switch on, robot_tighten.refresh). Robot 1 is never removed here
    (unlinking it is its card's own). Points a run of it put into calibration stay there, as an unlinked robot's do;
    its card's Undo goes with it."""
    if rid == FIRST:
        raise FleetRefused("first_robot", "The first robovac stays: unlink it on its own card instead")
    async with _lock(hass):
        vs1 = await first(hass)
        if rid not in {e["id"] for e in entries_of(vs1)}:
            raise UnknownRobot(rid)
        vs = await _load(hass, rid)
        await _retire(hass, vs)
        hass.data.get(DOMAIN, {}).get(DATA_FLEET, {}).pop(rid, None)
        vs1.data["fleet"] = [e for e in (vs1.data.get("fleet") or [])
                             if not (isinstance(e, dict) and e.get("id") == rid)]
        await vs1.async_save()
        await _forget_history(hass, rid)
    try:
        from . import robot_tighten as RT  # noqa: PLC0415
        RT.refresh(hass, None, await RT.store_for(hass))
    except Exception:  # noqa: BLE001 — the corrections are looked at again at the next start
        _quiet_error("robot_fleet:tighten")
    vi.robot_count(hass, "robot_removed")


async def async_reset_all(hass) -> int:
    """Factory reset: every added robot retired, its files deleted (robot 1's own reset, with "fleet" emptied, is
    ws_factory_reset's). How many robots went."""
    gone = 0
    for e in entries(hass):
        try:
            await _retire(hass, await _load(hass, e["id"]))
            gone += 1
        except Exception:  # noqa: BLE001 — the reset goes on
            _quiet_error("robot_fleet:reset")
    hass.data.get(DOMAIN, {}).pop(DATA_FLEET, None)
    return gone


async def _drop(hass, vs: vi.VacuumStore, restored: set[str] | None) -> None:
    """A robot a restore no longer lists: its run and Beacon reading ended, its last state written once (the file as
    the restore wrote it, where it did), then nothing of it ever written again (VacuumStore.gone; review round 2: a
    waiting save or a finishing task wrote it over a robot added under its id later). Its files stay: a later restore
    may bring it back."""
    from . import vacuum_run as vr  # noqa: PLC0415 — it imports this module's neighbours
    await vr.async_shutdown_run(hass, vs)
    bk = getattr(vs, "_beacon", None)
    if bk is not None:
        try:
            await bk.async_shutdown()
        except Exception:  # noqa: BLE001
            _quiet_error("robot_fleet:drop_beacon")
    vs.stop()
    if restored is None or store_key(rid_of(vs)) in restored:
        raw = await _blank(hass, rid_of(vs)).store.async_load()
        if isinstance(raw, dict):
            vs.data = raw
    await vs.async_save()            # written now: the save it had waiting goes with it
    vs.gone = True


# ── backups ────────────────────────────────────────────────────────────────────────────────────────────────────────

def kept_fleet(hass, data: Any) -> Any:
    """Robot 1's store as a restore writes it: one from a backup made before the fleet (no "fleet" key) keeps the
    robots listed now, so restoring an older backup never drops robots 2 to 5. One that has the key is as it is."""
    if isinstance(data, dict) and "fleet" not in data:
        vs1 = hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM)
        fleet = (getattr(vs1, "data", None) or {}).get("fleet") if vs1 is not None else None
        if isinstance(fleet, list) and fleet:
            return {**data, "fleet": [dict(e) for e in fleet if isinstance(e, dict)]}
    return data


def tag_of(vs: vi.VacuumStore) -> str:
    """A robot's own beacon tag (the Beacon program's "walker" tag), its address upper case, or "". No I/O."""
    return str((vs.data.get("walker") or {}).get("tag") or "").strip().upper()


def beacon_tags(hass) -> set[str]:
    """Every robot's own beacon tag, its address upper case (the Beacon program's "walker" tag). No I/O."""
    return {t for t in (tag_of(vs) for vs in loaded(hass)) if t}


def beacon_floors(hass) -> dict[str, str]:
    """Every linked robot's beacon tag (beacon_tags) and the floor its link puts the robot's map on: {tag: floor_id},
    a robot whose link is off or names no floor left out. No I/O."""
    out: dict[str, str] = {}
    for vs in loaded(hass):
        tag, lk = tag_of(vs), vs.data.get("link")
        if tag and vs.link_on() and isinstance(lk, dict) and lk.get("floor_id"):
            out[tag] = str(lk["floor_id"])
    return out


def backup_stores(hass) -> dict[str, Any]:
    """The added robots' stores for a backup ({store key: data}), as robot 1's is carried. Their logins never are."""
    return {store_key(rid_of(vs)): vs.data for vs in loaded(hass) if rid_of(vs) != FIRST}


def is_robot_key(key: str) -> bool:
    """An added robot's store key (padspan_ha.vacuum.<id>), as a backup carries it."""
    return any(key == store_key(rid) for rid in ROBOT_IDS if rid != FIRST)


async def async_after_restore(hass, restored: set[str] | None = None) -> None:
    """After a restore wrote robot 1's store (its "fleet") and any added robot's: every added robot's store read again
    from its file, in place (the same object, as the restore patches robot 1's: a save it had waiting then writes what
    was restored), and reading again; one newly listed loaded; a robot no longer in "fleet" stopped (its files stay:
    a later restore may bring it back). restored: the store keys the restore wrote (None: every one); a robot whose
    store it did not write keeps what it has in memory."""
    fleet = hass.data.setdefault(DOMAIN, {}).setdefault(DATA_FLEET, {})
    wanted = {e["id"] for e in entries(hass)}
    for rid in [r for r in fleet if r not in wanted]:
        vs = fleet.pop(rid)
        try:
            await _drop(hass, vs, restored)
        except Exception:  # noqa: BLE001
            _quiet_error("robot_fleet:restore_stop")
    for rid in sorted(wanted):
        try:
            vs = fleet.get(rid)
            if vs is None:
                await _load(hass, rid)
            elif restored is None or store_key(rid) in restored:
                # The file as the restore wrote it, through a Store of its own: the robot's own Store would hand back
                # the save it has waiting instead (Home Assistant's Store.async_load), which then wrote that over the
                # restored file (review 2026-12-01). Its waiting save now writes what was restored.
                raw = await _blank(hass, rid).store.async_load()
                data = vi._default_data()
                if isinstance(raw, dict):
                    data.update({k: raw[k] for k in data if k in raw})
                vs.data = data
                vs.start()
        except Exception:  # noqa: BLE001 — the others go on
            _quiet_error("robot_fleet:restore_load")
