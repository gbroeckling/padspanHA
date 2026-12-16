# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""An address typed for a Follow alert, with no notify service chosen, is where the alert goes.

Auto-detect took the first mail target Home Assistant has and never looked at the address: with two mailboxes the alert
went to whichever came first. A mail service that can be told the address now sends it there. Where none can, the alert
goes out as it always did, and the form and the Test's answer say so. The notices that go to Follow's saved targets (an
alarm, the robovac's beacon, Vacation Mode) go the same way, and to nobody twice. With no address typed nothing changes.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import robot_beacon as RB
from custom_components.padspan_ha import vacation_mode as VM
from custom_components.padspan_ha import ws_notify
from custom_components.padspan_ha import ws_occupancy as WO
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_alert_links import House
from tests.test_follow_arrive_depart_alerts import _make_coordinator

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")
ADDR = "AA:BB:CC:DD:EE:FF"
ME = "jordan@example.com"
NAMED = {"notify.alex_example_com": ("smtp", None), "notify.jordan_example_com": ("smtp", None)}

# house: (services, entities, what they are called) -> where an alert to ME goes, as (service, data), and whether it is there;
# and where one with no address goes, which is what it always was.
CASES = {
    "one mailbox": ((("mobile_app_pixel", "smtp_home"), {}, {}),
                    ("smtp_home", {"target": ME}), True, ("smtp_home", {})),
    "two mailboxes, the second is theirs": ((("alex_gmail_com", "jordan_example_com", "mobile_app_pixel"), {}, {}),
                                            ("jordan_example_com", {"target": ME}), True, ("alex_gmail_com", {})),
    "two mail entities, the second is theirs": ((("mobile_app_pixel",), NAMED, {}),
                                                ("send_message", {"entity_id": "notify.jordan_example_com"}), True,
                                                ("send_message", {"entity_id": "notify.alex_example_com"})),
    "the same, told by their names": (((), {"notify.mail_1": ("smtp", None), "notify.mail_2": ("smtp", None)},
                                       {"notify.mail_1": "Alex (alex@example.com)", "notify.mail_2": "Mail to Jordan@Example.com."}),
                                      ("send_message", {"entity_id": "notify.mail_2"}), True,
                                      ("send_message", {"entity_id": "notify.mail_1"})),
    "a mail entity first, a service that can be told": ((("smtp_home",), {"notify.smtp_office": ("smtp", None)}, {}),
                                                        ("smtp_home", {"target": ME}), True,
                                                        ("send_message", {"entity_id": "notify.smtp_office"})),
    "a mail entity only": ((("mobile_app_pixel",), {"notify.smtp_home": ("smtp", None)}, {}),
                           ("send_message", {"entity_id": "notify.smtp_home"}), False,
                           ("send_message", {"entity_id": "notify.smtp_home"})),
    "a mail entity of someone else": (((), {"notify.smtp_home": ("smtp", None)}, {"notify.smtp_home": "alex@example.com"}),
                                      ("send_message", {"entity_id": "notify.smtp_home"}), False,
                                      ("send_message", {"entity_id": "notify.smtp_home"})),
    "a mail entity to several": (((), {"notify.smtp_home": ("smtp", None)}, {"notify.smtp_home": f"alex@example.com, {ME}"}),
                                 ("send_message", {"entity_id": "notify.smtp_home"}), False,
                                 ("send_message", {"entity_id": "notify.smtp_home"})),
    "an address that only ends like theirs": (((), {"notify.smtp_mr_jordan_example_com": ("smtp", None)}, {}),
                                              ("send_message", {"entity_id": "notify.smtp_mr_jordan_example_com"}), False,
                                              ("send_message", {"entity_id": "notify.smtp_mr_jordan_example_com"})),
    "mailgun, whose mailbox is fixed": ((("mailgun", "pushover"), {}, {}), ("mailgun", {}), False, ("mailgun", {})),
    "no mail at all": ((("pushover", "mobile_app_pixel"), {}, {}), ("pushover", {}), False, ("pushover", {})),
    "a phone called mail": ((("mobile_app_mailroom_tablet",), {}, {}), ("mobile_app_mailroom_tablet", {}), False,
                            ("mobile_app_mailroom_tablet", {})),
}


def _house(monkeypatch, case, **kw):
    services, entities, called = CASES[case][0]
    h = House(monkeypatch, services=services, entities=entities, **kw)
    h.hass.states.get = lambda e: SimpleNamespace(attributes={"friendly_name": called[e]}) if e in called else None
    return h


async def _alert(h, email):
    """A followed device arrives: its alert, with this address and no service chosen."""
    coord = _make_coordinator({ADDR: {"on_arrive": True, "email": email}})
    h.hass.data[DOMAIN] = {**coord.hass.data[DOMAIN], DATA_SETTINGS: SimpleNamespace(data=h.settings)}
    coord.hass = h.hass
    await coord._run_automations({f"ble:{ADDR}"}, set(), {f"ble:{ADDR}": {"user_label": "Keys", "room": "Hall", "address": ADDR}}, now=1000.0)


async def _test(h, **msg):
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, **msg})
    return conn


async def _goes_to(h, email):
    conn = MagicMock()
    await ws_notify.ws_notify_services_list(h.hass, conn, {"id": 1, "email": email})
    return conn.send_result.call_args.args[1]["goes_to"]


def _sent(h):
    """The calls without their words: (service, the data that says where)."""
    return [(svc, {k: v for k, v in data.items() if k not in ("title", "message", "data")}) for _d, svc, data in h.calls]


# ── where it goes ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("case", CASES)
async def test_the_alert_goes_to_the_address_typed_or_out_as_it_always_did(monkeypatch, case):
    _h, (svc, where), _there, _was = CASES[case]
    h = _house(monkeypatch, case)
    await _alert(h, f" {ME} ")
    assert _sent(h) == [(svc, where)] and "follow_alert_sent" in h.counted
    assert "Keys arrived (Hall)" in h.calls[0][2]["message"]


@pytest.mark.parametrize("case", CASES)
async def test_the_test_button_says_where_it_went(monkeypatch, case):
    _h, (svc, where), there, _was = CASES[case]
    h = _house(monkeypatch, case)
    conn = await _test(h, email=ME)
    assert _sent(h) == [(svc, where)]
    assert conn.send_result.call_args.args[1] == {"ok": True, "service": where.get("entity_id", svc), "to_address": there}


@pytest.mark.parametrize("case", CASES)
async def test_the_form_is_told_the_same_before_anything_is_sent(monkeypatch, case):
    _h, (svc, where), there, _was = CASES[case]
    h = _house(monkeypatch, case)
    assert await _goes_to(h, ME) == {"service": where.get("entity_id", svc), "to_address": there} and h.calls == []


@pytest.mark.parametrize("case", CASES)
async def test_with_no_address_typed_nothing_changes(monkeypatch, case):
    *_rest, (svc, where) = CASES[case]
    h = _house(monkeypatch, case)
    await PC.async_send_follow_alert(h.hass, "", "", "PadSpan", "Keys arrived")
    conn = await _test(h)
    assert _sent(h) == [(svc, where)] * 2
    assert conn.send_result.call_args.args[1]["to_address"] is False


async def test_nothing_to_send_with(monkeypatch):
    h = House(monkeypatch, services=())
    conn = await _test(h, email=ME)
    assert h.calls == [] and conn.send_error.call_args.args[1] == "no_notify"
    assert await _goes_to(h, ME) == {"service": "", "to_address": False}


# ── the notices that go to Follow's saved targets: an alarm, the robovac's beacon, Vacation Mode ────────────────────────

def _leak(device_class):
    return lambda h: FL._async_say(h.hass, "binary_sensor.sink", "latched", 1_791_938_025.0, {"device_class": device_class})


NOTICES = {
    "leak": _leak("moisture"), "smoke": _leak("smoke"), "gas": _leak("gas"), "carbon monoxide": _leak("carbon_monoxide"),
    "beacon": lambda h: RB.BeaconEngine._tell_tag_off(SimpleNamespace(hass=h.hass, _rid=lambda: "1"), "Hall"),
    "vacation": lambda h: VM.async_notify_turned_off(h.hass, {"how": "reset"}, 1_791_938_025.0),
}


@pytest.fixture(autouse=True)
def _kitchen(monkeypatch):
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("kind", NOTICES)
async def test_a_notice_goes_to_the_address_typed_as_a_follow_alert_does(monkeypatch, kind, case):
    _h, (svc, where), _there, _was = CASES[case]
    h = _house(monkeypatch, case)
    h.alerts_to(("", ME))
    await NOTICES[kind](h)
    assert _sent(h) == [(svc, where)] and h.calls[0][2]["message"]


@pytest.mark.parametrize("kind", NOTICES)
async def test_a_notice_with_no_address_typed_goes_as_it_always_did(monkeypatch, kind):
    """The same targets in the same order, and nothing looked up for an address there isn't."""
    asked = MagicMock(return_value=[])
    monkeypatch.setattr(PC, "address_targets", asked)
    monkeypatch.setattr(PC, "_who", asked)
    h = House(monkeypatch, services=("smtp_home", "mobile_app_pixel", "pushover"), entities={"notify.ntfy_hall": ("ntfy", None)})
    h.alerts_to(("notify.pushover", ""), ("notify.mobile_app_pixel", ""), ("notify.ntfy_hall", ""), ("notify.smtp_home", ""))
    await NOTICES[kind](h)
    assert _sent(h) == [("pushover", {}), ("mobile_app_pixel", {}), ("send_message", {"entity_id": "notify.ntfy_hall"}), ("smtp_home", {})]
    h.calls.clear()
    h.alerts_to()                                             # nothing saved in Follow: Auto-detect's pick, but for Vacation Mode
    await NOTICES[kind](h)
    assert _sent(h) == ([] if kind == "vacation" else [("smtp_home", {})]) and not asked.called


ALEX = "alex@example.com"
TO_ME, TO_ALEX = ("smtp_home", {"target": ME}), ("smtp_home", {"target": ALEX})
PHONE = {"entities": {"notify.pixel": ("mobile_app", "pixel")}, "phones": [("pixel", "Pixel", True)]}
# what is saved in Follow -> who is told, each once
SEVERAL = {
    "a phone and two addresses": (("smtp_home", "mobile_app_pixel"), {}, [("", ME), ("notify.mobile_app_pixel", ""), ("", ALEX)],
                                  [("mobile_app_pixel", {}), TO_ME, TO_ALEX]),
    "the same address, chosen and not": (("smtp_home",), {}, [("", ME), ("notify.smtp_home", ME)], [TO_ME]),
    "the same address in capitals": (("smtp_home",), {}, [("", ME), ("", ME.upper())], [TO_ME]),
    "its mailbox chosen by name": (("smtp_home",), {"entities": {"notify.jordan_example_com": ("smtp", None)}},
                                   [("", ME), ("notify.jordan_example_com", "")],
                                   [("send_message", {"entity_id": "notify.jordan_example_com"})]),
    "two addresses nothing can send to": (("pushover",), {}, [("", ME), ("", ALEX)], [("pushover", {})]),
    "one nothing can send to, and what it falls back on": (("pushover",), {}, [("", ME), ("notify.pushover", "")], [("pushover", {})]),
    "the same phone, as a service and as an entity": (("mobile_app_pixel",), PHONE, [("", ME), ("notify.mobile_app_pixel", "")],
                                                      [("mobile_app_pixel", {})]),
    "a mail service's own mailbox is not the address": (("smtp_home",), {}, [("", ME), ("notify.smtp_home", "")],
                                                        [("smtp_home", {}), TO_ME]),
    "another address beside a chosen service": (("smtp_home",), {}, [("", ME), ("notify.smtp_home", ALEX)], [TO_ALEX, TO_ME]),
    "the chosen one is gone": (("smtp_home",), {}, [("notify.smtp_old", ME), ("", ME)], [TO_ME]),
}


@pytest.mark.parametrize("case", SEVERAL)
@pytest.mark.parametrize("kind", NOTICES)
async def test_several_saved_targets_are_each_told_once(monkeypatch, kind, case):
    services, more, saved, want = SEVERAL[case]
    h = House(monkeypatch, services=services, **more)
    h.alerts_to(*saved)
    await NOTICES[kind](h)
    assert _sent(h) == want


@pytest.mark.parametrize("kind", NOTICES)
async def test_a_refused_send_goes_out_at_once_as_it_did_before(monkeypatch, kind):
    h = House(monkeypatch, services=("smtp_home", "pushover"), refuses=lambda _s, d: "target" in d)
    h.alerts_to(("", ME))
    await NOTICES[kind](h)
    assert _sent(h) == [("smtp_home", {})]
    # Refused whole: the next there is. And where that one has had it already, nobody gets it twice.
    h = House(monkeypatch, services=("smtp_home", "pushover"), refuses=lambda s, _d: s == "smtp_home")
    h.alerts_to(("", ME))
    await NOTICES[kind](h)
    assert _sent(h) == [("pushover", {})]
    h = House(monkeypatch, services=("smtp_home", "pushover"), refuses=lambda _s, d: "target" in d)
    h.alerts_to(("", ME), ("notify.smtp_home", ""))
    await NOTICES[kind](h)
    assert _sent(h) == [("smtp_home", {})]
    # The chosen service refused it: the address is still told, by the other one.
    h = House(monkeypatch, services=("smtp_a", "smtp_b"), refuses=lambda s, _d: s == "smtp_a")
    h.alerts_to(("notify.smtp_a", ME), ("", ME))
    await NOTICES[kind](h)
    assert _sent(h) == [("smtp_b", {"target": ME})]


async def test_nothing_to_send_with_is_logged_and_the_latch_is_told(monkeypatch, caplog):
    h = House(monkeypatch, services=())
    h.alerts_to(("", ME), ("notify.mobile_app_old", ""))
    assert await NOTICES["leak"](h) is False and h.calls == []
    for who in ("notify.mobile_app_old", ME):
        assert f"Emergency alarm notice not sent via {who}" in caplog.text


@pytest.mark.parametrize("broken", ["address_targets", "_is_mailbox_of", "phone"])
async def test_an_error_on_the_way_never_costs_an_alarm(monkeypatch, broken):
    from custom_components.padspan_ha import alert_link as AL
    h = House(monkeypatch, services=("pushover",), entities={"notify.smtp_home": ("smtp", None)})
    h.alerts_to(("", ME), ("notify.pushover", ""))
    if broken == "phone":
        monkeypatch.setattr(AL, "_phone_service", MagicMock(side_effect=RuntimeError("registry")))
    else:
        monkeypatch.setattr(PC, broken, MagicMock(side_effect=RuntimeError("registry")))
    assert await NOTICES["leak"](h)
    assert _sent(h) == [("pushover", {}), ("send_message", {"entity_id": "notify.smtp_home"})]


# ── never lost, never twice ─────────────────────────────────────────────────

async def test_a_mail_service_that_refuses_leaves_it_to_the_next_then_to_what_it_was(monkeypatch):
    h = House(monkeypatch, services=("smtp_a", "smtp_b", "pushover"), refuses=lambda s, d: s == "smtp_a")
    assert await PC.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived") == ("smtp_b", True)
    assert _sent(h) == [("smtp_b", {"target": ME})]
    h = House(monkeypatch, services=("smtp_a", "pushover"), refuses=lambda s, d: "target" in d)
    assert await PC.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived") == ("smtp_a", False)
    assert _sent(h) == [("smtp_a", {})]


async def test_an_error_while_looking_for_the_mailbox_never_costs_the_alert(monkeypatch):
    h = _house(monkeypatch, "a mail entity only")
    monkeypatch.setattr(PC, "_is_mailbox_of", MagicMock(side_effect=RuntimeError("registry")))
    assert await PC.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived") == ("notify.smtp_home", False)
    assert len(h.calls) == 1


async def test_a_chosen_service_is_still_the_only_one_tried(monkeypatch):
    h = House(monkeypatch, services=("smtp_home", "mobile_app_pixel"))
    assert await PC.async_send_follow_alert(h.hass, "notify.mobile_app_pixel", ME, "PadSpan", "Keys arrived") == ("mobile_app_pixel", False)
    assert _sent(h) == [("mobile_app_pixel", {"target": ME})]


# ── what the person is told ─────────────────────────────────────────────────

@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "follow_address.mjs"), str(_WWW)], capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


THERE = f"Alerts go to {ME}, through notify.smtp_home."
ELSEWHERE = (f"No mail service in your Home Assistant can send to {ME}. Alerts go through notify.pushover instead, to wherever "
             "that one sends.")
NOWHERE = f"No mail service in your Home Assistant can send to {ME}, and there is nothing else to send alerts with."


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_the_form_says_where_alerts_really_go(run, form):
    got = run[form]
    assert got["there"]["line"] == THERE and got["elsewhere"]["line"] == ELSEWHERE and got["nowhere"]["line"] == NOWHERE
    # No address, half an address, or a service chosen: no line, and nothing asked.
    for case in ("no address", "half an address", "a service chosen"):
        assert got[case]["line"] == "" and got[case]["asked"] == 0, case
    assert got["typed"]["line"] == THERE, "typed into the open form"
    assert got["then chosen"]["line"] == "", "a service chosen after"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_the_tests_answer_says_where_it_went(run, form):
    got = run[form]
    assert got["there"]["test"] == f"Test sent to {ME}, through notify.smtp_home."
    assert got["elsewhere"]["test"] == f"Test sent through notify.pushover, not to {ME}: no mail service in your Home Assistant can send there."
    assert got["a service chosen"]["test"] == ("Test sent — check your notification app/inbox." if form == "manage"
                                               else "Test sent — check your inbox.")
