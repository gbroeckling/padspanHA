# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every signal of a clean kept with where the robot was (robot_signal.py, 2026-12-16): each receiver's packets every two
seconds from the clean's start to its end, pauses and errors too; its file written as it goes; nothing else of the clean
changed by it."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

from custom_components.padspan_ha import robot_signal as RSIG
from custom_components.padspan_ha import telemetry
from custom_components.padspan_ha import ws_robot_beacon as wrb
from custom_components.padspan_ha.vacuum_sampler import StopSampler
from tests.robot_beacon_rig import RX, TAG, rssi_at
from tests.test_robot_beacon_ws import _ws
from tests.test_robot_calibration_slider import house  # noqa: F401
from tests.test_robot_points_kept import error, go, start, still


def _log(t0=1000.0):
    now = [t0]
    return RSIG.SignalLog(SimpleNamespace(data={}), TAG, t0, lambda: now[0]), now


def test_each_receivers_packets_every_two_seconds_with_their_number_and_mean():
    log, now = _log()
    for t, src, v in ((0.0, "A", -70), (1.9, "A", -74), (1.9, "B", -90), (2.0, "A", -60), (61.0, "B", -80)):
        now[0] = 1000.0 + t
        log._add(src, v)
    rx, rows = log.rows()
    assert rx == ["A", "B"] and rows == [[0, [[0, 2, -72.0], [1, 1, -90.0]]], [1, [[0, 1, -60.0]]], [30, [[1, 1, -80.0]]]]
    assert log.rows(50.0) == (["B"], [[30, [[0, 1, -80.0]]]]), "the tail has its own receivers"
    json.dumps(log.rows())


def test_nothing_that_is_no_signal_gets_in_and_a_packet_never_raises():
    log, now = _log()
    for src, v in (("", -70), ("_unknown", -70), ("A", None), ("A", "x"), ("A", float("nan")), ("A", 0), ("A", -200), ("A", True)):
        log._add(src, v)
    now[0] = 990.0                      # a clock set back
    log._add("A", -70)
    assert not log.bins
    log._on_adv(object())
    assert isinstance(log, StopSampler), "heard the way the program's own readings are"


def test_a_packet_found_late_is_kept_at_the_time_it_was_heard(monkeypatch):
    """The older once-a-poll reading finds a packet up to a poll after it was heard; the robot has driven on since."""
    log, now = _log()
    monkeypatch.setattr(RSIG.time, "monotonic", lambda: 500.0)
    now[0] = 1010.0
    log._add("A", -70, 491.0)
    log._add("A", -70, 380.0)                    # heard two minutes before the clean: not this clean's
    assert sorted(log.bins) == [0]


def test_a_clean_is_never_more_than_its_cap(monkeypatch):
    monkeypatch.setattr(RSIG, "MAX_BINS", 3)
    log, now = _log()
    for k in range(6):
        now[0] = 1000.0 + 2 * k
        log._add("A", -70)
    now[0] = 1000.0
    log._add("A", -70)                  # a bin it has goes on
    assert sorted(log.bins) == [0, 1, 2] and log.bins[0]["A"][0] == 2


def test_the_files_the_newest_kept_whole_or_not_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(RSIG, "KEEP", 2)
    for k in range(4):
        RSIG.save_sync(tmp_path, {"outing": f"bo_{k}", "rows": [[k, []]]})
        os.utime(tmp_path / "signal" / f"bo_{k}.json.gz", (1000 + k, 1000 + k))
    assert [c["outing"] for c in RSIG.list_sync(tmp_path)] == ["bo_3", "bo_2"]
    assert RSIG.read_sync(tmp_path, "bo_3")["rows"] == [[3, []]] and RSIG.read_sync(tmp_path, "bo_0") is None
    assert not list((tmp_path / "signal").glob("*.new"))
    for bad in ("../x", "", "a/b", None):
        assert RSIG.read_sync(tmp_path, bad) is None
    (tmp_path / "signal" / "bo_3.json.gz").write_bytes(b"cut off")
    assert RSIG.read_sync(tmp_path, "bo_3") is None and RSIG.list_sync(tmp_path / "none") == []


def _hear(rig, n=8):
    """What the receivers hear of the tag now, as Home Assistant's every-packet callback hands it over."""
    log = rig.eng.o["signal"]
    for src in RX:
        for _ in range(n):
            log._on_adv(SimpleNamespace(source=src, rssi=rssi_at(*rig.tag_xy(), src)))


async def _drive(rig, ticks, hear=True):
    for _ in range(ticks):
        await rig.tick()
        await rig.drain()
        if hear and rig.eng.o is not None:
            _hear(rig)


async def test_a_cleans_signal_is_kept_as_it_goes_and_whole_at_its_end(house):  # noqa: F811
    rig, _cal, *_ = house
    await start(rig)
    await go(rig, 1)
    oid = rig.eng.o["id"]
    assert rig.eng.o["signal"].bins == {} and RSIG.list_sync(rig.store.dir) == []
    await _drive(rig, 35)
    part = RSIG.read_sync(rig.store.dir, oid)
    assert part and part["rows"] and part["track"], "kept while the clean goes on: a restart costs minutes"
    tail = rig.eng.signal_tail(30)
    assert tail["outing"] == oid and 1 <= len(tail["rows"]) <= 5 and tail["rows"][-1][1][0][1] == 8 and tail["track"]
    rig.robot.status, rig.robot.active = "docked", False
    await still(rig, 8)
    assert rig.eng.o is None and rig.eng.signal_tail(30) is None
    rec = RSIG.read_sync(rig.store.dir, oid)
    assert len(rec["rows"]) >= len(part["rows"]) and rec["outing"] == oid and set(rec["rx"]) == set(RX)
    assert rec["bin_s"] == RSIG.BIN_S and rec["frame"] == "ok" and rec["floor_id"]
    # Each bin with where the robot was: on a straight line between two places of its track.
    assert rec["track"][0][0] <= rec["rows"][0][0] * rec["bin_s"] + 10 and rec["track"][-1][0] >= rec["rows"][-1][0] * rec["bin_s"] - 10
    assert rig.counted.count("robot_dwell:signal_kept") == 1 and telemetry.event_allowed("robot_dwell:signal_kept")


async def test_an_error_keeps_what_was_heard_and_a_file_that_cannot_be_written_changes_nothing(house, monkeypatch):  # noqa: F811
    rig, cal, *_ = house
    await start(rig)
    await _drive(rig, 5)
    n = len(rig.eng.o["signal"].bins)
    await error(rig, 60)
    assert len(rig.eng.o["signal"].bins) >= n
    oid, had = rig.eng.o["id"], len(cal.points)

    def broken(*_a):
        raise OSError("disk full")
    monkeypatch.setattr(RSIG, "save_clean", broken)
    await _drive(rig, 35)
    rig.robot.status, rig.robot.active = "docked", False
    await still(rig, 8)
    outs = [r for r in await rig.store.async_records(("outing",)) if r["id"] == oid]
    assert outs and len(cal.points) >= had and RSIG.list_sync(rig.store.dir) == []
    assert "signal" not in outs[-1], "its record is as before"


async def test_listening_ends_with_the_clean_and_when_the_link_is_let_go(house):  # noqa: F811
    for how in ("docked", "cancel"):
        rig, _cal, *_ = house
        await start(rig)
        await go(rig, 2)
        log, off = rig.eng.o["signal"], []
        log._unsub = lambda: off.append(1)
        if how == "docked":
            rig.robot.status, rig.robot.active = "docked", False
            await still(rig, 8)
            rig.robot.active = True
        else:
            rig.eng.cancel()
        assert off == [1] and log.closed, how
        n = len(log.bins)
        _ = [log._add("A", -70), log.poll()]
        assert len(log.bins) == n, "nothing after it"


async def test_a_clean_without_a_sampler_is_a_clean_as_before(house, monkeypatch):  # noqa: F811
    rig, _cal, *_ = house
    monkeypatch.setattr(RSIG.SignalLog, "start", lambda self: 1 / 0)
    await start(rig)
    await go(rig, 3)
    assert rig.eng.o["signal"] is None
    assert rig.eng.signal_tail(30) is None


async def test_the_command_reads_one_clean_or_the_one_going_on(house):  # noqa: F811
    rig, _cal, *_ = house
    await start(rig)
    await _drive(rig, 35)
    oid = rig.eng.o["id"]
    got = (await _ws(wrb.ws_robot_beacon_signal, rig.hass, seconds=30)).result
    assert got["live"]["outing"] == oid and got["cleans"][0]["outing"] == oid
    assert (await _ws(wrb.ws_robot_beacon_signal, rig.hass, outing=oid, seconds=60)).result["rows"]
    assert (await _ws(wrb.ws_robot_beacon_signal, rig.hass, outing="bo_none", seconds=60)).error[0] == "not_found"
