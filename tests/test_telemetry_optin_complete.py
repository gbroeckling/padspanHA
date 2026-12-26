"""The opt-in usage report made complete for the stable after 0.38.360 (2026-12-25, the owner: "Make sure opt in is
complete, and includes info for all new features").

Each new family is a closed list: its words are accepted, a made-up one is refused, and nothing is counted with the
report off. Each is counted where the thing happens (the outcome, not only the press). The told lists (README, the
manual's chapter 24 and its page, the panel's words in four languages) say every kind of data, and telemetry.py's own
list names every family. The reader prints every new count, the channel, and the error list by channel."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_key_reader import _KEY, _armed_offer, _ws, rig  # noqa: F401  (the key reader's rig, a fixture)
from tests.test_telemetry import _SECRETS, _hass

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_WWW = _CC / "www" / "padspan-ha"

_FAMILIES = {
    "atlas_layout_src": T.ATLAS_LAYOUT_SRC_EVENTS, "overview_turn": T.OVERVIEW_TURN_EVENTS,
    "key_reader": T.KEY_READER_EVENTS, "lidar_walk": {e for e in T.IPHONE_APP_EVENTS if e.startswith("lidar_walk:")},
    "cal_backup": T.CAL_BACKUP_EVENTS, "id_rename": T.ID_RENAME_EVENTS, "house_notice": T.HOUSE_NOTICE_EVENTS,
}


def _summary():
    spec = importlib.util.spec_from_file_location("telemetry_summary", _ROOT / "server" / "telemetry_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _counted(h) -> dict:
    return dict(h.data[DOMAIN].get(T._DATA_COUNTERS) or {})  # noqa: SLF001


# ── closed lists ────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("prefix", sorted(_FAMILIES))
def test_each_new_family_is_accepted_and_a_made_up_word_refused(prefix):
    h = _hass()
    for e in sorted(_FAMILIES[prefix]):
        assert re.fullmatch(r"[a-z0-9_]+(:[a-z0-9_]+){1,2}", e), e
        assert T.bump(h, e), e
    for bad in (f"{prefix}:kitchen", f"{prefix}:Jordan's Office", f"{prefix}:aa:bb:cc:dd:ee:ff", f"{prefix}:irk:{'0' * 32}",
                f"{prefix}:", f"{prefix}:saved:extra"):
        assert not T.bump(h, bad), bad
    assert set(_counted(h)) == set(_FAMILIES[prefix])


def test_the_other_new_words_are_accepted_and_their_families_stay_closed():
    for e in ("app_page:opened", "robot_cleanup:walk_removed", "robot_dwell:signal_cut_tag_off", "robot_dwell:dock_left_out",
              "robot_dwell:begun_under_alarm", "scan_history:refused_changed", "scan_history:refused_old_page",
              "floor_stack:refused_changed", "floor_stack:refused_old_page"):
        assert T.event_allowed(e), e
    assert set(T.ROBOT_RULE_WORDS) <= set(T.ROBOT_DWELL_WORDS)
    assert set(T.SCAN_SHOWN_WORDS) <= set(T.SCAN_HISTORY_WORDS) and set(T.SCAN_SHOWN_WORDS) <= set(T.FLOOR_STACK_WORDS)
    for bad in ("app_page:kitchen", "robot_cleanup:walk_lw_12ab", "robot_dwell:signal_cut", "scan_history:refused_kitchen"):
        assert not T.event_allowed(bad), bad


def test_nothing_is_counted_while_the_report_is_off():
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = False
    for e in sorted(T.OPTIN_COMPLETE_EVENTS):
        assert not T.bump(h, e), e
    T.count_house_notice(h, "alarm", "shown")
    assert T._DATA_COUNTERS not in h.data[DOMAIN]  # noqa: SLF001


def test_a_house_notice_is_counted_by_kind_and_result_and_nothing_else():
    h = _hass()
    T.count_house_notice(h, "alarm", "sent")
    T.count_house_notice(h, "vacation", "")
    T.count_house_notice(h, "robovac", "later")
    T.count_house_notice(h, "Kitchen alarm", "sent")
    T.count_house_notice(h, "alarm", "maybe")
    assert _counted(h) == {"house_notice:alarm:sent": 1, "house_notice:vacation:none": 1, "house_notice:robovac:later": 1}


# ── the report itself ───────────────────────────────────────────────────────────────────────────────────────────────

def test_a_full_report_with_every_new_word_carries_nothing_from_the_house():
    h = _hass()
    for e in sorted(T.OPTIN_COMPLETE_EVENTS):
        T.bump(h, e)
    h.data[DOMAIN][DATA_SETTINGS].data.update(atlas_layout_homes=True, atlas_layout_v2=True)
    p = T.build_payload(h)
    T.assert_shareable(p)
    text = json.dumps(p)
    for s in _SECRETS:
        assert s not in text, s
    assert p["env"]["channel"] in T.CHANNEL_WORDS
    assert "homes" in p["features"]["ov_atlas"]
    assert T.OPTIN_COMPLETE_EVENTS <= set(p["usage"])


def test_the_channel_is_the_builds_own_word_and_nothing_else_passes():
    from custom_components.padspan_ha import build_info
    p = T.build_payload(_hass())
    assert p["env"]["channel"] == build_info.CHANNEL
    assert 'CHANNEL = "' in (_CC / "build_info.py").read_text(encoding="utf-8")
    assert "re.sub(r'CHANNEL = \"[^\"]+\"'," in (_ROOT / "scripts" / "release.py").read_text(encoding="utf-8")
    for bad in ("nightly", "0.38.375", "the owner's"):
        q = json.loads(json.dumps(p))
        q["env"]["channel"] = bad
        with pytest.raises(ValueError):
            T.assert_shareable(q)


@pytest.mark.parametrize("key,value", [
    ("wall_classes", {"Kitchen wall": 2}), ("linked_walls", {"interior": "two"}), ("outdoor_rooms", {"deck": 1}),
    ("radars_linked", "1"), ("parked_things", -1), ("nested_rooms", True), ("inverted_walls", 1.5)])
def test_the_walls_and_rooms_maps_take_only_their_fixed_words_and_counts(key, value):
    p = T.build_payload(_hass())
    p["env"][key] = value
    with pytest.raises(ValueError):
        T.assert_shareable(p)
    p["env"].pop(key)
    p["env"].update(wall_classes={"interior": 3, "open": 1}, linked_walls={"glass": 1}, outdoor_rooms={"covered": 1},
                    radars_linked=1, parked_things=2, nested_rooms=1, inverted_walls=1)
    T.assert_shareable(p)


def test_the_regrouped_atlas_is_the_houses_word_only_on_the_rail_layout():
    ov = T._overview_features  # noqa: SLF001
    # How long a reading stays shown (atlas_reading_fresh_h, branch fix/reading-fresh-window): a word only off its 1 hour.
    assert ov({"atlas_reading_fresh_h": 4})["ov_atlas"] == ["reading_4h"] and "ov_atlas" not in ov({"atlas_reading_fresh_h": 1})
    assert "ov_atlas" not in ov({"atlas_reading_fresh_h": 3}) and "reading_6h" in T.OVERVIEW_SET["ov_atlas"]
    assert "homes" in ov({"atlas_layout_homes": True}).get("ov_atlas", [])
    assert ov({"atlas_layout_homes": True, "atlas_layout_v2": False})["ov_atlas"] == ["classic"]
    assert "ov_atlas" not in ov({"atlas_layout_homes": False})
    assert "homes" in T.OVERVIEW_SET["ov_atlas"]


def test_the_held_out_test_says_how_many_spots_each_method_could_not_place():
    from custom_components.padspan_ha.heldout import report_buckets
    res = {"knn": {"spots": 20, "placed": 20, "rooms_right_pc": 80, "median_error_m": 1.4},
           "spatial": {"spots": 20, "placed": 13, "rooms_right_pc": 70, "median_error_m": 1.1}, "better": "knn"}
    got = report_buckets(res)
    assert got["knn_unplaced"] == "0" and got["sp_unplaced"] == "6_10"
    p = T.build_payload(_hass())
    p["env"]["heldout"] = got
    T.assert_shareable(p)
    p["env"]["heldout"] = {**got, "sp_unplaced": 7}
    with pytest.raises(ValueError):
        T.assert_shareable(p)


def test_on_a_day_too_full_refusals_and_failures_are_the_last_counts_to_go(monkeypatch):
    h = _hass()
    monkeypatch.setattr(T, "_MAX_BYTES", 6000)
    for i, e in enumerate(sorted(T.EVENTS)[:400]):
        T.bump(h, e, 5 + i % 7)
    T.bump(h, "cal_backup:refused")
    T.bump(h, "key_reader:save_backup_failed")
    # The reason after the word (the review's B2) and a notice that reached no one count as refusals and failures too.
    late = ("key_reader:offer_refused_invalid", "lidar_walk:stop_refused_not_ready", "house_notice:alarm:none",
            "house_notice:robovac:shown")
    for e in late:
        T.bump(h, e)
    p = T.build_payload(h)
    assert p["health"].get("usage_dropped")
    assert "cal_backup:refused" in p["usage"] and "key_reader:save_backup_failed" in p["usage"]
    assert all(e in p["usage"] for e in late), [e for e in late if e not in p["usage"]]
    assert T._kept_last("lidar_walk:start_refused_no_scan") and not T._kept_last("house_notice:alarm:sent")


# ── counted where it happens ────────────────────────────────────────────────────────────────────────────────────────

def _on(hass) -> None:
    hass.data[DOMAIN][DATA_SETTINGS].data["telemetry_enabled"] = True


async def test_the_key_reader_counts_its_steps_and_how_each_ended(rig):  # noqa: F811
    _on(rig.hass)
    c = await _ws(__import__("custom_components.padspan_ha.ws_key_reader", fromlist=["x"]).ws_irk_offer, rig.hass,
                  irk_hex=_KEY, source="iphone_reader")
    assert c.error[0] == "not_armed"
    oid = (await _armed_offer(rig)).result["offer_id"]
    from custom_components.padspan_ha import ws_key_reader as KR
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.error is None
    got = {k: v for k, v in _counted(rig.hass).items() if k.startswith("key_reader:")}
    assert got == {"key_reader:offer_refused_not_armed": 1, "key_reader:armed": 1, "key_reader:offer_verified": 1,
                   "key_reader:saved": 1, "key_reader:tracker_later": 1}, got
    # The key is kept apart by where it came from (health.irks_by_source "key_reader"), never in the report itself.
    assert rig.settings.data["irk_devices"] == [{"name": "Kim's iPhone", "irk_hex": _KEY, "via": "key_reader"}]
    from custom_components.padspan_ha.private_ble_resolver import PrivateBLEResolver
    assert "key_reader" in PrivateBLEResolver.IDENTITY_SOURCES
    assert _KEY not in json.dumps(got)


async def test_a_key_reader_save_refused_for_its_backup_is_counted(rig):  # noqa: F811
    _on(rig.hass)
    from custom_components.padspan_ha import ws_key_reader as KR
    oid = (await _armed_offer(rig)).result["offer_id"]
    rig.fail_backups()
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone")
    assert c.error[0] == "backup_failed" and _counted(rig.hass)["key_reader:save_backup_failed"] == 1


def test_a_walk_ended_unsaved_is_counted_by_why_and_an_unload_is_not():
    from custom_components.padspan_ha import lidar_walk as LW
    h = _hass()
    for why in ("silent", "replaced", "failed", "unloaded"):
        LW._end(h, SimpleNamespace(id=f"lw_{why}", user_id="u", stop=lambda: None), "ended", why=why)  # noqa: SLF001
    LW._end(h, SimpleNamespace(id="lw_saved", user_id="u", stop=lambda: None), "saved", {"ok": True})  # noqa: SLF001
    assert _counted(h) == {"lidar_walk:ended_silent": 1, "lidar_walk:ended_replaced": 1, "lidar_walk:ended_failed": 1}


async def test_a_press_refused_for_calibrations_backup_is_counted(monkeypatch):
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.calibration_store import CalibrationStore, PointsChangeRefused
    h = _hass()

    async def _none(*a, **k):
        return None
    monkeypatch.setattr(ws_backup, "_auto_backup", _none)
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.hass, cs.data = h, {"points": [], "undo": []}
    with pytest.raises(PointsChangeRefused):
        await cs.async_backup_first("Before a test")
    assert _counted(h) == {"cal_backup:refused": 1}


async def test_a_maps_delete_refused_while_calibration_loads_is_counted():
    from custom_components.padspan_ha import ws_maps
    h = _hass()
    conn = MagicMock()
    assert await ws_maps._refused_for(conn, {"id": 1}, None, "m1", h)  # noqa: SLF001
    assert conn.send_error.call_args[0][1] == "not_ready"
    assert _counted(h) == {"cal_backup:map_delete_not_loaded": 1}
    assert await ws_maps._refused_for(MagicMock(), {"id": 2}, None, "m1")  # noqa: SLF001 — no hass: refused, nothing counted


def test_a_scan_press_refused_because_its_card_changed_is_counted():
    from custom_components.padspan_ha import floor_stack as FS
    from custom_components.padspan_ha import scan_history as SH
    h = _hass()
    with pytest.raises(SH.Refused):
        SH.same_as_shown("0" * 16, {"a": 1}, lambda w: SH._report(h, w))  # noqa: SLF001
    with pytest.raises(SH.Refused):
        SH.same_as_shown(None, {"a": 1}, lambda w: FS._report(h, w))  # noqa: SLF001
    SH.same_as_shown(SH.shown_token({"a": 1}), {"a": 1}, lambda w: SH._report(h, w))  # noqa: SLF001 — as shown: no count
    assert _counted(h) == {"scan_history:refused_changed": 1, "floor_stack:refused_old_page": 1}
    for f in ("floor_stack.py", "scan_history.py"):
        src = (_CC / f).read_text(encoding="utf-8")
        calls = re.findall(r"same_as_shown\(shown, [^\n]+", src)
        assert calls and all("lambda words: _report(hass, words)" in c for c in calls), (f, calls)


def test_the_one_time_rename_is_counted_from_its_own_numbers():
    src = (_CC / "__init__.py").read_text(encoding="utf-8")
    assert "moved = move_to_padspan_ids(hass, dev_reg)" in src
    assert 'for _word in ("renamed", "aside", "devices"):' in src and 'bump(hass, f"id_rename:{_word}", moved[_word])' in src
    ei = (_CC / "entity_identity.py").read_text(encoding="utf-8")
    assert 'out = {"renamed": 0, "aside": 0, "devices": 0}' in ei
    assert T.ID_RENAME_WORDS == ("renamed", "aside", "devices")


def test_the_robovac_rule_and_undo_and_walk_removal_are_counted_at_their_places():
    rb = (_CC / "robot_beacon.py").read_text(encoding="utf-8")
    block = rb[rb.index("What the one rule (robot_beacon_score.refused / drive_rule) makes of this clean"):]
    block = block[:block.index("self._grow(store.data, o, lk, ended, pct)")]
    for w in T.ROBOT_RULE_WORDS:
        assert f'vi.count_event(hass, "robot_dwell:{w}")' in block, w
    assert 'if o["frame"] == "ok":' in block
    for f in ("robot_beacon.py", "vacuum_run.py"):
        assert 'vi.count_event(self.hass, "cal_backup:undo_refused")' in (_CC / f).read_text(encoding="utf-8"), f
    assert 'vi.count_event(hass, "robot_cleanup:walk_removed")' in (_CC / "cleanup.py").read_text(encoding="utf-8")


def test_the_panels_new_words_are_sent_from_their_places_and_allowed():
    sent = {
        "views/overview.js": ('telemetryEvent("overview_turn:pressed")', 'telemetryOnce("overview_turn:opened_turned")'),
        "views/purelive.js": ('telemetryOnce("overview_turn:tracker_turned")',),
        "lights_panel.js": ('event:"app_page:opened"', 'event:`atlas_layout_src:${this._layoutAsked() === layout ? "link" : "house"}`'),
    }
    for f, calls in sent.items():
        src = (_WWW / f).read_text(encoding="utf-8")
        for c in calls:
            assert c in src, (f, c)
    for e in ("overview_turn:pressed", "overview_turn:opened_turned", "overview_turn:tracker_turned", "app_page:opened",
              "atlas_layout_src:link", "atlas_layout_src:house"):
        assert T.event_allowed(e), e


# ── the told lists ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_telemetry_s_own_list_names_every_family():
    names = [n for n in dir(T) if n.endswith("_EVENTS") and isinstance(getattr(T, n), frozenset)]
    assert len(names) > 80
    assert [n for n in names if n not in T.__doc__ and n != "OPTIN_COMPLETE_EVENTS"] == []


# env keys the README told in plain words before 2026-12-25 (its env bullet), by key; every other env key a report can
# carry is named in backticks in the README's list.
_TOLD_IN_WORDS = {"scanners", "scanner_kinds", "scanner_types", "scanner_names", "scanner_floors", "scanner_state", "scan_modes",
                  "scan_modes_requested", "floors", "rooms", "placed_lights", "placed_by_domain", "light_type_overrides_by_kind",
                  "walls", "maps", "maps_www", "scanner_positions", "beacon_positions", "calibration_points",
                  "calibration_auto_points", "calibration_no_floor", "floors_with_height", "rooms_with_height",
                  "scanners_with_z", "irks", "followed", "findmy", "object_history_days", "ble_max_age_s", "objects_total",
                  "objects_identified", "objects_by_kind", "object_detail", "integrations", "split_levels", "room_surfaces",
                  "stairs", "install_age", "presence_cfg", "plans", "ai", "mapping", "energy"}


def test_the_readme_names_every_env_key_a_report_carries():
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    listed = readme[readme.index("the complete list:"):readme.index("**Never**")]
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data.update(atlas_layout_homes=True)
    keys = set(T.build_payload(h)["env"]) | {"wall_classes", "linked_walls", "inverted_walls", "nested_rooms", "outdoor_rooms",
                                             "room_connections", "radars_linked", "parked_things", "ripple", "room_walk",
                                             "heldout", "location_truth", "guest", "vacation", "channel",
                                             "phone_tag_waiting"}
    missing = sorted(k for k in keys - _TOLD_IN_WORDS if f"`{k}`" not in listed)
    assert missing == [], missing
    assert "every `*_EVENTS` list in `telemetry.py`" in listed


# Each kind of data, in plain words, the same in every told list (the README's list, the manual's chapter 24 and its
# page, the Settings text and the Overview's ask). The branches in work that ship in the same stable are told here too.
_KINDS = {
    "README.md": ("`channel`", "graphics chip's maker", "what positioning did, as counts", "in dB bands", "how far off the plan was",
                  "`security_ask`", "key reader", "Walk for true positions", "per layout", "how many alerts the house has and how they are addressed", "how many were sent",
                  "how many old phone tags were replaced at the update (once)", "how many automations or scripts still name an old phone tag",
                  "had to wait for Home Assistant or PadSpan's alerts to start", "which way, as numbers (in `usage`)",
                  "how long a reading stays shown",
                  "reached anyone", "phone, watch and tablet"),
    "docs/manual/24-privacy.md": ("stable or beta", "graphics chip's maker", "what\nPadSpan's positioning did, as counts",
                                  "as bands, never a size or a place", "Enhanced security question", "the key reader",
                                  "by layout", "whether a notice\nreached anyone", "how many were sent, as numbers", "old phone tags were replaced at the update",
                                  "how long a reading stays shown", "for phones, watches and tablets"),
    "custom_components/padspan_ha/www/padspan-ha/views/settings.js": (
        "phones, watches and tablets by kind", "graphics chip's maker", "how smoothly its pages draw", "what positioning did, as counts",
        "as bands", "security question asked once at the first run", "stable release or a beta", "by layout", "the key reader",
        "how many alerts the house has and how they are addressed, and how many were sent, as numbers (never who or where)",
        "whether a notice reached anyone",
        "how many old phone tags were replaced at the update and how many automations or scripts still name an old one",
        "how long a reading stays shown"),
    "custom_components/padspan_ha/www/padspan-ha/panel.js": ("phones by kind and how well each is followed",
                                                             "browser and graphics chip maker"),
}


@pytest.mark.parametrize("path", sorted(_KINDS))
def test_every_told_list_says_each_kind(path):
    text = (_ROOT / path).read_text(encoding="utf-8")
    for words in _KINDS[path]:
        assert words in text, (path, words)
    # The phone-key rule's withheld-key counts are not sent in this stable (the review's A1): no told list says so.
    assert "withheld from" not in text and "not administrators" not in text and "not an\nadministrator" not in text, path


def test_the_readmes_phrases_are_its_own():
    # A phrase above that the README already had says the kind (health.phones: "each phone, watch and tablet"; the
    # busiest screen's minutes); the README's block of 2026-12-25 says the rest.
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    assert "each phone, watch and tablet" in readme and "how many minutes the house's busiest single screen" in readme


def test_the_site_page_is_the_manual_s_and_the_settings_text_is_in_four_languages():
    page = (_ROOT / "site" / "manual" / "privacy" / "index.html").read_text(encoding="utf-8")
    assert "graphics chip" in page and "Enhanced security question" in page
    de = (_ROOT / "site" / "manual" / "privacy" / "de" / "index.html").read_text(encoding="utf-8")
    assert "Grafikchips" in de and "Erweiterten Sicherheit" in de
    src = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    key = json.loads(re.search(r'\n      t\(("Opt in to send the developer an anonymous usage report(?:[^"\\]|\\.)*")\)', src).group(1))
    assert "// i18n part: tracking3" in src[src.index("Opt in to send the developer") - 200:src.index("Opt in to send the developer")]
    for lang, words in (("de", ("Grafikchips", "Erweiterten Sicherheit", "Schlüsselleser", "stabile Version oder eine Beta",
                                "wie sie adressiert sind", "alte Handy-Tags")),
                        ("fr", ("puce graphique", "Sécurité renforcée", "lecteur de clés", "version stable ou une bêta",
                                "comment elles sont adressées", "anciens tags de téléphone")),
                        ("nl", ("grafische chip", "Verbeterde beveiliging", "sleutellezer", "stabiele versie of een bèta",
                                "hoe ze geadresseerd zijn", "oude telefoontags"))):
        three = json.loads((_WWW / "i18n" / lang / "tracking3.json").read_text(encoding="utf-8"))
        one = json.loads((_WWW / "i18n" / lang / "tracking.json").read_text(encoding="utf-8"))
        assert key in three and not any(k.startswith("Opt in to send the developer") for k in one), lang
        for w in words:
            assert w in three[key], (lang, w)
        panel = json.loads((_WWW / "i18n" / lang / "panel.json").read_text(encoding="utf-8"))
        assert any(k.startswith("Opt in and once a day") and "graphics chip maker" in k for k in panel), lang


# ── the reader ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_reader_prints_every_new_count_and_the_install_base_names_each():
    S = _summary()
    shown = (S.OPTIN_COMPLETE_KEYS | {k for k, _ in S._CLEAN_RULE} | set(S._SCAN_HISTORY) | set(S._FLOOR_STACK)  # noqa: SLF001
             | {k for k, _ in S._SCREEN_KINDS} | {k for k, _ in S._RADAR} | {k for k, _ in S._CLOSED_DOORS})  # noqa: SLF001
    assert T.OPTIN_COMPLETE_EVENTS <= shown, sorted(T.OPTIN_COMPLETE_EVENTS - shown)
    assert {k for k, _ in S._CAL_BACKUP} == T.CAL_BACKUP_EVENTS  # noqa: SLF001
    assert {k for k, _ in S._KEY_READER} == T.KEY_READER_EVENTS  # noqa: SLF001
    assert {k for k, _ in S._IPHONE_APP} == T.IPHONE_APP_EVENTS  # noqa: SLF001
    assert {k for k, _ in S._HOUSE_NOTICE} == T.HOUSE_NOTICE_EVENTS  # noqa: SLF001
    assert S._CHANNELS == T.CHANNEL_WORDS  # noqa: SLF001
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    for e in sorted(T.OPTIN_COMPLETE_EVENTS - T.HOUSE_NOTICE_EVENTS - T.SCAN_SHOWN_EVENTS):
        assert f'"{e}":' in ib, e
    assert "W_EVENT[`house_notice:${k}:${r}`]" in ib


def test_a_report_from_before_the_channel_says_it_by_its_version():
    S = _summary()
    assert S.channel_of({"version": "0.38.360", "env": {}}) == "stable"
    assert S.channel_of({"version": "0.38.375", "env": {}}) == "beta"
    assert S.channel_of({"version": "0.38.360", "env": {"channel": "beta"}}) == "beta"
    assert S.channel_of({"version": "0.38.376", "env": {"channel": "nightly"}}) == "beta"
    assert "0.38.360" in S._STABLE_BEFORE_CHANNEL and "0.38.359" not in S._STABLE_BEFORE_CHANNEL  # noqa: SLF001


def _sample_reports():
    """The tests' sample house's report, with every new word, and a stable house's beside it."""
    h = _hass()
    for e in sorted(T.OPTIN_COMPLETE_EVENTS):
        T.bump(h, e)
    for e in ("radar_distance:placed", "closed_doors:held", "nonadmin_trimmed", "house3d_show:show:ripple_links",
              "client_screen:kind_desktop", "client_screen:res_4k", "wall_screen:atlas:kiosk", "robot_dwell:link_refused"):
        T.bump(h, e)
    beta = T.build_payload(h)
    beta["env"]["channel"] = "beta"      # a tester's house, whatever this checkout's build_info.CHANNEL says
    beta["env"]["heldout"] = {"knn_room": "70_85", "sp_room": "50_70", "knn_unplaced": "0", "sp_unplaced": "6_10",
                              "better": "knn"}
    beta["errors"] = {"WARNING:telemetry": 2}
    stable = json.loads(json.dumps(beta))
    stable.update(install_id="1f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f61", version="0.38.360", usage={"overview_turn:pressed": 4},
                  errors={"WARNING:telemetry": 1, "ERROR:ws_maps": 3})
    stable["env"].pop("channel")
    return beta, stable


def test_the_reader_splits_by_channel_and_prints_the_new_sections(tmp_path, capsys, monkeypatch):
    S = _summary()
    beta, stable = _sample_reports()
    day = __import__("datetime").date.today().isoformat()
    (tmp_path / f"{day}.jsonl").write_text("\n".join(json.dumps({"report": r, "recv_day": day}) for r in (beta, stable)) + "\n",
                                           encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["telemetry_summary.py", str(tmp_path)])
    assert S.main() == 0
    out = capsys.readouterr().out
    assert "2 installs, 2 install-days, last 30 days (stable 1, beta 1)" in out
    assert "Channels: the stable's houses and the testers'" in out
    assert re.search(r"stable\s+1 installs \(0 said so themselves\)", out) and re.search(r"beta\s+1 installs \(1 said so themselves\)", out)
    assert re.search(r"telemetry\)?\s+3\s+2 installs\s+\(1 stable / 1 beta\)", out.replace("WARNING:telemetry", "telemetry)"))
    assert re.search(r"ERROR:ws_maps\s+3\s+1 installs\s+\(1 stable / 0 beta\)", out)
    assert re.search(r"⟳ 90° pressed\s+5\s+2 installs", out)
    for title in ("Screens PadSpan runs on", "A radar's distance: ", "Closed doors are walls: on in", "Enhanced security: on in",
                  "What a robovac clean may teach", "The house's own held-out test: 2 installs", "The key reader (a spare iPhone)",
                  "The iPhone app: its page, Walk for true positions", "Backups before calibration changes",
                  "Notices about the house", "Reports too full for every usage count"):
        assert title in out, title
    assert "spatial spots not placed     6_10 2" in out
    monkeypatch.setattr("sys.argv", ["telemetry_summary.py", str(tmp_path), "--channel", "stable"])
    assert S.main() == 0
    out = capsys.readouterr().out
    assert "1 installs, 1 install-days, last 30 days, stable only (stable 1, beta 0)" in out
    assert re.search(r"⟳ 90° pressed\s+4\s+1 installs", out)
    keys = out.split("The key reader (a spare iPhone)")[1].split("The iPhone app")[0]
    assert "none reported" in keys                                   # the beta house's counts are not the stable's
    for s in _SECRETS:
        assert s not in out, s
