# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A big Bluetooth crowd (#91), the panel's side: views/held_objects.js and
the two lists that use it, Objects and the Overview's "All objects"
(tests/js/held_objects.mjs drives them under node). The strangers the live
update leaves out are asked for only while the list's age slider is past 15
minutes, once a minute at most, and listed after the update's own, each key
once. Without objects.summary.held_old (every house below the count) the
lists use the update as they always did."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def seen() -> dict:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    r = subprocess.run([node, str(_ROOT / "tests" / "js" / "held_objects.mjs"), str(_ROOT).replace("\\", "/")],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_nothing_is_asked_without_held_strangers_or_at_15_minutes(seen):
    assert seen["noHeldOld"] == {"same": True, "calls": 0}
    assert seen["slider15"] == {"same": True, "calls": 0}


def test_asked_once_then_listed_each_key_once_with_its_age_grown(seen):
    assert seen["asking"] == {"firstSame": True, "againSame": True, "calls": 0}   # the call is made a moment later
    m = seen["merged"]
    assert m["calls"] == 1 and m["loaded"] == 1
    # The update's own first; the one in both is the update's.
    assert m["keys"] == ["ble:C4:00:00:00:00:01", "ble:C4:00:00:00:00:02", "ble:C4:5A:00:00:00:0A", "ble:C4:5A:00:00:00:0B"]
    assert m["ages"] == [60, 7200, 7030, 4030]          # 30 s since the answer
    assert m["liveUntouched"] and m["summarySame"]


def test_asked_again_a_minute_later_and_after_a_failure(seen):
    assert seen["askedAgain"] == {"calls": 2, "loaded": 2}
    assert seen["failed"] == {"same": True, "loaded": 1, "calls": 2}


def test_the_objects_list(seen):
    o = seen["objects"]
    assert o["defaultMax"] == 14400 and o["callsAfterFirst"] == 1 and o["renderedOnLoad"]
    assert o["first"] == {"a": False, "live": True}
    assert o["loaded"] == {"a": True, "b": True, "live": True, "mine": True, "rows": 4, "rowsFirst": 2}
    # Let go at 5 minutes: drawn again without them; nothing asked.
    assert o["down"] == {"renders": 1, "a": False, "calls": 1}
    # And back past 15 minutes: drawn again.
    assert o["up"] == {"renders": 1}


def test_the_overview_list(seen):
    v = seen["overview"]
    assert v["firstRows"] == 2 and v["reopened"] and v["rows2"] == 4 and v["a"] and v["b"]
    assert v["kept"] == "c4:5a"                          # what was typed stays
    assert v["sliderReopened"] and v["rows3"] == 2 and v["calls"] == 1
    assert v["closedStays"]                              # closed before the answer: not opened again
