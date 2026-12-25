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
import textwrap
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
            # The confidence as it always was: the shown room's share where Still things stay is on or a shut door
            # holds, the vote's top room's share on the other paths (presence_rules.room_confidence).
            share = "Kitchen" if name in ("stay_put", "door") else max(set(votes), key=votes.count)
            assert c._room_confidence["dev"] == round(votes.count(share) / 4, 2), (name, votes)
    assert name in holds, holds


def test_the_vote_s_own_gate_keeps_the_confidence_it_always_had(monkeypatch):
    """The vote's own gate is in every house: what room_confidence reads while it holds a move is as before (the top
    room's share of the window), only learning stops."""
    c, to = _scenario("velocity", monkeypatch)
    w = V._Walk(c)
    for _ in range(40):
        w.poll(V.AT_KITCHEN)
    seen = []
    for _ in range(6):
        w.poll(WHERE[to])
        if c._move_held.get("dev") == "velocity":
            votes = list(c._room_votes["dev"])
            seen.append(c._room_confidence["dev"] == round(max(votes.count(r) for r in set(votes)) / 4, 2))
    assert seen and all(seen)


def test_room_confidence_is_one_rule_that_answers_as_it_always_did(monkeypatch):
    """Every path's confidence comes from presence_rules.room_confidence, and it answers as the vote did before
    (v0.38.372): the top room's share, the shown room's share only with Still things stay on or a shut door holding.
    Its one switch, CONFIDENCE_SHOWN_ROOM_EVERYWHERE (the owner's decision, off), makes it the shown room's share on
    every path."""
    import re

    from custom_components.padspan_ha import presence_rules as pr

    def before(counts, window, shown, top, still, door):
        if not counts:
            return 0.0
        if (still or door) and shown and top != shown:
            return round(counts.get(shown, 0) / window, 2)
        return round(max(counts.values()) / window, 2)
    assert pr.CONFIDENCE_SHOWN_ROOM_EVERYWHERE is False
    rnd = random.Random(372)
    rooms = ["Kitchen", "Pantry", "Hall"]
    for _ in range(5000):
        window = rnd.randint(1, 12)
        votes = [rnd.choice(rooms) for _v in range(rnd.randint(0, window))]
        counts = {r: votes.count(r) for r in set(votes)}
        shown, top = rnd.choice(rooms + [None]), rnd.choice(rooms)
        still, door = rnd.random() < 0.3, rnd.random() < 0.3
        assert pr.room_confidence(counts, window, shown, top, still_on=still, door_held=door) == \
            before(counts, window, shown, top, still, door)
        if counts and shown and top != shown:
            monkeypatch.setattr(pr, "CONFIDENCE_SHOWN_ROOM_EVERYWHERE", True)
            assert pr.room_confidence(counts, window, shown, top) == round(counts.get(shown, 0) / window, 2)
            monkeypatch.setattr(pr, "CONFIDENCE_SHOWN_ROOM_EVERYWHERE", False)
    src = inspect.getsource(PC.PresenceCoordinator._smooth_room)
    made = re.findall(r"\n\s*confidence = (.+)", src)
    assert made and all(m == "0.0" or m.startswith("room_confidence(") for m in made), made


def test_a_choice_names_the_hold_over_the_vote_s_own_gate():
    c = V._coord(on=False)
    c._hold_move("k", "velocity")
    c._hold_move("k", "door")
    c._hold_move("k", "stairs")
    assert c._move_held["k"] == "door" and not c._learns_here("k") and c._learns_here("other")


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


def _guarded(stack) -> bool:
    """A learner's call is asked inside a test that says nothing is held: _learns_here itself, adaptive learning's
    switch (which _learns_here turns off for the poll), or the vote's own "not held back" (a move that went through)."""
    for node in stack:
        if isinstance(node, ast.If):
            test = ast.unparse(node.test)
            if "_learns_here(" in test or "_adaptive_on" in test or test == "not _vg_block":
                return True
    return False


def _store_names(fn) -> set[str]:
    """The names in a function that hold the adaptive store: taken from hass.data's DATA_ADAPTIVE, or from one such."""
    names: set[str] = set()
    while True:
        more = {t.id for n in ast.walk(fn) if isinstance(n, ast.Assign)
                and ("DATA_ADAPTIVE" in ast.unparse(n.value) or _rooted(n.value, names))
                for t in n.targets if isinstance(t, ast.Name)} - names
        if not more:
            return names
        names |= more


@functools.lru_cache(maxsize=1)
def _learner_calls():
    """Every call in the integration of something that learns from the room shown: the adaptive store's writers (on the
    store, however it is named where it is used), and every function of the coordinator that calls one, found again
    until none is new. From outside the store itself. (file, function, what, line, guarded)."""
    from custom_components.padspan_ha import adaptive_store as AS
    writers = _store_writers()
    mine = Path(PC.__file__).name

    def learning(call, stores, learners) -> bool:
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)):
            return False
        on = call.func.value
        if call.func.attr in writers and ("DATA_ADAPTIVE" in ast.unparse(on) or _rooted(on, stores)):
            return True
        return call.func.attr in learners and isinstance(on, ast.Name) and on.id == "self"

    tree = ast.parse(Path(PC.__file__).read_text(encoding="utf-8"))
    funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    stores = {name: _store_names(f) for name, f in funcs.items()}
    learners: set[str] = set()
    while True:
        more = {name for name, f in funcs.items() if name != "_smooth_room" and name not in learners
                and any(learning(n, stores[name], learners) for n in ast.walk(f))}
        if not more:
            break
        learners |= more
    out = []
    for path in sorted(_PKG.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        # The store is reached only through hass.data's DATA_ADAPTIVE (_store_names): a file that never names it
        # cannot call it.
        if path.name == Path(AS.__file__).name or "DATA_ADAPTIVE" not in text:
            continue
        t = tree if path.name == mine else ast.parse(text)

        def visit(node, stack, fn, stores):
            for child in ast.iter_child_nodes(node):
                f, st = fn, stores
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    f, st = child.name, _store_names(child)
                if learning(child, st, learners if path.name == mine else set()):
                    out.append((path.name, fn, child.func.attr, child.lineno, _guarded(stack + [node])))
                visit(child, stack + [node], f, st)
        visit(t, [], "", set())
    return writers, learners, out


def test_everything_that_learns_from_the_room_shown_asks_the_one_place():
    """Found by walking the code, not by name: whatever writes what is later read as a room's readings or a device's
    usual moves (the adaptive store's writers, and the coordinator's functions that call them) is called only from the
    vote, and there only under a test that says no move is held back (_learns_here, or adaptive learning's switch,
    which _learns_here turns off). A learner added anywhere else, or unguarded, fails here."""
    writers, learners, calls = _learner_calls()
    assert {"observe", "record_transition", "record_bounce", "record_floor_transition"} <= writers, writers
    assert "_adaptive_move" in learners
    assert calls
    for file, fn, what, line, guarded in calls:
        inside = fn == "_smooth_room" or (file == Path(PC.__file__).name and fn in learners)
        assert inside, f"{file}:{line} {fn} calls {what}: a learner outside the vote; does it learn from the room shown?"
        if fn == "_smooth_room":
            assert guarded, f"{file}:{line} {what} is not asked whether a move is held back"
    src = inspect.getsource(PC.PresenceCoordinator._smooth_room).replace("\r\n", "\n")
    assert "or not self._learns_here(key):\n            _adaptive_on = False" in src
    # The receivers' reliability is graded under the same question.
    tree = ast.parse(textwrap.dedent(inspect.getsource(PC.PresenceCoordinator._smooth_room)))
    graded = [n for n in ast.walk(tree) if isinstance(n, ast.If) and "_scanner_agree" in ast.unparse(n)
              and "_learns_here(" in ast.unparse(n.test)]
    assert graded


@pytest.mark.parametrize("name", PC.MOVE_HOLDS)
def test_no_learner_found_in_the_code_runs_while_a_move_is_held(name, monkeypatch):
    """The same learners, from the other side: a store whose every writer found above records its call, and nothing
    recorded on a poll that held the move back, whatever held it."""
    c, to = _scenario(name, monkeypatch)
    writers, _learners, _calls = _learner_calls()
    got: list[str] = []
    c.hass.data[DOMAIN][DATA_SETTINGS].data["adaptive_learning_enabled"] = True
    store = SimpleNamespace(maturity=lambda: 0.0, transition_prior=lambda a, b: {}, score_rooms=lambda *a: {},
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
    held = 0
    for _ in range(12):
        mark = len(got)
        c._adaptive_last_obs.clear()
        w.poll(WHERE[to])
        if c._move_held.get("dev"):
            held += 1
            assert got[mark:] == [], (c._move_held["dev"], got[mark:])
    assert held
