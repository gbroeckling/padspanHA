# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security: one switch, off by default, admin-only.

Off, every command behaves exactly as it did before the switch existed. On,
a command that changes the home's shared setup or state answers a non-admin
with a polite refusal; reading, everyday use (lights, the emergency test,
Follow's Test button) and a person's own view settings stay open. The radio
Assign button (Overview -> Bluetooth radios) is open to everyone either way:
the owner's standing rule.

Every padspan_ha/* command is classified below, so a new one cannot ship
without someone deciding which side of the switch it is on.
"""

from __future__ import annotations

import ast
import asyncio
import importlib
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests.test_telemetry import _hass

_CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"

# Shared setup or state: refused to a non-admin while the switch is on.
GATED = {
    "websocket": "model_update room_height_set lost_and_found_forget suspend_databases unsuspend_databases logs_get",
    "ws_adaptive": "adaptive_reset",
    "ws_calibration": "calibration_room_walk_preview calibration_save_point calibration_delete_point calibration_compute_model "
                      "calibration_retrain_rf calibration_swap_radio calibration_relearn_radio calibration_move_points "
                      "calibration_remove_checks calibration_change_undo "
                      "calibration_room_walk_save calibration_room_walk_remove calibration_unpinned_auto_remove",
    "ws_companion": "companion_follow companion_unfollow",
    "ws_devices": "device_registry_migrate device_registry_merge device_registry_label_set "
                  "device_registry_add_identity device_registry_delete",
    "ws_fabric": "fabric_scanner_remove fabric_light_position_set fabric_light_height_set fabric_light_remove "
                 "fabric_beacon_position_set fabric_beacon_height_set fabric_beacon_remove fabric_room_add "
                 "fabric_room_remove fabric_sync_mode_set fabric_scanner_position_set fabric_scanners_place fabric_scanner_z_set "
                 "fabric_floor_elevations_set fabric_correct_room fabric_rooms_merge fabric_rooms_reconcile fabric_rf_barrier_set "
                 "fabric_rf_barrier_remove fabric_rf_barrier_rails_stamp fabric_open_edges_apply fabric_resync",
    "ws_follow": "follow_alert_save follow_alert_delete follow_alert_alarms_remove room_tag_purge_missing",
    "ws_guests": "guests_get",      # guest tags (0.38.178): names of guests; the rest is admin only
    "ws_house3d": "house3d_edit",
    "ws_house3d_library": "house3d_library_report house3d_library_share house3d_terms_accept",
    "ws_house3d_photo": "house3d_from_photo",
    "robot_floors": "house3d_robot_floors",   # the robot's floor photos sent to the house's AI Task, as a photo is
    "room_connections": "room_connections_set",   # the rooms' connections the room vote reads (room_graph.py)
    "ws_house3d_stairs": "house3d_stairs_plans house3d_stairs_read",
    "ws_maps": "maps_update",
    # Follow's Test of an alert's places: a member's alert form is read only and shows no place (the owner's choice,
    # 2026-12-28), as its save is refused to them.
    "ws_notify": "notify_test",
    "ws_objects": "object_label_set object_label_delete findmy_unlink label_link_answer label_link_undo label_link_hint_off objects_clear_history",
    "ws_occupancy": "occupancy_train occupancy_scale_clear",
    "ws_radios": "scanner_offset_set radio_lost_set radio_disabled_set",
    # One Whole house preset or look saved or deleted by name (the preset bars): as settings_set gates those keys.
    "ws_settings": "preset_save preset_delete",
    "zigbee_twins": "zigbee_twin_use",   # moves a duplicate copy's placements, links and settings to the kept one
}
# settings_set is gated per key (every key but _EVERYONE_KEYS), tested below.
PER_KEY = {"settings_set"}
# Reads: never gated.
READ = set("""
status version model_get movement_history_get lost_and_found_get traceback_get traceback_objects insights_get
vacation_log_get vacation_preview vacation_lights tags_status wled_exact_list wled_look_get adaptive_status_get adaptive_fingerprints_get
bright_import_status calibration_health_check calibration_get calibration_beacon_profiles companion_discover my_apple_devices
device_how_known
device_registry_list auto_diagnostics positioning_diag propagation_health system_critics ha_entities_audit
fabric_truth_candidates fabric_health room_tags follow_alert_get forensics_stats house3d_get
house3d_import_preview house3d_library_search house3d_library_get private_ble_status
maps_list maps_image_urls notify_services_list object_label_list occupancy_estimate
radio_audit settings_get subzones_list telemetry_preview live_snapshot objects_held adverts_held motion_reconnects sensor_reports house_rev emergency_status
wled_devices wled_get wled_state wled_backups wled_teams_get power_teams_get
setup_tips rooms_overlap setup_phones room_connections_get lights_follow_get energy_get robot_vacuum_atlas robot_fleet tell_status
guests_here ripple_links parked_things
""".split())
# guests_here (the Atlas's visitors list) never refuses, so a screen polling it shows no "admin only" message: with
# Enhanced security on, a caller who is not an admin gets nobody (test_guests_here_names_only_an_admin_when_on).
# Everyday use, open to everyone as Home Assistant's own controls are.
EVERYDAY = {"emergency_test", "emergency_force_off", "emergency_member", "flood_reset", "wled_power",
            "wled_identify", "wled_live", "telemetry_event",
            "power_team_sleep",  # a team's "Sleep in 30 min": a light switched, as its light's own controls are
            "radio_area_set",    # the owner's standing rule: Assign stays open to non-admins
            # An open page listing itself (screens.py, off by default): a wall tablet is often a
            # non-admin user. It changes only its own entry; listing and commanding screens is admin.
            "screens_join", "screens_update",
            # The Atlas's robot card (ws_robot_atlas.py): a preset started (after the screen's confirm), Pause or Dock,
            # as Home Assistant's own vacuum controls are; the presets themselves are an administrator's.
            "robot_vacuum_clean",
            # Tell a person (tell.py, off by default): a message to someone in the house or announced in a room, and taking one's own back,
            # as a household member uses the map (the owner's open choice: any signed-in user, tell.SEND_NEEDS_ADMIN).
            # Its switch and its settings are an administrator's.
            "tell_send", "tell_room", "tell_cancel"}


def _commands() -> dict[str, tuple[str, bool, bool]]:
    """command -> (module, require_admin, admin_if_enhanced_security), from the source.
    Every function is read, not only a module's own: power_team.py declares its
    two commands inside one, and reading the top level alone never saw them."""
    out = {}
    for f in sorted(_CC.glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            src = [ast.unparse(d) for d in node.decorator_list]
            m = next((re.search(r"'padspan_ha/([a-z0-9_]+)'", s) for s in src if "websocket_command" in s), None)
            if m:
                out[m.group(1)] = (f.stem, any("require_admin" in s for s in src),
                                   any(s == "admin_if_enhanced_security" for s in src))
    return out


def _gated() -> dict[str, str]:
    return {c: mod for mod, names in GATED.items() for c in names.split()}


def test_every_command_is_on_one_side_of_the_switch():
    cmds = _commands()
    assert len(cmds) > 150, "the scan found too few commands to mean anything"
    gated = _gated()
    open_ = {c for c, (_m, adm, _g) in cmds.items() if not adm}
    sides = [set(gated), PER_KEY, READ, EVERYDAY]
    assert sum(len(s) for s in sides) == len(set().union(*sides)), "a command is listed twice"
    unclassified = sorted(open_ - set().union(*sides))
    assert not unclassified, f"commands any user can call, not yet classified here: {unclassified}"


def test_exactly_the_shared_setup_commands_carry_the_switch():
    cmds = _commands()
    for c, mod in _gated().items():
        assert c in cmds and cmds[c][0] == mod, f"{c} is not in {mod}.py"
        assert cmds[c][2], f"{c} changes shared setup but is not behind Enhanced security"
    for c, (_m, _adm, g) in cmds.items():
        if g:
            assert c in _gated(), f"{c} carries the switch but is not listed as gated"


def test_require_admin_sits_above_async_response_on_every_command():
    """Home Assistant's require_admin calls the handler without awaiting it: under async_response it got a
    coroutine back and async_response awaited None, so every administrator had an error and the body never ran
    (occupancy_scale_clear, 53285657a). The suite stubs both decorators, so the source is the only guard here."""
    both, wrong = 0, []
    for f in sorted(_CC.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            decs = [ast.unparse(d) for d in node.decorator_list]
            if "websocket_api.require_admin" in decs and "websocket_api.async_response" in decs:
                both += 1
                if decs.index("websocket_api.require_admin") > decs.index("websocket_api.async_response"):
                    wrong.append(f"{f.stem}.{node.name}")
    assert both > 200, "the scan found too few admin commands to mean anything"
    assert not wrong, f"require_admin under async_response: {wrong}"


def test_the_radio_area_assign_stays_open_with_the_switch_on():
    assert _commands()["radio_area_set"][1:] == (False, False)


# ── the helper ───────────────────────────────────────────────────────────────

def _house(on):
    h = _hass()
    if on is not None:
        h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] = on
    return h


def _conn(admin):
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin)
    return conn


def _run(coro):
    return asyncio.run(coro)


def test_it_is_off_by_default():
    assert DEFAULT_SETTINGS["enhanced_security"] is False
    assert C.enhanced_security_on(_house(None)) is False


@pytest.mark.parametrize("on,admin,goes", [(False, False, True), (False, True, True),
                                           (True, True, True), (True, False, False)])
def test_the_helper(on, admin, goes):
    conn = _conn(admin)
    assert C.require_admin_if_enhanced(_house(on), conn, {"id": 7}) is goes
    if goes:
        conn.send_error.assert_not_called()
    else:
        conn.send_error.assert_called_once_with(
            7, "admin_only", "Only an admin can change this while Enhanced security is on")


def test_a_house_with_no_settings_yet_is_off():
    assert C.enhanced_security_on(MagicMock()) is False


@pytest.mark.parametrize("cmd", sorted(_gated()))
def test_a_gated_command_refuses_a_non_admin_when_on(cmd):
    mod = importlib.import_module(f"custom_components.padspan_ha.{_gated()[cmd]}")
    handler = getattr(mod, f"ws_{cmd}")
    assert getattr(handler, "enhanced_security_gated", False) and handler.__wrapped__ is not None
    conn = _conn(False)
    _run(handler(_house(True), conn, {"id": 1}))
    assert conn.send_error.call_args.args[1] == "admin_only"
    conn.send_result.assert_not_called()
    # The same wrapper, off or for an admin: the command itself runs, untouched.
    inner = AsyncMock()
    gated = C.admin_if_enhanced_security(inner)
    for on, admin in ((False, False), (None, False), (True, True)):
        inner.reset_mock()
        c, h = _conn(admin), _house(on)
        _run(gated(h, c, {"id": 2, "x": 1}))
        inner.assert_awaited_once_with(h, c, {"id": 2, "x": 1})
        c.send_error.assert_not_called()


def test_off_a_non_admin_still_suspends_learning_as_before():
    from custom_components.padspan_ha import websocket as W
    for on in (None, False):
        h, conn = _house(on), _conn(False)
        coord = MagicMock()
        h.data[DOMAIN]["presence_coordinator"] = coord
        _run(W.ws_suspend_databases(h, conn, {"id": 1, "minutes": 30}))
        coord.suspend_databases.assert_called_once_with(30)
        assert conn.send_result.call_args.args[1] == {"ok": True, "minutes": 30, "suspended": True}


def test_on_a_non_admin_cannot_suspend_learning_and_nothing_happens():
    from custom_components.padspan_ha import websocket as W
    h, conn = _house(True), _conn(False)
    coord = MagicMock()
    h.data[DOMAIN]["presence_coordinator"] = coord
    _run(W.ws_suspend_databases(h, conn, {"id": 1, "minutes": 30}))
    coord.suspend_databases.assert_not_called()


# ── settings_set ─────────────────────────────────────────────────────────────

def _set(on, admin, **keys):
    h, conn = _house(on), _conn(admin)
    _run(WS.ws_settings_set(h, conn, {"id": 1, **keys}))
    return h.data[DOMAIN][DATA_SETTINGS].data, conn


@pytest.mark.parametrize("key,value", [("update_check_enabled", False),
                                       ("room_change_delay_s", 12.0), ("data_mode", "sample")])
def test_settings_off_a_non_admin_saves_as_before(key, value):
    data, conn = _set(False, False, **{key: value})
    conn.send_error.assert_not_called()
    assert data[key] == value


@pytest.mark.parametrize("key,value", [("update_check_enabled", False), ("room_change_delay_s", 12.0)])
def test_settings_on_a_non_admin_cannot_change_the_homes_setup(key, value):
    data, conn = _set(True, False, **{key: value})
    assert conn.send_error.call_args.args[1] == "admin_only"
    assert data.get(key) != value


def test_settings_on_a_mixed_message_from_a_non_admin_changes_nothing():
    data, conn = _set(True, False, light_theme=True, update_check_enabled=False)
    assert conn.send_error.call_args.args[1] == "admin_only"
    assert "light_theme" not in data and data.get("update_check_enabled") is not False


@pytest.mark.parametrize("key,value", [("light_theme", True), ("whatsnew_seen_version", "0.38.164"),
                                       ("followed_addrs", ["AA:BB:CC:DD:EE:FF"]), ("overview_iso_zoom", 1.5)])
def test_settings_on_a_persons_own_view_stays_theirs(key, value):
    if key == "followed_addrs":
        # With the switch on, this person's screen has the device's stand-in, never its address
        # (ws_common.trim_if_enhanced_security; tests/test_enhanced_security_trim.py): that is what it sends.
        h, conn = _house(True), _conn(False)
        sent = [_run(C.trimmed_for(h, conn, a)) for a in value]
        _run(WS.ws_settings_set(h, conn, {"id": 1, key: sent}))
        conn.send_error.assert_not_called()
        assert h.data[DOMAIN][DATA_SETTINGS].data[key] == value
        return
    data, conn = _set(True, False, **{key: value})
    conn.send_error.assert_not_called()
    assert data[key] == value


def test_settings_on_an_admin_changes_anything():
    data, conn = _set(True, True, room_change_delay_s=12.0, update_check_enabled=False)
    conn.send_error.assert_not_called()
    assert data["room_change_delay_s"] == 12.0 and data["update_check_enabled"] is False


@pytest.mark.parametrize("on", [None, False, True])
def test_only_an_admin_turns_the_switch_on_or_off(on):
    want = not on
    data, conn = _set(on, False, enhanced_security=want)
    assert conn.send_error.call_args.args[1] == "unauthorized"
    assert data.get("enhanced_security") is on
    data, conn = _set(on, True, enhanced_security=want)
    conn.send_error.assert_not_called()
    assert data["enhanced_security"] is want


def test_the_switch_is_reported_only_when_on():
    from custom_components.padspan_ha import telemetry as T
    assert T._FEATURE_ON_ONLY["enhanced_security"] == "enhanced_security"


# ── the panel ────────────────────────────────────────────────────────────────

_WWW = _CC / "www" / "padspan-ha"


def test_the_panel_shows_the_refusal_politely_and_keeps_it_up():
    src = (_WWW / "panel.js").read_text(encoding="utf-8")
    body = src[src.index("  async _callWS(payload){"):src.index("  // Fetch settings and store quietly")]
    assert 'err.code === "admin_only"' in body and "throw err;" in body, "the error must still reach the view"
    assert "this._adminOnlyToastUntil" in src[src.index("  _toast(msg, isErr=false){"):]


def test_the_settings_card_is_there_and_only_an_admin_can_press_it():
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    card = src[src.index("// ── Enhanced security"):src.index("// ── Help improve PadSpan")]
    assert 'el("div", { class: "h2" }, t("Enhanced security"))' in card
    assert "settings.enhanced_security === true" in card, "off unless it is really on"
    assert "if (!secAdmin) { secBtn.disabled = true;" in card
    assert "settingsSet({ enhanced_security: !secOn })" in card
    assert "More protections will be added here over time." in card
    assert "can still view and use PadSpan" in card


# ── the sidebar Atlas page (lights_panel.js) ─────────────────────────────────

def _atlas_methods() -> str:
    src = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    start = src.index("  _ws(msg){")
    end = src.index("\n  }\n", src.index("  _toast(msg, isError=false, durationMs=null){")) + 4
    return src[start:end]


def test_every_atlas_command_goes_through_the_one_wrapper():
    src = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    # Only _ws itself and three reads (never refused) call hass.callWS directly.
    assert src.count("this._hass.callWS(") == 4
    # (The live snapshot's read sends slim:true with Optimize for scale on, 0.38.178.)
    for read in ('return this._hass.callWS(msg).then(r=>{ const snap', "(msg)=>this._hass.callWS(msg) }",
                 'this._hass.callWS({ type:"padspan_ha/house3d_get" })'):
        assert read in src
    assert "return Promise.resolve(this._hass.callWS(msg)).catch(" in _atlas_methods()


_ATLAS_JS = r"""
const shown = [];
globalThis.document = { body: { appendChild(t){ shown.push([t.textContent, t.style.cssText.includes("127,29,29")]); } },
  createElement(){ return { style: {}, remove(){} }; } };
globalThis.setTimeout = () => 0;
class P { %s }
const run = async (reply) => {
  shown.length = 0;
  const p = new P();
  p._hass = { callWS: async () => { if (reply instanceof Error) throw reply; return reply; } };
  let out, err = null;
  try { out = await p._ws({ type: "padspan_ha/settings_set", vacation_mode_enabled: true }); } catch (e) { err = e; }
  p._toast("Could not disable Vacation Mode: x", true);
  return { out: out ?? null, rethrown: err === reply, shown: shown.slice() };
};
const e = (code, message) => Object.assign(new Error(message), { code });
console.log(JSON.stringify({
  refused: await run(e("admin_only", "Only an admin can change this while Enhanced security is on")),
  other:   await run(e("unknown_error", "boom")),
  ok:      await run({ ok: true }),
}));
"""


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node is not installed")
def test_the_atlas_page_says_a_change_needs_an_admin_and_nothing_else_changes():
    import json, shutil, subprocess
    res = subprocess.run([shutil.which("node"), "--input-type=module", "-e", _ATLAS_JS % _atlas_methods()],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr
    r = json.loads(res.stdout.strip().splitlines()[-1])
    # Refused while Enhanced security is on: the polite message, not red, and
    # the caller's own error toast right after it does not cover it.
    assert r["refused"]["rethrown"] is True
    assert r["refused"]["shown"] == [["Only an admin can change this while Enhanced security is on", False]]
    # Setting off (the server never answers admin_only): exactly as before,
    # the error reaches the caller and its own toast shows.
    assert r["other"]["rethrown"] is True
    assert r["other"]["shown"] == [["Could not disable Vacation Mode: x", True]]
    assert r["ok"]["out"] == {"ok": True} and r["ok"]["shown"] == [["Could not disable Vacation Mode: x", True]]


def test_the_card_does_not_promise_whole_home_display_settings():
    # Quiet mode and the Atlas's home-wide display settings change every
    # screen, so they stay an admin's while the switch is on; the card says so.
    for k in ("quiet_mode", "overview_atlas", "atlas_layout_v2", "lights_showcase_theme"):
        assert k not in WS._EVERYONE_KEYS, k
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    card = src[src.index("// ── Enhanced security"):src.index("// ── Help improve PadSpan")]
    assert "their own view and theme choices" not in card
    assert "the choices kept in their own browser" in card and "Display settings that change every screen" in card


# 0.38.165's positioning choices change how every device is placed, so they
# are the home's setup: an admin's while the switch is on.
_POSITIONING_CHOICES = ("positioning_pick_better", "positioning_unsure", "positioning_sensor_fusion",
                        "positioning_room_floor", "positioning_stay_put", "positioning_floor_choice",
                        "positioning_signal_map", "positioning_floor_loss", "positioning_heights", "positioning_stairs",
                        "positioning_room_connections", "closed_doors_are_walls",
                        "positioning_parked_outside", "positioning_held_readings")


@pytest.mark.parametrize("key", _POSITIONING_CHOICES)
def test_positioning_choices_are_the_homes_setup(key):
    assert key not in WS._EVERYONE_KEYS
    data, conn = _set(True, False, **{key: True})
    assert conn.send_error.call_args.args[1] == "admin_only"
    assert data.get(key) is not True
    data, conn = _set(False, False, **{key: True})
    conn.send_error.assert_not_called()
    assert data[key] is True


# ── a new install starts with it off (owner, 2026-12-22; on from 2026-11-19) ───

def _load(first_run: bool, stored):
    """SettingsStore.async_load over a fake disk: (settings after the load, what was saved)."""
    import asyncio
    from types import SimpleNamespace

    from custom_components.padspan_ha.settings_store import SettingsStore

    saved = {}

    class _Disk:
        async def async_load(self):
            return stored

        async def async_save(self, data):
            saved.clear()
            saved.update(data)

    store = SettingsStore.__new__(SettingsStore)
    store.store = _Disk()
    store.hass = SimpleNamespace(data={}, config=SimpleNamespace(path=lambda *a: "."))
    store.data = {}

    async def _first():
        return first_run

    store._first_run = _first
    asyncio.new_event_loop().run_until_complete(store.async_load())
    return store.data, saved


def test_a_brand_new_install_starts_with_enhanced_security_off():
    data, saved = _load(True, None)
    assert data["enhanced_security"] is False and saved["enhanced_security"] is False
    # The rest of a first run is as it was: the iPhone guide on, its first steps measured.
    assert data["iphone_irk_guide"] is True and "setup_ts" in data["onboarding"]


def test_a_home_already_set_up_keeps_the_switch_as_it_has_it():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

    assert DEFAULT_SETTINGS["enhanced_security"] is False, "the default for a home that never chose stays off"
    # settings on disk without the key (an older version), with it off, with it on
    assert _load(False, {"quiet_mode": True})[0]["enhanced_security"] is False
    assert _load(False, {"enhanced_security": False})[0]["enhanced_security"] is False
    assert _load(False, {"enhanced_security": True})[0]["enhanced_security"] is True
    # no settings file but other PadSpan files in .storage (not a first run): unsure is an existing home
    assert _load(False, None)[0]["enhanced_security"] is False
    # and a settings file on a first-run-looking disk is still an existing home
    assert _load(True, {"enhanced_security": False})[0]["enhanced_security"] is False


def test_the_docs_and_the_switch_say_when_it_is_on():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    js = (root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "settings.js").read_text(encoding="utf-8")
    # The card, exactly: a new install starts off, what it does to the entities, and that a home with it on and no
    # choice on record is asked first.
    assert ("Off for a new install. On, PadSpan's entities stop showing addresses, IDs and signal readings and the "
            "distance sensors for each receiver become unavailable, so automations or dashboards that use them stop "
            "working until it is off. A home that has it on without anyone choosing it is asked first, on the "
            "Overview, and nothing is hidden before that.") in js
    assert "On for a new install" not in js
    for name, want in (("README.md", "off until an administrator turns it on, a new install too"),
                       ("docs/GETTING_STARTED.md", "It is off until an administrator turns it on, a new install too.")):
        p = root / name
        if p.exists() and not p.read_text(encoding="utf-8").startswith("# PadSpan Bright"):          # the Bright derivation carries neither
            assert want in p.read_text(encoding="utf-8"), name


# ── on with no choice on record: asked once, and every change recorded (the owner, 2026-12-22) ───────────────────
# PadSpan 0.38.270 to 0.38.367 turned the switch on at a new install's first run and recorded nothing, and before
# 0.38.371 it hid nothing in the entities. A home that has it on with no change of it recorded is asked once, whenever
# it was set up (one rule, settings_store.security_choice_recorded); every change from now on is noted.

def _setup_at(ts, **more):
    return {"enhanced_security": True, "onboarding": {"setup_ts": ts}, **more}


def test_the_question_is_due_in_every_home_that_has_it_on_with_no_choice_on_record():
    import datetime as dt
    day = lambda iso: dt.datetime.fromisoformat(iso + "T12:00:00+00:00").timestamp()   # noqa: E731
    for stored in (_setup_at(day("2026-12-01")),        # a first run of stable 0.38.303
                   _setup_at(day("2026-12-23")),        # a first run of stable 0.38.360, after 0.38.368 was out
                   _setup_at(day("2026-12-25")),
                   _setup_at(day("2026-11-15")),        # before 0.38.270: the owner pressed it on under 0.38.360
                   {"enhanced_security": True},         # set up before setup_ts existed (0.38.165)
                   _setup_at(True)):
        assert _load(False, stored)[0]["enhanced_security_ask"] == "due", stored
    inside = day("2026-12-01")
    for stored in ({**_setup_at(inside), "enhanced_security": False},   # off
                   {"quiet_mode": True},                                 # never set
                   _setup_at(inside, enhanced_security_presses=[{"at": inside, "on": True, "by": "settings"}]),
                   _setup_at(inside, enhanced_security_ask="kept"),     # answered already
                   _setup_at(inside, enhanced_security_ask="off",       # answered off, then pressed on
                             enhanced_security_presses=[{"at": inside, "on": False, "by": "card"},
                                                        {"at": inside + 9, "on": True, "by": "settings"}])):
        assert _load(False, stored)[0]["enhanced_security_ask"] != "due", stored


def test_one_rule_says_whether_the_choice_is_on_record():
    from custom_components.padspan_ha import settings_store as S
    assert not hasattr(S, "SECURITY_SET_AT_SETUP"), "no window of dates: one rule for every home"
    rec = S.security_choice_recorded
    assert rec({"enhanced_security_presses": [{"at": 1, "on": True, "by": "settings"}]}) is True
    assert rec({"enhanced_security_ask": "kept"}) is True
    for data in ({}, None, {"enhanced_security": True}, {"enhanced_security_ask": "due"},
                 {"enhanced_security_presses": []}):
        assert rec(data) is False, data


def test_a_new_install_is_never_asked():
    data, _saved = _load(True, None)
    assert data["enhanced_security"] is False and data["enhanced_security_ask"] == "" and \
        data["enhanced_security_presses"] == []


def _due_house(on=True):
    h = _house(on)
    h.data[DOMAIN][DATA_SETTINGS].data.update(enhanced_security_ask="due")
    return h


def _answer(h, admin, **keys):
    conn = _conn(admin)
    _run(WS.ws_settings_set(h, conn, {"id": 1, **keys}))
    return h.data[DOMAIN][DATA_SETTINGS].data, conn


def test_keep_it_on_answers_for_good_and_is_recorded(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 1_798_000_000.0)
    data, conn = _answer(_due_house(), True, enhanced_security_ask="kept")
    conn.send_error.assert_not_called()
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "kept"
    assert data["enhanced_security_presses"] == [{"at": 1_798_000_000, "on": True, "by": "card"}]


def test_turn_it_off_turns_it_off_and_is_recorded(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 1_798_000_000.0)
    data, conn = _answer(_due_house(), True, enhanced_security_ask="off")
    conn.send_error.assert_not_called()
    assert data["enhanced_security"] is False and data["enhanced_security_ask"] == "off"
    assert data["enhanced_security_presses"] == [{"at": 1_798_000_000, "on": False, "by": "card"}]


def test_an_answer_counts_only_while_the_question_is_due():
    h = _due_house()
    h.data[DOMAIN][DATA_SETTINGS].data.update(enhanced_security_ask="kept")
    data, conn = _answer(h, True, enhanced_security_ask="off")
    conn.send_error.assert_not_called()
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "kept"
    assert not data.get("enhanced_security_presses")


def test_only_an_admin_answers_it():
    data, conn = _answer(_due_house(), False, enhanced_security_ask="off")
    assert conn.send_error.call_args.args[1] == "unauthorized"
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "due"
    assert not data.get("enhanced_security_presses")


def test_every_change_in_settings_is_recorded_and_ends_the_question(monkeypatch):
    monkeypatch.setattr("time.time", lambda: 1_798_000_000.0)
    h = _due_house()
    data, _ = _answer(h, True, enhanced_security=False)
    assert data["enhanced_security_ask"] == "off"
    assert data["enhanced_security_presses"] == [{"at": 1_798_000_000, "on": False, "by": "settings"}]
    data, _ = _answer(h, True, enhanced_security=False)            # no change: nothing more recorded
    assert len(data["enhanced_security_presses"]) == 1
    data, _ = _answer(h, True, enhanced_security=True)
    assert [p["on"] for p in data["enhanced_security_presses"]] == [False, True]
    assert data["enhanced_security_ask"] == "off"                  # answered once: left as it was


def test_the_record_keeps_the_last_twenty():
    from custom_components.padspan_ha.settings_store import SECURITY_PRESSES_KEPT, security_pressed
    data = {"enhanced_security": False, "enhanced_security_presses": []}
    for i in range(SECURITY_PRESSES_KEPT + 5):
        data.update(enhanced_security=not data["enhanced_security"],
                    **security_pressed(data, not data["enhanced_security"], "settings", 1_798_000_000 + i))
    assert len(data["enhanced_security_presses"]) == SECURITY_PRESSES_KEPT
    assert data["enhanced_security_presses"][-1]["at"] == 1_798_000_000 + SECURITY_PRESSES_KEPT + 4


def test_a_restore_or_a_reset_keeps_this_install_s_record_and_notes_its_change():
    from custom_components.padspan_ha.settings_store import security_record_kept
    live = {"enhanced_security": True, "enhanced_security_ask": "kept",
            "enhanced_security_presses": [{"at": 1, "on": True, "by": "card"}]}
    # A backup that records its own "off" carries that choice: it turns it off, noted as the restore's.
    backup = {"enhanced_security": False, "enhanced_security_ask": "off",
              "enhanced_security_presses": [{"at": 1, "on": False, "by": "card"}]}
    out = security_record_kept(live, backup, "restore", 1_798_000_000)
    assert out == {"enhanced_security_ask": "kept", "enhanced_security_presses": [
        {"at": 1, "on": True, "by": "card"}, {"at": 1_798_000_000, "on": False, "by": "restore"}]}
    assert security_record_kept(live, {"enhanced_security": True}, "restore", 2)["enhanced_security_presses"] == \
        live["enhanced_security_presses"]                          # the same switch: nothing new
    reset = security_record_kept({**live, "enhanced_security_ask": "due"}, {"enhanced_security": False}, "reset", 3)
    assert reset["enhanced_security_ask"] == "off" and reset["enhanced_security_presses"][-1]["by"] == "reset"
    src = (_CC / "ws_backup.py").read_text(encoding="utf-8") + (_CC / "ws_factory_reset.py").read_text(encoding="utf-8")
    assert 'security_record_kept(store_obj.data or {}, data, "restore"' in src
    assert 'security_record_kept(_live, _reset, "reset"' in src


def test_every_way_that_sets_the_switch_records_it():
    """settings_set (the Settings card's switch and the question), a restore and a factory reset; no first run sets
    it any more and no service does."""
    import re
    writers = sorted(p.name for p in _CC.glob("*.py")
                     if re.search(r'["\']enhanced_security["\']\]?\s*(?:=[^=]|:)', p.read_text(encoding="utf-8"))
                     and p.name not in ("settings_store.py", "telemetry.py", "ws_common.py"))
    assert writers == ["ws_settings.py"], writers
    src = (_CC / "ws_settings.py").read_text(encoding="utf-8")
    assert 'payload.update(security_pressed(st.data, _on, "card" if _answer else "settings"' in src
    store = (_CC / "settings_store.py").read_text(encoding="utf-8")
    assert 'self.data["enhanced_security"] =' not in store, "a first run sets it again: record it as set at setup"


def test_the_report_says_how_the_question_went_only_from_a_home_asked():
    from custom_components.padspan_ha import telemetry as T
    from custom_components.padspan_ha.settings_store import SECURITY_ASK_WORDS
    assert SECURITY_ASK_WORDS == ("due", "kept", "off")
    from tests.test_first_question import _report_hass
    h = _report_hass()
    for never in ("", None, "maybe", 3):
        h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security_ask"] = never
        assert "security_ask" not in T.build_payload(h)["env"], never
    for word in SECURITY_ASK_WORDS:
        h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security_ask"] = word
        payload = T.build_payload(h)
        T.assert_shareable(payload)
        assert payload["env"]["security_ask"] == word
    payload["env"]["security_ask"] = "my neighbour"
    with pytest.raises(ValueError):
        T.assert_shareable(payload)
    import importlib.util
    spec = importlib.util.spec_from_file_location("telemetry_summary", _CC.parents[1] / "server" / "telemetry_summary.py")
    summary = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summary)
    latest = {"a": {"env": {"security_ask": "kept"}, "features": {"enhanced_security": True}},
              "b": {"env": {"security_ask": "off"}}, "c": {"env": {"security_ask": "due"}, "features": {"enhanced_security": True}},
              "d": {"env": {}, "features": {"enhanced_security": True}}}
    assert summary.security_ask_section(latest) == [
        "Enhanced security asked once (3 installs asked; on in 3 installs):",
        "  answered keep it on 1, turned it off 1, not answered yet, entities not hidden 1"]


@pytest.fixture(scope="module")
def ask_card() -> dict:
    """tests/js/security_ask.mjs: the card's method lifted out of panel.js and run under the DOM shim."""
    import json
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    res = subprocess.run([node, str(Path(__file__).parent / "js" / "security_ask.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix,least", [("shown:", 2), ("hidden:", 1), ("keep:", 1), ("off:", 1), ("refused:", 1)])
def test_the_card_asks_an_administrator_once(ask_card: dict, prefix: str, least: int):
    """Shown to an administrator in a home whose question is due, full and compact; never to anyone else, on a wall
    screen, once answered or with the switch off. Keep it on and Turn it off each save their answer, say so, and end
    the card; a save refused says so and keeps it."""
    got = {k: v for k, v in ask_card["cases"].items() if k.startswith(prefix)}
    assert len(got) >= least, f"{prefix} ran {len(got)} of {least}: {sorted(ask_card['cases'])}"
    bad = [f for f in ask_card["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, bad[:4]


def test_the_card_is_on_the_overview_and_in_the_bar():
    js = (_WWW / "panel.js").read_text(encoding="utf-8")
    assert js.count("this._securityAskCard(") == 2
