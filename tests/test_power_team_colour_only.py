"""Lights in a power team for its colour alone, and a colour set by hand that lasts its day (2026-12-11, the owner, two
uplights on plugs of their own beside eleven pot lights on a wall dimmer):
"Add them to the team. Off and on seperately, but color teamed"; "the uplights are not changing color with the team";
"If the lights get a color from the circadian program, and something else changes the color, that stays for the day"."""
from __future__ import annotations

import asyncio
import sys
import types
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import power_team as P
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_power_team import CFG, House

run = asyncio.run
COLOUR = ["color_temp", "xy"]
UP = {**CFG, "off": "bulbs", "colour_only": [{"light": "light.u1", "power": "switch.p1"}, {"light": "light.u2", "power": "switch.p2"}]}
BLUE, RED = (238.0, 83.0), (357.0, 83.0)


class Bedroom(House):
    """The dimmer and its two pots, and two uplights, each on a plug. A light whose plug is off, or that is still
    starting, hears nothing, and Home Assistant goes on showing its last state. A colour sent shows as one
    (color_mode), a white as a white."""

    def __init__(self, boot: float = 0.0, start: datetime = datetime(2026, 12, 11, 18, 0)) -> None:
        super().__init__(boot=boot)
        self.plug_at: dict[str, float | None] = {"switch.p1": 0.0, "switch.p2": 0.0}
        self.feeds = {"light.u1": "switch.p1", "light.u2": "switch.p2"}
        self.start = start
        self.deaf: dict[str, int] = {}
        for b in ("light.b1", "light.b2", "light.u1", "light.u2"):
            self.states[b] = SimpleNamespace(state="on", attributes={"supported_color_modes": COLOUR, "brightness": 209, "color_mode": "color_temp",
                                                                   "color_temp_kelvin": 2700, "hs_color": [28.0, 66.0]})
        for p in self.plug_at:
            self.states[p] = SimpleNamespace(state="on", attributes={})
        self.states["light.dimmer"] = SimpleNamespace(state="on", attributes={"supported_color_modes": ["brightness"], "brightness": 255})
        self.powered_at = -100.0
        self.io.local = lambda: self.start + timedelta(seconds=self.t)

    async def call(self, domain: str, service: str, data: dict) -> None:
        eid = data["entity_id"]
        if eid == "light.dimmer":
            await super().call(domain, service, data)
            return
        self.calls.append((self.t, eid, service, {k: v for k, v in data.items() if k != "entity_id"}))
        at = self.plug_at.get(self.feeds[eid]) if eid in self.feeds else self.powered_at
        if at is None or self.t - at < self.boot or eid.startswith("switch."):
            return
        if self.deaf.get(eid, 0) > 0:
            self.deaf[eid] -= 1
            return
        was = self.states[eid].attributes
        if service != "turn_on":
            self.states[eid] = SimpleNamespace(state="off", attributes={"supported_color_modes": COLOUR})
            return
        a = {**was, "brightness": data.get("brightness", was.get("brightness", 209))}
        if "hs_color" in data:
            a.update(color_mode="xy", hs_color=list(data["hs_color"]), color_temp_kelvin=None)
        elif "color_temp_kelvin" in data:
            a.update(color_mode="color_temp", color_temp_kelvin=data["color_temp_kelvin"], hs_color=[28.0, 66.0])
        self.states[eid] = SimpleNamespace(state="on", attributes=a)

    async def plug(self, c, p: str, on: bool) -> None:
        """The plug is switched (its button, an automation): Home Assistant reports it to the light's own logic."""
        old = self.states[p]
        self.states[p] = SimpleNamespace(state="on" if on else "off", attributes={})
        self.plug_at[p] = self.t if on else None
        await c.on_power(self.states[p], old)

    def change(self, eid: str, state: str = "on", context=None, **attrs):
        """Something else changes a light: (new, old), as Home Assistant reports it."""
        old = self.states[eid]
        self.states[eid] = SimpleNamespace(state=state, attributes={**old.attributes, **attrs}, context=context)
        return self.states[eid], old

    def sent(self, *eids: str) -> list[dict]:
        return [d for _, e, s, d in self.calls if e in eids and s == "turn_on"]


def team(h: House, **over) -> P.Team:
    cfg = P.sanitize_teams([{**UP, **over}])[0]
    t = P.Team(cfg, h.io)
    t.colour_only = [P.ColourLight(t, c["light"], c["power"]) for c in cfg["colour_only"]]
    for m in (t, *t.colour_only):
        if m.is_on:
            m.phase, m.want = "ready", m._merged()
    return t


# ── the stored list ─────────────────────────────────────────────────────────
def test_lights_that_share_only_a_teams_colour_are_stored_with_the_plug_that_feeds_each() -> None:
    ok = P.sanitize_teams([UP])
    assert ok[0]["colour_only"] == UP["colour_only"] and ok[0]["keep_colour"] is False and ok[0]["colour_brightness"] is False
    assert P.sanitize_teams(ok) == ok
    assert P.sanitize_teams([CFG])[0]["colour_only"] == []                   # a team made before this
    # Both on one plug, one that always has power, and a plug that is also a team's power: each only watched.
    one = [{"light": "light.u1", "power": "switch.p1"}, {"light": "light.u2", "power": "switch.p1"}, {"light": "light.u3"}, {"light": "light.u4", "power": "light.dimmer"}]
    assert [c["power"] for c in P.sanitize_teams([{**CFG, "colour_only": one}])[0]["colour_only"]] == ["switch.p1", "switch.p1", "", "light.dimmer"]
    # A light is in one team, one way.
    assert "already in a team" in P.sanitize_teams([{**CFG, "colour_only": [{"light": "light.b1"}]}])
    assert "already in a team" in P.sanitize_teams([UP, {"name": "B", "power": "", "bulbs": ["light.u1"]}])
    for bad in ("light.u1", [{"light": "switch.u1"}], [{"light": "light.u1", "power": "sensor.x"}], [{"light": "light.u1", "power": "light.u1"}],
                ["light.u1"], [{"light": f"light.u{i}"} for i in range(P.MAX_COLOUR_ONLY + 1)]):
        assert isinstance(P.sanitize_teams([{**CFG, "colour_only": bad}]), str), bad


def test_the_same_zigbee_light_from_another_integration_takes_its_place_once() -> None:
    from custom_components.padspan_ha.zigbee_twins import rekey
    teams, n = rekey([{**UP}], "light.u1", "light.u2")                        # the kept copy is already in the team
    assert n == 1 and P.sanitize_teams(teams)[0]["colour_only"] == [{"light": "light.u2", "power": "switch.p1"}]
    teams, n = rekey([{**UP}], "switch.p1", "switch.kept")
    assert P.sanitize_teams(teams)[0]["colour_only"][0] == {"light": "light.u1", "power": "switch.kept"}


# ── on and off are its own, the colour is the team's ────────────────────────
def test_the_team_never_switches_them_on_or_off() -> None:
    h = Bedroom()
    t = team(h)
    run(t.turn_off())
    assert h.states["light.b1"].state == "off" and h.states["light.u1"].state == "on"
    assert not [c for c in h.calls if c[1] in ("light.u1", "light.u2", "switch.p1", "switch.p2")]
    run(h.plug(t.colour_only[0], "switch.p1", False))                          # u1 off at its plug
    h.calls.clear()
    run(t.turn_on())
    assert not h.sent("light.u1") and not [c for c in h.calls if c[1].startswith("switch.")]
    # Nor does one of them switch the team, or the other.
    run(t.turn_off())
    h.calls.clear()
    run(h.plug(t.colour_only[0], "switch.p1", True))
    run(t.colour_only[1].on_bulb("light.u2", *h.change("light.u2", "off")))
    assert h.sent("light.u1") and not t.is_on and not [c for c in h.calls if c[1] in ("light.b1", "light.b2", "light.dimmer", "light.u2")]
    assert not any(s == "turn_off" for _, _, s, _ in h.calls)


def test_a_colour_chosen_on_the_team_goes_to_the_ones_that_are_on_at_once_and_to_the_other_when_it_comes_on() -> None:
    h = Bedroom()
    t = team(h)
    u1, u2 = t.colour_only
    run(h.plug(u2, "switch.p2", False))
    h.calls.clear()
    run(t.turn_on(hs=BLUE))
    assert h.states["light.u1"].attributes["hs_color"] == list(BLUE) and h.sent("light.u1")[0] == {"hs_color": list(BLUE)}   # its colour only
    assert h.states["light.u1"].attributes["brightness"] == 209 and not h.sent("light.u2")
    assert next(ts for ts, e, _, _ in h.calls if e == "light.u1") <= next(ts for ts, e, _, _ in h.calls if e == "light.b1") + P.RETRY_S   # with the pots, not after them
    run(h.plug(u2, "switch.p2", True))
    assert h.states["light.u2"].attributes["hs_color"] == list(BLUE)
    # Back to the day: both go with the team.
    run(t.turn_on(effect=P.EFFECT_ADAPTIVE))
    assert all(h.states[e].attributes["color_temp_kelvin"] == 4000 for e in ("light.b1", "light.u1", "light.u2"))
    # A brightness chosen on the team is the pots' alone.
    h.calls.clear()
    run(t.turn_on(brightness=40))
    assert not h.sent("light.u1", "light.u2") and h.states["light.b1"].attributes["brightness"] == 40


def test_its_plug_coming_on_gives_it_the_days_colour_whether_or_not_the_team_is_on() -> None:
    h = Bedroom(boot=5.0)
    t = team(h)
    run(t.turn_off())
    u1 = t.colour_only[0]
    run(h.plug(u1, "switch.p1", False))
    assert u1.phase == "off" and not u1.is_on
    h.now_target = {"brightness": 120, "kelvin": 2300}
    h.t += 600
    h.calls.clear()
    run(h.plug(u1, "switch.p1", True))
    # Asked again and again while it starts: Home Assistant shows its last state all the while.
    assert len(h.sent("light.u1")) >= 4 and h.states["light.u1"].attributes["color_temp_kelvin"] == 2300 and u1.phase == "ready"
    assert all(d == {"color_temp_kelvin": 2300} for d in h.sent("light.u1")) and not t.is_on
    # ... and once more at the next minute, for one slower than that; then no more until the day moves.
    h.calls.clear()
    h.t += 60
    run(u1.tick())
    assert h.sent("light.u1") == [{"color_temp_kelvin": 2300}]
    h.calls.clear()
    h.t += 60
    run(u1.tick())
    assert h.calls == []
    h.now_target = {"brightness": 90, "kelvin": 2200}
    run(u1.tick())
    assert h.sent("light.u1") == [{"color_temp_kelvin": 2200, "transition": P.ADAPT_FADE_S}]


def test_the_days_brightness_only_when_asked_for_and_its_own_stays() -> None:
    h = Bedroom()
    t = team(h, colour_brightness=True)
    u1 = t.colour_only[0]
    h.now_target = {"brightness": 120, "kelvin": 2300}
    h.t += 60
    run(u1.tick())
    assert h.sent("light.u1") == [{"brightness": 120, "color_temp_kelvin": 2300, "transition": P.ADAPT_FADE_S}]
    # Dimmed by hand: its own until it is next on; the colour goes on with the team's.
    h.t += 600
    run(u1.on_bulb("light.u1", *h.change("light.u1", brightness=30)))
    assert u1.manual_bri and not u1.manual_colour
    h.calls.clear()
    h.now_target = {"brightness": 90, "kelvin": 2000}
    run(u1.tick())
    assert h.sent("light.u1") == [{"color_temp_kelvin": 2000, "transition": P.ADAPT_FADE_S}]
    run(h.plug(u1, "switch.p1", False))
    run(h.plug(u1, "switch.p1", True))
    assert h.states["light.u1"].attributes["brightness"] == 90
    # The team dimmed by hand: not theirs.
    run(t.turn_on(brightness=12))
    h.t += 60
    run(u1.tick())
    assert h.states["light.u1"].attributes["brightness"] == 90


def test_nothing_is_sent_to_one_whose_plug_is_off() -> None:
    h = Bedroom()
    t = team(h)
    u1 = t.colour_only[0]
    run(h.plug(u1, "switch.p1", False))
    h.calls.clear()
    run(t.turn_on(hs=RED))
    h.now_target = {"brightness": 50, "kelvin": 2000}
    for _ in range(3):
        h.t += 60
        run(u1.tick())
    run(u1.on_bulb("light.u1", *h.change("light.u1", brightness=10)))       # its last word, late
    assert not [c for c in h.calls if c[1] in ("light.u1", "switch.p1")] and not u1.manual


def test_after_a_restart_nothing_is_sent_until_its_plug_has_spoken() -> None:
    """Found on a real Home Assistant: after a restart Zigbee2MQTT gives a light's last state ("on", though its plug is
    off) and then the plug's. The light was sent its colour for eight seconds with no power to hear it."""
    silent = SimpleNamespace(state="unknown", attributes={})

    def started():
        h = Bedroom()
        was = h.states["light.u1"]
        h.states["switch.p1"] = h.states["light.u1"] = silent
        c = team(h).colour_only[0]
        h.states["light.u1"] = was
        run(c.on_bulb("light.u1", was, silent))
        assert h.calls == [] and c.phase == "off"
        return h, c
    h, c = started()                                                           # the plug is off: never sent anything
    h.states["switch.p1"] = SimpleNamespace(state="off", attributes={})
    h.plug_at["switch.p1"] = None
    run(c.on_power(h.states["switch.p1"], silent))
    run(c.tick())
    assert h.calls == []
    run(h.plug(c, "switch.p1", True))
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 4000
    h, c = started()                                                           # the plug is on: its colour now
    h.states["switch.p1"] = SimpleNamespace(state="on", attributes={})
    run(c.on_power(h.states["switch.p1"], silent))
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 4000 and c.phase == "ready"
    h, c = started()                                                           # a plug that never says: from the next minute
    run(c.tick())
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 4000


def test_one_switched_off_at_the_lamp_is_asked_less_and_less_and_takes_the_colour_when_it_is_back() -> None:
    """Home Assistant is not told of a lamp's own switch: it goes on showing the lamp on, in its last colour."""
    h = Bedroom()
    t = team(h)
    u1 = t.colour_only[0]
    h.plug_at["switch.p1"] = None                                              # no power, and its plug entity says nothing of it
    run(t.turn_on(hs=BLUE))
    assert u1.phase == "failed" and u1.missing == ["light.u1"] and t.phase == "ready"
    h.calls.clear()
    for _ in range(60):
        h.t += 60
        run(u1.tick())
    assert 10 <= len(h.sent("light.u1")) <= 16
    h.plug_at["switch.p1"] = h.t - 60
    for _ in range(10):
        h.t += 60
        run(u1.tick())
    assert h.states["light.u1"].attributes["hs_color"] == list(BLUE) and u1.phase == "ready"


SOMEONE = SimpleNamespace(user_id="someone", parent_id=None, id="c1")
GREEN = {"color_mode": "xy", "hs_color": [120.0, 90.0], "color_temp_kelvin": None, "rgb_color": [25, 255, 25]}


def reported(h: House, t: P.Team):
    """Home Assistant reports to the uplights' own logic what each command changed, as it does."""
    real, by = h.io.call, {c.light: c for c in t.colour_only}

    async def call(domain, service, data):
        eid, was = data["entity_id"], h.states[data["entity_id"]]
        await real(domain, service, data)
        if eid in by and h.states[eid] is not was:
            await by[eid].on_bulb(eid, h.states[eid], was)
    h.io.call = call


def test_one_switched_off_while_it_is_being_sent_its_colour_stays_off() -> None:
    """The worst the review found: for eight seconds after its plug came on (two after any colour), an uplight turned off
    was turned on again by the next send."""
    h = Bedroom(boot=3.0)
    t = team(h)
    u1 = t.colour_only[0]
    run(h.plug(u1, "switch.p1", False))

    async def off_at(when: float, start) -> None:
        task = asyncio.ensure_future(start)
        while h.t < when:
            await asyncio.sleep(0)
        await u1.on_bulb("light.u1", *h.change("light.u1", "off"))
        n = len(h.sent("light.u1"))
        await task
        assert len(h.sent("light.u1")) == n and h.states["light.u1"].state == "off" and u1.phase == "off" and not u1.is_on
    run(off_at(h.t + 4, h.plug(u1, "switch.p1", True)))
    # While it is off, nothing is sent: not a colour chosen on the team, not the minute's.
    h.calls.clear()
    run(t.turn_on(hs=BLUE))
    h.t += 60
    run(u1.tick())
    assert not h.sent("light.u1")
    run(u1.on_bulb("light.u1", *h.change("light.u1", "on")))
    run(off_at(h.t + 1, t.turn_on(hs=RED)))


def test_a_light_set_to_stay_off_after_a_power_cut_is_left_off_and_any_other_is_taken_to_come_on() -> None:
    def off_then_its_plug_off_and_on(stays: bool):
        h = Bedroom()
        h.io.stays_off = lambda eid: stays
        t = team(h)
        u1 = t.colour_only[0]
        run(u1.on_bulb("light.u1", *h.change("light.u1", "off")))              # turned off in an app
        run(h.plug(u1, "switch.p1", False))
        h.calls.clear()
        run(h.plug(u1, "switch.p1", True))
        return h, u1
    h, u1 = off_then_its_plug_off_and_on(True)
    assert h.calls == [] and u1.phase == "off"
    h, u1 = off_then_its_plug_off_and_on(False)                                 # it lit up by itself; Home Assistant still says off
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 4000 and u1.phase == "ready"
    # One that never speaks again is not sent to for ever.
    h = Bedroom()
    t = team(h)
    u1 = t.colour_only[0]
    run(u1.on_bulb("light.u1", *h.change("light.u1", "off")))
    run(h.plug(u1, "switch.p1", False))
    h.deaf["light.u1"] = 99
    run(h.plug(u1, "switch.p1", True))
    h.calls.clear()
    for _ in range(3):
        h.t += 60
        run(u1.tick())
    assert u1.phase == "off" and h.calls == []


def test_one_whose_plug_was_off_at_bedtime_comes_on_in_the_days_light_the_next_day() -> None:
    h = Bedroom()
    t = team(h, colour_brightness=True)
    u1 = t.colour_only[0]
    run(h.plug(u1, "switch.p1", False))
    run(t.turn_on(effect=P.EFFECT_SLEEP))
    run(t.turn_off())
    h.t += 12 * 3600
    h.calls.clear()
    run(h.plug(u1, "switch.p1", True))
    assert h.sent("light.u1")[-1] == {"brightness": 200, "color_temp_kelvin": 4000} and not u1.sleep


def test_a_colour_or_brightness_chosen_as_it_comes_on_is_its_own() -> None:
    def fresh(**over):
        h = Bedroom(boot=3.0)
        t = team(h, keep_colour=True, **over)
        reported(h, t)
        c = t.colour_only[0]
        run(c.came_on(boot=False))                                             # on, in its team's white
        h.t += 600
        return h, t, c
    # Picked on its own card while it was off: it comes on green.
    h, t, u1 = fresh()
    run(u1.on_bulb("light.u1", *h.change("light.u1", "off")))
    run(u1.on_bulb("light.u1", *h.change("light.u1", context=SOMEONE, **GREEN)))
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0] and u1.manual_colour and u1.phase == "ready"
    h.t += 60
    run(u1.tick())
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0]
    # The same just after a restart, when all that is known of it is what it showed as PadSpan started.
    h = Bedroom()
    u1 = team(h, keep_colour=True).colour_only[0]
    run(u1.on_bulb("light.u1", *h.change("light.u1", "off")))
    run(u1.on_bulb("light.u1", *h.change("light.u1", context=SOMEONE, **GREEN)))
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0] and u1.manual_colour
    # Only switched on, by someone: its team's colour, which has moved on since.
    h, t, u1 = fresh()
    run(u1.on_bulb("light.u1", *h.change("light.u1", "off")))
    h.now_target = {"brightness": 120, "kelvin": 2500}
    run(u1.on_bulb("light.u1", *h.change("light.u1", context=SOMEONE)))
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 2500 and not u1.manual
    # Dimmed as it was switched on, with the others dimming by the day: its own brightness, its team's colour.
    h, t, u1 = fresh(colour_brightness=True)
    run(u1.on_bulb("light.u1", *h.change("light.u1", "off")))
    run(u1.on_bulb("light.u1", *h.change("light.u1", context=SOMEONE, brightness=30)))
    assert h.states["light.u1"].attributes["brightness"] == 30 and h.states["light.u1"].attributes["color_temp_kelvin"] == 4000 and u1.manual_bri
    # Picked seconds after its plug came on, while it is still being sent its colour.
    h, t, u1 = fresh()

    async def pick() -> None:
        await h.plug(u1, "switch.p1", False)
        at = h.t
        task = asyncio.ensure_future(h.plug(u1, "switch.p1", True))
        while h.t < at + 6:
            await asyncio.sleep(0)
        await u1.on_bulb("light.u1", *h.change("light.u1", context=SOMEONE, **GREEN))
        await task
    run(pick())
    h.now_target = {"brightness": 90, "kelvin": 2200}
    for _ in range(3):
        h.t += 60
        run(u1.tick())
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0] and u1.manual_colour and t.kept() == {u1.key: {"day": "2026-12-11", "hs": [120.0, 90.0]}}


def test_a_hand_on_one_that_never_showed_what_it_was_sent_still_counts() -> None:
    h = Bedroom()
    t = team(h)
    u1 = t.colour_only[0]
    h.deaf["light.u1"] = 99
    run(t.turn_on(hs=BLUE))
    assert u1.phase == "failed"
    h.t += 600
    run(u1.on_bulb("light.u1", *h.change("light.u1", **GREEN)))
    assert u1.manual_colour and u1.want["hs"] == (120.0, 90.0)
    # A bulb whose warmest white is 2203 K has answered 2000 K at 2203: it is not missing, and is not asked again.
    h = Bedroom()
    h.now_target = {"brightness": 64, "kelvin": 2000}
    for b in ("light.b1", "light.u1"):
        h.states[b].attributes.update(min_color_temp_kelvin=2203, max_color_temp_kelvin=6536)
    real = h.io.call

    async def call(domain, service, data):
        warm = data["entity_id"] in ("light.b1", "light.u1") and data.get("color_temp_kelvin")
        await real(domain, service, {**data, "color_temp_kelvin": max(2203, data["color_temp_kelvin"])} if warm else data)
    h.io.call = call
    t = team(h)
    run(t.turn_on(effect=P.EFFECT_ADAPTIVE))
    assert t.phase == "ready" and t.colour_only[0].phase == "ready" and len(h.sent("light.b1")) == 1


def test_a_lamp_switched_on_at_the_lamp_takes_its_teams_colour_and_is_no_hand() -> None:
    """Nobody tells Home Assistant of a lamp's own switch: it says "on" all along, then 2700 K at full."""
    h = Bedroom()
    t = team(h, colour_brightness=True)
    u1 = t.colour_only[0]
    run(t.turn_on(effect=P.EFFECT_ADAPTIVE))
    h.t += 3600
    run(u1.on_bulb("light.u1", *h.change("light.u1", brightness=254, color_temp_kelvin=2732)))
    a = h.states["light.u1"].attributes
    assert a["color_temp_kelvin"] == 4000 and a["brightness"] == 200 and not u1.manual


def test_dimming_one_while_the_team_shows_a_colour_leaves_its_colour_the_teams() -> None:
    """Found by the second review: what a light made of the team's blue was not noted while it was being sent, so a dim
    later read the blue as a colour someone had chosen, and that light stayed blue when the team was on the day again."""
    for context in (SOMEONE, None):
        h = Bedroom()
        t = team(h)
        reported(h, t)
        for u in ("light.u1", "light.u2"):
            h.states[u].attributes["rgb_color"] = [255, 205, 166]
        u1 = t.colour_only[0]
        run(u1.tick())
        h.t += 60
        real = h.io.call

        async def call(domain, service, data):                                 # each colour with its rgb, as Home Assistant gives it
            await real(domain, service, data)
        h.io.call = call
        run(t.turn_on(hs=BLUE))
        h.t += 600
        run(u1.on_bulb("light.u1", *h.change("light.u1", context=context, brightness=40, rgb_color=[44, 50, 255])))
        assert not u1.manual_colour, context
        run(t.turn_on(effect=P.EFFECT_ADAPTIVE))
        assert h.states["light.u1"].attributes["color_temp_kelvin"] == 4000


def test_an_uplight_left_in_sleep_is_taken_out_of_it_by_a_hand() -> None:
    """Its own card is the only control it has: raised after bedtime, it was dim again a minute later."""
    for chosen, over in (({"brightness": 128}, {"colour_brightness": True}), ({"color_temp_kelvin": 5000}, {})):
        h = Bedroom()
        t = team(h, **over)
        u1 = t.colour_only[0]
        run(t.go_to_sleep(30, "off"))
        h.t += 1801
        run(t.tick())
        assert u1.sleep and not t.is_on
        h.t += 600
        run(u1.on_bulb("light.u1", *h.change("light.u1", context=SOMEONE, **chosen)))
        for _ in range(3):
            h.t += 60
            run(u1.tick())
        a = h.states["light.u1"].attributes
        assert not u1.sleep and all(a[k] == v for k, v in chosen.items()), chosen


def test_out_of_reach_while_the_team_goes_to_sleep_it_is_asleep_when_it_is_back() -> None:
    h = Bedroom()
    t = team(h, colour_brightness=True)
    u1 = t.colour_only[0]
    on, gone = h.states["light.u1"], SimpleNamespace(state="unavailable", attributes={})
    h.states["light.u1"] = gone
    run(u1.on_bulb("light.u1", gone, on))
    run(t.turn_on(effect=P.EFFECT_SLEEP))
    h.t += 120
    h.states["light.u1"] = on
    run(u1.on_bulb("light.u1", on, gone))
    assert h.states["light.u1"].attributes["brightness"] == 13 and u1.sleep


def test_a_bulb_whose_warmest_white_is_2700_dimmed_by_hand_goes_on_following_the_days_colour() -> None:
    """A plain team, after sunset: the day wants 2200 K and the bulb shows its warmest, 2700. Dimmed, that was read as a
    colour set by hand too, and the team followed nothing until its next on."""
    h = House(boot=0.0)
    for b in ("light.b1", "light.b2"):
        h.states[b] = SimpleNamespace(state="on", attributes={"brightness": 200, "color_temp_kelvin": 2700, "min_color_temp_kelvin": 2700, "max_color_temp_kelvin": 6500})
    h.states["light.dimmer"] = SimpleNamespace(state="on", attributes={"supported_color_modes": ["brightness"], "brightness": 255})
    h.powered_at = -100.0
    h.now_target = {"brightness": 200, "kelvin": 2200}
    t = P.Team(dict(CFG), h.io)
    t.phase, t.want = "ready", t._merged()
    h.t = 5000.0
    old = h.states["light.b1"]
    h.states["light.b1"] = SimpleNamespace(state="on", attributes={**old.attributes, "brightness": 60})
    run(t.on_bulb("light.b1", h.states["light.b1"], old))
    assert t.manual_bri and not t.manual_colour


def test_a_wake_up_hands_back_the_day_but_not_a_colour_picked_since() -> None:
    h = Bedroom()
    t = team(h, keep_colour=True, wake={"on": True, "time": "06:30", "minutes": 1, "back_after": 10, "days": [0]})
    run(t.turn_off())
    run(t.wake(60))
    h.t += 200
    for b in ("light.b1", "light.b2"):
        run(t.on_bulb(b, *h.change(b, context=SOMEONE, **GREEN)))
    assert t.waking and t.manual_colour and t._whole
    h.t += 700
    run(t.tick())
    assert not t.waking and t.manual_colour and not t.manual_bri and t.want["hs"] == (120.0, 90.0)


def test_out_of_reach_for_a_moment_it_keeps_what_it_was_doing_and_away_for_long_it_starts_again() -> None:
    def back_after(seconds: float):
        h = Bedroom()
        t = team(h, colour_brightness=True)
        u1 = t.colour_only[0]
        run(t.go_to_sleep(30, "off"))
        h.t += 1801
        run(t.tick())                                                          # the team is off; the uplight is left dim
        on, gone = h.states["light.u1"], SimpleNamespace(state="unavailable", attributes={})
        h.states["light.u1"] = gone
        run(u1.on_bulb("light.u1", gone, on))
        h.t += seconds
        h.states["light.u1"] = on
        run(u1.on_bulb("light.u1", on, SimpleNamespace(state="unknown", attributes={})))
        return h.states["light.u1"].attributes["brightness"]
    assert back_after(30) == 13 and back_after(8 * 3600) == 200


def test_a_team_never_given_a_colour_gives_none_and_one_taken_out_of_sleep_at_the_wall_takes_them_with_it() -> None:
    # A team that does not follow the day, after a restart: what its lights show is all there is to know.
    h = Bedroom()
    cfg = P.sanitize_teams([{**UP, "adaptive": False}])[0]
    t = P.Team(cfg, h.io)
    u1 = P.ColourLight(t, "light.u1", "switch.p1")
    t.colour_only = [u1]
    run(u1.came_on(boot=False))
    h.t += 60
    run(u1.tick())
    run(h.plug(u1, "switch.p1", False))
    run(h.plug(u1, "switch.p1", True))
    assert not h.sent("light.u1")
    run(t.turn_on(hs=RED))
    assert h.states["light.u1"].attributes["hs_color"] == list(RED)
    # Held to a level at the wall, a sleeping team is awake, and so are they.
    h = Bedroom()
    t = team(h)
    run(t.turn_on(effect=P.EFFECT_SLEEP))
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 2000
    h.t += 60
    run(t.on_power(*h.wall(True, level=128)))
    assert h.states["light.u1"].attributes["color_temp_kelvin"] == 4000 and h.states["light.b1"].attributes["brightness"] == 128


def test_a_scheduled_scene_moments_after_our_own_send_is_still_somebody_elses(ha) -> None:
    """A schedule's command carries no person and nothing that set it off, as ours do: told apart by which commands
    Home Assistant ran."""
    cfg = P.sanitize_teams([{**UP, "keep_colour": True}])[0]
    m = ha.manager()
    m.reload([cfg])
    for c in ha.tasks:
        c.close()
    t = m.teams[CFG["id"]]
    (name, command), = ha.commands
    assert name == "call_service"
    run(t.turn_on())
    ha.h.t += 5
    ctx = lambda i: SimpleNamespace(user_id=None, parent_id=None, id=i)       # noqa: E731
    green = {"entity_id": ["light.b1", "light.b2"], "rgb_color": [25, 255, 25]}
    command(SimpleNamespace(data={"domain": "light", "service_data": green}, context=ctx("scene1")))
    command(SimpleNamespace(data={"domain": "light", "service_data": {"entity_id": "light.b1"}}, context=ctx("plain1")))
    command(SimpleNamespace(data={"domain": "switch", "service_data": {}}, context=ctx("switch1")))
    m._ours.append("ours1")
    command(SimpleNamespace(data={"domain": "light", "service_data": green}, context=ctx("ours1")))
    assert m._others == {"scene1": {"colour"}, "plain1": set()}
    for i in ("ours1", "switch1", "fresh", "plain1"):                          # (a plain "on" asked for no colour)
        run(t.on_bulb("light.b1", *ha.h.change("light.b1", context=ctx(i), **GREEN)))
        assert not t.manual, i
    for b in ("light.b1", "light.b2"):
        run(t.on_bulb(b, *ha.h.change(b, context=ctx("scene1"), **GREEN)))
    assert t.manual_colour and t._whole and t.want["hs"] == (120.0, 90.0)
    # Neither kept nor shared: what a command asks for is not noted. (A command is heard all the same since 2026-12-21:
    # one that switches a team's light off, test_power_team_outside_switch.py.)
    ha.commands.clear()
    m._others.clear()
    m.reload([{**cfg, "keep_colour": False, "colour_only": []}])
    (name, command), = ha.commands
    command(SimpleNamespace(data={"domain": "light", "service_data": green}, context=ctx("scene2")))
    assert m._others == {}


def test_a_colour_an_automation_gives_the_pots_as_they_come_on_is_the_teams() -> None:
    """Found in the test house: a schedule's green two of three pots showed a tenth of a second after PadSpan's own send
    was not heard, so the uplights stayed white and the day's next step would have taken the green back."""
    def during_the_run(asked: set, n: int, **over):
        h = Bedroom()
        h.states["light.b3"] = SimpleNamespace(state="on", attributes=dict(h.states["light.b1"].attributes))
        h.io.others = {"auto1": asked}.get
        t = team(h, bulbs=["light.b1", "light.b2", "light.b3"], **over)
        auto = SimpleNamespace(user_id=None, parent_id="01J", id="auto1")

        async def go() -> None:
            task = asyncio.ensure_future(t.turn_on(effect=P.EFFECT_ADAPTIVE) if t.adaptive else t.turn_on(kelvin=4000))
            while not any(e == "light.b3" for _, e, _, _ in h.calls):
                await asyncio.sleep(0)
            for b in ("light.b1", "light.b2", "light.b3")[:n]:
                await t.on_bulb(b, *h.change(b, context=auto, **GREEN))
            await task
        run(go())
        return h, t
    h, t = during_the_run({"colour"}, 2, keep_colour=True)
    assert t.phase == "ready" and t.want["hs"] == (120.0, 90.0) and t.kept()
    assert all(h.states[e].attributes["hs_color"] == [120.0, 90.0] for e in ("light.b1", "light.b2", "light.u1", "light.u2"))
    h, t = during_the_run({"colour"}, 1)                                       # one of the three: its own
    assert not t._whole and h.states["light.u1"].attributes["color_temp_kelvin"] == 4000
    h, t = during_the_run({"brightness"}, 2)                                   # no colour asked for
    assert not t._whole and h.states["light.u1"].attributes["color_temp_kelvin"] == 4000
    # A team that does not follow the day: the colour its bulbs are given is the colour it shares, and comes back on in.
    h, t = during_the_run({"colour"}, 2, adaptive=False)
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0]
    h = Bedroom()
    t = team(h, adaptive=False)
    run(t.turn_on(kelvin=3000))
    h.t += 600
    for b in ("light.b1", "light.b2"):
        run(t.on_bulb(b, *h.change(b, context=SOMEONE, **GREEN)))
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0]
    run(t.turn_off())
    run(t.turn_on())
    assert h.states["light.b2"].attributes["hs_color"] == [120.0, 90.0]


def test_one_bulbs_colour_never_spreads_to_the_team() -> None:
    """Found by the review: dimming a team after one bulb was made green turned them all green."""
    for over in ({"colour_only": []}, {}, {"keep_colour": True}):
        h = Bedroom()
        h.states["light.b3"] = SimpleNamespace(state="on", attributes=dict(h.states["light.b1"].attributes))
        t = team(h, bulbs=["light.b1", "light.b2", "light.b3"], **over)
        run(t.turn_on())
        h.t += 600
        run(t.on_bulb("light.b1", *h.change("light.b1", context=SOMEONE, **GREEN)))
        assert t.manual_colour
        run(t.turn_on(brightness=80))
        assert all(h.states[b].attributes["color_temp_kelvin"] == 4000 for b in ("light.b2", "light.b3")), over
        run(t.turn_off())
        h.now_target = {"brightness": 100, "kelvin": 3000}
        run(t.turn_on())
        assert h.states["light.b2"].attributes["color_temp_kelvin"] == 3000 and not t.manual, over       # and the day leads again


def test_a_colour_set_on_one_of_them_is_its_own_until_it_is_next_on_or_one_is_chosen_on_the_team() -> None:
    h = Bedroom()
    t = team(h)
    u1, u2 = t.colour_only
    h.t += 600
    run(u1.on_bulb("light.u1", *h.change("light.u1", color_mode="xy", hs_color=[120.0, 90.0], color_temp_kelvin=None, rgb_color=[25, 255, 25])))
    assert u1.manual_colour and u1.view()["own_colour"] and not t.manual and not u2.manual
    h.calls.clear()
    h.now_target = {"brightness": 90, "kelvin": 2200}
    for c in (u1, u2):
        run(c.tick())
    assert not h.sent("light.u1") and h.sent("light.u2")                       # the day moves the other one only
    run(t.turn_on())                                                          # the team coming on is no colour chosen
    assert not h.sent("light.u1")
    run(t.turn_on(hs=BLUE))
    assert h.states["light.u1"].attributes["hs_color"] == list(BLUE) and not u1.manual_colour


def test_they_go_to_sleep_with_the_team_stay_when_it_goes_off_and_wake_to_the_day_with_it() -> None:
    h = Bedroom()
    t = team(h, colour_brightness=True)
    u1 = t.colour_only[0]
    run(t.go_to_sleep(30, "off"))
    assert h.sent("light.u1")[-1] == {"brightness": 13, "color_temp_kelvin": 2000, "transition": 1800.0}      # the same slow fade
    h.t += 1801
    run(t.tick())
    assert not t.is_on and u1.is_on
    h.calls.clear()
    for _ in range(3):
        h.t += 60
        run(u1.tick())
    assert not h.sent("light.u1")                                              # left dim: the pots going off never brightens it
    run(t.turn_on())
    assert h.sent("light.u1")[-1] == {"brightness": 200, "color_temp_kelvin": 4000}
    # One that comes on while the team sleeps comes on as dim.
    run(t.turn_on(effect=P.EFFECT_SLEEP))
    run(h.plug(u1, "switch.p1", False))
    run(h.plug(u1, "switch.p1", True))
    assert h.states["light.u1"].attributes["brightness"] == 13 and u1.sleep


def test_a_team_that_does_not_follow_the_day_shares_the_colour_it_was_last_given() -> None:
    h = Bedroom()
    t = team(h, adaptive=False, colour_brightness=True)
    run(t.turn_on(hs=RED, brightness=80))
    run(t.turn_off())
    u1 = t.colour_only[0]
    run(h.plug(u1, "switch.p1", False))
    h.calls.clear()
    run(h.plug(u1, "switch.p1", True))
    assert h.sent("light.u1")[0] == {"hs_color": list(RED)}                     # no day, so no brightness of its own to give


# ── a colour set by hand lasts its day ──────────────────────────────────────
def test_a_colour_set_by_hand_outlasts_off_and_on_until_the_day_turns() -> None:
    h = Bedroom()
    t = team(h, keep_colour=True)
    run(t.turn_on(hs=RED, brightness=70))
    for off_on in ("team", "wall"):
        if off_on == "team":
            run(t.turn_off())
            run(t.turn_on())
        else:
            run(t.on_power(*h.wall(False)))
            run(t.on_power(*h.wall(True)))
        assert h.states["light.b1"].attributes["hs_color"] == list(RED) and t.manual_colour and t.effect is None, off_on
        assert h.states["light.b1"].attributes["brightness"] == 200 and not t.manual_bri      # the brightness is the day's again
    # Turned on at a brightness: still that colour.
    run(t.turn_off())
    run(t.turn_on(brightness=33))
    assert h.states["light.b1"].attributes["hs_color"] == list(RED) and h.states["light.b1"].attributes["brightness"] == 33
    # Half past midnight is still that evening; at four the day leads again, lit or not.
    h.t = 6.5 * 3600
    run(t.tick())
    assert t.manual_colour
    h.t = 10 * 3600 + 60
    h.calls.clear()
    run(t.tick())
    assert not t.manual_colour and h.sent("light.b1")[-1]["color_temp_kelvin"] == 4000
    # Off when it turned: the same.
    run(t.turn_on(hs=RED))
    run(t.turn_off())
    h.t += DAY
    run(t.tick())
    run(t.turn_on())
    assert h.states["light.b1"].attributes["color_temp_kelvin"] == 4000


DAY = 86400.0


def test_without_it_a_colour_ends_with_the_off_as_before_and_follow_the_day_ends_it_at_once() -> None:
    h = Bedroom()
    t = team(h)
    run(t.turn_on(hs=RED))
    run(t.turn_off())
    run(t.turn_on())
    assert h.states["light.b1"].attributes["color_temp_kelvin"] == 4000 and not t.manual
    k = team(h, keep_colour=True)
    run(k.turn_on(hs=RED))
    run(k.turn_on(effect=P.EFFECT_ADAPTIVE))
    run(k.turn_off())
    run(k.turn_on())
    assert h.states["light.b1"].attributes["color_temp_kelvin"] == 4000 and k.kept() == {}


def test_a_colour_kept_for_its_day_is_the_uplights_too_and_so_is_one_set_on_an_uplight_itself() -> None:
    h = Bedroom()
    t = team(h, keep_colour=True)
    u1, u2 = t.colour_only
    run(h.plug(u1, "switch.p1", False))
    run(t.turn_on(hs=RED))
    run(t.turn_off())
    run(h.plug(u1, "switch.p1", True))                                          # the pots are off, and were red today
    assert h.states["light.u1"].attributes["hs_color"] == list(RED)
    # u2 made blue by itself: blue again after its plug goes off and on.
    run(u2.on_bulb("light.u2", *h.change("light.u2", context=SimpleNamespace(user_id="someone", parent_id=None), color_mode="xy",
                                         hs_color=list(BLUE), color_temp_kelvin=None, rgb_color=[44, 50, 255])))
    run(h.plug(u2, "switch.p2", False))
    h.states["light.u2"].attributes["hs_color"] = [0.0, 0.0]
    run(h.plug(u2, "switch.p2", True))
    assert h.states["light.u2"].attributes["hs_color"] == list(BLUE) and u2.manual_colour
    assert set(t.kept()) == {t.key, u2.key}


def test_one_pots_own_colour_is_not_the_teams_but_a_scenes_is() -> None:
    h = Bedroom()
    h.states["light.b3"] = SimpleNamespace(state="on", attributes=dict(h.states["light.b1"].attributes))
    t = team(h, keep_colour=True, bulbs=["light.b1", "light.b2", "light.b3"])
    someone = SimpleNamespace(user_id="someone", parent_id=None)
    green = {"color_mode": "xy", "hs_color": [120.0, 90.0], "color_temp_kelvin": None, "rgb_color": [25, 255, 25]}
    h.calls.clear()
    run(t.on_bulb("light.b1", *h.change("light.b1", context=someone, **green)))
    assert t.manual_colour and not h.sent("light.u1", "light.u2")              # the uplights stay with the day
    for c in t.colour_only:
        h.t += 60
        run(c.tick())
    assert h.sent("light.u1", "light.u2") and all(d == {"color_temp_kelvin": 4000} for d in h.sent("light.u1", "light.u2"))
    run(t.turn_off())
    run(t.turn_on())
    assert h.states["light.b2"].attributes["color_temp_kelvin"] == 4000 and not t.manual      # not all three green
    # A scene sets them one by one: from the second of the three it is the team's colour, the uplights' and the day's.
    for b in ("light.b1", "light.b2", "light.b3"):
        run(t.on_bulb(b, *h.change(b, context=someone, **green)))
    assert h.states["light.u1"].attributes["hs_color"] == [120.0, 90.0]
    run(t.turn_off())
    run(t.turn_on())
    assert all(h.states[b].attributes["hs_color"] == [120.0, 90.0] for b in ("light.b1", "light.b2", "light.b3"))


def test_a_hand_in_the_moments_after_the_minutes_send_is_still_a_hand() -> None:
    """The day moves the lights every few minutes, and for QUIET_S after each send what a bulb shows was taken as ours: a
    colour someone set on a bulb just then was put back a minute later. Home Assistant says whose command it was."""
    def after_a_send(context, **over):
        h = Bedroom()
        t = team(h, **over)
        h.now_target = {"brightness": 190, "kelvin": 3900}
        h.t += 60
        run(t.tick())
        h.t += 10
        run(t.on_bulb("light.b1", *h.change("light.b1", context=context, color_temp_kelvin=6000)))
        return t.manual_colour
    person, ours = SimpleNamespace(user_id="someone", parent_id=None), SimpleNamespace(user_id=None, parent_id=None)
    auto = SimpleNamespace(user_id=None, parent_id="01J")
    assert after_a_send(person) and not after_a_send(ours) and not after_a_send(None)
    # An automation's: only for a team whose colours stay for the day ("something else changes the color").
    assert not after_a_send(auto) and after_a_send(auto, keep_colour=True)


def test_a_new_light_saying_what_it_shows_in_pieces_is_nobodys_hand() -> None:
    """Two new lights, 2026-12-11: each reported "on", then its brightness and white in messages of their own. The second
    was read as a colour set by hand, and the day did not lead them."""
    h = Bedroom()
    for b in ("light.b1", "light.b2"):
        h.states[b] = SimpleNamespace(state="unknown", attributes={})
    t = P.Team(P.sanitize_teams([{**CFG, "off": "bulbs"}])[0], h.io)
    h.t = 5000.0
    run(t.on_bulb("light.b1", *h.change("light.b1", "on", supported_color_modes=COLOUR)))
    run(t.on_bulb("light.b1", *h.change("light.b1", brightness=255)))
    run(t.on_bulb("light.b1", *h.change("light.b1", color_temp_kelvin=2732, color_mode="color_temp")))
    assert t.phase == "ready" and not t.manual
    h.t += 60
    run(t.tick())
    assert h.states["light.b1"].attributes["color_temp_kelvin"] == 4000


def test_a_colour_a_bulb_did_not_take_is_sent_again_and_a_white_bulb_is_not_waited_for() -> None:
    h = Bedroom()
    t = team(h)
    h.deaf["light.b2"] = h.deaf["light.u1"] = 1                                 # each drops one command
    run(t.turn_on(hs=BLUE))
    assert all(h.states[e].attributes["hs_color"] == list(BLUE) for e in ("light.b1", "light.b2", "light.u1")) and t.phase == "ready"
    assert len(h.sent("light.b2")) == 2 and len(h.sent("light.b1")) == 1
    # A bulb with whites only never shows a colour: it is not missing, and its white is not a hand.
    w = Bedroom()
    w.states["light.b2"].attributes["supported_color_modes"] = ["color_temp"]
    real = w.io.call

    async def call(domain, service, data):
        await real(domain, service, {k: v for k, v in data.items() if not (k == "hs_color" and data["entity_id"] == "light.b2")})
    w.io.call = call
    t = team(w)
    run(t.turn_on(hs=BLUE))
    assert t.phase == "ready" and t.missing == []
    w.t += 600
    run(t.on_bulb("light.b2", *w.change("light.b2", brightness=190)))
    assert t.want["hs"] == BLUE


def test_the_minutes_after_which_the_day_comes_back_leave_a_kept_colour_alone() -> None:
    h = Bedroom()
    t = team(h, keep_colour=True, resume=30)
    run(t.turn_on(hs=RED, brightness=20))
    h.t += 31 * 60
    run(t.tick())
    assert t.manual_colour and not t.manual_bri
    n = h.changes
    h.t += 60
    run(t.tick())
    assert h.changes == n                                                      # handed back once, not every minute
    # The wake-up's light is nobody's hand: turned off, the next on is the day's.
    run(t.turn_off())
    t.manual = False
    run(t.wake(60))
    assert t.waking and t.manual_colour
    run(t.turn_off())
    run(t.turn_on())
    assert not t.manual and h.states["light.b1"].attributes["color_temp_kelvin"] == 4000


# ── Home Assistant's side: who hears what, and a restart ────────────────────
class Store:
    def __init__(self, data: dict) -> None:
        self.data = data

    async def async_set(self, **kw):
        self.data = {**self.data, **kw}
        return self.data


@pytest.fixture
def ha(monkeypatch):
    """A Home Assistant of fakes: its listeners, its timers, its tasks and PadSpan's settings."""
    ev = types.ModuleType("homeassistant.helpers.event")
    out = SimpleNamespace(seen=[], ticks=[], later=[], tasks=[], watched=[], commands=[], h=Bedroom(), store=Store({}))
    ev.async_track_state_change_event = lambda hass, ids, fn: (out.watched.append(sorted(ids)), out.seen.append(fn), (lambda: None))[2]
    ev.async_track_time_interval = lambda hass, fn, every: (out.ticks.append(fn), (lambda: None))[1]
    ev.async_call_later = lambda hass, s, fn: (out.later.append(fn), (lambda: out.later.remove(fn)))[1]
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    dtu = types.ModuleType("homeassistant.util.dt")
    dtu.now = lambda: out.h.io.local()
    monkeypatch.setitem(sys.modules, "homeassistant.util.dt", dtu)
    import homeassistant.util as hu
    monkeypatch.setattr(hu, "dt", dtu, raising=False)
    out.hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: out.store}}, async_create_task=out.tasks.append, states=SimpleNamespace(get=out.h.states.get),
                               bus=SimpleNamespace(async_listen=lambda name, fn: (out.commands.append((name, fn)), (lambda: None))[1]))

    def manager() -> P.Manager:
        m = P.Manager(out.hass)
        real = m._io

        def io(tid: str):
            x = real(tid)
            return SimpleNamespace(**{**vars(out.h.io), "changed": x.changed, "others": x.others, "spawn": x.spawn})
        m._io = io
        return m
    out.manager = manager
    return out


def test_two_lights_on_one_plug_both_hear_it_and_a_light_just_added_takes_the_colour_at_once(ha) -> None:
    one = [{"light": "light.u1", "power": "switch.p1"}, {"light": "light.u2", "power": "switch.p1"}]
    cfg = P.sanitize_teams([{**UP, "colour_only": one}])[0]
    m = ha.manager()
    m.reload([cfg])
    assert ha.watched[-1] == ["light.b1", "light.b2", "light.dimmer", "light.u1", "light.u2", "switch.p1"]
    assert len(ha.tasks) == 2                                                  # both are on: the team's colour now
    for c in ha.tasks:
        run(c)
    assert all(ha.h.states[u].attributes["color_temp_kelvin"] == 4000 for u in ("light.u1", "light.u2"))
    ha.tasks.clear()
    lights = m.teams[CFG["id"]].colour_only
    m.reload([cfg])                                                            # saved again: the same lights, as they were
    assert m.teams[CFG["id"]].colour_only == lights and ha.tasks == []
    ha.h.feeds["light.u2"] = "switch.p1"
    off, on = SimpleNamespace(state="off", attributes={}), SimpleNamespace(state="on", attributes={})

    async def plug(new, old):
        ha.h.states["switch.p1"] = new
        ha.h.plug_at["switch.p1"] = ha.h.t if new.state == "on" else None
        await ha.seen[-1](SimpleNamespace(data={"entity_id": "switch.p1", "new_state": new, "old_state": old}))
    run(plug(off, on))
    assert all(c.phase == "off" for c in lights)
    ha.h.now_target = {"brightness": 60, "kelvin": 2100}
    ha.h.calls.clear()
    run(plug(on, off))
    assert all(ha.h.states[u].attributes["color_temp_kelvin"] == 2100 for u in ("light.u1", "light.u2"))
    # The minute asks each of them; taken out of the team, nothing hears them any more.
    run(ha.ticks[-1](None))
    assert len(ha.tasks) == 3
    for c in ha.tasks:
        c.close()
    ha.tasks.clear()
    m.reload([{**cfg, "colour_only": []}])
    assert ha.watched[-1] == ["light.b1", "light.b2", "light.dimmer"] and m.teams[CFG["id"]].colour_only == []


def test_a_colour_kept_for_its_day_is_still_there_after_a_restart_the_same_day_and_gone_the_next(ha) -> None:
    cfg = P.sanitize_teams([{**UP, "keep_colour": True}])[0]
    m = ha.manager()
    m.reload([cfg])
    for c in ha.tasks:
        c.close()
    t = m.teams[CFG["id"]]
    assert ha.later == []
    run(t.turn_on(hs=BLUE))
    run(t.turn_on(hs=RED))                                                     # dragged: written once, after the last
    assert len(ha.later) == 1
    run(ha.later.pop()(None))
    assert ha.store.data["power_teams_colour"] == {CFG["id"]: {"day": "2026-12-11", "hs": [357.0, 83.0]}}
    run(t.turn_off())
    m2 = ha.manager()                                                          # Home Assistant restarts
    m2.reload([cfg])
    for c in ha.tasks:
        c.close()
    t2 = m2.teams[CFG["id"]]
    run(t2.turn_on())
    assert ha.h.states["light.b1"].attributes["hs_color"] == list(RED) and not ha.later
    # The next day: the day's, and the record goes.
    ha.h.t += DAY
    m3 = ha.manager()
    m3.reload([cfg])
    for c in ha.tasks:
        c.close()
    run(m3.teams[CFG["id"]].turn_on())
    assert ha.h.states["light.b1"].attributes["color_temp_kelvin"] == 4000
    run(ha.later.pop()(None))
    assert ha.store.data["power_teams_colour"] == {}


def test_the_teams_light_names_them_for_the_card_and_switching_one_is_switching_itself() -> None:
    h = Bedroom()
    t = team(h)
    assert [c.view() for c in t.colour_only] == [
        {"light": "light.u1", "power": "switch.p1", "phase": "ready", "own_colour": False},
        {"light": "light.u2", "power": "switch.p2", "phase": "ready", "own_colour": False}]
    m = P.Manager(None)
    m.teams, m.lights = {t.key: t}, {t.key: "light.master_pots"}
    hass = SimpleNamespace(data={DOMAIN: {"power_team_manager": m}})
    assert P.team_light_of(hass, "light.u1") == "light.u1" and P.team_light_of(hass, "switch.p1") == "switch.p1"
    assert P.team_light_of(hass, "light.b1") == "light.master_pots"
