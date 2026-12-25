# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""How the robot's readings go into calibration: the slider on its card.

The owner, 2026-12-11: "Add a weight slider on card to have it, 1 major, 2 med,
3 minimal. This will determine how much the calibration is tuned on each run",
then "don't change calibration points, add new ones where needed!", the steps
named "heavy, med, light", and "Think the exact functionality out a bit more".
One control, per robot, in the vacuum store (robot.level), for both the room
location runs' stops and the Beacon improvement program's pauses
(robot_beacon.py). Each spot the robot reads at adds at most one NEW point;
nothing already in calibration, the owner's or an earlier run's, is ever
changed or taken out by it (place_weight), but for the shares at a spot visited again
(below):

  off     nothing goes in (the room runs' "Find mistakes and Wi-Fi only").
  light   LIGHT_W, only where no point lies within GAP_M AND the room has fewer
          than THIN_ROOM points or PadSpan placed the tag more than OFF_M from
          where it was ("First option for lite setting").
  medium  MEDIUM_W, wherever no point lies within GAP_M (any room), or where
          PadSpan was more than OFF_M off: a fresh point beside the old ones
          there, since they may not be changed.
  heavy   HEAVY_W, wherever no robot point lies within ROBOT_GAP_M, and
          Medium's spots.

A spot where PadSpan is already right and covered gains little from another
point, and every robot point carries the tag's height (TAG_Z_M, against a phone
carried at about 1 m): only Heavy adds there. The room runs' three choices
before it (robot.use: full, fill, none) read as Heavy, Medium and Off
(level_of); the Beacon program adds only by a level the owner set on the slider
itself (level_picked), so an upgrade never starts it adding.

A spot visited again, by slider position (the owner, 2026-12-11, by form): on
Heavy and Medium the new visit goes in and joins the spot's group, the visits
sharing the level's weight (below, "Repeat visits"); on Light and Off nothing
is added at a spot that already has one (decide_stop). Room runs and the Beacon
program's cleans alike: a clean's points are owned by its outing id, as a run's
by its run id (owners).

Every stop the tag watch lets through is kept in its run's record (run["stops"]:
where the robot stood, when, and the tag's readings) whatever the level, so
Find mistakes reads them (stops_as_points) and a changed level can be applied
to earlier room runs when the owner presses Apply (kept, the owner, 2026-12-11):
their points come out and go back in by the new level, as one step after a
backup (async_apply), and the level before is kept so the card can put it back
the same way. A level changed and not applied leaves calibration as it is.

A point's weight is the one calibration already has (calibration_store
_clean_point "weight"): k-NN weighs its neighbours by it, and the path-loss fit
behind the spatial model weighs its rows by it.

The tag fell off the robot (2026-11-27; ESPresense companion's robot survey,
on the same MOVA P10, lost its beacon mid-run: "every node's RSSI then stayed
within ~1 dB while the robot moved up to 15 m"; their run now ends on it, and
their test BeaconMovesWithRobot fails a recording that does not change with
position). TagWatch compares each stop's readings with the ones before it.
compare() has three answers: "unchanged" (two stops far apart link into a
chain: the tag may have been lying still), "moved", or neither (it cannot tell:
too few receivers heard both, or only one receiver beyond the allowance moved;
that neither links nor confirms). A stop goes in once the readings at CONFIRM
later stops moved from its own and are clearly apart from each other (apart():
after a fall every reading is the lying tag, so two that only "moved" from each
other, or cannot be told apart, are not two pieces of evidence), or once a later
one has (on_until: a tag never climbs back on by itself); one in a chain waits.
When a chain of links with no receiver off, seen by FROZEN_MIN_RX receivers or
more, spans MOVED_M and no two of its stops moved from each other, the tag is
lying somewhere: the run ends, and of the stops waiting only those known to be
taken with it on still go in (riding, what a clean whose tag came off keeps too:
robot_beacon._known); the rest are left out (_fell).
The tag counts as on (2026-12-15, the owner: "Why do you keep thinking you dropped the beacon"; his clean of 31
readings kept 7, the others "not proven"): at a run's end, however it ends, every stop still waiting goes in, one in a
chain and one too few receivers heard to compare among them (rest), as a clean's readings all count (robot_beacon
_tag_words). Nobody is asked whether the tag is on. Only a tag shown to lie still leaves stops out, so a stop waits in
memory until the run ends or a later one settles it.
Every margin is noise-aware (the constants' comment): each receiver's readings
at a stop keep their median and standard error, a receiver heard fewer than
N_MIN times sits that stop out, and a fall's span grows with the noise. At a normal end the run first drives back to spots it already stood on to
look for a tag lost before the last ones (vacuum_run), and those readings never go in. Runs from before 2026-12-16 may
still have stops held for the owner's answer to "Is the tag still on the robot?" (held, never in calibration, Find
mistakes or a choice applied): the card offers to add them (vacuum_run.async_confirm), and none are held any more.

Repeat visits (2026-11-27, redone after review): each run owns its points,
always. A stop within REPEAT_M of another run's visit, in the same room on the
same floor of the same imported map, still goes in as a point of its own run;
the visits at that spot share a group id on each point ("robot_spot") and split
the weight, each its run's weight over how many visits the spot has, so the spot
weighs what one point did. Adding or undoing a run writes the new weights of the
other visits in its groups and nothing else of theirs (a share may go down to
SHARE_MIN, below calibration's usual 0.1, so a spot always adds up). Undo takes
out exactly the points labelled "[robot] <run id> ", so it stays exact after any
calibration-only restore: every point names its one owner.

Calibration's labels are the one truth about which points are a run's (third
review, 2026-11-27); a record's point ids are a cache. A run marked undone whose
points a restore brought back is a run again (sync_undone): listed with its
Undo, weighed, applied. A choice applied never brings back a point the owner
deleted by hand ("owner_removed" on its stop), only one a restore explains (a
point of the run at that stop's spot), and never adds afresh the stops of a run
recorded before the tag watch (legacy): those points stay as they are.
"""

from __future__ import annotations

import itertools
import math
import os
import statistics
from collections.abc import Awaitable, Callable
from typing import Any

from .calibration_store import ROBOT_LABEL, ROBOT_SHARE_MIN, is_robot_point
from .subzones import room_at

LEVELS = ("off", "light", "medium", "heavy")
LIGHT_W, MEDIUM_W, HEAVY_W = 0.25, 0.5, 1.0     # a new point's weight; an owner's own point weighs 1.0
LEVEL_W = {"light": LIGHT_W, "medium": MEDIUM_W, "heavy": HEAVY_W}
GAP_M = 1.0                  # a point from any source this near: the spot is covered
ROBOT_GAP_M = 0.5            # Heavy: a robot point this near, and that spot has one
THIN_ROOM = 3                # Light: a room with fewer points than this (any source) is thin
OFF_M = 1.0                  # PadSpan placed the tag more than this from where it was (or on another floor): off there
_FROM_USE = {"full": "heavy", "fill": "medium", "none": "off"}   # robot.use, the room runs' choice before the slider
# A robovac's Undo refused for want of calibration's backup (async_take_out's backup): the same words as any press
# that removes points refused so (ws_calibration), so the panel shows the same translation.
UNDO_NO_BACKUP = "The safety backup couldn't be made, so no calibration point was removed."
STOP_SAMPLES_KEPT = 40       # per receiver, in a run's record of a stop
FROZEN_DB = 2.0              # a receiver's median moving less than this between two stops stayed put
MOVED_M = 2.0                # a chain of unchanged stops this long: the tag has come off the robot
FROZEN_MIN_RX = 3            # receivers that heard both stops; with two, "unchanged" or "moved" only when both agree
CONFIRM = 2                  # later stops, from different chains, whose readings moved, before a stop goes in
# One receiver in five may be off and the readings still count as unchanged. Not one in four: with the tag on
# the robot, two stops 1.5 m apart on the line between two pairs of corner receivers matched on three of four
# and chained into a false "come off" (the test house, 2026-11-27). "Moved" needs two more than that allowance.
OUTLIER_PER = 5
# Two confirmers of a stop must be this far apart from each other, on two receivers more than the allowance: after
# the tag falls every reading is the lying tag, and two of those differ by FROZEN_DB on two receivers from noise
# alone often enough to let one in (third review; a seeded Monte Carlo, 2.5 dB shadow, sigma 0.75 dB on four
# receivers: 3 runs in 200 with plain "moved", none with this).
CLEAR_DB = 2 * FROZEN_DB
MOVED_DB = FROZEN_DB         # a receiver moved: more than this, and more than MOVED_SE of the pair's standard error
# Noise-aware (2026-11-27, the coordinator: per-advert noise of ~5 dB over ~20 adverts leaves a 20 s median ~1.4 dB of its
# own): each receiver at each stop keeps its median and its standard error, SE = 1.253 * sigma / sqrt(n), sigma from the
# median absolute deviation (1.4826 * MAD, never under SIGMA_MIN: RSSI comes in whole dB). For two stops, per receiver,
# SEc = sqrt(SE1^2 + SE2^2): "within" |d| < FROZEN_DB or |d| <= WITHIN_SE * SEc; "moved" |d| > max(MOVED_DB, MOVED_SE *
# SEc); "clearly apart" |d| > max(CLEAR_DB, CLEAR_SE * SEc). A receiver with fewer than N_MIN samples at a stop sits out.
WITHIN_SE, MOVED_SE, CLEAR_SE = 2.0, 3.0, 4.0
# A chain ends a run (the tag came off) when two of its stops, unchanged directly, stand MOVED_M apart, times how
# far noise widens "within" past FROZEN_DB for them: with readings of ~5 dB per advert and ~15 adverts, a tag still
# on the robot moves less than the noise over 2 m, and 2 m alone ended two runs in three (a seeded Monte Carlo,
# 2026-11-27); clean readings keep the 2 m.
SIGMA_MIN = 1.0
N_MIN = 8
REPEAT_M = 0.5               # a stop this near another run's visit: the same spot, the weight split
# A clean's stop joins a spot only up to this many visits (2026-12-15): the match takes the KNN_K (3) nearest points, so
# more copies of one spot crowd out its neighbours. On the owner's own readings 1 to 3 placed the tag alike, 5 worse.
SPOT_VISITS = 3
SHARE_MIN = ROBOT_SHARE_MIN  # the least a visit's share of its spot weighs (calibration_store keeps it for robot_spot points)
UNCHANGED, MOVED, UNSURE = "unchanged", "moved", "unsure"


def level_picked(vs) -> str | None:
    """The level the owner set on the slider itself, or None: never set. The Beacon program adds by this alone."""
    lv = ((vs.data.get("robot") or {}).get("level")) if vs is not None else None
    return lv if lv in LEVELS else None


def level_of(vs) -> str | None:
    """The room runs' level: the slider's, else the choice made before it (robot.use: full Heavy, fill Medium, none
    Off), else None: Start waits for a pick."""
    lv = level_picked(vs)
    if lv is not None:
        return lv
    return _FROM_USE.get(((vs.data.get("robot") or {}).get("use")) if vs is not None else None)


def run_level(run: dict) -> str | None:
    """A run's own level: the one it was made with, or Apply gave it; a run from before the slider by its choice."""
    lv = run.get("level")
    return lv if lv in LEVELS else _FROM_USE.get(run.get("use"))


def _xy(p: dict) -> tuple[float, float] | None:
    x, y = p.get("x_m"), p.get("y_m")
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
        return None
    return (float(x), float(y)) if math.isfinite(x) and math.isfinite(y) else None


def place_weight(level: str | None, stop: dict, points: list[dict], rooms: dict | None = None,
                 off_m: float | None = None, innermost: bool = False) -> float | None:
    """The weight a NEW point at this spot goes in with, by the slider, or None: nothing goes in (the module
    docstring). stop: where the robot stood ("x_m", "y_m", "floor_id", "room"); points: calibration's now, every
    source; off_m: how far PadSpan placed the tag from there while it was read (math.inf: another floor; None: not
    known, never "off"); innermost: a point's room by positioning_innermost_room (subzones.room_at). Only ever whether
    one is added: no point already there is read for anything but where it is."""
    w = LEVEL_W.get(level or "")
    at = _xy(stop)
    if w is None or at is None:
        return None
    fl, room = str(stop.get("floor_id") or ""), str(stop.get("room") or "")
    near = robot_near = math.inf
    in_room = 0
    for p in points or ():
        pf = str(p.get("floor_id") or "") if isinstance(p, dict) else None
        if pf is None or (pf and pf != fl):             # a point with no floor counts on every floor: fewer added
            continue
        xy = _xy(p)
        if xy is None:
            continue
        d = math.dist(at, xy)
        near = min(near, d)
        if is_robot_point(p.get("label")):
            robot_near = min(robot_near, d)
        pr = str(p.get("room") or "") or room_at(rooms or {}, fl, xy[0], xy[1], innermost)
        if room and pr == room:
            in_room += 1
    gap = near > GAP_M
    off = off_m is not None and off_m > OFF_M
    if level == "light":
        return w if gap and (in_room < THIN_ROOM or off) else None
    if level == "medium":
        return w if gap or off else None
    return w if robot_near > ROBOT_GAP_M or off else None        # heavy: a gap is far from every robot point too


def label_of(run_id: str, room: str, tag_z_m: float) -> str:
    return f"{ROBOT_LABEL} {run_id} {room} (tag {tag_z_m:g} m above the floor)"


def stop_record(x_m: float, y_m: float, floor_id: str, room: str, ts_start: str, ts_end: str,
                readings: list[dict], heading: float | None = None, map_id: str = "") -> dict:
    """heading: the robot's angle where its position carries one (Valetudo's robot_position
    metaData.angle, degrees in the robot's own map), kept as data only (2026-11-27); map_id:
    the imported map the stop was made on, so a repeat visit is only ever on the same one."""
    return {"x_m": round(x_m, 3), "y_m": round(y_m, 3), "floor_id": floor_id, "room": room,
            "ts_start": ts_start, "ts_end": ts_end, "point_id": None, "weight": None,
            "heading": round(float(heading), 1) if isinstance(heading, (int, float)) and math.isfinite(heading) else None,
            "map_id": str(map_id or ""),
            "readings": [{"source": r["source"], "rssi_samples": [round(v, 1) for v in r["rssi_samples"][-STOP_SAMPLES_KEPT:]],
                          **_spread(r["rssi_samples"])} for r in readings]}


def _spread(samples: list[float]) -> dict:
    """A receiver's samples at one stop: their median, its standard error and how many (numbers only)."""
    vals = [float(v) for v in samples or []]
    if not vals:
        return {"median": None, "se": None, "n": 0}
    m = statistics.median(vals)
    sigma = max(SIGMA_MIN, 1.4826 * statistics.median(abs(v - m) for v in vals))
    return {"median": round(m, 2), "se": round(1.253 * sigma / math.sqrt(len(vals)), 3), "n": len(vals)}


# ── the tag watch (the module docstring) ────────────────────────────────────

def _stats(stop: dict) -> dict[str, tuple[float, float]]:
    """Each receiver that takes part in comparisons at this stop (N_MIN samples or more): (median, standard
    error). A record without them (an earlier version's) has them worked out from its samples."""
    out: dict[str, tuple[float, float]] = {}
    for r in stop.get("readings") or []:
        if not r.get("source"):
            continue
        if r.get("median") is not None and r.get("se") is not None and r.get("n"):
            m, se, n = float(r["median"]), float(r["se"]), int(r["n"])
        else:
            sp = _spread(r.get("rssi_samples") or [])
            if not sp["n"]:
                continue
            m, se, n = sp["median"], sp["se"], sp["n"]
        if n >= N_MIN:
            out[str(r["source"])] = (m, se)
    return out


def _heard(stop: dict) -> set[str]:
    """Every receiver that heard the tag at this stop at all, however few times."""
    return {str(r["source"]) for r in stop.get("readings") or []
            if r.get("source") and (r.get("n") or r.get("rssi_samples"))}


def _widened(a: dict, b: dict) -> float:
    """How far noise widens "within" past FROZEN_DB for two stops (1: not at all), by their noisiest receiver's
    combined standard error (the typical one let 3 to 4 riding runs in 100 end as a fall)."""
    pairs = _pairs(a, b)
    if not pairs:
        return 1.0
    return max(1.0, WITHIN_SE * max(sec for _d, sec in pairs) / FROZEN_DB)


def few_samples(stop: dict) -> int:
    """How many of a stop's receivers sit out its comparisons for having fewer than N_MIN samples."""
    return sum(1 for r in stop.get("readings") or [] if r.get("source") and int(r.get("n") or len(r.get("rssi_samples") or [])) < N_MIN)


def _pairs(a: dict, b: dict) -> list[tuple[float, float]] | None:
    """(|difference|, combined standard error) for each receiver both stops can compare, or None when they
    cannot be compared: fewer than two such receivers, or fewer than are missing. A receiver one stop compares on
    is missing only when the other did not hear it at all (2026-12-14: one the other heard too few times to compare
    on is a short stop, not another place; counting it left a 13 s still, with 3 to 6 receivers heard N_MIN times,
    against a 90 s pause's 10 to 12 out of 42 of 54 comparisons on the owner's clean)."""
    ma, mb = _stats(a), _stats(b)
    both = ma.keys() & mb.keys()
    missing = len(ma.keys() - mb.keys() - _heard(b)) + len(mb.keys() - ma.keys() - _heard(a))
    if len(both) < 2 or len(both) < missing:
        return None
    return [(abs(ma[s][0] - mb[s][0]), math.hypot(ma[s][1], mb[s][1])) for s in sorted(both)]


def compare(a: dict, b: dict) -> tuple[str | None, int, int]:
    """(answer, receivers both heard, how many of them moved FROZEN_DB or more). The answer: UNCHANGED,
    MOVED, UNSURE (comparable, but only one receiver beyond the allowance moved), or None (not comparable:
    fewer than two receivers heard both, or they are under half of those that heard either; a lying tag at
    the edge of a receiver's range comes and goes, so a receiver heard at one stop only is left out). With
    FROZEN_MIN_RX or more, one receiver in each OUTLIER_PER may be off for UNCHANGED, and MOVED needs two
    more than that off. With two, both stayed (UNCHANGED, suspect) or both moved (MOVED).

    UNCHANGED is said only on receivers that could have shown a change (2026-12-14, the owner's tag, which "has
    never fallen off", was called fallen off): a receiver whose readings are too noisy to have shown FROZEN_DB
    (WITHIN_SE x their combined standard error at FROZEN_DB or more) and that did not move is blind, no sign either
    way. Before, noise widened "within", so two 13 s stills 9 m apart, one receiver 4 dB and another 3 dB apart,
    read as a tag lying still. UNCHANGED needs FROZEN_MIN_RX receivers that could tell (with two, both)."""
    pairs = _pairs(a, b)
    if pairs is None:
        return None, len(_stats(a).keys() & _stats(b).keys()), 0
    n = len(pairs)
    # Not "within": FROZEN_DB or more and past the noise (exactly 2.0 dB, common with whole-dB samples, is off: counted
    # within, it made riding runs with three receivers end "come off" eight times as often; fourth review).
    off = sum(1 for d, sec in pairs if d >= FROZEN_DB and d > WITHIN_SE * sec)
    moved = sum(1 for d, sec in pairs if d > max(MOVED_DB, MOVED_SE * sec))
    told = sum(1 for d, sec in pairs if WITHIN_SE * sec < FROZEN_DB or (d >= FROZEN_DB and d > WITHIN_SE * sec))
    if n < FROZEN_MIN_RX:
        return (MOVED if moved == n else UNCHANGED if off == 0 and told == n else UNSURE), n, off
    allow = told // OUTLIER_PER
    if off <= allow:
        return (UNCHANGED if told >= FROZEN_MIN_RX else UNSURE), n, off
    return (MOVED if moved > n // OUTLIER_PER + 1 else UNSURE), n, off


# The fell-off check at the dock after a clean (robot_beacon._dock_check) against the dock's own nightly reading: the
# owner's tag, on the robot every time, read up to 8 dB off its 03:00 reading at the dock in the day (people, the
# station; 17 cleans to 2026-12-14), and "apart" called one of them fallen off. A tag left lying elsewhere loses far
# more at the receivers by the dock: a fall only when DROP_RX of them lost DROP_DB or more, past the noise.
DROP_DB = 12.0
DROP_RX = 2


def dropped(ref: dict, after: dict) -> bool:
    """The tag's readings at the dock after a clean far off its nightly reading there (DROP_RX receivers DROP_DB
    or more apart, each past CLEAR_SE of their combined standard error)."""
    pairs = _pairs(ref, after)
    return pairs is not None and sum(1 for d, sec in pairs if d >= DROP_DB and d > CLEAR_SE * sec) >= DROP_RX


def apart(a: dict, b: dict) -> bool:
    """Are two stops' readings clearly apart, as two confirmers of a third must be: comparable as compare() has
    it, and two receivers more than its allowance off by CLEAR_DB or more (with two receivers, both)."""
    pairs = _pairs(a, b)
    if pairs is None:
        return False
    far = sum(1 for d, sec in pairs if d > max(CLEAR_DB, CLEAR_SE * sec))
    return far == len(pairs) if len(pairs) < FROZEN_MIN_RX else far > len(pairs) // OUTLIER_PER + 1


class TagWatch:
    """Whether the tag still rides on the robot, stop by stop (the module docstring; the second review,
    2026-11-27: "cannot tell" had counted as "moved", one shadowed receiver could confirm twice, and the
    last stops of a run went in on one comparison or none)."""

    def __init__(self) -> None:
        self.pending: list[tuple[int, dict]] = []    # (serial, stop), in memory only, none in calibration
        self._probes: list[tuple[int, dict]] = []    # confirmation readings: compared, never in
        self._stops: dict[int, dict] = {}            # serial -> its readings, probes included
        self._answer: dict[tuple[int, int], tuple] = {}        # (older, newer) -> compare()
        self._clear: dict[tuple[int, int], bool] = {}          # (older, newer) -> apart()
        self._strong: dict[int, set[int]] = {}       # links that can end a run: every receiver within FROZEN_DB
        self._linked: set[int] = set()               # in a chain: waits for the run's end
        self._confirm: dict[int, set[int]] = {}      # serial -> later serials whose readings moved from it
        self._tried: set[int] = set()                # compared with something
        self._seen: set[int] = set()                 # compared, and enough receivers heard both to tell
        self._place: dict[int, tuple[float, float]] = {}
        self._ok: set[int] = set()                   # confirmed: two later readings moved from it, apart from each other
        self._vouched = 0                            # every stop up to this serial taken with the tag on (vouch)
        self._n = 0

    def _new(self, stop: dict) -> int:
        self._n += 1
        k = self._n
        self._stops[k], self._strong[k], self._confirm[k] = stop, set(), set()
        self._place[k] = (float(stop["x_m"]), float(stop["y_m"]))
        return k

    def _cmp(self, a: int, b: int) -> str | None:
        return self._full(a, b)[0]

    def _full(self, a: int, b: int) -> tuple[str | None, int, int]:
        key = (min(a, b), max(a, b))
        if key not in self._answer:
            self._answer[key] = compare(self._stops[key[0]], self._stops[key[1]])
        return self._answer[key]

    def _far(self, a: int, b: int) -> bool:
        """Two stops far enough apart that readings of a tag riding the robot would have changed between them."""
        return math.dist(self._place[a], self._place[b]) >= MOVED_M * _widened(self._stops[a], self._stops[b])

    def _meet(self, k: int, stop: dict, others: list[tuple[int, dict]]) -> None:
        for j, p in others:
            answer, n, off = self._full(j, k)
            self._tried.update((j, k))
            if answer is not None:
                self._seen.update((j, k))
            # Unchanged readings at two spots close together are what a tag riding the robot gives too: no link
            # (2026-12-14: a still beside a pause chained it and left it out for good). Only far apart is it a sign.
            if answer == UNCHANGED and self._far(j, k):
                self._linked.update((j, k))
                # Only a link with no receiver off can end a run (third review: with five receivers the one in
                # five allowed off chained a tag still on the robot into a false "come off").
                if n >= FROZEN_MIN_RX and off == 0:
                    self._strong[j].add(k)
                    self._strong[k].add(j)
            elif answer == MOVED:
                # CONFIRM is 2: j is confirmed once a second reading moved from it clearly apart from an earlier one.
                if j not in self._ok and any(self._apart(c, k) for c in self._confirm[j]):
                    self._ok.add(j)
                self._confirm[j].add(k)

    def _came_off(self, k: int) -> bool:
        """The stops linked to k, chain by chain, span MOVED_M or more, no two of them moved from each other (a
        chain whose ends contradict it is not a tag lying still), and every two MOVED_M apart are unchanged directly."""
        alive = {j for j, _s in self.pending} | {j for j, _s in self._probes}
        chain, todo = {k}, [k]
        while todo:
            for j in self._strong[todo.pop()]:
                if j in alive and j not in chain:
                    chain.add(j)
                    todo.append(j)
        far = [(a, b) for a, b in itertools.combinations(sorted(chain), 2) if self._far(a, b)]
        if not far or any(self._cmp(a, b) == MOVED for a, b in itertools.combinations(sorted(chain), 2)):
            return False
        # And every two of them MOVED_M apart unchanged directly, every receiver within (noise-aware "within" links
        # noisy stops of a tag still on the robot more easily; a chain alone must not end its run).
        return all(self._full(a, b)[0] == UNCHANGED and self._full(a, b)[2] == 0 for a, b in far)

    def _apart(self, a: int, b: int) -> bool:
        key = (min(a, b), max(a, b))
        if key not in self._clear:
            self._clear[key] = apart(self._stops[key[0]], self._stops[key[1]])
        return self._clear[key]

    def _confirmed(self, j: int) -> bool:
        """CONFIRM later readings moved from j, and clearly apart from each other, pairwise (third review: two
        confirmers only "unsure" about each other, not comparable, or apart by noise alone, are not two pieces of
        evidence: both may be the lying tag). Kept as they come (_meet), so a long clean stays cheap."""
        return j in self._ok

    def on_until(self) -> int:
        """The newest stop taken with the tag on the robot: confirmed and in no chain, or vouched for. A tag can fall
        off but never climb back on by itself (2026-12-14, the owner: his tag "has never fallen off"): every stop
        before it, probes and stills included, was taken with the tag on too. 0: none yet."""
        return max([self._vouched, *(j for j in self._ok if j not in self._linked)])

    def vouch(self, upto: int | None = None) -> None:
        """The tag shown on the robot when the stop of serial `upto` had been made (None: now), by the caller's own
        evidence (LiveWatch.rode): every stop up to it was taken with it on."""
        self._vouched = max(self._vouched, self._n if upto is None else min(int(upto), self._n))

    def serial(self) -> int:
        """How many stops and probes so far (a stop's place in the run's order)."""
        return self._n

    def riding(self) -> list[dict]:
        """Every stop and probe known to be taken with the tag on (on_until), in no chain, oldest first: what still
        counts of a clean or a run whose tag came off."""
        on = self.on_until()
        return [self._stops[j] for j in sorted(self._stops) if j <= on and j not in self._linked]

    def _decide(self) -> list[dict]:
        """The stops waiting that are settled now: confirmed, or taken before one that was (on_until). One in a chain
        waits for the run's end (rest), or for a fall (_fell)."""
        good: list[dict] = []
        on = self.on_until()
        for j, s in list(self.pending):
            if j not in self._linked and (self._confirmed(j) or j <= on):
                good.append(s)
                self.pending = [(i, x) for i, x in self.pending if i != j]
        return good

    def _fell(self) -> tuple[list[dict], list[dict], bool]:
        """The tag came off: of the stops waiting, the ones known to be taken with it on still go in (riding, as a clean
        keeps them: robot_beacon._known), the rest are left out. (good, left_out, True)."""
        on = {id(s) for s in self.riding()}
        good = [s for _j, s in self.pending if id(s) in on]
        out = [s for _j, s in self.pending if id(s) not in on]
        self.pending = []
        return good, out, True

    def add(self, stop: dict) -> tuple[list[dict], list[dict], bool]:
        """The stop just made: (good, left_out, came_off)."""
        k = self._new(stop)
        self._meet(k, stop, self.pending)
        self.pending.append((k, stop))
        if self._came_off(k):
            return self._fell()
        return self._decide(), [], False

    def probe(self, stop: dict) -> tuple[list[dict], list[dict], bool]:
        """Readings from a confirmation spot (vacuum_run): compared with the stops waiting, and with the
        probes before (two probes that stayed put are one chain), never let in. (good, left_out, came_off)."""
        k = self._new(stop)
        self._meet(k, stop, self.pending)
        self._meet(k, stop, self._probes)
        self._probes.append((k, stop))
        if self._came_off(k):
            return self._fell()
        return self._decide(), [], False

    def waiting(self) -> list[dict]:
        """The stops still waiting that a confirmation drive could settle (not in a chain)."""
        return [s for j, s in self.pending if j not in self._linked]

    def rest(self) -> list[dict]:
        """The run is over, any way, and the tag was never shown to have come off: every stop still waiting goes in, in
        a chain or not, and one too few receivers heard to compare too (the tag counts as on: the module docstring)."""
        good = [s for _j, s in self.pending]
        self.pending = []
        return good


LIVE_WINDOW_S = 20.0         # the live check's window while the robot cleans
# Far windows in a row that stayed put: the tag came off. Two (40 s) told the owner's phone his tag fell off when it
# never had (2026-12-14, "it has never fallen off"): six, about two minutes of the robot cleaning well away from where
# the readings stood still, each measured on receivers that could have shown a change (compare).
LIVE_FROZEN = 6
LIVE_MOVED = 2               # windows in a row that moved with the robot: the tag rides it
LIVE_ROOM_M = 1.0            # "into another room" counts from this far


class LiveWatch:
    """The tag's readings against the robot's movement through a whole clean (the owner, 2026-12-11: "Have an
    emergency sensing routing to detect if the beacon has fallen off"). TagWatch compares stops, and a clean makes
    about one pause: there is seldom a second stop to compare with. This compares windows of LIVE_WINDOW_S while the
    robot cleans, each where the robot was then (its stop record: vacuum_use.stop_record) and each receiver's
    samples then, with TagWatch's own noise-aware compare().

    The anchor is the first window since the readings last moved with the robot. A window counts only once the robot
    is MOVED_M from the anchor (widened by the noise, as TagWatch's chains are) or in another room LIVE_ROOM_M away:
    then "unchanged" with every receiver within, on FROZEN_MIN_RX receivers or more (a link that could end a run in
    TagWatch), counts frozen, and LIVE_FROZEN in a row say "off"; "moved" moves the anchor there, and LIVE_MOVED in a
    row say "on" (a "tag off" alarm proven wrong, or the tag put back). Anything else starts again from that window.
    Pure: no clock, no Home Assistant.

    rode (2026-12-14): LIVE_MOVED windows in a row clearly apart from their anchors (apart(), not only "moved") show
    the tag rode the robot through the window between them (rode_upto: that window's "serial", which the caller puts on
    each window); the caller vouches up to it (TagWatch.vouch: a tag never climbs back on by itself) and sets rode back
    to False."""

    def __init__(self) -> None:
        self.anchor: dict | None = None
        self.frozen = 0
        self.moved = 0
        self.clear = 0
        self.rode = False
        self.rode_upto: int | None = None

    def step(self, win: dict) -> str | None:
        """One window: "off", "on" or None."""
        if not _stats(win):
            return None                                   # too few samples to say anything
        a = self.anchor
        if a is None:
            self.anchor = win
            return None
        d = math.dist((float(a["x_m"]), float(a["y_m"])), (float(win["x_m"]), float(win["y_m"])))
        other_room = bool(a.get("room") and win.get("room") and a["room"] != win["room"])
        if not (d >= MOVED_M * _widened(a, win) or (other_room and d >= LIVE_ROOM_M)):
            return None
        answer, n, off = compare(a, win)
        if answer == UNCHANGED and n >= FROZEN_MIN_RX and off == 0:
            self.frozen, self.moved, self.clear = self.frozen + 1, 0, 0
            return "off" if self.frozen >= LIVE_FROZEN else None
        if answer == MOVED:
            self.clear = self.clear + 1 if apart(a, win) else 0
            if self.clear >= LIVE_MOVED and a.get("serial") is not None:
                self.rode, self.rode_upto = True, int(a["serial"])
            self.anchor, self.frozen, self.moved = win, 0, self.moved + 1
            return "on" if self.moved >= LIVE_MOVED else None
        self.anchor, self.frozen, self.moved, self.clear = win, 0, 0, 0
        return None


def confirm_spots(waiting: list[dict], visited: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    """Up to CONFIRM spots this run already stood on to settle the stops still waiting: (stop record, the
    robot's own position there). Each at least MOVED_M from every stop waiting; heard by the most receivers
    first; a second one only where its readings are clearly apart from the first's (apart()), so the two can
    confirm a stop together. Nothing
    waiting: none (the robot is not sent anywhere for nothing)."""
    if not waiting:
        return []
    far = [v for v in visited
           if all(math.hypot(v[0]["x_m"] - w["x_m"], v[0]["y_m"] - w["y_m"]) >= MOVED_M for w in waiting)]
    far.sort(key=lambda v: -len(_stats(v[0])))
    picked: list[tuple[dict, dict]] = []
    for v in far:
        if len(picked) >= CONFIRM:
            break
        if picked and not apart(picked[0][0], v[0]):
            continue
        picked.append(v)
    return picked


# ── points ──────────────────────────────────────────────────────────────────

def stop_point(run_id: str, stop: dict, weight: float, tag: str, tag_z_m: float, dwell_s: float) -> dict:
    """A stop as calibration_store.async_add_point takes it."""
    return {"map_id": "", "x_frac": 0.5, "y_frac": 0.5, "x_m": stop["x_m"], "y_m": stop["y_m"],
            "floor_id": stop.get("floor_id") or "", "room": stop.get("room") or "",
            "label": label_of(run_id, stop.get("room") or "", tag_z_m), "device_id": tag,
            "collected_at": stop.get("ts_end") or stop.get("ts_start"), "duration_s": round(dwell_s),
            "weight": weight, "device_height_m": tag_z_m,
            "scanner_readings": [dict(r) for r in stop.get("readings") or []]}


def owner_of(point: dict) -> str:
    """The run a robot point belongs to, from its label "[robot] <run id> ..." ("": none)."""
    parts = str(point.get("label") or "").split(" ")
    return parts[1] if len(parts) > 2 and parts[0] == ROBOT_LABEL else ""


def labelled(points: list[dict], run_id: str) -> list[dict]:
    """A run's points: exactly the calibration points labelled "[robot] <run id> " (third review, 2026-11-27:
    calibration's labels are the one truth about which points are whose; a record's point ids are a cache)."""
    prefix = f"{ROBOT_LABEL} {run_id} "
    return [p for p in points or [] if str(p.get("label") or "").startswith(prefix)]


def sync_undone(runs: list[dict], points: list[dict]) -> bool:
    """A run marked undone whose points are back in calibration (a backup restored after its Undo) is a run
    again: undoable, weighed and applied like any other. Whether any changed."""
    owners = {owner_of(p) for p in points or []}
    changed = False
    for r in runs or []:
        if r.get("undone") and str(r.get("id")) in owners:
            r["undone"] = False
            r.pop("undone_at", None)
            changed = True
    return changed


def legacy(run: dict) -> bool:
    """Stops recorded by a released version, before the tag watch (none has a "map_id"): never added fresh;
    their points stay while they are there, and Undo takes them out."""
    return any("map_id" not in s for s in run.get("stops") or [])


def _at(item: dict) -> tuple:
    return (round(float(item.get("x_m") or 0.0), 3), round(float(item.get("y_m") or 0.0), 3), str(item.get("floor_id") or ""))


def _standing(s: dict, by_id: dict[str, dict], mine: set[str], at: set[tuple]) -> str:
    """Where a stop of a run stands, for a choice applied: "skip" (its point relabelled by the owner: the owner's
    now, left alone), "now" (its point is in calibration as the run's), "free" (to go in by the choice: never in,
    taken out by an earlier choice, or a restore brought a point of the run back at its spot), or "by_hand" (its
    point is gone and no restore explains it: the owner deleted it, and it never comes back)."""
    pid = s.get("point_id")
    if s.get("held"):
        return "skip"                                     # held by an earlier version until the owner adds it: never by a choice
    if pid and pid in by_id and pid not in mine:
        return "skip"
    if pid and pid in mine:
        return "now"
    if _at(s) in at:
        return "free"
    if s.get("owner_removed") or pid:
        return "by_hand"
    return "free"


def _live(runs: list[dict], skip: dict | None = None) -> set[str]:
    return {str(r.get("id")) for r in runs or [] if not r.get("undone") and r is not skip}


def spot_of(points: list[dict], runs: list[dict], run: dict, stop: dict) -> str | None:
    """The spot group of another run's visit this stop is a repeat of: the nearest whose visits' middle is
    within REPEAT_M, all in the same room on the same floor of the same imported map, none this run's."""
    if not stop.get("map_id"):
        return None
    live = _live(runs)
    groups: dict[str, list[dict]] = {}
    for p in points:
        g = str(p.get("robot_spot") or "")
        if g and owner_of(p) in live and g.rsplit("#", 1)[0] == stop["map_id"]:
            groups.setdefault(g, []).append(p)
    best = None
    for g, ps in groups.items():
        if any(owner_of(p) == str(run.get("id")) or p.get("floor_id") != stop.get("floor_id")
               or p.get("room") != stop.get("room") for p in ps):
            continue
        d = math.hypot(statistics.fmean(float(p["x_m"]) for p in ps) - stop["x_m"],
                       statistics.fmean(float(p["y_m"]) for p in ps) - stop["y_m"])
        if d <= REPEAT_M and (best is None or d < best[0]):
            best = (d, g)
    return best[1] if best else None


def decide_stop(level: str | None, stop: dict, points: list[dict], rooms: dict | None, runs: list[dict], run: dict,
                off_m: float | None = None, innermost: bool = False) -> float | None:
    """The weight one stop goes into calibration with, by the slider (the module docstring), or None: kept in the
    record only. A spot another live owner's visit has (spot_of): Heavy and Medium join it at the level's weight
    (async_add_stop then shares it), a clean only up to SPOT_VISITS, Light and Off add nothing there. Anywhere else place_weight decides. runs: the
    room runs and the Beacon program's cleans that own points (robot_beacon.clean_owners), so a run and a clean
    visiting one spot are one group."""
    w = LEVEL_W.get(level or "")
    if w is None or _xy(stop) is None:
        return None
    spot = spot_of(points, runs, run, stop)
    if spot is not None:
        if run.get("beacon") and sum(1 for p in points if p.get("robot_spot") == spot) >= SPOT_VISITS:
            return None
        return w if level in ("medium", "heavy") else None
    return place_weight(level, stop, points, rooms, off_m, innermost)


def shares(points: list[dict], runs: list[dict], spots: set[str], skip: dict | None = None) -> dict[str, float]:
    """Each point of these spot groups whose label names a live run, at its share: its run's weight
    ("robot_weight") over how many such visits the spot has."""
    live = _live(runs, skip)
    by: dict[str, list[dict]] = {}
    for p in points:
        if p.get("robot_spot") in spots and owner_of(p) in live:
            by.setdefault(p["robot_spot"], []).append(p)
    return {str(p.get("id")): float(p.get("robot_weight") or p.get("weight") or 1.0) / len(ps)
            for ps in by.values() for p in ps}


async def _reweigh(cal, runs: list[dict], spots: set[str], skip: dict | None = None) -> None:
    """The visits left at these spots weigh again: a weight write, on points whose label names a live run."""
    spots = {s for s in spots if s}
    if not spots:
        return
    points = cal.list_points()
    have = {str(p.get("id")): float(p.get("weight") or 1.0) for p in points}
    # A visit's share may go far below calibration's 0.1 floor (third review: eleven full visits made a spot weigh
    # 1.1): calibration keeps SHARE_MIN for a point in a spot group, so a spot always adds up to its run's weight.
    want = {k: max(SHARE_MIN, min(10.0, v)) for k, v in shares(points, runs, spots, skip).items()}
    changed = {k: v for k, v in want.items() if abs(have.get(k, -1.0) - v) > 1e-9}
    if changed:
        await cal.async_set_weights(changed)


async def async_add_stop(cal, runs: list[dict], run: dict, stop: dict, weight: float, tag_z_m: float,
                         dwell_s: float) -> bool:
    """One stop into calibration as a point of its own run. At a spot another run already stood on it joins
    that spot's group (True), and every visit there weighs its run's weight over how many visits it has."""
    points = cal.list_points()
    spot = spot_of(points, runs, run, stop)
    joined = spot is not None
    if spot is None and stop.get("map_id"):
        spot = f"{stop['map_id']}#{os.urandom(4).hex()}"
    n = 1 + (len(shares(points, runs, {spot})) if joined else 0)
    point = stop_point(str(run.get("id")), stop, weight / n, str(run.get("tag") or ""), tag_z_m, dwell_s)
    if spot:
        point["robot_spot"], point["robot_weight"] = spot, weight
    saved = await cal.async_add_point(point)
    stop["point_id"], stop["weight"], stop["spot"] = saved["id"], weight, spot
    run.setdefault("points", []).append(saved["id"])
    if joined:
        await _reweigh(cal, runs, {spot})
    return joined


def _taken(points: list[dict], run: dict, only: set[str] | None) -> set[str]:
    """The ids async_take_out takes out of these points: the run's own by label, of only's alone when given."""
    prefix = f"{ROBOT_LABEL} {run.get('id')} "
    return {str(p.get("id")) for p in points if str(p.get("label") or "").startswith(prefix)
            and (only is None or str(p.get("id")) in only)}


async def async_take_out(cal, runs: list[dict], run: dict, only: set[str] | None = None, *,
                         backup: Callable[[], Awaitable[Any]]) -> int:
    """Undo one run: exactly the points labelled as its own, "[robot] <run id> " (its listed ids among them;
    one the owner has relabelled is the owner's now), whatever ids its record lists: a calibration-only
    restore brings points back under ids no record lists, and every point names its one owner. The other
    visits at those spots then weigh again without it. only: these points of its alone, the run staying one. How many
    points were taken out.
    backup(): the caller's backup of calibration, made here first when there is a point to take out, and only then (no
    point of its: nothing changes, so nothing to back up). It raises to refuse, and nothing is taken out."""
    if not _taken(cal.list_points(), run, only):
        return 0
    await backup()
    points = cal.list_points()                          # read again after the backup's wait: the points as they are now
    taken = _taken(points, run, only)
    spots = {p.get("robot_spot") for p in points if str(p.get("id")) in taken and p.get("robot_spot")}
    removed = await cal.async_delete_points(taken) if taken else 0
    await _reweigh(cal, runs, spots, skip=run if only is None else None)       # the stops keep their ids: a restore can bring them back
    return removed


def averaged(runs: list[dict], run: dict) -> int:
    """How many of the run's stops in calibration are at a spot another live run's visit shares."""
    others = {s.get("spot") for r in runs or [] if r is not run and not r.get("undone")
              for s in r.get("stops") or [] if s.get("point_id") and s.get("spot")}
    return sum(1 for s in run.get("stops") or [] if s.get("point_id") and s.get("spot") in others)


def stops_as_points(runs: list[dict], in_calibration: set[str], points: list[dict] | None = None) -> list[dict]:
    """The stops not in calibration (kept in their run's record), shaped as robot
    points for Find mistakes: the robot's exact spot and each receiver's median.
    points: calibration's, so a stop whose run has a point at its spot (one a
    restore brought back under another id) is read from calibration, not twice."""
    at_by_run: dict[str, set[tuple]] = {}
    for p in points or []:
        if owner_of(p):
            at_by_run.setdefault(owner_of(p), set()).add(_at(p))
    out = []
    for r in runs or []:
        if r.get("undone"):
            continue
        for i, s in enumerate(r.get("stops") or []):
            if s.get("held"):
                continue                                  # held by an earlier version until the owner adds it
            if s.get("point_id") and s["point_id"] in in_calibration:
                continue                                  # read from calibration itself
            if _at(s) in at_by_run.get(str(r.get("id")), ()):
                continue
            reads = [{"source": x["source"], "name": x["source"], "mean_rssi": statistics.median(x["rssi_samples"])}
                     for x in s.get("readings") or [] if x.get("rssi_samples")]
            out.append({"id": f"{r.get('id')}:{i}", "label": f"{ROBOT_LABEL} {r.get('id')} {s.get('room') or ''}",
                        "x_m": s["x_m"], "y_m": s["y_m"], "floor_id": s.get("floor_id") or "", "scanner_readings": reads})
    return out


class _Sim:
    """Calibration in memory, as async_apply uses it: plan_change runs the apply itself on copies."""

    def __init__(self, points: list[dict]) -> None:
        self.points = [dict(p) for p in points or [] if isinstance(p, dict)]
        self.n = 0

    def list_points(self) -> list[dict]:
        return list(self.points)

    async def async_add_point(self, point: dict, auto_cap: int | None = None) -> dict:
        self.n += 1
        saved = {**point, "id": f"plan_{self.n}"}
        self.points.append(saved)
        return saved

    async def async_delete_points(self, ids: set[str]) -> int:
        before = len(self.points)
        self.points = [p for p in self.points if str(p.get("id")) not in ids]
        return before - len(self.points)

    async def async_set_weights(self, weights: dict[str, float]) -> int:
        n = 0
        for p in self.points:
            w = weights.get(str(p.get("id")))
            if isinstance(w, (int, float)):
                p["weight"] = max(SHARE_MIN if p.get("robot_spot") else 0.1, min(10.0, float(w)))
                n += 1
        return n


async def async_plan_change(runs: list[dict], points: list[dict], rooms: dict, level: str | None,
                            cleans: list[dict] | None = None) -> dict[str, int]:
    """What applying `level` to the earlier runs would do, in points (one a stop), worked out by running the apply
    itself on copies (a stop's weight now depends on what calibration holds as the stops go back in, so nothing short
    of the apply says it exactly): points to add, to take out, to keep at another weight; spots whose point the owner
    deleted by hand, which stay out (by_hand); runs without stop records (before 2026-11-24, old_runs) and runs
    recorded before the tag watch (legacy), which stay as they are. cleans: the Beacon program's cleans that own
    points (they share spots; never applied)."""
    import copy  # noqa: PLC0415
    sim_runs = copy.deepcopy(list(runs or []))
    by_id = {str(p.get("id")): p for p in points or []}
    owners = {owner_of(p) for p in points or []}
    old = old_watch = 0
    before: dict[tuple[str, int], float] = {}
    for r in sim_runs:
        rid = str(r.get("id"))
        if (r.get("undone") and rid not in owners) or r.get("state") == "running":
            continue
        if not r.get("stops"):
            old += 1 if (r.get("points") or rid in owners) else 0
            continue
        if legacy(r):
            old_watch += 1
            continue
        mine_pts = labelled(points, rid)
        mine, at = {str(p.get("id")) for p in mine_pts}, {_at(p) for p in mine_pts}
        for i, s in enumerate(r["stops"]):
            if _standing(s, by_id, mine, at) == "now":
                p = by_id.get(str(s.get("point_id"))) or {}
                before[(rid, i)] = float(p.get("robot_weight") or p.get("weight") or 1.0)
    sim = _Sim(points)
    done = await async_apply(sim, sim_runs + [dict(c) for c in cleans or []], rooms, level, 0.0, 0.0)
    after = {(str(r.get("id")), i): float(s["weight"]) for r in sim_runs for i, s in enumerate(r.get("stops") or [])
             if s.get("point_id") and s.get("weight") is not None and str(s["point_id"]).startswith("plan_")}
    both = set(before) & set(after)
    by_hand = sum(1 for r in sim_runs if r.get("stops") and not legacy(r) and not r.get("undone")
                  and r.get("state") != "running" for s in r["stops"] if s.get("owner_removed"))
    return {"add": len(after) - len(both), "remove": done["removed"] - len(both),
            "reweight": sum(1 for k in both if abs(before[k] - after[k]) > 1e-6),
            "old_runs": old, "legacy": old_watch, "by_hand": by_hand}


async def async_apply(cal, runs: list[dict], rooms: dict, level: str | None, tag_z_m: float, dwell_s: float,
                      innermost: bool = False) -> dict[str, int]:
    """Earlier room runs by the slider's `level`, only when the owner presses Apply (the owner, 2026-12-11: kept):
    each run on its own points only, every point labelled as the run's out (a restore can have brought some back
    under ids its record no longer lists), then its stops back in by the level (decide_stop, against calibration as
    it fills again), run by run, repeat visits grouped again (async_add_stop). Never a stop whose point the owner
    deleted by hand (marked "owner_removed", for good), nor a run recorded before the tag watch (legacy: left as it
    is), nor a Beacon program clean (no stops: it only shares spots). Counts are points, one a stop. The caller
    backs calibration up first and holds the run engine's lock."""
    points = cal.list_points()
    sync_undone(runs, points)
    by_id = {str(p.get("id")): p for p in points}
    live = [r for r in runs or []
            if not (r.get("undone") or r.get("state") == "running" or not r.get("stops") or legacy(r))]
    gone: set[str] = set()
    spots: set[str] = set()
    back: list[tuple[dict, dict]] = []
    for r in live:
        mine_pts = labelled(points, str(r.get("id")))
        mine, at = {str(p.get("id")) for p in mine_pts}, {_at(p) for p in mine_pts}
        for s in r["stops"]:
            standing = _standing(s, by_id, mine, at)
            if standing == "skip":
                continue
            if standing == "by_hand":
                s["owner_removed"] = True
                continue
            s.pop("owner_removed", None)
            s["point_id"], s["weight"] = None, None
            back.append((r, s))
        gone |= mine
        spots |= {p["robot_spot"] for p in mine_pts if p.get("robot_spot")}
    out = {"added": 0, "removed": await cal.async_delete_points(gone) if gone else 0}
    left = {str(p.get("id")) for p in cal.list_points()}
    for r in live:
        r["points"] = [p for p in (r.get("points") or []) if p in left]
    for r, s in back:
        w = decide_stop(level, s, cal.list_points(), rooms, runs, r, innermost=innermost)
        if w is None:
            continue
        await async_add_stop(cal, runs, r, s, w, tag_z_m, dwell_s)
        out["added"] += 1
    for r in live:
        r["added"] = len(r["points"])
        # The level applied is the run's now (fourth review): an Apply undone puts the earlier one back the same way.
        r["level"] = level
    await _reweigh(cal, runs, spots)
    return out
