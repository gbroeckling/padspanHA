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


def test_room_confidence_is_one_rule_that_answers_as_it_always_did():
    """Every path's confidence comes from presence_rules.room_confidence, and it answers as the vote did before
    (v0.38.372): the top room's share, the shown room's share only with Still things stay on or a shut door holding.
    One meaning on every path is the owner's decision, not made here."""
    import re

    from custom_components.padspan_ha import presence_rules as pr

    def before(counts, window, shown, top, still, door):
        if not counts:
            return 0.0
        if (still or door) and shown and top != shown:
            return round(counts.get(shown, 0) / window, 2)
        return round(max(counts.values()) / window, 2)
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
    src = inspect.getsource(PC.PresenceCoordinator._smooth_room)
    made = re.findall(r"\n\s*confidence = (.+)", src)
    assert made and all(m == "0.0" or m.startswith("room_confidence(") for m in made), made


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
    # The same floor change on a poll nothing holds is learned, as it always was.
    c = D._coord(reads=D.OPEN)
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


def _walk(sources: dict[str, str]):
    """Every place in the integration that learns from the room shown: the adaptive store's writers called on the store
    (however it is named or kept where it is used), writes straight into its data, and every function of the
    coordinator that does either, found again until none is new. From outside the store itself. sources: file name to
    text, the coordinator's among them. Returns (writers, learners, finds, refs): finds (file, function, what, line,
    guarded); refs, every mention in the coordinator of a learner (function, learner, line, guarded).

    Not followed: a store reached through a table of stores rather than by DATA_ADAPTIVE (area_rename's rename,
    ws_common's restore: both an owner's press that renames a room or puts a backup back, never a poll), and the
    store's data handed to a function as an argument."""
    writers = _store_writers()
    mine = Path(PC.__file__).name
    tree = ast.parse(sources[mine])
    attrs = _store_attrs(tree)
    funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    stores = {name: _store_names(f, attrs) for name, f in funcs.items()}
    learners: set[str] = set()
    while True:
        more = {name for name, f in funcs.items() if name != "_smooth_room" and name not in learners
                and any(_learns(n, stores[name], attrs, writers, learners) for n in ast.walk(f))}
        if not more:
            break
        learners |= more
    finds, refs = [], []
    for name, text in sorted(sources.items()):
        # The store is reached only through hass.data's DATA_ADAPTIVE (_store_names): a file that never names it
        # cannot reach it.
        if "DATA_ADAPTIVE" not in text:
            continue
        t = tree if name == mine else ast.parse(text)
        at = attrs if name == mine else _store_attrs(t)
        known = learners if name == mine else set()

        def visit(node, stack, fn, st):
            for child in ast.iter_child_nodes(node):
                f, s = fn, st
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    f, s = child.name, _store_names(child, at)
                what = _learns(child, st, at, writers, set())
                if what:
                    finds.append((name, fn, what, child.lineno, _guarded(stack + [node])))
                if name == mine:
                    said = (child.attr if isinstance(child, ast.Attribute) and isinstance(child.value, ast.Name)
                            and child.value.id == "self" else child.id if isinstance(child, ast.Name) else None)
                    if said in known:
                        refs.append((fn, said, child.lineno, _guarded(stack + [node])))
                visit(child, stack + [node], f, s)
        visit(t, [], "", set())
    return writers, learners, finds, refs


def _problems(sources: dict[str, str]) -> list[str]:
    """What breaks the rule in these sources: learning anywhere but the vote; in the vote, learning not asked whether a
    move is held back; a coordinator function that learns mentioned anywhere but the vote (there under the question) or
    another such function; one the vote never reaches under the question."""
    _writers, learners, finds, refs = _walk(sources)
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
    writers, learners, finds, _refs = _walk(dict(_sources()))
    return writers, learners, finds


def test_everything_that_learns_from_the_room_shown_asks_the_one_place():
    """Found by walking the code, not by name: whatever writes what is later read as a room's readings or a device's
    usual moves (the adaptive store's writers, a write straight into its data, and the coordinator's functions that do
    either) is reached only from the vote, and there only under a test that says no move is held back (_learns_here,
    or adaptive learning's switch, which _learns_here turns off). A learner added anywhere else, or unguarded, fails
    here (the planted cases below show it does)."""
    writers, learners, calls = _learner_calls()
    assert {"observe", "record_transition", "record_bounce", "record_floor_transition"} <= writers, writers
    assert "_adaptive_move" in learners
    assert calls
    assert _problems(dict(_sources())) == []
    src = inspect.getsource(PC.PresenceCoordinator._smooth_room).replace("\r\n", "\n")
    assert "or not self._learns_here(key):\n            _adaptive_on = False" in src
    # The receivers' reliability is graded under the same question.
    tree = ast.parse(textwrap.dedent(inspect.getsource(PC.PresenceCoordinator._smooth_room)))
    graded = [n for n in ast.walk(tree) if isinstance(n, ast.If) and "_scanner_agree" in ast.unparse(n)
              and "_learns_here(" in ast.unparse(n.test)]
    assert graded


_SHOWN_SET = "        self._confirmed_room[key] = confirmed\n"     # in the vote, after the question, outside it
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
}


@pytest.mark.parametrize("case", sorted(_PLANTED))
def test_the_walk_finds_a_planted_learner(case):
    """Each kind of learner the walk is meant to find, planted in today's code, is found; and the code as it is passes
    (the test above). A walk that missed one of these would pass a learner added that way."""
    where, text = _PLANTED[case]
    sources = {k: v.replace("\r\n", "\n") for k, v in _sources()}
    mine = Path(PC.__file__).name
    if where == "vote":
        assert sources[mine].count(_SHOWN_SET) == 1
        sources[mine] = sources[mine].replace(_SHOWN_SET, text + _SHOWN_SET)
    elif where == "end":
        sources[mine] += text
    else:
        sources["ws_planted.py"] = text
    assert _problems(sources), case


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
