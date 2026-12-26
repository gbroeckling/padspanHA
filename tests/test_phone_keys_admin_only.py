# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A phone's key never reaches someone who is not an administrator (ws_common's phone-key rule, the owner's rule).

Every padspan_ha/* command Home Assistant holds after PadSpan registered its commands (found at run time, from the
registration itself: one added later is called too) is called as a household member who is not an administrator,
with Enhanced security off and on, in a house with made-up random keys in every place a key lives: the saved keys,
the resolver's, the key reader's offers, followed, who carries what, the settings by device, the labels, the device
list, the live snapshot, the coordinator, Lost & Found, the movement log, Traceback and the log. Every answer,
refusal, exception and pushed update is searched for each key in every spelling the code uses and a few it does
not (so a new one shows up here): hex in either case, plain and with separators, in every byte order the resolver
tries, base64 and base32. A command that cannot usefully be called is in CANNOT_CALL with its reason; any other that
cannot be called fails here. An administrator's command gets its own connection and message, untouched.

The keys are made up at each run and never printed: a failure names the command and the spelling, never a key,
and pytest is told not to spell out what a failed assert compared (PYTEST_DONT_REWRITE).
"""

from __future__ import annotations

import asyncio
import base64
import functools
import inspect
import json
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import voluptuous as vol

from custom_components.padspan_ha import websocket as W
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import (
    DATA_DEVICE_REGISTRY, DATA_LOST_AND_FOUND, DATA_MOVEMENT, DATA_OBJECTS, DATA_SETTINGS, DATA_TRACEBACK, DOMAIN,
)
from homeassistant.components import websocket_api
from tests.conftest import background_task, executor_job
from tests.test_enhanced_security import _commands
from tests.test_telemetry import _hass as _telemetry_house

# Made up at each run: 0-4 written in the stores, 5 the resolver's alone, 6 an offer's alone, 7 written as a key in
# the log alone.
KEYS = [os.urandom(16) for _ in range(8)]
K = [k.hex() for k in KEYS]
MAC = "5A:11:22:33:44:55"

# Commands that cannot usefully be called by this walker, each with why. Anything not here is called.
CANNOT_CALL: dict[str, str] = {}


# ── the house ────────────────────────────────────────────────────────────────

class _Traceback:
    """The Traceback store's three reads, holding a phone by its key."""

    async def async_get_frames(self, **kw):
        frames = [{"ts": time.time(), "objects": {f"irk:{K[0]}": {"room": "Kitchen", "x_m": 1.0, "y_m": 1.0}}}]
        return (frames, 1) if kw.get("with_count") else frames

    async def async_get_object_keys(self):
        return [{"key": f"irk:{K[0]}", "label": "Alex's phone"}, {"key": f"ble:IRK:{K[3].upper()}", "label": ""}]

    async def async_get_time_range(self):
        return {"start": time.time() - 60, "end": time.time(), "count": 1}

    async def async_dwell(self, start_ts, end_ts, tz_name):
        return {"objects": {f"irk:{K[0]}": {"label": "Alex's phone"}}, "days": [],
                "dwell": {f"irk:{K[0]}": {"Kitchen": 600}}, "entries": {}, "occupancy": {}}


def _bare(cls, hass, store_attr: str):
    """A store with no file behind it (the suite's Store is a mock that cannot take a mock Home Assistant)."""
    out = cls.__new__(cls)
    out.hass = hass
    setattr(out, store_attr, MagicMock())
    return out


def _real(cls, hass, data, *files):
    """A real store over `data`, with no file behind it."""
    out = cls.__new__(cls)
    out.hass, out.data = hass, data
    for name in files:
        setattr(out, name, MagicMock())
    return out


def _house(on: bool):
    """A house with keys in every place a key lives (KEYS)."""
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DATA_MAPS, DATA_MODEL
    from custom_components.padspan_ha.device_registry import DeviceRegistry
    from custom_components.padspan_ha.fabric_store import FabricStore
    from custom_components.padspan_ha.model_store import DEFAULT_DATA, ModelStore
    from custom_components.padspan_ha.random_forest import RandomForestLocator
    from tests.conftest import maps_store_with
    from custom_components.padspan_ha.lost_and_found_store import LostAndFoundStore
    from custom_components.padspan_ha.movement_store import MovementStore
    from custom_components.padspan_ha.object_store import ObjectStore
    from custom_components.padspan_ha.private_ble_resolver import PrivateBLEResolver, _resolvers
    from custom_components.padspan_ha.ws_key_reader import DATA_KEY_READER
    h = _telemetry_house()
    h.async_create_background_task = background_task
    h.async_add_executor_job = executor_job
    dom = h.data[DOMAIN]
    st = dom[DATA_SETTINGS]
    st.data.update({
        "enhanced_security": on,
        "atlas_3d_enabled": True, "atlas_3d_people": True, "atlas_3d_tags": True,
        "irk_devices": [{"name": "Alex's phone", "irk_hex": K[0]}, {"name": "Sam's phone", "irk_hex": K[1].upper(),
                                                                  "via": "irk_capture"}],
        "followed_addrs": [f"IRK:{K[0].upper()}", f"IRK:{K[2].upper()}", f"BLE:IRK:{K[3].upper()}", MAC],
        "atlas_3d_carries": {"person.alex": [f"irk:{K[0]}"], "person.sam": [f"irk:{K[2]}", f"ble:IRK:{K[3].upper()}"]},
        "device_heights": {f"irk:{K[1]}": "carried"},
        "parked_things": {f"irk:{K[2]}": ""},
        "locate_self_key": f"irk:{K[0]}",
        "key_reader_person_trackers": {f"irk:{K[4]}": "person.alex"},
        "room_tag_map": {"Kitchen": [f"irk:{K[0]}"]},
    })

    async def _set(**kw):                 # as SettingsStore.async_set: a new dict each time
        st.data = {**st.data, **kw}
        return st.data
    st.async_set = _set
    st.get = lambda key, default=None: st.data.get(key, default)
    entries = h.config_entries.async_entries
    h.config_entries.async_entries = lambda domain=None: entries(domain) if domain else []
    fabric = _real(FabricStore, h, {"floors": {}, "scanner_positions_m": {}, "beacon_positions_m": {},
                                    "rf_barriers_m": [], "light_positions_m": {}, "history": [],
                                    **dom[DATA_FABRIC].data}, "_raw_store", "store")
    model = _real(ModelStore, h, {**DEFAULT_DATA, **dom[DATA_MODEL].data}, "_raw_store", "store")
    model.fabric = fabric
    cal = _real(CalibrationStore, h, {"points": [{"room": "Kitchen", "label": "Kitchen door", "map_id": "m1",
                                                  "x_frac": 0.5, "y_frac": 0.5, "scanner_readings": []}], "model": {}}, "_raw_store", "store")
    cal._rf, cal._model = RandomForestLocator(), model
    dom.update({DATA_FABRIC: fabric, DATA_MODEL: model, DATA_CALIBRATION: cal,
                DATA_MAPS: maps_store_with([{"id": "m1", "name": "Ground floor", "floor_id": "main"}])})
    res = PrivateBLEResolver(h)
    res._devices = [{"canonical_id": f"irk:{K[5]}", "name": "Phone from Home Assistant", "irk_bytes": KEYS[5]}]
    res._source_info = [{"name": "Phone from Home Assistant", "source": "private_ble_device", "entry_id": "e5",
                         "via": "", "entity_id": ""}]
    res._loaded_at = time.monotonic() + 1e6
    _resolvers[id(h)] = res
    dom[DATA_KEY_READER] = {"armed_until": time.time() + 600, "readers": {}, "timer": None, "offers": {
        "o1": {"irk": KEYS[6], "name_hint": "Visitor", "matched_count": 0, "verified": False, "at": time.time(),
               "source": "reader"}}}
    objs = _bare(ObjectStore, h, "_store")
    objs._data = {f"IRK:{K[0].upper()}": {"label": "Alex's phone"}, f"IRK:{K[2].upper()}": {"label": "Sam's phone"}}
    dom[DATA_OBJECTS] = objs
    reg = DeviceRegistry(SimpleNamespace(data={}))
    for k in (f"irk:{K[0]}", f"irk:{K[2]}"):
        reg.resolve_or_create(k, persist=True)
    dom[DATA_DEVICE_REGISTRY] = reg
    lf = _bare(LostAndFoundStore, h, "store")
    lf.records = {f"irk:{K[0]}": {"room": "Kitchen", "label": "Alex's phone", "ts": time.time()}}
    dom[DATA_LOST_AND_FOUND] = lf
    mv = _bare(MovementStore, h, "store")
    mv.entries = [{"device": f"irk:{K[0]}", "from": "Hall", "to": "Kitchen", "ts": time.time()}]
    dom[DATA_MOVEMENT] = mv
    dom[DATA_TRACEBACK] = _Traceback()
    phone = {"key": f"irk:{K[0]}", "canonical_id": f"irk:{K[0]}", "kind": "private_ble", "name": f"irk:{K[0]}",
             "private_ble_name": "Alex's phone", "address": MAC, "all_addresses": [MAC], "room": "Kitchen",
             "x_m": 1.0, "y_m": 1.0, "floor_id": "main", "identified": True, "age_s": 1.0,
             "padspan_id": reg.resolve(f"irk:{K[0]}")}
    esp = {"key": f"ble:IRK:{K[3].upper()}", "canonical_id": f"ble:IRK:{K[3].upper()}", "kind": "ble",
           "name": f"ble:IRK:{K[3].upper()}", "room": "Hall", "x_m": 2.0, "y_m": 1.0, "floor_id": "main", "age_s": 2.0}
    snap = dict(dom["snapshot_cache"][1])
    snap["objects"] = {"list": [phone, esp, *snap["objects"]["list"]], "summary": snap["objects"]["summary"]}
    snap["room_tag_map"] = {"Kitchen": [f"irk:{K[0]}"], "Hall": [f"ble:IRK:{K[3].upper()}"]}
    dom["snapshot_cache"] = (time.monotonic() + 1e6, snap)
    dom["presence_coordinator"].data = {f"irk:{K[0]}": {**phone}, f"ble:IRK:{K[3].upper()}": {**esp}}
    # A log line naming one key as a key, held nowhere, and a key the house holds, bare.
    C._ensure_log_handler().records.append({"ts": time.time(), "level": "WARNING", "logger": "private_ble_resolver",
                                            "message": f"No match for irk:{K[7]}; Sam's phone is {K[1]}"})
    C._ensure_log_handler().records.append({"ts": time.time(), "level": "WARNING", "logger": "presence_coordinator",
                                            "message": f"k-NN error for {f'irk:{K[2]}'[:30]}: boom"})
    return h


def _spellings(raw: bytes) -> dict[str, tuple[str, bool]]:
    """name -> (spelling, compared without case)."""
    out: dict[str, tuple[str, bool]] = {}
    swap = raw[8:] + raw[:8]
    for order, b in (("", raw), ("reversed ", raw[::-1]), ("halves swapped ", swap), ("swapped reversed ", swap[::-1])):
        hx = b.hex()
        out[f"{order}hex"] = (hx, True)
        for sep, word in ((":", "colons"), ("-", "dashes"), (" ", "spaces")):
            out[f"{order}hex with {word}"] = (sep.join(hx[i:i + 2] for i in range(0, 32, 2)), True)
        b64, url = base64.b64encode(b).decode(), base64.urlsafe_b64encode(b).decode()
        out[f"{order}base64"] = (b64.rstrip("="), False)
        out[f"{order}base64 url-safe"] = (url.rstrip("="), False)
        out[f"{order}base32"] = (base64.b32encode(b).decode().rstrip("="), True)
    out["its first 26 hex digits"] = (raw.hex()[:26], True)      # a log line's "irk:" and 26 of the 32
    return out


SPELLINGS = [(i, name, s, nocase) for i, raw in enumerate(KEYS) for name, (s, nocase) in _spellings(raw).items()]


def leaks(sent: list[bytes]) -> list[str]:
    """Which key, in which spelling, is in what was sent: names only, never a key."""
    text = b"\n".join(sent).decode("utf-8", "replace")
    low = text.lower()
    return sorted({f"key {i} as {name}" for i, name, s, nocase in SPELLINGS if (s.lower() in low if nocase else s in text)})


# ── Home Assistant's side ────────────────────────────────────────────────────

class _Unauthorized(Exception):
    pass


def _json(value) -> bytes:
    return json.dumps(value, default=repr).encode()


class _ConnectionBody:
    """What Home Assistant's ActiveConnection does with a message, in both its forms below: every message, made by
    send_result, send_event, send_error or async_handle_exception, goes out through self.send_message."""

    __slots__ = ()

    def _send(self, message) -> None:
        self.sent.append(message if isinstance(message, bytes) else
                         message.encode() if isinstance(message, str) else _json(message))

    def context(self, msg):
        return SimpleNamespace(user_id=self.user.id)

    def send_result(self, msg_id, result=None) -> None:
        self.send_message(_json({"id": msg_id, "type": "result", "success": True, "result": result}))

    def send_event(self, msg_id, event=None) -> None:
        self.send_message(_json({"id": msg_id, "type": "event", "event": event}))

    def send_error(self, msg_id, code, message, translation_key=None, translation_domain=None,
                   translation_placeholders=None) -> None:
        self.send_message(_json({"id": msg_id, "type": "result", "success": False, "error": {
            "code": code, "message": message, "translation_placeholders": translation_placeholders}}))

    def async_handle_exception(self, msg, err) -> None:
        from homeassistant.exceptions import HomeAssistantError
        if isinstance(err, _Unauthorized):
            code, text = "unauthorized", "Unauthorized"
        elif isinstance(err, vol.Invalid):
            from voluptuous.humanize import humanize_error
            code, text = "invalid_format", humanize_error(msg, err)
        elif isinstance(err, TimeoutError):
            code, text = "timeout", "Timeout"
        elif isinstance(err, HomeAssistantError):
            code, text = "home_assistant_error", str(err)
        else:
            code, text = "unknown_error", ""
        self.send_message({"id": msg["id"], "type": "result", "success": False,
                           "error": {"code": code, "message": text or "Unknown error"}})


class FakeConnection(_ConnectionBody):
    """Home Assistant's ActiveConnection as 2024.8 to 2026.10 have it: send_message is an attribute (a slot there)
    holding the socket's writer, so anything could replace it."""

    def __init__(self, admin: bool) -> None:
        self.user = SimpleNamespace(is_admin=admin, id="u-member", name="member")
        self.sent: list[bytes] = []
        self.subscriptions: dict = {}
        self.send_message = self._send


class SlottedFakeConnection(_ConnectionBody):
    """Home Assistant's ActiveConnection as 2026.11 and later have it (the owner's 2026.12.2): slotted, its
    send_message a METHOD that hands the message to the _send_message slot, so nothing can replace send_message on the
    instance. The guard did, and every member's answer failed there (2026-12-25)."""

    __slots__ = ("_send_message", "user", "sent", "subscriptions")

    def __init__(self, admin: bool) -> None:
        self.user = SimpleNamespace(is_admin=admin, id="u-member", name="member")
        self.sent = []
        self.subscriptions = {}
        self._send_message = self._send

    def send_message(self, message) -> None:
        self._send_message(message)


_CONNECTION_FORMS = {"ha-2024.8-to-2026.10": FakeConnection, "ha-2026.11-and-later": SlottedFakeConnection}


@pytest.fixture(autouse=True, params=sorted(_CONNECTION_FORMS))
def _connection_form(request, monkeypatch):
    """Every test in this file runs with Home Assistant's connection in both its forms: the 2026.11 and later one
    fails the moment anything replaces a method on the connection."""
    monkeypatch.setitem(globals(), "FakeConnection", _CONNECTION_FORMS[request.param])


def test_the_2026_11_and_later_connection_refuses_a_replaced_send_message_as_home_assistant_does():
    conn = SlottedFakeConnection(admin=False)
    with pytest.raises(AttributeError):
        conn.send_message = lambda message: None


_ADMIN_ONLY = {c for c, (_m, adm, _g) in _commands().items() if adm}


def _as_home_assistant_runs_it(command: str, fn):
    """A handler as Home Assistant runs it: the stubbed suite's async_response and require_admin are no-ops, so
    here they do what Home Assistant's do (a task that answers an exception; Unauthorized before the handler)."""
    run = fn
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        def run(hass, connection, msg):
            async def _go():
                try:
                    await fn(hass, connection, msg)
                except Exception as err:  # noqa: BLE001
                    connection.async_handle_exception(msg, err)
            asyncio.get_running_loop().create_task(_go())
    if command.removeprefix(f"{DOMAIN}/") in _ADMIN_ONLY:
        inner = run

        @functools.wraps(inner)
        def run(hass, connection, msg):  # noqa: F811
            if not connection.user.is_admin:
                raise _Unauthorized
            inner(hass, connection, msg)
    return run


class _MissingHomeAssistant:
    """The suite stubs only the Home Assistant modules most tests import; a registration that imports another
    (homeassistant.const, say) gets a stub of it, which answers any name with a mock, as the suite's own do."""

    def __init__(self) -> None:
        self.made: list[str] = []

    def find_spec(self, name, path=None, target=None):
        import importlib.machinery
        if not name.startswith("homeassistant.") or name in sys.modules:
            return None
        return importlib.machinery.ModuleSpec(name, self, is_package=True)

    def create_module(self, spec):
        import types
        mod = types.ModuleType(spec.name)
        mod.__path__ = []
        mod.__getattr__ = lambda attr: MagicMock()
        self.made.append(spec.name)
        return mod

    def exec_module(self, module) -> None:
        return None


class _FileLess:
    """Home Assistant's Store with no file: what a store made while a command runs reads and writes."""

    def __init__(self, hass, version, key, *args, **kwargs) -> None:
        self.key = key

    async def async_load(self):
        return None

    async def async_save(self, data) -> None:
        return None

    def async_delay_save(self, data_func, delay=0) -> None:
        return None

    async def async_remove(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _home_assistant_modules(monkeypatch):
    finder = _MissingHomeAssistant()
    sys.meta_path.insert(0, finder)
    for name, mod in list(sys.modules.items()):
        if (name.startswith("custom_components.padspan_ha") or name == "homeassistant.helpers.storage") \
                and getattr(mod, "Store", None) is MagicMock:
            monkeypatch.setattr(mod, "Store", _FileLess)
    yield
    sys.meta_path.remove(finder)
    for name in finder.made:
        sys.modules.pop(name, None)


def registered(hass, monkeypatch) -> dict:
    """Every command as Home Assistant holds it once PadSpan registered its commands: {command: (handler, schema)}."""
    table: dict = {}

    def register(_hass, command_or_handler, handler=None, schema=None):
        if handler is None:
            handler, schema = command_or_handler, command_or_handler.ws_schema
            command_or_handler = schema["type"]
            handler = _as_home_assistant_runs_it(command_or_handler, handler)
        table[command_or_handler] = (handler, schema)
    monkeypatch.setattr(websocket_api, "async_register_command", register)
    monkeypatch.setattr(websocket_api, "DOMAIN", "websocket_api", raising=False)
    hass.data["websocket_api"] = table
    W.async_register_websockets(hass)
    return table


# ── a message for each command ───────────────────────────────────────────────

_KEYISH = {"key", "obj_key", "device", "address", "addr", "canonical_id", "follow_add", "follow_remove",
           "followed_addrs", "locate_self_key", "keys", "identity", "object_key"}


def _sample(v, key_text: str):
    if v is bool:
        return True
    if v in (int, float) or getattr(v, "padspan_expects", "") == "number":
        return 1
    if v is str or getattr(v, "padspan_expects", "") == "text":
        return key_text
    if v is list:
        return [key_text]
    if v is dict:
        return {}
    if isinstance(v, vol.In):
        opts = list(v.container)
        return opts[0] if opts else key_text
    if isinstance(v, (vol.Any, vol.All)):
        for one in v.validators:
            if one is not None:
                return _sample(one, key_text)
    if isinstance(v, (vol.Coerce, vol.Range, vol.Clamp)):
        return 1
    if isinstance(v, vol.Length):
        return []
    if isinstance(v, (dict, vol.Schema)):
        return {}
    if isinstance(v, list):
        return [key_text]
    return key_text


def message(command: str, schema, n: int, key_text: str) -> dict:
    msg = {"id": n, "type": command}
    for marker, v in (schema.items() if isinstance(schema, dict) else ()):
        name = str(marker)
        if name == "type":
            continue
        if isinstance(marker, vol.Required) or name in _KEYISH:
            msg[name] = [key_text] if name in ("follow_add", "follow_remove", "followed_addrs", "keys") \
                else key_text if name in _KEYISH else _sample(v, key_text)
    return msg


async def call(hass, handler, conn, msg, timeout: float = 5.0) -> bool:
    """One command run to its end (its tasks too); False when it did not end in time."""
    before = asyncio.all_tasks()
    try:
        handler(hass, conn, msg)
    except Exception as err:  # noqa: BLE001 — Home Assistant answers what escapes a handler (async_handle)
        conn.async_handle_exception(msg, err)
    for _ in range(5):
        new = asyncio.all_tasks() - before - {asyncio.current_task()}
        if not new:
            return True
        _done, pending = await asyncio.wait(new, timeout=timeout)
        if pending:
            for t in pending:
                t.cancel()
            return False
    return True


# ── the walker ───────────────────────────────────────────────────────────────

_PLACES = C._KEY_PLACES


def _keys_outside_their_places(value, place=False, ctx=None, path="") -> list[str]:
    """Where a phone's key stands in what a command was given, outside a place that names a device by its key
    (ws_common._KEY_PLACES and everything inside one): paths only."""
    place = place or ctx in _PLACES
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in (_keys_outside_their_places(k, place, None, f"{path}.<key>")
                                                      + _keys_outside_their_places(v, place, k, f"{path}.{k}"))]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _keys_outside_their_places(v, place, ctx, f"{path}[{i}]")]
    return [path] if isinstance(value, str) and not place and leaks([value.encode()]) else []


async def walk(on: bool, monkeypatch, admin: bool = False) -> tuple[dict, list, list, int]:
    """Every command called once, each in a house of its own (what one changes never hides what another shows):
    ({command: leaks}, hung, silent, how many were called). What a member sends turns into a key only where a
    device is named by its key: a key anywhere else in what the command was given counts as a leak too."""
    given: list = []
    run = C._guarded_run

    def _seen(hass, handler, connection, msg, h):
        given.append(msg)
        run(hass, handler, connection, msg, h)
    monkeypatch.setattr(C, "_guarded_run", _seen)
    table = registered(_house(on), monkeypatch)
    cmds = sorted(c for c in table if c.startswith(f"{DOMAIN}/"))
    assert len(cmds) > 300, "the registration found too few commands to mean anything"
    assert not [c for c in cmds if not getattr(table[c][0], "keys_guarded", False)], "a command outside the guard"
    assert set(CANNOT_CALL) <= {c.removeprefix(f"{DOMAIN}/") for c in cmds}, "CANNOT_CALL names a command no longer there"
    found, hung, silent, n = {}, [], [], 0
    for n, command in enumerate(cmds, 1):
        name = command.removeprefix(f"{DOMAIN}/")
        if name in CANNOT_CALL:
            continue
        hass = _house(on)
        h = await C._hidden_ready(hass)
        C._refresh_keys(hass, h)
        # What a member's screen holds for Alex's phone: its key's stand-in (the settings and the snapshot give it so).
        key_text = "irk:" + C._hide(h, K[0], "hex")
        handler, schema = table[command]
        conn = FakeConnection(admin=admin)
        given.clear()
        if not await call(hass, handler, conn, message(command, schema, n, key_text)):
            hung.append(name)
        if not conn.sent:
            silent.append(name)
        bad = leaks(conn.sent) + [f"given a key at {p}" for m in given for p in _keys_outside_their_places(m)]
        if bad:
            found[name] = bad
    return found, hung, silent, n


@pytest.fixture(autouse=True)
def _forget_the_houses():
    from custom_components.padspan_ha.private_ble_resolver import _resolvers
    held, log = set(_resolvers), C._ensure_log_handler()
    kept, counts = list(log.records), dict(log.counts)
    yield
    for k in set(_resolvers) - held:
        _resolvers.pop(k, None)
    # The log's lines and its warnings' counts as they were: the usage report reads the counts (telemetry), and a
    # walk's commands that fail in a made-up house must not swell another test's report.
    log.records[:] = kept
    log.counts = counts


@pytest.mark.parametrize("on", [False, True], ids=["enhanced security off", "enhanced security on"])
async def test_no_command_gives_a_member_a_phone_key(on, monkeypatch):
    found, hung, silent, _n = await walk(on, monkeypatch)
    assert not found, found
    assert not hung, f"did not end within 5 s (add each to CANNOT_CALL with its reason, or fix it): {hung}"
    assert not silent, f"answered nothing: {silent}"


# The commands that hand a member a key when the rule is taken away: the walker is not blind.
NAMED_WITHOUT_THE_RULE = {"settings_get", "settings_set", "live_snapshot", "movement_history_get", "traceback_objects",
                          "traceback_get", "insights_get", "occupancy_estimate", "logs_get", "device_registry_list",
                          "object_label_list", "parked_things"}


async def test_the_walker_sees_a_key_given_outside_its_place(monkeypatch):
    """With the way back turning stand-ins into keys anywhere (as first built: the review's A1), the walker names
    the commands given a key in a label, a name or a message."""
    monkeypatch.setattr(C, "_KEY_PLACES", frozenset({"label", "name", "message", "text", "service"}) | C._KEY_PLACES)
    monkeypatch.setattr(C, "_KEY_WHOLE_RE", C.re.compile(r"(?is).*"))
    found, _hung, _silent, _n = await walk(False, monkeypatch)
    given = {c for c, bad in found.items() if any(b.startswith("given a key") for b in bad)}
    assert {"object_label_set", "tell_send"} & given, sorted(given)


async def test_the_walker_sees_a_key_once_the_rule_is_taken_away(monkeypatch):
    monkeypatch.setattr(C, "_keys_hidden", lambda h, value: value)       # nothing hidden on the way out
    found, _hung, _silent, _n = await walk(False, monkeypatch)
    assert NAMED_WITHOUT_THE_RULE <= set(found), sorted(NAMED_WITHOUT_THE_RULE - set(found))


# ── an administrator: untouched ──────────────────────────────────────────────

async def test_an_administrators_command_never_meets_the_guard(monkeypatch):
    """For an administrator every command runs with the caller's own connection and message: nothing hides,
    nothing is turned back (keys_guarded's first line), so each answer is exactly what it was."""
    met: list = []
    monkeypatch.setattr(C, "_guarded_run", lambda *a, **k: met.append("run"))
    monkeypatch.setattr(C, "_guarded_later", lambda *a, **k: met.append("later"))
    monkeypatch.setattr(C, "_KeyGuard", lambda *a, **k: met.append("guard"))
    _found, hung, _silent, n = await walk(False, monkeypatch, admin=True)
    assert n > 300 and not met, met


def _answer(conn) -> dict:
    return json.loads(conn.sent[-1])


@pytest.mark.parametrize("command", ["padspan_ha/settings_get", "padspan_ha/live_snapshot"])
async def test_an_administrators_answer_is_byte_for_byte_what_it_was(command, monkeypatch):
    hass = _house(False)
    table = registered(hass, monkeypatch)
    guarded, schema = table[command]
    direct = guarded.__wrapped__
    sent = []
    for handler in (direct, guarded, direct):
        conn = FakeConnection(admin=True)
        assert await call(hass, handler, conn, {"id": 1, "type": command})
        out = _answer(conn)
        if isinstance(out.get("result"), dict):
            out["result"].pop("built_s_ago", None)
            out["result"].pop("build_s", None)
        sent.append(json.dumps(out, sort_keys=True))
    assert sent[0] == sent[1] == sent[2]
    assert leaks([sent[1].encode()]), "an administrator still gets the keys"


# ── what a member sends back ─────────────────────────────────────────────────

async def _ask(hass, table, admin: bool, command: str, **kw) -> dict:
    conn = FakeConnection(admin=admin)
    assert await call(hass, table[f"{DOMAIN}/{command}"][0], conn, {"id": 9, "type": f"{DOMAIN}/{command}", **kw})
    out = _answer(conn)
    assert not leaks(conn.sent) or admin
    return out


def _stored(hass) -> dict:
    return hass.data[DOMAIN][DATA_SETTINGS].data


@pytest.mark.parametrize("on", [False, True], ids=["enhanced security off", "enhanced security on"])
async def test_a_member_saving_what_it_was_given_loses_no_key(on, monkeypatch):
    hass = _house(on)
    table = registered(hass, monkeypatch)
    before = json.loads(json.dumps(_stored(hass)))
    shown = (await _ask(hass, table, False, "settings_get"))["result"]["settings"]
    assert all("hidden-" in f.lower() for f in shown["followed_addrs"]) if on else \
        all("hidden-" in f.lower() for f in shown["followed_addrs"][:3]) and shown["followed_addrs"][3] == MAC
    assert all("irk_hex" not in d for d in shown["irk_devices"])
    # The whole followed list sent back as it was shown: every key is still there, as it was.
    out = await _ask(hass, table, False, "settings_set", followed_addrs=shown["followed_addrs"])
    assert out["success"], out.get("error")
    assert _stored(hass)["followed_addrs"] == before["followed_addrs"], "the followed list changed"
    # One unfollowed and followed again by its stand-in, as Follow sends it (upper case).
    sam = shown["followed_addrs"][1]
    assert (await _ask(hass, table, False, "settings_set", follow_remove=[sam.upper()]))["success"]
    assert _stored(hass)["followed_addrs"] == [f for f in before["followed_addrs"] if f != f"IRK:{K[2].upper()}"], \
        "the unfollow did not take the real key out"
    assert (await _ask(hass, table, False, "settings_set", follow_add=[sam.upper()]))["success"]
    assert f"IRK:{K[2].upper()}" in _stored(hass)["followed_addrs"], "the follow did not put the real key back"
    # A stand-in this house cannot turn back is refused, never kept where the key was.
    held = list(_stored(hass)["followed_addrs"])
    out = await _ask(hass, table, False, "settings_set", followed_addrs=["IRK:hidden-000000000000", *shown["followed_addrs"]])
    assert not out["success"] and out["error"]["code"] == "not_found", out.get("error")
    assert _stored(hass)["followed_addrs"] == held, "a refused save changed the followed list"
    # Who carries what is an administrator's to change: a member's copy is refused, the keys stay.
    out = await _ask(hass, table, False, "settings_set", atlas_3d_carries=shown["atlas_3d_carries"])
    assert not out["success"]
    assert _stored(hass)["atlas_3d_carries"] == before["atlas_3d_carries"], "who carries what changed"
    if not on:
        # A setting by device a member may change while Enhanced security is off: saved by its real key.
        out = await _ask(hass, table, False, "settings_set", device_heights=shown["device_heights"])
        assert out["success"], out.get("error")
        assert _stored(hass)["device_heights"] == before["device_heights"], "a height lost its real key"


async def test_a_page_open_across_a_restart_still_saves_the_keys(monkeypatch):
    hass = _house(False)
    table = registered(hass, monkeypatch)
    shown = (await _ask(hass, table, False, "settings_get"))["result"]["settings"]
    salt = hass.data[DOMAIN][C._DATA_HIDDEN]["salt"]
    hass.data[DOMAIN].pop(C._DATA_HIDDEN)                 # Home Assistant restarted: nothing remembered...

    async def _same_secret(_hass):                        # ...but the same secret, from PadSpan's own store
        return salt
    monkeypatch.setattr(C, "_secret", _same_secret)
    before = list(_stored(hass)["followed_addrs"])
    out = await _ask(hass, table, False, "settings_set", followed_addrs=shown["followed_addrs"])
    assert out["success"], out.get("error")
    assert _stored(hass)["followed_addrs"] == before, "the followed list changed across the restart"


async def test_followed_and_carried_go_by_the_snapshot_not_by_the_keys(monkeypatch):
    """The snapshot's objects say who is followed and who carries them (snapshot_builder.mark_followed_and_carried):
    a member's screen and the iPhone app need no key to know."""
    hass = _house(False)
    table = registered(hass, monkeypatch)
    for slim in (False, True):
        snap = (await _ask(hass, table, False, "live_snapshot", slim=slim))["result"]["snapshot"]
        objs = {o.get("private_ble_name") or o.get("name"): o for o in snap["objects"]["list"]}
        phone = objs["Alex's phone"]
        assert phone["followed"] is True and phone["carried_by"] == ["person.alex"] and phone["padspan_id"]
        esp = next(o for o in snap["objects"]["list"] if o.get("room") == "Hall")
        assert esp["followed"] is True and esp["carried_by"] == ["person.sam"]
        assert all("followed" not in o and "carried_by" not in o for o in snap["objects"]["list"]
                   if o is not phone and o is not esp)


# ── the guard, path by path ──────────────────────────────────────────────────

async def _guarded(handler, hass, admin=False, **kw):
    conn = FakeConnection(admin=admin)
    msg = {"id": 5, "type": "padspan_ha/x", **kw}
    assert await call(hass, C.keys_guarded(_as_home_assistant_runs_it("padspan_ha/x", handler)), conn, msg)
    return conn


async def test_every_way_out_is_hidden():
    """An answer (a key in it as a value, as a dict's key, bare or in base64), a refusal's words, a translation's
    placeholders, an exception's words (Home Assistant's own error, a schema error quoting what was sent, any
    other), and an update pushed later through the same connection."""
    hass = _house(False)
    await C._hidden_ready(hass)
    pushes: list = []

    async def answer(h, conn, msg):
        conn.send_result(msg["id"], {f"irk:{K[0]}": [K[1], base64.b64encode(KEYS[5]).decode(), f"ble:IRK:{K[3].upper()}"],
                                     "offer": KEYS[6][::-1].hex()})

    async def refuse(h, conn, msg):
        conn.send_error(msg["id"], "bad", f"No phone irk:{K[2]} here", translation_placeholders={"key": K[1]})

    async def raise_ha(h, conn, msg):
        from homeassistant.exceptions import HomeAssistantError
        raise HomeAssistantError(f"Key {K[1].upper()} refused")

    async def raise_schema(h, conn, msg):
        raise vol.Invalid("not a phone", path=["key"])

    async def raise_other(h, conn, msg):
        raise ValueError(f"irk:{K[4]}")

    async def subscribe(h, conn, msg):
        conn.subscriptions[msg["id"]] = lambda: None
        pushes.append(lambda: conn.send_message(websocket_api.event_message(msg["id"], {"key": f"irk:{K[0]}"})))
        pushes.append(lambda: conn.send_event(msg["id"], {"keys": [K[5]]}))
        conn.send_result(msg["id"])

    stand_in = "irk:" + C._hide(hass.data[DOMAIN][C._DATA_HIDDEN], K[0], "hex")
    for handler in (answer, refuse, raise_ha, raise_schema, raise_other, subscribe):
        conn = await _guarded(handler, hass, key=stand_in)
        assert conn.sent and not leaks(conn.sent), (handler.__name__, leaks(conn.sent))
    for push in pushes:
        push()
    assert not leaks(conn.sent) and len(conn.sent) == 3, leaks(conn.sent)
    # The schema error quotes what the command was given, the real key the stand-in stood for: hidden as well.
    conn = await _guarded(raise_schema, hass, key=stand_in)
    assert "hidden-" in conn.sent[-1].decode()
    # An administrator's answer is the very one the handler made.
    conn = await _guarded(answer, hass, admin=True)
    assert leaks(conn.sent), "an administrator still gets the keys"


async def test_a_sync_command_and_one_that_raises_before_its_task():
    hass = _house(False)
    await C._hidden_ready(hass)

    def sync_answer(h, conn, msg):
        conn.send_result(msg["id"], {"key": f"irk:{K[0]}"})

    def sync_raise(h, conn, msg):
        raise ValueError(f"irk:{K[0]}")
    for handler in (sync_answer, sync_raise):
        conn = await _guarded(handler, hass)
        assert conn.sent and not leaks(conn.sent), handler.__name__


class _OtherWayConnection(_ConnectionBody):
    """A Home Assistant that may come: send_result writes through the connection's own private sender instead of
    self.send_message. The guard runs Home Assistant's methods with a self that has no such sender."""

    __slots__ = ("_send_message", "user", "sent", "subscriptions")

    def __init__(self) -> None:
        self.user = SimpleNamespace(is_admin=False, id="u-member", name="member")
        self.sent, self.subscriptions = [], {}
        self._send_message = self._send

    def send_message(self, message) -> None:
        self._send_message(message)

    def send_result(self, msg_id, result=None) -> None:
        self._send_message(_json({"id": msg_id, "type": "result", "success": True, "result": result}))


async def test_a_home_assistant_that_sends_some_other_way_fails_closed():
    """Home Assistant's method gets what it uses in every version from 2024.8 to 2026.12 (send_message, logger,
    get_description) and nothing else of the connection: one that sends through anything else raises, and sends
    nothing, rather than the key."""
    hass = _house(False)
    h = await C._hidden_ready(hass)
    conn = _OtherWayConnection()
    guard = C._KeyGuard(conn, h)
    with pytest.raises(AttributeError):
        guard.send_result(1, {"key": f"irk:{K[0]}"})
    assert conn.sent == [], "the message went out past the guard"
    for name in ("user", "subscriptions", "hass", "_send_message", "send_result"):
        with pytest.raises(AttributeError):
            getattr(C._GuardSender(guard, conn), name)
    # As a member's command: the answer never goes out; what Home Assistant's own async_handle_exception says
    # instead (its "Unknown error", through the guard) holds no key.
    out = _OtherWayConnection()
    msg = {"id": 5, "type": "padspan_ha/x"}

    def sync_answer(h, conn, msg):
        conn.send_result(msg["id"], {"key": f"irk:{K[0]}"})
    C.keys_guarded(sync_answer)(hass, out, msg)
    assert not leaks(out.sent) and all(b'"success": true' not in m for m in out.sent), out.sent


# ── entities, services, tag ids ──────────────────────────────────────────────

@pytest.mark.parametrize("on", [False, True], ids=["enhanced security off", "enhanced security on"])
def test_no_entity_attribute_holds_a_key(on, monkeypatch):
    """Everyone signed in reads every entity's attributes, administrator or not, whatever the switch says."""
    from tests import test_entity_attributes_secure as TEA
    obj = {**TEA.OBJ, "key": f"irk:{K[0]}", "canonical_id": f"irk:{K[0]}", "name": f"irk:{K[0]}",
           "private_ble_name": "Alex's phone", "padspan_id": "ps_0123456789ab", "kind": "private_ble",
           "identity": K[1], "linked_entities": [f"device_tracker.padspan_irk_{K[2]}"]}
    monkeypatch.setattr(TEA, "OBJ", obj)
    monkeypatch.setattr(TEA, "K", f"irk:{K[0]}")
    monkeypatch.setattr(TEA, "REASON", {**TEA.REASON, "positioning": f"matched irk:{K[0]} ({K[1]})"})
    found = {}
    for name in TEA.CLASSES:
        hass = TEA._hass(on)
        hass.data[DOMAIN][DATA_SETTINGS].data["irk_devices"] = [{"name": "Sam's phone", "irk_hex": K[1]}]
        bad = leaks([_json(TEA._entity(name, hass).extra_state_attributes)])
        if bad:
            found[name] = bad
    assert not found, found


async def test_the_dump_service_answers_a_member_without_keys():
    hass = _house(False)
    await C._hidden_ready(hass)

    async def user(uid):
        return SimpleNamespace(is_admin=uid == "u-admin")
    hass.auth.async_get_user = user
    payload = {"devices": {f"irk:{K[0]}": {"name": K[1]}}}
    member = await C.keys_hidden_for_call(hass, SimpleNamespace(context=SimpleNamespace(user_id="u-member")), payload)
    admin = await C.keys_hidden_for_call(hass, SimpleNamespace(context=SimpleNamespace(user_id="u-admin")), payload)
    automation = await C.keys_hidden_for_call(hass, SimpleNamespace(context=SimpleNamespace(user_id=None)), payload)
    assert not leaks([_json(member)]) and admin is payload and automation is payload


def test_a_plain_32_hex_id_that_is_no_key_stays():
    """Home Assistant's device and entity ids look like a key: only this house's keys, and what is written as one,
    are hidden."""
    h = dict(C._EARLY_HIDDEN, fwd=C.OrderedDict(), back=C.OrderedDict(), text=C.OrderedDict(),
             keys=frozenset(C._key_orders(KEYS[0])))
    device_id = os.urandom(16).hex()
    assert C._hide_keys(h, f"device {device_id}") == f"device {device_id}"
    assert C._hide_keys(h, f"config/devices/device/{device_id}") == f"config/devices/device/{device_id}"
    assert "hidden-" in C._hide_keys(h, f"irk:{device_id}")          # written as a key: hidden though unknown
    assert "hidden-" in C._hide_keys(h, KEYS[0][::-1].hex().upper())  # one of the house's, reversed, in capitals


def _fresh(*known: bytes) -> dict:
    return {"salt": os.urandom(32), "fwd": C.OrderedDict(), "back": C.OrderedDict(), "text": C.OrderedDict(),
            "keys": frozenset(o for k in known for o in C._key_orders(k))}


def test_every_spelling_of_a_house_key_is_hidden_wherever_it_stands():
    h = _fresh(KEYS[0])
    for name, (sp, nocase) in _spellings(KEYS[0]).items():
        if "base32" in name or "first 26" in name:  # no whole key the code spells so: the walker's tripwires only
            continue
        for written in {sp, sp.upper() if nocase else sp, sp + "==" if "base64" in name and len(sp) == 22 else sp}:
            for text in (written, f'{{"k": "{written}"}}', f"Saved {written}.", f"[{written}]"):
                out = C._hide_keys(h, text)
                assert "hidden-" in out and not leaks([out.encode()]), name
                assert C._hide_keys_bytes(h, text.encode()) == out.encode(), name


def test_a_key_written_as_one_is_hidden_though_the_house_never_held_it():
    h = _fresh()
    raw = os.urandom(16)
    for spelt in (raw.hex(), raw.hex().upper(), ":".join(raw.hex()[i:i + 2] for i in range(0, 32, 2)),
                  base64.b64encode(raw).decode(), base64.b64encode(raw).decode().rstrip("=")):
        # (A tag id is a key made lower case with "_" for ":": hex only. Base64 after "_" is no spelling the code makes.)
        for prefix in ("irk:", "IRK:", "ble:IRK:", "irk=", *(("padspan_irk_",) if len(spelt) == 32 else ())):
            out = C._hide_keys(h, f"{prefix}{spelt}")
            assert out.startswith(prefix) and "hidden-" in out and spelt not in out, prefix
        assert C._hide_keys(h, f"seen {spelt} here") == f"seen {spelt} here"     # bare and unknown: an id, not a key
    # Part of one written as one: a log line shortens a key to its first 30 characters ("irk:" and 26 digits).
    part = f"irk:{raw.hex()}"[:30]
    out = C._hide_keys(h, f"k-NN error for {part}: boom")
    assert "hidden-" in out and raw.hex()[:8] not in out
    assert C._hide_keys(h, "irk:abc and irk_hex and irk:ff") == "irk:abc and irk_hex and irk:ff"


def test_the_search_costs_about_what_making_the_json_costs():
    """Every answer to a member goes through it (a big house's snapshot every few seconds): at C speed, not a
    regular expression's (which took about 15 times the JSON making)."""
    import random
    h = _fresh(*KEYS)
    objs = [{"key": f"ble:{':'.join(f'{random.randrange(256):02X}' for _ in range(6))}", "name": f"Device {i}",
             "device": {"device_id": os.urandom(16).hex()}, "padspan_id": "ps_" + os.urandom(6).hex(),
             "sources": [{"source": "AA:BB:CC:DD:EE:FF", "rssi": -70}] * 4} for i in range(4000)]
    objs[:3] = [{"key": f"irk:{K[0]}"}, {"canonical_id": f"IRK:{K[1].upper()}"}, {"b": base64.b64encode(KEYS[2]).decode()}]
    payload = {"snapshot": {"objects": {"list": objs}}}
    best_json = best_hide = 1e9
    for _ in range(3):
        t = time.perf_counter()
        data = json.dumps(payload).encode()
        best_json = min(best_json, time.perf_counter() - t)
        t = time.perf_counter()
        out = C._hide_keys_bytes(h, data)
        best_hide = min(best_hide, time.perf_counter() - t)
    assert not leaks([out]) and out.count(b"hidden-") == 3
    assert best_hide < 3 * best_json + 0.02, (round(best_hide * 1000), round(best_json * 1000))


# ── what a member sends back: a key comes back only whole, where a device is named ─

async def test_a_key_comes_back_only_whole_and_where_a_device_is_named():
    hass = _house(False)
    h = await C._hidden_ready(hass)
    C._refresh_keys(hass, h)
    tok = C._hide(h, K[0], "hex")

    def back(**fields):
        return C._member_message(h, {"id": 1, "type": "padspan_ha/x", **fields}, False)
    # Where a device is named by its key, as a whole value: the key, in the case it was sent in.
    assert back(follow_add=[f"IRK:{tok.upper()}"])["follow_add"] == [f"IRK:{K[0].upper()}"]
    assert back(obj_key=f"irk:{tok}")["obj_key"] == f"irk:{K[0]}"
    assert back(device_heights={f"irk:{tok}": "carried"})["device_heights"] == {f"irk:{K[0]}": "carried"}
    assert back(atlas_3d_carries={"person.alex": [f"irk:{tok}"]})["atlas_3d_carries"] == {"person.alex": [f"irk:{K[0]}"]}
    assert back(object={"key": f"irk:{tok}", "name": "x"})["object"]["key"] == f"irk:{K[0]}"
    # Anywhere else, or not whole, or without its irk:: the stand-in stays plain text, never the key.
    for fields in ({"label": f"irk:{tok}"}, {"message": f"see irk:{tok}"}, {"key": tok}, {"key": f"irk:{tok} "},
                   {"name": f"x irk:{tok}"}, {"follow_add": [f"irk:{tok}x"]}):
        out = back(**fields)
        assert isinstance(out, dict) and out == {"id": 1, "type": "padspan_ha/x", **fields}, sorted(fields)
    # A key a member typed outside a place for one: refused; in one (an older page's list): kept.
    assert back(label=f"Alex irk:{K[0]}") == "key"
    assert back(message=f"it is {K[1]}") == "key"
    assert back(followed_addrs=[f"IRK:{K[0].upper()}"])["followed_addrs"] == [f"IRK:{K[0].upper()}"]
    # A stand-in this install never made, whatever its prefix: searched for, then refused.
    for unknown in ("hidden-000000000000", "irk:hidden-000000000000", "HIDDEN-000000000000"):
        assert back(followed_addrs=[unknown]) is None, unknown
    # Enhanced security trims this caller: its own way back turns them back; a typed key is still refused here.
    assert C._member_message(h, {"id": 1, "follow_add": [f"irk:{tok}"]}, True) == {"id": 1, "follow_add": [f"irk:{tok}"]}
    assert C._member_message(h, {"id": 1, "label": f"irk:{K[0]}"}, True) == "key"


async def test_every_command_on_a_connection_meets_the_same_guard(monkeypatch):
    """A command that knows its caller by the connection (a screen's own entry, a subscription) finds it again; the
    guard goes when the connection closes."""
    hass = _house(False)
    h = await C._hidden_ready(hass)
    conn, other = FakeConnection(admin=False), FakeConnection(admin=False)
    one = C._guard_for(hass, conn, h)
    assert C._guard_for(hass, conn, h) is one and C._guard_for(hass, other, h) is not one
    for unsub in list(conn.subscriptions.values()):
        unsub()                                            # Home Assistant, as the connection closes
    assert C._guard_for(hass, conn, h) is not one


async def test_the_keys_are_read_again_only_once_a_source_changed(monkeypatch):
    hass = _house(False)
    h = await C._hidden_ready(hass)
    reads = []
    held = C._held_keys
    monkeypatch.setattr(C, "_held_keys", lambda hs: reads.append(1) or held(hs))
    C._refresh_keys(hass, h)
    C._refresh_keys(hass, h)
    assert len(reads) <= 1
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.data = {**st.data, "irk_devices": [*st.data["irk_devices"], {"name": "New", "irk_hex": KEYS[7].hex()}]}
    C._refresh_keys(hass, h)
    assert len(reads) == 2 and KEYS[7] in h["keys"]
