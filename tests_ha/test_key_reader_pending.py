# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The key reader's asks waiting for a tracker, kept in their own file, in a real Home Assistant (ws_key_reader.py).

0.38.378 and before kept them in settings ({tracked key: person}), which every version sends and backs up, and they
hold phone keys. Here a house as 0.38.378 left it starts on today's code: the ask is in its own file at once,
settings hold it no more (in memory and on file), a member who is not an administrator sees neither the ask nor the
key, and the tracker made later, once the phone is heard, still goes to the person. The key is made up at each run
and never printed (PYTEST_DONT_REWRITE).
"""

from __future__ import annotations

import json
import os

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import mock_storage

from custom_components.padspan_ha import ws_key_reader as KR

from .conftest import DOMAIN, call
from .test_key_reader_people import _padspan_trackers, _trackers, people  # noqa: F401 — people: the fixture

KEY = os.urandom(16).hex()
SETTINGS = "padspan_ha.settings"


@pytest.fixture
def hass_storage():
    """A house as 0.38.378 left it: a phone's key saved from the key reader for Kim before the phone was heard."""
    settings = {"data_mode": "live", "irk_devices": [{"name": "Kim's iPhone", "irk_hex": KEY, "via": "key_reader"}],
                "followed_addrs": [f"IRK:{KEY.upper()}"], "atlas_3d_carries": {"person.kim": [f"irk:{KEY}"]},
                KR.PENDING_TRACKERS: {f"irk:{KEY}": "person.kim"}}
    stored = {SETTINGS: {"version": 1, "minor_version": 1, "key": SETTINGS, "data": settings}}
    with mock_storage(stored) as data:
        yield data


async def test_an_upgrade_moves_the_ask_out_of_settings_and_the_tracker_still_goes_to_the_person(
        hass, hass_storage, padspan, people, member):
    settings = hass.data[DOMAIN]["settings"]
    assert KR.PENDING_TRACKERS not in settings.data, "the ask is still in settings"
    assert KR.PENDING_TRACKERS not in hass_storage[SETTINGS]["data"], "the ask is still in the settings file"
    assert hass_storage[KR.PENDING_STORE_KEY]["data"] == {f"irk:{KEY}": "person.kim"}, "the ask was not moved"
    assert settings.data["atlas_3d_carries"] == {"person.kim": [f"irk:{KEY}"]}

    # A member reads settings: no ask, and no key anywhere in the answer.
    reply = await call(member, {"type": f"{DOMAIN}/settings_get"})
    assert reply["success"], reply
    assert KR.PENDING_TRACKERS not in reply["result"]["settings"]
    assert KEY not in json.dumps(reply).lower(), "a member was given the key"

    # Kim, made in Home Assistant's UI; then PadSpan hears the phone and makes its tracker, which goes to her.
    item = await KR._people(hass).async_create_item({"name": "Kim", "device_trackers": []})
    await hass.async_block_till_done()
    person = er.async_get(hass).async_get_entity_id("person", "person", item["id"])
    assert person == "person.kim", person
    coord = hass.data[DOMAIN]["presence_coordinator"]
    coord.data = {**(coord.data or {}),
                  f"irk:{KEY}": {"kind": "private_ble", "user_label": "Kim's iPhone", "age_s": 1}}
    coord.async_update_listeners()
    await hass.async_block_till_done()
    made = _padspan_trackers(hass, padspan.entry_id)
    assert "Kim's iPhone" in made, made
    assert _trackers(hass, person) == [made["Kim's iPhone"]]
    assert hass_storage[KR.PENDING_STORE_KEY]["data"] == {}, "the ask was not taken off once done"
    assert KR.PENDING_TRACKERS not in hass_storage[SETTINGS]["data"]
