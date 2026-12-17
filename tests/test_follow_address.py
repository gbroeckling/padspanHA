# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""An address typed for a Follow alert, with no notify service chosen.

Auto-detect took the first mail target Home Assistant has and never looked at the address. Two rules now:

  a Follow alert   goes to the address. One Home Assistant doesn't know may be a typo, so the old pick gets it too.
  a notice         (an alarm, the robovac's beacon, Vacation Mode: sent to Follow's saved targets) goes to the address AS
                   WELL: everybody who got it before still gets it.

Nobody else ever gets one: no target stands in for a pick that is away. The address is handed only to SMTP's and Google
Mail's own services, which mail the recipient they are told. Where none can, everything goes out as before, and the form
and the Test's answer say so, also when that reaches nobody. With no address typed nothing changes.
"""
from __future__ import annotations

import json
import random
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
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
TAG = "AA:BB:CC:DD:EE:FF"
ME, ALEX, TYPO = "jordan@example.com", "alex@example.com", "jordan@exmaple.con"


def house(monkeypatch, services=None, entities=None, down=(), **kw):
    """services {name: (integration, its recipients or a group's members)}; entities {id: (integration, the address it mails,
    its name)}; down: the ones that are unavailable. As in Home Assistant, an SMTP entity's unique id is
    "<entry>_<address>", and its friendly name starts with the sender's."""
    entities = entities or {}
    h = House(monkeypatch, services=services or {}, entities={e: (p, "pixel") for e, (p, *_x) in entities.items()}, down=down, **kw)
    for e, (platform, address, name) in entities.items():
        h.hass.states.get(e).attributes["friendly_name"] = name
        if platform != "mobile_app":
            h.entries[e].config_entry_id, h.entries[e].unique_id = "01ENTRY", f"01ENTRY_{address}"
    return h


def mail(*recipients):
    return ("smtp", recipients)


PHONE, OTHER, SIGNAL = ("mobile_app", None), ("pushover", None), ("signal_messenger", None)
E_ME = {"notify.home_jordan": ("smtp", ME, f"{ME} Jordan")}
E_ALEX = {"notify.home_alex": ("smtp", ALEX, f"{ME} Alex")}          # its name has the SENDER's address in it
TO = {"target": ME}


def ent(entity_id):
    return ("send_message", {"entity_id": entity_id})


# the house -> a Follow alert's calls; what the form and the Test say (service, to_address, also, then nobody if so); the
# old pick; an alarm's calls
CASES = {
    "the service is set up for them": (dict(services={"mobile_app_pixel": PHONE, "smtp_home": mail(ME)}),
                                       [("smtp_home", TO)], ("smtp_home", True, ""), ("smtp_home", {}), [("smtp_home", {})]),
    "the service is set up for someone else": (dict(services={"smtp_home": mail(ALEX)}),
                                               [("smtp_home", TO), ("smtp_home", {})], ("smtp_home", True, "smtp_home"),
                                               ("smtp_home", {}), [("smtp_home", {}), ("smtp_home", TO)]),
    "two mailboxes, the second is theirs": (dict(services={"smtp_alex": mail(ALEX), "smtp_jordan": mail(ME)}),
                                            [("smtp_jordan", TO)], ("smtp_jordan", True, ""),
                                            ("smtp_alex", {}), [("smtp_alex", {}), ("smtp_jordan", TO)]),
    "Gmail, their own account": (dict(services={"smtp_alex": mail(ALEX), "jordan_example_com": ("google_mail", None)}),
                                 [("jordan_example_com", TO)], ("jordan_example_com", True, ""),
                                 ("smtp_alex", {}), [("smtp_alex", {}), ("jordan_example_com", TO)]),
    "two mail entities, the second is theirs": (dict(entities={**E_ALEX, **E_ME}),
                                                [ent("notify.home_jordan")], ("notify.home_jordan", True, ""),
                                                ent("notify.home_alex"), [ent("notify.home_alex"), ent("notify.home_jordan")]),
    "a mail entity named after the sender, not its mailbox": (dict(entities=E_ALEX),
                                                              [ent("notify.home_alex")], ("notify.home_alex", False, ""),
                                                              ent("notify.home_alex"), [ent("notify.home_alex")]),
    "their own entity is unavailable": (dict(entities={**E_ALEX, **E_ME}, down=("notify.home_jordan",)),
                                        [ent("notify.home_alex")], ("notify.home_alex", False, ""),
                                        ent("notify.home_alex"), [ent("notify.home_alex")]),
    "the old pick is unavailable, a public channel beside it": (
        dict(services={"village": ("telegram", None)}, entities=E_ALEX, down=("notify.home_alex",)),
        [ent("notify.home_alex")], ("notify.home_alex", False, "", True), ent("notify.home_alex"), [ent("notify.home_alex")]),
    "the old pick is unavailable, the address can be mailed": (
        dict(services={"letters": mail("office@example.com")}, entities={"notify.mail_alex": E_ALEX["notify.home_alex"]}, down=("notify.mail_alex",)),
        [("letters", TO), ent("notify.mail_alex")], ("letters", True, ""), ent("notify.mail_alex"), [ent("notify.mail_alex"), ("letters", TO)]),
    "a mail service by its integration, not its name": (dict(services={"letters": mail(ME), "mail_to_telegram": ("telegram", None)}),
                                                        [("letters", TO)], ("letters", True, ""), ("mail_to_telegram", {}),
                                                        [("mail_to_telegram", {}), ("letters", TO)]),
    "mail only in their names": (dict(services={"email_everyone": ("group", ["mobile_app_pixel"]), "mail_script": ("command_line", None),
                                                "sendgrid_mail": ("sendgrid", None), "mobile_app_mailroom": PHONE}),
                                 [("email_everyone", {})], ("email_everyone", False, ""),
                                 ("email_everyone", {}), [("email_everyone", {})]),
    "a group that mails them": (dict(services={"email_everyone": ("group", ["family"]), "family": ("group", ["smtp_home", "email_everyone"]),
                                               "smtp_home": mail(ME)}),
                                [("smtp_home", TO)], ("smtp_home", True, ""), ("email_everyone", {}), [("email_everyone", {})]),
    "a group whose member has a recipient of its own": (
        dict(services={"mail_all": ("group", [{"action": "smtp_home", "data": {"target": [ALEX]}}]), "smtp_home": mail(ME)}),
        [("smtp_home", TO)], ("smtp_home", True, ""), ("mail_all", {}), [("mail_all", {}), ("smtp_home", TO)]),
    "no mail at all": (dict(services={"pushover": OTHER, "mobile_app_pixel": PHONE}),
                       [("pushover", {})], ("pushover", False, ""), ("pushover", {}), [("pushover", {})]),
}


@pytest.fixture(autouse=True)
def _kitchen(monkeypatch):
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")


def _sent(h):
    """The calls without their words: (service, the data that says where)."""
    return [(svc, {k: v for k, v in data.items() if k not in ("title", "message", "data")}) for _d, svc, data in h.calls]


async def _alert(h, email):
    """A followed device arrives: its alert, with this address and no service chosen."""
    coord = _make_coordinator({TAG: {"on_arrive": True, "email": email}})
    h.hass.data[DOMAIN] = {**coord.hass.data[DOMAIN], DATA_SETTINGS: NS(data=h.settings)}
    coord.hass = h.hass
    await coord._run_automations({f"ble:{TAG}"}, set(), {f"ble:{TAG}": {"user_label": "Keys", "room": "Hall", "address": TAG}}, now=1000.0)


async def _test(h, **msg):
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, **msg})
    return conn


async def _goes_to(h, email):
    conn = MagicMock()
    await ws_notify.ws_notify_services_list(h.hass, conn, {"id": 1, "email": email})
    return conn.send_result.call_args.args[1].get("goes_to")


# ── a Follow alert ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("case", CASES)
async def test_a_follow_alert_goes_to_the_address_and_to_the_old_pick_when_it_is_not_known(monkeypatch, case):
    made, calls, _says, _pick, _alarm = CASES[case]
    h = house(monkeypatch, **made)
    await _alert(h, f" {ME} ")
    assert _sent(h) == calls and h.counted.count("follow_alert_sent") == 1
    assert "Keys arrived (Hall)" in h.calls[0][2]["message"]


@pytest.mark.parametrize("case", CASES)
async def test_the_test_and_the_form_say_where_it_goes(monkeypatch, case):
    made, calls, (service, there, also, *nobody), _pick, _alarm = CASES[case]
    h = house(monkeypatch, **made)
    says = {"service": service, "to_address": there, "also": also, "nobody": bool(nobody)}
    assert await _goes_to(h, ME) == says and h.calls == []
    conn = await _test(h, email=ME)
    assert _sent(h) == calls and conn.send_result.call_args.args[1] == {"ok": True, **says}


@pytest.mark.parametrize("case", CASES)
async def test_with_no_address_typed_a_follow_alert_is_as_it_was(monkeypatch, case):
    made, _calls, _says, pick, _alarm = CASES[case]
    h = house(monkeypatch, **made)
    assert (await PC.async_send_follow_alert(h.hass, "", "", "PadSpan", "Keys arrived"))[1:] == (False, "")
    await _test(h)
    assert _sent(h) == [pick] * 2


async def test_a_typo_never_costs_anybody_the_alert(monkeypatch):
    h = house(monkeypatch, {"smtp_home": mail(ME)})
    await _alert(h, TYPO)
    assert _sent(h) == [("smtp_home", {"target": TYPO}), ("smtp_home", {})]
    assert await _goes_to(h, TYPO) == {"service": "smtp_home", "to_address": True, "also": "smtp_home", "nobody": False}


async def test_a_name_the_companion_app_had_first_is_no_mail_service(monkeypatch):
    """SMTP with no name in YAML and the Companion App both claim notify.notify. The app's took the address, failed on it
    in the background, and the form and the Test both said it was mailed."""
    h = house(monkeypatch, {"notify": mail(ME), "mobile_app_pixel": PHONE})
    assert (await _goes_to(h, ME))["to_address"] is True
    h.registry["notify"] = h.registry["mobile_app_pixel"]
    assert await _goes_to(h, ME) == {"service": "notify", "to_address": False, "also": "", "nobody": False}
    await _alert(h, ME)
    h.alerts_to(("", ME))
    await FL._async_say(h.hass, "binary_sensor.sink", "latched", 1_791_938_025.0, {"device_class": "moisture"})
    assert _sent(h) == [("notify", {})] * 2


async def test_an_alert_never_goes_to_a_target_nobody_picked(monkeypatch):
    """It has somebody's name in it: "Keys left" went to a public ntfy topic while the mail entity was starting."""
    h = house(monkeypatch, entities={**E_ALEX, "notify.ntfy_village": ("ntfy", None, "Village")}, down=("notify.home_alex",))
    await _alert(h, ME)
    h.alerts_to(("", ME))
    for send in NOTICES.values():
        await send(h)
    assert _sent(h) == [ent("notify.home_alex")] * (1 + len(NOTICES))


@pytest.mark.parametrize("typed,is_one", [("o'brien@example.com", True), ("Jordan@Example.COM", True), ("not an address", False),
                                          (f"{ME}, {ALEX}", False), (f"{ME}\nBcc: x@example.com", False), ("x" * 250 + "@example.com", False)])
async def test_only_one_whole_address_is_handed_on(monkeypatch, typed, is_one):
    h = house(monkeypatch, {"smtp_home": mail("o'brien@example.com", ME)})
    await _alert(h, typed)
    assert _sent(h) == [("smtp_home", {"target": typed} if is_one else {})]


async def test_nothing_to_send_with(monkeypatch):
    h = house(monkeypatch)
    conn = await _test(h, email=ME)
    assert h.calls == [] and conn.send_error.call_args.args[1] == "no_notify"
    assert await _goes_to(h, ME) == {"service": "", "to_address": False, "also": "", "nobody": False}


async def test_a_chosen_service_is_still_the_only_one_tried(monkeypatch):
    h = house(monkeypatch, {"smtp_home": mail(ME), "mobile_app_pixel": PHONE})
    assert await PC.async_send_follow_alert(h.hass, "notify.mobile_app_pixel", ME, "PadSpan", "Keys arrived") == ("mobile_app_pixel", False, "")
    assert _sent(h) == [("mobile_app_pixel", TO)]


async def test_a_refused_mail_leaves_it_to_the_next_then_to_the_old_pick(monkeypatch):
    two = {"smtp_a": mail(ALEX), "smtp_b": mail(ME)}
    h = house(monkeypatch, two, refuses=lambda s, _d: s == "smtp_b")
    assert await PC.async_send_follow_alert(h.hass, "", ME, "PadSpan", "x") == ("smtp_a", True, "")
    h = house(monkeypatch, two, refuses=lambda _s, d: "target" in d)
    assert await PC.async_send_follow_alert(h.hass, "", ME, "PadSpan", "x") == ("smtp_a", False, "")
    assert _sent(h) == [("smtp_a", {})]
    # It went to an address nobody here knows, and the old pick refused: sent, not failed.
    h = house(monkeypatch, {"smtp_a": mail(ALEX)}, refuses=lambda _s, d: "target" not in d)
    assert await PC.async_send_follow_alert(h.hass, "", ME, "PadSpan", "x") == ("smtp_a", True, "")


# ── the notices that go to Follow's saved targets ───────────────────────────

def _latched(device_class):
    return lambda h: FL._async_say(h.hass, "binary_sensor.sink", "latched", 1_791_938_025.0, {"device_class": device_class})


NOTICES = {
    "leak": _latched("moisture"), "smoke": _latched("smoke"), "gas": _latched("gas"), "carbon monoxide": _latched("carbon_monoxide"),
    "beacon": lambda h: RB.BeaconEngine._tell_tag_off(NS(hass=h.hass, _rid=lambda: "1"), "Hall"),
    "vacation": lambda h: VM.async_notify_turned_off(h.hass, {"how": "reset"}, 1_791_938_025.0),
}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("kind", NOTICES)
async def test_a_notice_goes_to_the_address_as_well_never_instead(monkeypatch, kind, case):
    made, _calls, _says, pick, alarm = CASES[case]
    h = house(monkeypatch, **made)
    h.alerts_to(("", ME))
    await NOTICES[kind](h)
    assert _sent(h) == alarm and alarm[0] == pick, "the old pick, and then the address"


@pytest.mark.parametrize("kind", NOTICES)
async def test_a_notice_with_no_address_typed_goes_as_it_always_did(monkeypatch, kind):
    """The same targets in the same order, and nothing looked up for an address there isn't."""
    asked = MagicMock(return_value=[])
    for name in ("address_targets", "_told_by", "_old_pick"):
        monkeypatch.setattr(PC, name, asked)
    h = house(monkeypatch, {"smtp_home": mail(ME), "mobile_app_pixel": PHONE, "pushover": OTHER},
              {"notify.ntfy_hall": ("ntfy", None, "Hall")}, down=("notify.ntfy_hall",))
    h.alerts_to(("notify.pushover", ""), ("notify.mobile_app_pixel", ""), ("notify.ntfy_hall", ""), ("notify.smtp_home", ME))
    await NOTICES[kind](h)
    assert _sent(h) == [("pushover", {}), ("mobile_app_pixel", {}), ent("notify.ntfy_hall"), ("smtp_home", TO)]
    h.calls.clear()
    h.alerts_to()                                             # nothing saved in Follow: Auto-detect's pick, but for Vacation Mode
    await NOTICES[kind](h)
    assert _sent(h) == ([] if kind == "vacation" else [("smtp_home", {})]) and not asked.called


PIXEL = {"notify.pixel": ("mobile_app", None, "Pixel")}
TO_ALEX = ("smtp_home", {"target": ALEX})
# what is saved in Follow -> the calls
SEVERAL = {
    "a phone and two addresses": (dict(services={"smtp_home": mail("office@example.com"), "mobile_app_pixel": PHONE}),
                                  [("", ME), ("notify.mobile_app_pixel", ""), ("", ALEX)],
                                  [("mobile_app_pixel", {}), ("smtp_home", {}), ("smtp_home", TO), TO_ALEX]),
    "the same address in capitals": (dict(services={"smtp_home": mail(ALEX)}), [("", ME), ("", ME.upper())],
                                     [("smtp_home", {}), ("smtp_home", TO)]),
    "chosen with the address, and that is its whole list": (dict(services={"smtp_home": mail(ME)}), [("", ME), ("notify.smtp_home", ME)],
                                                            [("smtp_home", TO)]),
    "chosen with the address, the old pick mails another": (dict(services={"smtp_home": mail(ALEX)}), [("", ME), ("notify.smtp_home", ME)],
                                                            [("smtp_home", TO), ("smtp_home", {})]),
    "chosen with the address, the old pick is another service": (
        dict(services={"smtp_home": mail(ME), "smtp_office": mail("office@example.com")}), [("notify.smtp_office", ME), ("", ME)],
        [("smtp_office", TO), ("smtp_home", {})]),
    "their mailbox chosen": (dict(services={"smtp_home": mail(ALEX)}, entities=E_ME), [("", ME), ("notify.home_jordan", "")],
                             [ent("notify.home_jordan"), ("smtp_home", {})]),
    "their mailbox chosen, and unavailable": (dict(services={"smtp_home": mail(ALEX)}, entities=E_ME, down=("notify.home_jordan",)),
                                              [("", ME), ("notify.home_jordan", "")],
                                              [ent("notify.home_jordan"), ("smtp_home", {}), ("smtp_home", TO)]),
    "the old pick chosen too": (dict(services={"pushover": OTHER}), [("", ME), ("", ALEX), ("notify.pushover", "")], [("pushover", {})]),
    "the old pick chosen, told something else beside it": (dict(services={"telegram": ("telegram", None)}),
                                                           [("notify.telegram", ME), ("", ME)], [("telegram", TO), ("telegram", {})]),
    "one phone, as a service and as an entity": (dict(services={"mobile_app_pixel": PHONE}, entities=PIXEL, phones=[("pixel", "Pixel", True)]),
                                                 [("", ME), ("notify.mobile_app_pixel", "")], [("mobile_app_pixel", {}), ("mobile_app_pixel", {})]),
    "a group called like a phone, an address beside it": (
        dict(services={"mobile_app_mail": ("group", ["house"]), "house": mail(ALEX)}), [("notify.mobile_app_mail", ME), ("", ME)],
        [("mobile_app_mail", TO), ("mobile_app_mail", {})]),
    "a recipient PadSpan can't read": (dict(services={"smtp_home": mail(ME, "root@[10.0.0.5]")}), [("notify.smtp_home", ME), ("", ME)],
                                       [("smtp_home", TO), ("smtp_home", {})]),
    "a group chosen that mails them": (dict(services={"family": ("group", ["smtp_home"]), "smtp_home": mail(ME), "smtp_a": mail(ALEX)}),
                                       [("", ME), ("notify.family", "")], [("family", {}), ("smtp_home", {})]),
    "the chosen one is gone": (dict(services={"smtp_home": mail(ALEX)}), [("notify.smtp_old", ME), ("", ME)],
                               [("smtp_home", {}), ("smtp_home", TO)]),
}


@pytest.mark.parametrize("case", SEVERAL)
@pytest.mark.parametrize("kind", NOTICES)
async def test_several_saved_targets(monkeypatch, kind, case):
    made, saved, want = SEVERAL[case]
    h = house(monkeypatch, **made)
    h.alerts_to(*saved)
    await NOTICES[kind](h)
    assert _sent(h) == want


@pytest.mark.parametrize("kind", NOTICES)
async def test_a_refused_send_leaves_the_rest_as_they_were(monkeypatch, kind):
    made = {"smtp_home": mail(ALEX), "pushover": OTHER}
    for refuses, want in (
        (lambda _s, d: "target" in d, [("smtp_home", {})]),                                 # the address refused: the old pick has it
        (lambda s, _d: s == "smtp_home", [("pushover", {})]),                               # the old pick refused: the next, as before
        (lambda s, d: "target" not in d, [("smtp_home", TO)])):                             # every old pick refused: the address has it
        h = house(monkeypatch, made, refuses=refuses)
        h.alerts_to(("", ME))
        got = await NOTICES[kind](h)
        assert _sent(h) == want and (kind == "beacon" or got)


async def test_nothing_to_send_with_is_logged_and_the_latch_is_told(monkeypatch, caplog):
    h = house(monkeypatch)
    h.alerts_to(("", ME), ("notify.mobile_app_old", ""))
    assert await NOTICES["leak"](h) is False and h.calls == []
    for who in ("notify.mobile_app_old", ME):
        assert f"Emergency alarm notice not sent via {who}" in caplog.text


@pytest.mark.parametrize("broken", ["address_targets", "_mailboxes", "notify_owners", "phone_services", "notify_entry", "states"])
async def test_an_error_on_the_way_never_costs_an_alarm_or_an_alert(monkeypatch, caplog, broken):
    from custom_components.padspan_ha import alert_link as AL
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "pushover": OTHER}, E_ALEX)
    h.alerts_to(("", ME), ("notify.pushover", ""))
    wrong = MagicMock(side_effect=RuntimeError("not loaded"))
    if broken == "states":
        h.hass.states.get = lambda e: wrong() if e.startswith("notify.") else None
    else:
        monkeypatch.setattr(AL if hasattr(AL, broken) else PC, broken, wrong)
    assert await NOTICES["leak"](h)
    assert _sent(h)[:2] == [("pushover", {}), ("smtp_home", {})], "the chosen one and the old pick"
    assert "not sent via" not in caplog.text, "nor is one that went called not sent"
    h.calls.clear()
    await _alert(h, ME)
    assert ("smtp_home", {}) in _sent(h)


# ── before and after, over made-up houses ───────────────────────────────────
# Who gets an alarm from the RELEASED code (0.38.356, its sender copied here) and who gets it now. The reviews ran it over
# 16,000 houses, and 2,800 in a real Home Assistant; the same rules here over fewer. Nobody who was told is left out, and
# nobody is told who was not, but at the address typed.

MADE = {"smtp_home": mail(ME), "smtp_office": mail("office@example.com", "root@[10.0.0.5]"), "email": mail(ALEX, "sam@example.com"),
        "letters": mail("nan@example.com"), "jordan_example_com": ("google_mail", None), "mailgun": ("mailgun", None),
        "sendgrid_mail": ("sendgrid", None), "pushover": OTHER, "telegram": ("telegram", None), "mail_to_telegram": ("telegram", None),
        "signal": SIGNAL, "notify": mail(ME), "mobile_app_pixel": PHONE,
        "email_everyone": ("group", ["smtp_home", "telegram", "mobile_app_pixel"]), "mobile_app_family": ("group", ["signal", "mobile_app_pixel"]),
        "mobile_app_mail": ("group", ["email", "signal"]), "outer": ("group", ["mobile_app_family", "letters"])}
ENTITIES = {**E_ME, **E_ALEX, **PIXEL, "notify.ntfy_hall": ("ntfy", None, "Hall"), "notify.family_mail": ("group", None, "Family mail")}
TYPED = [ME, ME, ALEX, TYPO, "not an address", " Jordan@Example.com ", f"{ME}, {ALEX}", "o'brien@example.com"]


def _made_up(rng, typed):
    names = rng.sample(list(MADE), rng.choice([0, 1, 2, 3, 4]))
    for name in names:                                        # a group's members, and theirs
        names += [m for m in (MADE[name][1] if MADE[name][0] == "group" else []) if m not in names]
    ents = rng.sample(list(ENTITIES), rng.choice([0, 0, 1, 2, 3]))
    pick = [f"notify.{s}" for s in names] + ents + ["notify.gone", ""]
    saved = []
    for _ in range(rng.choice([0, 1, 2, 3, 4])):
        target = rng.choice(pick)
        saved.append((target, rng.choice(TYPED) if rng.random() < .4 and (typed or target) else ""))
    if typed:
        saved.insert(rng.randrange(len(saved) + 1), ("", rng.choice(TYPED)))
    trouble = {k: [s for s in names if rng.random() < (.2 if s == "mobile_app_pixel" and k == "silent" else .07)] for k in ("raises", "silent")}
    return dict(services={s: MADE[s] for s in names}, entities={e: ENTITIES[e] for e in ents},
                down=tuple(e for e in ents if rng.random() < .2), saved=[(p.strip(), e.strip()) for p, e in saved],
                app_has_notify=rng.random() < .5, **trouble)


def _reached(made, svc, data, top=True):
    """Who really gets a call, as each integration does it. `silent`: fails after Home Assistant took it."""
    if svc == "send_message":
        e = data["entity_id"]
        return Counter() if e in made["down"] else Counter([ENTITIES[e][1] or {"notify.pixel": "pixel"}.get(e, e)])
    if svc in made["silent"] or (svc in made["raises"] and not top):
        return Counter()
    platform, has = MADE[svc]
    if platform == "group":
        return sum((_reached(made, m, data, False) for m in has), Counter())
    told = data.get("target")
    if svc == "notify" and made["app_has_notify"]:            # the Companion App's: every phone, and it knows no address
        return Counter() if told else Counter(["pixel"])
    if platform == "signal_messenger" and data.get("data"):   # refuses the whole message for a key it doesn't know
        return Counter()
    if platform == "smtp":
        return Counter([told.strip().lower()] if told else has)
    if platform == "google_mail":
        return Counter([told.strip().lower()] if told else [])
    return Counter() if platform == "telegram" and told else Counter(["pixel" if platform == "mobile_app" else svc])


async def _released(h, saved):
    """flood_latch._async_say's loop and async_send_follow_notify, as they are in 0.38.356."""
    call = h.hass.services.async_call
    services = h.hass.services.async_services()["notify"]
    entity_ids = [s.entity_id for s in h.hass.states.async_all("notify")]
    words = {"title": "t", "message": "m"}

    async def send(preferred, email):
        if preferred:
            slug = preferred.split(".", 1)[1] if preferred.startswith("notify.") else preferred
            if preferred in entity_ids:
                try:
                    return await call("notify", "send_message", {**words, "entity_id": preferred})
                except ValueError:
                    pass
            if slug in services:
                try:
                    return await call("notify", slug, {**words, "target": email} if email else words)
                except ValueError:
                    return await call("notify", slug, words)
            return None
        auto = [("send_message", e, {**words, "entity_id": e}) for e in entity_ids] + [(s, s, words) for s in services if s != "send_message"]
        for svc, _label, payload in sorted(auto, key=lambda t: 0 if "mail" in t[1].lower() or "smtp" in t[1].lower() else 1):
            try:
                return await call("notify", svc, payload)
            except ValueError:
                pass
    for target in [t for i, t in enumerate(saved) if any(t) and t not in saved[:i]][:5] or [("", "")]:
        try:
            await send(*target)
        except ValueError:
            pass


async def test_nobody_is_left_out_of_an_alarm_and_nobody_else_is_told(monkeypatch):
    rng, twice, typed_houses, odd = random.Random(20261216), [], 0, Counter()
    for n in range(700):
        typed = n % 4 != 0
        made = _made_up(rng, typed)
        runs = []
        for new in (False, True):
            h = house(monkeypatch, made["services"], made["entities"], made["down"], phones=[("pixel", "Pixel", True)],
                      refuses=lambda s, _d, made=made: s in made["raises"], fails=lambda s, _d, made=made: s in made["silent"])
            if "notify" in made["services"] and made["app_has_notify"]:
                (app,) = h.loaded["mobile_app"]
                h.registry["notify"] = NS(job=NS(target=app._async_notify_message_service))
            h.alerts_to(*made["saved"])
            await (NOTICES["leak"](h) if new else _released(h, made["saved"]))
            runs.append(h)
        before, now = (sum((_reached(made, s, {**d, **({"data": 1} if c[2].get("data") else {})}) for (s, d), c in zip(_sent(h), h.calls)), Counter())
                       for h in runs)
        addresses = {e.lower() for p, e in made["saved"] if e and not p}
        assert not set(before) - set(now), (made, _sent(runs[0]), _sent(runs[1]))
        assert not set(now) - set(before) - addresses, (made, _sent(runs[0]), _sent(runs[1]))
        if typed:
            typed_houses += 1
            twice += [made] if any(v > max(1, before[k]) for k, v in now.items()) else []
        else:
            # The same calls in the same order: a phone's has its link, and one picked as its entity goes to its own service.
            same = [(s, d) if s != "send_message" or d["entity_id"] != "notify.pixel" else "pixel" for s, d in _sent(runs[0])]
            assert same == ["pixel" if s == "mobile_app_pixel" and same[i:i + 1] == ["pixel"] else (s, d) if d.get("entity_id") != "notify.pixel" else "pixel"
                            for i, (s, d) in enumerate(_sent(runs[1]))], made
        odd.update(k for k, has in {"a group called like a phone": any(s.startswith("mobile_app_") and MADE[s][0] == "group" for s in made["services"]),
                                    "a group in a group": "outer" in made["services"], "Signal": "signal" in made["services"],
                                    "two claim one name": "notify" in made["services"], "a phone's own service fails": "mobile_app_pixel" in made["silent"],
                                    "mail in the name": "mail_to_telegram" in made["services"] or "notify.family_mail" in made["entities"]}.items() if has)
    assert typed_houses == 525 and min(odd.values()) >= 25 and len(odd) == 6, odd
    assert len(twice) <= 12, (len(twice), twice[:3])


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
ALSO = f"Alerts go to {ME}, and also through notify.pushover as before: PadSpan can't tell whether this address is right."
ELSEWHERE = (f"No mail service in your Home Assistant can send to {ME}. Alerts go through notify.pushover instead, to wherever "
             "that one sends.")
AWAY = (f"No mail service in your Home Assistant can send to {ME}. Alerts go through notify.mail_alex, which is unavailable now, so "
        "nobody gets them.")
NOWHERE = f"No mail service in your Home Assistant can send to {ME}, and there is nothing else to send alerts with."


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_the_form_says_where_alerts_really_go(run, form):
    got = run[form]
    assert [got[c]["line"] for c in ("there", "also", "elsewhere", "away", "nowhere")] == [THERE, ALSO, ELSEWHERE, AWAY, NOWHERE]
    # No address, half an address, or a service chosen: no line, and nothing asked.
    for case in ("no address", "half an address", "a service chosen"):
        assert got[case]["line"] == "" and got[case]["asked"] == 0, case
    assert got["typed"]["line"] == THERE, "typed into the open form"
    assert got["then chosen"]["line"] == "", "a service chosen after"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_the_tests_answer_says_where_it_went(run, form):
    got = run[form]
    assert got["there"]["test"] == f"Test sent to {ME}, through notify.smtp_home."
    assert got["also"]["test"] == f"Test sent to {ME}, and also through notify.pushover: PadSpan can't tell whether this address is right."
    assert got["elsewhere"]["test"] == f"Test sent through notify.pushover, not to {ME}: no mail service in your Home Assistant can send there."
    assert got["away"]["test"] == f"Nobody got the test. No mail service in your Home Assistant can send to {ME}, and notify.mail_alex is unavailable now."
    assert got["a service chosen"]["test"] == ("Test sent — check your notification app/inbox." if form == "manage"
                                               else "Test sent — check your inbox.")
