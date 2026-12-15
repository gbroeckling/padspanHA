# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Beacon improvement program's store (robot_beacon_store.py, contracts §21.3).

- records append to one JSONL file per UTC month and read back; a torn last
  line is skipped; a record too long to export is refused and counted;
- the manifest keeps the months' sizes and the counts, rev goes up on every
  write, and a load puts the sizes right from the files;
- retention: 50 MB and 24 months, the oldest month first, never the current one;
- the download pages a month at a time within capture_store's page cap;
- the readings stay local: not in PadSpan's own backups, no calibration writer
  and no robot command in the program's pure and storage modules.
"""

from __future__ import annotations

import ast
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from custom_components.padspan_ha import capture_store, quiet_errors, ws_common
from custom_components.padspan_ha import robot_beacon_store as B
from tests.conftest import MockHass, MockStore
from tests.robot_beacon_world import pause

_CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


def _ts(y: int, m: int, d: int = 15) -> float:
    return datetime(y, m, d, 12, tzinfo=timezone.utc).timestamp()


NOV, DEC = _ts(2026, 11), _ts(2026, 12)


@pytest.fixture
def now(monkeypatch):
    class _Clock:
        t = NOV
    monkeypatch.setattr(B, "_now", lambda: _Clock.t)
    return _Clock


def _store(tmp_path) -> B.BeaconStore:
    st = B.BeaconStore(MockHass(tmp_path))
    st.store = MockStore()
    return st


def _dir(tmp_path) -> Path:
    return tmp_path / ".storage" / B.RECORD_DIR


async def test_records_append_one_line_each_and_read_back(tmp_path, now):
    st = _store(tmp_path)
    p = pause("bp_00000001", 2.25, 1.25, "Kitchen", ts=NOV)
    assert await st.async_append(p)
    assert await st.async_append({"v": 1, "kind": "outing", "id": "bo_00000001", "ts": NOV + 5, "tag": {}})
    assert await st.async_append({"v": 1, "kind": "still", "id": "bs_00000001", "ts": NOV + 6})
    lines = (_dir(tmp_path) / "2026-11.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and json.loads(lines[0]) == p
    assert lines[0] == json.dumps(p, separators=(",", ":"))
    assert [r["id"] for r in await st.async_records()] == ["bp_00000001", "bo_00000001", "bs_00000001"]
    assert [r["id"] for r in await st.async_records(("outing",))] == ["bo_00000001"]
    m = st.data
    assert m["months"]["2026-11"] == {"bytes": (_dir(tmp_path) / "2026-11.jsonl").stat().st_size, "n": 3}
    assert m["counts"] == {"pauses": 1, "docks": 0, "stills": 1}
    assert m["rev"] == 3 and st.store._data is m


async def test_a_torn_last_line_from_a_crash_is_skipped(tmp_path, now):
    st = _store(tmp_path)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_00000001", "ts": NOV})
    with open(_dir(tmp_path) / "2026-11.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"v": 1, "kind": "pause", "id": "bp_0000')
    assert [r["id"] for r in await st.async_records()] == ["bp_00000001"]
    page = await st.async_read_month("2026-11")
    assert len(page["lines"]) == 1


async def test_each_record_goes_to_its_own_utc_month(tmp_path, now):
    st = _store(tmp_path)
    late = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc).timestamp()
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_1", "ts": late})
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_2", "ts": late + 1})
    assert st.months() == ["2026-11", "2026-12"]
    assert sorted(p.name for p in _dir(tmp_path).iterdir()) == ["2026-11.jsonl", "2026-12.jsonl"]
    assert [r["id"] for r in await st.async_records()] == ["bp_1", "bp_2"]


async def test_a_record_too_long_to_export_is_refused_and_counted(tmp_path, now, monkeypatch):
    monkeypatch.setattr(B, "MAX_LINE", 200)
    st = _store(tmp_path)
    assert not await st.async_append({"v": 1, "kind": "pause", "id": "bp_1", "ts": NOV, "pad": "x" * 300})
    assert quiet_errors.COUNTS.get("robot_beacon_store:write") == 1
    assert st.months() == [] and st.data["rev"] == 0


def test_a_line_is_never_longer_than_an_export_page():
    assert B.MAX_LINE == capture_store.MAX_PAGE_BYTES


async def test_a_write_that_fails_is_counted_and_changes_nothing(tmp_path, now, monkeypatch):
    st = _store(tmp_path)

    def _boom(*_a):
        raise OSError("disk full")
    monkeypatch.setattr(st, "_write_sync", _boom)
    assert not await st.async_append({"v": 1, "kind": "pause", "id": "bp_1", "ts": NOV})
    assert quiet_errors.COUNTS.get("robot_beacon_store:write") == 1 and st.data["months"] == {}


# ── retention ────────────────────────────────────────────────────────────────

async def test_retention_drops_the_oldest_month_first_and_never_the_current(tmp_path, now, monkeypatch):
    st = _store(tmp_path)
    for i, month in enumerate([(2026, 8), (2026, 9), (2026, 10)]):
        await st.async_append({"v": 1, "kind": "pause", "id": f"bp_{i}", "ts": _ts(*month), "pad": "x" * 100})
    monkeypatch.setattr(B, "MAX_BYTES", st.bytes() + 50)
    now.t = _ts(2026, 11)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_9", "ts": now.t, "pad": "x" * 100})
    assert st.months() == ["2026-09", "2026-10", "2026-11"], "over 50 MB: the oldest month went"
    assert not (_dir(tmp_path) / "2026-08.jsonl").exists()
    monkeypatch.setattr(B, "MAX_BYTES", 10)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_10", "ts": now.t})
    assert st.months() == ["2026-11"], "the current month stays, however big"
    assert [r["id"] for r in await st.async_records()] == ["bp_9", "bp_10"]


async def test_retention_keeps_24_months(tmp_path, now):
    st = _store(tmp_path)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_old", "ts": _ts(2024, 11)})
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_keep", "ts": _ts(2024, 12)})
    now.t = _ts(2026, 11)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_now", "ts": now.t})
    assert st.months() == ["2024-12", "2026-11"], "2024-11 is 24 months back; 2024-12 is the 24th month kept"


async def test_a_month_that_cannot_be_removed_is_counted_and_kept(tmp_path, now, monkeypatch):
    st = _store(tmp_path)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_1", "ts": _ts(2026, 9)})
    monkeypatch.setattr(B, "MAX_BYTES", 1)

    def _boom(_m):
        raise OSError("busy")
    monkeypatch.setattr(st, "_unlink_sync", _boom)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_2", "ts": NOV})
    assert quiet_errors.COUNTS.get("robot_beacon_store:prune") == 1 and "2026-09" in st.months()


# ── the download ─────────────────────────────────────────────────────────────

async def test_the_download_pages_a_month_and_caps_a_page(tmp_path, now, monkeypatch):
    st = _store(tmp_path)
    for i in range(7):
        await st.async_append({"v": 1, "kind": "still", "id": f"bs_{i}", "ts": NOV + i, "pad": "y" * 50})
    p1 = await st.async_read_month("2026-11", 0, 3)
    p2 = await st.async_read_month("2026-11", 3, 3)
    p3 = await st.async_read_month("2026-11", 6, 3)
    got = [json.loads(x)["id"] for p in (p1, p2, p3) for x in p["lines"]]
    assert got == [f"bs_{i}" for i in range(7)] and (p1["eof"], p2["eof"], p3["eof"]) == (False, False, True)
    assert p1["total"] == 7
    one = len(p1["lines"][0])
    monkeypatch.setattr(capture_store, "MAX_PAGE_BYTES", int(one * 2.5))
    capped = await st.async_read_month("2026-11", 0, 500)
    assert len(capped["lines"]) == 2 and not capped["eof"], "capture_store's page cap"
    assert await st.async_read_month("2026-01") == {"lines": [], "offset": 0, "total": 0, "eof": True}


async def test_an_unreadable_month_reads_as_none_and_is_counted(tmp_path, now, monkeypatch):
    st = _store(tmp_path)
    await st.async_append({"v": 1, "kind": "still", "id": "bs_1", "ts": NOV})

    def _boom(*_a):
        raise RuntimeError("bad")
    monkeypatch.setattr(st, "_records_sync", _boom)
    assert await st.async_records() == []
    assert quiet_errors.COUNTS.get("robot_beacon_store:read") == 1


# ── the manifest ─────────────────────────────────────────────────────────────

async def test_the_manifest_round_trips_and_rev_goes_up_on_every_write(tmp_path, now):
    st = _store(tmp_path)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_1", "ts": NOV})
    st.data["survey"]["main"] = [{"id": "main:2:2", "x_m": 1.25, "y_m": 1.25, "room": "Kitchen", "seq": 1,
                                  "made": "bo_1"}]
    st.data["reached"]["main"] = [[4, 4], [4, 5]]
    await st.async_save_manifest()
    assert st.data["rev"] == 2
    again = B.BeaconStore(MockHass(tmp_path))
    again.store = st.store
    await again.async_load()
    assert again.data == st.data


async def test_a_load_puts_the_month_sizes_right_from_the_files(tmp_path, now):
    st = _store(tmp_path)
    await st.async_append({"v": 1, "kind": "pause", "id": "bp_1", "ts": NOV})
    with open(_dir(tmp_path) / "2026-11.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"v":1,"kind":"still","id":"bs_1","ts":1}\n')           # written, the manifest not saved
    (_dir(tmp_path) / "2026-10.jsonl").write_text('{"v":1,"kind":"still","id":"bs_0","ts":1}\n', encoding="utf-8")
    (_dir(tmp_path) / "notes.jsonl").write_text("{}\n", encoding="utf-8")
    st.data["months"]["2026-09"] = {"bytes": 5, "n": 1}                      # its file was removed by hand
    await st.async_save_manifest()
    again = B.BeaconStore(MockHass(tmp_path))
    again.store = st.store
    await again.async_load()
    sizes = {p.stem: p.stat().st_size for p in _dir(tmp_path).glob("20*.jsonl")}
    assert again.data["months"] == {"2026-10": {"bytes": sizes["2026-10"], "n": 1},
                                    "2026-11": {"bytes": sizes["2026-11"], "n": 2}}


async def test_an_unreadable_manifest_starts_empty(tmp_path, now):
    st = _store(tmp_path)
    st.store.hass, st.store.key = st.hass, B.STORE_KEY
    st.store.path = str(tmp_path / ".storage" / B.STORE_KEY)
    st.store._data = ["not", "a", "manifest"]
    await st.async_load()
    assert st.data == B.empty_manifest()


async def test_the_store_is_loaded_once_on_first_use(tmp_path, monkeypatch):
    hass = MockHass(tmp_path)
    hass.data = {}
    loads = []

    async def _load(self):
        loads.append(1)
    monkeypatch.setattr(B.BeaconStore, "async_load", _load)
    a = await B.store_for(hass)
    b = await B.store_for(hass)
    assert a is b and loads == [1] and hass.data["padspan_ha"][B.DATA_STORE] is a


def test_record_ids():
    for prefix in ("bo", "bp", "bd", "bs", "ba"):
        assert re.fullmatch(prefix + r"_[0-9a-f]{8}", B.new_id(prefix))
    assert B.new_id("bp") != B.new_id("bp")


def test_versions_say_what_padspans_answer_meant(tmp_path):
    from datetime import timedelta
    from types import SimpleNamespace
    hass = MockHass(tmp_path)
    settings = {"kalman_q": 0.1, "scanner_offsets": {"aa:bb:cc:dd:ee:01": 3}}
    hass.data = {"padspan_ha": {"settings": SimpleNamespace(data=settings),
                                "calibration": SimpleNamespace(data={"points": [{"x": 1}, {"x": 2}]})},
                 "integrations": {"dreame_vacuum": SimpleNamespace(version="2.0.3")}}
    pc = SimpleNamespace(update_interval=timedelta(seconds=10))
    drv = SimpleNamespace(prof={"platform": "dreame_vacuum"})
    v = B.versions(hass, pc, drv)
    assert set(v) == {"padspan", "settings", "cal_n", "cal", "offsets", "poll_s", "integration", "adv_ms", "mount"}
    assert v["cal_n"] == 2 and v["poll_s"] == 10.0 and v["integration"] == "2.0.3"
    assert all(re.fullmatch(r"[0-9a-f]{8}", v[k]) for k in ("settings", "cal", "offsets"))
    assert v["cal"] == capture_store._fingerprint([{"x": 1}, {"x": 2}])[:8]
    settings["scanner_offsets"] = {"aa:bb:cc:dd:ee:01": 4}
    v2 = B.versions(hass, pc, drv)
    assert v2["offsets"] != v["offsets"] and v2["settings"] != v["settings"]
    bare = B.versions(hass, None, None)
    assert (bare["poll_s"], bare["integration"], bare["adv_ms"], bare["mount"]) == (None, None, None, None)


# ── what the store never does ────────────────────────────────────────────────

def test_the_readings_are_not_in_padspans_own_backups():
    assert B.STORE_KEY not in ws_common._ALL_STORE_KEYS and B.STORE_KEY not in ws_common._DATA_KEY_MAP
    assert not any(B.RECORD_DIR in str(k) for k in ws_common._ALL_STORE_KEYS)


_PROGRAM = ("robot_beacon_plan.py", "robot_beacon_score.py", "robot_beacon_store.py")
_CAL_WRITERS = ("async_add_point", "async_delete_points", "async_set_weights", "async_add_stop", "async_take_out",
                "take_pending", "pending")
_ROBOT = ("robot_call", "async_call", "async_set")


@pytest.mark.parametrize("name", _PROGRAM)
def test_the_program_writes_no_calibration_and_sends_the_robot_nothing(name):
    tree = ast.parse((_CC / name).read_text(encoding="utf-8"))
    used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {
        n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not used & set(_CAL_WRITERS), f"{name}: R10, nothing writes calibration"
    assert not used & set(_ROBOT), f"{name}: B1, only the driver's methods move a robot"


async def test_everything_the_engine_keeps_in_the_manifest_survives_a_restart(tmp_path, now):
    """2026-12-15: "added" (the cleans whose readings became calibration points, each with its Undo) was written and
    never read back, so a restart took every clean's Undo away."""
    src = (_CC / "robot_beacon.py").read_text(encoding="utf-8")
    used = set(re.findall(r'\b(?:man|store\.data|st\.data)\.(?:get|setdefault)\("([a-z_]+)"', src)) | set(
        re.findall(r'\bman\["([a-z_]+)"\]', src))
    assert "added" in used and used <= set(B.empty_manifest()), used - set(B.empty_manifest())
    st = _store(tmp_path)
    await st.async_load()
    st.data["added"] = {"bo_1": {"n": 2, "pts": ["bs_1", "bs_2"], "recs": ["bs_1", "bs_2"]}}
    st.data["judged"] = {"1": 1}
    await st.async_save_manifest()
    again = _store(tmp_path)
    again.store = st.store
    await again.async_load()
    assert again.data["added"]["bo_1"]["n"] == 2 and again.data["judged"] == {"1": 1}
