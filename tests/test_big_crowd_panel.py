# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A big Bluetooth crowd (#91), the panel's side: views/held_objects.js,
panel.js _mergeHeldAds and the screens that list old strangers and adverts
(tests/js/held_objects.mjs drives them under node). What the live update
leaves out is asked for once each time such a screen opens, never on the 5 s
update: Objects and the Overview's All objects with their age slider past 15
minutes, Devices and Follow's picker always, the adverts on the screens that
read old ones; Monitor's and Diagnostics' counts are the list's before. They
are listed after the update's own, each key once, the answer's merges laid
over the listed devices they changed (a newer value in the update wins).
Between openings a screen follows what the server holds: what leaves the
update for the held ones is kept, what the server lets go goes, never more
than it holds. Without held_old / held_ads (every house below the count)
every screen uses the update as it always did."""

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
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_nothing_is_asked_without_held_strangers_or_at_15_minutes(seen):
    assert seen["noHeldOld"] == {"same": True, "calls": 0}
    assert seen["slider15"] == {"same": True, "calls": 0}


def test_asked_once_then_listed_each_key_once_with_its_age_grown(seen):
    assert seen["asking"] == {"firstSame": True, "againSame": True}
    m = seen["merged"]
    assert m["calls"] == 1 and m["loaded"] == 1
    # The update's own first; the held ones newest first; the one in both is the update's.
    assert m["keys"] == ["ble:C4:00:00:00:00:01", "ble:C4:00:00:00:00:02", "ble:C4:5A:00:00:00:0B", "ble:C4:5A:00:00:00:0A"]
    assert m["ages"] == [60, 7200, 4030, 7030]          # 30 s since the answer
    assert m["liveUntouched"] and m["summarySame"]
    assert seen["builtAgo"] == [60, 7200, 7010]           # an answer 10 s after its build: aged from the build


def test_once_per_opening_never_on_the_update(seen):
    # Ten minutes of 5 s updates: still one; the next opening asks again.
    assert seen["openings"] == {"sameOpening": 1, "nextOpening": 2, "loaded": 2}
    # Two openings while one answer is on its way: one request, both drawn again with it.
    assert seen["inFlight"] == {"a1": 1, "a2": 1, "calls": 1}


def test_a_stranger_leaving_the_update_is_kept_only_on_the_logs_word(seen):
    """Kept when the update's held_log says it is held now; another leaving
    that the log doesn't name (absorbed, claimed, masked) isn't; one the log
    says left goes; one older than held_since_ts goes."""
    assert seen["leaving"] == {"kept": True, "age": 940, "once": 1, "other": False, "leftGone": True,
                               "leftKept": True, "goneAfter": True, "answerGone": True, "watched": 0}


def test_an_answers_copy_never_comes_back_once_the_update_listed_it(seen):
    """bcprobe obj_stale: K in the answer, heard again (listed), then gone from the
    update without being held (a merge took it, a mask): not shown again."""
    assert seen["objStale"] == {"answerIn": ["ble:L", "ble:K", "ble:O"], "heardAgain": ["ble:L", "ble:K", "ble:O"],
                                "absorbed": ["ble:L", "ble:O"], "later": ["ble:L", "ble:O"]}


def test_held_now_with_no_copy_here_asks_again_at_most_every_30_s(seen):
    # A label taken off an old device, a group formed again: never in the 2-minute band.
    assert seen["unseen"] == {"soon": 1, "againSoon": 1, "later": 2}
    assert seen["adUnseen"] == {"asksSoon": 1, "asksAgainSoon": 1, "asksLater": 2}


def test_a_missed_part_of_the_log_keeps_the_list_and_asks_again(seen):
    """Entries numbered past what the screen has seen, or another run: the list stays on
    screen, asked again (at most every 30 s), the answer replaces it; an answer itself
    behind the log is asked again every 30 s, never in a loop."""
    for name in ("gap", "epoch"):
        assert seen[name] == {"had": 4, "kept": 4, "callsSoon": 1, "asking": 4, "calls": 2,
                              "after": ["ble:C4:00:00:00:00:01", "ble:C4:00:00:00:00:02", "ble:C4:5A:00:00:00:0A"]}, name
    assert seen["behind"] == {"calls": 2, "shown": 4}
    # An answer slower than 30 s and nobody clicking: one ask, one redraw (it was an ask and a
    # redraw every 40 s); the adverts asked again 30 s after each answer is in (it was at once).
    assert seen["slow"] == {"calls": 1, "renders": 1, "shown": 4}
    assert seen["adSlow"] == {"asks": 9}
    # The adverts: the list stays (asked again 30 s after the last ask).
    assert seen["adWord"]["missed"] == {"shown": ["C4:00:00:00:00:01", "E1:00:00:00:00:01", "C4:00:00:00:00:02"], "asked": 0}


def test_a_screen_drawn_only_on_a_click_keeps_up_with_the_updates(seen):
    """The panel as it runs (the review's A1): the update comes every 5 s through
    _getLiveSnapshot and Devices is drawn when it opens and on a click. A click two
    minutes on lists the answer's strangers and those that became held meanwhile, with
    nothing asked again (before: none, for 30 s)."""
    assert seen["polled"] == {"opened": True, "a": True, "b": True, "first": True, "last": True, "now": True, "calls": 1}


def test_after_a_pause_the_list_stays_until_the_answer_replaces_it(seen):
    """No update for two minutes (a page in the background, a phone asleep, a restart):
    the next click shows the list it had (what left in the log's last 30 s gone), asks
    again at once and is drawn again with the answer: what left meanwhile goes, what was
    kept from before the pause goes unless the answer has it, what became held comes."""
    p = seen["paused"]
    assert p["calls"] == 1                     # the update alone asks nothing
    assert p["asking"] == {"a": True, "b": True, "first": True, "leftLately": False, "calls": 2}
    assert p["redrawn"] == 1
    assert p["fresh"] == {"a": True, "b": False, "first": False, "second": True, "became": True, "new": True}
    assert p["callsLater"] == 2 and p["kept"] == 21
    # The adverts: a page nobody can see asks for nothing; seen again it asks at once,
    # the old list on screen until the answer replaces it (X, kept from before, and H2 gone).
    a = seen["adPause"]
    assert a["kept"] == ["L1", "X", "H1", "H2"]
    assert a["hidden"] == {"shown": ["L1", "X", "H1", "H2"], "asks": 1} and a["stillHidden"] == 1
    assert a["asking"] == {"shown": ["L1", "X", "H1", "H2"], "asks": 2}
    assert a["answered"] == a["later"] == ["L1", "Y", "Z", "H1"] and a["asks"] == 2


def test_a_failed_answer_shows_none_and_is_asked_for_again_later(seen):
    assert seen["failed"] == {"same": True, "loaded": 1, "callsSoon": 1, "callsLater": 2, "count": 4}
    assert seen["failedLater"] == {"withAnswer": 4, "after": 2}     # not the earlier opening's list
    # An answer with no log (none held at the server then) is no answer.
    assert seen["noLog"] == {"list": None, "failed": True}
    assert seen["adNoLog"] == {"list": None, "failed": True}


def test_a_day_on_a_street_stays_bounded(seen):
    # Two own devices, a stranger about to be held, another leaving that the log doesn't
    # name, and the 300 the server holds: never more kept or shown, two watched.
    # Every hour one is heard again and held again (shown once throughout) and a second
    # opening asks again.
    assert seen["day"] == {"maxShown": 304, "maxKept": 300, "maxWatch": 3, "lastShown": 304, "once": True,
                           "backOnce": True, "hours": 24, "calls": 25}
    # Adverts: two in the update (three when one is heard again) and the 200 the server
    # holds, each once, in order; the array bounded. Answers here come in only at each
    # hour's second visit, behind the log by then: asked again 30 s after one comes in (not
    # at once), and that answer, in at the next hour's visit, serves that hour's advert held
    # again too: one an hour. Answers in within seconds, as in use, make it two an hour.
    assert seen["adverts"]["day"] == {"maxShown": 203, "maxKept": 201, "ordered": True, "once": True, "calls": 25,
                                      "arrayBounded": True}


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
    """On Bluetooth (one of HELD_AD_VIEWS) the held adverts are asked for once a
    visit and put back into every update in the list's order (age, then
    address), each once, their ages going on; the oldest go when the server
    lets them go; a failed answer shows none; another screen's update, and one
    with no held_ads (below the count), as it is."""
    a = seen["adverts"]
    assert a["before"] == 2 and a["callsThree"] == 2 and a["calls"] == 3
    assert a["order"] == ["C4:00:00:00:00:01|s1", "C4:00:00:00:00:02|s1", "C4:5A:00:00:00:0A|s2", "C4:5A:00:00:00:0B|s1"]
    assert a["ages"] == [5, 2000, 4000, 7000]
    assert a["polls"] == 120 and a["lastAges"] == [4600, 7600]               # ten minutes of updates
    assert a["cut"] == ["C4:00:00:00:00:01|s1", "C4:00:00:00:00:02|s1", "C4:5A:00:00:00:0A|s2"]
    assert a["afterFail"] == 2 and a["otherSame"] and a["smallSame"]
    # An update older than the answer (its clock behind): nothing still held let go.
    assert a["staleKept"] == 3
    # On the log's word: E1:..:01 kept when it left (the log says held), E1:..:02 not; the
    # answer's 0A gone when the log says it left.
    w = seen["adWord"]
    assert w["onWord"] == ["C4:00:00:00:00:01", "E1:00:00:00:00:01", "C4:00:00:00:00:02", "C4:5A:00:00:00:0A"]
    assert w["leftOut"] == ["C4:00:00:00:00:01", "E1:00:00:00:00:01", "C4:00:00:00:00:02"]


def test_each_held_advert_once_through_a_second_visit_and_a_return(seen):
    """bcprobe ads_dup: kept on the log's word, then a second visit within 30 s whose
    answer has it too: once. ads_dup2: held, heard again, held again: once, the newest
    copy, the other held advert never pushed out."""
    assert seen["adTwice"] == {"afterCross": ["L1", "X", "H1", "H2"], "afterAnswer": ["L1", "X", "H1", "H2"],
                               "nextUpdate": ["L1", "X", "H1", "H2"]}
    assert seen["adBack"] == {"b1": ["L:5", "X:3005", "H:5005"], "b2": ["L:5", "X:2", "H:5010"],
                              "b3": ["L:5", "X:895", "H:5015"], "b4": ["L:5", "X:900", "H:5020"],
                              "b5": ["L:5", "X:905", "H:5025"]}


def test_a_receiver_that_heard_held_adverts_is_called_what_it_was(seen):
    assert seen["adverts"]["status"] == {"s2": "listening", "s3": "idle"}
    assert seen["adverts"]["heard"] == ["s1", "s2"]


def test_presence_names_a_held_devices_advert_from_the_advert(seen):
    """An advert whose device the update leaves out: named from its own name and type
    (with the end of its address when that is only a maker), else its link's label;
    one with no device as before; below the count every row as before."""
    assert seen["presence"] == {"named": True, "label": True, "noDevice": True, "belowTheCount": True}


def test_room_occupancy_counts_the_held_strangers_as_unknown(seen):
    """Monitor's Insights: the held strangers (away, no room) in "Unknown" as the list
    counted them before; in quiet mode no stranger counts, held or not."""
    assert seen["occupancy"] == {"held": 4, "quiet": 1, "small": 2}
