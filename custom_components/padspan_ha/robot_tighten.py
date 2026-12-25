# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Tightening on one house (robot_beacon_tighten.py has the rules): its switches, the versioned corrections, Undo
and roll back, what the coordinator applies, and the opt-in counters.

**Two switches, both off by default:**
- "Tighten PadSpan's guesses with the robot's readings": `robot.beacon.tighten` in the vacuum store, beside the
  program's own switches (contracts R1: no settings key for the program). On, and with the Robot vacuum add-on,
  the active batch's room corrections move guesses in the coordinator's spatial solve.
- "Decide the room's floor on its own": the Settings key `positioning_room_floor` (Settings → Positioning
  Choices), as it changes how every device is placed, with or without a robot. The robot card shows it too.

**The corrections are kept apart from calibration**, in their own Store (`padspan_ha.robot_beacon_tighten`),
never in the calibration store: no calibration point is added, changed or deleted here (contracts R10). Each
batch is a version: `batches` holds the last KEEP_BATCHES, `active` names the one in use. A new batch is made after
a clean is written (and after the held question is answered) when the readings it would use have changed. It is
made whether or not the switch is on, so the card can say what the corrections would do before they are turned on;
it moves nothing until the switch is on.

A batch is judged before the next one is made: every reading is scored against the newest batch made without it
(robot_beacon_tighten.heldout), and a room whose recent readings got worse is held back (`held_back`) until they
recover.

**Undo** turns both switches off and moves every batch into `archived` (the last KEEP_ARCHIVES undos are kept, so
nothing is deleted), and the coordinator stops applying at once. An archived batch is never made again from the
same readings, and still judges the readings made after it, so a room held back stays held back. **Roll back**
puts the batch before the active one back in use and marks the active one rolled back (it is never made active
again).

Counters (family robot_tighten:<word>, counts only, literal call sites): on (a day the corrections were live),
applied (a day one moved a guess), batch_made, rollback, undo, the held-out effect once per batch (heldout_worse,
heldout_same, heldout_closer, heldout_closer_1m), and the room's floor: floor_on (a day it was on), floor_flip (the
room's floor changed), floor_apart (the room's floor and the solve's floor came apart).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeassistant.helpers.storage import Store

from .const import DATA_FABRIC, DATA_SETTINGS, DOMAIN
from . import fabric_refresh
from . import robot_beacon_score as S
from . import robot_beacon_store as BS
from . import robot_beacon_tighten as T
from . import vacuum_import as vi
from .quiet_errors import note as _quiet_error

STORE_KEY = "padspan_ha.robot_beacon_tighten"
SCHEMA = 1
DATA_STORE = "robot_tighten_store"       # hass.data[DOMAIN][DATA_STORE]: the TightenStore, loaded on first use
DATA_ACTIVE = "robot_tighten_active"     # hass.data[DOMAIN][DATA_ACTIVE]: what the coordinator applies, or absent
DATA_STATUS = "robot_tighten_status"     # the status cache, by (beacon rev, store rev)
SETTING = "positioning_room_floor"
KEEP_BATCHES = 20
KEEP_ARCHIVES = 5
_LOAD_LOCK = "_robot_tighten_store_lock"
_KINDS = ("pause", "dock", "outing", "answer")


def _now() -> float:
    return time.time()


def empty() -> dict[str, Any]:
    return {"v": SCHEMA, "rev": 0, "next": 1, "active": None, "batches": [], "held_back": [], "archived": []}


class TightenStore:
    """The corrections' versions. Small (a few KB a batch); rewritten whole, as the beacon manifest is."""

    def __init__(self, hass) -> None:
        self.hass = hass
        self.store = Store(hass, SCHEMA, STORE_KEY)
        self.data: dict[str, Any] = empty()
        self._lock = asyncio.Lock()

    async def async_load(self) -> None:
        loaded = await self.store.async_load()
        data = empty()
        if isinstance(loaded, dict):
            for k, v in loaded.items():
                if k in data and (v is None or data[k] is None or isinstance(v, type(data[k]))):
                    data[k] = v
        self.data = data

    async def async_save(self) -> None:
        self.data["rev"] = int(self.data.get("rev") or 0) + 1
        await self.store.async_save(self.data)

    def batch(self, v: Any) -> dict | None:
        return next((b for b in self.data.get("batches") or () if b.get("v") == v), None)

    def active_batch(self) -> dict | None:
        return self.batch(self.data.get("active"))


async def store_for(hass) -> TightenStore:
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(DATA_STORE)
    if isinstance(st, TightenStore):
        return st
    async with dom.setdefault(_LOAD_LOCK, asyncio.Lock()):
        st = dom.get(DATA_STORE)
        if not isinstance(st, TightenStore):
            st = TightenStore(hass)
            await st.async_load()
            dom[DATA_STORE] = st
    return st


# ── the switches ──────────────────────────────────────────────────────────────

def _cfg(vs) -> dict:
    b = ((getattr(vs, "data", None) or {}).get("robot") or {}).get("beacon")
    return b if isinstance(b, dict) else {}


def tighten_on(vs) -> bool:
    return _cfg(vs).get("tighten") is True


def room_floor_on(hass) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return bool(st is not None and (getattr(st, "data", None) or {}).get(SETTING) is True)


def _rooms_flat(hass) -> dict:
    fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    return fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}


def _back(store: TightenStore | None) -> set[tuple[str, str]]:
    return {(str(x[0]), str(x[1])) for x in ((store.data if store else {}).get("held_back") or ())
            if isinstance(x, (list, tuple)) and len(x) == 2}


def refresh(hass, vs, store: TightenStore | None) -> None:
    """What the coordinator applies: the active batch's applied rooms, less those held back, only while the switch
    is on and the add-on licensed; else nothing (DATA_ACTIVE removed). The corrections are the house's, made from every
    robot's readings (robot_fleet.py): with several robots, they apply while any robot's switch is on."""
    from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
    dom = hass.data.setdefault(DOMAIN, {})
    b = store.active_batch() if store is not None else None
    if b is not None and float(b.get("made") or 0.0) <= fabric_refresh.since(hass):
        b = None                        # learnt from guesses PadSpan no longer makes
    shifts = T.shifts_of(b, _back(store)) if b else {}
    on = (vs is not None and tighten_on(vs)) or any(tighten_on(v) for v in loaded(hass) if v is not vs)
    if on and shifts and vi.licensed(hass):
        dom[DATA_ACTIVE] = {"v": b["v"], "shifts": shifts}
    else:
        dom.pop(DATA_ACTIVE, None)
    dom.pop(DATA_STATUS, None)


async def async_set(hass, vs, *, tighten: bool | None = None, room_floor: bool | None = None) -> None:
    """The two switches. Turning on: the batch is brought up to date first, so the card says at once what it does."""
    if room_floor is not None:
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st is not None and (st.data or {}).get(SETTING) is not bool(room_floor):
            await st.async_set(**{SETTING: bool(room_floor)})
    if tighten is not None:
        robot = vs.data.setdefault("robot", {"url": ""})
        if not isinstance(robot.get("beacon"), dict):
            robot["beacon"] = {}
        robot["beacon"]["tighten"] = bool(tighten)
        await vs.async_save()
        if tighten:
            await async_rebuild(hass, vs)
    refresh(hass, vs, await store_for(hass))


async def async_undo(hass, vs) -> None:
    """Both switches off, every batch archived (kept, never deleted), nothing applied from now on."""
    store = await store_for(hass)
    async with store._lock:
        if store.data.get("batches"):
            store.data.setdefault("archived", []).append({"at": _now(), "active": store.data.get("active"),
                                                         "batches": store.data["batches"]})
            store.data["archived"] = store.data["archived"][-KEEP_ARCHIVES:]
        store.data["batches"] = []
        store.data["held_back"] = []
        store.data["active"] = None
        await store.async_save()
    hass.data.get(DOMAIN, {}).pop(DATA_ACTIVE, None)
    await async_set(hass, vs, tighten=False, room_floor=False)
    vi.count_event(hass, "robot_tighten:undo")


def _seen(store: TightenStore) -> list[dict]:
    """Every batch made: the ones Undo archived (oldest first), then the current ones."""
    old = [b for a in store.data.get("archived") or () if isinstance(a, dict)
           for b in a.get("batches") or () if isinstance(b, dict)]
    return old + list(store.data.get("batches") or ())


def _usable(store: TightenStore) -> list[dict]:
    return [b for b in store.data.get("batches") or () if not b.get("rolled_back")]


async def async_rollback(hass, vs) -> bool:
    """The batch before the active one back in use; the active one marked rolled back. False when there is none."""
    store = await store_for(hass)
    async with store._lock:
        cur = store.active_batch()
        older = [b for b in _usable(store) if cur is None or b["v"] < cur["v"]]
        if cur is None or not older:
            return False
        cur["rolled_back"] = True
        store.data["active"] = older[-1]["v"]
        await store.async_save()
    refresh(hass, vs, store)
    vi.count_event(hass, "robot_tighten:rollback")
    return True


# ── batches ───────────────────────────────────────────────────────────────────

async def _inputs(hass) -> tuple[list, dict, dict, dict, int]:
    bst = await BS.store_for(hass)
    data, outings, answers = S.split(await bst.async_records(_KINDS))
    # Only readings of the guesses PadSpan makes now: one from before the radio model, a receiver or a wall changed
    # (fabric_refresh.since) says where the old guesses were wrong, and correcting by it would push the same way twice.
    since = fabric_refresh.since(hass)
    data = [r for r in data if float(r.get("ts") or 0.0) > since]
    return data, outings, answers, _rooms_flat(hass), int(bst.data.get("rev") or 0)


async def async_rebuild(hass, vs) -> None:
    """A new batch when the usable readings changed (never one equal to a rolled-back batch), then the active
    batch judged on the readings it never saw: rooms that got worse are held back, and the effect is counted once
    per batch. Only with the add-on."""
    if not vi.licensed(hass):
        return
    data, outings, answers, rooms_flat, _rev = await _inputs(hass)
    store = await store_for(hass)
    word = None
    async with store._lock:
        # Judged first, on the batches made before this clean: the effect counted is of corrections that never saw
        # the readings that judge them.
        # The batches an Undo archived count too: a batch rolled back or undone is not made again from the same
        # readings, and a room they made worse stays held back.
        seen = _seen(store)
        inner = fabric_refresh.innermost_on(hass)
        ho = T.heldout(data, outings, answers, rooms_flat, seen, inner)
        store.data["held_back"] = sorted([list(k) for k in T.held_back(ho)])
        from .robot_beacon import held_out_cells  # noqa: PLC0415
        nb = T.build(data, outings, answers, rooms_flat, inner, held_out_cells(hass, (await BS.store_for(hass)).data))
        known = {b.get("hash") for b in seen}
        made = bool(nb["used"]) and nb["hash"] not in known
        if made:
            v = int(store.data.get("next") or 1)
            store.data["next"] = v + 1
            word = T.bucket(ho)
            store.data.setdefault("batches", []).append({"v": v, "made": _now(), **nb, "rolled_back": False,
                                                         "bucket": word})
            store.data["batches"] = store.data["batches"][-KEEP_BATCHES:]
            store.data["active"] = v
        await store.async_save()
    refresh(hass, vs, store)
    if made:
        vi.count_event(hass, "robot_tighten:batch_made")
    if word == "worse":
        vi.count_event(hass, "robot_tighten:heldout_worse")
    elif word == "same":
        vi.count_event(hass, "robot_tighten:heldout_same")
    elif word == "closer":
        vi.count_event(hass, "robot_tighten:heldout_closer")
    elif word == "closer_1m":
        vi.count_event(hass, "robot_tighten:heldout_closer_1m")


# ── the card's status ─────────────────────────────────────────────────────────

def _limits() -> dict:
    return {"readings": T.MIN_READINGS, "spots": T.MIN_SPOTS, "outings": T.MIN_OUTINGS, "heldout": T.HELDOUT_MIN,
            "max_shift_m": T.MAX_SHIFT_M, "agree_m": T.AGREE_M, "close_m": T.CLOSE_M}


def off_status() -> dict:
    return {"tighten": False, "room_floor": False, "can": False, "live": False, "active": None, "batches": [],
            "can_rollback": False, "archived": 0, "rooms": [], "all": None, "limits": _limits()}


async def async_status(hass, vs) -> dict:
    """The card's block: both switches, the active batch's rooms (readings so far, applied or waiting and why, the
    move, the effect on readings it never saw), the versions and whether one can be rolled back. Kept per
    (beacon rev, store rev)."""
    store = await store_for(hass)
    bst = await BS.store_for(hass)
    dom = hass.data.setdefault(DOMAIN, {})
    key = (int(bst.data.get("rev") or 0), int(store.data.get("rev") or 0), tighten_on(vs), room_floor_on(hass),
           fabric_refresh.since(hass))
    kept = dom.get(DATA_STATUS)
    if isinstance(kept, dict) and kept.get("key") == key:
        return kept["answer"]
    cur = store.active_batch()
    ho: dict = {"rooms": {}, "all": None}
    if cur is not None:
        data, outings, answers, rooms_flat, _rev = await _inputs(hass)
        ho = T.heldout(data, outings, answers, rooms_flat, store.data.get("batches") or [], fabric_refresh.innermost_on(hass))
    back = _back(store)
    rooms = []
    for e in (cur or {}).get("rooms") or ():
        k = (e["floor_id"], e["room"])
        eff = ho["rooms"].get(T.room_key(*k))
        rooms.append({**e, "status": "held_back" if e["status"] == "applied" and k in back else e["status"],
                      "effect": eff if eff and eff["n"] >= T.HELDOUT_MIN else None,
                      "new": eff["n"] if eff else 0})
    usable = _usable(store)
    out = {"tighten": tighten_on(vs), "room_floor": room_floor_on(hass), "can": vi.licensed(hass),
           "live": dom.get(DATA_ACTIVE) is not None, "active": cur["v"] if cur else None,
           "made": cur.get("made") if cur else None,
           "batches": [{"v": b["v"], "made": b.get("made"), "used": b.get("used"),
                        "applied": sum(1 for e in b.get("rooms") or () if e.get("status") == "applied"),
                        "rolled_back": bool(b.get("rolled_back"))} for b in (store.data.get("batches") or ())[-5:]],
           "can_rollback": cur is not None and any(b["v"] < cur["v"] for b in usable),
           "archived": len(store.data.get("archived") or ()), "rooms": rooms,
           "all": ho["all"] if ho["all"] and ho["all"]["n"] >= T.HELDOUT_MIN else None,
           "new": ho["all"]["n"] if ho["all"] else 0, "limits": _limits()}
    dom[DATA_STATUS] = {"key": key, "answer": out}
    return out


# ── the hooks (each safe to call with everything off; none raises into its caller) ─────────────────────────────

def on_start(hass, vs) -> None:
    """From the beacon engine's start: with the switch on, the corrections loaded so the coordinator applies them."""
    try:
        if tighten_on(vs):
            async def _load() -> None:
                try:
                    refresh(hass, vs, await store_for(hass))
                except Exception:  # noqa: BLE001 — loaded again on the next clean
                    _quiet_error("robot_tighten:load")
            hass.async_create_task(_load(), "padspan_ha beacon tighten load")
    except Exception:  # noqa: BLE001 — the program's trouble never stops the store
        _quiet_error("robot_tighten:start")


async def async_after_records(hass, vs) -> None:
    """From the beacon engine, after a clean is written or the held question answered."""
    try:
        await async_rebuild(hass, vs)
    except Exception:  # noqa: BLE001 — the program's bookkeeping is never the clean's trouble
        _quiet_error("robot_tighten:build")


async def async_fabric_changed(hass) -> None:
    """From fabric_refresh, when PadSpan's guesses changed for good: the corrections learnt from the old ones stop at
    once, and new ones are learnt from the readings after it. A batch is kept, as always."""
    try:
        store = hass.data.get(DOMAIN, {}).get(DATA_STORE)
        if store is not None:
            refresh(hass, hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM), store)
    except Exception:  # noqa: BLE001 — as async_after_records
        _quiet_error("robot_tighten:fabric")


def active(hass) -> dict | None:
    """The coordinator's read: {"v", "shifts"} while the corrections are live, else None. Counts a live day."""
    a = hass.data.get(DOMAIN, {}).get(DATA_ACTIVE)
    if not a:
        return None
    vi.count_event_daily(hass, "robot_tighten:on")
    return a


def note_applied(hass) -> None:
    """A correction moved a guess (counted once a day)."""
    vi.count_event_daily(hass, "robot_tighten:applied")


def note_room_floor(hass, flipped: bool, apart: bool) -> None:
    """The room's floor this poll, with it on: a day it was on; a change of the room's floor; the room's floor and
    the solve's floor coming apart."""
    vi.count_event_daily(hass, "robot_tighten:floor_on")
    if flipped:
        vi.count_event(hass, "robot_tighten:floor_flip")
    if apart:
        vi.count_event(hass, "robot_tighten:floor_apart")
