# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The independent review's probes of the phone-key rule, kept as regression tests. PYTEST_DONT_REWRITE

Each asserts what the owner's rule needs; each failed on the branch as first reviewed (c346d58c8). Keys are made up
per run (tests.test_phone_keys_admin_only.KEYS) and never printed: assertion messages name the path only. The way
back a probe asked of _keys_back is _member_message's now (None: a stand-in to search for, then refused).
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.const import DATA_OBJECTS, DATA_SETTINGS, DOMAIN
from tests.ha_connections import FakeConnection, _connection_form  # noqa: F401 — each test runs with both forms
from tests.test_phone_keys_admin_only import (  # noqa: F401 — the two autouse fixtures apply here too
    KEYS, K, _forget_the_houses, _home_assistant_modules, _house, call, leaks, registered,
)


async def _member_house(monkeypatch, on: bool = False):
    hass = _house(on)
    table = registered(hass, monkeypatch)
    h = await C._hidden_ready(hass)
    C._refresh_keys(hass, h)
    return hass, table, h


# ── A: the way back turns a stand-in into its key in free text ────────────────

async def test_probe_a_member_label_never_holds_a_phone_key(monkeypatch):
    """Enhanced security off (the default). A member's snapshot shows Alex's phone as irk:hidden-X. Sent back as a
    label, the guard turns it into the real key (_keys_back: _unhide strict=False, any field), and object_label_set
    saves it. A label is the label tracker's device name (device_tracker.py device_info) and so its friendly_name
    and entity id in Home Assistant's state machine and device registry, which every user reads, unguarded."""
    hass, table, h = await _member_house(monkeypatch)
    stand_in = "irk:" + C._hide(h, K[0], "hex")
    saved: dict = {}

    async def _set(addr, label, *a, **kw):
        saved[addr] = label
    monkeypatch.setattr(hass.data[DOMAIN][DATA_OBJECTS], "async_set", _set, raising=False)
    conn = FakeConnection(admin=False)
    msg = {"id": 7, "type": "padspan_ha/object_label_set", "address": "C0:11:22:33:44:01", "label": stand_in}
    assert await call(hass, table[msg["type"]][0], conn, msg)
    assert saved, "the label was not saved at all"
    assert not leaks([json.dumps(saved).encode()]), "a member's label holds a phone's key (stand-in turned back)"


async def test_probe_a_member_notify_test_link_carries_no_key(monkeypatch):
    """notify_test is open to everyone (EVERYDAY) and sends to the target the caller picks (their own phone's
    notify service). Its key is turned back by the guard; "hidden-X" taken from irk:hidden-X and sent alone turns
    back into the bare key (strict=False ignores the kind), which follow_page puts in the link as it is."""
    hass, table, h = await _member_house(monkeypatch)
    tok = C._hide(h, K[0], "hex")
    sent: dict = {}
    from custom_components.padspan_ha import presence_coordinator as PC

    # The sender as it is since the alerts' places (fix/auto-detect-frozen): each (target, address) pair, one answer
    # each. The Test's other way, an alert still on v0.38.374's rule (alert_recipients.async_send_alert), is handed
    # the same link: ws_notify builds it once, below.
    async def _alert(_hass, pairs, title, message, context=None, *, link="", repeats=None):
        sent["link"] = link
        return [(t, a, t, None) for t, a in pairs]
    monkeypatch.setattr(PC, "async_send_follow_alert", _alert)
    conn = FakeConnection(admin=False)
    msg = {"id": 8, "type": "padspan_ha/notify_test", "service": "notify.mobile_app_members_phone", "key": tok}
    assert await call(hass, table[msg["type"]][0], conn, msg)
    assert "link" in sent, "the test was not sent"
    assert not leaks([sent["link"].encode()]), "the Test's link, sent to the member's own phone, carries a key"
    src = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "ws_notify.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_notify_test("):]
    body = body[:body.index("\n@websocket_api") if "\n@websocket_api" in body else len(body)]
    assert body.count("link=follow_page(hass, key, hide)") == 2 and body.count("link=") == 2, "both ways get the one link"


async def test_probe_a_stand_in_without_its_prefix_is_not_a_key(monkeypatch):
    """_key_norm's own promise: a key's stand-in taken from "irk:" and sent back alone is never read as a key."""
    hass, _table, h = await _member_house(monkeypatch)
    tok = C._hide(h, K[0], "hex")
    out = C._member_message(h, {"id": 1, "type": "padspan_ha/x", "text": f"see {tok}"}, False)
    assert not isinstance(out, dict) or not leaks([json.dumps(out).encode()]), "a bare stand-in turned back into the bare key"


# ── A: existing houses' tag ids ───────────────────────────────────────────────

async def test_probe_a_followed_phones_tag_id_goes_by_its_padspan_id(monkeypatch):
    """The owner's choice (review A2, "Notice with new names"): a phone's room changes go under padspan_<its PadSpan
    ID>, never under padspan_irk_<key>; the old tags are removed at start and Repairs names any automation still
    waiting for one (tests/test_phone_tag_ids.py)."""
    from custom_components.padspan_ha.device_registry import key_padspan_id
    from custom_components.padspan_ha.tag_integration import TagIntegration, _sanitize_tag_id
    hass = _house(False)
    await C._hidden_ready(hass)
    scanned: list = []

    async def _scan(_hass, tag_id, device_id=None, context=None):
        scanned.append(tag_id)
    monkeypatch.setitem(sys.modules, "homeassistant.components.tag", SimpleNamespace(async_scan_tag=_scan))
    ti = TagIntegration(hass)
    for key in (f"irk:{K[3]}", f"ble:IRK:{K[3].upper()}"):          # not saved: the ID worked out from the key
        assert await ti._emit_room_change(key, "Hall", "Kitchen", {}, time.time())
        assert scanned[-1] == "padspan_" + key_padspan_id(key) != _sanitize_tag_id(key)
    saved = hass.data[DOMAIN]["device_registry"].resolve(f"irk:{K[0]}")      # saved: its saved ID
    assert await ti._emit_room_change(f"irk:{K[0]}", "Hall", "Kitchen", {}, time.time())
    assert scanned[-1] == f"padspan_{saved}"
    assert not leaks([json.dumps(scanned).encode()]), "a tag id holds a phone's key"


# ── B: a member's wall ────────────────────────────────────────────────────────

async def test_probe_b_a_member_wall_updates_its_own_screen(monkeypatch):
    """screens_update matches its own join by id(connection); the guard gives each command a new connection, so a
    member's wall never finds its own entry ({"updated": 0}). An administrator's does."""
    for admin in (True, False):
        hass = _house(False)
        hass.data[DOMAIN][DATA_SETTINGS].data["screens_remote_enabled"] = True
        table = registered(hass, monkeypatch)
        conn = FakeConnection(admin=admin)
        join = {"id": 1, "type": "padspan_ha/screens_join", "screen_id": "wall1", "name": "Hall wall", "page": "",
                "view": "overview", "kiosk": True, "build": "", "device": ""}
        assert await call(hass, table[join["type"]][0], conn, join)
        upd = {"id": 2, "type": "padspan_ha/screens_update", "screen_id": "wall1", "view": "atlas"}
        assert await call(hass, table[upd["type"]][0], conn, upd)
        got = json.loads(conn.sent[-1])["result"]["updated"]
        assert got == 1, f"{'an administrator' if admin else 'a member'}'s wall updated {got} of its own screens"


# ── C: an unknown stand-in of another kind is saved as it is ──────────────────

async def test_probe_c_an_unknown_stand_in_is_refused_whatever_its_prefix(monkeypatch):
    hass, _table, h = await _member_house(monkeypatch)
    out = C._member_message(h, {"id": 1, "type": "padspan_ha/x", "followed_addrs": ["hidden-000000000000"]}, False)
    assert out is None, "an unknown stand-in without irk: passes the guard and would be saved where it stood"


# ── cost: entity attributes are hidden at every write, administrators' screens too ──

async def test_probe_cost_of_hiding_entity_attributes(monkeypatch):
    """Informational: keys_hidden_everywhere runs at every PadSpan entity's state write (shown_to_everyone)."""
    hass = _house(False)
    h = await C._hidden_ready(hass)
    attrs = {"address": "5A:11:22:33:44:55", "padspan_id": "ps_0123456789ab", "rssi": -70, "age_s": 1.2,
             "user_label": "Alex's phone", "home": True, "last_room": "Kitchen",
             "room_reason": "strongest receiver kitchen_proxy_esp32 heard it at -61 dBm over 4 readings"}
    n = 2000
    t = time.perf_counter()
    for _ in range(n):
        C.keys_hidden_everywhere(hass, attrs)
    per = (time.perf_counter() - t) / n * 1e6
    print(f"\nkeys_hidden_everywhere: {per:.1f} us per entity write ({len(h.get('keys') or ())} key spellings held)")
    assert per < 2000


async def test_probe_cost_of_a_member_snapshot_poll(monkeypatch):
    """Informational: a member's live_snapshot poll against an administrator's, a big house (4000 objects)."""
    import os
    import random
    hass = _house(False)
    table = registered(hass, monkeypatch)
    await C._hidden_ready(hass)
    dom = hass.data[DOMAIN]
    exp, snap = dom["snapshot_cache"]
    many = [{"key": f"ble:{':'.join(f'{random.randrange(256):02X}' for _ in range(6))}", "name": f"Device {i}",
             "kind": "ble", "room": "Kitchen", "x_m": 1.0, "y_m": 1.0, "floor_id": "main", "age_s": 3.0,
             "device": {"device_id": os.urandom(16).hex()}, "padspan_id": "ps_" + os.urandom(6).hex(),
             "sources": [{"source": "AA:BB:CC:DD:EE:FF", "rssi": -70}] * 4} for i in range(4000)]
    snap = {**snap, "objects": {**snap["objects"], "list": [*snap["objects"]["list"], *many]}}
    dom["snapshot_cache"] = (exp, snap)
    handler = table["padspan_ha/live_snapshot"][0]
    best = {}
    for admin in (True, False, True, False):
        conn = FakeConnection(admin=admin)
        t = time.perf_counter()
        assert await call(hass, handler, conn, {"id": 3, "type": "padspan_ha/live_snapshot"})
        dt = time.perf_counter() - t
        best[admin] = min(best.get(admin, 1e9), dt)
        size = len(conn.sent[-1])
        if not admin:
            assert not leaks(conn.sent)
    print(f"\nlive_snapshot {size / 1e6:.1f} MB: administrator {best[True] * 1000:.0f} ms, member "
          f"{best[False] * 1000:.0f} ms (+{(best[False] - best[True]) * 1000:.0f} ms per poll per member screen)")
