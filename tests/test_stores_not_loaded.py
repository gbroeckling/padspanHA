# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A read answered from a store that is not loaded (2026-12-26).

PadSpan loads most of its stores after Home Assistant has started taking websocket calls (__init__._ensure_stores:
the ones after `if critical_only: return`). A read of one of them that answered empty while it loaded was drawn as
nothing stored, and a form drawn from that non-answer could save over what was: the Follow alerts first (0.38.378),
then the device names (object_label_list, whose blank answer offered Who's where's Track for a phone the owner had
named, and Track writes Home Assistant's name over the owner's). The rule is one helper, ws_common.loaded_or_refuse:
the read refuses not_ready while its store is not there.

Held here: each read fixed refuses while its store is missing and answers once it is loaded; and the lasting guard,
which walks every websocket handler and fails when one answers a default (an empty value, or an answer in a branch
of its own) from a store that loads late without the helper, unless it is a read that only shows."""
from __future__ import annotations

import ast
import re
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import ws_objects
from custom_components.padspan_ha.const import DATA_ALERTS, DATA_DEVICE_REGISTRY, DATA_OBJECTS, DOMAIN, NOT_LOADED_MESSAGE

_PKG = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


class _Objects:
    def __init__(self, labels):
        self._labels = labels

    def all(self):
        return dict(self._labels)


def _hass(**stores):
    return NS(data={DOMAIN: dict(stores)})


async def _ask(hass, handler):
    conn = MagicMock()
    conn.user = NS(is_admin=False)
    await handler(hass, conn, {"id": 7})
    return conn


async def test_object_label_list_refuses_while_the_names_are_not_loaded_and_answers_once_they_are():
    named = {"IRK:AA": {"label": "The owner's phone"}}
    hass = _hass()                                                       # a start: the names not loaded yet
    conn = await _ask(hass, ws_objects.ws_object_label_list)
    assert not conn.send_result.called, "no answer at all, so no view draws 'nothing named' from it"
    assert conn.send_error.call_args.args == (7, "not_ready", NOT_LOADED_MESSAGE)
    # The device list loading later (it loads after the names) costs nothing: the names are the answer.
    hass.data[DOMAIN][DATA_OBJECTS] = _Objects(named)
    conn = await _ask(hass, ws_objects.ws_object_label_list)
    assert not conn.send_error.called
    assert conn.send_result.call_args.args[1] == {"labels": named, "registry_labels": {}}
    # Loaded and empty is an answer: a house that has named nothing.
    conn = await _ask(_hass(**{DATA_OBJECTS: _Objects({}), DATA_DEVICE_REGISTRY: None}), ws_objects.ws_object_label_list)
    assert conn.send_result.call_args.args[1]["labels"] == {}


# ── the lasting guard ───────────────────────────────────────────────────────────────────────────────────────────────

def _late_stores() -> set[str]:
    """The stores Home Assistant may be asked about before they are loaded: every DATA_* name in
    __init__._ensure_stores after its critical_only return. Read from the code, so a store added there is held too.
    The critical ones (settings, maps, model and the fabric) are loaded before any command is registered; missing, they
    failed to load, and then their saves refuse too (and with no settings the panel is in Sample mode)."""
    src = (_PKG / "__init__.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_ensure_stores")
    critical, late = ast.get_source_segment(src, fn).split("if critical_only:", 1)
    first = set(re.findall(r"\b(DATA_[A-Z_]+) not in hass\.data\[DOMAIN\]", critical))
    keys = set(re.findall(r"\b(DATA_[A-Z_]+)\b", late)) - first
    assert {"DATA_OBJECTS", "DATA_ALERTS", "DATA_TRACEBACK"} <= keys and "DATA_SETTINGS" not in keys, keys
    return keys


# Stores PadSpan writes by itself, records of what happened (movement, a day's traceback, where a thing was last
# seen, what adaptive learning heard, the recorder's sessions, forensics): no form edits them, so a read that answers
# one of them empty while it loads can lose nothing. Their views show what they hold, or delete one entry by its key.
_RECORDS = {"DATA_MOVEMENT", "DATA_TRACEBACK", "DATA_LOST_AND_FOUND", "DATA_ADAPTIVE", "DATA_CAPTURE", "DATA_FORENSICS"}

# Reads of a store a form does edit, whose answer only shows (the survey, PadspanResearch logic-week-20261222
# stores-not-loaded-survey.md): nothing the view sends back is made from it.
_ONLY_SHOWS = {
    "setup_phones",              # Setup's phone step: a tick per phone tracked, asked again on each visit
    "fabric_health",             # Health's counts
    "calibration_health_check",  # Calibration's health card; every Calibration save loads the store itself
    "system_critics",            # Health's advice
}


def _defaults_from_a_missing_store() -> dict[str, set[str]]:
    """Every websocket handler that answers something of its own while a late store is missing: {command: stores}.
    The shapes: `v = <...>.get(STORE)` (or a helper of the module that returns that), then `... if v else <default>`,
    or `if not v` / `if v is None` with a send_result in it, or `if v:` with one in its else."""
    late = _late_stores()

    def store_of(node):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                and node.args and isinstance(node.args[0], ast.Name) and node.args[0].id in late):
            return node.args[0].id
        return None

    found: dict[str, set[str]] = {}
    for path in sorted(_PKG.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        helpers = {f.name: store_of(r.value) for f in tree.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                   for r in ast.walk(f) if isinstance(r, ast.Return) and store_of(r.value)}
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            cmd = next((m.group(1) for d in fn.decorator_list
                        for m in [re.search(r'"type":\s*"padspan_ha/([a-z0-9_]+)"', ast.get_source_segment(src, d) or "")]
                        if m), None)
            if cmd is None:
                continue
            names = {}
            for a in ast.walk(fn):
                if isinstance(a, ast.Assign) and len(a.targets) == 1 and isinstance(a.targets[0], ast.Name):
                    v = a.value
                    key = store_of(v) or (isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and helpers.get(v.func.id))
                    if key:
                        names[a.targets[0].id] = key

            def named(test):
                inner = test.operand if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not) else test
                if isinstance(inner, ast.Compare):
                    inner = inner.left
                parts = inner.values if isinstance(inner, ast.BoolOp) else [inner]
                return {names[p.id] for p in parts if isinstance(p, ast.Name) and p.id in names}

            hits: set[str] = set()
            for a in ast.walk(fn):
                if isinstance(a, ast.IfExp):
                    hits |= named(a.test)
                elif isinstance(a, ast.If) and named(a.test):
                    t = a.test
                    present = isinstance(t, ast.Name) or isinstance(t, ast.BoolOp) or (
                        isinstance(t, ast.Compare) and isinstance(t.ops[0], (ast.IsNot, ast.NotEq)))
                    when_missing = a.orelse if present else a.body
                    if any(isinstance(c, ast.Attribute) and c.attr == "send_result" for b in when_missing for c in ast.walk(b)):
                        hits |= named(a.test)
            if hits:
                found[cmd] = hits
    return found


def test_no_read_answers_a_default_from_a_store_that_loads_late():
    found = _defaults_from_a_missing_store()
    assert "movement_history_get" in found and "lost_and_found_get" in found, "the walk finds the shapes it looks for"
    wrong = {cmd: sorted(keys) for cmd, keys in found.items() if keys - _RECORDS and cmd not in _ONLY_SHOWS}
    assert wrong == {}, ("these answer a default while their store loads: refuse with ws_common.loaded_or_refuse "
                         "(and let the view say it is reading), or, if the view only shows, say so in _ONLY_SHOWS")
    stale = _ONLY_SHOWS - set(found)
    assert not stale, f"no longer answer a default; take them out of _ONLY_SHOWS: {sorted(stale)}"


def test_the_refusal_is_the_one_helper():
    """loaded_or_refuse is the one place, by what the server knows of the store (store_state): not_ready while it is
    loading (NOT_LOADED_MESSAGE, the words follow_alert_get's refusal gave), not_loaded once its load ended without it
    (LOAD_FAILED_MESSAGE: true then, and it says what to do); and every read and change of a store that loads late refuses through it (no second helper,
    no refusal of its own)."""
    from custom_components.padspan_ha.const import LOAD_FAILED_MESSAGE
    from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER, STORES_NOT_LOADED, loaded_or_refuse
    words = {"not_ready": NOT_LOADED_MESSAGE, "not_loaded": LOAD_FAILED_MESSAGE}
    assert "hasn't finished" not in LOAD_FAILED_MESSAGE and "Restart Home Assistant" in LOAD_FAILED_MESSAGE
    # Failed only by the start's mark of its load; missing once the start's loading is over, unmarked, is not known.
    for marks, code in (({}, "not_ready"), ({STORES_NOT_LOADED: {DATA_ALERTS}}, "not_ready"),
                        ({STORES_NOT_LOADED: {DATA_OBJECTS}}, "not_loaded"), ({STORE_LOADING_OVER: True}, "not_ready"),
                        ({STORES_NOT_LOADED: {DATA_OBJECTS}, STORE_LOADING_OVER: True}, "not_loaded")):
        conn = MagicMock()
        assert loaded_or_refuse(_hass(**marks), conn, {"id": 3}, DATA_OBJECTS) is None
        conn.send_error.assert_called_once_with(3, code, words[code])
    conn = MagicMock()
    store = _Objects({})
    assert loaded_or_refuse(_hass(**{DATA_OBJECTS: store, STORE_LOADING_OVER: True}), conn, {"id": 3}, DATA_OBJECTS) is store
    assert not conn.send_error.called
    src = (_PKG / "ws_objects.py").read_text(encoding="utf-8")
    body = src.split("async def ws_object_label_list", 1)[1].split("\n@", 1)[0]
    assert "loaded_or_refuse(hass, connection, msg, DATA_OBJECTS)" in body
    # One helper of the name, in ws_common; the alerts' read, Save, Delete and Send Test call it.
    defs = [p.name for p in _PKG.glob("*.py") if re.search(r"^def loaded_or_refuse\(", p.read_text(encoding="utf-8"), re.M)]
    assert defs == ["ws_common.py"], defs
    follow = (_PKG / "ws_follow.py").read_text(encoding="utf-8")
    held = _alert_commands_refusing_otherwise(follow)
    assert held["wrong"] == {}, held["wrong"]
    assert {"ws_follow_alert_get", "ws_follow_alert_save", "ws_follow_alert_delete", "ws_follow_alert_alarms_remove",
            "ws_alert_places_save_now"} <= held["readers"], "the walk finds the commands that read the alerts"
    assert "ws_area_delete" not in held["readers"] and "ws_room_tags" not in held["readers"]
    assert "loaded_or_refuse(hass, connection, msg, DATA_ALERTS)" in (_PKG / "ws_notify.py").read_text(encoding="utf-8")


def _alert_commands_refusing_otherwise(src: str) -> dict:
    """Every websocket command in `src` that reads or changes the alerts: one that names DATA_ALERTS, calls something
    imported from alert_recipients, or draws an alert (_as_shown). Each must ask loaded_or_refuse(hass, connection,
    msg, DATA_ALERTS) and return on None before any of those, and none may refuse another way (store_refusal, or a
    not_ready / not_loaded code of its own). {"readers": their names, "wrong": {name: why}}."""
    readers, wrong = set(), {}
    for fn in ast.walk(ast.parse(src)):
        if not isinstance(fn, ast.AsyncFunctionDef) or not any(
                "websocket_command" in ast.dump(d) for d in fn.decorator_list):
            continue
        from_ar = {a.asname or a.name for n in ast.walk(fn) if isinstance(n, ast.ImportFrom)
                   and (n.module or "").endswith("alert_recipients") for a in n.names}
        refusals, reads, why = [], [], []
        for n in ast.walk(fn):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", getattr(n.func, "attr", ""))
            if name == "loaded_or_refuse" and any(getattr(a, "id", "") == "DATA_ALERTS" for a in n.args):
                refusals.append(n)
            elif name in from_ar or name == "_as_shown":
                reads.append(n.lineno)
            elif name == "store_refusal" or (name == "send_error" and any(
                    isinstance(a, ast.Constant) and a.value in ("not_ready", "not_loaded") for a in n.args)):
                why.append(f"refuses another way at line {n.lineno}")
        # DATA_ALERTS anywhere but as the refusal's own argument is a read of the store.
        args = {id(a) for r in refusals for a in r.args}
        reads += [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == "DATA_ALERTS" and id(n) not in args]
        refusal_at = min((r.lineno for r in refusals), default=None)
        first_read = min(reads, default=None)
        if first_read is None and refusal_at is None:
            continue
        readers.add(fn.name)
        # Each refusal stops the command: it is tested in an `if ... is None` that returns, or its result is.
        stops = []
        for st in ast.walk(fn):
            if isinstance(st, ast.If) and isinstance(st.body[-1], ast.Return) and "Is()" in ast.dump(st.test):
                stops += [id(c) for c in ast.walk(st.test) if isinstance(c, ast.Call)]
                named = {c.id for c in ast.walk(st.test) if isinstance(c, ast.Name)}
                stops += [id(a.value) for a in ast.walk(fn) if isinstance(a, ast.Assign) and isinstance(a.value, ast.Call)
                          and {getattr(t, "id", "") for t in a.targets} & named]
        if any(id(r) not in stops for r in refusals):
            why.append("goes on after loaded_or_refuse refused")
        if refusal_at is None:
            why.append("reads the alerts without loaded_or_refuse")
        elif first_read is not None and first_read < refusal_at:
            why.append(f"reads the alerts at line {first_read}, before loaded_or_refuse at line {refusal_at}")
        if why:
            wrong[fn.name] = why
    return {"readers": readers, "wrong": wrong}


_NEW_COMMAND = '''
@websocket_api.websocket_command({"type": "padspan_ha/x"})
@websocket_api.async_response
async def ws_x(hass, connection, msg):
    %s
    connection.send_result(msg["id"], {})
'''


@pytest.mark.parametrize("body,ok", [
    ("store = hass.data[DOMAIN].get(DATA_ALERTS)", False),
    ("from .alert_recipients import notices_view\n    notices_view(hass)", False),
    ("from .alert_recipients import notices_view as nv\n    nv(hass)", False),
    ("x = _as_shown(hass, 'a', {})", False),
    ("connection.send_error(msg['id'], 'not_ready', 'wait')\n    return\n    hass.data[DOMAIN][DATA_ALERTS]", False),
    ("s = hass.data[DOMAIN].get(DATA_ALERTS)\n    s = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)", False),
    ("s = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)\n    if s is None:\n        return\n    "
     "from .alert_recipients import notices_view\n    notices_view(hass)", True),
    ("s = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)\n    "
     "from .alert_recipients import notices_view\n    notices_view(hass)", False),
    ("x = 1", True),
], ids=["reads-the-store", "calls-alert-recipients", "calls-it-renamed", "draws-an-alert", "refuses-its-own-way",
        "reads-before-the-refusal", "refuses-first", "goes-on-after-the-refusal", "reads-nothing"])
def test_a_new_alert_command_is_held_by_the_rule_with_no_number_to_edit(body, ok):
    """The rule above, on a command added to ws_follow.py: one that reads the alerts without the one refusal first, or
    refuses its own way, is named; one that refuses first, or reads nothing of them, is not."""
    src = (_PKG / "ws_follow.py").read_text(encoding="utf-8") + _NEW_COMMAND % body
    got = _alert_commands_refusing_otherwise(src)
    assert ("ws_x" not in got["wrong"]) is ok, got["wrong"].get("ws_x")


# ── what the start knows of each store's load ───────────────────────────────────────────────────────────────────────

class _Fails:
    def __init__(self, hass):
        pass

    async def async_load(self):
        raise OSError("could not read the file")


class _Loads(_Fails):
    data: dict = {}
    entries: list = []

    async def async_load(self):
        return None

    def all(self):
        return {}

    def device_count(self):
        return 0


# A store the start loads at each of its tiers: the objects (alone, first), the device list (after them), the alerts
# (with the others). Their classes as __init__ names them.
_TIERS = {"DATA_OBJECTS": "ObjectStore", "DATA_DEVICE_REGISTRY": "DeviceRegistry", "DATA_ALERTS": "AlertStore"}


@pytest.mark.parametrize("key", sorted(_TIERS), ids=sorted(_TIERS))
def test_every_store_s_load_is_marked_as_it_ends_and_only_its_own(monkeypatch, key):
    """A store whose load raised is failed from that moment (a read of it says not_loaded), not once the slower stores
    are in; a store that loaded is loaded; one not got to yet is loading; and the end of the start's loading marks no
    store: only a load that raised is failed (__init__._ensure_stores, _ensure_deferred_stores)."""
    import asyncio
    import custom_components.padspan_ha as pkg
    from custom_components.padspan_ha import const as C
    from custom_components.padspan_ha.ws_common import store_state
    others = [k for k in _TIERS if k != key]
    monkeypatch.setattr(pkg, _TIERS[key], _Fails)
    for k in others:
        monkeypatch.setattr(pkg, _TIERS[k], _Loads)
    from custom_components.padspan_ha import traceback_store
    from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER
    seen = []

    class _Slower:                                    # a deferred store whose load ends after the others'
        frames: list = []

        def __init__(self, hass):
            pass

        async def async_load(self):
            for _ in range(5):
                await asyncio.sleep(0)
            seen.append((store_state(hass, getattr(C, key)), hass.data[DOMAIN].get(STORE_LOADING_OVER)))
    monkeypatch.setattr(traceback_store, "TracebackStore", _Slower)
    hass = MagicMock()
    hass.data = {DOMAIN: {getattr(C, k): MagicMock() for k in (
        "DATA_SETTINGS", "DATA_MAPS", "DATA_MODEL", "DATA_MOVEMENT", "DATA_LOST_AND_FOUND", "DATA_FORENSICS",
        "DATA_CAPTURE", "DATA_ADAPTIVE", "DATA_CALIBRATION", "DATA_TAG_INTEGRATION", "DATA_WLED_LOOKS")}}
    hass.data[DOMAIN]["vacuum_import"] = MagicMock()
    assert {store_state(hass, getattr(C, k)) for k in _TIERS} == {"loading"}
    asyncio.run(pkg._ensure_deferred_stores(hass))
    # Read while the start is still loading another store: failed already, by its own mark, not by the start's end.
    assert seen == [("failed", None)], seen
    assert store_state(hass, getattr(C, key)) == "failed"
    for k in others:
        assert store_state(hass, getattr(C, k)) == "loaded", k
    assert store_state(hass, C.DATA_SETTINGS) == "loaded"
    # A store not got to is loading; one that loaded and was taken out once the loading is over is not failed either:
    # nothing marked it.
    fresh = MagicMock()
    fresh.data = {DOMAIN: {}}
    assert store_state(fresh, C.DATA_TRACEBACK) == "loading"
    assert hass.data[DOMAIN].get(STORE_LOADING_OVER) is True
    for k in others:
        hass.data[DOMAIN].pop(getattr(C, k))
        assert store_state(hass, getattr(C, k)) == "loading", k
    assert store_state(hass, getattr(C, key)) == "failed"


def test_the_start_s_list_of_stores_is_every_store_it_loads():
    """__init__._START_STORES (what the end of the start's loading marks failed when missing) holds every store
    _ensure_stores loads: each (KEY, _init_...) pair it queues, by the key's value."""
    import inspect
    import custom_components.padspan_ha as pkg
    from custom_components.padspan_ha import const as C
    tree = ast.parse(inspect.getsource(pkg._ensure_stores).lstrip())
    queued = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Tuple) and len(node.elts) == 2 and isinstance(node.elts[1], ast.Name) \
                and node.elts[1].id.startswith("_init_"):
            k = node.elts[0]
            queued.add(getattr(C, k.id) if isinstance(k, ast.Name) else k.value)
    assert len(queued) >= 15 and queued == set(pkg._START_STORES), queued ^ set(pkg._START_STORES)


@pytest.mark.parametrize("how", ["the-start-raised", "one-load-raised", "all-loaded-then-one-taken-out"])
def test_the_end_of_the_start_marks_only_what_its_loading_ended_without(monkeypatch, how):
    """When the start's loading ends, each store it loads that is missing then is failed (its load raised, or the start
    raised before it ended: nothing waits for it for ever); a store taken out of hass.data after that reads not known
    yet, never failed."""
    import asyncio
    import custom_components.padspan_ha as pkg
    from custom_components.padspan_ha.ws_common import store_state
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    if how == "the-start-raised":
        async def fails(hass, critical_only=False):
            raise OSError("could not read")
        monkeypatch.setattr(pkg, "_ensure_stores", fails)
    else:
        async def loads(hass, critical_only=False):
            for k in pkg._START_STORES:
                if not (how == "one-load-raised" and k == DATA_ALERTS):
                    hass.data[DOMAIN][k] = MagicMock()
            if how == "one-load-raised":
                from custom_components.padspan_ha.ws_common import STORES_NOT_LOADED
                hass.data[DOMAIN].setdefault(STORES_NOT_LOADED, set()).add(DATA_ALERTS)
        monkeypatch.setattr(pkg, "_ensure_stores", loads)
    asyncio.run(pkg._ensure_deferred_stores(hass))
    states = {k: store_state(hass, k) for k in pkg._START_STORES}
    if how == "the-start-raised":
        assert set(states.values()) == {"failed"}, states
    elif how == "one-load-raised":
        assert states[DATA_ALERTS] == "failed" and {v for k, v in states.items() if k != DATA_ALERTS} == {"loaded"}
    else:
        assert set(states.values()) == {"loaded"}
        hass.data[DOMAIN].pop(DATA_ALERTS)
        assert store_state(hass, DATA_ALERTS) == "loading", "taken out after the start: not known yet"


def test_each_refusal_code_for_a_missing_store_has_one_meaning():
    """not_loaded means one thing everywhere: the store failed to load at this start (restart Home Assistant; the
    panel's ui_error.refusedRead draws it as failing, with no retry promised). not_ready means it is still loading.
    Both come with their words from one place, ws_common.store_refusal, by what the server knows of the store: no
    refusal names either code itself (the scan and stair cards sent not_loaded with "still loading" words, while
    their stores, loaded before any call, can only be missing when their load failed)."""
    offenders = []
    for path in sorted(_PKG.glob("*.py")):
        if path.name == "ws_common.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            args = node.args
            for i, a in enumerate(args):
                if not isinstance(a, ast.Constant):
                    continue
                nxt = args[i + 1] if i + 1 < len(args) else None
                if a.value == "not_loaded" or (a.value == "not_ready" and isinstance(nxt, ast.Name)
                                               and nxt.id == "NOT_LOADED_MESSAGE"):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == [], offenders


@pytest.mark.parametrize("state", ["loading", "failed"], ids=["loading", "failed"])
def test_the_scan_and_stair_cards_refuse_by_the_one_rule(state):
    """A scan card's read with the plans' store missing: not_ready while PadSpan loads it, not_loaded with the words
    that say to restart once its load failed: the same code, words and meaning as every other read."""
    import asyncio
    from custom_components.padspan_ha import scan_history, scan_lofts, scan_stairs
    from custom_components.padspan_ha.const import DATA_MAPS, LOAD_FAILED_MESSAGE
    from custom_components.padspan_ha.ws_common import STORES_NOT_LOADED
    marks = {STORES_NOT_LOADED: {DATA_MAPS}} if state == "failed" else {}
    want = ("not_loaded", LOAD_FAILED_MESSAGE) if state == "failed" else ("not_ready", NOT_LOADED_MESSAGE)
    got = []
    for ask in (lambda h: scan_history.history(h), lambda h: scan_stairs.preview(h, "m1"),
                lambda h: scan_lofts.preview(h, "m1")):
        try:
            res = ask(_hass(**marks))
            if asyncio.iscoroutine(res):
                asyncio.run(res)
        except (scan_history.Refused, scan_stairs.Refused, scan_lofts.Refused) as err:
            got.append((err.code, str(err)))
    assert got == [want] * 3, got
