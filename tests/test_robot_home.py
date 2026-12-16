# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Home on an error (robot_home.py; the owner, 2026-12-15: "The vacuum should return home on an error, not crash out in
my closet"), each played on a clock of its own: the robot's status by the second, and what it is sent."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.padspan_ha import robot_home as RH
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_run as vr
from tests.robot_beacon_rig import Rig


class House:
    """A clean going. acts: {second: status} from the start; on_home: what each go-home command does in turn, as
    {seconds after it: status}. error: the robot's words for it."""

    def __init__(self, monkeypatch, tmp_path, acts, on_home=(), *, home=True, refuse=False, error="Brush"):
        self.rig = Rig(monkeypatch, tmp_path, on=False, home_watch=True)
        self.vs, self.t, self.plan, self.on_home = self.rig.vs, 0.0, dict(acts), list(on_home)
        self.status, self.sent, self.error = "cleaning", [], error
        house = self

        class Drv(type(self.rig.drv)):
            async def state(self):
                return {"status": house.status, "error": house.error if house.status == "error" else None, "charging": None}

            def buttons(self):
                return {"start": True, "pause": True, "home": home}

            async def control(self, action, *, context=None):
                house.sent.append((house.t, action, context))
                if refuse:
                    raise vr.RobotError("ha_refused", "no")
                for s, st in (house.on_home.pop(0) if house.on_home else {}).items():
                    house.plan[house.t + s] = st
        drv = Drv(self.rig.hass, self.vs, self.rig.robot, self.rig)
        monkeypatch.setattr(vr, "driver_for", lambda hass, v: drv)
        monkeypatch.setattr(RH, "_mono", lambda: house.t)
        self.vs.live = {"x_m": 2.0, "y_m": 1.0, "floor_id": "main", "ts": 9e12}
        self.until = 0.0

        async def sleep(s):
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
        if self.hw._task is not None:
            try:
                await self.hw._task
            except asyncio.CancelledError:
                pass
        return (self.vs.data["robot"].get("trouble") or {}).get("what")

    @property
    def words(self):
        return [c.split(":")[1] for c in self.rig.counted if c.startswith("robot_home:")]


async def test_one_go_home_clears_the_error_and_it_drives_home(monkeypatch, tmp_path):
    """The owner's first clean: "brush" cleared on the command, and it drove off within 10 s."""
    h = House(monkeypatch, tmp_path, {60: "error"}, [{8: "returning", 120: "docked"}])
    assert await h.play() == "home"
    ((at, action, ctx),) = h.sent
    assert action == "home" and 90 <= at <= 100                             # not before the error has lasted
    assert ctx.id in h.rig.eng._own                                         # the Beacon program knows it is PadSpan's
    assert h.words == ["error_seen", "sent", "got_home"]
    tr = h.vs.data["robot"]["trouble"]
    assert tr["room"] == "Kitchen" and tr["error"] == "Brush" and tr["at"]


async def test_left_paused_without_an_error_it_is_sent_once_more(monkeypatch, tmp_path):
    """His second clean, 18:53: "drop" cleared on the first command, but it stood paused; the second took it home."""
    h = House(monkeypatch, tmp_path, {60: "error"}, [{2: "paused"}, {20: "returning", 140: "docked"}], error="Drop")
    assert await h.play() == "home"
    assert [a for _t, a, _c in h.sent] == ["home", "home"] and 10 <= h.sent[1][0] - h.sent[0][0] <= 14
    assert h.words == ["error_seen", "sent", "sent_again", "got_home"]


@pytest.mark.parametrize("after, sends", [({2: "paused"}, 2), ({}, 1)])
async def test_never_a_third_command_and_the_owner_is_told_plainly(monkeypatch, tmp_path, after, sends):
    h = House(monkeypatch, tmp_path, {60: "error"}, [after, {}])
    assert await h.play() == "no_move"
    assert len(h.sent) == sends and h.words.count("no_move") == 1 and "got_home" not in h.words


async def test_an_error_gone_by_itself_is_left_alone(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error", 66: "cleaning", 300: "docked"})
    assert await h.play() is None and h.sent == [] and h.words == []


async def test_stopped_again_on_the_way_is_said_not_answered(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, [{5: "returning", 40: "error"}])
    assert await h.play() == "again" and len(h.sent) == 1 and "stopped_again" in h.words


async def test_cleaning_on_after_help_clears_it_and_the_next_error_is_answered_anew(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error", 300: "cleaning", 400: "error"}, [{}, {5: "returning", 60: "docked"}])
    assert await h.play() == "home" and len(h.sent) == 2 and h.words.count("error_seen") == 2


async def test_a_robot_someone_has_is_left_to_them(monkeypatch, tmp_path):
    # They paused it, then lifted it.
    h = House(monkeypatch, tmp_path, {60: "paused", 80: "error"}, error="Drop")
    assert await h.play() is None and h.sent == [] and h.words == ["error_seen"]
    # They pressed something themselves once it had stopped.
    h = House(monkeypatch, tmp_path, {60: "error"})
    h.plan[70] = h.hw.command
    assert await h.play() is None and h.sent == []


async def test_a_robot_that_cannot_be_sent_home_or_refuses_is_said_so(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "error"}, home=False)
    assert await h.play() == "cannot" and h.sent == [] and "cannot" in h.words
    h = House(monkeypatch, tmp_path, {60: "error"}, refuse=True)
    assert await h.play() == "failed" and len(h.sent) == 1 and "failed" in h.words


async def test_a_clean_started_elsewhere_only_with_the_switch(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {90: "error"}, [{5: "returning", 60: "docked"}])
    assert await h.play(start=False) is None and h.sent == []                # off, as every house starts
    h = House(monkeypatch, tmp_path, {90: "error"}, [{5: "returning", 60: "docked"}])
    h.vs.data["robot"]["home_on_error_all"] = True
    assert await h.play(start=False) == "home" and len(h.sent) == 1


async def test_a_clean_is_watched_on_after_a_restart_and_never_answered_twice(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {}, [{5: "returning", 60: "docked"}])
    h.vs.data["robot"]["home_watch"] = True
    h.status = "error"
    assert await h.play(start=False) == "home" and len(h.sent) == 1
    assert "home_watch" in h.vs.data["robot"] or h.t >= RH.END_S
    h = House(monkeypatch, tmp_path, {})
    h.status = "error"
    h.vs.data["robot"].update(home_watch=True, trouble={"at": "x", "room": "", "error": "Brush", "what": "no_move"})
    assert await h.play(start=False) == "no_move" and h.sent == []


async def test_the_watch_ends_with_the_clean(monkeypatch, tmp_path):
    h = House(monkeypatch, tmp_path, {60: "docked"})
    await h.play(until=5000.0)
    assert h.t < 60 + RH.END_S + 60 and "home_watch" not in h.vs.data["robot"] and h.hw.by is None


def test_its_counts_are_closed_words():
    src = open(RH.__file__, encoding="utf-8").read()
    import re
    used = set(re.findall(r'"robot_home:([a-z_]+)"', src)) - {"watch", "send", "note"}
    assert used | {"all_on", "all_off"} == set(T.ROBOT_HOME_WORDS)
    assert all(T.event_allowed(f"robot_home:{w}") for w in T.ROBOT_HOME_WORDS) and not T.event_allowed("robot_home:Brush")
