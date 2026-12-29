# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""One device is told once per alert or alarm (presence_coordinator._async_notify within one_send).

A phone has two names in Home Assistant: its notify entity (notify.<x>) and the service the Companion App registered
for it (notify.mobile_app_<x>). With both among an alert's or the alarms' places, the phone was told twice: seen while
a house waits (v0.38.374's loop tells the pick, notify.<x>, beside a Follow target notify.mobile_app_<x>) and after a
Save now that kept both. Which names are one phone is asked of Home Assistant's registries (alert_link.device_of: the
entity's mobile_app login and the service's webhook), never read from the names. It tells nobody new and stops
nobody: a name that could not take it leaves the phone to its other name.
"""
from __future__ import annotations

import asyncio
import sys
import time
from collections import Counter

import pytest

from custom_components.padspan_ha import alert_recipients as AR
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import ws_occupancy as WO
from tests.test_alert_links import PIXEL, House

GALAXY = ("galaxy", "Galaxy", True)
SERVICES = {"mobile_app_pixel": ("mobile_app", None), "mobile_app_galaxy": ("mobile_app", None),
            "family": ("group", ["mobile_app_pixel"]), "pushover": ("pushover", None)}
ENTITIES = {"notify.pixel": ("mobile_app", "pixel"), "notify.galaxy": ("mobile_app", "galaxy")}
# Who each call reaches, as the test's house has them: a group is the group (Home Assistant hands it to its members).
DEVICE = {"mobile_app_pixel": "pixel", "notify.pixel": "pixel", "mobile_app_galaxy": "galaxy", "notify.galaxy": "galaxy",
          "family": "family", "pushover": "pushover"}
LINK = "/padspan-ha?view=guests"

# places -> calls per device
CASES = {
    "entity_only": ([("notify.pixel", "")], {"pixel": 1}),
    "service_only": ([("notify.mobile_app_pixel", "")], {"pixel": 1}),
    "both": ([("notify.pixel", ""), ("notify.mobile_app_pixel", "")], {"pixel": 1}),
    "both_service_first": ([("notify.mobile_app_pixel", ""), ("notify.pixel", "")], {"pixel": 1}),
    "two_phones": ([("notify.pixel", ""), ("notify.mobile_app_galaxy", ""), ("notify.galaxy", "")], {"pixel": 1, "galaxy": 1}),
    "group_and_phone": ([("notify.family", ""), ("notify.pixel", "")], {"family": 1, "pixel": 1}),
    "phone_both_and_another": ([("notify.pixel", ""), ("notify.pushover", ""), ("notify.mobile_app_pixel", "")],
                               {"pixel": 1, "pushover": 1}),
}


_KEEP_CHECKING, _STOP_CHECKS = AR._keep_checking, AR._stop_checks   # the real looks, for the chain below


@pytest.fixture(autouse=True)
def _kitchen(monkeypatch):
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")
    monkeypatch.setattr(AR, "_keep_checking", lambda _h: None)
    monkeypatch.setattr(AR, "_stop_checks", lambda _h: None)


def _house(monkeypatch, **kw):
    return House(monkeypatch, services=SERVICES, entities=ENTITIES, phones=[PIXEL, GALAXY], **kw)


def _per_device(h) -> dict[str, int]:
    return dict(Counter(DEVICE[data.get("entity_id") or svc] for _d, svc, data in h.calls))


def _leak(h):
    return FL._async_say(h.hass, "binary_sensor.sink", "latched", 1_791_938_025.0, {"device_class": "moisture"})


@pytest.mark.parametrize("name", list(CASES))
async def test_a_follow_alert_tells_each_device_once(monkeypatch, name):
    places, want = CASES[name]
    h = _house(monkeypatch)
    cfg = {"notify_service": "", "email": "", "recipients": [list(p) for p in places], "recipients_of": ["", ""]}
    got = await AR.async_send_alert(h.hass, cfg, "PadSpan", "Sam arrived", link=LINK)
    assert _per_device(h) == want
    assert [err for *_x, err in got] == [None] * len(places), "every place has it: told, or told through its other name"


@pytest.mark.parametrize("name", list(CASES))
async def test_the_test_button_tells_each_device_once(monkeypatch, name):
    places, want = CASES[name]
    h = _house(monkeypatch)
    await PC.async_send_follow_alert(h.hass, places, "PadSpan", "Sam arrived", link=LINK)
    assert _per_device(h) == want


@pytest.mark.parametrize("name", list(CASES))
async def test_an_alarm_tells_each_device_once_in_a_saved_house(monkeypatch, name):
    """The places of a saved house as a Save now can leave them: both names of one phone among them."""
    places, want = CASES[name]
    h = _house(monkeypatch)
    h.notices_to(*places)
    assert await _leak(h)
    assert _per_device(h) == want


async def test_an_alarm_tells_the_phone_once_while_the_house_waits(monkeypatch):
    """The reviewer's case: a house not saved yet, v0.38.374's loop. One Follow alert on the phone's service, one with an
    address typed beside Auto-detect, so the loop tells the old pick too: the phone's notify entity. Once, not twice."""
    h = House(monkeypatch, services={"mobile_app_pixel": ("mobile_app", None)}, entities={"notify.pixel": ("mobile_app", "pixel")},
              phones=[PIXEL])
    h.alerts_to(("", "jordan@exmaple.con"), ("notify.mobile_app_pixel", ""))
    assert not AR.house_saved(h.hass)
    await _leak(h)
    assert _per_device(h) == {"pixel": 1}


async def test_a_name_that_could_not_take_it_leaves_the_phone_to_its_other_name(monkeypatch):
    """Stops nobody: only a call that went counts. The entity away, or the phone's service refusing the call: the
    other name still tells it, once."""
    both = [("notify.pixel", ""), ("notify.mobile_app_pixel", "")]
    h = _house(monkeypatch, down=("notify.pixel",))
    await PC.async_send_follow_alert(h.hass, both, "PadSpan", "Sam arrived", link=LINK)
    assert [c[1] for c in h.calls] == ["mobile_app_pixel"]
    h = _house(monkeypatch, refuses=lambda svc, _d: svc == "mobile_app_pixel")
    await PC.async_send_follow_alert(h.hass, list(reversed(both)), "PadSpan", "Sam arrived", link=LINK)
    assert [(c[1], c[2].get("entity_id")) for c in h.calls] == [("send_message", "notify.pixel")]


async def test_each_alert_is_its_own_and_a_lone_send_is_as_it_was(monkeypatch):
    """Two alerts each tell the phone; a send outside any alert (a guest's, Tell a person) goes as asked."""
    h = _house(monkeypatch)
    both = [("notify.pixel", ""), ("notify.mobile_app_pixel", "")]
    for _ in range(2):
        await PC.async_send_follow_alert(h.hass, both, "PadSpan", "Sam arrived", link=LINK)
    assert _per_device(h) == {"pixel": 2}
    h.calls.clear()
    await PC.async_send_follow_notify(h.hass, "notify.pixel", "", "PadSpan", "Sam arrived", link=LINK)
    await PC.async_send_follow_notify(h.hass, "notify.mobile_app_pixel", "", "PadSpan", "Sam arrived", link=LINK)
    assert _per_device(h) == {"pixel": 2}
    assert PC._TOLD_IN_SEND.get() is None


def test_the_same_phone_is_read_from_home_assistants_registries_not_its_names(monkeypatch):
    """A notify entity named like nothing (notify.kitchen_screen) on the Pixel's login is the Pixel; a service named
    mobile_app_<x> that is not the Companion App's (a group) is not a phone."""
    from custom_components.padspan_ha import alert_link as AL
    h = House(monkeypatch, services={"mobile_app_pixel": ("mobile_app", None), "mobile_app_everyone": ("group", ["mobile_app_pixel"])},
              entities={"notify.kitchen_screen": ("mobile_app", "pixel")}, phones=[PIXEL])
    phone = AL.device_of(h.hass, "send_message", "notify.kitchen_screen", {})
    assert phone == AL.device_of(h.hass, "mobile_app_pixel", "mobile_app_pixel", {}) and phone.startswith("phone:")
    assert AL.device_of(h.hass, "mobile_app_everyone", "mobile_app_everyone", {}) != phone


@pytest.mark.parametrize("how", ["task", "timer"])
async def test_a_task_or_timer_started_inside_a_send_starts_its_own(monkeypatch, how):
    """The review of 0.38.382, A-1: asyncio copies the context into every task and timer made while a send runs, so
    the record of who was told went with them and a later send there skipped the phone. The record is that send's
    alone: a send made in a task or timer started inside it, while it still runs or after it ended, tells the phone."""
    h = _house(monkeypatch)
    loop = asyncio.get_running_loop()
    later: list = []

    async def another_alert():
        await PC.async_send_follow_alert(h.hass, [("notify.mobile_app_pixel", "")], "PadSpan", "Keys left", link=LINK)

    def start():
        later.append(loop.create_task(another_alert()))

    async def first_alert():
        with PC.one_send():
            await PC.async_send_follow_alert(h.hass, [("notify.pixel", "")], "PadSpan", "Sam arrived", link=LINK)
            start() if how == "task" else loop.call_soon(start)
            start() if how == "task" else loop.call_later(0.02, start)
            await asyncio.sleep(0.005)                  # the first one runs while this send still runs
    await first_alert()
    await asyncio.sleep(0.05)                           # the second after it ended
    await asyncio.gather(*later)
    assert len(later) == 2 and _per_device(h) == {"pixel": 3}


async def test_an_alarm_said_again_by_the_looks_a_notice_started_tells_the_phone(monkeypatch):
    """The reviewer's chain (review of 0.38.382, A-1): a saved house whose place is the phone; a leak alarm whose first
    notice only Home Assistant showed; an alert from before the update in the store and no look running. The robovac's
    beacon notice is sent, and inside that send the looks start (their timer keeps the send's context). Their save says
    the shown alarm again: the phone gets it, as 0.38.381 told it, and the latch says sent."""
    from homeassistant.helpers import event as ev
    from tests import test_follow_address as T
    from custom_components.padspan_ha.const import DOMAIN
    monkeypatch.setattr(AR, "_keep_checking", _KEEP_CHECKING)
    monkeypatch.setattr(AR, "_stop_checks", _STOP_CHECKS)
    loop = asyncio.get_running_loop()

    def interval(_hass, action, _every):              # Home Assistant's: loop.call_at, which keeps the context
        handle = {}

        def tick():
            handle["h"] = loop.call_later(0.01, tick)
            action(None)
        handle["h"] = loop.call_later(0.01, tick)
        return lambda: handle["h"].cancel()
    monkeypatch.setattr(ev, "async_track_time_interval", interval, raising=False)
    monkeypatch.setitem(sys.modules, "homeassistant.helpers.event", ev)
    clock = [1000.0]
    monkeypatch.setattr(AR, "_now", lambda: clock[0])
    h, store = T._house_of(monkeypatch, {"services": {"mobile_app_pixel": T.PHONE}, "entities": {}, "down": ()},
                           {"k0": AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", "")])})
    await AR.async_freeze(h.hass)
    clock[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(h.hass)
    assert AR.house_saved(h.hass)
    try:
        AR._stop_checks(h.hass)
        sink, now = "binary_sensor.sink", time.time()
        h.settings["emergency_notify"] = True
        h.settings["flood_latches"] = {sink: {"triggered_at": now, "expires_at": now + 172800, "notified": True, "said": "shown"}}

        async def _set(**kw):
            h.settings.update(kw)
        h.hass.data[DOMAIN][AR.DATA_SETTINGS].async_set = _set
        store.data["k9"] = {"on_arrive": True, "email": "sam@example.com"}      # from before the update: unseen
        h.calls.clear()
        await T.NOTICES["beacon"](h)
        assert T._sent(h) == [("mobile_app_pixel", {})] and h.hass.data[DOMAIN].get(AR._DATA_TIMER), "the looks started"
        h.calls.clear()
        for _ in range(6):                               # two looks a check apart save k9, then the alarm is said again
            clock[0] += AR.CHECK_EVERY_S
            await asyncio.sleep(0.02)
        assert not AR.unseen(store.data["k9"])
        assert T._sent(h) == [("mobile_app_pixel", {})] and h.settings["flood_latches"][sink]["said"] == "sent"
    finally:
        AR._stop_checks(h.hass)


_TESTED_WORDS = """
const REC = await import(process.argv[1]);
process.stdout.write(REC.testedWords(JSON.parse(process.argv[2])) + "\\n");
"""


async def test_the_test_says_a_repeat_row_was_told_once_not_sent(monkeypatch):
    """The review of 0.38.382, C-3: Follow's Test promises "a Test that passes is an alert that arrives, to exactly
    those". A row whose device an earlier row told is not called, so its answer says which row told it (same_as), and
    the words say it got the test once, not that it was sent to it. Rows of different devices say nothing of it."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from unittest.mock import MagicMock
    from custom_components.padspan_ha import ws_notify
    h = _house(monkeypatch)
    conn = MagicMock()
    rows = [["notify.pixel", ""], ["notify.pushover", ""], ["notify.mobile_app_pixel", ""]]
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": rows})
    answer = conn.send_result.call_args.args[1]
    assert _per_device(h) == {"pixel": 1, "pushover": 1}
    assert [(r["target"], r["sent"], r.get("same_as")) for r in answer["results"]] == [
        ("notify.pixel", True, None), ("notify.pushover", True, None), ("notify.mobile_app_pixel", True, ["notify.pixel", ""])]
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    view = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "alert_recipients.js"
    r = subprocess.run([node, "--input-type=module", "-e", _TESTED_WORDS, view.as_uri(), json.dumps(answer)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == ("Test sent to notify.pixel; notify.pushover. notify.mobile_app_pixel is the same as "
                                "notify.pixel, so it got the test once."), r.stdout
