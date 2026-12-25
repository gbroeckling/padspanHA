# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A phone's room-change tag id goes by its PadSpan ID (the owner's choice, "Notice with new names"). PYTEST_DONT_REWRITE

Home Assistant keeps every tag scanned in its tag list and gives each a tag entity whose attributes carry its id,
which everyone signed in reads. Earlier versions sent a phone's room changes under padspan_irk_<its key>. Now: one
rule (tag_integration.room_change_tag_id) sends them under padspan_<PadSpan ID>, the ID the phone's entities are
named after, so no tag id ever holds a key and none changes by itself; at start PadSpan takes its own old key tags
out of Home Assistant's tag list through its tag collection (their entities go with them); and a house where an
automation or script still waits for an old id gets a Repairs notice naming each one and the id to put in it,
gone once none waits. Keys are made up at each run and never printed.
"""

from __future__ import annotations

import json
import re
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import tag_integration as TI
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import DOMAIN
from custom_components.padspan_ha.device_registry import key_padspan_id
from custom_components.padspan_ha.entity_identity import stable_uid_key
from tests.test_phone_keys_admin_only import (  # noqa: F401 — the two autouse fixtures apply here too
    K, _forget_the_houses, _home_assistant_modules, _house, leaks,
)


async def _ready():
    hass = _house(False)
    await C._hidden_ready(hass)
    return hass


# ── the one rule ──────────────────────────────────────────────────────────────

async def test_a_phones_tag_id_is_its_padspan_id_and_never_its_key():
    hass = await _ready()
    reg = hass.data[DOMAIN]["device_registry"]
    saved = reg.resolve(f"irk:{K[0]}")                    # saved in the house's device list
    assert TI.room_change_tag_id(hass, f"irk:{K[0]}") == f"padspan_{saved}"
    for key in (f"irk:{K[4]}", f"IRK:{K[4].upper()}", f"ble:IRK:{K[3].upper()}"):    # never saved: worked out from it
        tag = TI.room_change_tag_id(hass, key)
        assert tag == "padspan_" + key_padspan_id(key) and re.fullmatch(r"padspan_ps_[0-9a-f]{12}", tag), key
        # The ID the phone's entities are named after (entity_identity.stable_uid_key): one rule for both.
        assert tag == "padspan_" + stable_uid_key(hass, key, {})
    tags = [TI.room_change_tag_id(hass, k) for k in (f"irk:{K[0]}", f"irk:{K[4]}", f"ble:IRK:{K[3].upper()}")]
    assert not leaks([json.dumps(tags).encode()]), "a tag id holds a phone's key"
    # The same again, whatever else happened: an ID that changes by itself would rename the tag under automations.
    assert tags == [TI.room_change_tag_id(hass, k) for k in (f"irk:{K[0]}", f"irk:{K[4]}", f"ble:IRK:{K[3].upper()}")]


async def test_every_other_kind_keeps_its_tag_id():
    hass = await _ready()
    for key, tag in (("ble:AA:BB:CC:DD:EE:FF", "padspan_ble_aa_bb_cc_dd_ee_ff"), ("ibeacon:u:1:2", "padspan_ibeacon_u_1_2"),
                     ("entity:device_tracker.x", "padspan_entity_device_tracker_x"), ("AA:BB:CC:DD:EE:FF", "padspan_aa_bb_cc_dd_ee_ff")):
        assert TI.room_change_tag_id(hass, key) == tag, key


async def _emitted(hass, monkeypatch, key) -> str:
    """The tag id a room change of the object `key` really goes under (TagIntegration._emit_room_change)."""
    import time
    scanned: list = []

    async def _scan(_hass, tag_id, device_id=None, context=None):
        scanned.append(tag_id)
    monkeypatch.setitem(sys.modules, "homeassistant.components.tag", SimpleNamespace(async_scan_tag=_scan))
    assert await TI.TagIntegration(hass)._emit_room_change(key, "Hall", "Kitchen", {}, time.time())
    return scanned[-1]


@pytest.mark.parametrize("which", [0, 4], ids=["saved phone", "unsaved phone"])
async def test_the_card_lists_the_tag_ids_room_changes_really_go_under(which, monkeypatch):
    """While a followed phone is heard nowhere, the card works its tag id out from the spelling each source will
    give it when heard (the resolver's irk:<hex>, ESPresense's ble:IRK:<HEX>) with the emitter's own function: in
    every spelling a followed entry can hold, the card's ids are the ones room changes go under."""
    hass = await _ready()
    lo, up = K[which], K[which].upper()
    by_resolver = await _emitted(hass, monkeypatch, f"irk:{lo}")
    by_espresense = await _emitted(hass, monkeypatch, f"ble:IRK:{up}")
    for followed in (f"IRK:{up}", f"irk:{lo}"):
        assert TI.followed_tag_ids(hass, followed, {}) == [by_resolver], followed
    for followed in (f"BLE:IRK:{up}", f"ble:irk:{lo}", f"ble:IRK:{up}"):
        assert TI.followed_tag_ids(hass, followed, {}) == [by_espresense], followed
    # Both sources can report it (the resolver holds the key, ESPresense is read): both ids, as each would send.
    from custom_components.padspan_ha.private_ble_resolver import _resolvers
    _resolvers[id(hass)]._devices.append({"canonical_id": f"irk:{lo}", "name": "x", "irk_bytes": bytes.fromhex(lo)})
    hass.data[DOMAIN]["settings"].data["espresense_mqtt_enabled"] = True
    assert TI.followed_tag_ids(hass, f"IRK:{up}", {}) == [by_resolver, by_espresense]
    # Heard now: the object's own key, as always.
    objs = {f"irk:{lo}": {"address": "5A:11:22:33:44:55", "kind": "private_ble"}}
    assert TI.followed_tag_ids(hass, "5A:11:22:33:44:55", objs) == [by_resolver]


async def test_any_key_the_rule_finds_in_a_tag_id_makes_it_go_by_the_padspan_id():
    hass = await _ready()
    tag = TI.room_change_tag_id(hass, f"entity:sensor.phone_{K[1]}_distance")
    assert re.fullmatch(r"padspan_ps_[0-9a-f]{12}", tag) and not leaks([tag.encode()])


async def test_a_phone_saved_after_its_unsaved_entry_left_the_cache_keeps_its_id():
    """Its tag id and its entities go by it: saving it must not give it a new one (C6)."""
    from custom_components.padspan_ha.device_registry import RANDOM_ID, DeviceRegistry
    reg = DeviceRegistry(SimpleNamespace(data={}))
    key = f"irk:{K[4]}"
    assert reg.resolve_or_create(key) == key_padspan_id(key)          # unsaved: worked out from the key
    reg._ephemeral.clear()                                            # pushed out of the cache
    assert reg.resolve_or_create(key, persist=True) == key_padspan_id(key)
    assert RANDOM_ID not in reg.get(key_padspan_id(key))              # as a promoted one, for Enhanced security
    up = f"IRK:{K[5].upper()}"                                         # in Follow's spelling: the ID that spelling had
    assert reg.resolve_or_create(up, persist=True) == key_padspan_id(up)
    other = reg.resolve_or_create("AA:BB:CC:DD:EE:01", persist=True)  # any other kind: random, as before
    assert reg.get(other).get(RANDOM_ID) is True and other != key_padspan_id("AA:BB:CC:DD:EE:01")


# ── the old tags: PadSpan's own key tags removed, nothing else ─────────────────

class _Tags:
    """Home Assistant's tag collection (homeassistant.components.tag's TagStorageCollection): its items, and the
    removal whose listener takes each tag's entity and registry entry with it."""

    def __init__(self, ids):
        self.items = {i: {"id": i} for i in ids}
        self.removed: list = []

    def async_items(self):
        return list(self.items.values())

    async def async_delete_item(self, item_id):
        self.removed.append(item_id)
        self.items.pop(item_id)


async def test_only_padspans_own_key_tags_are_removed():
    hass = await _ready()
    old = [f"padspan_irk_{K[0]}", f"padspan_irk_{K[4]}", f"padspan_ble_irk_{K[3]}"]
    kept = ["padspan_ble_aa_bb_cc_dd_ee_ff", "padspan_ibeacon_u_1_2", "padspan_ps_0123456789ab", "kitchen_nfc",
            "padspan_irk_short", f"my_irk_{K[1]}", "padspan_irk_hidden_0123456789ab"]
    tags = _Tags(old + kept)
    hass.data["tag"] = tags
    assert await TI.remove_key_tags(hass) == 3
    assert sorted(tags.removed) == sorted(old) and sorted(tags.items) == sorted(kept)
    assert await TI.remove_key_tags(hass) == 0                       # a second start finds nothing
    del hass.data["tag"]
    assert await TI.remove_key_tags(hass) == 0                       # no tag component: nothing to do


# ── Repairs: an automation or script still waiting for an old id ──────────────

class _Issues:
    def __init__(self):
        self.open: dict = {}
        self.IssueSeverity = SimpleNamespace(WARNING="warning", ERROR="error")

    def async_create_issue(self, hass, domain, issue_id, **kw):
        self.open[(domain, issue_id)] = kw

    def async_delete_issue(self, hass, domain, issue_id):
        self.open.pop((domain, issue_id), None)


@pytest.fixture
def issues(monkeypatch):
    fake = _Issues()
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "issue_registry", fake, raising=False)
    return fake


def _entity(eid, name, raw):
    return SimpleNamespace(entity_id=eid, name=name, raw_config=raw)


async def test_repairs_names_each_automation_and_script_waiting_for_an_old_id_and_goes_when_none_does(issues):
    hass = await _ready()
    morning = _entity("automation.morning", "Morning", {"triggers": [{"trigger": "tag", "tag_id": f"padspan_irk_{K[4]}"}]})
    hall = _entity("script.hall", "Hall", {"sequence": [{"condition": "template",
                                                         "value_template": f"{{{{ trigger.event.data.tag_id == 'padspan_ble_irk_{K[3]}' }}}}"}]})
    fine = _entity("automation.nfc", "NFC", {"triggers": [{"trigger": "tag", "tag_id": "kitchen_nfc"}]})
    hass.data["automation"] = SimpleNamespace(entities=[morning, fine])
    hass.data["script"] = SimpleNamespace(entities=[hall])
    waiting = TI.check_old_tag_ids(hass)
    issue = issues.open[(DOMAIN, TI.OLD_TAG_ISSUE)]
    assert issue["is_fixable"] is False and issue["severity"] == "warning" and issue["translation_key"] == TI.OLD_TAG_ISSUE
    text = issue["translation_placeholders"]["waiting"]
    assert "automation.morning (Morning)" in text and "script.hall (Hall)" in text and "automation.nfc" not in text
    assert "padspan_" + key_padspan_id(f"irk:{K[4]}") in text
    assert "padspan_" + key_padspan_id(f"ble:IRK:{K[3].upper()}") in text
    assert len(waiting) == 2 and not leaks([text.encode()]), "the notice names an old id, and with it a key"
    # Each one changed to its new id: the notice goes.
    morning.raw_config = {"triggers": [{"trigger": "tag", "tag_id": "padspan_" + key_padspan_id(f"irk:{K[4]}")}]}
    hall.raw_config = {"sequence": []}
    assert TI.check_old_tag_ids(hass) == [] and not issues.open


async def test_a_house_with_no_such_automation_sees_nothing(issues):
    hass = await _ready()
    hass.data["automation"] = SimpleNamespace(entities=[_entity("automation.nfc", "NFC", {"triggers": [{"trigger": "tag", "tag_id": "kitchen_nfc"}]})])
    assert TI.check_old_tag_ids(hass) == [] and not issues.open
    del hass.data["automation"]
    assert TI.check_old_tag_ids(hass) == [] and not issues.open       # no automation component at all


async def test_it_runs_once_home_assistant_has_started_and_after_automations_reload(issues, monkeypatch):
    hass = await _ready()
    started: list = []
    monkeypatch.setattr(sys.modules["homeassistant.helpers.start"], "async_at_started",
                        lambda h, job: started.append(job) or (lambda: None), raising=False)
    hass.bus = MagicMock()
    ti = TI.TagIntegration(hass)
    await ti.async_setup()
    assert len(started) == 1
    assert any(c.args[0] == "automation_reloaded" for c in hass.bus.async_listen.call_args_list)
    tags = _Tags([f"padspan_irk_{K[4]}"])
    hass.data["tag"] = tags
    hass.data["automation"] = SimpleNamespace(entities=[_entity("automation.morning", "Morning",
                                                                {"triggers": [{"trigger": "tag", "tag_id": f"padspan_irk_{K[4]}"}]})])
    await started[0](hass)
    assert tags.removed == [f"padspan_irk_{K[4]}"] and (DOMAIN, TI.OLD_TAG_ISSUE) in issues.open
    ti.unload()
