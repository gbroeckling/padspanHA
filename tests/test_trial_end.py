# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The trial's end card (the owner's plan, 2026-11-24): "a card for 7 days before, and the day, a trial ends. It shows
what that house used and the price, with one button, and 'No thanks' is respected."

The panel's half runs in tests/js/trial_end.mjs (when it is due, what it says, what it saves and counts, panel.js's
_trialEndCard). Here: the backend's half — the true day Pro stops (settings.pro_stops_at: the key's date plus the
grace every key gets), what this house used (trial_end.py, from its own saved data), the three flags (defaults, the
settings command's schema and handler, kept through a restore), the counters, and the lists both sides must hold equal.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import settings_store as ss
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import trial_end as TE
from custom_components.padspan_ha import ws_settings
from custom_components.padspan_ha.const import DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.ws_common import PRO_GRACE_DAYS, _get_settings, _pro_expiry_state

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_WWW = _CC / "www" / "padspan-ha"
_NODE = shutil.which("node")
_FLAGS = ("trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks")


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8")


# ═══ The panel's half, run ═════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "trial_end.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}"
    out = json.loads(lines[-1])
    out["_rc"] = res.returncode
    return out


def test_the_card_behaves_in_every_case(run) -> None:
    assert not run["failures"] and run["_rc"] == 0, json.dumps(run["failures"][:6], indent=2)
    assert len(run["checks"]) >= 105, len(run["checks"])


def test_every_sentence_of_the_three_cards(run) -> None:
    """The words the owner approved, as the card says them in English (the dates and the time in the reader's locale:
    the harness's, read back from it). A key dated Sunday December 13 whose Pro turns off December 27 at 15:00."""
    o = run["out"]
    key, stop, time = o["dates"]["key"], o["dates"]["stop"], o["dates"]["stop_time"]
    mine = "Furnish (23 pieces of furniture), fixture shapes on 12 lights, Audio and Showcase"
    kept = "Nothing is lost: everything you set up stays here and comes back as you left it when you buy. Presence tracking stays free."
    before = "PadSpan Pro is $45 CAD/year (about €29 / US$31), or $168 CAD (about €108 / US$117) once for life (sold until December 15)."
    after = ("PadSpan Pro is $85 CAD (about €55 / US$59) for two years, or $49 CAD/year (about €32 / US$34). Pro for life comes back for one day: "
             "Boxing Day (December 26), $99 CAD (about €64 / US$69), once.")
    assert o["texts_week"] == {"title": f"Your PadSpan Pro trial ends on {key}",
                               "stops": f"Pro keeps working until {stop}. Then these stop: {mine}.",
                               "kept": kept, "price": before, "buy": "Keep PadSpan Pro", "no": "No thanks"}
    assert o["texts_day"] == {**o["texts_week"], "title": "Your PadSpan Pro trial ends today"}
    assert o["texts_grace"] == {"title": f"Your PadSpan Pro trial ended on {key}",
                                "stops": f"Pro keeps working until {stop}. Then these stop: fixture shapes, Showcase, the 3D editor, "
                                         "Furnish, people in the 3D house, the wall screen's night dimming, Locate, Busy Times and "
                                         "Forensics recording.",
                                "kept": kept, "price": after, "buy": "Keep PadSpan Pro", "no": "No thanks"}
    assert o["texts_last"]["stops"] == f"Pro keeps working until {time} today. Then these stop: {mine}."
    assert o["until_midnight"] == "Pro keeps working until the end of today. Then these stop: X."
    assert key.endswith("December 13") and stop.endswith("December 27")
    # From editions.js PRO_LIFETIME_FROM (the owner, 2026-12-31): the year, two years and Pro for life.
    assert o["price_standing"] == ("PadSpan Pro is $49 CAD/year (about €32 / US$34), $85 CAD (about €55 / US$59) for two years, "
                                   "or $235 CAD (about €152 / US$163) once, for life.")


def test_the_german_price_is_said_in_german(run) -> None:
    o = run["out"]
    assert o["de_price_before"] == ("PadSpan Pro kostet $45 CAD im Jahr (etwa 29 € / 31 US$) oder einmalig $168 CAD (etwa 108 € / 117 US$) für immer "
                                    "(erhältlich bis 15. Dezember).")
    assert o["de_price_after"] == ("PadSpan Pro kostet $85 CAD (etwa 55 € / 59 US$) für zwei Jahre oder $49 CAD im Jahr (etwa 32 € / 34 US$). Pro auf "
                                   "Lebenszeit gibt es noch einmal für einen Tag: am zweiten Weihnachtsfeiertag (26. Dezember), "
                                   "$99 CAD (etwa 64 € / 69 US$), einmalig.")
    assert o["de_price_standing"] == ("PadSpan Pro kostet $49 CAD im Jahr (etwa 32 € / 34 US$), $85 CAD (etwa 55 € / 59 US$) für "
                                      "zwei Jahre oder einmalig $235 CAD (etwa 152 € / 163 US$) auf Lebenszeit.")
    assert not any("/year" in v for card in o["de"] for v in card.values())
    de = json.loads(_src(_WWW / "i18n" / "de" / "tips.json"))
    assert de["{amount}/year"] == "{amount} im Jahr"


def test_the_lists_are_the_same_on_both_sides() -> None:
    js = _src(_WWW / "views" / "trial_end.js")
    used = re.search(r"export const USED_WORDS = Object\.freeze\(\[(.*?)\]\);", js, re.S).group(1)
    assert tuple(re.findall(r'"(\w+)"', used)) == TE.USED_WORDS
    events = re.search(r"export const TRIAL_END_EVENTS = Object\.freeze\(\[(.*?)\]\);", js, re.S).group(1)
    assert tuple(re.findall(r'"(\w+)"', events)) == T.TRIAL_END_CARD_WORDS
    assert set(TE.ADDON_OF) <= set(TE.USED_WORDS) | set(TE.GENERAL_WORDS)
    from custom_components.padspan_ha.licence import ADDONS
    assert all(set(v) <= set(ADDONS) for v in TE.ADDON_OF.values())
    # The general list is editions.js PRO_LAPSE_LIST, the same ids in the same order.
    ed = _src(_WWW / "views" / "editions.js")
    lapse = re.search(r"export const PRO_LAPSE_LIST = Object\.freeze\(\[(.*?)\]\);", ed, re.S).group(1)
    assert tuple(re.findall(r'id: "(\w+)"', lapse)) == TE.GENERAL_WORDS


# ═══ The true day Pro stops ═══════════════════════════════════════════════════

def _payload(stored: dict) -> dict:
    st = SimpleNamespace(data={**ss.DEFAULT_SETTINGS, **stored})
    return _get_settings(SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st}}))


def test_pro_stops_at_is_the_keys_date_plus_the_grace() -> None:
    exp = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0)
    got = _payload({"forensics_license_key": "PSPAN-TRIAL", "forensics_license_expires": exp.isoformat(), "license_is_trial": True})
    assert datetime.fromisoformat(got["pro_stops_at"]) == exp + timedelta(days=PRO_GRACE_DAYS)
    assert datetime.fromisoformat(got["pro_ends_at"]) == exp, "the key's own date, which the card goes by"
    assert got["pro_active"] is True and got["license_is_trial"] is True
    assert all(got[f] is False for f in _FLAGS)
    # The licence server's own shape ("2026-12-13 21:32:10", no zone: UTC) and a date alone.
    got = _payload({"forensics_license_key": "K", "forensics_license_expires": "2026-12-13 21:32:10"})
    assert got["pro_stops_at"] == "2026-12-27T21:32:10+00:00" and got["pro_ends_at"] == "2026-12-13T21:32:10+00:00"
    got = _payload({"forensics_license_key": "K", "forensics_license_expires": "2026-12-13"})
    assert got["pro_stops_at"] == "2026-12-27T00:00:00+00:00" and got["pro_ends_at"] == "2026-12-13T00:00:00+00:00"


@pytest.mark.parametrize("stored", [{}, {"forensics_license_key": "K"}, {"forensics_license_key": "K", "forensics_license_expires": "soon"},
                                    {"forensics_license_key": "", "forensics_license_expires": "2026-12-13"},
                                    {"forensics_license_key": "K", "forensics_license_expires": "9999-12-31"}])
def test_no_stop_moment_when_none_can_be_said(stored) -> None:
    got = _payload(stored)
    assert "pro_stops_at" not in got and "pro_ends_at" not in got


@pytest.mark.parametrize("before,active", [(timedelta(seconds=60), True), (timedelta(seconds=-60), False)])
def test_pro_really_stops_at_that_moment(before, active) -> None:
    """The gate itself (`active`, every Pro feature's) turns off where pro_stops_at says: not at the key's date."""
    exp = datetime.now(timezone.utc) - timedelta(days=PRO_GRACE_DAYS) + before
    st = SimpleNamespace(data={"forensics_license_key": "K", "forensics_license_expires": exp.isoformat()})
    state = _pro_expiry_state(SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st}}))
    assert state["active"] is active and state["days_left"] < 0
    assert datetime.fromisoformat(state["stops_at"]) == exp + timedelta(days=PRO_GRACE_DAYS)


# ═══ What this house used ═════════════════════════════════════════════════════

_HOUSE = {
    "atlas_audio_enabled": True, "lights_showcase": True, "atlas_3d_people": True, "wall_night_dim": 0.4,
    "power_teams": [{"name": "x", "adaptive": True}], "atlas_heatmap_enabled": True, "vacation_mode_enabled": False,
    "whole_house_presets": [{"name": "Evening"}], "door_opener_ids": ["cover.garage"], "forensics_enabled": True,
    "tips_state": {"used": ["locate", "busy_times", "wifi_coverage", "day_replay", "house_3d", "shades", "forensics"]},
    "ai_plans_enabled": True, "theme_palette": "ocean", "overview_atlas": True, "vacuum_import_enabled": True,
    # The Shape picker's one save (views/maps.js: settings.light_shapes, entity id -> kind; "auto" is never stored).
    "light_shapes": {"light.kitchen": "circle", "fan.porch": "circle"},
}
# Placements as model.light_positions_m gives them (model_store.light_appearance's fields): the Shape picker never
# writes "shape" here, so it is always the default "hex".
_OLD = {"x_m": 1.0, "y_m": 2.0, "floor_id": "f1", "color": "#fbbf24", "shape": "hex", "rotation": 0.0,
        "width_cm": 1.0, "height_cm": 1.0, "margin_cm": 0.0}    # placed before 2026-10-12 (528ddd2d6): 1 cm, nobody's choice
_NEW = {"x_m": 1.0, "y_m": 2.0, "floor_id": "f1", "color": "#fbbf24", "shape": "hex", "rotation": 0.0}   # placed since
_LIGHTS = {
    "light.kitchen": dict(_NEW),                                        # its shape is in light_shapes
    "light.strip": {**_NEW, "width_cm": 120.0, "height_cm": 4.0},       # a size somebody chose
    "light.bed": {**_OLD, "rotation": 30.0},                            # an angle somebody chose
    "light.hall": dict(_OLD), "light.plain": dict(_NEW),                # placed, nothing more
    "light.dflt": {**_NEW, "width_cm": 15.0, "height_cm": 15.0},        # the default size
    "fan.porch": {**_NEW, "width_cm": 90.0},                            # not a light
}
_PIECES = {
    "fur_1": {"recipe": {"kind": "sofa"}}, "fur_2": {"recipe": {"kind": "table"}},
    "fur_3": {"recipe": {"kind": "stairs"}},               # the house, not furniture
    "fur_4": {"recipe": {"kind": "bed"}, "plan_ai_pending": True},   # a suggestion nobody kept yet
}


_STOP = datetime(2026, 12, 27, 21, 0, tzinfo=timezone.utc)
_END = datetime(2026, 12, 13, 21, 0, tzinfo=timezone.utc)


def test_a_house_with_data_names_what_it_used_most_significant_first() -> None:
    got = TE.used_counts(_HOUSE, lights=_LIGHTS, pieces=_PIECES, stops_at=_STOP, ends_at=_END)
    assert got == {"furnish": 2, "fixture_shapes": 3, "audio": 1, "vacuum": 1, "people_3d": 1, "showcase": 1, "lighting": 1,
                   "wall_dim": 1, "climate": 1, "vacation": 1, "alarm": 1, "locate": 1, "busy_times": 1,
                   "wifi": 1, "timetravel": 1, "maps": 1, "looks": 1, "atlas_overview": 1}
    assert list(got) == [w for w in TE.USED_WORDS if w in got]
    json.dumps(got)
    assert all(isinstance(k, str) and isinstance(v, int) for k, v in got.items())


def test_lights_placed_before_october_12_are_not_fixture_shapes() -> None:
    """A house of the first trial cohort that never chose a shape: 23 lights placed before 2026-10-12, each stored with
    the 1 cm leftover, and a shape "hex" on the record the Shape picker never writes. Nothing to name."""
    lights = {f"light.l{i}": dict(_OLD) for i in range(23)}
    assert TE.fixture_lights({}, lights) == 0
    assert "fixture_shapes" not in TE.used_counts({}, lights=lights, stops_at=_STOP)
    # A shape on the record alone (not light_shapes) is not the picker's: not counted either.
    assert TE.fixture_lights({}, {"light.x": {**_NEW, "shape": "circle"}}) == 0
    # The picker's shapes: lights only, each once with its size or angle.
    assert TE.fixture_lights({"light.a": "spot", "light.b": "strip", "switch.c": "circle"},
                             {"light.a": {**_NEW, "rotation": 45.0}}) == 2


def test_a_removed_lights_shape_is_not_counted() -> None:
    """settings.light_shapes keeps a deleted light's shape, and a re-paired Zigbee light's on its old id: only lights in
    Home Assistant now count."""
    shapes = {"light.kitchen": "circle", "light.gone": "spot", "light.old_zigbee_id": "strip"}
    lights = {"light.strip": {**_NEW, "width_cm": 120.0}, "light.gone2": {**_NEW, "rotation": 30.0}}
    here = {"light.kitchen", "light.strip"}
    assert TE.fixture_lights(shapes, lights) == 5
    assert TE.fixture_lights(shapes, lights, lambda e: e in here) == 2
    st = SimpleNamespace(data={**ss.DEFAULT_SETTINGS, "light_shapes": shapes})
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st, DATA_MODEL: SimpleNamespace(light_positions_m=lambda: lights)}},
                           states=SimpleNamespace(get=lambda e: object() if e in here else None))
    assert asyncio.run(TE.async_used(hass))["used"]["fixture_shapes"] == 2


def test_furniture_from_a_scan_or_a_photo_stays_with_a_kept_maps_key() -> None:
    """Pieces from a scan import or a photo read (ws_house3d.MAPS_ORIGINS) are Advanced map creation's: with an add-on
    key kept aside for the trial that holds it, they don't stop, and the Furnish count leaves them out."""
    pieces = {"fur_1": {"recipe": {"kind": "sofa"}, "origin": "build"}, "fur_2": {"recipe": {"kind": "table"}, "origin": "library"},
              "fur_3": {"recipe": {"kind": "bed"}, "origin": "import"}, "fur_4": {"recipe": {"kind": "desk"}, "origin": "photo"}}
    assert TE.used_counts({}, pieces=pieces, stops_at=_STOP, ends_at=_END)["furnish"] == 4
    maps = {**_KEPT_LIGHTING, "license_addons": ["maps"], "license_addons_until": {"maps": "2028-11-25 10:00:00"}}
    assert TE.used_counts({"license_addons_kept": maps}, pieces=pieces, stops_at=_STOP, ends_at=_END)["furnish"] == 2
    only = {k: v for k, v in pieces.items() if v["origin"] in ("import", "photo")}
    assert "furnish" not in TE.used_counts({"license_addons_kept": maps}, pieces=only, stops_at=_STOP, ends_at=_END)
    # A kept key without maps changes nothing.
    assert TE.used_counts({"license_addons_kept": _KEPT_LIGHTING}, pieces=pieces, stops_at=_STOP, ends_at=_END)["furnish"] == 4


def test_the_thermostats_switch_set_by_itself_is_not_climate() -> None:
    """settings_store.room_parts_stamp turns atlas_thermostats_enabled on in a house that had Audio on: not a choice."""
    assert "climate" not in TE.used_counts({"atlas_audio_enabled": True, "atlas_thermostats_enabled": True}, stops_at=_STOP)
    assert "climate" in TE.used_counts({"atlas_thermostats_enabled": True}, stops_at=_STOP)
    assert "climate" in TE.used_counts({"atlas_audio_enabled": True, "atlas_heatmap_enabled": True}, stops_at=_STOP)


def test_forensics_is_never_this_houses_own() -> None:
    """A trial switches Forensics on by itself (ws_forensics.ws_trial_start), and the feature tips mark it used from
    that switch: nothing says anyone searched. It stays in the general list."""
    got = TE.used_counts({"forensics_enabled": True, "tips_state": {"used": ["forensics"]}}, stops_at=_STOP)
    assert got == {} and "forensics" not in TE.USED_WORDS and "forensics" in TE.general_words({}, stops_at=_STOP)


def test_a_house_without_data_names_nothing() -> None:
    assert TE.used_counts({}) == {}
    assert TE.used_counts(dict(ss.DEFAULT_SETTINGS), lights={"light.a": dict(_NEW), "light.b": dict(_OLD)}, pieces={}) == {}
    # Junk where a list or a number belongs is nothing, never an error.
    assert TE.used_counts({"power_teams": "x", "wall_night_dim": "dim", "tips_state": {"used": "locate"}, "door_opener_ids": 3,
                           "light_shapes": ["light.a"]}, lights=[1], pieces="x") == {}


def test_the_free_basics_are_never_named() -> None:
    """Placing lights, the plain wall screen and the 3D house's basics are free from December 1: a house that has only
    those has nothing that stops, and no word is one of them."""
    free = {"atlas_3d_enabled": True, "wall_screen_in": 43.0, "wall_distance_m": 3.0, "lights_panel_enabled": True,
            "tips_state": {"used": ["house_3d", "edgecut", "room_switch", "shades", "alert_pulse"]}}
    assert TE.used_counts(free, lights={"light.a": dict(_NEW)}, pieces={"fur_s": {"recipe": {"kind": "stairs"}}}) == {}
    for word in ("placement", "wall", "house_3d", "house3d", "live_aboard", "lights"):
        assert word not in TE.USED_WORDS and word not in TE.GENERAL_WORDS


_KEPT_LIGHTING = {"forensics_license_key": "PSPAN-ADDON", "license_plan": "addons", "license_tier": "free",
                  "license_addons": ["lighting"], "license_addons_until": {"lighting": "2028-11-25 10:00:00"}}
_KEPT_INSIGHTS = {**_KEPT_LIGHTING, "license_addons": ["insights"], "license_addons_until": {"insights": "2028-11-25 10:00:00"}}


def test_an_add_on_key_kept_aside_keeps_what_it_holds() -> None:
    """A trial over an add-on key: the key comes back when the trial stops, so what it holds doesn't stop. Showcase
    comes with Advanced smart lighting too (views/lights_map.js lightsHostForTier: looks || design)."""
    got = TE.used_counts({**_HOUSE, "license_addons_kept": _KEPT_LIGHTING}, lights=_LIGHTS, stops_at=_STOP, ends_at=_END)
    assert "fixture_shapes" not in got and "lighting" not in got and "showcase" not in got and "audio" in got
    # Held, but it ends before the key's date (and its own 14 days): it doesn't keep them.
    ended = {**_KEPT_LIGHTING, "license_addons_until": {"lighting": "2026-11-20 10:00:00"}}
    got = TE.used_counts({**_HOUSE, "license_addons_kept": ended}, lights=_LIGHTS, stops_at=_STOP, ends_at=_END)
    assert "fixture_shapes" in got and "lighting" in got and "showcase" in got


def test_the_general_list_leaves_out_what_a_kept_key_brings_back() -> None:
    assert TE.general_words({}, stops_at=_STOP, ends_at=_END) == list(TE.GENERAL_WORDS)
    assert TE.general_words({"license_addons_kept": _KEPT_INSIGHTS}, stops_at=_STOP, ends_at=_END) == [
        "fixture_shapes", "showcase", "editor_3d", "furnish", "people_3d", "wall_dim"]
    assert TE.general_words({"license_addons_kept": _KEPT_LIGHTING}, stops_at=_STOP, ends_at=_END) == [
        "editor_3d", "furnish", "people_3d", "wall_dim", "locate", "busy_times", "forensics"]


def test_an_add_on_not_on_sale_then_is_not_named() -> None:
    """Robot vacuum and Advanced map creation went on sale December 1; before, their features were everyone's."""
    before = datetime(2026, 11, 20, tzinfo=timezone.utc)
    got = TE.used_counts(_HOUSE, stops_at=before)
    assert "vacuum" not in got and "maps" not in got and "audio" in got


def test_the_command_answers_an_administrator_from_the_running_house(monkeypatch) -> None:
    from custom_components.padspan_ha import house3d_store
    exp = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    st = SimpleNamespace(data={**ss.DEFAULT_SETTINGS, **_HOUSE, "forensics_license_key": "K", "forensics_license_expires": exp,
                               "license_is_trial": True, "license_addons_kept": _KEPT_INSIGHTS})
    mdl = SimpleNamespace(light_positions_m=lambda: _LIGHTS)
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st, DATA_MODEL: mdl}})

    async def _store(h):
        return SimpleNamespace(data={"pieces": _PIECES})
    monkeypatch.setattr(house3d_store, "async_get_store", _store)
    conn = MagicMock()
    fn = TE.ws_trial_end_used
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    asyncio.run(fn(hass, conn, {"id": 7, "type": "padspan_ha/trial_end_used"}))
    answer = conn.send_result.call_args.args[1]
    assert set(answer) == {"used", "general"}
    assert answer["used"]["furnish"] == 2 and answer["used"]["fixture_shapes"] == 3 and "locate" not in answer["used"]
    assert answer["general"] == ["fixture_shapes", "showcase", "editor_3d", "furnish", "people_3d", "wall_dim"]


def test_a_part_that_cant_be_read_is_left_out(monkeypatch) -> None:
    from custom_components.padspan_ha import house3d_store

    async def _broken(h):
        raise house3d_store.ReadFailed("no")
    monkeypatch.setattr(house3d_store, "async_get_store", _broken)
    st = SimpleNamespace(data={**ss.DEFAULT_SETTINGS, "lights_showcase": True})
    hass = SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st, DATA_MODEL: SimpleNamespace(light_positions_m=lambda: 1 / 0)}})
    assert asyncio.run(TE.async_used(hass))["used"] == {"showcase": 1}


def test_the_command_is_registered_and_for_administrators_only() -> None:
    ws = _src(_CC / "websocket.py")
    assert "from .trial_end import ws_trial_end_used" in ws and "async_register_command(hass, ws_trial_end_used)" in ws
    te = _src(_CC / "trial_end.py")
    assert '@websocket_api.websocket_command({"type": "padspan_ha/trial_end_used"})\n@websocket_api.require_admin' in te


# ═══ The flags ═════════════════════════════════════════════════════════════════

def test_the_flags_default_off_and_the_settings_command_takes_them() -> None:
    keys = {str(getattr(k, "schema", k)) for k in ws_settings.ws_settings_set._ws_schema.schema} \
        if hasattr(ws_settings.ws_settings_set, "_ws_schema") else None
    src = _src(_CC / "ws_settings.py")
    for f in _FLAGS:
        assert ss.DEFAULT_SETTINGS[f] is False
        assert f'vol.Optional("{f}"): bool' in src, "settings_set's schema would refuse it"
        assert f in ws_settings._EVERYONE_KEYS, "written as the panel is used, Enhanced security or not"
        if keys is not None:
            assert f in keys
    assert 'for _k in ("trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks"):' in src
    assert "payload[_k] = bool(msg.get(_k))" in src


def test_the_flags_are_kept_through_a_restore_or_a_reset() -> None:
    k = ss.trial_state_kept
    for f in _FLAGS:
        assert k({f: True}, {})[f] is True and k({}, {f: True})[f] is True and k({}, {})[f] is False


# ═══ The counters ═══════════════════════════════════════════════════════════════

def test_the_counters_are_allowed_counted_and_shareable() -> None:
    assert T.TRIAL_END_CARD_EVENTS == frozenset({"trial_end_card:shown_week", "trial_end_card:shown_day",
                                                 "trial_end_card:buy", "trial_end_card:no_thanks"})
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": True})}}
    for e in sorted(T.TRIAL_END_CARD_EVENTS):
        assert T.bump(h, e), e
    usage = h.data[DOMAIN][T._DATA_COUNTERS]
    assert set(usage) == set(T.TRIAL_END_CARD_EVENTS)
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "usage": usage})
    for bad in ("trial_end_card:", "trial_end_card:shown", "trial_end_card:clicked", "trial_end_card:buy:week"):
        assert not T.event_allowed(bad), bad
    off = MagicMock()
    off.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": False})}}
    assert not T.bump(off, "trial_end_card:shown_week")


def test_the_report_server_needs_no_change() -> None:
    """server/telemetry.php takes any usage key (it checks shapes, not names) and stats.php counts every one in its
    usage table: the four words reach the report without a server deploy."""
    php = _ROOT / "server" / "telemetry.php"
    if not php.exists():
        pytest.skip("no server/ in this build")
    src = _src(php)
    assert "'usage'" in src and "trial_end" not in src and "addon_sale_card" not in src
    stats = _src(_ROOT / "server" / "stats.php")
    assert "$usage[" in stats or "$usage as" in stats
