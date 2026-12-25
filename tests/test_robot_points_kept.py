# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A clean's calibration points, however it goes (2026-12-15, the owner: "no excuse for always losing any calibration
points gained", and "Why do you keep thinking you dropped the beacon"): they go in as it cleans, and an error, a restart,
a program switched off or a dock never reached loses at most the reading going. And where there IS evidence that the tag
came off, nothing read from it lying on the floor stays in, whatever happens after. The nine cases of the review of the
first version are here, each failing on it."""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import tests.robot_beacon_rig as R
from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import vacuum_use as vu
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DOMAIN
from tests.conftest import MockStore
from tests.robot_beacon_rig import DOCK, FLOOR, RX, rssi_at
from tests.test_robot_calibration_slider import _an_old_clean, _points, _until, house  # noqa: F401

LIE = (7.0, 0.8)


async def go(rig, n):
    for _ in range(n):
        await rig.tick()
        await rig.drain()


async def still(rig, n=3):
    for _ in range(n):
        await rig.tick(move=False)
        await rig.drain()


async def error(rig, secs):
    rig.robot.status, rig.robot.error = "error", "Brush"
    for _ in range(max(1, secs // 10)):
        await rig.tick(move=False)
        await rig.drain()
    rig.robot.status, rig.robot.error = "cleaning", None


async def start(rig, level="heavy"):
    """A clean going, its first pause made."""
    rig.vs.data["robot"]["level"] = level
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    rig.eng.start()
    rig.mark()
    rig.begin()


async def first_pause(rig, more=3):
    await rig.until_reading()
    await rig.drain()
    await go(rig, more)


async def home(rig) -> dict:
    await rig.dock()
    await rig.drain()
    return (await rig.records("outing"))[-1]


def lying(cal) -> list:
    """Points whose readings are not those of the place they stand for: read from a tag lying somewhere else."""
    out = []
    for p in cal.points:
        got = {r["source"]: r["median"] for r in p["scanner_readings"]}
        if max(abs(got[s] - rssi_at(p["x_m"], p["y_m"], s)) for s in got) > 4:
            out.append((p["x_m"], p["y_m"]))
    return out


def twice(cal) -> int:
    at = [(p["x_m"], p["y_m"]) for p in cal.points]
    return len(at) - len(set(at))


async def restart(rig, *, disk=False):
    """Home Assistant killed and started again: a new engine over what was saved (disk: the beacon store read anew)."""
    for t in rig.tasks:
        t.cancel()
    await asyncio.gather(*rig.tasks, return_exceptions=True)
    rig.tasks.clear()
    if disk:
        st = rb.BS.BeaconStore(rig.hass)
        st.store = rig.store.store
        await st.async_load()
        rig.hass.data[DOMAIN][rb.BS.DATA_STORE] = rig.store = st
    rig.vs._beacon = None
    rig.pc.listeners.clear()
    rig.tracked.clear()
    rig.eng = rb.beacon_for(rig.vs)
    rig.eng.start()
    await rig.drain()


async def night(rig):
    rx = {s: [[t, 2, round(rssi_at(*DOCK, s) + 0.3 * ((t % 3) - 1), 1)] for t in range(5, 100)] for s in RX}
    await rig.store.async_append({"v": 1, "kind": "dock", "id": "bd_night", "ts": rig.t - 3600.0, "when": "night", "outing": None,
                                  "truth": {"x_m": DOCK[0], "y_m": DOCK[1], "floor_id": FLOOR},
                                  "readings": {"t0": 0, "sampler": "every", "rx": rx}})


# ── as it goes ──────────────────────────────────────────────────────────────

async def test_points_go_in_as_it_cleans_with_one_backup_and_the_end_adds_only_what_is_left(house):  # noqa: F811
    rig, cal, backups, _told = house
    await start(rig)
    await first_pause(rig)
    assert len(cal.points) == 1 and backups == ["robot_beacon"] and await rig.records("outing") == []
    assert rig.cfg["outing_open"]["frame"] == "ok" and rig.cfg["outing_open"]["came_off"] is False
    await still(rig)
    await go(rig, int(rb.SAVE_EVERY_S // 10) + 2)
    assert len(cal.points) > 1                                              # the still, a few minutes on
    n = len(cal.points)
    out = await home(rig)
    assert len(cal.points) >= n and twice(cal) == 0 and backups == ["robot_beacon"]
    entry = rig.store.data["added"][out["id"]]
    assert entry["n"] == len(cal.points) and entry["ended"] == out["ended"]
    assert len([o for o in await rig.records("outing") if o["id"] == out["id"]]) == 1, "one record of the clean, at its end"
    assert (await rig.eng.async_undo_points(out["id"]))["removed"] == entry["n"] and cal.points == []


async def test_an_undo_while_it_cleans_takes_them_out_and_they_stay_out(house):  # noqa: F811
    rig, cal, _b, _told = house
    await start(rig)
    await first_pause(rig)
    oid = rig.eng.o["id"]
    assert (await rig.eng.async_undo_points(oid))["removed"] == 1 and cal.points == []
    await first_pause(rig)
    await home(rig)
    assert cal.points == []


@pytest.mark.parametrize("how", ["dock", "off", "undo"])
async def test_the_end_or_an_undo_during_a_slow_save_adds_nothing_twice(house, monkeypatch, how):  # noqa: F811
    rig, cal, _b, _told = house

    async def slow(*a, **k):
        for _ in range(200):
            await asyncio.sleep(0)
        return "bk"
    monkeypatch.setattr(ws_backup, "_auto_backup", slow)
    await start(rig)
    await rig.until_reading()
    oid = rig.eng.o["id"]
    while rig.eng.r is not None:
        await asyncio.sleep(0)
    for _ in range(30):
        await asyncio.sleep(0)
    if how == "off":
        await rig.eng.async_set({"on": False})
    elif how == "undo":
        try:
            await rig.eng.async_undo_points(oid)
        except rb.vr.RunRefused:
            pass
    await rig.dock()
    await rig.drain()
    assert twice(cal) == 0 and len(cal.points) == (0 if rig.store.data["added"][oid].get("undone") else 1)


# ── restarts ────────────────────────────────────────────────────────────────

async def test_a_restart_keeps_the_points_and_adds_the_rest_once(house):  # noqa: F811
    rig, cal, _b, _told = house
    await start(rig)
    await first_pause(rig, 2)
    await still(rig)
    await go(rig, 2)
    oid, n = rig.eng.o["id"], len(cal.points)
    await restart(rig, disk=True)
    assert len(cal.points) == n + 1 and twice(cal) == 0                     # the still not saved yet among them
    out = [o for o in await rig.records("outing") if o["id"] == oid][-1]
    assert out["ended_by"] == "restart" and out["frame"] == "ok" and out["came_off"] is False
    assert (await rig.eng.async_earlier())["cleans"] == []
    assert (await rig.eng.async_undo_points(oid))["removed"] == n + 1 and cal.points == []


@pytest.mark.parametrize("comes", [True, False])
async def test_calibration_still_loading_after_a_restart_is_waited_for_and_never_forgotten(house, comes):  # noqa: F811
    rig, cal, _b, _told = house
    rig.store.data.setdefault("judged", {})["1"] = rb.JUDGE_V                # an earlier look had found nothing
    await start(rig)
    dom = rig.hass.data[DOMAIN]
    dom.pop(DATA_CALIBRATION)
    await first_pause(rig)
    assert rb.status_block(rig.hass, rig.vs)["points"]["again"] is True
    if comes:
        rig.at(60.0, lambda: dom.__setitem__(DATA_CALIBRATION, cal))
    await restart(rig)
    if comes:
        assert len(cal.points) == 1
        return
    assert cal.points == []
    dom[DATA_CALIBRATION] = cal
    assert rb.status_block(rig.hass, rig.vs)["points"]["again"] is True, "the card offers it"
    (c,) = (await rig.eng.async_earlier())["cleans"]
    assert c["n"] == 1 and (await rig.eng.async_earlier(c["outing"]))["added"] == 1 == len(cal.points)
    assert rb.status_block(rig.hass, rig.vs)["points"]["again"] is False


@pytest.mark.parametrize("paused", [True, False])
async def test_a_robot_left_paused_goes_on_before_the_points_are_added_and_its_clean_is_left_alone(house, monkeypatch, paused):  # noqa: F811
    rig, cal, _b, _told = house
    await start(rig)
    await first_pause(rig)
    old, resumed = rig.eng.o["id"], []
    if paused:                                                               # Home Assistant went down in the middle of one
        rig.cfg["open"] = {"rec": "bp_0a0b0c0d", "outing": old, "sent": rig.t - 50, "until": rig.t + 55.0, "x_m": rig.robot.x,
                           "y_m": rig.robot.y, "floor_id": "main", "room": "Kitchen", "job": {}, "asked": False}
        rig.robot.status = "paused"
    sent = len(rig.sent("resume"))

    async def slow(*a, **k):
        for _ in range(80):
            await asyncio.sleep(0)
        await rig.tick()                                                     # it cleans on while the backup is made
        for _ in range(80):
            await asyncio.sleep(0)
        resumed.append(len(rig.sent("resume")) - sent)
        return "bk"
    monkeypatch.setattr(ws_backup, "_auto_backup", slow)
    cal.points.clear()
    rig.store.data["added"].clear()                                          # its points still to go in
    await restart(rig)
    await go(rig, 2)
    assert resumed == [1 if paused else 0] and len(cal.points) == 1
    assert rig.eng.o["id"] != old and (rig.cfg["outing_open"] or {}).get("id") == rig.eng.o["id"]


# ── with evidence that the tag came off ─────────────────────────────────────

@pytest.mark.parametrize("second", [False, True])
async def test_points_saved_before_the_dock_shows_it_gone_come_out_and_no_second_error_hides_them(house, monkeypatch, second):  # noqa: F811
    rig, cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 1e9)                            # the check through the drive says nothing
    await night(rig)
    await start(rig)
    await first_pause(rig, 4)
    rig.lying = LIE
    await still(rig)
    await go(rig, 2)
    await error(rig, 50)
    assert lying(cal) != []                                                  # nothing had shown it yet
    await go(rig, 2)
    if second:
        await error(rig, 10)
        await go(rig, 1)
    out = await home(rig)
    assert out["came_off"] is True and lying(cal) == []


@pytest.mark.parametrize("level", ["heavy", "medium"])
async def test_a_tag_put_back_proves_nothing_of_what_was_read_while_it_lay(house, monkeypatch, level):  # noqa: F811
    rig, cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    await start(rig, level)
    await first_pause(rig)
    rig.lying = LIE
    if level == "heavy":
        await still(rig)
        await go(rig, 1)
    else:
        await rig.until_reading()
        await rig.drain()
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    await go(rig, 6)
    rig.lying = None
    await rig.eng.async_act("beacon_tag_back")
    for _ in range(4):
        await go(rig, 5)
        await still(rig)
    await home(rig)
    assert lying(cal) == []


@pytest.mark.parametrize("end", ["dock", "restart"])
async def test_a_clean_begun_under_the_alarm_gives_nothing_until_the_tag_is_back(house, monkeypatch, end):  # noqa: F811
    rig, cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    rig.cfg["tag_off"] = {"since": "2026-12-11T10:00:00+00:00", "how": "live", "outing": "bo_old", "room": "", "told": "bo_old"}
    await start(rig)
    rig.lying = LIE
    await go(rig, 5)
    await still(rig)
    await go(rig, 4)
    if end == "restart":
        rig.cfg["outing_open"]["frame"] = "ok"
        await restart(rig)
    else:
        one, real = next(iter(RX)), R.rssi_at
        monkeypatch.setattr(R, "rssi_at", lambda x, y, s: real(x, y, s) - (3.0 if s == one else 0.0))
        await home(rig)
    assert cal.points == []
    data, outs, ans = S.split(await rig.records())
    assert [r["id"] for r in data if r.get("outing") and S.tag_ok(r, outs, ans)] == []


async def test_its_readings_count_from_the_moment_the_owner_says_it_is_back(house, monkeypatch):  # noqa: F811
    rig, cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 1e9)
    rig.cfg["tag_off"] = {"since": "2026-12-11T10:00:00+00:00", "how": "live", "outing": "bo_old", "room": "", "told": "bo_old"}
    await start(rig)
    rig.lying = LIE
    await go(rig, 5)
    await still(rig)
    await go(rig, 2)
    rig.lying = None
    await rig.eng.async_act("beacon_tag_back")
    await first_pause(rig)
    out = await home(rig)
    assert len(cal.points) >= 1 and lying(cal) == [] and out["came_off"] is False and "left_out" in out["tag"].values()


@pytest.mark.parametrize("back", [True, False])
async def test_a_restart_never_forgets_that_the_tag_came_off(house, monkeypatch, back):  # noqa: F811
    rig, cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    await start(rig)
    await first_pause(rig)
    rig.lying = LIE
    await still(rig)
    await go(rig, 2)
    if not back:
        await error(rig, 50)
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    oid = rig.eng.o["id"]
    if back:
        rig.lying = None
        await rig.eng.async_act("beacon_tag_back")
        await rig.drain()
    await restart(rig)
    out = [o for o in await rig.records("outing") if o["id"] == oid][-1]
    assert out["came_off"] is True and lying(cal) == []


@pytest.mark.parametrize("case", ["backed", "no_backup", "gone_meanwhile"])
async def test_good_points_are_never_touched_when_the_others_come_out(house, monkeypatch, case):  # noqa: F811
    """The bad ones come out after a backup of their own, in the clean's slot: the one from before its first point
    holds none of them (the review of 2026-12-24). None could be made: they come out all the same, counted, and
    nothing is added in their place. The count says what happened: points that left with no backup. A backup refused
    while its points were taken out meanwhile (found gone when read again) took nothing out without one: not counted."""
    rig, cal, slots, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    await start(rig)
    await first_pause(rig)
    for _ in range(3):
        await go(rig, 5)
        await still(rig)
    await go(rig, 4)
    await error(rig, 50)
    known = {str(p["id"]) for p in cal.points}
    rig.lying = LIE
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    good = set(rig.eng.o["known"])
    at_out: list = []
    real_out = vu.async_take_out

    async def take_out(c, runs, run, only=None, *, backup):
        at_out.append(list(slots))
        if case == "gone_meanwhile":
            asked = backup

            async def backup():
                await asked()
                c.points = [p for p in c.points if str(p["id"]) not in (only or set())]
        return await real_out(c, runs, run, only, backup=backup)
    monkeypatch.setattr(vu, "async_take_out", take_out)
    if case != "backed":
        async def fail(*a, **k):
            return None
        monkeypatch.setattr(ws_backup, "_auto_backup", fail)
    before = len(slots)
    out = await home(rig)
    entry = rig.store.data["added"][out["id"]]
    assert known and set(entry["pts"]) <= good and len(cal.points) == entry["n"] == len(entry["pts"]) > 0
    assert {str(p["id"]) for p in cal.points} <= known and len(known) > len(cal.points)
    assert at_out and all(len(s) == before for s in at_out)                 # no backup before the take-out was asked
    if case == "backed":
        # A slot of its own: in the clean's (robot_beacon) it pushed out the backups from before the cleans' first
        # points after one and a half cleans, not three.
        assert slots[before:] == ["robot_beacon_take_back"]
    assert ("robot_dwell:take_back_not_backed_up" in rig.counted) == (case == "no_backup")


_REAL_AUTO_BACKUP = ws_backup._auto_backup        # the house fixture stands in for it; these tests run the real one


class _HAStore:
    """Home Assistant's Store as it behaves around a stop (helpers/storage.py): a save while Home Assistant is stopping
    is kept in that object for the final write, and only that object's load sees it (anything else reads the file); a
    write that fails (full: a full disk) is logged and returns normally."""
    disk: dict = {}
    finals: list = []
    full = False

    def __init__(self, hass, version, key, **_kw):
        self.hass, self.key, self._data = hass, key, None

    async def async_load(self):
        return copy.deepcopy(self._data if self._data is not None else self.disk.get(self.key))

    async def async_save(self, data):
        self._data = copy.deepcopy(data)
        if getattr(self.hass, "state", None) == "stopping":
            if self not in self.finals:
                self.finals.append(self)
            return
        self.write()

    def write(self):
        data, self._data = self._data, None
        if data is not None and not self.full:
            self.disk[self.key] = data

    @classmethod
    def final_write(cls):
        for st in cls.finals:
            st.write()


def _ha_storage(monkeypatch):
    import homeassistant.helpers.storage as _hs
    _HAStore.disk, _HAStore.finals, _HAStore.full = {}, [], False
    monkeypatch.setattr(_hs, "Store", _HAStore)
    monkeypatch.setattr(ws_backup, "_auto_backup", _REAL_AUTO_BACKUP)


def _on_disk(slot: str) -> list:
    from custom_components.padspan_ha.const import BACKUPS_STORE_KEY
    return [b for b in (_HAStore.disk.get(BACKUPS_STORE_KEY) or {}).get("backups") or [] if b.get("slot") == slot]


@pytest.mark.parametrize("how", ["docked", "stopping", "full_disk"])
async def test_a_take_back_counts_no_backup_only_when_none_reached_the_disk(house, monkeypatch, how):  # noqa: F811
    """The take-back's count says what happened (the review of batch 2, 2026-12-24): points that left with no backup
    on disk. Home Assistant stopping in the middle of a clean whose tag came off: the clean ends there (async_shutdown,
    "unload") and the backup's save waits for Home Assistant's final write; it is there after it, so it is not counted.
    A disk that takes nothing: counted. Through the real _auto_backup over Home Assistant's Store as it saves."""
    rig, cal, _slots, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    _ha_storage(monkeypatch)
    monkeypatch.setattr(type(cal), "data", property(lambda s: {"points": copy.deepcopy(s.points)}), raising=False)
    await start(rig)
    await first_pause(rig)
    for _ in range(3):
        await go(rig, 5)
        await still(rig)
    await go(rig, 4)
    await error(rig, 50)
    rig.lying = LIE
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    oid, good, before = rig.eng.o["id"], set(rig.eng.o["known"]), {str(p["id"]) for p in cal.points}
    assert _on_disk("robot_beacon"), "the backup from before the clean's first point"
    if how == "full_disk":
        _HAStore.full = True
    if how == "stopping":
        rig.hass.state = "stopping"
        await rig.eng.async_shutdown()
        _HAStore.final_write()
    else:
        await home(rig)
    gone, entry = before - {str(p["id"]) for p in cal.points}, rig.store.data["added"][oid]
    assert gone and set(entry["pts"]) <= good and len(cal.points) == entry["n"]
    taken = _on_disk("robot_beacon_take_back")
    assert bool(taken) == (how != "full_disk")
    assert ("robot_dwell:take_back_not_backed_up" in rig.counted) == (not taken)
    if taken:
        from custom_components.padspan_ha.const import CALIBRATION_STORE_KEY
        assert gone <= {str(p["id"]) for p in taken[0]["stores"][CALIBRATION_STORE_KEY]["points"]}
        assert _on_disk("robot_beacon"), "the final write kept the clean's own backup beside it"


async def test_two_backups_made_while_home_assistant_stops_are_both_on_disk_after_its_final_write(monkeypatch):
    """Each says it was made, and each is there: a backup list read through a new Store object did not see the first's
    save waiting for the final write, and the second's list, written last, went without it."""
    from custom_components.padspan_ha.const import CALIBRATION_STORE_KEY
    _ha_storage(monkeypatch)
    hass = SimpleNamespace(data={DOMAIN: {}}, state="stopping")
    one = await ws_backup._auto_backup(hass, "one", [CALIBRATION_STORE_KEY], slot="a")
    two = await ws_backup._auto_backup(hass, "two", [CALIBRATION_STORE_KEY], slot="b")
    _HAStore.final_write()
    assert one and two and [b["id"] for b in _on_disk("a") + _on_disk("b")] == [one, two]


async def test_an_earlier_clean_whose_live_alarm_said_off_is_not_offered_unless_the_owner_said_on(house, monkeypatch):  # noqa: F811
    rig, _cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    await start(rig, "off")
    await first_pause(rig)
    rig.robot.battery = 30                                                   # no more pauses: only the drive can tell
    rig.lying = LIE
    await still(rig)
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    one, real = next(iter(RX)), R.rssi_at
    monkeypatch.setattr(R, "rssi_at", lambda x, y, s: real(x, y, s) - (3.0 if s == one else 0.0))
    out = await home(rig)
    await rig.store.async_append({**out, "judged": 1})                       # as 0.38.354 wrote it
    rig.store.data["outings"][-1]["judged"] = 1
    rig.store.data.setdefault("added", {}).clear()
    rig.vs.data["robot"]["level"] = "heavy"
    assert (await rig.eng.async_earlier())["cleans"] == []
    await rig.store.async_append({"v": 1, "kind": "answer", "id": "ba_1", "ts": rig.t, "outing": out["id"], "on": True})
    assert len((await rig.eng.async_earlier())["cleans"]) == 1


# ── errors and the way on ───────────────────────────────────────────────────

async def test_start_on_the_card_after_an_error_goes_on_with_the_clean(house):  # noqa: F811
    rig, _cal, _b, _told = house
    await start(rig)
    await go(rig, 10)
    rig.robot.status, rig.robot.error = "error", "Brush"
    for _ in range(5):
        await rig.tick(move=False)
        await rig.drain()
    # Home Assistant tells of the call first, the robot cleans before it returns, and then the card's start is noted.
    data = {"domain": "vacuum", "service": "start", "service_data": {"entity_id": R.ENTITY}}
    await rig.hass.bus.fire("call_service", data, SimpleNamespace(id="ctx_someone"))
    rig.robot.status, rig.robot.error = "cleaning", None
    await rig.tick()
    await rig.drain()
    rb.note_sent(rig.hass, rig.vs, "start", how="card")
    await go(rig, 60)
    assert rig.eng.o["stopped"] is None and rig.sent("pause")


@pytest.mark.parametrize("after", [2.0, 10.0])
@pytest.mark.parametrize("f1", [None, "passed"])
async def test_an_error_just_after_a_resume_is_an_error_never_a_failed_resume(house, after, f1):  # noqa: F811
    rig, _cal, _b, _told = house
    rig.cfg["f1"] = f1
    await start(rig)
    await rig.until_reading()
    real = rig.drv.resume_job

    async def resume(*, context=None):
        if after < 5:                                                        # it never showed Cleaning at all
            rig.drv.robot.calls.append(("resume", context))
            rig.robot.status, rig.robot.error = "error", "Brush"
            return
        await real(context=context)
        rig.at(after, lambda: setattr(rig.robot, "status", "error"))
    rig.drv.resume_job = resume
    await rig.drain()
    for _ in range(6):
        await rig.tick(move=False)
        await rig.drain()
    n = len(rig.sent("pause"))
    assert "robot_dwell:resume_failed" not in rig.counted and rig.cfg.get("on") is True and rig.eng.stuck is None
    rig.drv.resume_job = real
    rig.robot.status, rig.robot.error = "cleaning", None
    await go(rig, 80)
    assert rig.eng.o["stopped"] is None and len(rig.sent("pause")) > n and rig.cfg.get("f1") in (f1, "passed")


async def test_a_refused_resume_is_never_tried_on_a_robot_sent_home_meanwhile(monkeypatch, tmp_path):
    rig = R.Rig(monkeypatch, tmp_path)
    rig.begin()
    rig.mark()

    def refuse():
        rig.robot.resume_effect = "raise"
        rig.at(100, lambda: setattr(rig.robot, "status", "error"))          # an error while it stands there...
        rig.at(112, lambda: setattr(rig.robot, "status", "returning"))      # ...and it is sent home
        rig.at(112, lambda: setattr(rig.robot, "resume_effect", "resume"))
    rig.robot.on_pause = refuse
    await rig.until_reading()
    await rig.drain()
    assert len(rig.sent("resume")) == 1 and rig.eng.stuck is None


# ── a real clean, cut off after every reading in turn ───────────────────────

_CLEAN = json.loads((Path(__file__).parent / "fixtures" / "robot" / "recorded_clean.json").read_text(encoding="utf-8"))


async def _feed(rig, recs):
    """The recorded clean's readings as the engine takes them in: each written, watched, and saved as it goes."""
    o = rig.eng.o
    o["frame"] = "ok"                                                         # its map checked (_gates), and kept for a restart
    rig.eng._keep_open(o)
    link = rb._h8(rig.vs.data["link"]["to_m"])
    for i, r in enumerate(recs):
        r = {**copy.deepcopy(r), "outing": o["id"], "ts": r["ts"] + R.T0}        # the fixture's clock starts at 0
        r["truth"] = {**r["truth"], "link": link}                            # recorded through this robovac's link as it is
        await rig.store.async_append(r)
        o["pauses" if r["kind"] == "pause" else "stills"].append(r["id"])
        stop = rb._as_watched(r)
        if stop is not None:
            stop["rec"] = r["id"]
            rig.eng._watch(o, (o["watch"].add if r["kind"] == "pause" else o["watch"].probe)(stop))
        if r["kind"] == "pause" or i % 8 == 7:                               # ...and every few minutes for the stills
            await rig.eng._save_so_far(o)


async def test_a_crash_after_any_reading_of_a_real_clean_costs_none_of_the_others(house, monkeypatch, tmp_path):  # noqa: F811
    """The recorded clean (tests/fixtures/robot/recorded_clean.json) cut off after each of its readings in turn: after
    the restart it has the points it would have had ending there."""
    rig, cal, _b, _told = house
    rig.hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: _CLEAN.get("rooms") or {})
    monkeypatch.setattr(rb.BeaconEngine, "_frame_track_ok", lambda self, o, lk: True)
    recs = sorted((r for r in _CLEAN["records"] if r["kind"] in ("pause", "still")), key=lambda r: r["ts"])
    rig.vs.data["robot"]["level"] = "heavy"
    rig.eng.start()

    async def played(k, crash):
        cal.points.clear()
        rig.hass.config.path = lambda *p: str(tmp_path.joinpath(f"{k}_{crash}", *p))          # a house of its own
        rig.hass.data[DOMAIN][rb.BS.DATA_STORE] = rig.store = rb.BS.BeaconStore(rig.hass)
        rig.store.store = MockStore()
        for r in _CLEAN["earlier_pauses"]:                                   # how much this robovac wobbles
            await rig.store.async_append({**copy.deepcopy(r), "ts": R.T0 - 1e5 + float(r.get("ts") or 0)})
        rig.eng.o = None
        rig.cfg.pop("outing_open", None)
        rig.mark()
        rig.begin()
        await rig.tick()
        await rig.drain()
        await _feed(rig, recs[:k])
        if crash:
            await restart(rig, disk=True)
        else:
            await rig.eng._finish_outing(rig.eng._close_outing("docked"), "docked")
            await rig.drain()
        return {(p["x_m"], p["y_m"]) for p in cal.points}
    last = set()
    for k in range(1, len(recs) + 1):
        whole, cut = await played(k, False), await played(k, True)
        assert cut == whole, (k, whole ^ cut)
        last = cut
    assert len(last) >= 15


async def test_the_points_of_a_real_clean_are_in_before_it_ends(house, monkeypatch):  # noqa: F811
    """The recorded clean again, looked at before its end: its robovac's position wobbles, and while it cleaned that had
    been left out of account, so 2 of its points were in and the rest waited for the dock (review, 2026-12-15)."""
    rig, cal, _b, _told = house
    rig.hass.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: _CLEAN.get("rooms") or {})
    monkeypatch.setattr(rb.BeaconEngine, "_frame_track_ok", lambda self, o, lk: True)
    rig.vs.data["robot"]["level"] = "heavy"
    rig.eng.start()
    for r in _CLEAN["earlier_pauses"]:                                       # how much this robovac wobbles
        await rig.store.async_append({**copy.deepcopy(r), "ts": R.T0 - 1e5 + float(r.get("ts") or 0)})
    rig.mark()
    rig.begin()
    await rig.tick()
    await rig.drain()
    await _feed(rig, sorted((r for r in _CLEAN["records"] if r["kind"] in ("pause", "still")), key=lambda r: r["ts"]))
    await rig.eng._save_so_far(rig.eng.o)
    during = len(cal.points)
    await rig.eng._finish_outing(rig.eng._close_outing("docked"), "docked")
    await rig.drain()
    assert during >= 15 and len(cal.points) - during <= 1


# ── the review of 0.38.355's leftovers (2026-12-15) ─────────────────────────

def test_two_readings_within_5_mm_are_one_point_where_calibration_has_one():
    """A clean's entry is made up from the points calibration labels as its own (rb._entry), each its reading's by its
    place, within 5 mm. Two readings that close (a pause and a still on one spot) both took the one point, and the card
    counted two points where calibration had one."""
    mine = [{"id": "bp_1", "kind": "pause", "truth": {"x_m": 2.0, "y_m": 1.0}},
            {"id": "bs_2", "kind": "still", "truth": {"x_m": 2.003, "y_m": 1.0}}]
    one = [{"id": "cp_1", "x_m": 2.0, "y_m": 1.0}]
    got = rb._entry({}, mine, one)
    assert got["n"] == 1 and got["pts"] == ["bp_1"]                          # the nearer reading's
    # The entry knew the pause's point already: the still beside it brings no second one.
    known = {"recs": ["bp_1"], "pts": ["bp_1"], "n": 1}
    assert rb._entry(known, mine, one) == known
    # Two points there: two readings, two points.
    two = one + [{"id": "cp_2", "x_m": 2.003, "y_m": 1.0}]
    assert rb._entry({}, mine, two)["n"] == 2 and rb._entry(known, mine, two)["n"] == 2
    assert rb._entry({}, mine, []) == {}                                    # no point: nothing made up


async def test_a_bad_reading_beside_a_good_one_takes_out_only_its_own_point(house):  # noqa: F811
    """The same 5 mm on the way out (rb._take_back): a reading not good after all, within 5 mm of a good one, took the
    good one's point out with its own."""
    rig, cal, _b, _told = house
    cal.points.extend([{"id": "cp_good", "x_m": 2.0, "y_m": 1.0, "label": "[robot] bo_1 Kitchen (tag 0.1 m above the floor)"},
                       {"id": "cp_bad", "x_m": 2.003, "y_m": 1.0, "label": "[robot] bo_1 Kitchen (tag 0.1 m above the floor)"}])
    for rid, x in (("bp_good", 2.0), ("bs_bad", 2.003)):
        await rig.store.async_append({"v": 1, "kind": "pause" if rid == "bp_good" else "still", "id": rid, "outing": "bo_1",
                                      "ts": rig.t, "truth": {"x_m": x, "y_m": 1.0, "floor_id": FLOOR}})
    rig.store.data.setdefault("added", {})["bo_1"] = {"recs": ["bp_good", "bs_bad"], "pts": ["bp_good", "bs_bad"], "n": 2,
                                                       "at": "2026-12-15T10:00:00+00:00", **rig.eng._mark()}
    await rig.eng._take_back("bo_1", {"bp_good": "proven", "bs_bad": "left_out"})
    assert [p["id"] for p in cal.points] == ["cp_good"]
    assert rig.store.data["added"]["bo_1"]["n"] == 1 and rig.store.data["added"]["bo_1"]["pts"] == ["bp_good"]


async def test_its_back_on_counts_in_a_clean_begun_under_a_true_alarm(house, monkeypatch):  # noqa: F811
    """Review of 0.38.355: a clean begun while a true alarm stood, its tag really lying: its own readings chained, which
    made the alarm the readings' (came_off_how "watch"), and "It's back on" was then ignored for the rest of the clean: no
    pauses, no points. The tag is back from the press on, with a new watch, so nothing read while it lay is held against
    what comes after."""
    rig, cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 1e9)
    rig.cfg["tag_off"] = {"since": "2026-12-11T10:00:00+00:00", "how": "live", "outing": "bo_old", "room": "", "told": "bo_old"}
    await start(rig)
    rig.lying = LIE
    for _ in range(3):
        await go(rig, 4)
        await still(rig)
    assert rig.eng.o["came_off"] is True
    lay = rig.eng.o["watch"]
    rig.lying = None
    await rig.eng.async_act("beacon_tag_back")
    assert rig.eng.o["came_off"] is False and rig.eng.o["watch"] is not lay and "tag_off" not in rig.cfg
    await first_pause(rig)
    out = await home(rig)
    assert len(cal.points) >= 1 and lying(cal) == [] and out["came_off"] is False and "left_out" in out["tag"].values()


# ── the review of these fixes (2026-12-17) ──────────────────────────────────

def _row(rig, oid):
    return next(c for c in _points(rig)["cleans"] if c["outing"] == oid)


async def _tag_row(rig, store, old, n, answer=None):
    """A clean's row as an earlier version wrote it: n readings held back as "not proven" (why "tag"); answer: the
    owner's own answer to "is the tag still on?" then."""
    if answer is not None:
        await store.async_append({"v": 1, "kind": "answer", "id": "ba_1", "ts": old["ts"] + 60, "outing": old["id"], "on": answer})
    mine = [r for r in await store.async_records(("pause", "still")) if r.get("outing") == old["id"]]
    store.data.setdefault("added", {})[old["id"]] = {"recs": [], "pts": [], "n": 0, "level": None, "at": rb._iso(old["ts"]),
                                                     "ended": old.get("ended"), "readings": len(mine), "why": {"tag": n},
                                                     **rig.eng._mark()}


async def test_a_clean_the_owner_said_lost_its_tag_says_so_and_offers_nothing(house):  # noqa: F811
    """Review: an earlier version's row for a clean the owner answered No to read "held back by an earlier version" with
    Add them, which could never add anything. It is his answer: said as his, and no button."""
    rig, cal, _b, _told = house
    old, store = await _an_old_clean(rig)
    await _tag_row(rig, store, old, 3, answer=False)
    _row(rig, old["id"])
    await rig.drain()
    row = _row(rig, old["id"])
    assert row["why"] == {"said_off": 3} and cal.points == []
    # Worked out today, the owner's own No says the same.
    still = {"kind": "still", "id": "bs_9", "outing": "bo_1", "truth": {"x_m": 1.0, "y_m": 1.0}, "gates": {g: True for g in S.GATES}}
    still["truth"].update(drift_m=0.0, spread_m=0.0)
    o = {"id": "bo_1", "frame": "ok", "tag": {}}
    assert rb.BeaconEngine._point_why(still, "heavy", o, {"bo_1": o}, {"bo_1": {"on": False, "ts": 1.0}}, []) == "said_off"


async def test_add_them_that_finds_nothing_leaves_no_button(house):  # noqa: F811
    """Review: a row's Add them for a clean today's rules can't add from (its map lined up anew since) answered "not
    found" and stayed for ever. The row says so once pressed, and offers it no more."""
    rig, cal, _b, _told = house
    old, store = await _an_old_clean(rig)
    await _tag_row(rig, store, old, 3)
    rig.vs.data["link"]["to_m"] = [round(v + 0.001, 6) for v in rig.vs.data["link"]["to_m"]]
    assert not _row(rig, old["id"]).get("nothing_more")
    with pytest.raises(rb.vr.RunRefused) as refused:
        await rig.eng.async_earlier(old["id"])
    assert refused.value.code == "not_found" and _row(rig, old["id"])["nothing_more"] is True and cal.points == []


async def test_an_old_row_that_counted_one_point_twice_counts_it_once(house):  # noqa: F811
    """Review: a row 0.38.355 to 0.38.358 wrote with two readings 3 mm apart for one point (pts of both, n 2) still said
    2. The card counts the points calibration labels as the clean's, never more than the row's; no point is changed."""
    rig, cal, _b, _told = house
    lab = "[robot] bo_x Kitchen (tag 0.1 m above the floor)"
    cal.points.append({"id": "cp_1", "x_m": 2.0, "y_m": 1.0, "floor_id": FLOOR, "label": lab, "weight": 1.0})
    before = copy.deepcopy(cal.points)
    rig.store.data.setdefault("added", {})["bo_x"] = {"recs": ["bp_1", "bs_2"], "pts": ["bp_1", "bs_2"], "n": 2, "readings": 2,
                                                       "why": {"added": 2}, "at": "2026-12-15T10:00:00+00:00", **rig.eng._mark()}
    assert _row(rig, "bo_x")["n"] == 1 and cal.points == before
    cal.points.append({**before[0], "id": "cp_2", "x_m": 2.003})
    assert _row(rig, "bo_x")["n"] == 2
    rig.store.data["added"]["bo_x"].update(undone=True)                   # taken out: what it had added, as it was
    assert _row(rig, "bo_x")["n"] == 2
