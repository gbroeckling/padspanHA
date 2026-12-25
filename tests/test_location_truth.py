# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""How often PadSpan is right, day by day (location_truth.py, location_truth_store.py), and what uses it.

- Truth is only a spot really known at that moment: the robovac's dock, pauses and proven stills by the Beacon program's
  own gates and PadSpan's own published answer, and the owner's calibration spots held out. Never a pinned beacon, a
  point PadSpan took by itself, or a thing that merely didn't move.
- A wrong floor is counted as one, and is never hidden by a place that is right on paper.
- The days: scored again while a reading can still be proven or taken back, kept a year, their rooms a month.
- Adaptive learning counts only where PadSpan is right; a room with no checks is exactly as before.
- The Overview's one thing to do is never a receiver.
"""

from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import cleanup, location_truth as LT, location_truth_store as ST, telemetry, ws_common
from custom_components.padspan_ha import fabric_judge as fj
from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import robot_beacon_store as BS
from custom_components.padspan_ha import ws_diagnostics, ws_factory_reset
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import (
    DATA_ADAPTIVE, DATA_CALIBRATION, DATA_LOCATION_TRUTH, DATA_MODEL, DOMAIN, LOCATION_TRUTH_STORE_KEY,
)
from custom_components.padspan_ha.heldout import SpatialSite
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
from tests.conftest import MockHass, MockStore
from tests.robot_beacon_world import DOCK, answer, outing, pause
from tests.test_room_speed_rules import _Walk, _coord

T0 = datetime(2026, 12, 10, 12, tzinfo=timezone.utc).timestamp()
DAY_S = 86400.0


def day_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).date().isoformat()


def dock(rid: str, ts: float = T0, said: tuple | None = None, oid: str | None = None, **robot) -> dict:
    """A dock reading as robot_beacon writes it; said: PadSpan's (x, y, room[, floor])."""
    r = pause(rid, *DOCK, "Office", ts=ts, outing=oid, dock_m=0.0, positions=0, answer=said)
    r["kind"] = "dock"
    r["robot"].update(status0="docked", status1="docked", **robot)
    r["gates"] = S.gates(r)
    return r


def row(n, floor, room, *, room_n=None, rooms=None, m=2.0) -> dict:
    return {"n": n, "floor": floor, "room_n": n if room_n is None else room_n, "room": room, "m": m, "rooms": rooms or {}}


# ── the robovac's checks ──────────────────────────────────────────────────────

def test_a_dock_reading_on_the_wrong_floor_is_a_wrong_floor_and_room_however_near():
    right, up = dock("bd_1"), dock("bd_2", said=(*DOCK, "Loft", "upper"))
    (a, b) = LT.robovac_checks([right, up], day_of)
    assert (a["floor_ok"], a["room_ok"], a["source"], a["day"]) == (True, True, "dock", "2026-12-10")
    assert (b["floor_ok"], b["room_ok"]) == (False, False) and b["err"] < 0.1      # right on paper, on another floor
    rows = LT.day_rows([a, b])["2026-12-10"]["dock"]
    assert (rows["n"], rows["floor"], rows["room_n"], rows["room"]) == (2, 1, 2, 1)
    assert rows["rooms"] == {"Office": [1, 2, 1], "Loft": [0, 0, 1]}


def test_a_dock_reading_counts_only_with_the_robovac_on_its_dock_and_its_tag_on_it():
    moved = outing("bo_m", {}, frame="moved")
    off = outing("bo_o", {}, came_off=True)
    fine = outing("bo_f", {})
    went = dock("bd_went", oid="bo_f")
    went["robot"]["status1"] = "cleaning"
    away = dock("bd_away", oid="bo_f")
    away["truth"]["dock_m"] = 6.3
    recs = [dock("bd_ok", oid="bo_f"), dock("bd_alarm") | {"tag_off": True}, dock("bd_moved", oid="bo_m"), dock("bd_off", oid="bo_o"),
            went, away, moved, off, fine]
    assert len(LT.robovac_checks(recs, day_of)) == 1
    assert S.dock_ok(recs[0]) and not S.dock_ok(went) and not S.dock_ok(away)
    # The owner's No for the clean before it (cleans before 2026-12-15 were asked) is the same as a fall shown: the one
    # rule for dock readings (S.dock_kept), which the location checks kept their own copy of until 2026-12-24.
    said_no = [dock("bd_no", oid="bo_n"), outing("bo_n", {}), answer("bo_n", False)]
    assert LT.robovac_checks(said_no, day_of) == []
    assert len(LT.robovac_checks([*said_no[:2], answer("bo_n", True)], day_of)) == 1


def test_a_pause_counts_by_the_programs_own_gates_and_only_with_an_answer():
    good, after_fall, skipped = pause("bp_1", 2.25, 1.25, "Kitchen", ts=T0), pause("bp_2", 3.0, 1.0, "Kitchen", ts=T0), \
        pause("bp_3", 1.0, 1.0, "Kitchen", ts=T0)
    skipped["polls"] = []                                   # PadSpan had no answer: no check, right or wrong
    nowhere = pause("bp_4", 9.0, 9.0, "", ts=T0, answer=(9.0, 9.0, "Hall"))
    o = outing("bo_00000001", {"bp_1": "proven", "bp_3": "proven", "bp_4": "proven"})
    after_fall["outing"] = "bo_00000002"
    fell = outing("bo_00000002", {"bp_2": "left_out"}, came_off=True)
    got = LT.robovac_checks([good, after_fall, skipped, nowhere, o, fell], day_of)
    assert [(c["source"], c["room"], c["room_ok"]) for c in got] == [("clean", "Kitchen", True), ("clean", "", None)]
    r = LT.day_rows(got)["2026-12-10"]["clean"]
    assert (r["n"], r["floor"], r["room_n"], r["room"]) == (2, 2, 1, 1)                 # no room drawn there: floor only


# ── the calibration spots, held out ───────────────────────────────────────────

RX = {"a": (0.5, 0.5, "main"), "b": (11.5, 0.5, "main"), "c": (0.5, 8.5, "main"), "d": (11.5, 8.5, "main"),
      "u": (0.5, 0.5, "upper"), "v": (11.5, 0.5, "upper"), "w": (0.5, 8.5, "upper"), "x": (11.5, 8.5, "upper")}
Z = {"main": 2.0, "upper": 5.0}
GEO = {n: {"type": "poly", "floor_id": f, "points_m": [[x, 0], [x + 6, 0], [x + 6, 9], [x, 9]]}
       for n, x, f in (("Kitchen", 0, "main"), ("Hall", 6, "main"), ("Loft", 0, "upper"), ("Den", 6, "upper"))}


def _site() -> SpatialSite:
    return SpatialSite(positions=dict(RX), fit_sources=set(RX), ref=-59.0, n_exp=2.2, stack_idx={"main": 0, "upper": 1},
                       abs_z={s: Z[p[2]] for s, p in RX.items()}, floor_bases={"main": 0.0, "upper": 3.0}, dev_h=1.0, max_range_m=40.0)


def _pt(i: int, x: float, y: float, floor: str, label: str = "Phone", who: str = "phone", heard_on: str | None = None) -> dict:
    """Read on `floor`, or as if it were on heard_on."""
    on = heard_on or floor
    reads = []
    for s, (rx, ry, rf) in RX.items():
        d = math.sqrt((x - rx) ** 2 + (y - ry) ** 2 + (Z[rf] - (0.0 if on == "main" else 3.0) - 1.0) ** 2)
        v = -59.0 - 22.0 * math.log10(d) - (0.0 if rf == on else 15.0)
        reads.append({"source": s, "name": s, "mean_rssi": round(v, 1), "rssi_samples": [v] * 3, "sample_count": 3})
    return {"id": f"p{i}", "device_id": who, "label": label, "x_m": x, "y_m": y, "floor_id": floor, "room": "", "weight": 1.0,
            "collected_at": "2026-11-01T00:00:00+00:00", "scanner_readings": reads}


def _spots(n: int = 12, **kw) -> list[dict]:
    rng = random.Random(4)
    return [_pt(i, rng.uniform(1, 11), rng.uniform(1, 8), "main" if i % 2 else "upper", **kw) for i in range(n)]


def _spot_checks(points, **kw) -> list[dict]:
    return LT.spot_checks(points, _site(), fj.rooms(GEO), "lines", "2026-12-10", **kw)


def test_the_spots_guess_their_floor_by_the_live_rule():
    got = LT.day_rows(_spot_checks(_spots()))["2026-12-10"]["spots"]
    assert got["n"] == got["floor"] == 12 and got["room"] >= 10
    # One read as if it were upstairs: heldout.py, told the floor, could not see it.
    bad = _pt(50, 3.0, 4.0, "main", heard_on="upper")
    worse = LT.day_rows(_spot_checks(_spots() + [bad]))["2026-12-10"]["spots"]
    assert (worse["n"], worse["floor"]) == (13, 12) and worse["rooms"]["Loft"][2] >= got["rooms"]["Loft"][2] + 1
    assert LT.live_floor({"a": -80.0, "b": -80.0, "u": -50.0, "v": -52.0}, RX) == "upper"


def test_only_the_owners_own_spots_are_truth():
    auto = [_pt(100 + i, 2.0, 2.0, "main", label="[auto] Keys", who="keys") for i in range(20)]
    robot = [_pt(200 + i, 1.0 + i, 5.0, "main", label="[robot] bo_1 Kitchen", who="robot") for i in range(9)]
    pinned = [_pt(300 + i, 9.0, 1.0 + i, "main", who="ble:AA:BB") for i in range(5)]
    assert len(_spot_checks(_spots() + auto + robot + pinned, pinned=["aa:bb"])) == 12       # "ble:" on one side only
    assert len(_spot_checks(_spots() + pinned)) == 17
    assert _spot_checks(_spots(9) + auto + robot) == []                                     # a house with few spots: nothing


# ── the days ──────────────────────────────────────────────────────────────────

def test_the_days_that_can_still_change_are_scored_again_and_the_rest_kept():
    days = {"2026-12-01": {"dock": row(2, 2, 2)}, "2026-12-08": {"dock": row(1, 1, 1), "spots": row(20, 10, 5)},
            "2026-12-09": {"clean": row(3, 3, 3)}}
    rows = {"2026-12-01": {"dock": row(9, 0, 0)}, "2026-12-08": {"dock": row(1, 0, 0)}, "2026-12-10": {"spots": row(21, 11, 6)}}
    got = LT.kept(days, rows, "2026-12-05", "2026-12-10")
    assert got["2026-12-01"]["dock"]["n"] == 2                       # older than a reading can change: as it was
    assert got["2026-12-08"] == {"dock": row(1, 0, 0), "spots": row(20, 10, 5)}
    assert "2026-12-09" not in got and got["2026-12-10"] == {"spots": row(21, 11, 6)}      # its readings taken back


def test_a_year_of_days_and_a_month_of_rooms():
    today = "2026-12-14"
    days = {(datetime(2026, 12, 14) - timedelta(days=i)).date().isoformat(): {"dock": row(2, 2, 2, rooms={"Office": [2, 2, 2]}),
                                                                              "spots": row(40, 30, 20)} for i in range(500)}
    got = LT.kept(days, {}, "9999", today)
    assert len(got) == LT.KEEP_DAYS and min(got) == "2025-12-14"
    assert sum("rooms" in r["dock"] for r in got.values()) == LT.ROOM_DAYS
    assert len(json.dumps(got)) < 80_000


def test_a_week_is_the_robovacs_checks_else_the_spots_of_one_day():
    days = {f"2026-12-{d:02d}": {"dock": row(2, 1, 1), "spots": row(20, 19, 18)} for d in range(1, 15)}
    w = LT.week(days, "2026-12-14")
    assert w == {"source": "robovac", "checks": 14, "floor_pc": 50, "room_pc": 50, "well": False}
    spots = {d: {"spots": r["spots"]} for d, r in days.items()}
    assert LT.week(spots, "2026-12-14") == {"source": "spots", "checks": 20, "floor_pc": 95, "room_pc": 90, "well": True}
    assert LT.week(days, "2026-12-30") is None                                      # nothing this week
    assert LT.week({"2026-12-14": {"dock": row(4, 0, 0), "spots": row(9, 0, 0)}}, "2026-12-14") is None      # too few to say
    few_rooms = {"2026-12-14": {"dock": row(6, 6, 0, room_n=2)}}
    assert LT.week(few_rooms, "2026-12-14")["room_pc"] is None and LT.week(few_rooms, "2026-12-14")["well"]


def test_a_rooms_learning_is_held_back_only_on_enough_published_answers():
    def days(right, there, said, n_days=2, source="clean"):
        """The counts spread over n_days."""
        out = {}
        for i in range(n_days):
            share = [v // n_days + (1 if i < v % n_days else 0) for v in (right, there, said)]
            out[f"2026-12-{10 + i}"] = {source: row(5, 5, 0, rooms={"Den": share})}
        return out
    today = "2026-12-14"
    assert LT.wrong_rooms(days(4, 10, 4), today) == {"Den"}
    assert LT.wrong_rooms(days(2, 2, 12), today) == {"Den"}             # said there though the thing was elsewhere
    assert LT.wrong_rooms(days(8, 10, 10), today) == frozenset()        # right in 8 of 10 both ways: often enough
    assert LT.wrong_rooms(days(7, 10, 10), today) == frozenset()        # 7 in 10 is over two thirds, whichever way
    assert LT.wrong_rooms(days(6, 10, 7), today) == {"Den"}             # 6 in 10 of the times it was there is not
    assert LT.wrong_rooms(days(0, 9, 0), today) == frozenset()          # nine checks: too few
    assert LT.wrong_rooms(days(0, 30, 0, n_days=1), today) == frozenset()          # one bad day
    assert LT.wrong_rooms(days(0, 30, 0, source="spots"), today) == frozenset()    # the spots say nothing of what is published
    assert LT.wrong_rooms(days(4, 10, 4), "2027-02-01") == frozenset()  # a month on, forgotten


def test_the_room_named_is_the_one_least_often_right():
    days = {"2026-12-13": {"clean": row(20, 20, 5, rooms={"Den": [1, 6, 1], "Hall": [2, 5, 9], "Loft": [0, 4, 0], "Attic": [5, 6, 5]}),
                           "spots": row(40, 30, 10, rooms={"Porch": [1, 7, 1]})}}
    assert LT.worst_room(days, "2026-12-14", "robovac") == {"room": "Den", "right": 1, "there": 6}
    assert LT.worst_room(days, "2026-12-14", "spots") == {"room": "Porch", "right": 1, "there": 7}
    assert LT.worst_room({}, "2026-12-14", "robovac") is None


def test_a_renamed_room_keeps_its_counts():
    days = {"2026-12-13": {"clean": row(2, 2, 1, rooms={"Den": [1, 2, 1]}), "spots": {k: v for k, v in row(2, 2, 1).items() if k != "rooms"}}}
    assert LT.rename_room(days, "Den", "Study") == 1 and days["2026-12-13"]["clean"]["rooms"] == {"Study": [1, 2, 1]}


# ── the store and the daily run ───────────────────────────────────────────────

class _Store(MockStore):
    saves = 0

    async def async_save(self, data):
        type(self).saves += 1
        self._data = json.loads(json.dumps(data))


@pytest.fixture
def house(tmp_path, monkeypatch):
    """An install with the Beacon program's records on disk, the clock in hand and no calibration."""
    clock = SimpleNamespace(t=T0)
    monkeypatch.setattr(ST, "_now", lambda: clock.t)
    monkeypatch.setattr(ST.time, "monotonic", lambda: clock.t)
    monkeypatch.setattr(BS, "_now", lambda: clock.t)
    _Store.saves = 0
    disk = _Store()
    monkeypatch.setattr("homeassistant.helpers.storage.Store", lambda *_a, **_k: disk)
    hass = MockHass(tmp_path)
    beacon = BS.BeaconStore(hass)
    beacon.store = MockStore()
    hass.data = {DOMAIN: {BS.DATA_STORE: beacon}}
    tasks = []
    hass.async_create_background_task = lambda coro, _name: tasks.append(coro)
    checked = []

    async def check(_hass, force=False):
        checked.append(force)
    monkeypatch.setattr(cleanup, "async_check", check)
    return SimpleNamespace(hass=hass, coord=SimpleNamespace(hass=hass), clock=clock, beacon=beacon, disk=disk, tasks=tasks,
                           checked=checked)


async def _looks(h, n=1, step=ST.LOOK_S):
    for _ in range(n):
        ST.watch(h.coord)
        while h.tasks:
            await h.tasks.pop(0)
        h.clock.t += step


async def test_a_house_with_no_checks_sees_nothing_and_gets_no_file(house):
    await _looks(house, 300)                                           # two days
    assert _Store.saves == 0 and house.disk._data is None and house.checked == []
    st = house.hass.data[DOMAIN][DATA_LOCATION_TRUTH]
    assert st.days == {} and st.wrong == frozenset()
    assert await ST.async_health(house.hass) == {"week": None, "action": None}


async def test_it_is_worked_out_once_a_day_after_the_dock_reading(house, monkeypatch):
    made = []
    real = ST.async_make

    async def make(coord, store):
        made.append(datetime.fromtimestamp(house.clock.t, timezone.utc).strftime("%d %H:%M"))
        await real(coord, store)
    monkeypatch.setattr(ST, "async_make", make)
    await _looks(house, 2 * 24 * 12, step=300.0)
    assert len(made) == 3 and made[0].startswith("10 12") and all(m[3:] in ("03:30", "03:35", "03:40") for m in made[1:]), made


async def test_a_failure_waits_and_the_poll_never_hears_of_it(house, monkeypatch):
    tries = []

    async def broken(*_a):
        tries.append(house.clock.t)
        raise OSError("disk")
    monkeypatch.setattr(ST, "async_make", broken)
    await _looks(house, 12)                                            # two hours
    assert len(tries) == 2 and tries[1] - tries[0] >= ST.RETRY_S


async def test_a_clean_written_days_later_counts_on_the_day_of_the_reading(house):
    b = house.beacon
    await b.async_append(pause("bp_1", 2.25, 1.25, "Kitchen", ts=T0))
    await b.async_append(dock("bd_1", ts=T0 + 600))
    await _looks(house, 2)
    st = house.hass.data[DOMAIN][DATA_LOCATION_TRUTH]
    assert set(st.days["2026-12-10"]) == {"dock"} and house.disk._data == {"days": st.days}
    house.clock.t = T0 + 3 * DAY_S
    await b.async_append(outing("bo_00000001", {"bp_1": "proven"}, ts=house.clock.t))
    await _looks(house, 2)
    assert set(st.days["2026-12-10"]) == {"dock", "clean"} and st.days["2026-12-10"]["clean"]["n"] == 1


async def test_unreadable_readings_leave_the_days_as_they_are(house, monkeypatch):
    for i in range(6):
        await house.beacon.async_append(dock(f"bd_{i}", ts=T0 - i * DAY_S))
    await _looks(house, 2)
    st = house.hass.data[DOMAIN][DATA_LOCATION_TRUTH]
    before = json.loads(json.dumps(st.days))
    assert len(before) == 6

    async def none(*_a, **_k):
        return []
    monkeypatch.setattr(house.beacon, "async_records", none)
    house.clock.t = T0 + DAY_S
    await _looks(house, 2)
    assert st.days == before and st.made == "2026-12-11"


async def test_wrong_days_name_the_room_and_ask_the_cleanup_check_once(house):
    for i in range(12):
        said = (*DOCK, "Loft", "upper") if i % 3 else None
        await house.beacon.async_append(dock(f"bd_{i}", ts=T0 - i * DAY_S / 2, said=said))
    await _looks(house, 3)
    st = house.hass.data[DOMAIN][DATA_LOCATION_TRUTH]
    assert st.wrong == {"Office"}, "Loft was said 8 times: under ENOUGH"
    assert house.checked == [False]                                    # kept by its own inputs, never forced
    got = await ST.async_health(house.hass, history=True)
    assert got["week"]["source"] == "robovac" and not got["week"]["well"]
    assert got["action"] == {"kind": "room", "room": "Office", "right": 4, "there": 12, "go": {"to": "calibrate"}}
    assert "rooms" not in got["days"]["2026-12-10"]["dock"] and got["days"]["2026-12-10"]["dock"]["n"] >= 1


async def test_the_calibration_spots_are_scored_with_the_houses_own_solver(house):
    cal = CalibrationStore.__new__(CalibrationStore)
    cal.data = {"points": _spots(), "model": {}}
    mdl = SimpleNamespace(scanner_positions_m=lambda: {s: {"x_m": p[0], "y_m": p[1], "floor_id": p[2]} for s, p in RX.items()},
                          rf_barriers_m=lambda: [], room_geometry_m=lambda: GEO, beacon_positions_m=lambda: {})
    cal.excluded_sources = lambda: frozenset()
    cal.path_loss_by_source = lambda: {}
    house.hass.data[DOMAIN].update({DATA_CALIBRATION: cal, DATA_MODEL: mdl})
    house.coord.spatial_site = lambda _s, walls=None: _site()
    before = json.dumps(cal.data)
    await _looks(house, 2)
    st = house.hass.data[DOMAIN][DATA_LOCATION_TRUTH]
    assert st.days["2026-12-10"]["spots"]["n"] == 12 and st.wrong == frozenset()
    assert json.dumps(cal.data) == before, "measuring changes no point"


def test_a_restored_file_holds_only_rows_that_are_rows(house):
    st = ST.LocationTruthStore(house.hass)
    st.data = {"days": {"2026-12-10": {"dock": row(2, 2, 2, rooms={"Den": [1, 2, 3], "Bad": [1, "x"]}), "tv": row(1, 1, 1), "clean": {"n": "3"}},
                        "yesterday": {"dock": row(1, 1, 1)}, "2026-12-11": None}}
    assert st.days == {"2026-12-10": {"dock": row(2, 2, 2, rooms={"Den": [1, 2, 3]})}}
    for junk in (None, [], {"days": []}, {"days": None}):
        st.data = junk
        assert st.days == {}


def test_backups_carry_it_and_a_factory_reset_empties_it():
    assert LOCATION_TRUTH_STORE_KEY in ws_common._ALL_STORE_KEYS and LOCATION_TRUTH_STORE_KEY in ws_common._BACKUP_ONLY_ONCE_WRITTEN
    assert ws_common._DATA_KEY_MAP[LOCATION_TRUTH_STORE_KEY] == DATA_LOCATION_TRUTH
    from pathlib import Path
    src = Path(ws_factory_reset.__file__).read_text(encoding="utf-8")
    assert '_St(hass, 1, LOCATION_TRUTH_STORE_KEY).async_save({"days": {}})' in src and 'lt_obj.data = {"days": {}}' in src


# ── the one thing to do ───────────────────────────────────────────────────────

def test_one_finding_the_plan_first_then_the_points_then_the_room_and_never_a_receiver(monkeypatch):
    days = {"2026-12-13": {"clean": row(9, 9, 1, rooms={"Den": [1, 6, 1]})}}
    plans = [{"severity": "info", "title": "a"}, {"severity": "critical", "title": "Big", "title_key": "Big {plan}", "args": {"plan": "x"},
                                                  "message": "m", "go": {"to": "layout", "floor_id": "main"}}]
    listed = {"points": [1, 2, 3], "radios": [1, 2, 3, 4]}
    monkeypatch.setattr(ws_diagnostics, "geometry_critics", lambda _h: plans)
    monkeypatch.setattr("custom_components.padspan_ha.vacuum_import.licensed", lambda _h: True)
    hass = SimpleNamespace(data={DOMAIN: {cleanup.DATA_KEPT: ("key", listed)}})
    ask = lambda: ST._action(hass, days, "2026-12-14", "robovac")        # noqa: E731
    assert ask() == {"kind": "plan", "title": "Big", "title_key": "Big {plan}", "args": {"plan": "x"}, "go": {"to": "layout", "floor_id": "main"}}
    plans.clear()
    assert ask() == {"kind": "points", "n": 3, "go": {"to": "cleanup"}}
    listed["points"] = []                                                # only receivers suspected: not said
    assert ask()["kind"] == "room" and ask()["room"] == "Den"
    days.clear()
    assert ask() is None


def test_the_geometry_critics_name_no_receiver():
    import inspect
    src = inspect.getsource(ws_diagnostics.geometry_critics)
    assert '"to": "receivers"' not in src and src.count("critics.append") == 5


async def test_all_is_well_says_nothing_to_do(house):
    for i in range(6):
        await house.beacon.async_append(dock(f"bd_{i}", ts=T0 - i * DAY_S))
    await _looks(house, 2)
    got = await ST.async_health(house.hass)
    assert got["week"]["well"] and got["action"] is None and house.checked == []


# ── adaptive learning counts only where PadSpan is right ──────────────────────

def _truth(c: PresenceCoordinator, *wrong: str) -> None:
    c.hass.data[DOMAIN][DATA_LOCATION_TRUTH] = SimpleNamespace(wrong=frozenset(wrong))


def _learned(c: PresenceCoordinator, best: str = "B") -> MagicMock:
    ad = MagicMock()
    ad.maturity.return_value = 1.0
    ad.score_rooms.return_value = {best: 0.95}
    ad.transition_prior.return_value = {"B": 1.0}
    ad.learned_floor_attenuation.return_value = None
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = ad
    return ad


def _shown(*wrong: str) -> list[str | None]:
    """A still device nearest A, with learning that speaks for B."""
    c = _coord({"adaptive_learning_enabled": True})
    _learned(c)
    if wrong != ("no store",):
        _truth(c, *wrong)
    w = _Walk(c)
    return [w.poll({"sa": -62.0, "sb": -63.0}) for _ in range(20)]


def test_the_tie_break_never_speaks_for_a_room_padspan_is_often_wrong_about():
    as_before = _shown("no store")
    assert as_before[-1] == "B"                                         # learning as it always worked
    assert _shown() == as_before and _shown("Z") == as_before           # no checks, or another room's: no difference
    assert _shown("B")[-1] == "A"


def test_the_moves_learned_to_or_from_such_a_room_do_not_count():
    c = _coord({"adaptive_learning_enabled": True})
    _learned(c)
    assert c._usual_move("A", "B")
    _truth(c, "B")
    assert not c._usual_move("A", "B") and not c._usual_move("B", "A")
    _truth(c, "Z")
    assert c._usual_move("A", "B")
    close = {"A": -60.0, "B": -61.0}
    assert c._fusion_nudge("A", "C", close) == "B"
    _truth(c, "B")
    assert c._fusion_nudge("A", "C", close) == "A"
    _truth(c, "C")                                                      # where it left from
    assert c._fusion_nudge("A", "C", close) == "A"


@pytest.mark.parametrize("wrong, learns", [(None, True), ((), True), (("A",), False), (("B",), True)])
def test_nothing_more_is_learned_of_such_a_room(wrong, learns):
    c = _coord({"adaptive_learning_enabled": True})
    ad = _learned(c, best="A")
    c.is_identified_object = lambda _k: True
    c._room_corroborated = lambda _r: None
    if wrong is not None:
        _truth(c, *wrong)
    w = _Walk(c)
    assert w.settle({"sa": -60.0, "sb": -85.0}, polls=40) == "A"
    assert bool(ad.observe.call_count) is learns
    assert not ad.async_reset.called, "nothing learned is deleted"


# ── the opt-in report ─────────────────────────────────────────────────────────

def test_the_report_carries_closed_words_only():
    days = {"2026-12-14": {"clean": row(10, 9, 6, rooms={"Den": [1, 2, 3]})}}
    b = LT.report_buckets(days, "2026-12-14")
    assert b == {"by": "robovac", "floor": "85_95", "room": "50_70"}
    assert LT.report_buckets({}, "2026-12-14") is None
    telemetry._check_load_sections({"env": {"location_truth": b}})
    for bad in ({"by": "Den"}, {"floor": "94"}, {"rooms": {}}, "85_95"):
        with pytest.raises(ValueError, match="location_truth"):
            telemetry._check_load_sections({"env": {"location_truth": bad}})
