# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Three of the owner's choices about where alarms go (2026-12-27), each held as a rule over several houses.

1. "Settings places": when PadSpan's alerts FAILED to load at a start (the start marked their load as raised: a
   file that cannot be read at all; not the first seconds, and not a damaged file, which is set aside), the
   house's notices go to the places saved in Settings → Where alarms go (the ones added, and the one PadSpan kept at the
   update; Vacation Mode never to that one), once each, until Home Assistant is restarted. While the alerts are still
   loading nothing changes: held, said once they are in.
2. "Add the button": while a house waits for the update's save, an administrator can press Save now in Settings. It
   first shows, by name, what the update's save would write at that moment; a second press runs that save (the same
   function, his press in place of the settle check) only if what it would write is still what he saw.
3. "Add Remove": beside an alert's "Alarms go to ... through this alert", one press (after a confirm that names who
   stops being told and where alarms go afterwards) takes those places off the house's alarms, and nothing else about
   the alert. The alert's own share only shrinks; the house's alarms may gain the next alert's place (they read
   five alerts) or the kept place, and the confirm names who is newly told.
"""
from __future__ import annotations

import ast
import json
import random
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import alert_recipients as AR
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha.const import DATA_ALERTS, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER, STORES_NOT_LOADED
from custom_components.padspan_ha import ws_follow, ws_notify
from tests.test_follow_address import (  # noqa: F401  (_kitchen, _settled_house: autouse fixtures, active here too)
    ALEX, E_ALEX, ME, NOTICES, OTHER, PHONE, TAG, _entries, _house_of, _kitchen, _made_up, _owner, _saved, _saved_house,
    _sent, _settle, _settled_house, _try_save, house, mail)

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def page():
    """What the pages show (tests/js/alarm_places.mjs), drawn once for the module."""
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "alarm_places.mjs"), str(_WWW)], capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def _house_whose_alerts_failed(monkeypatch, *, saved=True, added=(), how="raised"):
    """A Follow alert to a phone, the place PadSpan kept at the update (smtp_home, or none: a house not saved yet),
    the places an administrator added; then PadSpan's alerts are not in hass.data, in one of the states a store can be
    in (HOW). Only the start's mark of a load that raised is "failed" (ws_common.store_state)."""
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE, "pushover": OTHER, "signal": OTHER})
    _entries(h)
    _saved(h, {TAG: AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", "")])},
           [["notify.smtp_home", ""]] if saved else None)
    h.settings["notice_targets"] = [list(a) for a in added]
    alerts = h.hass.data[DOMAIN].pop(DATA_ALERTS)
    marked, over = HOW[how]
    if marked:
        h.hass.data[DOMAIN][STORES_NOT_LOADED] = {DATA_ALERTS}
    if over:
        h.hass.data[DOMAIN][STORE_LOADING_OVER] = True
    return h, alerts


# How the alerts are missing -> (the start marked their load as raised, the start's loading is over). The first two
# are "failed"; the others are not known yet: the start has not got to them, or they were taken out of hass.data once
# its loading was over (a reload, a test, anything that is not the start's mark).
HOW = {"raised": (True, False), "raised, loading over": (True, True),
       "still loading": (False, False), "taken out after the start": (False, True)}
FAILED_HOW = sorted(h for h, (marked, _o) in HOW.items() if marked)
NOT_KNOWN_HOW = sorted(h for h, (marked, _o) in HOW.items() if not marked)


KINDS = {**{k: NOTICES[k] for k in ("leak", "smoke", "beacon", "vacation")},
         "alarm cleared": lambda h: FL._async_say(h.hass, "binary_sensor.sink", "reset", 1_791_938_025.0,
                                                  {"device_class": "moisture"})}
# (saved, added) -> the services told, for a notice that is not Vacation Mode's and for Vacation Mode's
HOUSES = {
    "saved, one added": (True, [("notify.pushover", "")], ["smtp_home", "pushover"], ["pushover"]),
    "saved, none added": (True, [], ["smtp_home"], []),
    "saved, the kept one added too": (True, [("notify.smtp_home", ""), ("notify.signal", "")], ["smtp_home", "signal"],
                                      ["smtp_home", "signal"]),
    "not saved yet, one added": (False, [("notify.pushover", "")], ["pushover"], ["pushover"]),
    "not saved yet, none added": (False, [], [], []),
}


@pytest.mark.parametrize("how", FAILED_HOW)
@pytest.mark.parametrize("which", sorted(HOUSES))
@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_1_alerts_that_failed_to_load_send_the_houses_notices_to_the_settings_places_once(monkeypatch, kind, which, how):
    saved, added, want, want_vacation = HOUSES[which]
    h, _alerts = _house_whose_alerts_failed(monkeypatch, saved=saved, added=added, how=how)
    said = await KINDS[kind](h)
    told = want_vacation if kind == "vacation" else want
    assert [svc for svc, _d in _sent(h)] == told, "the Settings places, each once, never the Follow alert's phone"
    assert not h.hass.data[DOMAIN].get(AR._DATA_HELD), "sent now: nothing kept for a load that will not come"
    if kind in ("leak", "smoke", "alarm cleared"):                   # the alarm's sender answers what came of it
        assert said == ("sent" if told else "shown"), said
    if told:
        assert h.counted.count("alert_places:backup_sent") == 1
    else:
        assert len(set(h.note_ids)) == 1, "nobody: Home Assistant's own notification, as today"
        assert "alert_places:backup_sent" not in h.counted


@pytest.mark.parametrize("how", NOT_KNOWN_HOW)
@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_1_alerts_missing_but_not_marked_failed_are_not_known_yet_and_nothing_goes_to_the_settings_places(
        monkeypatch, kind, how):
    """The rule that shipped (R-14), and Real Home Assistant's test of it (tests_ha/test_alert_recipients.py takes the
    alerts out once the start's loading is over): while the alerts are missing and the start did not mark their load
    as raised, where a notice goes is not known yet. It goes to nobody, not the Settings places (the kept one would be
    someone the Follow alerts do not name), and shows in Home Assistant's own notification; Settings does not say they
    failed."""
    h, alerts = _house_whose_alerts_failed(monkeypatch, added=[("notify.pushover", "")], how=how)
    assert not AR.alerts_failed(h.hass) and AR.backup_places(h.hass, "alarm") is AR.NOT_KNOWN
    assert AR.notices_view(h.hass)["failed"] is False
    said = await KINDS[kind](h)
    assert h.calls == [], "nobody: not the kept place, not the added one"
    assert "alert_places:backup_sent" not in h.counted
    if kind in ("leak", "smoke", "alarm cleared"):
        assert said == "shown", said
    assert len(set(h.note_ids)) == 1, "Home Assistant's own notification"
    if kind in ("beacon", "vacation"):                  # held, then said once to the Follow alert's place when they are in
        h.hass.data[DOMAIN][DATA_ALERTS] = alerts
        await AR.async_alerts_loaded(h.hass)
        await AR.async_alerts_loaded(h.hass)
        assert _sent(h) == [("mobile_app_pixel", {}), ("pushover", {})], "then to all its places, once"


@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_1_a_damaged_file_loads_no_alerts_and_notices_go_by_the_usual_rule(monkeypatch, kind):
    """The review's C-1: a damaged alerts file is set aside and the alerts load empty (safe_store): loaded, not failed.
    A saved house's notices then go by the usual rule with no Follow place: an alarm to the place kept at the update
    and the places added, Vacation Mode to the added ones; nothing counted as the backup, Settings does not say they
    failed."""
    h, _alerts = _house_whose_alerts_failed(monkeypatch, added=[("notify.pushover", "")], how="still loading")
    _saved(h, {}, [["notify.smtp_home", ""]])
    assert not AR.alerts_failed(h.hass) and AR.notices_view(h.hass)["failed"] is False
    await KINDS[kind](h)
    assert [svc for svc, _d in _sent(h)] == (["pushover"] if kind == "vacation" else ["smtp_home", "pushover"])
    assert "alert_places:backup_sent" not in h.counted


async def test_1_while_the_alerts_are_still_loading_nothing_changes(monkeypatch):
    h, alerts = _house_whose_alerts_failed(monkeypatch, added=[("notify.pushover", "")], how="still loading")
    await NOTICES["beacon"](h)
    assert h.calls == [] and h.hass.data[DOMAIN].get(AR._DATA_HELD), "held, to be said once they are in"
    h.hass.data[DOMAIN][DATA_ALERTS] = alerts
    await AR.async_alerts_loaded(h.hass)
    assert _sent(h) == [("mobile_app_pixel", {}), ("pushover", {})], "then to all its places, once"


async def test_1_one_held_while_loading_goes_to_the_settings_places_once_the_load_has_failed(monkeypatch):
    h, _alerts = _house_whose_alerts_failed(monkeypatch, added=[("notify.pushover", "")], how="still loading")
    await NOTICES["beacon"](h)
    assert h.calls == []
    h.hass.data[DOMAIN][STORES_NOT_LOADED] = {DATA_ALERTS}             # the start marks their load as raised
    h.hass.data[DOMAIN][STORE_LOADING_OVER] = True
    await AR.async_alerts_loaded(h.hass)
    assert _sent(h) == [("smtp_home", {}), ("pushover", {})]
    await AR.async_alerts_loaded(h.hass)
    assert _sent(h) == [("smtp_home", {}), ("pushover", {})], "once"


async def test_1_with_the_settings_not_loaded_either_nothing_can_be_known(monkeypatch):
    h, _alerts = _house_whose_alerts_failed(monkeypatch, added=[("notify.pushover", "")])
    h.hass.data[DOMAIN].pop(DATA_SETTINGS)
    h.hass.data[DOMAIN][STORES_NOT_LOADED] = {DATA_ALERTS, DATA_SETTINGS}
    assert await AR.async_send_notice(h.hass, "t", "m", "Robovac beacon notice", "", "alarm") is AR.NOT_KNOWN
    assert h.calls == []


@pytest.mark.parametrize("kind", ["alarm", "vacation"])
@pytest.mark.parametrize("which", sorted(HOUSES))
def test_1_settings_says_where_alarms_go_while_the_alerts_failed_to_load(monkeypatch, which, kind):
    saved, added, want, want_vacation = HOUSES[which]
    h, _alerts = _house_whose_alerts_failed(monkeypatch, saved=saved, added=added)
    view = AR.notices_view(h.hass)
    assert view["failed"] is True and view["follow"] is None
    assert [t.split(".", 1)[1] for t, _a in view["backup"]] == want, "named as they are sent"
    got = AR.backup_places(h.hass, kind)
    assert [t.split(".", 1)[1] for t, _a in got] == (want_vacation if kind == "vacation" else want)
    # Loading, or loaded: not this state.
    h.hass.data[DOMAIN].pop(STORES_NOT_LOADED)
    assert AR.notices_view(h.hass)["failed"] is False and AR.backup_places(h.hass, kind) is AR.NOT_KNOWN


FAILED_WORDS = "PadSpan could not load your alerts. Until Home Assistant is restarted, alarms "


def test_1_settings_tells_an_administrator_in_true_words_where_alarms_go_until_a_restart(page):
    got = page["failed"]
    assert (FAILED_WORDS + "go to these places: notify.pushover; Pixel 7 (notify.mobile_app_pixel); jordan@example.com by mail."
            in got["places"]["lines"]), got["places"]["lines"]
    assert not any(l.startswith(("Reading where", "From your Follow", "Your Follow alerts")) for l in got["places"]["lines"])
    # C-6: the kept place is used whatever the Follow alerts give in this state, and its line says so.
    assert ("PadSpan picked this when it was updated: notify.pushover. Until Home Assistant is restarted, alarms go there "
            "too.Remove" in got["places"]["lines"]), got["places"]["lines"]
    assert not any("while your Follow alerts have no place" in l for l in got["places"]["lines"])
    # Removing the kept place is read back from the server: the line never names a place alarms no longer go to.
    assert got["places"]["saved"] == [{"notice_fallback": []}] and got["places"]["askedAfter"] == ["padspan_ha/notify_services_list"]
    assert (FAILED_WORDS + "go to these places: Pixel 7 (notify.mobile_app_pixel); jordan@example.com by mail."
            in got["places"]["after"]), got["places"]["after"]
    assert (FAILED_WORDS + "show only in Home Assistant's own notifications and on the red banner. Add a place below to send "
            "them there." in got["none"]["lines"])
    assert not any("Nobody is chosen" in l for l in got["none"]["lines"]), "one true sentence, not two"
    assert FAILED_WORDS + "go to these places: notify.pushover." in got["notSaved"]["lines"]
    assert not any("finished setting up" in l or "waits" in l for l in got["notSaved"]["lines"]), "nothing is waited for"
    assert "Reading where they go..." in got["unknown"]["lines"], "not known either: no form from a non-answer"
    assert got["member"]["lines"] == ["Where alarms go", "An administrator chooses where alarms go."]



# ── 2. "Save now" while a house waits ───────────────────────────────────────

async def _save_now(h, seen=None, admin=True):
    """Settings' Save now through the real command: (its answer, None) or (None, the refusal's code)."""
    conn = MagicMock()
    conn.user = NS(is_admin=admin)
    await ws_follow.ws_alert_places_save_now(h.hass, conn, {"id": 1, "type": "padspan_ha/alert_places_save_now",
                                                            **({"seen": seen} if seen is not None else {})})
    if conn.send_error.called:
        return None, conn.send_error.call_args.args[1]
    return conn.send_result.call_args.args[1], None


def _snapshot(h, store):
    return json.loads(json.dumps({"alerts": store.data, "fallback": h.settings.get("notice_fallback")}))


async def _house_that_waits(monkeypatch, configs=None, services=None):
    h, store = await _saved_house(monkeypatch, {"services": services or {"smtp_home": mail(ALEX), "pushover": OTHER}},
                                  configs if configs is not None else
                                  {TAG: {"on_arrive": True, "email": ME}, "BB:00": {"on_room_change": True},
                                   "CC:00": {"email": ALEX}})
    _entries(h, "google_mail")                                          # a mail integration that never loads
    return h, store


async def test_2_save_now_first_shows_by_name_what_it_would_save_and_writes_nothing(monkeypatch):
    h, store = await _house_that_waits(monkeypatch)
    before = _snapshot(h, store)
    ans, err = await _save_now(h)
    assert err is None and ans["saved"] is False and "changed" not in ans
    p = ans["preview"]
    worked = AR.work_out(h.hass)
    assert {a["name"]: a["places"] for a in p["alerts"]} == {k: v[0] for k, v in worked["alerts"].items()}, "each alert by name"
    assert {a["name"] for a in p["alerts"] if not a["places"]} == {"BB:00", "CC:00"}, "and which get no place"
    assert p["fallback"] == worked["fallback"] and p["alarms"], "where the house's alarms would go"
    assert ["integration", "google_mail"] in p["waiting"], "with what the house still waits for"
    assert p["seen"] and _snapshot(h, store) == before and not AR.house_saved(h.hass), "nothing written"
    store.store.async_save.assert_not_called()


@pytest.mark.parametrize("configs", [
    {TAG: {"on_arrive": True, "email": ME}, "BB:00": {"on_arrive": True}},
    {TAG: {"email": ME}},
    {TAG: {"on_arrive": True, "email": ME}, "CC:00": {"on_room_change": True, "email": "sam@example.com"}},
], ids=["typed-and-ticked", "typed-nothing-ticked", "two-addresses"])
async def test_2_the_preview_shows_what_saving_now_leaves_out_for_good(monkeypatch, configs):
    """The review's B-2: the house HAS pushover and SMTP, but SMTP's entry is retrying, so nothing can mail a typed
    address now. The preview names each such address (the press marks it: it would get neither the alert nor the
    alarms), and the integration not loaded by what Home Assistant calls it; what it shows is what the press writes."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, json.loads(json.dumps(configs)))
    _entries(h, "smtp")
    h.hass.data[DOMAIN][AR._DATA_NAMES] = {"smtp": "SMTP"}            # as the loader names it
    ans, err = await _save_now(h)
    assert err is None
    p = ans["preview"]
    typed = {k: c["email"] for k, c in configs.items() if c.get("email")}
    assert {a["name"]: a["unused"] for a in p["alerts"]} == {k: typed.get(k, "") for k in configs}, p["alerts"]
    assert ["integration", "SMTP"] in p["waiting"], "named as Home Assistant names it"
    done, err = await _save_now(h, p["seen"])
    assert err is None and done["saved"] is True
    assert {k: c.get("address_not_used", "") for k, c in store.data.items()} == {k: typed.get(k, "") for k in configs}, \
        "the press marks exactly the addresses the preview named"


@pytest.mark.parametrize("started", [False, True], ids=["home-assistant-starting", "home-assistant-started"])
async def test_2_save_now_is_not_offered_or_taken_while_home_assistant_is_still_starting(monkeypatch, started):
    """Offered only once Home Assistant has started and PadSpan's files are in: then what the house waits for is
    something that stays (an integration that does not load, a mailbox, a pick that keeps changing), the houses Save
    now is for. While Home Assistant starts every integration is still loading: neither offered nor taken, and
    nothing is written."""
    from custom_components.padspan_ha import presence_coordinator as PC
    h, store = await _house_that_waits(monkeypatch)
    monkeypatch.setattr(PC, "ha_started", lambda _h: started)
    before = _snapshot(h, store)
    assert AR.notices_view(h.hass)["can_save_now"] is started
    assert (AR.save_now_refusal(h.hass) is None) is started
    ans, err = await _save_now(h)
    if started:
        assert err is None and ans["preview"]["seen"]
        return
    assert ans is None and err == "starting"
    good = AR.save_now_preview(h.hass, AR.work_out(h.hass))["seen"]       # even with what would be saved
    ans, err = await _save_now(h, good)
    assert ans is None and err == "starting" and _snapshot(h, store) == before and not AR.house_saved(h.hass)


async def test_2_the_second_press_saves_exactly_what_the_update_would_have_saved(monkeypatch):
    """Over made-up houses: the press writes what the update's own save writes once the house settles (the same
    marks: picked_at_update, notice_places, address_not_used; the house's mark), and nothing else."""
    rng, compared = random.Random(20261227), 0
    for _n in range(150):
        made = _made_up(rng)
        settled_h, settled = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        await _settle(monkeypatch, settled_h)
        if AR.pending(settled_h.hass):
            continue                                        # a mailbox down for good: the update never saves it
        h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        _entries(h, "late")
        ans, _e = await _save_now(h)
        done, err = await _save_now(h, ans["preview"]["seen"])
        assert err is None and done["saved"] is True, made
        # The same marks, and one more: each alert the press saved says so (saved_now), for the form's words.
        pressed = _snapshot(h, store)
        wrote = {k for k, c in pressed["alerts"].items() if isinstance(c, dict) and c.pop("saved_now", None) is True}
        assert pressed == _snapshot(settled_h, settled), made
        assert wrote == {k for k, c in settled.data.items() if isinstance(c, dict) and "picked_at_update" in c
                         and "picked_at_update" not in (made["configs"].get(k) or {})}, made
        assert AR.report_counts(h.hass) == AR.report_counts(settled_h.hass), "the report's counts show it the same"
        assert h.counted.count("alert_places:saved_now") == 1
        compared += 1
    assert compared >= 100, compared


async def test_2_if_what_it_would_save_changed_it_saves_nothing_and_shows_the_new_list(monkeypatch):
    h, store = await _house_that_waits(monkeypatch)
    ans, _e = await _save_now(h)
    store.data["DD:00"] = {"on_arrive": True}                           # an alert from before the update, restored
    before = _snapshot(h, store)
    again, err = await _save_now(h, ans["preview"]["seen"])
    assert err is None and again["saved"] is False and again["changed"] is True
    assert "DD:00" in {a["name"] for a in again["preview"]["alerts"]}, "the new list, to look at again"
    assert _snapshot(h, store) == before and not AR.house_saved(h.hass)
    done, _e = await _save_now(h, again["preview"]["seen"])
    assert done["saved"] is True and AR.house_saved(h.hass) and done["notices"]["fallback"] is not None


async def test_2_a_made_up_seen_saves_nothing(monkeypatch):
    h, store = await _house_that_waits(monkeypatch)
    before = _snapshot(h, store)
    for seen in ("", "0" * 64, "x"):
        ans, err = await _save_now(h, seen)
        assert err is None and ans["saved"] is False, seen
    assert _snapshot(h, store) == before


@pytest.mark.parametrize("configs,other", [({}, "press"), ({}, "settle"), ({"BB:00": {"on_arrive": True}}, "press")],
                         ids=["no-alert-two-presses", "no-alert-press-and-settle", "one-alert-two-presses"])
async def test_2_two_saves_at_once_save_the_house_once(monkeypatch, configs, other):
    """The review's C-5: one save of the house at a time; the second finds it saved and writes nothing, and the press
    is counted once."""
    import asyncio
    h, store = await _house_that_waits(monkeypatch, configs, {"pushover": OTHER})
    _entries(h)
    async def disk(*_a):                                            # a store save lets the loop run, as on disk
        await asyncio.sleep(0)
    slow = AsyncMock(side_effect=disk)
    store.store.async_save = slow
    h.hass.data[DOMAIN][DATA_SETTINGS].store.async_save = AsyncMock(side_effect=disk)
    ans, _e = await _save_now(h)
    seen = ans["preview"]["seen"]
    second = _save_now(h, seen) if other == "press" else _settle(monkeypatch, h)
    got = await asyncio.gather(_save_now(h, seen), second)
    assert AR.house_saved(h.hass)
    assert h.hass.data[DOMAIN][DATA_SETTINGS].store.async_save.await_count == 1, "the settings saved once"
    assert slow.await_count == 1, "the alerts saved once"
    assert h.counted.count("alert_places:saved_now") == 1
    if other == "press":                    # the other press: found saved, or shown the list that changed meanwhile
        assert sorted(bool(a[0].get("already") or a[0].get("changed")) for a in got) == [False, True], got


async def test_2_a_house_saved_meanwhile_is_left_as_it_is(monkeypatch):
    h, store = await _house_that_waits(monkeypatch)
    ans, _e = await _save_now(h)
    _entries(h)
    await _settle(monkeypatch, h)
    saved = _snapshot(h, store)
    done, err = await _save_now(h, ans["preview"]["seen"])
    assert err is None and done["saved"] is True and done.get("already") is True
    assert _snapshot(h, store) == saved and "alert_places:saved_now" not in h.counted


@pytest.mark.parametrize("missing", ["alerts loading", "alerts failed", "settings failed"])
async def test_2_never_while_the_alerts_or_the_settings_are_not_loaded(monkeypatch, missing):
    from custom_components.padspan_ha.ws_common import STORES_NOT_LOADED
    h, _store = await _house_that_waits(monkeypatch)
    dom = h.hass.data[DOMAIN]
    dom.pop(DATA_SETTINGS if missing == "settings failed" else DATA_ALERTS)
    if missing != "alerts loading":
        dom[STORES_NOT_LOADED] = {DATA_SETTINGS if missing == "settings failed" else DATA_ALERTS}
    ans, err = await _save_now(h)
    assert ans is None and err == ("not_ready" if missing == "alerts loading" else "not_loaded")
    if missing != "settings failed":
        assert AR.notices_view(h.hass)["can_save_now"] is False, "and Settings does not offer it"


async def test_2_offered_only_while_the_house_waits_and_to_an_administrator(monkeypatch):
    h, _store = await _house_that_waits(monkeypatch)
    assert AR.notices_view(h.hass)["can_save_now"] is True
    _entries(h)
    await _settle(monkeypatch, h)
    assert AR.notices_view(h.hass)["can_save_now"] is False, "saved: nothing to save now"
    fn = next(n for n in ast.walk(ast.parse((Path(ws_follow.__file__)).read_text(encoding="utf-8")))
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "ws_alert_places_save_now")
    decs = {getattr(d, "attr", getattr(d, "id", "")) for d in fn.decorator_list}
    assert "require_admin" in decs, "Home Assistant refuses anyone but an administrator"



def test_2_save_now_shows_the_list_by_name_and_saves_only_what_was_shown(page):
    got = page["saveNow"]["saved"]
    first, shown, done = got["steps"]
    assert "Save now" in first["buttons"], "offered while the house waits"
    # B-2: the header says what is true (what PadSpan picks now, kept), what is not loaded is named as left out before
    # the list, and an address the press marks as nothing could mail it is named under its alert.
    for want in ("If you save now, PadSpan saves these places as it picks them now, and keeps them:",
                 "Not loaded in Home Assistant yet, so any place it gives is left out: Google Mail. If you wait until it "
                 "loads, PadSpan may save other places.",
                 "Alarms: notify.smtp_home; jordan@example.com by mail.",
                 "For alarms while your Follow alerts have no place: notify.smtp_home.",
                 "Keys: jordan@example.com by mail.", "Alarms also go to notify.smtp_home through it.",
                 "Wallet: no place. It would tell nobody until you pick one.",
                 "sam@example.com was typed for it, but nothing in your Home Assistant can mail it now. Saved now, it "
                 "would get neither this alert nor the alarms."):
        assert want in shown["lines"], (want, shown["lines"])
    lines = shown["lines"]
    assert lines.index("If you save now, PadSpan saves these places as it picks them now, and keeps them:") < lines.index(
        "Alarms: notify.smtp_home; jordan@example.com by mail."), "the header and what is left out come first"
    assert sum("was typed for it" in l for l in lines) == 1, "only the address the server named"
    assert not any("as it would once Home Assistant has finished" in l for l in lines), "never claims the settled result"
    assert {"Save these places", "Cancel"} <= set(shown["buttons"]) and "Save now" not in shown["buttons"]
    assert got["asked"] == [{"type": "padspan_ha/alert_places_save_now"},
                            {"type": "padspan_ha/alert_places_save_now", "seen": "abc"}], "the second press sends what was shown"
    assert "Save now" not in done["buttons"] and "Saved" in done["status"]
    assert any(l.startswith("PadSpan picked this when it was updated") for l in done["lines"]), "drawn from the answer"


def test_2_a_changed_list_is_shown_again_and_saved_only_on_another_press(page):
    got = page["saveNow"]["changed"]
    _first, _shown, again, done = got["steps"]
    assert "What PadSpan would save changed since you looked. This is the new list." in again["lines"]
    assert "Alarms: nobody. They would show only in Home Assistant's own notifications." in again["lines"]
    assert "Keys: no place. It would tell nobody until you pick one." in again["lines"]
    assert [m.get("seen") for m in got["asked"]] == [None, "abc", "def"], "each press sends the list it was shown"
    assert "Saved" in done["status"]


def test_2_save_now_is_not_offered_where_it_may_not_be_used(page):
    got = page["saveNow"]
    refused = got["refused"]["steps"][-1]
    assert "PadSpan hasn't finished loading." in refused["status"] and "Save these places" not in refused["buttons"]
    for case in ("notOffered", "saved_house", "member"):
        assert all("Save now" not in s["buttons"] for s in got[case]["steps"]), case
        assert not got[case]["asked"], case


# ── 3. Remove an alert's share of the alarms ────────────────────────────────

async def _share(h, addr=TAG, stops=None, admin=True):
    """The alert form's Remove through the real command: (its answer, None) or (None, the refusal's code)."""
    conn = MagicMock()
    conn.user = NS(is_admin=admin)
    await ws_follow.ws_follow_alert_alarms_remove(h.hass, conn, {"id": 1, "type": "padspan_ha/follow_alert_alarms_remove",
                                                                 "addr": addr, **({"stops": stops} if stops is not None else {})})
    if conn.send_error.called:
        return None, conn.send_error.call_args.args[1]
    return conn.send_result.call_args.args[1], None


async def _saved_with_a_share(monkeypatch, others=None, settings=None):
    """Saved at the update: an alert with an address typed and nothing ticked, in a house whose mail service mails
    someone else, so the house's alarms take the service and the address through it (notice_places), and it has no
    place of its own."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}},
                                  {TAG: {"email": ME}, **(others or {})}, settings)
    await _settle(monkeypatch, h)
    assert AR.house_saved(h.hass) and store.data[TAG]["notice_places"] == [["notify.smtp_home", ""], ["", ME]]
    return h, store


PHONE_ALERT = {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}
# the house -> where alarms go after the Remove: with no Follow place left, the one kept at the update (the old pick,
# smtp_home) stands in, as in any house; the places added in Settings as well. Then what the confirm names: no longer
# told at all, and still told as the kept place (the review's C-7: not a contradiction, said why).
SMTP, BY_MAIL = ["notify.smtp_home", ""], ["", ME]
SHARES = {
    "the only alert": ({}, {}, [SMTP], {"gone": [BY_MAIL], "still_kept": [SMTP]}),
    "another alert to a phone": ({"BB:00": PHONE_ALERT}, {}, [["notify.mobile_app_pixel", ""]], {"gone": [SMTP, BY_MAIL]}),
    "a place added in Settings": ({}, {"notice_targets": [["notify.pushover", ""]]}, [SMTP, ["notify.pushover", ""]],
                                  {"gone": [BY_MAIL], "still_kept": [SMTP]}),
    "nobody kept, nothing added": ({}, {"_drop_fallback": True}, [], {"gone": [SMTP, BY_MAIL]}),
    # The review's C-3: the same address typed on a second alert keeps it told; said so, not "no longer".
    "a second alert with the same address": ({"BB:00": {"email": ME}}, {}, [SMTP, BY_MAIL],
                                             {"still_other": [SMTP, BY_MAIL]}),
}
CHANGES = ("gone", "still_kept", "still_other", "new_kept", "new_other")


@pytest.mark.parametrize("which", sorted(SHARES))
async def test_3_remove_names_who_stops_and_where_alarms_go_then_takes_only_that(monkeypatch, which):
    others, settings, want, changes = SHARES[which]
    settings = dict(settings)
    drop = settings.pop("_drop_fallback", False)
    h, store = await _saved_with_a_share(monkeypatch, others, settings)
    if drop:
        h.settings["notice_fallback"] = []                             # removed in Settings
    before = json.loads(json.dumps(store.data[TAG]))
    ans, err = await _share(h)
    assert err is None and ans["share"]["stops"] == [["notify.smtp_home", ""], ["", ME]], "who stops being told"
    assert ans["share"]["after"] == want, "where the house's alarms go afterwards ([]: nobody)"
    assert {k: ans["share"][k] for k in CHANGES} == {k: changes.get(k, []) for k in CHANGES}, "what the press changes"
    done, err = await _share(h, stops=ans["share"]["stops"])
    assert err is None and done["removed"] is True
    assert done["config"].get("notice_places") == [] and "_places_state" not in done["config"], "the form drawn from it"
    assert {k: v for k, v in store.data[TAG].items() if k != "notice_places"} == {
        k: v for k, v in before.items() if k != "notice_places"}, "nothing else about the alert changes"
    assert [list(p) for p in AR.notice_places(h.hass)] == want, "the alarms go where the confirm said"
    assert h.counted.count("alert_places:share_removed") == 1
    store.store.async_save.assert_called()
    again, _e = await _share(h)
    assert again["share"] is None, "nothing left to remove: no Remove"


def _says_what_changes(h, share, alarms_before):
    """The share names exactly what the press changes for the house's alarms: who is no longer told, who is newly told
    (split by why, all of them), and the stops still told."""
    after = AR._as_sent(h.hass, AR.notice_places(h.hass))  # noqa: SLF001
    assert after == share["after"], "where the confirm said"
    assert share["gone"] == [p for p in alarms_before if p not in after], "no longer told at all"
    assert sorted(share["new_kept"] + share["new_other"]) == sorted(p for p in after if p not in alarms_before), "newly told"
    stops = AR._as_sent(h.hass, share["stops"])  # noqa: SLF001
    assert sorted(share["still_kept"] + share["still_other"]) == sorted(p for p in stops if p in after)


async def test_3_over_made_up_houses_remove_takes_only_the_share_and_names_who_is_newly_told(monkeypatch):
    """The alert's own notice_places only shrinks, and nothing else about it changes; the house's alarms may gain
    someone (the next alert, or the kept place standing in), and the confirm names every one by name."""
    rng, removed = random.Random(1227), 0
    for _n in range(300):
        made = _made_up(rng)
        h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        await _settle(monkeypatch, h)
        for key in list(store.data):
            share = AR.alarm_share(h.hass, key)
            if share is None:
                continue
            held = AR.clean(store.data[key].get("notice_places")) or []
            rest = {k: v for k, v in json.loads(json.dumps(store.data[key])).items() if k != "notice_places"}
            alarms_before = AR._as_sent(h.hass, AR.notice_places(h.hass))  # noqa: SLF001
            assert (await AR.async_remove_alarm_share(h.hass, key, share["stops"]))["removed"] is True, made
            now = AR.clean(store.data[key].get("notice_places")) or []
            assert set(now) <= set(held) and not set(now) & {tuple(p) for p in share["stops"]}, made
            assert {k: v for k, v in store.data[key].items() if k != "notice_places"} == rest, made
            _says_what_changes(h, share, alarms_before)
            removed += 1
    assert removed >= 20, removed


@pytest.mark.parametrize("phones,at", [(5, 0), (5, 3), (6, 0), (6, 4), (9, 2)],
                         ids=["six-alerts-first", "six-alerts-fourth", "seven-alerts-first", "seven-alerts-fifth",
                              "ten-alerts-third"])
async def test_3_with_more_than_five_alerts_the_next_alert_newly_told_is_named(monkeypatch, phones, at):
    """The review's C-2: the alarms read the first five alerts whose places differ, so once this alert gives them
    nothing the next alert's place joins. The confirm names it as newly told; nothing claims nobody is added."""
    others = {f"P{i}": {"on_arrive": True, "notify_service": f"notify.p{i}"} for i in range(phones)}
    order = list(others)
    configs = {**{k: others[k] for k in order[:at]}, TAG: {"email": ME}, **{k: others[k] for k in order[at:]}}
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), **{f"p{i}": OTHER for i in range(phones)}}},
                                  configs)
    await _settle(monkeypatch, h)
    assert store.data[TAG]["notice_places"] == [list(SMTP), list(BY_MAIL)] and AR.alarms_read(h.hass, TAG)
    alarms_before = AR._as_sent(h.hass, AR.notice_places(h.hass))  # noqa: SLF001
    ans, err = await _share(h)
    share = ans["share"]
    nxt = f"notify.p{FOLLOW_MAX - 1}"                       # the first alert past the five, now read
    assert share["new_other"] == [[nxt, ""]] and share["new_kept"] == [], share
    assert share["gone"] == [list(SMTP), list(BY_MAIL)]
    done, _e = await _share(h, stops=share["stops"])
    assert done["removed"] is True
    _says_what_changes(h, share, alarms_before)
    member, _e = await _share(h, admin=False)
    assert member["share"] is None, "nothing left to remove"


FOLLOW_MAX = AR.FOLLOW_TARGETS_MAX


async def test_3_if_what_it_would_remove_changed_nothing_is_removed(monkeypatch):
    h, store = await _saved_with_a_share(monkeypatch)
    for stops in ([["notify.smtp_home", ""]], [], [["notify.pushover", ""], ["", ME]], "x"):
        ans, err = await _share(h, stops=stops)
        assert err is None and ans["removed"] is False, stops
    assert store.data[TAG]["notice_places"] == [["notify.smtp_home", ""], ["", ME]]
    ans, _e = await _share(h, stops=[["", ME]])
    assert ans["changed"] is True and ans["share"]["stops"] == [["notify.smtp_home", ""], ["", ME]], "the share now"


@pytest.mark.parametrize("case", ["waiting", "owner's places", "nothing beyond its places", "past the fifth alert",
                                  "alerts not loaded"])
async def test_3_not_offered_where_it_means_nothing(monkeypatch, case):
    if case == "waiting":
        h, store = await _house_that_waits(monkeypatch, {TAG: {"email": ME}}, {"smtp_home": mail(ALEX)})
        assert (await _page_of(h))["_places_state"] == "waiting"
    elif case == "past the fifth alert":
        phones = {f"P{i}": {"on_arrive": True, "notify_service": f"notify.p{i}"} for i in range(5)}
        h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), **{f"p{i}": OTHER for i in range(5)}}},
                                      {**phones, TAG: {"email": ME}})
        await _settle(monkeypatch, h)
        assert store.data[TAG]["notice_places"] and not AR.alarms_read(h.hass, TAG)
    else:
        h, store = await _saved_with_a_share(monkeypatch)
        if case == "owner's places":
            store.data[TAG] = AR.with_recipients(dict(store.data[TAG]), [("notify.mobile_app_pixel", "")], before=store.data[TAG])
        elif case == "nothing beyond its places":
            store.data[TAG]["notice_places"] = []
        elif case == "alerts not loaded":
            h.hass.data[DOMAIN].pop(DATA_ALERTS)
            ans, err = await _share(h)
            assert ans is None and err == "not_ready"
            return
    before = json.loads(json.dumps(store.data))
    ans, err = await _share(h)
    assert err is None and ans["share"] is None
    done, _e = await _share(h, stops=[["notify.smtp_home", ""], ["", ME]])
    assert done["removed"] is False and json.loads(json.dumps(store.data)) == before


async def _page_of(h, addr=TAG):
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    return conn.send_result.call_args.args[1]["configs"].get(addr, {})


async def test_3_a_member_is_not_told_other_places_by_name_and_saving_rules_apply(monkeypatch):
    h, _store = await _saved_with_a_share(monkeypatch, {"BB:00": PHONE_ALERT})
    ans, err = await _share(h, admin=False)
    assert err is None and ans["share"]["after"] is None and ans["share"]["after_someone"] is True
    assert ans["share"]["stops"] == [["notify.smtp_home", ""], ["", ME]], "this alert's own share, which its form shows"
    assert getattr(ws_follow.ws_follow_alert_alarms_remove, "enhanced_security_gated", False), "as saving the alert"
    assert getattr(ws_follow.ws_follow_alert_save, "enhanced_security_gated", False)



FORMS = ["follow-basic", "follow-advanced", "manage"]


@pytest.mark.parametrize("form", FORMS)
def test_3_the_forms_remove_names_who_stops_and_where_alarms_go_and_is_drawn_from_the_answer(page, form):
    got = page["remove"][form]["removed"]
    first, confirm, after = got["steps"]
    line = "Alarms go to notify.smtp_home; jordan@example.com by mail through this alert."
    assert first["remove"] and first["alarmsLine"] and first["removeButton"] and first["lines"] == [line], first
    lines = confirm["lines"]
    assert lines[:3] == [line, "Alarms will no longer go to notify.smtp_home; jordan@example.com by mail through this alert.",
                         "No longer told of alarms at all: notify.smtp_home; jordan@example.com by mail."], lines
    # The place by the name the page knows for it (an earlier drawing on this page learnt "Pixel 7").
    assert lines[3].startswith("After this, alarms go to ") and lines[3].endswith("notify.mobile_app_pixel)."), lines
    assert lines[4] == "Yes, removeNo"
    key = "AA:00" if form == "manage" else "ble:x"
    assert got["asked"] == [{"addr": key}, {"addr": key, "stops": [["notify.smtp_home", ""], ["", "jordan@example.com"]]}]
    assert not after["remove"] and not after["alarmsLine"], "drawn again from the server's answer"


@pytest.mark.parametrize("form", FORMS)
def test_3_the_confirm_names_who_is_newly_told_and_who_is_still_told_and_why(page, form):
    """C-2 and C-7: a place newly told is named as such, the kept place still told says why; to a member, only that
    someone is newly told."""
    lines = page["remove"][form]["newly"]["steps"][1]["lines"]
    for want in ("No longer told of alarms at all: jordan@example.com by mail.",
                 "Still told of alarms, as the place PadSpan kept at the update for when no Follow alert gives one: "
                 "notify.smtp_home.",
                 "Newly told of alarms: notify.p4. Alarms take the places of five alerts at most, and another alert takes "
                 "this one's turn.",
                 "After this, alarms go to notify.smtp_home; notify.p4."):
        assert want in lines, (want, lines)
    member = page["remove"][form]["memberAdds"]["steps"][1]["lines"]
    assert "After this, alarms also go to a place they did not go to before." in member
    assert not any("notify." in l for l in member[2:]), "no other place by name to a member"
    plain = page["remove"][form]["member"]["steps"][1]["lines"]
    assert not any("did not go to before" in l for l in plain)


SETTLED_PICK = "PadSpan picked this when it was updated: it is where these went until then. You can change it."
PRESSED_PICK = "PadSpan saved this when an administrator pressed Save now: what it could pick at that moment."
LEFT_OUT = ("jordan@example.com was typed here before. It is not among this alert's places. To send these to it, add it on "
            "a row of its own and save.")
REFUSED = "Nothing in your Home Assistant can mail it now, so that save is refused until something can."
NOBODY_LINE = "Nobody gets these alerts until you pick where to send them."

# A house's alerts from before the update: a place picked, no address; no place (only room changes ticked, which were
# never sent: nobody to tell for them); an address typed, with a place picked, the address left out (nothing could
# mail it at the save).
TABLE_ALERTS = {"placed": {"on_arrive": True}, "nobody": {"on_room_change": True}, "typed": {"on_arrive": True, "email": ME}}
# What the house waited for when it was saved: an integration not loaded, an SMTP entity down, the targets changing
# between two looks, nothing but the settle's second look.
WAYS = [f"{way}-{reason}" for way in ("pressed", "settled") for reason in ("integration", "mailbox", "changing", "none")]
GMAIL = {"jordan_gmail_com": ("google_mail", None)}


async def _saved_after_waiting(monkeypatch, way, reason):
    """TABLE_ALERTS in a house from before the update with Pushover, saved one way: "pressed", Save now while it waits
    for `reason`; "settled", by itself once that wait ended. Integration: SMTP's entry retrying for the press (the
    typed address got these before the update, through SMTP), Telegram's for the settle (no mail at all, so it never
    did). Mailbox: an SMTP entity down that mails someone else (it takes no address: the typed one never got these).
    Changing: a target there at one look and gone at the next. None: the press between the settle's two looks."""
    down = reason == "mailbox"
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}, "entities": E_ALEX if down else None,
                                                "down": ("notify.home_alex",) if down else ()},
                                  json.loads(json.dumps(TABLE_ALERTS)))
    clock = [1000.0]
    monkeypatch.setattr(AR, "_now", lambda: clock[0])
    if reason == "integration":
        _entries(h, "smtp" if way == "pressed" else "telegram")
    if reason == "changing":
        h.registry["aaa_mail"] = h.registry["pushover"]
        await AR.async_freeze(h.hass)
        del h.registry["aaa_mail"]
        clock[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(h.hass)
    assert not AR.house_saved(h.hass)
    assert {w[0] for w in AR.waiting_for(h.hass)} == (set() if reason == "none" else {reason}), AR.waiting_for(h.hass)
    if way == "pressed":
        ans, _e = await _save_now(h)
        done, err = await _save_now(h, ans["preview"]["seen"])
        assert err is None and done["saved"] is True
    else:
        _entries(h)
        if down:
            h.hass.states.get("notify.home_alex").state = "unknown"
        clock[0] += AR.CHECK_EVERY_S
        await _settle(monkeypatch, h, clock)
    assert AR.house_saved(h.hass) and store.data["typed"]["address_not_used"] == ME, store.data
    return h, store


ADMIN, MEMBER_ES = "an administrator", "a member, Enhanced security on"
# What someone who may not save an alert reads of its places (the owner's choice, 2026-12-28): how many, and who sets
# them; never which.
GOES_ONE = "Goes to 1 place. An administrator sets where it goes."
NOT_PICKED = "An administrator has not picked where it goes yet."


def _members_copy(command: str, answer: dict) -> dict:
    """An answer as the guard sends it to a member with Enhanced security on (member_answers.py, member_view)."""
    from collections import OrderedDict

    from custom_components.padspan_ha.member_answers import declaration
    from custom_components.padspan_ha.ws_common import member_view
    h = {"salt": b"x" * 32, "fwd": OrderedDict(), "back": OrderedDict(), "text": OrderedDict(), "safe": frozenset(),
         "builds": {}, "keys": frozenset()}
    return member_view(h, declaration(command), answer)


def _table_want(way, reason, now, kind, who=ADMIN):
    """The lines an alert's places show after the save, written out: where it goes and the line for the way it was
    saved (no place: none, and nobody gets them); the address left out: that it was typed here, not among its places,
    how to add it and, only while nothing can mail it, that the save is refused. Anyone who may not save the alert
    reads how many places it goes to and that an administrator sets them, or that none is picked yet."""
    if who != ADMIN:
        return [NOT_PICKED if kind == "nobody" else GOES_ONE]
    if kind == "nobody":
        offered = "notify.jordan_gmail_com" if now == "something mails it" else \
            "notify.home_alex" if reason == "mailbox" else "notify.pushover"
        return [NOBODY_LINE, f"Auto-detect would pick {offered} now.Use {offered}"]
    goes = "Goes to: jordan@example.com Alex (notify.home_alex)." if reason == "mailbox" else "Goes to: notify.pushover."
    want = [goes, PRESSED_PICK if way == "pressed" else SETTLED_PICK]
    if kind == "typed":
        want.append(LEFT_OUT if now == "something mails it" else f"{LEFT_OUT} {REFUSED}")
    return want


async def _as(h, who, handler, msg):
    """A command's answer as this person: an administrator, or a member with Enhanced security on (the answer trimmed
    for them, as Home Assistant sends it)."""
    member = who == MEMBER_ES
    h.settings["enhanced_security"] = member
    h.settings["enhanced_security_choice"] = "on" if member else None
    conn = MagicMock()
    conn.user = NS(is_admin=not member, id="u1" if member else "a1")
    try:
        await handler(h.hass, conn, msg)
    finally:
        h.settings["enhanced_security"] = False
        h.settings["enhanced_security_choice"] = None
    return conn


@pytest.mark.parametrize("case", WAYS)
async def test_2_after_the_save_each_line_of_the_form_is_true_for_every_way_and_every_kind_of_alert(monkeypatch, tmp_path,
                                                                                                    case):
    """The recheck of a25dca0e2, C-1 and C-2, and of 7e07a810d, C-1: the forms drawn from the server's real answers
    after the update's save, both ways, whatever the house waited for, for each kind of alert, with nothing able to
    mail the typed address now and with something able to (Google Mail set up since), as an administrator and as a
    member with Enhanced security on. The Save-now line names no reason; the left-out line claims nothing about the
    past and says the save is refused only while it is (the server's _unused_can_mail); nobody is told to do what the
    server refuses them (the member's every save is refused)."""
    if _NODE is None:
        pytest.skip("node is not installed")
    way, reason = case.split("-")
    h, _store = await _saved_after_waiting(monkeypatch, way, reason)
    cases = {}
    for now in ("nothing mails it", "something mails it"):
        if now == "something mails it":
            h.registry["jordan_gmail_com"] = NS(job=NS(target=_owner(h, "google_mail", GMAIL)))
        assert AR.can_mail(h.hass, ME) is (now == "something mails it")
        for who in (ADMIN, MEMBER_ES):
            configs = (await _as(h, who, ws_follow.ws_follow_alert_get, {"id": 1})).send_result.call_args.args[1]["configs"]
            services = (await _as(h, who, ws_notify.ws_notify_services_list, {"id": 2})).send_result.call_args.args[1]
            if who == MEMBER_ES:                 # as the guard sends them, by member_answers.py
                full, configs = configs, _members_copy("follow_alert_get", {"configs": configs})["configs"]
                services = _members_copy("notify_services_list", services)
            add = {**(full if who == MEMBER_ES else configs)["typed"],
                   "recipients": [*(full if who == MEMBER_ES else configs)["typed"]["recipients"], ["", ME]]}
            if who == MEMBER_ES:
                # Refused whatever is shown: the member's lines tell them to do nothing.
                conn = await _as(h, who, ws_follow.ws_follow_alert_save,
                                 {"id": 3, "type": "padspan_ha/follow_alert_save", "addr": "typed", "config": add})
                assert conn.send_error.called and not conn.send_result.called
            elif now == "nothing mails it":
                # The add the line tells of, refused while it says so.
                _a, err = await _try_save(h, h.hass.data[DOMAIN][DATA_ALERTS], "typed", add)
                assert err == "no_mail_service"
            cases.update({f"{now}/{who}/{kind}": {"cfg": configs[kind], "services": services,
                                                  "admin": who == ADMIN, "enhanced": who == MEMBER_ES}
                          for kind in TABLE_ALERTS})
    # Once something can mail it, the add the line tells of is taken, and the line goes with the mark.
    _a, err = await _try_save(h, h.hass.data[DOMAIN][DATA_ALERTS], "typed",
                              {**full["typed"], "recipients": [*full["typed"]["recipients"], ["", ME]]})
    assert err is None and "address_not_used" not in h.hass.data[DOMAIN][DATA_ALERTS].data["typed"]
    got = _drawn(tmp_path, cases)
    for name in cases:
        now, who, kind = name.split("/")
        assert {form: got[name][form] for form in FORMS} == {form: _table_want(way, reason, now, kind, who) for form in FORMS}, name


def _drawn(tmp_path, cases):
    """{case: {"cfg", "services", "admin"?, "enhanced"?}} drawn in each alert form (tests/js/alarm_places.mjs --table):
    {case: {form: the lines under its places}}."""
    table = tmp_path / "table.json"
    table.write_text(json.dumps(cases), encoding="utf-8")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "alarm_places.mjs"), str(_WWW), "--table", str(table)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


# Each state an alert's places can be drawn in -> (the alert as follow_alert_get gives it, the lines to whoever may save
# it, the lines to anyone else). An editor is told what to do; anyone else reads what is so and who can change it.
_PUSH = [["notify.pushover", ""]]
_DECIDED = {"notify_service": "", "email": "", "recipients_of": ["", ""]}
_UNUSED = {**_DECIDED, "on_arrive": True, "recipients": _PUSH, "address_not_used": ME, "_unused_one_address": ME,
           "_unused_mailboxes": [ME], "_unused_reached_by": {ME: []}}
_GOES = "Goes to: notify.pushover."
_WAIT = ("Until PadSpan saves where this alert goes, once Home Assistant has finished setting up, it goes where "
         "Auto-detect sent it. ")
ROOM_NEVER = "Its room changes were never sent: nobody to tell for them."
_TWO = [["notify.pushover", ""], ["", ME]]
FORM_STATES = {
    "nobody": ({**_DECIDED, "on_arrive": True, "recipients": [], "_places_state": "nobody"},
               [NOBODY_LINE, "Auto-detect would pick notify.pushover now.Use notify.pushover"], [NOT_PICKED]),
    "waiting": ({"on_arrive": True, "_places_state": "waiting", "_places_now": {"alert": _PUSH, "alarms": []}},
                ["PadSpan will save notify.pushover as its places: the automatic pick.",
                 _WAIT + "Or pick this alert's places: they are used at once, and the automatic pick no longer gets it."],
                [_WAIT + "An administrator can pick this alert's places: they are used at once."]),
    "room changes never sent": ({**_DECIDED, "on_room_change": True, "recipients": _PUSH},
                                [_GOES, f"{ROOM_NEVER} Save to send them to these places too."], [GOES_ONE]),
    "picked at the update": ({**_DECIDED, "on_arrive": True, "recipients": _PUSH, "picked_at_update": _PUSH},
                             [_GOES, SETTLED_PICK], [GOES_ONE]),
    "left out, something mails it": ({**_UNUSED, "_unused_can_mail": True}, [_GOES, LEFT_OUT], [GOES_ONE]),
    "left out, nothing mails it": ({**_UNUSED, "_unused_can_mail": False}, [_GOES, f"{LEFT_OUT} {REFUSED}"], [GOES_ONE]),
    "two places": ({**_DECIDED, "on_depart": True, "recipients": _TWO},
                   [f"Goes to: notify.pushover; {ME} by mail."], ["Goes to 2 places. An administrator sets where it goes."]),
}
# Who reads the form: (is an administrator, Enhanced security on) -> whether they may save the alert (the server's
# admin_if_enhanced_security on follow_alert_save).
PEOPLE = {"administrator": (True, False), "administrator, Enhanced security on": (True, True),
          "member": (False, False), "member, Enhanced security on": (False, True)}


@pytest.mark.parametrize("state", list(FORM_STATES))
def test_c_1_only_whoever_may_save_an_alert_is_told_to_change_it(tmp_path, state):
    """The re-check of 046ffe439, C-1: every instruction in an alert's places (the nobody line and its Use button, a
    waiting alert's "pick this alert's places", the room changes' "Save to send them", the settled "You can change it",
    the left-out address's "add it and save") goes only to whoever may save the alert: the save's own permission, one
    fact (views/alert_recipients.js mayChange). Anyone else reads the alert and how many places it goes to, never
    which (the owner's choice, 2026-12-28: a member with Enhanced security on is sent the alert and services as the
    guard sends them, member_answers.py), that an administrator sets them, and no control they can't use is drawn.
    Each form (Follow Basic and Advanced, Manage), each person."""
    if _NODE is None:
        pytest.skip("node is not installed")
    cfg, editor, other = FORM_STATES[state]
    services = {"services": ["notify.pushover"], "suggested": "notify.pushover", "waiting": [], "mail_targets": []}
    trimmed = {"cfg": _members_copy("follow_alert_get", {"configs": {"a": ws_follow._counted(None, cfg)}})["configs"]["a"],
               "services": _members_copy("notify_services_list", services)}
    got = _drawn(tmp_path, {who: {"cfg": cfg, "services": services, "admin": admin, "enhanced": enhanced,
                                  **(trimmed if enhanced and not admin else {})}
                            for who, (admin, enhanced) in PEOPLE.items()})
    for who, (admin, enhanced) in PEOPLE.items():
        may = admin or not enhanced
        for form in FORMS:
            assert got[who][form] == (editor if may else other), (who, form)
            controls = got[who][f"{form}:controls"]
            if may:
                assert "select" in controls["places"] and controls["save"] >= 1 and controls["ticks"] >= 1, (who, form, controls)
                assert controls["test"] == 1, (who, form, controls)
            else:
                assert controls == {"places": [], "save": 0, "remove": 0, "ticks": 0, "test": 0}, (who, form, controls)
                text = got[who][f"{form}:text"]
                assert "notify." not in text and "pushover" not in text and "@" not in text, (who, form, text)


async def _services(h):
    conn = MagicMock()
    await ws_notify.ws_notify_services_list(h.hass, conn, {"id": 2})
    return conn.send_result.call_args.args[1]


def _smtp(h, name, *recipients):
    """An SMTP notify service set up since, with its own list of recipients (Home Assistant's SMTP always has one)."""
    from tests.test_alert_links import Integration
    o = Integration(_service_name=name, registered_targets={}, recipients=list(recipients))
    h.loaded.setdefault("smtp", []).append(o)
    h.registry[name] = NS(job=NS(target=o._async_notify_message_service))


# The rows the owner gives the alert -> whether they reach the address left out at the update: a row reaches a mailbox
# it names, or one its target mails by its own list when told no address (told another address, it mails that one).
REACH = {"a mail service whose own list is the address": ([["notify.smtp_j", ""]], True),
         "the address on a row of its own": ([["", ME]], True),
         "that mail service told another address": ([["notify.smtp_j", ALEX]], False),
         "a mail service whose own list is someone else": ([["notify.smtp_k", ""]], False),
         "another place": ([["notify.pushover", ""]], False)}


@pytest.mark.parametrize("rows_are", sorted(REACH))
async def test_b_1_the_left_out_line_and_its_mark_go_exactly_when_a_row_reaches_the_address(monkeypatch, tmp_path,
                                                                                            rows_are):
    """The re-check of 7e07a810d, B-1: SMTP set up after the update with the address left out as its own recipient,
    picked with no address beside it, mails the address with every alert. The form said "add it on a row of its own and
    save", which mailed it twice. One rule decides whether the rows reach it (alert_recipients.row_reaches): the Save
    drops the mark by it, and the form, as the rows are edited and once saved, shows the line exactly when they do
    not."""
    if _NODE is None:
        pytest.skip("node is not installed")
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {"typed": {"on_arrive": True, "email": ME}})
    await _settle(monkeypatch, h)
    assert store.data["typed"]["address_not_used"] == ME
    _smtp(h, "smtp_j", ME)
    _smtp(h, "smtp_k", ALEX)
    rows, reached = REACH[rows_are]
    page = await _page_of(h, "typed")
    editing = {**page, "recipients": rows, "recipients_of": [page.get("notify_service") or "", page.get("email") or ""]}
    _a, err = await _try_save(h, store, "typed", {**page, "recipients": rows})
    assert err is None, err
    assert ("address_not_used" in store.data["typed"]) is not reached, store.data["typed"]
    services = await _services(h)
    got = _drawn(tmp_path, {"editing": {"cfg": editing, "services": services},
                            "saved": {"cfg": await _page_of(h, "typed"), "services": services}})
    for name, forms in got.items():
        for form in FORMS:
            assert any("was typed here before" in line for line in forms[form]) is not reached, (name, form, forms[form])


@pytest.mark.parametrize("mails", [True, False], ids=["something mails it", "nothing mails it"])
async def test_c_2_a_waiting_alert_with_an_old_mark_has_no_left_out_line_until_it_is_saved(monkeypatch, tmp_path, mails):
    """The re-check of 7e07a810d, C-2: an alert set back to Auto-detect by an older PadSpan (which keeps the mark it does
    not know), with the settings from before the update, waits again. Its form shows the automatic pick it goes by
    (which may mail the address), and the update's save will write its marks afresh (C-3): the old mark says nothing
    true while it waits, so the read gives no left-out fields and the form no line. Once saved, the line is there
    exactly when that save left the address out."""
    if _NODE is None:
        pytest.skip("node is not installed")
    services = {"smtp_home": mail(ALEX), "pushover": OTHER} if mails else {"pushover": OTHER}
    h, store = await _saved_house(monkeypatch, {"services": services},
                                  {"typed": {"on_arrive": True, "email": ME, "address_not_used": ME}})
    page = await _page_of(h, "typed")
    assert page["_places_state"] == "waiting" and not any(k.startswith("_unused") for k in page), page
    svc = await _services(h)
    await _settle(monkeypatch, h)
    assert ("address_not_used" in store.data["typed"]) is not mails, store.data["typed"]
    got = _drawn(tmp_path, {"waiting": {"cfg": page, "services": svc},
                            "saved": {"cfg": await _page_of(h, "typed"), "services": await _services(h)}})
    for form in FORMS:
        waiting = got["waiting"][form]
        assert waiting[0] == ("PadSpan will save jordan@example.com by mail; notify.smtp_home as its places: the automatic pick."
                              if mails else "PadSpan will save notify.pushover as its places: the automatic pick."), waiting
        assert not any("was typed here before" in line for line in waiting), waiting
        assert any("was typed here before" in line for line in got["saved"][form]) is not mails, got["saved"][form]


# What happens to an alert after Save now saved it, and whether its places are still the ones that press wrote.
AFTER_PRESS = {"the automatic save": False, "the owner picks other places": False, "the owner saves the same places": True,
               "a save with no rows from a form drawn waiting": True, "remove its share of the alarms": True}


@pytest.mark.parametrize("after", sorted(AFTER_PRESS))
async def test_2_the_save_now_mark_belongs_to_the_save_that_wrote_the_places(monkeypatch, after):
    """The recheck of a25dca0e2, C-3: saved_now says the alert's places were written by an administrator's Save now.
    It goes with those places (as picked_at_update): kept while they are the press's (the owner's save of the same
    places, a save with no rows that leaves them as stored, Remove, which changes only the alarms' share); dropped when
    another save writes them (the owner's own places; the automatic save of an alert set back to Auto-detect since,
    which writes all its marks afresh, the address nothing could mail too)."""
    h, store = await _house_that_waits(monkeypatch, {TAG: {"email": ME}, "BB:00": {"on_arrive": True}})
    ans, _e = await _save_now(h)
    done, err = await _save_now(h, ans["preview"]["seen"])
    assert err is None and done["saved"] is True and store.data[TAG]["notice_places"] == [["notify.smtp_home", ""], ["", ME]]
    assert all(c.get("saved_now") is True for c in store.data.values()), store.data
    _entries(h)                                                     # Google Mail loaded since
    key = "BB:00"
    if after == "the automatic save":
        # Set back to Auto-detect by an older PadSpan, keeping the marks it does not know, with no recipients_of (a
        # backup from before the update restored): the house's next look saves it again, by itself.
        key = "CC:00"
        store.data[key] = {"on_arrive": True, "email": ME, "saved_now": True, "address_not_used": ME}
        await _settle(monkeypatch, h, [9000.0])
        assert not AR.waiting(store.data[key]) and store.data[key]["picked_at_update"] == store.data[key]["recipients"]
        assert "address_not_used" not in store.data[key], "something mails it now: that save's own finding"
    elif after == "remove its share of the alarms":
        key = TAG
        share, _e = await _share(h)
        gone, err = await _share(h, stops=share["share"]["stops"])
        assert err is None and gone["removed"] is True and store.data[TAG]["notice_places"] == []
    else:
        page = await _page_of(h, key)
        rows = {"the owner picks other places": [["notify.mobile_app_pixel", ""]],
                "the owner saves the same places": page["recipients"],
                "a save with no rows from a form drawn waiting": []}[after]
        extra = {"_places_state": "waiting"} if not rows else {}
        _a, err = await _try_save(h, store, key, {**page, **extra, "recipients": rows})
        assert err is None, err
    cfg = store.data[key]
    assert (cfg.get("saved_now") is True) is AFTER_PRESS[after], cfg
    assert "picked_at_update" in cfg or "saved_now" not in cfg, "never without the places it is about"


# The rows an owner's Save sends -> whether the stored saved_now stays as it was (else it is absent after).
ROW_MODES = {"no rows, from a form drawn waiting": True, "the same places": True, "other places": False,
             "a new alert": False}
PAGE_SAYS = [None, True, False, "yes", 1, []]           # None: the page sends no saved_now at all


@pytest.mark.parametrize("mode", sorted(ROW_MODES))
@pytest.mark.parametrize("way", ["settled", "pressed"])
async def test_2_the_save_marks_which_way_the_house_was_saved_and_the_page_cannot(monkeypatch, way, mode):
    """saved_now is written on each alert Save now saves, never by the settle. Through the real save
    (ws_follow_alert_save), whatever the page sends for it (nothing, true, false, or a value of another type), the
    stored mark after is the server's own: as it was while the places stay the update's (no rows from a form drawn
    waiting, left as stored; the same places), absent once the owner gives other places (C-3) and on a new alert."""
    for page_says in PAGE_SAYS:
        h, store = await _house_that_waits(monkeypatch, {TAG: {"on_arrive": True, "email": ME}, "BB:00": {"on_arrive": True}},
                                           {"pushover": OTHER, "mobile_app_pixel": PHONE})
        if way == "pressed":
            ans, _e = await _save_now(h)
            done, _e = await _save_now(h, ans["preview"]["seen"])
            assert done["saved"] is True
        else:
            _entries(h)
            await _settle(monkeypatch, h)
        assert AR.house_saved(h.hass)
        assert {k: c.get("saved_now") for k, c in store.data.items()} == {k: (True if way == "pressed" else None) for k in store.data}
        key = "DD:00" if mode == "a new alert" else TAG
        page = {"on_arrive": True} if mode == "a new alert" else await _page_of(h, TAG)
        before = json.loads(json.dumps(store.data.get(key, {})))
        rows = {"no rows, from a form drawn waiting": [], "the same places": page.get("recipients"),
                "other places": [["notify.mobile_app_pixel", ""]], "a new alert": [["notify.mobile_app_pixel", ""]]}[mode]
        sent = {**page, "recipients": rows, **({"_places_state": "waiting"} if not rows else {})}
        sent.pop("saved_now", None)
        if page_says is not None:
            sent["saved_now"] = page_says
        _a, err = await _try_save(h, store, key, sent)
        assert err is None, (page_says, err)
        want = before.get("saved_now") if ROW_MODES[mode] else None
        assert store.data[key].get("saved_now") == want and ("saved_now" in store.data[key]) is (want is not None), \
            (page_says, store.data[key])


@pytest.mark.parametrize("form", FORMS)
def test_3_nobody_afterwards_is_said_in_red_words_and_a_changed_share_is_shown_again(page, form):
    got = page["remove"][form]["nobody"]
    _first, confirm, again = got["steps"]
    nobody = ("After this, nobody is told of alarms: they will show only in Home Assistant's own notifications. Pick where "
              "to send them in Settings.")
    assert nobody in confirm["lines"]
    assert "What this alert gives the alarms changed. Look again." in again["lines"] and again["remove"]


@pytest.mark.parametrize("form", FORMS)
def test_3_remove_is_offered_only_where_it_means_something_and_may_be_used(page, form):
    got = page["remove"][form]
    member = got["member"]["steps"][1]["lines"]
    assert "After this, alarms still go to other places chosen in PadSpan." in member, "no other place named to a member"
    # A member with Enhanced security on reads no place, the alarms' places neither (the owner's choice, 2026-12-28).
    assert not got["enhancedMember"]["steps"][0]["remove"] and not got["enhancedMember"]["steps"][0]["alarmsLine"]
    assert not got["waiting"]["steps"][0]["remove"] and got["waiting"]["steps"][0]["alarmsLine"], "the automatic pick: no Remove"
    assert not got["notRead"]["steps"][0]["remove"] and not got["notRead"]["steps"][0]["alarmsLine"]
    assert not got["enhancedMember"]["asked"] and not got["waiting"]["asked"] and not got["notRead"]["asked"]

# ── the opt-in report ───────────────────────────────────────────────────────

ALERT_PLACES = {"alert_places:backup_sent", "alert_places:saved_now", "alert_places:share_removed"}


def test_the_report_counts_each_choice_as_a_closed_list_of_numbers():
    """telemetry.ALERT_PLACES_EVENTS: a closed list (a made-up word is refused), each counted where it happens by a
    literal call; the summary prints each over the window and the Install Base names each."""
    import importlib.util
    import re
    from pathlib import Path
    from custom_components.padspan_ha import telemetry as T
    root = Path(__file__).resolve().parents[1]
    assert T.ALERT_PLACES_EVENTS == ALERT_PLACES
    assert all(T.event_allowed(e) for e in ALERT_PLACES)
    for bad in ("alert_places:notify.pushover", "alert_places:jordan@example.com", "alert_places:", "alert_places:backup_sent:x"):
        assert not T.event_allowed(bad), bad
    src = (root / "custom_components" / "padspan_ha" / "alert_recipients.py").read_text(encoding="utf-8")
    assert all(re.search(rf'bump\(hass, "{e}"\)', src) for e in ALERT_PLACES), "a literal call site each"
    spec = importlib.util.spec_from_file_location("telemetry_summary", root / "server" / "telemetry_summary.py")
    summ = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summ)
    lines = summ.alert_counts_section({"a": {"env": {"alert_counts": {"total": 1, "house_saved": True}}}},
                                      [{"install_id": "a", "usage": {e: 3 for e in ALERT_PLACES}},
                                       {"install_id": "b", "usage": {e: 1 for e in ALERT_PLACES}}])
    for _k, label in summ._ALERT_PLACES:  # noqa: SLF001
        assert any(label in ln and ln.split()[-3:-1] == ["4", "2"] for ln in lines), (label, lines)
    assert {k for k, _l in summ._ALERT_PLACES} == ALERT_PLACES  # noqa: SLF001
    ib = (root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    assert all(f'"{e}":' in ib for e in ALERT_PLACES)
