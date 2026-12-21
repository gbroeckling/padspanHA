# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security: what someone who is not an administrator is sent.

With the switch on, a non-admin gets where people and things are (room,
floor, the position shown) but no signal strengths, no per-receiver readings
or distances, and no device addresses, IRKs or iBeacon UUIDs: each of those is
a stand-in, the same in every answer, turned back into the real one when that
caller sends it back. With the switch off, and for an administrator always,
every answer is exactly what it was (ws_common.trim_if_enhanced_security).

Every read a non-admin can call is decided here: trimmed, or carrying none of
it, so a new one cannot ship without someone choosing.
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
from tests.test_enhanced_security import EVERYDAY, PER_KEY, READ, _commands, _conn, _house
from tests.test_telemetry import _IRK, _MAC1, _MAC2

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"

# Reads that carry signal readings, receivers' or devices' addresses, IRKs or
# iBeacon UUIDs: trimmed for a non-admin while the switch is on.
TRIMMED = {
    "snapshot_builder": "live_snapshot objects_held adverts_held",
    "websocket": "status model_get movement_history_get lost_and_found_get traceback_get traceback_objects "
                 "insights_get tags_status",
    "ws_settings": "settings_get settings_set",
    "ws_calibration": "calibration_get calibration_beacon_profiles calibration_health_check",
    "ws_adaptive": "adaptive_fingerprints_get",
    "ws_diagnostics": "ha_entities_audit positioning_diag propagation_health system_critics",
    "ws_fabric": "fabric_health",
    "ws_devices": "device_registry_list",
    "ws_objects": "object_label_list device_how_known",
    "ws_companion": "companion_discover",
    "ws_irk": "private_ble_status",
    "ws_radios": "radio_audit",
    "ws_follow": "follow_alert_get room_tags",
    "ws_house3d": "house3d_get",
    "ws_maps": "maps_list",
    "setup_checks": "setup_phones",
}
# Open to a non-admin and carrying none of it (counts, names, rooms, lights,
# entity ids, the caller's own input): sent as they are.
CARRIES_NONE = set("""
version vacation_log_get vacation_preview vacation_lights adaptive_status_get bright_import_status
calibration_room_walk_preview my_apple_devices auto_diagnostics fabric_truth_candidates forensics_stats
house3d_import_preview house3d_library_search house3d_library_get maps_image_urls notify_services_list
occupancy_estimate subzones_list telemetry_preview motion_reconnects emergency_status wled_exact_list
wled_look_get wled_devices wled_get wled_state wled_backups wled_teams_get power_teams_get rooms_overlap
setup_tips lights_follow_get energy_get robot_vacuum_atlas robot_fleet tell_status guests_here
emergency_test emergency_force_off emergency_member flood_reset wled_power wled_identify wled_live notify_test
telemetry_event power_team_sleep radio_area_set screens_join screens_update robot_vacuum_clean
tell_send tell_room tell_cancel
""".split())

_MAC_ANY = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


def _trimmed() -> dict[str, str]:
    return {c: mod for mod, names in TRIMMED.items() for c in names.split()}


def _run(coro):
    return asyncio.run(coro)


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
                or re.search(r"(?i)ibeacon:[0-9a-f]{8}-", s):
            out.append(f"{path}: {s[:60]}")
        if key is not None and "rssi" in key.lower() and key not in C._TRIM_KEEP:
            out.append(f"{path}.{key}")
    return out


# ── every read is decided ────────────────────────────────────────────────────

def test_every_read_a_non_admin_can_call_is_decided():
    cmds = _commands()
    open_ = READ | PER_KEY | EVERYDAY
    trimmed = set(_trimmed())
    assert not trimmed & CARRIES_NONE, "a command is listed on both sides"
    assert trimmed | CARRIES_NONE == open_, (sorted(open_ - trimmed - CARRIES_NONE), sorted((trimmed | CARRIES_NONE) - open_))
    for c in open_:
        assert c in cmds, c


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
    assert C.trimmed_for(h, conn, _RAW) is _RAW


def test_on_a_non_admin_gets_where_things_are_without_the_radio_data():
    h, conn = _house(True), _conn(False)
    inner = AsyncMock(side_effect=lambda hh, c, m: c.send_result(m["id"], _RAW))
    _run(C.trim_if_enhanced_security(inner)(h, conn, {"id": 3}))
    out = conn.send_result.call_args.args[1]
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
    assert a["key"] == "ble:" + a["address"] and a["address"].startswith("hidden-")
    assert out["room_tag_map"]["Kitchen"] == [a["key"]]
    assert b["key"] == b["canonical_id"] and b["key"].startswith("irk:hidden-")
    assert c["key"].startswith("ibeacon:hidden-") and c["key"].endswith(":7:9")
    assert list(out["scanner_offsets"]) == [out["ble"]["radios"][0]["source"]]
    # The command's own answer is untouched: the copy is trimmed.
    assert _RAW["objects"]["list"][0]["rssi"] == -61


def test_the_stand_ins_hold_across_answers_and_case():
    h, conn = _house(True), _conn(False)
    one = C.trimmed_for(h, conn, {"a": _MAC1.lower(), "b": f"IRK:{_IRK.upper()}"})
    two = C.trimmed_for(h, conn, {"a": _MAC1, "b": f"irk:{_IRK}"})
    assert one["a"] == two["a"] and one["b"].lower() == two["b"].lower()
    # A different house (another secret) has other stand-ins: nothing can be worked back from them.
    other = C.trimmed_for(_house(True), conn, {"a": _MAC1})
    assert other["a"] != one["a"]


def test_the_golden_house_snapshot_trims_clean():
    """A whole snapshot (tests/golden: made-up devices) as a non-admin gets it."""
    snaps = json.loads((_ROOT / "tests" / "golden" / "snapshot" / "builds.json").read_text(encoding="utf-8"))["records"]
    h, conn = _house(True), _conn(False)
    for rec in snaps:
        snap = rec["snapshot"]
        out = C.trimmed_for(h, conn, snap)
        assert not _leaks(out), _leaks(out)[:5]
        assert len(out["objects"]["list"]) == len(snap["objects"]["list"])
        for o, raw in zip(out["objects"]["list"], snap["objects"]["list"]):
            for k in ("room", "floor_id", "x_m", "y_m", "kind", "user_label", "padspan_id", "away", "last_room"):
                assert o.get(k) == raw.get(k), k
        keys = {o["key"] for o in out["objects"]["list"]}
        assert all(k in keys or k.startswith("device_tracker.") or k.startswith("sensor.")
                   for ks in out["room_tag_map"].values() for k in ks)
        assert out["ble"]["advertisements"] == [] and all(o.get("sources") in (None, []) for o in out["objects"]["list"])
        assert len(out["ble"]["radios"]) == len(snap["ble"]["radios"])


# ── the way back: a stand-in sent back is the real one ───────────────────────

def _send(h, conn, **keys):
    conn.reset_mock()
    _run(WS.ws_settings_set(h, conn, {"id": 1, "type": "padspan_ha/settings_set", **keys}))
    return h.data[DOMAIN][DATA_SETTINGS].data


def _settings_for(h, conn):
    conn.reset_mock()
    _run(WS.ws_settings_get(h, conn, {"id": 1, "type": "padspan_ha/settings_get"}))
    return conn.send_result.call_args.args[1]["settings"]


def test_settings_off_are_what_they_were():
    h = _house(False)
    admin, member = _settings_for(h, _conn(True)), _settings_for(h, _conn(False))
    assert member["followed_addrs"] == [_MAC1, _MAC2] and member["scanner_offsets"] == {_MAC1: 3}
    assert {k: v for k, v in member.items() if k != "irk_devices"} == {k: v for k, v in admin.items() if k != "irk_devices"}


def test_settings_on_an_admin_sees_the_real_addresses():
    s = _settings_for(_house(True), _conn(True))
    assert s["followed_addrs"] == [_MAC1, _MAC2] and s["excluded_scanners"] == [_MAC2]


def test_follow_from_a_trimmed_screen_reaches_the_real_device():
    h, conn = _house(True), _conn(False)
    s = _settings_for(h, conn)
    assert not _leaks(s), _leaks(s)
    hid1, hid2 = s["followed_addrs"]
    assert hid1.startswith("hidden-") and s["scanner_offsets"] == {hid1: 3}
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


def test_a_real_address_from_a_trimmed_screen_still_works():
    h, conn = _house(True), _conn(False)
    data = _send(h, conn, follow_add=["AA:BB:CC:00:11:22"])
    conn.send_error.assert_not_called()
    assert "AA:BB:CC:00:11:22" in data["followed_addrs"]


def test_unhidden_for_turns_back_only_for_a_trimmed_caller():
    h = _house(True)
    hid = C.trimmed_for(h, _conn(False), _MAC2)
    assert hid.startswith("hidden-")
    assert C.unhidden_for(h, _conn(False), hid) == _MAC2
    assert C.unhidden_for(h, _conn(True), hid) == hid                     # an admin's message is as it came
    assert C.unhidden_for(_house(False), _conn(False), hid) == hid        # and with the switch off
    assert C.unhidden_for(h, _conn(False), "hidden-0123456789ab") == "hidden-0123456789ab"


def _assign(monkeypatch, on, admin, source_of):
    from custom_components.padspan_ha import ws_radios as R
    seen, updated = [], []
    monkeypatch.setattr(R, "RadioDeviceIndex", lambda hass: SimpleNamespace(
        resolve=lambda s: seen.append(s) or SimpleNamespace(device=SimpleNamespace(id="dev1") if s == _MAC2 else None,
                                                             candidates=[])))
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
    seen, updated, conn = _assign(monkeypatch, True, False, lambda h: C.trimmed_for(h, _conn(False), _MAC2))
    conn.send_error.assert_not_called()
    assert seen == [_MAC2] and updated == [("dev1", "kitchen")]


@pytest.mark.parametrize("on,admin", [(False, False), (None, False), (True, True)])
def test_assign_off_or_for_an_admin_is_as_before(monkeypatch, on, admin):
    seen, updated, conn = _assign(monkeypatch, on, admin, lambda h: _MAC2)
    assert seen == [_MAC2] and updated == [("dev1", "kitchen")]


def test_follow_test_links_the_real_device_for_a_trimmed_screen():
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_notify.py").read_text(encoding="utf-8")
    assert 'key = unhidden_for(hass, connection, str(msg.get("key") or "").strip())' in src
    assert "link=follow_page(hass, key)" in src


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
    _run(A.ws_adaptive_fingerprints_get(_adaptive_house(True), conn, {"id": 1}))
    assert conn.send_result.call_args.args[1] == {"fingerprints": {}, "scanner_best": {}, "total_observations": 40}


# ── the field signal and the words ───────────────────────────────────────────

def test_a_trimmed_answer_is_counted_and_labelled():
    from custom_components.padspan_ha import telemetry as T
    assert "nonadmin_trimmed" in T.EVENTS
    assert T._FEATURE_ON_ONLY["enhanced_security"] == "enhanced_security"     # installs with it on
    src = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    assert "nonadmin_trimmed:" in src and "enhanced_security: \"Enhanced security\"" in src


def test_the_settings_card_says_what_a_non_admin_no_longer_gets():
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    card = src[src.index("// ── Enhanced security"):src.index("// ── Help improve PadSpan")]
    assert "Signal strengths, each receiver's readings and distances, and device addresses" in card
