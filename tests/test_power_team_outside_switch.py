"""A power team lets someone else's switch stand (2026-12-21).

Found in a house: a team with no power source, one Hue bulb, and a remote whose automation sent the bulb its own
commands. The remote turned the bulb on; the team came on with it and went on sending the day's light while the bulb
started. The remote's off two seconds later was taken for the echo of the team's own send (any change that soon after
a send was ours), and the next send lit it again: three times in a row, within a second each. Asked, the owner: a team
should "always let someone else's off stand". Home Assistant shows whose command switched a light, so the team asks it
(power_team.Team._outside); a change no command explains is ours, as before (a bulb starting up says what it shows in
pieces), and so is one a command could not have made (someone's "on" explains no "off").
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

from custom_components.padspan_ha import power_team as P
from tests.test_power_team import CFG, SCFG, House, Strings
from tests.test_power_team_colour_only import UP, ha  # noqa: F401 - the fixture, used by name

run = asyncio.run
CLOSET = {**SCFG, "id": "closet01", "name": "Closet", "bulbs": ["light.b1"]}


def _closet() -> tuple[Strings, P.Team, dict, list]:
    """One bulb that always has power, as a team; the commands Home Assistant saw name it in `pokes`."""
    h = Strings()
    t = P.Team(dict(CLOSET), h.io)
    pokes: dict = {}
    noted: list = []
    h.io.poked, h.io.noted = pokes.get, noted.append
    return h, t, pokes, noted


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


def test_a_remotes_off_while_the_team_starts_turns_the_team_off_and_is_never_lit_again() -> None:
    h, t, pokes, noted = _closet()
    h.drop["light.b1"] = 1                                     # it misses the team's first send: the team goes on sending

    async def remote_off() -> None:
        pokes["light.b1"] = (h.t, True, False)                 # Home Assistant saw the remote's turn_off name the light
        await t.on_bulb("light.b1", *h.outside("light.b1", False))
    fired = _at_first_wait(h, remote_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))    # the remote's on: the team comes on too
    assert fired and t.phase == "off" and not t.is_on and h.states["light.b1"].state == "off"
    assert _lit_after(h, "light.b1", fired[0]) == []
    assert noted == ["off_kept"]


def test_an_off_no_command_explains_moments_after_our_send_is_still_ours() -> None:
    """A bulb starting up may say "off" before it says what it shows: the team goes on until it answers, as before."""
    h, t, pokes, noted = _closet()
    h.drop["light.b1"] = 1

    async def stale_off() -> None:
        await t.on_bulb("light.b1", *h.outside("light.b1", False))
    fired = _at_first_wait(h, stale_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))
    assert fired and t.phase == "ready" and h.states["light.b1"].state == "on" and noted == []


def test_someone_elses_on_explains_no_off() -> None:
    """An automation that turns the bulbs on as their power comes: one still starting that says "off" is ours."""
    h, t, pokes, noted = _closet()
    h.drop["light.b1"] = 1

    async def their_on_then_a_stale_off() -> None:
        pokes["light.b1"] = (h.t, False, True)
        await t.on_bulb("light.b1", *h.outside("light.b1", False))
    fired = _at_first_wait(h, their_on_then_a_stale_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))
    assert fired and t.phase == "ready" and h.states["light.b1"].state == "on" and noted == []


def test_an_off_older_than_the_echo_window_is_not_counted_again() -> None:
    h, t, pokes, noted = _closet()
    h.drop["light.b1"] = 1

    async def an_old_command_then_a_stale_off() -> None:
        pokes["light.b1"] = (h.t - P.OWN_S - 1, True, False)
        await t.on_bulb("light.b1", *h.outside("light.b1", False))
    fired = _at_first_wait(h, an_old_command_then_a_stale_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))
    assert fired and t.phase == "ready" and noted == []


def test_a_command_that_reached_the_light_by_its_area_is_known_by_its_context() -> None:
    """An automation that turns off a room (an area, not the light's own id) is still known: the state it wrote carries
    its command's context."""
    h, t, pokes, noted = _closet()
    h.io.switch_of = {"area1": (True, False), "on1": (False, True)}.get
    h.drop["light.b1"] = 1

    async def area_off() -> None:
        new, old = h.outside("light.b1", False)
        new.context = SimpleNamespace(id="area1", user_id=None, parent_id="01J")
        await t.on_bulb("light.b1", new, old)
    fired = _at_first_wait(h, area_off)
    run(t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=128)))
    assert fired and t.phase == "off" and _lit_after(h, "light.b1", fired[0]) == [] and noted == ["off_kept"]
    # A command that could only turn it on explains no off.
    assert not t._outside("light.b1", True, SimpleNamespace(context=SimpleNamespace(id="on1")))
    assert t._outside("light.b1", False, SimpleNamespace(context=SimpleNamespace(id="on1")))


def test_someone_elses_on_while_the_team_turns_off_turns_it_on_in_the_days_light() -> None:
    h, t, pokes, noted = _closet()
    run(t.turn_on())
    assert t.phase == "ready" and h.states["light.b1"].attributes["brightness"] == 200
    h.t += 60

    async def their_on() -> None:
        pokes["light.b1"] = (h.t, False, True)
        await t.on_bulb("light.b1", *h.outside("light.b1", True, brightness=50))
    fired = _at_first_wait(h, their_on)
    run(t.turn_off())
    assert fired and t.phase == "ready" and h.states["light.b1"].state == "on"
    assert h.states["light.b1"].attributes["brightness"] == 200                 # the day's light, as any outside on
    assert not [c for c in h.calls if c[0] >= fired[0] and c[2] == "turn_off"]   # their on is not turned off again
    assert noted == ["on_kept"]


def test_a_team_that_cuts_its_power_leaves_off_a_bulb_someone_else_turned_off_while_it_starts() -> None:
    h = House(boot=0.0)
    t = P.Team(dict(CFG), h.io)                                # the dimmer and two bulbs; its off cuts the power
    assert not t.by_bulbs
    pokes: dict = {}
    noted: list = []
    h.io.poked, h.io.noted = pokes.get, noted.append

    async def b2_off() -> None:
        pokes["light.b2"] = (h.t, True, False)
        old = h.states["light.b2"]
        h.states["light.b2"] = SimpleNamespace(state="off", attributes={})
        await t.on_bulb("light.b2", h.states["light.b2"], old)
    fired = _at_first_wait(h, b2_off)
    run(t.turn_on())
    assert fired and t.phase == "ready" and t.missing == [] and t.is_on
    assert h.states["light.b2"].state == "off" and h.states["light.b1"].state == "on"
    assert _lit_after(h, "light.b2", fired[0]) == [] and _lit_after(h, "light.b1", fired[0])
    assert noted == ["bulb_left_off"]
    # Turned off before the team came on, a bulb is lit with the rest: only an off since the start is theirs.
    h2 = House(boot=0.0)
    t2 = P.Team(dict(CFG), h2.io)
    h2.io.poked = {"light.b2": (h2.t, True, False)}.get
    h2.t += 1
    run(t2.turn_on())
    assert h2.states["light.b2"].state == "on" and t2.phase == "ready"


def test_what_a_light_command_can_do_to_whether_it_is_on() -> None:
    assert P._switches("turn_off", {}) == (True, False) and P._switches("toggle", {}) == (True, True)
    assert P._switches("turn_on", {"brightness_pct": 40}) == (False, True)
    for low in ({"brightness": 0}, {"brightness_pct": 0}, {"brightness_step": -30}, {"brightness_step_pct": "-20"}):
        assert P._switches("turn_on", low) == (True, False), low
    assert P._switches("turn_on", {"brightness_step_pct": 20}) == (False, True)
    assert P._switches("turn_on", {"brightness_pct": "x"}) == (False, True)
    assert P._switches("reload", {}) == (False, False) and P._switches("turn_on", None) == (False, True)
    assert P._targets({"entity_id": "light.a, light.b"}) == ["light.a", "light.b"]
    assert P._targets({"entity_id": ["light.a"]}) == ["light.a"] and P._targets({"area_id": "x"}) == [] and P._targets(None) == []


def test_the_manager_notes_whose_switch_each_light_command_was(ha) -> None:  # noqa: F811 - the fixture
    cfg = P.sanitize_teams([{**UP, "colour_only": []}])[0]    # a team that neither keeps nor shares a colour
    m = ha.manager()
    m.reload([cfg])
    for c in ha.tasks:
        c.close()
    (name, command), = ha.commands                             # it listens all the same: whose switch it was
    assert name == "call_service"

    def send(service: str, data: dict, i: str, domain: str = "light") -> None:
        ctx = SimpleNamespace(user_id=None, parent_id=None, id=i)
        command(SimpleNamespace(data={"domain": domain, "service": service, "service_data": data}, context=ctx))
    send("turn_off", {"entity_id": "light.b1"}, "remote1")
    assert m._poked["light.b1"][1:] == (True, False) and m._switch_of == {"remote1": (True, False)}
    send("turn_on", {"entity_id": "light.b1, light.kitchen", "brightness_pct": 50}, "auto2")
    assert m._poked["light.b1"][1:] == (True, True)           # both, so soon: either could explain what it shows
    assert "light.kitchen" not in m._poked                     # not a team's light: by its context only
    send("turn_on", {"entity_id": ["light.b2"], "brightness_step_pct": -20}, "remote3")
    send("turn_on", {"entity_id": "light.b2", "brightness_pct": 80}, "remote3")    # one run, two commands
    assert m._switch_of["remote3"] == (True, True)
    send("turn_off", {"area_id": "closet"}, "area4")
    assert m._switch_of["area4"] == (True, False)
    send("turn_off", {"entity_id": "switch.p1"}, "plug5", domain="switch")
    m._ours.append("ours6")
    send("turn_off", {"entity_id": "light.b2"}, "ours6")
    send("turn_on", {"entity_id": "light.b2", "rgb_color": [1, 2, 3]}, "colour7")   # a colour asks nothing of on and off
    assert set(m._switch_of) == {"remote1", "auto2", "remote3", "area4", "colour7"} and m._switch_of["colour7"] == (False, True)
    assert m._others == {}                                     # what each asked for: only where a colour is kept or shared
    # The teams' io reads these very notes, on the same clock.
    io = P.Manager._io(m, cfg["id"])
    p = io.poked("light.b1")
    assert p == m._poked["light.b1"] and 0 <= io.now() - p[0] < 5 and io.switch_of("area4") == (True, False)
    # "all" names every light of every team; a light no longer in a team is forgotten, in the same dict.
    m._poked.clear()
    send("toggle", {"entity_id": "all"}, "all8")
    assert set(m._poked) == {"light.b1", "light.b2"}
    m.reload([{**cfg, "bulbs": ["light.b1"]}])
    assert set(m._poked) == {"light.b1"} and io.poked("light.b2") is None
    assert time.monotonic() - m._poked["light.b1"][0] < 5
