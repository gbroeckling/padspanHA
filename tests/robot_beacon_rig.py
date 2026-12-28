# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A rig for the Beacon improvement program's engine (robot_beacon.py; contracts §21.11.1): a fake clock, a scripted
robot and its driver, Home Assistant's bus, the presence coordinator, the sampler and the buffer.

- The clock: robot_beacon's _now/_mono/_sleep and the store's _now read Rig.t/Rig.m. _sleep advances them, steps the
  robot (its clean's time and area grow while it cleans), fires the coordinator's poll every 10 s and runs the
  scripted events that fall due, then yields; so a 90 s reading runs in no real time.
- The robot (ScriptRobot) does what its driver is told, or what its levers say instead: a Pause ignored, shown
  late or landing on a return; a resume ignored, refused or starting a new job. Every driver call is recorded;
  control(), goto() and start() are never allowed.
- The house is robot_beacon_world's (Kitchen, Hall, Office on "main", the dock at (0.3, 5.6)); the floor the robot
  reached on earlier cleans is seeded, so a cell is eligible from the first clean.
- The tag rides on the robot: each receiver hears -45 - 25 log10(d) where the robot stands (a lying tag: a fixed
  spot instead).
"""

from __future__ import annotations

import asyncio
import copy
import math
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_beacon_plan as P
from custom_components.padspan_ha import robot_beacon_store as BS
from custom_components.padspan_ha import robot_mark as RM
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.conftest import MockStore
from tests.robot_beacon_world import DOCK, FLOOR, ROOMS, lawnmower
from tests.robot_fakes import FakeStates

TAG = "AA:BB:CC:DD:EE:FF"
ENTITY = "vacuum.mova_p10"
T0 = 1_796_000_000.0                              # 2026-11-30 01:33 UTC
TZ = timezone(timedelta(hours=-7))                # Home Assistant's own time zone in the rig
RX = {"aa:bb:cc:dd:ee:01": (0.5, 0.5), "aa:bb:cc:dd:ee:02": (7.5, 0.5), "aa:bb:cc:dd:ee:03": (0.5, 5.5),
      "aa:bb:cc:dd:ee:04": (4.5, 5.5)}
# The clean's track: lanes over the Kitchen and the Hall, 0.5 m a tick, clear of the dock.
TRACK = lawnmower(0.75, 0.75, 7.25, 2.25, lane=0.5, step=0.5)


def rssi_at(x: float, y: float, src: str) -> float:
    a, b = RX[src]
    return round(-45 - 25 * math.log10(max(0.3, math.hypot(x - a, y - b))), 1)


class ScriptRobot:
    """The robot's state, and what it does when told."""

    def __init__(self) -> None:
        self.status, self.task, self.mode = "docked", "zone_cleaning", "vacuum"
        self.area, self.time = 0.0, 0.0
        self.active, self.on_power, self.battery, self.scheduled = False, True, 80, False
        self.returning_paused: bool | None = False
        self.error: str | None = None
        self.can, self.stats, self.map_bad, self.unready = True, True, None, False
        self.x, self.y, self.a = DOCK[0], DOCK[1], 90.0
        self.calls: list[tuple] = []                 # ("pause"|"resume"|"job"|"FORBIDDEN", ...)
        self.pause_effect = "pause"                  # pause | ignore | return | late | raise | lost (lands, then raises)
        self.resume_effect = "resume"                # resume | ignore | new_job | raise
        self.late_at: float | None = None
        self.pause_delay = 0.0                       # s before a Pause shows ("late": 20 s)
        self.resume_delay = 0.0                      # s before a resume shows
        self.on_pause = None                         # called as the Pause is sent (a test's look at what was saved)

    def job(self, stats: bool) -> dict:
        st = self.status
        return {"status": st, "kind": "mapping" if self.task == "fast_mapping" else "clean" if st == "cleaning" else
                "other", "task": self.task, "area": self.area if self.stats else None,
                "time": self.time if self.stats else None, "mode": self.mode, "active": self.active,
                "returning_paused": self.returning_paused, "scheduled": self.scheduled, "battery": self.battery,
                "on_power": self.on_power, "error": self.error if st == "error" else None}


class ScriptDriver(vr.RobotDriver):
    """A driver over ScriptRobot: the program's three calls, and nothing else ever."""

    kind = "dreame"
    beacon_pause = True
    entity_id = ENTITY

    def __init__(self, hass, vs, robot: ScriptRobot, rig: "Rig") -> None:
        super().__init__(hass, vs)
        self.robot, self.rig = robot, rig
        self.prof = {"platform": "dreame_vacuum", "companions": {}}

    def can_pause_resume(self) -> bool:
        return self.robot.can

    def ready(self) -> None:
        if self.robot.unready:
            raise vr.RunRefused("unavailable", "Home Assistant says the robovac is unavailable")

    def check_link(self, lk: dict) -> str | None:
        return None

    # What the robot card's status reads (ws_vacuum._robot_status), so its real handler runs over the rig.
    def seen(self) -> None:
        return None

    def describe(self, lk: dict | None) -> dict:
        return {"kind": self.kind, "entity_id": self.entity_id}

    async def state(self) -> dict:
        r = self.robot
        return {"status": r.status, "flag": None, "error": None, "error_kind": None, "error_subsystem": None,
                "battery": r.battery, "charging": None, "raw": None}

    async def plan_map(self) -> Any:
        return None

    async def map_changed(self, lk: dict, vmap: Any) -> str | None:
        return self.robot.map_bad

    async def beacon_job(self, *, stats: bool = False) -> dict:
        self.robot.calls.append(("job", stats))
        if self.robot.unready:
            raise vr.RobotError("unavailable", "Home Assistant says the robovac is unavailable")
        return self.robot.job(stats)

    async def pause_job(self, *, context=None) -> None:
        r = self.robot
        r.calls.append(("pause", context))
        if r.on_pause is not None:
            r.on_pause()
        if r.pause_effect == "raise":
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac")
        if r.pause_effect == "lost":                 # a slow cloud: the wait gave up, the robot paused anyway
            r.status = "paused"
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac")
        if r.pause_effect == "pause" and r.pause_delay > 0:
            r.late_at = self.rig.t + r.pause_delay
        elif r.pause_effect == "pause":
            r.status = "paused"
        elif r.pause_effect == "return":
            r.status, r.returning_paused = "paused", True
        elif r.pause_effect == "late":
            r.late_at = self.rig.t + 20.0

    async def resume_job(self, *, context=None) -> None:
        r = self.robot
        r.calls.append(("resume", context))
        if r.resume_effect == "raise":
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac")
        if r.resume_effect == "ignore":
            return
        if r.resume_effect == "new_job" and r.status == "paused":
            r.area, r.time, r.task = 0.0, 0.0, "cleaning"

        def go() -> None:
            if r.status == "paused":
                r.status, r.returning_paused = "cleaning", False
        if r.resume_delay > 0:
            self.rig.at(r.resume_delay, go)
        else:
            go()

    async def control(self, action: str, *, context=None) -> None:
        self.robot.calls.append(("FORBIDDEN", "control", action))
        raise AssertionError("the program pressed a button")

    async def goto(self, x: float, y: float) -> str:
        self.robot.calls.append(("FORBIDDEN", "goto", x, y))
        raise AssertionError("the program sent the robot somewhere")

    async def start(self, *, context=None) -> None:
        self.robot.calls.append(("FORBIDDEN", "start"))
        raise AssertionError("the program started a job")


class FakeSampler:
    """StopSampler(hass, tag, timed=True) as the engine uses it: every packet, two a second a receiver, heard where
    the robot stands (or where a lying tag lies)."""

    def __init__(self, rig: "Rig", hass, tag: str, timed: bool = False) -> None:
        self.rig, self.tag, self.timed_on = rig, tag, timed
        self.timed: dict[str, list[tuple[float, float]]] = {}
        self.samples: dict[str, list[float]] = {}
        self.mode = "buffer"
        rig.samplers.append(self)

    def start(self) -> None:
        self.mode = "every"

    def poll(self) -> None:
        x, y = self.rig.tag_xy()
        for src in RX:
            if src in self.rig.silent:
                continue
            for dt in (0.0, 0.5):
                self.timed.setdefault(src, []).append((self.rig.m + dt, rssi_at(x, y, src)))

    def stop(self) -> None:
        self.rig.stopped_samplers += 1


class FakeBus:
    def __init__(self) -> None:
        self.listeners: list[list] = []

    def async_listen(self, event: str, cb, once: bool = False):
        entry = [event, cb, once]
        self.listeners.append(entry)

        def unsub() -> None:
            if entry in self.listeners:
                self.listeners.remove(entry)
        return unsub

    def async_listen_once(self, event: str, cb):
        return self.async_listen(event, cb, once=True)

    def count(self, event: str) -> int:
        return sum(1 for e in self.listeners if e[0] == event)

    async def fire(self, event: str, data: dict | None = None, context: Any = None) -> None:
        ev = SimpleNamespace(event_type=event, data=data or {}, context=context)
        for entry in list(self.listeners):
            if entry[0] != event:
                continue
            if entry[2]:
                self.listeners.remove(entry)
            res = entry[1](ev)
            if asyncio.iscoroutine(res):
                await res


class Rig:
    """The house, the robot, the program and the clock."""

    def __init__(self, monkeypatch, tmp_path, *, on: bool = True, beacon: dict | None = None,
                 seed_reached: bool = True, home_watch: bool = False) -> None:
        self.t, self.m = T0, 50_000.0
        self.events: list[tuple[float, Any]] = []
        self.tasks: list[asyncio.Task] = []
        self.counted: list[str] = []
        self.daily: list[str] = []
        self.licensed, self.heard_age = True, 1.0
        self.switch = True                                  # the house's Robot Vacuum Import switch
        self.lying: tuple[float, float] | None = None       # a tag fallen off, lying here
        self.silent: set[str] = set()
        self.samplers: list[FakeSampler] = []
        self.stopped_samplers = 0
        self.saves: list[dict] = []
        self.tracked: list[tuple] = []
        self.ctx_n = 0
        self.ti = 0                                         # where on TRACK the robot is
        self._next_poll = T0 + 10.0
        self.robot = ScriptRobot()
        self.pc = SimpleNamespace(data={}, listeners=[], update_interval=None)
        self.pc.async_add_listener = self._add_pc_listener
        h = SimpleNamespace(data={DOMAIN: {}})
        h.config = SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p)))
        h.states = FakeStates()
        h.bus = FakeBus()
        h.async_create_task = self.spawn
        h.async_create_background_task = lambda coro, name: self.spawn(coro)

        async def _exec(fn, *a):
            return fn(*a)
        h.async_add_executor_job = _exec
        self.hass = h
        h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: ROOMS)
        h.data[DOMAIN]["presence_coordinator"] = self.pc
        st = BS.BeaconStore(h)
        st.store = MockStore()
        h.data[DOMAIN][BS.DATA_STORE] = st
        self.store = st
        if seed_reached:
            reached = set()
            for x0, y0, x1, y1 in ((0.2, 0.2, 3.8, 2.8), (4.2, 0.2, 7.8, 2.8), (0.2, 3.2, 4.8, 5.8)):
                reached = P.raster_add(reached, lawnmower(x0, y0, x1, y1, lane=0.25, step=0.25))
            st.data["reached"] = {FLOOR: sorted([list(c) for c in reached])}
        vs = vi.VacuumStore.__new__(vi.VacuumStore)
        vs.hass = h
        vs.store = SimpleNamespace(async_save=self._save)
        vs.auth_store = SimpleNamespace(async_save=self._save)
        vs.data = vi._default_data()
        vs.auth = {"user": "", "password": ""}
        vs.live = vs.preview = vs._last_spot = vs._unsub = None
        self.lk = {"enabled": True, "map_id": "m1", "floor_id": FLOOR, "read": "url",
                   "ref": "http://192.168.1.50/api/v2/robot/state/map", "format": "valetudo",
                   "to_m": [1.0, 0, 0, 0, 1.0, 0], "dock": {"x_m": DOCK[0], "y_m": DOCK[1]}}
        vs.data["link"] = self.lk
        vs.data["walker"] = {"enabled": False, "tag": TAG}
        vs.data["robot"]["entity"] = ENTITY
        vs.data["robot"]["beacon"] = dict(beacon if beacon is not None else ({"on": True} if on else {}))
        h.data[DOMAIN][vi.DATA_VACUUM] = vs
        self.vs = vs
        self.run = vr.engine(h, vs)                       # room location runs: a test sets _starting, or _task
        self.drv = ScriptDriver(h, vs, self.robot, self)
        rig = self
        monkeypatch.setattr(vr, "driver_for", lambda hass, v: rig.drv)
        monkeypatch.setattr(vr, "robot_base", lambda v: "")         # a robot through Home Assistant: no address
        monkeypatch.setattr(rb, "_now", lambda: rig.t)
        monkeypatch.setattr(RM, "_now", lambda: rig.t)
        monkeypatch.setattr(rb, "_mono", lambda: rig.m)
        monkeypatch.setattr(rb, "_sleep", self.sleep)
        monkeypatch.setattr(BS, "_now", lambda: rig.t)
        monkeypatch.setattr(rb, "_local", lambda ts: datetime.fromtimestamp(ts, TZ))
        monkeypatch.setattr(rb, "_context", self.context)
        monkeypatch.setattr(rb, "_spawn", lambda hass, coro, name: rig.spawn(coro))
        monkeypatch.setattr(rb, "_track_state", lambda hass, ids, cb: rig._track("state", ids, cb))
        monkeypatch.setattr(rb, "_track_time", lambda hass, cb: rig._track("time", None, cb))
        monkeypatch.setattr(rb, "StopSampler", lambda hass, tag, timed=False: FakeSampler(rig, hass, tag, timed))
        monkeypatch.setattr(vi, "count_event", lambda hass, ev: rig.counted.append(ev) or True)
        monkeypatch.setattr(vi, "count_event_daily", lambda hass, ev: rig.daily.append(ev))
        monkeypatch.setattr(vi, "licensed", lambda hass: rig.licensed)
        monkeypatch.setattr(rb, "_switch_on", lambda hass: rig.switch)
        monkeypatch.setattr(vr, "tag_heard", lambda hass, tag: {"age_s": rig.heard_age})
        monkeypatch.setattr(vi, "tag_samples", lambda hass, tag, window: rig.buffer())
        monkeypatch.setattr(BS, "versions", lambda hass, pc, drv: {
            "padspan": "0.38.307", "settings": "9c1e0b2a", "cal_n": 0, "cal": "", "offsets": "e3b0c442",
            "poll_s": 10.0, "integration": None, "adv_ms": None, "mount": None})
        self.eng = rb.beacon_for(vs)
        if not home_watch:                                # robot_home.py's own watch: a clean long, a test of its own
            from custom_components.padspan_ha.robot_home import HomeWatch
            monkeypatch.setattr(HomeWatch, "started", lambda self: None)

    # ── Home Assistant's pieces ──────────────────────────────────────────────

    def spawn(self, coro):
        t = asyncio.get_running_loop().create_task(coro)
        self.tasks.append(t)
        return t

    def context(self):
        self.ctx_n += 1
        return SimpleNamespace(id=f"ctx_{self.ctx_n}", user_id=None)

    def _track(self, kind: str, ids, cb):
        entry = (kind, ids, cb)
        self.tracked.append(entry)

        def unsub() -> None:
            if entry in self.tracked:
                self.tracked.remove(entry)
        return unsub

    def _add_pc_listener(self, cb):
        self.pc.listeners.append(cb)

        def unsub() -> None:
            if cb in self.pc.listeners:
                self.pc.listeners.remove(cb)
        return unsub

    async def _save(self, data: Any) -> None:
        self.saves.append(copy.deepcopy((data.get("robot") or {}).get("beacon")) if isinstance(data, dict) else None)

    @property
    def cfg(self) -> dict:
        return self.vs.data["robot"]["beacon"]

    # ── the clock ────────────────────────────────────────────────────────────

    def at(self, dt: float, fn) -> None:
        """fn() once the clock passes now + dt (a coroutine it returns runs as a task)."""
        self.events.append((self.t + dt, fn))
        self.events.sort(key=lambda e: e[0])

    def _advance(self, s: float) -> None:
        r = self.robot
        self.t += s
        self.m += s
        if r.status == "cleaning":
            r.time += s
            r.area += 0.02 * s
        if r.late_at is not None and self.t >= r.late_at:
            r.status, r.late_at = "paused", None
        while self.t >= self._next_poll:
            self._next_poll += 10.0
            self.poll()
        while self.events and self.events[0][0] <= self.t:
            _t, fn = self.events.pop(0)
            res = fn()
            if asyncio.iscoroutine(res):
                self.spawn(res)

    async def sleep(self, s: float) -> None:
        self._advance(max(float(s), 0.01))
        await asyncio.sleep(0)

    async def drain(self, limit: int = 200_000) -> None:
        for _ in range(limit):
            if all(t.done() for t in self.tasks):
                for t in self.tasks:
                    if not t.cancelled() and t.exception() is not None:
                        raise t.exception()
                return
            await asyncio.sleep(0)
        raise AssertionError("the program's tasks never finished")

    # ── the tag, PadSpan's answer ────────────────────────────────────────────

    def tag_xy(self) -> tuple[float, float]:
        return self.lying or (self.robot.x, self.robot.y)

    def buffer(self) -> list[dict]:
        x, y = self.tag_xy()
        return [{"source": s, "rssi_samples": [rssi_at(x, y, s)] * 6} for s in RX if s not in self.silent]

    def poll(self) -> None:
        """PadSpan's answer for the tag, 0.5 m off the truth; every other poll 1 cm over, so none repeats."""
        x, y = self.tag_xy()
        self.polls = getattr(self, "polls", 0) + 1
        self.pc.data = {f"ble:{TAG}": {"address": TAG, "x_m": round(x + 0.4 + 0.01 * (self.polls % 2), 2),
                                       "y_m": round(y - 0.3, 2),
                                       "floor_id": FLOOR, "room": vi.room_of(self.hass, FLOOR, x, y),
                                       "room_confidence": 0.7, "age_s": 1.0,
                                       "_source_rssi": {s: rssi_at(x, y, s) for s in RX}}}
        for cb in list(self.pc.listeners):
            cb()

    # ── the robot cleaning ───────────────────────────────────────────────────

    def mark(self, how: str = "zones", preset: str | None = "p_0d1e2f") -> None:
        """PadSpan sent the clean (the Atlas's preset, as robot_vacuum_clean calls note_sent after it was sent)."""
        rb.note_sent(self.hass, self.vs, "preset", how=how, preset_id=preset)

    def begin(self) -> None:
        r = self.robot
        r.status, r.active, r.on_power, r.task = "cleaning", True, False, r.task or "zone_cleaning"
        self.ti = 0
        r.x, r.y = TRACK[0]

    async def tick(self, n: int = 1, move: bool = True) -> None:
        """n of the vacuum store's ticks: 10 s each, the robot a step along its track while it cleans."""
        for _ in range(n):
            self._advance(vi.TICK_S)
            r = self.robot
            if move and r.status == "cleaning":
                self.ti = (self.ti + 1) % len(TRACK)
                r.x, r.y = TRACK[self.ti]
            self.vs.live = {"x_m": r.x, "y_m": r.y, "floor_id": FLOOR, "map_id": "m1", "angle": r.a, "ts": self.t}
            await self.eng.async_after_tick((r.x, r.y), self.lk, {"x": r.x, "y": r.y, "a": r.a}, {"map": 1})
            await asyncio.sleep(0)

    async def until_reading(self, limit: int = 300) -> None:
        """Ticks until the program sends a Pause (a reading that ends at once, as one landing on a return, may
        already be over)."""
        n = len(self.sent("pause"))
        for _ in range(limit):
            await self.tick()
            if self.eng.r is not None or len(self.sent("pause")) > n:
                return
        raise AssertionError("no reading began")

    async def dock(self) -> None:
        r = self.robot
        r.status, r.active, r.on_power = "docked", False, True
        r.x, r.y = DOCK
        await self.tick(move=False)

    def sent(self, kind: str) -> list:
        return [c for c in self.robot.calls if c[0] == kind]

    def commands(self) -> list:
        return [c for c in self.robot.calls if c[0] != "job"]

    async def records(self, *kinds: str) -> list[dict]:
        return await self.store.async_records(kinds or None)
