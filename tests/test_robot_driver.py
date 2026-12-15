"""Valetudo REST behind the RobotDriver interface (vacuum_run.py; robot_driver_plan §3.2, §9.1, §10 WP2).

The golden REST log, tests/fixtures/vacuum/rest_run_log.json: every request a robot running Valetudo is sent, in
order, with its body and whether the robot's address and login went with it, for each case below; and what each
case ended as. It was recorded at the robot base, before the run engine was put on a driver, and every change
since must replay it exactly: a house with a Valetudo robot sees no change.

The cases run on test_vacuum_run's fake Valetudo, on a clock that moves one second per status read (the robot's
own reads, never the wall clock), so a spot never reached is read the same number of times on any machine; Stop
is pressed as a given go-to is sent.

Record it again only when a change to what the robot is sent is meant:  python -m tests.test_robot_driver
"""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

import tests.conftest  # noqa: F401  (the Home Assistant stand-ins, as under pytest, when recording)
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DOMAIN
from tests.test_vacuum_run import _Valetudo, _house, _house_with, _start_and_wait, _wifi_status, _ws

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
LOG = Path(__file__).resolve().parent / "fixtures" / "vacuum" / "rest_run_log.json"
BASE = "http://192.168.1.50"                  # the link's address (test_vacuum_run._house_with)
LOGIN = ("robotuser", "s3cret")
GOTO_TIMEOUT_S = 6.0                          # in status reads: a spot is reached on the third (two lost reads fit)
ABOUT = ("Requests a Valetudo robot is sent: [method, path, body, address and login sent]. Recorded at the robot "
         "base before the drivers (robot_driver_plan §9.1); tests/test_robot_driver.py replays it.")


class _Robot:
    """The fake Valetudo with every request logged, the clock moved by its status reads, and Stop pressed as
    go-to number `stop_at` is sent."""

    def __init__(self, rob: _Valetudo, h, stop_at: int | None = None) -> None:
        self.log: list[list] = []
        self.t = 0.0
        real = rob.call

        async def call(hass, base, method, path, body=None, auth=None):
            self.log.append([method, path, body, base == BASE and auth == LOGIN])
            if path == vr.ATTRS_PATH:
                self.t += 1.0
            if path == vr.GOTO_PATH and sum(e[1] == vr.GOTO_PATH for e in self.log) == stop_at:
                h.data[DOMAIN][vr.DATA_RUN].stop()
            return await real(hass, base, method, path, body, auth)
        rob.call = call

    def monotonic(self) -> float:
        return self.t


def _low_after_two(rob) -> int:
    return 87 if rob.gotos < 2 else 15


def _ended(vs) -> dict:
    run = vs.data["runs"][-1]
    keep = ("state", "error", "spots", "spot", "added", "skipped", "kept", "left_out", "unchecked", "wifi", "home_failed")
    return {"run": {k: run.get(k) for k in keep},
            "wifi": [[r["room"], r["x_m"], r["y_m"], r["signal"]] for r in vs.data["wifi"]["readings"]]}


async def _run(h, vs, room=None) -> dict:
    conn, _eng = await _start_and_wait(h, room)
    return {"refused": conn.error[0]} if conn.error else _ended(vs)


async def _map_changed(h, vs) -> dict:
    vs.data["link"]["dock"] = {"x_m": 7.0, "y_m": 3.5}                 # 0.5 m from where the robot's map has it
    return await _run(h, vs)


# What WP11 adds to a Valetudo robot's rooms answer (contracts §5.8, §20.2): the cleaning presets, its own rooms (from
# the map the answer read already) and the rooms a zone preset is made of. Each is there; the rest is the base's.
WP11_GAINS = ("presets", "segments", "zone_rooms")


async def _status(h, vs) -> dict:
    # The whole answer, as it was at the robot base: what a REST answer gains later (contracts §5.8) is checked
    # against it, key by key.
    got = (await _ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert all(k in got for k in WP11_GAINS)
    return {k: v for k, v in got.items() if k not in WP11_GAINS}


async def _control(h, vs) -> list:
    return [(await _ws(wsv.ws_vacuum_robot_control, h, action=a)).error for a in vr.CONTROL_ACTIONS]


_KITCHEN_FIRST = vr.plan_spots(_house(), "Kitchen")["spots"][0]

# name: (the fake Valetudo's settings, what is done, Stop at this go-to)
CASES = {
    "full_run": ({"wifi": _wifi_status}, _run, None),
    "unreachable_spot": ({"unreachable": {(_KITCHEN_FIRST["x"], _KITCHEN_FIRST["y"])}},
                         lambda h, vs: _run(h, vs, "Kitchen"), None),
    "stop_mid_run": ({"wifi": _wifi_status}, _run, 3),
    "taken_over": ({"status_after": (2, "cleaning")}, _run, None),
    "low_battery": ({"battery": _low_after_two}, _run, None),
    "robot_error": ({"status_error_at": 2}, _run, None),
    "reads_lost": ({"fail_reads": {2, 3}}, lambda h, vs: _run(h, vs, "Pantry"), None),
    "refused_map_changed": ({}, _map_changed, None),
    "refused_low_battery": ({"battery": 12}, _run, None),
    # The field rule, as every kind keeps it (the owner, 2026-12-01: "Same rule everywhere"; contracts R5's "no
    # charging check" for Valetudo is over): 30 % on its dock, and idle off its dock, are refused with one state read.
    "refused_at_30_on_dock": ({"battery": 30}, lambda h, vs: _run(h, vs, "Pantry"), None),
    "refused_off_dock": ({"status_after": (0, "idle")}, lambda h, vs: _run(h, vs, "Pantry"), None),
    "status_rooms": ({}, _status, None),
    "control": ({}, _control, None),
}


def _record(name: str, entity: str = "", go=None, seen: list | None = None) -> dict:
    """A case recorded; go: done instead of the case's own; seen: given, the store afterwards is put in it."""
    robot_kw, case_go, stop_at = CASES[name]
    go = go or case_go
    with pytest.MonkeyPatch.context() as mp:
        for k, v in (("POLL_S", 0.0), ("DWELL_S", 0.0), ("DWELL_MORE_S", 0.0), ("GOTO_TIMEOUT_S", GOTO_TIMEOUT_S)):
            mp.setattr(vr, k, v)
        rob = _Valetudo(**robot_kw)
        h, vs, _cal, _ = _house_with(mp, rob)
        vs.auth = {"user": LOGIN[0], "password": LOGIN[1]}
        if entity:
            vs.data["robot"]["entity"] = entity
        robot = _Robot(rob, h, stop_at)
        mp.setattr(vr, "time", SimpleNamespace(monotonic=robot.monotonic))
        ended = asyncio.run(go(h, vs))
    if seen is not None:
        seen.append(vs)
    return json.loads(json.dumps({"ended": ended, "requests": robot.log}))


def _golden() -> dict:
    return json.loads(LOG.read_text(encoding="utf-8"))


def _dump(cases: dict) -> str:
    """One request a line, so a change to what the robot is sent reads as a diff of requests."""
    parts = []
    for name, c in cases.items():
        reqs = ",\n    ".join(json.dumps(r) for r in c["requests"])
        parts.append(f' {json.dumps(name)}: {{\n  "ended": {json.dumps(c["ended"])},\n  "requests": [\n    {reqs}]}}')
    return '{"_about": ' + json.dumps(ABOUT) + ",\n" + ",\n".join(parts) + "\n}\n"


# ── the golden log ──────────────────────────────────────────────────────────

# What the robot's status answer gains later (contracts §5.8: today's answer plus exactly these keys): the Beacon
# improvement program's block (§21.7.1), off here, and no request for it; and the robot card's map of the floor its map
# is linked onto (floor_map, views/robovac_own.js, 2026-11-30), read from PadSpan's own rooms, no request either.
# The robot card's parity with a robot through Home Assistant (2026-12-01): own_entity, and map_data from the map the
# answer read already, no request either.
ADDED = {"beacon", "floor_map", "own_entity", "map_data", "furnish"}   # furnish: the card's Build furniture (2026-12-13)


def _base_answer(name: str, ended):
    """contracts §5.8: a REST status answer is the one at the robot base plus exactly the keys later packages add;
    here link.kept_rooms (RL), False for a link made onto an empty floor, and ADDED (the beacon block, off)."""
    if name == "status_rooms":
        link = dict(ended["link"])
        assert link.pop("kept_rooms") is False
        assert ended["beacon"]["on"] is False and ended["beacon"]["reading"] is None
        ended = {**{k: v for k, v in ended.items() if k not in ADDED}, "link": link}
    return ended


@pytest.mark.parametrize("name", list(CASES))
def test_a_valetudo_robot_is_sent_exactly_what_it_was_before_the_drivers(name):
    got, want = _record(name), _golden()[name]
    assert got["requests"] == want["requests"]
    if name == "status_rooms":
        assert set(got["ended"]) - set(want["ended"]) == ADDED
    assert _base_answer(name, got["ended"]) == want["ended"]


def test_the_golden_log_holds_every_case_and_only_those():
    assert set(_golden()) == set(CASES) | {"_about"}
    assert all(r[3] for c in CASES for r in _golden()[c]["requests"])   # every request at the address, with the login


def test_the_log_does_not_depend_on_the_machine():
    # Recorded twice, the same: nothing in it waits on the wall clock or on how the event loop happens to run.
    assert _record("unreachable_spot") == _record("unreachable_spot")
    assert _record("stop_mid_run") == _record("stop_mid_run")


def test_a_robot_with_an_address_is_valetudo_rest_whatever_else_is_saved():
    # robot_driver_plan §0.3: a robot's address always wins; a Home Assistant robot saved beside it changes nothing.
    assert _record("full_run", entity="vacuum.robot") == _golden()["full_run"]


def test_a_valetudo_robot_counts_no_run_word_and_its_runs_say_no_via(monkeypatch):
    # Plan §8: a house with a Valetudo robot gets no run word per go-to; its run records are as they were. Since
    # 2026-12-01 its once-a-day words and the field rule's refusals count, as every kind's do.
    from custom_components.padspan_ha import telemetry as T
    got: list = []
    monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: got.append(ev) or True)
    stores: list = []
    for name in ("full_run", "unreachable_spot", "stop_mid_run", "taken_over", "reads_lost", "refused_map_changed"):
        assert _record(name, seen=stores) == _golden()[name]
    assert "robot_run:started" in got and not [e for e in got if e.startswith("robot_drv:")]
    assert all("via" not in r for vs in stores for r in vs.data["runs"])
    drv = vr.ValetudoRestDriver(SimpleNamespace(data={}), None, BASE)
    drv.count("goto_sent")
    assert not [e for e in got if e.startswith("robot_drv:")]
    monkeypatch.setattr(vi, "_counted_on", {})
    drv.count("start_not_charging")
    drv.seen()
    drv.seen()
    assert [e for e in got if e.startswith("robot_drv:")] == ["robot_drv:start_not_charging",
                                                              "robot_drv:kind_valetudo_rest"]


def test_the_one_time_ok_changes_nothing_for_a_valetudo_robot():
    # PadSpan has driven Valetudo robots: an OK sent for one is neither needed nor kept, and the run is today's.
    async def go(h, vs):
        conn = await _ws(wsv.ws_vacuum_run_start, h, ok_untested=True)
        await h.data[DOMAIN][vr.DATA_RUN]._task
        return {"refused": conn.error[0]} if conn.error else _ended(vs)
    stores: list = []
    assert _record("full_run", go=go, seen=stores) == _golden()["full_run"]
    assert "ok_kinds" not in stores[0].data["robot"]


def test_the_dock_rule_is_the_same_whatever_gives_the_dock():
    lk = {"to_m": [0.01, 0, 0, 0, 0.01, 0], "dock": {"x_m": 7.5, "y_m": 3.5}}
    vmap = _house()
    dock = next(e for e in vmap["entities"] if e["type"] == "charger_location")["points"]
    assert vr.map_check(lk, vmap) is None and vr.dock_check(lk, {"x": dock[0], "y": dock[1]}) is None
    assert vr.dock_check(lk, None) == "no_dock" == vr.map_check(lk, {**vmap, "entities": []})
    assert vr.dock_check(lk, {"x": dock[0] + 31, "y": dock[1]}) == "map_changed"          # 31 cm on
    assert vr.dock_check(lk, {"x": dock[0] + 29, "y": dock[1]}) is None
    assert vr.dock_check({"to_m": lk["to_m"]}, {"x": dock[0], "y": dock[1]}) == "map_changed"   # no dock imported


def test_a_links_to_m_turned_round():
    rnd = random.Random(3)
    for _ in range(50):
        a = math.radians(rnd.uniform(0, 360))
        s, flip = rnd.uniform(0.0005, 0.02), rnd.choice((1, -1))     # robot units in metres; some maps are mirrored
        aff = [s * math.cos(a), -s * math.sin(a) * flip, rnd.uniform(-20, 20),
               s * math.sin(a), s * math.cos(a) * flip, rnd.uniform(-20, 20)]
        inv = vi.invert(aff)
        x, y = rnd.uniform(-9000, 9000), rnd.uniform(-9000, 9000)
        bx, by = vi._apply(inv, *vi._apply(aff, x, y))
        assert abs(bx - x) < 1e-6 and abs(by - y) < 1e-6
    # The owner's P10 fit (p10align/final.json): 180°, not mirrored, x_m = 7.12 - x_mm/1000, y_m = y_mm/1000 - 6.27.
    p10 = [-0.001, 0, 7.12, 0, 0.001, -6.27]
    assert [round(v, 9) for v in vi.invert(p10)] == [-1000.0, 0.0, 7120.0, 0.0, 1000.0, 6270.0]
    assert vi.invert([1, 2, 0, 2, 4, 0]) is None and vi.invert([0.01, 0, 0]) is None and vi.invert(None) is None


# ── the Valetudo REST driver ────────────────────────────────────────────────

def _rest(monkeypatch, **robot_kw):
    rob = _Valetudo(**robot_kw)
    h, vs, _cal, _ = _house_with(monkeypatch, rob)
    sent: list[tuple] = []
    real = rob.call

    async def call(hass, base, method, path, body=None, auth=None):
        sent.append((base, method, path, body, auth))
        return await real(hass, base, method, path, body, auth)
    rob.call = call
    return rob, h, vs, sent


def test_the_driver_is_valetudo_rest_at_the_robots_address(monkeypatch):
    _rob, h, vs, sent = _rest(monkeypatch)
    vs.data["robot"]["entity"] = "vacuum.robot"
    drv = vr.driver_for(h, vs)
    assert type(drv) is vr.ValetudoRestDriver and drv.kind == "valetudo_rest" and drv.base == BASE   # the link's
    drv.ready()
    vs.data["robot"]["url"] = "http://192.168.1.60/"
    assert vr.driver_for(h, vs).base == "http://192.168.1.60"                                      # the card's first
    vs.data["robot"]["url"] = ""
    vs.data["link"].update(read="camera_png", ref="camera.robot_map")
    # No address: the robot picked in Home Assistant (WP4, tests/test_robot_ha.py); with none picked either, REST
    # refuses no_address, where the engine did before the drivers.
    vs.data["robot"].pop("entity")
    with pytest.raises(vr.RunRefused) as e:
        vr.driver_for(h, vs).ready()
    assert e.value.code == "no_address" and str(e.value) == "Give the robovac's address first" and sent == []


def test_each_method_sends_the_one_request_it_holds(monkeypatch):
    _rob, h, vs, sent = _rest(monkeypatch, wifi=_wifi_status)
    vs.auth = {"user": LOGIN[0], "password": LOGIN[1]}
    drv, lk = vr.driver_for(h, vs), vs.data["link"]

    async def go():
        st, pos, vmap = await drv.state(), await drv.pose(), await drv.plan_map()
        return (st, pos, vmap, await drv.map_changed(lk, vmap), await drv.plan(lk, vmap, ""), await drv.timer_soon(),
                await drv.goto(752, 352), await drv.wifi(), [await drv.control(a) for a in vr.CONTROL_ACTIONS])
    st, pos, vmap, moved, plan, soon, went, wifi, ctl = asyncio.run(go())
    assert [s[1:4] for s in sent] == [
        ("GET", vr.ATTRS_PATH, None), ("GET", vr.MAP_PATH, None), ("GET", vr.MAP_PATH, None), ("GET", vr.TIMERS_PATH, None),
        ("PUT", vr.GOTO_PATH, {"action": "goto", "coordinates": {"x": 752, "y": 352}}), ("GET", vr.WIFI_PATH, None),
        ("PUT", vr.CONTROL_PATH, {"action": "start"}), ("PUT", vr.CONTROL_PATH, {"action": "pause"}),
        ("PUT", vr.CONTROL_PATH, {"action": "home"})]
    assert all(s[0] == BASE and s[4] == LOGIN for s in sent)
    assert st["status"] == "docked" and st["battery"] == 87 and st["charging"] is False      # robot_state's reading
    assert pos == {"x": 750.0, "y": 350.0, "a": 90.0}                                     # robot_spot's, in cm
    assert moved is None and plan == vr.plan_spots(_house())                               # map_check; every room
    assert soon is None and went == "sent" and wifi["state"] == "connected" and ctl == [None, None, None]
    # Home Assistant's context (who pressed it, contracts §3.1) changes nothing a Valetudo robot is sent.
    asyncio.run(drv.control("home", context=SimpleNamespace(user_id="u1")))
    assert sent[-1] == (BASE, "PUT", vr.CONTROL_PATH, {"action": "home"}, LOGIN)
    # The login is read as each request is sent, as the engine read it before the drivers.
    vs.auth = {"user": "other", "password": "pw"}
    asyncio.run(drv.state())
    assert sent[-1][4] == ("other", "pw")


def test_a_timer_read_that_fails_says_nothing_and_counts_quietly(monkeypatch):
    from custom_components.padspan_ha import quiet_errors as Q
    rob, h, vs, sent = _rest(monkeypatch)
    real = rob.call

    async def no_timers(hass, base, method, path, body=None, auth=None):
        if path == vr.TIMERS_PATH:
            raise vr.RobotError("refused", "The robovac answered HTTP 404")
        return await real(hass, base, method, path, body, auth)
    rob.call = no_timers
    before = Q.COUNTS["vacuum_run:timers"]
    assert asyncio.run(vr.driver_for(h, vs).timer_soon()) is None
    assert Q.COUNTS["vacuum_run:timers"] == before + 1


def test_the_engine_reaches_the_robot_only_through_its_driver():
    src = (CC / "vacuum_run.py").read_text(encoding="utf-8")
    engine = src[src.index("class RunEngine:"):src.index("def robot_wifi_snapshot(")]
    for word in ("robot_call(", "basic_auth(", "robot_base(", "robot_state(", "robot_spot(", "map_check(", "plan_spots",
                 "_PATH"):
        assert word not in engine, word
    # Every request in the module is the REST driver's (robot_call's own def aside).
    rest = src[src.index("class ValetudoRestDriver("):src.index("def driver_for(")]
    assert src.count("robot_call(") == rest.count("robot_call(") + 1 and "async def robot_call(" in src
    # The REST driver holds every member the base leaves to each kind (the ones that reach the robot); the base's
    # other members are a Valetudo robot's own values (WP3), which it inherits.
    wanted = {n for n, v in vars(vr.RobotDriver).items()
              if callable(v) and not n.startswith("__") and "raise NotImplementedError" in inspect.getsource(v)}
    assert wanted == {"ready", "state", "pose", "plan_map", "map_changed", "plan", "timer_soon", "goto", "wifi", "control"}
    assert wanted <= set(vars(vr.ValetudoRestDriver))


if __name__ == "__main__":
    from custom_components.padspan_ha import licence as _licence
    _licence._clock = lambda: tests.conftest.LICENCE_TODAY_TS      # the licence's day as under pytest (conftest)
    LOG.write_text(_dump({name: _record(name) for name in CASES}), encoding="utf-8", newline="\n")
    print(f"wrote {LOG}")
