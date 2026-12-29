# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The house's revision reaches a wall screen signed in as someone who is not an administrator (house_rev.py).

Run as Home Assistant runs every padspan_ha/* command for such a user: behind the phone-key guard
(ws_common.keys_guarded), on a connection of each form Home Assistant has (tests/ha_connections.py). The revision
comes at once and again after every save of the house, and nothing more, with Enhanced security off and on: with it
on, the guard sends a member a subscription's updates only as its declaration in member_answers.py lets them go, so
house_rev's declaration is what keeps a member's screen refreshing live.
"""

from __future__ import annotations

import json

import pytest

from custom_components.padspan_ha import house_rev as HR
from custom_components.padspan_ha import member_answers as MA
from custom_components.padspan_ha import ws_common as C
from tests.ha_connections import FakeConnection, _connection_form  # noqa: F401 — each test runs with both forms
from tests.test_phone_keys_admin_only import (  # noqa: F401 — the two autouse fixtures apply here too
    _as_home_assistant_runs_it, _forget_the_houses, _home_assistant_modules, _house, call,
)


async def _subscribed(monkeypatch, on: bool, admin: bool = False):
    """A screen subscribed to the revision, then one save of the house: (what it was sent, the house)."""
    monkeypatch.setattr(HR.websocket_api, "event_message", lambda i, p: {"id": i, "type": "event", "event": p}, raising=False)
    hass = _house(on)
    await C._hidden_ready(hass)
    conn = FakeConnection(admin=admin)
    handler = C.keys_guarded(_as_home_assistant_runs_it("padspan_ha/house_rev", HR.ws_house_rev))
    assert await call(hass, handler, conn, {"id": 4, "type": "padspan_ha/house_rev"})
    HR.bump(hass)
    return [json.loads(m) for m in conn.sent], hass


@pytest.mark.parametrize("on", [False, True], ids=["enhanced security off", "enhanced security on"])
async def test_a_member_is_told_the_revision_and_every_save(on, monkeypatch):
    sent, hass = await _subscribed(monkeypatch, on)
    assert C.trims_for(hass, FakeConnection(admin=False)) is on       # with it on, the members' guard shapes each update
    assert sent[0] == {"id": 4, "type": "result", "success": True, "result": None}, sent
    events = [m["event"] for m in sent[1:]]
    assert len(events) == 2 and events[1] == {"rev": HR.rev(hass)} and events[0]["rev"] != events[1]["rev"], events
    assert all(set(e) == {"rev"} for e in events)


async def test_an_administrator_with_it_on_gets_the_same(monkeypatch):
    sent, hass = await _subscribed(monkeypatch, True, admin=True)
    assert [m.get("event") for m in sent[1:]] == [{"rev": HR.rev(hass).rsplit("-", 1)[0] + "-0"}, {"rev": HR.rev(hass)}]


async def test_without_its_declaration_a_member_with_it_on_would_hear_no_save(monkeypatch):
    """The test above is not blind: the declaration is what lets the updates through the guard with Enhanced security
    on (a subscription with none sends a member nothing, and the answer is the refusal)."""
    monkeypatch.delitem(MA.MEMBER_ANSWERS, "house_rev")
    sent, _hass = await _subscribed(monkeypatch, True)
    assert not [m for m in sent if m.get("type") == "event"], sent
