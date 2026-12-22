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
    assert c._held == {} and c.phase == "off" and spawned == [] and noted == []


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
    t.heard = lambda e, way, fade=None, own_too=False: told.append((e, way, fade) + (("own too",) if own_too else ()))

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


# ── review round 2 (2026-12-21): the races and the edges ─────────────────────
def test_their_off_during_the_minutes_send_to_a_missing_bulb_is_not_undone_by_the_rest_of_the_tick() -> None:
    """Three strings, one never answering: the minute asks it again. Their off lands during that send. The tick must
    not set the team ready again, nor send the day's move to them all."""
    h = Strings()
    t, spawned, noted = _team(h, SCFG)
    h.drop["light.b3"] = 99
    run(t.turn_on())
    assert t.phase == "failed" and t.missing == ["light.b3"]
    real = h.io.call
    at = []

    async def call(domain: str, service: str, data: dict) -> None:
        await real(domain, service, data)
        if data["entity_id"] == "light.b3" and not at:
            at.append(h.t)
            t.heard("light.b1", "off")
            h.states["light.b1"] = SimpleNamespace(state="off", attributes={})
    h.io.call = call
    h.now_target = {"brightness": 90, "kelvin": 3000}       # the day moved: a move would go to every string
    h.t += 60
    run(t.tick())
    assert at and t.phase == "off" and [c for c in h.calls if c[0] >= at[0] and c[2] == "turn_on" and c[1] != "light.b3"] == []
    _finish(spawned)
    assert all(h.states[b].state == "off" for b in ("light.b1", "light.b2")) and t.phase == "off"


def test_their_on_just_after_their_own_off_stands() -> None:
    """A remote pressed off and at once on again: the team's off, still being sent, stops; the bulb stays on."""
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    run(t.turn_on())
    h.t += 60

    async def press() -> None:
        h.io.spawn = asyncio.ensure_future
        t.heard("light.b1", "off")                          # the remote's off: the team's off starts at once
        task = t._off_task
        await asyncio.sleep(0)                              # it sends off, then waits to look again
        t.heard("light.b1", "on")                           # the remote's on
        h.states["light.b1"] = SimpleNamespace(state="on", attributes={"brightness": 128})
        await task
    run(press())
    offs = [c for c in h.calls if c[0] >= 60 and c[2] == "turn_off"]
    assert len(offs) == 1 and h.states["light.b1"].state == "on"
    # Their on before the team's off even began: none of it is sent.
    h2 = Strings()
    t2, spawned2, _ = _team(h2, CLOSET)
    run(t2.turn_on())
    h2.t += 60
    t2.heard("light.b1", "off")
    t2.heard("light.b1", "on")
    n = len(h2.calls)
    _finish(spawned2)
    assert len(h2.calls) == n and t2.phase == "ready"          # the team is as its bulb is: on


def test_kept_and_left_off_are_counted_only_where_the_team_would_have_undone_it() -> None:
    h = Strings()
    t, spawned, noted = _team(h, SCFG)
    run(t.turn_on())
    h.t += 1
    t.heard("light.b1", "off", own_too=True)                # the same command turns the team's own light off too
    _finish(spawned)
    assert t.phase == "off" and noted == []
    h2, t2, spawned2, noted2 = _powered()
    run(t2.turn_on())
    t2.heard("light.b2", "off")                             # held: counted when a send of the team's is held back...
    _off(h2, "light.b2")
    assert noted2 == []
    h2.now_target = {"brightness": 90, "kelvin": 3000}
    for _ in range(3):
        h2.t += 60
        run(t2.tick())
    assert noted2 == ["bulb_left_off"]                       # ... once a hold, however many it held back
    run(t2.turn_off())
    run(t2.turn_on())
    t2.heard("light.b2", "off")                             # held again while it is on...
    h2.t += 60
    run(t2.tick())
    assert noted2 == ["bulb_left_off"]                       # ... a minute that sends nothing holds nothing back
    h2.now_target = {"brightness": 60, "kelvin": 2600}
    h2.t += 60
    run(t2.tick())
    assert noted2 == ["bulb_left_off", "bulb_left_off"]      # the day's move would have lit it: counted


def test_a_held_bulb_turned_on_by_any_means_is_led_again() -> None:
    """The Hue app, or a remote bound to the bulb, turns it back on: no command Home Assistant ran, but the team sees
    it come on long after its own sends, and lets the hold go."""
    h, t, spawned, noted = _powered()
    run(t.turn_on())
    t.heard("light.b2", "off")
    _off(h, "light.b2")
    h.t += 60
    old = h.states["light.b2"]
    # Back as it was (a Hue bulb's power-on "previous"): nothing in it is a hand's.
    h.states["light.b2"] = SimpleNamespace(state="on", attributes={"brightness": 200, "color_temp_kelvin": 4000})
    run(t.on_bulb("light.b2", h.states["light.b2"], old))
    assert "light.b2" not in t._held and not t.manual
    h.now_target = {"brightness": 140, "kelvin": 3200}
    h.t += 60
    run(t.tick())
    assert _lit_after(h, "light.b2", h.t) and h.states["light.b2"].attributes["brightness"] == 140
    # Seen coming on just after a send of the team's own: still held (that may be its own send's doing).
    t.heard("light.b1", "off")
    _off(h, "light.b1")
    t._sent_at = h.t
    old = h.states["light.b1"]
    h.states["light.b1"] = SimpleNamespace(state="on", attributes={})
    run(t.on_bulb("light.b1", h.states["light.b1"], old))
    assert "light.b1" in t._held


def test_every_send_of_a_team_goes_through_one_guard() -> None:
    h, t, spawned, noted = _powered()
    run(t.turn_on())
    t._held["light.b2"] = False
    n = len(h.calls)
    run(t._call("light.b2", True, {"brightness": 9}))       # held: not sent
    run(t._call("light.b2", False))                         # an off still goes
    assert [c[1:3] for c in h.calls[n:]] == [("light.b2", "turn_off")] and noted == ["bulb_left_off"]
    t.phase = "off"
    n = len(h.calls)
    run(t._call("light.b1", True, {"brightness": 9}))       # a team that is off lights no bulb
    run(t._call("light.dimmer", True, {"brightness": 255}))  # its power source is not a bulb: the power-on still goes
    assert [c[1] for c in h.calls[n:]] == ["light.dimmer"]


def test_without_a_way_to_run_its_off_the_team_changes_nothing() -> None:
    h = Strings()
    t = P.Team(dict(CLOSET), h.io)
    run(t.turn_on())
    phase, gen = t.phase, t._gen
    with pytest.raises(RuntimeError):
        t.heard("light.b1", "off")                          # no spawn and no running loop: refused before anything
    assert (t.phase, t._gen, t._their_off) == (phase, gen, False)


def test_home_assistants_own_coercions_for_which_way_a_command_goes() -> None:
    on = _st("on", 200)
    assert P._switch("turn_on", {"white": 0}, on) == "off" and P._switch("turn_on", {"white": 80}, on) == "on"
    assert P._switch("turn_on", {"brightness": 0.4}, on) == "off" and P._switch("turn_on", {"brightness": "120"}, on) == "on"
    assert P._switch("turn_on", {"brightness_step": -900}, on) == "off"     # clamped to -255: still off
    assert P._switch("turn_on", {"brightness_step_pct": -500}, on) == "off"
    assert P._switch("turn_on", {"brightness_step": 900}, _st("off")) == "on"


def test_a_light_command_naming_a_group_is_read_by_home_assistant(monkeypatch) -> None:
    target = types.ModuleType("homeassistant.helpers.target")
    target.TargetSelection = lambda data: data
    target.async_extract_referenced_entity_ids = lambda hass, sel: SimpleNamespace(
        referenced={"group.pots"} | set(P._targets(sel)), indirectly_referenced={"light.b2"})
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.target", target)
    assert P._reached("hass", {"entity_id": "group.pots"}, {"light.b1": 1, "light.b2": 2}) == {"light.b2"}


def test_a_team_saved_with_its_off_the_other_way_holds_nothing_from_before(ha) -> None:  # noqa: F811 - the fixture
    cfg = P.sanitize_teams([{**UP, "off": "power", "colour_only": []}])[0]
    m = ha.manager()
    m.reload([cfg])
    t = m.teams[cfg["id"]]
    t._held["light.b1"] = False
    m.reload([cfg])                                          # saved again as it was: still held
    assert m.teams[cfg["id"]] is t and "light.b1" in t._held
    m.reload([{**cfg, "off": "bulbs"}])
    assert m.teams[cfg["id"]] is t and t._held == {}
    for c in ha.tasks:
        c.close()


def test_through_the_manager_their_off_stops_a_team_that_is_really_starting(ha) -> None:  # noqa: F811 - the fixture
    """The house's case with nothing set by hand: the team is in its own start, between two sends, when Home Assistant
    runs the remote's off."""
    cfg = P.sanitize_teams([{**UP, "colour_only": []}])[0]
    m = ha.manager()
    m.reload([cfg])
    for c in ha.tasks:
        c.close()
    ha.tasks.clear()
    (name, command), = ha.commands
    t = m.teams[cfg["id"]]
    h = ha.h
    for b in ("light.b1", "light.b2"):
        h.states[b] = SimpleNamespace(state="off", attributes={})
    seen = []

    async def remote_off() -> None:
        seen.append((h.t, t.phase))
        command(SimpleNamespace(data={"domain": "light", "service": "turn_off", "service_data": {"entity_id": "light.b1"}},
                                context=SimpleNamespace(id="remote1", user_id=None, parent_id="01J")))
    fired = _at_first_wait(h, remote_off)
    t.io.sleep = h.io.sleep
    run(t.turn_on())
    assert fired and seen[0][1] == "starting" and t.phase == "off"
    assert [c for c in h.calls if c[0] >= fired[0] and c[2] == "turn_on" and c[1].startswith("light.b")] == []
    assert len(ha.tasks) == 1
    run(ha.tasks.pop())
    assert all(h.states[b].state == "off" for b in ("light.b1", "light.b2")) and not t.is_on


# ── review round 3 (2026-12-22) ───────────────────────────────────────────────
def test_a_stale_on_after_their_off_is_ours_and_the_team_stays_off() -> None:
    """A light that reports a state read from before the off: within the team's own echo window it is the team's, as
    on main, and the off's retry turns it off; it never turns the whole team back on."""
    h = Strings()
    t, spawned, noted = _team(h, SCFG)
    run(t.turn_on())
    h.t += 120

    async def go() -> None:
        h.io.spawn = asyncio.ensure_future
        t.heard("light.b1", "off")
        task = t._off_task
        await asyncio.sleep(0)                              # the team's off goes to all three, then it waits
        old = h.states["light.b2"]
        h.states["light.b2"] = SimpleNamespace(state="on", attributes={"brightness": 200})
        await t.on_bulb("light.b2", h.states["light.b2"], old)
        await task
    run(go())
    assert t.phase == "off" and all(h.states[b].state == "off" for b in SCFG["bulbs"])


def test_their_on_for_the_room_during_the_teams_off_round_is_never_followed_by_more_offs() -> None:
    h = Strings()
    t, spawned, noted = _team(h, SCFG)
    run(t.turn_on())
    h.t += 120
    real = h.io.call
    on_at = []

    async def call(domain: str, service: str, data: dict) -> None:
        await real(domain, service, data)
        if service == "turn_off" and data["entity_id"] == "light.b1" and not on_at:
            on_at.append(h.t)
            for b in SCFG["bulbs"]:                         # their on, for the whole room, as our off to b1 goes out
                t.heard(b, "on")
                h.states[b] = SimpleNamespace(state="on", attributes={"brightness": 150})
    h.io.call = call
    t.heard("light.b1", "off")
    _finish(spawned)
    assert on_at and all(h.states[b].state == "on" for b in SCFG["bulbs"])
    assert [c for c in h.calls if c[0] >= on_at[0] and c[2] == "turn_off" and c[1] != "light.b1"] == []
    assert set(t._their_on) == set(SCFG["bulbs"])            # each light's report after it is theirs
    h.io.call = real
    h.t += 1
    run(t.on_bulb("light.b2", h.states["light.b2"], SimpleNamespace(state="off", attributes={})))
    assert t.phase == "ready"                                # their on is the team switched, as an outside on always was


def test_their_off_while_the_team_puts_its_dimmer_back_to_full_leaves_it_off_not_starting() -> None:
    h = House(boot=0.0)
    t, spawned, noted = _team(h, {**CFG, "off": "bulbs"})
    run(t.turn_on())
    real = h.io.call

    async def call(domain: str, service: str, data: dict) -> None:
        await real(domain, service, data)
        if data["entity_id"] == "light.dimmer" and service == "turn_on":
            t.heard("light.b1", "off")                      # their off lands while the dimmer goes back to full
    h.io.call = call
    h.states["light.dimmer"] = SimpleNamespace(state="on", attributes={"supported_color_modes": ["brightness"], "brightness": 100})
    run(t._run(boot=True))                                   # as after a level held at the wall
    assert t.phase == "off" and len(spawned) == 1
    _finish(spawned)
    assert t.phase == "off" and all(h.states[b].state == "off" for b in ("light.b1", "light.b2"))


def test_a_held_bulb_turned_on_a_moment_after_the_teams_send_to_the_others_is_let_go() -> None:
    h, t, spawned, noted = _powered()
    run(t.turn_on())
    t.heard("light.b2", "off")
    _off(h, "light.b2")
    h.t += 60
    h.now_target = {"brightness": 140, "kelvin": 3200}
    run(t.tick())                                            # the minute's move: to b1 only
    assert t._sent_at == h.t
    h.t += 1                                                 # the app turns b2 on a second later
    old = h.states["light.b2"]
    h.states["light.b2"] = SimpleNamespace(state="on", attributes={"brightness": 200, "color_temp_kelvin": 4000})
    run(t.on_bulb("light.b2", h.states["light.b2"], old))
    assert "light.b2" not in t._held


# ── review round 4 (2026-12-22) ───────────────────────────────────────────────
def test_their_on_before_the_bulb_ever_showed_off_leaves_the_team_on_and_led() -> None:
    """A light Home Assistant polls never shows the brief off of a quick off-then-on: no change for on_bulb to see, so
    the team takes its state from its bulb when their on stops its off."""
    h = Strings()
    t, spawned, noted = _team(h, CLOSET)
    run(t.turn_on())
    h.t += 120
    real = h.io.call

    async def call(domain: str, service: str, data: dict) -> None:
        if service == "turn_off":                            # never shown off: their on comes as the off goes out
            h.calls.append((h.t, data["entity_id"], service, {}))
            t.heard("light.b1", "on")
            return
        await real(domain, service, data)
    h.io.call = call
    t.heard("light.b1", "off")
    _finish(spawned)
    assert h.states["light.b1"].state == "on" and t.phase == "ready" and t.is_on
    h.io.call = real
    h.now_target = {"brightness": 90, "kelvin": 3000}
    h.t += 60
    run(t.tick())
    assert h.states["light.b1"].attributes["brightness"] == 90               # led by the day again
