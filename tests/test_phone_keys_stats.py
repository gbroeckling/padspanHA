# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The phone-key rule's own counts for the opt-in usage report (ws_common.phone_keys_stats). PYTEST_DONT_REWRITE

Whole numbers only, exactly these keys; each starts at 0 and counts its own event, nothing else. Keys are made up
per run and never printed.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import tag_integration as TI
from custom_components.padspan_ha import ws_common as C
from tests.ha_connections import FakeConnection, _connection_form  # noqa: F401 — each test runs with both forms
from tests.test_phone_keys_admin_only import (  # noqa: F401 — the two autouse fixtures apply here too
    K, _forget_the_houses, _home_assistant_modules, _house, call,
)
from tests.test_phone_tag_ids import _entity, _Issues, _Tags

KEYS = {"phone_tags_removed", "phone_tag_waiting", "keys_hidden_member", "keys_member_refused", "panel_members"}


async def _ready():
    hass = _house(False)
    await C._hidden_ready(hass)
    return hass


def _stats(hass) -> dict:
    out = C.phone_keys_stats(hass)
    assert set(out) == KEYS and all(type(v) is int for v in out.values())
    return out


async def test_each_count_starts_at_nought():
    assert _stats(await _ready()) == dict.fromkeys(KEYS, 0)


async def test_old_phone_tags_removed():
    hass = await _ready()
    hass.data["tag"] = _Tags([f"padspan_irk_{K[0]}", f"padspan_ble_irk_{K[3]}", "kitchen_nfc"])
    await TI.remove_key_tags(hass)
    assert _stats(hass)["phone_tags_removed"] == 2
    await TI.remove_key_tags(hass)                         # nothing left: no more
    assert _stats(hass) == {**dict.fromkeys(KEYS, 0), "phone_tags_removed": 2}


async def test_automations_and_scripts_waiting_now(monkeypatch):
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "issue_registry", _Issues(), raising=False)
    hass = await _ready()
    auto = _entity("automation.a", "A", {"triggers": [{"trigger": "tag", "tag_id": f"padspan_irk_{K[4]}"}]})
    hass.data["automation"] = SimpleNamespace(entities=[auto])
    hass.data["script"] = SimpleNamespace(entities=[_entity("script.s", "S", {"sequence": [f"padspan_irk_{K[4]}"]})])
    TI.check_old_tag_ids(hass)
    assert _stats(hass)["phone_tag_waiting"] == 2
    auto.raw_config = {}
    TI.check_old_tag_ids(hass)
    assert _stats(hass) == {**dict.fromkeys(KEYS, 0), "phone_tag_waiting": 1}       # a count of now, not a total


async def _guarded(hass, handler, admin=False, user="u1", **kw):
    conn = FakeConnection(admin=admin)
    conn.user.id = user
    assert await call(hass, C.keys_guarded(handler), conn, {"id": 1, "type": "padspan_ha/x", **kw})
    return conn


async def test_a_key_hidden_from_a_member():
    hass = await _ready()

    def with_key(h, conn, msg):
        conn.send_result(msg["id"], {"key": f"irk:{K[0]}"})

    def without(h, conn, msg):
        conn.send_result(msg["id"], {"room": "Kitchen"})
    await _guarded(hass, with_key)
    await _guarded(hass, without)                          # nothing hidden: not counted
    await _guarded(hass, with_key, admin=True)             # an administrator's: nothing hidden, not counted
    assert _stats(hass)["keys_hidden_member"] == 1


async def test_a_member_refused_for_a_typed_key_or_an_unknown_stand_in():
    hass = await _ready()

    def handler(h, conn, msg):
        conn.send_result(msg["id"], {})
    await _guarded(hass, handler, label=f"irk:{K[1]}")                          # a key they typed
    await _guarded(hass, handler, followed_addrs=["irk:hidden-000000000000"])   # a stand-in never made
    await _guarded(hass, handler, label="hello")                                # an ordinary message
    assert _stats(hass)["keys_member_refused"] == 2


async def test_members_who_opened_padspan_each_once():
    hass = await _ready()

    def handler(h, conn, msg):
        conn.send_result(msg["id"], {})
    for user in ("u1", "u1", "u2"):                        # one user on two screens, and another
        await _guarded(hass, handler, user=user)
    await _guarded(hass, handler, admin=True, user="u3")   # an administrator: not counted
    assert _stats(hass)["panel_members"] == 2
    assert all(len(h) == 16 for h in C._key_stats(hass)["members"]), "only hashes are kept"


@pytest.mark.parametrize("key", sorted(KEYS))
def test_nothing_but_a_number_goes_out(key):
    hass = _house(False)
    assert type(C.phone_keys_stats(hass)[key]) is int
