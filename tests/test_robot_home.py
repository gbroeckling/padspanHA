# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Home on an error (robot_home.py; the owner, 2026-12-15: "The vacuum should return home on an error, not crash out in
my closet"), each played on a clock of its own: the robot's status and place by the second, and what it is sent. The
owner's second stop of that day runs on the real Dreame driver, whose "returning" is the integration's own word."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_home as RH
from custom_components.padspan_ha import robot_mark as RM
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from tests.robot_beacon_rig import T0, Rig

HOME = {8: "driving", 120: "docked"}


class House:
    """A clean going. acts: {second: status, or a call} from the start; on_home: what each go-home command does in turn,
    as {seconds after it: status}. "returning" is only the word (dreame_vacuum writes it itself), "driving" is the word
    with the robot under way. active: whether the job is still going, as its integration says it, or None: it doesn't.
    count: it gives its clean's own area and time (Tasshack's cleaned_area and cleaning_time), kept over a stay on its
    dock; new_clean() starts them again, as a clean started in its maker's app does."""

    def __init__(self, monkeypatch, tmp_path, acts, on_home=(), *, home=True, refuse=False, error="Brush", active=True, place=True,
                 count=False):
        self.rig = Rig(monkeypatch, tmp_path, on=False, home_watch=True)
        self.vs, self.t, self.plan, self.on_home = self.rig.vs, 0.0, dict(acts), list(on_home)
        self.status, self.sent, self.error, self.x, self.battery, self.during = "cleaning", [], error, 0.0, 90, None
        self.area = self.time = 0.0
        self.scheduled = False
        house = self

        class Drv(type(self.rig.drv)):
            async def beacon_job(self, *, stats=False):
                s = "returning" if house.status == "driving" else house.status
                if s == "GONE":
                    raise vr.RobotError("unreachable", "x")
                return {"status": s, "kind": "clean", "error": house.error if s == "error" else None, "battery": house.battery,
                        "active": None if active is None else s not in ("docked", "idle"), "on_power": s == "docked",
                        "area": house.area if count else None, "time": house.time if count else None, "task": None,
                        "scheduled": house.scheduled}

            async def pose(self):
                return {"x": house.x, "y": 0.0, "a": None} if place else None

            def units_per_m(self, lk):
                return 1.0

            def buttons(self):
                return {"start": True, "pause": True, "home": home}

            async def control(self, action, *, context=None):
                house.sent.append((house.t, action, context))
                if house.during:
                    house.during()
                for s, st in (house.on_home.pop(0) if house.on_home else {}).items():
                    house.plan[house.t + s] = st
                if refuse:
                    raise vr.RobotError("ha_refused", "no")
        drv = Drv(self.rig.hass, self.vs, self.rig.robot, self.rig)
        monkeypatch.setattr(vr, "driver_for", lambda hass, v: drv)
        monkeypatch.setattr(RH, "_now", lambda: T0 + house.t)
        monkeypatch.setattr(RM, "_now", lambda: T0 + house.t)
        self.vs.live = {"x_m": 2.0, "y_m": 1.0, "floor_id": "main", "ts": 9e12}
        self.until = 0.0

        async def sleep(s):
            if house.status in ("cleaning", "driving"):
                house.x += 0.3 * s
            if house.status == "cleaning":
                house.area, house.time = house.area + 0.01 * s, house.time + s
            house.t += s
            for at in sorted(k for k in house.plan if k <= house.t):
                st = house.plan.pop(at)
                if callable(st):
                    st()
                else:
                    house.status = st
            if house.t > house.until:
                raise asyncio.CancelledError
        monkeypatch.setattr(RH, "_sleep", sleep)
        self.hw = RH.home_for(self.vs)

    def new_clean(self):
        self.area = self.time = 0.0

    async def play(self, until=900.0, start=True):
        self.until = until
        if start:
            rb.note_sent(self.rig.hass, self.vs, "preset")
        else:
            self.hw.start()
        await self.wait()
        return self.said

    async def wait(self):
        if self.hw._task is not None:
            try:
                await self.hw._task
            except asyncio.CancelledError:
                pass

    async def restart(self, until):
        """Home Assistant started again: a new watch over what was saved."""
        self.hw.cancel()
        self.vs._home = None
        self.hw = RH.home_for(self.vs)
        return await self.play(until, start=False)

    @property
    def said(self):
        return (self.vs.data["robot"].get("trouble") or {}).get("what")

    @property
    def words(self):
        return [c.split(":")[1] for c in self.rig.counted if c.startswith("robot_home:")]


# ── the owner's two stops of 2026-12-15 ─────────────────────────────────────

async def test_one_go_home_clears_the_error_and_it_drives_home(monkeypatch, tmp_path):
    """The first clean: "brush" cleared on the command, and it drove off within 10 s."""
    h = House(monkeypatch, tmp_path, {60: "error"}, [{0: "returning", **HOME}])
    assert await h.play() == "home"
    ((at, action, ctx),) = h.sent
    assert action == "home" and 90 <= at <= 100                             # not before the error has lasted
    assert ctx.id in h.rig.eng._own                                         # the Beacon program knows it is PadSpan's
    assert h.words == ["error_seen", "sent", "got_home"]
    tr = h.vs.data["robot"]["trouble"]
    assert tr["room"] == "Kitchen" and tr["error"] == "Brush" and tr["at"].startswith("2026-")
    assert "home_clean" not in h.vs.data["robot"] and h.hw._unsub is None   # over, and nothing listens any more


def test_the_second_stop_of_that_day_on_the_real_dreame_driver(monkeypatch):
    """18:53: "drop" (a cable under it). The integration writes "returning" itself before it sends the command, and reads
    the robot again 10 s later: paused, no error, on the same spot. Only a second command took it home, 20 to 27 s after."""
    from tests.test_robot_dreame import _drv, _p10
    h, vs, dre, _rob = _p10(monkeypatch, on_power=False)
    clock, sent, plan = [0.0], [], {}
    out = {"job": "segment", "charging_status": "not_charging"}
    dre.x, dre.y = 4000, 300                                                 # out in a closet
    dre._frame()

    def drives(x, y):
        dre.x, dre.y = x, y
        dre._frame()
        dre.publish()

    async def control(self, action, *, context=None):
        sent.append((clock[0], action))
        dre.set(ha="error" if len(sent) == 1 else "paused", status="returning", error="drop" if len(sent) == 1 else "no_error", **out)
        t = clock[0]
        if len(sent) == 1:
            plan[t + 10] = lambda: dre.set(ha="paused", status="paused", error="no_error", **out)
        else:
            plan[t + 27] = lambda: drives(4900, 300)
            plan[t + 199] = lambda: drives(*dre.dock)
            plan[t + 200] = lambda: dre.set(ha="docked", status="charging", error="no_error", job=None, charging_status="charging")
    monkeypatch.setattr(type(_drv(h, vs)), "control", control)
    monkeypatch.setattr(RH, "_now", lambda: T0 + clock[0])
    monkeypatch.setattr(RM, "_now", lambda: T0 + clock[0])
    from custom_components.padspan_ha import vacuum_import as vi
    monkeypatch.setattr(vi, "licensed", lambda hass: True)
    monkeypatch.setattr(rb, "_switch_on", lambda hass: True)
    dre.set(ha="cleaning", status="room_cleaning", error="no_error", **out)
    plan[60] = lambda: dre.set(ha="error", status="error", error="drop", **out)
    said = []

    async def sleep(s):
        clock[0] += s
        for at in sorted(k for k in plan if k <= clock[0]):
            plan.pop(at)()
        said.append((clock[0], (vs.data["robot"].get("trouble") or {}).get("what")))
        if clock[0] > 900:
            raise asyncio.CancelledError
    monkeypatch.setattr(RH, "_sleep", sleep)
    assert asyncio.run(_drv(h, vs).beacon_job())["status"] == "cleaning"

    async def play():
        h.async_create_task = asyncio.get_running_loop().create_task
        h.async_create_background_task = lambda coro, name: asyncio.get_running_loop().create_task(coro)

        async def save():
            return None
        vs.async_save = save
        hw = RH.HomeWatch(vs)
        vs._home = hw
        RM.start(vs, "rooms", "p1")                                         # robot_beacon.note_sent, as the press does
        hw.started()
        try:
            await hw._task
        except asyncio.CancelledError:
            pass
    asyncio.run(play())
    assert [a for _t, a in sent] == ["home", "home"] and 10 <= sent[1][0] - sent[0][0] <= 14, sent
    assert "no_move" not in {w for _t, w in said} and (vs.data["robot"].get("trouble") or {}).get("what") == "home"
    first_going = next(t for t, w in said if w == "going")
    assert first_going >= sent[1][0] + 27, "on its way only once it has moved, not at the word"


@pytest.mark.parametrize("after", [{0: "returning", 10: "paused"}, {0: "returning", 10: "idle"}, {2: "paused"}])
async def test_left_paused_without_an_error_it_is_sent_once_more(monkeypatch, tmp_path, after):
    h = House(monkeypatch, tmp_path, {60: "error"}, [after, {0: "returning", 20: "driving", 140: "docked"}], error="Drop")
    assert await h.play() == "home"
    assert [a for _t, a, _c in h.sent] == ["home", "home"] and 10 <= h.sent[1][0] - h.sent[0][0] <= 14
    assert h.words == ["error_seen", "sent", "sent_again", "got_home"]


@pytest.mark.parametrize("after, sends", [({0: "returning", 10: "paused"}, 2), ({}, 1), ({0: "returning"}, 1)])
async def test_never_a_third_command_and_the_owner_is_told_plainly(monkeypatch, tmp_path, after, sends):
    h = House(monkeypatch, tmp_path, {60: "error"}, [after, {0: "returning", 10: "paused"}])
    assert await h.play() == "no_move"
    assert len(h.sent) == sends and h.words.count("no_move") == 1 and "got_home" not in h.words


async def test_a_robot_that_gives_no_place_is_taken_at_its_word(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME], place=False)
    assert await h.play() == "home" and len(h.sent) == 1 and "no_move" not in h.words


# ── the stop ────────────────────────────────────────────────────────────────

async def test_an_error_gone_by_itself_is_left_alone(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error", 66: "cleaning", 300: "docked"})
    assert await h.play() is None and h.sent == [] and h.words == []


async def test_one_that_turned_into_standing_paused_has_not_gone(monkeypatch, tmp_path):
    """An error of four seconds, then the robot's own pause, then the error for good: no person was in it."""
    h = House(monkeypatch, tmp_path, {60: "error", 64: "paused", 72: "error"}, [HOME], error="Drop")
    assert await h.play() == "home" and len(h.sent) == 1


async def test_no_answer_is_no_lasting_error(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error", 64: "GONE", 98: "cleaning"}, [HOME])
    assert await h.play() is None and h.sent == []


async def test_stopped_again_on_the_way_is_said_once_it_lasts(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, [{5: "driving", 40: "error"}])
    assert await h.play() == "again" and len(h.sent) == 1 and h.words.count("stopped_again") == 1
    h = House(monkeypatch, tmp_path, {60: "error"}, [{5: "driving", 38: "error", 44: "driving", 90: "docked"}])
    assert await h.play() == "home" and "stopped_again" not in h.words
    h = House(monkeypatch, tmp_path, {60: "error"}, [{5: "driving", 60: "idle"}])       # gave up, off its dock
    assert await h.play() == "again"


async def test_cleaning_on_after_help_clears_it_and_the_next_error_is_answered_anew(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error", 300: "cleaning", 400: "error"}, [{}, HOME])
    assert await h.play() == "home" and len(h.sent) == 2 and h.words.count("error_seen") == 2


async def test_put_on_its_dock_by_hand_what_was_said_goes(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error", 400: "docked"}, home=False)
    said = []
    h.plan[300] = lambda: said.append(h.said)
    assert await h.play() is None and said == ["cannot"]


async def test_a_lost_answer_is_watched_like_any_other(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME], refuse=True)      # the wait gave up; it went all the same
    assert await h.play() == "home" and len(h.sent) == 1 and "failed" in h.words
    h = House(monkeypatch, tmp_path, {60: "error"}, refuse=True)
    assert await h.play() == "failed" and len(h.sent) == 1


async def test_a_robot_that_cannot_be_sent_home_is_said_so(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, home=False)
    assert await h.play() == "cannot" and h.sent == [] and "cannot" in h.words


async def test_start_pressed_on_an_error_that_comes_straight_back_is_answered(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, [{}, HOME])

    def press():                                                             # Home Assistant tells of the call, then PadSpan notes it
        h.hw.command()
        rb.note_sent(h.rig.hass, h.vs, "start")
    h.plan.update({200: "cleaning", 201: press, 208: "error"})
    h.until = 900
    rb.note_sent(h.rig.hass, h.vs, "preset")
    for _ in range(3):                                                       # each press starts the watch anew
        await h.wait()
    assert h.said == "home" and len(h.sent) == 2


# ── a person has it ─────────────────────────────────────────────────────────

async def test_a_robot_someone_has_is_left_to_them(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "paused", 80: "error"}, error="Drop")             # they paused it, then lifted it
    assert await h.play() is None and h.sent == [] and h.words == ["error_seen"]
    assert await h.restart(1500) is None and h.sent == []                                   # nor after a restart
    h = House(monkeypatch, tmp_path, {60: "error"})                                          # they pressed something once it stopped
    h.plan[70] = h.hw.command
    assert await h.play() is None and h.sent == []
    h.hw.cancel()                                                                            # the link's card saved: the store starts again
    assert await h.play(1500, start=False) is None and h.sent == []
    h = House(monkeypatch, tmp_path, {60: "error"}, [{3: "paused"}, HOME])                   # while the command was waited for
    h.during = h.hw.command
    await h.play()
    assert len(h.sent) == 1


async def test_one_driven_by_its_remote_is_in_someones_hands(monkeypatch, tmp_path):
    """The maker's app remote sends no Home Assistant command: its status says so (review, 2026-12-15)."""
    h = House(monkeypatch, tmp_path, {60: "error", 75: "manual_control", 82: "error"})
    await h.play()
    assert h.sent == []


@pytest.mark.parametrize("acts", [{60: "docked", 200: "error"}, {60: "idle", 120: "error"}, {60: "docked", 200: "error", 236: "idle"}])
@pytest.mark.parametrize("active", [True, None])
async def test_after_the_clean_nothing_is_answered(monkeypatch, tmp_path, acts, active):
    """Docked and lifted, stopped and lifted, a mop pad taken off on its dock: none of it is the clean's."""
    h = House(monkeypatch, tmp_path, acts, [HOME], error="Drop", active=active)
    assert await h.play(1500) is None and h.sent == [] and h.words == []


# ── which cleans ────────────────────────────────────────────────────────────

async def test_a_clean_started_elsewhere_only_with_the_switch(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {90: "error"}, [HOME])
    assert await h.play(start=False) is None and h.sent == []                # off, as every house starts
    h = House(monkeypatch, tmp_path, {90: "error"}, [HOME])
    h.vs.data["robot"]["home_on_error_all"] = True
    assert await h.play(start=False) == "home" and len(h.sent) == 1
    # Turned off while one goes: that one neither.
    h = House(monkeypatch, tmp_path, {90: "error"}, [HOME])
    h.vs.data["robot"]["home_on_error_all"] = True
    h.plan[50] = lambda: h.vs.data["robot"].__setitem__("home_on_error_all", False)
    assert await h.play(start=False) is None and h.sent == []


async def test_padspans_clean_is_sent_home_once_and_a_later_app_clean_never(monkeypatch, tmp_path):
    """A robovac that says whether its job goes on (Dreame's started, as on the owner's): PadSpan's clean stops on an
    error and is sent home once, at the end of the wait; a clean started from its app after it is back on its dock stops
    on an error too, and nothing is sent for it."""
    h = House(monkeypatch, tmp_path, {60: "error", 600: "cleaning", 900: "error"}, [{0: "returning", **HOME}])
    await h.play(1500)
    ((at, action, _ctx),) = h.sent
    assert action == "home" and 90 <= at <= 100 and h.words == ["error_seen", "sent", "got_home"]
    assert "home_clean" not in h.vs.data["robot"] and RM.mark(h.vs) is None


@pytest.mark.parametrize("active", [True, None])
async def test_the_watch_is_of_the_one_clean_padspan_started(monkeypatch, tmp_path, active):
    h = House(monkeypatch, tmp_path, {60: "docked", 500: "cleaning", 900: "error"}, [HOME], active=active)
    assert await h.play(2500) is None and h.sent == []                       # the app's clean, seven minutes later
    # A start the robot refused: the watch has an end of its own.
    h = House(monkeypatch, tmp_path, {600: "cleaning", 900: "error"}, [HOME], active=active)
    h.status = "docked"
    assert await h.play(2500) is None and h.sent == [] and "home_clean" not in h.vs.data["robot"]


@pytest.mark.parametrize("active, battery, count", [(True, 90, False), (None, 30, True)], ids=["job-flag", "count"])
async def test_a_long_recharge_in_the_middle_is_still_the_clean(monkeypatch, tmp_path, active, battery, count):
    """Its job flag on through the recharge (Dreame's started), or, on a robovac that has none, its clean's own count
    going on from where it was: the same clean, sent home on its error."""
    h = House(monkeypatch, tmp_path, {60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, [HOME], active=active,
              count=count)
    if active:                                                               # its job goes on while it charges
        drv = type(vr.driver_for(None, None))
        real = drv.beacon_job

        async def job(self, *, stats=False):
            return {**await real(self), "active": h.t < 4100 or h.status != "docked"}
        monkeypatch.setattr(drv, "beacon_job", job)
    h.battery = battery
    h.plan[3650] = lambda: setattr(h, "battery", max(h.battery, 85))      # charged: then it goes on with its clean
    assert await h.play(4300) == "home" and len(h.sent) == 1


async def test_an_app_clean_while_it_recharges_is_not_the_clean_padspan_started(monkeypatch, tmp_path):
    """Review of 0.38.355: a robovac that doesn't say whether its job goes on, back on its dock, with a clean started from
    its own app while it charges: never PadSpan's (robot_mark: at rest with no word that its job goes on and no count of
    its clean, PadSpan's mark ends). With the switch for cleans started elsewhere on, it is answered as one of those."""
    acts = {60: "docked", 1260: "cleaning", 1560: "error"}

    def charging(h):
        h.battery = 30
        h.plan[600], h.plan[1200] = (lambda: setattr(h, "battery", 40)), (lambda: setattr(h, "battery", 50))
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    charging(h)
    assert await h.play(2500) is None and h.sent == [] and h.words == []
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    charging(h)
    h.vs.data["robot"]["home_on_error_all"] = True
    by = []
    h.during = lambda: by.append(h.vs.data["robot"]["home_clean"]["by"])
    assert await h.play(2500) == "home" and len(h.sent) == 1 and by == ["outside"]


def _charged_to(battery):
    def at(h):
        h.battery = 30
        h.plan[3650] = lambda: setattr(h, "battery", battery)
    return at


@pytest.mark.parametrize("acts, setup", [
    ({6: "cleaning", 400: "error"}, lambda h: setattr(h, "battery", 30)),     # started on its dock: first read still docked
    ({6: "cleaning", 400: "error"}, lambda h: setattr(h, "battery", 60)),
    ({6: "cleaning", 400: "error"}, lambda h: setattr(h, "battery", 79)),
], ids=["from-dock-30", "from-dock-60", "from-dock-79"])
async def test_padspans_own_clean_started_from_its_dock_is_sent_home(monkeypatch, tmp_path, acts, setup):
    """On a robovac that doesn't say whether its job goes on: PadSpan's clean, its first read still on its dock, is
    PadSpan's from its start (the mark ends at rest only once it has been out on it), whatever its battery."""
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    h.status = "docked"
    setup(h)
    assert await h.play(4300) == "home" and len(h.sent) == 1


# A stay on its dock in the middle of a clean, on a robovac that doesn't say whether its job goes on: a mop wash, a
# recharge to 75 %, 79 % read a step behind, 50 % (one that tops up only to what it needs), and the reviewer's 60 % from
# 15 % (review of the week of 2026-12-22, 1.1 case B).
_STAYS = {
    "mop-wash-60": ({200: "docked", 260: "cleaning", 600: "error"}, lambda h: setattr(h, "battery", 60)),
    "mop-wash-3-min": ({200: "docked", 380: "cleaning", 900: "error"}, lambda h: None),
    "recharged-79": ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, _charged_to(79)),
    "recharged-75": ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, _charged_to(75)),
    "recharged-50": ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, _charged_to(50)),
    "recharged-60-from-15": ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"},
                             lambda h: (setattr(h, "battery", 15), h.plan.__setitem__(3650, lambda: setattr(h, "battery", 60)))),
}


@pytest.mark.parametrize("stay", list(_STAYS), ids=list(_STAYS))
async def test_padspans_own_clean_going_on_after_a_stay_on_its_dock_is_sent_home_where_its_count_says_so(monkeypatch, tmp_path, stay):
    """The owner's pick of 2026-12-27 ("Robovac: whose clean"): the mark decides, not the battery. Where the robovac
    gives its clean's own count and it went on from where it was, it is PadSpan's clean still: sent home, once."""
    acts, setup = _STAYS[stay]
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None, count=True)
    setup(h)
    assert await h.play(4300) == "home" and len(h.sent) == 1


@pytest.mark.parametrize("stay", list(_STAYS), ids=list(_STAYS))
async def test_without_a_word_or_a_count_what_follows_a_stay_on_its_dock_is_unknown_and_never_sent_home(monkeypatch, tmp_path, stay):
    """The owner's pick of 2026-12-27: "a robovac that can't say is treated as unknown". With no job flag and no count,
    its own clean going on and a clean started from its app read the same, reading for reading; unknown is never
    PadSpan's, so PadSpan sends home nothing it may not have started, whatever the battery."""
    acts, setup = _STAYS[stay]
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    setup(h)
    assert await h.play(4300) is None and h.sent == [] and "home_clean" not in h.vs.data["robot"]
    assert RM.mark(h.vs) is None


@pytest.mark.parametrize("count", [False, True], ids=["no-count", "count"])
@pytest.mark.parametrize("app_at, battery", [(1260, 70), (150, 90)], ids=["charging-at-70", "charged-90s-after"])
async def test_an_app_clean_after_padspans_finished_clean_is_never_sent_home(monkeypatch, tmp_path, count, app_at, battery):
    """The reviewer's case A (review of the week of 2026-12-22, 1.1): PadSpan's clean ends on its dock at 50 %; while
    it charges, a clean is started in its maker's app at 70 % and stops on an error. It was sent home at +30 s with the
    switch for cleans started elsewhere off. Also one started 90 s after it docked, charged. Neither is PadSpan's: with
    no count, its mark ended on the dock; with one, the app's clean starts its count again."""
    h = House(monkeypatch, tmp_path, {60: "docked", app_at: "cleaning", app_at + 300: "error"}, [HOME], active=None, count=count)
    h.battery = 50
    h.plan[app_at - 1] = lambda: (setattr(h, "battery", battery), h.new_clean())
    assert await h.play(app_at + 900) is None and h.sent == [] and h.words == []


async def test_without_the_add_on_or_the_houses_switch_nothing_is_sent(monkeypatch, tmp_path):
    for what in ("licensed", "switch"):
        h = House(monkeypatch, tmp_path, {60: "error"}, [HOME])
        setattr(h.rig, what, False)
        assert await h.play() is None and h.sent == [], what


# ── restarts ────────────────────────────────────────────────────────────────

async def test_a_restart_sends_only_for_an_error_already_seen(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME])
    await h.play(75)                                                          # seen, not yet sent
    assert h.sent == [] and await h.restart(900) == "home" and len(h.sent) == 1
    # One that came while Home Assistant was away: only said.
    h = House(monkeypatch, tmp_path, {62: "error"}, [HOME])
    await h.play(59)
    h.status = "error"
    assert await h.restart(900) == "stands" and h.sent == []
    # A command was out already: never another, and what it says is true.
    h = House(monkeypatch, tmp_path, {60: "error"}, [{0: "returning", 10: "paused"}, HOME])
    await h.play(96)
    assert len(h.sent) == 1 and await h.restart(900) == "no_move" and len(h.sent) == 1
    # It had stood on an error, and stands otherwise now: someone may have it.
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME])
    await h.play(75)
    h.status = "paused"
    assert await h.restart(900) == "stands" and h.sent == []


async def test_the_mark_is_kept_through_a_restart_on_its_dock_but_what_follows_is_not_shown_to_be_the_same_clean(monkeypatch,
                                                                                                               tmp_path):
    """PadSpan's clean on a robovac with no job flag that gives its count: a minute of clean, then back on its dock to
    recharge for an hour, and Home Assistant restarts (the store read back from its file). The mark is kept over the
    dock stay, still waiting to be decided. When it cleans again, its clean's own time stood still on its dock while the
    clock ran, and the stay was longer than the clean had run so far, so what it reports can't show it is the clean
    PadSpan read before the restart: a clean begun from its app while Home Assistant was away, gone back to recharge,
    would read the same. Not sure, so never sent home, either way (the owner, 2026-12-28, "Only when sure"; review of
    0.38.382, C-new-8)."""
    import json
    for app in (False, True):
        h = House(monkeypatch, tmp_path, {60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, [HOME],
                  active=None, count=True)
        if app:
            h.plan[3699] = h.new_clean
        await h.play(300)
        assert RM.mark(h.vs)["job"]["area"] > 0
        h.vs.data = json.loads(json.dumps(h.vs.data))
        del h.vs._mark_known                                                 # a new Home Assistant run
        await h.restart(3600)
        assert RM.mark(h.vs)["restart"] == "check" and RM.padspans(h.vs) and not RM.padspans(h.vs, sure=True)
        await h.play(4300, start=False)
        assert h.sent == [] and RM.mark(h.vs) is None, app


async def test_after_a_long_clean_a_short_stay_on_its_dock_over_a_restart_is_still_padspans_clean(monkeypatch, tmp_path):
    """Review of the round after 0.38.383, C8, the other side of the rule above: 2400 s of clean, then 600 s on its
    dock with a restart in it. Its own time is longer than the time since PadSpan read its count, so the clean that
    goes on is shown to be PadSpan's, and its error is sent home."""
    import json
    h = House(monkeypatch, tmp_path, {2400: "returning", 2440: "docked", 3040: "cleaning", 3400: "error"}, [HOME],
              active=None, count=True)
    await h.play(2500)
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known                                                     # a new Home Assistant run
    assert await h.restart(3900) == "home" and len(h.sent) == 1


@pytest.mark.parametrize("first, kind, app, sends, said", [
    ("returning", "job-flag", False, 1, "home"), ("returning", "job-flag", True, 1, "home"),
    ("returning", "no-flag-no-count", False, 0, "stands"), ("returning", "no-flag-no-count", True, 0, "stands"),
    ("returning", "no-flag-count", False, 0, "stands"), ("returning", "no-flag-count", True, 0, "stands"),
    ("error-seen-before", "job-flag", False, 1, "home"),
    ("error-seen-before", "no-flag-no-count", False, 0, "stands"), ("error-seen-before", "no-flag-count", False, 0, "stands"),
])
async def test_after_a_restart_a_clean_not_yet_shown_to_be_padspans_is_never_sent_home_on_a_robovac_that_does_not_report_its_job(
        monkeypatch, tmp_path, first, kind, app, sends, said):
    """Review of 0.38.382's last fixes, S1: the restart is decided at its first Cleaning, and until then the clean was
    taken as sure. First seen returning after the restart (no Cleaning since), it errs; or it stood on an error PadSpan
    had seen before the restart and still does. A robovac that reports its job is sent home as 0.38.381 did. One that
    doesn't is not sure yet it is PadSpan's clean (the app's could have taken its place while Home Assistant was away):
    never sent, and the card says it stands and needs a hand, counted as robot_home:not_sure (review of the round after
    0.38.383, C5). Keeping the watch and sending are two questions."""
    import json
    acts = {600: "error"} if first == "returning" else {280: "error"}
    h = House(monkeypatch, tmp_path, acts, [HOME], active=True if kind == "job-flag" else None, count=kind == "no-flag-count")
    await h.play(300 if first == "returning" else 295)
    assert h.sent == []
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known                                                     # a new Home Assistant run
    if app:
        h.new_clean()
    if first == "returning":
        h.status = "returning"
    assert await h.restart(1500) == said and len(h.sent) == sends
    assert h.words.count("not_sure") == (1 if said == "stands" else 0), h.words


@pytest.mark.parametrize("count", [False, True], ids=["no-count", "count"])
async def test_a_restart_inside_the_wait_keeps_the_stops_answer_on_a_robovac_that_reports_its_job(monkeypatch, tmp_path,
                                                                                                  count):
    """Re-check of the round after 0.38.383, R-C1: an error at 60 s, idle with its job over at 70 s (the mark ends),
    the error again at 75 s, and Home Assistant restarts inside the 30 s wait. The stop's answer, kept with it, holds
    over the restart on a robovac that reports its job: sent home once, as on 0.38.383."""
    import json
    h = House(monkeypatch, tmp_path, {60: "error", 70: "idle", 75: "error"}, [HOME], active=True, count=count)
    await h.play(80)
    assert h.sent == [] and RM.mark(h.vs) is None
    h.vs.data = json.loads(json.dumps(h.vs.data))
    h.vs._mark_known = False                                                 # a new Home Assistant run
    assert await h.restart(900) == "home" and len(h.sent) == 1 and "not_sure" not in h.words


async def test_an_error_that_goes_by_itself_is_never_said_to_stand_for_not_being_sure(monkeypatch, tmp_path):
    """R-C2: after a restart, a robovac that doesn't report its job, first seen on its way home: an error of 5 s that
    goes by itself. Not sure decides only where the send would be, once the wait is up: nothing is said or counted."""
    import json
    told: list = []
    tell = RH.HomeWatch._tell
    monkeypatch.setattr(RH.HomeWatch, "_tell", lambda self, what, stop=None: (told.append(what), tell(self, what, stop))[1])
    h = House(monkeypatch, tmp_path, {600: "error", 605: "cleaning"}, [HOME], active=None, count=True)
    await h.play(300)
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known
    h.status = "returning"
    await h.restart(900)
    assert h.sent == [] and "stands" not in told and "not_sure" not in h.words, (told, h.words)


@pytest.mark.parametrize("on_at, off_at, sends, said", [(None, 610, 0, "stands"), (590, None, 1, "home"), (610, None, 1, "home")],
                         ids=["turned-off-in-the-wait", "on-the-whole-wait", "turned-on-in-the-wait"])
async def test_the_switch_for_all_cleans_is_read_where_the_send_would_be(monkeypatch, tmp_path, on_at, off_at, sends, said):
    """R-C3: after a restart, a robovac that doesn't report its job, not sure yet it is PadSpan's clean; it errs at
    600 s. The owner's switch "Also for cleans started outside PadSpan" sends any clean home: read where the send
    would be, so turned off in the wait it is not sent (and stands), on then it is."""
    import json
    h = House(monkeypatch, tmp_path, {600: "error"}, [HOME], active=None, count=True)
    await h.play(300)
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known
    h.status = "returning"
    robot = h.vs.data["robot"]
    robot["home_on_error_all"] = off_at is not None
    for at, on in ((on_at, True), (off_at, False)):
        if at is not None:
            h.plan[at] = lambda on=on: robot.__setitem__("home_on_error_all", on)
    assert await h.restart(1500) == said and len(h.sent) == sends
    assert h.words.count("not_sure") == (0 if sends else 1)


@pytest.mark.parametrize("now, time, sure", [
    (1600.0, 900.0, True), (1600.0, 590.0, False), (999.0, 900.0, False), (500.0, 5000.0, False)],
    ids=["clock-right-its-own", "clock-right-an-app-clean", "clock-back-past-the-reading", "clock-far-back"])
def test_the_same_job_is_never_shown_by_a_clock_reading_earlier_than_the_count_kept(now, time, sure):
    """Review of the round after 0.38.383, C1: same_job compares the robovac's time with the clock since PadSpan read the
    count kept (at 1000 s). A clock that reads earlier than that reading has been stepped back, and the time since is
    then unknown: not sure, whatever the robovac's time says. A smaller step back can't be told from outside."""
    kept = {"area": 3.0, "time": 300.0, "task": None, "at": 1000.0}
    assert RM.same_job(kept, {"status": "cleaning", "area": 9.0, "time": time, "task": None}, now) is sure


@pytest.mark.parametrize("app, sends", [(False, 1), (True, 0)], ids=["its-own-clean-went-on", "an-app-clean-past-its-count"])
async def test_after_time_away_the_same_clean_is_what_the_robovac_reports_not_the_count_kept(monkeypatch, tmp_path, app, sends):
    """Review of 0.38.382, C-new-8: after a restart, "the same job" rested on the count kept from before it, so a clean
    begun from the robovac's app while Home Assistant was away read as PadSpan's once its count passed the one kept. Its
    own time now must be longer than the time since PadSpan read that count: a clean's time never runs faster than the
    clock, so only a clean already going then (PadSpan's) has it."""
    import json
    h = House(monkeypatch, tmp_path, {1000: "error"}, [HOME], active=None, count=True)
    await h.play(300)
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known                                                     # a new Home Assistant run
    kept = RM.mark(h.vs)["job"]
    h.t += 600                                                               # Home Assistant away ten minutes
    if app:                                                                  # PadSpan's clean ended; the app's began
        h.area, h.time = 0.01 * 590, 590.0
    else:
        h.area, h.time = h.area + 6.0, h.time + 600.0
    assert h.time > kept["time"] and h.area > kept["area"]                   # past the count kept, either way
    await h.restart(1600)
    assert len(h.sent) == sends


def _p10_house(monkeypatch):
    """The owner's robovac, a MOVA P10 Pro Ultra on the real Dreame driver (tests/test_robot_dreame.py's house), out in
    a clean: its clock (clock[0], s from the start), what it is sent, a plan {second: change} and the end (until[0])."""
    from tests.test_robot_dreame import _drv, _p10
    from custom_components.padspan_ha import vacuum_import as vi
    h, vs, dre, _rob = _p10(monkeypatch, on_power=False)
    p = SimpleNamespace(h=h, vs=vs, dre=dre, clock=[0.0], sent=[], plan={}, until=[300.0])
    dre.x, dre.y = 4000, 300
    dre._frame()

    async def control(self, action, *, context=None):
        p.sent.append((p.clock[0], action))
    monkeypatch.setattr(type(_drv(h, vs)), "control", control)
    monkeypatch.setattr(RH, "_now", lambda: T0 + p.clock[0])
    monkeypatch.setattr(RM, "_now", lambda: T0 + p.clock[0])
    monkeypatch.setattr(vi, "licensed", lambda hass: True)
    monkeypatch.setattr(rb, "_switch_on", lambda hass: True)
    dre.set(ha="cleaning", status="room_cleaning", cleaned_area=12, cleaning_time=5, job="segment",
            charging_status="not_charging", error="no_error")

    async def sleep(s):
        p.clock[0] += s
        for at in sorted(k for k in p.plan if k <= p.clock[0]):
            p.plan.pop(at)()
        if p.clock[0] > p.until[0]:
            raise asyncio.CancelledError
    monkeypatch.setattr(RH, "_sleep", sleep)

    async def save():
        return None
    vs.async_save = save

    async def run(hw):
        try:
            await hw._task
        except asyncio.CancelledError:
            pass

    async def first():
        """PadSpan's press, and the watch until until[0]."""
        h.async_create_task = asyncio.get_running_loop().create_task
        h.async_create_background_task = lambda coro, name: asyncio.get_running_loop().create_task(coro)
        hw = vs._home = RH.HomeWatch(vs)
        RM.start(vs, "rooms", "p1")                                         # robot_beacon.note_sent, as the press does
        hw.started()
        await run(hw)
        return hw
    p.first, p.run = first, run
    return p


@pytest.mark.parametrize("first", ["cleaning", "returning"])
@pytest.mark.parametrize("app", [False, True], ids=["same-clean", "app-clean"])
def test_the_owners_p10_is_answered_over_a_restart_as_before(monkeypatch, first, app):
    """The owner's robovac, a MOVA P10 Pro Ultra on the Dreame driver: its job flag is Tasshack's started, a bool, so it
    reports its job, and home on an error answers it over a restart as 0.38.381 to 0.38.383 did: PadSpan's clean that
    errors after the restart is sent home once, also where its count started again (its flag reads the same for both)."""
    import json
    p = _p10_house(monkeypatch)
    vs, dre = p.vs, p.dre

    async def play():
        hw = await p.first()
        assert RM.mark(vs)["flag"] is True                                  # it reports its job
        hw.cancel()
        p.vs.data = json.loads(json.dumps(vs.data))                         # a new Home Assistant run
        del vs._mark_known
        if app:
            dre.set(cleaned_area=0, cleaning_time=0)
        if first == "returning":
            dre.set(ha="returning", status="returning", job="return")
        p.plan[600] = lambda: dre.set(ha="error", status="error", error="drop")
        p.until[0] = 1500.0
        hw = vs._home = RH.HomeWatch(vs)
        hw.start()
        await p.run(hw)
    asyncio.run(play())
    assert [a for _t, a in p.sent] == ["home"], p.sent


# What 0.38.383 (aafe61b82) sent for an error that turns idle with its job over, by when (review of the round, B1).
_IDLE_P10 = {"error-then-idle": [(630.0, "home"), (640.0, "home")], "error-idle-error": [(630.0, "home")]}


@pytest.mark.parametrize("acts", ["error-then-idle", "error-idle-error"])
def test_the_owners_p10_answers_a_stop_to_its_end_when_its_job_ends_in_it(monkeypatch, acts):
    """Review of the round after 0.38.383, B1: on the P10's own driver, with no restart, an error at 600 s that reads
    idle at 610 s with its task ended (started False) ended the mark, and the send asked the mark again: nothing was
    sent and the card said it stands. A stop already being answered is answered to its end, as on 0.38.383."""
    p = _p10_house(monkeypatch)
    dre = p.dre
    p.plan[600] = lambda: dre.set(ha="error", status="error", error="drop")
    p.plan[610] = lambda: dre.set(ha="idle", status="idle", error="no_error", job=None)
    if acts == "error-idle-error":
        p.plan[615] = lambda: dre.set(ha="error", status="error", error="drop")
    p.until[0] = 1500.0
    asyncio.run(p.first())
    assert p.sent == _IDLE_P10[acts], p.sent


@pytest.mark.parametrize("acts", ["error-then-idle", "error-idle-error"])
@pytest.mark.parametrize("kind", ["flag", "flag-count", "no-flag", "no-flag-count"])
async def test_a_stop_already_being_answered_is_answered_to_its_end(monkeypatch, tmp_path, acts, kind):
    """Review of the round after 0.38.383, B1: an error that turns idle with its job over (or one idle reading inside
    the error) ends the mark; the stop it opened is still answered to its end, sent home as on 0.38.383, whatever the
    robovac says of its job and its count (0.38.383: sent once, and it got home)."""
    plan = {600: "error", 610: "idle"} if acts == "error-then-idle" else {600: "error", 610: "idle", 615: "error"}
    h = House(monkeypatch, tmp_path, plan, [HOME, HOME], active=True if kind.startswith("flag") else None,
              count=kind.endswith("count"))
    said = await h.play(1500)
    assert (len(h.sent), said) == (1, "home"), (h.sent, said)


async def test_a_restart_in_the_middle_of_padspans_clean_on_a_robovac_with_a_job_flag_is_answered_as_before(monkeypatch, tmp_path):
    """Its mark read back from the file in a new Home Assistant run: the error after it is sent home once, as 0.38.381
    did. The Beacon program's sure answer waits for the same job to be shown; home on an error does not."""
    import json
    h = House(monkeypatch, tmp_path, {600: "error"}, [HOME])
    await h.play(300)
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known
    assert await h.restart(1500) == "home" and len(h.sent) == 1


@pytest.mark.parametrize("scheduled", [True, False], ids=["reads-scheduled", "not"])
async def test_the_robovacs_schedule_flag_never_ends_the_mark_of_a_clean_padspan_just_started(monkeypatch, tmp_path, scheduled):
    """Review of 0.38.382's branch, C-2: a PadSpan clean whose first Cleaning read scheduled_clean True was never sent
    home, where 0.38.381 sent it. The press is the stronger word; only the Beacon program reads the flag, to open its
    outing as someone else's (test_a_clean_started_outside_padspan_makes_no_pause_unless_allowed)."""
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME])
    h.scheduled = scheduled
    assert await h.play() == "home" and len(h.sent) == 1


_WHOLE = {"at": T0, "how": "card", "preset": None, "seen": True, "shown": True, "job": None}


@pytest.mark.parametrize("bad", [{"how": "card", "seen": True}, {**_WHOLE, "at": "soon"}, {**_WHOLE, "seen": "yes"},
                                 {**_WHOLE, "job": "x"}, "x", True,
                                 *({k: v for k, v in _WHOLE.items() if k != gone} for gone in ("how", "job", "shown", "preset")),
                                 {**_WHOLE, "how": 3}, {**_WHOLE, "flag": "yes"}],
                         ids=["no-at", "at-not-a-number", "seen-not-a-bool", "job-not-a-dict", "a-word", "true",
                              "no-how", "no-job", "no-shown", "no-preset", "how-not-a-word", "flag-not-a-bool"])
async def test_a_damaged_mark_is_no_mark_and_the_watch_goes_on(monkeypatch, tmp_path, bad):
    """Review of 0.38.382's branch, C-3 and the recheck's C-new-1: a stored mark with no number for "at", or with no
    "how" or "job" (read by key), made every step of the watch raise, so nothing was ever sent home and the mark never
    ended. Not well formed, it is no mark: that watch ends, and the next clean PadSpan starts is watched as ever."""
    errors = []
    monkeypatch.setattr(RH, "_quiet_error", errors.append)
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME])
    h.vs.data["robot"]["home_clean"] = {"by": "padspan", "at": T0, "seen": True, "stop": None}
    h.vs.data["robot"][RM.MARK] = bad
    assert RM.mark(h.vs) is None and not RM.padspans(h.vs)
    assert await h.play(start=False) is None and h.sent == [] and "home_clean" not in h.vs.data["robot"] and errors == []
    h = House(monkeypatch, tmp_path, {60: "error"}, [HOME])
    h.vs.data["robot"][RM.MARK] = bad
    assert await h.play() == "home" and len(h.sent) == 1 and errors == []


async def test_a_mark_is_whole_only_with_every_key_its_start_writes(monkeypatch, tmp_path):
    """C-new-1, the rule itself: the mark start() writes is well formed, and without any one of its keys it is not,
    so no key fold reads by name can be missing from a mark it is given."""
    rig = House(monkeypatch, tmp_path, {}).rig
    RM.start(rig.vs, "rooms", "p1")
    whole = dict(rig.vs.data["robot"][RM.MARK])
    assert RM.mark(rig.vs) is not None and set(whole) == set(RM._FORM)
    for k in whole:
        rig.vs.data["robot"][RM.MARK] = {j: v for j, v in whole.items() if j != k}
        assert RM.mark(rig.vs) is None, k


@pytest.mark.parametrize("kind, app, sends", [
    ("job-flag", False, 1), ("job-flag", True, 1),
    ("no-flag-no-count", False, 0), ("no-flag-no-count", True, 0),
    ("no-flag-count", False, 1), ("no-flag-count", True, 0),
], ids=["flag-same-clean", "flag-app-clean", "no-word-same-clean", "no-word-app-clean", "count-same-clean", "count-app-clean"])
async def test_after_a_restart_home_on_an_error_is_only_when_sure_on_a_robovac_that_does_not_report_its_job(
        monkeypatch, tmp_path, kind, app, sends):
    """The owner, 2026-12-28, "Only when sure", with his standing rule that PadSpan's clean that errors goes home at
    once (recheck of 0.38.382, A-new-1). Home Assistant restarts in the middle of PadSpan's clean; while it is away the
    clean goes on, or (app) a clean begun from the robovac's app takes its place. A robovac that reports its job is
    answered as 0.38.381 did, both ways (its flag reads the same for both). One that doesn't is sent home only where its
    count kept over the restart shows the same clean: with no count, in neither case."""
    import json
    h = House(monkeypatch, tmp_path, {600: "error"}, [HOME], active=True if kind == "job-flag" else None,
              count=kind == "no-flag-count")
    await h.play(300)
    h.vs.data = json.loads(json.dumps(h.vs.data))
    del h.vs._mark_known                                                     # a new Home Assistant run
    if app:
        h.new_clean()
    await h.restart(1500)
    assert len(h.sent) == sends


async def test_a_watch_saved_hours_ago_is_not_this_clean(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {400: "error"}, [HOME])
    h.vs.data["robot"]["home_clean"] = {"by": "padspan", "at": T0 - 4 * 3600, "seen": True, "stop": None}
    assert await h.play(start=False) is None and h.sent == []


# ── what is said, and by whom ───────────────────────────────────────────────

def test_the_card_never_shows_what_is_over():
    saved = []
    vs = SimpleNamespace(hass=SimpleNamespace(data={}, async_create_task=lambda c: (saved.append(1), c.close())), robot_id="1",
                         data={"robot": {}}, live=None)

    async def save():
        return None
    vs.async_save = save
    for what, status, left in (("no_move", "docked", None), ("no_move", "cleaning", None), ("home", "docked", "home"),
                               ("home", "cleaning", None), ("no_move", "paused", "no_move")):
        vs.data["robot"]["trouble"] = {"at": "2026-12-15T10:00:00+00:00", "room": "", "error": "", "what": what}
        assert (RH.seen(vs, status) or {}).get("what") == left, (what, status)


def test_turning_the_switch_off_is_never_refused():
    import inspect
    src = inspect.getsource(wsv.ws_vacuum_robot_home_set)
    assert 'if msg["on"] and _refused(hass, connection, msg):' in src and "switch_off()" in src


def test_its_counts_are_closed_words():
    src = open(RH.__file__, encoding="utf-8").read()
    used = set(re.findall(r'"robot_home:([a-z_]+)"', src)) - {"watch", "send", "note", "seen"}
    assert used | {"all_on", "all_off"} == set(T.ROBOT_HOME_WORDS)
    assert all(T.event_allowed(f"robot_home:{w}") for w in T.ROBOT_HOME_WORDS) and not T.event_allowed("robot_home:Brush")


def test_its_card_never_shows_what_is_over_either(monkeypatch):
    """Review of 0.38.355: the robovac's own card read robot.trouble as it stood, so "PadSpan sent it home, and it is
    back on its dock" stayed through every clean started from its app after it; only an open Atlas cleared it (with
    the switch for such cleans off, no watch runs then). The card's read says what the Atlas's does."""
    from tests.test_robot_dreame import _p10, _ws
    h, vs, dre, _rob = _p10(monkeypatch)
    said = {"at": "2026-12-15T10:00:00+00:00", "room": "Bedroom", "error": "Brush", "what": "home"}
    vs.data["robot"]["trouble"] = dict(said)
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert r["state"]["status"] == "docked" and r["robot"]["trouble"] == said      # back on its dock: it stays
    dre.set(status="cleaning", ha="cleaning", charging_status="not_charging")
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h)).result
    assert r["state"]["status"] == "cleaning" and "trouble" not in r["robot"] and "trouble" not in vs.data["robot"]
