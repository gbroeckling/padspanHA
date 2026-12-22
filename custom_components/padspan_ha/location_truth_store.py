# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The location checks on one install: worked out once a day, kept about a year, and what they are used for
(location_truth.py has the score itself).

Once a day, after the robovac's 03:00 dock reading (DUE), the Beacon program's readings and the owner's calibration
spots are scored off the event loop and the day is kept. Nothing here changes a position, a point or a receiver.
watch() is the coordinator's poll looking whether the day is due; it reads two numbers.

In .storage/padspan_ha.location_truth: {"days": {"2026-12-14": {"dock" | "clean" | "spots": row}}}, the days in Home
Assistant's own time zone. No file until there is something to keep: a house with the program off and few calibration
spots has none. It goes in PadSpan's backups (the program's readings, which the last days are made from, do not).

Used by:
  adaptive learning   `wrong`: the rooms where what it learned doesn't count (presence_coordinator._learned_ok);
  the Overview        health(): the week in numbers and at most one thing to do about it (views/location_health.js);
  the opt-in report   location_truth.report_buckets.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from typing import Any

from homeassistant.core import HomeAssistant

from . import location_truth as LT
from .const import DATA_CALIBRATION, DATA_LOCATION_TRUTH, DATA_MODEL, DOMAIN, LOCATION_TRUTH_STORE_KEY
from .quiet_errors import note as _quiet_error
from .shared_beacons import pinned_keys

_LOGGER = logging.getLogger(__name__)

DATA_WATCH = "location_truth_watch"     # hass.data[DOMAIN]: {"next", "busy"}
LOOK_S = 600.0
FIRST_S = 30.0                          # after a start
RETRY_S = 3600.0                        # a try that failed is not made again before this
DUE = (3, 30)                           # local time: the robovac's dock reading is at 03:00
_LOAD_LOCK = "_location_truth_lock"


def _now() -> float:
    return time.time()


def _local(ts: float) -> datetime:
    """Home Assistant's own time zone."""
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    return dt_util.as_local(dt_util.utc_from_timestamp(ts))


def _day(ts: float) -> str:
    return _local(ts).date().isoformat()


def today() -> str:
    return _day(_now())


def _count(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _row(r: Any) -> dict | None:
    """A stored row, its rooms the ones that are three counts; None for what is no row."""
    if not isinstance(r, dict) or not all(_count(r.get(k)) for k in ("n", "floor", "room_n", "room")):
        return None
    rooms = r.get("rooms")
    if not isinstance(rooms, dict):
        return {k: v for k, v in r.items() if k != "rooms"}
    return {**r, "rooms": {k: v for k, v in rooms.items() if isinstance(v, list) and len(v) == 3 and all(map(_count, v))}}


def _clean(value: Any) -> dict[str, Any]:
    """Stored or restored data with only days that are days and rows that are rows."""
    days: dict[str, dict] = {}
    stored = value.get("days") if isinstance(value, dict) else None
    for day, row in (stored.items() if isinstance(stored, dict) else ()):
        try:
            datetime.strptime(str(day), "%Y-%m-%d")
        except ValueError:
            continue
        good = {s: r for s in LT.SOURCES if (r := _row(row.get(s) if isinstance(row, dict) else None)) is not None}
        if good:
            days[str(day)] = good
    return {"days": days}


class LocationTruthStore:
    """padspan_ha.location_truth. `.data` is what a backup saves and a restore replaces (ws_common._DATA_KEY_MAP)."""

    def __init__(self, hass: HomeAssistant) -> None:
        from homeassistant.helpers.storage import Store  # noqa: PLC0415
        self.hass = hass
        self.store = Store(hass, 1, LOCATION_TRUTH_STORE_KEY)
        self.made: str | None = None            # the last day worked out, in this run
        self.wrong: frozenset[str] = frozenset()
        self._data: dict[str, Any] = {"days": {}}

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @data.setter
    def data(self, value: Any) -> None:
        self._data = _clean(value)
        self.judge()

    @property
    def days(self) -> dict[str, dict]:
        return self._data["days"]

    def judge(self) -> None:
        """The rooms whose learning is held back, from the days as they are now."""
        self.wrong = LT.wrong_rooms(self.days, today())

    async def async_load(self) -> dict[str, Any]:
        from .safe_store import async_load_readable  # noqa: PLC0415
        self.data = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        return self._data

    def due(self) -> bool:
        t = _local(_now())
        return self.made != t.date().isoformat() and (t.hour, t.minute) >= DUE


async def async_get_store(hass: HomeAssistant) -> LocationTruthStore:
    """The store, loaded on first use and kept in hass.data. Loading only reads."""
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(DATA_LOCATION_TRUTH)
    if isinstance(st, LocationTruthStore):
        return st
    async with dom.setdefault(_LOAD_LOCK, asyncio.Lock()):
        st = dom.get(DATA_LOCATION_TRUTH)
        if not isinstance(st, LocationTruthStore):
            st = LocationTruthStore(hass)
            await st.async_load()
            dom[DATA_LOCATION_TRUTH] = st
    return st


# ── Once a day ────────────────────────────────────────────────────────────────

def watch(coord: Any) -> None:
    """From the coordinator after each poll. Cheap, and never raises into it."""
    try:
        hass = coord.hass
        dom = hass.data.setdefault(DOMAIN, {})
        now = time.monotonic()
        st = dom.setdefault(DATA_WATCH, {"next": now + FIRST_S})
        if st.get("busy") or now < st["next"]:
            return
        st["next"] = now + LOOK_S
        store = dom.get(DATA_LOCATION_TRUTH)
        if store is not None and not store.due():
            return
        st["busy"] = True
        hass.async_create_background_task(_run(coord, st), "padspan_ha location checks")
    except Exception:  # noqa: BLE001 - positions go on without them
        _quiet_error("location_truth:watch")


async def _run(coord: Any, st: dict) -> None:
    try:
        store = await async_get_store(coord.hass)
        if store.due():
            await async_make(coord, store)
    except Exception as err:  # noqa: BLE001 - as watch()
        st["next"] = time.monotonic() + RETRY_S
        _quiet_error("location_truth:make")
        _LOGGER.debug("Location checks: %s", err)
    finally:
        st["busy"] = False


async def async_make(coord: Any, store: LocationTruthStore) -> None:
    """The robovac's readings of the days that can still change, and today's look at the calibration spots."""
    from . import robot_beacon_store as BS  # noqa: PLC0415
    from .vacuum_run import HELD_DAYS  # noqa: PLC0415
    hass = coord.hass
    now = _now()
    day = _day(now)
    # A reading held for the owner's answer counts up to HELD_DAYS later, so those days are scored again; and every day
    # since the newest one kept (Home Assistant off for a while, or an older backup restored). The first time, all.
    start = _day(now - (HELD_DAYS + 1) * 86400.0)
    since = min(start, max(store.days)) if store.days else ""
    from_ts = (datetime.fromisoformat(since).timestamp() - 2 * 86400.0) if since else 0.0    # wide enough for any time zone
    records = await (await BS.store_for(hass)).async_records(since=from_ts)
    spots = _spots(coord)

    def work() -> dict[str, dict]:
        return LT.day_rows(LT.robovac_checks(records, _day) + (LT.spot_checks(day=day, **spots) if spots else []))
    rows = await hass.async_add_executor_job(work)
    if not records:
        since = "9999"                  # no reading to be had (none, or unreadable): every day kept stays
    old = store.days
    store.data = {"days": LT.kept(old, rows, since, day)}
    store.made = day
    if store.wrong:                     # once a day, as this is
        from .telemetry import bump  # noqa: PLC0415
        bump(hass, "adaptive:held_back")
    if store.days != old:
        await store.store.async_save(store.data)
    if (LT.week(store.days, day) or {"well": True})["well"]:
        return
    # Something to say: the Cleanup card's check brought up to date, so the Overview can name what it found (kept by
    # its inputs: nothing is worked out twice). Only with the robovac's readings, the evidence it goes by.
    if any(s in LT.ROBOVAC for row in store.days.values() for s in row):
        from . import cleanup  # noqa: PLC0415
        try:
            await cleanup.async_check(hass)
        except Exception:  # noqa: BLE001 - the card works it out when opened
            _quiet_error("location_truth:cleanup")


def _shaped(coord: Any, site: Any) -> Any:
    """The site as live positions are solved: with what they use of the drawn house's shape (house_shape.py)."""
    from .house_shape import shaped  # noqa: PLC0415
    return shaped(site, getattr(coord, "_shape", None))


def _spots(coord: Any) -> dict[str, Any] | None:
    """What the owner's spots are tested with, copied here on the event loop; None without the solver or any point."""
    from . import fabric_judge as fj  # noqa: PLC0415
    from . import fabric_refresh as fr  # noqa: PLC0415
    dom = coord.hass.data.get(DOMAIN, {})
    cal, mdl = dom.get(DATA_CALIBRATION), dom.get(DATA_MODEL)
    points = list((getattr(cal, "data", None) or {}).get("points") or [])
    if len(points) < LT.SPOTS_MIN or mdl is None or not hasattr(coord, "spatial_site"):
        return None
    from .house_shape import floors_answer, in_site  # noqa: PLC0415
    floors = floors_answer(fr.radio(coord.hass), in_site(getattr(coord, "_shape", None)))
    return {"points": points, "site": _shaped(coord, coord.spatial_site(list(mdl.scanner_positions_m() or {}), walls=mdl.rf_barriers_m() or [])),
            "weighed": (dict(mdl.room_geometry_m() or {}), tuple(floors["weights"])) if fr.floors_on(coord.hass) and floors.get("use") is True else None,
            "room_at": fj.rooms(dict(mdl.room_geometry_m() or {}), fr.innermost_on(coord.hass)), "kind": fr.in_use(cal),
            "pinned": sorted(pinned_keys(coord.hass, mdl.beacon_positions_m())), "excluded": cal.excluded_sources()}


# ── The Overview's line ───────────────────────────────────────────────────────

def _action(hass: HomeAssistant, days: dict[str, dict], day: str, source: str) -> dict | None:
    """The one thing most worth doing, or None. First a plan that gives rooms the wrong place or size (System Critics;
    everything after it is wrong with it), then calibration points the robovac's readings speak against (the Cleanup
    card), then the room PadSpan is least often right in. Never a receiver: the owner doesn't want to be asked where
    one is, and a guess about it is not a finding."""
    from . import cleanup  # noqa: PLC0415
    from .ws_diagnostics import geometry_critics  # noqa: PLC0415
    worst = next((c for c in geometry_critics(hass) if c["severity"] == "critical"), None)
    if worst:
        return {"kind": "plan", **{k: worst[k] for k in ("title", "title_key", "args", "go") if k in worst}}
    n = cleanup.points_listed(hass)
    if n:
        return {"kind": "points", "n": n, "go": {"to": "cleanup"}}
    room = LT.worst_room(days, day, source)
    return {"kind": "room", **room, "go": {"to": "calibrate"}} if room else None


async def async_health(hass: HomeAssistant, history: bool = False) -> dict[str, Any]:
    """{"week": location_truth.week's answer or None, "action": the one finding or None (none while all is well)};
    with history, "days" too: every day kept, without its rooms."""
    store = await async_get_store(hass)
    day = today()
    wk = LT.week(store.days, day)
    out: dict[str, Any] = {"week": wk, "action": None}
    if wk and not wk["well"]:
        try:
            out["action"] = _action(hass, store.days, day, wk["source"])
        except Exception:  # noqa: BLE001 - the score alone
            _quiet_error("location_truth:action")
    if history:
        out["days"] = {d: {s: {k: v for k, v in r.items() if k != "rooms"} for s, r in row.items()}
                       for d, row in store.days.items()}
    return out
