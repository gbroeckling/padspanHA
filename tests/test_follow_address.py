# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""An address typed for a Follow alert, with no notify service chosen.

Auto-detect took the first mail target Home Assistant has and never looked at the address. Two rules now:

  a Follow alert   goes to the address. One Home Assistant doesn't know may be a typo, so the old pick gets it too.
  a notice         (an alarm, the robovac's beacon, Vacation Mode: sent to Follow's saved targets) goes to the address AS
                   WELL: everybody who got it before still gets it.

The address is handed only to services Home Assistant lists under a platform that mails the recipient it is told. Where
none can, everything goes out as before, and the form and the Test's answer say so. With no address typed nothing changes.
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


def house(monkeypatch, services=None, entities=None, **kw):
    """services {name: (platform, what it has: its recipients, or a group's members)}; entities {id: (platform, the address
    it mails, its name)}; down: the ones that are unavailable. As real Home Assistant has them: its list of notify services
    by platform, and an SMTP entity's unique id ("<entry>_<address>"), its friendly name starting with the sender's."""
    services, entities, down = services or {}, entities or {}, kw.pop("down", ())
    h = House(monkeypatch, services=tuple(services), entities={e: (p, "pixel" if p == "mobile_app" else None) for e, (p, *_x) in entities.items()}, **kw)
    loaded: dict = {}
    for name, (platform, has) in services.items():
        loaded.setdefault(platform, []).append(NS(_service_name=name, **(
            {"entities": [{"action": m} for m in has]} if platform == "group" else {} if has is None else {"recipients": list(has)})))
    h.hass.data["notify_services"] = loaded
    states = {e: NS(entity_id=e, state="unavailable" if e in down else "unknown", attributes={"friendly_name": name})
              for e, (_p, _a, name) in entities.items()}
    h.hass.states.async_all.return_value = list(states.values())
    h.hass.states.get = states.get
    from homeassistant.helpers import entity_registry as er
    entries = {e: NS(entity_id=e, platform=p, device_id="pixel" if p == "mobile_app" else None, config_entry_id="01ENTRY",
                     unique_id=f"01ENTRY_{a}", name=None, original_name=None) for e, (p, a, _n) in entities.items()}
    monkeypatch.setattr(er, "async_get", lambda _h: NS(async_get=entries.get))
    return h


def mail(*recipients):
    return ("smtp", recipients)


PHONE, OTHER = ("mobile_app", None), ("pushover", None)
E_ME = {"notify.home_jordan": ("smtp", ME, f"{ME} Jordan")}
E_ALEX = {"notify.home_alex": ("smtp", ALEX, f"{ME} Alex")}          # its name has the SENDER's address in it
TO = {"target": ME}


def ent(entity_id):
    return ("send_message", {"entity_id": entity_id})


# the house -> a Follow alert's calls; what the form and the Test say (service, to_address, also); the old pick; an alarm's calls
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
    "the old pick is unavailable": (dict(services={"pushover": OTHER}, entities=E_ALEX, down=("notify.home_alex",)),
                                    [("pushover", {})], ("pushover", False, ""),
                                    ent("notify.home_alex"), [ent("notify.home_alex"), ("pushover", {})]),
    "mail only in their names": (dict(services={"email_everyone": ("group", ["mobile_app_pixel"]), "mail_script": ("command_line", None),
                                                "sendgrid_mail": ("sendgrid", None), "mobile_app_mailroom": PHONE}),
                                 [("email_everyone", {})], ("email_everyone", False, ""),
                                 ("email_everyone", {}), [("email_everyone", {})]),
    "a group that mails them": (dict(services={"email_everyone": ("group", ["family"]), "family": ("group", ["smtp_home", "email_everyone"]),
                                               "smtp_home": mail(ME)}),
                                [("smtp_home", TO)], ("smtp_home", True, ""), ("email_everyone", {}), [("email_everyone", {})]),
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
    made, calls, (service, there, also), _pick, _alarm = CASES[case]
    h = house(monkeypatch, **made)
    says = {"service": service, "to_address": there, "also": also}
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
    assert await _goes_to(h, TYPO) == {"service": "smtp_home", "to_address": True, "also": "smtp_home"}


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
    assert await _goes_to(h, ME) == {"service": "", "to_address": False, "also": ""}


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
    for name in ("address_targets", "_who", "_told_by", "_old_pick"):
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
                                                 [("", ME), ("notify.mobile_app_pixel", "")], [("mobile_app_pixel", {})]),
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


@pytest.mark.parametrize("broken", ["address_targets", "_mailboxes", "_notify_services", "_is_up", "_phone_service"])
async def test_an_error_on_the_way_never_costs_an_alarm_or_an_alert(monkeypatch, caplog, broken):
    from custom_components.padspan_ha import alert_link as AL
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "pushover": OTHER}, E_ALEX)
    h.alerts_to(("", ME), ("notify.pushover", ""))
    monkeypatch.setattr(AL if broken == "_phone_service" else PC, broken, MagicMock(side_effect=RuntimeError("not loaded")))
    assert await NOTICES["leak"](h)
    assert _sent(h)[:2] == [("pushover", {}), ("smtp_home", {})], "the chosen one and the old pick"
    assert "not sent via" not in caplog.text, "nor is one that went called not sent"
    h.calls.clear()
    await _alert(h, ME)
    assert ("smtp_home", {}) in _sent(h)


# ── before and after, over made-up houses ───────────────────────────────────
# The second review's comparison (2026-12-16), small: who gets an alarm as it was sent before the address was looked at, and
# who gets it now. 16,000 houses in the review; the same rules here over fewer.

MADE = {"smtp_home": mail(ME), "smtp_office": mail("office@example.com"), "email": mail(ALEX, "sam@example.com"),
        "jordan_example_com": ("google_mail", None), "mailgun": ("mailgun", None), "sendgrid_mail": ("sendgrid", None),
        "pushover": OTHER, "telegram": ("telegram", None), "mobile_app_pixel": PHONE,
        "email_everyone": ("group", ["smtp_home", "telegram", "mobile_app_pixel"])}
ENTITIES = {**E_ME, **E_ALEX, **PIXEL, "notify.ntfy_hall": ("ntfy", None, "Hall")}
TYPED = [ME, ME, ALEX, TYPO, "not an address", " Jordan@Example.com ", f"{ME}, {ALEX}", "o'brien@example.com"]


def _made_up(rng, typed):
    names = rng.sample(list(MADE), rng.choice([0, 1, 2, 3, 4]))
    if "email_everyone" in names:
        names += [m for m in MADE["email_everyone"][1] if m not in names]
    ents = rng.sample(list(ENTITIES), rng.choice([0, 0, 1, 2]))
    pick = [f"notify.{s}" for s in names] + ents + ["notify.gone", ""]
    saved = []
    for _ in range(rng.choice([0, 1, 2, 3, 4])):
        target = rng.choice(pick)
        saved.append((target, rng.choice(TYPED) if rng.random() < .4 and (typed or target) else ""))
    if typed:
        saved.insert(rng.randrange(len(saved) + 1), ("", rng.choice(TYPED)))
    trouble = {k: [s for s in names if rng.random() < .07] for k in ("raises", "silent")}
    return dict(services={s: MADE[s] for s in names}, entities={e: ENTITIES[e] for e in ents},
                down=tuple(e for e in ents if rng.random() < .15), saved=saved, **trouble)


def _reached(made, svc, data):
    """Who really gets a call, as each platform does it; `silent`: fails after Home Assistant took it."""
    if svc in made["silent"]:
        return Counter()
    if svc == "send_message":
        e = data["entity_id"]
        return Counter() if e in made["down"] else Counter([ENTITIES[e][1] or {"notify.pixel": "mobile_app_pixel"}.get(e, e)])
    platform, has = MADE[svc]
    if platform == "group":
        return sum((_reached(made, m, data) for m in has), Counter())
    told = data.get("target")
    if platform == "smtp":
        return Counter([told.strip().lower()] if told else has)
    if platform == "google_mail":
        return Counter([told.strip().lower()] if told else [])
    return Counter() if platform == "telegram" and told else Counter([svc])


async def _before(h, saved):
    """The loop as it was: each saved target, and Auto-detect's pick for one with none chosen, its address never looked at."""
    for preferred, email in [(p, e) for i, (p, e) in enumerate(saved) if (p or e) and (p, e) not in saved[:i]][:5] or [("", "")]:
        try:
            await PC.async_send_follow_notify(h.hass, preferred, email if preferred else "", "t", "m", link="/padspan-lights")
        except Exception:  # noqa: BLE001 — the next
            pass


async def test_nobody_who_got_an_alarm_before_is_left_out_now(monkeypatch):
    rng, twice, typed_houses = random.Random(20261216), [], 0
    for n in range(700):
        typed = n % 4 != 0
        made = _made_up(rng, typed)
        saved = [(p.strip(), e.strip()) for p, e in made["saved"]]
        runs = []
        for new in (False, True):
            h = house(monkeypatch, made["services"], made["entities"], down=made["down"], phones=[("pixel", "Pixel", True)],
                      refuses=lambda s, _d, made=made: s in made["raises"])
            h.alerts_to(*saved)
            await (NOTICES["leak"](h) if new else _before(h, saved))
            runs.append(h)
        before, now = (sum((_reached(made, s, d) for s, d in _sent(h)), Counter()) for h in runs)
        assert not set(before) - set(now), (made, _sent(runs[0]), _sent(runs[1]))
        if typed:
            typed_houses += 1
            twice += [made] if any(v > max(1, before[k]) for k, v in now.items()) else []
        else:
            assert [(s, {k: v for k, v in d.items() if k not in ("title", "message")}) for _x, s, d in runs[0].calls] \
                == [(s, {k: v for k, v in d.items() if k not in ("title", "message")}) for _x, s, d in runs[1].calls], made
    assert typed_houses == 525 and len(twice) <= 3, (len(twice), twice[:3])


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
NOWHERE = f"No mail service in your Home Assistant can send to {ME}, and there is nothing else to send alerts with."


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_the_form_says_where_alerts_really_go(run, form):
    got = run[form]
    assert [got[c]["line"] for c in ("there", "also", "elsewhere", "nowhere")] == [THERE, ALSO, ELSEWHERE, NOWHERE]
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
    assert got["a service chosen"]["test"] == ("Test sent — check your notification app/inbox." if form == "manage"
                                               else "Test sent — check your inbox.")
