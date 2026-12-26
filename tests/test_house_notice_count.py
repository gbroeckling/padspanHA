# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The opt-in report's count of a notice about the house (telemetry.HOUSE_NOTICE_EVENTS), made by its one sender,
presence_coordinator.async_send_follow_notice: once per notice, by what came of it (sent to someone, shown only in
Home Assistant, reached nobody), and "later" when it waited to be said again (Home Assistant starting, or the alerts
not loaded); never twice for a notice sent to several places or said again by its alarm's latch; nothing kept with
the report off; a counting error never touches the notice."""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import alert_recipients as AR
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DOMAIN
from custom_components.padspan_ha.flood_latch import _on_state_changed
from tests.test_flood_latch import (  # noqa: F401 — the fixtures, and the helpers they go with
    _EID,
    _hass_live,
    _live_store,
    _notify_event,
    _start,
    _starting,
    notices,
    shown,
)

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"


def _on(report=True):
    st = _live_store()
    st.data["telemetry_enabled"] = report
    return st, _hass_live(st)


def _counted(hass) -> dict:
    return {k: v for k, v in (hass.data[DOMAIN].get(T._DATA_COUNTERS) or {}).items()  # noqa: SLF001
            if k.startswith("house_notice:")}


async def _run(hass):
    while hass.tasks:
        await hass.tasks.pop(0)


async def test_an_alarm_sent_to_two_places_counts_once_as_sent(notices, shown):
    st, hass = _on()
    await FL._async_latch(hass, _EID)  # noqa: SLF001
    assert len(notices.sent) == 2
    assert _counted(hass) == {"house_notice:alarm:sent": 1}


async def test_an_alarm_nobody_took_counts_as_shown_and_one_not_even_shown_as_none(notices, shown):
    notices.targets.clear()
    st, hass = _on()
    await FL._async_latch(hass, _EID)  # noqa: SLF001
    assert shown.made and _counted(hass) == {"house_notice:alarm:shown": 1}
    shown.fails = True
    st2, hass2 = _on()
    assert await PC.async_send_follow_notice(hass2, "PadSpan: t", "m", "Emergency alarm notice",
                                             notification_id="x") == ""
    assert _counted(hass2) == {"house_notice:alarm:none": 1}


async def test_a_notice_asked_while_home_assistant_starts_counts_later_then_what_came_of_it(notices, shown, monkeypatch):
    kept = _starting(monkeypatch)
    st, hass = _on()
    got = await PC.async_send_follow_notice(hass, "PadSpan: t", "m", "Robovac beacon notice",
                                            notification_id="padspan_ha_beacon_off_r1")
    assert got == "later" and _counted(hass) == {"house_notice:robovac:later": 1}
    await _start(monkeypatch, kept, hass)
    assert _counted(hass) == {"house_notice:robovac:later": 1, "house_notice:robovac:sent": 1}


async def test_a_notice_held_while_the_alerts_load_counts_later_then_once_when_said(notices, shown, monkeypatch):
    """Shown at once and held (alert_recipients.hold_notice): the held one, said once the alerts have loaded
    (async_alerts_loaded calls the sender with the kept notice), counts what came of it; the first call is "later"."""
    monkeypatch.setattr(AR, "notice_places", lambda hass, kind="alarm": AR.NOT_KNOWN)
    st, hass = _on()
    got = await PC.async_send_follow_notice(hass, "PadSpan: Vacation Mode ended", "m", "Vacation mode: turned-off notice",
                                            notification_id="padspan_ha_vacation_off", kind="vacation")
    assert got == "shown" and _counted(hass) == {"house_notice:vacation:later": 1}
    held = hass.data[DOMAIN].pop(AR._DATA_HELD)  # noqa: SLF001
    monkeypatch.setattr(AR, "notice_places", lambda hass, kind="alarm": list(notices.targets))
    for notice in held:
        await PC.async_send_follow_notice(hass, **notice)
    assert _counted(hass) == {"house_notice:vacation:later": 1, "house_notice:vacation:sent": 1}


async def test_an_alarms_first_notice_said_again_by_its_latch_counts_at_its_first_say_only(notices, shown, monkeypatch):
    real = PC.async_send_follow_notify
    down = {"on": True}

    async def _send(hass, preferred, email, title, message, context=None, link=""):
        if down["on"]:
            raise PC.FollowNotifyNotSent("unavailable", "x", preferred)
        return await real(hass, preferred, email, title, message, link=link)
    monkeypatch.setattr(PC, "async_send_follow_notify", _send)
    st, hass = _on()
    await FL._async_latch(hass, _EID)  # noqa: SLF001
    assert _counted(hass) == {"house_notice:alarm:shown": 1}
    _on_state_changed(hass, _notify_event("notify.mobile_app_phone", "unavailable", "unknown"))   # still down
    await _run(hass)
    down["on"] = False
    _on_state_changed(hass, _notify_event("notify.mobile_app_phone", "unavailable", "unknown"))   # up: it goes
    await _run(hass)
    assert st.data["flood_latches"][_EID]["said"] == "sent"
    assert _counted(hass) == {"house_notice:alarm:shown": 1}


async def test_an_alarms_first_notice_while_the_alerts_load_is_not_held_and_counts_once(notices, shown, monkeypatch):
    """Its latch says it again (it is not kept by the sender): shown is what it did at its first say."""
    monkeypatch.setattr(AR, "notice_places", lambda hass, kind="alarm": AR.NOT_KNOWN)
    st, hass = _on()
    await FL._async_latch(hass, _EID)  # noqa: SLF001
    assert AR._DATA_HELD not in hass.data[DOMAIN]  # noqa: SLF001
    monkeypatch.setattr(AR, "notice_places", lambda hass, kind="alarm": list(notices.targets))
    FL._say_first_notices(hass, only_shown=True)  # noqa: SLF001
    await _run(hass)
    assert len(notices.sent) == 2 and _counted(hass) == {"house_notice:alarm:shown": 1}


async def test_each_caller_lands_on_its_own_kind(notices, shown):
    from custom_components.padspan_ha.robot_beacon import BeaconEngine
    from custom_components.padspan_ha.vacation_mode import async_notify_turned_off
    st, hass = _on()
    await FL._async_latch(hass, _EID)  # noqa: SLF001
    await BeaconEngine._tell_tag_off(SimpleNamespace(hass=hass, _rid=lambda: "r1"), "Kitchen")  # noqa: SLF001
    assert await async_notify_turned_off(hass, {"how": "end_date"}, time.time()) is True
    assert _counted(hass) == {"house_notice:alarm:sent": 1, "house_notice:robovac:sent": 1,
                              "house_notice:vacation:sent": 1}


async def test_with_the_report_off_nothing_is_kept(notices, shown):
    st, hass = _on(report=False)
    await FL._async_latch(hass, _EID)  # noqa: SLF001
    assert len(notices.sent) == 2 and T._DATA_COUNTERS not in hass.data[DOMAIN]  # noqa: SLF001


async def test_a_counting_error_never_touches_the_notice(notices, shown, monkeypatch):
    def _boom(*_a, **_k):
        raise RuntimeError("count")
    monkeypatch.setattr(T, "count_house_notice", _boom)
    st, hass = _on()
    assert await PC.async_send_follow_notice(hass, "PadSpan: t", "m", "Emergency alarm notice",
                                             notification_id="x") == "sent"
    notices.targets.clear()
    assert await PC.async_send_follow_notice(hass, "PadSpan: t", "m", "Emergency alarm notice",
                                             notification_id="x") == "shown"


def test_the_sender_is_the_one_place_that_counts_and_a_send_test_never_does():
    """count_house_notice has one caller (the sender's _notice_counted), and the sender is no Test's: Follow's Send
    Test goes through async_send_follow_alert, which never reaches it."""
    callers = [p.name for p in _CC.glob("*.py") if "count_house_notice(" in p.read_text(encoding="utf-8")]
    assert sorted(callers) == ["presence_coordinator.py", "telemetry.py"], callers
    pc = (_CC / "presence_coordinator.py").read_text(encoding="utf-8")
    body = pc[pc.index("async def async_send_follow_notice("):pc.index("async def async_send_follow_notify(")]
    assert body.count("_notice_counted(") == 3      # held for later, sent, and shown or not even that
    alert = pc[pc.index("async def async_send_follow_alert("):]
    alert = alert[:alert.index("\nasync def ") if "\nasync def " in alert else len(alert)]
    assert "async_send_follow_notice" not in alert


@pytest.mark.parametrize("kind,result", [("Kitchen alarm", "sent"), ("alarm", "maybe")])
def test_a_word_off_the_lists_counts_nothing(kind, result):
    st, hass = _on()
    T.count_house_notice(hass, kind, result)
    assert _counted(hass) == {}
