# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every open screen reads the house again when any device saves it (house_rev.py, views/house_live.js).

The owner's form answer, 2026-12-28: the iPhone app saved a room scan's furniture into the 3D house at 21:41, and the
wall screen (a page open for days) drew the old house until it was reloaded the next afternoon. Now each save of what
the screens draw the house from that reaches the disk moves one revision (SafeStore, by the store's key in
house_rev.HOUSE_KEYS), a failed one moves nothing; a restore, a factory reset and the Bright import, which write those
files whole, move it once they have; and every page subscribes to it.

Here: the revision and its subscription; each of the five stores; a failed save; a restore, a factory reset, the
Bright import; a real scan upload and its Take; and the frontend's watch, the page's shared subscription, panel.js's
reaction and the reads (tests/js/house_live.mjs, run under node).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import fabric_store, house_rev as HR, maps_store, model_store, safe_store
from custom_components.padspan_ha.const import DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _house as _plain_house, _run
from tests.test_house3d_store import store  # noqa: F401  (the in-memory store fixture)
from tests.test_safe_store_verify import Disk, _hass as _safe_hass

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_WWW = _CC / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _h():
    h = _safe_hass()
    h.data = {DOMAIN: {}}
    return h


# ── the revision ─────────────────────────────────────────────────────────────

def test_the_revision_is_this_starts_id_and_the_saves_since():
    h = _h()
    first = HR.rev(h)
    start, n = first.rsplit("-", 1)
    assert re.fullmatch(r"[0-9a-f]{8}", start) and n == "0"
    HR.bump(h)
    HR.bump(h)
    assert HR.rev(h) == f"{start}-2"
    # Another start (a restart: hass.data is new) is another house to a screen, whatever its count.
    assert HR.rev(_h()).rsplit("-", 1)[0] != start


async def test_the_subscription_says_the_revision_now_and_after_every_save(monkeypatch):
    monkeypatch.setattr(HR.websocket_api, "event_message", lambda i, p: {"id": i, "type": "event", "event": p}, raising=False)
    h = _h()
    conn = SimpleNamespace(subscriptions={}, send_message=MagicMock(), send_result=MagicMock(), user=SimpleNamespace(is_admin=False))
    await HR.ws_house_rev(h, conn, {"id": 9, "type": "padspan_ha/house_rev"})
    conn.send_result.assert_called_once_with(9)
    HR.bump(h)
    assert [c.args[0] for c in conn.send_message.call_args_list] == [
        {"id": 9, "type": "event", "event": {"rev": HR.rev(h)[:-1] + "0"}},
        {"id": 9, "type": "event", "event": {"rev": HR.rev(h)}}]
    conn.subscriptions[9]()                                  # the page went (or its socket did)
    HR.bump(h)
    assert conn.send_message.call_count == 2


def test_a_connection_that_fails_never_fails_the_save():
    h = _h()
    HR._data(h)["subs"][("gone", 1)] = MagicMock(side_effect=RuntimeError("socket closed"))
    told = MagicMock()
    HR._data(h)["subs"][("here", 2)] = told
    HR.bump(h)
    told.assert_called_once_with({"rev": HR.rev(h)})


def test_any_signed_in_user_may_subscribe():
    """Home Assistant lets a non-admin subscribe only to its allowlisted bus events, so a custom event would never
    reach the wall's user; this is PadSpan's own command, with no require_admin, and it says only that the house was
    saved (tests/test_enhanced_security.py READ, tests/test_house_rev_member.py through the phone-key guard)."""
    src = (_CC / "house_rev.py").read_text(encoding="utf-8")
    assert '@websocket_api.websocket_command({"type": "padspan_ha/house_rev"})' in src
    assert "require_admin" not in src and "admin_if_enhanced_security" not in src and "async_fire" not in src
    assert "websocket_api.async_register_command(hass, ws_house_rev)" in (_CC / "websocket.py").read_text(encoding="utf-8")


# ── the saves ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fail", [None, "swallowed", "raised", "other"])
def test_a_house_store_moves_it_only_when_the_save_is_on_the_disk(tmp_path, fail):
    """swallowed: Home Assistant's Store logs a failed write and returns; raised: something escapes the save; other:
    the file then holds something else. Only a save SafeStore found on the disk moves the revision."""
    h = _h()
    d = Disk(tmp_path / "padspan_ha.maps")
    d.fail = fail
    st = safe_store.wrap_store(d, h, "maps")
    before = HR.rev(h)
    assert _run(st.async_save({"maps": []})) is (fail is None)
    assert (HR.rev(h) != before) is (fail is None), fail


def test_a_store_the_screens_do_not_draw_the_house_from_moves_nothing(tmp_path):
    h = _h()
    st = safe_store.wrap_store(Disk(tmp_path / "padspan_ha.settings"), h, "settings")
    before = HR.rev(h)
    assert _run(st.async_save({"theme": "forest"})) is True
    assert HR.rev(h) == before


def _store_house(monkeypatch, tmp_path, disk):  # noqa: F811
    for mod in (maps_store, model_store, fabric_store):      # bound to Store when they were imported
        monkeypatch.setattr(mod, "Store", disk)
    return _plain_house(tmp_path)


@pytest.mark.parametrize("make", [
    "house3d_store:House3dStore", "maps_store:MapsStore", "model_store:ModelStore", "fabric_store:FabricStore",
    "scan_history:ScanHistoryStore"])
def test_each_store_the_screens_draw_the_house_from_moves_it(monkeypatch, tmp_path, disk, make):  # noqa: F811
    """The 3D house, the plans and their scans, the placements and floors, the rooms' outlines and placed devices, the
    scans' records: a save of each moves the revision, and one that did not reach the disk does not."""
    import importlib
    mod, cls = make.split(":")
    h = _store_house(monkeypatch, tmp_path, disk)
    store = getattr(importlib.import_module(f"custom_components.padspan_ha.{mod}"), cls)(h)
    save = (lambda: store.async_save()) if cls == "ScanHistoryStore" else (lambda: store.store.async_save(store.data))
    before = HR.rev(h)
    _run(save())
    assert HR.rev(h) != before and disk.writes, make
    moved = HR.rev(h)
    disk.fail.append("swallowed")
    if cls == "ScanHistoryStore":
        from custom_components.padspan_ha.scan_history import SaveFailed
        with pytest.raises(SaveFailed):            # the records' store says so (tests/test_scan_history_save.py)
            _run(save())
    else:
        _run(save())
    assert HR.rev(h) == moved, f"{make}: a save that did not reach the disk moved it"


def test_only_those_five_stores_move_it():
    """The screens draw the house from these; none of them saves from background learning (the model's and the
    fabric's own syncs save only when something in them changed). Settings, calibration and the rest never move it.
    One list, read by the key of the store SafeStore wraps: no call site says it."""
    from custom_components.padspan_ha import const as K
    assert HR.HOUSE_KEYS == {K.HOUSE3D_STORE_KEY, K.MAPS_STORE_KEY, K.MODEL_STORE_KEY, K.FABRIC_STORE_KEY, K.SCAN_HISTORY_STORE_KEY}
    assert not [p.name for p in _CC.glob("*.py") if "house=True" in p.read_text(encoding="utf-8")]


def test_a_failing_revision_never_fails_a_good_save(tmp_path, monkeypatch):
    """The file is on the disk: the caller is told so (House3dStore.async_write then sets its data), whatever went
    wrong telling the screens."""
    from custom_components.padspan_ha import quiet_errors
    monkeypatch.setattr(HR, "bump", MagicMock(side_effect=RuntimeError("the revision broke")))
    h = _h()
    st = safe_store.wrap_store(Disk(tmp_path / "padspan_ha.house3d"), h, "house3d")
    before = quiet_errors.COUNTS.get("safe_store:house_rev", 0)
    assert _run(st.async_save({"pieces": {}})) is True
    assert quiet_errors.COUNTS.get("safe_store:house_rev", 0) == before + 1


def test_wrote_moves_it_once_for_any_house_store_and_never_for_others():
    from custom_components.padspan_ha import const as K
    h = _h()
    r0 = HR.rev(h)
    HR.wrote(h, [K.SETTINGS_STORE_KEY, K.CALIBRATION_STORE_KEY])
    HR.wrote(h, [])
    assert HR.rev(h) == r0
    HR.wrote(h, [K.MAPS_STORE_KEY, K.HOUSE3D_STORE_KEY, K.SETTINGS_STORE_KEY])
    assert HR.rev(h) == r0[:-1] + "1"


# ── what writes the house's files whole ──────────────────────────────────────

@pytest.mark.parametrize("what, moves", [("maps", True), ("house3d", True), ("absent house3d", True), ("settings", False)])
def test_a_restore_moves_it_when_it_restored_the_house(store, monkeypatch, what, moves):  # noqa: F811
    from custom_components.padspan_ha import const as K
    from custom_components.padspan_ha.ws_common import ABSENT_MARKER
    from tests.test_house3d_store import _house as h3_house, _restore
    stores = {"maps": {K.MAPS_STORE_KEY: {"maps": []}}, "house3d": {K.HOUSE3D_STORE_KEY: {"pieces": {}}},
              "absent house3d": {K.HOUSE3D_STORE_KEY: {ABSENT_MARKER: True}},
              "settings": {K.SETTINGS_STORE_KEY: {"quiet_mode": True}}}[what]
    h = h3_house()
    before = HR.rev(h)
    _restore(h, monkeypatch, stores)
    assert (HR.rev(h) != before) is moves, what


def test_a_factory_reset_moves_it(store, tmp_path):  # noqa: F811
    from custom_components.padspan_ha.ws_factory_reset import ws_factory_reset
    h = _plain_house(tmp_path)
    before = HR.rev(h)
    _run(ws_factory_reset(h, MagicMock(), {"id": 1, "confirm": "FACTORY RESET"}))
    assert HR.rev(h) != before


def test_the_bright_import_moves_it_once_the_entry_has_reloaded(tmp_path, monkeypatch):
    from tests import test_bright_import as TB
    monkeypatch.setattr(TB.bi, "Store", TB._FileStore)
    TB._write_bright(tmp_path, "maps", TB._HOUSE_MAPS)
    h = TB._hass(tmp_path)
    assert _run(TB.bi.async_import(h, TB._backup_ok))["ok"] is True
    before = HR.rev(h)
    assert h.tasks, "the reload is scheduled"

    async def _reloads():
        for t in h.tasks:
            await t
    _run(_reloads())
    assert h.reloaded == ["entry-1"] and HR.rev(h) != before


def test_the_bright_import_moves_it_when_the_reload_fails_too(tmp_path, monkeypatch):
    """The files are the imported ones whatever the reload did."""
    from tests import test_bright_import as TB
    monkeypatch.setattr(TB.bi, "Store", TB._FileStore)
    TB._write_bright(tmp_path, "maps", TB._HOUSE_MAPS)
    h = TB._hass(tmp_path)

    async def _fails(entry_id):
        raise RuntimeError("the entry did not reload")
    h.config_entries.async_reload = _fails
    assert _run(TB.bi.async_import(h, TB._backup_ok))["ok"] is True
    before = HR.rev(h)

    async def _reloads():
        for t in h.tasks:
            with pytest.raises(RuntimeError):
                await t
    _run(_reloads())
    assert HR.rev(h) != before


def test_the_panel_subscribes_before_it_reads_on_a_first_boot_and_a_re_entry():
    """As the Atlas page (tests/test_lights_panel_lifecycle.py): the revision it opens with is from before its reads."""
    src = (_WWW / "panel.js").read_text(encoding="utf-8")
    setter = src[src.index("  set hass(hass){"):src.index("\n  }\n", src.index("  set hass(hass){"))]
    assert setter.index("this._subscribePushes(hass);") < setter.index("this._refreshAll(false)")
    conn = src[src.index("  connectedCallback(){"):]
    again = conn[conn.index("if(this._booted && this._hass){"):]
    assert again.index("this._subscribePushes(this._realHass);") < again.index("this._refreshAll(false);")
    method = src[src.index("  _subscribePushes(hass){"):]
    assert method.index('sharedSubscription(hass.connection, { type: "padspan_ha/house_rev" }, HOUSE_LIVE.sawPush)') < method.index("\n  }\n")


# ── a scan, as the iPhone app sends it ───────────────────────────────────────

def test_a_scan_upload_and_its_take_each_move_it(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _house as scan_house, _scan, _take, _upload
    h, conn, _mdl, _ms, _cal = scan_house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    before = HR.rev(h)
    sid = _upload(h, conn, _scan(4.3, back_door=True))["map"]["id"]          # the plan, its placement, its record
    uploaded = HR.rev(h)
    assert uploaded != before
    assert _take(h, conn, sid, room="Kitchen")["ok"] is True                  # the room's outline, from the scan
    assert HR.rev(h) != uploaded


# ── the screens (tests/js/house_live.mjs) ────────────────────────────────────

@pytest.fixture(scope="module")
def js() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "house_live.mjs"), str(_WWW)], capture_output=True, text=True,
                         encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["watch:", "page:", "shared:", "panel:"])
def test_the_screens_watch_the_revision(js, prefix) -> None:
    got = [k for k in js["cases"] if k.startswith(prefix)]
    assert got, (prefix, sorted(js["cases"]))
    bad = [f for f in js["failures"] if f["name"].startswith(prefix)]
    assert all(js["cases"][k] for k in got) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def test_both_panels_follow_the_house_and_let_go() -> None:
    for name in ("panel.js", "lights_panel.js"):
        src = (_WWW / name).read_text(encoding="utf-8").replace('type:"', 'type: "')
        assert 'sharedSubscription(hass.connection, { type: "padspan_ha/house_rev" }, HOUSE_LIVE.sawPush)' in src, name
        assert "window.addEventListener(HOUSE_LIVE.HOUSE_CHANGED, this._houseHeard)" in src, name
        assert "window.removeEventListener(HOUSE_LIVE.HOUSE_CHANGED, this._houseHeard)" in src, name
        assert "if(this._houseStop) this._houseStop();" in src, name
