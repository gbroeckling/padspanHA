# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Who an alert tells is chosen, saved and shown: never decided when it is sent (alert_recipients.py).

Until 0.38.375 an alert on "Auto-detect" and the house's notices with no Follow target worked out whom to tell at
each send: the first notify target, one with "mail" in its name first, and an address typed beside it by its own rules
(the review of the week, findings B-2 to B-4). The owner's decision, 2026-12-24, "Freeze today's pick": at the update
each such alert is saved with the targets it went to then, shown by name in the form; nobody new is told and nobody
stops being told; new alerts must pick.

These hold the rule, over made-up houses: the people told by every alert and every alarm are the same the poll before
the update (the senders of v0.38.374, copied in tests/alerts_before.py) and the poll after it; after it, a notify
target added, renamed or removed changes nobody's; and no send path calls the old pick at all.
"""
from __future__ import annotations

import ast
import json
import random
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import alert_recipients as AR
from custom_components.padspan_ha import alert_store as AS
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import robot_beacon as RB
from custom_components.padspan_ha import vacation_mode as VM
from custom_components.padspan_ha import ws_follow
from custom_components.padspan_ha import ws_notify
from custom_components.padspan_ha import ws_occupancy as WO
from custom_components.padspan_ha.const import DATA_ALERTS, DATA_SETTINGS, DOMAIN
from tests import alerts_before as BEFORE
from tests.test_alert_links import House
from tests.test_follow_arrive_depart_alerts import _make_coordinator

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "padspan_ha"
_WWW = _PKG / "www" / "padspan-ha"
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
# old pick (AWAY_PICK: it is unavailable, so it is not sent to and nothing stands in for it); an alarm's calls
AWAY_PICK = None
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
        [], ("notify.home_alex", False, "", True), AWAY_PICK, []),
    "the old pick is unavailable, the address can be mailed": (
        dict(services={"letters": mail("office@example.com")}, entities={"notify.mail_alex": E_ALEX["notify.home_alex"]}, down=("notify.mail_alex",)),
        [("letters", TO)], ("letters", True, ""), AWAY_PICK, [("letters", TO)]),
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


def _saved(h, configs, fallback=None):
    """The house's Follow alerts {key: config}, and the notices' stand-in as settings have it (None: a house from
    before the update, not saved yet)."""
    store = NS(data=configs, all=lambda: dict(configs), get_config=configs.get, store=NS(async_save=AsyncMock()))
    h.hass.data[DOMAIN][DATA_ALERTS] = store
    h.settings["notice_fallback"] = fallback
    return store


def _latched(device_class="moisture"):
    return lambda h: FL._async_say(h.hass, "binary_sensor.sink", "latched", 1_791_938_025.0, {"device_class": device_class})


NOTICES = {
    "leak": _latched("moisture"), "smoke": _latched("smoke"), "gas": _latched("gas"), "carbon monoxide": _latched("carbon_monoxide"),
    "beacon": lambda h: RB.BeaconEngine._tell_tag_off(NS(hass=h.hass, _rid=lambda: "1"), "Hall"),
    "vacation": lambda h: VM.async_notify_turned_off(h.hass, {"how": "reset"}, 1_791_938_025.0),
}


async def _arrive(h, cfg):
    """A followed device with this alert arrives: sent by the coordinator, as every Follow alert is."""
    coord = _make_coordinator({TAG: cfg})
    was = h.hass.data[DOMAIN]
    h.hass.data[DOMAIN] = {**was, **coord.hass.data[DOMAIN], DATA_SETTINGS: was[DATA_SETTINGS]}
    coord.hass = h.hass
    try:
        await coord._run_automations({f"ble:{TAG}"}, set(), {f"ble:{TAG}": {"user_label": "Keys", "room": "Hall", "address": TAG}},
                                     now=1000.0)
    finally:
        h.hass.data[DOMAIN] = was


# ── the house settling, and saving it ───────────────────────────────────────

def _entries(h, *retrying):
    """Home Assistant's config entries: one for each integration named, in setup retry (no notify platform known, so
    each may give a notify target)."""
    h.hass.config_entries.async_entries = lambda domain=None: [NS(domain=d, state=NS(value="setup_retry")) for d in retrying]


def _registry(monkeypatch, h, *entity_ids):
    """The entity registry's enabled notify entities, beside the ones House has (an entity whose integration has not
    loaded yet has no state)."""
    from homeassistant.helpers import entity_registry as er
    known = dict(h.entries)
    ents = {e: NS(entity_id=e, domain="notify", disabled_by=None) for e in [*known, *entity_ids]}
    monkeypatch.setattr(er, "async_get", lambda _h: NS(async_get=known.get, entities=ents), raising=False)


async def _settle(monkeypatch, h, clock=None):
    """Two looks at a settled house a check apart: the second saves it."""
    t = clock or [1000.0]
    monkeypatch.setattr(AR, "_now", lambda: t[0])
    await AR.async_freeze(h.hass)
    t[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(h.hass)


@pytest.fixture(autouse=True)
def _settled_house(monkeypatch):
    monkeypatch.setattr(AR, "_keep_checking", lambda _h: None)
    monkeypatch.setattr(AR, "_stop_checks", lambda _h: None)


async def _saved_house(monkeypatch, made, configs, settings=None):
    h = house(monkeypatch, made.get("services"), made.get("entities"), made.get("down", ()), phones=[("pixel", "Pixel", True)])
    _entries(h)
    store = _saved(h, configs, None)
    h.settings.update(settings or {})
    h.hass.data[DOMAIN][DATA_SETTINGS].store = NS(async_save=AsyncMock())
    return h, store


async def test_saved_only_once_the_house_has_settled_and_read_twice_alike(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")
    await _settle(monkeypatch, h)
    assert AR.waiting(store.data[TAG]) and h.settings["notice_fallback"] is None, "an integration still retrying"
    _entries(h)
    clock = [5000.0]
    monkeypatch.setattr(AR, "_now", lambda: clock[0])
    await AR.async_freeze(h.hass)
    await AR.async_freeze(h.hass)
    assert AR.waiting(store.data[TAG]), "two looks within a second are one reading"
    clock[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and h.settings["notice_fallback"] == [["notify.pushover", ""]]
    assert store.store.async_save.call_count == 1
    h.registry["mail_box"] = h.registry["pushover"]
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and store.store.async_save.call_count == 1, "once"


async def test_a1_a_mail_service_retrying_at_the_start_is_not_left_out_for_good(monkeypatch):
    """The reviewer's case 1: Google Mail in setup retry when Home Assistant has started. Until it has loaded, alerts
    and alarms go exactly where v0.38.374 sent them then (Pushover, the first there is); once it has, the old pick is
    saved as v0.38.374 sends it from then on: the mail account, mail first."""
    gmail = {"jordan_gmail_com": ("google_mail", None)}
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER, "mobile_app_pixel": PHONE}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")
    await _settle(monkeypatch, h)
    await _arrive(h, store.data[TAG])
    await NOTICES["leak"](h)
    assert _sent(h) == [("pushover", {}), ("pushover", {})], "meanwhile, as v0.38.374 then"
    h.registry["jordan_gmail_com"] = NS(job=NS(target=_owner(h, "google_mail", gmail)))
    _entries(h)
    await _settle(monkeypatch, h)
    h.calls.clear()
    await _arrive(h, store.data[TAG])
    await NOTICES["leak"](h)
    await BEFORE.async_send_follow_notice(h.hass, [("", "")], "PadSpan: t", "m", "x", notification_id="x")
    assert _sent(h) == [("jordan_gmail_com", {})] * 3 and AR.recipients(store.data[TAG]) == [("notify.jordan_gmail_com", "")]


def _owner(h, platform, services):
    from tests.test_alert_links import Integration
    o = Integration(_service_name=list(services)[0], registered_targets={})
    h.loaded.setdefault(platform, []).append(o)
    return o._async_notify_message_service


async def test_a1_an_address_saved_while_its_mailbox_was_up_is_still_mailed_when_it_is_down(monkeypatch):
    """The reviewer's case 2: an address known through an SMTP entity up at the update. The address is the recipient,
    not the entity: when the entity is unavailable, the SMTP service that mails who it is told mails it."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}, "entities": E_ME}, {TAG: {"on_arrive": True, "email": ME}})
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("", ME)]
    await _arrive(h, store.data[TAG])
    assert _sent(h) == [ent("notify.home_jordan")]
    h.hass.states.get("notify.home_jordan").state = "unavailable"
    h.calls.clear()
    await _arrive(h, store.data[TAG])
    assert _sent(h) == [("smtp_home", TO)]


async def test_a1_a_notify_entity_with_no_state_yet_is_one_the_house_has(monkeypatch):
    """What the house HAS decides which targets there are: an enabled notify entity in the registry whose integration
    has not given it a state yet is still the old pick (mail first), as v0.38.374 finds it once it has one."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {"a": {"on_arrive": True}})
    _registry(monkeypatch, h, "notify.mail_home")
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data["a"]) == [("notify.mail_home", "")]


async def test_b4_a_settled_house_with_nobody_to_pick_is_saved_to_nobody_for_good(monkeypatch):
    h, store = await _saved_house(monkeypatch, {}, {TAG: {"on_arrive": True, "email": ME}})
    await _settle(monkeypatch, h)
    cfg = store.data[TAG]
    assert AR.recipients(cfg) == [] and not AR.waiting(cfg) and cfg["picked_at_update"] == [] and h.settings["notice_fallback"] == []
    h.registry["pushover"] = h.registry["send_message"]                 # added months later, for something else
    await _settle(monkeypatch, h)
    await _arrive(h, cfg)
    assert await NOTICES["leak"](h) == "shown" and h.calls == [] and AR.recipients(cfg) == []


@pytest.mark.parametrize("follow", [False, True], ids=["no Follow target", "a Follow target"])
async def test_b1_every_notice_goes_where_v0_38_374_sent_it(monkeypatch, follow):
    """Vacation Mode turned off had no stand-in: with no Follow target, Home Assistant's notification only. The alarms
    and the robovac's beacon had the old pick."""
    configs = {TAG: {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}} if follow else {TAG: {"on_arrive": True}}
    made = {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}
    for kind, send in NOTICES.items():
        h, _store = await _saved_house(monkeypatch, made, json.loads(json.dumps(configs)))
        await (BEFORE.async_send_follow_notice(h.hass, AS.follow_alert_targets(h.hass) or ([] if kind == "vacation" else [("", "")]),
                                               "t", "m", "x", notification_id="x"))
        before = _sent(h)
        await _settle(monkeypatch, h)
        h.calls.clear()
        await send(h)
        assert _sent(h) == before, kind
        assert before == ([("mobile_app_pixel", {})] if follow else [] if kind == "vacation" else [("smtp_home", {})]), kind


async def test_b5_the_notices_follow_the_follow_alerts_as_before(monkeypatch):
    """Reading the Follow alerts' saved places is reading the owner's choice: a new phone chosen in Follow gets the
    alarms, as in v0.38.374. Places added in Settings go as well."""
    h, store = await _saved_house(monkeypatch, {"services": {"mobile_app_old": PHONE, "mobile_app_new": PHONE, "pushover": OTHER}},
                                  {TAG: {"on_arrive": True, "notify_service": "notify.mobile_app_old"}})
    await _settle(monkeypatch, h)
    store.data[TAG] = AR.with_recipients(dict(store.data[TAG]), [("notify.mobile_app_new", "")])
    h.settings["notice_targets"] = [["notify.pushover", ""]]
    await NOTICES["leak"](h)
    assert _sent(h) == [("mobile_app_new", {}), ("pushover", {})]


@pytest.mark.parametrize("how", ["a restore of the settings alone", "the settings save failed", "0.38.360 and back"])
async def test_b2_working_it_out_again_never_widens_who_is_told(monkeypatch, how):
    """Follow alert A to a phone, B on Auto-detect. v0.38.374's alarm: the phone only. Whatever is worked out again,
    from the alerts' own fields (never rewritten), the alarm stays the phone's, and B stays where it went."""
    made = {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}
    h, store = await _saved_house(monkeypatch, made, {"a": {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"},
                                                      "b": {"on_arrive": True}})
    if how == "the settings save failed":
        h.hass.data[DOMAIN][DATA_SETTINGS].store = NS(async_save=AsyncMock(side_effect=OSError("disk full")))
    await _settle(monkeypatch, h)
    b = dict(store.data["b"])
    assert (b.get("notify_service", ""), b.get("email", "")) == ("", ""), "the fields an older PadSpan reads, as they were"
    if how == "a restore of the settings alone":
        h.settings.pop("notice_fallback")
    elif how == "the settings save failed":
        h.settings["notice_fallback"] = None                                # the next start reads the file: not saved
    else:
        h.calls.clear()                                                     # 0.38.360 sends by its own Auto-detect
        await BEFORE.async_send_follow_notice(h.hass, AS.follow_alert_targets(h.hass) or [("", "")], "t", "m", "x", notification_id="x")
        assert _sent(h) == [("mobile_app_pixel", {})]
        await BEFORE.async_send_follow_alert(h.hass, "", "", "t", "m")
        assert _sent(h)[-1] == ("smtp_home", {})
    await _settle(monkeypatch, h)
    h.calls.clear()
    await NOTICES["leak"](h)
    await _arrive(h, store.data["b"])
    assert _sent(h) == [("mobile_app_pixel", {}), ("smtp_home", {})] and store.data["b"]["recipients"] == b["recipients"]


async def test_b3_an_alarm_only_shown_while_the_alerts_loaded_is_said_once_the_house_is_saved(monkeypatch):
    from custom_components.padspan_ha import flood_latch
    said = []
    monkeypatch.setattr(flood_latch, "_say_first_notices", lambda _h, only_shown=False: said.append(only_shown))
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    alerts = h.hass.data[DOMAIN].pop(DATA_ALERTS)
    assert await NOTICES["leak"](h) == "shown" and h.calls == [], "nobody it can't read the Follow alerts for"
    h.hass.data[DOMAIN][DATA_ALERTS] = alerts
    await _settle(monkeypatch, h)
    assert said == [True]


async def test_c6_until_it_is_saved_an_alert_goes_exactly_where_v0_38_374_sent_it(monkeypatch):
    for case, (made, calls, *_x) in CASES.items():
        h, store = await _saved_house(monkeypatch, made, {TAG: {"on_arrive": True, "email": ME}})
        _entries(h, "smtp")
        try:
            await BEFORE.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived (Hall)")
        except PC.FollowNotifyNotSent:
            pass
        before = _sent(h)
        h.calls.clear()
        await _arrive(h, store.data[TAG])
        assert _sent(h) == before, case


async def test_c7_a_room_change_never_sent_is_left_ticked_and_still_not_sent(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True, "on_room_change": True}})
    await _settle(monkeypatch, h)
    cfg = store.data[TAG]
    assert cfg["on_room_change"] is True and AR.recipients(cfg) == [("notify.pushover", "")]
    coord = _make_coordinator({TAG: cfg})
    h.hass.data[DOMAIN] = {**h.hass.data[DOMAIN], **{k: v for k, v in coord.hass.data[DOMAIN].items() if k != DATA_SETTINGS}}
    coord.hass = h.hass
    coord._pending_room_changes = [(f"ble:{TAG}", "Hall", "Kitchen")]
    await coord._process_room_alerts(3000.0, {f"ble:{TAG}": {"user_label": "Keys", "room": "Kitchen", "address": TAG}})
    assert h.calls == []


# ── the re-check of the fix round: R-1 to R-8 ───────────────────────────────

@pytest.mark.parametrize("state", ["setup_error", "setup_retry", "setup_in_progress", "not_loaded", "migration_error", "failed_unload"])
async def test_r1_an_integration_not_loaded_for_any_reason_keeps_the_house_waiting_and_says_so(monkeypatch, state):
    """A Google Mail whose login expired (setup_error) once fixed would be sent to again by v0.38.374: saving without it
    stops telling someone. Every state but loaded waits, unless the owner disabled or ignored the entry."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    entry = NS(domain="google_mail", title="Google Mail", state=NS(value=state), disabled_by=None, source="user")
    h.hass.config_entries.async_entries = lambda domain=None: [entry]
    await _settle(monkeypatch, h)
    assert AR.waiting(store.data[TAG]) and AR.waiting_for(h.hass) == [("integration", "google_mail")], "its integration"
    assert AR.report_word(h.hass) == "integration"
    for off in ({"disabled_by": "user"}, {"source": "ignore"}):
        h.hass.config_entries.async_entries = lambda domain=None, off=off: [NS(**{**vars(entry), **off})]
        assert AR.unsettled(h.hass) == [], off


async def test_r2_a_place_an_administrator_adds_is_told_at_once_while_the_house_waits(monkeypatch):
    h, _store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")
    h.settings["notice_targets"] = [["notify.mobile_app_pixel", ""], ["notify.smtp_home", ""]]
    await NOTICES["leak"](h)
    assert _sent(h) == [("smtp_home", {}), ("mobile_app_pixel", {})], "v0.38.374's pick, then the place added, once each"
    h.calls.clear()
    await NOTICES["vacation"](h)
    assert _sent(h) == [("mobile_app_pixel", {}), ("smtp_home", {})], "Vacation Mode: no stand-in, the places added"


async def test_r2_an_alert_whose_places_the_owner_picks_is_his_at_once_and_the_freeze_leaves_it(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")
    store.data[TAG] = AR.with_recipients(dict(store.data[TAG]), [("notify.mobile_app_pixel", "")])
    await _arrive(h, store.data[TAG])
    assert _sent(h) == [("mobile_app_pixel", {})]
    _entries(h)
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("notify.mobile_app_pixel", "")] and "picked_at_update" not in store.data[TAG]


async def test_r3_send_test_and_save_make_one_check_of_a_row(monkeypatch):
    h = house(monkeypatch, {"mobile_app_pixel": PHONE, "smtp_home": mail(ALEX)})
    stored = {TAG: {"on_arrive": True, "notify_service": "notify.mobile_app_pixel", "email": ME}}
    _saved(h, stored, [])
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": [["notify.mobile_app_pixel", ME]], "addr": TAG})
    assert conn.send_result.called and _sent(h) == [("mobile_app_pixel", TO)], "kept as Save keeps it"
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": [["notify.mobile_app_pixel", ALEX]], "addr": TAG})
    assert conn.send_error.call_args.args[1] == "no_address_here", "a new one, as Save refuses it"


async def test_r4_before_the_save_a_pick_that_refuses_passes_to_the_next_as_in_v0_38_374(monkeypatch):
    for refuses in (lambda s, _d: s == "smtp_home", lambda s, d: "target" in d):
        h = house(monkeypatch, {"smtp_home": mail(ME), "pushover": OTHER}, refuses=refuses)
        _entries(h, "google_mail")
        store = _saved(h, {TAG: {"on_arrive": True, "email": ME}})
        try:
            await BEFORE.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived (Hall)")
        except PC.FollowNotifyNotSent:
            pass
        before = _sent(h)
        h.calls.clear()
        await _arrive(h, store.data[TAG])
        assert _sent(h) == before and before, before
        h.calls.clear()
        await BEFORE.async_send_follow_notice(h.hass, [("", ME)], "t", "m", "x", notification_id="x")
        before = _sent(h)
        h.calls.clear()
        await NOTICES["leak"](h)
        assert _sent(h) == before, before


async def test_r5_nobody_gets_the_same_notice_twice(monkeypatch):
    """Follow alert A to Jordan's own SMTP entity, B on Auto-detect with Jordan's address: v0.38.374 told Jordan once."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}, "entities": E_ME},
                                  {"a": {"on_arrive": True, "notify_service": "notify.home_jordan"}, "b": {"on_arrive": True, "email": ME}})
    await BEFORE.async_send_follow_notice(h.hass, AS.follow_alert_targets(h.hass), "t", "m", "x", notification_id="x")
    before = _sent(h)
    await _settle(monkeypatch, h)
    h.calls.clear()
    await NOTICES["leak"](h)
    assert _sent(h) == before == [ent("notify.home_jordan")]


async def test_r6_once_the_house_is_saved_the_old_rule_never_sends_again(monkeypatch):
    """An alert that is on Auto-detect after the save (an edit in 0.38.360 during a downgrade) goes to nobody, and so
    do its notices, until its places are picked; the form says so."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {TAG: {"on_arrive": True}})
    await _settle(monkeypatch, h)
    store.data["edited"] = {"on_arrive": True, "email": ME, "recipients": [["notify.smtp_home", ""]],
                            "recipients_of": ["notify.smtp_home", ""]}  # saved by 0.38.360's form after the save
    await _arrive(h, store.data["edited"])
    assert h.calls == [] and AR.waiting(store.data["edited"]) and not AR.pending(h.hass)
    await NOTICES["vacation"](h)
    assert h.calls == []
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    assert conn.send_result.call_args.args[1]["configs"]["edited"]["_places_state"] == "nobody"


async def test_r6_if_the_alerts_save_fails_the_house_is_worked_out_again_the_same(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "pushover": OTHER}}, {TAG: {"on_arrive": True, "email": ME}})
    on_disk = json.loads(json.dumps(store.data))
    store.store.async_save = AsyncMock(side_effect=OSError("disk full"))
    await _settle(monkeypatch, h)
    first = store.data[TAG]["recipients"]
    assert h.hass.data[DOMAIN][DATA_SETTINGS].store.async_save.call_count == 0, "the house is not marked saved on disk"
    store.data.clear(), store.data.update(on_disk)                     # the next start reads the files
    h.settings["notice_fallback"] = None
    store.store.async_save = AsyncMock()
    await _settle(monkeypatch, h)
    assert store.data[TAG]["recipients"] == first


async def test_r7_unloading_during_a_check_stops_the_timer_for_good(monkeypatch):
    started, stopped = [], []
    monkeypatch.undo()
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")
    import homeassistant.helpers as HH
    ev = NS(async_track_time_interval=lambda _h, _cb, _dt: started.append(1) or (lambda: stopped.append(1)))
    monkeypatch.setitem(__import__("sys").modules, "homeassistant.helpers.event", ev)
    h, _store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")
    await AR.async_freeze(h.hass)
    assert started == [1]
    AR.async_stop_alert_recipients(h.hass)
    assert stopped == [1]
    await AR.async_freeze(h.hass)                                       # one in flight after the unload
    assert started == [1], "no timer after the unload"
    AR.async_setup_alert_recipients(h.hass)                             # set up again: looks again
    assert started == [1, 1]
    assert HH


async def test_r8_readings_that_keep_changing_say_which_target(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    clock = [1000.0]
    monkeypatch.setattr(AR, "_now", lambda: clock[0])
    await AR.async_freeze(h.hass)
    h.registry["aaa_mail"] = h.registry["pushover"]
    clock[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(h.hass)
    assert AR.waiting_for(h.hass) == [("changing", "notify.aaa_mail"), ("changing", "notify.pushover")]
    assert AR.report_word(h.hass) == "changing" and AR.waiting(store.data[TAG])


# ── the second re-check: R-9 to R-12 ────────────────────────────────────────

def _loader(monkeypatch, notify: dict):
    """homeassistant.loader as Home Assistant has it: an integration it finds says whether it has a notify platform;
    one it can't find (removed) raises IntegrationNotFound; one it can't read, something else."""
    import sys
    import types

    class IntegrationNotFound(Exception):
        pass
    mod = types.ModuleType("homeassistant.loader")
    mod.IntegrationNotFound = IntegrationNotFound

    async def async_get_integration(_hass, domain):
        if domain not in notify:
            raise IntegrationNotFound(domain)
        if notify[domain] is None:
            raise RuntimeError("manifest unreadable")
        return NS(platforms_exists=lambda names: ["notify"] if notify[domain] else [], name=domain.replace("_", " ").title())
    mod.async_get_integration = async_get_integration
    monkeypatch.setitem(sys.modules, "homeassistant.loader", mod)
    import homeassistant
    monkeypatch.setattr(homeassistant, "loader", mod, raising=False)


async def test_r9_an_entry_whose_integration_is_gone_does_not_keep_the_house_waiting(monkeypatch):
    """Each "can't tell" fails the way that hides no target: an integration Home Assistant can't find has no code to give
    one; one it finds without a notify platform neither; one it can't read may, and is waited for."""
    _loader(monkeypatch, {"google_mail": True, "sun": False, "broken": None})
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    entries = [NS(domain=d, title=d.title(), state=NS(value="setup_error"), disabled_by=None, source="user") for d in ("old_thing", "sun")]
    h.hass.config_entries.async_entries = lambda domain=None: list(entries)
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")], "settled: neither can give a notify target"
    for domain, waits in (("broken", True), ("google_mail", True)):
        h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
        h.hass.data[DOMAIN].pop(AR._DATA_KINDS, None)
        h.hass.config_entries.async_entries = lambda domain=None, d=domain: [NS(domain=d, title=d, state=NS(value="setup_error"),
                                                                                disabled_by=None, source="user")]
        await _settle(monkeypatch, h)
        assert AR.waiting(store.data[TAG]) is waits, domain


async def test_r10_send_test_on_an_alert_still_waiting_goes_where_the_alert_goes_and_says_so(monkeypatch):
    h, _store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "pushover": OTHER}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": [], "addr": TAG})
    got = conn.send_result.call_args.args[1]
    assert got["automatic"] is True and [r["target"] for r in got["results"] if r["sent"]] == ["smtp_home"]
    assert _sent(h) == [("smtp_home", {})], "where v0.38.374 sends the alert now"
    _entries(h)
    await _settle(monkeypatch, h)
    conn = MagicMock()
    _store.data[TAG] = {"on_arrive": True, "recipients": [], "recipients_of": ["notify.x", ""]}   # back on Auto-detect after the save
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 2, "recipients": [], "addr": TAG})
    assert conn.send_error.call_args.args[1] == "no_target", "after the save: pick where to send"


async def test_r11_the_names_that_come_and_go_are_targets_never_an_address(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}, "entities": E_ME}, {TAG: {"on_arrive": True, "email": ME}})
    clock = [1000.0]
    monkeypatch.setattr(AR, "_now", lambda: clock[0])
    await AR.async_freeze(h.hass)
    h.registry["aaa_mail"] = h.registry["pushover"]
    clock[0] += AR.CHECK_EVERY_S
    await AR.async_freeze(h.hass)
    names = [n for w, n in AR.waiting_for(h.hass) if w == "changing"]
    assert names and not any("@" in n for n in names), names


async def test_r12_an_alarm_only_shown_while_the_alerts_loaded_is_said_once_they_are_in_while_the_house_waits(monkeypatch):
    from custom_components.padspan_ha import flood_latch
    said = []
    monkeypatch.setattr(flood_latch, "_say_first_notices", lambda _h, only_shown=False: said.append(only_shown))
    h, _store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    _entries(h, "google_mail")                                          # the house waits
    await AR.async_alerts_loaded(h.hass)
    assert said == [True] and AR.pending(h.hass)
    src = (_PKG / "__init__.py").read_text(encoding="utf-8")
    assert "await async_alerts_loaded(hass)" in src.split("await _ensure_deferred_stores(hass)", 1)[1].split("async def ", 1)[0]


# ── R-14: where a notice goes is NOT KNOWN while the alerts load ────────────

def _saved_with_a_phone(monkeypatch, *, saved=True, added=()):
    """The reviewer's house: a Follow alert to a phone, the old pick (smtp_home) saved as the stand-in for a house whose
    Follow alerts give no place, places an administrator added; and then PadSpan's alerts not loaded yet."""
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE, "pushover": OTHER})
    _entries(h)
    store = _saved(h, {TAG: AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", "")])},
                   [["notify.smtp_home", ""]] if saved else None)
    h.settings["notice_targets"] = [list(a) for a in added]
    alerts = h.hass.data[DOMAIN].pop(DATA_ALERTS)
    return h, store, alerts


async def _loaded(h, alerts):
    h.hass.data[DOMAIN][DATA_ALERTS] = alerts
    await AR.async_alerts_loaded(h.hass)


@pytest.mark.parametrize("kind", ["beacon", "vacation", "alarm cleared"])
async def test_r14_a_notice_asked_before_the_alerts_load_goes_to_nobody_then_once_to_its_places(monkeypatch, kind):
    send = {"beacon": NOTICES["beacon"], "vacation": NOTICES["vacation"],
            "alarm cleared": lambda h: FL._async_say(h.hass, "binary_sensor.sink", "reset", 1_791_938_025.0, {"device_class": "moisture"})}[kind]
    h, _store, alerts = _saved_with_a_phone(monkeypatch)
    await send(h)
    assert h.calls == [], "not to the stand-in, not to anyone: where it goes is not known"
    assert len(set(h.note_ids)) == 1, "shown in Home Assistant's own notification"
    await _loaded(h, alerts)
    assert _sent(h) == [("mobile_app_pixel", {})], "the Follow alert's phone, once"
    await AR.async_alerts_loaded(h.hass)
    assert _sent(h) == [("mobile_app_pixel", {})], "never twice"


async def test_r14_the_reviewers_case_an_alarm_pending_at_the_start_never_goes_to_the_stand_in(monkeypatch):
    """The first notice of a leak alarm: nobody is sent it and it is only shown (so its latch, said = "shown", says it
    again), and the latch is asked to say it once the alerts are in, to the phone."""
    from custom_components.padspan_ha import flood_latch
    said = []
    monkeypatch.setattr(flood_latch, "_say_first_notices", lambda _h, only_shown=False: said.append(only_shown))
    h, _store, alerts = _saved_with_a_phone(monkeypatch)
    assert await NOTICES["leak"](h) == "shown" and h.calls == []
    assert not (h.hass.data[DOMAIN].get(AR._DATA_HELD)), "an alarm's first notice is its latch's to say again"
    await _loaded(h, alerts)
    assert said == [True]
    assert await NOTICES["leak"](h) == "sent" and _sent(h) == [("mobile_app_pixel", {})], "to the phone, never smtp_home"


async def test_r14_a_place_an_administrator_added_is_told_once_with_the_others_after_the_load(monkeypatch):
    h, _store, alerts = _saved_with_a_phone(monkeypatch, added=[("notify.pushover", "")])
    await NOTICES["beacon"](h)
    assert h.calls == [], "not to the added place alone: counted as sent, the phone would never get it"
    await _loaded(h, alerts)
    assert _sent(h) == [("mobile_app_pixel", {}), ("pushover", {})]


async def test_r14_the_house_not_saved_yet_is_the_same(monkeypatch):
    h, _store, alerts = _saved_with_a_phone(monkeypatch, saved=False, added=[("notify.pushover", "")])
    _entries(h, "google_mail")                                          # and it waits
    await NOTICES["vacation"](h)
    assert h.calls == []
    await _loaded(h, alerts)
    assert _sent(h) == [("mobile_app_pixel", {}), ("pushover", {})], "v0.38.374's loop over the Follow alert, then the added place"


def test_r14_not_known_can_never_be_read_as_nobody():
    """NOT_KNOWN has no truth value, so `or []` on it raises; and every function that asks follow_places or
    notice_places looks for NOT_KNOWN itself, and none of them passes the answer through `or`."""
    import re
    with pytest.raises(TypeError):
        bool(AR.NOT_KNOWN)
    with pytest.raises(TypeError):
        AR.NOT_KNOWN or []  # noqa: B018
    for path in _PKG.glob("*.py"):
        src = path.read_text(encoding="utf-8")
        assert not re.search(r"(follow_places|notice_places)\([^)]*\)\s*or\b", src), path.name
        for fn in ast.walk(ast.parse(src)):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                calls = {getattr(n.func, "id", None) or getattr(n.func, "attr", None) for n in ast.walk(fn) if isinstance(n, ast.Call)}
                if calls & {"follow_places", "notice_places"} and fn.name not in ("follow_places", "notice_places"):
                    seg = ast.get_source_segment(src, fn) or ""
                    assert "NOT_KNOWN" in seg or "_configs(hass) is None" in seg, f"{path.name}:{fn.name} must say what not known does"


async def test_r14_save_and_test_wait_for_the_alerts_instead_of_judging_them_empty(monkeypatch):
    h = house(monkeypatch, {"mobile_app_pixel": PHONE})
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await ws_follow.ws_follow_alert_save(h.hass, conn, {"id": 1, "type": "padspan_ha/follow_alert_save", "addr": TAG,
                                                         "config": {"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ME]]}})
    assert conn.send_error.call_args.args[1] == "not_ready"
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": [], "addr": TAG})
    assert conn.send_error.call_args.args[1] == "not_ready" and h.calls == []


async def _refusals(h):
    """What the read, Save, Delete and Send Test of a saved alert answer: the refusal's code each, or None."""
    out = []
    for handler, msg in ((ws_follow.ws_follow_alert_get, {}),
                         (ws_follow.ws_follow_alert_save, {"type": "padspan_ha/follow_alert_save", "addr": TAG,
                                                           "config": {"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ""]]}}),
                         (ws_follow.ws_follow_alert_delete, {"type": "padspan_ha/follow_alert_delete", "addr": TAG}),
                         (ws_notify.ws_notify_test, {"recipients": [], "addr": TAG})):
        conn = MagicMock()
        conn.user = NS(is_admin=True)
        await handler(h.hass, conn, {"id": 1, **msg})
        out.append(conn.send_error.call_args.args[1:] if conn.send_error.called else None)
    return out


async def test_c_j_the_server_says_whether_its_alerts_are_still_loading_or_failed_to_load(monkeypatch):
    """C-j: the panel guessed (300 s) how long the server's load may take. The server knows: not_ready while its start
    is still loading the alerts, not_loaded once the start marked their load as raised, each in the server's words, for
    the read, Save, Delete and Send Test alike (ws_common.loaded_or_refuse, the one rule for every store that loads
    late); and nothing is sent or deleted. Missing and not marked once the start's loading is over (taken out since)
    is not known to have failed: not_ready still."""
    from custom_components.padspan_ha.const import LOAD_FAILED_MESSAGE, NOT_LOADED_MESSAGE
    from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER, STORES_NOT_LOADED
    h = house(monkeypatch, {"mobile_app_pixel": PHONE})
    assert DATA_ALERTS not in h.hass.data[DOMAIN]
    assert await _refusals(h) == [("not_ready", NOT_LOADED_MESSAGE)] * 4
    h.hass.data[DOMAIN][STORES_NOT_LOADED] = {"some other store"}             # another store's failure is not theirs
    assert await _refusals(h) == [("not_ready", NOT_LOADED_MESSAGE)] * 4
    h.hass.data[DOMAIN][STORES_NOT_LOADED] = {DATA_ALERTS}
    assert await _refusals(h) == [("not_loaded", LOAD_FAILED_MESSAGE)] * 4
    h.hass.data[DOMAIN][STORE_LOADING_OVER] = True
    assert await _refusals(h) == [("not_loaded", LOAD_FAILED_MESSAGE)] * 4
    h.hass.data[DOMAIN][STORES_NOT_LOADED] = set()
    assert await _refusals(h) == [("not_ready", NOT_LOADED_MESSAGE)] * 4
    assert h.calls == []


@pytest.mark.parametrize("loads", [True, False], ids=["the alerts load", "their load fails"])
def test_c_j_the_start_marks_alerts_that_did_not_load_and_only_those(monkeypatch, loads):
    """The start marks the alerts' load as it ends (__init__._ensure_stores): alerts that did not load are failed from
    then on (ws_common.store_state), seen from inside a slower store's load, before the start's loading is over: the
    mark is the only thing that makes them failed. Alerts that loaded are never marked; and nothing is marked while it
    is loading."""
    import asyncio
    import custom_components.padspan_ha as pkg
    from custom_components.padspan_ha import const as C
    from custom_components.padspan_ha import traceback_store
    from custom_components.padspan_ha.ws_common import STORE_LOADING_OVER, store_state
    seen, later = [], []
    ended: list = []

    class Alerts:
        def __init__(self, hass):
            self.data = {}

        async def async_load(self):
            seen.append(store_state(hass, C.DATA_ALERTS))    # while loading
            try:
                if not loads:
                    raise OSError("could not read .storage/padspan_ha.alerts")
            finally:
                ended[0].set()

        def all(self):
            return {}

    class SlowTraceback:                                   # another deferred store, still loading after the alerts
        frames: list = []

        def __init__(self, hass):
            pass

        async def async_load(self):
            await ended[0].wait()
            await asyncio.sleep(0)
            later.append((store_state(hass, C.DATA_ALERTS), hass.data[DOMAIN].get(STORE_LOADING_OVER)))
    monkeypatch.setattr(pkg, "AlertStore", Alerts)
    monkeypatch.setattr(traceback_store, "TracebackStore", SlowTraceback)
    hass = MagicMock()
    hass.data = {DOMAIN: {k: MagicMock() for k in (
        C.DATA_SETTINGS, C.DATA_MAPS, C.DATA_MODEL, C.DATA_OBJECTS, C.DATA_DEVICE_REGISTRY, C.DATA_MOVEMENT,
        C.DATA_LOST_AND_FOUND, C.DATA_FORENSICS, C.DATA_CAPTURE, C.DATA_ADAPTIVE, C.DATA_CALIBRATION,
        C.DATA_TAG_INTEGRATION, C.DATA_WLED_LOOKS, "vacuum_import")}}

    async def go():
        ended.append(asyncio.Event())
        await pkg._ensure_deferred_stores(hass)
    asyncio.run(go())
    assert seen == ["loading"]
    assert later == [("loaded" if loads else "failed", None)], later
    assert (C.DATA_ALERTS in hass.data[DOMAIN]) is loads
    assert store_state(hass, C.DATA_ALERTS) == ("loaded" if loads else "failed")


# ── the second review: B-1 to B-6 ───────────────────────────────────────────

async def test_b1_an_alert_from_before_the_update_restored_into_a_saved_house_keeps_the_old_pick(monkeypatch):
    """A restore of the alerts alone from a backup taken before the update: such an alert never had recipients_of
    (no 0.38.375 save wrote it): it goes by v0.38.374's rule at once, and is saved with that pick by the same working-out.
    One that has the mark and is on Auto-detect again was changed back by an older PadSpan after it was saved: nobody,
    and the form says pick."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {})
    await _settle(monkeypatch, h)
    assert AR.house_saved(h.hass)
    store.data[TAG] = {"on_arrive": True, "email": ""}                 # restored from a backup of 0.38.374
    store.data["changed"] = {"on_arrive": True, "notify_service": "", "email": "", "recipients": [["notify.pushover", ""]],
                             "recipients_of": ["notify.pushover", ""]}  # set to Auto-detect in 0.38.360 after the save
    assert AR.pending(h.hass)
    await _arrive(h, store.data[TAG])
    assert _sent(h) == [("pushover", {})], "meanwhile, v0.38.374's rule"
    h.calls.clear()
    await _arrive(h, store.data["changed"])
    assert h.calls == [], "changed back after the save: nobody until its places are picked"
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and store.data[TAG]["picked_at_update"] == [["notify.pushover", ""]]
    assert AR.waiting(store.data["changed"]) and not AR.pending(h.hass)
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    assert conn.send_result.call_args.args[1]["configs"]["changed"]["_places_state"] == "nobody"
    assert "await async_freeze(hass)" in (_PKG / "ws_backup.py").read_text(encoding="utf-8")


async def test_b1_an_alert_from_before_that_arrives_by_any_way_is_looked_at_when_it_is_used(monkeypatch):
    """Not only a restore: an alert from before the update put in the store by any way (a beacon's alert moved whole,
    an older PadSpan's file) arms the looks when it is first used, by an arrival or an alarm, so it is saved soon."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {"a": {"on_arrive": True, "notify_service": "notify.pushover"}})
    await _settle(monkeypatch, h)
    armed = []
    monkeypatch.setattr(AR, "_keep_checking", lambda _h: armed.append(1))
    await _arrive(h, store.data["a"])
    await NOTICES["leak"](h)
    assert armed == [], "nothing from before: no looks"
    for cfg in ({"on_arrive": True}, {"on_arrive": True, "email": ME}):
        store.data[TAG] = dict(cfg)
        armed.clear()
        await (_arrive(h, store.data[TAG]) if "email" not in cfg else NOTICES["leak"](h))
        assert armed, cfg


async def test_b2_the_house_is_marked_saved_only_once_the_alerts_are_stored(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    store.store.async_save = AsyncMock(side_effect=OSError("disk full"))
    await _settle(monkeypatch, h)
    assert h.settings["notice_fallback"] is None, "not saved: a later settings write can't carry the mark"
    assert h.hass.data[DOMAIN][DATA_SETTINGS].store.async_save.call_count == 0
    store.store.async_save = AsyncMock()
    await _settle(monkeypatch, h)
    assert h.settings["notice_fallback"] == [["notify.pushover", ""]] and store.store.async_save.call_count == 1


async def _owner_saves(h, store, addr, cfg):
    """The owner's Save in Follow or Manage, through the real command."""
    alerts = h.hass.data[DOMAIN][DATA_ALERTS]

    async def _keep(key, config, padspan_id=None):
        store.data[key] = config
    alerts.async_save_config = _keep
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await ws_follow.ws_follow_alert_save(h.hass, conn, {"id": 1, "type": "padspan_ha/follow_alert_save", "addr": addr, "config": cfg})
    assert conn.send_result.called, conn.send_error.call_args
    return store.data[addr]


async def _downgraded_alarm(h):
    """The calls 0.38.374 makes for an alarm after a downgrade: its loop over the fields it reads (tests/alerts_before)."""
    h.calls.clear()
    await BEFORE.async_send_follow_notice(h.hass, AS.follow_alert_targets(h.hass) or [("", "")], "t", "m", "x", notification_id="x")
    return Counter(map(json.dumps, _sent(h)))


async def _alarm_here(h):
    h.calls.clear()
    await NOTICES["leak"](h)
    return Counter(map(json.dumps, _sent(h)))


async def test_b3_an_owners_save_never_lets_an_older_padspan_tell_someone_new(monkeypatch):
    """The fields an older PadSpan reads (notify_service, email) after any owner's save: whom 0.38.374 then tells for
    an alarm is among whom this version tells, and its alert goes to one of the alert's places. Alert A to the phone, B
    on Auto-detect saved at the update to smtp_home (Alex's mailbox, the old pick). Saves: a tick changed with the
    places as shown (the second review's B-3: the fields stay on Auto-detect); an address alone (written with the
    service that mails it, never as Auto-detect with an address); changed away and back to the pick (it is the owner's
    list then, and the house's alarms take it); nothing left (nothing ticked)."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}},
                                  {"a": {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}, "b": {"on_arrive": True}})
    await _settle(monkeypatch, h)
    picked = store.data["b"]["recipients"]
    assert picked == [["notify.smtp_home", ""]] and await _downgraded_alarm(h) == await _alarm_here(h)
    saves = [
        ("a tick, the places as shown", {"on_depart": True, "recipients": picked}, ("", "")),
        ("an address alone", {"recipients": [["", ME]]}, ("notify.smtp_home", ME)),
        ("the phone", {"recipients": [["notify.mobile_app_pixel", ""]]}, ("notify.mobile_app_pixel", "")),
        ("back to the pick", {"recipients": picked}, ("notify.smtp_home", "")),
        ("nobody, nothing ticked", {"on_arrive": False, "on_depart": False, "recipients": []}, ("", "")),
    ]
    for why, change, fields in saves:
        b = await _owner_saves(h, store, "b", {**store.data["b"], **change})
        assert (b.get("notify_service", ""), b.get("email", "")) == fields, why
        old, now = await _downgraded_alarm(h), await _alarm_here(h)
        assert not old - now, (why, "0.38.374 after a downgrade would tell", old - now)
        if fields[0]:
            assert list(fields) in b["recipients"] or ["", fields[1]] in b["recipients"], (why, "its alert: one of its places")
    assert "picked_at_update" not in store.data["b"], "changed by the owner: no longer PadSpan's pick"


async def test_a_new_1_a_save_with_no_rows_while_it_waits_changes_nobodys_places(monkeypatch):
    """The third review's A-new-1, end to end. D: Auto-detect, an address, nothing ticked (it sends no alert; under
    0.38.374 the house's alarms went to the address and the old pick through it). C: Auto-detect, an address, ticked.
    While the house waits the form shows them as the automatic pick, not as rows; the owner saves each with something
    else changed: nothing about their places changes, and once the house is saved a Follow alert and a leak alarm
    reach whom 0.38.374 reached. The same for an alert from before the update restored into a saved house."""
    made = {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}
    sam = "sam@example.com"
    configs = {"d": {"email": ME}, TAG: {"on_arrive": True, "email": sam}}
    h, store = await _saved_house(monkeypatch, made, json.loads(json.dumps(configs)))
    alarm_before = await _downgraded_alarm(h)
    h.calls.clear()
    await BEFORE.async_send_follow_alert(h.hass, "", sam, "PadSpan", "Keys arrived (Hall)")
    alert_before = _sent(h)
    assert {json.loads(c)[0] for c in alarm_before} == {"smtp_home"} and len(alarm_before) == 3, "both addresses and the pick"
    d = await _owner_saves(h, store, "d", {**store.data["d"], "watch_rooms": ["Hall"], "recipients": []})
    c = await _owner_saves(h, store, TAG, {**store.data[TAG], "on_depart": True, "recipients": [], "recipients_of": ["", sam]})
    assert d["watch_rooms"] == ["Hall"] and c["on_depart"] is True, "his other changes are kept"
    assert AR.waiting(d) and AR.waiting(c) and "recipients" not in d and "recipients_of" not in c, "still waiting"
    assert await _alarm_here(h) == alarm_before
    await _settle(monkeypatch, h)
    assert not AR.pending(h.hass)
    assert await _alarm_here(h) == alarm_before, "nothing dropped once the house is saved"
    h.calls.clear()
    await _arrive(h, store.data[TAG])
    assert _sent(h) == alert_before
    # A pre-update alert restored into the saved house, saved by the owner before its looks: the same.
    store.data["r"] = {"email": TYPO}
    await _owner_saves(h, store, "r", {**store.data["r"], "watch_rooms": ["Hall"], "recipients": []})
    assert AR.unseen(store.data["r"])
    h.calls.clear()
    await BEFORE.async_send_follow_notice(h.hass, [("", ME), ("", sam), ("", TYPO)], "t", "m", "x", notification_id="x")   # 0.38.374's
    want = Counter(map(json.dumps, _sent(h)))
    await _settle(monkeypatch, h)
    assert not AR.pending(h.hass) and await _alarm_here(h) == want


async def test_a_new_1_over_made_up_houses_a_save_with_no_rows_while_it_waits_changes_nobody(monkeypatch):
    """The property: in any house, every alert still waiting saved by the owner with no rows (something else
    changed) ends saved with the same places, and tells the same people, as the twin house where nobody pressed Save."""
    rng = random.Random(20261226)
    for _n in range(250):
        made = _made_up(rng)
        made["late"], made["away"] = [], []
        for cfg in made["configs"].values():
            if rng.random() < .3:
                for k in ("on_arrive", "on_room_change", "on_depart"):
                    cfg.pop(k, None)                      # nothing ticked: only the alarms' share
        twins = []
        for press in (False, True):
            h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
            if press:
                for key in [k for k, c in store.data.items() if AR.waiting(c)]:
                    await _owner_saves(h, store, key, {**store.data[key], "watch_rooms": ["Hall"], "recipients": []})
            await _settle(monkeypatch, h)
            kept = {k: {f: c.get(f) for f in ("recipients", "notice_places", "picked_at_update", "notify_service", "email")}
                    for k, c in store.data.items()}
            twins.append((kept, await _after_all(h, made, store)))
        assert twins[0] == twins[1], made


async def test_a_new_1_the_form_reads_what_a_waiting_alert_tells_now_and_its_test_goes_there(monkeypatch):
    """follow_alert_get gives a waiting alert _places_now (what the update's save would write), and Send Test with no
    rows goes where it goes now, also for one from before the update restored into a saved house (the review's C-a)."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {})
    await _settle(monkeypatch, h)
    store.data[TAG] = {"on_arrive": True, "email": ME}                 # restored from a backup of 0.38.374
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    got = conn.send_result.call_args.args[1]["configs"][TAG]
    worked = AR.work_out(h.hass)["alerts"][TAG]
    assert got["_places_state"] == "waiting" and got["_places_now"] == {"alert": worked[0], "alarms": worked[1]} and worked[0]
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 2, "recipients": [], "addr": TAG})
    assert conn.send_result.call_args.args[1]["automatic"] is True and h.calls, "where it goes now"


async def test_b3_what_the_update_saved_is_the_servers_never_the_pages(monkeypatch):
    """A page cannot write the fields, nor what the update's save wrote: a save with the places as they were keeps
    both as stored, whatever the page sent (notice_places would send the house's alarms to a place nobody checked)."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "pushover": OTHER}}, {"b": {"on_arrive": True}})
    await _settle(monkeypatch, h)
    stored = dict(store.data["b"])
    b = await _owner_saves(h, store, "b", {**stored, "notify_service": "notify.pushover", "email": ALEX,
                                           "notice_places": [["notify.pushover", ""]], "picked_at_update": [["notify.pushover", ""]]})
    assert AR._old_fields(b) == AR._old_fields(stored) == ("", ""), "as an older PadSpan reads them: as they were"
    assert {k: b.get(k) for k in ("notice_places", "picked_at_update", "recipients")} == {
        k: stored.get(k) for k in ("notice_places", "picked_at_update", "recipients")}


# ── the third re-check: N-1 and N-2. What a save with no rows means (left_as_stored) ──

_PLACES = ("recipients", "recipients_of", "picked_at_update", "notice_places", "address_not_used", "notify_service", "email")


def _places_of(cfg):
    """Its places, marks and fields (the fields as an older PadSpan reads them: absent is "")."""
    return {**{k: cfg.get(k) for k in _PLACES[:5]}, "fields": AR._old_fields(cfg)}


async def _try_save(h, store, addr, cfg, admin=True):
    """A Save through the real command: (its answer, None) or (None, the refusal's code)."""
    async def _keep(key, config, padspan_id=None):
        store.data[key] = config
    h.hass.data[DOMAIN][DATA_ALERTS].async_save_config = _keep
    conn = MagicMock()
    conn.user = NS(is_admin=admin)
    await ws_follow.ws_follow_alert_save(h.hass, conn, {"id": 1, "type": "padspan_ha/follow_alert_save", "addr": addr, "config": cfg})
    if conn.send_error.called:
        return None, conn.send_error.call_args.args[1]
    return conn.send_result.call_args.args[1], None


async def _page(h, addr):
    """The alert as its form is drawn (follow_alert_get); {} for a new one."""
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    return conn.send_result.call_args.args[1]["configs"].get(addr, {})


async def _test_of(h, addr, shown=None):
    """Send Test with no rows, from a form that showed `shown`: (its answer, None) or (None, the refusal's code)."""
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 2, "recipients": [], "addr": addr,
                                                   **({"places_state": shown} if shown is not None else {})})
    if conn.send_error.called:
        return None, conn.send_error.call_args.args[1]
    return conn.send_result.call_args.args[1], None


@pytest.mark.parametrize("saved", [False, True], ids=["house waiting", "house saved"])
async def test_n_1_a_new_alert_first_saved_with_nothing_ticked_still_must_pick(monkeypatch, saved):
    """A new alert first saved with nothing ticked and no rows (a new tag's form starts so) is saved to nobody, with the
    mark: never one from before the update. Ticked later and saved with no rows it is refused, whatever the page says
    it showed; its Test and its arrival tell nobody; the update's save gives it no place. In a house that waits and in
    one saved."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}},
                                  {"a": {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}})
    if saved:
        await _settle(monkeypatch, h)
    assert AR.house_saved(h.hass) is saved
    page = await _page(h, TAG)
    assert page == {}, "a new tag's form"
    answer, err = await _try_save(h, store, TAG, {**page, "watch_rooms": ["Hall"], "recipients": []})
    first = store.data[TAG]
    assert err is None and first["recipients"] == [] and AR.decided(first) and not AR._due(h.hass, first), first
    assert answer["config"] == await _page(h, TAG) and "_places_state" not in answer["config"], "drawn again: no automatic pick"
    h.calls.clear()
    for shown in (None, "waiting", "nobody", "made up"):
        cfg = {**answer["config"], "on_arrive": True, "recipients": [], **({"_places_state": shown} if shown else {})}
        _answer, err = await _try_save(h, store, TAG, cfg)
        assert err == "no_target" and store.data[TAG] is first, shown
        _answer, err = await _test_of(h, TAG, shown)
        assert err == "no_target" and h.calls == [], shown
    await _arrive(h, {**first, "on_arrive": True})
    assert h.calls == [], "nobody, never the old pick"
    await _settle(monkeypatch, h)
    assert AR.house_saved(h.hass) and _places_of(store.data[TAG]) == _places_of(first), "the update's save gives it no place"


@pytest.mark.parametrize("ticked", [False, True], ids=["unticked", "a tick kept"])
@pytest.mark.parametrize("when", ["after the Save", "between the drawing and the Save"])
async def test_n_2_a_form_drawn_waiting_keeps_its_places_whenever_the_house_is_saved(monkeypatch, when, ticked):
    """C: Auto-detect, an address (sam@), arrivals ticked; its form drawn while the house waits ("Alarms go to ...
    through this alert"). The owner saves it as shown, with no rows, unticked or with a tick kept. Whether the update's
    save runs after the Save or between the form's drawing and the Save, C ends with the places and marks of the twin
    house where nobody pressed Save (its ticks changed by hand before the update's save, if they were changed before
    it): the address keeps its leak alarms, the alert its places, its Test goes there; and the answer is the alert as
    stored, which the form is drawn again from."""
    made = {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}
    sam = "sam@example.com"
    configs = {TAG: {"on_arrive": True, "email": sam}, "a": {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}}
    change = {"on_depart": True} if ticked else {"on_arrive": False}
    twins = json.loads(json.dumps(configs))
    if when == "after the Save":
        twins[TAG].update(change)
    twin, twin_store = await _saved_house(monkeypatch, made, twins)
    await _settle(monkeypatch, twin)
    h, store = await _saved_house(monkeypatch, made, json.loads(json.dumps(configs)))
    page = await _page(h, TAG)
    assert page["_places_state"] == "waiting" and page["_places_now"]["alarms"]
    if when != "after the Save":
        await _settle(monkeypatch, h)
    answer, err = await _try_save(h, store, TAG, {**page, **change, "watch_rooms": ["Hall"], "recipients": []})
    assert err is None, err
    assert answer["config"] == await _page(h, TAG), "the answer is the alert as stored, as its form is drawn"
    if when == "after the Save":
        await _settle(monkeypatch, h)
    assert _places_of(store.data[TAG]) == _places_of(twin_store.data[TAG]) and store.data[TAG]["watch_rooms"] == ["Hall"]
    alarm = await _alarm_here(h)
    assert alarm == await _alarm_here(twin) and alarm[json.dumps(["smtp_home", {"target": sam}])], "sam@ keeps the leak alarms"
    h.calls.clear()
    twin.calls.clear()
    await _arrive(h, {**store.data[TAG], "on_arrive": True})
    await _arrive(twin, {**twin_store.data[TAG], "on_arrive": True})
    assert _sent(h) == _sent(twin), "the alert its places"
    result, err = await _test_of(h, TAG, page["_places_state"])
    if store.data[TAG]["recipients"]:
        assert err is None and result["automatic"] is False
        assert [[r["target"], r["address"]] for r in result["results"]] == store.data[TAG]["recipients"], "its Test goes there"
    else:
        assert err == "no_target", "saved to nobody by the update (nothing ticked then): its Test says pick"


async def test_n_2_a_made_up_page_state_only_ever_keeps_what_is_stored(monkeypatch):
    """`_places_state` is the page's claim. "waiting" with no rows keeps what is stored, and only that: an alert the
    owner gave a place keeps it (never nobody, never another place); one changed back to Auto-detect after the save
    stays with nobody, refused when ticked, its Test refused, its arrival telling nobody; a new one is the N-1 test.
    Any other claim is no claim. A member (Enhanced security off) gets exactly what an administrator gets."""
    for admin in (True, False):
        h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}, {
            "mine": AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", "")])})
        await _settle(monkeypatch, h)
        store.data["back"] = {"on_arrive": True, "notify_service": "", "email": ME, "recipients": [["notify.smtp_home", ""]],
                              "recipients_of": ["notify.smtp_home", ""]}   # set back to Auto-detect in 0.38.360 after the save
        assert AR.house_saved(h.hass) and not AR.pending(h.hass)
        mine = json.loads(json.dumps(store.data["mine"]))
        _a, err = await _try_save(h, store, "mine", {**await _page(h, "mine"), "watch_rooms": ["Hall"], "recipients": [],
                                                     "_places_state": "waiting"}, admin)
        assert err is None and _places_of(store.data["mine"]) == _places_of(mine) and store.data["mine"]["watch_rooms"] == ["Hall"]
        page = await _page(h, "back")
        assert page["_places_state"] == "nobody"
        for shown in ("waiting", "nobody"):
            _a, err = await _try_save(h, store, "back", {**page, "recipients": [], "_places_state": shown}, admin)
            assert err == "no_target", (admin, shown)
            _a, err = await _test_of(h, "back", shown)
            assert err == "no_target", (admin, shown)
        h.calls.clear()
        await _arrive(h, store.data["back"])
        assert h.calls == []
        _a, err = await _try_save(h, store, "mine", {**await _page(h, "mine"), "recipients": [], "_places_state": "Waiting"}, admin)
        assert err == "no_target" and _places_of(store.data["mine"]) == _places_of(mine), admin


async def test_n_2_a_form_drawn_with_rows_and_all_removed_means_nobody(monkeypatch):
    """The form showed rows (the alert saved at the update): removing them all is nobody: refused while something is
    ticked, and its Test too; unticked, written [] and its alarm share dropped (the owner changed its places)."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {TAG: {"on_arrive": True, "email": ME}})
    await _settle(monkeypatch, h)
    page = await _page(h, TAG)
    assert "_places_state" not in page and AR.recipients(store.data[TAG]) and store.data[TAG]["notice_places"]
    _a, err = await _try_save(h, store, TAG, {**page, "recipients": []})
    assert err == "no_target" and AR.recipients(store.data[TAG])
    _a, err = await _test_of(h, TAG)
    assert err == "no_target"
    _a, err = await _try_save(h, store, TAG, {**page, "on_arrive": False, "recipients": []})
    assert err is None and store.data[TAG]["recipients"] == [] and "notice_places" not in store.data[TAG]


async def test_b_2_no_form_is_drawn_from_a_non_answer_and_an_owners_alert_survives_the_start(monkeypatch):
    """While PadSpan's alerts are not loaded (a start), follow_alert_get refuses not_ready, as the save and the Test do:
    an empty answer was drawn as no alert, and a Save from that blank form wrote over the alert the owner gave his phone
    (its share of the leak alarm went to the stand-in). Through the whole start the alert keeps its phone."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}, {})
    await _settle(monkeypatch, h)
    await _owner_saves(h, store, TAG, {"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ""]]})
    mine = json.loads(json.dumps(store.data[TAG]))
    assert await _alarm_here(h) == Counter([json.dumps(["mobile_app_pixel", {}])])
    alerts = h.hass.data[DOMAIN].pop(DATA_ALERTS)                            # a start: not loaded yet
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    assert not conn.send_result.called and conn.send_error.call_args.args[1] == "not_ready"
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await ws_follow.ws_follow_alert_save(h.hass, conn, {"id": 2, "type": "padspan_ha/follow_alert_save", "addr": TAG,
                                                         "config": {"recipients": []}})   # a blank form's Save
    assert conn.send_error.call_args.args[1] == "not_ready"
    h.hass.data[DOMAIN][DATA_ALERTS] = alerts
    page = await _page(h, TAG)
    assert AR.recipients(page) == [("notify.mobile_app_pixel", "")], "the form is drawn from the alert as stored"
    await _owner_saves(h, store, TAG, {**page, "recipients": [list(p) for p in AR.recipients(page)]})
    assert _places_of(store.data[TAG]) == _places_of(mine)
    assert await _alarm_here(h) == Counter([json.dumps(["mobile_app_pixel", {}])]), "the phone keeps the leak alarm"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_b_2_a_page_whose_read_was_refused_draws_no_form_and_saves_nothing(run, form):
    got = run[form]["unread"]
    assert got["reading"] and got["buttons"] == [] and got["saved"] == 0, got
    assert "Reading your alerts. They show here once PadSpan has loaded them." in got["text"]


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_b_new_2_a_stored_value_that_is_not_an_alert_costs_no_form_and_manage_deletes_it(run, form):
    """follow_alert_get answers a stored value that is not an alert as it is: the page still draws, Follow draws a new
    alert's form for that device, and Manage lists it (drawn again too) with a Delete that deletes exactly it."""
    for value, got in run[form]["notAnAlert"].items():
        if form == "manage":
            assert got == {"listed": True, "deleted": ["odd"], "form": True}, (value, got)
        else:
            assert got == {"form": True, "saved": [[["notify.pushover", ""]]]}, (value, got)


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_c_m_one_field_of_the_wrong_type_costs_that_field_never_the_form(run, form):
    """An alert with one field of a type the forms do not read it as (a hand-edited file: rooms as one word, a list
    as a number): Follow and Manage still draw, Manage lists it, the field shows as its default (all rooms) and a room
    can be ticked, and Save sends the rest of the alert as it was, without the odd field (views/alert_recipients.js
    alertOf, the one place the forms read an alert's fields)."""
    for case, got in run[form]["oddField"].items():
        assert "error" not in got, (case, got)
        assert got["kept"] and not got["oddSent"], (case, got)
        if form != "follow-basic":
            assert got["rooms_sent"] == ["Den"], (case, got)
        if form == "manage":
            assert got["listed"], (case, got)


NOT_LOADED = ("PadSpan hasn't finished loading. Try again in a minute; if this keeps happening, restart Home Assistant and "
              "look for PadSpan in its log.")
LOAD_FAILED = "PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look for PadSpan in its log."


def test_b_2_the_panel_keeps_what_it_read_and_reads_again_until_an_answer(run):
    """panel.js _loadAlertConfigs, run on its own: a refusal leaves the configs as they were (none: still none, and one
    read again is set however often it is refused); an answer is kept and drawn; refused after an answer, kept."""
    got = run["panelRead"]["start"]
    assert got == {"config": None, "error": None, "timers": [5000], "oneTimer": True, "answered": {"x": {"on_arrive": True}},
                   "drawn": 1, "after": 0, "kept": True}, got


def test_b_new_2_the_panel_tells_a_read_that_keeps_failing_from_one_not_done_yet(run):
    """The read has three states, not two: not read yet (not_ready: read again every 5 s), read, and failing: the
    server's not_loaded (its start finished without the alerts) or any other error, at once. Failing keeps the server's
    own words, reads again every minute, and an answer then ends it. C-j: the panel keeps no clock on not_ready, which
    is still being read after half an hour: the server says when its load failed."""
    got = run["panelRead"]
    stuck = got["stuck"]
    assert stuck["reading"] and stuck["every5"] and stuck["timers"] == 1 and stuck["drawn"] == 0, stuck
    assert stuck["failed"] == {"error": {"code": "not_loaded", "why": LOAD_FAILED, "restart": True}, "nextIn": [60000],
                               "drawn": 1}, stuck
    assert stuck["stillFailing"] and stuck["healed"], stuck
    assert got["other"]["error"] == {"code": "home_assistant_error", "why": "The alerts file could not be read.", "restart": False} \
        and got["other"]["nextIn"] == [60000]
    assert got["other"]["empty"] == {"config": None, "failing": True}, "an answer with no configs is no read"
    assert got["other"]["thenLoading"] == {"error": None, "nextIn": [5000], "drawn": 1}, \
        "after another error, not_ready is a new start being read"


def test_c_i_no_answer_is_not_read_yet_and_read_again_soon(run):
    """A lost connection (a restart of Home Assistant, a dropped socket) says nothing about the alerts: the read stays
    "not read yet", in either shape home-assistant-js-websocket gives it, read again every 5 s for as long as it lasts,
    and the alerts are drawn once it is back. A minute's timer from a failing read is set anew to the short one."""
    lost = run["panelRead"]["lost"]
    for name in ("result", "number"):
        assert lost[name] == {"first": {"error": None, "nextIn": [5000]}, "still": {"error": None, "every5": True, "timers": 1},
                              "back": True, "drawn": 1}, (name, lost[name])
    assert lost["shortened"] == {"was": [60000], "now": [5000], "error": None}, lost["shortened"]


def test_c_b_the_read_again_never_replaces_configs_an_owner_is_editing(run):
    """Refused, then a refresh answers before the timer: the timer asks nothing and replaces nothing."""
    assert run["panelRead"]["editing"] == {"askedAgain": 0, "kept": [["notify.pixel", ""]], "drawn": 0}


def test_c_c_an_answer_counts_only_for_the_house_it_was_asked_of(run):
    """Sample mode -> Live (or the other way) while a read is out: its answer was the other house's, not kept; and the
    switch drops what was read with the house's other caches, so Live forms wait for Live's own answer."""
    got = run["panelRead"]
    assert got["otherHouse"] == {"config": None, "error": None}
    assert got["dropped"] == {"config": None, "error": None}


def test_c_k_a_form_belongs_to_the_house_it_was_drawn_for(run):
    """A change of house (Sample mode on or off, the sample house loaded) draws the views again at once from the new
    house's state, nothing read (so the alerts' Reading card, no form of the old house's left to write), and reads the
    new house's alerts, also when no refresh follows (another tab's choice) and when the change cut a read off. A
    Delete or Save answered after the change was made on the server: no error, and nothing of it goes into the new
    house's read."""
    got = run["panelRead"]["house"]
    # C-7: drawn at once with nothing read (the Reading card), and again when the answer comes: the last draw has it.
    assert got["noRefresh"] == {"atChange": {"asked": 0, "config": None}, "drawnWith": [None, {"x": {"on_arrive": True}}],
                                "asked": 1, "config": True, "lastDrawn": True}, got
    assert got["cutOff"] == {"asked": 2, "config": True, "timers": 0}, got
    assert got["change"] == {"threw": None, "kept": ["x", "y"], "saveAnswer": None, "savedAs": False}, got
    assert got["sameHouse"] == [], "in the same house, Delete takes the alert off the read as before"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_b_new_2_a_read_that_fails_says_the_servers_words_and_what_to_do(run, form):
    got = run[form]["failing"]
    for case in got.values():
        assert case["reading"] and case["failed"] and case["buttons"] == [] and case["saved"] == 0, case
        assert "They show here once" not in case["text"], "never a promise the failing read does not keep"
    # A load that failed at this start: the server's words say what to do (restart), and nothing promises a try again.
    assert got["notLoaded"]["lines"] == [f"Your alerts could not be read: {LOAD_FAILED}"]
    assert got["other"]["lines"] == ["Your alerts could not be read: Unknown error",
                                     "PadSpan tries again every minute. If this stays, restart Home Assistant and look for "
                                     "PadSpan in its log."]
    assert not run[form]["unread"]["failed"], "not read yet is not failing"


@pytest.mark.parametrize("before", [4, 5], ids=["the fifth alert", "the sixth alert"])
async def test_c_3_the_form_names_only_the_alarms_the_house_really_takes_from_it(monkeypatch, before):
    """The house's alarms read the places of the first five alerts whose places differ (follow_places). An alert
    saved at the update with no place, its address still given to the alarms (notice_places), says "Alarms go to ...
    through this alert" only while the alarms read it: as the fifth alert, yes; as the sixth, no. The same for a
    waiting alert's form before the house is saved (v0.38.374's loop reads five pairs)."""
    others = {f"o{i}": AR.with_recipients({"on_arrive": True}, [("", f"o{i}@example.com")]) for i in range(before)}
    d = {"email": ME, "recipients": [], "recipients_of": ["", ME], "picked_at_update": [], "notice_places": [["", ME]]}
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {**others, "d": d})
    await _settle(monkeypatch, h)
    read = ["", ME] in [list(p) for p in AR.notice_places(h.hass)]
    page = await _page(h, "d")
    assert read is (before < 5) and (page.get("_alarms_read", True) is read), (read, page)
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    _a, err = await _try_save(h, store, "d", {**page, "recipients": []})
    assert err is None and "_alarms_read" not in store.data["d"], "the form's word, never stored"
    waits = {f"o{i}": {"on_arrive": True, "notify_service": f"notify.x{i}"} for i in range(before)}
    h2, _store2 = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {**waits, "c": {"on_arrive": True, "email": ME}})
    now = (await _page(h2, "c"))["_places_now"]
    assert bool(now["alarms"]) is (before < 5), now


async def _read(h):
    """follow_alert_get's answer: its configs, or None when it did not answer."""
    conn = MagicMock()
    await ws_follow.ws_follow_alert_get(h.hass, conn, {"id": 1})
    return conn.send_result.call_args.args[1]["configs"] if conn.send_result.called else None


def _boom(*_a, **_k):
    raise RuntimeError("an odd Home Assistant state")


@pytest.mark.parametrize("saved", [False, True], ids=["house waiting", "house saved"])
async def test_b_new_2_one_alert_the_read_cannot_show_costs_only_its_own_words(monkeypatch, saved):
    """The read every alert form is drawn from never fails for one alert (the fifth re-check's B-new-2: one entry that
    is not an alert, or one form's word that could not be worked out, made follow_alert_get fail whole, and every form
    and Manage's Delete with it). A stored value that is not an alert is answered as it is, the others are whole, and
    Manage can still delete it; a word that cannot be worked out is left unsaid."""
    good = {"A": {"on_arrive": True, "email": ME},
            "B": AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", "")])}
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}}, good)
    if saved:
        await _settle(monkeypatch, h)
    real = AS.AlertStore.__new__(AS.AlertStore)          # the real store's delete, over the same alerts
    real.hass, real.store, real.data = h.hass, NS(async_save=AsyncMock()), store.data
    h.hass.data[DOMAIN][DATA_ALERTS] = real
    whole = await _read(h)
    assert set(whole) == {"A", "B"}
    for odd in (None, "x", 3, [], ["", ME]):
        real.data["odd"] = odd
        assert await _read(h) == {**whole, "odd": odd}, odd
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await ws_follow.ws_follow_alert_delete(h.hass, conn, {"id": 2, "addr": "odd"})
    assert conn.send_result.call_args.args[1]["deleted"] is True and await _read(h) == whole
    # From before the update, restored (its alarms share read through the old pick), and every pick raising.
    real.data["R"] = {"on_arrive": True, "email": "sam@example.com"}
    monkeypatch.setattr(AR, "todays_notice_pick", _boom)
    monkeypatch.setattr(AR, "todays_alert_pick", _boom)
    monkeypatch.setattr(AS, "follow_alert_targets", _boom)
    got = await _read(h)
    assert got is not None and set(got) == {"A", "B", "R"}, got
    for key, cfg in got.items():
        assert {k: v for k, v in cfg.items() if not k.startswith("_")} == real.data[key], "each alert as stored"
        assert "_places_now" not in cfg and not (cfg.get("notice_places") and cfg.get("_alarms_read", True)), \
            "the words it could not work out are left unsaid"


def test_n_1_one_function_decides_what_no_rows_means():
    """left_as_stored is the one judgment: the save, the writer and the Test ask it, and nothing else asks whether an
    alert is still waiting to decide a save (the third re-check's N-1: two judgments that disagreed)."""
    import inspect
    for fn in (ws_follow.ws_follow_alert_save, AR.with_recipients, ws_notify.ws_notify_test):
        src = inspect.getsource(fn)
        assert "left_as_stored(" in src, fn.__name__
    assert "_due(" not in inspect.getsource(ws_follow.ws_follow_alert_save)
    assert "_due(" not in inspect.getsource(AR.with_recipients)
    assert not hasattr(AR, "keeps_waiting")
    assert not AR.left_as_stored(None, {}, [], "waiting") and not AR.left_as_stored(None, None, [], "waiting"), "missing: new"


_FIELDS = ("notify_service", "email")


def _writes_a_field(node: ast.AST) -> bool:
    """x["notify_service"] = / del / x.update(notify_service=...) / x.update({"notify_service": ...}) / x.setdefault("email",
    ...) / x.pop("email"), and a dict made with "notify_service" in it."""
    key = lambda n: isinstance(n, ast.Constant) and n.value in _FIELDS    # noqa: E731
    if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Delete)):
        targets = node.targets if isinstance(node, (ast.Assign, ast.Delete)) else [node.target]
        subs = [s for t in targets for s in (t.elts if isinstance(t, ast.Tuple) else [t])]
        return any(isinstance(s, ast.Subscript) and key(s.slice) for s in subs)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("update", "setdefault", "pop", "__setitem__"):
        return (any(key(a) for a in node.args[:1]) or any(k.arg in _FIELDS for k in node.keywords)
                or any(isinstance(a, ast.Dict) and any(key(k) for k in a.keys) for a in node.args))
    if isinstance(node, ast.Dict):
        return any(isinstance(k, ast.Constant) and k.value == "notify_service" for k in node.keys)
    return False


def test_b3_only_the_owners_save_writes_an_alerts_old_fields():
    """Every writer of notify_service or email by name in the code: with_recipients alone (the owner's save, held
    above). And every writer of an alert record whole, each with why it writes no field of its own choosing: the
    owner's save (through with_recipients, or refused), a beacon's alert moved to its new address (the same alert,
    copied), and the restore of a backup, which writes the alerts the backup had (one from before the update then
    goes by 0.38.374's rule until it is saved: B-1); its generic store loop is held by its source, below. A factory
    reset writes the alerts whole, as nothing ({}: no alert, so no field). The store's own saves of the data it holds
    (the update's save, the padspan_id backfill, a room renamed) write no alert whole: they save the records in place,
    whose field writes the walk above sees."""
    found = set()
    for path in _PKG.glob("*.py"):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(map(_writes_a_field, ast.walk(fn))):
                found.add((path.stem, fn.name))
    assert found == {("alert_recipients", "with_recipients")}, sorted(found)
    savers = {(p.stem, fn.name) for p in _PKG.glob("*.py") for fn in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
              if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
              and any(isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "async_save_config" for n in ast.walk(fn))}
    # The owner's save, and a beacon's alert moved whole to its new address (shared_beacons: the same alert, unchanged).
    assert savers == {("ws_follow", "ws_follow_alert_save"), ("shared_beacons", "_move_alert")}, sorted(savers)
    # The restore: a store's data replaced whole by what the backup had (its generic loop over _DATA_KEY_MAP, the alerts
    # among them); its other whole writes are of named stores that are not the alerts.
    from custom_components.padspan_ha.const import ALERTS_STORE_KEY  # noqa: PLC0415
    from custom_components.padspan_ha.ws_common import _DATA_KEY_MAP  # noqa: PLC0415
    fn = next(n for n in ast.walk(ast.parse((_PKG / "ws_backup.py").read_text(encoding="utf-8")))
              if isinstance(n, ast.AsyncFunctionDef) and n.name == "ws_store_backup_restore")
    whole = {ast.unparse(t) for n in ast.walk(fn) if isinstance(n, ast.Assign)
             for t in n.targets if isinstance(t, ast.Attribute) and t.attr == "data"}
    assert _DATA_KEY_MAP[ALERTS_STORE_KEY] == DATA_ALERTS and "store_obj.data" in whole, whole
    assert {w for w in whole if "alert" in w.lower()} == set(), whole


async def test_b5_the_waits_name_the_integration_never_an_entrys_title(monkeypatch):
    _loader(monkeypatch, {"google_mail": True})
    h, _store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    h.hass.config_entries.async_entries = lambda domain=None: [NS(domain="google_mail", title="jordan@example.com",
                                                                  state=NS(value="setup_error"), disabled_by=None, source="user")]
    await _settle(monkeypatch, h)
    assert AR.waiting_for(h.hass) == [("integration", "Google Mail")]
    for admin, want in ((True, [["integration", "Google Mail"]]), (False, [["integration", ""]])):
        conn = MagicMock()
        conn.user = NS(is_admin=admin)
        await ws_notify.ws_notify_services_list(h.hass, conn, {"id": 1})
        got = conn.send_result.call_args.args[1]
        assert got["waiting"] == want and "jordan@example.com" not in json.dumps(got), admin


async def test_b5_a_phones_name_from_its_config_entry_goes_to_an_administrator_only(monkeypatch):
    """The forms show a target by the name Home Assistant shows: a notify entity's friendly name (in the states every
    user reads) to anyone, a phone's name from its Companion App config entry (which only an administrator sees in
    Home Assistant) to an administrator only."""
    h = house(monkeypatch, {"mobile_app_pixel": PHONE}, {"notify.home_alex": ("smtp", ALEX, "Alex's mail")},
              phones=[("pixel", "Pixel", True)])
    h.hass.config_entries.async_entries = lambda domain=None: (
        [NS(domain="mobile_app", data={"webhook_id": "wh_pixel", "device_name": "Pixel 7"})] if domain == "mobile_app" else [])
    _saved(h, {})
    phone = AR.target_labels(h.hass).get("notify.mobile_app_pixel")
    assert phone == "Pixel 7"
    for admin in (True, False):
        conn = MagicMock()
        conn.user = NS(is_admin=admin)
        await ws_notify.ws_notify_services_list(h.hass, conn, {"id": 1})
        labels = conn.send_result.call_args.args[1]["labels"]
        assert labels.get("notify.home_alex") == "Alex's mail" and (labels.get("notify.mobile_app_pixel") == phone) is admin, admin


async def test_b4_and_c7_settings_reads_where_alarms_go_with_the_settings_for_an_administrator_only(monkeypatch):
    """settings_get carries the box's view for an administrator (so the box asks nothing when drawn), never for anyone
    else; the owner's own case: a phone with an address beside it is shown as the phone alone (the phone ignores it)."""
    from custom_components.padspan_ha import ws_settings as WS
    h, _store = await _saved_house(monkeypatch, {"services": {"mobile_app_pixel": PHONE, "smtp_home": mail(ALEX)}},
                                   {TAG: {"on_arrive": False, "notify_service": "notify.mobile_app_pixel", "email": ME}})
    await _settle(monkeypatch, h)
    st = h.hass.data[DOMAIN][DATA_SETTINGS]
    st.async_free_basics_3d_once = AsyncMock()
    seen = {}
    for admin in (True, False):
        conn = MagicMock()
        conn.user = NS(is_admin=admin)
        await WS.ws_settings_get(h.hass, conn, {"id": 1})
        seen[admin] = conn.send_result.call_args.args[1]["settings"]
    assert "_notices" not in seen[False]
    assert seen[True]["_notices"]["follow"] == [["notify.mobile_app_pixel", ""]]
    assert "_notices" not in st.data, "never stored"


async def test_c4_the_stand_in_cannot_be_emptied_before_the_house_is_saved(monkeypatch):
    from custom_components.padspan_ha import ws_settings as WS
    h, _store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    st = h.hass.data[DOMAIN][DATA_SETTINGS]
    st.async_set = AsyncMock()
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await WS.ws_settings_set(h.hass, conn, {"id": 1, "type": "padspan_ha/settings_set", "notice_fallback": []})
    assert conn.send_error.call_args.args[1] == "remove_only" and h.settings["notice_fallback"] is None


async def test_c6_a_place_not_reached_is_logged_without_its_address(monkeypatch, caplog):
    """Logs get pasted into issues: an address nothing could mail is logged as "an address", for an alert and a notice."""
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}},
                                  {TAG: AR.with_recipients({"on_arrive": True}, [("", ME)])})
    await _settle(monkeypatch, h)
    h.settings["notice_targets"] = [["", ME]]
    caplog.set_level("WARNING")
    await _arrive(h, store.data[TAG])
    await NOTICES["leak"](h)
    assert caplog.text.count("not sent via an address") == 2 and ME not in caplog.text, caplog.text


def test_c9_every_sender_to_a_notify_target_is_one_of_these():
    """Walk the code for who calls the dispatcher (async_send_follow_notify) or a notify service itself: the chosen-target
    sender, v0.38.374's copy, and the senders that send to the one target their own setting names (a guest's stay,
    Yesterday at home, Tell a person; the Companion App's BLE command, which is a command). A new sender that picks its
    own target fails here until it is looked at and listed."""
    found = set()
    for path in _PKG.glob("*.py"):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for n in ast.walk(fn):
                    if not isinstance(n, ast.Call):
                        continue
                    name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
                    notify_call = name == "async_call" and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "notify"
                    if (name == "async_send_follow_notify" and fn.name != name) or notify_call:
                        found.add((path.stem, fn.name))
    assert found == {("alert_rule_374", "_send"), ("guest_tags", "_async_notify"), ("presence_coordinator", "async_send_to"),
                     ("presence_coordinator", "async_send_yesterday_home"), ("tell", "_async_phone"),
                     ("presence_coordinator", "_async_notify_call"), ("presence_coordinator", "_async_phone_or_entity"),
                     ("presence_coordinator", "async_send_follow_notify"), ("ws_companion", "ws_companion_follow")}, sorted(found)


def test_the_report_counts_houses_waiting_by_a_word_only():
    from custom_components.padspan_ha import telemetry as T
    src = (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")
    assert all(f'"{w}"' in src for w in AR.WAIT_WORDS) and "alerts_waiting_section" in src
    assert 'alerts_waiting: "' in (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    payload = {"install_id": "", "env": {"alerts_waiting": "integration"}}
    T.assert_shareable({k: v for k, v in payload.items() if k in T._TOP_KEYS})


async def test_the_report_counts_how_the_update_saved_the_alerts_numbers_only(monkeypatch):
    """env.alert_counts (alert_recipients.report_counts) over a few houses: not loaded, nothing (not zeros); a saved
    house with no alert, nothing; a house waiting; saved with places (one with an address nothing could mail); saved
    to nobody; the owner's picks. Every value a small integer or a yes/no, and the report passes its privacy check."""
    from custom_components.padspan_ha import telemetry as T
    zero = dict.fromkeys(("update_placed", "update_none", "update_unused", "owner", "owner_none", "waiting", "unseen",
                          "chosen_before", "set_back"), 0)
    kinds = ("update_placed", "update_none", "owner", "owner_none", "waiting", "chosen_before", "set_back")

    def counts(hass):
        got = AR.report_counts(hass)
        assert sum(got[k] for k in kinds) == got["total"], ("the kinds add up to the alerts", got)
        return got
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}},
                                  {TAG: {"on_arrive": True, "email": ME}, "a": {"on_arrive": True, "notify_service": "notify.pushover"}})
    alerts = h.hass.data[DOMAIN].pop(DATA_ALERTS)
    assert AR.report_counts(h.hass) is None, "alerts not loaded: not known"
    h.hass.data[DOMAIN][DATA_ALERTS] = alerts
    assert counts(h.hass) == {**zero, "total": 2, "waiting": 1, "unseen": 1, "chosen_before": 1, "house_saved": False}
    await _settle(monkeypatch, h)
    assert store.data[TAG]["address_not_used"] == ME, "nothing here mails it"
    assert counts(h.hass) == {**zero, "total": 2, "update_placed": 1, "update_unused": 1, "chosen_before": 1, "house_saved": True}
    await _owner_saves(h, store, "a", {**store.data["a"], "recipients": [["notify.pushover", ""]]})
    await _owner_saves(h, store, "new", {"recipients": []})
    assert counts(h.hass) == {**zero, "total": 3, "update_placed": 1, "update_unused": 1, "owner": 1, "owner_none": 1,
                              "house_saved": True}
    store.data["r"] = {"on_arrive": True}                                  # from before the update, restored
    store.data["back"] = {"on_arrive": True, "notify_service": "", "email": "", "recipients": [["notify.pushover", ""]],
                          "recipients_of": ["notify.pushover", ""]}        # set back to Auto-detect in 0.38.360
    got = counts(h.hass)
    assert got["unseen"] == got["waiting"] == got["set_back"] == 1 and got["total"] == 5
    # Saved here, then given another target by an older PadSpan: a target chosen outside this version's form, as the
    # report's words say (C-f), beside the one chosen before the update.
    store.data["older"] = {"on_arrive": True, "notify_service": "notify.other", "email": "", "recipients": [["notify.pushover", ""]],
                           "recipients_of": ["notify.pushover", ""]}
    assert counts(h.hass)["chosen_before"] == 1 and AR.send_way(h.hass, store.data["older"]) == "places"
    nobody, nstore = await _saved_house(monkeypatch, {}, {TAG: {"on_arrive": True}})
    await _settle(monkeypatch, nobody)
    got = counts(nobody.hass)
    assert got == {**zero, "total": 1, "update_none": 1, "house_saved": True}, "a house with no notify target: nobody"
    nstore.data.clear()
    assert AR.report_counts(nobody.hass) is None, "saved, no Follow alert: nothing to say"
    assert all(type(v) is bool if k == "house_saved" else type(v) is int and 0 <= v < 10_000 for k, v in got.items())
    T.assert_shareable({"install_id": "", "env": {"alert_counts": got}})


@pytest.mark.parametrize("mails", [True, False], ids=["the house mails it", "nothing here mails it"])
@pytest.mark.parametrize("ticked", [False, True], ids=["nothing ticked", "leaves ticked"])
async def test_b_1_an_address_is_not_used_only_when_nothing_here_could_mail_it(monkeypatch, mails, ticked):
    """address_not_used means one thing: typed with Auto-detect, and nothing the house has could mail it at the update,
    whatever is ticked (an alert with nothing ticked sends nothing, but its address may get the alarms). The report's
    update_unused counts only that. It stays true of the address while the owner's rows do not tell it (he gives it the
    phone), and goes once one does (he set up mail and put the address on a row)."""
    services = {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE} if mails else {"mobile_app_pixel": PHONE}
    h, store = await _saved_house(monkeypatch, {"services": services}, {TAG: {"email": ME, **({"on_depart": True} if ticked else {})}})
    await _settle(monkeypatch, h)
    d = store.data[TAG]
    assert AR.can_mail(h.hass, ME) is mails
    assert ("address_not_used" in d) is (not mails), d
    assert AR.report_counts(h.hass)["update_unused"] == (0 if mails else 1)
    if mails:
        assert ["", ME] in d["notice_places"], "its address gets the alarms: never said to be unused"
    phone = await _owner_saves(h, store, TAG, {**await _page(h, TAG), "recipients": [["notify.mobile_app_pixel", ""]]})
    assert ("address_not_used" in phone) is (not mails), "still true of the address: no row tells it"
    # Mail set up since (a house that mails it), the owner puts the address on a row: the mark goes.
    h2, store2 = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {TAG: json.loads(json.dumps(d))})
    await _settle(monkeypatch, h2)
    row = await _owner_saves(h2, store2, TAG, {**await _page(h2, TAG), "recipients": [["", ME]]})
    assert "address_not_used" not in row and AR.report_counts(h2.hass)["update_unused"] == 0


@pytest.mark.parametrize("typed", ["not an address", f"{ME}, {ALEX}", f"{ME} {ALEX}", TYPO, ME],
                         ids=["a word", "two with a comma", "two with a space", "an address nothing mails", "an address"])
async def test_c_e_the_form_gives_the_true_reason_an_address_was_never_told(monkeypatch, typed):
    """Text in the old email field that is not one email address was never mailed, whatever the house had: the form's
    reason is "not one email address", by the rule every send uses (presence_coordinator._typed_address), never
    "nothing could mail it", which is the reason only for one address. Never stored."""
    h, store = await _saved_house(monkeypatch, {"services": {"mobile_app_pixel": PHONE}}, {TAG: {"email": typed, "on_depart": True}})
    await _settle(monkeypatch, h)
    assert store.data[TAG].get("address_not_used") == typed
    page = await _page(h, TAG)
    assert page["_unused_one_address"] == (typed if typed in (TYPO, ME) else ""), page
    _a, err = await _try_save(h, store, TAG, {**page, "recipients": [["notify.mobile_app_pixel", ""]]})
    assert err is None and "_unused_one_address" not in store.data[TAG], "the form's word, never stored"


async def test_the_report_counts_which_way_each_alert_went(monkeypatch):
    """telemetry.ALERT_SENT_EVENTS: an alert sent by the old rule while it waits, to its saved places, or to nobody;
    the summary sums the counts and the events, and the Install Base names every key."""
    import importlib.util
    from custom_components.padspan_ha import telemetry as T
    assert T.ALERT_SENT_EVENTS == {"alert_sent:old_rule", "alert_sent:places", "alert_sent:nobody"}
    assert all(T.event_allowed(e) for e in T.ALERT_SENT_EVENTS) and not T.event_allowed("alert_sent:notify.pushover")
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    await _arrive(h, store.data[TAG])
    await _settle(monkeypatch, h)
    await _arrive(h, store.data[TAG])
    await _arrive(h, AR.with_recipients({"on_arrive": True}, []))
    assert [e for e in h.counted if e.startswith("alert_sent:")] == ["alert_sent:old_rule", "alert_sent:places", "alert_sent:nobody"]
    # A Send Test is not an alert: counted on neither side (a waiting alert's goes the old rule's way, a saved one's to
    # its places).
    h.counted.clear()
    _r, err = await _test_of(h, TAG)
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 3, "recipients": [["notify.pushover", ""]], "addr": TAG})
    assert not [e for e in h.counted if e.startswith("alert_sent:")], h.counted
    # Counted after the send, and a count that fails never costs the alert (the re-check's s6b).
    h.calls.clear()

    def _fails(_h, word, n=1):
        if word.startswith("alert_sent:"):
            raise RuntimeError("no report")
        return True
    monkeypatch.setattr(T, "bump", _fails)
    await _arrive(h, store.data[TAG])
    assert _sent(h) == [("pushover", {})], "sent, then counted: the count can't cost it"
    # Every count of the alert failing (the two older ones too), and the way it goes unreadable before the send:
    # still sent, nothing raised (C-h).
    h.calls.clear()

    def _alert_counts_fail(_h, word, n=1):
        if word.startswith(("follow_alert_", "alert_sent:")):
            raise RuntimeError("no report")
        return True
    monkeypatch.setattr(T, "bump", _alert_counts_fail)
    monkeypatch.setattr(AR, "send_way", _boom)
    await _arrive(h, store.data[TAG])
    assert _sent(h) == [("pushover", {})], "no count, of any kind, can cost an alert"
    spec = importlib.util.spec_from_file_location("telemetry_summary", _ROOT / "server" / "telemetry_summary.py")
    summ = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summ)
    lines = summ.alert_counts_section(
        {"a": {"env": {"alert_counts": {"total": 3, "update_placed": 2, "owner": 1, "house_saved": True}}},
         "b": {"env": {"alert_counts": {"total": 1, "waiting": 1, "house_saved": False}}}, "c": {"env": {}}},
        [{"install_id": "a", "usage": {"alert_sent:places": 4}}, {"install_id": "b", "usage": {"alert_sent:old_rule": 2}}])
    assert lines[0] == "How the update saved the alerts: 2 installs report it, 1 saved, 1 not yet"
    assert any(ln.split()[:2] == ["Follow", "alerts"] and ln.split()[2:4] == ["4", "2"] for ln in lines), lines
    assert any("to their saved places" in ln and ln.split()[-3:-1] == ["4", "1"] for ln in lines), lines
    assert "alert_counts_section(latest, reports)" in (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    assert "alert_counts: " in ib and all(f'"{e}":' in ib for e in T.ALERT_SENT_EVENTS)


# The reviewer's B-2 to B-4 of the week's review (the addresses and the names).

async def test_b2_an_address_typed_is_one_more_place_never_instead(monkeypatch):
    """The house's SMTP service mails Jordan and Alex; Jordan's address was typed with Auto-detect. Since 0.38.358 the
    alert went to Jordan alone. At the update that is saved as it is, as the address, and shown. After it, an address is
    a row of its own: the service's own list keeps the alert beside it."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ME, ALEX)}}, {TAG: {"on_arrive": True, "email": ME}})
    await BEFORE.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived")
    before = _sent(h)
    assert before == [("smtp_home", TO)], "B-2 as the reviewer ran it: Alex is left out"
    await _settle(monkeypatch, h)
    cfg = store.data[TAG]
    assert AR.recipients(cfg) == [("", ME)] and cfg["picked_at_update"] == [["", ME]]
    h.calls.clear()
    await _arrive(h, cfg)
    assert _sent(h) == before, "the update changed nobody"
    h.calls.clear()
    await _arrive(h, AR.with_recipients(dict(cfg), [("notify.smtp_home", ""), ("", ME)]))
    assert _sent(h) == [("smtp_home", {}), ("smtp_home", TO)]


async def test_b3_an_address_typed_long_ago_is_shown_as_a_place(monkeypatch):
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ME), "mobile_app_pixel": PHONE}}, {TAG: {"on_arrive": True, "email": TYPO}})
    await BEFORE.async_send_follow_alert(h.hass, "", TYPO, "PadSpan", "x")
    assert _sent(h) == [("smtp_home", {"target": TYPO}), ("smtp_home", {})]
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("", TYPO), ("notify.smtp_home", "")]


@pytest.mark.parametrize("named", ["mail_to_telegram", "family_email", "smtp_relay"])
async def test_b4_a_name_never_chooses_anyone_after_the_update(monkeypatch, named):
    h, store = await _saved_house(monkeypatch, {"services": {"pushover": OTHER}}, {TAG: {"on_arrive": True}})
    await _settle(monkeypatch, h)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and h.settings["notice_fallback"] == [["notify.pushover", ""]]
    h.registry[named] = h.registry["pushover"]
    assert BEFORE._old_pick(h.hass) == named, "the code before the update would have gone there from now on"
    await _arrive(h, store.data[TAG])
    await NOTICES["leak"](h)
    assert _sent(h) == [("pushover", {}), ("pushover", {})]


# ── the update over made-up houses: nobody new told, nobody left out ────────
# Who really gets each call, as each integration does it; the copied senders of v0.38.374 on the SETTLED house before,
# today's after. The house is saved while it is still settling (targets that load late, entities down, an integration
# retrying), and must come out as the settled house says.

MADE = {"smtp_home": mail(ME), "smtp_office": mail("office@example.com", "root@[10.0.0.5]"), "email": mail(ALEX, "sam@example.com"),
        "letters": mail("nan@example.com"), "jordan_example_com": ("google_mail", None), "mailgun": ("mailgun", None),
        "sendgrid_mail": ("sendgrid", None), "pushover": OTHER, "telegram": ("telegram", None), "mail_to_telegram": ("telegram", None),
        "signal": SIGNAL, "mobile_app_pixel": PHONE,
        "email_everyone": ("group", ["smtp_home", "telegram", "mobile_app_pixel"]), "mobile_app_family": ("group", ["signal", "mobile_app_pixel"]),
        "mobile_app_mail": ("group", ["email", "signal"]), "outer": ("group", ["mobile_app_family", "letters"]),
        "family": ("group", [{"action": "smtp_home", "data": {"target": [ALEX]}}, "pushover"])}
PIXEL = {"notify.pixel": ("mobile_app", None, "Pixel")}
ENTITIES = {**E_ME, **E_ALEX, **PIXEL, "notify.ntfy_hall": ("ntfy", None, "Hall"), "notify.family_mail": ("group", None, "Family mail")}
TYPED = [ME, ME, ALEX, TYPO, "not an address", " Jordan@Example.com ", f"{ME}, {ALEX}", "o'brien@example.com"]


def _reached(made, svc, data, top=True):
    """Who really gets a call, as each integration does it."""
    if svc == "send_message":
        e = data["entity_id"]
        return Counter() if e in made["down"] else Counter([ENTITIES[e][1] or {"notify.pixel": "pixel"}.get(e, e)])
    platform, has = MADE[svc]
    if platform == "group":
        return sum((_reached(made, m if isinstance(m, str) else m["action"], data if isinstance(m, str) else {**data, **m["data"]}, False)
                    for m in has), Counter())
    told = data.get("target")
    told = told[0] if isinstance(told, list) else told
    if platform == "signal_messenger" and data.get("data"):   # refuses the whole message for a key it doesn't know
        return Counter()
    if platform == "smtp":
        return Counter([told.strip().lower()] if told else has)
    if platform == "google_mail":
        return Counter([told.strip().lower()] if told else [])
    return Counter() if platform == "telegram" and told else Counter(["pixel" if platform == "mobile_app" else svc])


def _people(made, h):
    return set(sum((_reached(made, s, {**d, **({"data": 1} if c[2].get("data") else {})}) for (s, d), c in zip(_sent(h), h.calls)),
                   Counter()))


def _made_up(rng):
    names = rng.sample(list(MADE), rng.choice([0, 1, 1, 2, 3, 4]))
    for name in names:                                        # a group's members, and theirs
        names += [m if isinstance(m, str) else m["action"] for m in (MADE[name][1] if MADE[name][0] == "group" else [])
                  if (m if isinstance(m, str) else m["action"]) not in names]
    ents = rng.sample(list(ENTITIES), rng.choice([0, 0, 1, 2, 3]))
    pick = [f"notify.{s}" for s in names] + ents + ["notify.gone", "", "", ""]
    configs = {}
    for i in range(rng.choice([0, 1, 1, 2, 3, 4])):
        target = rng.choice(pick)
        email = rng.choice(TYPED) if rng.random() < .5 else ""
        events = rng.choice([{"on_arrive": True}, {"on_room_change": True}, {"on_room_change": True, "on_depart": True},
                             {"on_arrive": True, "on_room_change": True}])
        configs[f"k{i}"] = {"notify_service": target, "email": email.strip(), **events}
    return dict(services={s: MADE[s] for s in names}, entities={e: ENTITIES[e] for e in ents},
                down=tuple(e for e in ents if rng.random() < .2), configs=configs,
                late=[s for s in names if rng.random() < .25], away=[e for e in ents if rng.random() < .3])


def _house_of(monkeypatch, made, configs):
    h = house(monkeypatch, made["services"], made["entities"], made["down"], phones=[("pixel", "Pixel", True)])
    _entries(h)
    store = _saved(h, configs, None)
    h.hass.data[DOMAIN][DATA_SETTINGS].store = NS(async_save=AsyncMock())
    return h, store


async def _alert_before(h, cfg, event):
    """v0.38.374's coordinator: a room change with neither an address nor a target was never sent; else its sender."""
    ns, email = cfg.get("notify_service") or "", (cfg.get("email") or "").strip()
    if not cfg.get(event) or (event == "on_room_change" and not email and not ns):
        return
    try:
        await BEFORE.async_send_follow_alert(h.hass, ns, email, "PadSpan", "Keys moved")
    except PC.FollowNotifyNotSent:
        pass


async def _alert_after(h, cfg, event):
    """Today's coordinator: the same gate on the alert's own fields, then its sender."""
    ns, email = cfg.get("notify_service") or "", (cfg.get("email") or "").strip()
    if not cfg.get(event) or (event == "on_room_change" and not email and not ns):
        return
    await AR.async_send_alert(h.hass, cfg, "PadSpan", "Keys moved")


async def _before_all(h, made):
    out = {}
    for key, cfg in made["configs"].items():
        for event in ("on_arrive", "on_room_change", "on_depart"):
            h.calls.clear()
            await _alert_before(h, cfg, event)
            out[key, event] = _people(made, h)
    for kind in ("alarm", "vacation"):
        h.calls.clear()
        targets = AS.follow_alert_targets(h.hass)
        await BEFORE.async_send_follow_notice(h.hass, targets or ([] if kind == "vacation" else [("", "")]), "t", "m", "x", notification_id="x")
        out[kind] = _people(made, h)
    return out


async def _after_all(h, made, store):
    out = {}
    for key, cfg in store.data.items():
        for event in ("on_arrive", "on_room_change", "on_depart"):
            h.calls.clear()
            await _alert_after(h, cfg, event)
            out[key, event] = _people(made, h)
    for kind, send in (("alarm", NOTICES["leak"]), ("vacation", NOTICES["vacation"])):
        h.calls.clear()
        await send(h)
        out[kind] = _people(made, h)
    return out


async def test_at_the_update_nobody_new_is_told_and_nobody_stops_being_told(monkeypatch):
    rng, odd = random.Random(20261225), Counter()
    for _n in range(700):
        made = _made_up(rng)
        h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        late = {s: h.registry.pop(s) for s in made["late"]}
        h.registry.update(late)                       # the settled house: services that load late are listed last
        settled = await _before_all(h, made)
        # The update's start: some services still loading (their integration retrying), some entities not up yet.
        late = {s: h.registry.pop(s) for s in made["late"]}
        for e in made["away"]:
            h.hass.states.get(e).state = "unavailable"
        if late:
            _entries(h, "late")
        await _settle(monkeypatch, h)
        if late or any(ENTITIES[e][0] == "smtp" for e in made["away"]):
            # Not settled: everything goes as v0.38.374 sent it at that moment.
            assert AR.pending(h.hass), made
            assert await _after_all(h, made, store) == await _before_all(h, made), made
        h.registry.update(late)
        _entries(h)
        for e in made["away"]:
            h.hass.states.get(e).state = "unavailable" if e in made["down"] else "unknown"
        await _settle(monkeypatch, h)
        stuck = any(ENTITIES[e][0] == "smtp" for e in made["down"])
        if not stuck:
            assert not AR.pending(h.hass), made
        assert await _after_all(h, made, store) == settled, (made, {k: c.get("recipients") for k, c in store.data.items()})
        odd.update(k for k, has in {
            "an address and the old pick": any(len(AR.recipients(c)) > 1 for c in store.data.values()),
            "an address it never told": any(c.get("address_not_used") for c in store.data.values()),
            "the notices took the pick for an address": any(len(c.get("notice_places") or []) > len(AR.recipients(c))
                                                            for c in store.data.values()),
            "a target loading late": bool(late), "an entity away at the update": bool(made["away"]),
            "two Follow alerts": len(made["configs"]) >= 2, "a group": any(MADE[s][0] == "group" for s in made["services"]),
            "chosen already": any(c["notify_service"] for c in made["configs"].values()),
            "nobody to pick": not PC._suggested_targets(h.hass, True),
            "a mailbox down for good: still the old rule": stuck,
            "nothing saved in Follow": not made["configs"]}.items() if has)
    assert len(odd) == 11 and min(odd.values()) >= 10, odd


async def test_after_the_update_a_target_added_renamed_or_removed_changes_nobodys(monkeypatch):
    rng = random.Random(1225)
    for _n in range(300):
        made = _made_up(rng)
        h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        await _settle(monkeypatch, h)
        if AR.pending(h.hass):
            continue                          # an SMTP mailbox down for good: still v0.38.374's rule, as the test above holds
        chosen = {k: AR.recipients(c) for k, c in store.data.items()}
        notices = (AR.notice_places(h.hass, "alarm"), AR.notice_places(h.hass, "vacation"))
        named = {t.removeprefix("notify.") for pairs in [*chosen.values(), *notices] for t, _a in pairs}
        unrelated = [s for s in list(h.registry) if s not in named and s != "send_message"]
        h.registry["aaa_mail_new"] = h.registry["send_message"]                  # added, mail in its name: the old first pick
        if unrelated:
            h.registry[unrelated[0] + "_renamed"] = h.registry.pop(unrelated[0])  # renamed
        if len(unrelated) > 1:
            del h.registry[unrelated[1]]                                          # removed
        await _settle(monkeypatch, h)
        assert {k: AR.recipients(c) for k, c in store.data.items()} == chosen
        assert (AR.notice_places(h.hass, "alarm"), AR.notice_places(h.hass, "vacation")) == notices


# ── an older PadSpan after a downgrade ──────────────────────────────────────

async def test_a_downgrade_reads_the_fields_as_they_were(monkeypatch):
    """0.38.360 knows notify_service and email only, and they are never rewritten by the update: its own Auto-detect
    sends to the same while the house is the same. An older PadSpan that changes the fields is believed over the list."""
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "pushover": OTHER}},
                                  {"one": {"on_arrive": True}, "two": {"on_arrive": True, "email": ME}})
    await _settle(monkeypatch, h)
    two = store.data["two"]
    assert (two.get("notify_service", ""), two["email"]) == ("", ME) and len(AR.recipients(two)) == 2
    await BEFORE.async_send_follow_alert(h.hass, "", ME, "PadSpan", "x")
    old = _sent(h)
    h.calls.clear()
    await PC.async_send_follow_alert(h.hass, AR.recipients(two), "PadSpan", "x")
    assert sorted(map(str, old)) == sorted(map(str, _sent(h)))
    two["notify_service"] = "notify.pushover"                         # changed in 0.38.360's form
    assert AR.recipients(two) == [("notify.pushover", ME)]


# ── new alerts must pick; an old one is never blocked ───────────────────────

async def _save_alert(h, config, monkeypatch, stored=None):
    saved = dict(stored or {})

    async def _keep(addr, cfg, padspan_id=None):
        saved[addr] = cfg
    h.hass.data[DOMAIN][DATA_ALERTS] = NS(async_save_config=_keep, get_config=lambda a: (stored or {}).get(a))
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await ws_follow.ws_follow_alert_save(h.hass, conn, {"id": 1, "type": "padspan_ha/follow_alert_save", "addr": TAG, "config": config})
    return conn, saved.get(TAG) if saved.get(TAG) is not (stored or {}).get(TAG) else None


@pytest.mark.parametrize("config,code", [
    ({"on_arrive": True, "recipients": []}, "no_target"),
    ({"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ME]]}, "no_address_here"),
    ({"on_arrive": True, "recipients": [["", "not an address"]]}, "invalid_address"),
    ({"on_arrive": True, "recipients": [["script.open_garage", ""]]}, "not_allowed"),
    ({"on_arrive": True, "notify_service": "", "email": ME}, "old_page"),           # a page from before, on Auto-detect
])
async def test_an_alert_with_nobody_to_tell_or_a_new_place_that_cannot_work_is_refused_in_plain_words(monkeypatch, config, code):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    conn, saved = await _save_alert(h, config, monkeypatch)
    assert saved is None and conn.send_error.call_args.args[1] == code
    if code == "no_target":
        assert conn.send_error.call_args.kwargs["message"] == ("Pick where to send this alert. Nobody gets it until you do. "
                                                               "Auto-detect would pick notify.smtp_home now.")
    if code == "old_page":
        assert conn.send_error.call_args.args[2] == AR.OLD_PAGE


async def test_with_nothing_to_suggest_the_refusal_is_one_plain_sentence(monkeypatch):
    h = house(monkeypatch, {})
    conn, _saved = await _save_alert(h, {"on_arrive": True, "recipients": []}, monkeypatch)
    assert conn.send_error.call_args.args[1:] == ("no_target", AR.NOBODY)


async def test_b6_an_alert_saved_before_is_never_blocked_and_a_group_can_take_an_address(monkeypatch):
    """Saved before the update as a group with a typed address (the group hands it to its SMTP member): ticking
    "leaves" saves it as it is. A phone with an address saved before too. A new address on a group with a mail service
    in it is allowed; on a phone it is refused, saying what to do."""
    h = house(monkeypatch, {"family": ("group", ["smtp_home", "mobile_app_pixel"]), "smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    for old in ({"notify_service": "notify.family", "email": ME}, {"notify_service": "notify.mobile_app_pixel", "email": ME}):
        stored = {TAG: {"on_arrive": True, **old}}
        conn, saved = await _save_alert(h, {"on_arrive": True, "on_depart": True, "recipients": [[old["notify_service"], ME]]},
                                        monkeypatch, stored)
        assert conn.send_result.called and AR.recipients(saved) == [(old["notify_service"], ME)], old
    conn, saved = await _save_alert(h, {"on_arrive": True, "recipients": [["notify.family", ALEX]]}, monkeypatch)
    assert conn.send_result.called
    conn, saved = await _save_alert(h, {"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ALEX]]}, monkeypatch)
    assert "Put alex@example.com on a row of its own" in conn.send_error.call_args.kwargs["message"]


async def test_a_saved_alert_keeps_its_places_and_the_first_for_an_older_padspan(monkeypatch):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    conn, saved = await _save_alert(h, {"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ""], ["", f" {ME} "]]}, monkeypatch)
    assert conn.send_result.called and saved["recipients"] == [["notify.mobile_app_pixel", ""], ["", ME]]
    assert (saved["notify_service"], saved["email"]) == ("notify.mobile_app_pixel", "")
    conn, saved = await _save_alert(h, {"recipients": []}, monkeypatch)
    # A new alert with nothing ticked and no rows: saved to nobody, with the mark, so it is never one from before the
    # update waiting for the old pick (N-1); recipients() alone is [] for a waiting alert too.
    assert conn.send_result.called and saved["recipients"] == [] and AR.decided(saved) and not AR.waiting(saved)
    # R-6: a page from before, with a target too, is asked to reload: it would put one target over a list of places.
    conn, saved = await _save_alert(h, {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}, monkeypatch,
                                    {TAG: AR.with_recipients({}, [("notify.mobile_app_pixel", ""), ("", ME)])})
    assert saved is None and conn.send_error.call_args.args[1:] == ("old_page", AR.OLD_PAGE)


# ── the Test tells exactly the places shown ─────────────────────────────────

async def test_a_test_that_passes_is_an_alert_that_arrives_to_exactly_those(monkeypatch):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE, "pushover": OTHER}, E_ME, down=("notify.home_jordan",))
    rows = [["notify.mobile_app_pixel", ""], ["", ME], ["notify.home_jordan", ""], ["notify.gone", ""]]
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": rows})
    tested = _sent(h)
    assert tested == [("mobile_app_pixel", {}), ("smtp_home", TO)], "pushover, chosen by nobody, never"
    assert [(r["target"], r["sent"], r["code"]) for r in conn.send_result.call_args.args[1]["results"]] == [
        ("notify.mobile_app_pixel", True, ""), ("", True, ""), ("notify.home_jordan", False, "unavailable"),
        ("notify.gone", False, "not_found")]
    h.calls.clear()
    await _arrive(h, AR.with_recipients({"on_arrive": True}, [tuple(r) for r in rows]))
    assert _sent(h) == tested


# ── no send path calls the old pick once the house is saved ─────────────────

_PICKERS = {"_suggested_targets", "_auto_targets", "address_targets", "_address_targets", "_told_by", "is_mail",
            "follow_alert_targets", "todays_alert_pick", "todays_notice_pick"}
_MAY = {("alert_recipients", f) for f in ("todays_alert_pick", "todays_notice_pick", "suggestion", "work_out", "can_mail",
                                          "async_send_notice", "notices_view", "distinct", "_from_follow",
                                          "_without_pick", "places_now", "alarms_read")} | {   # _without_pick: the service that
    # mails an address now, as async_send_to; places_now: what the update's save would write for a waiting alert, shown in
    # its form; alarms_read: whether v0.38.374's loop reads an alert's fields, for a form's line, never a send
    ("presence_coordinator", f) for f in ("_suggested_targets", "address_targets", "_address_targets", "_told_by", "async_send_to")} | {
    ("alert_rule_374", f) for f in ("_send_auto", "async_send_follow_alert", "async_send_follow_notice", "_old_pick")} | {
    ("alert_link", "is_mail")}


def test_the_old_pick_is_called_only_where_it_may_be():
    """Walk the code: the old pick and its address rules are called to save the house (work_out), to suggest, to choose
    which mail service mails an address (async_send_to, can_mail), to leave out who was told already (distinct), and by
    v0.38.374's own senders (alert_rule_374), which only async_send_alert and async_send_notice call, each behind
    house_saved."""
    found, rule = set(), set()
    for path in _PKG.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(fn):
                    if not isinstance(node, ast.Call):
                        continue
                    name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                    if name in _PICKERS and fn.name != name:
                        found.add((path.stem, fn.name))
                    if getattr(getattr(node.func, "value", None), "id", None) == "alert_rule_374":
                        rule.add((path.stem, fn.name))
    assert found <= _MAY, sorted(found - _MAY)
    assert rule == {("alert_recipients", "async_send_alert"), ("alert_recipients", "async_send_notice")}, rule
    src = (_PKG / "alert_recipients.py").read_text(encoding="utf-8")
    for fn in ("async_send_alert", "async_send_notice"):
        body = src[src.index(f"def {fn}("):]
        body = body[:body.index("\ndef ") if "\ndef " in body else len(body)]
        assert body.index("house_saved(hass)") < body.index("alert_rule_374"), fn


@pytest.mark.parametrize("kind", NOTICES)
async def test_once_saved_every_send_works_with_the_old_pick_gone(monkeypatch, kind):
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}},
                                  {TAG: {"on_arrive": True, "email": ME}, "b": {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}})
    await _settle(monkeypatch, h)
    from custom_components.padspan_ha import alert_rule_374
    for name in ("todays_alert_pick", "todays_notice_pick", "suggestion"):
        monkeypatch.setattr(AR, name, MagicMock(side_effect=AssertionError("picked at a send")))
    for name in ("async_send_follow_alert", "async_send_follow_notice", "_send_auto"):
        monkeypatch.setattr(alert_rule_374, name, MagicMock(side_effect=AssertionError("v0.38.374's sender after the save")))
    await NOTICES[kind](h)
    await _arrive(h, store.data[TAG])
    assert ("smtp_home", TO) in _sent(h) and ("mobile_app_pixel", {}) in _sent(h)


# ── the house's notices with nobody chosen ──────────────────────────────────

@pytest.mark.parametrize("kind", NOTICES)
async def test_with_nobody_chosen_a_notice_shows_in_home_assistant_and_nobody_else_is_told(monkeypatch, kind):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    _saved(h, {}, None)
    h.settings["notice_fallback"] = []
    await NOTICES[kind](h)
    assert h.calls == [] and len(h.notes) == (2 if kind == "vacation" else 1) and len(set(h.note_ids)) == 1


async def test_settings_takes_where_alarms_go_from_an_administrator_only(monkeypatch):
    from custom_components.padspan_ha import ws_settings as WS
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    st = h.hass.data[DOMAIN][DATA_SETTINGS]
    h.settings.update(notice_targets=[["notify.mobile_app_pixel", ME]], notice_fallback=[["notify.smtp_home", ""]])

    async def _set(**kw):
        st.data.update(kw)
        return st.data
    st.async_set = _set
    st.store = NS(async_save=AsyncMock())
    for user, msg, code in ((True, {"notice_targets": [["notify.mobile_app_pixel", ME], ["", ME]]}, None),   # one kept as it was
                            (True, {"notice_targets": [["notify.mobile_app_pixel", ALEX]]}, "no_address_here"),
                            (False, {"notice_targets": [["notify.mobile_app_pixel", ""]]}, "unauthorized"),
                            (True, {"notice_fallback": [["notify.pushover", ""]]}, "remove_only"),           # only removed
                            (True, {"notice_fallback": []}, None),
                            (True, {"notice_targets": []}, None)):
        conn = MagicMock()
        conn.user = NS(is_admin=user)
        await WS.ws_settings_set(h.hass, conn, {"id": 1, "type": "padspan_ha/settings_set", **msg})
        if code:
            assert conn.send_error.call_args.args[1] == code, msg
        else:
            (key, rows), = msg.items()
            assert st.data[key] == [[t, a] for t, a in rows], msg


# ── what the person sees ────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "follow_address.mjs"), str(_WWW)], capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


PICKED = "PadSpan picked this when it was updated: it is where these went until then. You can change it."


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_the_form_shows_the_places_by_name_and_says_padspan_picked_them(run, form):
    got = run[form]
    assert got["frozen"]["places"] == "Goes to: jordan@example.com by mail; notify.pushover."
    assert PICKED in got["frozen"]["lines"] and "Auto-detect" not in got["frozen"]["options"]
    assert PICKED not in got["changed"]["lines"], "only while they are what PadSpan picked"
    assert got["unused"]["lines"][-1] == ("jordan@exmaple.con was typed here before. It is not among this alert's places. To send "
                                          "these to it, add it on a row of its own and save."), \
        "an answer that does not say whether something can mail it now: nothing is said of that"
    assert got["waiting"]["lines"] == ["Until PadSpan saves where this alert goes, once Home Assistant has finished setting up, it "
                                       "goes where Auto-detect sent it. It waits for Google Mail to load in Home Assistant "
                                       "(Settings → Devices & services): fix it there, or disable it there if you don't use it. "
                                       "Who it would pick keeps changing between two readings: notify.pixel. Or pick this alert's "
                                       "places: they are used at once, and the automatic pick no longer gets it."]
    assert got["nobody"]["lines"][0] == "Nobody gets these alerts until you pick where to send them.", "R-6: never the old rule"
    assert got["phone"]["places"] == "Goes to: notify.mobile_app_pixel (the address beside it is not used).", "what is really used"
    now = got["waitingNow"]
    assert now["lines"][:2] == ["PadSpan will save jordan@example.com by mail; notify.pushover as its places: the automatic pick.",
                                "Alarms go to notify.smtp_home through this alert."], "A-new-1, C-4: what the update's save keeps"
    assert now["saved"] == [], "shown, not rows: a Save with no rows, which changes nothing about its places"
    assert now["savedState"] == now["testedState"] == "waiting", "N-2: Save and Test say what the form showed"
    assert got["frozen"]["savedState"] is None and got["frozen"]["testedState"] is None, "a form with rows claims nothing"
    assert ("Its room changes were never sent: nobody to tell for them. Save to send them to these places too."
            in got["roomNever"]["lines"]), "left ticked, and said"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_a_new_alert_offers_a_suggestion_and_saves_and_tests_the_rows_shown(run, form):
    got = run[form]
    assert "Nobody gets these alerts until you pick where to send them." in got["new"]["lines"]
    assert got["new"]["lines"][1].startswith("Auto-detect would pick notify.pushover now.")
    assert got["new"]["used"] == [["notify.pushover", ""]], "Use it fills the row"
    assert got["frozen"]["saved"] == [["", "jordan@example.com"], ["notify.pushover", ""]]
    assert got["frozen"]["tested"] == got["frozen"]["saved"]
    assert got["frozen"]["test"] == ("Test sent to jordan@example.com by mail. notify.pushover is unavailable now, so it did not get "
                                     "the test.")
    assert "Pick where to send this alert. Nobody gets it until you do." in got["refused"]["status"], "the server's words"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_c5_a_saved_alert_with_no_place_says_the_alarms_it_still_gives(run, form):
    """Saved at the update with no place of its own, its address still given to the house's alarms (notice_places, as
    _from_follow reads it): the form says so in the waiting form's words, beside "nobody gets these alerts"."""
    lines = run[form]["alarmsOnly"]["lines"]
    assert "Nobody gets these alerts until you pick where to send them." in lines
    assert "Alarms go to notify.smtp_home; jordan@example.com by mail through this alert." in lines, lines
    assert not any("typed here before" in l for l in lines), "B-1: its address is mailed, never said to be unused"
    named = run[form]["unusedNamed"]["lines"]
    assert "Goes to: jordan@example.com by mail." in named and not any("typed here before" in l for l in named), named
    assert not any(l.startswith("Alarms go to") for l in run[form]["frozen"]["lines"]), "nothing beyond its own places: not said"


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_c_e_text_that_is_not_one_address_is_said_so_and_never_under_its_own_row(run, form):
    two = f"{ME}, alex@example.com"
    assert run[form]["notOne"]["lines"][-1] == f"{two} was typed here before, but it is not one email address, so it never got these."
    named = run[form]["oneNamed"]["lines"]
    assert f"Goes to: {ME.upper()} by mail." in named and not any("typed here before" in l for l in named), named


# has_box: whether the text holds a mailbox a row could tell, written out per case (not taken from the parsing tested).
@pytest.mark.parametrize("typed,row,has_box", [(f"{ME}, {ALEX}", ME, True), (f"{ME} {ALEX}", ALEX, True),
                                               (ME, f" {ME.upper()} ", True), (TYPO, ME, True), ("not an address", ME, False)],
                         ids=["one of two with a comma", "one of two with a space", "the one, in capitals",
                              "another address", "a word"])
async def test_c_o_a_row_tells_the_address_by_one_rule_the_form_reads_from_the_server(monkeypatch, run, typed, row, has_box):
    """Whether a row tells an address nothing could mail (address_not_used) is decided once (alert_recipients.told_as):
    a Save with that row drops the mark exactly when the form, given follow_alert_get's _unused_one_address, hides its
    line. The form split the text on commas and spaces and the server did not, so a row with one of two addresses typed
    together hid the line while the mark stayed."""
    h0, store0 = await _saved_house(monkeypatch, {"services": {"mobile_app_pixel": PHONE}}, {TAG: {"email": typed, "on_depart": True}})
    await _settle(monkeypatch, h0)
    assert store0.data[TAG]["address_not_used"] == typed
    # Mail set up since, and the owner puts an address on a row (as test_b_1).
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX)}}, {TAG: json.loads(json.dumps(store0.data[TAG]))})
    await _settle(monkeypatch, h)
    page = await _page(h, TAG)
    shown = _form_lines(run, {**{k: v for k, v in page.items() if not k.startswith("_places")}, "recipients": [["", row]],
                              "recipients_of": [page.get("notify_service") or "", page.get("email") or ""]})   # the rows decided
    _a, err = await _try_save(h, store, TAG, {**page, "recipients": [["", row]]})
    assert err is None
    kept = "address_not_used" in store.data[TAG]
    # A word has no mailbox a row could tell: its line stays until this Save of rows, which drops it (C-10).
    assert any("typed here before" in l for l in shown) is (kept or not has_box), (typed, row, shown, store.data[TAG])


# Every kind of alert an address nothing could mail can be on: decided at the update (its rows the update's pick),
# or set back to Auto-detect by an older PadSpan after that save (now on "nobody").
_DECIDED = {"on_arrive": True, "email": "", "notify_service": "notify.mobile_app_pixel",
            "recipients": [["notify.mobile_app_pixel", ""]], "recipients_of": ["notify.mobile_app_pixel", ""]}
_SET_BACK = {"on_arrive": True, "email": ME, "notify_service": "", "recipients": [["notify.mobile_app_pixel", ""]],
             "recipients_of": ["notify.mobile_app_pixel", ""]}


# want: (the one address the text is, or ""; the mailboxes found in it; whether a Save of these rows keeps the mark),
# written out per case, so a mailbox the server's parsing missed fails here instead of being missed by both sides.
@pytest.mark.parametrize("kind,typed,rows,want", [
    ("nobody", ME, [], (ME, [ME], None)), ("nobody", ME, [ME], (ME, [ME], False)),
    ("nobody", f"{ME}, {ALEX}", [ALEX], ("", [ME, ALEX], True)),
    ("decided", f"{ME}, {ALEX}", [ME], ("", [ME, ALEX], True)),
    ("decided", f"{ME}, {ALEX}", [ALEX, ME.upper()], ("", [ME, ALEX], False)),
    ("decided", f"{ME}; {ALEX}", [ME, ALEX], ("", [ME, ALEX], False)),
    ("decided", "not an address", [], ("", [], None)), ("decided", "not an address", [ME], ("", [], False)),
    ("decided", TYPO, [ME], (TYPO, [TYPO], True))],
    ids=["nobody-one-no-row", "nobody-one-on-a-row", "nobody-two-one-on-a-row", "decided-two-one-on-a-row",
         "decided-two-both-on-rows", "decided-two-semicolon-both", "decided-word-no-row", "decided-word-a-row",
         "decided-another-address"])
async def test_c_9_c_10_the_typed_before_line_is_true_for_every_kind_of_alert(monkeypatch, run, kind, typed, rows, want):
    """The line "<text> was typed here before ... never got these" is worked out from one answer of the server's
    (follow_alert_get's _unused_one_address and _unused_mailboxes), right for every kind of alert: its reason is the
    true one (one address nothing here could mail, or text that is not one email address), also for an alert set back
    to "nobody" (C-9: it said "not one email address" of one address); and it goes exactly when a Save drops the mark:
    once the owner has rows and every mailbox found in the text is told by one (C-10: two addresses typed together
    kept it for good, both on rows or not)."""
    one, boxes, kept_want = want
    h, store = await _saved_house(monkeypatch, {"services": {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE}},
                                  {TAG: {**(_SET_BACK if kind == "nobody" else _DECIDED), "address_not_used": typed}},
                                  {"notice_fallback": []} if kind == "nobody" else None)
    if kind != "nobody":
        await _settle(monkeypatch, h)
    page = await _page(h, TAG)
    assert page.get("_places_state") == ("nobody" if kind == "nobody" else None), page
    assert page["_unused_one_address"] == one and sorted(page["_unused_mailboxes"]) == sorted(boxes), page
    pairs = [["", a] for a in rows]
    if not rows:
        lines = _form_lines(run, page)
        said = [l for l in lines if "typed here before" in l]
        reason = "It is not among this alert's places." if one else "it is not one email address"
        assert len(said) == 1 and reason in said[0], (lines, page)
        return
    shown = _form_lines(run, {**{k: v for k, v in page.items() if not k.startswith("_places")}, "recipients": pairs,
                              "recipients_of": [page.get("notify_service") or "", page.get("email") or ""]})
    _a, err = await _try_save(h, store, TAG, {**page, "recipients": pairs})
    assert err is None, err
    kept = "address_not_used" in store.data[TAG]
    assert kept is kept_want, store.data[TAG]
    said = [l for l in shown if "typed here before" in l]
    # The line goes with the mark; text with no mailbox in it (a word), which no row can tell, keeps its line until
    # the Save of the owner's rows, which drops it.
    assert bool(said) is (kept or not boxes), (shown, store.data[TAG])
    if said:
        assert ("It is not among this alert's places." in said[0]) is bool(one), said
    after = _form_lines(run, await _page(h, TAG))
    assert any("typed here before" in l for l in after) is kept, after


def _form_lines(run, cfg):
    """The lines Follow's form shows for this alert (tests/js/follow_address.mjs --lines)."""
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "follow_address.mjs"), str(_WWW), "--lines", json.dumps(cfg)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_n_2_after_its_own_save_the_form_is_drawn_from_the_alert_as_stored(run, form):
    """A form drawn waiting, saved with a row: drawn again from the save's answer (the alert as stored), so its next
    Save says what it then shows: the row removed is nobody, never "left as it was" from the state it was first drawn
    in."""
    got = run[form]["resave"]
    assert got["first"] == "waiting"
    assert "Goes to: notify.pushover." in got["after"] and got["status"].startswith("Saved"), got
    assert got["second"] == {"state": None, "recipients": []}, got


def test_settings_shows_where_alarms_go_and_that_they_follow_the_follow_alerts(run):
    got = run["settings"]
    assert all(got[k]["askedOnDraw"] == 0 for k in got), "drawn, and drawn again, it asks the server nothing"
    assert ("From your Follow alerts (they follow what you choose there): Pixel 7 (notify.mobile_app_pixel); jordan@example.com by "
            "mail." in got["follow"]["lines"]), "by the name Home Assistant shows"
    assert any(l.startswith("PadSpan picked this when it was updated, for alarms while your Follow alerts have no place: "
                            "notify.pushover.") for l in got["picked"]["lines"])
    assert got["picked"]["saved"][0] == {"notice_fallback": []}, "Remove takes the one PadSpan picked away"
    assert "Also sent to: notify.smtp_home." in got["follow"]["lines"] and "Also send them to:" in got["follow"]["editing"]
    assert got["follow"]["saved"][-1] == {"notice_targets": [["notify.smtp_home", ""]]}
    assert ("Nobody is chosen, so they show only in Home Assistant's own notifications. Pick where to send them."
            in got["none"]["lines"])
    assert ("It waits for Google Mail to load in Home Assistant (Settings → Devices & services): fix it there, or disable it "
            "there if you don't use it. It waits for notify.home_jordan, which is unavailable: fix it, or disable it if you don't "
            "use it. Until then the places you add below are told as well as the automatic pick, not instead of it. Giving your "
            "Follow alerts their places changes where alarms go at once."
            in got["waiting"]["lines"])
    assert got["member"]["lines"] == ["Where alarms go", "An administrator chooses where alarms go."], "B-4: only what is true"


def test_b4_a_house_that_waits_is_said_without_names_to_anyone_but_an_administrator(run):
    member, admin = run["waitWords"]["member"], run["waitWords"]["admin"]
    assert member.startswith("It waits for something in Home Assistant an administrator can fix; Settings names it for them.")
    assert "{names}" not in member and "for  " not in member and "Google Mail" in admin and "administrator" not in admin


@pytest.mark.parametrize("stored,told", [("Hall", []), (3, []), ({"Hall": 1}, []), (None, []), ([], []),
                                         (["Hall"], ["Hall"]), (["Hall", "Kitchen"], ["Hall", "Kitchen"])],
                         ids=["a-string", "a-number", "a-dict", "none", "empty", "one-room", "two-rooms"])
def test_watch_rooms_is_read_through_its_type_as_the_forms_show_it(stored, told):
    """An alert's rooms (watch_rooms) mean on the server what Follow and Manage show for them: a list filters, anything
    else (a hand-edited file) is every room, as the forms draw it (no room ticked; alertOf leaves the odd field out)
    and their Save writes. The coordinator read a string letter by letter ("Hall" told a move into "Hal") and raised on
    a number, skipping that alert's room changes; the rename of a room read them the same way."""
    from custom_components.padspan_ha import alert_recipients as AR
    from custom_components.padspan_ha import area_rename
    cfg = {"email": "a@example.com", "on_room_change": True, "watch_rooms": stored}
    assert AR.watch_rooms(cfg) == told
    data = {"k": dict(cfg)}
    area_rename.rename_in_alerts(data, "Hall", "Great room")
    assert data["k"]["watch_rooms"] == ([("Great room" if r == "Hall" else r) for r in told] if told else stored)
    # Every reader goes through it: the room-change filter and the rename's "is this room used".
    pkg = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    for name in ("presence_coordinator.py", "area_rename.py"):
        assert 'get("watch_rooms")' not in (pkg / name).read_text(encoding="utf-8"), name
    assert "watch = _watch_rooms(cfg)" in (pkg / "presence_coordinator.py").read_text(encoding="utf-8")
