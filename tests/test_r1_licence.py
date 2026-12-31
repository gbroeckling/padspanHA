# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The buy-path plan's app step, R1 (the owner's plan and decisions of 2026-12-04/05), against the money audit's
findings (A<audit>.<item>):

    the usage report's lock lets go only on the licence server's report_free: true; a trial or tester key typed in by
    hand locks it, and asks for the opt-in first (A4.1, A4.9, A2.23)
    a valid answer without the key's plan and date (the backup server's) changes nothing stored, and key entry with
    one says the busy line (A4.3, A4.16)
    one trial per home: none offered or started again, and a trial start never drops a kept add-on key (A4.4, A4.5)
    a restore never brings back a key the licence server refused (A4.6)
    an answer that is no JSON object is no answer (A4.14)
    only the server's known refusals act, a copy of a home among them, after the grace any key gets, with its
    Settings line (A4.10, A4.2, A2.7)
    the pair price only while the pair runs (A4.13; tests/test_free_basics_dec1.py runs the panel's side)
    the buy links: the licence server's Buy link with the key's reference, never a PayPal URL the panel builds
    the field signals: licence:report_lock_freed, licence:refusal:<status>, licence:bare_answer_kept,
    addons:buy_ref_opens (usage counters, which server/telemetry.php takes)

The panel's half runs under node: tests/js/r1_licence.mjs.
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import licence
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.settings_store import licence_key_hash as H
from tests.test_addons import ANSWER, KEY, LATER, _St, _wire

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "padspan_ha"
_WWW = _PKG / "www" / "padspan-ha"
TRIAL_KEY = "PSPAN-TRIA-LKEY-AAAA-BBBB"
PRO = {"valid": True, "status": "active", "plan": "pro", "tier": "pro", "expires_at": "2027-12-05 00:00:00"}


@pytest.fixture
def signals(monkeypatch):
    """The usage report's counts, as bumped (each word must be one the report takes)."""
    got: list[str] = []

    def _bump(hass, event, n=1):
        assert T.event_allowed(event), event
        got.append(event)
        return True
    monkeypatch.setattr(T, "bump", _bump)
    return got


def _hass(data):
    st = _St(data)
    return SimpleNamespace(data={DOMAIN: {DATA_SETTINGS: st}}), st


def _check(monkeypatch, stored, answer):
    from custom_components.padspan_ha.update_check import _revalidate_license
    hass, st = _hass(stored)
    session = _wire(monkeypatch, answer)
    asyncio.run(_revalidate_license(hass))
    return st.data, session


def _activate(monkeypatch, stored, answer, key=TRIAL_KEY, report_on=True):
    from custom_components.padspan_ha import ws_forensics as F
    session = _wire(monkeypatch, answer)
    monkeypatch.setattr(F, "_invalidate_snapshot_cache", lambda hass: None)
    monkeypatch.setattr(F, "_get_settings", lambda hass, connection=None: {})
    monkeypatch.setattr(T, "enabled", lambda hass: report_on)
    hass, st = _hass(stored)
    conn = MagicMock()
    asyncio.run(F.ws_forensics_license_activate(hass, conn, {"id": 1, "key": key}))
    return st.data, conn.send_result.call_args.args[1], session


def _days(n: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=n)).strftime("%Y-%m-%d %H:%M:%S")


# ── The usage report's lock (A4.1, A4.9, A2.23) ─────────────────────────────────

def test_a_free_key_bought_in_place_frees_the_report_only_on_report_free(monkeypatch, signals) -> None:
    """A trial (or a tester's, or a free year's) key bought in place keeps its key, so the lock (that key's hash) held
    the report on for the whole paid term, to 2099 for lifetime. It lets go when the licence server says the term is
    paid for, and only then: a Pro plan alone is not proof of payment."""
    locked = {"forensics_license_key": TRIAL_KEY, "forensics_license_expires": _days(60), "license_tier": "pro",
              "license_plan": "trial", "license_is_trial": True, "report_locked_key": H(TRIAL_KEY), "telemetry_enabled": True}
    from custom_components.padspan_ha.settings_store import report_locked_until
    data, _ = _check(monkeypatch, dict(locked), {**PRO, "expires_at": "2099-12-31 23:59:59", "plan": "lifetime"})
    assert data["report_locked_key"] == H(TRIAL_KEY) and report_locked_until(data), "no report_free: still locked"
    assert "licence:report_lock_freed" not in signals
    for not_true in ("true", 1, None, False):
        data, _ = _check(monkeypatch, dict(locked), {**PRO, "report_free": not_true})
        assert data["report_locked_key"] == H(TRIAL_KEY), not_true
    data, _ = _check(monkeypatch, dict(locked), {**PRO, "expires_at": "2099-12-31 23:59:59", "plan": "lifetime", "report_free": True})
    assert data["report_locked_key"] == "" and report_locked_until(data) == "" and data["license_is_trial"] is False
    assert signals.count("licence:report_lock_freed") == 1
    # A lock held by another key (or none) is not this answer's to free.
    data, _ = _check(monkeypatch, {**locked, "report_locked_key": H("PSPAN-OTHER")}, {**PRO, "report_free": True})
    assert data["report_locked_key"] == H("PSPAN-OTHER")
    # The same key entered again, now paid for, frees it too.
    data, result, _ = _activate(monkeypatch, dict(locked), {**PRO, "report_free": True})
    assert result["ok"] is True and data["report_locked_key"] == ""
    data, result, _ = _activate(monkeypatch, dict(locked), PRO)
    assert result["ok"] is True and data["report_locked_key"] == H(TRIAL_KEY)


def test_a_trial_key_typed_in_asks_for_the_opt_in_and_locks_the_report(monkeypatch, signals) -> None:
    """A trial key started elsewhere and typed in here skipped the opt-in (only a tester key needed it)."""
    trial = {"valid": True, "status": "active", "plan": "trial", "tier": "pro", "expires_at": _days(80)}
    data, result, _ = _activate(monkeypatch, {}, trial, report_on=False)
    assert result.get("status") == "report_off", result
    from custom_components.padspan_ha.ws_forensics import TRIAL_KEY_REPORT_OFF
    assert result == {"ok": False, "valid": False, "status": "report_off", "message": TRIAL_KEY_REPORT_OFF}
    assert "forensics_license_key" not in data, "nothing stored"
    data, result, _ = _activate(monkeypatch, {}, trial, report_on=True)
    assert result["ok"] is True and data["report_locked_key"] == H(TRIAL_KEY) and data["license_is_trial"] is True
    assert data["license_trial_had"] is True, "one trial per home: this home has had its trial"
    # A tester key as before; a Pro key locks nothing.
    data, result, _ = _activate(monkeypatch, {}, {**trial, "plan": "tester"}, report_on=False)
    assert result["status"] == "report_off" and "tester key" in result["message"]
    data, _, _ = _activate(monkeypatch, {"report_locked_key": H("PSPAN-OLD")}, PRO, report_on=False)
    assert data["report_locked_key"] == "" and "license_trial_had" not in data
    # Both sentences of the trial's are already the panel's (no new words): trial_start's first, a tester key's last.
    src = (_PKG / "ws_forensics.py").read_text(encoding="utf-8")
    assert TRIAL_KEY_REPORT_OFF.split(". Turn")[0] + "." in src.replace(TRIAL_KEY_REPORT_OFF, "")
    assert TRIAL_KEY_REPORT_OFF.endswith(" Turn it on, then enter the key again.")


# ── A bare answer (A4.3, A4.16) and one that is no object (A4.14) ──────────────

def test_a_bare_answer_at_the_daily_check_changes_nothing(monkeypatch, signals) -> None:
    """The backup server answers a home it knows with {"valid": true} and nothing more: what this home was told (a
    refusal, a homes warning) stays, as the key's tier, add-ons and date do."""
    warn = {"warning": "reports_off", "grace_until": "2026-12-20T00:00:00Z", "off_labels": ["Cabin"]}
    stored = {**KEY, "forensics_license_expires": LATER, "license_plan": "addons", "license_home_status": "activation_limit",
              "license_homes_warning": warn, "license_home_token": "h" * 32}
    for bare in ({"valid": True}, {"valid": True, "tier": "pro"}, {"valid": True, "expires_at": "2099-12-31"},
                 {"valid": True, "plan": "pro"}):
        data, _ = _check(monkeypatch, dict(stored), bare)
        assert data == stored, bare
    assert signals == ["licence:bare_answer_kept"] * 4


def test_key_entry_with_an_incomplete_answer_says_busy_and_stores_nothing(monkeypatch, signals) -> None:
    """Re-entering an add-on key while the backup answered {"valid": true} made it Pro with no end."""
    stored = {**KEY, "forensics_license_expires": LATER, "license_plan": "addons", "license_home_token": "h" * 32}
    for answer in ({"valid": True}, {"valid": True, "plan": "addons"}, {"valid": True, "expires_at": LATER}, [1, 2], "ok", 7):
        data, result, _ = _activate(monkeypatch, dict(stored), answer, key=KEY["forensics_license_key"])
        assert result == {"ok": False, "status": "busy"}, answer
        assert data == stored and licence.key_tier(data) == "free", answer
    assert [w for w in signals if w.startswith("licence:")] == ["licence:bare_answer_kept"] * 6
    # The panel says it in its own words (the owner's, decision 1d) in four languages.
    busy = "The licence server didn't answer in full. Nothing was changed; please try again in a few minutes."
    assert f'busy: () => t("{busy}")' in (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    approved = {
        "de": "Der Lizenzserver hat nicht vollständig geantwortet. Es wurde nichts geändert; bitte versuch es in ein paar Minuten noch einmal.",
        "fr": "Le serveur de licences n’a pas répondu entièrement. Rien n’a été modifié ; réessayez dans quelques minutes.",
        "nl": "De licentieserver gaf geen volledig antwoord. Er is niets veranderd; probeer het over een paar minuten opnieuw.",
    }
    for lang, words in approved.items():
        assert json.loads((_WWW / "i18n" / lang / "features.json").read_text(encoding="utf-8"))[busy] == words, lang


def test_an_answer_that_is_no_object_is_no_answer(monkeypatch, signals) -> None:
    from custom_components.padspan_ha import licence_homes as LH
    hass, _ = _hass({})
    _wire(monkeypatch, [{"valid": True}])
    with pytest.raises(ValueError):                     # licence_homes.IncompleteAnswer
        asyncio.run(LH.call(hass, "validate", "PSPAN-X"))
    # The daily check: as when the server can't be reached, nothing changes and nothing raises.
    for odd in ([], "valid", 3, None):
        data, _ = _check(monkeypatch, {**KEY, "forensics_license_expires": LATER}, odd)
        assert data == {**KEY, "forensics_license_expires": LATER}, odd


# ── One trial per home (A4.4, A4.5) ───────────────────────────────────────────

def _start(monkeypatch, stored):
    from custom_components.padspan_ha import ws_forensics as F
    session = _wire(monkeypatch, {"ok": True, "key": TRIAL_KEY, "tier": "pro", "expires_at": _days(90), "days_left": 90})
    monkeypatch.setattr(T, "enabled", lambda hass: True)
    monkeypatch.setattr(F, "_invalidate_snapshot_cache", lambda hass: None)
    monkeypatch.setattr(F, "_get_settings", lambda hass, connection=None: {})
    hass, st = _hass(stored)
    conn = MagicMock()
    asyncio.run(F.ws_trial_start(hass, conn, {"id": 1, "email": "a@b.ca"}))
    return st.data, conn.send_result.call_args.args[1], session


def test_a_home_that_had_its_trial_is_neither_offered_nor_given_another(monkeypatch) -> None:
    from custom_components.padspan_ha.update_check import _revalidate_license
    # An add-on key's home starts its trial: the trial is noted, and the add-on key kept aside.
    addon = {**KEY, "forensics_license_expires": LATER, "license_plan": "addons"}
    data, result, _ = _start(monkeypatch, dict(addon))
    assert result["ok"] is True and data.get("license_trial_had") is True
    from custom_components.padspan_ha.settings_store import trial_had
    from custom_components.padspan_ha.ws_forensics import TRIAL_USED
    # The trial ends and the add-on key comes back: the home still had its trial.
    ended = {**data, "forensics_license_expires": _days(-20)}
    hass, st = _hass(ended)
    _wire(monkeypatch, lambda body: ANSWER if body["key"] == KEY["forensics_license_key"] else
          {"valid": True, "status": "active", "plan": "trial", "tier": "pro", "expires_at": _days(-20)})
    asyncio.run(_revalidate_license(hass))
    assert st.data["forensics_license_key"] == KEY["forensics_license_key"] and st.data["license_addons_kept"] == {}
    assert trial_had(st.data) is True
    # A second start is refused here, without asking the licence server (its own words for it).
    data, result, session = _start(monkeypatch, dict(st.data))
    assert result == {"ok": False, "status": "trial_exhausted", "message": TRIAL_USED}
    assert not session.post.called and data["forensics_license_key"] == KEY["forensics_license_key"]
    # A trial from before this rule, seen at the daily check, is noted too.
    data, _ = _check(monkeypatch, {"forensics_license_key": TRIAL_KEY, "forensics_license_expires": _days(30)},
                     {"valid": True, "plan": "trial", "tier": "pro", "expires_at": _days(30)})
    assert data["license_trial_had"] is True
    # The panel is told, never offers it (tests/js/r1_licence.mjs), and a restore or a reset keeps it.
    from custom_components.padspan_ha.settings_store import trial_state_kept
    assert trial_state_kept({"license_trial_had": True}, {})["license_trial_had"] is True
    assert trial_state_kept({}, {"license_is_trial": True})["license_trial_had"] is True
    assert "license_trial_had" not in trial_state_kept({}, {})


def test_the_rooms_helper_offers_no_second_trial(monkeypatch) -> None:
    """The rooms helper's copy of trialOfferable (ai_wizard.trial_offerable) read no trial_had: an add-on key's home after
    its trial was offered the helper for a trial its card then didn't show, an intro with nothing in it (review of R1)."""
    from custom_components.padspan_ha import ai_wizard as W
    from tests.test_ai_wizard import _NOW, _stuck_house
    monkeypatch.setattr(licence, "edition", lambda: "full")
    h = _stuck_house()
    s = h.data[DOMAIN][DATA_SETTINGS].data
    s.update({**KEY, "forensics_license_expires": LATER, "license_plan": "addons"})
    f = W.facts(h, now=_NOW)
    assert f["tier"] == "free" and f["trial_offerable"] is True and W.offer_reason(f, "push") == "offer"
    s["license_trial_had"] = True
    f = W.facts(h, now=_NOW)
    assert f["trial_offerable"] is False and W.offer_reason(f, "push") == "no_pro_path"


def test_a_trial_that_ended_before_this_update_still_counts(monkeypatch) -> None:
    """An install whose trial ended before it noted license_trial_had: the trial's end card it was shown, or its No
    thanks (views/trial_end.js, only ever to a trial key), is the record of that trial (review of R1)."""
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS, trial_had
    from custom_components.padspan_ha.ws_forensics import TRIAL_USED
    assert trial_had(dict(DEFAULT_SETTINGS)) is False
    for flag in ("trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks"):
        assert trial_had({**DEFAULT_SETTINGS, flag: True}) is True, flag
        data, result, session = _start(monkeypatch, {**KEY, "forensics_license_expires": LATER, flag: True})
        assert result == {"ok": False, "status": "trial_exhausted", "message": TRIAL_USED} and not session.post.called
        assert data["forensics_license_key"] == KEY["forensics_license_key"]


def test_a_trial_start_never_drops_a_kept_add_on_key(monkeypatch) -> None:
    """A second start while a key that kept an add-on key aside runs (a Pro invite's year) dropped the kept key."""
    kept = {k: v for k, v in {**KEY, "forensics_license_expires": LATER}.items() if k in licence.ADDON_KEY_FIELDS}
    invite_year = {"forensics_license_key": "PSPAN-INVI-TEKE-Y000-0001", "forensics_license_expires": _days(200),
                   "license_tier": "pro", "license_plan": "pro", "license_addons_kept": kept}
    data, result, _ = _start(monkeypatch, invite_year)
    assert result["ok"] is True and data["license_addons_kept"] == kept


# ── A restore never brings a refused key back (A4.6) ───────────────────────────

def _restore(monkeypatch, live, in_backup):
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import SETTINGS_STORE_KEY
    from tests.test_conversion import _FakeStore, _run
    from tests.test_telemetry import _hass as _thass
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    bk = {"backups": [{"id": "bk1", "created_at": "2026-11-01T00:00:00+00:00", "version": "0.38.300", "note": "",
                       "map_images": {}, "stores": {SETTINGS_STORE_KEY: {"quiet_mode": True, **in_backup}}}]}

    async def _load(_h):
        return bk
    monkeypatch.setattr(ws_backup, "_load_backups", _load)
    h = _thass()
    h.data[DOMAIN][DATA_SETTINGS].data.update(live)
    _run(ws_backup.ws_store_backup_restore(h, MagicMock(), {"id": 1, "backup_id": "bk1", "store_keys": [SETTINGS_STORE_KEY]}))
    after = h.data[DOMAIN][DATA_SETTINGS].data
    assert after["quiet_mode"] is True, "the restore did not run"
    return after


def test_restoring_an_older_backup_never_brings_a_refused_key_back(monkeypatch, signals) -> None:
    """Revoked = its date in the past, answered "expired": recorded here as ended now. An older backup holding the same
    key with its old date put that date back (14 days more each time), and one holding a refused key brought it back
    over another key."""
    key = "PSPAN-LIFE-TIME-0000-0001"
    revoked_now = datetime.now(timezone.utc).isoformat()
    live = {"forensics_license_key": key, "forensics_license_expires": revoked_now, "license_tier": "pro", "license_plan": "lifetime"}
    old = {"forensics_license_key": key, "forensics_license_expires": "2099-12-31 23:59:59", "license_tier": "pro",
           "license_plan": "lifetime"}
    after = _restore(monkeypatch, live, old)
    assert after["forensics_license_expires"] == revoked_now, "the same key: the live state is the latest word on it"
    # The daily check notes a key the server refuses as a key; a renewal forgets it.
    data, _ = _check(monkeypatch, dict(old), {"valid": False, "status": "expired", "expires_at": "2026-12-01 00:00:00"})
    assert data["license_refused_keys"] == [H(key)] and data.get("license_home_status", "") == ""
    assert "licence:refusal:expired" in signals
    again, _ = _check(monkeypatch, dict(data), {**PRO, "expires_at": "2099-12-31 23:59:59"})
    assert again["license_refused_keys"] == []
    # Another key since (here none working), and a backup with the refused one: it stays out.
    live2 = {"forensics_license_key": "PSPAN-NEWK-0000-0000-0002", "forensics_license_expires": _days(-30),
             "license_tier": "pro", "license_refused_keys": [H(key)]}
    after = _restore(monkeypatch, live2, old)
    assert after["forensics_license_key"] == "PSPAN-NEWK-0000-0000-0002" and after["license_refused_keys"] == [H(key)]
    # A key never refused here still comes back from a backup over a lapsed one, as before.
    after = _restore(monkeypatch, {**live2, "license_refused_keys": []}, old)
    assert after["forensics_license_key"] == key


def test_a_restore_keeps_the_live_report_lock_for_the_same_key(monkeypatch) -> None:
    """The same key in both: the usage report's lock is the live one's (review of R1). A lock freed since the backup (the
    licence server's report_free) stays freed, and one held now stays held."""
    base = {"forensics_license_key": TRIAL_KEY, "forensics_license_expires": _days(60), "license_tier": "pro",
            "license_plan": "pro"}
    after = _restore(monkeypatch, {**base, "report_locked_key": "", "telemetry_enabled": True},
                     {**base, "report_locked_key": H(TRIAL_KEY), "telemetry_enabled": False})
    assert after["report_locked_key"] == "", "the backup's lock came back"
    after = _restore(monkeypatch, {**base, "report_locked_key": H(TRIAL_KEY), "telemetry_enabled": True},
                     {**base, "report_locked_key": "", "telemetry_enabled": False})
    assert after["report_locked_key"] == H(TRIAL_KEY) and after["telemetry_enabled"] is True


# ── The refusals (A4.10) and a copy of a home (A4.2, A2.7) ─────────────────────

def test_only_the_servers_known_refusals_act(monkeypatch, signals) -> None:
    stored = {"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01 00:00:00",
              "license_tier": "pro", "license_plan": "pro", "license_home_status": "removed"}
    for odd in ("revoked", "maintenance", "", None):
        data, _ = _check(monkeypatch, dict(stored), {"valid": False, "status": odd, "message": "?"})
        assert data == stored, odd
    assert signals == ["licence:refusal:other"] * 4
    assert set(licence.REFUSALS) == {"expired", "invalid", "removed", "homes_frozen", "activation_limit",
                                     "needs_all_reports", "needs_report", "activation_rate"}
    assert licence.NOT_A_REFUSAL == ("needs_update",)


@pytest.mark.parametrize("status", ["needs_report", "activation_rate"])
def test_a_home_the_key_does_not_count_loses_pro_after_the_grace(monkeypatch, signals, status) -> None:
    """The owner's rule (2026-12-04): a copy of a home is treated as a refusal. It kept Pro for good."""
    from custom_components.padspan_ha.ws_common import PRO_GRACE_DAYS, _pro_expiry_state
    stored = {"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01 00:00:00",
              "license_tier": "pro", "license_plan": "pro"}
    hass, st = _hass(dict(stored))
    from custom_components.padspan_ha.update_check import _revalidate_license
    _wire(monkeypatch, {"valid": False, "status": status, "expires_at": "2027-10-01 00:00:00"})
    asyncio.run(_revalidate_license(hass))
    ends = datetime.fromisoformat(st.data["forensics_license_expires"].replace(" ", "T"))
    ends = ends if ends.tzinfo else ends.replace(tzinfo=timezone.utc)
    assert abs((ends - datetime.now(timezone.utc)).total_seconds()) < 60, "ended now"
    assert st.data["license_home_status"] == status and _pro_expiry_state(hass)["active"] is True, "the grace runs"
    state = _pro_expiry_state(hass)
    assert datetime.fromisoformat(state["stops_at"]) - ends == timedelta(days=PRO_GRACE_DAYS)
    asyncio.run(_revalidate_license(hass))
    assert datetime.fromisoformat(st.data["forensics_license_expires"]) == ends, "a repeat never stretches the grace"
    assert signals == [f"licence:refusal:{status}"] * 2
    # A trial on such a home keeps its add-on key aside until the grace is over, as for any key's end.
    kept = {k: v for k, v in {**KEY, "forensics_license_expires": LATER}.items() if k in licence.ADDON_KEY_FIELDS}
    hass, st = _hass({"forensics_license_key": TRIAL_KEY, "forensics_license_expires": _days(30), "license_tier": "pro",
                      "license_is_trial": True, "license_addons_kept": kept})
    _wire(monkeypatch, {"valid": False, "status": status})
    asyncio.run(_revalidate_license(hass))
    assert st.data["forensics_license_key"] == TRIAL_KEY and st.data["license_addons_kept"] == kept
    # Settings says it in place of "expired" (tests/js/r1_licence.mjs), the owner's words in four languages.
    got = {lang: json.loads((_WWW / "i18n" / lang / "features.json").read_text(encoding="utf-8")).get(COPY_STOPS)
           for lang in ("de", "fr", "nl")}
    assert got == {lang: {"one": w[0], "other": w[1]} for lang, w in COPY_WORDS[COPY_STOPS].items()}, got


def test_turning_the_report_on_in_a_home_not_yet_counted_keeps_its_grace(monkeypatch, signals) -> None:
    """The copy-home story's second step (review of round 4): a third home refused needs_report, its 14 days running,
    turns its report on while the key's first two keep theirs off. The licence server's newcomer path answers
    needs_all_reports without homes_grace_until (license/index.php: only a counted home past its reports grace gets
    that). This home never had the server's 14 days, so its own grace keeps running; it is not ended at once."""
    from custom_components.padspan_ha.ws_common import _pro_expiry_state
    from custom_components.padspan_ha.update_check import _revalidate_license
    hass, st = _hass({"forensics_license_key": "PSPAN-AAAA", "forensics_license_expires": "2027-10-01 00:00:00",
                      "license_tier": "pro", "license_plan": "pro"})
    _wire(monkeypatch, {"valid": False, "status": "needs_report", "expires_at": "2027-10-01 00:00:00"})
    asyncio.run(_revalidate_license(hass))
    ends = st.data["forensics_license_expires"]
    stops = _pro_expiry_state(hass)["stops_at"]
    newcomer = {"valid": False, "status": "needs_all_reports", "expires_at": "2027-10-01 00:00:00",
                "homes_warning": "reports_off", "homes_off_labels": ["Cabin", "Shop"]}
    for _ in range(2):                                  # and the next daily check's same answer
        _wire(monkeypatch, newcomer)
        asyncio.run(_revalidate_license(hass))
        assert st.data["license_home_status"] == "needs_all_reports"
        assert st.data["forensics_license_expires"] == ends, "the grace already running is kept"
        assert _pro_expiry_state(hass)["active"] is True and _pro_expiry_state(hass)["stops_at"] == stops
    # A counted home past the server's own 14 days (homes_grace_until in the answer) still ends now.
    _wire(monkeypatch, {**newcomer, "homes_grace_until": "2026-11-06T19:05:43Z"})
    asyncio.run(_revalidate_license(hass))
    assert _pro_expiry_state(hass)["active"] is False


# ── The pair price, and the buy links ───────────────────────────────────────────

def test_the_payload_says_which_add_ons_run_and_the_keys_reference_never_the_key() -> None:
    from custom_components.padspan_ha.ws_common import _get_settings
    now = datetime.now(timezone.utc)
    data = {"forensics_license_key": "PSPAN-MAPS-0000-0000-0001", "license_tier": "free", "license_plan": "addons",
            "license_addons": ["maps"], "license_addons_until": {"maps": (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"),
                                                                "audio": _days(300)},
            "forensics_license_expires": _days(300), "license_refused_keys": [H("PSPAN-X")], "license_trial_had": True}
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=data)}}
    out = _get_settings(hass)
    assert "maps" in out["addons_licensed"] and out["addons_running"] == ["audio"], "ended 3 days ago: in its grace, not running"
    ref = hashlib.sha256(b"padspan-pay|PSPAN-MAPS-0000-0000-0001").hexdigest()[:20]
    assert out["license_pay_ref"] == ref == licence.pay_ref(" pspan-maps-0000-0000-0001 ")
    assert out["trial_had"] is True and "license_trial_had" not in out and "license_refused_keys" not in out
    assert "PSPAN-MAPS" not in json.dumps(out) and H("PSPAN-X") not in json.dumps(out)
    hass.data[DOMAIN][DATA_SETTINGS].data = {}
    assert "license_pay_ref" not in _get_settings(hass) and licence.pay_ref("") == ""


def test_the_panel_builds_no_paypal_link() -> None:
    """Every buy in the panel goes through the licence server's Buy link (single items) or the site (lines naming
    several prices); no paypal.com URL anywhere in www/ (a Donate link would be the one exception, and there is none)."""
    found = []
    for p in _WWW.rglob("*"):
        if p.is_file() and p.suffix in (".js", ".json", ".html", ".css", ".mjs"):
            for m in re.finditer(r"paypal\.com[^\s\"'`)]*", p.read_text(encoding="utf-8", errors="replace"), re.I):
                if not m.group(0).lower().startswith("paypal.com/donate"):
                    found.append((str(p.relative_to(_WWW)), m.group(0)))
    assert not found, found
    ed = (_WWW / "views" / "editions.js").read_text(encoding="utf-8")
    assert 'export const BUY_LINK_URL = "https://traks.ca/license/";' in ed
    assert 'PRO_ITEMS = Object.freeze({ year: "padspan-pro-annual", pass: "padspan-pro-2year", lifetime: "padspan-pro-lifetime" })' in ed
    # No view links the site's Pro section without this key's reference (editions.js buyUrl).
    for p in (_WWW / "views").glob("*.js"):
        src = p.read_text(encoding="utf-8")
        assert not re.search(r"href:\s*(?:ED\.|EDITIONS\.)?BUY_URL\b", src), p.name
    assert not re.search(r"href:\s*EDITIONS\.BUY_URL\b", (_WWW / "panel.js").read_text(encoding="utf-8"))


# The licence server's side, copied from its 13g and 13r files (the Buy link, validate's refusals, report_free and the
# key reference): tests/fixtures/licence_server_13g.json says where from. Its price list is the repo's copy of the live
# one (tests/fixtures/catalogue.json, scripts/pull_catalogue.py; the deploy holds the live list to it): every window of
# 13g's copy, and the lifetime windows the server took on after it (Boxing Day, and for good from 2026-12-31).
_SERVER = json.loads((_ROOT / "tests" / "fixtures" / "licence_server_13g.json").read_text(encoding="utf-8"))
_LIST = json.loads((_ROOT / "tests" / "fixtures" / "catalogue.json").read_text(encoding="utf-8"))["catalogue"]["items"]


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _moments() -> list[str]:
    """Each edge of the price list's windows, a second before it and at it, a day of the beta and one in March."""
    edges = {w[k] for it in _LIST.values() for w in it["windows"] for k in ("from", "until") if w[k]}
    out = {"2026-12-10T12:00:00Z", "2027-03-01T12:00:00Z"}
    for e in edges:
        out |= {e, datetime.fromtimestamp(_ts(e) - 1, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return sorted(out)


@functools.cache
def _node() -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    res = subprocess.run([node, str(Path(__file__).parent / "js" / "r1_licence.mjs"), str(_WWW / "views"), json.dumps(_moments())],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, res.stdout[-2000:] + res.stderr[-2000:]
    got = json.loads(lines[-1])
    assert not got["failures"] and res.returncode == 0, got["failures"]
    return got["out"]


# The copy-home words as the owner approved them (2026-12-05, "Say what happened + the fix"), and their translations.
COPY_STOPS = "PadSpan Pro stops on this home in {n} days."
COPY_STOPPED = "PadSpan Pro has stopped on this home."
COPY_NEEDS_REPORT = ("Your key is already on two homes. To use it on more, turn on Help improve PadSpan in every home "
                     "that uses it.")
COPY_BACK = "Pro comes back here at the next daily check once every home has it on."
COPY_TURN_ON = "Turn on Help improve PadSpan"
COPY_RATE = "Your key was added to many new homes this month. This home can join once the month is over."
COPY_STILL_VALID = "Your key is still valid."
ADDONS_STOP = "Your PadSpan add-ons stop on this home in {n} days."
ADDONS_STOPPED = "Your PadSpan add-ons have stopped on this home."
HOMES_LIMIT = ("Your key is already on all its homes. Remove one below (from any home) and this one joins at its next "
               "daily check.")
HOMES_FROZEN = "Your key is paused for new homes. Reply to your licence email to sort it out."
HOMES_REMOVED = ("This home was removed from the key. Remove another home below (from any home) or reply to your licence "
                 "email to use it here.")
COPY_WORDS = {
    COPY_STOPS: {"de": ("PadSpan Pro endet in diesem Haushalt in {n} Tag.", "PadSpan Pro endet in diesem Haushalt in {n} Tagen."),
                 "fr": ("PadSpan Pro s’arrête dans cette maison dans {n} jour.", "PadSpan Pro s’arrête dans cette maison dans {n} jours."),
                 "nl": ("PadSpan Pro stopt in dit huis over {n} dag.", "PadSpan Pro stopt in dit huis over {n} dagen.")},
    COPY_STOPPED: {"de": "PadSpan Pro ist in diesem Haushalt beendet.", "fr": "PadSpan Pro s’est arrêté dans cette maison.",
                   "nl": "PadSpan Pro is in dit huis gestopt."},
    ADDONS_STOP: {"de": ("Deine PadSpan-Add-ons enden in diesem Haushalt in {n} Tag.", "Deine PadSpan-Add-ons enden in diesem Haushalt in {n} Tagen."),
                  "fr": ("Vos modules PadSpan s’arrêtent dans cette maison dans {n} jour.", "Vos modules PadSpan s’arrêtent dans cette maison dans {n} jours."),
                  "nl": ("Je PadSpan-add-ons stoppen in dit huis over {n} dag.", "Je PadSpan-add-ons stoppen in dit huis over {n} dagen.")},
    ADDONS_STOPPED: {"de": "Deine PadSpan-Add-ons sind in diesem Haushalt beendet.", "fr": "Vos modules PadSpan se sont arrêtés dans cette maison.",
                     "nl": "Je PadSpan-add-ons zijn in dit huis gestopt."},
    COPY_NEEDS_REPORT: {
        "de": "Dein Schlüssel ist schon in zwei Haushalten. Um ihn in weiteren zu nutzen, schalte „Hilf, PadSpan besser zu "
              "machen“ in jedem Haushalt ein, der ihn nutzt.",
        "fr": "Votre clé est déjà sur deux maisons. Pour l’utiliser sur d’autres, activez « Aidez à améliorer PadSpan » dans "
              "chaque maison qui l’utilise.",
        "nl": "Je sleutel staat al op twee huizen. Om hem op meer te gebruiken, zet je “Help PadSpan beter te maken” aan in "
              "elk huis dat hem gebruikt."},
    COPY_BACK: {"de": "Pro kommt hier bei der nächsten täglichen Prüfung zurück, sobald es in jedem Haushalt eingeschaltet ist.",
                "fr": "Pro revient ici à la prochaine vérification quotidienne dès que chaque maison l’a activé.",
                "nl": "Pro komt hier terug bij de volgende dagelijkse controle zodra elk huis het aan heeft."},
    COPY_TURN_ON: {"de": "„Hilf, PadSpan besser zu machen“ einschalten", "fr": "Activer « Aidez à améliorer PadSpan »",
                   "nl": "“Help PadSpan beter te maken” aanzetten"},
    COPY_RATE: {"de": "Dein Schlüssel kam diesen Monat zu vielen neuen Haushalten dazu. Dieser Haushalt kann dazukommen, sobald "
                      "der Monat vorbei ist.",
                "fr": "Votre clé a été ajoutée à beaucoup de nouvelles maisons ce mois-ci. Cette maison pourra la rejoindre une "
                      "fois le mois terminé.",
                "nl": "Je sleutel is deze maand bij veel nieuwe huizen gekomen. Dit huis kan erbij komen zodra de maand voorbij is."},
    HOMES_LIMIT: {"de": "Dein Schlüssel ist schon in allen seinen Haushalten. Entferne unten einen (von jedem Haushalt aus), dann "
                        "kommt dieser bei seiner nächsten täglichen Prüfung dazu.",
                  "fr": "Votre clé est déjà sur toutes ses maisons. Retirez-en une ci-dessous (depuis n’importe quelle maison) et "
                        "celle-ci la rejoint à sa prochaine vérification quotidienne.",
                  "nl": "Je sleutel staat al op al zijn huizen. Verwijder er hieronder een (vanaf elk huis) en dit huis komt erbij "
                        "bij zijn volgende dagelijkse controle."},
    HOMES_FROZEN: {"de": "Dein Schlüssel ist für neue Haushalte pausiert. Antworte auf deine Lizenz-E-Mail, um das zu klären.",
                   "fr": "Votre clé est en pause pour les nouvelles maisons. Répondez à votre e-mail de licence pour régler cela.",
                   "nl": "Je sleutel is gepauzeerd voor nieuwe huizen. Beantwoord je licentie-e-mail om het op te lossen."},
    HOMES_REMOVED: {"de": "Dieser Haushalt wurde vom Schlüssel entfernt. Entferne unten einen anderen Haushalt (von jedem Haushalt "
                          "aus) oder antworte auf deine Lizenz-E-Mail, um ihn hier zu nutzen.",
                    "fr": "Cette maison a été retirée de la clé. Retirez une autre maison ci-dessous (depuis n’importe quelle "
                          "maison) ou répondez à votre e-mail de licence pour l’utiliser ici.",
                    "nl": "Dit huis is van de sleutel verwijderd. Verwijder hieronder een ander huis (vanaf elk huis) of beantwoord "
                          "je licentie-e-mail om hem hier te gebruiken."},
}
# The update banner's words (panel.js, i18n/<lang>/panel.json): the card's where they are the same sentence.
BANNER_WORDS = {COPY_STOPPED: COPY_WORDS[COPY_STOPPED], COPY_TURN_ON: COPY_WORDS[COPY_TURN_ON],
                COPY_STILL_VALID: {"de": "Dein Schlüssel ist weiterhin gültig.", "fr": "Votre clé est toujours valide.",
                                   "nl": "Je sleutel is nog steeds geldig."}}


def test_the_copy_home_words_in_four_languages() -> None:
    """The licence card's words for a home the key doesn't count (i18n/<lang>/features.json) and the update banner's
    (panel.json), each the same translation where the sentence is the same."""
    for lang in ("de", "fr", "nl"):
        features = json.loads((_WWW / "i18n" / lang / "features.json").read_text(encoding="utf-8"))
        panel = json.loads((_WWW / "i18n" / lang / "panel.json").read_text(encoding="utf-8"))
        for english, words in COPY_WORDS.items():
            want = {"one": words[lang][0], "other": words[lang][1]} if isinstance(words[lang], tuple) else words[lang]
            assert features.get(english) == want, (lang, english, features.get(english))
        for english, words in BANNER_WORDS.items():
            assert panel.get(english) == words[lang], (lang, english, panel.get(english))


def test_no_home_is_told_it_isnt_counted() -> None:
    """The owner (2026-12-05) on "This home isn't counted": "very poor, and no one will understand what you mean by it".
    Nothing the panel shows says it any more, in English or a translation, and no entry for it is left; nor the public
    manual (and its site pages), nor the Pro guide."""
    old = re.compile(r"isn['’]t\s+counted|Dieser Haushalt zählt nicht|Zuhause nicht gezählt|n’est pas comptée|Dit huis telt niet mee",
                     re.I)
    files = [p for p in _WWW.rglob("*") if p.is_file() and p.suffix in (".js", ".json")]
    files += [p for d in ("docs/manual", "site/manual") for p in (_ROOT / d).rglob("*") if p.suffix in (".md", ".html")]
    files.append(_ROOT / "docs" / "PADSPAN_PRO.md")
    found = [(str(p.relative_to(_ROOT)), m.group(0)) for p in files for m in old.finditer(p.read_text(encoding="utf-8"))]
    assert not found, found


def test_the_panels_side() -> None:
    out = _node()
    c = out["copy"]
    assert c["needs_report"] == c["activation_rate"] == c["trial"] == "⚠ PadSpan Pro stops on this home in 13 days."
    assert c["last_day"] == "⚠ PadSpan Pro stops on this home in 1 day."
    assert c["lapsed"].startswith("⚠ The PadSpan Pro licence expired on"), "a key that truly expired: as before"
    # The other refusals of a home (final review, 2026-12-06): the key is valid there too, so never "expired ... renew".
    assert c["removed"] == c["limit"] == c["frozen"] == c["needs_report"], (c["removed"], c["limit"], c["frozen"])
    assert c["reasons"] == {"activation_limit": {"text": HOMES_LIMIT, "buttons": []}, "homes_frozen": {"text": HOMES_FROZEN, "buttons": []},
                            "removed": {"text": HOMES_REMOVED, "buttons": []}}, c["reasons"]
    # An add-on key is not Pro: its own words.
    assert c["addons"] == "⚠ Your PadSpan add-ons stop on this home in 13 days.", c["addons"]
    # Under it, what to do: the reports rule with its button, or the month (no button).
    assert c["reason"] == {"text": COPY_NEEDS_REPORT, "buttons": [COPY_TURN_ON]}, c["reason"]
    assert c["reasonRate"] == {"text": COPY_RATE, "buttons": []}, c["reasonRate"]
    # After its 14 days (the owner, 2026-12-05): one sentence in place of "expired", wherever that state is said.
    o = out["stopped"]
    assert o["needs_report"] == o["activation_rate"] == o["trial"] == o["forensics"] == "⚠ " + COPY_STOPPED
    assert o["removed"] == o["limit"] == o["frozen"] == "⚠ " + COPY_STOPPED, (o["removed"], o["limit"], o["frozen"])
    assert o["reasons"] == c["reasons"], o["reasons"]
    assert o["forensicsOther"] == ["⚠ " + COPY_STOPPED] * 3, o["forensicsOther"]
    assert o["addonKeyGrace"] == c["addons"] and o["addonKey"] == "⚠ Your PadSpan add-ons have stopped on this home.", o["addonKey"]
    assert o["addonKeyHomes"] == ["⚠ " + COPY_RATE] and o["addonKeyOffer"] == [], (o["addonKeyHomes"], o["addonKeyOffer"])
    assert o["addonKeyExpired"].startswith("⚠ Your PadSpan add-ons ended on") and o["addonKeyExpiredOffer"], "a key that truly ended: as before"
    # Pro is sold to an add-on key only where it helps (re-check of the final review): never on a refused home, but for
    # a key on all its homes, where Pro raises its three homes to five; an add-on key that truly ended, as before.
    sells = re.compile(r"PadSpan Pro (—|for life)|^Or two years")
    for part in ("addonKeyButtons", "addonKeyGraceButtons"):
        for status, buttons in o[part].items():
            assert bool([b for b in buttons if sells.search(b)]) == (status == "activation_limit"), (part, status, buttons)
    assert [b for b in o["addonKeyExpiredButtons"] if sells.search(b)], o["addonKeyExpiredButtons"]
    assert o["bright"].startswith("⚠ The PadSpan Bright Pro licence expired on"), "a Bright Pro key: as before"
    assert o["forensicsExpired"].startswith("⚠ The PadSpan Pro licence expired on") and COPY_STOPPED not in o["forensicsBright"]
    # Pro comes back at the daily check once every home's report is on (update_check._revalidate_license asks every day,
    # a key or not lapsed; a valid answer writes the key's date back and clears license_home_status).
    assert o["reason"] == {"text": COPY_NEEDS_REPORT + " " + COPY_BACK, "buttons": [COPY_TURN_ON]}, o["reason"]
    assert o["reasonRate"] == {"text": COPY_RATE, "buttons": []}, o["reasonRate"]
    # Each cause is said once, under the headline, not again in the Homes part.
    assert o["homes"] == {"activation_limit": [], "homes_frozen": [], "removed": [], "needs_report": []}, o["homes"]
    # The key is still valid: no Renew, no lifetime or two-year offer (renewing brings nothing back here); the rest as
    # for a home the key counts.
    buy = re.compile(r"^(Renew|Buy) PadSpan Pro|^Or PadSpan Pro for life|^Or two years")
    assert o["buttons"] == [COPY_TURN_ON] + [b for b in o["buttonsCounted"] if not buy.search(b)], o["buttons"]
    assert "Replace licence key" in o["buttons"] and any(buy.search(b) for b in o["buttonsCounted"]), o["buttonsCounted"]
    assert not [b for k in ("buttonsRate", "buttonsLifetime", "buttonsAll") for b in o[k] if buy.search(b)], o
    assert not [b for bs in o["buttonsOther"].values() for b in bs if buy.search(b)] and not o["addonsOther"], o["buttonsOther"]
    for p in o["pitchOther"].values():
        assert p == o["pitchRate"], p
    # Nor the add-on list or a trial key's Renew there (review of round 4): the key already covers this home's add-ons,
    # and buying onto it leaves the home uncounted. A key that truly expired still gets the add-on offer.
    assert o["addonsCounted"], o["addonsCounted"]
    assert not [a for k in ("addons", "addonsRate", "addonsAll", "addonsLifetime", "addonsTrial") for a in o[k]], o
    assert not [b for b in o["buttonsTrial"] if buy.search(b)], o["buttonsTrial"]
    # Past two homes with a report off on another home (needs_all_reports): the key is valid there too, so the same
    # story (review of round 4), the homes whose report is off named, and the button only where this home's is off.
    off_on = "The report is off on: Cabin, Shop."
    assert c["allReports"] == "⚠ PadSpan Pro stops on this home in 13 days.", c["allReports"]
    assert c["reasonAll"] == {"text": COPY_NEEDS_REPORT + " " + off_on, "buttons": []}, c["reasonAll"]
    assert c["reasonAllOff"] == {"text": COPY_NEEDS_REPORT + " " + off_on, "buttons": [COPY_TURN_ON]}, c["reasonAllOff"]
    assert o["allReports"] == o["forensicsAll"] == "⚠ " + COPY_STOPPED, (o["allReports"], o["forensicsAll"])
    assert o["reasonAll"] == {"text": COPY_NEEDS_REPORT + " " + off_on + " " + COPY_BACK, "buttons": []}, o["reasonAll"]
    assert o["reasonAllOff"]["buttons"] == [COPY_TURN_ON], o["reasonAllOff"]
    assert o["homesAll"] == [], "said once, under the headline"
    assert not [b for b in o["buttonsAll"] if "expired" in b], o["buttonsAll"]
    assert o["pitchAll"] == {**o["pitchRate"]} and o["pitchAllOff"] == o["pitch"], (o["pitchAll"], o["pitchAllOff"])
    # The banner: what happened, that the key is fine, and the one thing to do; no Renew (renewing brings nothing back).
    assert o["pitch"] == {"kind": "copy_home", "text": COPY_STOPPED + " " + COPY_STILL_VALID + " ", "cta": COPY_TURN_ON,
                          "open": "usage_report"}, o["pitch"]
    assert o["pitchRate"] == {"kind": "copy_home", "text": COPY_STOPPED + " " + COPY_STILL_VALID + " ", "cta": None,
                              "open": None}, o["pitchRate"]
    assert o["pitchExpired"]["text"].startswith("Your licence has lapsed") and o["pitchBright"]["text"].startswith("Your licence has lapsed")
    assert o["pitchExpired"]["cta"].startswith("Renew PadSpan Pro")
    # The Overview's cards (final review, 2026-12-06): on such a home a trial key is not "at its last day" and the
    # half-off add-on card is not due; a home the key counts gets both as before.
    k = out["cards"]
    assert set(k["stops"]) == {"needs_report", "activation_rate", "needs_all_reports", "activation_limit", "homes_frozen", "removed"}
    assert k["trialEnd"].pop("counted") == "day" and k["sale"].pop("counted") is True, k
    assert set(k["trialEnd"]) == set(k["stops"]) and not any(k["trialEnd"].values()) and not any(k["sale"].values()), k
    assert k["life"].pop("counted") == [True, True, True] and all(v == [False, False, False] for v in k["life"].values()), k["life"]
    # The button opens the place the report is turned on, and never turns it on itself.
    r = out["report"]
    assert r["advanced"] == {"tab": "presence", "view": "settings", "reveal": "privacy", "part": "usage_report", "focus": None,
                             "card": True, "sectionOpen": True, "focusBar": False, "licence": False}, r["advanced"]
    assert r["basic"] == {"tab": "presence", "view": "settings", "reveal": None, "part": None, "focus": "usage_report",
                          "card": True, "sectionOpen": None, "focusBar": True, "licence": False}, r["basic"]
    assert not [m for m in r["sent"] if m[0] == "padspan_ha/settings_set" or "telemetry_enabled" in (m[1] or {})], r["sent"]
    # A refused activation: the panel's line for a home the key doesn't count, the server's message otherwise.
    f = out["refused"]
    assert f["needs_report"] == f["needs_all_reports"] == [{"m": COPY_NEEDS_REPORT, "isErr": True}], f
    assert f["activation_rate"] == [{"m": COPY_RATE, "isErr": True}], f
    for status in ("removed", "activation_limit"):
        assert f[status] == [{"m": f"Server words for {status} (Settings → Presence → Help improve PadSpan).", "isErr": True}], f
    assert out["busy"]["sent"][-1] == "padspan_ha/forensics_license_activate"
    assert out["busy"]["toasts"] == [{"m": "The licence server didn't answer in full. Nothing was changed; please try again "
                                           "in a few minutes.", "isErr": True}]
    L = out["links"]
    ref = "r=0123456789abcdef0123"
    # A year, then what is sold beside it that day: Pro for life until December 15 and on Boxing Day, else two years
    # (which one at each moment: test_every_buy_link_is_one_the_licence_server_sells_then, with the clock set).
    assert L["hrefs"][0] == f"https://traks.ca/license/?action=buy&item=padspan-pro-annual&{ref}&from=app"
    assert L["hrefs"][1] in {f"https://traks.ca/license/?action=buy&item=padspan-pro-{item}&{ref}&from=app" for item in ("lifetime", "2year")}
    assert all(h.startswith("https://traks.ca/license/?action=buy&item=padspan-") and ref in h for h in L["hrefs"]), L["hrefs"]
    assert L["buyUrl"] == L["pitch"] == f"https://padspan.traks.ca/?{ref}#pro" and L["buyUrlNoKey"] == "https://padspan.traks.ca/#pro"
    assert L["buyLink"] == f"https://traks.ca/license/?action=buy&item=padspan-pro-2year&{ref}&lang=de&from=app"
    assert L["refLinks"] == [True, True, False, False, False]
    assert out["trial"] == {"none": True, "noneHad": False, "addon": True, "addonHad": False}


def test_the_tiers_wizard_names_the_trial_only_where_it_is_offered() -> None:
    """"What does each tier unlock?" said a one-time trial is available below to every install, a home that had its
    trial and a Pro home included, where nothing is shown below (review of R1)."""
    assert _node()["wizard"] == {"none": True, "had": False, "addon": True, "addonHad": False, "pro": False}


def test_a_bright_install_is_offered_pro_not_bright_pro() -> None:
    """PadSpan Bright Pro ($35) and the $12 changeover to Pro are no longer sold (the owner, 2026-12-05: there are no
    Bright customers, remove it). A Bright install's tiers wizard names PadSpan Pro at its price on its ladder, and its
    one buy button is PadSpan Pro's, through this key's link to the site's Pro section, on a day of the beta too. A
    Bright Pro key already held keeps working: nothing here reads a key."""
    b = _node()["bright"]
    assert b["year"] == "$45 CAD/year" and b["buyUrl"] == "https://padspan.traks.ca/?r=0123456789abcdef0123#pro"
    buys = [a for a in b["links"] if a["text"].startswith("Buy ")]
    assert buys == [{"href": b["buyUrl"], "text": f"Buy PadSpan Pro — {b['year']} (about €29 / US$31)"}], buys
    assert re.search(r"PadSpan Pro\s*\$45 CAD/year", b["ladder"]), b["ladder"]
    for words in (b["ladder"], b["upgrade"]):
        assert not re.search(r"PadSpan Bright Pro|\$35|\$12|changeover", words), words


def test_no_backend_sentence_names_bright_pro_to_get() -> None:
    """The light-placement and WLED Advanced refusals named "PadSpan Bright Pro or PadSpan Pro" until December 16; Bright
    Pro is off sale now (2026-12-05), so every sentence the backend sends (scripts/i18n_coverage.py's list) names only
    what can be bought, and each gate sends it on a day of the beta."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    said = cov.server_sentences()
    assert len(said) >= 150 and not [s for s in said if "Bright Pro" in s], [s for s in said if "Bright Pro" in s]


def test_no_help_or_training_line_names_bright_pro_to_get() -> None:
    """Bright Pro is off sale (the owner, 2026-12-05: "Remove it"): the panel's help, training and settings no longer say
    a feature needs "PadSpan Bright Pro or PadSpan Pro", in any language. What a held Bright Pro key keeps is still said."""
    either = re.compile(r"PadSpan Bright Pro[“”»\s]*(?:or|oder|ou|of)\s|\s(?:or|oder|ou|of)\s[„“«\s]*PadSpan Bright Pro")
    found = [(p.name, m.group(0)) for p in (_WWW / "help_content.js", _WWW / "views" / "training.js", _WWW / "views" / "settings.js")
             for m in either.finditer(p.read_text(encoding="utf-8"))]
    for lang in ("de", "fr", "nl"):
        for p in (_WWW / "i18n" / lang).glob("*.json"):
            for k, v in json.loads(p.read_text(encoding="utf-8")).items():
                found += [(f"{lang}/{p.name}", m.group(0)) for s in (k, json.dumps(v, ensure_ascii=False)) for m in either.finditer(s)]
    assert not found, found
    help_src = (_WWW / "help_content.js").read_text(encoding="utf-8")
    assert "a PadSpan Bright Pro key unlocks the lights' looks" in help_src, "what a held key keeps: still said"
    # The tiers page no longer says a key upgrades a Bright install to Bright Pro; the rest of its paragraph stays.
    bright = "every light shown on a map, switched on or off."
    assert bright + '"' in help_src and "upgrades a Bright install" not in help_src
    for lang in ("de", "fr", "nl"):
        entries = json.loads((_WWW / "i18n" / lang / "help.json").read_text(encoding="utf-8"))
        para = [(k, v) for k, v in entries.items() if k.startswith("PADSPAN BRIGHT —")]
        assert len(para) == 1 and para[0][0].endswith(bright) and "Bright Pro" not in para[0][1], (lang, para)


@pytest.mark.parametrize("gate", ["fabric", "wled"])
def test_the_key_refusals_name_pro_on_a_day_of_the_beta(monkeypatch, gate) -> None:
    import time
    from custom_components.padspan_ha import ws_wled as W
    from tests.test_fabric_lights import _hass as fabric_hass, _mdl
    monkeypatch.setattr(time, "time", lambda: _ts("2026-12-10T12:00:00Z"))
    conn = MagicMock()
    if gate == "fabric":
        from custom_components.padspan_ha.websocket import ws_fabric_light_position_set
        asyncio.run(ws_fabric_light_position_set(fabric_hass(_mdl(), pro=False), conn, {
            "id": 1, "entity_id": "light.kitchen", "x_m": 1.0, "y_m": 2.0, "floor_id": "main"}))
        want = ("pro_required", "Light placement needs PadSpan Pro. Enter a key in Settings → Features → PadSpan "
                                "licence, or get one at https://padspan.traks.ca/#pro")
    else:
        monkeypatch.setattr(W, "_licensed", lambda h: False)
        asyncio.run(W.ws_wled_get(MagicMock(), conn, {"id": 1, "entity_id": "light.strip", "path": "json/info"}))
        want = ("bright_required", "The WLED Advanced tab needs PadSpan Pro or the Advanced smart lighting add-on.")
    conn.send_error.assert_called_once()
    assert conn.send_error.call_args[0][1:] == want


def _price(item: str, t: float, pair: bool = False) -> float | None:
    """What the licence server charges for `item` at moment t (its Buy link's 302), or None: not on sale then (its 410).
    The lowest window holding t, each [from, until); a pair's window only for a key holding the other add-on running."""
    return min((w["cad"] for w in _LIST[item]["windows"]
                if (pair or w["tag"] != "pair") and (w["from"] is None or _ts(w["from"]) <= t)
                and (w["until"] is None or t < _ts(w["until"]))), default=None)


def _cad(words: str) -> float:
    return float(re.search(r"\$(\d+(?:\.\d+)?)", words).group(1))


def test_every_buy_link_is_one_the_licence_server_sells_then() -> None:
    """Review of R1: the licence card's Buy links against the licence server's 13g, at each edge of its price list. Each
    reaches its 302 to PayPal, never its 404 (an item not in the list) or 410 (not on sale then by the server's clock),
    with only parameters it takes; the price the panel says is the one it charges (the pair's too); what the panel
    offers as on sale is exactly what the list sells; and 13r's stub sends each link to its product page."""
    from urllib.parse import parse_qs, urlsplit
    buy, cat = _SERVER["buy"], _LIST
    ref = re.compile(buy["r"].replace("\\z", "\\Z"))
    pro = ("padspan-pro-annual", "padspan-pro-2year", "padspan-pro-lifetime")
    out = _node()["contract"]
    assert sorted(out) == _moments()
    for iso, got in out.items():
        t = _ts(iso)
        items = []
        for h in got["hrefs"]:
            u = urlsplit(h)
            q = parse_qs(u.query, keep_blank_values=True)
            assert f"{u.scheme}://{u.netloc}{u.path}" == buy["url"] and not u.fragment, h
            assert set(q) <= {"action", "item", "r", "lang", "from"} and all(len(v) == 1 for v in q.values()), h
            assert q["action"] == [buy["action"]] and q["from"][0] in buy["from"], h
            assert all(ref.search(v) for v in q.get("r", [])) and all(v in buy["lang"] for v in q.get("lang", [])), h
            item = q["item"][0]
            assert item in cat, f"{iso}: {item} is not in the licence server's list (404)"
            assert _price(item, t) is not None, f"{iso}: {item} is not on sale then by the licence server's clock (410)"
            # 13r's stub: a padspan-addon- item to the site's #addons, any other PadSpan item to #pro.
            assert item in pro or item.startswith("padspan-addon-"), item
            items.append(item)
        # The year, then the pass while it is sold and lifetime while it is: both on the day lifetime comes back.
        rest = (["padspan-pro-2year"] if got["passOpen"] else []) + (["padspan-pro-lifetime"] if got["lifetimeOpen"] else [])
        assert [i for i in items if i in pro] == ["padspan-pro-annual", *rest] and len(items) == len(set(items)), (iso, items)
        assert _cad(got["year"]) == _price("padspan-pro-annual", t), (iso, got["year"])
        for item in rest:
            assert _cad(got["lifetime" if item == "padspan-pro-lifetime" else "pass"]) == _price(item, t), (iso, item)
        for item in {*pro} - {"padspan-pro-annual", *rest}:
            assert _price(item, t) is None, f"{iso}: {item} sold, and the card doesn't offer it"
        for name, a in got["addons"].items():
            item = f"padspan-addon-{name}"
            sold = _price(item, t) if item in cat else None          # forensics: sold as Presence insights
            assert a["on_sale"] is (sold is not None), (iso, name, sold)
            if sold is not None:
                assert _cad(a["price"]) == sold, (iso, name, a["price"], sold)
                assert not a["pair"] or _cad(a["pair"]) == _price(item, t, pair=True), (iso, name, a["pair"])
                assert (item in items) is not a["specialty"], (iso, name)


def test_the_price_list_holds_every_window_of_13gs() -> None:
    """The repo's copy of the live list (the one the Buy links are held to above) has 13g's every item and window, the
    same; it only adds windows, so the panel is never held to a list that dropped one of 13g's prices."""
    old = _SERVER["catalogue"]["items"]
    assert set(old) == set(_LIST)
    for item, it in old.items():
        assert all(w in _LIST[item]["windows"] for w in it["windows"]), item


def test_the_licence_servers_answers_are_ones_the_app_knows() -> None:
    """Review of R1: every refusal 13g's validate gives is one the app acts on (licence.REFUSALS) or knows is none
    (NOT_A_REFUSAL), so a status it would silently ignore can't come from this server; report_free is only ever the JSON
    true; and the key reference is the server's lic_ref."""
    v = _SERVER["validate"]
    server = set(v["refusals"])
    # "missing" (no key) is never asked: the daily check and key entry ask only with a key.
    assert server - {"missing"} <= set(licence.REFUSALS) | set(licence.NOT_A_REFUSAL), server - set(licence.REFUSALS)
    assert set(licence.REFUSALS) | set(licence.KEY_REFUSALS) | set(licence.COPY_REFUSALS) <= server
    assert v["report_free"] is True
    assert licence.pay_ref(_SERVER["ref"]["key"]) == _SERVER["ref"]["r"]


# ── The field signals and the comments (A2.1, A4.7) ─────────────────────────────

def test_the_field_signals_are_words_the_report_and_its_receiver_take() -> None:
    words = {"licence:report_lock_freed", "licence:bare_answer_kept", "addons:buy_ref_opens", "licence:refusal:other",
             *(f"licence:refusal:{s}" for s in licence.REFUSALS), "licence:refusal:needs_update"}
    assert words == set(T.LICENCE_EVENTS) and all(T.event_allowed(w) for w in words)
    # They ride in the report's usage counts: server/telemetry.php takes any count there (it checks only the top-level
    # keys and the identifier shapes), and would refuse a new top-level "licence" section.
    php = (_ROOT / "server" / "telemetry.php").read_text(encoding="utf-8")
    allowed = re.search(r"\$allowed = array\(([^)]*)\);", php).group(1)
    assert "'usage'" in allowed and "'licence'" not in allowed
    for rx in re.findall(r"^\s*'(/.*/i?)',$", php, re.M):
        body, flags = rx.rsplit("/", 1)
        assert not re.search(body[1:], json.dumps({"usage": {w: 1 for w in words}}), re.I if "i" in flags else 0), rx
    T.assert_shareable({"schema": 1, "usage": {w: 1 for w in words}})
    assert "addons:buy_ref_opens" in (_WWW / "panel.js").read_text(encoding="utf-8")
    # The owner's summary adds them up beside the add-ons' funnel.
    from tests.test_addon_dashboards import _A1, _rep, _summary
    S = _summary()
    r = _rep("z", {"licence": "pro_life"}, {"licence:report_lock_freed": 1, "licence:refusal:needs_report": 2,
                                            "licence:bare_answer_kept": 3, "addons:buy_ref_opens": 4})
    text = "\n".join(S.addons_section({"a": _A1, "z": r}, [_A1, r]))
    assert ("the licence: report_lock_freed 1 (1 installs), bare_answer_kept 3 (1 installs), buy_ref_opens 4 (1 installs);"
            " refused at the daily check: needs_report 2 (1 installs)") in text, text


def test_the_comments_say_what_a_refund_and_a_revocation_do() -> None:
    up = (_PKG / "update_check.py").read_text(encoding="utf-8")
    assert "without this, a refund,\n    chargeback or revocation never takes effect" not in up.replace("\r\n", "\n")
    assert "A refund or a chargeback changes nothing by itself" in up
    assert "a lifetime key (stored as 2099) that never reaches it keeps working" in up
    assert "after a refund until that date" not in up


def test_the_panel_and_the_backend_name_the_same_copy_refusals() -> None:
    # editions.js COPY_REFUSED decides when the cards and the banner say "PadSpan Pro has stopped on this home";
    # licence.COPY_REFUSALS decides when the backend treats a home as a copy. They must match.
    ed = (_WWW / "views" / "editions.js").read_text(encoding="utf-8")
    m = re.search(r"export const COPY_REFUSED = Object\.freeze\(\[([^\]]*)\]\)", ed)
    assert m, "COPY_REFUSED not found in editions.js"
    assert tuple(re.findall(r'"([^"]+)"', m.group(1))) == licence.COPY_REFUSALS


def test_the_manuals_weather_line_names_only_pro() -> None:
    """The public manual's Outdoor weather line named PadSpan Bright Pro, which is off sale (the owner, 2026-12-05): a pure
    deletion, in the manual, its German twin and the site pages scripts/build_site_manual.py makes from them."""
    pages = {"docs/manual/15-the-atlas.md": "PadSpan Pro animates it; the free map shows it still.",
             "site/manual/the-atlas/index.html": "PadSpan Pro animates it; the free map shows it still.",
             "docs/manual/de/15-the-atlas.md": "PadSpan Pro animiert das Wetter;",
             "site/manual/the-atlas/de/index.html": "PadSpan Pro animiert das Wetter;",
             "docs/ATLAS_GUIDE.md": "PadSpan Pro animates it; the free map shows the same weather"}
    for rel, line in pages.items():
        text = re.sub(r"\s+", " ", (_ROOT / rel).read_text(encoding="utf-8"))
        assert line in text and not re.search(r"(?:or|oder|and) (?:PadSpan )?Bright Pro (?:animates?|animiert)", text), rel
