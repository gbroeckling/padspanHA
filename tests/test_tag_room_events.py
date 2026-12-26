# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Room-change tag events (Settings: tags_room_events_enabled) for followed objects.

The panel follows a BLE or IRK device by its address; the object's key is
"ble:<address>" or "irk:...". The event path compared the key alone with the
followed list, so only iBeacons (followed by key) ever fired. And a first
confirmation after a restart (no room before it) fired as a change from None.
"""

from __future__ import annotations

import re
import sys
import types
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.tag_integration import TagIntegration

ADDR = "AA:BB:CC:DD:EE:FF"


@pytest.fixture(autouse=True)
def _ha_tag_component(monkeypatch):
    # HA's own tag component (always there in a real install).
    mod = types.ModuleType("homeassistant.components.tag")
    mod.async_scan_tag = AsyncMock()
    monkeypatch.setitem(sys.modules, "homeassistant.components.tag", mod)


def _tags(followed):
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={
        "tags_room_events_enabled": True, "followed_addrs": list(followed)})}}
    return TagIntegration(hass), hass


def _fired(hass):
    return [c.args[0] for c in hass.bus.async_fire.call_args_list]


@pytest.mark.asyncio
async def test_a_followed_ble_device_fires_by_its_address():
    tags, hass = _tags([ADDR])
    await tags.async_emit_room_changes([(f"ble:{ADDR}", "Hall", "Kitchen")],
                                       {f"ble:{ADDR}": {"address": ADDR}})
    assert "padspan_room_change" in _fired(hass)


@pytest.mark.asyncio
async def test_an_irk_phone_fires_by_its_address():
    tags, hass = _tags(["5A:11:22:33:44:55"])
    await tags.async_emit_room_changes([("irk:abc", "Hall", "Kitchen")],
                                       {"irk:abc": {"address": "5A:11:22:33:44:55", "kind": "private_ble"}})
    assert "padspan_room_change" in _fired(hass)


@pytest.mark.asyncio
async def test_an_unfollowed_device_and_a_first_confirmation_do_not():
    tags, hass = _tags([ADDR])
    await tags.async_emit_room_changes([("ble:11:22:33:44:55:66", "Hall", "Kitchen")],
                                       {"ble:11:22:33:44:55:66": {"address": "11:22:33:44:55:66"}})
    await tags.async_emit_room_changes([(f"ble:{ADDR}", None, "Kitchen")],
                                       {f"ble:{ADDR}": {"address": ADDR}})
    assert _fired(hass) == []


@pytest.mark.asyncio
async def test_a_second_move_inside_the_cooldown_is_sent_when_it_ends(monkeypatch):
    """Kitchen -> Hall -> Bedroom 20 s apart: the cooldown dropped Bedroom
    for good, so nothing ever reported it."""
    from custom_components.padspan_ha import tag_integration as ti
    clock = [1000.0]
    monkeypatch.setattr(ti.time, "time", lambda: clock[0])
    tags, hass = _tags([ADDR])
    key = f"ble:{ADDR}"
    await tags.async_emit_room_changes([(key, "Kitchen", "Hall")], {key: {"address": ADDR, "room": "Hall"}})
    clock[0] += 20
    await tags.async_emit_room_changes([(key, "Hall", "Bedroom")], {key: {"address": ADDR, "room": "Bedroom"}})
    assert tags.has_held()
    clock[0] += 5
    await tags.async_emit_held({key: {"address": ADDR, "room": "Bedroom"}})   # still inside the cooldown
    clock[0] += 10
    await tags.async_emit_held({key: {"address": ADDR, "room": "Bedroom"}})
    events = [c.args[1] for c in hass.bus.async_fire.call_args_list if c.args[0] == "padspan_room_change"]
    assert [(e["from_room"], e["to_room"]) for e in events] == [("Kitchen", "Hall"), ("Hall", "Bedroom")]
    assert not tags.has_held()


@pytest.mark.asyncio
async def test_a_flicker_back_inside_the_cooldown_sends_nothing(monkeypatch):
    from custom_components.padspan_ha import tag_integration as ti
    clock = [1000.0]
    monkeypatch.setattr(ti.time, "time", lambda: clock[0])
    tags, hass = _tags([ADDR])
    key = f"ble:{ADDR}"
    await tags.async_emit_room_changes([(key, "Kitchen", "Hall")], {key: {"address": ADDR, "room": "Hall"}})
    clock[0] += 10
    await tags.async_emit_room_changes([(key, "Hall", "Kitchen")], {key: {"address": ADDR, "room": "Kitchen"}})
    clock[0] += 5
    await tags.async_emit_room_changes([(key, "Kitchen", "Hall")], {key: {"address": ADDR, "room": "Hall"}})
    clock[0] += 30
    await tags.async_emit_held({key: {"address": ADDR, "room": "Hall"}})
    assert len([c for c in hass.bus.async_fire.call_args_list if c.args[0] == "padspan_room_change"]) == 1


def test_nfc_identify_uses_the_tag_name_from_its_entity(monkeypatch):
    """The tag's name lives on its entity; the store's items are dicts, so
    reading .name never worked and objects were labelled "NFC: <tag id>"."""
    from homeassistant.helpers import entity_registry as er
    from custom_components.padspan_ha.tag_integration import _ha_tag_name
    reg = MagicMock()
    reg.async_get_entity_id = MagicMock(return_value="tag.car_keys")
    reg.async_get = MagicMock(return_value=SimpleNamespace(name=None, original_name="Car keys"))
    monkeypatch.setattr(er, "async_get", lambda hass: reg, raising=False)
    hass = MagicMock()
    hass.data = {}
    assert _ha_tag_name(hass, "abc-123") == "Car keys"
    reg.async_get_entity_id.assert_called_once_with("tag", "tag", "abc-123")


@pytest.mark.asyncio
@pytest.mark.parametrize("followed,key,obj", [
    (ADDR, f"ble:{ADDR}", {"address": ADDR, "kind": "ble"}),                        # a BLE device, by its address
    ("5A:11:22:33:44:55", "irk:" + "ab" * 16, {"address": "5A:11:22:33:44:55", "kind": "private_ble"}),  # a phone
    ("IBEACON:U:1:2", "ibeacon:u:1:2", {"address": "ibeacon:u:1:2", "kind": "ibeacon"}),  # an iBeacon, by its key
])
async def test_the_tags_card_lists_the_id_each_room_change_is_sent_under(followed, key, obj):
    """The HA Tags Integration card made each followed device's tag id from what is followed, its address: a BLE
    device then read padspan_aa_bb_..., while its room changes go out as padspan_ble_aa_bb_..., and a phone followed
    by its address under its key's id. The card asks tag_integration.followed_tag_ids, the room change's own."""
    from custom_components.padspan_ha import websocket as W
    tags, hass = _tags([followed])
    await tags.async_emit_room_changes([(key, "Hall", "Kitchen")], {key: obj})
    fired = [c.args[1]["tag_id"] for c in hass.bus.async_fire.call_args_list if c.args[0] == "padspan_room_change"]
    hass.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(data={key: obj})
    hass.config.components = {"tag"}
    conn = MagicMock()
    await W.ws_tags_status(hass, conn, {"id": 1})
    listed = [m["tag_id"] for m in conn.send_result.call_args.args[1]["followed_tag_mappings"]]
    assert fired and listed == fired, (listed, fired)


@pytest.mark.asyncio
async def test_the_card_lists_every_id_a_follow_is_sent_under_and_none_it_cannot_know():
    """A follow two devices answer to (a phone and the BLE device on its address, say) sends under both ids: both are
    listed. One not heard now by a bare address may be a BLE device's or a phone's: no id until it is heard, and the
    card says so; an iBeacon or a key followed as it is has its id all the same."""
    from custom_components.padspan_ha import websocket as W
    from custom_components.padspan_ha.tag_integration import followed_tag_ids
    two = {"irk:" + "ab" * 16: {"address": ADDR, "kind": "private_ble"}, f"ble:{ADDR}": {"address": ADDR}}
    _tags_, hass = _tags([ADDR, "11:22:33:44:55:66"])
    phone = followed_tag_ids(hass, "irk:" + "ab" * 16, {})
    # A phone's key is in no tag id (Home Assistant's tag list and tag entity are everyone's): its PadSpan ID is.
    from custom_components.padspan_ha.device_registry import key_padspan_id
    assert phone == ["padspan_" + key_padspan_id("irk:" + "ab" * 16)] and re.fullmatch(r"padspan_ps_[0-9a-f]{12}", phone[0])
    assert followed_tag_ids(hass, ADDR, two) == [*phone, "padspan_ble_aa_bb_cc_dd_ee_ff"]
    assert followed_tag_ids(hass, ADDR, {}) == []
    assert followed_tag_ids(hass, "IBEACON:U:1:2", {}) == ["padspan_ibeacon_u_1_2"]
    hass.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(data=two)
    hass.config.components = {"tag"}
    conn = MagicMock()
    await W.ws_tags_status(hass, conn, {"id": 1})
    rows = [(m["object_key"], m["tag_id"], m["id_known"]) for m in conn.send_result.call_args.args[1]["followed_tag_mappings"]]
    assert rows == [(ADDR, phone[0], True), (ADDR, "padspan_ble_aa_bb_cc_dd_ee_ff", True),
                    ("11:22:33:44:55:66", "", False)]
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
          / "settings.js").read_text(encoding="utf-8")
    assert 'm.id_known === false ? `${m.label} \\u2192 ${t("tag_id shown once it is heard")}`' in js
