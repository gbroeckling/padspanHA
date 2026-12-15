# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Receivers that came, went, or were switched off in PadSpan (the owner, 2026-12-14).

Calibration points taken when other receivers were in use are marked in Calibration's list: said, never changed. A
receiver switched off in PadSpan (excluded_scanners) that still works is reminded of after three days; since when, and
Keep it off, is excluded_since, written only beside excluded_scanners. tests/js/receiver_changes.mjs runs the views.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS, excluded_since_kept, excluded_since_stamp
from tests import golden_settings as gs
from tests.test_follow_one_key import send
from tests.test_settings_store import _make_settings

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")
_A, _B = "AA:00:00:00:00:01", "AA:00:00:00:00:02"
_NOW = int(gs.NOW)


@pytest.mark.skipif(_NODE is None, reason="node is not installed")
def test_the_views_run_for_real() -> None:
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "receiver_changes.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    got = json.loads(lines[-1])
    assert not got["failures"], json.dumps(got["failures"][:6], indent=2, ensure_ascii=False)
    assert len(got["cases"]) >= 42


def test_the_day_is_kept_until_it_is_switched_on_again() -> None:
    off = excluded_since_kept({}, [_A], 100.9)
    assert off == {_A: {"since": 100}}
    both = excluded_since_kept(off, [_A, _B], 200)
    assert both == {_A: {"since": 100}, _B: {"since": 200}}
    assert excluded_since_kept(both, [_B], 300) == {_B: {"since": 200}}
    # Off, on and off again starts afresh: the day, and the reminder a Keep it off had silenced.
    kept = {_A: {"since": 100, "keep_off": True}}
    assert excluded_since_kept(kept, [_A], 200) == kept
    assert excluded_since_kept(excluded_since_kept(kept, [], 300), [_A], 400) == {_A: {"since": 400}}


def test_junk_never_stops_the_settings_loading() -> None:
    for since, excluded in ((None, None), ("x", "x"), ({_A: 5}, [_A]), ({_A: {"since": "x"}}, [_A, {}, [1], None])):
        got = excluded_since_kept(since, excluded, 7)
        assert got in ({}, {_A: {"since": 7}})


def test_one_already_off_is_since_at_least_the_first_load(monkeypatch) -> None:
    monkeypatch.setattr("time.time", lambda: gs.NOW)
    ss, store = _make_settings({**DEFAULT_SETTINGS, "excluded_scanners": [_A]})
    asyncio.run(ss.async_load())
    want = {_A: {"since": _NOW, "at_least": True}}
    assert ss.data["excluded_since"] == want and store._data["excluded_since"] == want
    assert ss.data["excluded_scanners"] == [_A]
    monkeypatch.setattr("time.time", lambda: gs.NOW + 9e5)          # the next restart keeps that day
    asyncio.run(ss.async_load())
    assert ss.data["excluded_since"] == want
    assert excluded_since_stamp({"excluded_scanners": [], "excluded_since": {}}) is False


def test_the_setting_notes_when_and_one_path_writes_it() -> None:
    got = send({"excluded_scanners": [_B, _A]}, {"excluded_scanners": [_A], "excluded_since": {_A: {"since": 5}}})
    assert got["written"][0]["excluded_since"] == {_A: {"since": 5}, _B: {"since": _NOW}}
    got = send({"excluded_scanners": []}, {"excluded_scanners": [_A], "excluded_since": {_A: {"since": 5}}})
    assert got["written"][0]["excluded_since"] == {}


def test_keep_it_off_silences_one_and_turns_nothing_on() -> None:
    start = {"excluded_scanners": [_A, _B], "excluded_since": {_A: {"since": 5}, _B: {"since": 6}}}
    got = send({"excluded_keep_off": _A}, start)
    assert got["error"] is None
    assert got["written"] == [{"excluded_since": {_A: {"since": 5, "keep_off": True}, _B: {"since": 6}}}]
    assert got["data"]["excluded_scanners"] == [_A, _B]
    assert all("excluded_since" not in w for w in send({"excluded_keep_off": "AA:00:00:00:00:09"}, start)["written"])


def test_marking_points_writes_nothing() -> None:
    js = (_WWW / "views" / "aged_points.js").read_text(encoding="utf-8")
    assert "callWS" not in js and "ctx" not in js and "sort(" not in js
