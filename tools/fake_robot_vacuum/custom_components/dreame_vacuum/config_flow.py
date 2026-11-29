"""One step: a name and a MAC. The entities need a config entry to sit on a device, as Tasshack's do."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow
from homeassistant.helpers.device_registry import format_mac

from .robot import DOMAIN


class FakeDreameFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            # Tasshack keys the entry on the robot's MAC (config_flow.py:311).
            await self.async_set_unique_id(format_mac(user_input["mac"]))
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=user_input["name"], data=dict(user_input))
        return self.async_show_form(step_id="user", data_schema=vol.Schema({
            vol.Required("name", default="Fake P10"): str,
            vol.Required("mac", default="02:00:00:00:00:01"): str,
        }))
