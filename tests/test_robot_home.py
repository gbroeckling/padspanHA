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
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from tests.robot_beacon_rig import T0, Rig

HOME = {8: "driving", 120: "docked"}


class House:
    """A clean going. acts: {second: status, or a call} from the start; on_home: what each go-home command does in turn,
    as {seconds after it: status}. "returning" is only the word (dreame_vacuum writes it itself), "driving" is the word
    with the robot under way. active: whether the job is still going, as its integration says it, or None: it doesn't."""

    def __init__(self, monkeypatch, tmp_path, acts, on_home=(), *, home=True, refuse=False, error="Brush", active=True, place=True):
        self.rig = Rig(monkeypatch, tmp_path, on=False, home_watch=True)
        self.vs, self.t, self.plan, self.on_home = self.rig.vs, 0.0, dict(acts), list(on_home)
        self.status, self.sent, self.error, self.x, self.battery, self.during = "cleaning", [], error, 0.0, 90, None
        house = self

        class Drv(type(self.rig.drv)):
            async def beacon_job(self, *, stats=False):
                s = "returning" if house.status == "driving" else house.status
                if s == "GONE":
                    raise vr.RobotError("unreachable", "x")
                return {"status": s, "kind": "clean", "error": house.error if s == "error" else None, "battery": house.battery,
                        "active": None if active is None else s not in ("docked", "idle"), "on_power": s == "docked"}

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
        self.vs.live = {"x_m": 2.0, "y_m": 1.0, "floor_id": "main", "ts": 9e12}
        self.until = 0.0

        async def sleep(s):
            if house.status in ("cleaning", "driving"):
                house.x += 0.3 * s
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

    async def play(self, until=900.0, start=True):
        self.until = until
        if start:
            RH.note_sent(self.rig.hass, self.vs, "preset")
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
        RH.note_sent(h.rig.hass, h.vs, "start")
    h.plan.update({200: "cleaning", 201: press, 208: "error"})
    h.until = 900
    RH.note_sent(h.rig.hass, h.vs, "preset")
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


@pytest.mark.parametrize("active", [True, None])
async def test_the_watch_is_of_the_one_clean_padspan_started(monkeypatch, tmp_path, active):
    h = House(monkeypatch, tmp_path, {60: "docked", 500: "cleaning", 900: "error"}, [HOME], active=active)
    assert await h.play(2500) is None and h.sent == []                       # the app's clean, seven minutes later
    # A start the robot refused: the watch has an end of its own.
    h = House(monkeypatch, tmp_path, {600: "cleaning", 900: "error"}, [HOME], active=active)
    h.status = "docked"
    assert await h.play(2500) is None and h.sent == [] and "home_clean" not in h.vs.data["robot"]


@pytest.mark.parametrize("active, battery", [(True, 90), (None, 30)])
async def test_a_long_recharge_in_the_middle_is_still_the_clean(monkeypatch, tmp_path, active, battery):
    h = House(monkeypatch, tmp_path, {60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, [HOME], active=active)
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
    """Review of 0.38.355: a robovac that doesn't say whether its job goes on, back on its dock to recharge, is kept as
    PadSpan's clean (it may go on once charged). A clean started from its own app long before it was charged was taken
    for that one, and its error answered with the switch for such cleans off. Out again from a real recharge (its battery
    rising on the dock) while still at EARLY_BATTERY or less, it is someone else's clean."""
    acts = {60: "docked", 1260: "cleaning", 1560: "error"}

    def charging(h):
        h.battery = 30
        h.plan[600], h.plan[1200] = (lambda: setattr(h, "battery", 40)), (lambda: setattr(h, "battery", 50))
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    charging(h)
    assert await h.play(2500) is None and h.sent == [] and h.words == []
    # With the switch for cleans started elsewhere on, it is answered as one of those.
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    charging(h)
    h.vs.data["robot"]["home_on_error_all"] = True
    assert await h.play(2500) == "home" and len(h.sent) == 1 and h.vs.data["robot"]["home_clean"]["by"] == "outside"


def _charged_to(battery):
    def at(h):
        h.battery = 30
        h.plan[3650] = lambda: setattr(h, "battery", battery)
    return at


@pytest.mark.parametrize("acts, setup", [
    ({6: "cleaning", 400: "error"}, lambda h: setattr(h, "battery", 30)),     # started on its dock: first read still docked
    ({6: "cleaning", 400: "error"}, lambda h: setattr(h, "battery", 60)),
    ({6: "cleaning", 400: "error"}, lambda h: setattr(h, "battery", 79)),
    ({200: "docked", 260: "cleaning", 600: "error"}, lambda h: setattr(h, "battery", 60)),     # a mop wash on its dock
    ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, _charged_to(79)),     # its battery a read behind
    ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, _charged_to(75)),     # it goes on at 75 %
], ids=["from-dock-30", "from-dock-60", "from-dock-79", "mop-wash-60", "recharged-79", "recharged-75"])
async def test_padspans_own_clean_is_sent_home_however_it_left_its_dock(monkeypatch, tmp_path, acts, setup):
    """Review of the fix above: PadSpan's own clean on a robovac that doesn't say whether its job goes on lost its home on
    an error wherever it left its dock under 80 %: started from it (the first read still docked), back from a mop wash,
    on again after a recharge at 75 % or with its battery read a step behind. Only a clean out of a real recharge, still
    nearly empty, is another one's."""
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    if 6 in acts:
        h.status = "docked"
    setup(h)
    assert await h.play(4300) == "home" and len(h.sent) == 1


def _recharged_to_50(h):
    h.battery = 30
    h.plan[3650] = lambda: setattr(h, "battery", 50)


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="what no rule over its readings can tell on a robovac that doesn't say whether its job goes on "
                          "(Ecovacs, Shark; a Roborock's in_cleaning is not read yet: robot_home's docstring): each reads "
                          "the same as a case above that is answered the other way")
@pytest.mark.parametrize("acts, setup, padspans", [
    # PadSpan's own clean on a robovac that tops up only to 50 % and goes on: the same readings as the app's clean in
    # test_an_app_clean_while_it_recharges_is_not_the_clean_padspan_started.
    ({60: "returning", 100: "docked", 3700: "cleaning", 4000: "error"}, _recharged_to_50, True),
    # PadSpan's own clean with a mop wash of 3 minutes on its dock at 90 %: the same readings as the clean over, and an
    # app clean started 3 minutes later (test_the_watch_is_of_the_one_clean_padspan_started, seven minutes later).
    ({200: "docked", 380: "cleaning", 900: "error"}, lambda h: None, True),
    # An app clean started 90 s after PadSpan's clean ended on its dock, charged: the same readings as a dock visit in
    # PadSpan's own clean (a mop wash, as mop-wash-60 above) at that battery.
    ({60: "docked", 150: "cleaning", 400: "error"}, lambda h: None, False),
], ids=["own-clean-on-at-50", "own-clean-mop-wash-3-min", "app-clean-90s-after-charged"])
async def test_without_job_state_its_own_clean_and_an_app_clean_can_not_be_told_apart(monkeypatch, tmp_path, acts, setup, padspans):
    """The 2026-12-17 residuals, looked at again 2026-12-22 and kept: what each should be, which a robovac that doesn't
    say whether its job goes on gives nothing to tell by. A strict xfail: answered right one day, it says so here."""
    h = House(monkeypatch, tmp_path, acts, [HOME], active=None)
    setup(h)
    assert await h.play(4300) == ("home" if padspans else None) and len(h.sent) == (1 if padspans else 0)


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
