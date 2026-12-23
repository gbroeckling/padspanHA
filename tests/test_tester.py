# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Become a tester (tester.py, ws_tester.py, server/tester.php).

THE HARD RULE. The opt-in usage report (telemetry.py) promises counts only —
never names, addresses or contact details — and a sign-up is contact details
by nature. So it must never travel in, be stored with, or be derivable from
the report. Held here from both sides: a house carrying a full sign-up builds
AND sends a report with none of it in (and the report's gate refuses an email
address outright); every send a sign-up makes goes to TESTER_URL and never to
TELEMETRY_URL; and the report's vocabularies stay closed to it.

Then the sign-up's own rules: only the ticked setup lines go, and they are
the report's own numbers; the install id goes only when asked; the checks
refuse before anything is sent; a first send keeps its random id before it
goes, so a lost answer never leaves a copy nobody can withdraw; a withdrawal
clears the record here only on the server's word; nothing is ever retried;
the commands are admin-only; a factory reset or a restore keeps the live
sign-up.

And the server. There is no PHP where these tests run, so server/tester.php
is ported to Python below, line for line, reading its lists and patterns out
of the PHP source itself — and the client is wired to the port end to end.
Change tester.php, change _Receiver.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import inspect
import json
import os
import re
import secrets
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import tester
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_telemetry import _SECRETS, _hass

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_PHP = _ROOT / "server" / "tester.php"
_PULL = _ROOT / "server" / "pull_padspan_telemetry.sh"

# ── a sign-up full of things that must never reach the report ────────────────
_EMAIL = "Jordan.Tester+pad@Example.COM"
_GITHUB = "jordan-tests"
_NAME = "Jordan Q. Tester"
_NOTES = "Call me after 6 - the ESPHome proxies live in the attic"
_OTHER = "Zigbee door sensors"
_TZ = "America/Vancouver"
_TESTER_ID = "5f0c1a2b-3c4d-4e5f-8a9b-0c1d2e3f4a5b"
_SIGNUP = {
    "tester_id": _TESTER_ID, "email": _EMAIL, "github": _GITHUB, "name": _NAME,
    "interests": ["wled", "other"], "interests_other": _OTHER, "notes": _NOTES, "timezone": _TZ,
    "setup_off": ["rooms"], "linked": True,
    "signed_up_at": "2026-09-20T10:00:00Z", "updated_at": "2026-09-21T10:00:00Z",
}
_TESTER_STRINGS = [_EMAIL, "Example.COM", _GITHUB, _NAME, "Jordan", _NOTES, "attic", _OTHER, _TZ,
                   "Vancouver", _TESTER_ID, "tester", "signed_up"]
_INSTALL_ID = "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60"       # the fixture's (tests/test_telemetry.py)

_GOOD = {"email": "tester@example.com", "github": "octo-cat", "name": "Octo", "interests": ["wled", "floors"],
         "interests_other": "", "notes": "Two floors, five proxies.", "timezone": _TZ, "consent": True,
         "link_reports": False}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _house(signup: dict | None = None, *, report_on: bool = True):
    h = _hass()
    h.config.time_zone = _TZ
    data = h.data[DOMAIN][DATA_SETTINGS].data
    data["telemetry_enabled"] = report_on
    if signup is not None:
        data[tester.SETTINGS_KEY] = copy.deepcopy(signup)
    return h


def _form(**over):
    return {**_GOOD, **over}


class _Resp:
    def __init__(self, status: int, reply):
        self.status, self._reply = status, reply

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def json(self, content_type=None):
        if isinstance(self._reply, Exception):
            raise self._reply
        return self._reply


class _Wire:
    """Every POST the integration makes, and what the far end answers:
    `answer(url, raw_bytes) -> (status, reply)`, or raise for a dead network."""

    def __init__(self, answer):
        self.answer = answer
        self.posts: list[tuple[str, dict]] = []

    def post(self, url, data=None, headers=None, timeout=None):
        self.posts.append((url, json.loads(data)))
        status, reply = self.answer(url, data)
        return _Resp(status, reply)


def _wire(monkeypatch, answer) -> _Wire:
    w = _Wire(answer)
    fake = types.ModuleType("homeassistant.helpers.aiohttp_client")
    fake.async_get_clientsession = lambda hass: w
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake)
    return w


def _ok(url, raw):
    return 200, {"ok": True}


def _record(h) -> dict:
    return h.data[DOMAIN][DATA_SETTINGS].data.get(tester.SETTINGS_KEY) or {}


# ═══ 1. the report never carries any of it ════════════════════════════════════

def test_a_sign_up_never_reaches_the_report():
    """A house with a full sign-up in its settings builds a report with not
    one piece of it in — not a value, not a key."""
    h = _house(_SIGNUP)
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    text = json.dumps(payload).lower()
    for s in _TESTER_STRINGS:
        assert s.lower() not in text, f"{s!r} reached the usage report"
    for s in _SECRETS:
        assert s.lower() not in text


def test_a_sent_report_carries_none_of_it_and_goes_only_to_the_report_address(monkeypatch):
    h = _house(_SIGNUP)
    w = _wire(monkeypatch, lambda url, raw: (200, {"ok": True}))
    res = _run(T.send_now(h, force=True))
    assert res["sent"] is True
    assert [u for u, _ in w.posts] == [T.TELEMETRY_URL]
    body = json.dumps(w.posts[0][1]).lower()
    for s in _TESTER_STRINGS:
        assert s.lower() not in body, f"{s!r} was sent in the usage report"


def test_the_report_gate_refuses_contact_details():
    """Belt and braces: if a sign-up field were ever wired into the report by
    mistake, the whole report is refused before it leaves."""
    base = T.build_payload(_hass())
    T.assert_shareable(base)
    for bad in (_EMAIL, _EMAIL.lower(), "X@GMAIL.COM", "o'brien@example.co.uk", _TESTER_ID):
        p = json.loads(json.dumps(base))
        p["env"]["note"] = f"seen {bad}"
        with pytest.raises(ValueError):
            T.assert_shareable(p)
    p = json.loads(json.dumps(base))
    p["features"]["contact"] = "X@GMAIL.COM"          # an upper-case domain is no entity id
    with pytest.raises(ValueError, match="email"):
        T.assert_shareable(p)


def test_the_report_vocabularies_stay_closed_to_it():
    everything = set(T.EVENTS) | set(T.TAB_EVENTS) | set(T.UI_ERRORS) | set(T.OFFER_EVENTS) | set(T._TOP_KEYS)
    everything |= set(T._FEATURE_FLAGS) | set(T._FEATURE_ENUMS) | set(T._PRESET_VALUE_KEYS)
    assert not [k for k in everything if "tester" in k or "signup" in k or "email" in k]
    assert tester.SETTINGS_KEY not in T._FEATURE_FLAGS


def test_the_report_module_knows_nothing_of_the_sign_up():
    """Separate storage means the report never reads it: telemetry.py does
    not import tester.py or name its settings key."""
    src = inspect.getsource(T)
    assert tester.SETTINGS_KEY not in src
    assert "from .tester" not in src and "import tester" not in src


# ═══ 2. and a sign-up never goes to the report's address ══════════════════════

def test_every_sign_up_send_goes_to_the_tester_address_and_nowhere_else(monkeypatch):
    assert tester.TESTER_URL == "https://padspan.traks.ca/api/tester.php"
    assert tester.TESTER_URL != T.TELEMETRY_URL
    assert "TELEMETRY_URL" not in inspect.getsource(tester)
    h = _house()
    w = _wire(monkeypatch, _ok)
    assert _run(tester.sign_up(h, _form())) == "signup"
    assert _run(tester.sign_up(h, _form(notes="changed"))) == "update"
    _run(tester.withdraw(h))
    assert len(w.posts) == 3
    assert all(url == tester.TESTER_URL for url, _ in w.posts), w.posts
    # The report's own state is untouched by any of it: no day stamped, no counter.
    assert not h.data[DOMAIN][DATA_SETTINGS].data.get("telemetry_last_day")
    assert not h.data[DOMAIN].get(T._DATA_COUNTERS)


def test_the_tester_id_is_its_own_and_never_the_install_id(monkeypatch):
    h = _house()
    w = _wire(monkeypatch, _ok)
    _run(tester.sign_up(h, _form()))
    body = w.posts[0][1]
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", body["tester_id"])
    assert body["tester_id"] != _INSTALL_ID
    assert _INSTALL_ID not in json.dumps(body), "the install id went without the box ticked"


def test_settings_reads_never_carry_the_sign_up():
    """settings_get goes to EVERY user of the Home Assistant; the contact
    details stay behind the admin-only tester_status."""
    from custom_components.padspan_ha.ws_common import _get_settings
    out = _get_settings(_house(_SIGNUP))
    assert tester.SETTINGS_KEY not in out
    assert out["tester_signed_up"] is True
    text = json.dumps(out, default=str)
    for s in (_EMAIL, _GITHUB, _NAME, _NOTES, _TESTER_ID):
        assert s not in text
    assert _get_settings(_house())["tester_signed_up"] is False
    assert _get_settings(_house({"tester_id": _TESTER_ID}))["tester_signed_up"] is False, "a pending id is not a sign-up"


# ═══ 3. what a sign-up carries ════════════════════════════════════════════════

def test_the_setup_lines_are_the_reports_own_numbers():
    h = _house()
    report = T.build_payload(h)
    lines = tester.lines_from_report(h, report)
    keys = [ln["key"] for ln in lines]
    assert keys == [k for k in tester.SETUP_KEYS if k in keys], "out of order or not in the closed list"
    by = {ln["key"]: ln["value"] for ln in lines}
    assert by["scanners"] == report["env"]["scanner_kinds"]
    assert by["floors"] == report["env"]["floors"] and by["rooms"] == report["env"]["rooms"]
    assert by["placed_lights"] == report["env"]["placed_lights"]
    assert by["integrations"] == {"bermuda": 0, "private_ble_device": 0, "esphome": 1}
    assert by["findmy_on_air"] == {} and by["wled_devices"] == 0
    assert "wled_outputs" not in by, "no remembered WLED looks, no line"
    text = json.dumps(lines)
    for s in _SECRETS:
        assert s not in text, f"{s!r} got into a setup line"
    for ln in lines:
        assert tester._setup_value(ln["value"]) == ln["value"], ln


@pytest.mark.parametrize("kinds,text", [
    ({"ip_known": 0, "espresense": 0, "other": 19}, "19"),
    ({"ip_known": 5, "espresense": 0, "other": 0}, "5, all with diagnostics (ESPHome)"),
    ({"ip_known": 2, "espresense": 0, "other": 1}, "3 — 2 with diagnostics (ESPHome), 1 other"),
])
def test_the_scanner_line_says_each_number_once(kinds, text):
    """Design pass 2026-09-28: the form read "Scanners: 19 — 19 other"."""
    lines = {ln["key"]: ln for ln in tester.lines_from_report(_house(), {"env": {"scanner_kinds": kinds}})}
    assert lines["scanners"]["text"] == text
    assert lines["scanners"]["value"] == kinds, "the value that goes is unchanged"


def test_find_my_counts_read_as_plurals():
    """ "2 Apple device, 3 Find My accessory" → devices, accessories."""
    on_air = {"apple": 2, "airtag": 1, "accessory": 3, "airpods": 2}
    lines = {ln["key"]: ln for ln in tester.lines_from_report(_house(), {"env": {"findmy": {"on_air": on_air}}})}
    assert lines["findmy_on_air"]["text"] == "2 Apple devices, 1 AirTag, 3 Find My accessories, 2 AirPods"
    assert lines["findmy_on_air"]["value"] == on_air


def test_wled_outputs_are_counted_by_bus_type_from_the_remembered_looks():
    from custom_components.padspan_ha.const import DATA_WLED_LOOKS
    h = _house()
    look = lambda *types_: {"setup": {"geometry": {"buses": [{"type": t, "start": 0, "len": 30} for t in types_]}}}
    h.data[DOMAIN][DATA_WLED_LOOKS] = SimpleNamespace(data={"devices": {
        "AA:BB:CC:00:11:22": {"name": "Far West", "look": look(45, 22)},
        "AA:BB:CC:00:11:33": {"name": "Porch", "look": look(22)},
        "AA:BB:CC:00:11:44": {"name": "No look yet", "look": None},
    }})
    h.config_entries.async_entries = lambda d: [object(), object(), object()] if d == "wled" else []
    lines = {ln["key"]: ln for ln in tester.lines_from_report(h, T.build_payload(h))}
    assert lines["wled_outputs"]["value"] == {"type_22": 2, "type_45": 1}
    assert "5-channel PWM" in lines["wled_outputs"]["text"]
    assert lines["wled_devices"]["value"] == 3
    text = json.dumps(lines)
    assert "Far West" not in text and "AA:BB" not in text


def test_only_the_ticked_setup_lines_go(monkeypatch):
    h = _house()
    w = _wire(monkeypatch, _ok)
    _run(tester.sign_up(h, _form(setup_keys=["floors", "rooms", "not_a_line"])))
    body = w.posts[0][1]
    assert set(body["setup"]) == {"floors", "rooms"}
    shown = [ln["key"] for ln in _run(tester.setup_lines(h))]
    assert _record(h)["setup_off"] == [k for k in shown if k not in ("floors", "rooms")]
    w.posts.clear()
    _run(tester.sign_up(h, _form(setup_keys=[])))
    assert w.posts[0][1]["setup"] == {}, "an unticked line went anyway"


def test_the_install_id_goes_only_while_link_is_ticked(monkeypatch):
    h = _house()
    w = _wire(monkeypatch, _ok)
    _run(tester.sign_up(h, _form(link_reports=True)))
    assert w.posts[-1][1]["link_install_id"] == _INSTALL_ID and _record(h)["linked"] is True
    _run(tester.sign_up(h, _form(link_reports=False)))              # untick + update = unlinked
    assert "link_install_id" not in w.posts[-1][1] and _record(h)["linked"] is False
    assert _INSTALL_ID not in json.dumps(w.posts[-1][1])


def test_the_body_is_exactly_what_the_contract_says(monkeypatch):
    h = _house()
    w = _wire(monkeypatch, _ok)
    _run(tester.sign_up(h, _form(interests=["other", "wled"], interests_other=" Zigbee ", github="@octo-cat", terms_shown=True)))
    body = w.posts[0][1]
    assert set(body) <= {"schema", "action", "tester_id", "contact", "interests", "interests_other", "setup",
                         "notes", "timezone", "consent", "link_install_id", "version", "day", "leave_terms"}
    assert body["schema"] == 1 and body["action"] == "signup" and body["consent"] is True
    assert body["leave_terms"] == 1, "a first sign-up from a form that drew the early-leave terms is made on them"
    assert body["contact"] == {"email": "tester@example.com", "github": "octo-cat", "name": "Octo"}
    assert body["interests"] == ["wled", "other"], "not in the closed list's order"
    assert body["interests_other"] == "Zigbee"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", body["day"])
    w.posts.clear()
    _run(tester.sign_up(h, _form(interests=["wled"], interests_other="left behind", name="", github="")))
    body = w.posts[0][1]
    assert body["action"] == "update" and "leave_terms" not in body, "an update never asks for terms"
    assert "interests_other" not in body, "Other text went with Other unticked"
    assert body["contact"] == {"email": "tester@example.com"}, "empty optional fields went"


def test_a_withdrawal_carries_only_its_id(monkeypatch):
    h = _house(_SIGNUP)
    w = _wire(monkeypatch, _ok)
    _run(tester.withdraw(h))
    assert w.posts == [(tester.TESTER_URL, {"schema": 1, "action": "withdraw", "tester_id": _TESTER_ID})]


# ═══ 4. the checks ════════════════════════════════════════════════════════════

@pytest.mark.parametrize("over,words", [
    ({"email": ""}, "Enter an email address"),
    ({"email": "alex@"}, "email address doesn't look right"),
    ({"email": "alex@localhost"}, "email address doesn't look right"),
    ({"email": "g" * 250 + "@example.com"}, "email address doesn't look right"),
    ({"consent": False}, "agree to be contacted"),
    ({"consent": "true"}, "agree to be contacted"),
    ({"interests": ["wled", "rm -rf"]}, "Unknown choice"),
    ({"notes": "x" * 501}, "Notes are too long"),
    ({"notes": "key PSPAN-AAAA-BBBB-CCCC-DDDD"}, "PadSpan licence key"),
    ({"notes": "irk ec0234a357c8ad05341010a60a397d9b"}, "long hex string"),
    ({"notes": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"}, "login token"),
    ({"notes": "ghp_" + "A1b2C3d4E5" * 4}, "long key or token"),
    ({"name": "ec0234a357c8ad05341010a60a397d9b"}, "in your name"),
    ({"interests": ["other"], "interests_other": "PSPAN-1234-5678-9ABC"}, "in 'Other'"),
    ({"github": "-octo"}, "GitHub username"),
    ({"timezone": "Not A/Zone"}, "time zone"),
    ({"name": "n" * 65}, "Name is too long"),
])
def test_a_bad_form_is_refused_in_words_and_nothing_is_sent(monkeypatch, over, words):
    h = _house()
    w = _wire(monkeypatch, _ok)
    _, problems = tester.clean_form(_form(**over), [])
    assert any(words in p for p in problems), problems
    with pytest.raises(tester.TesterError) as err:
        _run(tester.sign_up(h, _form(**over)))
    assert err.value.code == "invalid" and words in str(err.value)
    assert w.posts == [], "sent anyway"
    assert _record(h) == {}, "an id was kept for a sign-up that was never sent"


def test_ordinary_text_is_not_mistaken_for_a_secret():
    for text in ("see https://github.com/gbroeckling/padspanHA/issues/65",
                 "ESP32-S3-DevKitC-1-N8R8-with-external-antenna-and-PSRAM",
                 "my phone's UUID is 99a58376-461d-4a9b-9700-2375fcfd705b",
                 "Supercalifragilisticexpialidociousness-and-more-words-here",
                 "Jordan's office, upstairs; 3 proxies; Shelly Plus 1PM"):
        _, problems = tester.clean_form(_form(notes=text), [])
        assert problems == [], (text, problems)


def test_a_new_sign_up_needs_the_report_on_but_an_update_and_a_withdrawal_do_not(monkeypatch):
    w = _wire(monkeypatch, _ok)
    h = _house(report_on=False)
    with pytest.raises(tester.TesterError) as err:
        _run(tester.sign_up(h, _form()))
    assert err.value.code == "report_off" and w.posts == []
    assert _run(tester.preview(h, _form()))["problems"][0].startswith("Turn on the usage report")
    h = _house(_SIGNUP, report_on=False)
    assert _run(tester.sign_up(h, _form())) == "update"
    _run(tester.withdraw(h))
    assert [b["action"] for _, b in w.posts] == ["update", "withdraw"]


# ═══ 5. sending, keeping, withdrawing ═════════════════════════════════════════

def test_a_first_send_keeps_its_id_before_it_goes_and_the_rest_only_once_accepted(monkeypatch):
    """If the server stored it and the answer was lost, the next press must
    reach the SAME record — a new id would leave a copy nobody can withdraw."""
    h = _house()
    w = _wire(monkeypatch, lambda url, raw: (500, {"ok": False, "why": "store", "error": "disk full"}))
    with pytest.raises(tester.TesterError) as err:
        _run(tester.sign_up(h, _form()))
    assert err.value.code == "refused" and "disk full" in str(err.value)
    pending = _record(h)
    assert set(pending) == {"tester_id"}, "what was typed was kept before the server had it"
    assert not tester.signed_up(pending)
    w.answer = _ok
    _run(tester.sign_up(h, _form()))
    assert w.posts[0][1]["tester_id"] == w.posts[1][1]["tester_id"] == pending["tester_id"]
    assert [b["action"] for _, b in w.posts] == ["signup", "signup"]
    rec = _record(h)
    assert tester.signed_up(rec) and rec["email"] == "tester@example.com" and rec["tester_id"] == pending["tester_id"]


def test_an_answer_that_is_not_an_ok_is_a_failure(monkeypatch):
    h = _house()
    for answer in ((200, None), (200, {"ok": "yes"}), (200, ValueError("not json")), (204, {}),
                   (403, {"ok": True}), (429, {"ok": False, "error": "Too many sign-ups today."})):
        w = _wire(monkeypatch, lambda url, raw, a=answer: a)
        with pytest.raises(tester.TesterError):
            _run(tester.sign_up(h, _form()))
        assert len(w.posts) == 1, "retried"
        assert not tester.signed_up(_record(h))


def test_a_dead_network_is_said_plainly_and_nothing_retries(monkeypatch):
    h = _house()

    def dead(url, raw):
        raise OSError("connection refused")

    w = _wire(monkeypatch, dead)
    with pytest.raises(tester.TesterError) as err:
        _run(tester.sign_up(h, _form()))
    assert err.value.code == "network" and "padspan.traks.ca" in str(err.value)
    assert len(w.posts) == 1


def test_an_update_keeps_the_first_date_and_replaces_what_was_typed(monkeypatch):
    h = _house(_SIGNUP)
    w = _wire(monkeypatch, _ok)
    assert _run(tester.sign_up(h, _form(email="new@example.com", notes=""))) == "update"
    rec = _record(h)
    assert rec["tester_id"] == _TESTER_ID and w.posts[0][1]["tester_id"] == _TESTER_ID
    assert rec["signed_up_at"] == _SIGNUP["signed_up_at"] and rec["updated_at"] != _SIGNUP["updated_at"]
    assert rec["email"] == "new@example.com" and rec["notes"] == "" and "notes" not in w.posts[0][1]


def test_a_withdrawal_clears_the_record_here_only_on_the_servers_word(monkeypatch):
    for answer in ((500, {"ok": False}), (200, {"ok": False}), (200, None), (404, None)):
        h = _house(_SIGNUP)
        w = _wire(monkeypatch, lambda url, raw, a=answer: a)
        with pytest.raises(tester.TesterError):
            _run(tester.withdraw(h))
        assert _record(h) == _SIGNUP, f"cleared on {answer}"
        assert len(w.posts) == 1
    h = _house(_SIGNUP)

    def dead(url, raw):
        raise OSError("no route")

    _wire(monkeypatch, dead)
    with pytest.raises(tester.TesterError):
        _run(tester.withdraw(h))
    assert _record(h) == _SIGNUP
    _wire(monkeypatch, _ok)
    _run(tester.withdraw(h))
    assert _record(h) == {}


def test_looking_sends_nothing(monkeypatch):
    """Status and Preview are for the person's eyes: no request leaves."""
    h = _house(_SIGNUP)
    w = _wire(monkeypatch, _ok)
    st = _run(tester.status(h))
    assert st["signed_up"] is True and st["record"]["email"] == _EMAIL and st["default_timezone"] == _TZ
    assert st["setup"] and set(st) == {"signed_up", "record", "setup", "default_timezone"}
    pv = _run(tester.preview(h, _form(link_reports=True)))
    assert pv["problems"] == [] and pv["payload"]["tester_id"] == _TESTER_ID
    assert pv["payload"]["action"] == "update" and pv["payload"]["link_install_id"] == _INSTALL_ID
    assert pv["bytes"] == len(tester._encode(pv["payload"]))
    fresh = _run(tester.preview(_house(), _form()))
    assert fresh["payload"]["tester_id"] == tester.NEW_ID_PLACEHOLDER
    bad = _run(tester.preview(_house(), _form(consent=False)))
    assert bad["payload"] is None and bad["problems"]
    assert w.posts == []


def test_an_oversized_sign_up_is_refused_before_it_is_sent(monkeypatch):
    h = _house()
    w = _wire(monkeypatch, _ok)
    monkeypatch.setattr(tester, "MAX_BYTES", 300)
    with pytest.raises(tester.TesterError) as err:
        _run(tester.sign_up(h, _form()))
    assert err.value.code == "too_long" and w.posts == []


# ═══ 6. the commands ══════════════════════════════════════════════════════════

_COMMANDS = ("tester_status", "tester_preview", "tester_signup", "tester_withdraw", "tester_leave_preview")


def test_the_commands_are_registered_and_admin_only():
    ws = (_CC / "websocket.py").read_text(encoding="utf-8")
    src = (_CC / "ws_tester.py").read_text(encoding="utf-8")
    for cmd in _COMMANDS:
        assert f"async_register_command(hass, ws_{cmd})" in ws, cmd
        decorators = src.split(f'"padspan_ha/{cmd}"')[1].split(f"async def ws_{cmd}")[0]
        assert "@websocket_api.require_admin" in decorators, f"{cmd} is not admin-only"


def test_a_refusal_reaches_the_panel_as_an_error_with_its_words(monkeypatch):
    from custom_components.padspan_ha import ws_tester as W
    _wire(monkeypatch, _ok)
    h = _house(report_on=False)
    sent = {}
    conn = SimpleNamespace(send_error=lambda i, code, m: sent.update(code=code, message=m),
                           send_result=lambda i, r: sent.update(result=r))
    _run(W.ws_tester_signup(h, conn, {"id": 1, "type": "padspan_ha/tester_signup", **_form()}))
    assert sent.get("code") == "report_off" and "result" not in sent
    sent.clear()
    h = _house()
    _run(W.ws_tester_signup(h, conn, {"id": 2, "type": "padspan_ha/tester_signup", **_form()}))
    assert sent["result"]["ok"] is True and sent["result"]["status"]["signed_up"] is True


def test_the_form_schema_takes_exactly_what_the_panel_sends():
    from custom_components.padspan_ha import ws_tester as W
    keys = {str(getattr(k, "schema", k)) for k in W.ws_tester_signup.ws_schema}
    assert keys == {"type", "email", "github", "name", "interests", "interests_other", "setup_keys",
                    "notes", "timezone", "consent", "link_reports", "terms_shown"}
    js = (_CC / "www" / "padspan-ha" / "views" / "tester_signup.js").read_text(encoding="utf-8")
    msg = js[js.index("export function testerMessage("):js.index("export function testerDraft(")]
    for k in keys - {"type"}:
        assert f"{k}:" in msg, f"the panel never sends {k}"


# ═══ 7. kept through a reset and a restore ════════════════════════════════════

class _FakeStore:
    saved: dict = {}

    def __init__(self, hass, version, key):
        self._key = key

    async def async_load(self):
        return None

    async def async_save(self, data):
        _FakeStore.saved[self._key] = data

    async def async_remove(self):
        _FakeStore.saved.pop(self._key, None)


def test_a_factory_reset_keeps_the_sign_up_so_it_can_still_be_withdrawn(monkeypatch):
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha.const import SETTINGS_STORE_KEY
    from custom_components.padspan_ha.ws_factory_reset import ws_factory_reset
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    h = _house(_SIGNUP)
    h.data[DOMAIN][DATA_SETTINGS].data["quiet_mode"] = True
    _run(ws_factory_reset(h, MagicMock(), {"id": 1, "confirm": "FACTORY RESET"}))
    after = h.data[DOMAIN][DATA_SETTINGS].data
    assert after["quiet_mode"] is False, "the reset did not run"
    assert after[tester.SETTINGS_KEY] == _SIGNUP
    assert _FakeStore.saved[SETTINGS_STORE_KEY][tester.SETTINGS_KEY] == _SIGNUP
    h2 = _house()
    _run(ws_factory_reset(h2, MagicMock(), {"id": 1, "confirm": "FACTORY RESET"}))
    assert h2.data[DOMAIN][DATA_SETTINGS].data[tester.SETTINGS_KEY] == {}


@pytest.mark.parametrize("live,in_backup", [(_SIGNUP, {}), ({}, _SIGNUP)])
def test_a_restore_keeps_the_live_sign_up_never_the_backups(monkeypatch, live, in_backup):
    """An older backup can neither lose a sign-up nobody could then withdraw,
    nor bring back one that was withdrawn."""
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import SETTINGS_STORE_KEY
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    bk = {"backups": [{"id": "bk1", "created_at": "2026-01-01T00:00:00+00:00", "version": "0.38.80",
                       "note": "", "map_images": {},
                       "stores": {SETTINGS_STORE_KEY: {"quiet_mode": True, tester.SETTINGS_KEY: copy.deepcopy(in_backup)}}}]}

    async def _load(_hass):
        return bk

    monkeypatch.setattr(ws_backup, "_load_backups", _load)
    h = _house(live)
    _run(ws_backup.ws_store_backup_restore(h, MagicMock(), {"id": 1, "backup_id": "bk1",
                                                              "store_keys": [SETTINGS_STORE_KEY]}))
    after = h.data[DOMAIN][DATA_SETTINGS].data
    assert after["quiet_mode"] is True, "the restore did not run"
    assert after[tester.SETTINGS_KEY] == live
    assert _FakeStore.saved[SETTINGS_STORE_KEY][tester.SETTINGS_KEY] == live


# ═══ 8. the server, ported ════════════════════════════════════════════════════

def _php() -> str:
    if not _PHP.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    return _PHP.read_text(encoding="utf-8")


def _php_list(src: str, name: str) -> list[str]:
    m = re.search(rf"\${name} = array\((.*?)\);", src, re.S)
    assert m, f"${name} is gone from tester.php"
    return re.findall(r"'([^']*)'", m.group(1))


def _php_limits(src: str) -> dict[str, int]:
    m = re.search(r"\$LIMITS = array\((.*?)\);", src, re.S)
    return {k: int(v) for k, v in re.findall(r"'(\w+)' => (\d+)", m.group(1))}


def _php_string(src: str, name: str) -> str:
    m = re.search(rf"\${name} = '((?:[^'\\]|\\.)*)';", src)
    assert m, f"${name} is gone from tester.php"
    return m.group(1).replace("\\'", "'")


def _php_anchored(delimited: str) -> str:
    """'/^core$/D' or '#^core$#D' -> core."""
    d = delimited[0]
    body = delimited[1:delimited.rindex(d)]
    assert body.startswith("^") and body.endswith("$") and delimited.endswith(d + "D"), delimited
    return body[1:-1]


def _php_secrets(src: str) -> list[tuple[str, str]]:
    m = re.search(r"\$SECRETS = array\((.*?)\n\);", src, re.S)
    assert m, "$SECRETS is gone from tester.php"
    return [(what, rx[1:-1]) for what, rx in re.findall(r"'([^']*)' => '((?:[^'\\]|\\.)*)'", m.group(1))]


class _Receiver:
    """server/tester.php, in Python, line for line. Its lists and patterns
    are read out of the PHP source, so the port runs the receiver's own
    rules; the logic below mirrors the PHP control flow (keep it so)."""

    CONTROL = re.compile(r"[\x00-\x1f\x7f]")
    NOTES_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
    VERSION = re.compile(r"[A-Za-z0-9._+-]{1,32}")
    SETUP_STR = re.compile(r"[A-Za-z0-9 ._+-]{1,32}")
    SETUP_SUBKEY = re.compile(r"[a-z0-9_]{1,24}")

    def __init__(self, src: str):
        self.interests = _php_list(src, "INTERESTS")
        self.setup_keys = _php_list(src, "SETUP_KEYS")
        self.limits = _php_limits(src)
        self.max = int(re.search(r"\$MAX = (\d+);", src).group(1))
        self.max_records = int(re.search(r"\$MAX_RECORDS = (\d+);", src).group(1))
        self.max_new = int(re.search(r"\$MAX_NEW_PER_DAY = (\d+);", src).group(1))
        self.max_keys = int(re.search(r"\$MAX_KEYS_PER_DAY = (\d+);", src).group(1))
        self.max_previews = int(re.search(r"\$MAX_PREVIEWS_PER_DAY = (\d+);", src).group(1))
        self.keys = {"day": "", "sent": 0}            # autokeys.json
        self.previews: dict = {}                      # previews.json
        full = lambda name: re.compile(_php_anchored(_php_string(src, name)))
        self.email, self.github = full("EMAIL_RX"), full("GITHUB_RX")
        self.tz, self.uuid = full("TIMEZONE_RX"), full("UUID_RX")
        self.secrets = [(w, re.compile(rx, re.ASCII)) for w, rx in _php_secrets(src)]
        self.db: dict = {}
        self.log: list[dict] = []
        self.corrupt = False
        self.today, self.now = "2026-09-28", "2026-09-28T12:00:00+00:00"
        # The licence server as tester.php reaches it (licence_call): (action, fields) -> its answer, or None for no
        # answer. Its secret readable, the tester offer on; the developer's notes (tester_note) by subject, and their
        # bodies beside them.
        self.licence = lambda action, fields: None
        self.asked: list[tuple[str, dict]] = []
        self.secret, self.offer_on = "s3cret", True
        self.notes: list[str] = []
        self.note_bodies: list[str] = []

    def licence_call(self, action, fields):
        self.asked.append((action, dict(fields)))
        return self.licence(action, fields)

    def tester_note(self, subject, body):
        self.notes.append(subject)
        self.note_bodies.append(body)

    def tester_key(self, email, tid, ref, created=""):
        terms = f", leave_terms=1, signup={ref}" if ref else ""
        hand = f"Issue it by hand if it should go (licence API, plan tester{terms}).\n\n  email: {email}\n"
        if not self.offer_on:
            return self.tester_note("Tester signed up (offer off)", hand)
        if not self.secret:
            return self.tester_note("Tester key needs you", hand)
        look = self.licence_call("staff_lookup", {"email": email, "secret": self.secret})
        if not look or not look.get("ok") or not isinstance(look.get("licenses"), list):
            return self.tester_note("Tester key needs you", hand)
        for lic in look["licenses"]:
            plan = str(lic.get("plan") or "")
            if plan in ("tester", "lifetime"):
                return self.tester_note("Tester signed up (already keyed)", f"  email: {email}\n")
            if plan == "pro" and not lic.get("expired"):
                return self.tester_note("Tester key needs you", hand)
        if self.keys.get("day") != self.today:
            self.keys = {"day": self.today, "sent": 0}
        if int(self.keys["sent"]) >= self.max_keys:
            return self.tester_note("Tester key needs you", hand)
        ask = {"email": email, "plan": "tester", "product": "padspan", "email_it": 1}
        if ref:
            ask.update(leave_terms=1, signup=ref)
        r = self.licence_call("issue", ask)
        if r and r.get("ok"):
            self.keys["sent"] = int(self.keys["sent"]) + 1
            grant = r.get("grant") if type(r.get("grant")) is int else None
            rec = self.db.get("testers", {}).get(tid)
            left = ""
            if ref:
                if isinstance(rec, dict) and rec.get("signup_ref") == ref:
                    if grant is not None:
                        rec["grant"] = grant
                else:                                  # withdrawn while it went out: shortened now, from when they left
                    left = self.tester_left_at(tid, created)
            after = ""
            if left:
                k = self.tester_leave({"created": created, "signup_ref": ref, **({"grant": grant} if grant is not None else {})}, False, left)
                after = (f"\nThey stopped being a tester at {left} UTC, before it went out, and the licence server could not shorten it.\n"
                         f"  signup   : {ref}\n  grant    : {grant if grant is not None else '(not known: leave it out)'}\n"
                         f"  signed_up: {self.utc(created)}\n  left_at  : {left}\n" if k is None else
                         f"\nThey stopped being a tester at {left} UTC, before it went out, so it was shortened at once: " +
                         (f"it now ends {k['expires_at']}" if k["change"] else f"it stays as it is ({k['why']})") + ".\n")
            return self.tester_note("Tester key sent", f"  email   : {email}\n" + after)
        if r and r.get("status") == "free_offers_used":
            return self.tester_note("Tester key needs you", "2 free offers in a row. Their sign-up was kept and answered as any other: "
                                    f"nothing told them. override=1 (licence API, plan tester{terms}).\n\n  email: {email}\n")
        return self.tester_note("Tester key needs you", hand)

    @staticmethod
    def utc(created):
        return created[:10] + " " + created[11:19] if created else "?"

    def tester_leave(self, rec, dry, left=""):
        since = rec.get("created", "")
        ref = rec["signup_ref"] if isinstance(rec.get("signup_ref"), str) else ""
        if not self.secret or not since or not ref:
            return None
        ask = {"signup": ref, "signed_up": since[:10] + " " + since[11:19]}
        if type(rec.get("grant")) is int:
            ask["grant"] = rec["grant"]
        if left:
            ask["left_at"] = left
        if dry:
            ask["dry"] = 1
        a = self.licence_call("tester_leave", ask)
        if not a or not a.get("ok"):
            return None
        change = bool(a.get("change"))
        return {"change": change, "expires_at": str(a["expires_at"]) if change and a.get("expires_at") is not None else "",
                "why": "" if a.get("why") is None else str(a["why"])}

    @staticmethod
    def tester_said(k):
        if k is None:
            return None
        return {"change": k["change"], **({"expires_at": k["expires_at"]} if k["change"] and k["expires_at"] else {})}

    def tester_left_at(self, tid, created):
        for w in self.log:                            # withdrawals.log, oldest first
            if w.get("tester_id") == tid and created and w.get("withdrawn_at", "") >= created:
                return self.utc(w["withdrawn_at"])
        return self.utc(self.now)

    def preview_allowed(self, tid, cap):
        c = self.previews
        if c.get("day") != self.today or not isinstance(c.get("key"), str):
            c = self.previews = {"day": self.today, "key": secrets.token_hex(16), "id": {}}
        hid = hmac.new(c["key"].encode(), tid.encode(), hashlib.sha256).hexdigest()
        n = c["id"].get(hid, 0)
        ok = n < self.max_previews and (n > 0 or len(c["id"]) < cap)
        if ok:
            c["id"][hid] = n + 1
        return ok

    def setup_value(self, v):
        if isinstance(v, bool):
            return None
        if isinstance(v, int):
            return v if 0 <= v <= 1000000 else None
        if isinstance(v, str):
            return v if self.SETUP_STR.fullmatch(v) else None
        if isinstance(v, list):                       # a PHP array: [] is count 0, any other has int keys
            return {} if not v else None
        if isinstance(v, dict):
            if len(v) > 12:
                return None
            out = {}
            for k, n in v.items():
                if not self.SETUP_SUBKEY.fullmatch(k):
                    return None
                if isinstance(n, bool) or not isinstance(n, int) or n < 0 or n > 1000000:
                    return None
                out[k] = n
            return out
        return None

    def handle(self, raw: bytes, method: str = "POST") -> tuple[int, dict]:
        def reply(code, why="", extra=None):
            return code, {**({"ok": code == 200, "why": why} if why else {"ok": code == 200}), **(extra or {})}
        if method != "POST":
            return reply(405, "method")
        if len(raw) > self.max:
            return reply(413, "size")
        try:
            r = json.loads(raw.decode("utf-8"))
        except ValueError:
            return reply(400, "json")
        if not isinstance(r, dict):
            return reply(400, "json")
        if not (type(r.get("schema")) is int and r["schema"] == 1):
            return reply(400, "schema")
        action = r["action"] if isinstance(r.get("action"), str) else ""
        if action not in ("signup", "update", "withdraw", "leave_preview"):
            return reply(400, "action")
        tid = r["tester_id"].lower() if isinstance(r.get("tester_id"), str) else ""
        if not self.uuid.fullmatch(tid):
            return reply(400, "id")
        testers = self.db.setdefault("testers", {})
        if action == "leave_preview":
            rec = testers.get(tid) if not self.corrupt and isinstance(testers.get(tid), dict) else None
            if not rec or not rec.get("leave_terms"):
                return reply(200, extra={"leave_terms": False})
            if not self.preview_allowed(tid, self.max_records + self.max_new):
                return reply(429, "busy")
            return reply(200, extra={"leave_terms": True, "key": self.tester_said(self.tester_leave(rec, True))})
        if action == "withdraw":
            if self.corrupt:
                return reply(500, "store")
            gone = None
            at = self.now                             # one moment for the log line and the key's left_at
            if tid in testers:
                gone = testers.pop(tid)
                self.log.append({"tester_id": tid, "withdrawn_at": at})
            if isinstance(gone, dict) and gone.get("leave_terms"):
                left = self.utc(at)
                key = self.tester_leave(gone, False, left)
                values = (f"  email    : {(gone.get('contact') or {}).get('email', '?')}\n  signup   : {gone.get('signup_ref', '?')}\n"
                          f"  grant    : {gone['grant'] if 'grant' in gone else '(not known: leave it out)'}\n"
                          f"  signed_up: {self.utc(gone.get('created', ''))}\n  left_at  : {left}\n")
                if key is None:
                    self.tester_note("Tester left: key needs you", values)
                elif key["why"] == "not_this_signup" and "grant" not in gone:
                    self.tester_note("Tester left before their key", values)
                return reply(200, extra={"leave_terms": True, "key": self.tester_said(key)})
            return reply(200)
        if r.get("consent") is not True:
            return reply(400, "consent")
        c = r["contact"] if isinstance(r.get("contact"), dict) else {}
        email = c["email"] if isinstance(c.get("email"), str) else ""
        if email == "" or len(email.encode()) > self.limits["email"] or not self.email.fullmatch(email):
            return reply(400, "email")
        contact = {"email": email}
        if c.get("github") is not None and c.get("github") != "":
            if not isinstance(c["github"], str) or not self.github.fullmatch(c["github"]):
                return reply(400, "github")
            contact["github"] = c["github"]
        if c.get("name") is not None and c.get("name") != "":
            n = c["name"]
            if not isinstance(n, str) or len(n) > self.limits["name"] or self.CONTROL.search(n):
                return reply(400, "name")
            contact["name"] = n
        given = r.get("interests")
        given = given if isinstance(given, list) else (list(given.values()) if isinstance(given, dict) else [])
        interests = [k for k in self.interests if any(type(g) is str and g == k for g in given)]
        rec = {"tester_id": tid, "contact": contact, "interests": interests}
        o = r.get("interests_other")
        if "other" in interests and o is not None and o != "":
            if not isinstance(o, str) or len(o) > self.limits["interests_other"] or self.CONTROL.search(o):
                return reply(400, "interests_other")
            rec["interests_other"] = o
        n = r.get("notes")
        if n is not None and n != "":
            if not isinstance(n, str) or len(n) > self.limits["notes"] or self.NOTES_CONTROL.search(n):
                return reply(400, "notes")
            rec["notes"] = n
        tz = r.get("timezone")
        if tz is not None and tz != "":
            if not isinstance(tz, str) or len(tz.encode()) > self.limits["timezone"] or not self.tz.fullmatch(tz):
                return reply(400, "timezone")
            rec["timezone"] = tz
        for text in (contact.get("name", ""), contact.get("github", ""), rec.get("interests_other", ""),
                     rec.get("notes", "")):
            if any(rx.search(text) for _, rx in self.secrets):
                return reply(400, "secret")
        setup = {}
        if isinstance(r.get("setup"), dict):
            for k in self.setup_keys:
                if k in r["setup"]:
                    v = self.setup_value(r["setup"][k])
                    if v is not None:
                        setup[k] = v
        rec["setup"] = setup
        if isinstance(r.get("version"), str) and self.VERSION.fullmatch(r["version"]):
            rec["version"] = r["version"]
        li = r.get("link_install_id")
        if isinstance(li, str) and self.uuid.fullmatch(li.lower()):
            rec["link_install_id"] = li.lower()
        li = r.get("leave_terms")
        terms_asked = type(li) is int and li == 1
        if self.corrupt:
            return reply(500, "store")
        old = testers.get(tid) if isinstance(testers.get(tid), dict) else None
        if old is None:
            if len(testers) >= self.max_records:
                return reply(503, "full")
            g = dict(self.db.get("guard") or {"day": "", "new": 0})
            if g.get("day") != self.today or "new" not in g:
                g = {"day": self.today, "new": 0}
            if int(g["new"]) >= self.max_new:
                return reply(429, "busy")
            g["new"] = int(g["new"]) + 1
            self.db["guard"] = g
        rec["created"] = old["created"] if old and "created" in old else self.now
        rec["updated"] = self.now
        terms = bool(old.get("leave_terms")) if old is not None else terms_asked
        ref = ""
        if terms:
            rec["leave_terms"] = 1
            rec["signup_ref"] = old["signup_ref"] if old is not None and isinstance(old.get("signup_ref"), str) else secrets.token_hex(16)
            if old is not None and "grant" in old:
                rec["grant"] = old["grant"]
            ref = rec["signup_ref"]
        testers[tid] = rec
        out = reply(200, extra={"leave_terms": True} if terms else None)
        if old is None:                               # answered first, then the key (tester_key)
            self.tester_key(email, tid, ref, rec["created"])
        return out


@pytest.fixture
def server() -> _Receiver:
    return _Receiver(_php())


def _via(server: _Receiver):
    return lambda url, raw: server.handle(raw)


def test_the_port_is_held_to_the_php_source_and_to_tester_py():
    src = _php()
    assert _php_list(src, "INTERESTS") == list(tester.INTERESTS)
    assert _php_list(src, "SETUP_KEYS") == list(tester.SETUP_KEYS)
    assert _php_limits(src) == {k: v for k, v in tester.LIMITS.items() if k != "github"}
    assert _php_anchored(_php_string(src, "EMAIL_RX")) == tester.EMAIL_PATTERN
    assert _php_anchored(_php_string(src, "GITHUB_RX")) == tester.GITHUB_PATTERN
    assert _php_anchored(_php_string(src, "TIMEZONE_RX")) == tester.TIMEZONE_PATTERN
    assert _php_secrets(src) == list(tester.SECRET_PATTERNS)
    assert f"$MAX = {tester.MAX_BYTES};" in src
    # 30: 2026-10-16, "no more than 30 testers right now" (the 30th
    # switches the tester offer off, tester_offer_full).
    assert "$MAX_RECORDS = 30;" in src and "$MAX_NEW_PER_DAY = 100;" in src
    assert f"'/^{tester._SETUP_STR_PATTERN}$/D'" in src and f"'/^{tester._SETUP_SUBKEY_PATTERN}$/D'" in src
    assert "count($v) > 12" in src and "1000000" in src
    # The port's own fixed patterns are the PHP's.
    for php_rx in ("'/[\\x00-\\x1f\\x7f]/'", "'/[\\x00-\\x08\\x0b-\\x1f\\x7f]/'", "'/^[A-Za-z0-9._+-]{1,32}$/D'"):
        assert php_rx in src, php_rx


def test_the_server_keeps_no_ip_no_agent_and_nothing_of_the_report():
    src = _php()
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("//"))
    # No address is read anywhere, leave_preview's counts (preview_allowed, C6) included: they are per sign-up only.
    for banned in ("REMOTE_ADDR", "HTTP_USER_AGENT", "HTTP_X_FORWARDED", "getallheaders",
                   "apache_request_headers", "HTTP_CLIENT_IP", "HTTP_CF_CONNECTING_IP", "padspan-telemetry", "installs.json"):
        assert banned not in code, f"tester.php reaches for {banned}"
    assert set(re.findall(r"\$_SERVER\['(\w+)'\]", code)) == {"REQUEST_METHOD"}, "tester.php reads a request header"
    # preview_allowed keeps a sign-up's count only under hash_hmac with the day's own random key, never the tester_id.
    m = re.search(r"function preview_allowed\(\$dir, \$id, \$per_id, \$cap\) \{(.*?)\n\}", code, re.S)
    assert m, "preview_allowed() is gone from tester.php"
    fn = m.group(1)
    assert "'key' => bin2hex(random_bytes(16))" in fn and "($c['day'] ?? '') !== $today" in fn, "the key is not the day's own"
    assert "$hid = hash_hmac('sha256', $id, $c['key']);" in fn and len(re.findall(r"\$id\b", fn)) == 1, "the id kept unhashed"
    assert fn.count("fwrite(") == 1 and "fwrite($h, json_encode($c));" in fn
    assert set(re.findall(r"\$c\['(\w+)'\]\[(\$\w+)\]", fn)) == {("id", "$hid")}, "a count kept under something else"
    assert "$DIR = __DIR__ . '/../../../private/padspan-testers';" in code
    assert "flock($h, LOCK_EX)" in code and "$dir . '/testers.json'" in code
    # A withdrawal leaves exactly the id and the time behind — nothing that says who.
    m = re.search(r"withdrawals\.log',\s*json_encode\(array\((.*?)\)\)", code, re.S)
    assert m and set(re.findall(r"'(\w+)' =>", m.group(1))) == {"tester_id", "withdrawn_at"}, m
    assert "$_SERVER['REQUEST_METHOD'] !== 'POST'" in code
    # And the report's receiver never looks at the sign-ups.
    assert "padspan-testers" not in (_ROOT / "server" / "telemetry.php").read_text(encoding="utf-8")


def test_the_tester_key_reads_the_secret_where_the_licence_server_keeps_it():
    # On 2026-10-30 the licence server's ADMIN_SECRET moved out of license/index.php
    # into private/license-config.php. tester.php kept reading index.php, found
    # nothing, and the next sign-up (2026-11-07) got "Tester key needs you", no key.
    src = _php()
    m = re.search(r"function licence_secret\(\) \{(.*?)\n\}", src, re.S)
    assert m, "licence_secret() is gone from tester.php"
    places = re.findall(r"__DIR__ \. '([^']+)'", m.group(1))
    assert places == ["/../../../private/license-config.php", "/../../license/index.php"], places
    # Loaded the way the licence server loads it, before any reading of text, and
    # quietly, in this order: output caught, the config in its own scope with any
    # exception caught, the output dropped, and only then the constant read.
    body = "\n".join(ln for ln in m.group(1).splitlines() if not ln.lstrip().startswith("//"))
    steps = ("if (!defined('ADMIN_SECRET') && is_readable($cfg)) {", "ob_start();",
             "try { (static function ($f) { include_once $f; })($cfg); } catch (\\Throwable $e) { }",
             "ob_end_clean();", "if (defined('ADMIN_SECRET')", "foreach (array($cfg")
    at = [body.find(step) for step in steps]
    assert -1 not in at and at == sorted(at), dict(zip(steps, at))
    rx = re.search(r'preg_match\("/(.+?)/", \$src, \$m\)', body)
    hit = rx and re.search(rx.group(1), "<?php\nconst ADMIN_SECRET='x';\n")
    assert hit and hit.group(1) == "x", "the pattern no longer reads private/license-config.php's line"
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("//"))
    assert "$secret = licence_secret();" in code


def test_the_self_check_runs_only_on_the_command_line_and_names_no_one():
    # The nightly pull runs `php tester.php selfcheck` as www-data; a web request
    # (PHP_SAPI fpm-fcgi) never reaches it, and its one line carries yes/no, a
    # count and statuses by tester_id - never an address, a key or the secret.
    src = _php()
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("//"))
    cli = ("if (PHP_SAPI === 'cli' && !isset($_SERVER['REQUEST_METHOD'])) "
           "{ exit(tester_selfcheck($DIR, isset($argv) ? $argv : array())); }")
    assert code.count("tester_selfcheck(") == 2, "tester_selfcheck() is called from somewhere else too"
    assert code.index(cli) < code.index("header('Content-Type: application/json');")
    m = re.search(r"function tester_selfcheck\(\$dir, \$args\) \{(.*?)\n\}", code, re.S)
    assert m, "tester_selfcheck() is gone from tester.php"
    fn = m.group(1)
    assert "$args[1] !== 'selfcheck'" in fn and fn.count("echo ") == 1
    said = re.search(r"echo json_encode\(array\((.*?)\)\) \. \"\\n\";", fn, re.S)
    assert said and set(re.findall(r"'(\w+)' =>", said.group(1))) == {"ok", "secret", "lookup", "testers", "status"}
    assert "$email" not in said.group(1) and "'secret' => $secret !== ''," in said.group(1), "the line could carry the secret"
    assert set(re.findall(r"\$status\[([^\]]*)\]", fn)) == {"$id"}, "statuses keyed by something other than tester_id"
    # And a status is only ever one of the fixed words, never something from the record.
    assert set(re.findall(r"\$status\[\$id\] = ([^;]+);", fn)) == {"'noemail'", "'error'", "$s"}
    assert set(re.findall(r"\$s = ([^;]+);", fn)) == {"'none'", "'keyed'", "'pro'"}
    assert fn.count("$status[") == 3 and len(re.findall(r"\$s\b", fn)) == 4, "a status is written some other way"
    # Ok means the key path works; a tester waiting or on paid Pro doesn't make it fail.
    assert "$ok = $secret !== '' && $lookup && !in_array('error', $status, true);" in fn
    assert "if ($plan === 'pro' && empty($l['expired'])) { $s = 'pro'; }" in fn, "an expired Pro must read as no key"
    # The statuses it can give are the ones the pull knows how to say.
    given = set(re.findall(r"\$(?:s|status\[\$id\]) = '(\w+)';", fn))
    assert given == {"none", "keyed", "pro", "noemail", "error"}, given
    known = re.search(r"KEY = \{(.*?)\}", _notice_script(), re.S)
    assert known and set(re.findall(r'"(\w+)":', known.group(1))) | {"error"} == given


def test_what_the_integration_sends_the_server_takes_whole(monkeypatch, server):
    h = _house()
    _wire(monkeypatch, _via(server))
    _run(tester.sign_up(h, _form(interests=["wled", "other"], interests_other="Zigbee", link_reports=True,
                                 setup_keys=list(tester.SETUP_KEYS))))
    tid = _record(h)["tester_id"]
    rec = server.db["testers"][tid]
    assert rec["contact"] == {"email": "tester@example.com", "github": "octo-cat", "name": "Octo"}
    assert rec["interests"] == ["wled", "other"] and rec["interests_other"] == "Zigbee"
    assert rec["notes"] == _GOOD["notes"] and rec["timezone"] == _TZ and rec["link_install_id"] == _INSTALL_ID
    lines = {ln["key"]: ln["value"] for ln in _run(tester.setup_lines(h))}
    assert rec["setup"] == lines, "the server dropped a setup line the integration sent"
    assert rec["created"] == rec["updated"] == server.now
    # Unticking the link and clearing the notes: an update replaces the record whole.
    _run(tester.sign_up(h, _form(notes="", link_reports=False)))
    rec = server.db["testers"][tid]
    assert "link_install_id" not in rec and "notes" not in rec and "interests_other" not in rec
    assert server.db["guard"]["new"] == 1, "an update counted as a new sign-up"
    # And withdrawing: gone there, a log line with nothing that says who, gone here.
    _run(tester.withdraw(h))
    assert tid not in server.db["testers"] and _record(h) == {}
    assert server.log == [{"tester_id": tid, "withdrawn_at": server.now}]


def test_the_server_refuses_what_the_integration_would_never_send(server):
    tid = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e10"
    good = {"schema": 1, "action": "signup", "tester_id": tid, "contact": {"email": "a@example.com"},
            "interests": ["wled"], "setup": {}, "consent": True, "version": "0.38.85", "day": "2026-09-28"}
    raw = lambda d: json.dumps(d).encode()
    cases = [
        ({**good, "consent": False}, 400, "consent"), ({**good, "consent": 1}, 400, "consent"),
        ({k: v for k, v in good.items() if k != "consent"}, 400, "consent"),
        ({**good, "contact": {"email": "nope"}}, 400, "email"), ({**good, "contact": ["a@example.com"]}, 400, "email"),
        ({**good, "schema": 2}, 400, "schema"), ({**good, "schema": True}, 400, "schema"),
        ({**good, "action": "delete_all"}, 400, "action"), ({**good, "tester_id": "../../etc"}, 400, "id"),
        ({**good, "notes": "PSPAN-AAAA-BBBB-CCCC"}, 400, "secret"),
        ({**good, "notes": "k " + "ab" * 16}, 400, "secret"),
        ({**good, "contact": {"email": "a@example.com", "name": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk"}}, 400, "secret"),
        ({**good, "notes": "n" * 501}, 400, "notes"),
        ({**good, "contact": {"email": "a@example.com", "github": "bad--name"}}, 400, "github"),
        ({**good, "timezone": "Mars Base"}, 400, "timezone"),
    ]
    for body, code, why in cases:
        assert server.handle(raw(body)) == (code, {"ok": False, "why": why}), body
    assert server.handle(b"[1, 2]")[1]["why"] == "json"
    assert server.handle(b"not json")[1]["why"] == "json"
    assert server.handle(raw(good), method="GET")[0] == 405
    assert server.handle(raw({**good, "notes": "x" * 5000}))[0] == 413
    assert server.db.get("testers", {}) == {}, "a refused sign-up was stored"


def test_the_server_drops_what_it_does_not_know(server):
    tid = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e10"
    body = {"schema": 1, "action": "signup", "tester_id": tid.upper(), "consent": True,
            "contact": {"email": "a@example.com", "phone": "+1 604 555 0100"},
            "interests": ["wled", "port_scanning", 7], "interests_other": "ignored without other",
            "setup": {"floors": 3, "rooms": True, "wled_outputs": {"type_45": 1, "Bad Key": 2},
                      "scanners": {"ip_known": 2}, "home_address": "1 Main St", "tier": "pro<script>"},
            "ip": "203.0.113.9", "user_agent": "curl", "version": "0.38.85",
            "link_install_id": "not-a-uuid"}
    assert server.handle(json.dumps(body).encode()) == (200, {"ok": True})
    rec = server.db["testers"][tid]
    assert set(rec) == {"tester_id", "contact", "interests", "setup", "version", "created", "updated"}
    assert rec["contact"] == {"email": "a@example.com"} and rec["interests"] == ["wled"]
    assert rec["setup"] == {"floors": 3, "scanners": {"ip_known": 2}}


def test_the_abuse_guard(server):
    raw = lambda tid: json.dumps({"schema": 1, "action": "signup", "tester_id": tid, "consent": True,
                                  "contact": {"email": "a@example.com"}}).encode()
    ids = [f"00000000-0000-4000-8000-{i:012d}" for i in range(102)]
    cap = server.max_records          # the list's own cap (30), read from tester.php
    server.max_records = 10_000       # room to reach the day's limit first
    for tid in ids[:100]:
        assert server.handle(raw(tid))[0] == 200
    assert server.handle(raw(ids[100])) == (429, {"ok": False, "why": "busy"})
    assert server.handle(raw(ids[5]))[0] == 200, "an update is not a new sign-up"
    server.today = "2026-09-29"
    assert server.handle(raw(ids[100]))[0] == 200, "the day's count did not reset"
    server.max_records = cap
    server.db["testers"] = {f"10000000-0000-4000-8000-{i:012d}": {"created": "x"} for i in range(cap)}
    assert server.handle(raw(ids[101])) == (503, {"ok": False, "why": "full"})
    assert cap == 30


def test_an_unreadable_server_list_changes_nothing_and_the_sign_up_stays_here(monkeypatch, server):
    h = _house(_SIGNUP)
    _wire(monkeypatch, _via(server))
    server.corrupt = True
    with pytest.raises(tester.TesterError):
        _run(tester.withdraw(h))
    assert _record(h) == _SIGNUP and server.log == []


# ═══ 8b. leaving early, and free offers in a row (the owner, 2026-12-06 and 2026-12-22) ════════════════════════

def _licence(answers: dict):
    """The licence server: {action: answer dict, or a function (fields) -> answer}; anything else, no answer."""
    def call(action, fields):
        a = answers.get(action)
        return a(fields) if callable(a) else a
    return call


class _Keys:
    """The licence server's side of tester keys as tester.php meets it (license/index.php's own tests run the real
    one): staff_lookup lists an email's keys; issue gives a tester key and a grant number, keeping the sign-up's
    reference with it when asked on the terms; tester_leave answers only for the grant that reference got (and that
    grant number, when sent), else not_this_signup and nothing about any key."""

    def __init__(self):
        self.held: dict[str, list[dict]] = {}
        self.grants: dict[int, str | None] = {}

    def __call__(self, action, f):
        if action == "staff_lookup":
            return {"ok": True, "licenses": list(self.held.get(f["email"], []))}
        if action == "issue":
            self.held.setdefault(f["email"], []).append({"plan": "tester", "expired": 0})
            gid = len(self.grants) + 1
            self.grants[gid] = f.get("signup") if f.get("leave_terms") == 1 else None
            return {"ok": True, "expires_at": "2028-12-22 12:00:00", "grant": gid}
        if action == "tester_leave":
            if not [i for i, ref in self.grants.items() if ref and ref == f.get("signup") and f.get("grant", i) == i]:
                return {"ok": True, "change": False, "why": "not_this_signup"}
            return {"ok": True, "change": True, "expires_at": "2027-01-05 12:00:00", "was": "2028-12-22 12:00:00",
                    "why": "within_2_weeks"}
        return None


def _signup_raw(tid: str, email: str, terms: bool = True) -> bytes:
    return json.dumps({"schema": 1, "action": "signup", "tester_id": tid, "consent": True, "contact": {"email": email},
                       **({"leave_terms": 1} if terms else {})}).encode()


def test_a_sign_up_is_on_the_early_leave_terms_only_when_its_form_drew_them(monkeypatch, server):
    """B2: the form says it showed the terms (terms_shown); a tab opened before them, or a form whose terms could not
    load (pro_invite.js), says nothing, and its sign-up is on the old terms. An update never moves terms."""
    w = _wire(monkeypatch, _via(server))
    old_tab = _house()
    _run(tester.sign_up(old_tab, _form()))
    tid = _record(old_tab)["tester_id"]
    assert "leave_terms" not in w.posts[-1][1] and "leave_terms" not in server.db["testers"][tid]
    assert "leave_terms" not in _record(old_tab)
    h = _house()
    _run(tester.sign_up(h, _form(terms_shown=True)))
    assert w.posts[-1][1]["leave_terms"] == 1 and server.db["testers"][_record(h)["tester_id"]]["leave_terms"] == 1
    assert _record(h)["leave_terms"] is True
    _run(tester.sign_up(old_tab, _form(terms_shown=True, notes="")))
    assert w.posts[-1][1]["action"] == "update" and "leave_terms" not in w.posts[-1][1]
    assert "leave_terms" not in server.db["testers"][tid] and "leave_terms" not in _record(old_tab)
    # The command's form: a message without terms_shown (an older tab's) reads False.
    from custom_components.padspan_ha import ws_tester as W
    (k,) = [k for k in W._FORM if str(getattr(k, "schema", k)) == "terms_shown"]
    assert k.default() is False


def test_the_terms_their_reference_and_grant_are_set_by_the_first_sign_up_and_never_moved(monkeypatch, server):
    h = _house()
    _wire(monkeypatch, _via(server))
    server.licence = _Keys()
    _run(tester.sign_up(h, _form(terms_shown=True)))
    tid = _record(h)["tester_id"]
    rec = server.db["testers"][tid]
    ref = rec["signup_ref"]
    assert rec["leave_terms"] == 1 and re.fullmatch(r"[0-9a-f]{32}", ref) and rec["grant"] == 1
    assert [f for a, f in server.asked if a == "issue"] == [{"email": "tester@example.com", "plan": "tester", "product": "padspan",
                                                             "email_it": 1, "leave_terms": 1, "signup": ref}]
    assert "signup_ref" not in _record(h) and "grant" not in _record(h), "this Home Assistant never needs them"
    _run(tester.sign_up(h, _form(notes="")))                       # an update: all three as the first sign-up set them
    rec = server.db["testers"][tid]
    assert (rec["leave_terms"], rec["signup_ref"], rec["grant"]) == (1, ref, 1) and _record(h)["leave_terms"] is True
    # A sign-up from before the terms (an older PadSpan sent none) stays on its terms, whatever an update sends.
    old = _house(_SIGNUP)
    server.db["testers"][_TESTER_ID] = {"tester_id": _TESTER_ID, "contact": {"email": _EMAIL}, "created": "2026-09-20T10:00:00+00:00"}
    raw = json.dumps({"schema": 1, "action": "update", "tester_id": _TESTER_ID, "consent": True,
                      "contact": {"email": _EMAIL}, "leave_terms": 1}).encode()
    assert server.handle(raw) == (200, {"ok": True}) and "leave_terms" not in server.db["testers"][_TESTER_ID]
    _run(tester.sign_up(old, _form(terms_shown=True)))
    assert "leave_terms" not in server.db["testers"][_TESTER_ID] and "leave_terms" not in _record(old)
    assert "signup_ref" not in server.db["testers"][_TESTER_ID]
    # Only the number 1 asks for them.
    for i, odd in enumerate((True, "1", 1.0, 2)):
        tid2 = f"0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e2{i}"
        body = {"schema": 1, "action": "signup", "tester_id": tid2, "consent": True, "contact": {"email": "a@example.com"},
                "leave_terms": odd}
        assert server.handle(json.dumps(body).encode()) == (200, {"ok": True}), odd
        assert "leave_terms" not in server.db["testers"][tid2] and "signup_ref" not in server.db["testers"][tid2], odd


def test_leaving_shortens_only_the_key_this_sign_up_got(monkeypatch, server):
    """A1: the leave is for the grant this sign-up got (its reference, and its grant number), never the email's latest
    tester key. A second Home Assistant, a stranger typing the tester's email, a re-sign-up after leaving: each is
    "already keyed", so it gets no key of its own, and leaving changes none and its preview says nothing of one. A
    sign-up whose email an update changed leaves with the key it got. The email never goes to tester_leave."""
    keys = server.licence = _Keys()
    _wire(monkeypatch, _via(server))
    first = _house()
    _run(tester.sign_up(first, _form(terms_shown=True)))
    tid = _record(first)["tester_id"]
    ref, grant = server.db["testers"][tid]["signup_ref"], server.db["testers"][tid]["grant"]
    second_home, stranger = _house(), _house()
    _run(tester.sign_up(second_home, _form(terms_shown=True)))
    _run(tester.sign_up(stranger, _form(terms_shown=True, name="Not Octo", github="")))
    assert server.notes.count("Tester signed up (already keyed)") == 2 and len(keys.grants) == 1
    _run(tester.sign_up(first, _form(email="someone-else@example.com")))          # an update changes the email
    nothing = {"key": {"change": False, "expires_at": ""}}
    for h in (second_home, stranger):
        o = server.db["testers"][_record(h)["tester_id"]]
        assert o["signup_ref"] != ref and "grant" not in o
        assert _run(tester.leave_preview(h)) == nothing
        assert _run(tester.withdraw(h)) == nothing
    assert _run(tester.leave_preview(first))["key"]["change"] is True
    assert server.asked[-1] == ("tester_leave", {"signup": ref, "grant": grant, "signed_up": "2026-09-28 12:00:00", "dry": 1})
    assert _run(tester.withdraw(first)) == {"key": {"change": True, "expires_at": "2027-01-05 12:00:00"}}
    assert server.asked[-1] == ("tester_leave", {"signup": ref, "grant": grant, "signed_up": "2026-09-28 12:00:00",
                                                 "left_at": "2026-09-28 12:00:00"})
    # Signing up again after leaving: already keyed, so no key of its own; leaving again changes nothing.
    _run(tester.sign_up(first, _form(terms_shown=True)))
    again = server.db["testers"][_record(first)["tester_id"]]
    assert again["signup_ref"] != ref and "grant" not in again and len(keys.grants) == 1
    assert _run(tester.leave_preview(first)) == nothing and _run(tester.withdraw(first)) == nothing
    leaves = [f for a, f in server.asked if a == "tester_leave"]
    assert len(leaves) == 8 and not [f for f in leaves if "email" in f], leaves
    # Each that left without a key of its own told the developer, in case one goes out by hand later.
    assert server.notes.count("Tester left before their key") == 3


def test_leaving_on_the_terms_says_the_keys_new_end_first_and_shortens_it(monkeypatch, server):
    h = _house()
    w = _wire(monkeypatch, _via(server))
    server.licence = _Keys()
    _run(tester.sign_up(h, _form(terms_shown=True)))
    tid = _record(h)["tester_id"]
    ref = server.db["testers"][tid]["signup_ref"]
    pv = _run(tester.leave_preview(h))
    assert pv == {"key": {"change": True, "expires_at": "2027-01-05 12:00:00"}}
    assert server.asked[-1] == ("tester_leave", {"signup": ref, "grant": 1, "signed_up": "2026-09-28 12:00:00", "dry": 1})
    assert tid in server.db["testers"] and w.posts[-1][1] == {"schema": 1, "action": "leave_preview", "tester_id": tid}
    left = _run(tester.withdraw(h))
    assert left == pv and _record(h) == {} and tid not in server.db["testers"]
    assert server.asked[-1] == ("tester_leave", {"signup": ref, "grant": 1, "signed_up": "2026-09-28 12:00:00",
                                                 "left_at": "2026-09-28 12:00:00"})
    assert server.notes == ["Tester key sent"] and server.log == [{"tester_id": tid, "withdrawn_at": server.now}]


def test_a_key_that_could_not_be_shortened_never_keeps_the_sign_up_and_says_how_by_hand(monkeypatch, server):
    h = _house()
    _wire(monkeypatch, _via(server))
    server.licence = _licence({"staff_lookup": {"ok": True, "licenses": []}, "issue": {"ok": True, "grant": 7}})
    _run(tester.sign_up(h, _form(terms_shown=True)))
    tid = _record(h)["tester_id"]
    ref = server.db["testers"][tid]["signup_ref"]
    assert _run(tester.leave_preview(h)) == {"key": None}, "no answer: the confirm says the rule, not a date"
    assert _run(tester.withdraw(h)) == {"key": None}
    assert tid not in server.db["testers"] and _record(h) == {} and server.notes[-1] == "Tester left: key needs you"
    # The note says how to do it by hand: the sign-up's reference, its grant, when it signed up and when it left.
    body = server.note_bodies[-1]
    for line in ("email    : tester@example.com", f"signup   : {ref}", "grant    : 7", "signed_up: 2026-09-28 12:00:00",
                 "left_at  : 2026-09-28 12:00:00"):
        assert line in body, body


def _withdraw_raw(tid: str) -> bytes:
    return json.dumps({"schema": 1, "action": "withdraw", "tester_id": tid}).encode()


def test_a_tester_who_leaves_while_the_key_goes_out_still_gets_the_shorter_key(server):
    """Round 3, B1: tester.php answers first and asks for the key after, so Stop can come before the key went out. The
    withdrawal then finds no key of its own; the key, once issued, finds the sign-up gone (or another sign-up's in its
    place) and is shortened at once, counted from when they left (their line in withdrawals.log), not two years on."""
    tid = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e51"
    keys, stop = _Keys(), []

    def licence(action, f):
        if action == "issue" and stop:
            stop.pop()()                              # "Stop being a tester" while the key goes out
        return keys(action, f)
    server.licence = licence
    said = {}

    def leave():
        server.now = "2026-09-28T12:05:00+00:00"
        said["stop"] = server.handle(_withdraw_raw(tid))
    stop.append(leave)
    assert server.handle(_signup_raw(tid, "early@example.com")) == (200, {"ok": True, "leave_terms": True})
    assert said["stop"] == (200, {"ok": True, "leave_terms": True, "key": {"change": False}}), "the withdrawal found no key"
    assert tid not in server.db["testers"] and server.log == [{"tester_id": tid, "withdrawn_at": "2026-09-28T12:05:00+00:00"}]
    ref = keys.grants[1]
    leaves = [f for a, f in server.asked if a == "tester_leave"]
    assert leaves == [{"signup": ref, "signed_up": "2026-09-28 12:00:00", "left_at": "2026-09-28 12:05:00"},
                      {"signup": ref, "signed_up": "2026-09-28 12:00:00", "grant": 1, "left_at": "2026-09-28 12:05:00"}], leaves
    assert server.notes == ["Tester left before their key", "Tester key sent"]
    assert "so it was shortened at once: it now ends 2027-01-05 12:00:00." in server.note_bodies[1]
    # Withdrawn and signed up again on the same Home Assistant while the first key went out: the record is another
    # sign-up's now, so the first one's key is shortened all the same, and the new sign-up keeps none of it.
    server.now, server.log, server.notes = "2026-09-28T12:00:00+00:00", [], []
    tid2 = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e52"

    def again():
        server.now = "2026-09-28T12:07:00+00:00"
        server.handle(_withdraw_raw(tid2))
        server.offer_on = False                       # the new sign-up's own key is no part of this
        server.handle(_signup_raw(tid2, "again@example.com"))
    stop.append(again)
    server.handle(_signup_raw(tid2, "again@example.com"))
    rec = server.db["testers"][tid2]
    first = keys.grants[2]
    assert rec["signup_ref"] != first and rec.get("grant") != 2
    assert [f for a, f in server.asked if a == "tester_leave"][-1] == {"signup": first, "signed_up": "2026-09-28 12:00:00", "grant": 2,
                                                                       "left_at": "2026-09-28 12:07:00"}


def test_a_tester_who_leaves_before_a_held_key_tells_the_developer_how_to_shorten_it(server):
    """Round 3, B1: past the day's automatic keys (or any key held back for the developer), a tester who leaves before
    it is issued by hand: the note gives the values to shorten it with if it is."""
    tid = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e53"
    server.licence = _Keys()
    server.keys = {"day": server.today, "sent": server.max_keys}
    server.handle(_signup_raw(tid, "capped@example.com"))
    ref = server.db["testers"][tid]["signup_ref"]
    assert server.notes == ["Tester key needs you"] and f"leave_terms=1, signup={ref}" in server.note_bodies[0]
    server.now = "2026-09-29T08:30:00+00:00"
    assert server.handle(_withdraw_raw(tid)) == (200, {"ok": True, "leave_terms": True, "key": {"change": False}})
    assert server.notes[-1] == "Tester left before their key"
    for line in ("email    : capped@example.com", f"signup   : {ref}", "grant    : (not known: leave it out)",
                 "signed_up: 2026-09-28 12:00:00", "left_at  : 2026-09-29 08:30:00"):
        assert line in server.note_bodies[-1], server.note_bodies[-1]
    # tester.php's own words for it say to shorten one issued by hand, with left_at.
    code = "\n".join(ln for ln in _php().splitlines() if not ln.lstrip().startswith("//"))
    note = code[code.index("tester_note('Tester left before their key'"):]
    note = note[:note.index("$values);")]
    assert "If you issue one by hand" in note and "action tester_leave" in note and "left_at" in note


def test_the_panel_hears_only_whether_the_key_changes_and_its_new_end(monkeypatch, server):
    """Round 3, B2: the preview and the withdrawal say whether the key changes and, only if it does, its new end; never
    why not, nor the key's end now, whatever the licence server answers."""
    tid = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e54"
    answer = {"ok": True, "change": False, "why": "kept", "expires_at": "2028-09-28 12:00:00", "was": "2028-09-28 12:00:00"}
    server.licence = _licence({"staff_lookup": {"ok": True, "licenses": []}, "issue": {"ok": True, "grant": 3},
                               "tester_leave": lambda f: answer})
    server.handle(_signup_raw(tid, "said@example.com"))
    preview = json.dumps({"schema": 1, "action": "leave_preview", "tester_id": tid}).encode()
    assert server.handle(preview) == (200, {"ok": True, "leave_terms": True, "key": {"change": False}})
    answer.update(change=True, why="within_2_weeks", expires_at="2026-10-12 12:00:00")
    assert server.handle(preview) == (200, {"ok": True, "leave_terms": True, "key": {"change": True, "expires_at": "2026-10-12 12:00:00"}})
    # And the integration keeps only those two, whatever reaches it.
    h = _house()
    _wire(monkeypatch, lambda url, raw: (200, {"ok": True, "leave_terms": True,
                                              "key": {"change": False, "expires_at": "2028-09-28 12:00:00", "why": "kept"}}))
    _run(tester.sign_up(h, _form(terms_shown=True)))
    assert _run(tester.leave_preview(h)) == {"key": {"change": False, "expires_at": ""}}
    assert _run(tester.withdraw(h)) == {"key": {"change": False, "expires_at": ""}}
    src = _php()
    assert "'key' => tester_said(tester_leave($rec, true))" in src and "'key' => tester_said($key)" in src


def _on_terms(server: _Receiver, tid: str) -> None:
    """A sign-up on the early-leave terms in the server's list, its key one that leaving would shorten."""
    server.db.setdefault("testers", {})[tid] = {"tester_id": tid, "contact": {"email": "p@example.com"},
                                                "created": "2026-09-27T12:00:00+00:00", "leave_terms": 1, "signup_ref": "ab" * 16}
    server.licence = _licence({"tester_leave": {"ok": True, "change": True, "expires_at": "2026-10-11 12:00:00"}})


def _ask_preview(server: _Receiver, tid: str):
    return server.handle(json.dumps({"schema": 1, "action": "leave_preview", "tester_id": tid}).encode())


def test_leave_previews_are_counted_for_each_sign_up_on_the_terms(server):
    """Round 3, C6, and the pre-deploy review's A1: a preview asks the licence server, so at most $MAX_PREVIEWS_PER_DAY
    a UTC day for one sign-up on the early-leave terms. Only such a sign-up is counted: its record is read first, so an
    id with none (made up, withdrawn, on the earlier terms) asks nothing and is never written down, and the counts can't
    grow with requests for sign-ups that don't exist. Kept under a keyed hash, never the id, and started again each
    day; no address is counted at all (one a client can set proves nothing)."""
    assert server.max_previews == 20 and "$MAX_PREVIEWS_PER_IP_DAY" not in _php()
    one = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e55"
    _on_terms(server, one)
    assert [_ask_preview(server, one)[0] for _ in range(20)] == [200] * 20
    assert _ask_preview(server, one) == (429, {"ok": False, "why": "busy"}), "the 21st for one sign-up"
    asked = len(server.asked)
    for i in range(500):                                               # sign-ups that don't exist: not counted
        assert _ask_preview(server, f"00000000-0000-4000-8055-{i:012d}") == (200, {"ok": True, "leave_terms": False})
    server.db["testers"]["0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e56"] = {"tester_id": "x", "created": "2026-09-27T12:00:00+00:00"}
    assert _ask_preview(server, "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e56") == (200, {"ok": True, "leave_terms": False})
    assert len(server.asked) == asked and len(server.previews["id"]) == 1, "only the one sign-up on the terms is counted"
    kept = json.dumps(server.previews)
    assert one not in kept and re.fullmatch(r"[0-9a-f]{32}", server.previews["key"])
    key = server.previews["key"]
    server.today = "2026-09-29"
    assert _ask_preview(server, one)[0] == 200 and server.previews["key"] != key, "a new day: new counts, a new key"
    src = "\n".join(ln for ln in _php().splitlines() if not ln.lstrip().startswith("//"))
    block = src[src.index("if ($action === 'leave_preview') {"):]
    assert block.index("tester_record(") < block.index("preview_allowed("), "counted before its record was read"
    assert block.index("empty($rec['leave_terms'])") < block.index("preview_allowed("), "a sign-up off the terms counted"


def test_leave_previews_keep_their_file_bounded_and_never_wait_on_it(server):
    """The pre-deploy review's A1: previews.json is bounded. It holds one UTC day (its first count starts it afresh,
    and the nightly self-check deletes one from an earlier day, C2), at most one count for each sign-up there can be in
    a day ($MAX_RECORDS + $MAX_NEW_PER_DAY: past that a new one is refused), and only its first 64 KB are read. Its lock
    is tried without waiting, a few times: held, the preview is refused (500) and no other action is touched."""
    cap = server.max_records + server.max_new
    assert cap == 130
    for i in range(cap):
        _on_terms(server, f"00000000-0000-4000-8066-{i:012d}")
        assert _ask_preview(server, f"00000000-0000-4000-8066-{i:012d}")[0] == 200
    assert len(server.previews["id"]) == cap
    late = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e57"
    _on_terms(server, late)
    assert _ask_preview(server, late) == (429, {"ok": False, "why": "busy"}), "past the cap, a new sign-up is refused"
    assert _ask_preview(server, "00000000-0000-4000-8066-000000000000")[0] == 200, "one already counted goes on"
    assert len(server.previews["id"]) == cap
    code = "\n".join(ln for ln in _php().splitlines() if not ln.lstrip().startswith("//"))
    fn = re.search(r"function preview_allowed\(\$dir, \$id, \$per_id, \$cap\) \{(.*?)\n\}", code, re.S).group(1)
    assert "$ok = $n < $per_id && ($n > 0 || count($c['id']) < $cap);" in fn
    assert "preview_allowed($DIR, $id, $MAX_PREVIEWS_PER_DAY, $MAX_RECORDS + $MAX_NEW_PER_DAY)" in code
    assert "stream_get_contents($h, 65536)" in fn and "stream_get_contents($h)" not in fn, "read whole, however big"
    # One day only: anything not today's (or not whole) is replaced, never added to.
    assert "$c = array('day' => $today, 'key' => bin2hex(random_bytes(16)), 'id' => array());" in fn
    # The lock: tried without blocking, at most 6 times 20 ms apart; held, null (500, "could not check"), never a wait.
    assert "flock($h, LOCK_EX | LOCK_NB)" in fn and "flock($h, LOCK_EX)" not in fn and "usleep(20000)" in fn
    assert "if (!$got) { fclose($h); return null; }" in fn
    block = code[code.index("if ($action === 'leave_preview') {"):code.index("if ($action === 'withdraw') {")]
    assert "if ($allowed === null) { reply(500, 'store'" in block
    assert code.count("previews.json") == 3, "previews.json touched outside preview_allowed and the self-check"


def test_the_nightly_self_check_deletes_an_earlier_days_preview_counts():
    """The pre-deploy review's C2: the day's random key and hashes stayed in previews.json until a later day's first
    preview. The nightly self-check now deletes a previews.json that is not today's (UTC), under its lock without
    waiting: one a preview holds right now is today's and is left. The privacy texts say so."""
    code = "\n".join(ln for ln in _php().splitlines() if not ln.lstrip().startswith("//"))
    fn = re.search(r"function tester_selfcheck\(\$dir, \$args\) \{(.*?)\n\}", code, re.S).group(1)
    assert fn.index("$args[1] !== 'selfcheck'") < fn.index("$pf = $dir . '/previews.json';") < fn.index("licence_secret()")
    assert "$ph = @fopen($pf, 'r');" in fn and "flock($ph, LOCK_EX | LOCK_NB)" in fn
    assert "if (!is_array($p) || ($p['day'] ?? '') !== gmdate('Y-m-d')) { @unlink($pf); }" in fn
    head = " ".join(ln.lstrip(" /") for ln in _php().splitlines()[:75] if ln.startswith("//"))
    head = " ".join(head.split())
    assert "each under hash_hmac with a random key made for that day, never a tester_id itself; the nightly self-check " \
           "deletes it once that day is over (a preview on a later day replaces it sooner)." in head
    en = (_ROOT / "docs" / "manual" / "24-privacy.md").read_text(encoding="utf-8")
    de = (_ROOT / "docs" / "manual" / "de" / "24-privacy.md").read_text(encoding="utf-8")
    assert "deletes the counts and the key once the day is over" in " ".join(en.split())
    assert "löscht die Zählung und den Schlüssel, sobald der Tag vorbei ist" in " ".join(de.split())
    for text in (en, de):
        assert "internet address" not in text and "Internetadresse" not in text, "the manual still says an address is counted"


def test_a_sign_up_from_before_the_terms_leaves_as_it_always_did(monkeypatch, server):
    h = _house(_SIGNUP)
    w = _wire(monkeypatch, _via(server))
    server.db["testers"] = {_TESTER_ID: {"tester_id": _TESTER_ID, "contact": {"email": _EMAIL}, "created": "2026-09-20T10:00:00+00:00"}}
    server.licence = _licence({"tester_leave": {"ok": True, "change": True, "expires_at": "2027-01-05 12:00:00"}})
    assert _run(tester.leave_preview(h)) == {} and w.posts == [], "nothing asked for a sign-up without the terms"
    assert _run(tester.withdraw(h)) == {} and not [a for a, _ in server.asked if a == "tester_leave"]
    assert _TESTER_ID not in server.db["testers"]
    # tester.php's own answer to a preview for it: no terms.
    raw = json.dumps({"schema": 1, "action": "leave_preview", "tester_id": _TESTER_ID}).encode()
    assert server.handle(raw) == (200, {"ok": True, "leave_terms": False})


def test_a_sign_up_past_two_free_offers_is_answered_as_any_other(monkeypatch, server):
    """B1: an answer never says what an email has had. A sign-up whose email is past 2 free offers in a row is kept and
    answered as any other, counted under the day's cap; the licence server refuses its key and the developer is told
    (with override=1 and the terms, to issue it by hand)."""
    server.licence = _licence({"staff_lookup": {"ok": True, "licenses": []},
                               "issue": lambda f: {"error": "this email has had 2 free offers in a row", "status": "free_offers_used"}
                               if f["email"] == "used@example.com" else {"ok": True, "grant": 1}})
    used = server.handle(_signup_raw("0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e31", "used@example.com"))
    fresh = server.handle(_signup_raw("0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e32", "fresh@example.com"))
    assert used == fresh == (200, {"ok": True, "leave_terms": True})
    assert len(server.db["testers"]) == 2 and server.db["guard"]["new"] == 2, "the refused one is not counted under the cap"
    assert "free_offers" not in [a for a, _ in server.asked]
    assert server.notes == ["Tester key needs you", "Tester key sent"]
    ref = server.db["testers"]["0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e31"]["signup_ref"]
    assert "override=1" in server.note_bodies[0] and f"leave_terms=1, signup={ref}" in server.note_bodies[0]
    assert "used@example.com" in server.note_bodies[0]
    # Through the integration it is a sign-up like any other.
    h = _house()
    _wire(monkeypatch, _via(server))
    _run(tester.sign_up(h, _form(email="used@example.com", terms_shown=True)))
    assert tester.signed_up(_record(h)) and _record(h)["leave_terms"] is True


def test_the_issue_by_hand_note_carries_the_terms_when_they_were_shown(server):
    server.offer_on = False                                             # no key goes by itself: the developer decides
    on, off = "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e41", "0b1e3f6e-9c1a-4e0b-8a44-5a8c1f7d2e42"
    server.handle(_signup_raw(on, "on@example.com"))
    server.handle(_signup_raw(off, "off@example.com", terms=False))
    ref = server.db["testers"][on]["signup_ref"]
    assert f"(licence API, plan tester, leave_terms=1, signup={ref})." in server.note_bodies[0]
    assert "(licence API, plan tester)." in server.note_bodies[1] and "leave_terms" not in server.note_bodies[1]


def test_the_withdrawal_command_says_the_keys_end_and_refreshes_the_licence(monkeypatch, server):
    from custom_components.padspan_ha import ws_tester as W
    h = _house()
    _wire(monkeypatch, _via(server))
    server.licence = _Keys()
    _run(tester.sign_up(h, _form(terms_shown=True)))
    sent = {}
    conn = SimpleNamespace(send_error=lambda i, code, m: sent.update(code=code, message=m),
                           send_result=lambda i, r: sent.update(result=r))
    _run(W.ws_tester_leave_preview(h, conn, {"id": 1, "type": "padspan_ha/tester_leave_preview"}))
    assert sent["result"]["key"]["expires_at"] == "2027-01-05 12:00:00"
    h.async_create_task.reset_mock()
    _run(W.ws_tester_withdraw(h, conn, {"id": 2, "type": "padspan_ha/tester_withdraw"}))
    assert sent["result"]["ok"] is True and sent["result"]["key"]["change"] is True
    assert sent["result"]["status"]["signed_up"] is False
    assert h.async_create_task.call_count == 1, "the licence is asked again at once for the new end"


def test_tester_php_says_the_terms_and_shortens_only_after_the_delete():
    src = _php()
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("//"))
    wd = code[code.index("if ($action === 'withdraw') {"):]
    assert wd.index("unset($db['testers'][$id]);") < wd.index("tester_leave($gone, false, $left)"), "shortened before the delete"
    assert "$terms = $old !== null ? !empty($old['leave_terms']) : $terms_asked;" in code
    assert "$terms_asked = isset($r['leave_terms']) && $r['leave_terms'] === 1;" in code
    # The leave names the sign-up's own grant, never the email; the sign-up never asks what an email has had.
    leave = re.search(r"function tester_leave\(\$rec, \$dry, \$left = ''\) \{(.*?)\n\}", code, re.S).group(1)
    assert "$ask = array('signup' => $ref, 'signed_up' => gmdate('Y-m-d H:i:s', $since));" in leave and "email" not in leave
    assert "free_offers'" not in code and "free_limit" not in code
    assert "$rec['signup_ref'] = ($old !== null && isset($old['signup_ref'])" in code and "$rec['grant'] = $old['grant'];" in code


# ═══ 9. said where the report is said ═════════════════════════════════════════

def test_the_sign_up_is_disclosed_beside_the_report():
    """README (or Bright's generated one) and the site say what it is, that it
    is separate, how long it is kept and how to withdraw."""
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    for words in ("Become a tester", "Stop being a tester", "never shared or sold", "separate"):
        assert words in readme, words
    site = _ROOT / "site" / "index.html"
    if site.exists():
        html = site.read_text(encoding="utf-8")
        for words in ("Become a tester", "Stop being a tester", "never shared or sold", "opt-in usage report"):
            assert words in html, words
    assert "separate channel" in (T.__doc__ or "") and "never part of this report" in (T.__doc__ or "")


# ═══ 10. the nightly pull ═════════════════════════════════════════════════════

def _pull() -> str:
    if not _PULL.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    return _PULL.read_text(encoding="utf-8")


def _notice_script() -> str:
    src = _pull()
    return src.split("<<'TESTERS_PY'\n", 1)[1].split("\nTESTERS_PY\n", 1)[0]


def _notice(tmp_path, new, prev=None, check=None):
    (tmp_path / "new.json").write_text(json.dumps(new) if not isinstance(new, str) else new, encoding="utf-8")
    prev_path = tmp_path / "prev.json"
    if prev is not None:
        prev_path.write_text(json.dumps(prev), encoding="utf-8")
    elif prev_path.exists():
        prev_path.unlink()
    (tmp_path / "notice.py").write_text(_notice_script(), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "K_CHECK"}
    if check is not None:              # the self-check's answer arrives in the environment, as in the pull
        env["K_CHECK"] = check if isinstance(check, str) else json.dumps(check)
    return subprocess.run([sys.executable, str(tmp_path / "notice.py"), str(prev_path), str(tmp_path / "new.json")],
                          capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)


def _keys_warning(tmp_path, check) -> str:
    """The pull's KEYS_PY: what it would tell the owner about the self-check's answer."""
    script = _pull().split("<<'KEYS_PY'\n", 1)[1].split("\nKEYS_PY\n", 1)[0]
    (tmp_path / "keys.py").write_text(script, encoding="utf-8")
    env = {**os.environ, "K_CHECK": check if isinstance(check, str) else json.dumps(check)}
    out = subprocess.run([sys.executable, str(tmp_path / "keys.py")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60, env=env)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def _rec(email, interests, version="0.38.85"):
    return {"contact": {"email": email, "name": "Should Not Appear", "github": "hidden-user"},
            "interests": interests, "version": version, "notes": "secret-ish notes", "timezone": "Europe/Berlin",
            "link_install_id": _INSTALL_ID, "setup": {"floors": 3}}


def test_the_pull_names_only_new_sign_ups_and_only_email_interests_version(tmp_path):
    a, b = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
    new = {"schema": 1, "testers": {a: _rec("a@example.com", ["wled", "floors"]), b: _rec("b@example.com", [])}}
    out = _notice(tmp_path, new)
    assert out.returncode == 0, out.stderr
    msg = out.stdout.strip()
    assert msg.splitlines()[0] == "PadSpan: 2 new tester sign-ups"
    assert "- a@example.com | wled, floors | PadSpan 0.38.85" in msg and "- b@example.com | none ticked | PadSpan 0.38.85" in msg
    for hidden in ("Should Not Appear", "hidden-user", "secret-ish", "Europe/Berlin", _INSTALL_ID, a, b, "floors\": 3"):
        assert hidden not in msg, f"{hidden!r} went into the Telegram message"
    out = _notice(tmp_path, new, prev={"testers": {a: new["testers"][a]}})
    assert out.stdout.strip() == "PadSpan: 1 new tester sign-up\n- b@example.com | none ticked | PadSpan 0.38.85"
    assert _notice(tmp_path, new, prev=new).stdout.strip() == "", "no new id, yet a message"


def test_the_pull_says_whether_each_new_testers_key_went_out(tmp_path):
    a, b, c, d = (f"{n}{n}{n}{n}{n}{n}{n}{n}-{n}{n}{n}{n}-4{n}{n}{n}-8{n}{n}{n}-{n * 12}" for n in "3456")
    new = {"testers": {a: _rec("a@example.com", ["wled"]), b: _rec("b@example.com", []),
                       c: _rec("c@example.com", []), d: _rec("d@example.com", [])}}
    check = {"ok": True, "secret": True, "lookup": True, "testers": 4,
             "status": {a: "keyed", b: "none", c: "pro"}}
    msg = _notice(tmp_path, new, check=check).stdout.strip()
    assert "- a@example.com | wled | PadSpan 0.38.85 | has a key" in msg
    assert "- b@example.com | none ticked | PadSpan 0.38.85 | NO KEY yet" in msg
    assert "- c@example.com | none ticked | PadSpan 0.38.85 | has paid Pro, decide by hand" in msg
    assert "- d@example.com | none ticked | PadSpan 0.38.85 | key not checked" in msg
    for tid in (a, b, c, d):
        assert tid not in msg, "a tester_id went into the Telegram message"
    # A PHP notice or a byte-order mark before the answer still reads.
    noisy = "PHP Notice: something\n\ufeff" + json.dumps(check) + "\nPHP Notice: after it"
    assert "| NO KEY yet" in _notice(tmp_path, new, check=noisy).stdout
    # A self-check that never answered, or answered oddly: the notice still goes,
    # and each line says its key was not checked.
    for odd in ("", "[]", json.dumps({**check, "status": {a: ["keyed"], b: {"x": 1}, c: 7}})):
        out = _notice(tmp_path, new, check=odd)
        assert out.returncode == 0 and out.stdout.count("| key not checked") == 4, (odd, out.stdout, out.stderr)


def test_the_pull_warns_every_night_while_no_key_can_go_out(tmp_path):
    good = {"ok": True, "secret": True, "lookup": True, "testers": 2, "status": {"x": "keyed", "y": "none"}}
    assert _keys_warning(tmp_path, good) == "", "a working key path still warned"
    assert "cannot read the licence secret" in _keys_warning(tmp_path, {**good, "ok": False, "secret": False})
    assert "did not answer" in _keys_warning(tmp_path, {**good, "ok": False, "lookup": False})
    assert "1 tester lookup failed" in _keys_warning(tmp_path, {**good, "ok": False, "status": {"x": "error"}})
    for junk in ("", "PHP Fatal error: ...", "[]"):
        assert "did not run" in _keys_warning(tmp_path, junk), junk
    # An old tester.php answers the command line as a web request ("POST only"): that
    # is "did not run", never a false "cannot read the licence secret".
    old = _keys_warning(tmp_path, {"ok": False, "why": "method", "error": "POST only."})
    assert "did not run" in old and "new tester.php deployed" in old
    # A PHP notice or a byte-order mark before or after the answer is no reason to warn.
    assert _keys_warning(tmp_path, "PHP Warning: x\n\ufeff" + json.dumps(good)) == ""
    assert _keys_warning(tmp_path, json.dumps(good) + "\nPHP Notice: after it\n") == ""
    src = _pull()
    assert 'tg "[WARN] PadSpan tester keys $(ts): $k_warn"' in src
    assert ') || k_warn="the key check here failed - see the pull log"' in src
    # Said every night it's broken, whether or not anyone new signed up.
    assert src.index('tg "[WARN] PadSpan tester keys') < src.index("if new_msg=$(")


def test_the_pull_keeps_one_message_within_telegrams_limit(tmp_path):
    many = {"testers": {f"00000000-0000-4000-8000-{i:012d}": _rec(f"person{i}@example.com", ["wled", "floors", "bermuda"])
                        for i in range(150)}}
    out = _notice(tmp_path, many)
    assert out.returncode == 0 and len(out.stdout) <= 4096
    assert re.search(r"\(\+\d+ more in testers\.json\)", out.stdout)


def test_the_pull_refuses_a_torn_copy(tmp_path):
    assert _notice(tmp_path, '{"testers": {"a": ').returncode != 0
    assert _notice(tmp_path, {"no": "testers"}).returncode != 0


def test_the_pull_is_read_only_private_and_uses_the_existing_telegram_sender():
    src = _pull()
    block = src[src.index('T_SRC="'):src.index('if [ "$bad" -ne 0 ]')]
    assert 'T_DEST="/mnt/storage/knowledge/padspan-testers"' in block
    assert 'T_SRC="/var/www/clients/client1/web10/private/padspan-testers/testers.json"' in block
    assert "--delete" not in block and "rm -f -- '$SRC" not in block and "sudo rm" not in block, "the pull touches the colo"
    assert 'chmod 700 "$T_DEST"' in block and 'chmod 600 "$T_DEST/.testers.json.new"' in block
    assert 'tg "$new_msg"' in block and block.count("tg ") <= 5
    # The key check only asks: tester.php's self-check, as www-data, and nothing else.
    # Bounded, and a failing check never stops the rest of the pull (set -e).
    assert 'T_PHP="/var/www/clients/client1/web10/web/padspan/api/tester.php"' in block
    assert "\"sudo -n runuser -u www-data -- php '$T_PHP' selfcheck\" 2>>\"$LOG\" | tail -c 65536) || k_rc=$?" in block
    assert "k_rc=0\n        k_check=$(timeout 600 ssh -n " in block, "without k_rc=0, set -u stops the pull on a good night"
    assert "-o ServerAliveInterval=15 -o ServerAliveCountMax=4" in block
    assert '[ "$k_rc" -eq 0 ] || echo "$(ts) tester keys: self-check exit $k_rc' in block
    # The answer holds every tester_id: it goes in the environment, never on a command line.
    assert block.count('K_CHECK="$k_check" python3 - ') == 2 and '"$k_check" 2>>' not in block
    assert "CHAT=8841564535" in src, "the Telegram sender is no longer the owner's chat only"
    # The copy here is replaced whole each night, never accumulated.
    assert 'mv -f "$T_DEST/.testers.json.new" "$T_DEST/testers.json"' in block


def _in_days(n: int) -> str:
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(days=n)).isoformat()


# Licences beside their keys, as each install or backup stores them (an add-on key reads as tier free: licence.key_tier).
_ADDON_2Y = {"license_tier": "free", "license_plan": "addons", "license_addons": ["lighting"], "license_is_trial": False}
_PRO_1Y = {"license_tier": "pro", "license_plan": "pro", "license_is_trial": False}
_TRIAL = {"license_tier": "pro", "license_plan": "trial", "license_is_trial": True}


@pytest.mark.parametrize("live_key,backup_key,expect,live_extra,backup_extra", [
    ("PSPAN-PAID", "", "PSPAN-PAID", {}, {}),            # bought after the backup
    ("PSPAN-PAID", "PSPAN-TRIAL", "PSPAN-PAID", {}, {}),   # trial key in the backup
    ("", "PSPAN-OLD", "PSPAN-OLD", {}, {}),              # a fresh install takes the backup's
    # An add-on key runs two years: a later date never makes it beat a working Pro key or a running trial.
    ("PSPAN-PRO", "PSPAN-ADDO", "PSPAN-PRO", {**_PRO_1Y, "forensics_license_expires": _in_days(300)},
     {**_ADDON_2Y, "forensics_license_expires": _in_days(700)}),
    ("PSPAN-TRIAL", "PSPAN-ADDO", "PSPAN-TRIAL", {**_TRIAL, "forensics_license_expires": _in_days(60)},
     {**_ADDON_2Y, "forensics_license_expires": _in_days(700)}),
    # A working Pro key in the backup beats the live add-on key; a working key always beats a lapsed one.
    ("PSPAN-ADDO", "PSPAN-PRO", "PSPAN-PRO", {**_ADDON_2Y, "forensics_license_expires": _in_days(700)},
     {**_PRO_1Y, "forensics_license_expires": _in_days(300)}),
    ("PSPAN-PRO", "PSPAN-ADDO", "PSPAN-ADDO", {**_PRO_1Y, "forensics_license_expires": _in_days(-60)},
     {**_ADDON_2Y, "forensics_license_expires": _in_days(700)}),
])
def test_a_restore_keeps_the_live_licence(monkeypatch, live_key, backup_key, expect, live_extra, backup_extra):
    """Restoring a backup from before a purchase blanked the key (or put an
    expired trial key back) and locked paid editing; and a two-year add-on key in
    a backup replaced a live one-year Pro key or a running trial (Pro locked)."""
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import SETTINGS_STORE_KEY
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    bk = {"backups": [{"id": "bk1", "created_at": "2026-01-01T00:00:00+00:00", "version": "0.38.80",
                       "note": "", "map_images": {},
                       "stores": {SETTINGS_STORE_KEY: {"quiet_mode": True, "forensics_license_key": backup_key,
                                                       "license_is_trial": bool(backup_key), **backup_extra}}}]}

    async def _load(_hass):
        return bk

    monkeypatch.setattr(ws_backup, "_load_backups", _load)
    h = _house()
    h.data[DOMAIN][DATA_SETTINGS].data.update({"forensics_license_key": live_key, "license_is_trial": False, **live_extra})
    _run(ws_backup.ws_store_backup_restore(h, MagicMock(), {"id": 1, "backup_id": "bk1",
                                                              "store_keys": [SETTINGS_STORE_KEY]}))
    after = h.data[DOMAIN][DATA_SETTINGS].data
    assert after["quiet_mode"] is True, "the restore did not run"
    assert after["forensics_license_key"] == expect
    if live_extra or backup_extra:   # the rest of the licence goes with its key
        kept = live_extra if expect == live_key else backup_extra
        assert all(after.get(k) == v for k, v in kept.items()), {k: after.get(k) for k in kept}


def test_a_factory_reset_keeps_the_licence_tier(monkeypatch):
    """The key, expiry and trial flag were kept but not the tier, and a key
    with no tier reads as Pro: a Bright Pro key came back as Pro."""
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha.ws_factory_reset import ws_factory_reset
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    h = _house()
    h.data[DOMAIN][DATA_SETTINGS].data.update(forensics_license_key="PSPAN-B", license_tier="bright")
    _run(ws_factory_reset(h, MagicMock(), {"id": 1, "confirm": "FACTORY RESET"}))
    assert h.data[DOMAIN][DATA_SETTINGS].data.get("license_tier") == "bright"


def test_a_restore_takes_a_working_backup_key_over_an_expired_live_one(monkeypatch):
    """The live-licence rule kept an expired trial over the backup's paid
    key, leaving Pro off after a restore that would have turned it back on."""
    from datetime import datetime, timedelta, timezone
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import SETTINGS_STORE_KEY
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    now = datetime.now(timezone.utc)
    bk = {"backups": [{"id": "bk1", "created_at": "2026-01-01T00:00:00+00:00", "version": "0.38.80",
                       "note": "", "map_images": {},
                       "stores": {SETTINGS_STORE_KEY: {"quiet_mode": True, "forensics_license_key": "PSPAN-PAID",
                                                       "forensics_license_expires": (now + timedelta(days=300)).isoformat(),
                                                       "license_is_trial": False, "license_tier": "pro"}}}]}

    async def _load(_hass):
        return bk

    monkeypatch.setattr(ws_backup, "_load_backups", _load)
    h = _house()
    h.data[DOMAIN][DATA_SETTINGS].data.update(
        forensics_license_key="PSPAN-TRIAL", license_is_trial=True, license_tier="bright",
        forensics_license_expires=(now - timedelta(days=60)).isoformat())
    _run(ws_backup.ws_store_backup_restore(h, MagicMock(), {"id": 1, "backup_id": "bk1",
                                                              "store_keys": [SETTINGS_STORE_KEY]}))
    after = h.data[DOMAIN][DATA_SETTINGS].data
    assert after["forensics_license_key"] == "PSPAN-PAID" and after["license_tier"] == "pro"
