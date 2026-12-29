# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The iPhone key reader's commands (ws_key_reader.py): a reader says hello, PadSpan waits for a phone (armed) or
not, a key the reader read is offered only while armed, kept 30 minutes and ten at most, and saved the way the key
reader's steps save one (ws_irk.add_key, ws_objects.set_label, ws_settings.add_carried), with an existing person, a
new one or none. The key is in no answer, no event and no log line."""

from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import re
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import voluptuous as vol

from custom_components.padspan_ha import ws_backup, ws_irk, ws_key_reader as KR, ws_objects, ws_settings
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.device_registry import key_padspan_id
from custom_components.padspan_ha.device_tracker import tracker_unique_id
from custom_components.padspan_ha.private_ble_resolver import _parse_irk

_CC = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
# Bluetooth Core Spec, Vol 3 Part H, Appendix D.7: this key makes this rotating address.
_KEY = "ec0234a357c8ad05341010a60a397d9b"
_RPA = "70:81:94:0D:FB:AA"
_OTHER = "00112233445566778899aabbccddeeff"
_SECRETS = (_KEY, bytes(reversed(bytes.fromhex(_KEY))).hex(), _KEY.upper(), _OTHER)


class _Clock:
    def __init__(self) -> None:
        self.t = 1_800_000_000.0

    def __call__(self) -> float:
        return self.t


class _People:
    """Home Assistant's person storage collection, as ws_key_reader uses it."""

    def __init__(self, items=None) -> None:
        self.data = dict(items or {})
        self.created, self.updated = [], []

    async def async_create_item(self, data):
        item = {"id": re.sub(r"\W", "_", data["name"].lower()), **data}
        self.data[item["id"]] = item
        self.created.append(data)
        return item

    async def async_update_item(self, item_id, data):
        self.data[item_id] = {**self.data[item_id], **data}
        self.updated.append((item_id, data))
        return self.data[item_id]


class _Reg:
    """The entity registry: PadSpan's trackers by unique_id, the persons, and the entities by entity id."""

    def __init__(self) -> None:
        self.trackers: dict[str, str] = {}
        self.persons: dict[str, str] = {}          # entity_id -> the collection's item id
        self.entities: dict = {}                   # no irk-capture board (tests/test_key_reader_boards.py has them)

    def async_get_entity_id(self, domain, platform, unique_id):
        if domain == "device_tracker" and platform == DOMAIN:
            return self.trackers.get(unique_id)
        if domain == "person":
            return next((e for e, u in self.persons.items() if u == unique_id), None)
        return None

    def async_get(self, entity_id):
        u = self.persons.get(entity_id)
        return SimpleNamespace(entity_id=entity_id, unique_id=u, platform="person") if u else None


class _Files:
    """Home Assistant's .storage for the stores made while a test runs (the asks' own, ws_key_reader.PENDING_STORE_KEY):
    {key: data}, kept across a restart. `fail` makes every write fail as a full disk does, `unreadable` every read as
    a file that cannot be opened, and `slow` gives the loop that many turns inside each write, as the executor's write
    and its read-back do."""

    def __init__(self) -> None:
        self.data: dict = {}
        self.fail = False
        self.unreadable = False
        self.slow = 0

    def store(self, hass, version, key):
        files = self

        class _Store:
            async def async_load(self):
                if files.unreadable:
                    raise OSError(5, "Input/output error")
                return json.loads(json.dumps(files.data[key])) if key in files.data else None

            async def async_save(self, data):
                try:
                    await self._async_write_data({"version": version, "key": key, "data": data})
                except OSError:
                    return                                 # Home Assistant logs a failed write and returns

            async def _async_write_data(self, envelope):   # Home Assistant's own name: SafeStore watches it
                for _ in range(files.slow):
                    await asyncio.sleep(0)
                if files.fail:
                    raise OSError(28, "No space left on device")
                files.data[key] = json.loads(json.dumps(envelope["data"]))
        return _Store()


def _asks(rig) -> dict:
    """The asks as their own file holds them, the same as this start holds them in memory."""
    held = rig.hass.data[DOMAIN].get(KR._DATA_PENDING)
    on_file = rig.files.data.get(KR.PENDING_STORE_KEY, {})
    assert (dict(held.asks) if held is not None else {}) == on_file
    return on_file


@pytest.fixture
def rig(monkeypatch):
    clock = _Clock()
    files = _Files()
    monkeypatch.setattr(KR, "Store", files.store)
    monkeypatch.setattr(KR, "_now", clock)
    settings = SimpleNamespace(data={"irk_devices": [], "followed_addrs": [], "atlas_3d_carries": {}})

    async def _set(**kw):
        settings.data.update(kw)
    settings.async_set = _set
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: settings}}
    people = _People({"sam": {"id": "sam", "name": "Sam", "device_trackers": ["device_tracker.sams_old"]}})
    # As Home Assistant 2026.12 keeps it (person.PersonData); test_people_from_either_way_home_assistant_keeps_them
    # holds the older tuple.
    hass.data["person"] = SimpleNamespace(entity_component=MagicMock(), storage_collection=people,
                                          yaml_collection=MagicMock())
    states = {"person.sam": SimpleNamespace(entity_id="person.sam", state="home", attributes={})}
    hass.states.get = lambda e: states.get(e)
    hass.states.async_all = lambda domain=None: []
    events = []
    hass.bus.async_fire = lambda name, data=None: events.append((name, dict(data or {})))
    timers = []

    def _later(delay, cb):
        h = SimpleNamespace(delay=delay, cb=cb, cancelled=False)
        h.cancel = lambda: setattr(h, "cancelled", True)
        timers.append(h)
        return h
    hass.loop.call_later = _later
    # The air: the visitor's phone is heard (its rotating address is in the live cache).
    ads = [{"address": _RPA, "name": "", "rssi": -60, "manufacturer_data": {}}]
    ble = SimpleNamespace(get_snapshot=lambda **kw: {"advertisements": list(ads)})
    monkeypatch.setattr(ws_irk, "get_bluetooth_live", lambda h: ble)
    # As PrivateBLEResolver.async_load: the other sources first (Private BLE Device and the rest: resolver.sources),
    # then PadSpan's key store; each key once, in either byte order, by the id its first source gives it.
    resolver = SimpleNamespace(_devices=[], device_count=0, sources=[])

    async def _load():
        devices = []
        for r in [*resolver.sources, *settings.data["irk_devices"]]:
            b = _parse_irk(r["irk_hex"])
            if b is not None and not any(d["irk_bytes"] in (b, b[::-1]) for d in devices):
                devices.append({"name": r["name"], "irk_bytes": b, "canonical_id": f"irk:{b.hex()}"})
        resolver._devices = devices
    resolver.async_load = _load

    async def _get(h):
        return resolver
    monkeypatch.setattr(ws_irk, "_get_ble_resolver", _get)
    labels = []

    async def _label(h, address, label):
        labels.append((address, label))
        return {"ok": True, "address": address, "label": label, "padspan_id": "ps_visitor"}
    monkeypatch.setattr(KR, "set_label", _label)
    reg = _Reg()
    reg.persons["person.sam"] = "sam"
    from homeassistant.helpers import entity_registry as er_mod
    monkeypatch.setattr(er_mod, "async_get", lambda h: reg, raising=False)

    backups = []

    async def _backup(h, note, keys, **kw):
        backups.append((note, keys, kw))
        return None if backups_fail else f"bk_{len(backups)}"
    backups_fail = False
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    out = SimpleNamespace(hass=hass, clock=clock, settings=settings, people=people, states=states, events=events,
                          timers=timers, ads=ads, labels=labels, reg=reg, resolver=resolver, backups=backups,
                          files=files)

    def _fail(on=True):
        nonlocal backups_fail
        backups_fail = on
    out.fail_backups = _fail
    return out


async def _ws(handler, hass, **msg):
    conn = MagicMock()
    conn.result, conn.error = None, None
    conn.send_result = lambda i, r: setattr(conn, "result", r)
    conn.send_error = lambda i, code, *a, **kw: setattr(conn, "error", (code, a[0] if a else kw.get("message")))
    # Validated, and its defaults filled, by the command's own schema, as Home Assistant does.
    full = vol.Schema(handler.ws_schema)({"type": handler.ws_schema["type"], **msg})
    await handler(hass, conn, {"id": 1, **full})
    return conn


def _no_key_in(*things) -> None:
    text = json.dumps(things, default=repr).lower()
    for s in _SECRETS:
        assert s.lower() not in text


async def _armed_offer(rig, key=_KEY, hint="Kim's iPhone"):
    assert (await _ws(KR.ws_key_reader_arm, rig.hass)).error is None
    return await _ws(KR.ws_irk_offer, rig.hass, irk_hex=key, name_hint=hint, source="iphone_reader",
                     reader_name="Hall reader")


# ── admin only, registered, documented ──────────────────────────────────────

def test_every_command_is_admin_only_registered_and_in_the_manual():
    src = (_CC / "ws_key_reader.py").read_text(encoding="utf-8")
    cmds = re.findall(r'"type": "padspan_ha/([a-z_]+)"', src)
    assert cmds == ["key_reader_hello", "key_reader_arm", "key_reader_disarm", "key_reader_state", "irk_offer",
                    "irk_offer_text", "irk_offer_save", "irk_offer_discard"]
    for chunk in src.split("@websocket_api.websocket_command(")[1:]:
        head = chunk[:chunk.index("async def")]
        assert "@websocket_api.require_admin" in head and "@websocket_api.async_response" in head
    assert [f.__name__ for f in KR.WS_COMMANDS] == [f"ws_{c}" for c in cmds]
    reg = (_CC / "websocket.py").read_text(encoding="utf-8")
    assert "from .ws_key_reader import WS_COMMANDS as _key_reader_commands" in reg
    manual = (_CC.parents[1] / "docs" / "manual" / "D-for-developers.md").read_text(encoding="utf-8")
    de = (_CC.parents[1] / "docs" / "manual" / "de" / "D-for-developers.md").read_text(encoding="utf-8")
    for c in cmds:
        assert f"`padspan_ha/{c}` |" in manual and f"padspan_ha/{c}" in de, c


def test_the_save_is_the_key_reader_steps_own_and_no_second_copy():
    """One save: irk_add's (add_key), object_label_set's (set_label) and the steps' linkKey carry (add_carried)."""
    src = (_CC / "ws_key_reader.py").read_text(encoding="utf-8")
    assert ("from .ws_irk import KeyRefused, _irk_capture_devices, _looks_like_a_beacon_uuid, add_key, best_key_reading, "
            "known_keys") in src
    assert "from .ws_objects import set_label" in src and "from .ws_settings import add_carried" in src
    assert "irk_devices" not in src and "atlas_3d_carries" not in src and "followed_addrs" not in src
    irk = (_CC / "ws_irk.py").read_text(encoding="utf-8")
    body = irk[irk.index("async def ws_irk_add("):irk.index("@websocket_api.websocket_command", irk.index("async def ws_irk_add("))]
    assert "await add_key(hass," in body and "irk_devices" not in body
    obj = (_CC / "ws_objects.py").read_text(encoding="utf-8")
    body = obj[obj.index("async def ws_object_label_set("):obj.index("async def set_label(")]
    assert "await set_label(hass," in body


# ── hello, armed and disarmed ───────────────────────────────────────────────

async def test_a_reader_is_listed_for_three_minutes_after_its_hello(rig):
    c = await _ws(KR.ws_key_reader_hello, rig.hass, reader_name="Hall reader", version="1.0", profile_ok=True,
                  profile_expires="2026-12-27T18:00:00+00:00")
    assert c.result == {"armed": False, "armed_until": None}
    st = (await _ws(KR.ws_key_reader_state, rig.hass)).result
    assert st["readers"] == [{"reader_name": "Hall reader", "last_seen_s": 0, "profile_ok": True,
                              "profile_expires": "2026-12-27T18:00:00+00:00"}]
    rig.clock.t += 179
    assert len((await _ws(KR.ws_key_reader_state, rig.hass)).result["readers"]) == 1
    rig.clock.t += 2
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["readers"] == []


async def test_arm_answers_until_fires_the_event_and_ends_by_itself(rig):
    c = await _ws(KR.ws_key_reader_arm, rig.hass, minutes=5)
    assert c.error is None and c.result["armed_until"].startswith("2027-01-15T")
    assert rig.events == [("padspan_key_reader", {"state": "armed", "until": c.result["armed_until"]})]
    st = (await _ws(KR.ws_key_reader_state, rig.hass)).result
    assert st["armed"] is True and st["armed_until"] == c.result["armed_until"] and st["offers"] == []
    # Home Assistant's timer ends it: the service is told.
    assert rig.timers[-1].delay == 300
    rig.clock.t += 300
    rig.timers[-1].cb()
    assert rig.events[-1] == ("padspan_key_reader", {"state": "disarmed"})
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["armed"] is False


async def test_arm_defaults_to_ten_minutes_and_keeps_to_one_to_thirty():
    schema = vol.Schema(KR.ws_key_reader_arm.ws_schema)
    assert schema({"type": "padspan_ha/key_reader_arm"})["minutes"] == 10
    for bad in (0, 31, "ten"):
        with pytest.raises(vol.Invalid):
            schema({"type": "padspan_ha/key_reader_arm", "minutes": bad})


async def test_disarm_answers_nothing_fires_the_event_and_cancels_the_timer(rig):
    await _ws(KR.ws_key_reader_arm, rig.hass)
    c = await _ws(KR.ws_key_reader_disarm, rig.hass)
    assert c.result == {} and rig.events[-1] == ("padspan_key_reader", {"state": "disarmed"})
    assert rig.timers[-1].cancelled
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["armed"] is False


async def test_an_offer_while_disarmed_is_refused_and_kept_nowhere(rig, caplog):
    caplog.set_level(logging.DEBUG)
    c = await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY, source="iphone_reader")
    assert c.error[0] == "not_armed" and c.result is None
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"] == []
    assert rig.events == []
    _no_key_in(c.error, caplog.text)
    # Armed once, then disarmed: refused again.
    await _ws(KR.ws_key_reader_arm, rig.hass)
    await _ws(KR.ws_key_reader_disarm, rig.hass)
    assert (await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY, source="iphone_reader")).error[0] == "not_armed"
    # And once its minutes are past, though the timer has not run yet.
    await _ws(KR.ws_key_reader_arm, rig.hass, minutes=1)
    rig.clock.t += 61
    assert (await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY, source="iphone_reader")).error[0] == "not_armed"


# ── offers ──────────────────────────────────────────────────────────────────

async def test_an_offer_is_read_like_irk_validate_and_never_says_the_key(rig, caplog):
    caplog.set_level(logging.DEBUG)
    # Sent reversed, as a log may hold it: read the way that resolves the phone heard now.
    c = await _armed_offer(rig, key=bytes(reversed(bytes.fromhex(_KEY))).hex())
    assert c.error is None
    oid = c.result["offer_id"]
    assert c.result == {"offer_id": oid, "matched_count": 1, "verified": True}
    assert rig.events[-1] == ("padspan_key_reader", {"state": "offer", "offer_id": oid, "name_hint": "Kim's iPhone",
                                                     "matched_count": 1, "source": "iphone_reader", "board_id": None})
    st = (await _ws(KR.ws_key_reader_state, rig.hass)).result
    assert st["offers"] == [{"offer_id": oid, "name_hint": "Kim's iPhone", "matched_count": 1, "verified": True,
                             "age_s": 0, "source": "iphone_reader", "board_id": None}]
    # Kept as read: PadSpan's resolver tries both byte orders (private_ble_resolver._address_matches_irk).
    assert rig.hass.data[DOMAIN][KR.DATA_KEY_READER]["offers"][oid]["irk"].hex() in (_SECRETS[0], _SECRETS[1])
    _no_key_in(c.result, st, rig.events, caplog.text)
    assert not rig.settings.data["irk_devices"], "an offer saved nothing"


async def test_the_same_key_again_is_the_same_offer(rig):
    first = (await _armed_offer(rig)).result["offer_id"]
    again = await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY.upper(), source="iphone_reader")
    assert again.result["offer_id"] == first
    assert len((await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"]) == 1


async def test_a_key_not_heard_now_is_offered_unverified_and_one_already_saved_says_as_what(rig):
    rig.ads.clear()
    c = await _armed_offer(rig)
    assert c.result["verified"] is False and c.result["matched_count"] == 0 and "already_saved_as" not in c.result
    rig.settings.data["irk_devices"] = [{"name": "Kim's iPhone", "irk_hex": _OTHER}]
    await rig.resolver.async_load()
    rig.clock.t += 1
    c2 = await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_OTHER, source="iphone_reader")
    assert c2.result["already_saved_as"] == "Kim's iPhone"
    st = (await _ws(KR.ws_key_reader_state, rig.hass)).result
    assert [o.get("already_saved_as") for o in st["offers"]] == ["Kim's iPhone", None]
    _no_key_in(c.result, c2.result, st)


async def test_what_is_no_key_is_refused(rig):
    await _ws(KR.ws_key_reader_arm, rig.hass)
    assert (await _ws(KR.ws_irk_offer, rig.hass, irk_hex="not a key", source="iphone_reader")).error[0] == "invalid"
    with pytest.raises(vol.Invalid):
        vol.Schema(KR.ws_irk_offer.ws_schema)({"type": "padspan_ha/irk_offer", "irk_hex": _KEY, "source": "esp32"})


async def test_an_offer_waits_thirty_minutes(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    rig.clock.t += 30 * 60
    assert [o["offer_id"] for o in (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"]] == [oid]
    rig.clock.t += 1
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"] == []
    assert not rig.hass.data[DOMAIN][KR.DATA_KEY_READER]["offers"], "its key went with it"
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone")
    assert c.error[0] == "not_found" and not rig.settings.data["irk_devices"]


async def test_ten_offers_at_most_the_oldest_dropped(rig):
    await _ws(KR.ws_key_reader_arm, rig.hass, minutes=30)
    ids = []
    for i in range(11):
        rig.clock.t += 1
        ids.append((await _ws(KR.ws_irk_offer, rig.hass, irk_hex=f"{i:02x}" * 16, source="iphone_reader")).result["offer_id"])
    held = (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"]
    assert len(held) == 10 and ids[0] not in {o["offer_id"] for o in held}
    assert [o["offer_id"] for o in held] == ids[:0:-1]           # newest first


async def test_discard_drops_the_offer_and_its_key(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_discard, rig.hass, offer_id=oid)
    assert c.error is None and c.result == {"discarded": True}
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"] == []
    assert (await _ws(KR.ws_irk_offer_discard, rig.hass, offer_id=oid)).result == {"discarded": False}
    assert (await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim")).error[0] == "not_found"


# ── save ────────────────────────────────────────────────────────────────────

def _tracker_for(rig, eid="device_tracker.kims_iphone"):
    rig.reg.trackers[tracker_unique_id(key_padspan_id(f"irk:{_KEY}"))] = eid
    return eid


async def test_save_with_an_existing_person(rig, caplog):
    caplog.set_level(logging.DEBUG)
    oid = (await _armed_offer(rig)).result["offer_id"]
    tracker = _tracker_for(rig)
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.error is None
    assert c.result == {"saved_as": "Kim's iPhone", "padspan_id": "ps_visitor", "person_entity_id": "person.sam",
                        "verified": True, "already": False, "tracker": "added", "could_not": []}
    # PadSpan's settings (its key store) backed up first, in a slot of their own.
    assert rig.backups == [("Before saving a phone's key from the key reader",
                            ["padspan_ha.settings", "padspan_ha.key_reader_pending"],
                            {"slot": "key_reader", "slot_keep": 3})]
    # Into PadSpan's own key store, followed, named, carried: as the key reader's steps save one.
    assert rig.settings.data["irk_devices"] == [{"name": "Kim's iPhone", "irk_hex": _KEY, "via": "key_reader"}]
    assert rig.settings.data["followed_addrs"] == [f"IRK:{_KEY.upper()}"]
    assert rig.labels == [(f"irk:{_KEY}", "Kim's iPhone")]
    assert rig.settings.data["atlas_3d_carries"] == {"person.sam": [f"irk:{_KEY}"]}
    # The person keeps its trackers and gets this one.
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old", tracker]
    assert (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"] == []
    _no_key_in(c.result, rig.events, caplog.text, rig.people.updated)


async def test_save_with_a_new_person(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    rig.reg.persons["person.kim"] = "kim"            # the entity Home Assistant makes for the new person
    tracker = _tracker_for(rig)
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", new_person_name="Kim")
    assert c.error is None and c.result["person_entity_id"] == "person.kim" and c.result["could_not"] == []
    assert rig.people.created == [{"name": "Kim", "device_trackers": []}]
    assert rig.people.data["kim"]["device_trackers"] == [tracker]
    assert rig.settings.data["atlas_3d_carries"] == {"person.kim": [f"irk:{_KEY}"]}


async def test_save_with_nobody(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Hall tablet", follow=False)
    assert c.error is None
    assert c.result == {"saved_as": "Hall tablet", "padspan_id": "ps_visitor", "person_entity_id": None,
                        "verified": True, "already": False, "tracker": "", "could_not": []}
    assert rig.settings.data["irk_devices"] == [{"name": "Hall tablet", "irk_hex": _KEY, "via": "key_reader"}]
    assert rig.settings.data["followed_addrs"] == [] and rig.settings.data["atlas_3d_carries"] == {}
    assert not rig.people.created and not rig.people.updated


async def test_a_tracker_not_made_yet_goes_to_the_person_once_it_is_made(rig):
    """The tracker is made when the phone is first heard (device_tracker.py), maybe days later or after a restart:
    the person gets it then (tracker_made, from the tracker's own async_added_to_hass), once, and nothing waits."""
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.error is None and c.result["could_not"] == [] and c.result["tracker"] == "when_heard"
    assert rig.settings.data["atlas_3d_carries"] == {"person.sam": [f"irk:{_KEY}"]}
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old"]
    assert _asks(rig) == {f"irk:{_KEY}": "person.sam"}
    # Another tracker made: nothing for it.
    await KR.tracker_made(rig.hass, f"irk:{_OTHER}", "device_tracker.someone_else")
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old"] and not rig.people.updated
    # This key's tracker made: the person gets it, every tracker kept, and it is asked for no more.
    await KR.tracker_made(rig.hass, f"IRK:{_KEY.upper()}", "device_tracker.kims_iphone")
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old", "device_tracker.kims_iphone"]
    assert _asks(rig) == {}
    await KR.tracker_made(rig.hass, f"irk:{_KEY}", "device_tracker.kims_iphone_2")
    assert len(rig.people.updated) == 1


async def test_the_latest_save_of_a_key_decides_whose_tracker_it_is(rig):
    """A Save leaves an ask only for its own person: the next Save of the same key takes an earlier one off, whoever
    it picks (nobody, or a person given the tracker at once), and so does the key leaving PadSpan's key store. The
    tracker made later, or added again at a restart, goes to no person the owner no longer asks for."""
    async def save(**kw):
        rig.clock.t += 1
        oid = (await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY, source="iphone_reader")).result["offer_id"]
        c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, **kw)
        assert c.error is None, c.error
        return c.result

    async def save_for_sam():
        assert (await save(name="Kim's iPhone", person_entity_id="person.sam"))["tracker"] == "when_heard"
        assert _asks(rig) == {f"irk:{_KEY}": "person.sam"}

    await _ws(KR.ws_key_reader_arm, rig.hass)
    # Saved for Sam, then again as the hall tablet, for nobody.
    await save_for_sam()
    assert (await save(name="Hall tablet"))["tracker"] == ""
    assert _asks(rig) == {}
    # Saved for Sam, then again for Kim, who gets the tracker at once (PadSpan has it now).
    await save_for_sam()
    rig.reg.persons["person.kim"] = "kim"
    tracker = _tracker_for(rig)
    assert (await save(name="Kim's iPhone", new_person_name="Kim"))["tracker"] == "added"
    assert _asks(rig) == {}
    rig.reg.trackers.clear()
    # Saved for Sam, then removed from PadSpan's key store (IRK Manager → Remove).
    await save_for_sam()
    assert (await _ws(ws_irk.ws_irk_remove, rig.hass, irk_hex=_KEY)).result == {"ok": True, "removed": 1}
    assert _asks(rig) == {}
    # The tracker made now, or added again at a restart: Sam keeps what he had, and only Kim was given it.
    await KR.tracker_made(rig.hass, f"irk:{_KEY}", tracker)
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old"]
    assert [item for item, _data in rig.people.updated] == ["kim"]


async def test_the_later_tracker_goes_only_to_a_person_who_still_carries_the_key(rig):
    """Who carries what decides at the moment the tracker is made: the key given to someone else in the panel and
    taken off Sam (Live Aboard's People & devices), or Sam renamed, and nobody gets the tracker; the ask goes."""
    from custom_components.padspan_ha import house3d_people
    await _ws(KR.ws_key_reader_arm, rig.hass)
    key = f"irk:{_KEY}"

    async def save_for_sam():
        rig.clock.t += 1
        oid = (await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY, source="iphone_reader")).result["offer_id"]
        c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
        assert c.error is None and c.result["tracker"] == "when_heard"
        assert _asks(rig) == {key: "person.sam"}

    await save_for_sam()
    assert (await _ws(ws_settings.ws_atlas_carries_add, rig.hass, person="person.kim", key=key)).error is None
    rig.settings.data["atlas_3d_carries"] = {"person.kim": [key]}
    await KR.tracker_made(rig.hass, key, "device_tracker.kims_iphone")
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old"] and not rig.people.updated
    assert _asks(rig) == {}
    # Saved for Sam again, then Sam's entity renamed: what he carries moves to the new id, the ask doesn't.
    rig.settings.data["atlas_3d_carries"] = {}
    await save_for_sam()
    assert await house3d_people.async_carries_follow(rig.hass, "person.sam", "person.samuel")
    await KR.tracker_made(rig.hass, key, "device_tracker.kims_iphone")
    assert not rig.people.updated and _asks(rig) == {}


async def test_a_person_who_cannot_carry_the_key_is_not_promised_its_tracker(rig):
    """Sam already carries as many things as settings keeps (CARRIES_MAX_EACH): the Save says it could not give him
    the key, nor the tracker later, and leaves no ask."""
    rig.settings.data["atlas_3d_carries"] = {"person.sam": [f"ble:AA:00:00:00:00:{i:02X}"
                                                           for i in range(ws_settings.CARRIES_MAX_EACH)]}
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.error is None and c.result["could_not"] == ["carries", "tracker"] and c.result["tracker"] == ""
    assert not _asks(rig)


async def test_a_tracker_is_asked_for_only_a_person_made_in_home_assistants_ui(rig):
    """Trackers off, or a person from YAML (no storage item): said, and nothing waits for it."""
    rig.states["person.yaml_pat"] = SimpleNamespace(entity_id="person.yaml_pat", state="home", attributes={})
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Pat's iPhone", person_entity_id="person.yaml_pat")
    assert c.result["could_not"] == ["tracker"] and c.result["tracker"] == ""
    assert not _asks(rig)
    rig.settings.data["irk_devices"] = []
    rig.settings.data["ha_entity_tracker_enabled"] = False
    rig.clock.t += 1
    oid = (await _ws(KR.ws_irk_offer, rig.hass, irk_hex=_KEY, source="iphone_reader")).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.result["could_not"] == ["tracker"] and not _asks(rig)


async def test_a_tracker_not_made_yet_survives_tracker_made_on_a_house_without_any(rig):
    """A house that never saved a key from the reader: every tracker made reads the asks' store, finds none, and
    writes nothing."""
    await KR.tracker_made(rig.hass, f"irk:{_KEY}", "device_tracker.kims_iphone")
    assert not rig.people.updated and KR.PENDING_TRACKERS not in rig.settings.data
    assert not _asks(rig) and KR.PENDING_STORE_KEY not in rig.files.data, "nothing written"


def _restart(rig) -> None:
    """Home Assistant started again: what this start held in memory is gone, the files are kept."""
    rig.hass.data[DOMAIN].pop(KR._DATA_PENDING, None)


async def test_an_upgrade_moves_the_asks_out_of_settings_and_the_tracker_still_goes_to_its_person(rig):
    """0.38.378 kept the asks in settings: at the first start of this version they are in their own store, settings
    no longer holds them, and the tracker made later (after another restart) goes to the person, once."""
    key = f"irk:{_KEY}"
    rig.settings.data.update({KR.PENDING_TRACKERS: {key: "person.sam"}, "atlas_3d_carries": {"person.sam": [key]}})
    await KR.async_load_pending(rig.hass)
    assert _asks(rig) == {key: "person.sam"}
    assert KR.PENDING_TRACKERS not in rig.settings.data, "settings still hold the asks"
    _restart(rig)
    await KR.tracker_made(rig.hass, key, "device_tracker.kims_iphone")
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old", "device_tracker.kims_iphone"]
    assert _asks(rig) == {} and KR.PENDING_TRACKERS not in rig.settings.data


async def test_the_move_loses_nothing_when_its_write_fails_and_the_latest_save_decides(rig):
    """The asks are saved in their own store before settings lose them: a write that fails leaves settings as they
    were, and the next start moves them. A key in both (an update after going back to 0.38.378, which saved the phone
    again for someone else) goes to the one in settings, the latest Save; the store's others stay."""
    key, other, third = f"irk:{_KEY}", f"irk:{_OTHER}", "irk:" + "cd" * 16
    rig.settings.data[KR.PENDING_TRACKERS] = {key: "person.sam", other: "person.kim"}
    rig.files.fail = True
    await KR.async_load_pending(rig.hass)
    assert rig.settings.data[KR.PENDING_TRACKERS] == {key: "person.sam", other: "person.kim"}, "lost on a failed write"
    assert KR.PENDING_STORE_KEY not in rig.files.data
    rig.files.fail = False
    rig.files.data[KR.PENDING_STORE_KEY] = {key: "person.pat", third: "person.lee"}
    _restart(rig)
    await KR.async_load_pending(rig.hass)
    assert _asks(rig) == {key: "person.sam", third: "person.lee", other: "person.kim"}
    assert KR.PENDING_TRACKERS not in rig.settings.data


class _NewEachTime:
    """PadSpan's settings as SettingsStore keeps them: every change makes a new dict and saves it."""

    def __init__(self, data: dict) -> None:
        self.data, self.saved = data, []

    async def async_set(self, **kw):
        self.data = {**self.data, **kw}
        await asyncio.sleep(0)
        self.saved.append(dict(self.data))
        return self.data


async def test_a_setting_saved_while_the_move_saves_is_kept(rig):
    """The move waits for its own store's save (the write and its read-back). A setting saved meanwhile (a stamp at
    start, the panel, a key reader Save) stays, in memory and in what settings save last: only the asks' key goes
    (the review's probe, 2026-12-26)."""
    st = _NewEachTime({"followed_addrs": [], KR.PENDING_TRACKERS: {f"irk:{_KEY}": "person.sam"}})
    rig.hass.data[DOMAIN][DATA_SETTINGS] = st
    rig.files.slow = 3

    async def the_owner_saves_a_setting():
        await asyncio.sleep(0)
        await st.async_set(vacation_mode_enabled=True)

    await asyncio.gather(KR.async_load_pending(rig.hass), the_owner_saves_a_setting())
    assert _asks(rig) == {f"irk:{_KEY}": "person.sam"}, "moved into their own store"
    assert KR.PENDING_TRACKERS not in st.data and st.data.get("vacation_mode_enabled") is True, st.data
    assert KR.PENDING_TRACKERS not in st.saved[-1] and st.saved[-1].get("vacation_mode_enabled") is True


async def test_an_ask_settings_got_again_while_the_move_saved_is_left_for_the_next_start(rig):
    """Settings whose asks changed while the move saved (a restore of a 0.38.378 backup, say) keep them: taken out
    only while they hold what was moved, and moved at the next start."""
    st = _NewEachTime({KR.PENDING_TRACKERS: {f"irk:{_KEY}": "person.sam"}})
    rig.hass.data[DOMAIN][DATA_SETTINGS] = st
    rig.files.slow = 3

    async def a_restore():
        await asyncio.sleep(0)
        await st.async_set(**{KR.PENDING_TRACKERS: {f"irk:{_OTHER}": "person.kim"}})

    await asyncio.gather(KR.async_load_pending(rig.hass), a_restore())
    assert st.data[KR.PENDING_TRACKERS] == {f"irk:{_OTHER}": "person.kim"}
    _restart(rig)
    await KR.async_load_pending(rig.hass)
    assert _asks(rig) == {f"irk:{_KEY}": "person.sam", f"irk:{_OTHER}": "person.kim"}
    assert KR.PENDING_TRACKERS not in st.data


async def test_a_factory_reset_takes_every_ask(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.result["tracker"] == "when_heard" and _asks(rig) == {f"irk:{_KEY}": "person.sam"}
    assert await KR.async_clear_pending(rig.hass) is True
    assert _asks(rig) == {}


async def test_a_factory_reset_empties_a_file_it_cannot_read_and_says_when_it_cannot_empty_one(rig):
    """A file that could not be read is written over (the reset erases it, keys and people with it); one that cannot
    be written raises, so the Factory Reset lists it among its errors instead of saying all went well."""
    rig.files.data[KR.PENDING_STORE_KEY] = {f"irk:{_KEY}": "person.sam"}
    rig.files.unreadable = True
    await KR.async_load_pending(rig.hass)                    # this start could not read it
    assert await KR.async_clear_pending(rig.hass) is True
    assert rig.files.data[KR.PENDING_STORE_KEY] == {}
    rig.files.data[KR.PENDING_STORE_KEY] = {f"irk:{_KEY}": "person.sam"}
    rig.files.fail = True
    with pytest.raises(OSError):
        await KR.async_clear_pending(rig.hass)
    reset = (_CC / "ws_factory_reset.py").read_text(encoding="utf-8").replace("\r\n", "\n")
    step = reset[reset.index("from .ws_key_reader import async_clear_pending"):]
    step = step[:step.index("# ── 9a'.")]
    assert 'errors.append("padspan_ha.key_reader_pending")' in step and "except Exception" in step


def test_padspans_backups_carry_the_asks_and_a_restore_puts_them_back():
    """In every backup of PadSpan's stores, the automatic ones too, once its file exists; a restore writes the file and
    gives the asks held to what it restored (ws_backup: .data)."""
    from custom_components.padspan_ha import ws_common as C
    assert KR.PENDING_STORE_KEY in C._ALL_STORE_KEYS and KR.PENDING_STORE_KEY in C._BACKUP_ONLY_ONCE_WRITTEN
    assert C._DATA_KEY_MAP[KR.PENDING_STORE_KEY] == KR._DATA_PENDING
    p = KR._Pending.__new__(KR._Pending)
    p.asks, p.loaded, p.readable = {}, False, True
    assert not hasattr(p, "data"), "not read yet: a backup reads the file itself"
    p.loaded, p.readable = True, False
    assert not hasattr(p, "data"), "a file that could not be read is never backed up as no asks"
    p.data = {f"irk:{_KEY}": "person.sam", "": "person.x", "irk:x": None}
    assert p.data == {f"irk:{_KEY}": "person.sam"} and p.loaded and p.readable


def test_people_from_either_way_home_assistant_keeps_them():
    """Home Assistant 2026.12's PersonData, and the tuple the versions before keep (yaml, storage, component)."""
    coll = object()
    assert KR._people(SimpleNamespace(data={"person": SimpleNamespace(storage_collection=coll)})) is coll
    assert KR._people(SimpleNamespace(data={"person": (object(), coll, object())})) is coll
    assert KR._people(SimpleNamespace(data={})) is None


async def test_no_backup_nothing_saved(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    rig.fail_backups()
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.error[0] == "backup_failed"
    assert not rig.settings.data["irk_devices"] and not rig.labels and rig.settings.data["atlas_3d_carries"] == {}
    assert [o["offer_id"] for o in (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"]] == [oid]


async def test_a_key_padspan_already_has_is_named_again_and_given_to_its_person(rig):
    """Saving an offer that says already_saved_as: no second key, the name, the carry and the person's tracker."""
    rig.settings.data["irk_devices"] = [{"name": "Old name", "irk_hex": _KEY}]
    await rig.resolver.async_load()
    oid = (await _armed_offer(rig)).result["offer_id"]
    tracker = _tracker_for(rig)
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert c.error is None and c.result["already"] is True and c.result["could_not"] == []
    assert rig.settings.data["irk_devices"] == [{"name": "Old name", "irk_hex": _KEY}]
    assert rig.labels == [(f"irk:{_KEY}", "Kim's iPhone")]
    assert rig.settings.data["atlas_3d_carries"] == {"person.sam": [f"irk:{_KEY}"]}
    assert rig.people.data["sam"]["device_trackers"] == ["device_tracker.sams_old", tracker]


async def test_a_key_saved_from_its_base64_is_the_same_key_named_on_the_id_it_is_tracked_by(rig):
    """A key a PadSpan before 2026-12-29 saved from its base64 (as Home Assistant prints it) is kept as decoded:
    byte-reversed from the hex the reader sends, and tracked by that id. (Since then irk_add reads base64 reversed, as
    Home Assistant does: best_key_reading.) It is the key the offer says PadSpan has: its Save adds no second record,
    and the name, the follow, the carry and the tracker ask all go to the id it is tracked by. The IRK Manager's Remove
    of the key it lists then takes it, and the ask, as a whole."""
    rev = bytes.fromhex(_KEY)[::-1]
    tracked = f"irk:{rev.hex()}"
    rig.settings.data["irk_devices"] = [{"name": "Old name", "irk_hex": rev.hex()}]      # as that PadSpan saved it
    await rig.resolver.async_load()
    offer = (await _armed_offer(rig)).result                      # the hex, as the reader sends it
    assert offer["already_saved_as"] == "Old name"
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=offer["offer_id"], name="Kim's iPhone",
                  person_entity_id="person.sam")
    assert c.error is None and c.result["already"] is True and c.result["could_not"] == []
    assert c.result["tracker"] == "when_heard"
    assert rig.settings.data["irk_devices"] == [{"name": "Old name", "irk_hex": rev.hex()}]
    assert [d["canonical_id"] for d in rig.resolver._devices] == [tracked]
    assert rig.labels == [(tracked, "Kim's iPhone")]
    assert rig.settings.data["followed_addrs"] == [tracked.upper()]
    assert rig.settings.data["atlas_3d_carries"] == {"person.sam": [tracked]}
    assert _asks(rig) == {tracked: "person.sam"}
    removed = await _ws(ws_irk.ws_irk_remove, rig.hass, irk_hex=tracked[4:])
    assert removed.result == {"ok": True, "removed": 1}
    assert rig.settings.data["irk_devices"] == [] and rig.resolver._devices == []
    assert _asks(rig) == {}


async def test_a_key_another_source_tracks_is_named_on_its_id_and_not_added(rig):
    """Private BLE Device (a source the resolver reads before PadSpan's key store) holds the key in the other byte
    order: the offer says PadSpan has it, and its Save adds nothing to PadSpan's key store and names it, carries it
    and asks its tracker by the id it is tracked by."""
    rev = bytes.fromhex(_KEY)[::-1].hex()
    rig.resolver.sources.append({"name": "Kim's phone", "irk_hex": rev})
    await rig.resolver.async_load()
    offer = (await _armed_offer(rig)).result
    assert offer["already_saved_as"] == "Kim's phone"
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=offer["offer_id"], name="Kim's iPhone",
                  person_entity_id="person.sam")
    assert c.error is None and c.result["already"] is True and c.result["could_not"] == []
    assert rig.settings.data["irk_devices"] == []
    assert rig.labels == [(f"irk:{rev}", "Kim's iPhone")]
    assert rig.settings.data["atlas_3d_carries"] == {"person.sam": [f"irk:{rev}"]}
    assert _asks(rig) == {f"irk:{rev}": "person.sam"}


async def test_irk_add_answers_the_id_the_key_is_tracked_by(rig):
    """irk_add keeps its rule (only PadSpan's own key store makes a duplicate), and answers, and follows, the id the
    resolver tracks the key by: the panel names it and gives it to its person by that id (views/iphone_irk.js
    linkKey), so a key another source holds in the other byte order is named on the phone PadSpan tracks."""
    rev = bytes.fromhex(_KEY)[::-1].hex()
    rig.resolver.sources.append({"name": "Kim's phone", "irk_hex": rev})
    await rig.resolver.async_load()
    c = await _ws(ws_irk.ws_irk_add, rig.hass, name="Kim's iPhone", irk_hex=_KEY, follow=True)
    assert c.error is None and c.result["canonical_id"] == f"irk:{rev}" and "already" not in c.result
    assert rig.settings.data["irk_devices"] == [{"name": "Kim's iPhone", "irk_hex": _KEY}]
    assert rig.settings.data["followed_addrs"] == [f"IRK:{rev.upper()}"]


async def test_remove_takes_a_key_kept_twice_in_both_byte_orders(rig):
    """An older PadSpan could keep one key twice, from its base64 and from its hex. The resolver tracks it once (the
    first), so Remove of the one listed left the other tracking the phone: now the key goes as a whole."""
    rev = bytes.fromhex(_KEY)[::-1].hex()
    rig.settings.data["irk_devices"] = [{"name": "From base64", "irk_hex": rev}, {"name": "From hex", "irk_hex": _KEY},
                                        {"name": "Another phone", "irk_hex": _OTHER}]
    await rig.resolver.async_load()
    assert [d["canonical_id"] for d in rig.resolver._devices] == [f"irk:{rev}", f"irk:{_OTHER}"]
    c = await _ws(ws_irk.ws_irk_remove, rig.hass, irk_hex=rev)
    assert c.result == {"ok": True, "removed": 2}
    assert rig.settings.data["irk_devices"] == [{"name": "Another phone", "irk_hex": _OTHER}]
    assert [d["canonical_id"] for d in rig.resolver._devices] == [f"irk:{_OTHER}"]
    assert (await _ws(ws_irk.ws_irk_remove, rig.hass, irk_hex="not a key")).result == {"ok": True, "removed": 0}
    assert rig.settings.data["irk_devices"] == [{"name": "Another phone", "irk_hex": _OTHER}]


async def test_carries_add_keeps_every_other_carry_as_the_server_has_it(rig):
    """The panel's linkKey: one key added on the server, so a page with an old copy drops nothing."""
    rig.settings.data["atlas_3d_carries"] = {"person.sam": ["ble:AA"], "person.kim": ["ble:BB"]}
    c = await _ws(ws_settings.ws_atlas_carries_add, rig.hass, person="person.sam", key="irk:x1")
    assert c.result == {"carried": True, "atlas_3d_carries": {"person.sam": ["ble:AA", "irk:x1"], "person.kim": ["ble:BB"]}}
    assert rig.settings.data["atlas_3d_carries"]["person.kim"] == ["ble:BB"]
    c = await _ws(ws_settings.ws_atlas_carries_add, rig.hass, person="light.kitchen", key="irk:x1")
    assert c.error[0] == "person_not_found" and "light.kitchen" not in rig.settings.data["atlas_3d_carries"]
    src = (_CC / "ws_settings.py").read_text(encoding="utf-8")
    head = src[src.index('"type": "padspan_ha/atlas_carries_add"'):src.index("async def ws_atlas_carries_add")]
    assert "@websocket_api.require_admin" in head


async def test_an_unverified_offer_is_saved_as_save_unverified_saves_one(rig):
    rig.ads.clear()
    oid = (await _armed_offer(rig)).result["offer_id"]
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone")
    assert c.error is None and c.result["verified"] is False
    assert rig.settings.data["irk_devices"] == [{"name": "Kim's iPhone", "irk_hex": _KEY, "via": "key_reader"}]


async def test_save_refusals_keep_the_offer(rig):
    oid = (await _armed_offer(rig)).result["offer_id"]
    both = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim", person_entity_id="person.sam",
                     new_person_name="Kim")
    assert both.error[0] == "invalid"
    nobody = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim", person_entity_id="person.nobody")
    assert nobody.error[0] == "person_not_found"
    unnamed = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="  ")
    assert unnamed.error[0] == "invalid"
    assert [o["offer_id"] for o in (await _ws(KR.ws_key_reader_state, rig.hass)).result["offers"]] == [oid]
    assert not rig.labels and not rig.people.created and not rig.backups
    _no_key_in(both.error, nobody.error, unnamed.error)


async def test_the_save_answers_name_the_person_and_never_the_key(rig, caplog):
    caplog.set_level(logging.DEBUG)
    oid = (await _armed_offer(rig)).result["offer_id"]
    _tracker_for(rig)
    c = await _ws(KR.ws_irk_offer_save, rig.hass, offer_id=oid, name="Kim's iPhone", person_entity_id="person.sam")
    assert set(c.result) == {"saved_as", "padspan_id", "person_entity_id", "verified", "already", "tracker", "could_not"}
    _no_key_in(c.result, rig.events, caplog.text)


def test_the_helpers_it_shares_keep_their_commands_answers():
    """add_carried keeps a person's list to settings_set's rules; the shared save keeps irk_add's refusals."""
    assert ws_settings.add_carried.__module__ == ws_settings.__name__
    assert KR.add_key is ws_irk.add_key and KR.add_carried is ws_settings.add_carried
    assert ws_objects.set_label.__module__ == ws_objects.__name__
