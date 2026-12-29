"""The opt-in usage report (telemetry.py).

The promise on the settings card is "counts only — never addresses, keys,
names, coordinates or timestamps", and "what you see in Preview is what
goes". These tests hold the code to that from both sides: a house full of
names, MACs, UUIDs, keys and coordinates goes in; the report is scanned for
every one of them; and assert_shareable is proven to REFUSE a report if any
identifier-shaped value ever got in.
"""

from __future__ import annotations

from tests.conftest import background_task, keep_task

import asyncio
import json
import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import (
    DATA_FABRIC, DATA_MAPS, DATA_MODEL, DATA_SETTINGS, DOMAIN,
)

# ── a house full of things that must never leave ─────────────────────────────
_MAC1, _MAC2 = "48:87:2D:9D:BC:88", "DD:E1:C8:89:75:73"
_UUID = "99a58376-461d-4a9b-9700-2375fcfd705b"
_IRK = "ec0234a357c8ad05341010a60a397d9b"
_KEY = "PSPAN-AAAA-BBBB-CCCC-DDDD"
_ROOM = "Jordan's Office"
_FLOOR = "Spare Bedroom Closet"
_LIGHT = "light.kitchen_valance"
_FAN = "fan.bedroom_ceiling"
_MOTION = "binary_sensor.hallway_motion"
_TEMP = "sensor.attic_temp"
_IP = "192.168.3.155"
_SECRETS = [_MAC1, _MAC2, _UUID, _IRK, _KEY, _ROOM, _FLOOR, _LIGHT, _FAN, _MOTION, _TEMP, _IP,
            "Alex", "Pixel 8 Pro", "MaschineBOX"]
# Bluetooth Core Spec Vol 3 Part H, Appendix D.7 — a real key/address pair, for the resolver tests
_SIG_IRK = bytes.fromhex("EC0234A357C8AD05341010A60A397D9B")
_SIG_RPA = "70:81:94:0D:FB:AA"


def _hass():
    h = MagicMock()
    h.async_create_task = MagicMock(side_effect=keep_task)   # issue #96
    # The snapshot build is a background task of its own (snapshot_builder._live_snapshot, #118): a real one.
    h.async_create_background_task = background_task
    settings = SimpleNamespace(data={
        "telemetry_enabled": True,
        "telemetry_install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60",
        "irk_devices": [{"name": "Pixel 8 Pro", "irk_hex": _IRK}],
        "followed_addrs": [_MAC1, _MAC2],
        "forensics_license_key": _KEY,
        "excluded_scanners": [_MAC2],
        "quiet_mode": True, "lights_showcase": True, "data_mode": "live", "cpu_mode": "shared",
        "lights_showcase_presets": [
            {"name": _ROOM, "values": {
                "lights_showcase": True, "lights_showcase_theme": "hygge",
                "lights_fit_rooms": False, "lights_isolux": False, "lights_show_beacons": False,
                "lights_hide_device_codes": False, "lights_hide_untouched": False,
                "lights_automorph_enabled": True, "lights_automorph_room_pct": 40,
                "lights_automorph_hardness": -10, "lights_automorph_style": "geode",
                "lights_automorph_subtlety": 0,
            }},
        ],
        "light_shapes": {_LIGHT: "bar"},
        "scanner_offsets": {_MAC1: 3},
        "light_type_overrides": {_LIGHT: "wled"},
    })
    async def _set(**kw): settings.data.update(kw)
    settings.async_set = _set
    fabric = SimpleNamespace(data={
        "floors": {"main": {"rooms": {_ROOM: {"type": "poly", "points_m": [[0, 0], [4, 0], [4, 3]]},
                                     "Kitchen": {"type": "poly", "points_m": [[0, 0], [1, 0], [1, 1]]}}},
                   "up": {"rooms": {_FLOOR: {"type": "poly", "points_m": [[0, 0], [1, 0], [1, 1]]}}}},
        "light_positions_m": {
            _LIGHT: {"x_m": 1.234, "y_m": 5.678, "floor_id": "main"},
            _FAN: {"x_m": 2.0, "y_m": 1.0, "floor_id": "main"},
            _MOTION: {"x_m": 3.0, "y_m": 1.0, "floor_id": "main"},
            _TEMP: {"x_m": 3.5, "y_m": 1.5, "floor_id": "main"},
        },
        "rf_barriers_m": [{"id": "w1", "x1_m": 0, "y1_m": 0, "x2_m": 4, "y2_m": 0}],
        "scanner_positions_m": {_MAC1: {"x_m": 2.0, "y_m": 2.0}},
        "beacon_positions_m": {},
    })
    model = SimpleNamespace(data={"floors": [{"id": "main", "name": "Main"}, {"id": "up", "name": _FLOOR}]})
    maps = SimpleNamespace(data={"maps": [{"id": "m1", "name": "Alex's basement plan"}]})
    # Auto-calibration marks its points in the label, as the engine does.
    cal = SimpleNamespace(data={"points": [{"room": _ROOM, "label": "[auto] Alex", "rssi": {_MAC1: -60}},
                                           {"room": "Kitchen", "label": "Kitchen door"}]})
    # The coordinator's poll result, as the live overlay reads it: the house's
    # own phone placed and outside, plus a stranger's phone that the engine
    # positioned too and the report must not count.
    coord = SimpleNamespace(
        _coverage_floor=-90.0,
        data={_MAC1: {"x_m": 1.0, "y_m": 2.0, "outside": True, "room": _ROOM},
              "stranger": {"x_m": 9.0, "y_m": 9.0, "outside": True}},
        is_identified_object=lambda key: key == _MAC1,
    )
    snapshot = {
        "ble": {"radios": [{"source": _MAC1, "name": "ble-white3dprintedbox", "ip": _IP, "adapter": "x",
                            "scan_mode": "active", "requested_scan_mode": "active"},
                           {"source": "hci0", "name": "local", "lost": True,
                            "scan_mode": "passive", "requested_scan_mode": "auto"}],
                "diag": {"ok": True, "callback_active": True}},
        "objects": {"list": [
            {"kind": "ibeacon", "name": "Pixel 8 Pro", "address": _MAC1, "identified": True, "x_m": 1.0, "room": _ROOM,
             "ibeacon_uuid": _UUID, "user_label": "Alex"},
            {"kind": "ble", "name": "MaschineBOX", "address": _MAC2, "outside": True},
        ], "summary": {"resolver": {"crypto_ok": True, "rpa_count": 80, "resolved": 0, "errors": [f"bad {_MAC1}"]}}},
    }
    h.data = {DOMAIN: {
        DATA_SETTINGS: settings, DATA_FABRIC: fabric, DATA_MODEL: model, DATA_MAPS: maps,
        "calibration": cal, "presence_coordinator": coord,
        "snapshot_cache": (0.0, snapshot),
        "_telemetry_started_mono": 0.0,
    }}
    def _entries(domain):
        return [SimpleNamespace(entry_id="e1")] if domain in ("esphome", "bluetooth", "mobile_app") else []
    h.config_entries.async_entries = _entries
    # placed_by_domain (Phase 2a registry audit, 2026-09-19) looks up each
    # placed entity's real device_class via hass.states — a plain MagicMock
    # here would answer every .attributes.get(...) with another MagicMock,
    # not a real string, so nothing would ever match and everything would
    # silently fall into "other".
    _state_attrs = {_MOTION: {"device_class": "motion"}, _TEMP: {"device_class": "temperature"}}
    # async_all as Home Assistant has it: this house's lights are not states
    # here, so env.power_teams has no colour bulbs to count.
    h.states = SimpleNamespace(get=lambda eid, default=None:
        SimpleNamespace(attributes=_state_attrs[eid]) if eid in _state_attrs else default,
        async_all=lambda domain=None: [])
    return h


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_nothing_from_the_house_is_in_the_report():
    h = _hass()
    T.bump(h, "light_placed"); T.bump(h, "tab:bluetooth/irk_panel"); T.bump(h, "tab:maps")
    payload = T.build_payload(h)
    T.assert_shareable(payload)                      # the gate the send goes through
    text = json.dumps(payload)
    for secret in _SECRETS:
        assert secret not in text, f"{secret!r} leaked into the report"
    # and it still says the useful things
    assert payload["env"]["scanners"] == 2 and payload["env"]["scanner_kinds"] == {"ip_known": 1, "espresense": 0, "tasmota": 0, "other": 1}
    assert payload["env"]["rooms"] == 3 and payload["env"]["floors"] == 2
    assert payload["env"]["placed_lights"] == 4 and payload["env"]["walls"] == 1 and payload["env"]["irks"] == 1
    assert payload["env"]["placed_by_domain"] == {
        "light": 1, "fan": 1, "lock": 0, "motion_sensor": 1, "door_sensor": 0,
        "flood_sensor": 0, "alarm_sensor": 0, "temp_sensor": 1, "humidity_sensor": 0,
        "air_quality_sensor": 0, "other": 0,
    }
    assert payload["env"]["light_type_overrides_by_kind"] == {"wled": 1}
    assert payload["env"]["followed"] == 2 and payload["env"]["scanner_state"] == {"lost": 1, "disabled": 0, "excluded": 1}
    assert payload["env"]["objects_by_kind"] == {"ibeacon": 1, "ble": 1}
    # Scan mode: counted by value, with an explicit unknown bucket so an older
    # habluetooth that reports nothing is never silently counted as passive.
    # Both are carried because they answer different questions — `requested` is
    # the owner's choice, `scan_modes` is the momentary state, and an AUTO
    # scanner reads "passive" nearly all the time.
    assert payload["env"]["scan_modes"] == {"active": 1, "passive": 1, "auto": 0, "unknown": 0}
    assert payload["env"]["scan_modes_requested"] == {"active": 1, "passive": 0, "auto": 1, "unknown": 0}
    assert sum(payload["env"]["scan_modes"].values()) == payload["env"]["scanners"]

    assert payload["env"]["calibration_points"] == 2 and payload["env"]["calibration_auto_points"] == 1
    assert payload["env"]["integrations"]["esphome"] == 1 and payload["env"]["integrations"]["bermuda"] == 0
    assert payload["features"]["quiet_mode"] is True and payload["features"]["data_mode"] == "live"
    assert payload["health"]["rpas_seen"] == 80 and payload["health"]["coverage_floor_active"] is True
    assert payload["health"]["outside_now"] == 1 and payload["health"]["positioned_now"] == 1
    assert payload["health"]["resolver_errors"] == 1          # the count, not the message with the MAC in it
    assert payload["health"]["uptime"] in ("<1h", "<1d", "1-7d", ">7d") and "uptime_h" not in payload["health"]
    assert payload["usage"] == {"light_placed": 1, "tab:bluetooth/irk_panel": 1, "tab:maps": 1}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", payload["day"])  # a day, not a timestamp
    # The preset's VALUES travel; its user-typed NAME (here _ROOM, already
    # covered by the _SECRETS loop above) never does.
    assert payload["presets"] == [{
        "lights_showcase": True, "lights_showcase_theme": "hygge",
        "lights_fit_rooms": False, "lights_isolux": False, "lights_show_beacons": False,
        "lights_hide_device_codes": False, "lights_hide_untouched": False,
        "lights_automorph_enabled": True, "lights_automorph_room_pct": 40,
        "lights_automorph_hardness": -10, "lights_automorph_style": "geode",
        "lights_automorph_subtlety": 0,
    }]
    # The budget exists to force an argument over every byte, in the open.
    # Raised 3000 → 3100 for `maps_divergent` (21 bytes): the count of maps
    # whose two room records drifted apart as a group — the class that hid
    # rjbutler's trimmed floors (issue #62) for weeks, and exactly the kind
    # of silent state the report exists to surface. `stack_desync: None`
    # (22 bytes) was considered and kept — its null carries meaning a zero
    # would lie about, and its own test pins it.
    # Raised 3100 → 3200 for `placed_by_domain` and
    # `light_type_overrides_by_kind`: motion sensors and temperature readouts
    # both shipped with no way to see whether anyone had actually started
    # placing them, and `placed_lights` alone can't answer that — it already
    # folded lights, fans, motion and temperature into one number. Per-domain
    # counts (never entity ids) answer "is anyone using the newer classes"
    # instead of just "how many lights". `light_type_overrides_by_kind` is
    # the direct read on advanced (pro-only) type-override adoption.
    # Raised 3200 → 3300 for three lights_* switches the report never carried
    # (`lights_isolux`, `lights_automorph_enabled`, `lights_show_beacons`) plus
    # `lights_automorph_style` as an enum — 2026-09-09: "Collect info
    # for opt-in on how lights is configured and used". Each was already a
    # real, working feature (isolux contours, the Automorph aura, the beacons
    # overlay) the report simply never mentioned.
    # Raised 3300 → 3700 for `presets` — 2026-09-11: "add presets and
    # their components into the opt-in records" so popular Showcase-preset
    # combinations across installs can surface in a shared pulldown. One
    # preset's values here cost ~350 bytes; the cap is 10 per report (see
    # _PRESET_SHARE_CAP), so a full report could run well past this fixture's
    # single-preset size — the cap, not this test, is what bounds it in
    # practice, and it is exercised on its own in test_presets_are_capped_.
    # Raised 3700 → 3800 for `placed_by_domain` growing from 4 buckets to 10
    # (~70 bytes): it used to bucket by bare domain prefix, so a placed
    # door/flood sensor was silently counted as "motion_sensor" and a
    # humidity/air-quality sensor as "temp_sensor" — found in the Phase 2a
    # registry audit, 2026-09-19. Now one bucket per real device_class.
    # Raised 3800 → 3950 for `env.hw` (~95 bytes) and `health.perf` with no
    # samples yet (~20) — 2026-09-29: "Add load numbers and CPU info
    # to opt-in", "need to watch the pi installs for max outs". A full day's
    # `health.perf` is ~550 bytes more; that is bounded on its own in
    # test_a_full_load_section_is_small_and_every_word_is_on_the_list.
    # Raised 3950 -> 4000 for env.object_history_days / env.ble_max_age_s and
    # features.atlas_3d_enabled (~75 bytes): 2026-10-05, the low-memory
    # version and its minimum requirements need what sizes the object list and
    # whether the 3D house is on. A full day of PadSpan's own size, by-view
    # load and health.runs is bounded in the full-load-section test below.
    # Raised 4000 -> 4030 for features.low_memory_mode (~25 bytes): issue #91,
    # whether an install runs with the low-memory caps on.
    # Raised 4030 -> 4060 for features.tasmota_ble_enabled (~25 bytes).
    # Raised 4060 -> 4110 for health.cal_points_phantom_room_n, pinned_movers_n
    # and entity_dup_n (~73 bytes): whether 0.38.122's fixes #149, #147 and
    # #153 hold in houses the tests cannot see.
    # Raised 4110 -> 4140 for env.temp_fresh (~22 bytes as null here; ~150
    # with readouts placed): 2026-10-15, "make sure opt in understands
    # the HA temp behaviour" — whether a steady room's reading stays fresh by
    # last_reported (0.38.126), and how often sensors report.
    # Raised 4140 -> 4165 for placed_by_domain.alarm_sensor (~19 bytes): the owner,
    # 2026-10-15, "Widen emergency": smoke, gas and CO alarms joined leaks in
    # the Emergency class; counted apart from leaks so the report can tell
    # whether anyone places them.
    # Raised 4165 -> 4200 for env.scanner_kinds.tasmota and env.scanner_names
    # (~35 bytes): 2026-10-16, "All" (more opt-in elements): Tasmota
    # receivers counted apart, and where each receiver's one name comes from
    # (0.38.132's one-name fix needed its field signal).
    # Raised 4200 -> 4230 for features.overview_atlas (~25 bytes): the owner,
    # 2026-10-17, a Pro option to show the Atlas as Overview.
    # Raised 4230 -> 4270 for features.day_theme and features.light_theme
    # (~36 bytes): which themes anyone wears, now that there are seven.
    # Raised 4270 -> 4295 for env.rooms_with_height (~24 bytes): whether
    # anyone gives a room its own height (Live Aboard's tall rooms).
    # Raised 4295 -> 4335 for licence_group (~35 bytes): 2026-10-21,
    # a licence's homes seen together (homes 3-5 need their report on).
    # Raised 4335 -> 4365 (2026-10-22) for env.quiet_hidden (~26 bytes, only
    # from a house with quiet mode on, as this fixture is). How each Overview
    # screen is set up adds nothing here: only settings changed from their
    # defaults are sent (features.ov_*), and the per-screen lists
    # (env.screens) only from a house with two screens or more.
    # Raised 4365 -> 4450 for env.scanner_types and env.object_detail (~80 bytes
    # here): the owner approved them on 2026-11-02 (the device detail plan's n14),
    # the receiver types "other" hides and how many objects have a name, a maker
    # and a type, nested so telemetry.php needs no deploy.
    # Raised 4450 -> 4560 for env.mapping and env.ai.claude (~105 bytes here):
    # this fixture is a house still setting up (no receiver on a plan, two
    # calibration points), the only kind that sends them (the AI mapping
    # helper's field signal, 2026-11-10); a house that finished setup sends
    # neither (tests/test_ai_wizard.py holds its report unchanged).
    # Raised 4560 -> 4590 (2026-11-19) for health.irk_capture_boards (~25
    # bytes): how many homes use an irk-capture ESP32 for phone keys; with
    # irks_by_source's "irk_capture" (no bytes here: no such key in this
    # fixture), whether those keys work. A count, never a name.
    # Raised 4590 -> 4880 (2026-11-19) for health.quiet_errors (~275 bytes
    # here): the places in the code where an error was handled quietly, by
    # their fixed names, with counts (quiet_errors.py). This stand-in house
    # trips six of them while the report is built (it has no areas, no maps);
    # a real house sends only the ones that fire, 20 at most, and on a day
    # too full they are the first thing left out.
    # Raised 4880 -> 4970 (2026-11-24) for env.top_screen (~82 bytes): how
    # many minutes the house's busiest single screen showed PadSpan, all day
    # and 07:00-23:00, beside the window's length (the owner, 2026-11-22:
    # one display at 90% or better is a dashboard adopted fully).
    # Raised 4970 -> 5070 (2026-11-25) for the top-level addons (~95 bytes
    # here): the licence as a word, the add-ons used, and what the house has
    # that an add-on is for (addon_report.py). Words and counts only.
    # Raised 5070 -> 5110 (2026-12-12) for features.panels_admin_only (~27 bytes):
    # whether PadSpan is kept to administrators (#114). On or off, nothing more.
    # Raised 5110 -> 5175 (2026-12-25) for env.channel (~20 bytes: stable or beta, one word) and env.alerts_waiting
    # (~30 bytes here): this stand-in house is one from before 0.38.375 whose alerts are not saved yet, and why,
    # in one word (alert_recipients.WAIT_WORDS); a house saved, and a new one, send nothing for it.
    assert len(text) < 5175


def test_presets_are_capped_at_ten_per_report():
    """Up to 50 presets can be saved; only a courtesy sample travels."""
    h = _hass()
    one = {"lights_showcase": True, "lights_showcase_theme": "classic", "lights_fit_rooms": False,
           "lights_isolux": False, "lights_show_beacons": False, "lights_hide_device_codes": False,
           "lights_hide_untouched": False, "lights_automorph_enabled": False,
           "lights_automorph_room_pct": 0, "lights_automorph_hardness": 0,
           "lights_automorph_style": "glow", "lights_automorph_subtlety": 0}
    h.data[DOMAIN][DATA_SETTINGS].data["lights_showcase_presets"] = [
        {"name": f"Look {i}", "values": one} for i in range(15)
    ]
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert len(payload["presets"]) == 10


def test_a_malformed_preset_entry_is_skipped_not_crashed_on():
    """Settings storage is sanitized before it gets here (ws_settings.py), but
    telemetry must not assume that -- a hand-edited .storage file or an old
    schema version should degrade to "skip it", never a stack trace that
    breaks the whole day's report."""
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["lights_showcase_presets"] = [
        "not-a-dict",
        {"name": "No values"},
        {"name": "Values not a dict", "values": "nope"},
        {"name": "Fine", "values": {"lights_showcase_theme": "hygge"}},
    ]
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["presets"] == [{"lights_showcase_theme": "hygge"}]


def test_the_gate_refuses_every_identifier_shape():
    h = _hass()
    base = T.build_payload(h)
    T.assert_shareable(base)
    for bad, where in ((_MAC1, "MAC"), ("48-87-2D-9D-BC-88", "MAC"), ("48872D9DBC88", "MAC"),
                       (_UUID, "UUID"), (_IRK, "32-hex"), (_KEY, "licence key"), (_IP, "IP"),
                       ("fe80::1c2b:3d4e:5f60:7a8b", "IPv6"), (_LIGHT, "entity id")):
        p = json.loads(json.dumps(base))
        p["env"]["note"] = f"seen {bad} today"
        with pytest.raises(ValueError, match=where):
            T.assert_shareable(p)
    p = json.loads(json.dumps(base)); p["surprise"] = 1
    with pytest.raises(ValueError, match="top-level"):
        T.assert_shareable(p)
    p = json.loads(json.dumps(base)); p["install_id"] = "not-a-uuid"
    with pytest.raises(ValueError, match="install_id"):
        T.assert_shareable(p)
    p = json.loads(json.dumps(base)); p["env"]["free_text"] = "x" * 65
    with pytest.raises(ValueError, match="too long"):
        T.assert_shareable(p)


def test_country_and_language_come_from_ha_settings_and_nothing_else():
    h = _hass()
    h.config.country, h.config.language = "ca", "en-GB"
    p = T.build_payload(h)
    assert (p["country"], p["language"]) == ("CA", "en-GB")
    T.assert_shareable(p)
    for country, language in ((None, None), ("", ""), ("Canada", "English (UK)"), ("C1", "en_GB.UTF-8")):
        h.config.country, h.config.language = country, language
        p = T.build_payload(h)
        assert "country" not in p and "language" not in p
        T.assert_shareable(p)
    p = json.loads(json.dumps(p)); p["country"] = "Vancouver"
    with pytest.raises(ValueError, match="country"):
        T.assert_shareable(p)
    p = json.loads(json.dumps(p)); p["country"] = "CA"; p["language"] = "192.168.3.155"
    with pytest.raises(ValueError):
        T.assert_shareable(p)


def test_off_means_nothing_counted_and_nothing_sent():
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    assert T.bump(h, "light_placed") is False
    assert T._DATA_COUNTERS not in h.data[DOMAIN]
    res = _run(T.send_now(h))
    assert res == {"sent": False, "reason": "disabled", "bytes": 0}


def test_only_the_vocabulary_counts():
    """The keys of the report are data too: a closed list, not a pattern —
    an authenticated non-admin could otherwise put a word into the report
    through telemetry_event ("tab:jordans_office/pixel")."""
    h = _hass()
    assert T.bump(h, "tab:overview") and T.bump(h, "tab:bluetooth/irk_panel") and T.bump(h, "wall_placed")
    for bad in ("tab:jordans_office", "tab:bluetooth/pixel", "tab:overview\n", "tab:has space",
                "anything_i_like", "tab:a/b/c", "tab:maps/irk_panel"):
        assert not T.bump(h, bad), bad
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {"tab:overview": 1, "tab:bluetooth/irk_panel": 1, "wall_placed": 1}


def test_the_tab_vocabulary_is_the_panel():
    """telemetry.VIEWS must equal panel.js _VIEW_PATHS and the sub-tab lists
    must equal what bluetooth.js / maps.js render — add a tab, forget the
    list, and its opens are silently dropped."""
    from pathlib import Path
    www = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    panel = (www / "panel.js").read_text(encoding="utf-8")
    block = panel[panel.index("_VIEW_PATHS = {"):]
    block = block[:block.index("};")]
    views = set(re.findall(r"^\s+([a-z_]+):", block, re.M))
    assert views == set(T.VIEWS), (views ^ set(T.VIEWS))
    bt = (www / "views" / "bluetooth.js").read_text(encoding="utf-8")
    bt_tabs = set(re.findall(r'tabButton\("([a-z_]+)"', bt))
    assert bt_tabs == set(T.SUBTABS["bluetooth"]), (bt_tabs ^ set(T.SUBTABS["bluetooth"]))
    maps = (www / "views" / "maps.js").read_text(encoding="utf-8")
    line = next(l for l in maps.splitlines() if '["library",t("Library")],["upload",t("Upload")],["edit"' in l)
    map_tabs = set(re.findall(r'\["([a-z_]+)",t\("', line))
    assert map_tabs == set(T.SUBTABS["maps"]), (map_tabs ^ set(T.SUBTABS["maps"]))


def test_preview_keeps_the_counters_and_a_send_consumes_them():
    h = _hass()
    T.bump(h, "light_placed")
    T.build_payload(h, consume=False)
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {"light_placed": 1}
    T.build_payload(h, consume=True)
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {}


def test_what_would_leak_is_left_out_at_send_and_the_rest_goes(monkeypatch):
    """Belt and braces: even if build_payload were wrong, send_now never sends what is
    not on the report's list (the owner, 2026-12-28: that part is left out, the rest
    goes, Diagnostics names the path). Before, the whole report was refused and kept
    its windows, so a house with one bad part sent nothing until a restart."""
    import sys, types
    from custom_components.padspan_ha import quiet_errors as Q
    from custom_components.padspan_ha import ws_common
    h = _hass()
    T.bump(h, "wall_placed")
    handler = ws_common._RingLogHandler()
    handler.counts = {"WARNING:telemetry": 1, "WARNING:not_a_module": 2}
    monkeypatch.setattr(ws_common, "_log_handler", handler)
    monkeypatch.setattr(T, "build_payload", lambda hass, consume=False: {
        "schema": 1, "install_id": "", "env": {"x": _MAC1, "scanners": 2, "store": f"seen {_MAC1}"},
        "usage": dict(hass.data[DOMAIN].get(T._DATA_COUNTERS) or {}), "errors": dict(handler.counts)})
    sent = {}

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def json(self, content_type=None): return {}

    class _Session:
        def post(self, url, data=None, **k):
            sent["body"] = data
            return _Resp()
    fake = types.ModuleType("homeassistant.helpers.aiohttp_client")
    fake.async_get_clientsession = lambda hass: _Session()
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake)
    Q.reset()
    res = _run(T.send_now(h, force=True))
    assert res["sent"] is True
    body = json.loads(sent["body"])
    assert body == {"schema": 1, "install_id": "", "env": {"scanners": 2}, "usage": {"wall_placed": 1},
                    "errors": {"WARNING:telemetry": 1}}
    assert _MAC1 not in sent["body"].decode()
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {} and handler.counts == {}, \
        "taken as for any sent report: nothing stays stuck"
    assert Q.COUNTS["telemetry:left_out"] == 3
    row = next(r for r in Q.listing() if r["site"] == "telemetry:left_out")
    assert "env.x" in row["text"] and "env.store" in row["text"] and _MAC1 not in row["text"], "paths, never values"


def test_one_report_per_day_and_the_windows_close_only_on_acceptance(monkeypatch):
    h = _hass()
    T.bump(h, "wall_placed")
    # Already sent today: nothing goes, counters kept
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_last_day"] = T._today()
    res = _run(T.send_now(h))
    assert res == {"sent": False, "reason": "already sent today", "bytes": 0}
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {"wall_placed": 1}
    # The button forces; a server failure keeps the counters; an accepted send consumes them and stamps the day
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_last_day"] = ""
    class _Resp:
        def __init__(self, status): self.status = status
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
    class _Session:
        def __init__(self, status): self._s = status
        def post(self, *a, **k): return _Resp(self._s)
    import sys, types
    fake = types.ModuleType("homeassistant.helpers.aiohttp_client")
    fake.async_get_clientsession = lambda hass: _Session(500)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake)
    res = _run(T.send_now(h, force=True))
    assert res["sent"] is False and res["reason"] == "http 500"
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {"wall_placed": 1}
    fake.async_get_clientsession = lambda hass: _Session(200)
    res = _run(T.send_now(h, force=True))
    assert res["sent"] is True
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {}
    assert h.data[DOMAIN][DATA_SETTINGS].data["telemetry_last_day"] == T._today()


def test_what_is_counted_while_a_report_is_in_flight_goes_with_the_next(monkeypatch):
    """Review: send_now took the windows only once the POST came back (up to
    15 s later) and threw away whatever had been counted meanwhile — a Find
    My link, a log line, a key resolving went with neither report. A send
    that fails still keeps everything for the next."""
    import sys
    import types
    from custom_components.padspan_ha import private_ble_resolver as pbr
    from custom_components.padspan_ha import ws_common
    h = _hass()
    T.bump(h, "findmy_linked", 5)
    handler = ws_common._RingLogHandler()
    handler.counts = {"WARNING:telemetry": 2}
    monkeypatch.setattr(ws_common, "_log_handler", handler)
    r = pbr.PrivateBLEResolver(h)
    r._resolved_ids_window = {"irk:before"}
    pbr._resolvers[id(h)] = r
    sent = {}

    class _Resp:
        def __init__(self, status):
            self.status = status

        async def __aenter__(self):          # the POST in flight: the house carries on
            T.bump(h, "findmy_linked")
            T.bump(h, "findmy_missed_ambiguous")
            handler.counts["ERROR:findmy"] = handler.counts.get("ERROR:findmy", 0) + 1
            r._resolved_ids_window.add("irk:during")
            return self

        async def __aexit__(self, *a):
            return False

    class _Session:
        def __init__(self, status):
            self._s = status

        def post(self, url, data=None, **k):
            sent["body"] = json.loads(data)
            return _Resp(self._s)

    fake = types.ModuleType("homeassistant.helpers.aiohttp_client")
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake)
    try:
        fake.async_get_clientsession = lambda hass: _Session(500)
        assert _run(T.send_now(h, force=True))["sent"] is False
        assert h.data[DOMAIN][T._DATA_COUNTERS] == {"findmy_linked": 6, "findmy_missed_ambiguous": 1}
        assert handler.counts == {"WARNING:telemetry": 2, "ERROR:findmy": 1}
        assert r._resolved_ids_window == {"irk:before", "irk:during"}
        fake.async_get_clientsession = lambda hass: _Session(200)
        assert _run(T.send_now(h, force=True))["sent"] is True
        assert sent["body"]["usage"] == {"findmy_linked": 6, "findmy_missed_ambiguous": 1}
        assert sent["body"]["errors"] == {"WARNING:telemetry": 2, "ERROR:findmy": 1}
        assert h.data[DOMAIN][T._DATA_COUNTERS] == {"findmy_linked": 1, "findmy_missed_ambiguous": 1}
        assert handler.counts == {"ERROR:findmy": 1}
        assert r._resolved_ids_window == {"irk:during"}
    finally:
        pbr._resolvers.pop(id(h), None)


def test_every_event_name_has_a_real_call_site():
    """The vocabulary must not carry dead names: a name nothing ever bumps
    would sit in the docs as something measured and never be. Each EVENTS
    entry must appear as a bump()/_bump()/telemetryEvent() call somewhere in
    the integration."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    src = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                    for p in list(root.rglob("*.py")) + list(root.rglob("*.js")) if "telemetry.py" not in p.name)
    dead = [e for e in sorted(T.EVENTS)
            if not any(f'{fn}({arg}"{e}"{end}' in src for fn in ("bump", "_bump", "self._count", "telemetryEvent", "ctx.actions.telemetryEvent")
                       # `, ` — bump()'s count argument (lost_and_found_pruned
                       # counts the records one cleanup removed).
                       for end in (")", ", ")
                       # Call shapes actually used in the tree. `self.hass, ` is
                       # BluetoothLive's convention (it stores hass unprefixed);
                       # omitting it made a live counter look dead.
                       for arg in ("hass, ", "self._hass, ", "self.hass, ", "", "ctx, "))]
    assert not dead, f"events with no call site: {dead}"


def test_every_reported_feature_flag_drives_something():
    """A flag the report carries must be read somewhere other than the
    settings plumbing. Three were not (trackability_rating_enabled,
    compass_ring_enabled, replay_timeline_enabled): keys in the schema, the
    store and the Settings view, consumed by nothing — so the report said
    whether a feature was on that did not exist."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    plumbing = {"telemetry.py", "settings_store.py", "ws_settings.py", "settings.js"}
    src = "\n".join(p.read_text(encoding="utf-8", errors="ignore")
                    for p in list(root.rglob("*.py")) + list(root.rglob("*.js")) if p.name not in plumbing)
    dead = [f for f in T._FEATURE_FLAGS if f not in src]
    assert not dead, f"reported flags nothing reads: {dead}"


def test_the_resolver_counts_new_resolutions_and_new_unresolved_rpas():
    """irk_resolved / irk_unresolved_rpa tick once per NEW address; a cache
    hit or an expired-and-re-resolved address does not count again; and the
    set of keys that resolved anything is what health.irk_devices_resolving
    reports."""
    from custom_components.padspan_ha.private_ble_resolver import PrivateBLEResolver
    h = _hass()
    r = PrivateBLEResolver(h)
    r._devices = [{"canonical_id": "irk:" + _SIG_IRK.hex(), "name": "Phone", "irk_bytes": _SIG_IRK}]
    assert r.resolve_address(_SIG_RPA)["canonical_id"] == "irk:" + _SIG_IRK.hex()
    assert r.resolve_address(_SIG_RPA)                       # cached — no second tick
    assert r.resolve_address("4A:11:22:33:44:55") is None    # RPA, no key matches
    assert r.resolve_address("4A:11:22:33:44:55") is None    # cached miss — no second tick
    assert r.resolve_address("DD:E1:C8:89:75:73") is None    # not an RPA at all — nothing counted
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {"irk_resolved": 1, "irk_unresolved_rpa": 1}
    assert r.take_resolved_ids() == {"irk:" + _SIG_IRK.hex()}
    assert r.take_resolved_ids() == set()
    # and nothing at all when the report is off
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    r2 = PrivateBLEResolver(h); r2._devices = r._devices
    r2.resolve_address("70:81:94:0D:FB:AA")
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {"irk_resolved": 1, "irk_unresolved_rpa": 1}


def test_health_reports_how_many_keys_are_resolving():
    from custom_components.padspan_ha import private_ble_resolver as pbr
    h = _hass()
    r = pbr.PrivateBLEResolver(h)
    r._devices = [{"canonical_id": "irk:" + _SIG_IRK.hex(), "name": "Phone", "irk_bytes": _SIG_IRK}]
    pbr._resolvers[id(h)] = r
    try:
        r.resolve_address(_SIG_RPA)
        p = T.build_payload(h)                     # a preview: reads, does not reset
        assert p["health"]["irk_devices_resolving"] == 1
        assert p["usage"]["irk_resolved"] == 1
        T.assert_shareable(p)
        assert "irk:" not in json.dumps(p) and _SIG_IRK.hex() not in json.dumps(p)
        p2 = T.build_payload(h, consume=True)      # a send: resets the window
        assert p2["health"]["irk_devices_resolving"] == 1
        assert T.build_payload(h)["health"]["irk_devices_resolving"] == 0
    finally:
        pbr._resolvers.pop(id(h), None)


def test_a_registered_key_that_never_matches_is_visible_as_silent():
    """The failure the report could not see.

    rpas_seen / rpas_resolved cannot answer this. count_rpas counts every
    resolvable-looking address on the air, i.e. every rotating device in
    range, so the ratio mostly measures how many neighbours you have. A key
    that is registered and never matches used to look exactly like no key at
    all — both were a zero.
    """
    from custom_components.padspan_ha import private_ble_resolver as pbr
    h = _hass()
    r = pbr.PrivateBLEResolver(h)
    r._devices = [
        {"canonical_id": "irk:" + _SIG_IRK.hex(), "name": "Phone", "irk_bytes": _SIG_IRK},
        {"canonical_id": "irk:deadbeef", "name": "Watch", "irk_bytes": bytes(16)},
    ]
    r._source_info = [{"source": "private_ble_device"}, {"source": "padspan"}]
    pbr._resolvers[id(h)] = r
    try:
        r.resolve_address(_SIG_RPA)                # only the first one matches
        p = T.build_payload(h)
        assert p["health"]["irks_total"] == 2
        assert p["health"]["irks_silent"] == 1, "the Watch resolved nothing and must show"
        assert p["health"]["has_any_identity"] is True
        assert p["health"]["irks_by_source"] == {"private_ble_device": 1, "padspan": 1}
        assert p["health"]["irks_resolving_by_source"] == {"private_ble_device": 1, "padspan": 0}
        T.assert_shareable(p)
        assert "Watch" not in json.dumps(p) and "Phone" not in json.dumps(p)
    finally:
        pbr._resolvers.pop(id(h), None)


def test_no_identity_configured_is_not_the_same_as_none_working():
    """Both are zero resolving. Only has_any_identity separates them."""
    from custom_components.padspan_ha import private_ble_resolver as pbr
    h = _hass()
    r = pbr.PrivateBLEResolver(h)
    r._devices = []
    r._source_info = []
    pbr._resolvers[id(h)] = r
    try:
        p = T.build_payload(h)
        assert p["health"]["irks_total"] == 0
        assert p["health"]["irks_silent"] == 0, "nothing registered is not a silent key"
        assert p["health"]["has_any_identity"] is False
        assert p["health"]["irks_by_source"] == {}
    finally:
        pbr._resolvers.pop(id(h), None)


def test_an_unknown_identity_source_cannot_travel_as_a_label():
    """Source labels are a fixed vocabulary, so a future one cannot leak."""
    from custom_components.padspan_ha import private_ble_resolver as pbr
    h = _hass()
    r = pbr.PrivateBLEResolver(h)
    r._devices = [{"canonical_id": "irk:x", "name": "n", "irk_bytes": bytes(16)}]
    r._source_info = [{"source": "Alex's experimental importer"}]
    pbr._resolvers[id(h)] = r
    try:
        p = T.build_payload(h)
        assert p["health"]["irks_by_source"] == {"other": 1}
        assert "Alex" not in json.dumps(p)
        T.assert_shareable(p)
    finally:
        pbr._resolvers.pop(id(h), None)


def test_a_preview_does_not_consume_the_identity_window():
    from custom_components.padspan_ha import private_ble_resolver as pbr
    h = _hass()
    r = pbr.PrivateBLEResolver(h)
    r._devices = [{"canonical_id": "irk:" + _SIG_IRK.hex(), "name": "Phone", "irk_bytes": _SIG_IRK}]
    r._source_info = [{"source": "private_ble_device"}]
    pbr._resolvers[id(h)] = r
    try:
        r.resolve_address(_SIG_RPA)
        assert T.build_payload(h)["health"]["irks_silent"] == 0
        assert T.build_payload(h)["health"]["irks_silent"] == 0, "a preview reset the window"
        T.build_payload(h, consume=True)
        assert T.build_payload(h)["health"]["irks_silent"] == 1, "after a send the key is silent again"
    finally:
        pbr._resolvers.pop(id(h), None)


def test_a_send_builds_a_snapshot_first(monkeypatch):
    """The environment half of the report comes from the live snapshot. A
    send ten minutes after a restart, with nobody on the panel, reported
    "0 scanners, 0 objects" about a full house — measured on the first real
    send. send_now now builds one first (the builder serves its own cache)."""
    h = _hass()
    built = []
    import sys, types
    fake_sb = types.ModuleType("custom_components.padspan_ha.snapshot_builder")
    async def _ls(hass):
        built.append(hass)
        return {}
    fake_sb._live_snapshot = _ls
    monkeypatch.setitem(sys.modules, "custom_components.padspan_ha.snapshot_builder", fake_sb)

    class _Resp:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
    class _Session:
        def post(self, *a, **k): return _Resp()
    fake_http = types.ModuleType("homeassistant.helpers.aiohttp_client")
    fake_http.async_get_clientsession = lambda hass: _Session()
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake_http)

    res = _run(T.send_now(h, force=True))
    assert res["sent"] is True
    assert built == [h], "send_now did not build a snapshot before reporting"


def test_opting_in_starts_the_windows_fresh():
    h = _hass()
    T.bump(h, "wall_placed")
    T.reset_windows(h)
    assert h.data[DOMAIN][T._DATA_COUNTERS] == {}


def test_the_install_id_is_minted_once_and_is_a_uuid():
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_install_id"] = ""
    a = _run(T.ensure_install_id(h)); b = _run(T.ensure_install_id(h))
    assert a == b and T._UUID_RE.fullmatch(a)


def test_default_is_off_and_the_wire_is_registered():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["telemetry_enabled"] is False
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    ws = (root / "websocket.py").read_text(encoding="utf-8")
    for cmd in ("ws_telemetry_preview", "ws_telemetry_event", "ws_telemetry_send_now", "ws_telemetry_reset_id"):
        assert f"async_register_command(hass, {cmd})" in ws
    init = (root / "__init__.py").read_text(encoding="utf-8")
    assert "async_setup_telemetry(hass)" in init and "async_stop_telemetry(hass)" in init
    js = (root / "www" / "padspan-ha" / "views" / "settings.js").read_text(encoding="utf-8")
    assert "padspan_ha/telemetry_preview" in js and "Help improve PadSpan" in js
    panel = (root / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    assert "telemetry_enabled" in panel, "the panel must not send events unless opted in"
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert "Help improve PadSpan" in readme, "the opt-in report must be disclosed in the README"


def test_the_readme_lists_everything_a_report_carries():
    """Review: the README calls its list of what is sent complete, but it had
    no `presets` (up to ten saved Showcase presets' values) and no
    `lights_automorph_style`; and it put a report at ~2 KB (so did this
    module's docstring) when real ones run 2-5 KB."""
    from pathlib import Path
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    for text in (readme, T.__doc__):
        assert not re.search(r"(?<!\d)2 KB", text)          # "32 KB", the cap since Nov 2026, is fine
    if "the complete list:" not in readme:
        pytest.skip("this README only summarises the report (the Bright derivation's)")
    listed = readme[readme.index("the complete list:"):readme.index("**Never**")]
    for key in sorted(T._TOP_KEYS) + list(T._FEATURE_ENUMS):
        assert f"`{key}`" in listed, key


# ── is the building described at all ─────────────────────────────────────────
# The developer has one house, and in it every floor has a storey height,
# every scanner has a mounting height and one map is measured. None of those
# is true by default, and until these fields existed an install with none of
# them set looked identical to his — which is why "my middle floor won't let
# go" took two rounds of screenshots to get anywhere.

def test_an_unconfigured_house_says_so():
    p = T.build_payload(_hass())          # the fixture sets none of it
    T.assert_shareable(p)
    assert p["env"]["calibration_no_floor"] == 2, "neither fixture point has a floor"
    assert p["env"]["floors_with_height"] == 0
    assert p["env"]["rooms_with_height"] == 0
    assert p["env"]["scanners_with_z"] == 0
    assert p["health"]["has_metre_anchor"] is False, "no map carries a measurement"
    assert p["health"]["floors_all_default"] is True
    assert p["health"]["scanner_z_uniform"] is True


def test_a_configured_house_says_that_instead():
    h = _hass()
    dom = h.data[DOMAIN]
    dom[DATA_MODEL].data["floors"] = [
        {"id": "main", "floor_to_floor_m": 2.8},
        {"id": "up", "base_elevation_m": 2.8},
    ]
    dom[DATA_MODEL].data["room_meta"] = {
        "Living": {"floor_id": "main", "color": "#112233", "height_m": 5.6},
        "Kitchen": {"floor_id": "main", "color": "#445566"},
    }
    dom[DATA_FABRIC].data["scanner_positions_m"] = {
        "a": {"x_m": 1.0, "y_m": 1.0, "z_m": 0.9},
        "b": {"x_m": 2.0, "y_m": 2.0, "z_m": 3.6},
    }
    dom["calibration"].data["points"] = [
        {"room": "Kitchen", "floor_id": "main"},
        {"room": "Kitchen", "floor_id": "up"},
    ]
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["env"]["calibration_no_floor"] == 0
    assert p["env"]["floors_with_height"] == 2
    assert p["env"]["rooms_with_height"] == 1
    assert "Living" not in json.dumps(p), "a count, never the room"
    assert "split_levels" not in p["env"], "only from a house with a split level"
    dom[DATA_MODEL].data["room_meta"]["Kitchen"]["floor_raise_m"] = 0.75
    dom[DATA_MODEL].data["room_meta"]["Living"]["floor_raise_m"] = -0.3
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["env"]["split_levels"] == {"raised": 1, "sunk": 1}
    assert "0.75" not in json.dumps(p["env"]), "a count, never how far"
    assert p["env"]["scanners_with_z"] == 2
    assert p["health"]["floors_all_default"] is False
    assert p["health"]["scanner_z_uniform"] is False, "two distinct mounting heights"


def test_a_bungalow_is_not_reported_as_misconfigured():
    """One floor cannot be missing a storey height in any way that matters."""
    h = _hass()
    h.data[DOMAIN][DATA_MODEL].data["floors"] = [{"id": "main", "name": "Main"}]
    p = T.build_payload(h)
    assert p["health"]["floors_all_default"] is False
    assert p["health"]["scanner_z_uniform"] is False


# ── uncaught panel errors ────────────────────────────────────────────────────

def test_ui_errors_are_counted_by_module_and_only_by_closed_name():
    h = _hass()
    assert T.bump(h, "ui_error:maps") is True
    assert T.bump(h, "ui_error:maps") is True
    assert T.bump(h, "ui_error:overview") is True
    assert T.bump(h, "ui_error:wled_tab_look") is True      # a helper module
    assert T.bump(h, "ui_error:panel") is True
    assert T.bump(h, "ui_error:atlas_panel") is True
    assert T.bump(h, "ui_error_while:maps") is True
    assert T.bump(h, "ui_error_while:atlas") is True
    # Not a module, so not a key. The vocabulary is closed for the same reason
    # the tab list is: the report's KEYS leave the box too.
    for bad in ("ui_error:Jordan's Office", "ui_error:", "ui_error_while:",
                "ui_error_while:Jordan's Office", "ui_error_while:panel",
                "ui_error:frontend_latest/app", "ui_error:button-card"):
        assert T.bump(h, bad) is False, bad
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["usage"]["ui_error:maps"] == 2 and p["usage"]["ui_error:overview"] == 1
    assert p["usage"]["ui_error_while:atlas"] == 1
    assert not any("Jordan" in k for k in p["usage"])


def test_every_padspan_file_the_panel_can_name_is_an_allowed_ui_error():
    """views/ui_error.js sends the base name of any views/*.js that threw; the
    backend drops what is not on the list. A new helper file left off
    UI_ERROR_HELPERS would have its errors thrown away without a word."""
    from pathlib import Path
    views = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
             / "www" / "padspan-ha" / "views")
    # ui_error.js counts these as "other" (the report never names the tester sign-up).
    as_other = {"tester_signup"}
    src = (views / "ui_error.js").read_text(encoding="utf-8")
    assert all(f'"{n}"' in src for n in as_other)
    names = {f.stem for f in views.glob("*.js")} - as_other
    assert names, "no views found"
    missing = {n for n in names if not T.event_allowed(f"ui_error:{n}")}
    assert not missing, f"add to telemetry.UI_ERROR_HELPERS: {sorted(missing)}"
    stale = (T.UI_ERROR_HELPERS | T.VIEWS) - names
    assert not stale, f"no such file in views/: {sorted(stale)}"
    assert not (T.UI_ERROR_HELPERS & T.VIEWS)
    assert all(T.event_allowed(f"ui_error_while:{v}") for v in T.VIEWS | {"atlas"})
    assert all(T.event_allowed(e) for e in T.UI_ERRORS)


def test_both_panels_install_the_error_listeners_and_remove_them():
    from pathlib import Path
    www = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
           / "www" / "padspan-ha")
    for name in ("panel.js", "lights_panel.js"):
        src = (www / name).read_text(encoding="utf-8")
        assert 'window.addEventListener("error", this._uiErrorHandler)' in src, name
        assert 'window.removeEventListener("error", this._uiErrorHandler)' in src, name
        assert "UI_ERROR.reportUiError(ev," in src, name
        # The attribution module is optional: its import failing must not
        # take the panel down (a top-level await would).
        assert "import(`./views/ui_error.js" in src and "await import(`./views/ui_error.js" not in src, name
    panel = (www / "panel.js").read_text(encoding="utf-8")
    assert 'window.addEventListener("unhandledrejection", this._uiRejectionHandler)' in panel
    assert 'window.removeEventListener("unhandledrejection", this._uiRejectionHandler)' in panel
    # The old attribution — whatever tab was open — must be gone.
    assert '"ui_error:" + view' not in panel
    atlas = (www / "lights_panel.js").read_text(encoding="utf-8")
    assert 'window.removeEventListener("unhandledrejection", this._uiErrorHandler)' in atlas


def test_the_settings_path_is_right_everywhere_it_is_stated():
    """It was wrong in three places at once and a user corrected it twice."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in ("custom_components/padspan_ha/telemetry.py",
                "custom_components/padspan_ha/www/padspan-ha/panel.js",
                "README.md"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "Update Check & Privacy" not in text, f"{rel} still names a tab that does not exist"


# ── the ask ──────────────────────────────────────────────────────────────────
# The switch existed for three releases and nothing pointed at it. Every
# install that opted in belonged to someone already on GitHub describing their
# bugs in prose — the population the report needs least. So the panel asks,
# once, where people are looking; any answer ends it; the default stays off.

def test_the_ask_defaults_to_unanswered_and_the_report_to_off():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["telemetry_asked"] is False
    assert DEFAULT_SETTINGS["telemetry_enabled"] is False, "asking is not defaulting"


def test_the_answer_is_a_setting_the_wire_accepts():
    from pathlib import Path
    ws = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("telemetry_asked"): bool' in ws
    assert 'payload["telemetry_asked"] = bool(msg.get("telemetry_asked"))' in ws


def test_the_panel_asks_in_both_places_and_only_until_answered():
    from pathlib import Path
    panel = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
             / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    # one card, built once
    assert panel.count("_telemetryAskCard(compact){") == 1
    # gone after any answer, never shown to someone already opted in, and not
    # before settings have loaded (tests/js/whats_new_card.mjs runs it)
    assert 'if (!st || !("telemetry_enabled" in st) || st.telemetry_enabled || st.telemetry_asked) return null;' in panel
    # inside the setup checklist … (after the one question about Enhanced security, when that is due: one at a time)
    assert "const _ask = this._securityAskCard(true) || this._telemetryAskCard(true);\n        if (_ask) bar.appendChild(_ask);" in panel
    # … and on Overview once the checklist is gone
    assert "const _ask = this._securityAskCard(false) || this._telemetryAskCard(false);\n        if (_ask) frag.appendChild(_ask);" in panel
    # both answers record that the question was asked; only yes turns it on
    assert "{ telemetry_enabled: true, telemetry_asked: true }" in panel
    assert ": { telemetry_asked: true }" in panel
    # the person can see the report before deciding
    assert 'this._callWS({ type: "padspan_ha/telemetry_preview" })' in panel
    # and the pitch says what it is, plainly: what PadSpan does first, then why the report helps (2026-11-26: no
    # "bleeding edge" alarm as a new install's first words)
    assert "PadSpan shows your whole house on one screen" in panel and "It gets better with every release." in panel
    assert "bleeding edge" not in panel and "Never addresses, keys, names, coordinates or timestamps" in panel


# ── the install-base dashboard ───────────────────────────────────────────────
# The developer's view of what the reports add up to. Dev menu, Pro tier, and
# the server admits only a key on its developer list — three gates, and only
# the server's is real. What the panel draws is counts over other people's
# installs; the only per-install handle is the first 8 chars of a random id.

def test_install_base_is_wired_and_gated():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    ws = (root / "websocket.py").read_text(encoding="utf-8")
    assert "async_register_command(hass, ws_install_base)" in ws
    src = (root / "ws_telemetry.py").read_text(encoding="utf-8")
    assert '"type": "padspan_ha/install_base"' in src
    assert "@websocket_api.require_admin" in src.split("padspan_ha/install_base")[1].split("async def ws_install_base")[0]
    assert 'hass_tier_at_least(hass, "pro")' in src
    assert 'headers={"X-PadSpan-Key": key}' in src, "the key goes in a header, never the URL"
    assert T.STATS_URL.startswith("https://padspan.traks.ca/api/")
    panel = (root / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    assert 'installbase:  "./views/installbase.js"' in panel
    assert '"installbase"]' in panel.split("const DEV_ONLY_TABS")[1].split("\n")[0], "dev menu only"
    assert "installbase" in T.VIEWS, "a view that is not in the vocabulary cannot be counted"
    assert (root / "www" / "padspan-ha" / "views" / "installbase.js").exists()


def test_install_base_refuses_below_pro():
    from custom_components.padspan_ha import ws_telemetry as W
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["forensics_license_key"] = ""
    sent = {}
    conn = SimpleNamespace(send_error=lambda i, code, m: sent.update(code=code),
                           send_result=lambda i, r: sent.update(result=r))
    import custom_components.padspan_ha.licence as L
    orig = L.hass_tier_at_least
    L.hass_tier_at_least = lambda hass, want: False
    try:
        _run(W.ws_install_base(h, conn, {"id": 1, "type": "padspan_ha/install_base"}))
    finally:
        L.hass_tier_at_least = orig
    assert sent.get("code") == "tier" and "result" not in sent


def test_install_base_needs_a_key_to_present():
    from custom_components.padspan_ha import ws_telemetry as W
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["forensics_license_key"] = ""
    sent = {}
    conn = SimpleNamespace(send_error=lambda i, code, m: sent.update(code=code),
                           send_result=lambda i, r: sent.update(result=r))
    import custom_components.padspan_ha.licence as L
    orig = L.hass_tier_at_least
    L.hass_tier_at_least = lambda hass, want: True
    try:
        _run(W.ws_install_base(h, conn, {"id": 1, "type": "padspan_ha/install_base"}))
    finally:
        L.hass_tier_at_least = orig
    assert sent.get("code") == "no_key" and "result" not in sent


def test_stats_php_never_emits_an_ip_and_requires_the_dev_list():
    """The pings log has an IP column. stats.php may hash it to count distinct
    callers and must never write it out; and the gate is the dev-key file,
    not 'any valid Pro key'."""
    from pathlib import Path
    php_path = Path(__file__).resolve().parents[1] / "server" / "stats.php"
    if not php_path.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    php = php_path.read_text(encoding="utf-8")
    assert "hash('sha256', $p[1])" in php, "the IP is hashed on the way through"
    assert "hash_equals(" in php and "padspan-dev-keys" in php
    assert "traks.ca/license" not in php, "a valid Pro key is not the developer"
    assert "substr($id, 0, 8)" in php, "the table carries an id prefix, never the whole id"


# ── Apple Find My: how well following a tag works ────────────────────────────
# 2026-09-27: "make sure the opt-in records how well tools for this
# feature actually work". Counts only: the bridge and the adverts it is
# counted from are full of addresses, and none of them may travel.

_FM_EVENTS = ("findmy_linked", "findmy_linked_slow", "findmy_missed_ambiguous", "findmy_missed_late",
              "findmy_missed_elsewhere", "findmy_missed_no_candidate", "findmy_moved_back",
              "findmy_moved_back_addrs", "findmy_back_on_day_key", "findmy_not_this_tag")
_TAG_A, _TAG_A2, _TAG_OLD = "D1:11:11:11:11:11", "E2:22:22:22:22:22", "F3:33:33:33:33:33"
_TAG_B, _PODS, _STALE = "C7:77:77:77:77:77", "C4:44:44:44:44:44", "D5:55:55:55:55:55"
_FM_ADDRS = (_TAG_A, _TAG_A2, _TAG_OLD, _TAG_B, _PODS, _STALE)


def _fm_adv(device_type, separated=True):
    """A Find My payload in bluetooth_live.py's "0x.." form (findmy.py)."""
    body = [0x12, 0x19 if separated else 0x02, device_type << 4] + ([0x11] * 22 + [0x01, 0x00] if separated else [0x01])
    return " ".join(f"0x{b:02X}" for b in body)


def _findmy_house(bridging=True):
    """The fixture house with Find My on the air — an AirTag and a Find My
    accessory away from their owners, AirPods near theirs, a stale address —
    and a bridge following two tags, one of them carried onto a new address;
    MAC Rotation Bridging on unless told otherwise (the bridge stays in
    memory once it has run, whatever the switch says now)."""
    import time as _t
    from custom_components.padspan_ha.findmy import FindMyBridge
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["mac_rotation_bridging"] = bridging
    now = _t.time()
    h.data[DOMAIN]["snapshot_cache"][1]["ble"]["advertisements"] = [
        {"address": a, "source": s, "rssi": -60, "age_s": age, "manufacturer_data": {"76": p}}
        for a, p, age in ((_TAG_A2, _fm_adv(1), 3), (_TAG_B, _fm_adv(2), 8), (_PODS, _fm_adv(3, False), 20),
                          (_STALE, _fm_adv(1), 900))
        for s in (_MAC1, "hci0")]
    h.data[DOMAIN]["findmy_bridge"] = FindMyBridge({"tags": {
        _TAG_A: {"addr": _TAG_A2, "type": 1, "rssi": {_MAC1: -60.0}, "last_ts": now - 3,
                 "past": [_TAG_A], "refused": [_TAG_OLD], "linked_ts": now - 600},
        _TAG_B: {"addr": _TAG_B, "type": 2, "rssi": {_MAC1: -70.0}, "last_ts": now - 3600,
                 "past": [], "refused": []},
    }})
    return h


def test_find_my_is_reported_as_counts_and_never_an_address():
    h = _findmy_house()
    for n in _FM_EVENTS:
        T.bump(h, n)
    p = T.build_payload(h)
    T.assert_shareable(p)
    text = json.dumps(p)
    for a in _FM_ADDRS:
        assert a not in text and a.replace(":", "") not in text, f"{a} leaked into the report"
    assert p["env"]["findmy"] == {          # zeros left out (the cap refuses the whole report)
        "on_air": {"airtag": 1, "accessory": 1, "airpods": 1},
        "separated": {"airtag": 1, "accessory": 1},
        "tracked": {"airtag": 1, "accessory": 1},
        "tracked_live": 1, "tracked_carried": 1,
    }
    assert all(p["usage"][n] == 1 for n in _FM_EVENTS)
    # The addresses in this house are ones the gate would refuse, had any got in.
    for a in _FM_ADDRS:
        q = json.loads(text)
        q["env"]["findmy"]["note"] = a
        with pytest.raises(ValueError, match="MAC"):
            T.assert_shareable(q)


def test_with_bridging_off_the_report_still_says_whether_find_my_is_here():
    """A real house: bridging off, a dozen Find My addresses on the air.
    The environment half is what says whether the feature would matter. The
    bridge stays in memory after the switch goes off ("Not this tag" loads it
    too): review — its tags went out as followed until HA restarted, and then
    as none, with nothing changed."""
    p = T.build_payload(_findmy_house(bridging=False))
    T.assert_shareable(p)
    assert p["features"]["mac_rotation_bridging"] is False
    assert p["env"]["findmy"] == {"on_air": {"airtag": 1, "accessory": 1, "airpods": 1},
                                  "separated": {"airtag": 1, "accessory": 1}}
    # Nothing Find My on the air: an empty block — counted, none here (a
    # report with no `findmy` at all is from before it).
    assert T.build_payload(_hass())["env"]["findmy"] == {}


def test_find_my_outcomes_are_in_the_vocabulary_and_a_preview_keeps_them():
    h = _hass()
    for n in _FM_EVENTS:
        assert n in T.EVENTS and T.bump(h, n), n
    T.bump(h, "findmy_linked")
    want = dict.fromkeys(_FM_EVENTS, 1)
    want["findmy_linked"] = 2
    assert T.build_payload(h)["usage"] == want
    assert T.build_payload(h)["usage"] == want, "a preview reset the Find My counters"
    assert T.build_payload(h, consume=True)["usage"] == want
    assert T.build_payload(h)["usage"] == {}


def test_a_full_day_fits_by_sending_fewer_presets_not_by_refusing(monkeypatch):
    """Review: the 8 KB cap refuses the WHOLE report, and a refused one keeps
    its counters, so every day after is refused too until HA restarts. With
    ten presets, every tab and sub-tab opened, a few modules logging and every
    Find My outcome counted, the report ran past the cap. The presets are the
    courtesy sample: as many go as fit, and the counts all do."""
    from custom_components.padspan_ha import ws_common
    monkeypatch.setattr(T, "_MAX_BYTES", 8192)     # the fixture is sized for the old 8 KB cap
    h = _findmy_house()
    one = {"lights_showcase": True, "lights_showcase_theme": "classic", "lights_fit_rooms": False,
           "lights_isolux": False, "lights_show_beacons": False, "lights_hide_device_codes": False,
           "lights_hide_untouched": False, "lights_automorph_enabled": False,
           "lights_automorph_room_pct": 100, "lights_automorph_hardness": -100,
           "lights_automorph_style": "glow", "lights_automorph_subtlety": 100}
    h.data[DOMAIN][DATA_SETTINGS].data["lights_showcase_presets"] = [{"name": f"Look {i}", "values": one} for i in range(10)]
    monkeypatch.setattr(ws_common, "_log_handler", SimpleNamespace(counts={
        "WARNING:snapshot_builder": 12, "ERROR:bluetooth_live": 3, "WARNING:presence_coordinator": 41,
        "WARNING:telemetry": 1}))     # "LEVEL:module", as ws_common._RingLogHandler counts them (report_schema)
    for n in sorted(T.TAB_EVENTS) + list(_FM_EVENTS):
        T.bump(h, n, 250)
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert all(p["usage"][n] == 250 for n in list(T.TAB_EVENTS) + list(_FM_EVENTS))
    assert p["env"]["findmy"]["tracked"] == {"airtag": 1, "accessory": 1} and len(p["errors"]) == 4
    assert 0 < len(p["presets"]) < 10, "the fixture no longer overflows the cap with ten presets"
    one_more = {**p, "presets": p["presets"] + p["presets"][:1]}
    assert len(json.dumps(p)) <= T._MAX_BYTES < len(json.dumps(one_more)), "only as many dropped as needed"
    # A day with room for them all sends all ten. (Without the log counts:
    # with them, this day sat 12 bytes under the cap, and the theme flags
    # took those. 2026-10-22: nor the Find My counts — the Overview's set-up
    # words, in every report, took the rest; such a full day sends nine.
    # 2026-11-24: env.top_screen, in every report, is ~80 bytes more, so the
    # room is made by that much here. 2026-11-25: the top-level addons, in
    # every report, ~95 bytes more here, so 100 more. 2026-12-25: env.channel, in every report, ~20 bytes, and
    # env.alerts_waiting, ~30 bytes in this stand-in house from before 0.38.375, so 60 more.)
    monkeypatch.setattr(ws_common, "_log_handler", SimpleNamespace(counts={}))
    monkeypatch.setattr(T, "_MAX_BYTES", 8192 + 260)
    h2 = _findmy_house()
    h2.data[DOMAIN][DATA_SETTINGS].data["lights_showcase_presets"] = h.data[DOMAIN][DATA_SETTINGS].data["lights_showcase_presets"]
    assert len(T.build_payload(h2)["presets"]) == 10


def test_the_summary_reads_find_my_with_and_without_the_new_fields(tmp_path):
    """server/telemetry_summary.py on reports from before these fields and
    after: no crash; "elsewhere" and "no candidate" are shown but kept out of
    the follow rate, and links later undone are taken out of it altogether —
    a wrong link, caught, is not a hand-over that was due (review: it counted
    as one the matcher failed, so noticing a wrong link lowered the rate,
    and the same link unnoticed raised it); their share is its own line. A
    day key return is its own line. Two reports from one install on one day
    ("Send a report now") each carry their own counters — keeping only the
    last lost the first's — and an install that used something in either is
    an install that used it (review: the column read only the last report).
    Bridging is counted among the installs that can report Find My at all
    (review: seven installs on 0.38.22-0.38.29 read as "bridging on, follows
    nothing")."""
    import os
    import subprocess
    import sys
    from datetime import date
    from pathlib import Path
    script = Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    old = {"install_id": "11111111-1111-4111-8111-111111111111", "version": "0.38.80",
           "env": {"scanners": 2}, "features": {"mac_rotation_bridging": False},
           "usage": {"tab:maps": 3}, "health": {"crypto_ok": True}}
    new = {"install_id": "22222222-2222-4222-8222-222222222222", "version": "0.38.81",
           "env": {"scanners": 5, "findmy": {
               "on_air": {"apple": 2, "airtag": 3, "accessory": 1, "airpods": 2},
               "separated": {"airtag": 2, "accessory": 1},
               "tracked": {"airtag": 1, "accessory": 1},
               "tracked_live": 1, "tracked_carried": 1}},
           "features": {"mac_rotation_bridging": True},
           "usage": {"findmy_linked": 8, "findmy_linked_slow": 1, "findmy_missed_ambiguous": 1,
                     "findmy_missed_late": 1, "findmy_missed_elsewhere": 4, "findmy_missed_no_candidate": 5,
                     "findmy_moved_back": 1, "findmy_moved_back_addrs": 2, "findmy_back_on_day_key": 3,
                     "findmy_not_this_tag": 1},
           "errors": {"snapshot_builder": 2, "telemetry": 1}}
    quiet = {"install_id": "33333333-3333-4333-8333-333333333333", "version": "0.38.81",
             "env": {"scanners": 1, "findmy": {}}, "features": {"mac_rotation_bridging": False}}
    # The same install again that day, after "Send a report now".
    again = {**new, "usage": {"findmy_linked": 2}, "errors": {"snapshot_builder": 5}}

    def run(*reports):
        d = tmp_path / f"r{len(list(tmp_path.iterdir()))}"
        d.mkdir()
        day = date.today().isoformat()
        (d / f"{day}.jsonl").write_text("".join(json.dumps({"recv_day": day, "report": r}) + "\n" for r in reports),
                                        encoding="utf-8")
        out = subprocess.run([sys.executable, str(script), str(d)], capture_output=True, text=True, encoding="utf-8",
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60)
        assert out.returncode == 0, out.stderr
        return out.stdout

    def section(*reports):
        out = run(*reports)
        return out[out.index("Find My (AirTag) tools"):].split("\n\n")[0]

    s = section({**old, "features": {"mac_rotation_bridging": True}})
    assert re.search(r"installs with bridging on\s+0\s+/ 0 that report Find My", s), s
    assert re.search(r"installs from before Find My reports\s+1\s+\(1 with bridging on\)", s), s
    assert re.search(r"follow rate\s+n/a", s), s
    s = section(old, new, quiet)
    assert re.search(r"installs with bridging on\s+1\s+/ 2 that report Find My", s), s
    assert re.search(r"installs from before Find My reports\s+1\s+\(0 with bridging on\)", s), s
    assert re.search(r"installs with Find My on the air\s+1\s+/ 2 that report it", s), s
    assert "airtag 3 (2 away from owner)" in s and "apple 2 (0 away from owner)" in s, s
    assert "1 on the air, 1 carried" in s, s
    assert re.search(r"hand-overs followed \(links\)\s+8\s+\(1 took over 2 min\)", s), s
    assert re.search(r"late, where it was\s+1\b", s), s
    assert re.search(r"elsewhere\s+4\s+\(not in the rate", s), s
    assert re.search(r"no candidate\s+5\s+\(left range", s), s
    assert re.search(r"undone by themselves\s+1\s+\(2 links\)", s), s
    assert re.search(r"undone by a person\s+1\b", s), s
    assert re.search(r"back on the day key \(expected\)\s+3\b", s), s
    assert re.search(r"follow rate\s+71%", s), "(8 - 3) / (8 - 3 + 1 + 1)\n" + s
    assert re.search(r"wrong links \(undone\) per link\s+37%", s), "3 / 8\n" + s
    out = run(old, new, again)
    s = out[out.index("Find My (AirTag) tools"):].split("\n\n")[0]
    assert re.search(r"hand-overs followed \(links\)\s+10\b", s), s
    assert re.search(r"follow rate\s+77%", s), "(10 - 3) / (10 - 3 + 1 + 1): both reports of the day count\n" + s
    assert re.search(r"snapshot_builder\s+7\s+1 installs", out), out
    assert re.search(r"telemetry\s+1\s+1 installs", out), "an error only the day's first report carried\n" + out
    assert re.search(r"findmy_missed_ambiguous\s+1\s+1 installs", out), "used only in the day's first report\n" + out
    assert "2 installs, 2 install-days" in out, out
    # As server/telemetry.php stores them: json_decode(..., true) then
    # json_encode turns every empty object into [], the quiet install's
    # "findmy": {} too. That install has Find My and found nothing; it is
    # not from before Find My (backlog 2026-10-05).

    def stored(x):
        if isinstance(x, dict):
            return {k: stored(v) for k, v in x.items()} if x else []
        return [stored(v) for v in x] if isinstance(x, list) else x

    assert stored(quiet)["env"]["findmy"] == []
    s = section(*(stored(r) for r in (old, new, quiet)))
    assert re.search(r"installs with bridging on\s+1\s+/ 2 that report Find My", s), s
    assert re.search(r"installs from before Find My reports\s+1\s+\(0 with bridging on\)", s), s
    assert re.search(r"installs with Find My on the air\s+1\s+/ 2 that report it", s), s
    assert re.search(r"follow rate\s+71%", s), s


# ── load and hardware (perf_sampler.py) ──────────────────────────────────────
# 2026-09-29: "Add load numbers and CPU info to opt-in for this type of
# decision in future", "need to watch the pi installs for max outs". Numbers
# about the MACHINE — which makes them the easiest place for something about
# the machine's owner (a hostname, a model string with a serial in it) to slip
# in. So both sections are a closed list, like the event vocabulary.

_PI4 = {"cpus": 4, "ram": "4g", "arch": "aarch64", "install": "os", "board": "rpi4", "ready": True}


def _busy_day(h, hours: float = 24.0):
    """A day on a Pi that is struggling, as the sampler would have measured it."""
    import time as _t
    from custom_components.padspan_ha import perf_sampler as ps
    h.data[DOMAIN][ps._DATA_HW] = dict(_PI4)
    w = ps.PerfWindow(started=_t.monotonic() - hours * 3600)
    rnd = __import__("random").Random(3)
    for i in range(1440):
        w.samples += 1
        w.add("load", rnd.uniform(10, 160))
        w.add("cpu", rnd.uniform(1, 99.4))
        w.add("rss", rnd.uniform(600, 900))
        w.add("mem", rnd.uniform(4, 60))
        w.add("swap", rnd.uniform(0, 300))
        w.add("lag", rnd.uniform(0.05, 1800))
    for i in range(8640):
        w.add("snap", rnd.uniform(900, 8200))
        w.add("cycle", rnd.uniform(40, 2400))
        w.add("loop", rnd.uniform(20, 2000))
        for ph in ("snap_ble", "snap_ha", "snap_objects", "snap_enrich",
                   "snap_ha_cpu", "snap_ha_areas", "snap_ha_tags", "snap_ha_radios", "snap_loop"):
            w.add(ph, rnd.uniform(20, 18000))
        w.add("floor_drop", rnd.uniform(0, 400))
        for m in ("ha_devices", "ha_entities", "dev_dup"):
            w.add(m, rnd.uniform(0, 40000))
        w.add("pos_n", rnd.uniform(1, 60))
        w.add("pos_unk", rnd.uniform(0, 100))
        w.add("pos_heard", rnd.uniform(0, 12))
        w.add("pos_chg", 1.0)
        w.add("pos_unsure", rnd.uniform(0, 100))
        w.add("fusion_chg", 1.0)
        w.add("occ_unk", rnd.uniform(0, 9))
        w.add("occ_conf", rnd.choice((0.0, 1.0, 2.0)))
    # PadSpan's own size on a busy street, and Home Assistant by view
    # (2026-10-05: the low-memory version and its minimum requirements).
    for i in range(1440):
        w.add("objects", rnd.uniform(9000, 82000))
        w.add("history", rnd.uniform(9000, 82000))
        w.add("obj_kb", rnd.uniform(1.5, 4.5))
        w.add("history_mb", rnd.uniform(20, 340))
        w.add("ble_addrs", rnd.uniform(4000, 60000))
        w.add("ble_mb", rnd.uniform(10, 240))
        w.add("ble_new", rnd.uniform(300, 9000))
        w.add("ble_old", rnd.uniform(40, 95))
        w.add("esp_addrs", rnd.uniform(0, 1200))
        w.add("snap_mb", rnd.uniform(15, 260))
        w.add("snap_json_mb", rnd.uniform(4, 90))
        w.add("snap_req", rnd.uniform(0, 1440))
        w.add("smoothed", rnd.uniform(5, 400))
        w.add("background", rnd.uniform(0, 80000))
        w.add("lostfound", rnd.uniform(10, 90000))
        w.add("states", rnd.uniform(500, 120000))
        for m in ("bermuda_ents", "bermuda_rcv", "tag_cands", "saved_missing", "dev_merged",
                  "merge_name", "merge_data", "merge_held", "occ_wear_gain", "occ_wear_lost",
                  "occ_wear_more", "occ_wear_fewer"):
            w.add(m, rnd.uniform(0, 40000))
        w.add("type_known_pc", rnd.uniform(0, 100))
        w.add("nrpa_hist", rnd.uniform(0, 13000))
        w.add("obj_held", rnd.uniform(0, 10000))
        for v in ("atlas", "sim", "other", "none"):
            w.add(f"cpu@{v}", rnd.uniform(1, 99.4))
            w.add(f"lag@{v}", rnd.uniform(0.05, 1800))
            w.add(f"rss@{v}", rnd.uniform(600, 1900))
    w.over.update({"load": 200, "cpu": 40, "mem": 12, "lag": 5})
    h.data[DOMAIN][ps._DATA_WINDOW] = w
    return w


def test_a_full_load_section_is_small_and_every_word_is_on_the_list():
    h = _hass()
    _busy_day(h)
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["env"]["hw"] == {"cpus": 4, "ram": "4g", "arch": "aarch64", "install": "os", "board": "rpi4"}
    perf = p["health"]["perf"]
    assert set(perf) == {"samples", "over"} | set(T.PERF_METRICS), set(perf) ^ ({"samples", "over"} | set(T.PERF_METRICS))
    for name, (_m, stats) in T.PERF_METRICS.items():
        assert set(perf[name]) == set(stats), name
        for s, v in perf[name].items():
            if name.endswith("_pc"):
                assert type(v) is int, (name, s, v)               # whole percents
            else:
                assert v == T._sig2(v), (name, s, v)              # already two significant figures
    # 30 or more to the nearest 60 (200 -> 180, 40 -> 60), fewer exact
    assert perf["samples"] == 1440 and perf["over"] == {"load": 180, "cpu": 60, "mem": 12, "lag": 5}
    assert perf["snap_ms"]["per_h"] == 360 and perf["cycle_ms"]["per_h"] == 360
    assert perf["cpu_all_pc"]["max"] == round(perf["cpu_pc"]["max"] / 4) or \
        abs(perf["cpu_all_pc"]["max"] - perf["cpu_pc"]["max"] / 4) <= 1
    assert perf["mem_avail_pc"]["min"] <= perf["mem_avail_pc"]["p05"] <= perf["mem_avail_pc"]["p50"]
    assert perf["lag_ms"]["p50"] <= perf["lag_ms"]["p95"] <= perf["lag_ms"]["max"]
    section = len(json.dumps(perf)) + len(json.dumps(p["env"]["hw"]))
    # 700 -> 1600 (2026-10-05): PadSpan's own size, the live snapshot
    # and Home Assistant's load by view — what deciding the low-memory
    # version's object cap, and whether a 2 GB Pi keeps the Atlas and the 3D
    # house, takes. The whole report is still held under the cap below (8 KB then).
    # 1600 -> 1700 (issue #91): the per-object loop's time, the objects it
    # smoothed vs. listed as background, and the Lost & Found records held.
    # 1700 -> 1850: the snapshot build by phase and HA's state count — a third
    # of the installs reporting take 1.4-18 s per build, all with Bermuda,
    # and only the phase split says where. 1850 -> 2000 for the Bermuda
    # counts beside it (its entities and devices, tag candidates, saved tags
    # that resolve to nothing).
    # 2000 -> 2500 (2026-10-16, "All"): p95 for the four phases, the
    # "ha" phase's CPU time and its three parts (90%+ of every slow build),
    # how steady identified objects sit, and the occupancy estimate.
    # 2500 -> 2600 (0.38.136): HA's device and entity registry sizes and the
    # most same-named devices, beside the "ha" phase they may explain.
    # 2600 -> 2650 (0.38.139): readings the per-receiver minimum signal kept out.
    # 2650 -> 2700 (0.38.165): the unsure share and fusion's room changes,
    # each sent only while its (off by default) setting is on.
    # 2700 -> 3000 (device names): what the guessing merges did and held back,
    # how many objects a radio typed, and what the corrected wearable numbers
    # moved, the merges and the wearables only from a house where they happened.
    # 3000 -> 3050 (#91): the object history's rows on a throwaway address,
    # only from a house that has any.
    # 3050 -> 3100 (#91, a big crowd): the strangers the live update leaves
    # out, only from a house past 2,000 of them.
    # 3100 -> 3150 (#118): how long a snapshot build held the event loop,
    # now that the rest of it runs off the loop.
    assert section < 3150, section
    assert len(json.dumps(p)) <= T._MAX_BYTES


def test_nothing_identifying_can_ride_in_the_load_sections():
    """A board, installation type or architecture that is not a listed word
    goes as "unknown" — and if one ever reached the gate anyway, the gate
    refuses the whole report."""
    from custom_components.padspan_ha import perf_sampler as ps
    h = _hass()
    h.data[DOMAIN][ps._DATA_HW] = {"cpus": 512, "ram": "3.7 GiB", "arch": "aarch64 on alexs-pi",
                                   "install": "Home Assistant OS 16.2", "ready": True,
                                   "board": "Raspberry Pi 4 Model B Rev 1.4 serial 10000000abcdef12"}
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["env"]["hw"] == {"cpus": 64, "ram": "unknown", "arch": "unknown", "install": "unknown",
                              "board": "unknown"}
    assert "alexs" not in json.dumps(p) and "serial" not in json.dumps(p)

    base = T.build_payload(_hass())
    T.assert_shareable(base)

    def refused(mutate, match):
        q = json.loads(json.dumps(base))
        mutate(q)
        with pytest.raises(ValueError, match=match):
            T.assert_shareable(q)

    refused(lambda q: q["env"]["hw"].update(board="rpi4 in the garage"), "board")
    refused(lambda q: q["env"]["hw"].update(hostname="homeassistant"), "unexpected key in env.hw")
    refused(lambda q: q["env"]["hw"].update(cpus=65), "cpus")
    refused(lambda q: q["env"]["hw"].update(cpus=True), "cpus")
    refused(lambda q: q["env"].update(hw="rpi4"), "env.hw")
    refused(lambda q: q["health"]["perf"].update(host="alexs-pi"), "unexpected key in health.perf")
    refused(lambda q: q["health"]["perf"].update(lag_ms={"p99": 3}), "unexpected key in health.perf.lag_ms")
    refused(lambda q: q["health"]["perf"].update(lag_ms={"max": "slow"}), "not a count")
    refused(lambda q: q["health"]["perf"].update(lag_ms={"max": -1}), "not a count")
    refused(lambda q: q["health"]["perf"].update(lag_ms={"max": float("nan")}), "not a count")
    refused(lambda q: q["health"]["perf"].update(over={"swap": 1}), "unexpected key in health.perf.over")
    refused(lambda q: q["health"]["perf"].update(samples=None), "not a count")
    refused(lambda q: q["health"].update(perf=[1, 2]), "health.perf")


def test_a_failed_send_keeps_the_load_window_and_an_accepted_one_takes_it(monkeypatch):
    import sys
    import types
    from custom_components.padspan_ha import perf_sampler as ps
    h = _hass()
    w = _busy_day(h)
    sent = {}

    class _Resp:
        def __init__(self, status):
            self.status = status

        async def __aenter__(self):
            ps.window(h).add("snap", 100.0)          # the house carries on while the POST is out
            return self

        async def __aexit__(self, *a):
            return False

    class _Session:
        def __init__(self, status):
            self._s = status

        def post(self, url, data=None, **k):
            sent["body"] = json.loads(data)
            return _Resp(self._s)

    async def _no_build(hass):                        # a real build would be timed too: keep the count exact
        return None

    monkeypatch.setattr(T, "ensure_snapshot", _no_build)
    fake = types.ModuleType("homeassistant.helpers.aiohttp_client")
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.aiohttp_client", fake)
    fake.async_get_clientsession = lambda hass: _Session(500)
    assert _run(T.send_now(h, force=True))["sent"] is False
    back = ps.window(h)
    assert back.samples == 1440 and back.hists["snap"].n == 8641 and back.over["load"] == 200
    assert T.build_payload(h)["health"]["perf"]["samples"] == 1440, "a preview reads, never takes"
    assert ps.window(h) is back
    fake.async_get_clientsession = lambda hass: _Session(200)
    assert _run(T.send_now(h, force=True))["sent"] is True
    assert sent["body"]["health"]["perf"]["samples"] == 1440
    assert ps.window(h).samples == 0 and ps.window(h).hists["snap"].n == 1, "what came in flight goes next"
    assert ps.window(h) is not w


def test_the_receiver_accepts_the_load_sections_unchanged():
    """server/telemetry.php refuses any top-level key it does not list, and
    any identifier shape anywhere in the flattened report — and a receiver
    that is not redeployed drops every report without a word (September: a
    new top-level key cost 16 days of reports). env.hw and health.perf nest
    under keys it already allows; this holds a full day's report to the
    PHP's OWN lists, read from the file, so a change that would need a
    redeploy fails here first."""
    from pathlib import Path
    php_path = Path(__file__).resolve().parents[1] / "server" / "telemetry.php"
    if not php_path.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    php = php_path.read_text(encoding="utf-8")
    allowed = set(re.findall(r"'([a-z_]+)'", php[php.index("$allowed = array("):].split(");")[0]))
    shapes_src = php[php.index("$shapes = array("):].split(");\n")[0]
    patterns = [m.group(1).replace("\\'", "'") for m in re.finditer(r"'((?:[^'\\]|\\.)*)'", shapes_src)]
    assert len(patterns) == 6 and f"$MAX = {T._MAX_BYTES};" in php and "(int)$r['schema'] !== 1" in php
    h = _hass()
    _busy_day(h)
    p = T.build_payload(h)
    assert set(p) <= allowed, set(p) - allowed
    assert p["schema"] == 1
    flat = json.dumps({k: v for k, v in p.items() if k != "install_id"}, separators=(",", ":"))
    for pat in patterns:
        body, flags = pat[1:pat.rindex("/")], pat[pat.rindex("/") + 1:]
        assert not re.search(body, flat, re.I if "i" in flags else 0), f"telemetry.php would refuse: {pat}"
    assert len(json.dumps(p)) <= T._MAX_BYTES


def test_opting_in_starts_the_load_window_fresh():
    from custom_components.padspan_ha import perf_sampler as ps
    h = _hass()
    _busy_day(h)
    T.reset_windows(h)
    assert ps.window(h).samples == 0 and T.build_payload(h)["health"]["perf"] == {"samples": 0}


def test_the_readme_and_the_panel_say_the_load_sections_go():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    if "the complete list:" in readme:
        listed = readme[readme.index("the complete list:"):readme.index("**Never**")]
        assert "`hw`" in listed and "`perf`" in listed
        for word in ("Raspberry Pi", "load per CPU", "event-loop lag", "memory available", "95th percentile",
                     "never a model string, hostname or serial"):
            assert word in listed, word
    else:                                   # the Bright derivation's README only summarises the report
        assert "how hard the machine works" in readme and "what class of machine it is" in readme
    settings = (root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "settings.js").read_text(encoding="utf-8")
    assert "how hard the machine" in settings and "what class of machine it is" in settings
    panel = (root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    assert "how hard the machine works and what class of machine it is" in panel


def test_the_first_report_after_a_start_waits_for_a_steady_window(monkeypatch):
    """Sent 10 minutes after every start, half of all reports were a few
    minutes of Home Assistant starting, and every first report on a new
    version was one. It waits for 6 hours, unless the install has gone two
    days without a report."""
    import sys
    import types
    ev = types.ModuleType("homeassistant.helpers.event")
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    later = []
    ev.async_call_later = lambda h, d, cb: later.append((d, cb)) or (lambda: None)
    ev.async_track_time_interval = lambda h, cb, i: (lambda: None)
    sent = []

    async def _send(h, **kw):
        sent.append(1)
        return {"sent": True}

    monkeypatch.setattr(T, "send_now", _send)
    import datetime as _dt
    for last, expect_now in ((T._today(), False),
                             ((_dt.date.fromisoformat(T._today()) - _dt.timedelta(days=1)).isoformat(), False),
                             ((_dt.date.fromisoformat(T._today()) - _dt.timedelta(days=2)).isoformat(), True),
                             ("", True)):
        h = _hass()
        h.data[DOMAIN].pop(T._DATA_UNSUBS, None)
        h.data[DOMAIN][DATA_SETTINGS].data["telemetry_last_day"] = last
        later.clear(); sent.clear()
        T.async_setup_telemetry(h)
        assert later[0][0] == T._FIRST_DELAY_S
        _run(later[0][1]())
        if expect_now:
            assert sent == [1] and len(later) == 1, last
        else:
            assert sent == [] and later[1][0] == T._STEADY_S - T._FIRST_DELAY_S, last
            _run(later[1][1]())
            assert sent == [1], last


# ── 0.38.122's fixes, read at the report ─────────────────────────────────────
# Each a count, and left out (not a 0 nobody measured) when its source is not
# there; a failure leaves out that one field and never the report.

def test_calibration_points_with_a_room_that_is_no_room_are_counted(monkeypatch):
    """#149: a pin's device label stamped into an auto point's room. A room is
    a fabric room or a Home Assistant area; a point with no room is not one."""
    from homeassistant.helpers import area_registry as ar_mod
    monkeypatch.setattr(ar_mod, "async_get", lambda h: SimpleNamespace(
        async_list_areas=lambda: [SimpleNamespace(name="Hall")]), raising=False)
    h = _hass()
    h.data[DOMAIN]["calibration"].data["points"] += [
        {"room": "Car Keys", "label": "[auto] Car Keys"}, {"room": "Hall"}, {"room": ""}, {}]
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["health"]["cal_points_phantom_room_n"] == 1
    assert "Car Keys" not in json.dumps(p)
    h.data[DOMAIN].pop("calibration")
    assert "cal_points_phantom_room_n" not in T.build_payload(h)["health"]
    monkeypatch.setattr(ar_mod, "async_get", lambda h: 1 / 0, raising=False)
    h = _hass()
    p = T.build_payload(h)
    assert "cal_points_phantom_room_n" not in p["health"] and "pinned_movers_n" in p["health"]


def test_beacon_pins_on_a_device_that_moves_are_counted():
    """#147: a pin on a phone or Find My tag (private_ble) or anything
    followed — what Beacon Tune no longer pins; an entity (a fixed beacon
    Bermuda tracks) is not counted. A pin not on the air now is
    not judged."""
    h = _hass()
    pins = {"irk:" + _IRK: {}, "ble:" + _MAC2: {}, "entity:device_tracker.keys": {},
            "ble:11:22:33:44:55:66": {}, "ble:22:33:44:55:66:77": {}, "ble:not_on_the_air": {}}
    h.data[DOMAIN][DATA_FABRIC].data["beacon_positions_m"] = pins
    h.data[DOMAIN]["snapshot_cache"][1]["objects"]["list"] += [
        {"key": "irk:" + _IRK, "kind": "private_ble"},
        {"key": "ble:" + _MAC2, "kind": "ble", "address": _MAC2},              # followed by address
        {"key": "entity:device_tracker.keys", "kind": "entity", "entity_id": "device_tracker.keys"},
        {"key": "ble:11:22:33:44:55:66", "kind": "ble", "address": "11:22:33:44:55:66"},  # a fixed beacon
        {"key": "ble:22:33:44:55:66:77", "kind": "ibeacon", "address": "22:33:44:55:66:77"},
    ]
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["health"]["pinned_movers_n"] == 2
    h.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"].append("ble:22:33:44:55:66:77")   # followed by key
    assert T.build_payload(h)["health"]["pinned_movers_n"] == 3
    h.data[DOMAIN].pop("snapshot_cache")
    assert "pinned_movers_n" not in T.build_payload(h)["health"]


def test_padspan_entities_registered_twice_are_counted(monkeypatch):
    """#153: device_tracker.<label>_2 beside device_tracker.<label>. Only
    PadSpan's own trackers and sensors, and only when the plain one is there."""
    from homeassistant.helpers import entity_registry as er_mod
    ents = {eid: SimpleNamespace(entity_id=eid, platform=plat) for eid, plat in (
        ("device_tracker.keys", "padspan_ha"), ("device_tracker.keys_2", "padspan_ha"),
        ("sensor.phone_distance", "padspan_ha"), ("sensor.phone_distance_3", "padspan_ha"),
        ("sensor.scanner_7", "padspan_ha"),                                   # nothing to be a copy of
        ("device_tracker.car", "bermuda"), ("device_tracker.car_2", "padspan_ha"),
        ("light.lamp", "padspan_ha"), ("light.lamp_2", "padspan_ha"),
    )}
    monkeypatch.setattr(er_mod, "async_get", lambda h: SimpleNamespace(entities=ents), raising=False)
    p = T.build_payload(_hass())
    T.assert_shareable(p)
    assert p["health"]["entity_dup_n"] == 2
    monkeypatch.setattr(er_mod, "async_get", lambda h: 1 / 0, raising=False)
    p = T.build_payload(_hass())
    assert "entity_dup_n" not in p["health"] and "pinned_movers_n" in p["health"]


def test_temp_fresh_counts_each_ha_clock_and_the_newest_report():
    """A steady room: its reading unchanged for two hours (last_changed and
    last_updated old) while its sensor reported two minutes ago (last_reported,
    HA 2024.3+). The report says so by each clock, and nothing identifying."""
    from datetime import datetime, timedelta, timezone
    h = _hass()
    now = datetime.now(timezone.utc)
    steady = SimpleNamespace(state="21.5", attributes={"device_class": "temperature"},
                             last_changed=now - timedelta(hours=2), last_updated=now - timedelta(hours=2),
                             last_reported=now - timedelta(minutes=2))
    motion = SimpleNamespace(attributes={"device_class": "motion"})
    h.states = SimpleNamespace(get=lambda eid, default=None: steady if eid == _TEMP else motion if eid == _MOTION else default)
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["env"]["temp_fresh"] == {"n": 1, "changed": 0, "updated": 0, "reported": 1, "has_lr": 1, "age": {"lt5m": 1}}
    # An older HA: no last_reported at all, so the panel's clock is last_updated.
    del steady.last_reported
    tf = T.build_payload(h)["env"]["temp_fresh"]
    assert tf == {"n": 1, "changed": 0, "updated": 0, "reported": 0, "has_lr": 0, "age": {"1_6h": 1}}


def test_a_day_with_too_many_kinds_of_event_still_reports(monkeypatch):
    """The cap refuses the whole report and a refused one keeps its counters,
    so an over-full day would silence an install until HA restarts. After the
    presets, the rarest usage counters go, and the report says how many."""
    monkeypatch.setattr(T, "_MAX_BYTES", 8192)     # the fixture is sized for the old 8 KB cap
    h = _hass()
    _busy_day(h)
    names = sorted(T.EVENTS | T.TAB_EVENTS | T.CLIENT_EVENTS)
    for i, name in enumerate(names):
        T.bump(h, name, 1 + i)
    p = T.build_payload(h)
    T.assert_shareable(p)                                    # fits, so it goes
    dropped = p["health"].get("usage_dropped", 0)
    assert dropped > 0 and len(p["usage"]) == len(names) - dropped
    kept = min(p["usage"].values())
    assert all(v >= kept for v in p["usage"].values()) and p["usage"][names[-1]] == len(names)


def test_the_cap_is_the_same_in_the_integration_the_server_and_the_docs():
    """Nov 2026: one house's report outgrew the 8 KB cap even with every usage
    counter dropped, so it was refused whole, every day. The cap went to 32 KB
    in both places at once: a client allowed more than the server takes gets a
    413 instead, which it logs only at debug level."""
    php_path = ROOT / "server" / "telemetry.php"
    if not php_path.exists():
        pytest.skip("no server/ or docs/ in this tree (the Bright derivation carries neither)")
    php = php_path.read_text(encoding="utf-8")
    assert re.search(r"^\$MAX = (\d+);", php, re.M).group(1) == str(T._MAX_BYTES)
    kb = f"{T._MAX_BYTES // 1024} KB"
    assert f"over {kb}" in php and f"hard cap {kb}" in T.__doc__
    assert f"hard cap {kb})" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"a hard cap of {kb})" in (ROOT / "docs" / "manual" / "24-privacy.md").read_text(encoding="utf-8")
    assert f"fest begrenzt auf {kb})" in (ROOT / "docs" / "manual" / "de" / "24-privacy.md").read_text(encoding="utf-8")


def test_the_move_out_of_www_is_reported_only_when_it_did_something():
    """0.38.143 moves floor plans out of the public www/ folder at startup.
    The report says how many moved and how many were left (a name already in
    the new folder), and only when one of them is not zero."""
    h = _hass()
    assert "maps_www" not in T.build_payload(h)["env"]
    ms = h.data[DOMAIN][DATA_MAPS]
    ms.legacy_moved, ms.legacy_left = 3, 1
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["env"]["maps_www"] == {"moved": 3, "left": 1}


def test_a_stale_floor_plan_link_is_a_known_event():
    assert T.event_allowed("map_image_stale")


def test_new_switches_are_reported_only_when_on():
    """0.38.160: a house that never turns the new features on sends the report it always did."""
    from pathlib import Path
    src = Path(T.__file__).read_text(encoding="utf-8")
    assert "for k, word in _FEATURE_ON_ONLY.items():\n        if settings.get(k):" in src.replace("\r\n", "\n")
    assert "room_hold_used" in T.EVENTS and "vacuum_imported" in T.EVENTS and "vacuum_point_accepted" in T.EVENTS


# ── Quiet mode's field signal and the Overview's set-up (2026-10-22) ─────────

def _quiet_house(quiet: bool, objects: list[dict]):
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["quiet_mode"] = quiet
    h.data[DOMAIN]["snapshot_cache"][1]["objects"]["list"] = objects
    return h


def test_quiet_hidden_buckets_the_share_quiet_mode_hides():
    """Unlabelled, unidentified and unfollowed, of all objects in the snapshot."""
    def bucket(n_hidden, n_shown):
        objs = ([{"kind": "ble", "address": f"hidden-{i}"} for i in range(n_hidden)]
                + [{"kind": "ble", "address": f"shown-{i}", "identified": True} for i in range(n_shown)])
        p = T.build_payload(_quiet_house(True, objs))
        T.assert_shareable(p)
        return p["env"].get("quiet_hidden")
    assert bucket(0, 4) == "lt25" and bucket(1, 3) == "25_50" and bucket(2, 2) == "50_75"
    assert bucket(3, 1) == "gt75" and bucket(4, 0) == "gt75"
    # Labelled or followed (by address, or an iBeacon's key) counts as shown.
    objs = [{"kind": "ble", "address": "x1", "user_label": "Keys"},
            {"kind": "ble", "address": _MAC1.lower()},
            {"kind": "ibeacon", "key": "beacon-1"}, {"kind": "ble", "address": "x4"}]
    h = _quiet_house(True, objs)
    h.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = [_MAC1, "BEACON-1"]
    assert T.build_payload(h)["env"]["quiet_hidden"] == "25_50"
    # No objects: nothing to say.
    assert "quiet_hidden" not in T.build_payload(_quiet_house(True, []))["env"]
    # Only words from the list leave.
    p = T.build_payload(_quiet_house(True, objs))
    p["env"]["quiet_hidden"] = "37%"
    with pytest.raises(ValueError, match="quiet_hidden"):
        T.assert_shareable(p)


def test_a_quiet_off_report_is_unchanged_by_the_quiet_signal():
    """43 of 57 houses run quiet mode off: their report carries no quiet_hidden,
    and is byte for byte the quiet-on report less that key and the switch."""
    objs = [{"kind": "ble", "address": "a"}, {"kind": "ble", "address": "b", "identified": True}]
    on = T.build_payload(_quiet_house(True, objs))
    T._quiet_errors.reset()     # health.quiet_errors counts every build's own stumbles: both start from none
    off = T.build_payload(_quiet_house(False, objs))
    assert "quiet_hidden" not in off["env"] and on["env"]["quiet_hidden"] == "50_75"
    del on["env"]["quiet_hidden"]
    on["features"]["quiet_mode"] = False
    assert json.dumps(off) == json.dumps(on)
    # Missing or any non-True value reads as off too.
    for v in (None, 0, "yes"):
        h = _quiet_house(False, objs)
        h.data[DOMAIN][DATA_SETTINGS].data["quiet_mode"] = v
        assert "quiet_hidden" not in T.build_payload(h)["env"]


def test_each_overview_screen_sends_only_what_it_changed():
    def ov(**settings):
        h = _hass()
        h.data[DOMAIN][DATA_SETTINGS].data.update(settings)
        p = T.build_payload(h)
        T.assert_shareable(p)
        return {k: v for k, v in p["features"].items() if k in T.OVERVIEW_SET}
    # Every screen on its defaults: nothing at all.
    assert ov() == {}
    assert "overview_kind" not in T.build_payload(_hass())["features"]
    gaps = {60: "gap_tight", 119: "gap_tight", 120: "gap_custom", 180: "gap_custom", 181: "gap_wide"}
    assert {g: ov(overview_iso_floor_gap=g)["ov_house"] for g in gaps} == {g: [w] for g, w in gaps.items()}
    assert ov(overview_iso_floor_gap=150) == {}
    assert ov(overview_iso_horiz_gap=-40, overview_iso_focus=2, overview_show_trails=True)["ov_house"] == \
        ["offset", "one_floor", "trails"]
    # Focus 0 is All floors: what a saved view writes by default.
    assert ov(overview_iso_focus=0) == {} and ov(overview_iso_focus=None) == {}
    zooms = {0.4: "zoom_lt1", 1.5: "zoom_1_2", 2.0: "zoom_1_2", 2.5: "zoom_gt2"}
    assert {z: ov(overview_iso_zoom=z)["ov_atlas"] for z in zooms} == {z: [w] for z, w in zooms.items()}
    assert ov(atlas_layout_v2=False, atlas_emergency_button=False)["ov_atlas"] == ["classic", "no_emergency"]
    assert ov(atlas_weather_enabled=False, atlas_weather_strength=1.4)["ov_atlas"] == ["no_weather"]
    assert ov(atlas_weather_strength=0.5)["ov_atlas"] == ["weather_lt1"]
    # The 3D house's list only while it is on.
    three = dict(atlas_3d_quality="low", atlas_3d_people=True, atlas_3d_look="own")
    assert ov(**three) == {}
    assert ov(atlas_3d_enabled=True, **three)["ov_3d"] == ["q_low", "people", "look_own"]
    assert ov(atlas_3d_enabled=True, atlas_3d_quality="auto") == {}
    # The home-view timeout is never reported (test_live_aboard_panel.py).
    assert ov(atlas_3d_enabled=True, atlas_3d_home_idle_s=0) == {}
    # Never the numbers themselves.
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data.update(overview_iso_floor_gap=217, overview_iso_zoom=1.37, overview_iso_horiz_gap=-63)
    text = json.dumps(T.build_payload(h)["features"])
    assert "217" not in text and "1.37" not in text and "63" not in text
    # A word outside the list is refused.
    p = T.build_payload(_hass())
    p["features"]["ov_house"] = ["gap_217"]
    with pytest.raises(ValueError):
        T.assert_shareable(p)


def test_overview_shown_words_match_the_panel():
    js = (ROOT / "custom_components/padspan_ha/www/padspan-ha/views/overview.js").read_text(encoding="utf-8")
    m = re.search(r"export const OVERVIEW_SHOWN = \[([^\]]*)\]", js)
    assert m and tuple(re.findall(r'"([a-z_0-9]+)"', m.group(1))) == T.OVERVIEW_SHOWN
    assert all(T.event_allowed(f"overview_shown:{w}") for w in T.OVERVIEW_SHOWN)


def test_overview_live_forms_match_the_panel():
    """overview_live:<form>:moved (the graphics review's G1): the panel's list of live map forms is the backend's."""
    js = (ROOT / "custom_components/padspan_ha/www/padspan-ha/views/overview.js").read_text(encoding="utf-8")
    m = re.search(r"export const OVERVIEW_LIVE_FORMS = \[([^\]]*)\]", js)
    assert m and tuple(re.findall(r'"([a-z_0-9]+)"', m.group(1))) == T.OVERVIEW_LIVE_FORMS
    assert all(T.event_allowed(f"overview_live:{w}:moved") for w in T.OVERVIEW_LIVE_FORMS)


def test_the_graphics_fix_counters_are_appendix_e_s_words():
    """The graphics review's fix counters (2026-12-22, decision D4, its appendix E), on the allow-list before any
    screen sends them; counts and buckets only."""
    want = ({f"overview_live:{f}:moved" for f in ("house", "flat", "room_grid", "purelive")}
            | {f"atlas_poll:{k}:{b}" for k in ("flat", "3d") for b in ("lt20", "20_50", "50_100", "100up")}
            | {"house3d_context_restored"}
            # 2026-12-24: every kind tries again by itself, an error and no WebGL too
            | {f"house3d_retry:{f}:{r}" for f in ("context_lost", "slow_gpu", "load", "error", "no_webgl") for r in ("ok", "fail")}
            | {f"house3d_frame:{b}" for b in ("lt17", "17_34", "34_67", "67up")}
            | {f"house3d_quality:{w}" for w in ("high_fast", "high", "low", "flat")}
            | {f"house3d_rebuild:{b}" for b in ("lt100", "100_250", "250_500", "500up")}
            | {f"house3d_ambient:{k}:{b}" for k in ("rain", "snow", "fan", "people", "pulse")
               for b in ("lt1", "1_10", "10_60", "60up")})
    assert T.GFX_FIX_EVENTS == want
    assert all(T.event_allowed(e) for e in want)
    assert T.event_allowed("ui_error_kind:patch")
    assert {f"client_load:{e}:{b}" for e in ("overview", "atlas_flat", "atlas_3d") for b in ("lt1", "1_3", "3_6", "6up")} <= T.CLIENT_EVENTS
    for bad in ("overview_live:house:3", "atlas_poll:flat:37", "house3d_frame:16.7", "house3d_ambient:rain:Kitchen",
                "house3d_retry:context_lost:maybe", "house3d_quality:ultra", "client_loaf:overview_house:0"):
        assert not T.event_allowed(bad), bad
    # The fix counters are a set of their own (the 3D view's are live_aboard_house.js GFX_EVENTS, held equal by
    # tests/test_gfx_report_words.py); the files that never arrived are a fallback kind (HOUSE3D_EVENTS), from G4 on.
    assert not (T.GFX_FIX_EVENTS & T.HOUSE3D_EVENTS)
    assert "house3d_fallback:load" in T.HOUSE3D_EVENTS and T.event_allowed("house3d_fallback:load")


def test_calmer_3d_at_night_is_reported_on_only():
    """D1's wall setting (off by default) is reported as its sibling wall settings are: only when on."""
    assert T._FEATURE_ON_ONLY["wall_night_low_fps"] == "wall_night_low_fps"  # noqa: SLF001
    ib = (ROOT / "custom_components/padspan_ha/www/padspan-ha/views/installbase.js").read_text(encoding="utf-8")
    assert 'wall_night_low_fps: "Wall screen: calmer 3D at night"' in ib


def test_screens_are_listed_only_from_two_up_and_never_by_id():
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True
    a, b = "0123456789abcdef", "fedcba9876543210"
    T.note_screen_word(h, a, "overview_shown:atlas_3d")
    T.note_screen_word(h, a, "client_screen:res_4k")
    T.note_screen_word(h, a, "wall_screen:atlas:kiosk")
    T.note_screen_word(h, a, "client_screen:dpr_2")          # not a listed word
    T.note_screen_word(h, a, "overview_shown:atlas_3d")      # once
    assert "screens" not in T.build_payload(h)["env"]        # one screen: the counts say it all
    T.note_screen_word(h, b, "overview_shown:room_grid")
    T.note_screen_word(h, b, "client_screen:kind_phone")
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["env"]["screens"] == [["atlas_3d", "atlaspage_kiosk", "res_4k"], ["kind_phone", "room_grid"]]
    assert a not in json.dumps(p) and b not in json.dumps(p)
    # Five screens at most; a bad id or an unknown event adds nothing.
    for i in range(10):
        T.note_screen_word(h, f"{i:016x}", "overview_shown:house")
    T.note_screen_word(h, "not-an-id", "overview_shown:house")
    T.note_screen_word(h, "1111111111111111", "tab:overview")
    assert len(T.build_payload(h)["env"]["screens"]) == 5
    # A failed send gives the lists back; a sent one starts the window afresh.
    taken = T._take_windows(h)
    assert "screens" not in T.build_payload(h)["env"]
    T._give_back_windows(h, taken)
    assert len(T.build_payload(h)["env"]["screens"]) == 5
    T._take_windows(h)
    assert "screens" not in T.build_payload(h)["env"]
    # Opting in again forgets the lists from before.
    T.note_screen_word(h, a, "overview_shown:house")
    T.note_screen_word(h, b, "overview_shown:house")
    T.reset_windows(h)
    assert "screens" not in T.build_payload(h)["env"]


def test_the_report_says_only_the_busiest_screen_s_minutes_and_never_an_id(monkeypatch):
    """env.top_screen (2026-11-22, the owner: one display at 90% or better is
    a dashboard adopted fully): the busiest single screen's minutes, all
    hours and 07:00-23:00, beside the window's length for both. In the
    Preview as it goes, never a screen id, and only these four counts."""
    import time as _time
    from custom_components.padspan_ha import ws_telemetry
    h = _hass()
    a, b = "0123456789abcdef", "fedcba9876543210"
    h.data[DOMAIN][T._DATA_WINDOW_START] = _time.time() - 600 * 60
    h.data[DOMAIN][T._DATA_SCREEN_MIN] = {a: [540, 300], b: [200, 200]}
    p = T.build_payload(h)
    T.assert_shareable(p)
    top = p["env"]["top_screen"]
    assert set(top) == set(T.TOP_SCREEN_KEYS)
    assert top["min"] == 540 and top["window_min"] in (600, 601)
    assert top["min_7_23"] == min(300, top["window_min_7_23"]) and top["window_min_7_23"] <= top["window_min"]
    assert a not in json.dumps(p) and b not in json.dumps(p)
    # Capped at the window: two windows in one browser can't make it more.
    h.data[DOMAIN][T._DATA_SCREEN_MIN] = {a: [5000, 5000]}
    top = T.build_payload(h)["env"]["top_screen"]
    assert top["min"] == top["window_min"] and top["min_7_23"] == top["window_min_7_23"]
    # The Preview shows it as it would go.
    for name in ("ensure_snapshot", "ensure_hw", "ensure_plan_ai"):
        async def _nothing(_h):
            return None
        monkeypatch.setattr(ws_telemetry, name, _nothing)
    sent = []
    _run(ws_telemetry.ws_telemetry_preview(h, SimpleNamespace(send_result=lambda i, r: sent.append(r)), {"id": 1}))
    assert sent[0]["payload"]["env"]["top_screen"] == top and sent[0]["problem"] == ""
    # The gate takes only the four counts, none over its window.
    for bad in ({**top, "screen": a}, {**top, "min": top["window_min"] + 1}, {**top, "min_7_23": True},
                {k: v for k, v in top.items() if k != "min"}, {**top, "window_min": "1440"}, [1, 2, 3, 4]):
        q = json.loads(json.dumps(p))
        q["env"]["top_screen"] = bad
        with pytest.raises(ValueError):
            T.assert_shareable(q)


def test_vacation_mode_reaches_the_report_only_where_it_was_used():
    """0.38.171: env.vacation, closed words; an install that never used it
    sends nothing about it."""
    h = _hass()
    payload = T.build_payload(h)
    assert "vacation" not in payload["env"]
    import time
    now = time.time()
    h.data[DOMAIN][DATA_SETTINGS].data.update(
        vacation_mode_enabled=True, vacation_mode_enabled_at=now - 86400, vacation_mode_intensity=100,
        vacation_mode_pattern={"light.a": {"*:1900": 1.0}}, vacation_mode_pattern_until=now - 86400,
        vacation_mode_periods=[], vacation_mode_last_off={"ts": 1.0, "by": "Jordan", "via": "x", "how": "panel"})
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    vac = payload["env"]["vacation"]
    assert vac["on"] == "yes" and vac["pattern"] == "own" and vac["last_off"] == "panel"
    assert "Jordan" not in json.dumps(payload)
    payload["env"]["vacation"]["by"] = "Jordan"
    with pytest.raises(ValueError):
        T.assert_shareable(payload)


def test_install_age_is_a_word_from_first_seen():
    """0.38.173: env.install_age says whether a newly reporting install is
    new, or an old one that just turned the report on."""
    import time
    now = time.time()
    assert T.install_age_word(now - 3600, now) == "lt1d"
    assert T.install_age_word(now - 3 * 86400, now) == "1_7d"
    assert T.install_age_word(now - 20 * 86400, now) == "8_30d"
    assert T.install_age_word(now - 60 * 86400, now) == "31_90d"
    assert T.install_age_word(now - 400 * 86400, now) == "gt90d"
    for bad in (0, None, True, "x", now + 86400):
        assert T.install_age_word(bad, now) is None
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["first_seen_ts"] = now - 2 * 86400
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["env"]["install_age"] == "1_7d"
    payload["env"]["install_age"] = "2.0 days"
    with pytest.raises(ValueError):
        T.assert_shareable(payload)



def test_where_they_heard_of_padspan_is_their_own_word_or_not_sent():
    """env.heard_from is the person's answer to an optional
    question: a word from HEARD_WORDS, or absent. Never free text."""
    h = _hass()
    assert "heard_from" not in T.build_payload(h)["env"], "not said is not sent"
    for bad in ("", None, 3, True, "Reddit", "r/homeassistant", "a friend told me", ["reddit"]):
        h.data[DOMAIN][DATA_SETTINGS].data["telemetry_heard"] = bad
        assert "heard_from" not in T.build_payload(h)["env"], bad
    for word in T.HEARD_WORDS:
        h.data[DOMAIN][DATA_SETTINGS].data["telemetry_heard"] = word
        payload = T.build_payload(h)
        T.assert_shareable(payload)
        assert payload["env"]["heard_from"] == word
    payload["env"]["heard_from"] = "my neighbour Dave"
    with pytest.raises(ValueError):
        T.assert_shareable(payload)


def test_the_heard_question_is_wired_the_same_everywhere():
    """One list of words: the backend's, the two places the panel offers it,
    and the developer's summary. The setting defaults to not said, only an
    administrator can set it, and anything off the list is saved as blank."""
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["telemetry_heard"] == ""
    root = Path(__file__).resolve().parents[1]
    ws = (root / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("telemetry_heard"): str' in ws
    assert 'payload["telemetry_heard"] = heard_word(str(msg.get("telemetry_heard") or "").strip().lower()) or ""' in ws
    body = ws[ws.index('if "telemetry_heard" in msg:'):ws.index('if "telemetry_enabled" in msg:')]
    assert "Only an administrator can change the usage report" in body
    www = root / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    panel = (www / "panel.js").read_text(encoding="utf-8")
    settings = (www / "views" / "settings.js").read_text(encoding="utf-8")
    ask = panel[panel.index('if (st && st.telemetry_enabled && st.telemetry_heard_ask === "due" && !st.telemetry_heard) {'):panel.index("// Settings not loaded yet ({} at start)")]
    assert tuple(re.findall(r'\["([a-z_]+)", (?:"[^"]+"|t\("[^"]+"\))\]', ask)) == T.HEARD_WORDS   # labels through t()
    sel = settings[settings.index('const heardSel = el("select"'):settings.index("heardSel.value = ")]
    assert tuple(re.findall(r'\["([a-z_]+)", (?:"[^"]+"|t\("[^"]+"\))\]', sel)) == T.HEARD_WORDS   # labels through t()
    assert '["", t("Not said")]' in sel
    # due only by the backend's say-so, never on a wall screen or for someone who cannot answer
    assert "if (this.state.kioskMode || !(this._hass && this._hass.user && this._hass.user.is_admin)) return null;" in ask
    assert 'word ? { telemetry_heard: word } : { telemetry_heard_ask: "done" }' in ask
    assert 'skip.addEventListener("click", () => done(""));' in ask   # tests/js/whats_new_card.mjs runs the card
    assert DEFAULT_SETTINGS["telemetry_heard_ask"] == ""
    assert 'vol.Optional("telemetry_heard_ask"): str' in ws
    # shown in Settings only while the report is on
    assert "telOn ? el(\"div\", { style: rowStyle }, [\n      el(\"div\", { style: \"font-size:13px;color:#a7f3d0;min-width:130px\" }, t(\"Where you heard of PadSpan\"))" in settings
    summary = root / "server" / "telemetry_summary.py"
    if summary.exists():          # the Bright derivation carries no server/
        src = summary.read_text(encoding="utf-8")
        got = re.search(r"_HEARD_WORDS = \(([^)]*)\)", src).group(1)
        assert tuple(re.findall(r'"([a-z_]+)"', got)) == T.HEARD_WORDS
    readme = root / "README.md"
    if readme.exists() and not readme.read_text(encoding="utf-8").startswith("# PadSpan Bright"):
        assert "`heard_from`: where you heard about PadSpan" in readme.read_text(encoding="utf-8")


def test_the_summary_counts_where_installs_heard_of_padspan():
    import importlib.util
    script = Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    latest = {
        "a": {"tier": "free", "env": {"heard_from": "reddit", "install_age": "lt1d"}},
        "b": {"tier": "pro", "env": {"heard_from": "reddit", "install_age": "gt90d"}},
        "c": {"tier": "free", "env": {"heard_from": "youtube"}},
        "d": {"tier": "free", "env": {"heard_from": "made up"}},
        "e": {"tier": "free", "env": {}},
    }
    out = S.heard_section(latest)
    assert out[0].startswith("Where they heard about PadSpan (3 of 5 installs answered")
    rows = {ln.split()[0]: [int(x) for x in ln.split()[1:]] for ln in out[2:]}
    assert rows == {"reddit": [2, 1, 1], "youtube": [1, 0, 0]}
    assert S.heard_section({"e": {"env": {}}})[1].strip().startswith("no answers yet")


def test_the_summary_has_ripples_links_and_the_small_rooms():
    """Review 2026-12-23 (C5): the report counts Ripple's links (env.ripple links_*) and the small rooms the robovac
    reads as it cleans (robot_dwell:room_read, room_short); the summary had no line for either."""
    import importlib.util
    from custom_components.padspan_ha import ripple
    script = Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    assert S._RIPPLE_LINKS == ripple.LINK_KEYS
    assert set(S._SMALL_ROOMS) <= T.ROBOT_DWELL_EVENTS
    latest = {
        "a": {"features": {"ripple_links": True}, "env": {"ripple": {"rooms": 2, "links_pairs": 3, "links_drawn": 2,
                                                                   "links_near": 1}}},
        "b": {"env": {"ripple": {"rooms": 1, "links_pairs": 1, "links_unplaced": 1}}},
        "c": {"env": {"ripple": {"rooms": 4}}},           # Ripple there, not read
        "d": {"env": {}},
    }
    out = S.ripple_links_section(latest)
    assert out[0].startswith("Ripple's radio links: 3 installs with Ripple, 2 reading it, the line ticked in 1")
    rows = {ln.split()[0]: int(ln.split()[1]) for ln in out[1:]}
    assert rows == {"pairs": 4, "drawn": 2, "near": 1, "unplaced": 1, "floors": 0, "together": 0}
    assert S.ripple_links_section({"d": {"env": {}}})[-1].strip() == "none reported"
    out = S.small_rooms_section([{"install_id": "a", "usage": {"robot_dwell:room_read": 3, "robot_dwell:room_short": 1}},
                                 {"install_id": "b", "usage": {"robot_dwell:room_read": 2}}])
    assert out[0].startswith("Small rooms read as the robovac cleans")
    assert any("room_read" in x and " 5 " in x and "2 installs" in x for x in out)
    assert any("room_short" in x and " 1 " in x and "1 installs" in x for x in out)
    assert S.small_rooms_section([])[-1].strip() == "none reported"
    out = S.clean_no_backup_section([{"install_id": "a", "usage": {"robot_dwell:take_back_not_backed_up": 2}},
                                     {"install_id": "b", "usage": {"robot_dwell:take_back_not_backed_up": 1,
                                                                   "robot_dwell:points_not_backed_up": 4}}])
    assert out[0].startswith("Robovac clean: a backup that could not be made")
    assert any("take_back_not_backed_up" in x and " 3 " in x and "2 installs" in x for x in out)
    assert any("points_not_backed_up" in x and " 4 " in x and "1 installs" in x for x in out)
    assert S.clean_no_backup_section([])[-1].strip() == "none reported"
    assert set(S._CLEAN_NO_BACKUP) <= T.ROBOT_DWELL_EVENTS


def test_the_days_counts_survive_a_restart_and_only_closed_names_come_back():
    """0.38.177: counters live on disk too. What the last run saved is added
    back at start; a name no longer on the list, or a non-count, is dropped."""
    saved = {"counters": {"calibration_cleared_all": 1, "tab:maps": 3, "jordan_s_office": 5,
                          "calibration_point_added": True, "follow_alert_sent": -2}}
    out = T.merge_saved_counters({"tab:maps": 2}, saved)
    assert out == {"tab:maps": 5, "calibration_cleared_all": 1}
    assert T.merge_saved_counters({"a": 1}, None) == {"a": 1}
    assert T.merge_saved_counters({}, {"counters": "junk"}) == {}


def test_bump_saves_the_window_once_within_two_minutes_however_often_it_counts(monkeypatch):
    """Not a trailing debounce: a house counting every second still saves."""
    import sys
    h = _hass()
    store = MagicMock()
    h.data[DOMAIN][T._DATA_COUNTERS_STORE] = store
    later = []
    import types
    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_call_later = lambda _h, delay, fn: later.append((delay, fn))
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    for _ in range(50):
        assert T.bump(h, "calibration_cleared_all")
    assert len(later) == 1 and later[0][0] == T.COUNTERS_SAVE_DELAY_S
    # A callback, or Home Assistant runs it in a worker thread and the save is
    # created but refused (a real house, 2026-10-29).
    assert getattr(later[0][1], "_hass_callback", False) is True
    later[0][1]()                                    # two minutes on: saved, with all 50
    store.async_save.assert_called_once_with({"counters": {"calibration_cleared_all": 50}})
    T.bump(h, "calibration_cleared_all")
    assert len(later) == 2                           # the next count starts a new wait


def test_a_count_from_a_worker_thread_is_handed_to_the_event_loop(monkeypatch):
    """bump() from code in a worker thread schedules nothing there: the save
    is handed to Home Assistant's loop (call_soon_threadsafe) and done there."""
    import sys
    import threading
    import types
    h = _hass()
    h.data[DOMAIN][T._DATA_COUNTERS_STORE] = MagicMock()
    h.loop_thread_id = threading.get_ident()            # this thread is "the loop"
    handed, later = [], []
    h.loop.call_soon_threadsafe = lambda fn, *a: handed.append((fn, a))
    ev = types.ModuleType("homeassistant.helpers.event")
    ev.async_call_later = lambda _h, delay, fn: later.append(fn)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    t = threading.Thread(target=lambda: T.bump(h, "calibration_cleared_all"))
    t.start()
    t.join()
    assert later == [] and len(handed) == 1 and handed[0][0] is T._persist_counters
    handed[0][0](*handed[0][1])                         # on the loop: the wait starts there
    assert len(later) == 1 and later[0]._hass_callback is True
    # On the loop itself, nothing is handed over.
    T.bump(h, "calibration_cleared_all")
    assert len(handed) == 1


def test_calibration_points_that_vanish_without_a_clear_are_flagged_once():
    h = _hass()
    st = h.data[DOMAIN][DATA_SETTINGS]
    cal = MagicMock()
    cal.data = {"points": [], "model": {}}
    cal.list_points.return_value = []
    h.data[DOMAIN]["calibration"] = cal
    st.data["calibration_points_seen"] = 38
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["health"].get("calibration_points_vanished") is True
    st.data["calibration_points_seen"] = 0          # cleared on purpose, or already reported
    assert "calibration_points_vanished" not in T.build_payload(h)["health"]


def test_fewer_maps_than_the_last_report_without_a_delete_is_flagged():
    from types import SimpleNamespace
    from custom_components.padspan_ha.const import DATA_MAPS
    from custom_components.padspan_ha import ws_maps as WM
    h = _hass()
    st = h.data[DOMAIN][DATA_SETTINGS]
    ms = SimpleNamespace(data={"maps": [{"id": "a"}, {"id": "b"}]})
    h.data[DOMAIN][DATA_MAPS] = ms
    st.data["maps_seen"] = 3
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["health"].get("maps_vanished") is True
    WM._note_map_deleted(h, ms, migrated=False)           # a delete on purpose moves the marker
    assert st.data["maps_seen"] == 2
    assert "maps_vanished" not in T.build_payload(h)["health"]


def test_presence_cfg_only_off_the_defaults():
    """0.38.182: env.presence_cfg says which installs run room timing off the
    default (a delay of 0 now means 0; installs from before 0.21 may still
    poll at 10 s) and which have a Home Assistant floor the outdoor rules now
    count as outside. Nothing is sent from an install on the defaults."""
    assert T.presence_cfg_words({"presence_poll_interval_s": 5}) == {}
    assert T.presence_cfg_words({"presence_poll_interval_s": 5, "room_change_delay_s": 40}) == {}
    # The old default, kept by a person who saved it (November 2026: 20 s -> 40 s).
    assert T.presence_cfg_words({"room_change_delay_s": 20}) == {"delay": "20"}
    assert T.presence_cfg_words({"room_change_delay_s": 30}) == {"delay": "21_60"}
    assert T.presence_cfg_words({"presence_poll_interval_s": 10, "room_change_delay_s": 0}) == {"poll": "10", "delay": "0"}
    assert T.presence_cfg_words({"presence_poll_interval_s": 3, "room_change_delay_s": 90}) == {"poll": "1_4", "delay": "gt60"}
    assert T.presence_cfg_words({}, ["ground", "__outside__"]) == {}
    assert T.presence_cfg_words({}, ["ground", "outside"]) == {"outdoor": "ha"}
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["room_change_delay_s"] = 0
    payload = T.build_payload(h)
    T.assert_shareable(payload)
    assert payload["env"]["presence_cfg"] == {"delay": "0"}
    payload["env"]["presence_cfg"] = {"delay": "0.0"}
    with pytest.raises(ValueError):
        T.assert_shareable(payload)


# ── the Atlas's controls, by what a press changes (2026-12-25, the UI review's cause 7) ─────────────────────────────
_PANEL_JS = ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "lights_panel.js"


def _panel_controls() -> list[str]:
    """lights_panel.js ATLAS_CONTROLS, read off the source in its order (each _ctlWords group expanded)."""
    src = _PANEL_JS.read_text(encoding="utf-8")
    body = src[src.index("export const ATLAS_CONTROLS = [") + len("export const ATLAS_CONTROLS = ["):]
    body = body[:body.index("\n];")]
    out = []
    for m in re.finditer(r'\.\.\._ctlWords\("(\w+)",\s*\[([^\]]*)\]\)|"([^"]+)"', body):
        if m.group(1):
            out += [f"{m.group(1)}:{w}" for w in re.findall(r'"([^"]+)"', m.group(2))]
        else:
            out.append(m.group(3))
    return out


def _summary():
    import importlib.util
    script = ROOT / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    return S


def test_the_atlas_controls_are_one_fixed_list_in_the_panel_the_report_and_the_reader():
    """One word per thing a press changes, the same list (and order) in lights_panel.js, telemetry.py and the reader;
    every layout counts with the same words; the kinds are the class chips' own, the lines the ⋯ list's own."""
    assert tuple(_panel_controls()) == T.ATLAS_CONTROLS
    assert _summary()._ATLAS_CONTROLS == T.ATLAS_CONTROLS and _summary()._ATLAS_LAYOUTS == T.ATLAS_LAYOUTS
    assert len(set(T.ATLAS_CONTROLS)) == len(T.ATLAS_CONTROLS)
    assert T.ATLAS_CTL_EVENTS == {f"atlas_ctl:{lay}:{c}" for lay in ("classic", "rail", "homes") for c in T.ATLAS_CONTROLS}
    lm = (ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "lights_map.js").read_text(encoding="utf-8")
    classes = re.search(r"export const LIGHT_CLASSES = \[(.*?)\];", lm).group(1)
    assert tuple(re.findall(r'\["(\w+)",', classes)) == T.ATLAS_CTL_KINDS
    assert {f"line:{k}" for k in T.HOUSE3D_SHOW_ITEMS} | {"line:explode"} == {c for c in T.ATLAS_CONTROLS if c.startswith("line:")}
    assert {f"set:{s}" for s in T.ATLAS_SETS} | {"set:own"} == {c for c in T.ATLAS_CONTROLS if c.startswith("set:")}
    # Words only: nothing that could be a name, an entity id or free text.
    assert all(re.fullmatch(r"[a-z0-9_]+(:[a-z0-9_]+)?", c) for c in T.ATLAS_CONTROLS)
    assert all(len(e) <= 64 for e in T.ATLAS_CTL_EVENTS)


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_each_word_the_atlas_already_sends_stands_for_a_control_on_the_list_or_none():
    """lights_panel.js ctlOf: Live Aboard's bar and ⋯ list, the rail's drawers, the regrouped homes and sets map to a word
    of the fixed list (or to none); a press is never counted under a word the report would refuse."""
    import shutil
    import subprocess
    src = _PANEL_JS.read_text(encoding="utf-8")
    start = src.index("const _CTL_BAR = {")
    end = src.index("\n}\n", src.index("export function ctlOf(name){")) + 3
    names = sorted(T.HOUSE3D_EVENTS | T.ATLAS_RAIL_EVENTS | T.ATLAS_HOMES_EVENTS)
    script = src[start:end].replace("export function", "function") + (
        "\nconst names = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "\nprocess.stdout.write(JSON.stringify(Object.fromEntries(names.map(n => [n, ctlOf(n)]))));")
    r = subprocess.run([shutil.which("node"), "-e", script], input=json.dumps(names), capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    wrong = {n: w for n, w in got.items() if w is not None and w not in T.ATLAS_CONTROLS}
    assert not wrong, wrong
    assert got["house3d_bar:cut"] == "walls:cut" and got["house3d_bar:iso"] == "camera:tilted" and got["house3d_bar:fit"] == "zoom_fit"
    assert got["house3d_show:hide:people"] == "line:people" and got["house3d_show:reset"] == "defaults"
    assert got["atlas_rail:layers"] == "menu:filter" and got["atlas_home:layers"] == "menu:layers" and got["atlas_set:comfort"] == "set:comfort"
    assert got["atlas_filter:clear"] == "kind:all" and got["house3d_rooms:chip"] == "goto:room"
    # Counted by their own press elsewhere, never twice: the floor's name (card:floor), the regrouped Announce and How it works.
    assert got["house3d_bar:floor"] is None and got["atlas_home:announce"] is None and got["house3d_help:homes:touch"] is None
    assert got["atlas_layout:homes"] is None and got["house3d_opened"] is None


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_the_panel_gathers_presses_and_sends_one_message_and_nothing_without_the_report():
    """lights_panel.js _ctl, _ctlFlush and _atlasSend run as written: with the report off a press keeps and sends
    nothing; on, a hundred presses are one message at the minute, by the layout the page draws; a word off the list is
    dropped; an old word still goes as it went, and its press is counted by what it changes."""
    import shutil
    import subprocess
    src = _PANEL_JS.read_text(encoding="utf-8")
    lists = src[src.index("const _ctlWords ="):src.index("\n}\n", src.index("export function ctlOf(name){")) + 3]
    lists = lists.replace("export const", "const").replace("export function", "function")

    def method(name: str) -> str:
        i = src.index(f"\n  {name}(")
        return src[i:src.index("\n  }\n", i) + 4]
    script = lists + """
const timers = [], sent = [];
globalThis.setTimeout = (fn, ms) => { timers.push({ fn, ms }); return timers.length; };
globalThis.clearTimeout = () => {};
const o = { state: { _telemetryOn: false }, _hass: {}, _layoutInUse(){ return "homes"; }, _ws(m){ sent.push(m); return Promise.resolve({}); },
""" + ",".join(method(n) for n in ("_ctl", "_ctlFlush", "_atlasSend")) + """ };
const out = {};
for (let i = 0; i < 5; i++) o._ctl("zoom_in");
o._atlasSend("house3d_bar:cut");
out.off = { sent: sent.length, queued: !!o._ctlQ, timers: timers.length };
o.state._telemetryOn = true;
for (let i = 0; i < 100; i++) o._ctl(i % 2 ? "zoom_in" : "floor");
o._ctl("line:Kitchen"); o._ctl("card:light.kitchen"); o._ctl("constructor");
o._atlasSend("ctl:goto:room");
o._atlasSend("house3d_bar:cut");
out.before = { sent: sent.map(m => m.event || null), timers: timers.map(t => t.ms) };
timers[0].fn();
out.after = sent.slice(1);
process.stdout.write(JSON.stringify(out));
"""
    r = subprocess.run([shutil.which("node"), "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["off"] == {"sent": 0, "queued": False, "timers": 0}
    # Only the old word went at once (as it always did); the presses wait for the one minute timer.
    assert got["before"] == {"sent": ["house3d_bar:cut"], "timers": [60000]}
    assert got["after"] == [{"type": "padspan_ha/telemetry_event", "counts": {
        "atlas_ctl:homes:floor": 50, "atlas_ctl:homes:zoom_in": 50, "atlas_ctl:homes:goto:room": 1, "atlas_ctl:homes:walls:cut": 1}}]


def _ws_event(h, msg):
    from custom_components.padspan_ha import ws_telemetry
    sent = []
    conn = SimpleNamespace(send_result=lambda i, r: sent.append(r))
    asyncio.run(ws_telemetry.ws_telemetry_event(h, conn, {"id": 1, **msg}))
    return sent[0]


def test_a_screens_gathered_presses_count_only_names_on_the_list_and_only_with_the_report_on():
    """The server end of the batch (ws_telemetry.count_batch): each name on ATLAS_CTL_EVENTS adds its presses (capped);
    a made-up name, a value outside the lists, an unknown layout, a name, an entity id, a bool or a negative count is
    dropped; with the report off nothing at all is kept. The report then carries the words and passes its checks."""
    made_up = {"atlas_ctl:homes:kitchen": 2, f"atlas_ctl:homes:line:{_ROOM}": 1, "atlas_ctl:wall:zoom_in": 1,
               f"atlas_ctl:rail:card:{_LIGHT}": 1, "atlas_ctl:homes:kind:anything": 1, "zoom_in": 1,
               "atlas_ctl:classic:set:Movie night": 1}
    # A word the report takes one at a time is not taken in a batch: the batch carries the Atlas's presses only.
    single = {"house3d_bar:cut": 1}
    h = _hass()
    h.data[DOMAIN]["telemetry_counters"] = {}
    assert _ws_event(h, {"counts": {**made_up, **single}}) == {"counted": False}
    assert h.data[DOMAIN]["telemetry_counters"] == {}
    good = {"atlas_ctl:homes:zoom_in": 3, "atlas_ctl:rail:line:people": 1, "atlas_ctl:classic:walls:glass": 10 ** 6,
            "atlas_ctl:homes:floor": True, "atlas_ctl:homes:flat": -2, "atlas_ctl:homes:3d": 1.5}
    assert _ws_event(h, {"counts": {**good, **made_up, **single}}) == {"counted": True}
    assert h.data[DOMAIN]["telemetry_counters"] == {"atlas_ctl:homes:zoom_in": 3, "atlas_ctl:rail:line:people": 1,
                                                    "atlas_ctl:classic:walls:glass": T.ATLAS_CTL_N_MAX}
    for name in made_up:
        assert not T.event_allowed(name), name
    payload = T.build_payload(h, consume=False)
    T.assert_shareable(payload)
    assert payload["usage"]["atlas_ctl:homes:zoom_in"] == 3 and not any(k in payload["usage"] for k in made_up)
    # The report off: the same message keeps nothing.
    off = _hass()
    off.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    off.data[DOMAIN]["telemetry_counters"] = {}
    assert _ws_event(off, {"counts": good}) == {"counted": False}
    assert off.data[DOMAIN]["telemetry_counters"] == {}
    # A single event is as it was.
    assert _ws_event(h, {"event": "atlas_rail:layers"}) == {"counted": True}
    assert _ws_event(h, {"event": "atlas_ctl:homes:made_up"}) == {"counted": False}


def test_the_reader_sets_the_three_layouts_side_by_side_and_says_what_nobody_pressed():
    S = _summary()
    reports = [
        {"install_id": "a", "version": "0.38.376", "usage": {"atlas_layout:homes": 4, "atlas_ctl:homes:zoom_in": 6, "atlas_ctl:homes:set:comfort": 2,
                                      "atlas_ctl:homes:card:light": 3}},
        {"install_id": "b", "version": "0.38.380", "usage": {"atlas_layout:rail": 9, "atlas_layout:classic": 1, "atlas_ctl:rail:zoom_in": 2,
                                      "atlas_ctl:rail:menu:filter": 5, "atlas_ctl:classic:zoom_in": 1,
                                      "atlas_ctl:rail:not_a_control": 7, "atlas_ctl:wall:zoom_in": 7}},
        {"install_id": "c", "version": "0.39.0", "usage": {"atlas_ctl:homes:zoom_in": 1}},
        # A version that cannot carry the presses: its page loads would make the regrouped column's rate read low.
        {"install_id": "d", "version": "0.38.375", "usage": {"atlas_layout:homes": 50}},
        {"install_id": "e", "usage": {"atlas_layout:homes": 50, "atlas_ctl:homes:zoom_in": 50}},
    ]
    out = S.atlas_controls_section(reports)
    assert out[0] == "Atlas controls, by what they change (presses; installs), per layout"
    assert out[1].split() == ["control", "classic", "rail", "homes"]
    rows = {ln[:26].strip(): ln[26:].split("  ") for ln in out[2:] if ln.startswith("  ") and not ln.startswith("   ")}
    cells = {k: [c.strip() for c in v if c.strip()] for k, v in rows.items()}
    assert cells["(page loads)"] == ["1; 1", "9; 1", "4; 1"]
    assert cells["zoom_in"] == ["1; 1", "2; 1", "7; 2"]
    assert cells["menu:filter"] == ["-", "5; 1", "-"] and cells["set:comfort"] == ["-", "-", "2; 1"]
    assert "not_a_control" not in "\n".join(out)
    i = out.index(f"Atlas controls never pressed in any install ({len(T.ATLAS_CONTROLS) - 4} of {len(T.ATLAS_CONTROLS)}; "
                  "3 install(s) reported any)")
    never = " ".join(out[i + 1:]).split()
    assert "zoom_out" in never and "line:people" in never and "zoom_in" not in never and "card:light" not in never
    assert len(never) == len(T.ATLAS_CONTROLS) - 4
    assert S.atlas_controls_section([])[-1].strip() == "none reported"
    # The owner's own house left out (--exclude-install-id).
    ex = S.atlas_controls_section(reports, {"a", "c"})
    zoom = next(ln for ln in ex if ln.startswith("  zoom_in "))
    assert [c.strip() for c in zoom[26:].split("  ") if c.strip()] == ["1; 1", "2; 1", "-"], zoom
    assert next(ln for ln in ex if ln.startswith("  (page loads)")).split()[-1] == "-"
