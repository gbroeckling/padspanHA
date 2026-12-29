# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security: what someone who is not an administrator is sent.

With the switch on, a non-admin gets where people and things are (room,
floor, the position shown) but no signal strengths, no per-receiver readings
or distances, and no device addresses, IRKs or iBeacon UUIDs: each of those is
a stand-in, the same in every answer, turned back into the real one when that
caller sends it back. With the switch off, and for an administrator always,
every answer is exactly what it was. What each command may send a member is
declared once (member_answers.py) and applied where every answer leaves (the
guard, ws_common._KeyGuard): tests/test_member_answers.py holds the declarations,
this file the stand-ins and the way back.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_ADAPTIVE, DATA_SETTINGS, DOMAIN
from tests.ha_connections import AttributeFakeConnection
from tests.test_enhanced_security import EVERYDAY, PER_KEY, READ, _commands, _conn, _house
from tests.test_telemetry import _IRK, _MAC1, _MAC2

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"

# The reads a member's screen sends stand-ins back to: each carries the way back (@trim_if_enhanced_security), which
# turns a stand-in into the real value and refuses one this house never gave. What every command may send a member is
# declared in member_answers.py (tests/test_member_answers.py holds that every command is decided).
TRIMMED = {
    "snapshot_builder": "live_snapshot objects_held adverts_held",
    "websocket": "status model_get movement_history_get lost_and_found_get traceback_get traceback_objects "
                 "insights_get tags_status",
    "ws_settings": "settings_get settings_set",
    "ws_calibration": "calibration_get calibration_beacon_profiles calibration_health_check",
    "ws_adaptive": "adaptive_fingerprints_get",
    "ws_diagnostics": "ha_entities_audit positioning_diag propagation_health system_critics",
    "ws_fabric": "fabric_health",
    "ws_devices": "device_registry_list parked_things",
    "ws_objects": "object_label_list device_how_known",
    "ws_companion": "companion_discover",
    "ws_irk": "private_ble_status",
    "ws_radios": "radio_audit",
    "ws_follow": "follow_alert_get room_tags",
    "ws_house3d": "house3d_get",
    "ws_maps": "maps_list",
    "setup_checks": "setup_phones",
    "ws_occupancy": "occupancy_estimate",
}

# A MAC in every spelling a payload may hold: colons, dashes, and twelve hex digits as a whole value or after a
# colon (a stand-in's own twelve digits follow "HIDDEN-", never a colon).
_MAC_ANY = re.compile(r"(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}|(?:^|:)[0-9A-Fa-f]{12}(?:$|:)")
# Part of an address: three bytes with a letter among them (C4:00:00, the first three of a MAC; a time such as
# 14:13:20 has none), or three in brackets (a split beacon's "(00:00:41)").
_PART_ANY = re.compile(r"(?<![0-9A-Fa-f:])(?=[0-9:]*[A-Fa-f])[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}:[0-9A-Fa-f]{2}(?![0-9A-Fa-f])"
                       r"|\([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){2}\)")


# Named "rssi" but a setting or a confidence, not a reading (member_answers.py declares them).
_RSSI_NAMED = frozenset({"rssi_margin_confidence", "rssi_capture_enabled", "rssi_capture_retention_days"})


def _trimmed() -> dict[str, str]:
    return {c: mod for mod, names in TRIMMED.items() for c in names.split()}


def _run(coro):
    return asyncio.run(coro)


def _tf(hass, conn, payload):
    return _run(C.trimmed_for(hass, conn, payload))


def _uf(hass, conn, value):
    return _run(C.unhidden_for(hass, conn, value))


def _guarded(handler, h, msg: dict, admin: bool = False) -> SimpleNamespace:
    """What the caller is sent when `handler` runs as Home Assistant runs every padspan_ha command: behind the guard
    (ws_common.keys_guarded), which sends someone who is not an administrator, with Enhanced security on, only what
    the command declares (member_answers.py); msg["type"] names the command. (every message, the last answer's result,
    its error.)"""
    conn = AttributeFakeConnection(admin)
    msg = {"id": 1, **msg}

    def run(hass, connection, m):            # as Home Assistant's async_response runs a handler
        async def _go():
            try:
                await handler(hass, connection, m)
            except Exception as err:  # noqa: BLE001
                connection.async_handle_exception(m, err)
        asyncio.get_running_loop().create_task(_go())

    async def go():
        await C._hidden_ready(h)
        before = asyncio.all_tasks()
        C.keys_guarded(run)(h, conn, msg)
        for _ in range(5):
            new = asyncio.all_tasks() - before - {asyncio.current_task()}
            if not new:
                break
            await asyncio.wait(new, timeout=5)
    _run(go())
    out = [json.loads(m) if isinstance(m, (bytes, str)) else m for m in conn.sent]
    last = next((m for m in reversed(out) if m.get("type") == "result"), None)
    ok = bool(last and last.get("success"))
    return SimpleNamespace(sent=out, result=last.get("result") if ok else None,
                           error=None if ok or last is None else last.get("error"))


def _through(handler, h, conn, msg: dict) -> SimpleNamespace:
    """`handler` run behind the guard (_guarded) for `conn`'s user, and what that caller was sent replayed onto `conn`
    (a MagicMock), so `conn.send_result` and `conn.send_error` hold what the caller received."""
    got = _guarded(handler, h, msg, admin=bool(getattr(conn.user, "is_admin", False)))
    for m in got.sent:
        if m.get("type") != "result":
            continue
        if m.get("success"):
            conn.send_result(m["id"], m.get("result"))
        else:
            conn.send_error(m["id"], m["error"]["code"], m["error"]["message"])
    return got


def _mv(h, command: str, payload):
    """`payload` as the guard sends it to someone who is not an administrator, by the command's declaration."""
    from custom_components.padspan_ha.member_answers import declaration
    hd = _run(C._hidden_ready(h))
    C._refresh_safe_ids(h, hd)
    C._refresh_keys(h, hd)
    return C.member_view(hd, declaration(command), payload)


def _walk(value, path=""):
    """(path, key-or-None, string) for every key and string in a payload."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield path, k, str(k)
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}[{i}]")
    elif isinstance(value, str):
        yield path, None, value


def _leaks(payload) -> list[str]:
    out = []
    for path, key, s in _walk(payload):
        if _MAC_ANY.search(s) or re.search(r"(?i)irk[:_][0-9a-f]{32}", s) \
                or re.search(r"(?i)ibeacon[: ][0-9a-f]{8}", s) or _PART_ANY.search(s):
            out.append(f"{path}: {s[:60]}")
        if key is not None and "rssi" in key.lower() and key not in _RSSI_NAMED:
            out.append(f"{path}.{key}")
    return out


# ── every read is decided ────────────────────────────────────────────────────

def test_every_command_with_the_way_back_is_one_a_member_can_call():
    open_, cmds = READ | PER_KEY | EVERYDAY, _commands()
    for c in _trimmed():
        assert c in open_ and c in cmds, c


@pytest.mark.parametrize("cmd", sorted(_trimmed()))
def test_each_trimmed_read_carries_the_trim(cmd):
    mod = importlib.import_module(f"custom_components.padspan_ha.{_trimmed()[cmd]}")
    handler = getattr(mod, f"ws_{cmd}")
    assert getattr(handler, "enhanced_security_trimmed", False) is True
    assert not getattr(handler, "enhanced_security_gated", False), "a read is trimmed, never refused"


def test_nothing_else_carries_the_trim():
    for f in sorted((_ROOT / "custom_components" / "padspan_ha").glob("*.py")):
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r"@trim_if_enhanced_security\nasync def ws_([a-z0-9_]+)", src):
            assert _trimmed().get(m.group(1)) == f.stem, f"{f.stem}.ws_{m.group(1)} is trimmed but not listed"


def test_the_radio_assign_stays_open_and_untrimmed():
    from custom_components.padspan_ha import ws_radios
    h = ws_radios.ws_radio_area_set
    assert not getattr(h, "enhanced_security_trimmed", False) and not getattr(h, "enhanced_security_gated", False)


# ── the wrapper: off and admins untouched, everyone else trimmed ─────────────

_RAW = {"objects": {"list": [{"key": f"ble:{_MAC1}", "address": _MAC1, "room": "Kitchen", "floor_id": "main",
                              "x_m": 1.5, "y_m": 2.0, "rssi": -61, "tx_power": -59,
                              "sources": [{"source": _MAC2, "rssi": -70, "age_s": 1.0}],
                              "room_confidence": 0.9, "rssi_margin_confidence": 0.4,
                              "manufacturer_data": {"76": "0x10"}},
                             {"key": f"irk:{_IRK}", "canonical_id": f"irk:{_IRK}", "room": "Office",
                              "source_distances_m": {_MAC2: 2.1}},
                             {"key": "ibeacon:0a1b2c3d-0000-4000-8000-00000000beef:7:9", "ibeacon_uuid":
                              "0a1b2c3d-0000-4000-8000-00000000beef", "ibeacon_major": 7, "room": "Hall"}]},
        "ble": {"radios": [{"source": _MAC2, "name": "Kitchen proxy", "wifi_signal": -55}], "advertisements": [
            {"address": _MAC1, "source": _MAC2, "rssi": -70, "espresense_distance": 1.2}]},
        "scanner_offsets": {_MAC2: 3},
        "room_tag_map": {"Kitchen": [f"ble:{_MAC1}"]}}


@pytest.mark.parametrize("on,admin", [(None, False), (False, False), (None, True), (False, True), (True, True)])
def test_off_or_an_admin_gets_the_answer_untouched(on, admin):
    inner = AsyncMock(side_effect=lambda h, c, m: c.send_result(m["id"], _RAW))
    h, conn = _house(on), _conn(admin)
    _run(C.trim_if_enhanced_security(inner)(h, conn, {"id": 3, "key": f"BLE:{_MAC1}"}))
    # The command ran with the caller's own connection and message, and its answer went out as it was made.
    inner.assert_awaited_once_with(h, conn, {"id": 3, "key": f"BLE:{_MAC1}"})
    assert conn.send_result.call_args.args[1] is _RAW
    assert _tf(h, conn, _RAW) is _RAW


def test_on_a_non_admin_gets_where_things_are_without_the_radio_data():
    h, conn = _house(True), _conn(False)
    inner = AsyncMock(side_effect=lambda hh, c, m: c.send_result(m["id"], {"snapshot": _RAW}))
    _through(C.trim_if_enhanced_security(inner), h, conn, {"id": 3, "type": "padspan_ha/live_snapshot"})
    out = conn.send_result.call_args.args[1]["snapshot"]
    assert not _leaks(out), _leaks(out)
    a, b, c = out["objects"]["list"]
    # Where it is stays.
    assert (a["room"], a["floor_id"], a["x_m"], a["y_m"], a["room_confidence"]) == ("Kitchen", "main", 1.5, 2.0, 0.9)
    assert a["rssi_margin_confidence"] == 0.4 and b["room"] == "Office" and c["room"] == "Hall"
    # The readings go; a list or map stays one, empty, so a screen that walks it still can.
    assert "rssi" not in a and "tx_power" not in a and a["sources"] == [] and a["manufacturer_data"] == {}
    assert b["source_distances_m"] == {} and out["ble"]["advertisements"] == []
    assert "wifi_signal" not in out["ble"]["radios"][0] and out["ble"]["radios"][0]["name"] == "Kitchen proxy"
    assert "ibeacon_uuid" not in c and "ibeacon_major" not in c
    # Addresses and keys are stand-ins, the same one wherever the same device appears.
    assert a["key"] == "ble:" + a["address"] and a["address"].startswith("HIDDEN-"), "a MAC's stand-in is upper case"
    assert out["room_tag_map"]["Kitchen"] == [a["key"]]
    assert b["key"] == b["canonical_id"] and b["key"].startswith("irk:hidden-")
    assert c["key"].startswith("ibeacon:hidden-") and c["key"].endswith(":7:9")
    # Each receiver's own signal offset is no field of the snapshot a member may have (member_answers.py).
    assert "scanner_offsets" not in out
    # The command's own answer is untouched: the copy is trimmed.
    assert _RAW["objects"]["list"][0]["rssi"] == -61


def test_the_stand_ins_hold_across_answers_and_case():
    h, conn = _house(True), _conn(False)
    one = _tf(h, conn, {"a": _MAC1.lower(), "b": f"IRK:{_IRK.upper()}"})
    two = _tf(h, conn, {"a": _MAC1, "b": f"irk:{_IRK}"})
    assert one["a"] == two["a"] and one["b"].lower() == two["b"].lower() and one["a"] == one["a"].upper()
    # A different house (another secret) has other stand-ins: nothing can be worked back from them.
    other = _tf(_house(True), conn, {"a": _MAC1})
    assert other["a"] != one["a"]


def test_the_golden_house_snapshot_trims_clean():
    """A whole snapshot (tests/golden: made-up devices) as a non-admin gets it."""
    snaps = json.loads((_ROOT / "tests" / "golden" / "snapshot" / "builds.json").read_text(encoding="utf-8"))["records"]
    h = _house(True)
    for rec in snaps:
        snap = rec["snapshot"]
        out = _mv(h, "live_snapshot", {"snapshot": snap})["snapshot"]
        assert not _leaks(out), _leaks(out)[:5]
        assert len(out["objects"]["list"]) == len(snap["objects"]["list"])
        for o, raw in zip(out["objects"]["list"], snap["objects"]["list"]):
            for k in ("room", "floor_id", "x_m", "y_m", "kind", "user_label", "away", "last_room"):
                assert o.get(k) == raw.get(k), k
            # No saved devices here: every PadSpan ID is worked out from a key, so each is a stand-in of its shape.
            assert re.fullmatch(r"ps_[0-9a-f]{12}", o["padspan_id"]) and o["padspan_id"] != raw["padspan_id"]
        keys = {o["key"] for o in out["objects"]["list"]}
        assert all(k in keys or k.startswith("device_tracker.") or k.startswith("sensor.")
                   for ks in out["room_tag_map"].values() for k in ks)
        assert out["ble"]["advertisements"] == [] and all(o.get("sources") in (None, []) for o in out["objects"]["list"])
        assert len(out["ble"]["radios"]) == len(snap["ble"]["radios"])


# ── the way back: a stand-in sent back is the real one ───────────────────────

def _send(h, conn, **keys):
    conn.reset_mock()
    _through(WS.ws_settings_set, h, conn, {"id": 1, "type": "padspan_ha/settings_set", **keys})
    return h.data[DOMAIN][DATA_SETTINGS].data


def _settings_for(h, conn):
    conn.reset_mock()
    _through(WS.ws_settings_get, h, conn, {"id": 1, "type": "padspan_ha/settings_get"})
    return conn.send_result.call_args.args[1]["settings"]


def test_settings_off_are_what_they_were():
    h = _house(False)
    admin, member = _settings_for(h, _conn(True)), _settings_for(h, _conn(False))
    assert member["followed_addrs"] == [_MAC1, _MAC2] and member["scanner_offsets"] == {_MAC1: 3}
    # irk_devices' keys and Where alarms go (_notices: targets and addresses, alert_recipients.notices_view) go to an
    # administrator only, with the switch off too.
    assert {k: v for k, v in member.items() if k not in ("irk_devices", "_notices")} == {
        k: v for k, v in admin.items() if k not in ("irk_devices", "_notices")}
    assert "_notices" not in member and "_notices" in admin


def test_settings_on_an_admin_sees_the_real_addresses():
    s = _settings_for(_house(True), _conn(True))
    assert s["followed_addrs"] == [_MAC1, _MAC2] and s["excluded_scanners"] == [_MAC2]


def test_follow_from_a_trimmed_screen_reaches_the_real_device():
    h, conn = _house(True), _conn(False)
    s = _settings_for(h, conn)
    assert not _leaks(s), _leaks(s)
    hid1, hid2 = s["followed_addrs"]
    # Each receiver's own signal offset is not one of the settings a member may have (member_answers.SETTINGS_WITHHELD).
    assert hid1.startswith("HIDDEN-") and "scanner_offsets" not in s
    # Unfollow one by its stand-in, as the panel sends it (upper case), and follow it again.
    data = _send(h, conn, follow_remove=[hid1.upper()])
    conn.send_error.assert_not_called()
    assert data["followed_addrs"] == [_MAC2]
    assert conn.send_result.call_args.args[1]["settings"]["followed_addrs"] == [hid2]
    data = _send(h, conn, follow_add=[hid1.upper()])
    assert sorted(data["followed_addrs"]) == sorted([_MAC1, _MAC2])


def test_a_stand_in_this_house_never_gave_changes_nothing():
    h, conn = _house(True), _conn(False)
    _settings_for(h, conn)
    before = list(h.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"])
    data = _send(h, conn, followed_addrs=["hidden-0123456789ab"])
    assert conn.send_error.call_args.args[1] == "not_found"
    assert data["followed_addrs"] == before


def test_a_real_address_from_a_trimmed_screen_is_refused():
    """A trimmed screen is never sent a real address, so one in its message was typed: echoed back as a stand-in,
    it would tell the member which stand-in a guess has (fourth review). Refused, nothing changes."""
    h, conn = _house(True), _conn(False)
    before = list(h.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"])
    data = _send(h, conn, follow_add=["AA:BB:CC:00:11:22"])
    assert conn.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE)
    assert data["followed_addrs"] == before
    # An administrator types one in as before.
    data = _send(h, _conn(True), follow_add=["AA:BB:CC:00:11:22"])
    assert "AA:BB:CC:00:11:22" in data["followed_addrs"]


def test_unhidden_for_turns_back_only_for_a_trimmed_caller():
    h = _house(True)
    hid = _tf(h, _conn(False), _MAC2)
    assert hid.startswith("HIDDEN-")
    assert _uf(h, _conn(False), hid) == (_MAC2, True)
    assert _uf(h, _conn(False), hid.lower()) == (_MAC2, True)
    # An administrator, or anyone with the switch off: a stand-in this house remembers is turned back too (a page
    # left showing one never saves it), and one it never gave out goes as sent.
    assert _uf(h, _conn(True), hid) == (_MAC2, True)
    assert _uf(_house(False), _conn(False), hid) == (hid, True)          # a house that never trimmed anything
    assert _uf(h, _conn(True), "HIDDEN-0123456789AB") == ("HIDDEN-0123456789AB", True)
    assert _uf(h, _conn(False), "hidden-0123456789ab") == ("hidden-0123456789ab", False)


def _assign(monkeypatch, on, admin, source_of):
    from custom_components.padspan_ha import ws_radios as R
    seen, updated = [], []
    monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(
        resolve=lambda s: seen.append(s) or C.RadioMatch(SimpleNamespace(id="dev1") if s == _MAC2 else None,
                                                         "mac" if s == _MAC2 else "none", [])))
    monkeypatch.setattr(R.area_registry, "async_get", lambda hass: SimpleNamespace(
        async_list_areas=lambda: [SimpleNamespace(name="Kitchen", id="kitchen")]), raising=False)
    monkeypatch.setattr(R.device_registry, "async_get", lambda hass: SimpleNamespace(
        async_update_device=lambda dev, area_id: updated.append((dev, area_id))), raising=False)
    monkeypatch.setattr(R, "_invalidate_snapshot_cache", lambda hass: None)
    h, conn = _house(on), _conn(admin)
    _run(R.ws_radio_area_set(h, conn, {"id": 1, "source": source_of(h), "area_name": "Kitchen"}))
    return seen, updated, conn


def test_assign_from_a_trimmed_screen_reaches_the_real_receiver(monkeypatch):
    """The Assign button stays open with Enhanced security on, and a receiver with no HA device id goes by the
    source the trimmed screen shows: the real one is matched."""
    seen, updated, conn = _assign(monkeypatch, True, False, lambda h: _tf(h, _conn(False), _MAC2))
    conn.send_error.assert_not_called()
    assert seen == [_MAC2] and updated == [("dev1", "kitchen")]


@pytest.mark.parametrize("on,admin", [(False, False), (None, False), (True, True)])
def test_assign_off_or_for_an_admin_is_as_before(monkeypatch, on, admin):
    seen, updated, conn = _assign(monkeypatch, on, admin, lambda h: _MAC2)
    assert seen == [_MAC2] and updated == [("dev1", "kitchen")]


def test_a_stale_stand_in_sent_to_assign_says_reload(monkeypatch):
    seen, updated, conn = _assign(monkeypatch, True, False, lambda h: "HIDDEN-0123456789AB")
    assert conn.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE)
    assert not seen and not updated


# ── a real read: the learned signal map ──────────────────────────────────────

def _adaptive_house(on):
    h = _house(on)
    h.data[DOMAIN][DATA_ADAPTIVE] = SimpleNamespace(data={
        "room_fingerprints": {"Kitchen": {_MAC2: {"mean": -62.4, "n": 9}}}, "stats": {"total_observations": 40}})
    return h


@pytest.mark.parametrize("on,admin", [(None, False), (False, False), (True, True)])
def test_the_signal_map_is_unchanged_off_or_for_an_admin(on, admin):
    from custom_components.padspan_ha import ws_adaptive as A
    conn = _conn(admin)
    _run(A.ws_adaptive_fingerprints_get(_adaptive_house(on), conn, {"id": 1}))
    assert conn.send_result.call_args.args[1] == {"fingerprints": {"Kitchen": {_MAC2: -62.4}},
                                                  "scanner_best": {_MAC2: -62.4}, "total_observations": 40}


def test_the_signal_map_is_empty_for_a_non_admin_when_on():
    from custom_components.padspan_ha import ws_adaptive as A
    conn = _conn(False)
    _through(A.ws_adaptive_fingerprints_get, _adaptive_house(True), conn, {"id": 1, "type": "padspan_ha/adaptive_fingerprints_get"})
    assert conn.send_result.call_args.args[1] == {"fingerprints": {}, "scanner_best": {}, "total_observations": 40}


# ── the field signal and the words ───────────────────────────────────────────

def test_a_trimmed_answer_is_counted_and_labelled():
    from custom_components.padspan_ha import telemetry as T
    assert "nonadmin_trimmed" in T.EVENTS
    assert T._FEATURE_ON_ONLY["enhanced_security"] == "enhanced_security"     # installs with it on
    src = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    assert "nonadmin_trimmed:" in src and "enhanced_security: \"Enhanced security\"" in src


@pytest.mark.parametrize("on, admin, answers, counted", [
    (True, False, 1, 1), (True, False, 3, 3), (True, True, 1, 0), (False, False, 1, 0), (None, False, 1, 0),
], ids=["member-trimmed", "each-answer-once", "administrator", "switch-off", "switch-unset"])
def test_the_guard_counts_each_trimmed_answer_once(monkeypatch, on, admin, answers, counted):
    """Review of 0.38.382's last fixes, N4 (and the recheck's B-new-2): the count of a trimmed answer moved to the
    registered command's guard (ws_common, send_result), so the settings golden, which calls a command past the guard,
    no longer records it. Here behind the guard: each answer a member gets trimmed counts nonadmin_trimmed once, and an
    administrator's answer or one with Enhanced security off counts nothing."""
    from custom_components.padspan_ha import telemetry as T
    seen: list[str] = []
    monkeypatch.setattr(T, "bump", lambda hass, event, n=1: seen.append(event) or True)

    async def _handler(hass, connection, msg):
        for _ in range(answers):
            connection.send_result(msg["id"], {"settings": {}})
    _guarded(_handler, _house(on), {"type": "padspan_ha/settings_get"}, admin=admin)
    assert seen.count("nonadmin_trimmed") == counted, seen


def test_the_settings_card_says_what_a_non_admin_no_longer_gets():
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    card = src[src.index("// ── Enhanced security"):src.index("// ── Help improve PadSpan")]
    # What a member is sent: only what each screen may show them (member_answers.py), never the radio data.
    assert "for each screen, only the details it may show them" in card
    assert "Never signal strengths, readings or distances, device addresses, phones' private keys or raw broadcasts" in card


# ── the review's leaks (2026-12-21) ──────────────────────────────────────────

def _registry(h, keys_ephemeral=(), keys_saved=(), keys_promoted=()):
    from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY
    from custom_components.padspan_ha.device_registry import DeviceRegistry
    reg = DeviceRegistry(SimpleNamespace(data={}))
    out = {}
    for k in keys_ephemeral:
        out[k] = reg.resolve_or_create(k)
    for k in keys_saved:
        out[k] = reg.resolve_or_create(k, persist=True)
    for k in keys_promoted:
        reg.resolve_or_create(k)
        out[k] = reg._promote_ephemeral(k)
    h.data[DOMAIN][DATA_DEVICE_REGISTRY] = reg
    return out


def test_a_padspan_id_worked_out_from_an_address_gets_a_stand_in():
    """An unsaved device's PadSpan ID is a hash of its key (device_registry._ephemeral_padspan_id), so it could be
    worked back to the address; a saved device's random ID cannot, and stays (Follow links use it)."""
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    h = _house(True)
    ids = _registry(h, keys_ephemeral=[f"ble:{_MAC1}"], keys_saved=[f"ble:{_MAC2}"], keys_promoted=["AA:BB:CC:00:11:22"])
    eph, saved, promoted = ids[f"ble:{_MAC1}"], ids[f"ble:{_MAC2}"], ids["AA:BB:CC:00:11:22"]
    assert eph == _ephemeral_padspan_id(_normalize_key(f"ble:{_MAC1}"))
    assert promoted == _ephemeral_padspan_id(_normalize_key("AA:BB:CC:00:11:22"))
    payload = {"objects": {"list": [{"key": f"ble:{_MAC1}", "padspan_id": eph}, {"key": f"ble:{_MAC2}", "padspan_id": saved},
                                    {"padspan_id": promoted}]}, "frames": [{"o": [{"pid": eph}]}], "by_pid": {eph: 1}}
    out = _tf(h, _conn(False), payload)
    a, b, c = out["objects"]["list"]
    for pid in (a["padspan_id"], c["padspan_id"], out["frames"][0]["o"][0]["pid"]):
        assert re.fullmatch(r"ps_[0-9a-f]{12}", pid) and pid not in (eph, promoted)
    assert a["padspan_id"] == out["frames"][0]["o"][0]["pid"] and list(out["by_pid"]) == [a["padspan_id"]]
    assert b["padspan_id"] == saved
    assert eph not in json.dumps(out) and promoted not in json.dumps(out)
    # Sent back, the stand-in is the real ID again.
    assert _uf(h, _conn(False), a["padspan_id"]) == (eph, True)
    # Off, or for an admin: the IDs as they are.
    assert _tf(h, _conn(True), payload) is payload


def _notify_link(monkeypatch, h, conn, key):
    from custom_components.padspan_ha import presence_coordinator as PC
    from custom_components.padspan_ha import ws_notify as N
    sent = {}

    async def _send(hass, pairs, title, message, context=None, link="", repeats=None):
        sent["link"] = link
        return [(t, a, t, None) for t, a in pairs]
    monkeypatch.setattr(PC, "async_send_follow_alert", _send)
    _run(N.ws_notify_test(h, conn, {"id": 1, "key": key, "recipients": [["notify.x", ""]]}))
    return sent["link"]


def test_follow_test_link_never_carries_the_address_for_a_trimmed_screen(monkeypatch):
    """A trimmed screen sends no Test since 2026-12-28: its alert form is read only, and notify_test is an
    administrator's while the switch is on (the owner's choice), so nothing is sent and no link is made. An
    administrator's link is as before."""
    from urllib.parse import unquote
    h, conn = _house(True), _conn(False)
    _registry(h, keys_ephemeral=[f"ble:{_MAC2}"])
    for key in (_tf(h, conn, f"ble:{_MAC1}"), _tf(h, conn, f"ble:{_MAC2}")):
        with pytest.raises(KeyError):                       # _notify_link reads the link sent: none was
            _notify_link(monkeypatch, h, conn, key)
        assert conn.send_error.call_args.args[1] == C.ENHANCED_SECURITY_CODE
    # An administrator's link is as before.
    link = unquote(_notify_link(monkeypatch, h, _conn(True), f"ble:{_MAC1}"))
    assert f"ble:{_MAC1}" in link


def test_addresses_spelled_without_colons_are_hidden():
    """An entity's unique_id and a followed object's tag id spell the address with underscores (or none)."""
    h = _house(True)
    payload = {"entities": [{"unique_id": f"padspan_ha__ble_{_MAC1.replace(':', '_')}__dist__{_MAC2.replace(':', '_')}",
                             "entity_id": "sensor.keys_distance_kitchen"},
                            {"unique_id": f"padspan_ha__irk_{_IRK}__tracker"},
                            {"unique_id": "padspan_ha__ibeacon_fda50693-a4e2-4fb1-afcf-c6eb07647825_10011_19641__area"},
                            {"unique_id": f"padspan_ha__{_MAC2.replace(':', '')}__area"}],
               "followed_tag_mappings": [{"tag_id": "padspan_ble_" + _MAC1.lower().replace(":", "_")},
                                         {"tag_id": "padspan_ibeacon_fda50693_a4e2_4fb1_afcf_c6eb07647825_10011_19641"}],
               "by_type": {"distance": 3, "scanner_distance": 2}}
    out = _tf(h, _conn(False), payload)
    text = json.dumps(out).lower()
    for raw in (_MAC1, _MAC2, _IRK, "fda50693", "c6eb07647825", "a4e2"):
        flat = raw.lower()
        assert flat not in text and flat.replace(":", "_") not in text and flat.replace(":", "") not in text, raw
    # The same device has the same stand-in however its address is spelled.
    mac1 = _tf(h, _conn(False), _MAC1)
    assert mac1 in out["entities"][0]["unique_id"] and mac1 in out["followed_tag_mappings"][0]["tag_id"]
    # The entity ids are Home Assistant's own, used to read its states: as they are.
    assert out["entities"][0]["entity_id"] == "sensor.keys_distance_kitchen"
    assert out["by_type"] == {"distance": 3, "scanner_distance": 2}, "the Entities audit's counts stay"


def test_the_entities_audit_sends_no_distance_reading(monkeypatch):
    from custom_components.padspan_ha import ws_diagnostics as D
    ents = {e: SimpleNamespace(platform=DOMAIN, entity_id=e, unique_id=u, disabled_by=None, device_id=None) for e, u in (
        ("sensor.keys_kitchen", f"padspan_ha__ble_{_MAC1.replace(':', '_')}__dist__{_MAC2.replace(':', '_')}"),
        ("sensor.keys_distance", f"padspan_ha__ble_{_MAC1.replace(':', '_')}__distance"),
        ("sensor.keys_area", f"padspan_ha__ble_{_MAC1.replace(':', '_')}__area"))}
    monkeypatch.setattr(D.entity_registry, "async_get", lambda hass: SimpleNamespace(entities=ents), raising=False)
    from datetime import datetime, timezone
    monkeypatch.setattr(D.dt_util, "utcnow", lambda: datetime(2026, 12, 21, tzinfo=timezone.utc), raising=False)

    def _run_audit(on, admin):
        h, conn = _house(on), _conn(admin)
        states = {"sensor.keys_kitchen": "2.4", "sensor.keys_distance": "1.1", "sensor.keys_area": "Kitchen"}
        h.states.get = lambda eid: SimpleNamespace(state=states[eid], last_changed=None, last_updated=None, attributes={})
        _through(D.ws_ha_entities_audit, h, conn, {"id": 1, "type": "padspan_ha/ha_entities_audit"})
        return conn.send_result.call_args.args[1]
    out = _run_audit(True, False)
    st = {e["entity_id"]: e["state"] for e in out["entities"]}
    assert st == {"sensor.keys_kitchen": None, "sensor.keys_distance": None, "sensor.keys_area": "Kitchen"}
    assert out["by_type"] == {"scanner_distance": 1, "distance": 1, "area": 1}
    assert not _leaks(out) and _MAC1.replace(":", "_") not in json.dumps(out)
    for on, admin in ((False, False), (True, True)):
        st = {e["entity_id"]: e["state"] for e in _run_audit(on, admin)["entities"]}
        assert st["sensor.keys_kitchen"] == "2.4" and st["sensor.keys_distance"] == "1.1"


def test_tags_status_hides_the_tag_ids():
    from custom_components.padspan_ha import websocket as W
    h, conn = _house(True), _conn(False)
    _through(W.ws_tags_status, h, conn, {"id": 1, "type": "padspan_ha/tags_status"})
    out = conn.send_result.call_args.args[1]
    text = json.dumps(out).lower()
    assert out["followed_tag_mappings"] and _MAC1.lower().replace(":", "_") not in text and _MAC1.lower() not in text


def test_occupancy_names_a_thing_seen_by_its_stand_in(monkeypatch):
    from custom_components.padspan_ha import ws_occupancy as O

    async def _est(hass):
        return {"people": [{"name": "Sam", "room": "Kitchen"}],
                "evidence": {"things_seen": [{"label": f"ble:{_MAC1}", "kind": "ble", "room": "Hall"}]}}
    monkeypatch.setattr(O, "compute_occupancy_estimate", _est)
    for on, admin, raw in ((True, False, False), (True, True, True), (False, False, True)):
        conn = _conn(admin)
        _through(O.ws_occupancy_estimate, _house(on), conn, {"id": 1, "type": "padspan_ha/occupancy_estimate"})
        out = conn.send_result.call_args.args[1]
        assert out["people"] == [{"name": "Sam", "room": "Kitchen"}]
        assert (out["evidence"]["things_seen"][0]["label"] == f"ble:{_MAC1}") is raw
        if not raw:
            assert not _leaks(out)


def test_ingest_rules_uuids_are_hidden():
    h = _house(True)
    rules = {"ingest_rules": [{"match": {"uuids": ["FDA50693-A4E2-4FB1-AFCF-C6EB07647825", "fda50693a4e24fb1afcfc6eb07647825"],
                                         "ouis": ["C4:00:00"]}}]}
    out = _tf(h, _conn(False), rules)
    u = out["ingest_rules"][0]["match"]["uuids"]
    assert u[0] == u[1] and u[0].startswith("hidden-") and "fda50693" not in json.dumps(out).lower()
    assert out["ingest_rules"][0]["match"]["ouis"] == ["C4:00:00"]


# ── the secret: made once, kept in PadSpan's own store ───────────────────────

class _Disk:
    files: dict = {}

    def __init__(self, hass, version, key):
        self.key = key

    async def async_load(self):
        return self.files.get(self.key)

    async def async_save(self, data):
        self.files[self.key] = json.loads(json.dumps(data))


def test_stand_ins_survive_a_restart_and_need_no_setting(monkeypatch):
    monkeypatch.setattr(_Disk, "files", {})
    monkeypatch.setattr(C, "Store", _Disk)
    before = _tf(_house(True), _conn(False), {"k": f"ble:{_MAC1}"})
    assert list(_Disk.files) == [C.ENHANCED_SECURITY_STORE_KEY] and len(_Disk.files[C.ENHANCED_SECURITY_STORE_KEY]["secret"]) == 64
    # A restart: a new Home Assistant, the same store. The same stand-in, and the old one still goes back.
    h = _house(True)
    assert _tf(h, _conn(False), {"k": f"ble:{_MAC1}"}) == before
    h2 = _house(True)                     # a page left open across the restart, before any answer was trimmed
    h2.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = [_MAC1]
    # Learnt from a snapshot build, which runs as Home Assistant runs it (#118).
    from tests.conftest import background_task, executor_job
    h2.async_add_executor_job, h2.async_create_background_task = executor_job, background_task
    assert _uf(h2, _conn(False), before["k"]) == (f"ble:{_MAC1}", True)
    # It is no setting: not in the settings, and the Settings screen never sees it.
    assert "secret" not in json.dumps(h.data[DOMAIN][DATA_SETTINGS].data)


def test_the_stand_ins_in_use_are_never_forgotten(monkeypatch):
    monkeypatch.setattr(C, "_HIDDEN_MAX", 50)
    h, conn = _house(True), _conn(False)
    mine = _tf(h, conn, _MAC1)
    for i in range(200):                  # a busy street's strangers, with the followed device in every answer
        _tf(h, conn, [f"AA:BB:CC:DD:{i // 256:02X}:{i % 256:02X}", _MAC1])
    assert _uf(h, conn, mine) == (_MAC1, True)


def _copies_made(monkeypatch) -> list:
    """How many times the guard made a member's copy of an answer (member_view)."""
    made: list = []
    real = C.member_view
    monkeypatch.setattr(C, "member_view", lambda hd, decl, value: made.append(1) or real(hd, decl, value))
    return made


def _snapshot_answer(h, build, slim=False, **extra):
    async def _handler(hass, connection, msg):
        connection.trim_same_build(build, slim)
        connection.send_result(msg["id"], {"snapshot": {**build, "slim": slim}, **extra})
    return _guarded(_handler, h, {"type": "padspan_ha/live_snapshot"}).result


def test_one_trimmed_copy_per_snapshot_build(monkeypatch):
    """Every member's screen polling the same build gets the one copy the guard made of it; a new build, a new one."""
    h = _house(True)
    build = {"objects": {"list": [{"key": f"ble:{_MAC1}", "rssi": -50}]}}
    made = _copies_made(monkeypatch)
    one, two = _snapshot_answer(h, build), _snapshot_answer(h, build)
    assert one == two and len(made) == 1 and "rssi" not in one["snapshot"]["objects"]["list"][0]
    _snapshot_answer(h, dict(build))                      # a new build: a new copy
    assert len(made) == 2


def test_how_old_the_build_is_is_each_answers_own(monkeypatch):
    """One trimmed copy per build, but its age is the asking's: a calibration
    capture ages its readings by it (Low-power refresh shares a build for up to
    a minute, #118), and a copy kept from the first answer would say 1 s for good."""
    h = _house(True)
    build = {"objects": {"list": [{"key": f"ble:{_MAC1}", "rssi": -50}]}}
    made = _copies_made(monkeypatch)
    sent = [_snapshot_answer(h, build, built_s_ago=age) for age in (1.0, 31.0)]
    assert [s["built_s_ago"] for s in sent] == [1.0, 31.0]
    assert len(made) == 1, "the build's copy is made once, as before"


def test_the_snapshot_command_names_its_build():
    src = (_ROOT / "custom_components" / "padspan_ha" / "snapshot_builder.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_live_snapshot"):]
    assert "_build = snap" in body and "connection.trim_same_build(_build, bool(msg.get(\"slim\")))" in body


# ── second review (2026-12-21) ───────────────────────────────────────────────

_ESP = "D0C050D1E9C4"                 # ESPresense's address: twelve hex digits, no separator


def test_addresses_in_every_spelling_are_hidden():
    h, conn = _house(True), _conn(False)
    payload = {"objects": {"list": [
        {"key": f"ble:{_ESP}", "address": _ESP, "name": _ESP.lower(), "room": "Hall"},       # an unnamed ESPresense device
        {"key": "ble:AA-BB-CC-00-11-22", "address": "AA-BB-CC-00-11-22", "name": "aa-bb-cc-00-11-22"},   # BlueZ
        {"key": f"ble:{_MAC1}", "name": "Keys", "best_name": "Phone 2026-12-21"}]},
        "dates": ["2026-12-21T14:13:20+00:00", "0000feed-0000-1000-8000-00805f9b34fb"], "map_id": "0123456789abcdef"}
    out = _tf(h, conn, payload)
    assert not _leaks(out), _leaks(out)
    a, b, c = out["objects"]["list"]
    assert a["key"] == "ble:" + a["address"] and a["address"] == a["name"], "one device, one stand-in, however cased"
    assert b["key"] == "ble:" + b["address"] and b["address"] == b["name"]
    assert c["best_name"] == "Phone 2026-12-21" and out["dates"] == payload["dates"] and out["map_id"] == "0123456789abcdef"
    # Sent back, each comes back in the spelling it had.
    assert _uf(h, conn, a["key"]) == (f"ble:{_ESP}", True)
    assert _uf(h, conn, b["key"]) == ("ble:AA-BB-CC-00-11-22", True)


def test_the_golden_snapshot_in_other_spellings_trims_clean():
    """The golden house's snapshot with its addresses rewritten the ESPresense and BlueZ ways."""
    snap = json.loads((_ROOT / "tests" / "golden" / "snapshot" / "builds.json").read_text(encoding="utf-8"))["records"][-1]["snapshot"]
    raw = json.dumps(snap)
    macs = sorted(set(re.findall(r"(?<![0-9A-Fa-f])(?:[0-9A-F]{2}:){5}[0-9A-F]{2}(?![0-9A-Fa-f])", raw)))
    assert len(macs) > 10
    for i, m in enumerate(macs):
        raw = raw.replace(m, m.replace(":", "") if i % 2 else m.replace(":", "-"))
    out = _mv(_house(True), "live_snapshot", {"snapshot": json.loads(raw)})["snapshot"]
    assert not _leaks(out), _leaks(out)[:5]


def test_a_stand_in_not_remembered_is_searched_for_rarely(monkeypatch):
    from custom_components.padspan_ha import snapshot_builder as SB
    from custom_components.padspan_ha.const import DATA_OBJECTS
    calls = {"snap": 0, "objs": 0}
    build = {"objects": {"list": []}}

    async def _snap(hass):
        calls["snap"] += 1
        return build
    monkeypatch.setattr(SB, "_live_snapshot", _snap)
    h, conn = _house(True), _conn(False)
    h.data[DOMAIN][DATA_OBJECTS] = SimpleNamespace(all=lambda: calls.__setitem__("objs", calls["objs"] + 1) or {})
    ask = lambda: _uf(h, conn, "HIDDEN-0123456789AB")     # noqa: E731
    assert ask() == ("HIDDEN-0123456789AB", False)
    assert ask() == ("HIDDEN-0123456789AB", False)
    assert calls == {"snap": 1, "objs": 1}, "within 10 s: no second search"
    monkeypatch.setattr(C, "_LEARN_EVERY_S", 0.0)
    ask()
    assert calls == {"snap": 2, "objs": 1}, "the same build: the miss stays a miss"
    build = {"objects": {"list": []}}                    # a new build
    ask()
    assert calls == {"snap": 3, "objs": 2}


def test_an_unknown_padspan_id_stand_in_says_reload():
    h, conn = _house(True), _conn(False)
    ids = _registry(h, keys_saved=[f"ble:{_MAC2}"])
    inner = AsyncMock()
    wrapped = C.trim_if_enhanced_security(inner)
    _run(wrapped(h, conn, {"id": 1, "padspan_id": "ps_0123456789ab"}))
    inner.assert_not_awaited()
    assert conn.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE)
    # A saved device's random ID is one this caller was given: it goes through.
    _run(wrapped(h, conn, {"id": 2, "padspan_id": ids[f"ble:{_MAC2}"]}))
    assert inner.await_args.args[2]["padspan_id"] == ids[f"ble:{_MAC2}"]


@pytest.mark.parametrize("on,admin", [(False, False), (True, True)])
def test_a_remembered_stand_in_never_reaches_an_untrimmed_command(on, admin):
    """A page still showing stand-ins after the switch went off, or after its user was made an administrator."""
    h = _house(True)
    hid = _tf(h, _conn(False), _MAC1)                    # given out while the switch was on
    h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] = on
    data = _send(h, _conn(admin), follow_remove=[_MAC2], follow_add=[hid])
    assert _MAC1 in data["followed_addrs"] and not any("HIDDEN" in a.upper() for a in data["followed_addrs"])
    # One this house never gave out: as sent (no refusal for an administrator), and nothing else changes.
    inner = AsyncMock()
    msg = {"id": 3, "key": "HIDDEN-0123456789AB", "x": f"ble:{_MAC2}"}
    _run(C.trim_if_enhanced_security(inner)(h, _conn(admin), dict(msg)))
    assert inner.await_args.args[2] == msg


def test_the_slim_and_full_copies_each_keep_their_slot(monkeypatch):
    h = _house(True)
    build = {"objects": {"list": [{"key": f"ble:{_MAC1}"}]}}
    made = _copies_made(monkeypatch)
    full1, slim1, full2, slim2 = (_snapshot_answer(h, build, slim) for slim in (False, True, False, True))
    assert full1 == full2 and slim1 == slim2 and len(made) == 2
    assert full1["snapshot"]["slim"] is False and slim1["snapshot"]["slim"] is True


# ── third review (2026-12-21) ────────────────────────────────────────────────

_UUID_RAW = "fda50693-a4e2-4fb1-afcf-c6eb07647825"
_RAWS = [_MAC1, "AA-BB-CC-00-11-22", _ESP, _IRK, _UUID_RAW]


def _flat(text: str) -> str:
    return re.sub(r"[:\-_ ]", "", text).lower()


def _restart(h):
    """Home Assistant restarted: the same secret (its own store), nothing remembered."""
    salt = h.data[DOMAIN][C._DATA_HIDDEN]["salt"]
    h.data[DOMAIN].pop(C._DATA_HIDDEN)
    return salt


@pytest.mark.parametrize("field", ["hidden_map_ids", "follow_add"])
def test_a_stand_in_moved_out_of_its_place_is_refused_and_never_read_back(field):
    """A stand-in turned back only where it was given: glued to a hex digit, followed by a letter, or without the
    prefix it came after, it is refused, and the member never reads the real value back."""
    h, member = _house(True), _conn(False)
    given = _tf(h, member, {"mac": f"ble:{_MAC1}", "dash": "ble:AA-BB-CC-00-11-22", "bare": f"ble:{_ESP}",
                            "irk": f"irk:{_IRK}", "ibeacon": f"ibeacon:{_UUID_RAW}:7:9"})
    toks = {k: re.search(r"(?i)hidden-[0-9a-f]{12}", v).group(0) for k, v in given.items()}
    for kind, tok in toks.items():
        variants = ["a" + tok, tok + "z", tok + "a"]
        if kind in ("irk", "ibeacon"):
            variants.append(tok)                                   # the prefix it came after, left out
        for v in variants:
            before = json.dumps(h.data[DOMAIN][DATA_SETTINGS].data, sort_keys=True)
            _send(h, member, **{field: [v]})
            # Turned back, these would read as something other than the real value's own hidden form (a48:87:…,
            # D0C050D1E9C4z, a bare IRK or UUID): refused, and nothing changes. The rest either hide again exactly
            # as sent (48:87:…z, still a MAC followed by a letter) or hold no stand-in at all (…a, a 13th hex
            # digit): kept as the text they are, and read back hidden again.
            if v[0] == "a" or (kind == "bare" and v.endswith("z")) or v == tok:
                assert member.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE), (kind, v)
                assert json.dumps(h.data[DOMAIN][DATA_SETTINGS].data, sort_keys=True) == before, (kind, v)
            seen = _flat(json.dumps(_settings_for(h, member)))
            for raw in _RAWS:
                assert _flat(raw) not in seen, (kind, v, raw)
    # In its place, each still goes through (an address alone is its own place).
    data = _send(h, member, follow_add=[given["mac"].upper(), given["irk"].upper(), toks["mac"]])
    member.send_error.assert_not_called()
    assert f"BLE:{_MAC1}" in data["followed_addrs"] and f"IRK:{_IRK}".upper() in data["followed_addrs"]


def test_two_screens_after_a_restart_both_find_their_device(monkeypatch):
    """The second request arriving while the first one's search runs waits for it, then looks again."""
    from custom_components.padspan_ha import snapshot_builder as SB
    h = _house(True)
    build = {"objects": {"list": [{"key": f"ble:{_MAC1}"}, {"key": "ble:11:22:33:44:55:66"}]}}
    out = _tf(h, _conn(False), build)
    k1, k2 = (o["key"] for o in out["objects"]["list"])
    salt = _restart(h)

    async def _secret(hass):
        return salt
    monkeypatch.setattr(C, "_secret", _secret)
    calls = []

    async def _slow(hass):
        calls.append(1)
        await asyncio.sleep(0.1)
        return build
    monkeypatch.setattr(SB, "_live_snapshot", _slow)
    seen = []

    async def _handler(hass, connection, msg):
        seen.append(msg["key"])
        connection.send_result(msg["id"], {})
    wrapped = C.trim_if_enhanced_security(_handler)
    ca, cb = _conn(False), _conn(False)

    async def _both():
        a = asyncio.create_task(wrapped(h, ca, {"id": 1, "key": k1}))
        await asyncio.sleep(0.02)
        b = asyncio.create_task(wrapped(h, cb, {"id": 2, "key": k2}))
        await a
        await b
    _run(_both())
    assert sorted(seen) == sorted([f"ble:{_MAC1}", "ble:11:22:33:44:55:66"])
    ca.send_error.assert_not_called()
    cb.send_error.assert_not_called()
    assert len(calls) == 1, "one search, shared"


def test_the_search_trims_a_build_only_its_slim_copy_was_made_from(monkeypatch):
    """The slim copy leaves strangers out: a build only it was made from is still searched."""
    from custom_components.padspan_ha import snapshot_builder as SB
    h = _house(True)
    build = {"objects": {"list": [{"key": f"ble:{_MAC1}"}, {"key": "ble:11:22:33:44:55:66"}]}}
    k2 = _tf(h, _conn(False), build)["objects"]["list"][1]["key"]
    salt = _restart(h)

    async def _secret(hass):
        return salt
    monkeypatch.setattr(C, "_secret", _secret)

    async def _snap(hass):
        return build
    monkeypatch.setattr(SB, "_live_snapshot", _snap)

    async def _slim(hass, connection, msg):                 # a wall screen's slim poll of this build, first
        connection.trim_same_build(build, True)
        connection.send_result(msg["id"], {"objects": {"list": [build["objects"]["list"][0]]}})
    _run(C.trim_if_enhanced_security(_slim)(h, _conn(False), {"id": 1}))
    assert _uf(h, _conn(False), k2) == ("ble:11:22:33:44:55:66", True)


def test_a_refusal_to_a_trimmed_caller_names_no_address():
    h, conn = _house(True), _conn(False)

    async def _handler(hass, connection, msg):
        connection.send_error(msg["id"], "unknown_error", f"No profile for ble:{_MAC1}",
                              translation_placeholders={"device": f"irk:{_IRK}"})
    err = _guarded(_handler, h, {"type": "padspan_ha/x"}).error
    assert err["code"] == "unknown_error" and _MAC1 not in err["message"] and "HIDDEN-" in err["message"]
    assert _IRK not in err["translation_placeholders"]["device"]
    assert _MAC1 in _guarded(_handler, h, {"type": "padspan_ha/x"}, admin=True).error["message"]


# ── fourth review (2026-12-21) ───────────────────────────────────────────────

@pytest.mark.parametrize("field", ["follow_add", "hidden_map_ids"])
@pytest.mark.parametrize("case", [str.lower, str.upper])
def test_a_padspan_id_stand_in_never_reads_back_as_the_real_id(field, case):
    """Follow upper-cases what it stores (PS_…): the real ID behind a stand-in, stored that way, is hidden again on
    the way out, so its address can never be worked back from it."""
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    h, member = _house(True), _conn(False)
    real = _ephemeral_padspan_id(_normalize_key(f"ble:{_MAC1}"))
    shown = _tf(h, member, {"padspan_id": real})["padspan_id"]
    assert shown != real
    _send(h, member, **{field: [case(shown)]})
    member.send_error.assert_not_called()
    seen = json.dumps(_settings_for(h, member)).lower()
    assert real not in seen and shown in seen
    # And a stand-in for one PadSpan ID is never taken for another's: moved, it does not re-hide as sent.
    assert _uf(h, member, case(shown)) == (real, True)


def test_raw_guesses_from_a_trimmed_caller_are_refused():
    """The guess oracle: raw values written into a setting and read back as stand-ins would match a device's.
    Every spelling of an address, an IRK, an iBeacon UUID or a worked-out PadSpan ID in a trimmed caller's
    message, with no stand-in beside it, is refused."""
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    h, member = _house(True), _conn(False)
    guesses = [f"ibeacon:{_UUID_RAW}", _MAC1, "AA-BB-CC-00-11-22", _ESP, f"ble:{_ESP}", f"irk:{_IRK}",
               _ephemeral_padspan_id(_normalize_key(f"ble:{_MAC2}")).upper(), f"see {_MAC2} here"]
    for field in ("hidden_map_ids", "follow_add", "locate_self_key"):
        for g in guesses:
            before = json.dumps(h.data[DOMAIN][DATA_SETTINGS].data, sort_keys=True)
            _send(h, member, **{field: g if field == "locate_self_key" else [g]})
            # (A phone's key typed outside a place for one is the guard's to refuse, before any command sees it.)
            assert member.send_error.call_args.args[1] == ("unauthorized" if g.startswith("irk:")
                                                          and field == "hidden_map_ids" else "not_found"), (field, g)
            assert json.dumps(h.data[DOMAIN][DATA_SETTINGS].data, sort_keys=True) == before, (field, g)
    # A stand-in with a raw address beside it is refused too: hidden again, it would not read as sent.
    tok = _tf(h, member, _MAC1)
    _send(h, member, follow_add=[f"{tok} {_MAC2}"])
    assert member.send_error.call_args.args[1] == "not_found"
    # Ordinary words, and every stand-in the member was given, still go through.
    data = _send(h, member, hidden_map_ids=["0123456789abcdef", "kitchen-plan"], follow_add=[tok])
    member.send_error.assert_not_called()
    assert data["hidden_map_ids"] == ["0123456789abcdef", "kitchen-plan"] and _MAC1 in data["followed_addrs"]


class _CachingHAError(Exception):
    """Home Assistant's HomeAssistantError as shipped (homeassistant/exceptions.py, 2024.2+): a translation key and
    placeholders, and str() that keeps the text it made the first time."""
    _message = None
    generate_message = False

    def __init__(self, *args, translation_domain=None, translation_key=None, translation_placeholders=None):
        if not args and translation_key and translation_domain:
            self.generate_message = True
            args = (translation_key,)
        super().__init__(*args)
        self.translation_domain, self.translation_key = translation_domain, translation_key
        self.translation_placeholders = translation_placeholders

    def __str__(self):
        if self._message:
            return self._message
        self._message = (f"[{self.translation_key}] {self.translation_placeholders}" if self.generate_message
                         else super().__str__())
        return self._message


_CAUGHT: list = []


class _Catching(AttributeFakeConnection):
    """A connection that keeps the exception Home Assistant was asked to answer (async_handle_exception)."""

    def async_handle_exception(self, msg, err) -> None:
        _CAUGHT.append(err)
        AttributeFakeConnection.async_handle_exception(self, msg, err)


def _escaped(make, admin=False, read_first=False):
    """What Home Assistant answers with when `make()` escapes a command, as the guard hands it on: (its text, the
    exception). Every padspan_ha command's exception goes out through the guard (ws_common._KeyGuard)."""
    from voluptuous.humanize import humanize_error

    def _boom(hass, connection, msg):
        err = make()
        if read_first:
            str(err)                                   # logged before it was raised: its text is kept
        raise err
    _CAUGHT.clear()
    h, msg = _house(True), {"id": 1, "type": "padspan_ha/x"}

    async def go():
        await C._hidden_ready(h)
        C.keys_guarded(_boom)(h, conn, msg)
    conn = _Catching(admin)
    _run(go()) if not admin else _boom_admin(_boom, h, conn, msg)
    err = _CAUGHT[-1]
    if isinstance(err, vol.Invalid):
        return humanize_error(msg, err), err
    return str(err), err


def _boom_admin(handler, h, conn, msg):
    """An administrator's command: Home Assistant answers what escapes it, through the caller's own connection."""
    try:
        C.keys_guarded(handler)(h, conn, msg)
    except Exception as err:  # noqa: BLE001 — as Home Assistant's own handler does
        conn.async_handle_exception(msg, err)


import voluptuous as vol  # noqa: E402


def test_an_exception_escaping_a_trimmed_command_names_no_address(monkeypatch):
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    from homeassistant.exceptions import HomeAssistantError
    real = _ephemeral_padspan_id(_normalize_key(f"ble:{_MAC1}"))
    said = f"no such device ble:{_MAC1} ({real})"
    noted = []
    monkeypatch.setattr(C, "_quiet_error", noted.append)
    cases = {
        "HomeAssistantError": lambda: HomeAssistantError(said),
        "cached text": lambda: _CachingHAError(said),
        "translation": lambda: _CachingHAError(translation_domain="padspan_ha", translation_key="x",
                                               translation_placeholders={"d": f"ble:{_MAC1}"}),
        "vol.Invalid": lambda: vol.Invalid(said),
        "vol.MultipleInvalid": lambda: vol.MultipleInvalid([vol.Invalid(said), vol.Invalid(f"also irk:{_IRK}")]),
    }
    for name, make in cases.items():
        for read_first in (False, True):
            text, err = _escaped(make, read_first=read_first)
            assert _MAC1 not in text and real not in text and _IRK not in text, (name, read_first, text)
            assert "HIDDEN-" in text, (name, text)
            if isinstance(err, _CachingHAError) and err.translation_placeholders:
                assert _MAC1 not in json.dumps(err.translation_placeholders)
            # An administrator's is as it was.
            text, _err = _escaped(make, admin=True, read_first=read_first)
            assert _MAC1 in text, (name, text)
    assert not [n for n in noted if n == "ws_common:es_hide_exception"], "nothing failed to hide, nothing counted"


def test_a_padspan_id_inside_a_refusal_is_hidden():
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    real = _ephemeral_padspan_id(_normalize_key(f"ble:{_MAC1}"))
    h, conn = _house(True), _conn(False)

    async def _handler(hass, connection, msg):
        connection.send_error(msg["id"], "not_found", f"Device {real.upper()} has no profile")
    said = _guarded(_handler, h, {"type": "padspan_ha/x"}).error["message"]
    assert real not in said.lower() and re.search(r"Device ps_[0-9a-f]{12} has", said)


def test_everything_a_trimmed_caller_was_sent_goes_back_through():
    """The guess check never refuses what the trim itself gave out: each golden snapshot, whole or one object at
    a time (a device's "how known"), sent back by the member it was trimmed for, is accepted."""
    for rec in json.loads((_ROOT / "tests" / "golden" / "snapshot" / "builds.json").read_text(encoding="utf-8"))["records"]:
        hass, member = _house(True), _conn(False)
        out = _tf(hass, member, rec["snapshot"])
        h = hass.data[DOMAIN][C._DATA_HIDDEN]
        for o in out["objects"]["list"]:
            assert C._unhide(h, {"type": "padspan_ha/device_how_known", "object": o})[1:] == (True, False), o["key"]
        assert C._unhide(h, {"x": out})[1:] == (True, False)


# ── fifth review (2026-12-22) ────────────────────────────────────────────────

def test_follows_test_refuses_a_guess(monkeypatch):
    """A raw key or a stand-in this house never gave out: refused, and nothing is sent (the link would name the
    device it hits). Since 2026-12-28 a member's Test is refused whatever it sends while the switch is on (a read-only
    alert form has none)."""
    h, member = _house(True), _conn(False)
    _registry(h, keys_saved=[f"ble:{_MAC2}"])
    for guess in (f"ble:{_MAC2}", _MAC2.lower(), "ble:HIDDEN-0123456789AB", f"ble:{_MAC2.replace(':', '-')}"):
        try:
            _notify_link(monkeypatch, h, member, guess)
            sent = True
        except KeyError:                                    # _notify_link reads the link sent: none was
            sent = False
        assert not sent and member.send_error.call_args.args[1] == C.ENHANCED_SECURITY_CODE, guess
        member.reset_mock()


# Spellings a followed key's tag id (padspan_ + every other character an underscore) turns into an address.
_TAG_SPELLINGS = ["C4 7C 8D 6A 12 34", "C4.7C.8D.6A.12.34", "C4_7C_8D_6A_12_34", "c4:7c-8d:6a-12:34", "x c47c8d6a1234",
                  "C4 7C 8D 6A 12 35", f"ibeacon {_UUID_RAW}", "IBEACON." + _UUID_RAW.replace("-", ".")]
# Spellings any setting turns into one: spaces stripped after the check, and "ﬀ" (U+FB00) upper-cased to "FF".
_STORED_SPELLINGS = ["D0C050D1E9C4 ", " d0c050d1e9c4", "\tD0C050D1E9C4", "D0C050D1E9C4\xa0", "C4:7C:8D:6A:12:\ufb00"]


@pytest.mark.parametrize("field,guess", [(f, g) for f in ("follow_add", "locate_self_key") for g in _TAG_SPELLINGS]
                         + [(f, g) for f in ("follow_add", "hidden_map_ids", "locate_self_key") for g in _STORED_SPELLINGS])
def test_a_guess_in_any_spelling_is_refused(field, guess):
    """A member's raw guess in any spelling the setting would store or show as an address is refused, and nothing is
    stored that tags_status or any later read could hand back as a device's stand-in. (The tag-id spellings only for
    followed keys: other settings never re-spell, so a Shelly-style name elsewhere still goes through.)"""
    h, member = _house(True), _conn(False)
    before = json.dumps(h.data[DOMAIN][DATA_SETTINGS].data, sort_keys=True)
    _send(h, member, **{field: guess if field == "locate_self_key" else [guess]})
    assert member.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE), repr(guess)
    assert json.dumps(h.data[DOMAIN][DATA_SETTINGS].data, sort_keys=True) == before


def test_tags_status_gives_a_tag_id_only_for_a_known_device():
    from custom_components.padspan_ha import websocket as W
    h = _house(True)
    _registry(h, keys_saved=[_MAC1])
    h.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = [_MAC1, "C47C.8D6A.1234"]   # the second, an admin's typing

    def _read(admin):
        c = _conn(admin)
        _through(W.ws_tags_status, h, c, {"id": 1, "type": "padspan_ha/tags_status"})
        return {m["tag_id"] for m in c.send_result.call_args.args[1]["followed_tag_mappings"]}
    member = _read(False)
    assert "" in member and len(member) == 2 and not any(_MAC1.lower().replace(":", "_") in t for t in member)
    # The admin's typing is no key and no device answers to it: nothing is ever sent under it, so no id is listed.
    assert _read(True) == {"padspan_" + _MAC1.lower().replace(":", "_"), ""}


def test_a_followed_padspan_id_is_hidden_once_in_its_tag_id():
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    real = _ephemeral_padspan_id(_normalize_key(f"ble:{_MAC1}"))
    out = _tf(_house(True), _conn(False), {"tag_id": f"padspan_{real}", "unique_id": f"padspan_ha__{real}__tracker",
                                           "padspan_id": real})
    stand_in = out["padspan_id"]
    assert out["tag_id"] == f"padspan_{stand_in}" and out["unique_id"] == f"padspan_ha__{stand_in}__tracker"


def test_assign_refuses_a_typed_receiver_address_in_any_spelling(monkeypatch):
    for typed in ("C4-7C:8D-6A:12-34", "c4:7c:8d:6a:12:34", _MAC2):
        seen, updated, conn = _assign(monkeypatch, True, False, lambda h, t=typed: t)
        assert conn.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE), typed
        assert not seen and not updated
    # A receiver named, not addressed (an ESPresense node), still goes by its name.
    seen, updated, conn = _assign(monkeypatch, True, False, lambda h: "espresense_kitchen")
    assert seen == ["espresense_kitchen"]


def test_checking_a_message_remembers_nothing_new(monkeypatch):
    """Raw values beside a stand-in are worked out to be refused, never remembered: a flood cannot push the
    stand-ins other screens use out of memory."""
    monkeypatch.setattr(C, "_HIDDEN_MAX", 200)
    h, member = _house(True), _conn(False)
    mine, other = _tf(h, member, f"ble:{_MAC1}"), _tf(h, member, f"ble:{_MAC2}")
    hd = h.data[DOMAIN][C._DATA_HIDDEN]
    before = (len(hd["fwd"]), len(hd["back"]), len(hd["text"]))
    flood = mine + " " + " ".join(f"02:00:00:00:{i >> 8 & 255:02X}:{i & 255:02X}" for i in range(400))
    assert _uf(h, member, {"follow_add": [flood]})[1] is False
    assert (len(hd["fwd"]), len(hd["back"]), len(hd["text"])) == before
    assert _uf(h, member, other) == (f"ble:{_MAC2}", True)


def test_a_shelly_style_name_outside_follow_still_goes_through():
    """The tag-id spelling check is Follow's alone: a receiver named the Shelly way, sent back in a device's
    "how known", is not refused."""
    h, member = _house(True), _conn(False)
    assert _uf(h, member, {"object": {"name": "shellyplus1pm-a8032abcdef0", "room": "Hall"}})[1] is True
    assert _uf(h, member, {"follow_add": ["shellyplus1pm-a8032abcdef0"]})[1] is False


# ── sixth review (2026-12-22) ────────────────────────────────────────────────

# Every padspan_ha Home Assistant service (services.yaml), on one side of the switch.
SERVICES_GATED = {"set_room_tag_map": ("__init__", "_set_map"), "dump_devices": ("__init__", "_dump_devices"),
                  "reload_screens": ("screens", "_reload"), "announce": ("screens", "_announce")}
SERVICES_OPEN = {"wled_on", "wled_off"}          # a light switched, as Home Assistant's own light services


def _service_user(hass, admin):
    users = {"u_admin": SimpleNamespace(is_admin=True), "u_member": SimpleNamespace(is_admin=False)}
    hass.auth = SimpleNamespace(async_get_user=AsyncMock(side_effect=lambda uid: users.get(uid)))
    return SimpleNamespace(context=SimpleNamespace(user_id=None if admin is None else ("u_admin" if admin else "u_member")),
                           data={})


def test_every_service_is_on_one_side_of_the_switch():
    import ast
    names = set(re.findall(r"(?m)^([a-z_]+):\s*$", (_ROOT / "custom_components" / "padspan_ha" / "services.yaml")
                           .read_text(encoding="utf-8")))
    assert names == set(SERVICES_GATED) | SERVICES_OPEN, names
    for service, (mod, fn) in SERVICES_GATED.items():
        tree = ast.parse((_ROOT / "custom_components" / "padspan_ha" / f"{mod}.py").read_text(encoding="utf-8"))
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == fn)
        assert "await refuse_service_if_enhanced(hass, call)" in ast.unparse(node), service


@pytest.mark.parametrize("on,admin,refused", [(True, False, True), (True, True, False), (True, None, False),
                                              (False, False, False), (None, False, False)])
def test_a_service_refuses_a_member_only_while_the_switch_is_on(on, admin, refused):
    """A signed-in member is refused with the switch on; an administrator, an automation (no user) and everyone
    with the switch off go on as before."""
    from homeassistant.exceptions import HomeAssistantError
    h = _house(on)
    call = _service_user(h, admin)
    if refused:
        with pytest.raises(HomeAssistantError, match="Only an admin can change this"):
            _run(C.refuse_service_if_enhanced(h, call))
    else:
        _run(C.refuse_service_if_enhanced(h, call))


def test_the_screens_services_refuse_a_member_with_the_switch_on():
    from homeassistant.exceptions import HomeAssistantError
    from custom_components.padspan_ha import screens as S
    h = _house(True)
    h.data[DOMAIN][DATA_SETTINGS].data["screens_remote_enabled"] = True
    handlers = {}
    h.services = SimpleNamespace(async_register=lambda d, name, fn, **kw: handlers.__setitem__(name, fn))
    S.register_services(h)
    for name in ("reload_screens", "announce"):
        member, admin = _service_user(h, False), _service_user(h, True)
        member.data = admin.data = {"message": "Dinner is ready"}
        with pytest.raises(HomeAssistantError, match="Only an admin"):
            _run(handlers[name](member))
        _run(handlers[name](admin))                             # an administrator's goes on


@pytest.mark.parametrize("typed", ["C4 7C 8D 6A 12 34", "c4.7c.8d.6a.12.34", "C47C.8D6A.1234", "c4 7c 8d",
                                   "c4:7c:8d", "kitchen c4-7c-8d-6a"])
def test_assign_refuses_a_typed_address_whole_or_part(monkeypatch, typed):
    seen, updated, conn = _assign(monkeypatch, True, False, lambda h: typed)
    assert conn.send_error.call_args.args[1:] == ("not_found", C.STALE_STAND_IN_MESSAGE)
    assert not seen and not updated


def test_assign_checks_the_area_first_for_a_member(monkeypatch):
    """A bad area answers the same whether the receiver was found: no yes/no about the receiver."""
    from custom_components.padspan_ha import ws_radios as R
    answers = []
    for source_of in (lambda h: _tf(h, _conn(False), _MAC2), lambda h: "espresense_nowhere"):
        monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(
            resolve=lambda s: C.RadioMatch(SimpleNamespace(id="dev1") if s == _MAC2 else None,
                                           "mac" if s == _MAC2 else "none", [])))
        monkeypatch.setattr(R.area_registry, "async_get", lambda hass: SimpleNamespace(async_list_areas=lambda: []),
                            raising=False)
        h, conn = _house(True), _conn(False)
        _run(R.ws_radio_area_set(h, conn, {"id": 1, "source": source_of(h), "area_name": "Nowhere"}))
        answers.append(conn.send_error.call_args.args[1])
    assert answers == ["area_not_found", "area_not_found"]


def test_no_part_of_an_address_is_left():
    """An address's first three bytes (prefix, the summary's common_prefixes), a default iBeacon name's UUID digits
    and a split beacon's last three bytes are hidden or left out."""
    raw = {"objects": {"list": [{"key": f"ble:{_MAC1}", "prefix": _MAC1[:8], "prefix_count": 2, "company_name": "Apple"},
                                {"key": f"ibeacon:{_UUID_RAW}:1:2:{_MAC2}", "name": f"iBeacon {_UUID_RAW[:8]} (00:00:41)",
                                 "best_name": f"iBeacon {_UUID_RAW[:8]}"}],
                       "summary": {"common_prefixes": {_MAC1[:8]: 3}, "total": 2}},
           "generated_at": "2026-09-21T14:13:20+00:00"}
    out = _mv(_house(True), "live_snapshot", {"snapshot": raw})["snapshot"]
    assert _leaks(raw) and not _leaks(out), _leaks(out)
    a, b = out["objects"]["list"]
    assert "prefix" not in a and a["company_name"] == "Apple" and "common_prefixes" not in out["objects"]["summary"]
    assert _UUID_RAW[:8] not in json.dumps(out) and "(00:00:41)" not in b["name"] and b["name"].startswith("iBeacon hidden-")
    assert out["generated_at"] == raw["generated_at"], "a time is no address"


def test_a_ble_transmitter_state_has_its_uuid_hidden():
    row = {"phones": [{"entity_id": "sensor.pixel_ble_transmitter", "state": f"{_UUID_RAW}-100-1",
                       "ibeacon_key": f"ibeacon:{_UUID_RAW}:100:1"}]}
    out = _tf(_house(True), _conn(False), row)["phones"][0]
    assert _UUID_RAW[:8] not in json.dumps(out) and out["state"].endswith("-100-1")
    assert out["state"].split("-100-1")[0] == out["ibeacon_key"].split(":")[1], "the same stand-in as its key's"


@pytest.mark.parametrize("real", [f"ble:IRK:{_IRK.upper()}", "ble:TILE:D0C050D1E9C4",
                                  "ble:IBEACON:" + _UUID_RAW.upper() + "-100-1", _UUID_RAW.replace("-", "") + "_100_1"])
def test_espresense_and_bermuda_keys_follow_by_their_stand_in(real):
    h, member = _house(True), _conn(False)
    shown = _tf(h, member, {"key": real})["key"]
    assert _flat(_UUID_RAW) not in _flat(shown) and _IRK not in shown.lower() and "d0c050d1e9c4" not in shown.lower()
    data = _send(h, member, follow_add=[shown])
    member.send_error.assert_not_called()
    assert real.upper() in data["followed_addrs"]
    # (Sent as "this is me" sends it: a key's stand-in comes back as the key only in a field for a key.)
    assert _run(C.unhidden_for(h, member, shown, "locate_self_key")) == (real, True), "this-is-me stores the key exactly"


def test_only_a_saved_random_padspan_id_goes_out_as_it_is():
    from custom_components.padspan_ha.device_registry import RANDOM_ID
    h, member = _house(True), _conn(False)
    ids = _registry(h, keys_saved=[f"ble:{_MAC1}"], keys_promoted=[f"ble:{_MAC2}"])
    reg = h.data[DOMAIN][__import__("custom_components.padspan_ha.const", fromlist=["x"]).DATA_DEVICE_REGISTRY]
    saved, promoted = ids[f"ble:{_MAC1}"], ids[f"ble:{_MAC2}"]
    assert reg.all_devices()[saved].get(RANDOM_ID) is True and RANDOM_ID not in reg.all_devices()[promoted]
    # A promoted (worked-out) ID whose key has since moved away, and a device saved before the mark: stand-ins.
    reg._devices[promoted]["identities"] = [{"kind": "ibeacon", "value": f"ibeacon:{_UUID_RAW}:1:2:{_MAC2}"}]
    legacy = "ps_0123456789ab"
    reg._devices[legacy] = {"padspan_id": legacy, "identities": [{"kind": "mac", "value": "AA:BB:CC:00:11:22"}]}
    out = _tf(h, member, {"a": saved, "b": promoted, "c": legacy})
    assert out["a"] == saved and out["b"] != promoted and out["c"] != legacy


def test_other_exceptions_keep_their_kind_and_a_lone_address_in_a_sentence_is_hidden():
    text, err = _escaped(lambda: KeyError("device D0C050D1E9C4 not found"))
    assert type(err) is KeyError and "D0C050D1E9C4" not in text

    async def _say(hass, connection, msg):
        connection.send_error(msg["id"], "not_found", "Device D0C050D1E9C4 is not a receiver")
    said = _guarded(_say, _house(True), {"type": "padspan_ha/x"}).error["message"]
    assert "D0C050D1E9C4" not in said and said.startswith("Device HIDDEN-")


# ── seventh review (2026-12-22) ──────────────────────────────────────────────

def test_how_known_never_turns_a_stand_in_into_its_address():
    """A device's "how known" echoes some fields into its sentence: a stand-in sent in one stays a stand-in, and an
    address in any answer's text is hidden (the seventh review's probe23)."""
    from custom_components.padspan_ha import ws_objects as O
    h, member = _house(True), _conn(False)
    st = h.data[DOMAIN][DATA_SETTINGS]
    st.get = lambda k, d=None: st.data.get(k, d)
    reals = [f"ble:{_ESP}", "ble:C4-7C-8D-6A-12-35", f"ble:{_MAC1}", f"irk:{_IRK}", _UUID_RAW.replace("-", "") + "_100_1"]
    shown = _tf(h, member, {"objects": {"list": [{"key": k, "address": k.split(":", 1)[-1] if k.startswith("ble:") else k}
                                                 for k in reals]}})
    for row in shown["objects"]["list"]:
        for value in (row["key"], row["address"]):
            for field in ("company_name", "maker_guess", "service_owner", "name"):
                member.reset_mock()
                _run(O.ws_device_how_known(h, member, {"id": 7, "type": "padspan_ha/device_how_known",
                                                       "object": {field: value}}))
                said = _flat(json.dumps(member.send_result.call_args.args[1]))
                for raw in (_ESP, "C4-7C-8D-6A-12-35", _MAC1, _IRK, _UUID_RAW):
                    assert _flat(raw) not in said, (value, field, said)
    # Ordinary words come back as they were sent.
    member.reset_mock()
    _run(O.ws_device_how_known(h, member, {"id": 8, "object": {"company_name": "Apple"}}))
    assert member.send_result.call_args.args[1]["how_known"].startswith("Apple")


def test_twelve_hex_digits_alone_in_any_text_are_hidden():
    out = _tf(_house(True), _conn(False), {"how_known": f"{_ESP}, from its company number.",
                                           "note": f"seen ({_ESP.lower()}) today", "entity_id": f"device_tracker.{_ESP.lower()}",
                                           "map_id": "0123456789abcdef", "uid": f"x_{_ESP}"})
    assert _ESP not in out["how_known"] and out["how_known"].startswith("HIDDEN-")
    assert _ESP.lower() not in out["note"]
    assert out["entity_id"] == f"device_tracker.{_ESP.lower()}", "an entity id is Home Assistant's own: kept"
    assert out["map_id"] == "0123456789abcdef" and out["uid"] == f"x_{_ESP}"


def test_a_members_follow_writes_no_label():
    """A label makes the device's Home Assistant entities (their ids and attributes carry its address), and
    labelling is an administrator's while the switch is on: a member's Follow labels nothing, and still follows
    (the seventh review's probe26). An administrator's Follow labels as before."""
    from custom_components.padspan_ha import ws_settings as WS
    from custom_components.padspan_ha.const import DATA_OBJECTS

    class _Objects:
        def __init__(self):
            self.d = {}

        def get(self, k):
            return self.d.get(k)

        async def async_set(self, k, label):
            self.d[k] = {"label": label}

    for admin in (False, True):
        h, conn = _house(True), _conn(admin)
        objs = h.data[DOMAIN][DATA_OBJECTS] = _Objects()
        reals = [f"ble:{_MAC1}", f"ibeacon:{_UUID_RAW}:100:1:C4:00:00:6A:12:99"]
        sent = [_tf(h, _conn(False), r) for r in reals] if not admin else reals
        orig = WS.get_bluetooth_live
        WS.get_bluetooth_live = lambda hass: None
        try:
            data = _send(h, conn, follow_add=sent)
        finally:
            WS.get_bluetooth_live = orig
        conn.send_error.assert_not_called()
        assert all(r.upper() in data["followed_addrs"] for r in reals)
        assert (objs.d == {}) is (not admin), objs.d


@pytest.mark.parametrize("typed", ["c4/7c/8d", "c4,7c,8d,6a,12,34", "c4+7c+8d+6a+12+35", "c47c8", "a8032abcd", "def0"])
def test_assign_confirms_no_typed_fragment(monkeypatch, typed):
    """Bytes split by any separator are refused, and a fragment of a name (odd-length hex, a Shelly name's tail)
    never matches by part: the answer is the same "no device" whether or not one would have matched."""
    from custom_components.padspan_ha import ws_radios as R
    devs = {"dev_shelly": "shellyplus1pm-a8032abcdef0", "dev_scanner": f"Kitchen proxy ({_MAC1})"}
    monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(
        resolve=lambda s: C.RadioMatch(SimpleNamespace(id="dev_shelly"), "partial", []) if s and s.lower() in devs["dev_shelly"]
        else C.RadioMatch(None, "none", [])))
    monkeypatch.setattr(R.area_registry, "async_get", lambda hass: SimpleNamespace(
        async_list_areas=lambda: [SimpleNamespace(name="Kitchen", id="kitchen")]), raising=False)
    updated = []
    monkeypatch.setattr(R.device_registry, "async_get", lambda hass: SimpleNamespace(
        async_update_device=lambda dev, area_id: updated.append(dev)), raising=False)
    monkeypatch.setattr(R, "_invalidate_snapshot_cache", lambda hass: None)
    h, conn = _house(True), _conn(False)
    _run(R.ws_radio_area_set(h, conn, {"id": 1, "source": typed, "area_name": "Kitchen"}))
    assert conn.send_error.call_args.args[1] in ("not_found", "device_not_found") and not updated


def test_assign_names_no_devices_to_a_member(monkeypatch):
    from custom_components.padspan_ha import ws_radios as R
    monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(
        resolve=lambda s: C.RadioMatch(None, "ambiguous", ["Kitchen proxy", "Kitchen proxy 2"])))
    monkeypatch.setattr(R.area_registry, "async_get", lambda hass: SimpleNamespace(
        async_list_areas=lambda: [SimpleNamespace(name="Kitchen", id="kitchen")]), raising=False)
    for admin, code in ((False, "device_not_found"), (True, "device_ambiguous")):
        h, conn = _house(True), _conn(admin)
        _run(R.ws_radio_area_set(h, conn, {"id": 1, "source": "kitchen proxy", "area_name": "Kitchen"}))
        assert conn.send_error.call_args.args[1] == code
        assert ("Kitchen proxy 2" in json.dumps(conn.send_error.call_args.kwargs)) is admin


def test_a_partial_address_in_any_name_is_hidden():
    out = _tf(_house(True), _conn(False), {"a": f"Kitchen iBeacon {_UUID_RAW[:8]}", "b": "Tag (6A-12-99)",
                                           "c": "Tag (6A:12:99)", "d": "ATC_6A1234", "e": "Lunch (12:30)"})
    assert _UUID_RAW[:8] not in out["a"] and "6A-12-99" not in out["b"] and "6A:12:99" not in out["c"]
    assert out["d"] == "ATC_6A1234", "an advertised name is the device's own (documented)"
    assert out["e"] == "Lunch (12:30)"


# ── eighth review (2026-12-22) ───────────────────────────────────────────────

def test_how_known_never_hands_describe_a_real_value_at_any_depth(monkeypatch):
    """Nested fields (service_uuids, all_addresses, device) keep the stand-ins a member sent, and the raw payload
    bytes are left out (the eighth review's probe29); a member's ordinary object gets the answer it always did."""
    from custom_components.padspan_ha import ws_objects as O
    h, member = _house(True), _conn(False)
    st = h.data[DOMAIN][DATA_SETTINGS]
    st.get = lambda k, d=None: st.data.get(k, d)
    tok = _tf(h, member, _MAC1)
    seen = []
    real_describe = O._describe
    monkeypatch.setattr(O, "_describe", lambda obj, *a: seen.append(obj) or real_describe(obj, *a))
    sent = {"address": tok, "manufacturer_data": {"76": tok}, "service_data": {"fe95": tok}, "service_uuids": [tok],
            "all_addresses": [tok], "device": {"name": tok, "model": [tok]}, "company_name": "Apple, Inc."}
    _run(O.ws_device_how_known(h, member, {"id": 1, "object": sent}))
    member.send_error.assert_not_called()
    assert _flat(_MAC1) not in _flat(json.dumps(seen[-1])), seen[-1]
    assert "manufacturer_data" not in seen[-1] and "service_data" not in seen[-1]
    # An administrator's goes to describe() as sent.
    admin = _conn(True)
    _run(O.ws_device_how_known(h, admin, {"id": 2, "object": {"address": _MAC1, "manufacturer_data": {"76": "0x10"}}}))
    assert seen[-1]["address"] == _MAC1 and seen[-1]["manufacturer_data"] == {"76": "0x10"}


@pytest.mark.parametrize("typed", ["Kitchen proxy (C4:7C:8D:6A:12:34)", "kitchen proxy c4 7c 8d 6a 12 34",
                                   "kitchen proxy c4 - 7c - 8d - 6a - 12 - 34", "kitchen proxy c4  7c  8d  6a  12  34",
                                   "kitchen proxy c4 - 7c - 8d - 6a - 12 - 35", "Kitchen proxy"])
def test_assign_never_confirms_a_receiver_named_by_its_address(monkeypatch, typed):
    """The eighth review's probe30: whatever the separators, a typed name that spells the receiver's address finds
    nothing, and a name that holds an address is never matched from typing."""
    from custom_components.padspan_ha import ws_radios as R
    dev = SimpleNamespace(id="dev_scanner", name=f"Kitchen proxy ({_MAC1})", name_by_user=None)

    def _resolve(s):
        slug = C.radio_slug(s)
        if slug == C.radio_slug(dev.name) or slug == "kitchen_proxy":
            return C.RadioMatch(dev, "name", [])
        return C.RadioMatch(None, "none", [])
    monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(resolve=_resolve))
    monkeypatch.setattr(R.area_registry, "async_get", lambda hass: SimpleNamespace(
        async_list_areas=lambda: [SimpleNamespace(name="Kitchen", id="kitchen")]), raising=False)
    updated = []
    monkeypatch.setattr(R.device_registry, "async_get", lambda hass: SimpleNamespace(
        async_update_device=lambda d, area_id: updated.append(d)), raising=False)
    monkeypatch.setattr(R, "_invalidate_snapshot_cache", lambda hass: None)
    h, conn = _house(True), _conn(False)
    _run(R.ws_radio_area_set(h, conn, {"id": 1, "source": typed, "area_name": "Kitchen"}))
    assert conn.send_error.call_args.args[1] in ("not_found", "device_not_found") and not updated
    # By the stand-in the member's screen shows, it is found.
    shown = _tf(h, conn, _MAC1)
    monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(
        resolve=lambda s: C.RadioMatch(dev, "mac", []) if s == _MAC1 else C.RadioMatch(None, "none", [])))
    conn = _conn(False)
    _run(R.ws_radio_area_set(h, conn, {"id": 2, "source": shown, "area_name": "Kitchen"}))
    conn.send_error.assert_not_called()
    assert updated == ["dev_scanner"]


def test_phone_and_order_numbers_in_text_stay():
    out = _tf(_house(True), _conn(False), {"a": "Call +447911123456 or order 202612210040", "b": "202612210040",
                                           "c": f"from {_ESP} today", "d": "ble:202612210040"})
    assert out["a"] == "Call +447911123456 or order 202612210040"
    assert out["b"].startswith("HIDDEN-") and out["d"].startswith("ble:HIDDEN-"), "a whole value or a key: hidden"
    assert _ESP not in out["c"]


@pytest.mark.parametrize("text", ["No device ble:202612210040.", "'ble:202612210040'", "(202612210040)"])
def test_a_digits_only_address_in_a_key_place_is_hidden_up_to_punctuation(text):
    """As a key's part (after a colon, a bracket or a quote, up to punctuation or a quote), twelve digits are an
    address even without a letter: hidden."""
    out = _tf(_house(True), _conn(False), {"t": text})["t"]
    assert "202612210040" not in out and "HIDDEN-" in out
