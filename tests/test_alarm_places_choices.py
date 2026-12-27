# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Three of the owner's choices about where alarms go (2026-12-27), each held as a rule over several houses.

1. "Settings places": when PadSpan's alerts FAILED to load at a start (a damaged file, not the first seconds), the
   house's notices go to the places saved in Settings → Where alarms go (the ones added, and the one PadSpan kept at the
   update; Vacation Mode never to that one), once each, until Home Assistant is restarted. While the alerts are still
   loading nothing changes: held, said once they are in.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from custom_components.padspan_ha import alert_recipients as AR
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha.const import DATA_ALERTS, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER, STORES_NOT_LOADED
from tests.test_follow_address import (  # noqa: F401  (_kitchen, _settled_house: autouse fixtures, active here too)
    ALEX, ME, NOTICES, OTHER, PHONE, TAG, _entries, _kitchen, _saved, _sent, _settled_house, house, mail)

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
    the places an administrator added; then PadSpan's alerts did not load at this start: their load raised, or the
    start's loading is over without them (ws_common.store_state "failed")."""
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE, "pushover": OTHER, "signal": OTHER})
    _entries(h)
    _saved(h, {TAG: AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", "")])},
           [["notify.smtp_home", ""]] if saved else None)
    h.settings["notice_targets"] = [list(a) for a in added]
    alerts = h.hass.data[DOMAIN].pop(DATA_ALERTS)
    if how == "raised":
        h.hass.data[DOMAIN][STORES_NOT_LOADED] = {DATA_ALERTS}
    elif how == "loading over":
        h.hass.data[DOMAIN][STORE_LOADING_OVER] = True
    return h, alerts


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


@pytest.mark.parametrize("how", ["raised", "loading over"])
@pytest.mark.parametrize("which", sorted(HOUSES))
@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_1_alerts_that_failed_to_load_send_the_houses_notices_to_the_settings_places_once(monkeypatch, kind, which, how):
    saved, added, want, want_vacation = HOUSES[which]
    h, alerts = _house_whose_alerts_failed(monkeypatch, saved=saved, added=added, how=how)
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
    # Whatever loads later in this run, nothing is said a second time.
    h.hass.data[DOMAIN][DATA_ALERTS] = alerts
    await AR.async_alerts_loaded(h.hass)
    assert [svc for svc, _d in _sent(h)] == told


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
    h.hass.data[DOMAIN][STORE_LOADING_OVER] = True                     # the start's loading ended without them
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


# ── the opt-in report ───────────────────────────────────────────────────────

ALERT_PLACES = {"alert_places:backup_sent"}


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
