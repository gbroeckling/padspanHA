# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""No stale shadow after a door swing, a fan turning or a person moving.

Graphics review 2026-12-05, stage 0, test 6 (90-proposal.md section 5; audit 10, E5). It guards item 5
("3D diet", beta G5), part (b): ``renderer.shadowMap.autoUpdate = false`` and the shadow map redrawn
only when something that casts a shadow moves. A trigger missed there leaves a stale shadow (the
verifier rated that risk low-medium). Today the shadows are redrawn on every frame, so this passes;
it must still pass after G5.

In a real browser (tools/live_aboard_harness, the fixture house's Main floor on High): each frame
taken while the thing moves and after it stops is compared with the same frame drawn again with the
shadow map redrawn (gfx_harness.shadow_pair); a stale shadow shows as pixels apart. Each such pair redraws
the shadow map, so a frame after it is not independent of it: each case then moves the thing once more,
compares nothing on the way and takes one pair at rest, which catches a build that misses only the
redraw at the end of a move. First, each case proves it can see a stale shadow: with the shadow map
held (gfx_harness.freeze), the same move must leave pixels apart, else the camera doesn't see that
shadow and the check would prove nothing. The suite's CI has no browser, so this runs on a developer's
machine.
"""

from __future__ import annotations

import time

import pytest

from tests.gfx_browser import gfx, gfx_browser  # noqa: F401  (the shared browser fixtures)

QUERY = "quality=high&sky=sunny&smoke=0&one=1"
SEES = 30       # pixels apart with the shadow map held: the camera sees this caster's shadow move
STALE = 2       # pixels apart allowed in a frame as drawn against its shadows redrawn (one machine: 0)
DOOR = {"state": "off", "attributes": {"friendly_name": "Front door", "device_class": "door"}}


def _overs(G, pg, seconds: float, every: float = 0.1) -> list[int]:
    """Frame-against-redrawn-shadows, every `every` s for `seconds`: the pixels apart in each."""
    out, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        out.append(G.shadow_pair(pg)["over"])
        time.sleep(every)
    return out


def _door(G, pg, state: str) -> None:
    G.poll(pg, {"binary_sensor.front_door": {**DOOR, "state": state, "last_changed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}})
    G.hook(pg)


def _person_at(pg, x: float, y: float) -> None:
    pg.evaluate("""([x, y]) => { window.__people = [{ key: 'gfx:alex_phone', kind: 'private_ble', user_label: 'Alex', identified: true,
      x_m: x, y_m: y, floor_id: 'main', room: 'Living Room', age_s: 1 }]; }""", [x, y])


def _sees(G, pg, move, wait: float) -> int:
    """With the shadow map held, `move()`, wait, then the most pixels a redraw of the shadows changes in
    the frames of the next second (each pair redraws the held map, so the first counts the whole move)."""
    G.freeze(pg, True)
    try:
        move()
        time.sleep(wait)
        return max(_overs(G, pg, 1.0))
    finally:
        G.freeze(pg, False)


@pytest.mark.parametrize("case", ["door", "fan", "person"])
def test_no_stale_shadow_after_a_move(gfx, case):
    G = gfx.G
    pg, errors = gfx.open_3d(QUERY + ("&people=1" if case == "person" else ""), want="high")
    try:
        G.quiet(pg)
        if case == "door":
            # A front door with a sensor in the Hall's outside wall: it swings into the Hall.
            pg.evaluate("""() => window.__model.rf_barriers_m.push({ id: 'gfx_door', name: 'Front door', material: 'wood', floor_id: 'main',
                             points_m: [[0, 4.4], [0, 5.3]], linked_entity_id: 'binary_sensor.front_door' })""")
            _door(G, pg, "off")
            G.settle(pg)
            assert [o for o in G.state(pg, "return s._state().openings;") if o["eid"] == "binary_sensor.front_door" and o["kind"] == "door"]
            seen = _sees(G, pg, lambda: _door(G, pg, "on"), 2.0)
            G.settle(pg)
            _door(G, pg, "off")                                    # it swings shut: every frame of it, then at rest
            overs = _overs(G, pg, 1.5)
            G.settle(pg)
            overs.append(G.shadow_pair(pg)["over"])
            _door(G, pg, "on")                                     # it swings open with no frame compared on the way
            G.settle(pg)
            rest = G.shadow_pair(pg)["over"]
        elif case == "fan":
            G.state(pg, "s._look(0.5, 0.5, [2.5, 0, 7.5], 7); return 1;")   # over the Den, its ceiling fan in view
            G.settle(pg)
            on = {"state": "on", "attributes": {"friendly_name": "Den fan"}}
            seen = _sees(G, pg, lambda: (G.poll(pg, {"fan.den_fan": on}), G.hook(pg)), 0.4)
            overs = _overs(G, pg, 1.5)                             # it keeps turning
            G.poll(pg, {"fan.den_fan": {**on, "state": "off"}})
            G.hook(pg)
            G.settle(pg)
            overs.append(G.shadow_pair(pg)["over"])
            G.poll(pg, {"fan.den_fan": on})                        # it turns and stops with no frame compared on the way
            G.hook(pg)
            time.sleep(1.5)
            G.poll(pg, {"fan.den_fan": {**on, "state": "off"}})
            G.hook(pg)
            G.settle(pg)
            rest = G.shadow_pair(pg)["over"]
        else:
            # Someone in the Living Room, read through the live snapshot as the sidebar reads it (every 5 s).
            _person_at(pg, 7, 1.5)
            time.sleep(5.2)
            G.poll(pg, {"person.alex": {"state": "home", "attributes": {"friendly_name": "Alex"}}})
            G.hook(pg)
            assert [t for t in G.state(pg, "return s._state().tracked;") if t["key"] == "person.alex"], "nobody drawn"
            G.state(pg, "s._look(0.5, 0.6, [8, 0, 3], 9); return 1;")
            time.sleep(1.5)

            def at():
                return [t["at"] for t in G.state(pg, "return s._state().tracked;") if t["key"] == "person.alex"]

            def still():
                """Wait until they stand (the same place for half a second): a walk of a few metres takes a few seconds."""
                last, since, deadline = at(), time.monotonic(), time.monotonic() + 20
                while time.monotonic() < deadline:
                    time.sleep(0.1)
                    now = at()
                    if now != last:
                        last, since = now, time.monotonic()
                    elif time.monotonic() - since >= 0.5:
                        return
                raise AssertionError(f"the person never stood still: {last}")

            def walk(x, y):
                """Once they stand, move them in the snapshot and return the moment they set off: the view
                reads the snapshot on its own 5 s clock, so look every 50 ms (and poll every 5 s, as the
                sidebar does) rather than wait a set time, which could let the walk pass unseen. Only a
                walking figure casts a shadow (one standing still as a marker doesn't), so the frames right
                after this are the walk's."""
                still()
                _person_at(pg, x, y)

                def left(p):                                       # metres still to go
                    return sum(((a[0] - x) ** 2 + (a[2] - y) ** 2) ** 0.5 for a in p)
                start, polled = at(), time.monotonic()
                deadline = polled + 16
                while time.monotonic() < deadline:
                    if left(at()) < left(start) - 0.05:              # 5 cm nearer: walking there, not a last settle
                        return
                    if time.monotonic() - polled >= 5:
                        G.poll(pg, {})
                        polled = time.monotonic()
                    time.sleep(0.05)
                raise AssertionError("the person never moved")
            seen = _sees(G, pg, lambda: walk(9.5, 4.5), 0)
            walk(7, 1.5)                                           # and back: every frame of the walk, then standing
            overs = _overs(G, pg, 3.0)
            still()
            overs.append(G.shadow_pair(pg)["over"])
            walk(9.5, 4.5)                                         # and over again with no frame compared on the way
            still()
            rest = G.shadow_pair(pg)["over"]
        assert seen >= SEES, f"{case}: the camera doesn't see this shadow move ({seen} px with the shadow map held), so the check proves nothing"
        assert max(overs) <= STALE, f"{case}: a stale shadow, pixels apart per frame against the shadows redrawn: {overs}"
        assert rest <= STALE, f"{case}: a stale shadow at rest after a move no compared frame redrew: {rest} pixels apart"
        assert not errors, errors
    finally:
        pg.context.close()
