# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The live snapshot is built off the event loop (#118), and the loop goes on
meanwhile: a Clear history, a rename, a label taken off a device can land
while a build runs. The build works on its own copies and hands back only
what it changed, so each of those stands, as it would have between builds.

On the golden house (tests/golden_snapshot.py): each change is made on the
loop just before the build hands its work over (_TakenHistory.hand_over),
when the build has read everything it reads.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager

from custom_components.padspan_ha import snapshot_builder as SB
from custom_components.padspan_ha.const import DATA_OBJECT_HISTORY, DOMAIN
from custom_components.padspan_ha.ws_common import _DATA_SNAPSHOT_CACHE, _invalidate_snapshot_cache
from tests import golden_snapshot as gsn
from tests import golden_tools as gt

pytestmark = gt.FULL_EDITION_ONLY

SPARE = "ble:C4:00:00:00:00:99"     # the labelled tag from the history file, never heard


def _with_hand_over_hook(monkeypatch, hook) -> list[dict]:
    """The golden house's six builds; hook(build number, hass) runs on the
    loop as each build is about to hand its work over."""
    real = SB._TakenHistory.hand_over
    n = [0]

    def hand_over(self, hass, *a, **kw):
        hook(n[0], hass)
        n[0] += 1
        return real(self, hass, *a, **kw)

    monkeypatch.setattr(SB._TakenHistory, "hand_over", hand_over)
    return gsn.run()


def test_a_history_cleared_during_a_build_stays_cleared(monkeypatch) -> None:
    def clear(n, hass):
        if n == 2:      # Clear history (ws_objects_clear_history), with nothing kept
            dom = hass.data[DOMAIN]
            dom[DATA_OBJECT_HISTORY].clear()
            SB.forget_history_memos(dom)

    builds = _with_hand_over_hook(monkeypatch, clear)
    kept = [b["kept_for_the_next_build"]["object_history"] for b in builds]
    assert kept[2] == {}, "the build put back rows a Clear history took while it ran"
    # The next build lists what it hears again, as it would after any clear.
    assert kept[3] and SPARE not in kept[3]
    assert builds[3]["snapshot"]["objects"]["list"]


def test_a_row_changed_on_the_loop_during_a_build_keeps_the_change(monkeypatch) -> None:
    """A label taken off (ws_objects' label delete pops the row's flags in
    place) on a row the build left alone stays off."""
    def unlabel(n, hass):
        if n == 1:
            row = hass.data[DOMAIN][DATA_OBJECT_HISTORY][SPARE]
            row.pop("identified", None)
            row.pop("user_label", None)

    builds = _with_hand_over_hook(monkeypatch, unlabel)
    row = builds[1]["kept_for_the_next_build"]["object_history"][SPARE]
    assert "user_label" not in row and "identified" not in row
    assert builds[0]["kept_for_the_next_build"]["object_history"][SPARE]["user_label"] == "Spare tag"


def test_a_change_that_drops_the_cache_during_a_build_is_not_shared(monkeypatch) -> None:
    """A rename or a setting drops the cached snapshot (_invalidate_snapshot_cache).
    A build that was running then read the house from before: it answers the
    poll that asked for it and is not kept for the next one."""
    built = [0]
    real_build = SB._build_live_snapshot

    async def counted(hass):
        built[0] += 1
        return await real_build(hass)

    monkeypatch.setattr(SB, "_build_live_snapshot", counted)
    monkeypatch.setattr(SB, "snapshot_ttl_s", lambda _h, _fresh=False: 3600.0)
    hass, _stores = gsn._house()
    real_take = SB._take_history
    drops = [True]

    async def take(h):
        if drops[0]:
            drops[0] = False
            _invalidate_snapshot_cache(h)       # a rename, while the build runs
        return await real_take(h)

    monkeypatch.setattr(SB, "_take_history", take)
    loop = asyncio.new_event_loop()
    try:
        with gsn._pinned(gsn.sim.Clock(), gsn.sim.FakeManager([]), [], [None], [gsn.PrivateBLEResolver(hass)]):
            first = loop.run_until_complete(SB._live_snapshot(hass))
            assert _DATA_SNAPSHOT_CACHE not in hass.data[DOMAIN], "a build from before the rename was kept"
            again = loop.run_until_complete(SB._live_snapshot(hass))
            assert built[0] == 2 and again is not first
            assert loop.run_until_complete(SB._live_snapshot(hass)) is again and built[0] == 2
    finally:
        loop.close()


def _containers(snap: dict) -> dict[int, str]:
    """Every dict and list an object of the snapshot holds (its fields' values), by id."""
    return {id(v): f'{o.get("key")}.{k}' for o in snap["objects"]["list"] for k, v in o.items()
            if isinstance(v, (dict, list))}


def test_no_build_shares_a_list_or_dict_with_the_snapshot_before_it(monkeypatch) -> None:
    """The last build's snapshot is served (and read by the presence poll) on
    the loop while the next one is built, and its objects share their lists
    and dicts with the history's rows. What the next build takes from a row
    (a device replayed from the history, a field it lacks this time) is a
    copy, so the merges it then makes change nothing the loop can see."""
    # A device whose maker data stops coming after the first build: its field
    # is the history's from then on.
    quiet = "C4:00:00:00:00:E1"
    heard = [gsn._h(t, quiet, {gsn.KITCHEN: -60}, name="Quiet", manuf={117: bytes.fromhex("420401802060")} if t < 0 else {})
             for t in (-4.0, 17.0, 86.0, 146.0, 396.0, 1296.0)]
    monkeypatch.setattr(gsn, "HEARD", sorted(gsn.HEARD + heard, key=lambda h: (h["t"], h["address"])))
    real = SB._build_live_snapshot
    snaps: list[tuple[dict, dict[int, str]]] = []

    async def keep(hass):
        snap = await real(hass)
        snaps.append((snap, _containers(snap)))
        return snap

    monkeypatch.setattr(SB, "_build_live_snapshot", keep)
    gsn.run()
    assert len(snaps) == len(gsn.BUILD_AT)
    quiet_obj = next(o for o in snaps[-1][0]["objects"]["list"] if o["key"] == "ble:" + quiet)
    assert quiet_obj["manufacturer_data"], "the history's maker data was not taken: the test sees nothing"
    for n in range(1, len(snaps)):
        before = snaps[n - 1][1]        # its snapshot is still held here, so no id is reused
        shared = sorted(before[i] for i in snaps[n][1] if i in before)
        assert not shared, f"build {n} holds lists or dicts of build {n - 1}'s snapshot: {shared[:5]}"


def _objects(builds: list[dict]) -> list[int]:
    return [len(b["snapshot"]["objects"]["list"]) for b in builds]


def test_a_row_the_loop_changes_while_the_worker_copies_it(monkeypatch) -> None:
    """The reviewer's stress, made exact. The worker replays a history row the
    list did not hear (_replayed) while the loop takes the label off that very
    row (ws_objects' label delete pops its flags in place): here the loop does
    it between two of the worker's steps over the row, the worst place. The
    row is copied whole first, so the build lists every object as before (a
    walk over the row itself raised "dictionary changed size during
    iteration", and the whole build listed nothing); and the label stays off."""
    import threading

    baseline = _objects(gsn.run())
    real_take, real_replayed, real_own = SB._take_history, SB._replayed, SB._own
    seen: dict = {"loop": None, "loop_thread": None, "live": None, "row": None, "interleaved": 0}

    async def take(h):
        seen["loop"], seen["loop_thread"] = asyncio.get_running_loop(), threading.get_ident()
        seen["live"] = h.data[DOMAIN].get(DATA_OBJECT_HISTORY)
        return await real_take(h)

    def replayed(row, stale_s):
        live = seen["live"]
        if live is not None and not seen["interleaved"] and live.get(SPARE) is row:
            seen["row"] = row
        try:
            return real_replayed(row, stale_s)
        finally:
            seen["row"] = None

    def label_off(row) -> None:            # as ws_object_label_delete does to the history's rows
        row.pop("identified", None)
        row.pop("user_label", None)

    async def on_the_loop(row) -> None:
        label_off(row)

    def own(value):
        row = seen["row"]
        if row is not None:
            seen["row"], seen["interleaved"] = None, threading.get_ident()
            if seen["interleaved"] == seen["loop_thread"]:
                label_off(row)              # a build on the loop's own thread: asserted against below
            else:                           # the worker waits while the loop takes the label off
                asyncio.run_coroutine_threadsafe(on_the_loop(row), seen["loop"]).result(5)
        return real_own(value)

    monkeypatch.setattr(SB, "_take_history", take)
    monkeypatch.setattr(SB, "_replayed", replayed)
    monkeypatch.setattr(SB, "_own", own)
    builds = gsn.run()
    assert seen["interleaved"], "the loop never came between: the test saw nothing"
    assert seen["interleaved"] != seen["loop_thread"], "the replay ran on the loop's own thread"
    n = next(i for i, b in enumerate(builds) if "user_label" not in b["kept_for_the_next_build"]["object_history"][SPARE])
    assert _objects(builds)[n] == baseline[n], "the build lost its objects to the label taken off meanwhile"
    assert all(_objects(builds)), _objects(builds)
    later = [b["kept_for_the_next_build"]["object_history"][SPARE] for b in builds[n:]]
    assert all("user_label" not in r and "identified" not in r for r in later), "the label came back"


def test_a_saved_tag_written_with_capitals_is_found() -> None:
    """The build reads Home Assistant's states through its own copy
    (_HaView), which answers as hass.states.get does: the id as given, else in
    lower case. A room's saved tag written with capitals is the device's."""
    from types import SimpleNamespace as NS
    from custom_components.padspan_ha.const import DATA_COORDINATOR
    real_house = gsn._house

    def house():
        hass, stores = real_house()
        hass.data[DOMAIN][DATA_COORDINATOR] = NS(room_tag_map={"Kitchen": ["sensor.Dog_Collar_Area"]})
        return hass, stores

    with __import__("unittest.mock").mock.patch.object(gsn, "_house", house):
        snap = gsn.run()[0]["snapshot"]
    saved = [t for t in snap["tags"] if t.get("source") == "saved_map"]
    assert [(t["entity_id"], t["state"], t.get("missing")) for t in saved] == [("sensor.Dog_Collar_Area", "Kitchen", None)]


def test_a_restore_during_a_build_stands(monkeypatch) -> None:
    """A restore from a backup (ws_store_backup_restore) refills the history
    in place, the same dict. A build that took the history before hands
    none of its rows back over the restored ones, and the next build starts
    from the restored house."""
    import copy
    import sys
    from unittest.mock import MagicMock
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import OBJECT_HISTORY_STORE_KEY

    kept_key = "ble:C4:00:00:00:00:B1"
    restored = {kept_key: {"key": kept_key, "kind": "ble", "address": kept_key[4:], "name": "Restored tag",
                           "user_label": "Restored tag", "identified": True, "_last_seen_ts": 1_789_999_000.0}}
    backup = {"backups": [{"id": "bk1", "created_at": "2026-12-22T00:00:00+00:00", "version": "0.38.370", "note": "",
                           "map_images": {}, "stores": {OBJECT_HISTORY_STORE_KEY: restored}}]}

    async def load(_hass):
        return copy.deepcopy(backup)

    class _File:
        def __init__(self, *_a, **_kw) -> None:
            pass

        async def async_save(self, _data) -> None:
            pass

    monkeypatch.setattr(ws_backup, "_load_backups", load)
    monkeypatch.setattr(sys.modules["homeassistant.helpers.storage"], "Store", _File)
    real_take, n, answers = SB._take_history, [0], []

    async def take(h):
        taken = await real_take(h)
        n[0] += 1
        if n[0] == 3:           # the third build, with a history in memory to restore over
            conn = MagicMock()
            await ws_backup.ws_store_backup_restore(h, conn, {"id": 1, "backup_id": "bk1"})
            answers.append(conn.send_result.call_args[0][1])
        return taken

    monkeypatch.setattr(SB, "_take_history", take)
    builds = gsn.run()
    assert answers and answers[0]["restored"] == 1, answers
    kept = builds[2]["kept_for_the_next_build"]["object_history"]
    assert set(kept) == {kept_key}, f"the build wrote rows from before the restore into it: {sorted(kept)[:5]}"
    nxt = builds[3]["kept_for_the_next_build"]["object_history"]
    assert kept_key in nxt and SPARE not in nxt, "the next build did not start from the restored history"


def test_a_restore_while_the_first_build_reads_the_history_file_stands(monkeypatch) -> None:
    """The first build reads the history from its file, and a restore can land
    while it waits for that read: the restored file written, the history
    forgotten (forget_history_memos). Which history the build took is read
    before the file is, so the rows it read from before the restore are not
    handed over (and saved over the restored file); the next build reads the
    restored file."""
    import copy
    import sys
    from unittest.mock import MagicMock
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import OBJECT_HISTORY_STORE_KEY

    kept_key = "ble:C4:00:00:00:00:B1"
    restored = {kept_key: {"key": kept_key, "kind": "ble", "address": kept_key[4:], "name": "Restored tag",
                           "user_label": "Restored tag", "identified": True, "_last_seen_ts": 1_789_999_000.0}}
    backup = {"backups": [{"id": "bk1", "created_at": "2026-12-22T00:00:00+00:00", "version": "0.38.370", "note": "",
                           "map_images": {}, "stores": {OBJECT_HISTORY_STORE_KEY: restored}}]}
    seen: dict = {}

    async def load_backups(_hass):
        return copy.deepcopy(backup)

    class _File:
        """A file the restore writes; the history's is the golden house's (_obj_hist_store)."""

        def __init__(self, *a, **_kw) -> None:
            self.key = a[2] if len(a) > 2 else None

        async def async_save(self, data) -> None:
            if self.key == OBJECT_HISTORY_STORE_KEY:
                await seen["hass"].data[DOMAIN]["_obj_hist_store"].async_save(data)

    monkeypatch.setattr(ws_backup, "_load_backups", load_backups)
    monkeypatch.setattr(sys.modules["homeassistant.helpers.storage"], "Store", _File)
    real_take, real_load, answers = SB._take_history, SB.async_load_object_history, []

    async def take(h):
        seen["hass"] = h
        return await real_take(h)

    async def load(store):
        rows = await real_load(store)       # the file as it was
        if not answers:                     # the restore, while the first build waits for the file
            conn = MagicMock()
            await ws_backup.ws_store_backup_restore(seen["hass"], conn, {"id": 1, "backup_id": "bk1"})
            answers.append(conn.send_result.call_args[0][1])
        return rows

    monkeypatch.setattr(SB, "_take_history", take)
    monkeypatch.setattr(SB, "async_load_object_history", load)
    builds = gsn.run()
    assert answers and answers[0]["restored"] == 1, answers
    first = builds[0]["kept_for_the_next_build"]
    assert first["object_history"] is None, "the build handed over the rows it read from before the restore"
    assert first["saved_files"]["history"]["saved"] == restored, "the restored file was written over"
    nxt = builds[1]["kept_for_the_next_build"]["object_history"]
    assert kept_key in nxt and SPARE not in nxt, "the next build did not start from the restored history"


def test_a_label_deleted_during_a_build_does_not_come_back(monkeypatch) -> None:
    """The build reads the labels when it begins (ObjectStore.frozen). A label
    deleted meanwhile (ws_object_label_delete: off the store and off the
    history's rows) came back with the rows the build handed over, the
    device's among them. The hand-over sees the labels changed since its copy
    (ObjectStore.unchanged_since) and takes a deleted one off its rows too."""
    from unittest.mock import MagicMock
    from custom_components.padspan_ha import ws_objects as WO
    from custom_components.padspan_ha.const import DATA_OBJECTS
    keys = "ble:" + gsn.KEYS_A
    real_house, real_take, n, answers = gsn._house, SB._take_history, [0], []

    def house():
        hass, stores = real_house()
        hass.data[DOMAIN][DATA_OBJECTS]._store = gsn._Disk()        # the labels' file
        return hass, stores

    async def take(h):
        taken = await real_take(h)
        n[0] += 1
        if n[0] == 2:           # the second build: the keys heard, the history in memory
            conn = MagicMock()
            await WO.ws_object_label_delete(h, conn, {"id": 1, "address": gsn.KEYS_A})
            answers.append(conn.send_result.call_args[0][1])
        return taken

    monkeypatch.setattr(gsn, "_house", house)
    monkeypatch.setattr(SB, "_take_history", take)
    builds = gsn.run()
    assert answers == [{"ok": True, "address": gsn.KEYS_A}], answers
    assert builds[1]["snapshot"]["objects"]["list"], "the build listed nothing"
    row = builds[1]["kept_for_the_next_build"]["object_history"][keys]
    assert "user_label" not in row and "identified" not in row, "the deleted label came back with the build's row"
    assert builds[1]["kept_for_the_next_build"]["object_history"][SPARE]["user_label"] == "Spare tag", \
        "a label nobody deleted was taken off"
    assert all("user_label" not in b["kept_for_the_next_build"]["object_history"][keys] for b in builds[1:])


# ── Settings → Low-power refresh (#118) ──────────────────────────────────────

def _ttl(settings: dict) -> float:
    from types import SimpleNamespace as NS
    from custom_components.padspan_ha.const import DATA_SETTINGS
    return SB.snapshot_ttl_s(NS(data={DOMAIN: {DATA_SETTINGS: NS(data=settings)}}))


def test_off_a_build_is_shared_as_long_as_before() -> None:
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["low_power_refresh_s"] == 0
    assert _ttl({}) == _ttl({"low_power_refresh_s": 0}) == SB._SNAPSHOT_CACHE_TTL_S
    assert _ttl({"optimize_for_scale": True}) == SB.SCALE_SNAPSHOT_TTL_S


def test_on_a_build_is_shared_for_that_long() -> None:
    assert _ttl({"low_power_refresh_s": 30}) == 30.0
    assert _ttl({"low_power_refresh_s": 10, "optimize_for_scale": True}) == 10.0
    # What the store holds is read as the command keeps it: 10-60, or off.
    assert _ttl({"low_power_refresh_s": 900}) == 60.0 and _ttl({"low_power_refresh_s": 3}) == 10.0
    assert _ttl({"low_power_refresh_s": "garbage"}) == SB._SNAPSHOT_CACHE_TTL_S


def test_a_stored_number_the_card_does_not_offer_reads_as_the_nearest_it_does() -> None:
    """The command keeps 10 to 60 (and an older build or a hand edit anything):
    20 would be in use while the card's list, 0/10/15/30/60, showed none of
    them. Read anywhere, it is the nearest choice; one above 0 stays on, and
    a tie goes to the longer. The settings the panel reads say so too."""
    from types import SimpleNamespace as NS
    from custom_components.padspan_ha.const import DATA_SETTINGS
    from custom_components.padspan_ha.settings_store import LOW_POWER_REFRESH_CHOICES, low_power_refresh_s
    from custom_components.padspan_ha.ws_common import _get_settings
    assert LOW_POWER_REFRESH_CHOICES == (0, 10, 15, 30, 60)
    got = {v: low_power_refresh_s({"low_power_refresh_s": v})
           for v in (0, -5, 1, 5, 10, 12, 13, 20, 22, 23, 30, 44, 45, 46, 60, 61, 10**30, "20", 22.7, None)}
    assert got == {0: 0, -5: 0, 1: 10, 5: 10, 10: 10, 12: 10, 13: 15, 20: 15, 22: 15, 23: 30, 30: 30, 44: 30,
                   45: 60, 46: 60, 60: 60, 61: 60, 10**30: 60, "20": 15, 22.7: 15, None: 0}, got
    assert _ttl({"low_power_refresh_s": 20}) == 15.0
    hass = NS(data={DOMAIN: {DATA_SETTINGS: NS(data={"low_power_refresh_s": 20})}})
    assert _get_settings(hass)["low_power_refresh_s"] == 15


def test_on_the_presence_poll_runs_no_more_often() -> None:
    """The presence poll's interval is the poll interval, or the refresh when
    that is longer: it never works on the same build twice."""
    from tests import golden_poll as gp
    for low, poll, want in ((0, 5.0, 5.0), (30, 5.0, 30.0), (10, 20.0, 20.0)):
        rec = gp.run_house(settings={"low_power_refresh_s": low}, run_s=12.0, poll_s=poll)
        assert rec.polls and rec.polls[-1]["poll_s"] == want, (low, poll, [p["poll_s"] for p in rec.polls])


def test_the_screen_asks_no_more_often_and_the_settings_offer_it() -> None:
    from pathlib import Path
    www = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    panel = (www / "panel.js").read_text(encoding="utf-8")
    assert "Math.max(1000, Math.min(10000, pollS * 1000), lowS * 1000)" in panel
    # A slow poll is no stall: the watchdog and the poll's "stale" both wait two polls (review 2026-12-23, B1).
    assert "this._pollMs = pollMs;" in panel
    assert "return Math.max(minMs, 2 * (this._pollMs || 0) + slackMs);" in panel
    assert panel.count("this._pollLateMs(10_000)") == 2 and "? 30_000 : 20_000, 5_000);" in panel
    view = (www / "views" / "settings.js").read_text(encoding="utf-8")
    assert "low_power_refresh_s: v" in view and "for (const v of [0, 10, 15, 30, 60])" in view


def test_a_slow_poll_is_never_taken_for_a_stall() -> None:
    """At 30 or 60 s, five minutes of good polls on the Overview, Pure Live, Follow and Monitor bring no forced render;
    renders that never land are still forced once two polls are missed (tests/js/slow_poll_watchdog.mjs runs the
    panel's own watchdog and poll)."""
    import shutil
    import subprocess
    from pathlib import Path

    import pytest
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([node, str(root / "tests" / "js" / "slow_poll_watchdog.mjs"),
                        str(root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "panel.js")],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.count("ok   ") == 11, r.stdout


# ── A calibration capture with Low-power refresh on (#118) ─────────────────

TAG = "C4:00:00:00:00:F1"           # the phone a capture listens for


def _ad(snap: dict) -> dict:
    return next(a for a in snap["ble"]["advertisements"] if a["address"] == TAG)


@contextmanager
def _listening(hass, clock):
    """The golden house's kitchen receiver on `clock`: heard(t, rssi), the
    phone heard by it then; snap(at, **kw), _live_snapshot at that moment;
    answer(at, **msg), the live snapshot command's answer at that moment."""
    from unittest.mock import MagicMock, patch
    scanners = {gsn.KITCHEN: gsn.ESPHomeScanner(gsn.KITCHEN, "Kitchen Proxy", "active")}
    bl_box: list = [None]
    loop = asyncio.new_event_loop()
    try:
        with gsn._pinned(clock, gsn.sim.FakeManager(list(scanners.values())), list(scanners.values()), bl_box,
                         [gsn.PrivateBLEResolver(hass)]), \
                patch("custom_components.padspan_ha.perf_sampler.note_snapshot_request", lambda h: None):
            bl = bl_box[0] = gsn._bl.BluetoothLive(hass)

            def heard(t: float, rssi: int) -> None:
                gsn._hear(gsn._h(t, TAG, {gsn.KITCHEN: rssi}, name="Phone"), clock, scanners, bl)

            def snap(at: float, **kw) -> dict:
                clock.t = at
                return loop.run_until_complete(SB._live_snapshot(hass, **kw))

            def answer(at: float, **kw) -> dict:
                clock.t, conn = at, MagicMock()
                loop.run_until_complete(SB.ws_live_snapshot(hass, conn, {"id": 1, **kw}))
                return conn.send_result.call_args[0][1]

            yield heard, snap, answer
    finally:
        loop.close()


def test_a_capture_with_low_power_refresh_on_gets_a_fresh_build(monkeypatch) -> None:
    """Low-power refresh shares one build for up to a minute: the phone's
    reading in it can be from before the owner carried it to the spot. A
    capture asks for a fresh build (fresh=True), and gets one no older than
    with the setting off: what was heard since, and an answer that says how
    old its build is, so each reading is aged from when it was heard."""
    from custom_components.padspan_ha.const import DATA_SETTINGS
    hass, _stores = gsn._house()
    hass.data[DOMAIN][DATA_SETTINGS].data["low_power_refresh_s"] = 60
    with _listening(hass, gsn.sim.Clock()) as (heard, snap, answer):
        heard(0.0, -70)
        first = snap(1.0)
        heard(30.5, -50)                        # carried to the spot, heard there
        assert snap(31.0) is first and _ad(first)["rssi"] == -70, "the shared build, as the setting says"
        assert answer(31.0)["built_s_ago"] == 30.0, "the answer hides how old its build is"
        fresh = snap(31.0, fresh=True)
        assert fresh is not first and _ad(fresh)["rssi"] == -50 and _ad(fresh)["age_s"] == 0.5
        # No more often than with the setting off (its floor, _SNAPSHOT_CACHE_TTL_S), and the
        # newest build is the one every screen shares from then.
        assert snap(32.0, fresh=True) is fresh and snap(32.5) is fresh
        got = answer(32.5, fresh=True)
        assert got["snapshot"]["generated_at"] == fresh["generated_at"] and got["built_s_ago"] == 1.5
        assert snap(31.0 + SB._SNAPSHOT_CACHE_TTL_S + 0.1, fresh=True) is not fresh


def test_a_slow_build_ages_its_readings_from_when_it_finished(monkeypatch) -> None:
    """A build of 8 s (#118: a small machine, an HA Green). Its readings' ages
    (age_s) are from when it read the receivers, at its start; the answer
    counted the build's age from its start too, so every reading came 8 s
    older still, and past the panel's limit (views/calibration.js
    _CAL_MAX_AGE_S) a capture recorded nothing, with Low-power refresh off.
    The answer counts from when the build finished (built_s_ago) and says how
    long it took (build_s), which a check that a reading was heard since its
    Start adds (views/radio_verifier.js). With the setting on, a build shared
    for most of a minute is aged by that, as before."""
    import re
    from pathlib import Path
    from custom_components.padspan_ha.const import DATA_SETTINGS
    view = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
    limit = float(re.search(r"const _CAL_MAX_AGE_S = (\d+);", (view / "calibration.js").read_text(encoding="utf-8"))[1])
    hass, _stores = gsn._house()
    clock = gsn.sim.Clock()
    real = SB._build_live_snapshot

    async def slow(h):
        snap = await real(h)
        clock.t += 8.0                      # the rest of the build, after it read the receivers
        return snap

    monkeypatch.setattr(SB, "_build_live_snapshot", slow)
    with _listening(hass, clock) as (heard, _snap, answer):
        heard(0.0, -70)
        got = answer(2.5)                   # its build reads the phone's advert 2.5 s old, and ends 8 s later
        assert (_ad(got["snapshot"])["age_s"], got["built_s_ago"], got["build_s"]) == (2.5, 0.0, 8.0), got["build_s"]
        assert _ad(got["snapshot"])["age_s"] + got["built_s_ago"] <= limit < 2.5 + 8.0, \
            "a capture refuses the reading of a build that just finished"
        # Low-power refresh on: the same build, answered 50 s after it finished, is 50 s older.
        hass.data[DOMAIN][DATA_SETTINGS].data["low_power_refresh_s"] = 60
        heard(59.0, -50)
        got = answer(60.5)
        assert (_ad(got["snapshot"])["rssi"], got["built_s_ago"], got["build_s"]) == (-70, 50.0, 8.0)
        assert _ad(got["snapshot"])["age_s"] + got["built_s_ago"] > limit
        got = answer(60.5, fresh=True)      # a capture's own: a new build, aged from its end
        assert (_ad(got["snapshot"])["rssi"], _ad(got["snapshot"])["age_s"], got["built_s_ago"], got["build_s"]) \
            == (-50, 1.5, 0.0, 8.0)


def test_the_slim_copy_is_given_whenever_asked_and_counted_only_with_the_setting(monkeypatch) -> None:
    """The PadSpan iPhone app asks for the slim snapshot (2026-12-23: its phone picker and markers draw only phones and
    placed things) whatever Optimize for scale says, and gets it; the panels ask only with the setting on, so nothing
    changes for them, and the report's count of slim snapshots (the walls') goes up only then."""
    from custom_components.padspan_ha import telemetry as T
    from custom_components.padspan_ha.const import DATA_SETTINGS
    bumped: list = []
    monkeypatch.setattr(T, "bump", lambda h, k, *a, **kw: bumped.append(k))
    hass, _stores = gsn._house()
    with _listening(hass, gsn.sim.Clock()) as (heard, snap, answer):
        heard(0.0, -70)
        got = answer(1.0, slim=True)["snapshot"]
        assert got["slim"]["objects_total"] >= got["slim"]["objects_kept"] and got["ble"]["advertisements"] == []
        assert bumped == [] and "slim" not in answer(1.0)["snapshot"], "asked without slim: the whole one, as before"
        hass.data[DOMAIN][DATA_SETTINGS].data["optimize_for_scale"] = True
        assert "slim" in answer(1.5, slim=True)["snapshot"] and bumped == ["snapshot_slim_sent"]
