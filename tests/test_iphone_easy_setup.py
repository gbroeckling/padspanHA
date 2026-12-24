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


def _rec(key, device_id=""):
    r = {"name": "x", "irk_hex": key[4:]}
    if device_id:
        r["device_id"] = device_id
    return r


def test_only_a_key_saved_for_that_phone_marks_it():
    known = {_KEY, _KEY2}
    # Captured again: the most recent tie wins, whatever the list order; without a time, the later record.
    assert WC.phone_key("iphone", [_rec(_KEY, "iphone"), _rec(_KEY2, "iphone")], known) == _KEY2
    assert WC.phone_key("iphone", [{**_rec(_KEY, "iphone"), "tied_at": 200}, {**_rec(_KEY2, "iphone"), "tied_at": 100}], known) == _KEY
    assert WC.phone_key("iphone", [_rec(_KEY, "iphone")], known) == _KEY
    assert WC.phone_key("iphone", [_rec(_KEY, "watch")], known) == ""
    assert WC.phone_key("iphone", [_rec(_KEY)], known) == ""                  # saved before: no tie
    assert WC.phone_key("iphone", [_rec(_KEY, "iphone")], {_KEY2}) == ""     # removed from the resolver: no key
    assert WC.phone_key("", [_rec(_KEY, "")], known) == ""


async def _link(phones, *, persons=None, irk_devices=(), devices=(), trackers=(), carries=None, labels=None):
    hass = MagicMock()
    hass.states.async_all.return_value = [SimpleNamespace(entity_id=p, attributes={"device_trackers": dts}) for p, dts in (persons or {}).items()]
    store = SimpleNamespace(all=lambda: {k: {"label": v} for k, v in (labels or {}).items()})
    # The settings store as it is, keys and all: _link_phone_keys reads it, not _get_settings (which leaves keys out).
    settings = SimpleNamespace(data={"irk_devices": [dict(r) for r in irk_devices], "atlas_3d_carries": carries or {}})
    hass.data = {WC.DOMAIN: {WC.DATA_OBJECTS: store, WC.DATA_SETTINGS: settings}}
    resolver = SimpleNamespace(_devices=[{"canonical_id": c, "name": n} for c, n in devices])
    ent_reg = SimpleNamespace(entities={e: SimpleNamespace(entity_id=e, device_id=d) for e, d in trackers})
    orig_r = WC._get_ble_resolver

    async def _res(h):
        return resolver
    WC._get_ble_resolver = _res
    try:
        await WC._link_phone_keys(hass, ent_reg, phones)
    finally:
        WC._get_ble_resolver = orig_r
    return phones


def _row(name, device_id, **kw):
    return {"device_name": name, "device_id": device_id, "has_irk": False, "irk_canonical": "", **kw}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_a_watch_key_alone_leaves_the_iphone_untracked():
    """The person carries only their Apple Watch's key (labelled, given to them): their iPhone is not tracked by it."""
    phones = [_row("Sam's iPhone", "d1")]
    _run(_link(phones, persons={"person.sam": ["device_tracker.sams_iphone"]}, trackers=[("device_tracker.sams_iphone", "d1")],
               irk_devices=[_rec(_KEY)], devices=[(_KEY, "Sam's Watch")], carries={"person.sam": [_KEY]}, labels={_KEY: "Sam's Watch"}))
    assert phones[0]["person"] == "person.sam" and not phones[0]["has_irk"] and phones[0]["key_via"] == ""


def test_two_phones_called_iphone_only_the_saved_one_is_tracked():
    """Since iOS 16 two iPhones may both be called "iPhone": a label or a name can't tell them apart, the tie can."""
    phones = [_row("iPhone", "a"), _row("iPhone", "b")]
    _run(_link(phones, persons={"person.sam": ["device_tracker.a"], "person.alex": ["device_tracker.b"]},
               trackers=[("device_tracker.a", "a"), ("device_tracker.b", "b")],
               irk_devices=[_rec(_KEY, "a")], devices=[(_KEY, "iPhone")], carries={"person.alex": [_KEY]}, labels={_KEY: "iPhone"}))
    assert phones[0]["has_irk"] and phones[0]["irk_canonical"] == _KEY and phones[0]["key_via"] == "phone"
    assert not phones[1]["has_irk"] and phones[1]["key_via"] == ""


def test_an_ipads_key_does_not_track_the_same_persons_pixel():
    phones = [_row("Pixel", "p"), _row("Sam's iPad", "i")]
    _run(_link(phones, persons={"person.sam": ["device_tracker.p", "device_tracker.i"]},
               trackers=[("device_tracker.p", "p"), ("device_tracker.i", "i")],
               irk_devices=[_rec(_KEY, "i")], devices=[(_KEY, "Sam's iPad")], carries={"person.sam": [_KEY]}))
    assert not phones[0]["has_irk"] and phones[0]["key_via"] == ""
    assert phones[1]["has_irk"] and phones[1]["key_via"] == "phone"


def test_rows_from_before_read_as_they_did():
    """No tie: what the first two tiers found by name stays; the later tiers stay "no IRK", whatever the names say."""
    phones = [_row("Kept", "", has_irk=True, irk_canonical=_KEY2), _row("Sam's iPhone", "", found_via="notify_service")]
    _run(_link(phones, devices=[(_KEY, "sam's iphone 15"), (_KEY2, "Kept")], irk_devices=[_rec(_KEY), _rec(_KEY2)]))
    assert phones[0]["has_irk"] and phones[0]["irk_canonical"] == _KEY2
    assert not phones[1]["has_irk"] and phones[1]["irk_canonical"] == ""


def test_a_failure_never_empties_the_list():
    phones = [_row("Sam's iPhone", "d1")]
    hass = MagicMock()
    hass.states.async_all.side_effect = RuntimeError("boom")
    ent_reg = SimpleNamespace(entities=None)          # .values() raises
    _run(WC._link_phone_keys(hass, ent_reg, phones))
    assert phones[0]["device_name"] == "Sam's iPhone"


def test_the_tie_is_read_from_the_store_not_the_callers_settings():
    """_get_settings (what a caller gets) leaves each key out of irk_devices; the tie must not go through it."""
    from custom_components.padspan_ha import ws_common
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_companion.py").read_text(encoding="utf-8")
    link = src[src.index("async def _link_phone_keys"):src.index("async def ws_my_apple_devices")]
    assert "_get_settings(" not in link and '.get("irk_devices")' in link
    hass = MagicMock()
    hass.data = {ws_common.DOMAIN: {ws_common.DATA_SETTINGS: SimpleNamespace(data={"irk_devices": [_rec(_KEY, "dev-sam")]})}}
    try:
        redacted = ws_common._get_settings(hass).get("irk_devices") or []
    except Exception:
        redacted = None
    if redacted is not None:
        assert all("irk_hex" not in r for r in redacted)          # why: through it, the key is gone
    phones = [_row("Sam's iPhone", "dev-sam")]
    _run(_link(phones, irk_devices=[_rec(_KEY, "dev-sam")], devices=[(_KEY, "Sam's iPhone")]))
    assert phones[0]["key_via"] == "phone" and phones[0]["irk_canonical"] == _KEY


def test_irk_add_keeps_the_phone_on_the_keys_own_record():
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_irk.py").read_text(encoding="utf-8")
    assert 'vol.Optional("device_id"): id_text,' in src and 'rec["device_id"] = device_id' in src


def test_discover_links_after_every_tier():
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_companion.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_companion_discover"):src.index("async def ws_companion_follow")]
    assert body.count("await _link_phone_keys(hass, ent_reg, phones)") == 1
    assert body.index("await _link_phone_keys") > body.index("# ── Broad device search")
    # The name rule is one helper, used where it always was (the first two tiers) and nowhere else.
    assert body.count("_name_matched_key(") == 2 and "_dev_name in device_name.lower()" not in body
    link = src[src.index("async def _link_phone_keys"):src.index("async def ws_my_apple_devices")]
    assert "_name_matched_key(" not in link and "atlas_3d_carries" not in link


# ── Saving a key: a name and a person, the one way ─────────────────────────────

def test_every_save_links_its_key_the_one_way():
    ip = (_VIEWS / "iphone_irk.js").read_text(encoding="utf-8")
    assert "export async function linkKey(ctx, key, name, person, where" in ip and "_linkKey" not in ip
    where = {"capture": "iphone_irk.js", "manager": "bluetooth.js", "card": "bluetooth.js", "overview": "overview.js",
             "settings": "settings.js", "settings_found": "settings.js"}
    for w, f in where.items():
        assert f'"{w}"))' in (_VIEWS / f).read_text(encoding="utf-8") or f'"{w}")' in (_VIEWS / f).read_text(encoding="utf-8"), (w, f)
        assert f"phone_key_saved_{w}" in T.EVENTS and f'a.telemetryEvent("phone_key_saved_{w}")' in ip
    assert {"phone_key_person", "phone_key_nobody", "phone_key_row_setup", "phone_key_row_done"} <= T.EVENTS
    st = (_VIEWS / "settings.js").read_text(encoding="utf-8")
    # Auto-detect saves under the name typed; left blank, under the name it always did (no refusal).
    assert 'const name = (keyF && keyF.name()) || item.name || "Phone";' in st and "Type its name first." not in st
    # The generic forms keep their old default name; the person is optional.
    bt = (_VIEWS / "bluetooth.js").read_text(encoding="utf-8")
    assert 'const name = nameInp.value.trim() || "PadSpan Device";' in bt and "Type its name first." not in bt
    # Auto-detect's silent save of this Home Assistant's own Bluetooth bonds is as it was.
    assert 'await ctx.actions.wsCall("padspan_ha/irk_add", { name: f.name || "Auto-detected", irk_hex: f.irk_hex });' in bt
    # Where keys are stored is unchanged: Settings' card still makes Private BLE Device entries, the IRK Manager
    # and the rows still keep them in PadSpan's own list.
    assert st.count('"padspan_ha/private_ble_add_irk"') == 2
    assert '"padspan_ha/irk_add"' in (_VIEWS / "overview.js").read_text(encoding="utf-8")


def test_android_rows_are_as_they_were():
    """The owner was told nothing changes for Android phones: their rows save exactly as on origin/main."""
    ov = (_VIEWS / "overview.js").read_text(encoding="utf-8")
    assert ov.count("""else await ctx.actions.wsCall("padspan_ha/irk_add", {""") == 2
    assert "if (!keyFields || !irkAdd || !isApplePhone(phone)) return null;" in ov


def test_the_steps_an_iphone_row_opened_close_with_it():
    panel = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    # One place clears them (and the phone they were for, and the Bluetooth view's notes), from every way out.
    assert panel.count("this.state._iphoneSetup = false") == 1 and panel.count("this._leaveKeySteps()") == 2
    assert panel.count("this._leaveView(id)") == 2, "the menu and the links, through one"
    body = panel[panel.index("_leaveKeySteps(){"):panel.index("_leaveView(id){")]
    assert "this.state._irkCapture.deviceId = \"\"" in body and "_irkAddNote = null" in body and "_pbleAddNote = null" in body


def test_a_mac_is_no_phone():
    ip = (_VIEWS / "iphone_irk.js").read_text(encoding="utf-8")
    assert "if (/^\\s*(mac|imac)/i.test(p.model || \"\")" in ip


def test_private_ble_add_irk_says_the_keys_id():
    """The id the resolver tracks the key by, in either byte order: the one lookup add_key's answers use too."""
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_irk.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_private_ble_add_irk("):src.index("async def ws_private_ble_delete_irk(")]
    assert '"canonical_id": canonical_id,' in body and "canonical_id = await tracked_id(hass, irk_bytes)" in body


def test_the_out_of_date_words_are_gone():
    bt = (_VIEWS / "bluetooth.js").read_text(encoding="utf-8")
    st = (_VIEWS / "settings.js").read_text(encoding="utf-8")
    ip = (_VIEWS / "iphone_irk.js").read_text(encoding="utf-8")
    for js in (bt, st):
        assert "serial output" not in js
    assert "Private BLE Device integration not installed" not in bt
    assert "No system Bluetooth bonds found" not in bt
    assert "Track My Phone" not in st
    # Every "go here" names a path that always exists: the iPhone's row on the Overview, not a card behind switches.
    for js in (bt, st):
        assert "IRK Manager → Track your phone" not in js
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


@pytest.mark.parametrize("prefix,least", [("row:", 22), ("save:", 25), ("manager:", 6), ("config:", 7), ("lidar:", 10), ("nits:", 5)])
def test_the_panel(run: dict, prefix: str, least: int) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert len(got) >= least, f"{prefix} ran {len(got)} of {least}: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


# ── irk_add: a key from before gets its phone; a phone's key is followed ─────

def _store(irk_devices=(), followed=()):
    st = SimpleNamespace(data={"irk_devices": [dict(r) for r in irk_devices], "followed_addrs": list(followed)})

    async def _set(**kw):
        st.data.update(kw)
    st.async_set = _set
    return st


def _irk_add(monkeypatch, st, live=([], 0), **msg):
    from custom_components.padspan_ha import ws_irk
    hass = MagicMock()
    hass.data = {ws_irk.DOMAIN: {ws_irk.DATA_SETTINGS: st}}
    resolver = SimpleNamespace(device_count=1)

    async def _load():
        return None
    resolver.async_load = _load

    async def _get(h):
        return resolver
    monkeypatch.setattr(ws_irk, "_get_ble_resolver", _get)
    monkeypatch.setattr(ws_irk, "_looks_like_a_beacon_uuid", lambda h, b: "")
    monkeypatch.setattr(ws_irk, "_live_matches", lambda h, b: live)
    conn = MagicMock()
    _run(ws_irk.ws_irk_add(hass, conn, {"id": 1, "name": "Jordan's iPhone", "irk_hex": _KEY[4:], "force": True, **msg}))
    return conn


def test_a_key_saved_before_gets_its_phone_only_when_the_person_says_so(monkeypatch):
    st = _store([_rec(_KEY)])
    # A plain save (a Watch's key still on the board, say): refused at once, before the live check, nothing tied.
    conn = _irk_add(monkeypatch, st, device_id="dev-jordan", follow=True, force=False)
    assert conn.send_error.call_args.args[1] == "duplicate" and "device_id" not in st.data["irk_devices"][0]
    assert st.data["followed_addrs"] == []
    # "It's this phone's key": tied, when, and what it was checked against.
    conn = _irk_add(monkeypatch, st, live=(["5A:00:00:00:00:01"], 3), device_id="dev-jordan", tie=True, force=False)
    conn.send_error.assert_not_called()
    res = conn.send_result.call_args.args[1]
    assert res["ok"] and res["already"] and res["tied"] == "now" and res["canonical_id"] == _KEY
    assert res["verified"] is True and res["matched_count"] == 1
    rec = st.data["irk_devices"][0]
    assert rec["device_id"] == "dev-jordan" and isinstance(rec["tied_at"], int) and rec["name"] == "x"
    # Again: it already was this phone's, and said so; unverified when nothing resolves now.
    res = _irk_add(monkeypatch, st, device_id="dev-jordan", tie=True).send_result.call_args.args[1]
    assert res["tied"] == "already" and res["verified"] is False


def test_pressing_it_again_on_this_phones_older_key_makes_it_the_phones_key(monkeypatch):
    """tied_at is set on every "It's this phone's key", its own phone's key too: the most recent tie wins."""
    from custom_components.padspan_ha.ws_companion import phone_key
    older, newer = {**_rec(_KEY, "dev-jordan"), "tied_at": 100}, {**_rec(_KEY2, "dev-jordan"), "tied_at": 200}
    st = _store([older, newer])
    known = {_KEY, _KEY2}
    assert phone_key("dev-jordan", st.data["irk_devices"], known) == _KEY2
    res = _irk_add(monkeypatch, st, device_id="dev-jordan", tie=True, force=True).send_result.call_args.args[1]
    assert res["tied"] == "already" and st.data["irk_devices"][0]["tied_at"] > 200
    assert phone_key("dev-jordan", st.data["irk_devices"], known) == _KEY


def test_a_key_tied_to_another_phone_keeps_its_tie_and_is_refused_at_once(monkeypatch):
    st = _store([_rec(_KEY, "dev-alex")])
    conn = _irk_add(monkeypatch, st, device_id="dev-jordan", tie=True, force=False)   # no live match, no force
    assert conn.send_error.call_args.args[1] == "tied_elsewhere"
    assert st.data["irk_devices"][0]["device_id"] == "dev-alex"


def test_without_a_phone_a_key_saved_before_is_still_a_duplicate(monkeypatch):
    st = _store([_rec(_KEY)])
    conn = _irk_add(monkeypatch, st)
    assert conn.send_error.call_args.args[1] == "duplicate" and "device_id" not in st.data["irk_devices"][0]


def test_a_phones_key_is_followed_on_the_server(monkeypatch):
    st = _store(followed=["IBEACON:X:1:2"])
    bumps = []
    from custom_components.padspan_ha import ws_irk
    monkeypatch.setattr(ws_irk, "_bump", lambda h, e, *a: bumps.append(e))
    conn = _irk_add(monkeypatch, st, device_id="dev-jordan", follow=True)
    res = conn.send_result.call_args.args[1]
    assert res["followed"] is True and st.data["followed_addrs"] == ["IBEACON:X:1:2", _KEY.upper()]
    assert "phone_key_followed" in bumps and st.data["irk_devices"][0]["device_id"] == "dev-jordan"
    # Again (already followed): added once only.
    _irk_add(monkeypatch, st, device_id="dev-jordan", follow=True)
    assert st.data["followed_addrs"] == ["IBEACON:X:1:2", _KEY.upper()]


def test_a_full_followed_list_is_not_grown_past_its_limit(monkeypatch):
    """_follow_key holds to SETTINGS_LIST_MAX, as settings_set's follow_add does: the key is saved, not followed."""
    from custom_components.padspan_ha.ws_common import SETTINGS_LIST_MAX
    full = [f"IBEACON:X:{i}:0" for i in range(SETTINGS_LIST_MAX)]
    st = _store(followed=list(full))
    conn = _irk_add(monkeypatch, st, device_id="dev-jordan", follow=True)
    res = conn.send_result.call_args.args[1]
    assert res["ok"] and res["followed"] is False and st.data["followed_addrs"] == full
    assert st.data["irk_devices"][0]["device_id"] == "dev-jordan"


def test_a_generic_save_is_not_followed(monkeypatch):
    st = _store()
    conn = _irk_add(monkeypatch, st)
    assert conn.send_result.call_args.args[1]["followed"] is False and st.data["followed_addrs"] == []
