"""The settings_set websocket schema must accept every persisted setting.

HA's websocket_api validates an incoming message against the command's
voluptuous schema and rejects anything carrying a key the schema doesn't
declare. A setting that exists in SettingsStore.DEFAULTS and has a frontend
toggle, but was never added to the schema, therefore looks like a UI that
"doesn't save" — the save is refused at the transport layer before any
handler code runs. That is exactly how the Light Theme toggle (issue #58)
shipped broken.
"""

from __future__ import annotations

import re
from pathlib import Path

from custom_components.padspan_ha import websocket as ws
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS


def _schema_keys() -> set[str]:
    """Declared keys of the padspan_ha/settings_set command schema."""
    schema = ws.ws_settings_set.ws_schema   # recorded by the conftest stub
    return {str(getattr(k, "schema", k)) for k in schema}


# Settings the frontend never sends over settings_set: they are written by
# backend code paths (their own websocket commands or internal bookkeeping).
_BACKEND_ONLY = {
    "lights_showcase_seen",  # stamped when Showcase is switched (a forested home's first look), never sent
    "forensics_license_key",       # padspan_ha/forensics_license_activate
    "forensics_license_expires",   # ditto — derived at activation
    "license_is_trial",            # padspan_ha/trial_start — same reason, never user-settable
    "irk_devices",                 # private-BLE resolver bookkeeping
    "yesterday_home_sent_day",     # presence_coordinator: the day Yesterday at home last told, stamped by the backend
    "room_tag_map",                # tag integration / live snapshot
    "telemetry_install_id",        # minted by telemetry.py; replaced via telemetry_reset_id
    "telemetry_last_day",          # stamped by telemetry.py on an accepted send
    "tester_signup",               # padspan_ha/tester_signup / tester_withdraw (tester.py) — never settings_set
    "server_offers",               # update_check._keep_offers, from the update check's answer — never settings_set
    "server_tips_rank",            # update_check._keep_tips, from the update check's answer — never settings_set
    "pro_invite",                  # the report's reply + padspan_ha/pro_invite_claim / _decline (pro_invite.py) — never settings_set
    "flood_latches",               # flood_latch.py's state-change listener + padspan_ha/flood_reset
    "leak_not_sensors",            # written only through settings_set's leak_sensor_choice (one change, never a list)
    "leak_count_anyway",           # ditto
    "atlas_weather_rain_wet_since",  # rain_wet.py's state-change listener; settings_set restarts it when the rain sensor changes
    "zigbee_twins_told",           # zigbee_twins.py's device-registry listener: each pair told once
    "vacation_mode_pattern",           # vacation_mode.py — built from HA's own recorder history
    "vacation_mode_pattern_built_at",  # ditto — stamped alongside the pattern
    "vacation_mode_pattern_until",     # ditto — the pattern's history window end
    "vacation_mode_enabled_at",        # stamped by settings_set on the off->on transition
    "vacation_mode_periods",           # appended by settings_set on the on->off transition
    "vacation_mode_pattern_attempt",   # vacation_mode.py — last empty build, for the hourly retry
    "calibration_points_seen",         # telemetry.py — calibration points in the last report / after a clear
    "report_locked_key",               # settings_store — a new free licence holds the usage report on (set when it is granted)
    "maps_seen",                       # telemetry.py — floor plans in the last report / after a delete
    "addon_report_seen",               # addon_report.py — the last report's licence word and the moved features, noted once
    "vacation_mode_pattern_for",       # vacation_mode.py — the vacation a carried-over pattern serves (resumable)
    "vacation_mode_last_off",          # vacation_mode.py — who last turned it off, set by switch_fields
    "vacation_mode_pattern_prev",      # vacation_mode.py — the last learned pattern, kept across vacations
    "vacation_mode_tracked_since",     # settings_store.py — stamped once on upgrade
    "vacation_mode_trip_source",       # vacation_mode.switch_fields — the source a trip was turned on with
    "vacation_mode_pattern_source",    # vacation_mode.py — the source the stored pattern was built from
    "vacation_mode_pattern_prev_source",  # ditto, for the pattern kept across vacations
    "vacation_mode_pattern_end",       # vacation_mode.switch_fields — a resumed trip's window to learn again
    "atlas_default_v1_applied",        # settings_store.py — the one-time Atlas-on switch, stamped on load
    "room_speed_v1_applied",           # settings_store.py — the one-time move to the faster defaults, stamped on load
    "room_walk_default_v1_applied",    # settings_store.py — the one-time Walk-a-room-on, stamped once calibration loads
    "beacon_auto_by",                  # settings_store.auto_points_stamp / ws_settings — who turned points from pinned beacons on or off
    "first_seen_ts",                   # settings_store.py — stamped once on load (trial milestone card)
    "onboarding",                      # settings_store.py + onboarding.py — a new install's first steps, stamped by the backend
    "excluded_since",                  # settings_store.excluded_since_kept — written only beside excluded_scanners
    "wled_teams",                      # padspan_ha/wled_teams_set (ws_wled.py), validated there
    "power_teams",                     # padspan_ha/power_teams_set (power_team.py), validated there
    "power_teams_colour",              # power_team.py — a colour set by hand and kept for its day, across a restart
    "power_teams_woke",
    "power_teams_slept",               # power_team.py — each team's last bedtime day, stamped by the minute tick                # power_team.py — each team's last wake-up day, stamped by the minute tick
    "license_home_token",              # licence_homes.py — the licence server's rolling token, never set by hand
    "license_home_label",              # padspan_ha/licence_homes op=label (ws_forensics.py)
    "license_home_status",             # update_check.py — the licence server's last refusal of this home
    "license_homes_used",              # licence_homes.keep_token — how many homes the key is on
    "license_homes_padspan",           # licence_homes.keep_token — how many of them are PadSpan's (homes_padspan)
    "license_homes_warning",           # licence_homes.keep_warning — past two homes with a report off somewhere
    "license_install_id",              # licence_homes.machine_id — made once, never set by hand
    "server_checked_at",               # update_check._run_if_due — stamped when the checks run
    "enhanced_security_presses",       # settings_store.security_pressed — each change of the switch, recorded by
                                       # settings_set, a restore and a factory reset; never set by hand
    "key_reader_person_trackers",      # ws_key_reader — a key reader save's person, till its tracker is made
    "notice_targets_at_update",        # alert_recipients.freeze — what the update saved for the notices, once
}


def test_light_theme_is_accepted():
    """Issue #58: the Light Theme toggle could not persist."""
    assert "light_theme" in _schema_keys()


def test_day_theme_is_accepted():
    """0.38.151: the designed day theme is its own setting beside the inverted
    light theme, which stays for people who need it."""
    assert "day_theme" in _schema_keys()


def test_every_default_setting_is_settable():
    missing = sorted(
        k for k in DEFAULT_SETTINGS
        if k not in _schema_keys() and k not in _BACKEND_ONLY
    )
    assert not missing, (
        "settings_set schema is missing keys that exist in DEFAULT_SETTINGS — "
        f"their UI will silently fail to save: {missing}"
    )


# ── The other direction ──────────────────────────────────────────────────────
# Sweeping the store's defaults is not enough: a setting the frontend sends but
# that was never given a default is invisible to that check, and just as broken
# (overview_show_walls shipped that way — the Overview "Walls" toggle could
# never persist). So also read what the UI actually sends.

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www"
_CALL_RE = re.compile(r"settingsSet\s*\(\s*\{|padspan_ha/settings_set")
_KEY_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*:")


def _brace_object_start(src: str, m: "re.Match[str]") -> int:
    """Index of the '{' that opens the settings payload object THIS match
    identified, or -1. _CALL_RE's two alternatives — and two real call
    shapes for the bare-string one — put that brace in three different
    places relative to the match:
      1. "settingsSet({"                                — the match itself
         ends AT the brace: ctx.actions.settingsSet({ ... }).
      2. "padspan_ha/settings_set", THEN a sibling {...} — the object is a
         separate, later call argument: wsCall("padspan_ha/settings_set",
         { ... }). Forward: skip the string's closing quote, whitespace and
         comma after the match, expect '{' immediately.
      3. "padspan_ha/settings_set" sitting INSIDE an object that already
         opened earlier — callWS({ type: "padspan_ha/settings_set", ... }).
         Searching forward here would walk past this object's own close and
         land on an unrelated LATER brace (a catch block's, in one real
         case), silently mis-scanning that block's own text as settings
         keys — so this case needs a BACKWARD search for the enclosing,
         still-unmatched '{'.
    Tried in this order: (1) is unambiguous from the match text alone; then
    (2) before (3), since when both a forward '{' is immediately adjacent
    AND the match sits inside a real enclosing object, the forward one is
    the actual payload (2's own shape never has a meaningful enclosing
    object to fall back to)."""
    if m.group().endswith("{"):
        return m.end() - 1
    j = m.end()
    while j < len(src) and src[j] in "\"' \t\r\n,":
        j += 1
    if j < len(src) and src[j] == "{":
        return j
    depth = 0
    i = m.start() - 1
    while i >= 0:
        if src[i] == "}":
            depth += 1
        elif src[i] == "{":
            if depth == 0:
                return i
            depth -= 1
        i -= 1
    return -1


def _payload_keys(src: str) -> set[str]:
    """Top-level keys of every settings_set payload literal in one JS file."""
    keys: set[str] = set()
    for m in _CALL_RE.finditer(src):
        start = _brace_object_start(src, m)
        if start < 0:
            continue
        depth, i = 0, start
        while i < len(src):                      # brace-match the object literal
            if src[i] == "{":
                depth += 1
            elif src[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        body = src[start + 1:i]
        # Only top-level keys: drop nested object/array literals first.
        flat, depth = [], 0
        for ch in body:
            if ch in "{[":
                depth += 1
            elif ch in "}]":
                depth -= 1
            elif depth == 0:
                flat.append(ch)
        keys |= set(_KEY_RE.findall("".join(flat)))
    return keys


def test_every_setting_the_frontend_sends_is_accepted():
    sent: set[str] = set()
    for path in _WWW.rglob("*.js"):
        if "/lib/" in path.as_posix():
            continue
        sent |= _payload_keys(path.read_text(encoding="utf-8", errors="replace"))
    sent -= {"type"}                    # websocket envelope, not a setting
    missing = sorted(k for k in sent if k not in _schema_keys())
    assert not missing, (
        "the frontend sends settings_set keys the schema does not accept — "
        f"those controls silently fail to save: {missing}"
    )
