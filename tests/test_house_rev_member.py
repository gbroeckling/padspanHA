# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The house's revision reaches a wall screen signed in as someone who is not an administrator (house_rev.py).

Run as Home Assistant runs every padspan_ha/* command for such a user: behind the phone-key guard
(ws_common.keys_guarded), on a connection of each form Home Assistant has (tests/ha_connections.py). The revision
comes at once and again after every save of the house, and nothing more.
"""

from __future__ import annotations

import json

from custom_components.padspan_ha import house_rev as HR
from custom_components.padspan_ha import ws_common as C
from tests.ha_connections import FakeConnection, _connection_form  # noqa: F401 — each test runs with both forms
from tests.test_phone_keys_admin_only import (  # noqa: F401 — the two autouse fixtures apply here too
    _as_home_assistant_runs_it, _forget_the_houses, _home_assistant_modules, _house, call,
)


async def test_a_member_is_told_the_revision_and_every_save(monkeypatch):
    monkeypatch.setattr(HR.websocket_api, "event_message", lambda i, p: {"id": i, "type": "event", "event": p}, raising=False)
    hass = _house(False)
    await C._hidden_ready(hass)
    conn = FakeConnection(admin=False)
    handler = C.keys_guarded(_as_home_assistant_runs_it("padspan_ha/house_rev", HR.ws_house_rev))
    assert await call(hass, handler, conn, {"id": 4, "type": "padspan_ha/house_rev"})
    HR.bump(hass)
    sent = [json.loads(m) for m in conn.sent]
    assert sent[0] == {"id": 4, "type": "result", "success": True, "result": None}, sent
    events = [m["event"] for m in sent[1:]]
    assert len(events) == 2 and events[1] == {"rev": HR.rev(hass)} and events[0]["rev"] != events[1]["rev"], events
    assert all(set(e) == {"rev"} for e in events)
