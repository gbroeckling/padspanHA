"""A power team lets someone else's off stand (2026-12-21).

Found in a house: a team with no power source, one Hue bulb, and a remote whose automation sent the bulb its own
commands. The remote turned the bulb on; the team came on with it and went on sending the day's light while the bulb
started. The remote's off two seconds later was taken for the echo of the team's own send (any change that soon after a
send was ours), and the next send lit it again: three times in a row, within a second each. Asked, the owner: a team
should "always let someone else's off stand".

So the Manager hears every light command Home Assistant runs and tells a team, as the command runs, that someone else
switches one of its lights off (Team.heard): a team whose off is its bulbs' goes off with it; one that cuts its power
holds that light off in every send of its own (the start, the minute's move, a stray, a bulb that never answered) until
the team is next switched on from off, or they turn it on. A state report is read as before: in the moments after a send
of ours it is ours (a bulb starting up says what it shows in pieces), whatever command came before that send. Their on,
and their brightness and colour, are as before.
"""
from __future__ import annotations

import asyncio
import sys
import types
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import power_team as P
from tests.test_power_team import CFG, SCFG, House, Strings
from tests.test_power_team_colour_only import UP, ha  # noqa: F401 - the fixture, used by name

run = asyncio.run
CLOSET = {**SCFG, "id": "closet01", "name": "Closet", "bulbs": ["light.b1"]}


def _team(h: House, cfg: dict) -> tuple[P.Team, list, list]:
    """The team on the fake house, with what it spawns (its off after someone else's: run by the test) and counts."""
    t = P.Team(dict(cfg), h.io)
    spawned: list = []
    noted: list = []
    h.io.spawn, h.io.noted = spawned.append, noted.append
    return t, spawned, noted


def _at_first_wait(h: House, then) -> list[float]:
    """The first time the team waits between its sends, `then` runs (once); the list says when."""
    real, fired = h.io.sleep, []

    async def sleep(s: float) -> None:
        await real(s)
        if not fired:
            fired.append(h.t)
            await then()
    h.io.sleep = sleep
    return fired


def _lit_after(h: House, eid: str, at: float) -> list:
    return [c for c in h.calls if c[1] == eid and c[0] >= at and c[2] == "turn_on"]


def _finish(spawned: list) -> None:
    for c in spawned:
        run(c)
    spawned.clear()


# ── a team whose on and off are its bulbs' ────────────────────────────────────
def test_a_remotes_off_while_the_team_starts_turns_the_team_off_and_is_never_lit_again() -> None:
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    h.drop["light.b1"] = 1                                     # it misses the team's first send: the team goes on sending

    async def remote_off() -> None:
        t.heard("light.b1", "off")                             # Home Assistant runs the remote's turn_off...
        await t.on_bulb("light.b1", *h.outside("light.b1", False))   # ... and the bulb says so
    fired = _at_first_wait(h, remote_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))    # the remote's on: the team comes on too
    assert fired and t.phase == "off" and _lit_after(h, "light.b1", fired[0]) == []
    _finish(spawned)                                           # the team's own off
    assert t.phase == "off" and not t.is_on and h.states["light.b1"].state == "off"
    assert _lit_after(h, "light.b1", fired[0]) == [] and noted == ["off_kept"]


def test_their_off_with_a_fade_turns_the_team_off_in_that_fade() -> None:
    h = Strings()
    t, spawned, noted = _team(h, SCFG)
    run(t.turn_on())
    h.t += 2
    t.heard("light.b2", "off", 30)
    _finish(spawned)
    offs = [d for _, e, s, d in h.calls if s == "turn_off"]
    assert t.phase == "off" and offs and all(d.get("transition") == 30 for d in offs)
    assert all(h.states[b].state == "off" for b in SCFG["bulbs"]) and noted == ["off_kept"]
    # Long after its own send, their off turns it off as it always did; not counted (nothing was ever undone then).
    run(t.turn_on())
    h.t += 120
    t.heard("light.b1", "off")
    _finish(spawned)
    assert t.phase == "off" and noted == ["off_kept"]


def test_an_off_no_command_explains_moments_after_our_send_is_still_ours() -> None:
    """A bulb starting up may say "off" before it says what it shows: the team goes on until it answers, as before."""
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    h.drop["light.b1"] = 1

    async def stale_off() -> None:
        await t.on_bulb("light.b1", *h.outside("light.b1", False))
    fired = _at_first_wait(h, stale_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))
    assert fired and t.phase == "ready" and h.states["light.b1"].state == "on" and noted == [] and spawned == []


def test_their_on_changes_nothing_and_a_stale_off_after_it_is_ours() -> None:
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    h.drop["light.b1"] = 1

    async def their_on_then_a_stale_off() -> None:
        t.heard("light.b1", "on")
        await t.on_bulb("light.b1", *h.outside("light.b1", False))
    fired = _at_first_wait(h, their_on_then_a_stale_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))
    assert fired and t.phase == "ready" and h.states["light.b1"].state == "on" and noted == [] and spawned == []


def test_after_their_off_the_owners_on_stands_against_a_stale_report() -> None:
    """Their off, the owner's on from the card two seconds later, then a late "off" from before: the team stays on."""
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    run(t.turn_on())
    h.t += 60
    t.heard("light.b1", "off")
    _finish(spawned)
    assert t.phase == "off"
    h.t += 2
    run(t.turn_on())                                           # the owner, on the card
    assert t.phase == "ready" and h.states["light.b1"].state == "on"
    h.t += 1
    run(t.on_bulb("light.b1", SimpleNamespace(state="off", attributes={}), h.states["light.b1"]))   # the late report
    assert t.phase == "ready" and t.is_on and spawned == []


def test_after_their_on_the_owners_off_stands_against_a_late_on() -> None:
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    t.heard("light.b1", "on")                                  # an automation's on...
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=90)))     # ... and the team comes on with it
    assert t.phase == "ready"
    h.t += 1
    run(t.turn_off())                                          # the owner
    h.t += 1
    run(t.on_bulb("light.b1", SimpleNamespace(state="on", attributes={"brightness": 90}), h.states["light.b1"]))
    assert t.phase == "off" and noted == [] and spawned == []


def test_their_off_while_the_team_is_off_or_its_power_is_cut_changes_nothing() -> None:
    h = Strings()
    t, spawned, noted = _team(h, SCFG)
    t.heard("light.b1", "off")
    assert t.phase == "off" and spawned == [] and noted == []
    t.heard("light.elsewhere", "off")                          # not its light
    assert spawned == []


# ── a team that cuts its power ────────────────────────────────────────────────
def _powered() -> tuple[House, P.Team, list, list]:
    h = House(boot=0.0)
    t, spawned, noted = _team(h, CFG)                          # the dimmer and two bulbs; its off cuts the power
    assert not t.by_bulbs
    return h, t, spawned, noted


def _off(h: House, eid: str) -> None:
    h.states[eid] = SimpleNamespace(state="off", attributes={})


def test_a_team_that_cuts_its_power_holds_off_a_bulb_they_turned_off_in_every_send_of_its_own() -> None:
    h, t, spawned, noted = _powered()

    async def b2_off() -> None:
        t.heard("light.b2", "off")
        old = h.states["light.b2"]
        _off(h, "light.b2")
        await t.on_bulb("light.b2", h.states["light.b2"], old)
    fired = _at_first_wait(h, b2_off)
    run(t.turn_on())
    assert fired and t.phase == "ready" and t.missing == [] and t.is_on and spawned == []
    assert h.states["light.b2"].state == "off" and _lit_after(h, "light.b2", fired[0]) == [] and _lit_after(h, "light.b1", fired[0])
    assert noted == ["bulb_left_off"]
    # The minute's move, and a stray, leave it off too.
    h.now_target = {"brightness": 150, "kelvin": 3500}
    h.t += 60
    run(t.tick())
    h.t += 60
    run(t.tick())
    assert h.states["light.b2"].state == "off" and _lit_after(h, "light.b2", fired[0]) == []
    assert h.states["light.b1"].attributes["brightness"] == 150
    # Their on lets it go: the next move gives it the team's light.
    t.heard("light.b2", "on")
    h.states["light.b2"] = SimpleNamespace(state="on", attributes={"brightness": 20, "color_temp_kelvin": 2700})
    h.now_target = {"brightness": 120, "kelvin": 3000}
    h.t += 60
    run(t.tick())
    assert h.states["light.b2"].attributes["brightness"] == 120


def test_switched_on_from_off_the_team_lights_a_bulb_they_had_turned_off() -> None:
    h, t, spawned, noted = _powered()
    run(t.turn_on())
    t.heard("light.b2", "off")
    _off(h, "light.b2")
    run(t.turn_off())
    h.t += 30
    run(t.turn_on())
    assert h.states["light.b2"].state == "on" and t.phase == "ready"
    # The wall's own off and on: the same.
    t.heard("light.b1", "off")
    _off(h, "light.b1")
    h.t += 30
    run(t.on_power(*h.wall(False)))
    h.t += 30
    run(t.on_power(*h.wall(True)))
    assert h.states["light.b1"].state == "on" and t.phase == "ready"


def test_their_off_between_two_of_our_sends_in_one_round_is_never_followed_by_ours() -> None:
    h, t, spawned, noted = _powered()
    real = h.io.call
    first = []

    async def call(domain: str, service: str, data: dict) -> None:
        await real(domain, service, data)
        if data["entity_id"] == "light.b1" and not first:
            first.append(h.t)
            t.heard("light.b2", "off")                         # their off lands while ours to b1 is being sent
            _off(h, "light.b2")
    h.io.call = call
    run(t.turn_on())
    assert first and h.states["light.b2"].state == "off" and _lit_after(h, "light.b2", first[0]) == []
    assert t.phase == "ready" and t.missing == []


def test_their_off_while_the_power_comes_on_is_held_too() -> None:
    h, t, spawned, noted = _powered()
    real = h.io.call

    async def call(domain: str, service: str, data: dict) -> None:
        await real(domain, service, data)
        if data["entity_id"] == "light.dimmer":
            t.heard("light.b2", "off")
            _off(h, "light.b2")
    h.io.call = call
    run(t.turn_on())
    assert h.states["light.b2"].state == "off" and not [c for c in h.calls if c[1] == "light.b2"] and t.phase == "ready"


def test_a_colour_only_light_never_holds_or_switches() -> None:
    h = House(boot=0.0)
    t, spawned, noted = _team(h, {**CFG, "off": "bulbs"})
    c = P.ColourLight(t, "light.u1", "")
    c.heard("light.u1", "off")
    c.heard("light.u1", "on")
    assert c._held == set() and c.phase == "off" and spawned == [] and noted == []


# ── which way a command switches a light ─────────────────────────────────────
def _st(state: str, bri: int | None = None) -> SimpleNamespace:
    return SimpleNamespace(state=state, attributes={} if bri is None else {"brightness": bri})


def test_which_way_a_command_switches_a_light_as_home_assistant_runs_it() -> None:
    on, half, off = _st("on", 255), _st("on", 128), _st("off")
    assert P._switch("turn_off", {}, on) == "off" and P._switch("turn_off", {}, off) == "off"
    assert P._switch("toggle", {}, on) == "off" and P._switch("toggle", {}, off) == "on"
    assert P._switch("turn_on", {}, off) == "on" and P._switch("turn_on", {"rgb_color": [1, 2, 3]}, on) == "on"
    for zero in ({"brightness": 0}, {"brightness_pct": 0}, {"brightness_pct": "0"}, {"brightness_pct": 0.1}):
        assert P._switch("turn_on", zero, on) == "off", zero
    # A dim-down press is an off only where it comes to nothing (Home Assistant's own sums).
    assert P._switch("turn_on", {"brightness_step_pct": -10}, half) == "on"
    assert P._switch("turn_on", {"brightness_step_pct": -50}, half) == "off"
    assert P._switch("turn_on", {"brightness_step_pct": "-60"}, half) == "off"
    assert P._switch("turn_on", {"brightness_step": -100}, half) == "on" and P._switch("turn_on", {"brightness_step": -128}, half) == "off"
    assert P._switch("turn_on", {"brightness_step_pct": 20}, off) == "on"         # an off light steps up from 0
    assert P._switch("turn_on", {"brightness_step_pct": -20}, off) == "off"       # and stays off
    assert P._switch("turn_on", {"brightness_step_pct": -10, "brightness_step": 50}, half) == "on"   # the step in brightness wins
    assert P._switch("reload", {}, on) is None and P._switch("turn_on", None, None) == "on"
    assert P._targets({"entity_id": "light.a, light.b"}) == ["light.a", "light.b"]
    assert P._targets({"entity_id": ["light.a"]}) == ["light.a"] and P._targets({"area_id": "x"}) == [] and P._targets(None) == []


def test_the_lights_a_command_reaches_by_area_device_or_label_are_home_assistants_reading(monkeypatch) -> None:
    members = {"light.b1": 1, "light.b2": 2}
    assert P._reached(None, {"entity_id": "light.b1, light.kitchen"}, members) == {"light.b1"}
    assert P._reached(None, {"entity_id": "all"}, members) == {"light.b1", "light.b2"}
    seen = []
    target = types.ModuleType("homeassistant.helpers.target")

    class TargetSelection:
        def __init__(self, data):
            seen.append(dict(data))
    target.TargetSelection = TargetSelection
    target.async_extract_referenced_entity_ids = lambda hass, sel: SimpleNamespace(referenced={"light.x"}, indirectly_referenced={"light.b2", "light.y"})
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.target", target)
    assert P._reached("hass", {"area_id": "closet"}, members) == {"light.b2"} and seen == [{"area_id": "closet"}]
    # Where Home Assistant cannot read it, what the command names: never an exception out of the listener.
    target.async_extract_referenced_entity_ids = lambda hass, sel: 1 / 0
    assert P._reached("hass", {"area_id": "closet", "entity_id": "light.b1"}, members) == {"light.b1"}


# ── the Manager tells the team as the command runs ───────────────────────────
@pytest.fixture
def heard_by(ha):  # noqa: F811 - the fixture
    cfg = P.sanitize_teams([{**UP, "colour_only": []}])[0]     # off = its bulbs', and neither keeps nor shares a colour
    m = ha.manager()
    m.reload([cfg])
    for c in ha.tasks:
        c.close()
    ha.tasks.clear()
    (name, command), = ha.commands                             # it listens all the same: for whose off it was
    assert name == "call_service"
    t = m.teams[cfg["id"]]
    told: list = []
    t.heard = lambda e, way, fade=None: told.append((e, way, fade))

    def send(service: str, data: dict, ctx: str = "auto1", domain: str = "light") -> list:
        told.clear()
        command(SimpleNamespace(data={"domain": domain, "service": service, "service_data": data},
                                context=SimpleNamespace(id=ctx, user_id=None, parent_id="01J")))
        return list(told)
    return SimpleNamespace(m=m, t=t, send=send, ha=ha)


def test_the_manager_tells_a_team_which_way_someone_elses_command_switches_its_lights(heard_by) -> None:
    s, states = heard_by.send, heard_by.ha.h.states
    assert s("turn_off", {"entity_id": "light.b1", "transition": 4}) == [("light.b1", "off", 4)]
    assert s("turn_on", {"entity_id": ["light.b1", "light.kitchen"], "brightness_pct": 50}) == [("light.b1", "on", None)]
    states["light.b2"] = SimpleNamespace(state="on", attributes={"brightness": 20})
    assert s("turn_on", {"entity_id": "light.b2", "brightness_step_pct": -10}) == [("light.b2", "off", None)]
    assert s("toggle", {"entity_id": "light.b2"}) == [("light.b2", "off", None)]
    assert sorted(s("turn_off", {"entity_id": "all"})) == [("light.b1", "off", None), ("light.b2", "off", None)]
    assert s("turn_off", {"entity_id": "light.dimmer"}) == []          # its power source: on_power's, as before
    assert s("turn_off", {"entity_id": "switch.p1"}, domain="switch") == []
    assert s("reload", {"entity_id": "light.b1"}) == []
    heard_by.m._ours.append("ours1")
    assert s("turn_off", {"entity_id": "light.b1"}, ctx="ours1") == []  # its own command is never someone else's
    assert heard_by.m._others == {}                             # what each asked for: only where a colour is kept or shared


def test_someone_elses_off_through_the_manager_turns_the_team_off_at_once(ha) -> None:  # noqa: F811 - the fixture
    """End to end through the Manager: the remote's off is heard while the team is starting; it stops sending and goes
    off, before the bulb has said anything."""
    cfg = P.sanitize_teams([{**UP, "colour_only": []}])[0]
    m = ha.manager()
    m.reload([cfg])
    for c in ha.tasks:
        c.close()
    ha.tasks.clear()
    (name, command), = ha.commands
    t = m.teams[cfg["id"]]
    run(t.turn_on())                                           # on, in the day's light
    t.phase, gen = "starting", t._gen                          # as while it starts its bulbs
    command(SimpleNamespace(data={"domain": "light", "service": "turn_off", "service_data": {"entity_id": "light.b1"}},
                            context=SimpleNamespace(id="remote1", user_id=None, parent_id="01J")))
    assert t.phase == "off" and t._gen > gen and len(ha.tasks) == 1
    run(ha.tasks.pop())
    assert all(ha.h.states[b].state == "off" for b in ("light.b1", "light.b2")) and not t.is_on
