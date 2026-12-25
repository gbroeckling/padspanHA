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


@pytest.fixture(autouse=True)
def _kitchen(monkeypatch):
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")


def _sent(h):
    """The calls without their words: (service, the data that says where)."""
    return [(svc, {k: v for k, v in data.items() if k not in ("title", "message", "data")}) for _d, svc, data in h.calls]


def _saved(h, configs, notices=None):
    """The house's Follow alerts {key: config}, and the notices' targets as settings have them (None: a house from
    before the update, not worked out yet)."""
    store = NS(data=configs, all=lambda: dict(configs), store=NS(async_save=AsyncMock()))
    h.hass.data[DOMAIN][DATA_ALERTS] = store
    h.settings["notice_targets"] = notices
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


# ── the reviewer's cases: B-2, B-3, B-4 ─────────────────────────────────────

async def test_b2_an_address_typed_is_one_more_place_never_instead(monkeypatch):
    """The house's SMTP service mails Jordan and Alex; Jordan's address was typed with Auto-detect. Since 0.38.358 the
    alert went to Jordan alone and Alex stopped getting it, decided at the send. At the update that is saved as it is
    (nobody new, nobody less), and shown: "notify.smtp_home, to jordan@". After it, an address is a row of its own: the
    service's own list keeps the alert beside it, whatever is typed."""
    h = house(monkeypatch, {"smtp_home": mail(ME, ALEX)})
    store = _saved(h, {TAG: {"on_arrive": True, "email": ME}})
    await BEFORE.async_send_follow_alert(h.hass, "", ME, "PadSpan", "Keys arrived")
    before = _sent(h)
    assert before == [("smtp_home", TO)], "B-2 as the reviewer ran it: Alex is left out"
    AR.freeze(h.hass)
    cfg = store.data[TAG]
    assert AR.recipients(cfg) == [("notify.smtp_home", ME)] and cfg["picked_at_update"] == [["notify.smtp_home", ME]]
    h.calls.clear()
    await _arrive(h, cfg)
    assert _sent(h) == before, "the update changed nobody"
    # The owner adds the service's own list as a row: Alex has it again, Jordan's address as well.
    h.calls.clear()
    await _arrive(h, AR.with_recipients(dict(cfg), [("notify.smtp_home", ""), ("notify.smtp_home", ME)]))
    assert _sent(h) == [("smtp_home", {}), ("smtp_home", TO)]


async def test_b3_an_address_typed_long_ago_is_shown_as_a_place_and_a_new_one_is_never_told_by_itself(monkeypatch):
    """The old form would not save Auto-detect without an address; since 0.38.358 those addresses, a typo too, got every
    alert and alarm. At the update they keep getting what they got, as places the form shows, to remove. After it no
    address is told unless it is a place saved through a mail service: typed beside a phone it is refused."""
    h = house(monkeypatch, {"smtp_home": mail(ME), "mobile_app_pixel": PHONE})
    store = _saved(h, {TAG: {"on_arrive": True, "email": TYPO}})
    await BEFORE.async_send_follow_alert(h.hass, "", TYPO, "PadSpan", "x")
    assert _sent(h) == [("smtp_home", {"target": TYPO}), ("smtp_home", {})]
    AR.freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [("notify.smtp_home", TYPO), ("notify.smtp_home", "")]
    assert AR.problem(h.hass, [("notify.mobile_app_pixel", TYPO)])[0] == "no_address_here"
    assert AR.problem(h.hass, [("notify.mobile_app_pixel", ""), ("notify.smtp_home", TYPO)]) is None


@pytest.mark.parametrize("named", ["mail_to_telegram", "family_email", "smtp_relay"])
async def test_b4_a_name_never_chooses_anyone_after_the_update(monkeypatch, named):
    """The old pick went to the first target with "mail" in its name. Saved once at the update, a target added later
    with such a name changes nobody: not the alerts, not the alarms."""
    h = house(monkeypatch, {"pushover": OTHER})
    store = _saved(h, {TAG: {"on_arrive": True}})
    AR.freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and h.settings["notice_targets"] == [["notify.pushover", ""]]
    h.registry[named] = h.registry["pushover"]                           # a new one, mail in its name
    assert BEFORE._old_pick(h.hass) == named, "the code before the update would have gone there from now on"
    await _arrive(h, store.data[TAG])
    await NOTICES["leak"](h)
    assert _sent(h) == [("pushover", {}), ("pushover", {})]


# ── the update: nobody new told, nobody left out ────────────────────────────
# Who really gets each call, as each integration does it; the copied senders of v0.38.374 before, today's after.

MADE = {"smtp_home": mail(ME), "smtp_office": mail("office@example.com", "root@[10.0.0.5]"), "email": mail(ALEX, "sam@example.com"),
        "letters": mail("nan@example.com"), "jordan_example_com": ("google_mail", None), "mailgun": ("mailgun", None),
        "sendgrid_mail": ("sendgrid", None), "pushover": OTHER, "telegram": ("telegram", None), "mail_to_telegram": ("telegram", None),
        "signal": SIGNAL, "mobile_app_pixel": PHONE,
        "email_everyone": ("group", ["smtp_home", "telegram", "mobile_app_pixel"]), "mobile_app_family": ("group", ["signal", "mobile_app_pixel"]),
        "mobile_app_mail": ("group", ["email", "signal"]), "outer": ("group", ["mobile_app_family", "letters"])}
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
        return sum((_reached(made, m, data, False) for m in has), Counter())
    told = data.get("target")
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
        names += [m for m in (MADE[name][1] if MADE[name][0] == "group" else []) if m not in names]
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
                down=tuple(e for e in ents if rng.random() < .2), configs=configs)


def _house_of(monkeypatch, made, configs, notices=None):
    h = house(monkeypatch, made["services"], made["entities"], made["down"], phones=[("pixel", "Pixel", True)])
    store = _saved(h, configs, notices)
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
    """Today's coordinator: an alert with nobody chosen is not sent; else to its chosen places."""
    if cfg.get(event) and AR.recipients(cfg):
        await PC.async_send_follow_alert(h.hass, AR.recipients(cfg), "PadSpan", "Keys moved")


async def test_at_the_update_nobody_new_is_told_and_nobody_stops_being_told(monkeypatch):
    rng, odd = random.Random(20261225), Counter()
    for _n in range(700):
        made = _made_up(rng)
        h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        before = {}
        for key, cfg in made["configs"].items():
            for event in ("on_arrive", "on_room_change", "on_depart"):
                h.calls.clear()
                await _alert_before(h, cfg, event)
                before[key, event] = _people(made, h)
        h.calls.clear()
        await BEFORE.async_send_follow_notice(h.hass, AS.follow_alert_targets(h.hass) or [("", "")], "PadSpan: t", "m", "Alarm",
                                              notification_id="x")
        alarm_before = _people(made, h)
        AR.freeze(h.hass)
        if not PC._suggested_targets(h.hass):
            # No notify target at all: nothing that needs the old pick is saved (not "nobody" by mistake).
            assert all(AR.recipients(c) == AR.recipients(made["configs"][k]) for k, c in store.data.items())
            odd["nothing to work it out from"] += 1
            continue
        assert h.settings["notice_targets"] is not None
        for key, cfg in store.data.items():
            for event in ("on_arrive", "on_room_change", "on_depart"):
                h.calls.clear()
                await _alert_after(h, cfg, event)
                assert _people(made, h) == before[key, event], (made, key, event, cfg)
        h.calls.clear()
        await NOTICES["leak"](h)
        assert _people(made, h) == alarm_before, (made, h.settings["notice_targets"])
        odd.update(k for k, has in {
            "an address and the old pick": any(len(AR.recipients(c)) > 1 for c in store.data.values()),
            "an address it never told": any(c.get("address_not_used") for c in store.data.values()),
            "a room change never sent": any(c.get("picked_at_update") and not c.get("email") and c.get("on_room_change") is False
                                            and made["configs"][k].get("on_room_change") for k, c in store.data.items()),
            "the old pick away": any(e in made["down"] for c in store.data.values() for e, _a in AR.recipients(c)),
            "chosen already": any(c["notify_service"] for c in made["configs"].values()),
            "nothing saved in Follow": not made["configs"]}.items() if has)
    assert len(odd) == 7 and min(odd.values()) >= 10, odd


async def test_after_the_update_a_target_added_renamed_or_removed_changes_nobodys(monkeypatch):
    rng = random.Random(1225)
    for _n in range(300):
        made = _made_up(rng)
        h, store = _house_of(monkeypatch, made, json.loads(json.dumps(made["configs"])))
        AR.freeze(h.hass)
        if not PC._suggested_targets(h.hass):
            continue                                                              # worked out at a later start: above
        chosen = {k: AR.recipients(c) for k, c in store.data.items()}
        notices = AR.notice_recipients(h.hass)
        named = {t.removeprefix("notify.") for pairs in [*chosen.values(), notices] for t, _a in pairs}
        unrelated = [s for s in list(h.registry) if s not in named and s != "send_message"]
        h.registry["aaa_mail_new"] = h.registry["send_message"]                  # added, mail in its name: the old first pick
        if unrelated:
            h.registry[unrelated[0] + "_renamed"] = h.registry.pop(unrelated[0])  # renamed
        if len(unrelated) > 1:
            del h.registry[unrelated[1]]                                          # removed
        AR.freeze(h.hass)                                                         # a later start: worked out once only
        assert {k: AR.recipients(c) for k, c in store.data.items()} == chosen and AR.notice_recipients(h.hass) == notices


# ── once, after the start, and never "nobody" by mistake ────────────────────

async def test_worked_out_only_once_home_assistant_has_started_and_only_once(monkeypatch):
    import homeassistant.helpers as HH
    from tests.conftest import _at_started
    kept = []
    monkeypatch.setattr(HH, "start", NS(async_at_started=lambda _h, cb: kept.append(cb) or (lambda: None)), raising=False)
    h = house(monkeypatch, {"pushover": OTHER})
    store = _saved(h, {TAG: {"on_arrive": True}})
    h.hass.data[DOMAIN][DATA_SETTINGS].store = NS(async_save=AsyncMock())
    await AR.async_freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [] and h.settings["notice_targets"] is None, "not before the start"
    monkeypatch.setattr(HH, "start", NS(async_at_started=_at_started), raising=False)
    await AR.async_freeze(h.hass)
    saved_settings = h.hass.data[DOMAIN][DATA_SETTINGS].store.async_save
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and h.settings["notice_targets"] == [["notify.pushover", ""]]
    assert store.store.async_save.call_count == 1 and saved_settings.call_count == 1
    h.registry["mail_box"] = h.registry["pushover"]
    await AR.async_freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")] and store.store.async_save.call_count == 1
    assert saved_settings.call_count == 1, "worked out once"


async def test_with_no_notify_target_nothing_is_frozen_until_there_is_one(monkeypatch, caplog):
    """No notify target at all: the code before sent nothing (and showed alarms in Home Assistant), and so does this,
    without saving "nobody"; at a later start with one, it is worked out then."""
    h = house(monkeypatch, {})
    store = _saved(h, {TAG: {"on_arrive": True, "email": ME}, "chosen": {"on_arrive": True, "notify_service": "notify.gone"}})
    AR.freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [] and h.settings["notice_targets"] is None
    assert AR.recipients(store.data["chosen"]) == [("notify.gone", "")], "a chosen one needs nothing worked out"
    assert await NOTICES["leak"](h) == "shown" and h.calls == []
    h.registry["pushover"] = h.registry["send_message"]
    AR.freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [("notify.pushover", "")]
    assert h.settings["notice_targets"] == [["notify.gone", ""], ["notify.pushover", ""]]


async def test_an_alert_that_sent_nothing_before_stays_with_nobody(monkeypatch):
    h = house(monkeypatch, {"pushover": OTHER})
    store = _saved(h, {"room only": {"on_room_change": True}, "off": {}, "room and arrive": {"on_room_change": True, "on_arrive": True}})
    AR.freeze(h.hass)
    assert AR.recipients(store.data["room only"]) == [] and AR.recipients(store.data["off"]) == []
    both = store.data["room and arrive"]
    assert AR.recipients(both) == [("notify.pushover", "")] and both["on_room_change"] is False, "its room changes were never sent"


async def test_a_new_house_has_nobody_chosen_for_its_notices_and_one_from_before_is_worked_out(monkeypatch, tmp_path):
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["notice_targets"] == []
    for loaded, want in (({}, None), ({"notice_targets": [["notify.x", ""]]}, [["notify.x", ""]]), (None, None)):
        data = {**DEFAULT_SETTINGS, **(loaded or {})}
        AR.notices_before(data, loaded)
        assert data["notice_targets"] == want, loaded


async def test_a_restore_from_before_the_update_is_worked_out_by_the_same_rule(monkeypatch):
    """ws_backup's restore puts the settings and alerts back as they were, then asks async_freeze."""
    src = (_PKG / "ws_backup.py").read_text(encoding="utf-8")
    assert "from .alert_recipients import async_freeze" in src and "await async_freeze(hass)" in src
    h = house(monkeypatch, {"smtp_home": mail(ALEX)})
    store = _saved(h, {TAG: {"on_arrive": True, "email": ME}})
    h.settings.pop("notice_targets")                                  # a backup's settings from before: no such key
    await AR.async_freeze(h.hass)
    assert AR.recipients(store.data[TAG]) == [("notify.smtp_home", ME), ("notify.smtp_home", "")]
    assert h.settings["notice_targets"] == [["notify.smtp_home", ""], ["notify.smtp_home", ME]]


# ── an older PadSpan after a downgrade ──────────────────────────────────────

async def test_a_downgrade_reads_the_one_place_in_its_own_fields(monkeypatch):
    """0.38.360 knows notify_service and email only. One place: written there, so it sends to it. An address and the
    old pick (two places): those fields stay as they were, so its own Auto-detect sends to the same two while the
    house's targets are as they are. An older PadSpan that changes the fields is believed over the list."""
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "pushover": OTHER})
    store = _saved(h, {"one": {"on_arrive": True}, "two": {"on_arrive": True, "email": ME}})
    AR.freeze(h.hass)
    one, two = store.data["one"], store.data["two"]
    assert (one["notify_service"], one["email"]) == ("notify.smtp_home", "")
    assert (two.get("notify_service", ""), two["email"]) == ("", ME) and len(AR.recipients(two)) == 2
    await BEFORE.async_send_follow_alert(h.hass, two.get("notify_service", ""), two["email"], "PadSpan", "x")
    old = _sent(h)
    h.calls.clear()
    await PC.async_send_follow_alert(h.hass, AR.recipients(two), "PadSpan", "x")
    assert sorted(map(str, old)) == sorted(map(str, _sent(h)))
    two["notify_service"] = "notify.pushover"                         # changed in 0.38.360's form
    assert AR.recipients(two) == [("notify.pushover", ME)]


# ── new alerts must pick ────────────────────────────────────────────────────

async def _save_alert(h, config, monkeypatch):
    saved = {}

    async def _keep(addr, cfg, padspan_id=None):
        saved[addr] = cfg
    h.hass.data[DOMAIN][DATA_ALERTS] = NS(async_save_config=_keep)
    conn = MagicMock()
    conn.user = NS(is_admin=True)
    await ws_follow.ws_follow_alert_save(h.hass, conn, {"id": 1, "type": "padspan_ha/follow_alert_save", "addr": TAG, "config": config})
    return conn, saved.get(TAG)


@pytest.mark.parametrize("config,code", [
    ({"on_arrive": True, "recipients": []}, "no_target"),
    ({"on_arrive": True, "recipients": [["", ME]]}, "no_target"),
    ({"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ME]]}, "no_address_here"),
    ({"on_arrive": True, "recipients": [["notify.smtp_home", "not an address"]]}, "invalid_address"),
    ({"on_arrive": True, "recipients": [["script.open_garage", ""]]}, "not_allowed"),
    ({"on_arrive": True, "notify_service": "", "email": ME}, "old_page"),           # a page from before, on Auto-detect
])
async def test_an_alert_with_nobody_to_tell_is_refused_in_plain_words(monkeypatch, config, code):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    conn, saved = await _save_alert(h, config, monkeypatch)
    assert saved is None and conn.send_error.call_args.args[1] == code
    if code == "no_target" and not config["recipients"]:
        assert conn.send_error.call_args.kwargs["message"] == ("Pick where to send this alert. Nobody gets it until you do. "
                                                               "notify.smtp_home is the one Auto-detect used.")
    if code == "old_page":
        assert conn.send_error.call_args.args[2] == AR.OLD_PAGE


async def test_a_saved_alert_keeps_its_places_and_the_first_for_an_older_padspan(monkeypatch):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    conn, saved = await _save_alert(h, {"on_arrive": True, "recipients": [["notify.mobile_app_pixel", ""], ["notify.smtp_home", f" {ME} "]]},
                                    monkeypatch)
    assert conn.send_result.called and saved["recipients"] == [["notify.mobile_app_pixel", ""], ["notify.smtp_home", ME]]
    assert (saved["notify_service"], saved["email"]) == ("notify.mobile_app_pixel", "")
    assert AR.recipients(saved) == [("notify.mobile_app_pixel", ""), ("notify.smtp_home", ME)]
    # Nothing ticked and nobody: an alert that is off, saved.
    conn, saved = await _save_alert(h, {"recipients": []}, monkeypatch)
    assert conn.send_result.called and AR.recipients(saved) == []
    # A page from before with one target: saved as it always was.
    conn, saved = await _save_alert(h, {"on_arrive": True, "notify_service": "notify.mobile_app_pixel"}, monkeypatch)
    assert conn.send_result.called and AR.recipients(saved) == [("notify.mobile_app_pixel", "")]


# ── the Test tells exactly the places shown ─────────────────────────────────

async def test_a_test_that_passes_is_an_alert_that_arrives_to_exactly_those(monkeypatch):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE, "pushover": OTHER}, E_ME, down=("notify.home_jordan",))
    rows = [["notify.mobile_app_pixel", ""], ["notify.smtp_home", ME], ["notify.home_jordan", ""], ["notify.gone", ""]]
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "recipients": rows})
    tested = _sent(h)
    assert tested == [("mobile_app_pixel", {}), ("smtp_home", TO)], "pushover, chosen by nobody, never"
    assert [(r["target"], r["sent"], r["code"]) for r in conn.send_result.call_args.args[1]["results"]] == [
        ("notify.mobile_app_pixel", True, ""), ("notify.smtp_home", True, ""), ("notify.home_jordan", False, "unavailable"),
        ("notify.gone", False, "not_found")]
    h.calls.clear()
    cfg = AR.with_recipients({"on_arrive": True}, [tuple(r) for r in rows])
    await _arrive(h, cfg)
    assert _sent(h) == tested


# ── no send path calls the old pick ─────────────────────────────────────────

_PICKERS = {"_suggested_targets", "address_targets", "_address_targets", "_told_by", "is_mail", "follow_alert_targets"}
_MAY = {("alert_recipients", "todays_alert_pick"), ("alert_recipients", "todays_notice_pick"), ("alert_recipients", "suggestion"),
        ("alert_recipients", "freeze"), ("alert_recipients", "can_take_address"),
        ("presence_coordinator", "_suggested_targets"), ("presence_coordinator", "address_targets"),
        ("presence_coordinator", "_address_targets"), ("presence_coordinator", "_told_by")}


def test_no_send_path_calls_the_old_pick():
    """Walk the code: the old pick and its address rules are called only to work the update out once, and to suggest.
    can_take_address asks _mailboxes, never the pick."""
    found = set()
    for path in _PKG.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for node in ast.walk(fn):
                    name = getattr(node.func, "id", None) or getattr(node.func, "attr", None) if isinstance(node, ast.Call) else None
                    if name in _PICKERS:
                        found.add((path.stem, fn.name, name))
    assert {(m, f) for m, f, _n in found} <= _MAY | {("alert_link", "is_mail")}, sorted(found)
    assert ("alert_recipients", "can_take_address") not in {(m, f) for m, f, n in found if n == "_suggested_targets"}


@pytest.mark.parametrize("kind", NOTICES)
async def test_every_send_works_with_the_old_pick_gone(monkeypatch, kind):
    monkeypatch.setattr(PC, "_suggested_targets", MagicMock(side_effect=AssertionError("picked at a send")))
    monkeypatch.setattr(PC, "address_targets", MagicMock(side_effect=AssertionError("picked at a send")))
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    _saved(h, {TAG: AR.with_recipients({"on_arrive": True}, [("notify.mobile_app_pixel", ""), ("notify.smtp_home", ME)])},
           [["notify.smtp_home", ""]])
    await NOTICES[kind](h)
    await _arrive(h, h.hass.data[DOMAIN][DATA_ALERTS].data[TAG])
    assert _sent(h) == [("smtp_home", {}), ("mobile_app_pixel", {}), ("smtp_home", TO)]


# ── the house's notices: one saved list, shown in Settings ──────────────────

@pytest.mark.parametrize("kind", NOTICES)
async def test_with_nobody_chosen_a_notice_shows_in_home_assistant_and_nobody_else_is_told(monkeypatch, kind):
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    for chosen in ([], None):
        h.notes.clear(), h.note_ids.clear()
        _saved(h, {}, chosen)
        await NOTICES[kind](h)
        assert h.calls == [] and len(h.notes) == (2 if kind == "vacation" else 1) and len(set(h.note_ids)) == 1


async def test_settings_takes_where_alarms_go_from_an_administrator_only(monkeypatch):
    from custom_components.padspan_ha import ws_settings as WS
    h = house(monkeypatch, {"smtp_home": mail(ALEX), "mobile_app_pixel": PHONE})
    st = h.hass.data[DOMAIN][DATA_SETTINGS]

    async def _set(**kw):
        st.data.update(kw)
        return st.data
    st.async_set = _set
    st.store = NS(async_save=AsyncMock())
    for user, rows, code in ((True, [["notify.smtp_home", ME], ["notify.mobile_app_pixel", ""]], None),
                             (True, [["notify.mobile_app_pixel", ME]], "no_address_here"),
                             (False, [["notify.mobile_app_pixel", ""]], "unauthorized"),
                             (True, [], None)):
        conn = MagicMock()
        conn.user = NS(is_admin=user)
        await WS.ws_settings_set(h.hass, conn, {"id": 1, "type": "padspan_ha/settings_set", "notice_targets": rows})
        if code:
            assert conn.send_error.call_args.args[1] == code
        else:
            assert st.data["notice_targets"] == [[t, a] for t, a in rows]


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
    assert got["frozen"]["places"] == "Goes to: notify.smtp_home, to jordan@example.com; notify.pushover."
    assert PICKED in got["frozen"]["lines"] and "Auto-detect" not in got["frozen"]["options"]
    assert PICKED not in got["changed"]["lines"], "only while they are what PadSpan picked"
    assert got["unused"]["lines"][-1] == ("jordan@exmaple.con was typed here before, but nothing in your Home Assistant could mail "
                                          "it, so it never got these.")


@pytest.mark.parametrize("form", ["follow-basic", "follow-advanced", "manage"])
def test_a_new_alert_offers_a_suggestion_and_saves_and_tests_the_rows_shown(run, form):
    got = run[form]
    assert "Nobody gets these alerts until you pick where to send them." in got["new"]["lines"]
    assert got["new"]["lines"][1].startswith("notify.pushover is the one Auto-detect used.")
    assert got["new"]["used"] == [["notify.pushover", ""]], "Use it fills the row"
    assert got["frozen"]["saved"] == [["notify.smtp_home", "jordan@example.com"], ["notify.pushover", ""]]
    assert got["frozen"]["tested"] == got["frozen"]["saved"]
    assert got["frozen"]["test"] == ("Test sent to notify.smtp_home, to jordan@example.com. notify.pushover is unavailable now, so "
                                     "it did not get the test.")
    assert "Pick where to send this alert. Nobody gets it until you do." in got["refused"]["status"], "the server's words"


def test_settings_shows_where_alarms_go(run):
    got = run["settings"]
    assert got["frozen"]["places"] == "Goes to: notify.pushover." and PICKED in got["frozen"]["lines"]
    assert ("Nobody is chosen, so they show only in Home Assistant's own notifications. Pick where to send them."
            in got["none"]["lines"])
    assert got["saved"] == {"notice_targets": [["notify.pushover", ""]]}
