"""The run engine on a driver other than Valetudo REST (vacuum_run.RunEngine; robot_driver_plan §3.4, §9.4, §10 WP3;
contracts §3.5 and plan §13, the field rule from the owner's P10).

_OnValetudo is such a driver, played by test_vacuum_run's fake Valetudo (its drive, and the tag riding it), with what a
robot through Home Assistant may differ in: its kind, whether PadSpan has driven one, the link in millimetres, a place
that comes as samples repeated until the next ("seq"), a "moving" that stays on at rest, the go-to's answers, a start
refused from its state, and a map frame that can stop changing. _Reads plays a fixed list of reads, for the arrival
rules one at a time. Neither reaches anything but the fake: the fake Valetudo's log holds every robot request.

The clock moves only with the robot's status reads (one second each unless a test says otherwise), as in the golden
REST log, so nothing here waits on the wall clock.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import vacuum_use as vu
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN
from tests.test_vacuum_run import (OWNER_POINT, _Valetudo, _bumps, _house, _house_with, _robot_pts, _tag_on, _ws,
                                   _xy)

MM = [0.001, 0, 0, 0, 0.001, 0]                # the link: robot millimetres to metres


class _OnValetudo(vr.RobotDriver):
    """A driver of another kind, played by the fake Valetudo. Positions and go-tos in millimetres (units)."""

    kind = "scripted"

    def __init__(self, hass, vs, rob, *, units=1000.0, every=1, tested=True, moving_is_driving=True,
                 settled=("idle",), answers=(), refusal=None, frames=("valetudo",), can_run=True, check=None,
                 ready=None, frame=None, step=1.0, timeout=6.0):
        super().__init__(hass, vs)
        self.rob, self.units, self.every, self.step, self.timeout = rob, units, every, step, timeout
        self.tested, self.moving_is_driving, self.settled = tested, moving_is_driving, settled
        self.frames, self.can_run, self.check, self.not_ready = frames, can_run, check, ready
        self.answers, self.refusal, self.frame = list(answers), refusal, frame
        self.counted: list[str] = []
        self.io: list = []                     # every call that reaches the robot
        self.t, self.reads, self.seq, self.sample = 0.0, 0, 0, None

    @property
    def poll_s(self) -> float:
        return 0.0

    @property
    def goto_timeout_s(self) -> float:
        return self.timeout

    def units_per_m(self, lk):
        return self.units

    def count(self, word):
        self.counted.append(word)

    def count_daily(self, word):
        self.counted.append(word)

    def ready(self):
        if self.not_ready:
            raise vr.RunRefused(self.not_ready, "Home Assistant says the robovac is unavailable")

    def check_link(self, lk):
        return self.check

    def start_refusal(self, st):
        return self.refusal(self, st) if callable(self.refusal) else self.refusal

    def has_wifi(self):
        return False

    def _k(self) -> float:                     # link units per robot centimetre
        return self.units / 100

    async def state(self):
        self.io.append("state")
        self.t += self.step
        st = vr.robot_state(await self.rob.call(self.hass, "", "GET", vr.ATTRS_PATH))
        if self.frame:
            self.answering(self.frame(), st["status"])
        return st

    async def pose(self):
        self.io.append("pose")
        spot = vi.robot_spot("valetudo", await self.rob.call(self.hass, "", "GET", vr.MAP_PATH))
        self.reads += 1
        if self.sample is None or self.reads % self.every == 0:          # its camera's next sample
            self.seq += 1
            self.sample = {"x": spot["x"] * self._k(), "y": spot["y"] * self._k(), "a": spot["a"], "seq": self.seq}
        return dict(self.sample)

    async def plan_map(self):
        self.io.append("plan_map")
        return None

    async def map_changed(self, lk, vmap):
        dock = vi._point_entity(self.rob.vmap["entities"], "charger_location")
        return vr.dock_check(lk, {"x": dock["x"] * self._k(), "y": dock["y"] * self._k()})

    async def plan(self, lk, vmap, room):
        p = vr.plan_spots(_house(), room)
        return {**p, "spots": [{**s, "x": s["x"] * self._k(), "y": s["y"] * self._k()} for s in p["spots"]]}

    async def timer_soon(self):
        return None

    async def goto(self, x, y):
        self.io.append(("goto", x, y))
        self.seq_at_goto = self.sample["seq"] if self.sample else None
        ans = self.answers.pop(0) if self.answers else "sent"
        if ans != "unreachable":
            target = (x / self._k(), y / self._k())
            await self.rob.call(self.hass, "", "PUT", vr.GOTO_PATH, {"action": "goto", "coordinates": dict(zip("xy", target))})
            if ans == "there":                   # it stands there already
                self.rob.pos, self.rob.reads = target, 2
        return ans

    async def wifi(self):
        self.io.append("wifi")                 # never asked: has_wifi() is False
        return None

    async def control(self, action, *, context=None):
        self.io.append(("control", action))
        await self.rob.call(self.hass, "", "PUT", vr.CONTROL_PATH, {"action": action})


def _house_on(monkeypatch, rob=None, **kw):
    rob = rob or _Valetudo()
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    vs.data["link"]["to_m"] = list(MM)
    drv = _OnValetudo(h, vs, rob, **kw)
    monkeypatch.setattr(vr, "driver_for", lambda hass, store: drv)
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: drv.t))
    for k in ("DWELL_S", "DWELL_MORE_S"):
        monkeypatch.setattr(vr, k, 0.0)
    return h, vs, cal, drv, rob


async def _start(h, **msg):
    conn = await _ws(wsv.ws_vacuum_run_start, h, **msg)
    if conn.error is None:
        await h.data[DOMAIN][vr.DATA_RUN]._task
    return conn


def _go(h, **msg):
    return asyncio.run(_start(h, **msg))


def _gotos(drv) -> list:
    return [e for e in drv.io if isinstance(e, tuple) and e[0] == "goto"]


# ── a run on another kind of driver ─────────────────────────────────────────

def test_a_run_in_millimetres_lands_where_a_valetudo_run_does_and_reads_no_wifi(monkeypatch):
    h, vs, cal, drv, rob = _house_on(monkeypatch)
    assert _go(h).error is None
    run = vs.data["runs"][-1]
    spots = vr.plan_spots(_house())["spots"]
    assert run["state"] == "finished" and run["added"] == run["spots"] == len(spots) and run["via"] == "scripted"
    assert sorted((s["x_m"], s["y_m"]) for s in run["stops"]) == sorted(_xy(spots))
    assert [g[1:] for g in _gotos(drv)][:len(spots)] == [(s["x"] * 10, s["y"] * 10) for s in spots]   # sent in mm
    assert rob.sent(vr.WIFI_PATH) == [] and run["wifi"] == 0 and "wifi" not in drv.io
    assert drv.io[-1] == ("control", "home")
    # Each go-to's answer, the status it got there in, and the new samples it saw (three a go-to here).
    n = len(_gotos(drv))
    assert drv.counted.count("goto_sent") == n and drv.counted.count("arrived_idle") == n
    assert drv.counted.count("fresh_3_9") == n and drv.counted.count("stop_moved") == 0
    assert drv.counted.count("stop_same_frame") == 0                  # a sample newer than the arrival each time


@pytest.mark.parametrize("answer", ["unreachable", "there"])
def test_the_go_to_answers(monkeypatch, answer):
    h, vs, cal, drv, rob = _house_on(monkeypatch, answers=[answer])
    _go(h, room="Kitchen")
    run, first = vs.data["runs"][-1], vr.plan_spots(_house(), "Kitchen")["spots"][0]
    at = drv.io.index(("goto", first["x"] * 10, first["y"] * 10))
    if answer == "unreachable":                   # skipped: nothing sent, nothing read, no stop there
        assert drv.counted.count("goto_unreachable") == 1 and run["skipped"] >= 1
        assert drv.io[at + 1][0] == "goto"         # straight on to the next spot
        assert {"x": first["x"], "y": first["y"]} not in [{"x": b["coordinates"]["x"], "y": b["coordinates"]["y"]}
                                                          for b in rob.sent(vr.GOTO_PATH)]
        assert (round(first["x"] / 100, 3), round(first["y"] / 100, 3)) not in [(s["x_m"], s["y_m"]) for s in run["stops"]]
    else:                                         # at it already: its place is the stop, with no wait to arrive
        assert drv.counted.count("goto_there") == 1
        assert drv.io[at + 1:at + 4] == ["pose", "state", "pose"]      # the stop, then _still_there
        assert (round(first["x"] / 100, 3), round(first["y"] / 100, 3)) in [(s["x_m"], s["y_m"]) for s in run["stops"]]


# ── the arrival rules, one read at a time ───────────────────────────────────

class _Reads(vr.RobotDriver):
    """Plays (status, place or None) reads in order, the last one again and again."""

    kind = "reads"

    def __init__(self, hass, vs, reads, *, units=100.0, timeout=8.0, **attrs):
        super().__init__(hass, vs)
        self.reads, self.i, self.t, self.units, self.timeout = list(reads), 0, 0.0, units, timeout
        self.counted: list[str] = []
        for k, v in attrs.items():
            setattr(self, k, v)

    @property
    def poll_s(self):
        return 0.0

    @property
    def goto_timeout_s(self):
        return self.timeout

    def units_per_m(self, lk):
        return self.units

    def count(self, word):
        self.counted.append(word)

    async def state(self):
        self.t += 1.0
        return {"status": self.reads[min(self.i, len(self.reads) - 1)][0], "battery": 80, "error": None,
                "error_kind": None}

    async def pose(self):
        p = self.reads[min(self.i, len(self.reads) - 1)][1]
        self.i += 1
        return dict(p) if p else None


def _arrive(monkeypatch, drv, spot):
    rob = _Valetudo()
    h, vs, _cal, _ = _house_with(monkeypatch, rob)
    drv.hass, drv.vs = h, vs
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: drv.t))
    got = asyncio.run(vr.RunEngine(h, vs)._arrive(spot, drv, vs.data["link"]))
    assert rob.log == []
    return got, drv.i


SPOT = {"room": "Kitchen", "x": 500, "y": 200}


def _p(x, y, seq=None):
    return {"x": x, "y": y, "a": None, **({"seq": seq} if seq is not None else {})}


def test_the_sample_current_as_the_go_to_went_never_counts(monkeypatch):
    # The robot stood on the spot already in the sample from before the go-to: repeated, it is no arrival.
    drv = _Reads(None, None, [("idle", _p(500, 200, seq=7))], seq_at_goto=7)
    assert _arrive(monkeypatch, drv, SPOT) == (None, 8) and drv.counted == []
    # Nor is it half of a still pair with the first newer one: it stood there before, which says nothing now.
    drv = _Reads(None, None, [("idle", _p(500, 200, seq=7)), ("idle", _p(500, 200, seq=8))], seq_at_goto=7)
    assert _arrive(monkeypatch, drv, SPOT) == (None, 8) and drv.counted == ["fresh_1_2"]
    # The same reads without samples (a robot running Valetudo): there on the second.
    drv = _Reads(None, None, [("idle", _p(500, 200))])
    assert _arrive(monkeypatch, drv, SPOT) == (_p(500, 200), 2)
    assert drv.counted == ["arrived_idle", "fresh_1_2"]


def test_the_same_sample_twice_is_never_still(monkeypatch):
    reads = [("idle", _p(500, 200, seq=1))] * 4 + [("idle", _p(500, 200, seq=2))]
    drv = _Reads(None, None, reads)
    assert _arrive(monkeypatch, drv, SPOT) == (_p(500, 200, seq=2), 5)     # still only once a newer one came
    assert drv.counted == ["arrived_idle", "fresh_1_2"]


def test_a_robot_whose_moving_stays_on_at_rest_arrives_by_its_place(monkeypatch):
    reads = [("moving", _p(400, 200, seq=1)), ("moving", _p(500, 200, seq=2)), ("moving", _p(500, 200, seq=3))]
    drv = _Reads(None, None, reads, moving_is_driving=False)
    assert _arrive(monkeypatch, drv, SPOT) == (_p(500, 200, seq=3), 3)
    assert drv.counted == ["arrived_moving", "fresh_3_9"]
    drv = _Reads(None, None, reads)                                         # "moving" means on its way: never there
    assert _arrive(monkeypatch, drv, SPOT) == (None, 8) and drv.counted == ["fresh_3_9"]


def test_distances_are_in_the_links_units(monkeypatch):
    # 40 units apart, 290 from the spot: in millimetres moved 4 cm (still) and 29 cm off (there); in centimetres it
    # moved 40 cm and is 2.9 m off.
    reads = [("idle", _p(5250, 2000, seq=1)), ("idle", _p(5290, 2000, seq=2))]
    spot = {"room": "Kitchen", "x": 5000, "y": 2000}
    drv = _Reads(None, None, reads, units=1000.0)
    assert _arrive(monkeypatch, drv, spot) == (_p(5290, 2000, seq=2), 2)
    drv = _Reads(None, None, reads, units=100.0)
    assert _arrive(monkeypatch, drv, spot)[0] is None


def test_a_go_to_that_saw_many_samples_counts_them_once(monkeypatch):
    drv = _Reads(None, None, [("moving", _p(100 + i, 200, seq=i + 1)) for i in range(12)], timeout=12.0)
    assert _arrive(monkeypatch, drv, SPOT)[0] is None and drv.counted == ["fresh_10_plus"]


def _still(monkeypatch, drv, pos):
    h, vs, _cal, _ = _house_with(monkeypatch, _Valetudo())
    drv.hass, drv.vs = h, vs
    return asyncio.run(vr.RunEngine(h, vs)._still_there(pos, drv, vs.data["link"]))


def test_a_stop_is_kept_on_its_own_sample_when_settled_and_dropped_when_it_moved(monkeypatch):
    at = _p(500, 200, seq=5)
    drv = _Reads(None, None, [("idle", at)])
    assert _still(monkeypatch, drv, at) is True and drv.counted == ["stop_same_frame"]
    drv = _Reads(None, None, [("idle", _p(500, 200, seq=6))])
    assert _still(monkeypatch, drv, at) is True and drv.counted == []              # a newer sample: nothing to count
    drv = _Reads(None, None, [("idle", _p(520, 200, seq=6))])                      # 20 cm on
    assert _still(monkeypatch, drv, at) is False and drv.counted == ["stop_moved"]
    # A robot whose "moving" stays on at rest: kept where its kind says moving is settled, else not.
    drv = _Reads(None, None, [("moving", at)], settled=("idle", "moving"))
    assert _still(monkeypatch, drv, at) is True
    drv = _Reads(None, None, [("moving", at)])
    assert _still(monkeypatch, drv, at) is False and drv.counted == ["stop_moved"]


# ── starting: the one-time OK, the start refusals, their order ──────────────

def test_an_untested_kind_asks_once_then_never_again(monkeypatch):
    h, vs, cal, drv, rob = _house_on(monkeypatch, tested=False)
    conn = _go(h)
    assert conn.error[0] == "untested" and rob.log == [] and drv.io == [] and vs.data["runs"] == []
    assert "ok_kinds" not in vs.data["robot"] and drv.counted == []
    assert _go(h, ok_untested=True).error is None
    assert vs.data["robot"]["ok_kinds"] == ["scripted"] and drv.counted.count("untested_ok") == 1
    assert vs.data["runs"][-1]["state"] == "finished"
    drv.counted.clear()
    assert _go(h).error is None and "untested_ok" not in drv.counted                 # the OK is kept for the kind
    assert len(vs.data["runs"]) == 2
    # A kind PadSpan has driven never asks, and an OK sent for it is stored nowhere.
    h, vs, cal, drv, rob = _house_on(monkeypatch)
    assert _go(h, ok_untested=True).error is None and "ok_kinds" not in vs.data["robot"]


@pytest.mark.parametrize("code", ["robot_busy", "not_charging", "battery_low_run"])
def test_a_start_is_refused_with_the_code_the_driver_gives_and_nothing_is_sent(monkeypatch, code):
    h, vs, cal, drv, rob = _house_on(monkeypatch, refusal=code)
    conn = _go(h)
    assert conn.error == (code, vr.START_REFUSED[code])
    assert drv.io == ["state"] and [p for _, p, _ in rob.log] == [vr.ATTRS_PATH] and vs.data["runs"] == []
    assert drv.counted == (["start_busy"] if code == "robot_busy" else [])


def test_the_refusal_order_for_another_kind_reads_nothing(monkeypatch):
    h, vs, cal, drv, rob = _house_on(monkeypatch, can_run=False, frames=("attrs",), check="map_saved_frame",
                                     ready="unavailable", tested=False)
    tag = vs.data["walker"]["tag"]
    vs.data["walker"]["tag"] = ""
    del h.data[DOMAIN][DATA_CALIBRATION]
    vs.data["robot"]["use"] = None
    fixes = [lambda: setattr(drv, "can_run", True), lambda: setattr(drv, "frames", ("attrs", "valetudo")),
             lambda: setattr(drv, "check", None), lambda: setattr(drv, "not_ready", None),
             lambda: vs.data["walker"].update(tag=tag), lambda: h.data[DOMAIN].update({DATA_CALIBRATION: cal}),
             lambda: vs.data["robot"].update(use="full")]
    codes = []
    for fix in [None, *fixes]:
        if fix:
            fix()
        codes.append(_go(h).error)
    assert [c[0] for c in codes] == ["no_runs", "no_map", "map_saved_frame", "unavailable", "no_tag", "not_ready",
                                     "no_use", "untested"]
    assert codes[2][1] == vr.MAP_REFUSED["map_saved_frame"]  # the Dreame family's link codes have words (WP5)
    assert rob.log == [] and drv.io == [] and vs.data["runs"] == []


# ── the field rule (plan §13: the owner's P10 ran flat away from a dock that gave it no power) ──

@pytest.mark.parametrize("st,on_power,code,counted", [
    ({"status": "cleaning", "battery": 90}, True, "robot_busy", []),
    ({"status": "paused", "battery": 90}, True, "robot_busy", []),
    ({"status": "docked", "battery": 90}, False, "not_charging", ["start_not_charging"]),
    ({"status": "idle", "battery": 90}, None, "not_charging", ["start_not_charging"]),
    ({"status": "docked", "battery": 39}, True, "battery_low_run", ["start_battery_low"]),
    ({"status": "idle", "battery": 40}, True, None, []),
    ({"status": "docked", "battery": None}, True, None, []),
], ids=["cleaning", "paused", "dock-no-power", "power-unknown", "39-pc", "40-pc-full-on-dock", "battery-unknown"])
def test_a_robot_leaves_its_dock_only_charging_there_with_40_pc(st, on_power, code, counted):
    drv = _Reads(None, None, [])
    assert drv.leave_dock_refusal(st, on_power) == code and drv.counted == counted


def test_the_field_rule_through_a_start(monkeypatch):
    for on_power, battery, code in ((False, 87, "not_charging"), (True, 39, "battery_low_run"), (True, 40, None)):
        rob = _Valetudo(battery=battery)
        h, vs, cal, drv, _rob = _house_on(monkeypatch, rob,
                                          refusal=lambda d, st, p=on_power: d.leave_dock_refusal(st, p))
        conn = _go(h)
        if code:
            assert conn.error == (code, vr.START_REFUSED[code]) and rob.sent(vr.GOTO_PATH) == []
        else:
            assert conn.error is None and rob.sent(vr.GOTO_PATH) and vs.data["runs"][-1]["state"] == "finished"
    # Said plainly: what it needs, and what to do.
    assert "40 %" in vr.START_REFUSED["battery_low_run"] and "charge" in vr.START_REFUSED["battery_low_run"]
    assert "charging on its dock" in vr.START_REFUSED["not_charging"] and "power" in vr.START_REFUSED["not_charging"]
    assert vr.RUN_MIN_BATTERY == 40 and vr.LOW_BATTERY == 20        # Valetudo keeps 20 % (golden log, 30 % starts)


@pytest.mark.parametrize("status_after,on_power,code,counted", [
    (None, False, "not_charging", ["start_not_charging"]),
    (None, True, "battery_low_run", ["start_battery_low"]),
    ((0, "cleaning"), False, "robot_busy", ["start_busy"]),
], ids=["dead-dock", "charging", "cleaning"])
def test_under_20_pc_the_kinds_own_rule_still_says_why(monkeypatch, status_after, on_power, code, counted):
    # The owner's P10 at 15 % on a dock that gives it no power (plan §13): told to check the dock, never to let
    # it charge there (Valetudo's low_battery), and counted. Contracts §3.5's order holds under LOW_BATTERY too.
    rob = _Valetudo(battery=15, status_after=status_after)
    h, vs, cal, drv, _rob = _house_on(monkeypatch, rob, refusal=lambda d, st: d.leave_dock_refusal(st, on_power))
    conn = _go(h)
    assert conn.error == (code, vr.START_REFUSED[code]) and drv.counted == counted
    assert rob.sent(vr.GOTO_PATH) == [] and vs.data["runs"] == []


def test_a_robot_that_stopped_sending_frames_while_moving_is_not_answering(monkeypatch):
    drv = _Reads(None, None, [])
    h, vs, _cal, _ = _house_with(monkeypatch, _Valetudo())
    drv.hass, drv.vs = h, vs
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: drv.t))
    monkeypatch.setattr(vi, "_counted_on", {})
    bumps = _bumps(monkeypatch)                  # the base's own count_daily: the opt-in report, once a day

    def at(t, key, status):
        drv.t = t
        drv.answering(key, status)

    # Docked for hours with the same frame: never judged.
    for t in range(0, 36000, 600):
        at(t, ("f1", "u1"), "docked")
    # It starts cleaning: the wait starts then; a frame within 3 minutes keeps it answering.
    at(36000, ("f1", "u1"), "cleaning")
    at(36170, ("f2", "u2"), "cleaning")
    at(36340, ("f2", "u2"), "moving")
    with pytest.raises(vr.RobotError) as e:
        at(36351, ("f2", "u2"), "returning")
    assert e.value.code == "robot_silent" and "3 minutes" in str(e.value) and bumps == ["robot_drv:robot_silent"]
    # Idle again: no longer judged, and moving again starts a fresh wait.
    at(40000, ("f2", "u2"), "idle")
    at(40100, ("f2", "u2"), "moving")
    at(40200, ("f2", "u2"), "moving")
    with pytest.raises(vr.RobotError):
        at(40281, ("f2", "u2"), "moving")
    assert bumps == ["robot_drv:robot_silent"]                       # once that day


def test_a_silent_robot_refuses_a_start_and_ends_a_run_going(monkeypatch):
    # A start: Home Assistant says it is moving, and its frame has not changed for 4 minutes.
    h, vs, cal, drv, rob = _house_on(monkeypatch, frame=lambda: ("f9", "u9"))
    vs._robot_frame = {"key": ("f9", "u9"), "since": -240.0, "moving": True}
    rob.status_after = (0, "moving")
    conn = _go(h)
    assert conn.error[0] == "robot_silent" and [p for _, p, _ in rob.log] == [vr.ATTRS_PATH]
    # A run going: on its way and nothing new for minutes (a minute a read here): it ends failed after POLL_FAILS
    # reads, and is sent home.
    rob = _Valetudo(status_after=(1, "moving"))
    h, vs, cal, drv, _ = _house_on(monkeypatch, rob, frame=lambda: ("f1", "u1"), step=60.0, timeout=10_000.0)
    assert _go(h).error is None
    run = vs.data["runs"][-1]
    assert run["state"] == "failed" and run["error"] == "robot_silent" and drv.io[-1] == ("control", "home")
    assert drv.counted.count("robot_silent") == vr.POLL_FAILS


# ── what the engine does on top still works on another kind ─────────────────

def test_a_fallen_tag_repeat_visits_and_undo_on_another_kind(monkeypatch):
    rob = _Valetudo()
    h, vs, cal, drv, _ = _house_on(monkeypatch, rob)
    monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, fell_after=0))
    _go(h)
    run = vs.data["runs"][-1]
    assert run["state"] == "beacon_off" and run["added"] == 0 and cal.points == [OWNER_POINT]
    bumps = _bumps(monkeypatch)
    for k in range(2):
        monkeypatch.setattr(vi, "tag_samples", _tag_on(rob, offset=-6.0 * k))
        assert _go(h, room="Kitchen").error is None
    first, second = vs.data["runs"][-2:]
    n = len(first["stops"])
    assert n > 1 and second["added"] == n and bumps.count("robot_run:repeat_averaged") == n
    assert not [b for b in bumps if b.startswith("robot_drv:")]       # this test driver counts on its own list
    assert asyncio.run(_ws(wsv.ws_vacuum_run_undo, h, run_id=second["id"])).result["removed"] == n
    assert {vu.owner_of(p) for p in _robot_pts(cal)} == {first["id"]} and OWNER_POINT in cal.points


def test_every_driver_word_the_engine_counts_is_allowed_and_closed():
    for w in ("untested_ok", "start_busy", "goto_sent", "goto_there", "goto_unreachable", "arrived_idle",
              "arrived_moving", "arrived_other", "fresh_1_2", "fresh_3_9", "fresh_10_plus", "stop_same_frame",
              "stop_moved", "start_not_charging", "start_battery_low", "robot_silent"):
        assert w in T.ROBOT_DRIVER_WORDS and T.event_allowed(f"robot_drv:{w}")
    assert not T.event_allowed("robot_drv:scripted") and not T.event_allowed("robot_drv:Kitchen")
