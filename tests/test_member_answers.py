# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security: what someone who is not an administrator may receive, declared once per command.

member_answers.py declares, for every command a member can call, the fields such a caller may receive; the guard
every answer leaves through (ws_common._KeyGuard) sends only those. Held here: every command is decided (refused by
its decorator, or declared); every setting is decided; what a member is sent keeps to its declaration, command by
command, through every command PadSpan registers; the review's probes (readings and addresses under names no rule
looked for) reach no member; an administrator, and every house with the switch off, meet none of it.
"""

from __future__ import annotations

import json
import re

import pytest

from custom_components.padspan_ha import member_answers as M
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import DOMAIN
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests.test_enhanced_security import _commands
# The phone-key walker's house and harness, with its fixtures (every command called once, in a house of its own).
from tests.test_phone_keys_admin_only import (  # noqa: F401 — fixtures used by name
    _connection_form, _forget_the_houses, _home_assistant_modules, _house, walk,
)

_MAC = "C4:7C:8D:6A:12:34"
_IRK = "0123456789abcdef0123456789abcdef"
_UUID = "fda50693-a4e2-4fb1-afcf-c6eb07647825"


# ── every command and every setting is decided ───────────────────────────────

def test_every_command_is_refused_to_a_member_or_declared():
    """A command Home Assistant refuses to a member (require_admin), one Enhanced security refuses (the switch's
    decorator), or one declared in member_answers.py: never two of these, and never none."""
    cmds = _commands()
    assert len(cmds) > 300, "the scan found too few commands to mean anything"
    declared = set(M.MEMBER_ANSWERS)
    assert declared <= set(cmds), sorted(declared - set(cmds))
    both = sorted(c for c in declared if cmds[c][1] or cmds[c][2])
    assert not both, f"declared, but a member is refused it already: {both}"
    undecided = sorted(c for c, (_m, admin, gated) in cmds.items() if not admin and not gated and c not in declared)
    assert not undecided, f"a member can call these and nothing says what they may receive: {undecided}"


def test_a_command_nothing_declares_is_refused():
    assert M.declaration("padspan_ha/live_snapshot") is M.MEMBER_ANSWERS["live_snapshot"]
    assert M.declaration("padspan_ha/not_a_command") is None and M.declaration(None) is None


def _declared_settings() -> set[str]:
    node = M.MEMBER_ANSWERS["settings_get"].root.fields["settings"]
    return set(node.fields)


def test_every_setting_is_decided_for_members():
    """A new setting is hidden from members until it is declared, and this names it: on the members' list, or
    withheld with its reason (member_answers.SETTINGS_WITHHELD)."""
    declared = _declared_settings()
    assert not declared & M.SETTINGS_WITHHELD, sorted(declared & M.SETTINGS_WITHHELD)
    undecided = sorted(set(DEFAULT_SETTINGS) - declared - M.SETTINGS_WITHHELD)
    assert not undecided, f"settings no one decided for members: {undecided}"
    assert set(M.MEMBER_ANSWERS["settings_set"].root.fields["settings"].fields) == declared, "settings_set answers the same"


def test_each_nothing_says_why():
    for name, decl in M.MEMBER_ANSWERS.items():
        if isinstance(decl, M.Nothing):
            assert len(decl.reason) > 20, name


# ── the language of a declaration ────────────────────────────────────────────

def _view(decl_text: str, value):
    h = {"salt": b"x" * 32, "fwd": {}, "back": {}, "text": {}, "safe": frozenset(), "builds": {}, "keys": frozenset()}
    from collections import OrderedDict
    for k in ("fwd", "back", "text"):
        h[k] = OrderedDict()
    return C.member_view(h, M.shape(decl_text), value)


def test_only_what_is_declared_goes():
    out = _view("""
{name}
rows.{room x_m ~sources}
rooms.*.{floor}
heights.*
plan.**
""", {"name": "Hall", "secret": 1,
      "rows": [{"room": "Kitchen", "x_m": 1.5, "rssi": -60, "sources": [{"rssi": -61}], "extra": {"a": 1}}],
      "rooms": {"Kitchen": {"floor": "main", "rssi": -50}}, "heights": {"Kitchen": 2.4, "Hall": {"deep": 1}},
      "plan": {"walls": [{"x": 1}], "anything": "goes"}})
    assert out == {"name": "Hall", "rows": [{"room": "Kitchen", "x_m": 1.5, "sources": []}],
                   "rooms": {"Kitchen": {"floor": "main"}}, "heights": {"Kitchen": 2.4},
                   "plan": {"walls": [{"x": 1}], "anything": "goes"}}


def test_a_value_declared_that_holds_an_object_is_left_out():
    """A field declared as a value carries only a value: an object there is nothing its declaration names."""
    assert _view("{name tags}", {"name": {"rssi": -60}, "tags": ["a", {"rssi": -60}, "b"]}) == {"tags": ["a", "b"]}


def test_the_second_net_still_hides_an_address_in_a_declared_field():
    out = _view("{name key}", {"name": f"Keys {_MAC}", "key": f"ble:{_MAC}"})
    assert _MAC not in json.dumps(out) and out["key"].startswith("ble:HIDDEN-")


def test_a_member_reads_whose_phone_it_is_and_its_model_and_never_its_key():
    """Track Your Phone's row for a member with the switch on: whose it is and the model by its sold name
    (companion_discover's person_name, model_name), as an administrator reads them; its key and its beacon only as
    stand-ins."""
    row = {"device_name": "iPhone", "model": "iPhone18,3", "model_name": "iPhone 17", "person": "person.jordan",
           "person_name": "Jordan", "has_irk": True, "irk_canonical": f"irk:{_IRK}", "key_via": "phone",
           "device_id": "dev-j", "ibeacon_key": f"ibeacon:{_UUID}:100:1", "uuid": _UUID}
    from collections import OrderedDict
    h = {"salt": b"x" * 32, "fwd": OrderedDict(), "back": OrderedDict(), "text": OrderedDict(), "safe": frozenset(),
         "builds": {}, "keys": frozenset()}
    out = C.member_view(h, M.MEMBER_ANSWERS["companion_discover"], {"phones": [row]})["phones"][0]
    assert (out["person_name"], out["model_name"], out["device_name"]) == ("Jordan", "iPhone 17", "iPhone")
    assert _IRK not in json.dumps(out).lower() and _UUID not in json.dumps(out).lower() and "uuid" not in out
    assert out["irk_canonical"].lower().startswith("irk:hidden-")


def test_a_members_live_light_view_hears_that_it_ended():
    """Review C2: wled_live's last update says why the view ended ({"error": ...}, ws_wled); a member's view must
    hear it too, or it waits on a light that stopped."""
    assert _view(M.MEMBER_ANSWERS["wled_live"].text, {"error": "Connection lost"}) == {"error": "Connection lost"}


@pytest.mark.parametrize("left_out", [0, 2], ids=["nothing-left-out", "two-parts-left-out"])
def test_a_members_preview_keeps_how_many_parts_were_left_out_as_a_number_and_nothing_else(monkeypatch, left_out):
    """Recheck of 0.38.382, C-new-2 (and N5 of the review of its last fixes): telemetry_preview's answer says how many
    parts make_shareable left out of the report (left_out, a count the settings card shows). A member with
    Enhanced security on gets that number, the same as an administrator, and never what was left out."""
    from custom_components.padspan_ha import ws_telemetry as WT
    from tests.test_enhanced_security import _house as _trim_house
    from tests.test_enhanced_security_trim import _guarded

    async def ready(hass):
        return None
    for name in ("ensure_snapshot", "ensure_hw", "ensure_plan_ai", "ensure_ripple"):
        monkeypatch.setattr(WT, name, ready)
    built = {"install_id": "", **{f"zz_not_on_the_list_{i}": 1 for i in range(left_out)}}
    monkeypatch.setattr(WT, "build_payload", lambda hass, consume=False: dict(built))
    msg = {"type": "padspan_ha/telemetry_preview"}
    admin = _guarded(WT.ws_telemetry_preview, _trim_house(True), msg, admin=True).result
    member = _guarded(WT.ws_telemetry_preview, _trim_house(True), msg).result
    assert admin["left_out"] == left_out
    assert type(member["left_out"]) is int and member["left_out"] == left_out
    assert "zz_not_on_the_list" not in json.dumps(member)


def test_a_declaration_is_either_a_map_or_has_fields():
    with pytest.raises(ValueError):
        M.shape("a.{x}\na.*")


# ── the review's probes (2026-12-22): none reaches a member ──────────────────

# Readings under names no rule looked for, addresses spelled with spaces, dots or underscores, a bare phone key,
# an iBeacon UUID and a raw advertisement under new keys.
PROBES = {
    "distance_m": 2.4, "signal_dbm": -61, "measured_power": -59, "path_loss_db": 12.5, "dist_m": 1.1, "range_m": 3.0,
    "receiver_spaced": "C4 7C 8D 6A 12 34", "receiver_dotted": "c47c.8d6a.1234", "receiver_underscored": "c4_7c_8d_6a_12_34",
    "phone_key": _IRK, "beacon_uuid_seen": _UUID, "raw_adv": "1aff4c000215" + _UUID.replace("-", "") + "00640001c5",
    "tail": "Nut 6A:12:34",
}
_RAW_TEXTS = ["C4 7C 8D 6A 12 34", "c47c.8d6a.1234", "c4_7c_8d_6a_12_34", _IRK, _UUID, _UUID.replace("-", ""),
              "Nut 6A:12:34"]


def _with_probes(node, depth=0):
    """An answer shaped as the declaration, with every probe beside the declared fields of each object it names."""
    if node.leaf or node.whole or depth > 8:
        return "Hall"
    if node.keyed is not None:
        return {"Kitchen": _with_probes(node.keyed, depth + 1)}
    out = {name: _with_probes(child, depth + 1) for name, child in node.fields.items()}
    out.update({name: [{"rssi": -50}] for name in node.empty})
    assert not set(PROBES) & set(out), "a probe's name is a declared field: pick another"
    out.update(PROBES)
    return out


@pytest.mark.parametrize("command", sorted(c for c, d in M.MEMBER_ANSWERS.items() if isinstance(d, M.Shape)))
def test_the_reviews_probes_reach_no_member(command):
    """Each command's answer with the probes at every level its declaration names fields: none of them goes, by
    name or by value, and the declared fields do."""
    decl = M.MEMBER_ANSWERS[command]
    sent = _with_probes(decl.root)
    out = _view(decl.text, sent)
    text = json.dumps(out)
    for name in PROBES:
        assert f'"{name}"' not in text, (command, name)
    for raw in _RAW_TEXTS:
        assert raw.lower() not in text.lower(), (command, raw)
    if decl.root.fields:
        assert set(out) == set(decl.root.fields) | decl.root.empty, command


def test_without_the_declaration_the_probes_would_have_gone():
    """The probe is not blind: the second net alone (what a search for address-like text did) lets them through."""
    from collections import OrderedDict
    h = {"salt": b"x" * 32, "fwd": OrderedDict(), "back": OrderedDict(), "text": OrderedDict(), "safe": frozenset(),
         "builds": {}, "keys": frozenset()}
    text = json.dumps(C._trim(h, dict(PROBES)))
    assert all(f'"{n}"' in text for n in ("distance_m", "signal_dbm", "raw_adv"))
    assert "C4 7C 8D 6A 12 34" in text and "c47c.8d6a.1234" in text


# ── the Entities audit (review B1) ───────────────────────────────────────────

def test_the_entities_audit_never_pairs_a_receivers_address_with_its_stand_in():
    """A receiver's distance sensor keeps the address in its entity id (Home Assistant's own, which it shows every
    user), and its unique id spells the same address. A member got both in one row, the unique id's address as its
    stand-in: which stand-in is that receiver on every other screen. The unique id is not a field a member may have."""
    row = {"entity_id": "sensor.keys_distance_c4_7c_8d_6a_12_34", "type": "scanner_distance",
           "unique_id": "padspan_ha__ble_48_87_2D_9D_BC_88__dist__C4_7C_8D_6A_12_34", "state": None, "health": "good"}
    from collections import OrderedDict
    h = {"salt": b"x" * 32, "fwd": OrderedDict(), "back": OrderedDict(), "text": OrderedDict(), "safe": frozenset(),
         "builds": {}, "keys": frozenset()}
    out = C.member_view(h, M.MEMBER_ANSWERS["ha_entities_audit"], {"entities": [row], "total": 1})
    stand_in = C._hide(h, _MAC, "mac", mint=False)
    assert "unique_id" not in out["entities"][0] and stand_in not in json.dumps(out)
    assert out["entities"][0]["entity_id"] == row["entity_id"] and out["entities"][0]["type"] == "scanner_distance"


# ── every command PadSpan registers, called as a member ──────────────────────

def _within(node, value) -> list[str]:
    """Where `value` holds what its declaration does not name (paths)."""
    if node.whole or not isinstance(value, (dict, list)):
        return []
    if isinstance(value, list):
        return [p for v in value for p in _within(node, v)]
    if node.leaf:
        return ["<an object where a value is declared>"]
    if node.keyed is not None:
        return [p for v in value.values() for p in _within(node.keyed, v)]
    out = []
    for k, v in value.items():
        if k in node.fields:
            out += [f"{k}.{p}" for p in _within(node.fields[k], v)]
        elif k in node.empty:
            if v not in ([], {}, None):
                out.append(f"{k} (declared empty)")
        else:
            out.append(k)
    return out


async def test_every_member_answer_keeps_to_its_declaration(monkeypatch):
    """With Enhanced security on, every command PadSpan registers, called by a member in a house with devices,
    keys and addresses in every store: what the guard sends is the declared fields alone, and an undeclared
    command answers with Enhanced security's refusal."""
    seen: dict[str, list] = {}
    real = C.member_view

    def _record(h, decl, value):
        out = real(h, decl, value)
        name = next((n for n, d in M.MEMBER_ANSWERS.items() if d is decl), "?")
        seen.setdefault(name, []).append(out)
        return out
    monkeypatch.setattr(C, "member_view", _record)
    _found, hung, silent, n = await walk(True, monkeypatch)
    assert n > 300 and not hung and not silent, (hung, silent)
    assert len(seen) > 40, sorted(seen)            # the member answers that came back with a result
    bad = {}
    for name, outs in seen.items():
        decl = M.MEMBER_ANSWERS[name]
        if isinstance(decl, M.Shape):
            off = [p for o in outs for p in _within(decl.root, o)]
            if off:
                bad[name] = off[:5]
    assert not bad, bad


async def test_an_undeclared_command_answers_a_member_with_the_refusal(monkeypatch):
    """Fail safe: a command whose declaration is missing (one added and forgotten) gives a member no answer, only
    Enhanced security's refusal."""
    from tests.test_phone_keys_admin_only import FakeConnection, call, registered
    hass = _house(True)
    table = registered(hass, monkeypatch)
    monkeypatch.delitem(M.MEMBER_ANSWERS, "version")
    conn = FakeConnection(admin=False)
    assert await call(hass, table[f"{DOMAIN}/version"][0], conn, {"id": 4, "type": f"{DOMAIN}/version"})
    reply = json.loads(conn.sent[-1])
    assert reply["success"] is False and reply["error"]["code"] == C.ENHANCED_SECURITY_CODE, reply


@pytest.mark.parametrize("on,admin", [(False, False), (True, True)],
                         ids=["a member with the switch off", "an administrator with it on"])
async def test_no_declaration_touches_an_administrator_or_a_house_with_it_off(on, admin, monkeypatch):
    """Every command, every answer: neither an administrator nor any house with Enhanced security off ever meets a
    declaration, so each answer is what it was (only the phone-key rule, which is older, applies to a member)."""
    met: list = []
    monkeypatch.setattr(C, "member_view", lambda *a: met.append(a) or a[2])
    _found, hung, silent, n = await walk(on, monkeypatch, admin=admin)
    assert n > 300 and not met, len(met)
    # (An administrator's commands do real work in the walker's made-up house, and some never end there: what the
    # phone-key walk says of them, test_an_administrators_command_never_meets_the_guard.)
    assert admin or not (hung or silent), (hung, silent)


# Two alerts as the house stores them (made-up places): one to a phone and a mailbox, one to a mailbox, one to nobody.
_ALERTS = {
    "ble:AA:BB:CC:00:11:22": {"on_arrive": True, "watch_rooms": ["Kitchen"], "notify_service": "mobile_app_sams_phone",
                              "email": "sam@example.test", "recipients_of": ["mobile_app_sams_phone", "sam@example.test"],
                              "recipients": [["notify.mobile_app_sams_phone", ""], ["notify.smtp", "sam@example.test"]]},
    "ble:AA:BB:CC:00:11:33": {"on_room_change": True, "notify_service": "notify.smtp", "email": "alex@example.test",
                              "recipients": [["notify.smtp", "alex@example.test"]],
                              "recipients_of": ["notify.smtp", "alex@example.test"]},
    "ble:AA:BB:CC:00:11:44": {"on_depart": True, "notify_service": "", "email": "", "recipients": [],
                              "recipients_of": ["", ""]},
}
_PLACE_WORDS = ("sam@example.test", "alex@example.test", "mobile_app_sams_phone", "notify.smtp", "smtp")


@pytest.mark.parametrize("on,admin", [(True, False), (False, False), (True, True)],
                         ids=["a member with the switch on", "a member with it off", "an administrator with it on"])
async def test_a_member_reads_an_alert_and_how_many_places_never_which(on, admin, monkeypatch):
    """Review A1, the owner's choice of 2026-12-28: with Enhanced security on, someone who is not an administrator
    gets each Follow alert read only: its events, rooms and how many places it goes to, never an address, a notify
    target or its name, in follow_alert_get or the notify targets' list; and a Test, which tests places, is refused
    them as a save is. An administrator and every house with the switch off get the answers as before."""
    from types import SimpleNamespace

    from custom_components.padspan_ha.const import DATA_ALERTS
    from tests.test_phone_keys_admin_only import FakeConnection, call, registered
    hass = _house(on)
    alerts = json.loads(json.dumps(_ALERTS))
    hass.data[DOMAIN][DATA_ALERTS] = SimpleNamespace(all=lambda: dict(alerts), data=alerts, get_config=alerts.get)
    table = registered(hass, monkeypatch)
    sent = {}
    for i, (cmd, extra) in enumerate([("follow_alert_get", {}), ("notify_services_list", {}),
                                      ("notify_test", {"recipients": [["notify.smtp", "sam@example.test"]],
                                                       "key": "ble:AA:BB:CC:00:11:22"})]):
        conn = FakeConnection(admin=admin)
        assert await call(hass, table[f"{DOMAIN}/{cmd}"][0], conn, {"id": 10 + i, "type": f"{DOMAIN}/{cmd}", **extra})
        sent[cmd] = json.loads(conn.sent[-1])
    configs = sent["follow_alert_get"]["result"]["configs"]
    if on and not admin:
        text = json.dumps(sent)
        assert not [w for w in _PLACE_WORDS if w in text], text
        assert [c["_places_n"] for c in configs.values()] == [2, 1, 0]
        assert configs[next(iter(configs))] == {"on_arrive": True, "watch_rooms": ["Kitchen"], "_places_n": 2}
        assert set(sent["notify_services_list"]["result"]) <= {"has_send_message", "waiting"}
        assert sent["notify_test"]["error"]["code"] == C.ENHANCED_SECURITY_CODE, sent["notify_test"]
    else:
        assert all("_places_n" not in c for c in configs.values())
        assert {k: {f: c[f] for f in _ALERTS[k]} for k, c in configs.items()} == _ALERTS
        assert (sent["notify_test"].get("error") or {}).get("code") != C.ENHANCED_SECURITY_CODE, sent["notify_test"]


@pytest.mark.parametrize("on", [False, True], ids=["switch off", "switch on"])
async def test_the_guard_keeps_nothing_once_a_call_is_answered(on):
    """Review B1 (2026-12-27): the guard of a member's connection kept one entry per command their page sent, until the
    page closed (with the switch off too: a wall tablet's poll, about 5 MB a day). It keeps a call only until its
    answer (a result, a refusal, an exception's), and a subscription only while it is open, so many calls leave
    nothing behind, switch off or on. A subscription opened with the switch off still has its updates shaped once
    the switch goes on (the review's (f))."""
    from custom_components.padspan_ha.const import DATA_SETTINGS
    from tests.test_phone_keys_admin_only import FakeConnection
    hass = _house(on)
    h = await C._hidden_ready(hass)
    conn = FakeConnection(admin=False)
    guard = C._guard_for(hass, conn, h)
    for i in range(1000, 1500):
        guard.called({"id": i, "type": "padspan_ha/live_snapshot"})
        guard.send_result(i, {"snapshot": {}})
    guard.called({"id": 5, "type": "padspan_ha/version"})
    guard.send_error(5, "not_found", "Gone.")
    guard.called({"id": 6, "type": "padspan_ha/version"})
    guard.async_handle_exception({"id": 6, "type": "padspan_ha/version"}, RuntimeError())
    assert guard._calls == {} and guard._subs == {}, (len(guard._calls), len(guard._subs))
    # A subscription: kept while it is open, its updates shaped once the switch is on, and let go once it is closed.
    guard.called({"id": 7, "type": "padspan_ha/motion_reconnects"})
    conn.subscriptions[7] = lambda: None
    guard.send_result(7)
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.data = {**st.data, "enhanced_security": True}
    n = len(conn.sent)
    guard.send_message({"id": 7, "type": "event", "event": {"sensor.hall": {"at": 1.0, "rssi": -50}}})
    assert len(conn.sent) == n + 1 and "rssi" not in json.loads(conn.sent[-1])["event"]["sensor.hall"]
    assert list(guard._subs) == [7] and guard._calls == {}
    conn.subscriptions.pop(7)()                    # as Home Assistant's unsubscribe_events does
    guard.called({"id": 8, "type": "padspan_ha/version"})
    guard.send_result(8, {"version": "1"})
    assert guard._calls == {} and guard._subs == {}


async def test_a_member_still_gets_names_rooms_and_their_followed_devices(monkeypatch):
    """What a member's screens draw from: the snapshot's devices with their names and rooms, the followed list as
    stand-ins the screen can send back, and no reading."""
    from tests.test_phone_keys_admin_only import FakeConnection, call, registered
    hass = _house(True)
    table = registered(hass, monkeypatch)
    conn = FakeConnection(admin=False)
    assert await call(hass, table[f"{DOMAIN}/live_snapshot"][0], conn, {"id": 2, "type": f"{DOMAIN}/live_snapshot"})
    snap = json.loads(conn.sent[-1])["result"]["snapshot"]
    rows = snap["objects"]["list"]
    phone = next(o for o in rows if o.get("private_ble_name") == "Alex's phone")
    assert phone["room"] == "Kitchen" and phone["x_m"] == 1.0 and phone["followed"] is True
    assert phone["key"].lower().startswith("irk:hidden-")
    assert not [k for o in rows for k in o if "rssi" in k and k != "rssi_margin_confidence"]
    conn = FakeConnection(admin=False)
    assert await call(hass, table[f"{DOMAIN}/settings_get"][0], conn, {"id": 3, "type": f"{DOMAIN}/settings_get"})
    settings = json.loads(conn.sent[-1])["result"]["settings"]
    assert all(re.search(r"(?i)hidden-", f) for f in settings["followed_addrs"])
    assert "scanner_offsets" not in settings and "notice_targets" not in settings
    assert settings["irk_devices"] == [{"name": "Alex's phone"}, {"name": "Sam's phone", "via": "irk_capture"}]
