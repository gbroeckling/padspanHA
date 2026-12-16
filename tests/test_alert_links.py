# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every alert opens the page it is about (alert_link.py).

PadSpan's notices had a title and a text only, so a tap opened the Companion App wherever it was. Each now names its
page, and presence_coordinator.async_send_follow_notify carries it the way its target can: a phone's tap, a mail's last
line. These run the real sender and look at the calls Home Assistant gets. The pages themselves opening, on load and
while PadSpan is open, is tests/js/alert_links.mjs (PadSpan) and tests/js/lights_panel_lifecycle.mjs (the Atlas).
"""
from __future__ import annotations

import itertools
import json
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import alert_link as AL
from custom_components.padspan_ha import flood_latch as FL
from custom_components.padspan_ha import guest_tags as G
from custom_components.padspan_ha import presence_coordinator as PC
from custom_components.padspan_ha import robot_beacon as RB
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacation_mode as VM
from custom_components.padspan_ha import ws_notify
from custom_components.padspan_ha import ws_occupancy as WO
from custom_components.padspan_ha.const import DATA_ALERTS, DATA_DEVICE_REGISTRY, DATA_SETTINGS, DOMAIN
from tests.test_follow_arrive_depart_alerts import _make_coordinator

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")

ADDR = "AA:BB:CC:DD:EE:FF"
KEY = f"ble:{ADDR}"
PID = "ps_0a1b2c3d4e5f"
FOLLOW = f"/padspan-ha?follow={PID}"
GUESTS = "/padspan-ha?view=guests"
OUTSIDE = "https://ha.example.org"


class House:
    """Home Assistant as an alert meets it: the notify services and entities, the phones behind them, who signed in on
    each, and every call that arrived. `refuses`: what a call is refused for before it runs (as a schema does)."""

    def __init__(self, monkeypatch, *, services=("mobile_app_pixel",), entities=None, phones=(), settings=None,
                 outside=OUTSIDE, refuses=None):
        self.calls: list[tuple[str, str, dict]] = []
        self.refused: list[tuple[str, str, dict]] = []
        self.notes: list[tuple[str, str]] = []           # Home Assistant's own notifications: (title, message)
        self.asked: list[dict] = []                      # what get_url was asked for
        self.counted: list[str] = []
        self.settings = {"lights_panel_enabled": True, **(settings or {})}
        hass = self.hass = MagicMock()
        hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=self.settings)}}
        hass.services.async_services.return_value = {"notify": dict.fromkeys(("send_message", *services), True)}
        hass.services.has_service = lambda d, s: (d, s) == ("telegram_bot", "send_message")

        async def _call(domain, service, data, context=None, **_wait):
            if refuses and refuses(service, data):
                self.refused.append((domain, service, data))
                raise ValueError("extra keys not allowed")
            self.calls.append((domain, service, data))
        hass.services.async_call = _call
        entities = entities or {}                         # {entity id: (platform, device id)}
        states = {e: SimpleNamespace(entity_id=e, state="unknown", attributes={}) for e in entities}
        hass.states.async_all.return_value = list(states.values())
        hass.states.get = states.get
        devices = {d: SimpleNamespace(id=d, name=name, name_by_user=None, identifiers={("mobile_app", f"id_{d}")},
                                      config_entries={f"entry_{d}"}) for d, name, _admin in phones}
        users = {f"user_{d}": None if admin is None else SimpleNamespace(is_admin=admin) for d, _n, admin in phones}
        hass.config_entries.async_get_entry = lambda e: SimpleNamespace(
            domain="mobile_app", data={"user_id": e.replace("entry_", "user_")})
        hass.auth.async_get_user = AsyncMock(side_effect=lambda u: users[u])
        from homeassistant import util
        from homeassistant.helpers import device_registry as dr, entity_registry as er
        monkeypatch.setattr(util, "slugify", lambda s: re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_"), raising=False)
        entries = {e: SimpleNamespace(entity_id=e, platform=p, device_id=d) for e, (p, d) in entities.items()}
        monkeypatch.setattr(er, "async_get", lambda _h: SimpleNamespace(async_get=entries.get), raising=False)
        monkeypatch.setattr(dr, "async_get", lambda _h: SimpleNamespace(devices=devices, async_get=devices.get), raising=False)
        net = types.ModuleType("homeassistant.helpers.network")

        def _url(_h, **kw):
            self.asked.append(kw)
            if outside is None:
                raise RuntimeError("no address")
            return outside
        net.get_url = _url
        monkeypatch.setitem(sys.modules, "homeassistant.helpers.network", net)
        pn = types.ModuleType("homeassistant.components.persistent_notification")
        pn.async_create = lambda _h, message, title=None, notification_id=None: self.notes.append((title, message))
        monkeypatch.setitem(sys.modules, "homeassistant.components.persistent_notification", pn)
        monkeypatch.setattr(T, "bump", lambda _h, word, n=1: self.counted.append(word) or True)

    def alerts_to(self, *targets):
        """Follow alerts saved to these (notify target, email)."""
        self.hass.data[DOMAIN][DATA_ALERTS] = SimpleNamespace(
            all=lambda: {str(i): {"notify_service": t, "email": e} for i, (t, e) in enumerate(targets)})

    async def send(self, target, email="", link=GUESTS):
        return await PC.async_send_follow_notify(self.hass, target, email, "PadSpan", "Sam arrived", link=link)

    def links(self):
        """The link each call carried, as a phone gets it."""
        return [c[2].get("data") for c in self.calls]


def tap(page: str) -> dict:
    return {"clickAction": page, "url": page}


PIXEL = ("pixel", "Pixel", True)
PIXEL_ENTITY = {"notify.pixel": ("mobile_app", "pixel")}


# ── how a link travels ──────────────────────────────────────────────────────

async def test_a_phone_chosen_as_a_service_gets_the_page_as_its_tap(monkeypatch):
    h = House(monkeypatch)
    assert await h.send("notify.mobile_app_pixel") == "mobile_app_pixel"
    assert h.calls == [("notify", "mobile_app_pixel", {"title": "PadSpan", "message": "Sam arrived", "data": tap(GUESTS)})]
    assert h.counted == ["alert_link_sent"]


async def test_a_phone_chosen_as_an_entity_is_sent_to_through_its_own_service(monkeypatch):
    """notify.send_message refuses `data`, so the phone's own service carries the tap; the alert still says it went to
    the entity that was chosen."""
    h = House(monkeypatch, entities=PIXEL_ENTITY, phones=[PIXEL])
    assert await h.send("notify.pixel") == "notify.pixel"
    assert h.calls == [("notify", "mobile_app_pixel", {"title": "PadSpan", "message": "Sam arrived", "data": tap(GUESTS)})]


@pytest.mark.parametrize("phones,services", [
    ([PIXEL], ()),                                                   # its service is not there
    ([PIXEL, ("other", "Pixel", True)], ("mobile_app_pixel",)),      # two phones of one name: whose service is it?
])
async def test_a_phone_whose_own_service_is_not_certain_keeps_its_entity(monkeypatch, phones, services):
    h = House(monkeypatch, services=services, entities=PIXEL_ENTITY, phones=phones)
    await h.send("notify.pixel")
    assert h.calls == [("notify", "send_message", {"title": "PadSpan", "message": "Sam arrived", "entity_id": "notify.pixel"})]
    assert h.counted == []


async def test_a_phone_handed_on_never_gets_another_persons_alert(monkeypatch):
    """Home Assistant names a phone's service after the name the app has for it. Phones handed on in a family keep that
    old name in the app and get a new one in Home Assistant, which is then another phone's service."""
    from homeassistant.helpers import device_registry as dr
    own = {"a": "mobile_app_alex_phone", "b": "mobile_app_jordan_phone", "c": "mobile_app_sam_phone"}
    given = {"a": ("Alex phone", "Jordan phone"), "b": ("Jordan phone", "Sam phone"), "c": ("Sam phone", None)}
    devices = {d: SimpleNamespace(id=d, name=name, name_by_user=by, identifiers={("mobile_app", f"id_{d}")},
                                  config_entries={f"entry_{d}"}) for d, (name, by) in given.items()}
    linked = 0
    for services in itertools.permutations(own.values()):
        h = House(monkeypatch, services=services, entities={f"notify.{d}": ("mobile_app", d) for d in devices})
        monkeypatch.setattr(dr, "async_get", lambda _h: SimpleNamespace(devices=devices, async_get=devices.get))
        for d in devices:
            h.calls.clear()
            await h.send(f"notify.{d}")
            (call,) = h.calls
            assert call[1] in (own[d], "send_message"), (services, d)
            assert call[1] != "send_message" or (call[2]["entity_id"] == f"notify.{d}" and "data" not in call[2])
            linked += call[1] == own[d]
    assert linked, "the one whose name never changed is still linked"


async def test_another_phone_of_the_same_name_in_the_app_is_a_doubt_too(monkeypatch):
    """Renamed in Home Assistant or not: the service is one of the two's, and there is no telling whose."""
    from homeassistant.helpers import device_registry as dr
    devices = {d: SimpleNamespace(id=d, name="Pixel", name_by_user=by, identifiers={("mobile_app", f"id_{d}")}, config_entries=set())
               for d, by in (("pixel", None), ("other", "Kitchen tablet"))}
    h = House(monkeypatch, services=("mobile_app_kitchen_tablet", "mobile_app_pixel"), entities=PIXEL_ENTITY)
    monkeypatch.setattr(dr, "async_get", lambda _h: SimpleNamespace(devices=devices, async_get=devices.get))
    await h.send("notify.pixel")
    assert [c[1] for c in h.calls] == ["send_message"]


@pytest.mark.parametrize("target,service", [("notify.mobile_app_pixel", "mobile_app_pixel"), ("notify.pixel", "send_message")])
async def test_a_refused_link_still_delivers_exactly_once(monkeypatch, target, service):
    h = House(monkeypatch, entities=PIXEL_ENTITY, phones=[PIXEL], refuses=lambda _s, data: "data" in data)
    await h.send(target)
    assert [c[1] for c in h.calls] == [service] and len(h.refused) == 1
    assert h.calls[0][2]["message"] == "Sam arrived" and "data" not in h.calls[0][2]
    assert h.counted == ["alert_link_refused"]


async def test_a_count_that_fails_never_sends_an_alarm_twice(monkeypatch):
    h = House(monkeypatch, entities=PIXEL_ENTITY, phones=[PIXEL])
    monkeypatch.setattr(T, "bump", MagicMock(side_effect=RuntimeError("no report")))
    for target in ("notify.pixel", "notify.mobile_app_pixel", ""):
        h.calls.clear()
        await h.send(target)
        assert [c[1] for c in h.calls] == ["mobile_app_pixel"], target


async def test_a_target_that_is_really_down_still_fails(monkeypatch):
    h = House(monkeypatch, refuses=lambda _s, _d: True)
    with pytest.raises(PC.FollowNotifyNotSent) as e:
        await h.send("notify.mobile_app_pixel")
    assert e.value.code == "send_failed" and h.calls == [] and "alert_link_sent" not in h.counted


@pytest.mark.parametrize("target,email,entities,extra", [
    ("notify.gmail_home", "me@example.com", {}, {"target": "me@example.com"}),
    ("notify.smtp_home", "", {"notify.smtp_home": ("smtp", None)}, {"entity_id": "notify.smtp_home"}),
    ("notify.letters", "", {"notify.letters": ("smtp", None)}, {"entity_id": "notify.letters"}),     # mail by its integration
])
async def test_a_mail_gets_the_full_address_once_on_its_last_line(monkeypatch, target, email, entities, extra):
    h = House(monkeypatch, services=("gmail_home",), entities=entities)
    await h.send(target, email)
    (call,) = h.calls
    assert call[2] == {"title": "PadSpan", "message": f"Sam arrived\n{OUTSIDE}{GUESTS}", **extra}
    assert h.asked == [{"allow_internal": False, "prefer_external": True}], "never the house's inside address"


async def test_a_mail_with_no_address_from_outside_has_no_link(monkeypatch):
    h = House(monkeypatch, services=("smtp_home",), outside=None)
    await h.send("notify.smtp_home")
    assert h.calls == [("notify", "smtp_home", {"title": "PadSpan", "message": "Sam arrived"})] and h.counted == []


@pytest.mark.parametrize("target,entities,call", [
    ("telegram_bot.send_message", {}, ("telegram_bot", "send_message", {})),
    ("notify.pushover", {}, ("notify", "pushover", {})),
    ("notify.family", {}, ("notify", "family", {})),
    ("notify.ntfy_hall", {"notify.ntfy_hall": ("ntfy", "pixel")}, ("notify", "send_message", {"entity_id": "notify.ntfy_hall"})),
    ("notify.gone", {"notify.gone": ("mobile_app", None)}, ("notify", "send_message", {"entity_id": "notify.gone"})),
])
async def test_nothing_changes_for_the_other_targets(monkeypatch, target, entities, call):
    h = House(monkeypatch, services=("pushover", "family", "mobile_app_pixel"), entities=entities, phones=[PIXEL])
    await h.send(target)
    assert h.calls == [(call[0], call[1], {"title": "PadSpan", "message": "Sam arrived", **call[2]})] and h.counted == []


async def test_who_is_picked_with_no_target_is_as_it_was(monkeypatch):
    """Mail first, else the first there is: the link changes what is sent, never to whom."""
    h = House(monkeypatch, services=("pushover", "mobile_app_pixel", "smtp_home"))
    assert await h.send("") == "smtp_home" and [c[1] for c in h.calls] == ["smtp_home"]
    h = House(monkeypatch, services=("mobile_app_pixel", "pushover"))
    assert await h.send("") == "mobile_app_pixel" and h.links() == [tap(GUESTS)]


async def test_a_registry_that_fails_never_costs_the_alert(monkeypatch):
    h = House(monkeypatch, entities=PIXEL_ENTITY, phones=[PIXEL])
    from homeassistant.helpers import entity_registry as er
    monkeypatch.setattr(er, "async_get", MagicMock(side_effect=RuntimeError("not ready")))
    await h.send("notify.pixel")
    assert [c[1] for c in h.calls] == ["send_message"]


@pytest.mark.parametrize("admin_only,admin,linked", [
    (True, False, False),      # known to be no administrator: the page would not open
    (True, True, True),
    (True, None, True),        # who it is isn't known: it stays
    (False, False, True),      # everyone may open PadSpan
])
@pytest.mark.parametrize("target", ["notify.mobile_app_pixel", "notify.pixel"])
async def test_administrators_only_leaves_the_link_out_for_someone_who_is_none(monkeypatch, target, admin_only, admin, linked):
    h = House(monkeypatch, entities=PIXEL_ENTITY, phones=[("pixel", "Pixel", admin)], settings={"panels_admin_only": admin_only})
    await h.send(target)
    assert len(h.calls) == 1 and h.links() == [tap(GUESTS) if linked else None]


# ── where each alert goes ───────────────────────────────────────────────────

class Ids:
    """The device registry: a device's PadSpan ID by its key."""
    def __init__(self, **ids):
        self.ids = ids

    def resolve(self, key):
        return self.ids.get(key)


async def _follow(monkeypatch, key=KEY, reg=None):
    """One device arriving, leaving and moving, its alerts sent to a phone."""
    h = House(monkeypatch)
    coord = _make_coordinator({ADDR: {"on_arrive": True, "on_depart": True, "on_room_change": True,
                                      "notify_service": "notify.mobile_app_pixel"}})
    h.hass.data[DOMAIN] = {**coord.hass.data[DOMAIN], **h.hass.data[DOMAIN], DATA_DEVICE_REGISTRY: reg}
    coord.hass = h.hass
    obj = {"user_label": "Keys", "room": "Hall", "address": ADDR}
    coord._known_objs = {key: obj}
    await coord._run_automations({key}, set(), {key: obj}, now=1000.0)
    await coord._run_automations(set(), {key}, {key: obj}, now=2000.0)
    coord._pending_room_changes = [(key, "Hall", "Kitchen")]
    await coord._process_room_alerts(3000.0, {key: obj})
    return h


async def test_arrived_left_and_moved_open_follow_on_that_device(monkeypatch):
    """By its PadSpan ID: its key is its Bluetooth address, and the link goes out of the house."""
    h = await _follow(monkeypatch, reg=Ids(**{KEY: PID}))
    assert [c[2]["title"] for c in h.calls] == ["PadSpan: Keys arrived", "PadSpan: Keys left", "PadSpan: Keys moved"]
    assert h.links() == [tap(FOLLOW)] * 3 and ADDR not in json.dumps(h.calls)
    # No ID for it: its key then, as ?follow= has always taken it.
    for reg in (None, Ids()):
        h = await _follow(monkeypatch, reg=reg)
        assert h.links() == [tap("/padspan-ha?follow=ble%3AAA%3ABB%3ACC%3ADD%3AEE%3AFF")] * 3


async def test_a_phones_bluetooth_key_never_leaves_in_a_link(monkeypatch):
    """An IRK phone's object key IS its secret Bluetooth key: with it anyone can follow the phone."""
    secret = "irk:00112233445566778899aabbccddeeff"
    h = await _follow(monkeypatch, key=secret, reg=Ids(**{secret: PID}))
    assert h.links() == [tap(FOLLOW)] * 3
    h = await _follow(monkeypatch, key=secret, reg=Ids())
    assert h.links() == [tap("/padspan-ha?view=follow")] * 3 and "00112233" not in json.dumps(h.calls)


async def test_a_page_that_cannot_be_built_never_costs_an_alert(monkeypatch):
    """The page is worked out before the sender's own guard: an error there lost the alarm, unsent."""
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")
    h = await _follow(monkeypatch, reg=SimpleNamespace(resolve=MagicMock(side_effect=RuntimeError("not loaded"))))
    assert len(h.calls) == 3 and h.links() == [None] * 3
    h = House(monkeypatch)
    h.alerts_to(("notify.mobile_app_pixel", ""))
    monkeypatch.setattr(AL, "_settings", MagicMock(side_effect=RuntimeError("no settings")))
    sends = {"leak": lambda: FL._async_say(h.hass, "binary_sensor.sink", "latched", 1_791_938_025.0, {"device_class": "moisture"}),
             "beacon": lambda: RB.BeaconEngine._tell_tag_off(SimpleNamespace(hass=h.hass, _rid=lambda: "1"), "Hall"),
             "vacation": lambda: VM.async_notify_turned_off(h.hass, {"how": "reset"}, 1_791_938_025.0)}
    for name, send in sends.items():
        h.calls.clear()
        await send()
        assert len(h.calls) == 1 and h.links() == [None], name
    assert len(h.notes) == 1 and "[Open in PadSpan]" not in h.notes[0][1]


async def test_the_test_button_carries_the_link_an_alert_would(monkeypatch):
    h = House(monkeypatch)
    h.hass.data[DOMAIN][DATA_DEVICE_REGISTRY] = Ids(**{KEY: PID})
    conn = MagicMock()
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 1, "service": "notify.mobile_app_pixel", "key": KEY})
    assert h.links() == [tap(FOLLOW)] and h.counted == ["alert_link_sent", "follow_test_sent"]
    await ws_notify.ws_notify_test(h.hass, conn, {"id": 2, "service": "notify.mobile_app_pixel"})
    assert h.links()[1] == tap("/padspan-ha?view=follow")


@pytest.mark.parametrize("on,page", [(True, "/padspan-lights"), (False, "/padspan-ha?view=overview")])
async def test_an_alarm_and_vacation_mode_open_the_atlas(monkeypatch, on, page):
    monkeypatch.setattr(WO, "_entity_area_name", lambda _h, _e: "Kitchen")
    h = House(monkeypatch, services=("mobile_app_pixel", "smtp_home"), settings={"lights_panel_enabled": on})
    h.alerts_to(("notify.mobile_app_pixel", ""), ("notify.smtp_home", "me@example.com"))
    for what in ("latched", "reset", "still", "ended"):
        assert await FL._async_say(h.hass, "binary_sensor.sink", what, 1_791_938_025.0, {"device_class": "moisture"})
    assert len(h.calls) == 8 and h.links()[::2] == [tap(page)] * 4
    assert all(c[2]["message"].endswith(f"\n{OUTSIDE}{page}") for c in h.calls[1::2])
    h.calls.clear()
    assert await VM.async_notify_turned_off(h.hass, {"how": "reset"}, 1_791_938_025.0)
    assert h.links()[0] == tap(page)
    assert h.notes[0][1].endswith(f"\n\n[Open in PadSpan]({page})")


@pytest.mark.parametrize("on,page", [(True, "/padspan-lights?card=robovac&robot=2"),
                                     (False, "/padspan-ha?view=overview&card=robovac&robot=2")])
async def test_the_beacon_that_fell_off_opens_that_robovacs_card(monkeypatch, on, page):
    h = House(monkeypatch, settings={"lights_panel_enabled": on})
    h.alerts_to(("notify.mobile_app_pixel", ""))
    await RB.BeaconEngine._tell_tag_off(SimpleNamespace(hass=h.hass, _rid=lambda: "2"), "Hall")
    assert h.links() == [tap(page)]


async def test_a_guest_notice_opens_guests(monkeypatch):
    h = House(monkeypatch)
    stay = {"id": "gs_1", "opts": {"notify_target": "notify.mobile_app_pixel"}}
    assert await G._async_notify(h.hass, stay, "PadSpan: Sam arrived", "Sam (Guest tag 1) arrived.")
    assert h.links() == [tap(GUESTS)] and h.notes == []
    assert await G._async_notify(h.hass, {"id": "gs_1", "opts": {}}, "PadSpan: Sam left", "Sam left.")
    assert h.notes == [("PadSpan: Sam left", f"Sam left.\n\n[Open in PadSpan]({GUESTS})")] and len(h.calls) == 1


async def _yesterday(monkeypatch, target, **kw):
    h = House(monkeypatch, **kw)
    h.hass.config.time_zone = "UTC"
    h.settings.update(yesterday_home_target=target, yesterday_home_lines=[])
    h.hass.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data=h.settings, async_set=AsyncMock())
    now = 1_800_000_000.0
    day, start, end = PC.yesterday_window(h.hass, now)
    await PC.async_send_yesterday_home(h.hass, day, [], now)
    return h, PC.yesterday_page(start, end)


async def test_yesterday_at_home_opens_traceback_on_its_day_and_says_its_link_once(monkeypatch):
    h, page = await _yesterday(monkeypatch, "notify.mobile_app_pixel")
    assert h.links() == [tap(page)] and h.calls[0][2]["message"].count(page) == 1
    h, page = await _yesterday(monkeypatch, "notify.smtp_home", services=("smtp_home",))
    message = h.calls[0][2]["message"]
    assert message.endswith(f"Traceback for the day: {OUTSIDE}{page}") and message.count(page) == 1
    h, page = await _yesterday(monkeypatch, "")
    assert h.calls == [] and h.notes[0][1].endswith(f"Traceback for the day: [Open in PadSpan]({page})")


def test_the_test_in_manage_says_its_device_too():
    """Manage → Events' Test Notification; Follow's Send Test is RUN below (test-sends-key)."""
    src = (_WWW / "views" / "manage.js").read_text(encoding="utf-8")
    assert "const payload = { service: svc || undefined, key: obj.key || addr };" in src


def test_tell_a_person_has_no_link():
    src = (_ROOT / "custom_components" / "padspan_ha" / "tell.py").read_text(encoding="utf-8")
    assert "link=" not in src


def test_the_report_takes_the_two_words_and_nothing_about_the_alert():
    assert T.event_allowed("alert_link_sent") and T.event_allowed("alert_link_refused")
    assert not T.event_allowed("alert_link_sent:guests")


# ── the pages open, on load and while PadSpan is open ───────────────────────

@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "alert_links.mjs"), str(_WWW)], capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", [
    "load-guests", "open-guests", "open-guests-again", "open-after-load", "unrelated-route", "other-page", "unknown-view",
    "not-there", "tab", "follow", "follow-by-id", "follow-old-link", "test-sends-key"])
def test_the_panel_follows_the_link(run, case):
    assert run.get(case) is True, json.dumps(run.get(case), indent=2)
