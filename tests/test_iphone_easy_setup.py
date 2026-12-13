# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""An ordinary household gets its iPhone tracked without outside help (2026-12-13).

- An iPhone's row on the Overview never gets the Android steps or "already
  tracked via iBeacon", whatever the iPhone setting says; its Setup opens the
  key reader's steps, named and given to its person (the Home Assistant person
  whose trackers include the phone's own), and a key linked to that person or
  labelled for the phone shows the row done, with its room.
- Every way of saving a key asks its name and whose it is, and links it the
  one way (views/iphone_irk.js linkKey).
- Bluetooth → ESPHome Configs has the key reader's ready-made config.
- The room-scan walk-through says up front when the phone has no LiDAR
  (apple_models.py, the one table).

tests/js/iphone_easy.mjs runs the shipped overview.js, bluetooth.js and rough_plan.js.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import apple_models as AM
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_companion as WC

_ROOT = Path(__file__).resolve().parents[1]
_VIEWS = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
_KEY = "irk:00112233445566778899aabbccddeeff"
_KEY2 = "irk:ffeeddccbbaa99887766554433221100"


# ── The LiDAR table ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("model,has", [
    ("iPhone13,3", True), ("iPhone13,4", True), ("iPhone16,1", True), ("iPhone18,1", True), ("iPhone18,2", True),
    ("iPad8,9", True), ("iPad8,12", True), ("iPad13,4", True), ("iPad14,6", True), ("iPad16,3", True),
    ("iPhone18,3", False), ("iPhone18,4", False), ("iPhone17,5", False), ("iPhone13,2", False), ("iPhone14,6", False),
    ("iPhone12,3", False), ("iPhone10,6", False), ("iPhone1,1", False), ("iPod9,1", False),
    ("iPad8,1", False), ("iPad8,8", False), ("iPad7,3", False), ("iPad13,18", False), ("iPad16,8", False),
    # Unknown: newer than the table, an identifier it has no row for, not an identifier at all.
    ("iPhone19,1", None), ("iPhone18,9", None), ("iPad17,1", None), ("iPad9,1", None),
    ("iPhone 17", None), ("", None), (None, None), ("MacBookPro18,3", None), ("Watch7,1", None),
])
def test_lidar_is_said_only_where_known(model, has):
    assert AM.lidar(model) is has


def test_the_table_names_what_it_knows():
    assert AM.marketing_name("iPhone18,3") == "iPhone 17"
    assert AM.marketing_name("iPhone16,1") == "iPhone 15 Pro"
    assert AM.marketing_name("iPhone10,6") == ""          # known to have none by its age, not named
    assert not set(AM.LIDAR) & set(AM.NO_LIDAR)
    # Every Pro iPhone from the 12 Pro on has it; no other iPhone does.
    assert all("Pro" in n for k, n in AM.LIDAR.items() if k.startswith("iPhone"))
    assert not any("Pro" in n for k, n in AM.NO_LIDAR.items() if k.startswith("iPhone") and not k.startswith("iPhone12,"))
    assert AM.is_apple_handheld("iPad16,3") and not AM.is_apple_handheld("MacBookPro18,3")


def _conn(uid):
    return SimpleNamespace(user=SimpleNamespace(id=uid), send_result=MagicMock())


def _apple_hass(monkeypatch, entries, devices):
    from homeassistant.helpers import device_registry as dr_mod
    monkeypatch.setattr(dr_mod, "async_get", lambda h: object(), raising=False)
    monkeypatch.setattr(dr_mod, "async_entries_for_config_entry", lambda reg, eid: devices.get(eid, []), raising=False)
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = entries
    return hass


def _dev(name, model):
    return SimpleNamespace(name=name, name_by_user=None, model=model)


def test_only_the_signed_in_users_own_apple_devices(monkeypatch):
    entries = [SimpleNamespace(entry_id="a", data={"user_id": "u1", "device_name": "Sam's iPhone"}),
               SimpleNamespace(entry_id="b", data={"user_id": "u1"}),
               SimpleNamespace(entry_id="c", data={"user_id": "u2"}),
               SimpleNamespace(entry_id="d", data={"user_id": "u1"})]
    devices = {"a": [_dev("Sam's iPhone", "iPhone18,3")], "b": [_dev("Sam's iPad", "iPad16,3")],
               "c": [_dev("Alex's iPhone", "iPhone16,1")], "d": [_dev("Sam's Mac", "MacBookPro18,3")]}
    hass = _apple_hass(monkeypatch, entries, devices)
    conn = _conn("u1")
    asyncio.new_event_loop().run_until_complete(WC.ws_my_apple_devices(hass, conn, {"id": 1}))
    got = conn.send_result.call_args.args[1]["devices"]
    assert got == [
        {"name": "Sam's iPhone", "model": "iPhone18,3", "model_name": "iPhone 17", "lidar": False},
        {"name": "Sam's iPad", "model": "iPad16,3", "model_name": "iPad Pro (2024)", "lidar": True},
    ]


def test_a_user_with_no_registration_gets_none(monkeypatch):
    hass = _apple_hass(monkeypatch, [SimpleNamespace(entry_id="c", data={"user_id": "u2"})], {"c": [_dev("Alex's iPhone", "iPhone16,1")]})
    conn = _conn("u1")
    asyncio.new_event_loop().run_until_complete(WC.ws_my_apple_devices(hass, conn, {"id": 1}))
    assert conn.send_result.call_args.args[1] == {"devices": []}


# ── Whose phone, and its key ──────────────────────────────────────────────────

def test_the_person_is_the_one_whose_trackers_include_the_phones():
    persons = {"person.sam": ["device_tracker.sams_iphone", "device_tracker.gps"], "person.alex": ["device_tracker.pixel"]}
    assert WC.person_for_trackers({"device_tracker.sams_iphone"}, persons) == "person.sam"
    assert WC.person_for_trackers({"device_tracker.other"}, persons) == ""
    assert WC.person_for_trackers(set(), persons) == ""
    # Two people claiming the same phone: no guess.
    assert WC.person_for_trackers({"device_tracker.x"}, {"person.a": ["device_tracker.x"], "person.b": ["device_tracker.x"]}) == ""


def test_the_key_linked_to_the_phone():
    known = {_KEY, _KEY2}
    labels = {_KEY: "Sam's Watch", _KEY2: "Sam's iPhone"}
    # Of a person's keys, the one labelled for this phone.
    assert WC.linked_key("person.sam", "Sam's iPhone", {"person.sam": [_KEY, _KEY2]}, labels, known) == (_KEY2, "person")
    # A person's one key.
    assert WC.linked_key("person.sam", "Sam's iPhone", {"person.sam": [_KEY]}, {}, known) == (_KEY, "person")
    # A key no longer held is no key; nor is something carried that isn't a key.
    assert WC.linked_key("person.sam", "Phone", {"person.sam": ["irk:gone", "ibeacon:x:1:2"]}, {}, known) == ("", "")
    # No person: the key labelled with this phone's name (letters and digits compared), and only one.
    assert WC.linked_key("", "Sams iPhone", {}, labels, known) == (_KEY2, "label")
    assert WC.linked_key("", "Sam's iPhone", {}, {_KEY: "Sam's iPhone", _KEY2: "Sam's iPhone"}, known) == ("", "")
    assert WC.linked_key("", "", {}, labels, known) == ("", "")


async def _link(phones, *, persons=None, carries=None, labels=None, devices=(), trackers=()):
    hass = MagicMock()
    hass.states.async_all.return_value = [SimpleNamespace(entity_id=p, attributes={"device_trackers": dts}) for p, dts in (persons or {}).items()]
    store = SimpleNamespace(all=lambda: {k: {"label": v} for k, v in (labels or {}).items()})
    hass.data = {WC.DOMAIN: {WC.DATA_OBJECTS: store}}
    resolver = SimpleNamespace(_devices=[{"canonical_id": c, "name": n} for c, n in devices])
    ent_reg = SimpleNamespace(entities={e: SimpleNamespace(entity_id=e, device_id=d) for e, d in trackers})
    orig_r, orig_s = WC._get_ble_resolver, WC._get_settings

    async def _res(h):
        return resolver
    WC._get_ble_resolver, WC._get_settings = _res, (lambda h: {"atlas_3d_carries": carries or {}})
    try:
        await WC._link_phone_keys(hass, ent_reg, phones)
    finally:
        WC._get_ble_resolver, WC._get_settings = orig_r, orig_s
    return phones


def test_every_tier_gets_its_person_and_key():
    phones = [{"device_name": "Sam's iPhone", "device_id": "d1", "has_irk": False, "irk_canonical": "", "found_via": "notify_service"},
              {"device_name": "Pixel", "device_id": "d2", "has_irk": False, "irk_canonical": ""}]
    asyncio.new_event_loop().run_until_complete(_link(
        phones, persons={"person.sam": ["device_tracker.sams_iphone"]}, carries={"person.sam": [_KEY]},
        devices=[(_KEY, "Garage ESP32")], trackers=[("device_tracker.sams_iphone", "d1"), ("device_tracker.pixel", "d2")]))
    assert phones[0]["person"] == "person.sam" and phones[0]["has_irk"] and phones[0]["irk_canonical"] == _KEY
    assert phones[0]["key_via"] == "person"
    assert phones[1]["person"] == "" and not phones[1]["has_irk"] and phones[1]["key_via"] == ""


def test_the_old_name_match_stays_the_fallback():
    phones = [{"device_name": "Sam's iPhone", "device_id": "", "has_irk": False, "irk_canonical": ""},
              {"device_name": "Kept", "device_id": "", "has_irk": True, "irk_canonical": _KEY2}]
    asyncio.new_event_loop().run_until_complete(_link(phones, devices=[(_KEY, "sam's iphone 15")]))
    assert phones[0]["has_irk"] and phones[0]["irk_canonical"] == _KEY and phones[0]["key_via"] == "name"
    # A row that already had its key keeps it.
    assert phones[1]["has_irk"] and phones[1]["irk_canonical"] == _KEY2 and phones[1]["key_via"] == "name"


def test_discover_links_after_every_tier():
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_companion.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_companion_discover"):src.index("async def ws_companion_follow")]
    assert body.count("await _link_phone_keys(hass, ent_reg, phones)") == 1
    assert body.index("await _link_phone_keys") > body.index("# ── Broad device search")
    # The name rule is one helper now, used where it always was.
    assert body.count("_name_matched_key(") == 2 and "_dev_name in device_name.lower()" not in body


# ── Saving a key: a name and a person, the one way ─────────────────────────────

def test_every_save_links_its_key_the_one_way():
    ip = (_VIEWS / "iphone_irk.js").read_text(encoding="utf-8")
    assert "export async function linkKey(ctx, key, name, person, where" in ip and "_linkKey" not in ip
    where = {"capture": "iphone_irk.js", "manager": "bluetooth.js", "overview": "overview.js", "settings": "settings.js",
             "settings_found": "settings.js"}
    for w, f in where.items():
        assert f'"{w}")' in (_VIEWS / f).read_text(encoding="utf-8"), (w, f)
        assert f"phone_key_saved_{w}" in T.EVENTS
    assert {"phone_key_person", "phone_key_nobody", "phone_key_row_setup", "phone_key_row_done"} <= T.EVENTS
    st = (_VIEWS / "settings.js").read_text(encoding="utf-8")
    # Auto-detect saves under the name typed, never the ESP32's (item.name only offered for a system bond).
    assert '{ irk: item.irk_hex, name: item.name || "Phone" }' not in st
    assert 'item.source === "irk_capture" ? "" : (item.name || "")' in st
    # Where keys are stored is unchanged: Settings' card still makes Private BLE Device entries, the IRK Manager
    # and the rows still keep them in PadSpan's own list.
    assert st.count('"padspan_ha/private_ble_add_irk"') == 2
    assert '"padspan_ha/irk_add"' in (_VIEWS / "overview.js").read_text(encoding="utf-8")


def test_private_ble_add_irk_says_the_keys_id():
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_irk.py").read_text(encoding="utf-8")
    assert '"canonical_id": canonical_id,' in src and "d.get(\"irk_bytes\") in (irk_bytes, irk_bytes_reversed)" in src


def test_the_out_of_date_words_are_gone():
    bt = (_VIEWS / "bluetooth.js").read_text(encoding="utf-8")
    st = (_VIEWS / "settings.js").read_text(encoding="utf-8")
    ip = (_VIEWS / "iphone_irk.js").read_text(encoding="utf-8")
    for js in (bt, st):
        assert "serial output" not in js
    assert "Private BLE Device integration not installed" not in bt
    assert "No system Bluetooth bonds found" not in bt
    assert "Track My Phone" not in st
    assert "under Other Devices" not in ip and "Keyboard or Heart Sensor" not in ip


# ── The walk-through's words are counted ───────────────────────────────────────

def test_the_walk_through_counts_what_it_said():
    for w in ("walk_lidar_yes", "walk_lidar_no", "walk_lidar_unknown", "walk_other_ways"):
        assert w in T.ROUGH_PLAN_WALK and T.event_allowed(f"rough_plan:{w}")


# ── The panel, run ─────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def run() -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(_ROOT / "tests" / "js" / "iphone_easy.mjs"), str(_ROOT).replace("\\", "/")],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in r.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{r.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix,least", [("row:", 22), ("save:", 10), ("manager:", 6), ("config:", 7), ("lidar:", 10)])
def test_the_panel(run: dict, prefix: str, least: int) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert len(got) >= least, f"{prefix} ran {len(got)} of {least}: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)
