# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The independent re-check's probes of the phone-key rule, kept as regression tests. PYTEST_DONT_REWRITE

Each asserts what the owner's rule needs; seven failed on the branch as re-checked (2f4dedd55 and 1666ab124). Keys are
made up per run and never printed.
"""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import tag_integration as TI
from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import DATA_OBJECTS, DOMAIN
from tests.ha_connections import FakeConnection, _connection_form  # noqa: F401 — each test runs with both forms
from tests.test_phone_keys_admin_only import (  # noqa: F401 — the two autouse fixtures apply here too
    K, _forget_the_houses, _home_assistant_modules, _house, call, leaks, registered,
)


async def _member_house(monkeypatch):
    hass = _house(False)
    table = registered(hass, monkeypatch)
    h = await C._hidden_ready(hass)
    C._refresh_keys(hass, h)
    return hass, table, h


# ── A: a key field's turned-back key leaves through follow_page's own prefix test ──

@pytest.mark.parametrize("prefix", ["ble:IRK:", "ble:irk:"])
async def test_probe_notify_test_with_espresense_spelling_carries_no_key(monkeypatch, prefix):
    """notify_test's "key" is a place for a key, so ble:IRK:hidden-X comes back as ble:IRK:<key> (whole value, re-hides
    exactly). follow_page leaves out only a key that starts with "irk:", so this one goes into the link as it is, to
    the target the member picked."""
    hass, table, h = await _member_house(monkeypatch)
    tok = C._hide(h, K[0], "hex")
    sent: dict = {}
    from custom_components.padspan_ha import presence_coordinator as PC

    # The sender as it is since the alerts' places (fix/auto-detect-frozen): each (target, address) pair, one answer each.
    async def _alert(_hass, pairs, title, message, context=None, *, link="", repeats=None):
        sent["link"] = link
        return [(t, a, t, None) for t, a in pairs]
    monkeypatch.setattr(PC, "async_send_follow_alert", _alert)
    conn = FakeConnection(admin=False)
    msg = {"id": 8, "type": "padspan_ha/notify_test", "service": "notify.mobile_app_members_phone", "key": prefix + tok}
    assert await call(hass, table[msg["type"]][0], conn, msg)
    assert "link" in sent, "the test was not sent"
    assert not leaks([sent["link"].encode()]), "the Test's link, sent to the member's own phone, carries a key"


async def test_probe_follow_alert_link_for_an_espresense_phone_carries_no_key():
    """A Follow alert's link (presence_coordinator.py, follow_page(self.hass, key)) for a phone ESPresense knows by
    its key (ble:IRK:<KEY>), not saved in the device list. No stand-in needed: the object's own key."""
    from custom_components.padspan_ha.alert_link import follow_page
    hass = _house(False)
    await C._hidden_ready(hass)
    link = follow_page(hass, f"ble:IRK:{K[3].upper()}")
    assert not leaks([link.encode()]), "a Follow alert's link carries the phone's key"


# ── B: the card's tag id for a followed phone not heard now ───────────────────

@pytest.mark.parametrize("which", [0, 4], ids=["saved phone", "unsaved phone"])
async def test_probe_card_lists_the_tag_id_room_changes_go_under(which):
    """Follow keeps keys upper case (IRK:<KEY>); the resolver's object key is irk:<key>. The card (tags_status,
    followed_tag_ids) works the ID out from the followed entry while the phone is not heard; _emit_room_change from
    the object key. The release note tells owners to copy the card's id into their automations."""
    hass = _house(False)
    await C._hidden_ready(hass)
    card = TI.followed_tag_ids(hass, f"IRK:{K[which].upper()}", {})
    sent = TI.room_change_tag_id(hass, f"irk:{K[which]}")
    assert card == [sent], "the card lists a tag id that room changes are not sent under"


# ── C: Repairs names an automation by an id that holds the key ────────────────

async def test_probe_repairs_text_never_holds_a_key(monkeypatch):
    from tests.test_phone_tag_ids import _entity, _Issues
    fake = _Issues()
    monkeypatch.setattr(sys.modules["homeassistant.helpers"], "issue_registry", fake, raising=False)
    hass = _house(False)
    await C._hidden_ready(hass)
    old = f"padspan_irk_{K[4]}"
    auto = _entity(f"automation.{old}_arrives", f"{old} arrives", {"triggers": [{"trigger": "tag", "tag_id": old}]})
    hass.data["automation"] = SimpleNamespace(entities=[auto])
    TI.check_old_tag_ids(hass)
    text = fake.open[(DOMAIN, TI.OLD_TAG_ISSUE)]["translation_placeholders"]["waiting"]
    assert not leaks([text.encode()]), "the Repairs notice (repairs/list_issues is open to every user) holds a key"


async def test_probe_tag_id_of_another_kind_never_holds_a_house_key():
    """room_change_tag_id now asks entity_identity.moved (a prefix) rather than the phone-key rule: any other kind's
    key goes into the tag id as it is."""
    hass = _house(False)
    await C._hidden_ready(hass)
    tag = TI.room_change_tag_id(hass, f"entity:sensor.phone_{K[1]}_distance")
    assert not leaks([tag.encode()]), "a tag id holds one of the house's keys"


# ── B1: one guard per connection, let go at close ─────────────────────────────

async def test_probe_one_guard_per_connection_released_at_close():
    hass = _house(False)
    h = await C._hidden_ready(hass)
    seen: list = []

    def handler(_h, conn, msg):
        seen.append(conn)
        conn.send_result(msg["id"], {"ok": True})
    guarded = C.keys_guarded(handler)
    a, b = FakeConnection(admin=False), FakeConnection(admin=False)
    for conn, n in ((a, 1), (a, 2), (b, 1)):
        guarded(hass, conn, {"id": n, "type": "padspan_ha/x"})
    assert seen[0] is seen[1] and seen[2] is not seen[0], "the guard is not one per connection"
    assert seen[2]._conn is b and seen[0]._conn is a, "a guard sends to another connection"
    for unsub in list(a.subscriptions.values()):             # Home Assistant at close
        unsub()
    guards = hass.data[DOMAIN].get(C._DATA_GUARDS) or {}
    assert all(conn is not a for conn, _g in guards.values()), "a closed connection's guard is kept"


# ── A1 positive: a typed key in a member's text is refused ────────────────────

async def test_probe_member_typed_key_in_a_label_is_refused(monkeypatch):
    hass, table, _h = await _member_house(monkeypatch)
    saved: dict = {}

    async def _set(addr, label, *a, **kw):
        saved[addr] = label
    monkeypatch.setattr(hass.data[DOMAIN][DATA_OBJECTS], "async_set", _set, raising=False)
    for label in (f"irk:{K[1]}", K[1].upper()):
        conn = FakeConnection(admin=False)
        msg = {"id": 9, "type": "padspan_ha/object_label_set", "address": "C0:11:22:33:44:01", "label": label}
        assert await call(hass, table[msg["type"]][0], conn, msg)
    assert not leaks([json.dumps(saved).encode()]), "a member saved a typed key in a label"
