# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A phone's old room-change tags, in a real Home Assistant (tag_integration.py; the owner's choice, "Notice with new
names"). PYTEST_DONT_REWRITE

Earlier versions sent a phone's room changes under padspan_irk_<its key>, and Home Assistant kept each such tag in
its tag list, with a tag entity whose attributes carry the id: the key, for everyone signed in. Here a house has one
(with its entity), a tag of its own, and an automation still waiting for the old id. Once PadSpan has started: the
old tag and its entity are gone, the house's own tag and its automation are as they were, and Repairs names the
automation and the new id (padspan_<PadSpan ID>) without the key. Changed to the new id and reloaded, the notice goes.
Home Assistant's tag and automation components are set up before PadSpan, and no client connects.
"""

from __future__ import annotations

import asyncio
import os
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import DOMAIN

KEY = os.urandom(16).hex()             # a made-up phone key, never printed
OLD = f"padspan_irk_{KEY}"


def _automations(tag_id: str) -> dict:
    return {"automation": [
        {"id": "phone_tag", "alias": "Phone comes home", "triggers": [{"trigger": "tag", "tag_id": tag_id}],
         "actions": []},
        {"id": "nfc_tag", "alias": "Kitchen NFC", "triggers": [{"trigger": "tag", "tag_id": "kitchen_nfc"}],
         "actions": []}]}


@pytest.fixture
async def old_house(hass) -> None:
    """Home Assistant's tags and automations as an earlier version left them, set up before PadSpan."""
    assert await async_setup_component(hass, "tag", {})
    from homeassistant.components.tag import async_scan_tag  # noqa: PLC0415
    await async_scan_tag(hass, OLD, None)
    await async_scan_tag(hass, "kitchen_nfc", None)
    assert await async_setup_component(hass, "automation", _automations(OLD))
    await hass.async_block_till_done()


async def _padspan_started(hass) -> None:
    """PadSpan set up as tests_ha's own fixture sets it up (conftest.padspan), after the house's components."""
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "websocket_api", {})
    entry = MockConfigEntry(domain=DOMAIN, title="PadSpan HA", data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    # The tag integration starts with the stores set up after the entry (__init__._background_init).
    async with asyncio.timeout(20):
        while "tag_integration" not in hass.data.get(DOMAIN, {}):
            await asyncio.sleep(0.05)
    await hass.async_block_till_done()


async def test_old_phone_tags_go_and_repairs_names_what_still_waits(hass, old_house):
    registry = er.async_get(hass)
    old_entity = registry.async_get_entity_id("tag", "tag", OLD)
    own_entity = registry.async_get_entity_id("tag", "tag", "kitchen_nfc")
    assert old_entity and own_entity and hass.states.get(old_entity) is not None
    await _padspan_started(hass)
    # The old tag, its entity and its registry entry: gone. The house's own: as it was.
    tags = {t["id"] for t in hass.data["tag"].async_items()}
    assert OLD not in tags and "kitchen_nfc" in tags
    assert registry.async_get_entity_id("tag", "tag", OLD) is None and hass.states.get(old_entity) is None
    assert registry.async_get_entity_id("tag", "tag", "kitchen_nfc") == own_entity
    # Repairs names the automation still waiting for the old id, and the id to put in it; never the key.
    from custom_components.padspan_ha.device_registry import key_padspan_id  # noqa: PLC0415
    new = "padspan_" + key_padspan_id(f"irk:{KEY}")
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "old_tag_ids")
    assert issue is not None and issue.severity == ir.IssueSeverity.WARNING and not issue.is_fixable
    waiting = issue.translation_placeholders["waiting"]
    assert "Phone comes home" in waiting and new in waiting and "Kitchen NFC" not in waiting
    assert KEY not in waiting.lower() and KEY[:16] not in waiting.lower(), "the notice holds the key"
    # The automation changed to the new id and reloaded: the notice goes.
    with patch("homeassistant.config.load_yaml_config_file", autospec=True, return_value=_automations(new)):
        await hass.services.async_call("automation", "reload", blocking=True)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "old_tag_ids") is None


async def test_a_house_with_no_old_tag_and_no_automation_waiting_sees_nothing(hass):
    assert await async_setup_component(hass, "tag", {})
    from homeassistant.components.tag import async_scan_tag  # noqa: PLC0415
    await async_scan_tag(hass, "kitchen_nfc", None)
    assert await async_setup_component(hass, "automation", {"automation": _automations("kitchen_nfc")["automation"][1:]})
    await hass.async_block_till_done()
    await _padspan_started(hass)
    assert {t["id"] for t in hass.data["tag"].async_items()} == {"kitchen_nfc"}
    assert ir.async_get(hass).async_get_issue(DOMAIN, "old_tag_ids") is None
