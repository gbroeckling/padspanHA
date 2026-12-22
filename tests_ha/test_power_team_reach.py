# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Which of a team's lights a light command reaches, read the way Home Assistant itself reads a target
(power_team._reached, 2026-12-21): by name, and by area, device or label. Home Assistant moved that reading from
helpers.service to helpers.target in 2025, so this runs on every version in ha_versions.json: both sides of the move.
A team hears someone else's off this way (Team.heard), so an automation that turns a room off is one too."""

from __future__ import annotations

from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.padspan_ha import power_team as P


async def test_a_light_command_reaches_a_teams_lights_by_name_area_and_device(hass):
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    area = ar.async_get(hass).async_create("Closet")
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "lamp")})
    reg = er.async_get(hass)
    b1 = reg.async_get_or_create("light", "test", "b1", suggested_object_id="corner", config_entry=entry)
    b2 = reg.async_get_or_create("light", "test", "b2", suggested_object_id="lamp", config_entry=entry, device_id=dev.id)
    other = reg.async_get_or_create("light", "test", "b3", suggested_object_id="other", config_entry=entry)
    reg.async_update_entity(b1.entity_id, area_id=area.id)
    team = {b1.entity_id: 1, b2.entity_id: 2}

    assert P._reached(hass, {"entity_id": b2.entity_id}, team) == {b2.entity_id}
    assert P._reached(hass, {"entity_id": f"{b1.entity_id}, {other.entity_id}"}, team) == {b1.entity_id}
    assert P._reached(hass, {"area_id": area.id}, team) == {b1.entity_id}
    assert P._reached(hass, {"area_id": [area.id], "device_id": dev.id}, team) == {b1.entity_id, b2.entity_id}
    assert P._reached(hass, {"entity_id": "all"}, team) == set(team)
    assert P._reached(hass, {"area_id": "no_such_area"}, team) == set()
