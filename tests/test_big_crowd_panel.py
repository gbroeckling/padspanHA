# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A big Bluetooth crowd (#91), the panel's side: views/held_objects.js and
the screens that list old strangers (tests/js/held_objects.mjs drives them
under node). The strangers the live update leaves out are asked for once each
time such a screen opens, never on the 5 s update: Objects and the Overview's
All objects with their age slider past 15 minutes, Devices and Follow's
picker always; Monitor's and Diagnostics' counts include them. They are listed
after the update's own, each key once, the answer's merges laid over the
listed devices they changed. Without objects.summary.held_old (every house
below the count) every screen uses the update as it always did."""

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


def test_asked_once_then_listed_each_key_once_with_its_age_grown_and_merges_laid_over(seen):
    assert seen["asking"] == {"firstSame": True, "againSame": True}
    m = seen["merged"]
    assert m["calls"] == 1 and m["loaded"] == 1
    # The update's own first; the one in both is the update's.
    assert m["keys"] == ["ble:C4:00:00:00:00:01", "ble:C4:00:00:00:00:02", "ble:C4:5A:00:00:00:0A", "ble:C4:5A:00:00:00:0B"]
    assert m["ages"] == [60, 7200, 7030, 4030]          # 30 s since the answer; the listed device's own reading
    assert m["liveFolded"] == ["C4:00:00:00:00:01", "C4:5A:00:00:00:0C"] and m["liveReason"] == "same_manuf_data"
    assert m["liveUntouched"] and m["summarySame"]


def test_once_per_opening_never_on_the_update(seen):
    # Ten minutes of 5 s updates: still one; the next opening asks again.
    assert seen["openings"] == {"sameOpening": 1, "nextOpening": 2, "loaded": 2}


def test_a_stranger_leaving_the_update_is_kept_until_the_next_opening(seen):
    assert seen["leaving"] == {"kept": True, "age": 940, "once": 1}


def test_a_failed_answer_is_not_asked_again_until_the_next_opening(seen):
    assert seen["failed"] == {"same": True, "loaded": 1, "calls": 1, "count": 4}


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
    assert v["sliderReopened"] and v["rows3"] == 2
    assert v["callsOneOpening"] == 1 and v["callsTwoOpenings"] == 2
    assert v["closedStays"]                              # closed before the answer: not opened again


def test_devices_follow_and_the_counts(seen):
    s = seen["lists"]
    assert s["devices"] == {"before": False, "after": True, "calls": 1, "renders": 1}
    assert s["follow"] == {"before": True, "after": True, "calls": 1}      # a held stranger chosen is found once in
    assert s["diagnostics"] == {"total": True, "threw": ""}
    assert s["monitor"] == {"total": True, "threw": ""}


def test_the_held_adverts_go_back_into_the_update_on_screens_that_read_them(seen):
    """panel.js _mergeHeldAds: on Bluetooth (one of HELD_AD_VIEWS) the held
    adverts are asked for once a visit and put back into every update in the
    list's order (age, then address), each once, their ages going on; another
    screen's update, and one with no held_ads (below the count), as it is."""
    a = seen["adverts"]
    assert a["before"] == 2 and a["renders"] == 2 and a["calls"] == 2       # two visits, two answers
    assert a["order"] == ["C4:00:00:00:00:01|s1", "C4:00:00:00:00:02|s1", "C4:5A:00:00:00:0A|s2", "C4:5A:00:00:00:0B|s1"]
    assert a["ages"] == [5, 2000, 4000, 7000]
    assert a["polls"] == 120 and a["lastAges"] == [4600, 7600]               # ten minutes of updates
    assert a["otherSame"] and a["smallSame"]


def test_a_receiver_that_heard_held_adverts_is_called_what_it_was(seen):
    assert seen["adverts"]["status"] == {"s2": "listening", "s3": "idle"}
    assert seen["adverts"]["heard"] == ["s1", "s2"]
