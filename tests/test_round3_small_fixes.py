# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Round 3 small fixes (2026-10-12): Traceback distance, Forensics count and
search race, scene rules, dump_devices, deleting a PadSpan device."""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from unittest.mock import MagicMock

from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN

_VIEWS = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"


def _run(coro):
    return asyncio.run(coro)


def test_distance_travelled_reads_the_recorded_metres():
    """Frames carry x_m/y_m; it read x/y/m, so every step fell back to the
    room centre and a day in one open-plan room showed 0 m."""
    src = (_VIEWS / "traceback.js").read_text(encoding="utf-8")
    assert "if (o.x_m != null && o.y_m != null) pos = [o.x_m, o.y_m];" in src


def test_forensics_more_count_uses_the_true_total():
    src = (_VIEWS / "forensics.js").read_text(encoding="utf-8")
    assert "const total = Number(r.session_count) || sess.length;" in src
    assert "earlier session(s) in this window not included" in src


def test_forensics_search_iterates_a_copy():
    """The query ran in the executor over the live dict the 60 s tick adds
    to and deletes from: "changed size during iteration", Search failed."""
    from custom_components.padspan_ha.forensics_store import ForensicsStore
    from custom_components.padspan_ha import ws_forensics
    assert "list(fs.addrs.items())" in inspect.getsource(ws_forensics)
    fs = ForensicsStore.__new__(ForensicsStore)
    fs.addrs = {}
    assert fs.query(0, 10, 500, [("AA", {"sessions": [[1, 5, -60, ["s1"]]], "name": ""})]) is not None


def test_a_scene_turn_off_rule_is_refused():
    """HA has no scene.turn_off: the rule saved fine and never did anything."""
    from custom_components.padspan_ha import ws_settings as WS
    from tests.test_house3d_store import _house as _h
    h = _h(on=False)
    st = h.data[DOMAIN][DATA_SETTINGS]

    async def _set(**kw):
        st.data.update(kw)
    st.async_set = _set
    conn = MagicMock()
    conn.user = MagicMock(is_admin=True)
    rules = [{"id": "a", "trigger": "arrive", "device_key": "k", "device_label": "Keys",
              "action": "turn_off", "entity_id": "scene.movie"},
             {"id": "b", "trigger": "arrive", "device_key": "k", "device_label": "Keys",
              "action": "turn_on", "entity_id": "scene.movie"}]
    _run(WS.ws_settings_set(h, conn, {"id": 1, "type": "padspan_ha/settings_set", "padspan_automations": rules}))
    assert [r["id"] for r in st.data["padspan_automations"]] == ["b"]
    assert 'ent.startsWith("scene.") && actionSel.value === "turn_off"' in (_VIEWS / "settings.js").read_text(encoding="utf-8")


def test_dump_devices_honours_notify_false_and_has_no_target():
    import custom_components.padspan_ha as pkg
    src = inspect.getsource(pkg)
    assert 'if not call.data.get("notify", True):' in src
    yaml = (Path(pkg.__file__).parent / "services.yaml").read_text(encoding="utf-8")
    block = yaml[yaml.index("dump_devices:"):yaml.index("wled_on:")]
    assert "target:" not in block


def test_a_padspan_device_can_be_deleted_from_its_page(monkeypatch):
    """A device no running entity of PadSpan's sits on can be deleted. One with one is refused, whatever id it or its
    entities go by (its PadSpan ID, one worked out from a key, the PadSpan ID with a number after it), and so is the
    occupancy sensor's while it is on: their entities would not be created again until a restart."""
    import custom_components.padspan_ha as pkg
    from types import SimpleNamespace
    from homeassistant.helpers import entity_platform as ep, entity_registry as er
    from custom_components.padspan_ha.device_registry import key_padspan_id
    on = {"keys": ["device_tracker.keys", "sensor.keys_area"], "gone": ["sensor.old_area"],
          "box": ["sensor.box_area"], "second": ["sensor.box_area_2"]}
    monkeypatch.setattr(er, "async_get", lambda h: "the registry", raising=False)
    monkeypatch.setattr(er, "async_entries_for_device",
                        lambda reg, did: [SimpleNamespace(entity_id=e) for e in on.get(did, [])], raising=False)
    monkeypatch.setattr(ep, "async_get_platforms", lambda h, d: [
        SimpleNamespace(entities={"device_tracker.keys": 0}), SimpleNamespace(entities={"sensor.box_area": 0})],
        raising=False)
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    dev = lambda did, uid: MagicMock(id=did, identifiers={(DOMAIN, uid)})
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev("gone", "ps_gone"))) is True
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev("keys", "ps_live"))) is False
    worked = dev("box", key_padspan_id("ibeacon:u:1:2"))
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), worked)) is False
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev("second", "ps_live__2"))) is True
    # A labelled device none of whose entities runs (all disabled, or the entry not loaded) is refused too, by the ids
    # its entities and device go by: its PadSpan ID, the one worked out from a phone's IRK, a key, its address.
    coord = MagicMock()
    coord.data = {"ble:AA": {"user_label": "Keys", "padspan_id": "ps_keys", "address": "AA"},
                  "irk:" + "ab" * 16: {"user_label": "Phone", "kind": "private_ble"}}
    hass.data[DOMAIN]["presence_coordinator"] = coord
    for did, uid in (("d1", "ps_keys"), ("d2", key_padspan_id("irk:" + "ab" * 16)), ("d3", "AA"), ("d4", "ble:AA")):
        assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev(did, uid))) is False, uid
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev("d5", "ps_gone"))) is True
    hass.data[DOMAIN].pop("presence_coordinator")
    from custom_components.padspan_ha.const import DATA_SETTINGS
    hass.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"ha_entity_occupancy_enabled": True})
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev("o", "padspan_occupancy"))) is False
    hass.data[DOMAIN][DATA_SETTINGS] = SimpleNamespace(data={"ha_entity_occupancy_enabled": False})
    assert asyncio.run(pkg.async_remove_config_entry_device(hass, MagicMock(), dev("o", "padspan_occupancy"))) is True


def test_forensics_keeps_a_frequent_visitor_for_the_whole_retention():
    """A fixed 50-session cap dropped a car that visits four times a day after
    12 days, inside a 30-day retention, and the search then called the list
    complete. The cap grows with the retention chosen."""
    from unittest.mock import AsyncMock
    from custom_components.padspan_ha.forensics_store import ForensicsStore
    s = ForensicsStore.__new__(ForensicsStore)
    s.hass = MagicMock(); s.store = AsyncMock(); s.addrs = {}; s._dirty = False; s._last_save_ts = 0.0
    car = "AA:BB:CC:DD:EE:01"
    day0 = 1_760_000_000
    s.prune(30, now=day0)                      # the 60 s tick sets the cap from the retention
    for d in range(20):
        for visit in range(4):
            start = day0 + d * 86400 + visit * 6 * 3600
            for m in range(3):
                s.record_sightings([{"address": car, "rssi": -70, "source": "s1", "age_s": 1}], now=start + m * 60)
    s.prune(30, now=day0 + 20 * 86400)
    assert len(s.addrs[car]["sessions"]) == 80
    assert [x["address"] for x in s.query(day0 + 3 * 86400, day0 + 4 * 86400)] == [car]


def test_lost_and_found_is_fetched_again_after_a_minute():
    """Fetched once per panel lifetime, a wall tablet kept showing where the
    keys were yesterday; a failed fetch cached {} for good."""
    src = (_VIEWS / "objects.js").read_text(encoding="utf-8")
    assert "const _lfStale = Date.now() - (ctx.state._lostAndFoundAt || 0) > 60000;" in src
    assert ".catch(() => { if (ctx.state._lostAndFound === undefined) ctx.state._lostAndFound = {}; })" in src


def test_insights_and_busy_times_need_no_floor_plan():
    """Traceback returned "No maps uploaded yet" before anything else, and
    Insights/Busy Times live only inside it - a rooms-only house had history
    but no way to see it."""
    src = (_VIEWS / "traceback.js").read_text(encoding="utf-8")
    block = src[src.index("if (!maps_list.length) {"):]
    block = block[:block.index("return outer;")]
    assert "insightsView.render(ctx)" in block and "busyTimesView.render(ctx)" in block


def test_a_backwards_custom_range_is_swapped():
    src = (_VIEWS / "traceback.js").read_text(encoding="utf-8")
    assert "if (tb.startTs > tb.endTs) [tb.startTs, tb.endTs] = [tb.endTs, tb.startTs];" in src
