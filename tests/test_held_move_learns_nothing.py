# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Nothing is learned while a move is held back, whatever held it (presence_coordinator._hold_move, _learns_here).

Several rules can keep a device in the room shown after its vote went to another: the vote's own gate (a move just
after another, to a far room, outdoors or to another floor needs more votes), Still things stay where they are, the
room-connection graph, a shut door, the stairs. While one holds, what is heard says the other room, so learning from the
room shown teaches that room the other room's readings. The rule had been written at the two holds the Dec 22 review
met (stay put, shut doors); the stairs and the graph still taught the new place as the old room (the week review's B7).
Now every hold says so in one place, and everything that learns from the room shown asks that place.

The walk is test_room_connections_vote's: Kitchen and Pantry 5 m apart, a vote window of four, three to agree."""

from __future__ import annotations

import ast
import functools
import inspect
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import stairs_gate as sg
from custom_components.padspan_ha import still_watch as sw
from custom_components.padspan_ha.const import DATA_ADAPTIVE, DATA_SETTINGS, DOMAIN
from tests import test_closed_doors as D
from tests import test_room_connections_vote as V

AT_LOFT = {"sk": -80.0, "sp": -85.0, "sh": -78.0, "so": -55.0}
WHERE = {"Kitchen": V.AT_KITCHEN, "Pantry": V.AT_PANTRY, "Loft": AT_LOFT,
         "Hall": {"sk": -75.0, "sp": -75.0, "sh": -55.0, "so": -90.0}}


def _gated():
    """A house shape whose stairs gate is in use for the device (a robovac's tag, class floor)."""
    return SimpleNamespace(stairs=object(), class_of=lambda key, addrs: "floor", window_s=40.0, slabs=None, heights=None)


def _learning(c, monkeypatch):
    """Adaptive learning on, the device one of the house's own, every gate of its own passed: each poll that may learn
    from the room shown does. What was learned, per poll, is in the list returned."""
    got: list[tuple[str, str]] = []
    c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = True
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = SimpleNamespace(
        observe=lambda room, *a: got.append(("fingerprint", room)), maturity=lambda: 0.0,
        transition_prior=lambda a, b: {}, record_floor_transition=lambda *a: None, async_save_periodic=lambda: None)
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    monkeypatch.setattr(c, "_adaptive_obs_quality_ok", lambda *a: True)
    monkeypatch.setattr(c, "_adaptive_saved", lambda ad: None)
    monkeypatch.setattr(c, "_adaptive_move", lambda key, room, t, flicker_s: got.append(("move", room)))
    return got


def _scenario(name, monkeypatch):
    """A coordinator where `name`'s rule holds the walk from the Kitchen to the room returned."""
    if name == "velocity":                                   # the 8 m rule: the pantry 20 m off
        c = V._coord(on=False)
        c._room_centroids["Pantry"] = (20.0, 0.0, "m1")
        return c, "Pantry"
    if name == "room_link":                                  # no way between them but through the hall
        return V._coord(), "Pantry"
    if name == "door":                                       # the only way between them a shut door
        return D._coord(reads=D.SHUT_LONG), "Pantry"
    if name == "stairs":                                     # a floor change the stairs gate waits on
        c = V._coord(on=False)
        c._shape = _gated()
        monkeypatch.setattr(sg, "heard", lambda *a, **k: None)
        monkeypatch.setattr(sg, "allows", lambda *a, **k: (False, "wait"))
        return c, "Loft"
    if name == "stay_put":                                   # a settled device whose signal has not changed
        c = V._coord(on=False)
        c.hass.data[DOMAIN][DATA_SETTINGS].data["positioning_stay_put"] = True
        monkeypatch.setattr(sw, "allows", lambda st, shown, new: False)
        return c, "Pantry"
    raise AssertionError(name)


@pytest.mark.parametrize("name", PC.MOVE_HOLDS)
def test_a_move_held_back_by_any_rule_teaches_nothing(name, monkeypatch):
    c, to = _scenario(name, monkeypatch)
    got = _learning(c, monkeypatch)
    w = V._Walk(c)
    for _ in range(40):
        w.poll(V.AT_KITCHEN)
    assert ("fingerprint", "Kitchen") in got, "learning itself goes on while nothing is held"
    holds = []
    for _ in range(12):
        mark = len(got)
        c._adaptive_last_obs.clear()                         # the five-minute spacing would hide a poll's learning
        shown = w.poll(WHERE[to])
        held = c._move_held.get("dev")
        if held:
            holds.append(held)
            assert shown == "Kitchen" and got[mark:] == [], (held, got[mark:])
            votes = list(c._room_votes["dev"])
            # The confidence has one meaning whatever held the move: the room shown's share of the window
            # (presence_rules.room_confidence), never the share of the room the votes are for.
            assert c._room_confidence["dev"] == round(votes.count("Kitchen") / 4, 2), (name, votes)
    assert name in holds, holds


# Every kind of vote window: (counts, window, shown, the confidence). The owner's example first: Kitchen shown, 6 of 8
# votes for the Pantry: the Kitchen's 2 of 8, not the Pantry's 6.
_CONFIDENCE_CASES = {
    "shown-is-not-the-top": ({"Pantry": 6, "Kitchen": 2}, 8, "Kitchen", 0.25),
    "shown-is-the-top": ({"Pantry": 2, "Kitchen": 6}, 8, "Kitchen", 0.75),
    "shown-has-no-votes": ({"Pantry": 5}, 8, "Kitchen", 0.0),
    "no-room-shown-yet": ({"Pantry": 3, "Kitchen": 1}, 8, None, 0.38),
    "no-votes": ({}, 8, "Kitchen", 0.0),
    "no-votes-no-room": ({}, 8, None, 0.0),
    "full-window-all-shown": ({"Kitchen": 8}, 8, "Kitchen", 1.0),
    "part-filled-window": ({"Kitchen": 1}, 8, "Kitchen", 0.12),
    "tie-shown-in-it": ({"Pantry": 4, "Kitchen": 4}, 8, "Kitchen", 0.5),
}


@pytest.mark.parametrize("case", sorted(_CONFIDENCE_CASES))
def test_room_confidence_is_the_room_shown_s_share(case):
    from custom_components.padspan_ha import presence_rules as pr
    counts, window, shown, want = _CONFIDENCE_CASES[case]
    assert pr.room_confidence(counts, window, shown) == want


def test_room_confidence_has_one_meaning_on_every_path():
    """The owner's decision (Dec 27, "One meaning"): a device's room confidence is the share of the vote window for the
    room shown, whatever held a move (Still things stay, a shut door, the vote's own gate, the room connections, the
    stairs): no flag of a path decides what it means. With no room shown yet it is the vote's top room's share. Over
    every kind of window (empty, part-filled, full) it is in [0, 1] and never above the top room's share. And every
    path of the vote takes its confidence from this one rule."""
    import re

    from custom_components.padspan_ha import presence_rules as pr
    assert list(inspect.signature(pr.room_confidence).parameters) == ["counts", "window", "shown"]
    rnd = random.Random(379)
    rooms = ["Kitchen", "Pantry", "Hall"]
    for _ in range(5000):
        window = rnd.randint(1, 12)
        votes = [rnd.choice(rooms) for _v in range(rnd.randint(0, window))]
        counts = {r: votes.count(r) for r in set(votes)}
        shown = rnd.choice(rooms + [None])
        got = pr.room_confidence(counts, window, shown)
        top = max(counts.values(), default=0)
        assert 0.0 <= got <= 1.0, (counts, window, shown, got)
        assert got <= round(top / window, 2), (counts, window, shown, got)
        assert got == round((votes.count(shown) if shown else top) / window, 2), (counts, window, shown, got)


@pytest.mark.parametrize("name", PC.MOVE_HOLDS)
def test_every_path_of_the_vote_takes_its_confidence_from_the_one_rule(name, monkeypatch):
    """Held by what the poll does, not by the text of a line: through each hold's walk, the confidence kept for the
    device is, on every poll, what presence_rules.room_confidence answered last on that poll (or 0.0 with no votes): no
    path keeps a number of its own."""
    c, to = _scenario(name, monkeypatch)
    _learning(c, monkeypatch)                                # as the hold walk above: every hold reachable
    answered = []
    real = PC.room_confidence

    def rule(counts, window, shown=None):
        answered.append(real(counts, window, shown))
        return answered[-1]
    monkeypatch.setattr(PC, "room_confidence", rule)
    w = V._Walk(c)
    held = set()
    for n in range(52):
        answered.clear()
        w.poll(V.AT_KITCHEN if n < 40 else WHERE[to])
        held.add(c._move_held.get("dev"))
        kept = c._room_confidence["dev"]
        assert kept == (answered[-1] if answered else 0.0), (n, kept, answered)
    assert name in held, held


def _learning_share_380(counts, window, shown, top, still, door):
    """The number the learning gates read in 0.38.380, written out: the old two-meaning room confidence (the top
    room's share; the room shown's share where Still things stay was on or a shut door held, and the room shown was
    not the vote's top room)."""
    if not counts:
        return 0.0
    if (still or door) and shown and top != shown:
        return round(counts.get(shown, 0) / window, 2)
    return round(max(counts.values()) / window, 2)


def test_the_learning_gates_number_is_0_38_380_s_where_no_door_holds():
    """presence_rules.learning_vote_share against 0.38.380's rule over every kind of window: the same number wherever
    no shut door holds a move. Where one holds, nothing learns (the walks below), so its case is not needed."""
    from custom_components.padspan_ha import presence_rules as pr
    rnd = random.Random(380)
    rooms = ["Kitchen", "Pantry", "Hall"]
    for _ in range(5000):
        window = rnd.randint(1, 12)
        votes = [rnd.choice(rooms) for _v in range(rnd.randint(0, window))]
        counts = {r: votes.count(r) for r in set(votes)}
        shown, top, still = rnd.choice(rooms + [None]), rnd.choice(rooms), rnd.random() < 0.5
        assert pr.learning_vote_share(counts, window, shown, top, still_on=still) == \
            _learning_share_380(counts, window, shown, top, still, False)


def test_what_is_learned_is_0_38_380_s_while_the_confidence_is_the_room_shown_s(monkeypatch):
    """The owner chose one meaning for the confidence (the number shown), not a change to what is learned. Random walks
    over four rooms and two floors, with Still things stay, shut doors, the room connections, the stairs and a pin
    switched on and off at random: on every poll the confidence is the room shown's share of the window, and the
    learning gates' number is 0.38.380's (written out above) or, where it is not, nothing may learn on that poll (a
    move is held: _learns_here). Both gates (receivers' reliability, adaptive learning) ask _learns_here, so every
    learning decision is 0.38.380's."""
    seen = {"same, learning allowed": 0, "differs": 0, "pinned": 0}
    for seed in range(9):
        rnd = random.Random(seed)
        c = D._coord(on=rnd.random() < 0.5, rooms_on=rnd.random() < 0.5, reads=rnd.choice((D.SHUT_LONG, D.OPEN)))
        if seed == 8:       # the walk of the shut door's hold, where 0.38.380's number was the room shown's share
            c, rnd = D._coord(reads=D.SHUT_LONG), random.Random(0)
        c.hass.data[DOMAIN][DATA_SETTINGS].data["positioning_stay_put"] = rnd.random() < 0.5
        mp = pytest.MonkeyPatch()
        try:
            mp.setattr(c, "is_identified_object", lambda key: True)
            if rnd.random() < 0.5:
                c._shape = _gated()
                mp.setattr(sg, "heard", lambda *a, **k: None)
                mp.setattr(sg, "allows", lambda *a, **k: (rnd.random() < 0.3, "wait"))
                mp.setattr(sg, "moved", lambda *a, **k: None)
            mp.setattr(sw, "allows", lambda st, shown, new: rnd.random() < 0.5)
            asked = []
            real = PC.learning_vote_share

            def spy(counts, window, shown=None, top=None, *, still_on=False):
                got = real(counts, window, shown, top, still_on=still_on)
                door = c._move_held.get("dev") == "door"
                asked.append((got, _learning_share_380(counts, window, shown, top, still_on, door)))
                return got
            mp.setattr(PC, "learning_vote_share", spy)
            pinned = rnd.random() < 0.5 and seed < 8
            w = V._Walk(c)
            room = "Kitchen"
            for n in range(300):
                if seed == 8:
                    room = "Kitchen" if n < 40 else "Pantry"
                elif rnd.random() < 0.2:
                    room = rnd.choice(list(WHERE))
                if pinned:
                    c._pin_rooms["dev"] = c._confirmed_room["dev"] = "Kitchen"
                asked.clear()
                shown = w.poll(WHERE[room])
                votes = [v for v in c._room_votes["dev"] if v]
                assert c._room_confidence["dev"] == round(votes.count(shown) / 4 if shown else
                                                          max(map(votes.count, votes), default=0) / 4, 2)
                for now, then in asked:
                    if now != then:
                        seen["differs"] += 1
                        assert not c._learns_here("dev"), (now, then, c._move_held)
                    elif c._learns_here("dev"):
                        seen["same, learning allowed"] += 1
                        seen["pinned"] += pinned
        finally:
            mp.undo()
    assert all(seen.values()), seen


@pytest.mark.parametrize("confidence,share,learns", [(1.0, 0.0, False), (0.0, 1.0, True), (1.0, 1.0, True)],
                         ids=["confidence-high-share-low", "confidence-low-share-high", "both-high"])
def test_the_learning_gates_read_the_learning_number_not_the_confidence_shown(confidence, share, learns, monkeypatch):
    """By behaviour, not by the gates' text: with the two numbers pulled apart, adaptive learning (fingerprints and
    moves) and the receivers' reliability follow learning_vote_share, never the confidence shown."""
    c = V._coord(on=False)
    got = _learning(c, monkeypatch)
    monkeypatch.setattr(PC, "room_confidence", lambda counts, window, shown=None: confidence)
    monkeypatch.setattr(PC, "learning_vote_share", lambda counts, window, shown=None, top=None, *, still_on=False: share)
    w = V._Walk(c)
    for _ in range(40):
        c._adaptive_last_obs.clear()
        w.poll(V.AT_KITCHEN)
    assert c._room_confidence["dev"] == confidence
    assert bool([g for g in got if g[0] == "fingerprint"]) is learns, got[-3:]
    assert bool([g for g in got if g[0] == "move"]) is learns
    # The receivers' reliability (0.9), in the house that judges them (test_poll_room_and_presence_fixes: two tags
    # sitting still, each placed in its room): the same number decides.
    from tests import test_poll_room_and_presence_fixes as R
    coord = R.make_coord()
    R._sit(coord, {"01": (1.5, 1.5), "02": (11.5, 2.5)})
    assert coord._confirmed_room == {"01": "Kitchen", "02": "Office"}
    assert bool(coord._scanner_agree) is learns, "the receivers' reliability follows the learning number"


def test_a_choice_names_the_hold_over_the_vote_s_own_gate():
    c = V._coord(on=False)
    c._hold_move("k", "velocity")
    c._hold_move("k", "door")
    c._hold_move("k", "stairs")
    assert c._move_held["k"] == "door" and not c._learns_here("k") and c._learns_here("other")


def test_a_floor_change_a_shut_door_then_holds_teaches_nothing():
    """A move to another floor the vote lets through, on a poll whose own heard room is behind a shut door from the new
    room: the shut door holds that poll after the vote (closed_doors_are_walls), so its floor change is not learned.
    The walk: settled in the Loft, three polls heard in the Kitchen wait for the whole window (a floor change under two
    minutes after the last), and the poll that lets the move through is heard in the Pantry, through the shut door."""
    c = D._coord(reads=D.SHUT_LONG)
    c._room_centroids.pop("Loft")                        # no centre: the floor change is not "far" by the maps alone
    got: list[tuple] = []
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = SimpleNamespace(record_floor_transition=lambda *a: got.append(a))
    w = V._Walk(c)
    for _ in range(40):
        w.poll(AT_LOFT)
    assert c._confirmed_room["dev"] == "Loft"
    c._room_dwell_start["dev"] = w.t + 5.0 - 105.0      # the window's last Kitchen vote comes just under two minutes
    for _ in range(3):
        assert w.poll(V.AT_KITCHEN) == "Loft"
    assert w.poll(V.AT_PANTRY) == "Kitchen" and c._move_held.get("dev") == "door"
    assert got == [], got
    # The same floor change on a poll nothing holds is learned, as it always was (with adaptive learning on).
    c = D._coord(reads=D.OPEN)
    c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = True
    c._room_centroids.pop("Loft")
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = SimpleNamespace(record_floor_transition=lambda *a: got.append(a))
    w = V._Walk(c)
    for _ in range(40):
        w.poll(AT_LOFT)
    c._room_dwell_start["dev"] = w.t + 5.0 - 105.0
    for _ in range(3):
        w.poll(V.AT_KITCHEN)
    assert w.poll(V.AT_PANTRY) == "Kitchen" and "dev" not in c._move_held
    assert [g[:2] for g in got] == [("u", "g")], got


def _floor_change(c):
    """The walk of the test above with nothing holding it: settled in the Loft, then the vote lets a move to the
    Kitchen, on the other floor, through. What the adaptive store was asked to record, in a list."""
    c._room_centroids.pop("Loft")
    got: list[tuple] = []
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = SimpleNamespace(
        record_floor_transition=lambda *a: got.append(a), observe=lambda *a: None, maturity=lambda: 0.0,
        transition_prior=lambda a, b: {}, async_save_periodic=lambda: None)
    w = V._Walk(c)
    for _ in range(40):
        w.poll(AT_LOFT)
    c._room_dwell_start["dev"] = w.t + 5.0 - 105.0
    for _ in range(3):
        w.poll(V.AT_KITCHEN)
    assert w.poll(V.AT_PANTRY) == "Kitchen" and "dev" not in c._move_held
    return got


@pytest.mark.parametrize("on", [False, True, None], ids=["off", "on", "never set"])
def test_adaptive_learning_s_switch_off_records_no_floor_change(on):
    """Adaptive learning's switch (adaptive_learning_enabled) off means nothing is learned or recorded: a floor change
    too, through the one rule the rest of that learning obeys (_adaptive_on). Off by default, as the setting is. On,
    it is recorded as it always was."""
    c = D._coord(reads=D.OPEN)
    if on is not None:
        c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = on
    got = _floor_change(c)
    assert [g[:2] for g in got] == ([("u", "g")] if on else []), got


def test_with_databases_suspended_no_floor_change_is_recorded():
    """Suspend databases turns adaptive learning off for its time (suspend_databases): a floor change is not recorded
    then either, as nothing else of adaptive learning is."""
    c = D._coord(reads=D.OPEN)
    c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = True
    c._suspend_permanent = True
    assert _floor_change(c) == []


@pytest.mark.parametrize("seed", range(6))
def test_whenever_a_won_vote_leaves_the_room_shown_a_hold_says_so(seed, monkeypatch):
    """The rule from outside: after any poll, a room with the votes it needs that is not the room shown was held back
    by a rule, and that rule said so through _hold_move. A hold written later without it fails here. Random walks over
    four rooms, two floors, with the switches on and off at random."""
    rnd = random.Random(seed)
    c = D._coord(on=rnd.random() < 0.5, rooms_on=rnd.random() < 0.5, reads=rnd.choice((D.SHUT_LONG, D.OPEN)))
    c.hass.data[DOMAIN][DATA_SETTINGS].data["positioning_stay_put"] = rnd.random() < 0.5
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    if rnd.random() < 0.5:
        c._shape = _gated()
        monkeypatch.setattr(sg, "heard", lambda *a, **k: None)
        monkeypatch.setattr(sg, "allows", lambda *a, **k: (rnd.random() < 0.3, "wait"))
        monkeypatch.setattr(sg, "moved", lambda *a, **k: None)
    monkeypatch.setattr(sw, "allows", lambda st, shown, new: rnd.random() < 0.5)
    w = V._Walk(c)
    rooms = list(WHERE)
    room = "Kitchen"
    for _ in range(400):
        if rnd.random() < 0.2:
            room = rnd.choice(rooms)
        shown = w.poll(WHERE[room])
        votes = [v for v in c._room_votes["dev"] if v]
        won = [r for r in set(votes) if votes.count(r) >= 3]
        if won and won[0] != shown:
            assert c._move_held.get("dev") in PC.MOVE_HOLDS, (won, shown)
        # One meaning, whichever switches are on and whatever held: the room shown's share of the window.
        assert c._room_confidence["dev"] == round(votes.count(shown) / 4 if shown else
                                                  max(map(votes.count, votes), default=0) / 4, 2), (votes, shown)


# ── what learns, found by walking the code ─────────────────────────────────────────────────────────────────────────

_PKG = Path(PC.__file__).parent
# Python's own containers' methods that change them in place: what makes a call a write.
_CHANGES = frozenset(n for t in (dict, list, set) for n in dir(t)
                     if not n.startswith("_") and n not in {"copy", "count", "index", "get", "items", "keys", "values",
                                                            "fromkeys", "union", "intersection", "difference",
                                                            "symmetric_difference", "issubset", "issuperset",
                                                            "isdisjoint"})


def _rooted(node, names) -> bool:
    """Whether an expression reaches into one of `names` (self, or a local taken from it)."""
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return isinstance(node, ast.Name) and node.id in names


def _store_writers() -> set[str]:
    """The adaptive store's methods that change what it has learned (its data): every method, directly or through
    another of its own, that assigns into it or changes a container of it in place. Its coroutines only load, save
    and reset it."""
    from custom_components.padspan_ha import adaptive_store as AS
    cls = next(n for n in ast.parse(Path(AS.__file__).read_text(encoding="utf-8")).body
               if isinstance(n, ast.ClassDef) and n.name == "AdaptiveStore")
    methods = {f.name: f for f in cls.body if isinstance(f, ast.FunctionDef)}
    direct, calls = set(), {}
    for name, fn in methods.items():
        mine = {"self"}
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign) and _rooted(n.value, mine):
                mine |= {t.id for t in n.targets if isinstance(t, ast.Name)}
        for n in ast.walk(fn):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AugAssign) else []
            if any(isinstance(t, (ast.Subscript, ast.Attribute)) and _rooted(t, mine) for t in targets):
                direct.add(name)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _CHANGES \
                    and _rooted(n.func.value, mine):
                direct.add(name)
        calls[name] = {n.func.attr for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                       and isinstance(n.func.value, ast.Name) and n.func.value.id == "self"}
    writers = set(direct) - {"__init__"}
    while True:
        more = {m for m, cs in calls.items() if cs & writers and m != "__init__"} - writers
        if not more:
            return writers
        writers |= more


# ── where the poll knows that no move is held, read from the code's tree ─────────────────────────────────────────

def _self_attr(node) -> str | None:
    """X for self.X, or for a part of it (self.X[k], self.X.get(k), self.X.setdefault(k, v)); None for anything else."""
    while True:
        if isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "setdefault"):
            node = node.func.value
        else:
            break
    return node.attr if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
        and node.value.id == "self" else None


def _writes_holds(node) -> bool:
    """Whether a node changes self._move_held, where every hold of a poll is kept (_hold_move, the vote's reset)."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _CHANGES:
        return _self_attr(node.func.value) == "_move_held"
    targets = (node.targets if isinstance(node, (ast.Assign, ast.Delete))
               else [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else [])
    return any(_self_attr(t) == "_move_held" for t in targets)


def _hold_writers(funcs) -> set[str]:
    """The coordinator's functions that change a poll's holds: directly, or through another of them."""
    out = {name for name, f in funcs.items() if any(_writes_holds(n) for n in ast.walk(f))}
    while True:
        more = {name for name, f in funcs.items() if name not in out and any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in out
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "self" for n in ast.walk(f))}
        if not more:
            return out
        out |= more


_UNKNOWN = (False, frozenset())     # nothing known: the question not asked, no name standing for its answer
_KNOWN = (True, None)               # the question asked and answered "not held" (every name then stands for it)


class _Flow:
    """Which points of a function come where this poll has asked whether a move is held and the answer was no.

    The question is self._learns_here(<the function's device>). A point counts where, on every way to it, the
    question was answered true (the true branch of a test that says so, or after an exit on its false branch) and no
    hold was written since (a hold written after the question makes the answer old); or where a name is read true
    that is assigned only where that holds (ok = self._learns_here(key), or `on = False` under `if ... or not
    self._learns_here(key)`). Tests are read from the tree with their polarity (not, and, or, an if's else): a test
    that says nothing of the question counts nothing. And a point counts only after every place in the function that
    writes a hold (no hold can follow it in the poll), outside any loop that writes one.

    A state is (the question known true, the names known to stand for its answer); _KNOWN stands for every name."""

    def __init__(self, fn, holds: set[str]):
        self.keys = {a.arg for a in fn.args.args + fn.args.kwonlyargs}
        local_holds: set[str] = set()
        while True:          # a function defined inside that writes a hold, called by name, writes one too
            more = {d.name for d in ast.walk(fn) if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and d is not fn and d.name not in local_holds
                    and any(self._writes(n, holds, local_holds) for n in ast.walk(d))}
            if not more:
                break
            local_holds |= more
        self.sites = [n for n in ast.walk(fn) if self._writes(n, holds, local_holds)]
        self._site_ids = {id(n) for n in self.sites}
        self.parent = {c: p for p in ast.walk(fn) for c in ast.iter_child_nodes(p)}
        self.known: dict[int, bool] = {}
        self._body(fn.body, _UNKNOWN)

    @staticmethod
    def _writes(node, holds, local_holds) -> bool:
        if _writes_holds(node):
            return True
        if not isinstance(node, ast.Call):
            return False
        f = node.func
        return (isinstance(f, ast.Attribute) and f.attr in holds and isinstance(f.value, ast.Name)
                and f.value.id == "self") or (isinstance(f, ast.Name) and f.id in local_holds)

    def guarded(self, node) -> bool:
        """The point of `node` knows no move is held, and no hold of the poll comes after it."""
        if not self.known.get(id(node)) or not hasattr(node, "lineno"):
            return False
        at = (node.lineno, node.col_offset)
        loops = self._loops(node)
        return all((h.lineno, h.col_offset) < at and not (loops & self._loops(h)) for h in self.sites)

    def _loops(self, node) -> set[int]:
        out = set()
        while node in self.parent:
            node = self.parent[node]
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                out.add(id(node))
        return out

    def _question(self, node) -> bool:
        return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "_learns_here"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "self" and len(node.args) == 1
                and not node.keywords and isinstance(node.args[0], ast.Name) and node.args[0].id in self.keys)

    @staticmethod
    def _meet(*states):
        q = all(s[0] for s in states)
        if q:
            return _KNOWN
        names = None
        for s in states:
            if not s[0]:
                names = s[1] if names is None else names & s[1]
        return (False, names)

    def _facts(self, test, true: bool, s):
        """The state where `test` is known to have come out `true`."""
        if self._question(test):
            return _KNOWN if true else s
        if isinstance(test, ast.Name):
            return _KNOWN if true and (s[0] or test.id in s[1]) else s
        if isinstance(test, ast.Constant):
            return _KNOWN if bool(test.value) != true else s       # a way that cannot be taken knows anything
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return self._facts(test.operand, not true, s)
        if isinstance(test, ast.BoolOp):
            every = isinstance(test.op, ast.And) == true            # and-true, or-false: each part came out so
            if every:
                for v in test.values:
                    s = self._facts(v, true, s)
                return s
            ways, before = [], s                                    # one part decided it, the ones before it not
            for v in test.values:
                ways.append(self._facts(v, true, before))
                before = self._facts(v, not true, before)
            return self._meet(*ways)
        return s

    def _set(self, s, name, stands: bool):
        if s[0]:
            return s
        return (False, s[1] | {name}) if stands else (False, s[1] - {name})

    def _bound(self, node) -> set[str]:
        return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del))}

    def _has_site(self, node) -> bool:
        return any(id(n) in self._site_ids for n in ast.walk(node))

    def _weaken(self, s, node):
        """A loop's or a handler's entry: whatever its body may undo on the way."""
        if self._has_site(node):
            return _UNKNOWN
        return s if s[0] else (False, s[1] - self._bound(node))

    def _expr(self, node, s):
        self.known[id(node)] = s[0]
        if isinstance(node, ast.BoolOp):
            for v in node.values:
                self._expr(v, s)
                s = self._facts(v, isinstance(node.op, ast.And), s)
            return
        if isinstance(node, ast.IfExp):
            self._expr(node.test, s)
            self._expr(node.body, self._facts(node.test, True, s))
            self._expr(node.orelse, self._facts(node.test, False, s))
            return
        if isinstance(node, ast.Lambda):
            self._expr(node.body, _UNKNOWN)             # run whenever it is called
            return
        for c in ast.iter_child_nodes(node):
            self._expr(c, s)

    def _body(self, body, s):
        for st in body:
            s, out = self._stmt(st, s)
            if out:
                return s, True
        return s, False

    def _stmt(self, st, s):
        self.known[id(st)] = s[0]
        if isinstance(st, ast.If):
            self._expr(st.test, s)
            if self._has_site(st.test):
                s = _UNKNOWN
            (bo, be), (oo, oe) = self._body(st.body, self._facts(st.test, True, s)), \
                self._body(st.orelse, self._facts(st.test, False, s))
            if be and oe:
                return s, True
            return (oo if be else bo if oe else self._meet(bo, oo)), False
        if isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
            entry = self._weaken(s, st)
            for part in ([st.test] if isinstance(st, ast.While) else [st.iter, st.target]):
                self._expr(part, entry)
            inside = self._facts(st.test, True, entry) if isinstance(st, ast.While) else entry
            self._body(st.body, inside)
            self._body(st.orelse, entry)
            return entry, False
        if isinstance(st, (ast.Try, getattr(ast, "TryStar", ast.Try))):
            bo, be = self._body(st.body, s)
            oo, oe = self._body(st.orelse, bo) if not be else (bo, True)
            entry = self._weaken(s, st)
            ends = [] if oe else [oo]
            for h in st.handlers:
                self.known[id(h)] = entry[0]
                ho, he = self._body(h.body, (False, entry[1] - {h.name}) if h.name and not entry[0] else entry)
                if not he:
                    ends.append(ho)
            if st.finalbody:
                fo, fe = self._body(st.finalbody, self._meet(entry, *ends))
                return fo, fe or not ends
            return (self._meet(*ends) if ends else s), not ends
        if isinstance(st, (ast.With, ast.AsyncWith)):
            for item in st.items:
                self._expr(item, s)
            if any(self._has_site(i) for i in st.items):
                s = _UNKNOWN
            if not s[0]:
                s = (False, s[1] - set().union(*(self._bound(i) for i in st.items)))
            return self._body(st.body, s)
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            self._body(st.body, _UNKNOWN)               # run whenever it is called
            return self._set(s, st.name, False), False
        if isinstance(st, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            for c in ast.iter_child_nodes(st):
                self._expr(c, s)
            return s, True
        if isinstance(st, ast.Match):
            self._expr(st.subject, s)
            ends = [s]
            for case in st.cases:
                co, ce = self._body(case.body, self._weaken(s, case.pattern))
                if not ce:
                    ends.append(co)
            return self._meet(*ends), False
        before = s
        for c in ast.iter_child_nodes(st):
            self._expr(c, s)
        if self._has_site(st):
            s = _UNKNOWN
        if isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None:
            stands = self._facts(st.value, True, before)[0] and not self._has_site(st)
            for name in self._bound(st.value):          # a name bound inside the value (:=) stands for nothing
                s = self._set(s, name, False)
            for t in (st.targets if isinstance(st, ast.Assign) else [st.target]):
                for name in self._bound(t):
                    s = self._set(s, name, stands and isinstance(t, ast.Name))
            return s, False
        for name in self._bound(st):
            s = self._set(s, name, False)
        return s, False


def _reaches(node, names, attrs) -> bool:
    """Whether an expression is, or reaches into, the adaptive store: hass.data's DATA_ADAPTIVE, a local name that holds
    it or a part of it (names), or an attribute it is kept on (attrs, as written: "self._ad")."""
    if any(isinstance(n, ast.Name) and n.id == "DATA_ADAPTIVE" for n in ast.walk(node)):
        return True
    while isinstance(node, (ast.Attribute, ast.Subscript, ast.Call)):
        if attrs and isinstance(node, ast.Attribute) and _dotted(node) in attrs:
            return True
        node = node.func if isinstance(node, ast.Call) else node.value
    return isinstance(node, ast.Name) and node.id in names


def _dotted(node) -> str | None:
    """self._ad for an attribute of a name, as written; None for anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


def _store_names(fn, attrs=frozenset()) -> set[str]:
    """The names in a function that hold the adaptive store or a part of what it has learned: taken from hass.data's
    DATA_ADAPTIVE, from an attribute the store is kept on, or from one such."""
    key = (id(fn), frozenset(attrs))
    if key in _NAMES_SEEN and _NAMES_SEEN[key][0] is fn:
        return set(_NAMES_SEEN[key][1])
    nodes = list(ast.walk(fn))
    names: set[str] = set()
    # Names start only from DATA_ADAPTIVE or an attribute the store is kept on.
    if attrs or any(isinstance(n, ast.Name) and n.id == "DATA_ADAPTIVE" for n in nodes):
        assigns = [n for n in nodes if isinstance(n, ast.Assign)]
        while True:
            more = {t.id for n in assigns if _reaches(n.value, names, attrs)
                    for t in n.targets if isinstance(t, ast.Name)} - names
            if not more:
                break
            names |= more
    _NAMES_SEEN[key] = (fn, frozenset(names))
    return names


_NAMES_SEEN: dict = {}      # (function, attributes) -> (the function, its store names): the walk runs once per tree


def _store_attrs(tree) -> set[str]:
    """The attributes anywhere in a file the store is kept on (self._ad = hass.data[DOMAIN][DATA_ADAPTIVE]), so that a
    later self._ad.observe(...) in another function is found too."""
    funcs = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    attrs: set[str] = set()
    while True:
        more = {_dotted(t) for f in funcs for n in ast.walk(f) if isinstance(n, ast.Assign)
                and _reaches(n.value, _store_names(f, attrs), attrs)
                for t in n.targets if isinstance(t, ast.Attribute)} - attrs
        if not more:
            return attrs
        attrs |= more


def _learns(node, names, attrs, writers, learners) -> str | None:
    """What a node does to what the store has learned, or None: a call of one of the store's writers on it, a call of a
    coordinator function that learns (learners), or a write straight into its data: an assignment, an augmented
    assignment or a del into it, or a container's in-place change of a part of it (ad.data["x"][room] = ...,
    ad.data.setdefault(...)). Putting one of the store's own fields back whole (ad.data = ..., a reset or a restore)
    is no learning: it adds nothing any room shown was heard to have, it empties or puts back."""
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Attribute) and f.attr in writers and _reaches(f.value, names, attrs):
            return f.attr
        if isinstance(f, ast.Attribute) and f.attr in learners and isinstance(f.value, ast.Name) and f.value.id == "self":
            return f.attr
        if isinstance(f, ast.Name) and f.id in learners:
            return f.id
        if isinstance(f, ast.Attribute) and f.attr in _CHANGES and _reaches(f.value, names, attrs):
            return f"{ast.unparse(f)}(...)"
        return None
    if isinstance(node, ast.Assign):
        targets = [t for t in node.targets
                   if not (isinstance(t, ast.Attribute) and (_dotted(t) in attrs or _reaches(t.value, names, attrs)
                                                             and not isinstance(t.value, ast.Subscript)))]
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        targets = [node.target]
    elif isinstance(node, ast.Delete):
        targets = node.targets
    else:
        return None
    for t in targets:
        if isinstance(t, (ast.Subscript, ast.Attribute)) and _reaches(t, names, attrs):
            return f"{ast.unparse(t)} written"
    return None


# What a learner keeps on the coordinator: a container's in-place changes that add or replace (forgetting, a pop or a
# clear, learns nothing, as putting the store back whole does not).
_FORGETS = frozenset({"pop", "popitem", "popleft", "remove", "discard", "clear", "difference_update",
                      "intersection_update"})
_ADDS = _CHANGES - _FORGETS


def _attr_of(node, aliases, own=False) -> set[str]:
    """The attributes an expression is, or is a part of: X for any.X, any.X[k], any.X.get(k), any.X.setdefault(..)
    (own: self.X only), or a local name taken from one such (aliases)."""
    while True:
        if isinstance(node, ast.Subscript):
            node = node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "setdefault"):
            node = node.func.value
        else:
            break
    if isinstance(node, ast.Name):
        return set(aliases.get(node.id, ()))
    if isinstance(node, ast.Attribute) and (not own or isinstance(node.value, ast.Name) and node.value.id == "self"):
        return {node.attr}
    return set()


def _aliases(fn, keep, own=False) -> dict[str, set[str]]:
    """The local names in a function taken from an attribute in `keep` (None: any; own: of self), as in
    n = x.X.get(k), and what they were taken from."""
    out: dict[str, set[str]] = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign):
            got = {a for a in _attr_of(n.value, {}, own) if keep is None or a in keep}
            for t in n.targets:
                if isinstance(t, ast.Name) and got:
                    out.setdefault(t.id, set()).update(got)
    return out


def _empty(node) -> bool:
    """An empty container: {}, [], set(), deque(maxlen=n), ..."""
    if isinstance(node, ast.Dict):
        return not node.keys
    if isinstance(node, (ast.List, ast.Set, ast.Tuple)):
        return not node.elts
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.args
            and node.func.id in ("dict", "list", "set", "deque", "defaultdict", "OrderedDict"))


def _adds_to(node, aliases, own=False) -> set[str]:
    """The attributes a node adds to or replaces a part of (what is kept in them grows or changes): an assignment or
    augmented assignment into one, or a container's adding change of it (append, update, setdefault, ...). An
    attribute put back whole and empty (self.X = {}) is a reset, not learning; put back whole with anything else is."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _ADDS:
        return _attr_of(node.func.value, aliases, own)
    if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        reset = not isinstance(node, ast.AugAssign) and (node.value is None or _empty(node.value))
        out: set[str] = set()
        for t in targets:
            for e in (t.elts if isinstance(t, ast.Tuple) else [t]):
                if isinstance(e, ast.Subscript):
                    out |= _attr_of(e, aliases, own)
                elif isinstance(e, ast.Attribute) and not (reset and e is t):
                    out |= _attr_of(e, {}, own)
        return out
    return set()


def _reads(fn) -> set[str]:
    """The attributes of self a function reads what is in (not only adds to)."""
    parent = {c: p for p in ast.walk(fn) for c in ast.iter_child_nodes(p)}
    out = set()
    for n in ast.walk(fn):
        if not (isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and _self_attr(n) == n.attr):
            continue
        up = parent.get(n)
        if isinstance(up, ast.Attribute) and up.attr in _ADDS - {"setdefault"}:
            continue                                    # self.X.append(...): adds, reads nothing
        if isinstance(up, ast.Subscript) and not isinstance(up.ctx, ast.Load):
            continue                                    # self.X[k] = ...
        out.add(n.attr)
    return out


def _kept(funcs, vote_flow, learners) -> set[str]:
    """What a learner keeps on the coordinator, read from the code: every attribute of it the vote adds to where it
    knows no move is held (the receivers' agreement and reliability, adaptive learning's last look at a device), and
    what a learner function adds to and reads back later (its memory of the device's moves). An event a learner only
    hands on (a word for the report it never reads again) is not kept by it."""
    vote = funcs["_smooth_room"]
    own = _aliases(vote, None, own=True)
    kept = {a for n in ast.walk(vote) if vote_flow.guarded(n) for a in _adds_to(n, own, own=True)}
    for name in learners:
        f = funcs[name]
        kept |= {a for n in ast.walk(f) for a in _adds_to(n, _aliases(f, None, own=True), own=True)} & _reads(f)
    return kept


@functools.lru_cache(maxsize=64)
def _parse(text: str):
    return ast.parse(text)


def _walk(sources: dict[str, str]):
    """Every place in the integration that learns from the room shown: the adaptive store's writers called on the store
    (however it is named or kept where it is used), writes straight into its data, writes into what a learner keeps on
    the coordinator (_kept), wherever they are, and every function of the coordinator that does any of these, found
    again until none is new. From outside the store itself. sources: file name to text, the coordinator's among them.
    Returns (writers, learners, kept, finds, refs): finds (file, function, what, line, guarded); refs, every mention in
    the coordinator of a learner (function, learner, line, guarded). Guarded: in the vote, at a point _Flow says knows
    no move is held.

    Not followed: a store reached through a table of stores rather than by DATA_ADAPTIVE (area_rename's rename,
    ws_common's restore: both an owner's press that renames a room or puts a backup back, never a poll), the store's
    data handed to a function as an argument, and an attribute reached by a name built at run time (getattr)."""
    writers = _store_writers()
    mine = Path(PC.__file__).name
    tree = _parse(sources[mine])
    attrs = _store_attrs(tree)
    funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    stores = {name: _store_names(f, attrs) for name, f in funcs.items()}
    flow = _Flow(funcs["_smooth_room"], _hold_writers(funcs))

    def grow(learners, kept):
        al = {name: _aliases(f, kept) for name, f in funcs.items()}
        while True:
            more = {name for name, f in funcs.items() if name != "_smooth_room" and name not in learners and any(
                _learns(n, stores[name], attrs, writers, learners) or _adds_to(n, al[name]) & kept
                for n in ast.walk(f))}
            if not more:
                return learners
            learners |= more
    kept = _kept(funcs, flow, grow(set(), set()))
    learners = grow(set(), kept)
    finds, refs = [], []
    for name, text in sorted(sources.items()):
        # The store is reached only through hass.data's DATA_ADAPTIVE (_store_names), what a learner keeps only by its
        # attribute's name: a file that names neither cannot reach either.
        if "DATA_ADAPTIVE" not in text and not any(a in text for a in kept):
            continue
        t = tree if name == mine else _parse(text)
        at = attrs if name == mine else _store_attrs(t)
        known = learners if name == mine else set()

        def visit(node, fn, st, al, vote):
            for child in ast.iter_child_nodes(node):
                f, s, a = fn, st, al
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    f, s, a = child.name, _store_names(child, at), _aliases(child, kept)
                inside = vote and not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                guarded = inside and flow.guarded(child)
                what = _learns(child, st, at, writers, set())
                if what:
                    finds.append((name, fn, what, child.lineno, guarded))
                for k in sorted(_adds_to(child, al) & kept):
                    finds.append((name, fn, f"{k} added to", child.lineno, guarded))
                if name == mine:
                    said = (child.attr if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
                            and child.value.id == "self" else child.id if isinstance(child, ast.Name) else None)
                    if said in known:
                        refs.append((fn, said, child.lineno, guarded))
                visit(child, f, s, a, inside or (name == mine and child is funcs["_smooth_room"]))
        visit(t, "", set(), {}, False)
    return writers, learners, kept, finds, refs


def _problems(sources: dict[str, str]) -> list[str]:
    """What breaks the rule in these sources: learning anywhere but the vote; in the vote, learning not asked whether a
    move is held back; a coordinator function that learns mentioned anywhere but the vote (there under the question) or
    another such function; one the vote never reaches under the question."""
    _writers, learners, _kept, finds, refs = _walk(sources)
    mine = Path(PC.__file__).name
    out = []
    for file, fn, what, line, guarded in finds:
        if not (fn == "_smooth_room" or (file == mine and fn in learners)):
            out.append(f"{file}:{line} {fn or 'module'}: {what}, a learner outside the vote")
        elif fn == "_smooth_room" and not guarded:
            out.append(f"{file}:{line} {what} is not asked whether a move is held back")
    for fn, said, line, guarded in refs:
        if fn == said:
            continue
        if fn == "_smooth_room" and not guarded:
            out.append(f"{mine}:{line} {said} is called in the vote without asking whether a move is held back")
        elif fn != "_smooth_room" and fn not in learners:
            out.append(f"{mine}:{line} {fn or 'module'} calls {said}, which learns, outside the vote")
    reached = {said for fn, said, _l, guarded in refs if fn == "_smooth_room" and guarded}
    while True:
        more = {said for fn, said, _l, _g in refs if fn in reached} - reached
        if not more:
            break
        reached |= more
    out += [f"{mine}: {fn} learns and the vote never reaches it under the question" for fn in sorted(learners - reached)]
    return out


@functools.lru_cache(maxsize=1)
def _sources() -> tuple[tuple[str, str], ...]:
    from custom_components.padspan_ha import adaptive_store as AS
    return tuple((p.name, p.read_text(encoding="utf-8")) for p in sorted(_PKG.glob("*.py"))
                 if p.name != Path(AS.__file__).name)


@functools.lru_cache(maxsize=1)
def _learner_calls():
    writers, learners, kept, finds, _refs = _walk(dict(_sources()))
    return writers, learners, kept, finds


def test_everything_that_learns_from_the_room_shown_asks_the_one_place():
    """Found by walking the code, not by name: whatever writes what is later read as a room's readings, a device's
    usual moves or how well a receiver agrees (the adaptive store's writers, a write straight into its data, a write
    into what a learner keeps on the coordinator, and the coordinator's functions that do any of these) is reached
    only from the vote, and there only where the poll has asked _learns_here, after its last hold, and the answer was
    "not held" (_Flow). A learner added anywhere else, before the hold is known, or under a test that does not say
    that, fails here (the planted cases below show it does)."""
    writers, learners, kept, calls = _learner_calls()
    assert {"observe", "record_transition", "record_bounce", "record_floor_transition"} <= writers, writers
    assert "_adaptive_move" in learners
    # The receivers' agreement and reliability, and adaptive learning's memory of a device, are found as kept.
    assert {"_scanner_agree", "_scanner_reliability", "_adaptive_settled", "_adaptive_last_vec"} <= kept, kept
    assert {w for _f, _fn, w, _l, _g in calls} >= {"record_floor_transition", "observe",
                                                     "_scanner_reliability added to", "_scanner_agree added to"}
    assert _problems(dict(_sources())) == []


_SHOWN_SET = "        self._confirmed_room[key] = confirmed\n"     # in the vote, after the question, outside it
_TIE_BREAK = "                if _ad_store and _ad_store.maturity() > 0.20:\n"   # adaptive learning's tie-break
_LATE_DOOR = "        if self._move_held.get(key) != \"door\" and _said and confirmed"  # the poll's last hold
_MOVED = "                    if not _vg_block:\n"                            # the vote let the move through
_RETURN = "        return confirmed\n\n    # \u2500\u2500 Position smoothing"      # the vote's end
_STORE = "self.hass.data[DOMAIN][DATA_ADAPTIVE]"
_PLANTED = {
    "a writer called unguarded in the vote":
        ("vote", "        self.hass.data[DOMAIN][DATA_ADAPTIVE].record_bounce(confirmed, 'x')\n"),
    "a write straight into the store's data, unguarded in the vote":
        ("vote", "        _a = self.hass.data.get(DOMAIN, {}).get(DATA_ADAPTIVE)\n"
                 "        _a.data['room_fingerprints'][confirmed] = {}\n"),
    "a part of the data taken out, then changed in place":
        ("vote", "        _fp = self.hass.data[DOMAIN][DATA_ADAPTIVE].data['room_fingerprints']\n"
                 "        _fp.setdefault(confirmed, {})\n"),
    "a coordinator learner called unguarded in the vote":
        ("vote", "        self._adaptive_move(key, confirmed, 0.0, 45.0)\n"),
    "a learner outside the vote":
        ("end", "\ndef _elsewhere(hass, room):\n    hass.data[DOMAIN][DATA_ADAPTIVE].observe(room, {})\n"),
    "a store kept on an attribute, a writer called on it elsewhere":
        ("end", "\nclass _Keeper:\n    def __init__(self, hass):\n        self._ad = hass.data[DOMAIN][DATA_ADAPTIVE]\n\n"
                "    def later(self, room):\n        self._ad.observe(room, {})\n"),
    "a store kept on an attribute, its data written elsewhere":
        ("end", "\nclass _Keeper:\n    def __init__(self, hass):\n        self._ad = hass.data[DOMAIN][DATA_ADAPTIVE]\n\n"
                "    def later(self, room):\n        del self._ad.data['lately'][room]\n"),
    "a coordinator learner called from the poll, not the vote":
        ("end", "\nclass _Poll(PresenceCoordinator):\n    def _teach(self, room):\n"
                "        self.hass.data[DOMAIN][DATA_ADAPTIVE].record_transition(None, room)\n\n"
                "    def poll_more(self):\n        self._teach('Kitchen')\n"),
    "another file's learner":
        ("file", "from .const import DATA_ADAPTIVE, DOMAIN\n\n\ndef learn(hass, room):\n"
                 "    ad = hass.data[DOMAIN][DATA_ADAPTIVE]\n    ad.data['transition_counts'][room] = 1\n"),
    # The review of Dec 25 (C2): each of these had passed.
    "a writer in adaptive learning's tie-break, under its switch but before this poll's hold is known":
        ((_TIE_BREAK, "after"), f"                    {_STORE}.observe(_cur_confirmed, None, {{}}, {{}}, {{}})\n"),
    "a writer under the question the wrong way round":
        ("vote", f"        if not self._learns_here(key):\n            {_STORE}.observe(confirmed, None, {{}}, {{}}, {{}})\n"),
    "a writer under adaptive learning's switch the wrong way round":
        ("vote", f"        if not _adaptive_on:\n            {_STORE}.record_transition('x', confirmed)\n"),
    "the receivers' reliability written outside its block":
        ("vote", "        self._scanner_reliability['x'] = 0.5\n"),
    # Other kinds.
    "a writer under the question asked before the poll's last hold":
        ((_LATE_DOOR, "before"), f"        if self._learns_here(key):\n            {_STORE}.record_floor_transition('g', 'u', 0.0)\n"),
    "a writer where the vote let the move through, before the poll's last hold (the floor change until Dec 25)":
        ((_MOVED, "after"), f"                        {_STORE}.record_floor_transition('g', 'u', 0.0)\n"),
    "adaptive learning's switch turned back on after the question":
        ("vote", "        _adaptive_on = bool(_live_ema)\n"),
    "a learner's memory of a device's moves written unguarded in the vote":
        ("vote", "        self._adaptive_settled[key] = (confirmed, _t_now)\n"),
    "the receivers' agreement added to from another file, through a name taken from it":
        ("file", "def grade(pc, src, agreed):\n    q = pc._scanner_agree.setdefault(src, [])\n    q.append(agreed)\n"),
}


def _planted(where, text) -> dict[str, str]:
    """Today's sources with `text` planted in memory (the files are never changed): in the vote just after the question
    ("vote"), at the coordinator's end ("end"), as another file ("file"), or before or after an anchor."""
    sources = {k: v.replace("\r\n", "\n") for k, v in _sources()}
    mine = Path(PC.__file__).name
    if where == "end":
        sources[mine] += text
    elif where == "file":
        sources["ws_planted.py"] = text
    else:
        anchor, side = (_SHOWN_SET, "before") if where == "vote" else where
        assert sources[mine].count(anchor) == 1, anchor
        sources[mine] = sources[mine].replace(anchor, text + anchor if side == "before" else anchor + text)
    return sources


@pytest.mark.parametrize("case", sorted(_PLANTED))
def test_the_walk_finds_a_planted_learner(case):
    """Each kind of learner the walk is meant to find, planted in today's code, is found; and the code as it is passes
    (the test above). A walk that missed one of these would pass a learner added that way."""
    assert _problems(_planted(*_PLANTED[case])), case


_ACCEPTED = {
    "after an exit on the question's false answer":
        f"        if not self._learns_here(key):\n            return confirmed\n"
        f"        {_STORE}.observe(confirmed, None, {{}}, {{}}, {{}})\n",
    "under a name assigned the question's answer":
        "        _may = self._learns_here(key)\n        if _may and confirmed:\n"
        "            self._scanner_reliability['x'] = 1.0\n",
    "in the else of the question the wrong way round":
        "        if not self._learns_here(key):\n            pass\n        else:\n"
        "            self._adaptive_settled[key] = (confirmed, _t_now)\n",
}


@pytest.mark.parametrize("case", sorted(_ACCEPTED))
def test_the_walk_reads_the_question_s_answer_whichever_way_it_is_written(case):
    """The walk reads the question from the tree, not its text: a learner at the vote's end where the answer is
    "not held", however the code says so, passes."""
    assert _problems(_planted((_RETURN, "before"), _ACCEPTED[case])) == [], case


def test_putting_the_store_back_whole_is_no_learning():
    """A reset or a restore puts one of the store's fields back whole (ws_factory_reset: ada_obj.data = empty); it adds
    nothing a room shown was heard to have, so the walk lets it be, and only that: one key written is a write."""
    sources = dict(_sources())
    sources["ws_planted.py"] = ("from .const import DATA_ADAPTIVE, DOMAIN\n\n\ndef reset(hass):\n"
                                "    ad = hass.data[DOMAIN][DATA_ADAPTIVE]\n    ad.data = {}\n")
    assert _problems(sources) == []
    sources["ws_planted.py"] += "    ad.data['stats'] = {}\n"
    assert _problems(sources)


@pytest.mark.parametrize("name", PC.MOVE_HOLDS)
def test_no_learner_found_in_the_code_runs_while_a_move_is_held(name, monkeypatch):
    """The same learners, from the other side: a store whose every writer found above records its call, and nothing
    recorded on a poll that held the move back, whatever held it. The store is mature and scores the room shown, so
    adaptive learning's tie-break runs as well; it runs where this poll's room is the room shown, so the walk is heard
    in the room shown now and then while the move is held."""
    c, to = _scenario(name, monkeypatch)
    writers, _learners, _kept, _calls = _learner_calls()
    got: list[str] = []
    asked: list[int] = []
    c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = True
    store = SimpleNamespace(maturity=lambda: asked.append(1) or 1.0, score_rooms=lambda *a: {"Kitchen": 1.0},
                            transition_prior=lambda a, b: {},
                            learned_floor_attenuation=lambda *a: None, async_save_periodic=lambda: None,
                            floor_transition_prior=lambda *a: {}, lately=lambda *a: {"bounces": {}, "moves": {}})
    for w in writers:
        setattr(store, w, lambda *a, _w=w, **k: got.append(_w))
    c.hass.data[DOMAIN][DATA_ADAPTIVE] = store
    monkeypatch.setattr(c, "is_identified_object", lambda key: True)
    monkeypatch.setattr(c, "_adaptive_obs_quality_ok", lambda *a: True)
    monkeypatch.setattr(c, "_adaptive_saved", lambda ad: None)
    monkeypatch.setattr(c, "_learned_ok", lambda room: True)
    monkeypatch.setattr(c, "_room_corroborated", lambda room: None)
    w = V._Walk(c)
    for _ in range(40):
        w.poll(V.AT_KITCHEN)
    assert got, "the learners are reached while nothing is held"
    held = tie_breaks = 0
    for n in range(12):
        mark, asks = len(got), len(asked)
        c._adaptive_last_obs.clear()
        w.poll(V.AT_KITCHEN if n % 4 == 3 else WHERE[to])
        if c._move_held.get("dev"):
            held += 1
            tie_breaks += len(asked) > asks
            assert got[mark:] == [], (c._move_held["dev"], got[mark:])
    assert held and tie_breaks, (held, tie_breaks)


@pytest.mark.parametrize("switch,suspended", [(False, False), (True, True), (True, False), (False, True)],
                         ids=["adaptive-off", "databases-suspended", "adaptive-on", "off-and-suspended"])
async def test_health_says_floor_changes_are_not_recorded_while_adaptive_learning_is_off(switch, suspended):
    """Health's "Floor Transition Learning" check is the one reader of the counts. With Adaptive learning off (the
    default) or databases suspended nothing is recorded, so it shows no figure as if it were measured (the counts kept
    from before, or a zero that "learning starts automatically" would explain): it says they are not recorded."""
    from unittest.mock import MagicMock
    from custom_components.padspan_ha import ws_fabric
    ad = SimpleNamespace(data={"floor_transitions": {"f1->f2": {"n": 7}}, "floor_pairs": {}})
    hass = SimpleNamespace(data={DOMAIN: {DATA_ADAPTIVE: ad, DATA_SETTINGS: SimpleNamespace(data={"adaptive_learning_enabled": switch}),
                                          "presence_coordinator": SimpleNamespace(suspended=suspended, data={})}})
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=True)
    await ws_fabric.ws_fabric_health(hass, conn, {"id": 1})
    line = next(c for c in conn.send_result.call_args.args[1]["checks"] if c["name"] == "Floor Transition Learning")
    if switch and not suspended:
        assert line["value"] == "7 observations, 1 pairs" and "7 floor transitions recorded" in line["detail"], line
    else:
        assert "7" not in line["value"] + line["detail"], line
        # The one cause that applies, and only what helps: never "turn on" a switch that is already on.
        assert line["value"] == ("Suspended" if suspended else "Off"), line     # as the other checks write "Off"
        assert ("Adaptive learning is off" in line["detail"]) is (not switch), line
        assert ("Turn Adaptive learning on" in line["detail"] or "Turn it on" in line["detail"]) is (not switch), line
        assert ("databases are suspended" in line["detail"]) is suspended, line
