# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Alerts on Auto-detect saved once the house has settled (alert_recipients.py), in a real Home Assistant.

The main suite's stubs fake what "settled" rests on: a config entry's state from Home Assistant's own list, the
loader's answer to "does this integration have a notify platform", the entity registry, the timer. A wrong answer
there would save a house while a mail service is still away, and who is told would change for good. These read them
from a real Home Assistant:

  a house with a notify target settles, and its alert on Auto-detect is saved with that target;
  a config entry of an integration with a notify platform that failed to set up (a login expired) keeps the house
  waiting, names it, and alerts and alarms meanwhile go by v0.38.374's rule;
  the loader says which integrations have a notify platform (mobile_app, google_mail, group) and which not (sun, met);
  a house with no notify target settles to nobody;
  an entry left by an integration Home Assistant cannot find, and one the owner disabled or ignored, keep nobody waiting;
  an entry in setup retry keeps the house waiting, and once it loads its mail service is the saved pick;
  a notice asked before the alerts have loaded goes to nobody (not the stand-in) and is shown, then once to the
  Follow alert's place when they have;
  the check's timer runs while the house waits, and stops when the entry unloads.

The two readings a check apart are driven by the test (alert_recipients._now and CHECK_EVERY_S), never waited for.
No websocket or HTTP client connects: every component is set up before the entry.
"""

from __future__ import annotations

import asyncio

import pytest
from homeassistant import loader
from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import ServiceCall
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, mock_storage

from .conftest import DOMAIN

TAG = "AA:BB:CC:DD:EE:01"
ALERTS = "padspan_ha.follow_alerts"


@pytest.fixture
def hass_storage():
    """A house from before 0.38.375: one Follow alert on Auto-detect (no target), and settings with no
    notice_fallback (the house not saved yet)."""
    stored = {
        ALERTS: {"version": 1, "minor_version": 1, "key": ALERTS,
                 "data": {TAG: {"on_arrive": True, "on_room_change": False, "email": ""}}},
        "padspan_ha.settings": {"version": 1, "minor_version": 1, "key": "padspan_ha.settings", "data": {"data_mode": "live"}},
    }
    with mock_storage(stored) as data:
        yield data


def _notify_service(hass, name: str) -> list[dict]:
    """A legacy notify service of the house's own (as SMTP's or a phone's): the calls it gets."""
    calls: list[dict] = []

    async def _handle(call: ServiceCall) -> None:
        calls.append(dict(call.data))
    hass.services.async_register("notify", name, _handle)
    return calls


async def _start(hass) -> MockConfigEntry:
    """The web server and the websocket API (as conftest's padspan fixture), then PadSpan, and its alerts in."""
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "websocket_api", {})
    entry = MockConfigEntry(domain=DOMAIN, title="PadSpan HA", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    for _ in range(200):            # the alerts load in the background
        if "alerts" in hass.data[DOMAIN]:
            break
        await asyncio.sleep(0.05)
    return entry


async def _look_twice(hass, monkeypatch) -> None:
    """Two looks at the house a check apart, on the test's clock."""
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    clock = [1_000_000.0]
    monkeypatch.setattr(AR, "_now", lambda: clock[0])
    hass.data[DOMAIN].pop(AR._DATA_SEEN, None)
    await AR.async_freeze(hass)
    clock[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(hass)
    await hass.async_block_till_done()


def _alert(hass) -> dict:
    from custom_components.padspan_ha.const import DATA_ALERTS  # noqa: PLC0415
    return hass.data[DOMAIN][DATA_ALERTS].data[TAG]


async def _unload(hass, entry) -> None:
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert AR._DATA_TIMER not in hass.data.get(DOMAIN, {}), "the check's timer stops with the entry"


async def test_a_house_with_a_notify_target_settles_and_the_alert_is_saved_with_it(hass, hass_storage, monkeypatch):
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    _notify_service(hass, "pushover_home")
    calls = _notify_service(hass, "mail_home")                # "mail" in its name: v0.38.374's first pick
    entry = await _start(hass)
    assert AR.unsettled(hass) == [], AR.unsettled(hass)
    await _look_twice(hass, monkeypatch)
    assert AR.recipients(_alert(hass)) == [("notify.mail_home", "")]
    assert hass.data[DOMAIN]["settings"].data["notice_fallback"] == [["notify.mail_home", ""]]
    assert not AR.pending(hass)
    out = await AR.async_send_alert(hass, _alert(hass), "PadSpan: Keys arrived", "Keys arrived")
    assert [label for _t, _a, label, err in out if err is None] == ["mail_home"] and len(calls) == 1
    await _unload(hass, entry)


async def test_an_integration_that_failed_to_set_up_keeps_the_house_waiting_on_the_old_rule(hass, hass_storage, monkeypatch):
    """Google Mail with an expired login (setup_error): once it is fixed v0.38.374 would send to it again, so the house
    waits, names it, and goes by v0.38.374's rule meanwhile."""
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    from custom_components.padspan_ha import presence_coordinator as PC  # noqa: PLC0415
    calls = _notify_service(hass, "mail_home")
    await loader.async_get_integration(hass, "google_mail")
    MockConfigEntry(domain="google_mail", title="Google Mail", data={}, state=ConfigEntryState.SETUP_ERROR).add_to_hass(hass)
    entry = await _start(hass)
    await _look_twice(hass, monkeypatch)
    assert AR.pending(hass) and AR.waiting(_alert(hass))
    assert ("integration", "Google Mail") in AR.waiting_for(hass) and AR.report_word(hass) == "integration"
    assert AR._DATA_TIMER in hass.data[DOMAIN], "looked at again on a timer while it waits"
    out = await AR.async_send_alert(hass, _alert(hass), "PadSpan: Keys arrived", "Keys arrived")
    assert [label for _t, _a, label, err in out if err is None] == ["mail_home"], "the old rule, meanwhile"
    assert await PC.async_send_follow_notice(hass, "PadSpan: Leak alarm", "Leak", "Emergency alarm notice",
                                             notification_id="padspan_ha_alarm_test") == "sent"
    assert len(calls) == 2
    await _unload(hass, entry)


@pytest.mark.parametrize("domain,has", [("mobile_app", True), ("google_mail", True), ("group", True), ("sun", False), ("met", False)])
async def test_the_loader_says_which_integrations_may_give_a_notify_target(hass, domain, has):
    from types import SimpleNamespace  # noqa: PLC0415
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    if not hasattr(loader, "async_get_loaded_integration"):
        pytest.skip("this Home Assistant has no async_get_loaded_integration: every entry is waited for")
    await loader.async_get_integration(hass, domain)
    assert AR._may_give_notify(hass, SimpleNamespace(domain=domain)) is has


async def test_a_house_with_no_notify_target_settles_to_nobody(hass, hass_storage, monkeypatch):
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    entry = await _start(hass)
    if hass.services.async_services().get("notify"):
        pytest.skip("this Home Assistant set up a notify service of its own")
    await _look_twice(hass, monkeypatch)
    assert not AR.pending(hass) and AR.recipients(_alert(hass)) == [] and not AR.waiting(_alert(hass))
    assert hass.data[DOMAIN]["settings"].data["notice_fallback"] == []
    calls = _notify_service(hass, "mail_new")                 # added later: never picked for it
    await _look_twice(hass, monkeypatch)
    assert await AR.async_send_alert(hass, _alert(hass), "t", "m") == [] and calls == []
    await _unload(hass, entry)


def _set_state(hass, entry: MockConfigEntry, state: ConfigEntryState) -> None:
    """A config entry's state as Home Assistant sets it when the entry loads."""
    if hasattr(entry, "mock_state"):
        entry.mock_state(hass, state)
    else:
        entry._async_set_state(hass, state, None)


async def test_an_entry_of_a_removed_integration_or_one_disabled_or_ignored_keeps_nobody_waiting(hass, hass_storage, monkeypatch):
    """No code to give a notify target (the integration is gone), or the owner turned it off: the house settles."""
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    _notify_service(hass, "mail_home")
    MockConfigEntry(domain="padspan_test_removed_integration", title="Old Thing", data={},
                    state=ConfigEntryState.SETUP_ERROR).add_to_hass(hass)
    MockConfigEntry(domain="google_mail", title="Disabled mail", data={},
                    disabled_by=ConfigEntryDisabler.USER).add_to_hass(hass)
    MockConfigEntry(domain="google_mail", title="Ignored mail", data={}, source=SOURCE_IGNORE).add_to_hass(hass)
    entry = await _start(hass)
    await _look_twice(hass, monkeypatch)
    assert not AR.pending(hass), AR.waiting_for(hass)
    assert AR.recipients(_alert(hass)) == [("notify.mail_home", "")]
    await _unload(hass, entry)


async def test_an_entry_in_setup_retry_keeps_the_house_waiting_and_its_mail_service_is_saved_once_it_loads(hass, hass_storage, monkeypatch):
    """The first review's A-1, end to end: Google Mail retrying its setup when Home Assistant has started. Meanwhile
    the old rule picks Pushover; once it has loaded, its service is the pick v0.38.374 goes to (mail first), and saved."""
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    _notify_service(hass, "pushover_home")
    gmail = MockConfigEntry(domain="google_mail", title="Google Mail", data={}, state=ConfigEntryState.SETUP_RETRY)
    gmail.add_to_hass(hass)
    entry = await _start(hass)
    await _look_twice(hass, monkeypatch)
    assert AR.pending(hass) and ("integration", "Google Mail") in AR.waiting_for(hass)
    calls = _notify_service(hass, "jordan_gmail_com")       # the integration loads, its service comes with it
    _set_state(hass, gmail, ConfigEntryState.LOADED)
    await _look_twice(hass, monkeypatch)
    assert not AR.pending(hass) and AR.recipients(_alert(hass)) == [("notify.jordan_gmail_com", "")]
    await AR.async_send_alert(hass, _alert(hass), "PadSpan: Keys arrived", "Keys arrived")
    assert len(calls) == 1
    _set_state(hass, gmail, ConfigEntryState.NOT_LOADED)     # it was never really set up: nothing to unload at the end
    await _unload(hass, entry)


async def test_a_notice_before_the_alerts_load_goes_to_nobody_then_once_to_the_follow_alerts_place(hass, hass_storage, monkeypatch):
    """The second re-check's R-14 in a real Home Assistant: a saved house whose Follow alert goes to a phone, the old
    pick kept as its stand-in. A notice asked while PadSpan's alerts are not in (taken out here, as a slow start
    leaves them) goes to nobody and shows in Home Assistant's notification; once they are in, it goes to the phone,
    once."""
    from custom_components.padspan_ha import alert_recipients as AR  # noqa: PLC0415
    from custom_components.padspan_ha import presence_coordinator as PC  # noqa: PLC0415
    from custom_components.padspan_ha.const import DATA_ALERTS  # noqa: PLC0415
    assert await async_setup_component(hass, "persistent_notification", {})
    stand_in = _notify_service(hass, "mail_home")
    entry = await _start(hass)
    await _look_twice(hass, monkeypatch)
    assert hass.data[DOMAIN]["settings"].data["notice_fallback"] == [["notify.mail_home", ""]]
    phone = _notify_service(hass, "mobile_app_pixel")
    AR.with_recipients(_alert(hass), [("notify.mobile_app_pixel", "")])
    alerts = hass.data[DOMAIN].pop(DATA_ALERTS)
    got = await PC.async_send_follow_notice(hass, "PadSpan: the robovac's beacon fell off", "Fell off", "Robovac beacon notice",
                                            notification_id="padspan_ha_beacon_off_test")
    assert got == "shown" and stand_in == [] and phone == []
    hass.data[DOMAIN][DATA_ALERTS] = alerts
    await AR.async_alerts_loaded(hass)
    await hass.async_block_till_done()
    assert len(phone) == 1 and stand_in == []
    await AR.async_alerts_loaded(hass)
    assert len(phone) == 1, "once"
    await _unload(hass, entry)
