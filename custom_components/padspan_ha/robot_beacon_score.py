# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""How well PadSpan places the robot's tag at rest: the Beacon improvement
program's scores (pure).

The program (robot_beacon.py) keeps a record of each pause, dock reading and
natural still (robot_beacon_store.py). This module scores them. It measures
only: nothing here, or anywhere in the program, writes calibration.

- **PadSpan's published answer** (`published`) is the engine's own, unpinned
  answer for the tag, poll by poll. It counts only from 40 s after the stop
  settled (it was still closing in at 45 s on the owner's dwell tour), only
  fresh inputs (by `age_s`), and never a repeat of the poll before.
- **The raw answer** (`raw_answer`) is a leave-cell-out nearest-neighbour fit
  over the program's own non-survey readings, per receiver, from 5 s. It does
  not depend on PadSpan's smoothing.
- **The scoreboard** (`scoreboard`, `results`) reads survey cells only. Their
  readings never become calibration points (`held_out`). They do teach the
  signal map and the room corrections where those are on, from the cleans
  before: there it grades spots seen before, never the clean being graded
  (the re-review of 2026-12-25; an unseen-spot test is not built yet). A cell's result is its most recent scorable
  visit. Rates carry Wilson 95 % intervals; error quantiles are linear between
  order statistics; EvAAL adds 15 m for each wrong floor.
- **Truncation**: every 90 s recording is scored again as if it had lasted
  10, 20, 30, 45 or 60 s, so the data decides whether stops can be shorter.

No third-party import (contracts §21.0, R7): Wilson and the quantiles are
written out here.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from typing import Any

from .subzones import depth_m, room_at

RAW_FROM_S = 5.0             # the raw fingerprint is scored from this many seconds after the stop settled
PUBLISHED_FROM_S = 40.0      # PadSpan's published estimate only from here (it was still closing in at 45 s)
CUTS = (10, 20, 30, 45, 60, 90)
EVAAL_FLOOR_M = 15.0
FEW = 3                      # a room shows its rate from this many scored survey cells
EDGE_M = 0.3                 # a survey cell this near a room boundary is also reported apart ("room_core")
K = 3                        # the raw answer's neighbours
SHARED_MIN = 3               # receivers two fingerprints must share
EXCLUDE_M = 0.5              # a reference record this near the query is never its neighbour

PAUSE_S = 90.0               # robot_beacon_plan.PAUSE_S: a pause's listen
DRIFT_M = 0.1                # the "drift" gate: the robot moved at most this while it was read (its least)
# The robot's own wobble (2026-12-14): a robot's reported position moves while it stands still. The owner's P10 (its
# position from the cloud map) wobbled 0.016 to 0.274 m in pauses that stayed paused, and the fixed 0.1 m failed 7 of
# its 12 pauses and 364 of its 402 stills: the gate is the WOBBLE_Q quantile of its own pauses' wobble once it has
# WOBBLE_MIN_N of them, between DRIFT_M and STILL_MAX_M (robot_beacon.MOVED_IN_PAUSE_M: more is a move).
WOBBLE_Q = 0.9
WOBBLE_MIN_N = 5
STILL_MAX_M = 0.3
# A room reading (robot_beacon.ROOM_READ_M2, "room_read") moves all through it, so its first-to-last drift says nothing;
# its room bounds it instead. Its drift gate holds while its positions stay within this of their mean: the robovac's
# centre in a roughly square room of up to 6 m² stays within about 1.5 m of it, where a narrow hall of that size spreads
# past 2 m along its length, too long a stretch to be one place.
ROOM_SPREAD_M = 1.75
DOCK_CLEAR_M = 1.5           # the "dock" gate (robot_beacon_plan.DOCK_CLEAR_M)
DOCK_NEAR_M = 0.6            # this near the dock is at it (robot_beacon.py)
RX_MIN_N = 8                 # the "rx3" gate: receivers with this many packets...
RX_MIN = 3                   # ...at least this many
FRESH_SLACK_S = 2.0          # a poll is fresh when its input is at most poll_s + this old
POLL_S = 10.0                # a record without versions.poll_s
P95_MIN = 100                # p95 only from this many cells
SETTLE_X = 1.5               # settle: the error stays within this times its final value
WEIGHT_MIN_D = 0.1           # the raw answer's 1/d weight, with d at least this
GATES = ("fresh", "drift", "dock", "frame", "rx3", "paused", "no_error")
NOT_PAUSED_CUTS = ("moved", "not_paused", "owner", "error", "landed_on_return", "late_pause", "restart")
RESULTS = ("right", "wrong_room", "wrong_floor", "unscored", "none")



# ── Numbers ───────────────────────────────────────────────────────────────────

def wilson(k: int, n: int, z: float = 1.96) -> tuple[int, int]:
    """The Wilson score interval of k right in n, in whole percents; (0, 100) for n == 0."""
    if n <= 0:
        return 0, 100
    p = k / n
    z2 = z * z
    den = 1.0 + z2 / n
    mid = (p + z2 / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / den
    lo, hi = max(0.0, mid - half), min(1.0, mid + half)
    return int(math.floor(lo * 100 + 0.5)), int(math.floor(hi * 100 + 0.5))


def quantile(vals: list[float], q: float) -> float | None:
    """The q quantile, linear between order statistics (Hyndman-Fan 7); None for none."""
    xs = sorted(float(v) for v in vals if v is not None)
    if not xs:
        return None
    h = (len(xs) - 1) * float(q)
    lo = math.floor(h)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (h - lo) * (xs[hi] - xs[lo])


def _r(v: float | None, nd: int = 2) -> float | None:
    return None if v is None else round(float(v), nd)


# ── Gates and the tag ─────────────────────────────────────────────────────────

def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _one_bin(rec: dict, rd: dict) -> bool:
    """A still's readings, and any read from the buffer, are one bin a receiver at t=0 (robot_beacon._buffer_bins),
    whatever sampler heard them: that bin is counted whole."""
    return rd.get("sampler") == "buffer" or rec.get("kind") == "still"


def _rx_ok(rec: dict) -> bool:
    rd = rec.get("readings") or {}
    buffer = _one_bin(rec, rd)
    top = PAUSE_S if rec.get("kind") == "pause" else math.inf
    heard = 0
    for rows in (rd.get("rx") or {}).values():
        n = sum(int(r[1]) for r in rows or () if buffer or RAW_FROM_S <= float(r[0]) <= top)
        if n >= RX_MIN_N:
            heard += 1
    return heard >= RX_MIN


def wobble_m(records: list[dict]) -> dict[str, float]:
    """Each robot's wobble (its "robot_id", robot 1 without one), from its pauses that stayed paused (settled, no
    cut): the WOBBLE_Q quantile of the larger of their drift and spread. Robots with fewer than WOBBLE_MIN_N such
    pauses are not in it."""
    by: dict[str, list[float]] = {}
    for r in records or ():
        if r.get("kind") != "pause":
            continue
        rb, tr = r.get("robot") or {}, r.get("truth") or {}
        if rb.get("settled") is None or rb.get("cut") or int(tr.get("positions") or 0) < 2:
            continue
        w = [v for v in (_num(tr.get("drift_m")), _num(tr.get("spread_m"))) if v is not None]
        if w:
            by.setdefault(str(r.get("robot_id") or "1"), []).append(max(w))
    return {k: float(quantile(v, WOBBLE_Q)) for k, v in by.items() if len(v) >= WOBBLE_MIN_N}


def still_m(wobble: float | None) -> float:
    """The drift gate for a robot with this wobble (None: not known yet, DRIFT_M)."""
    return DRIFT_M if wobble is None else min(STILL_MAX_M, max(DRIFT_M, float(wobble)))


def _drift_ok(rec: dict, limit: float) -> bool:
    tr = rec.get("truth") or {}
    drift, spread = _num(tr.get("drift_m")), _num(tr.get("spread_m"))
    if rec.get("kind") == "dock" and drift is None:
        return True
    if rec.get("room_read"):
        return spread is not None and spread <= ROOM_SPREAD_M
    return drift is not None and drift <= limit and (spread is None or spread <= limit)


def gates(rec: dict, still: float = DRIFT_M) -> dict[str, bool]:
    """DWELL_PLAN §2.6's quality gates, each named, worked out from the record
    itself (the engine writes them into its "gates" when it writes the record):
    fresh (two or more fresh positions while it was read), drift (it moved at
    most `still`: DRIFT_M, or the robot's own wobble, still_m; a room reading by its spread, ROOM_SPREAD_M), dock (1.5 m or more from the dock), frame (the outing's frame
    check passed), rx3 (3 or more receivers with 8 or more packets from 5 s),
    paused (the status stayed paused), no_error. A dock reading is at the dock
    by design: its fresh, drift and dock gates hold."""
    kind = rec.get("kind")
    tr = rec.get("truth") or {}
    rb = rec.get("robot") or {}
    dock = kind == "dock"
    dock_m = _num(tr.get("dock_m"))
    cut = rb.get("cut")
    return {
        "fresh": dock or int(tr.get("positions") or 0) >= 2,
        "drift": _drift_ok(rec, still),
        "dock": dock or (dock_m is not None and dock_m >= DOCK_CLEAR_M),
        "frame": tr.get("frame") == "ok",
        "rx3": _rx_ok(rec),
        "paused": kind != "pause" or (rb.get("settled") is not None and cut not in NOT_PAUSED_CUTS),
        "no_error": cut != "error" and "error" not in (rb.get("status0"), rb.get("status1")),
    }


def tag_ok(rec: dict, outings: dict, answers: dict) -> bool:
    """Was the tag on the robot? Yes, unless its clean was shown to have lost it ("came_off") or the owner said No for
    it (cleans before 2026-12-15 were asked about): then only a reading known to be taken with it on ("proven",
    vacuum_use.TagWatch.riding). The owner, 2026-12-15: "Why do you keep thinking you dropped the beacon": until then a
    reading counted only once proven, and his clean of 31 kept 7. Never for a clean not written yet."""
    o = (outings or {}).get(rec.get("outing") or "")
    if not isinstance(o, dict):
        return False
    ans = (answers or {}).get(o.get("id") or rec.get("outing"))
    word = (o.get("tag") or {}).get(rec.get("id"))
    if o.get("came_off") or (isinstance(ans, dict) and ans.get("on") is False):
        return word == "proven"
    # "left_out" meant "not proven" until rules 2 (robot_beacon.JUDGE_V); since then there is evidence against it.
    return word != "left_out" or int(_num(o.get("judged")) or 0) < 2


def scorable(rec: dict, outings: dict, answers: dict) -> bool:
    """Every gate holds (the record's own "gates" when written, else worked out) and the tag is proven. A reading
    whose outing ended with its frame other than ok is never scored, whatever the reading itself says: a still can
    be logged before a mapping run's frame was settled (the owner, 2026-11-30: readings count only with the map
    check passed)."""
    return why_not(rec, outings, answers) is None


def why_not(rec: dict, outings: dict, answers: dict) -> str | None:
    """Why a reading is not scorable (scorable), or None: "frame" (its outing's frame check), the first gate of GATES
    that fails, or "tag" (the tag not proven on the robot)."""
    g = rec.get("gates") if isinstance(rec.get("gates"), dict) else gates(rec)
    o = (outings or {}).get(rec.get("outing") or "")
    if isinstance(o, dict) and o.get("frame") != "ok":
        return "frame"
    if isinstance(o, dict) and _num(o.get("still_m")) is not None:
        g = {**g, "drift": _drift_ok(rec, float(o["still_m"]))}      # the robot's own wobble (split)
    bad = next((k for k in GATES if not g.get(k)), None)
    if bad is not None:
        return bad
    return None if tag_ok(rec, outings, answers) else "tag"


# ── What of a clean may be used: THE rule, for every reader of a clean ────────
# The signal map (signal_evidence: a clean's whole drive, its stands, its dock readings), the calibration points made
# from cleans (robot_beacon._point_why), the robot's spots the Cleanup card, the receiver check and the fabric's test
# read (vacuum_findings.beacon_points), and every reader of dock readings (dock_kept: the map, the location checks, the
# card's dock count) all ask here, so a reader added later gets the rule by asking, not by copying it (the week's review,
# 2026-12-22: the signal map's whole cleans missed "came off"; 2026-12-24: the location checks kept their own copy for
# dock readings, which missed the owner's No). tests/test_clean_evidence_rule.py walks the code from the records' and
# the cleans' files' own fields, so a function that reads them either asks here or says why it need not.
#
# Held out, one meaning for every model and score: what a score grades is in no model that gave the graded answer, and
# nothing is kept from a live model to make a score possible (the review of 2026-12-24: a distance round the survey
# cells took about half the robovac's drive out of the signal map, all of it in a room under 4 m², and still was no
# unseen test, the map letting evidence 4 m away speak for a spot). The scoreboard grades PadSpan's own answer, recorded
# poll by poll while the survey pause was read (published): the models live at that moment. So what it needs is that no
# live model holds the clean being graded while it goes, and each does:
# - the signal map is never made while a robovac cleans and leaves an open clean out (signal_locator), so a clean is
#   graded by a map of the cleans before it: a leave-this-clean-out map at no cost, built by the one builder;
# - the room corrections take only scorable readings, so none of a clean not written yet, are made at a clean's end and
#   are judged on readings made after each batch (robot_tighten);
# - the radio model the fabric's test picks is picked by spots each left out of the fit it is scored on (fabric_judge),
#   never by the readings of a clean not written yet (beacon_points asks refused);
# - the calibration points from cleans are the one learner that takes a clean's readings while it goes (_save_so_far).
#   A reading made for the survey, and a still within PROBE_CLEAR_M of a survey cell, never becomes a point (held_out),
#   so the clean's later pause at that cell is never answered by a point of its own clean there; a pause becomes one
#   (planned PROBE_CLEAR_M clear of every cell). Nor after the clean: the program's split since it began
#   (robot_beacon_plan.SURVEY_EVERY_POINTS, one pause in four is the survey's and its readings are never points), which
#   the owner's "Point wins" (2026-12-22) for small rooms stands on.
# Survey readings and the drive near them teach the signal map and the corrections as all else of a clean does.
# So with those on, the scoreboard grades spots those models have seen at earlier cleans: honest about the clean
# graded, not a test of spots never seen (the re-review of 2026-12-25, N4: still open).

def held_out(rec: dict, survey: list[dict] | None) -> bool:
    """A reading the calibration points from cleans never take (see the block above: the one learner that learns from a
    clean while it goes): a reading made for the survey (its cell set aside or not), or, but for a pause (planned
    PROBE_CLEAR_M clear of every survey cell, robot_beacon_plan), one within PROBE_CLEAR_M of a survey cell. survey:
    the floor's cells as the program uses them (robot_beacon.survey_kept)."""
    from .robot_beacon_plan import PROBE_CLEAR_M  # noqa: PLC0415
    if rec.get("stream") == "survey":
        return True
    tr = rec.get("truth") or {}
    x, y = _num(tr.get("x_m")), _num(tr.get("y_m"))
    return rec.get("kind") != "pause" and x is not None and y is not None and any(
        math.hypot(x - float(c["x_m"]), y - float(c["y_m"])) < PROBE_CLEAR_M for c in survey or ()
        if _num(c.get("x_m")) is not None and _num(c.get("y_m")) is not None)


def refused(rec: dict, outings: dict, answers: dict, survey: list[dict] | None = None) -> tuple[str, ...]:
    """Why this reading of a robovac's clean may not be used as evidence of what is heard where it stood, every reason
    in this order, or () where it may: "tag" (tag_ok: there is evidence its tag was off, or its clean is not written),
    "survey" (held_out: asked only with the survey, as the calibration points from cleans ask; every other reader asks
    with None), "frame" (its clean's map check failed: its place may be wrong). The one rule; see the block above."""
    o = (outings or {}).get(rec.get("outing") or "")
    no = []
    if not tag_ok(rec, outings, answers):
        no.append("tag")
    if survey is not None and held_out(rec, survey):
        no.append("survey")
    if not isinstance(o, dict) or o.get("frame") != "ok":
        no.append("frame")
    return tuple(no)


def _span(rec: dict) -> tuple[float, float] | None:
    """When a reading was read (epoch s): from its first sample (readings.t0) to its record (ts)."""
    b = _num(rec.get("ts"))
    if b is None:
        return None
    a = _num((rec.get("readings") or {}).get("t0"))
    return (min(a, b) if a is not None else b), b


def drive_rule(o: dict | None, records: list[dict], answers: dict) -> Callable[[float, float], bool] | None:
    """A clean's drive (robot_signal's file: every moment of it, its stands inside it too) by refused's rule. None where
    nothing of it may be used (its map check failed, or its clean is not written). Else ok(a, b): may the stretch from
    a to b (epoch s) be used. Never where it overlaps a reading of the clean that is refused (the stretch holds what
    that reading heard), and:
    - a clean that showed its tag come off (or the owner's No): only up to the end of its last reading still believed
      (tag_ok: known taken with the tag on). A tag never climbs back on by itself (vacuum_use.TagWatch.on_until), so the
      drive before that reading had it on too; after it nothing is known, so nothing counts.
    - a clean begun under the last clean's standing alarm (robot_beacon: "on_at" in its record): only from the moment it
      was shown or said back on, none of it where it never was. A record from before "on_at" (kept with readings left
      out for that alarm, and not shown off) says it by its readings' words: from the end of its first reading known
      taken with the tag on ("proven": recorded once it was back on) after the last one left out; none where there is
      no such reading.
    records: the readings (any clean's: this one's are picked by outing id)."""
    if not isinstance(o, dict) or o.get("frame") != "ok":
        return None
    oid = o.get("id")
    outs = {oid: o}
    shown = bool(o.get("came_off")) or ((answers or {}).get(oid) or {}).get("on") is False
    words = o.get("tag") if isinstance(o.get("tag"), dict) else {}
    bad, on_to, out_to, proven = [], -math.inf, -math.inf, []
    for r in records or ():
        if r.get("outing") != oid or r.get("kind") not in ("pause", "still", "dock"):
            continue
        sp = _span(r)
        if sp is None:
            continue
        if tag_ok(r, outs, answers):
            on_to = max(on_to, sp[1])
        else:
            out_to = max(out_to, sp[1])
        if r.get("kind") != "dock" and words.get(r.get("id")) == "proven":
            proven.append(sp[1])
        if refused(r, outs, answers):
            bad.append(sp)
    upto = on_to if shown else math.inf
    if "on_at" in o:
        since = _num(o.get("on_at"))
        since = math.inf if since is None else since
    elif out_to > -math.inf and not shown:
        since = min((t for t in proven if t > out_to), default=math.inf)
    else:
        since = -math.inf

    def ok(a: float, b: float) -> bool:
        return since <= a and b <= upto and not any(a < e and s < b for s, e in bad)
    return ok


def split(records: list[dict]) -> tuple[list[dict], dict[str, dict], dict[str, dict]]:
    """(the readings, the outings by id, each outing's latest answer). Each outing of a robot whose wobble is known
    (wobble_m) carries its drift gate as "still_m" (a copy: the stored record is left as it is)."""
    data, outings, answers = [], {}, {}
    for r in records or ():
        kind = r.get("kind")
        if kind == "outing":
            outings[r.get("id")] = r
        elif kind == "answer":
            prev = answers.get(r.get("outing"))
            if prev is None or float(r.get("ts") or 0) >= float(prev.get("ts") or 0):
                answers[r.get("outing")] = r
        elif kind in ("pause", "dock", "still"):
            data.append(r)
    wob = wobble_m(data)
    for k, o in list(outings.items()):
        w = wob.get(str(o.get("robot_id") or "1"))
        if w is not None and isinstance(o, dict):
            outings[k] = {**o, "still_m": still_m(w)}
    return data, outings, answers


# ── PadSpan's answer and the raw answer ───────────────────────────────────────

def _fresh_polls(rec: dict) -> list[tuple[list, bool]]:
    """Each poll with a position and a fresh input, and whether it repeats the poll before."""
    poll_s = _num((rec.get("versions") or {}).get("poll_s")) or POLL_S
    out, prev = [], None
    for p in rec.get("polls") or ():
        if not isinstance(p, (list, tuple)) or len(p) < 8:
            continue
        key = (_r(_num(p[1])), _r(_num(p[2])), p[3], p[4])
        repeat = prev is not None and key == prev
        prev = key
        age = _num(p[7])
        if _num(p[0]) is None or _num(p[1]) is None or _num(p[2]) is None:
            continue
        if age is None or age > poll_s + FRESH_SLACK_S:
            continue
        out.append((p, repeat))
    return out


def _most(words: list) -> Any:
    """The most common, ties to the later."""
    n: dict = {}
    last: dict = {}
    for i, w in enumerate(words):
        n[w] = n.get(w, 0) + 1
        last[w] = i
    return max(n, key=lambda w: (n[w], last[w])) if n else None


def published(rec: dict, until_s: float | None = None) -> dict | None:
    """PadSpan's answer for a record: the polls at PUBLISHED_FROM_S or later
    (and at until_s or earlier), fresh and not a repeat; the median x and y, the
    floor and room most of them gave (ties: the later). With until_s below
    PUBLISHED_FROM_S: the last fresh poll at or before until_s, what PadSpan said
    then. {"x_m", "y_m", "floor_id", "room", "n"} or None."""
    polls = _fresh_polls(rec)
    if until_s is not None and until_s < PUBLISHED_FROM_S:
        before = [p for p, _rep in polls if float(p[0]) <= until_s]
        if not before:
            return None
        p = before[-1]
        return {"x_m": float(p[1]), "y_m": float(p[2]), "floor_id": p[3], "room": p[4] or "", "n": 1}
    top = math.inf if until_s is None else float(until_s)
    use = [p for p, rep in polls if not rep and PUBLISHED_FROM_S <= float(p[0]) <= top]
    if not use:
        return None
    return {"x_m": round(statistics.median(float(p[1]) for p in use), 3),
            "y_m": round(statistics.median(float(p[2]) for p in use), 3),
            "floor_id": _most([p[3] for p in use]), "room": _most([p[4] or "" for p in use]) or "",
            "n": len(use)}


def fingerprint(rec: dict, until_s: float | None = None) -> dict[str, float]:
    """Per receiver, the packet-weighted mean RSSI of its bins from RAW_FROM_S
    to until_s (a still: its one bin)."""
    rd = rec.get("readings") or {}
    buffer = _one_bin(rec, rd)
    top = math.inf if until_s is None else float(until_s)
    out: dict[str, float] = {}
    for src, rows in (rd.get("rx") or {}).items():
        n = s = 0.0
        for r in rows or ():
            if buffer or RAW_FROM_S <= float(r[0]) <= top:
                n += float(r[1])
                s += float(r[1]) * float(r[2])
        if n > 0:
            out[str(src)] = round(s / n, 2)
    return out


def _txy(rec: dict) -> tuple[float, float] | None:
    tr = rec.get("truth") or {}
    x, y = _num(tr.get("x_m")), _num(tr.get("y_m"))
    return None if x is None or y is None else (x, y)


def raw_answer(query: dict, refs: list[dict], rooms_flat: dict, until_s: float | None = None,
               innermost: bool = False) -> dict | None:
    """The tag's position from its own fingerprint alone: the K nearest of the
    reference records (scorable, never a survey record, never one within
    EXCLUDE_M of the query's truth), by RMS dB over SHARED_MIN or more shared
    receivers, weighted 1/d; the floor most common among them (ties: the
    nearest), the room by subzones.room_at (innermost: positioning_innermost_room, as the truth's room is named,
    vacuum_import.room_of). {"x_m", "y_m", "floor_id", "room", "n"} or None."""
    q = fingerprint(query, until_s)
    qt = _txy(query)
    if len(q) < SHARED_MIN or qt is None:
        return None
    near = []
    for r in refs or ():
        rt = _txy(r)
        if r is query or r.get("id") == query.get("id") or r.get("stream") == "survey" or rt is None:
            continue
        if math.hypot(rt[0] - qt[0], rt[1] - qt[1]) <= EXCLUDE_M:
            continue
        f = fingerprint(r)
        shared = sorted(set(q) & set(f))
        if len(shared) < SHARED_MIN:
            continue
        d = math.sqrt(sum((q[s] - f[s]) ** 2 for s in shared) / len(shared))
        near.append((d, str(r.get("id") or ""), rt, (r.get("truth") or {}).get("floor_id")))
    if not near:
        return None
    near.sort(key=lambda t: (t[0], t[1]))
    top = near[:K]
    w = [1.0 / max(d, WEIGHT_MIN_D) for d, _i, _p, _f in top]
    x = sum(wi * p[0] for wi, (_d, _i, p, _f) in zip(w, top)) / sum(w)
    y = sum(wi * p[1] for wi, (_d, _i, p, _f) in zip(w, top)) / sum(w)
    floors = [f for _d, _i, _p, f in top]
    count = {f: floors.count(f) for f in floors}
    floor = max(floors, key=lambda f: (count[f], -floors.index(f)))
    return {"x_m": round(x, 3), "y_m": round(y, 3), "floor_id": floor,
            "room": room_at(rooms_flat, str(floor or ""), x, y, innermost), "n": len(top)}


def score(rec: dict, answer: dict) -> dict:
    """{"floor_ok", "room_ok", "err_m"} of an answer against the record's truth."""
    tr = rec.get("truth") or {}
    floor_ok = answer.get("floor_id") == tr.get("floor_id")
    err = math.hypot(float(answer["x_m"]) - float(tr["x_m"]), float(answer["y_m"]) - float(tr["y_m"]))
    return {"floor_ok": floor_ok, "room_ok": floor_ok and (answer.get("room") or "") == (tr.get("room") or ""),
            "err_m": round(err, 3)}


def settle_s(rec: dict) -> float | None:
    """The first poll time after which PadSpan's error stays within SETTLE_X
    times its final value: the stop's settling time."""
    tr = _txy(rec)
    if tr is None:
        return None
    errs = [(float(p[0]), math.hypot(float(p[1]) - tr[0], float(p[2]) - tr[1]))
            for p, rep in _fresh_polls(rec) if not rep]
    if not errs:
        return None
    bound = SETTLE_X * errs[-1][1] + 1e-9
    t = errs[-1][0]
    for ti, e in reversed(errs):
        if e > bound:
            break
        t = ti
    return t


# ── The scoreboard and the results ────────────────────────────────────────────

def _survey_ids(survey: list[dict]) -> set[str]:
    return {str(c["id"]) for c in survey or ()}


def _is_survey(rec: dict, ids: set[str]) -> bool:
    return rec.get("cell") in ids or rec.get("stream") == "survey"


def refs_of(records: list[dict], outings: dict, answers: dict, survey: list[dict]) -> list[dict]:
    """The raw answer's references: scorable records that are not survey ones."""
    ids = _survey_ids(survey)
    return [r for r in records or () if r.get("kind") in ("pause", "still", "dock")
            and not _is_survey(r, ids) and scorable(r, outings, answers)]


def room_rw(records: list[dict], outings: dict, answers: dict, survey: list[dict],
            floor_id: str) -> dict[str, list[int]]:
    """Per room, [right, wrong] of PadSpan's published answer over the scorable
    NON-survey records of this floor: the probe value's room uncertainty
    (robot_beacon_plan.value). A survey record never counts, so the judge's
    spots never steer even where the program probes."""
    ids = _survey_ids(survey)
    out: dict[str, list[int]] = {}
    for r in records or ():
        tr = r.get("truth") or {}
        if r.get("kind") != "pause" or tr.get("floor_id") != floor_id or not tr.get("room") or _is_survey(r, ids):
            continue
        if not scorable(r, outings, answers):
            continue
        a = published(r)
        if a is None:
            continue
        rw = out.setdefault(str(tr["room"]), [0, 0])
        rw[0 if score(r, a)["room_ok"] else 1] += 1
    return out


def _cells(records, outings, answers, survey, floor_id) -> list[tuple[dict, list[dict], dict | None, dict | None]]:
    """Per survey cell (seq order): (the cell, its pause visits, the chosen
    record, PadSpan's answer for it). The chosen one is the most recent scorable
    visit that has an answer."""
    by_cell: dict[str, list[dict]] = {}
    for r in records or ():
        if r.get("kind") == "pause" and (r.get("truth") or {}).get("floor_id") == floor_id:
            by_cell.setdefault(str(r.get("cell") or ""), []).append(r)
    out = []
    for c in sorted(survey or (), key=lambda c: int(c.get("seq") or 0)):
        visits = sorted(by_cell.get(c["id"], []), key=lambda r: float(r.get("ts") or 0))
        chosen = ans = None
        for r in reversed(visits):
            if scorable(r, outings, answers):
                a = published(r)
                if a is not None:
                    chosen, ans = r, a
                    break
        out.append((c, visits, chosen, ans))
    return out


def _rate(oks: list[bool]) -> dict:
    k, n = sum(1 for o in oks if o), len(oks)
    lo, hi = wilson(k, n)
    return {"right": k, "n": n, "lo": lo, "hi": hi}


def _room_order(survey: list[dict]) -> list[str]:
    seen: list[str] = []
    for c in sorted(survey or (), key=lambda c: int(c.get("seq") or 0)):
        if c.get("room") and c["room"] not in seen:
            seen.append(c["room"])
    return seen


def scoreboard(records: list[dict], outings: dict, answers: dict, survey: list[dict], floor_id: str,
               rooms_flat: dict, innermost: bool = False) -> dict:
    """The card's numbers, from survey cells only (fixture beacon_results.json
    without "cells", "outlines", "truncation", "settle_s", "dock" and the store's
    own counts)."""
    cells = _cells(records, outings, answers, survey, floor_id)
    scored = [(c, rec, ans, score(rec, ans)) for c, _v, rec, ans in cells if rec is not None]
    floors = sorted({floor_id} | {str((r.get("truth") or {}).get("floor_id")) for r in records or ()
                                  if (r.get("truth") or {}).get("floor_id")})
    room = _rate([s["room_ok"] for *_x, s in scored])
    per_room = []
    few = []
    for name in _room_order(survey):
        oks = [s["room_ok"] for c, _r2, _a, s in scored if c.get("room") == name]
        if len(oks) >= FEW:
            per_room.append({"room": name, **_rate(oks)})
        else:
            few.append(name)
    room["mean_pc"] = (int(math.floor(statistics.fmean(100.0 * p["right"] / p["n"] for p in per_room) + 0.5))
                       if per_room else None)
    core = []
    for c, rec, _a, s in scored:
        edge = _num((rec.get("truth") or {}).get("edge_m"))
        if edge is not None and edge >= EDGE_M:
            core.append(s["room_ok"])
    errs = [s["err_m"] for *_x, s in scored]
    evaal = [s["err_m"] + (0.0 if s["floor_ok"] else EVAAL_FLOOR_M) for *_x, s in scored]
    refs = refs_of(records, outings, answers, survey)
    raw = []
    for _c, rec, _a, _s in scored:
        ra = raw_answer(rec, refs, rooms_flat, innermost=innermost)
        if ra is not None:
            raw.append(score(rec, ra)["err_m"])
    return {
        "floor_id": floor_id, "floors": floors,
        "survey": {"total": len(cells), "visited": sum(1 for _c, v, _r2, _a in cells if v), "scored": len(scored)},
        "floor": _rate([s["floor_ok"] for *_x, s in scored]),
        "room": room,
        "room_core": _rate(core),
        "error_m": {"p50": _r(quantile(errs, 0.5)), "p75": _r(quantile(errs, 0.75)),
                    "p90": _r(quantile(errs, 0.9)),
                    "p95": _r(quantile(errs, 0.95)) if len(errs) >= P95_MIN else None,
                    "evaal": _r(quantile(evaal, 0.75))},
        "raw_m": ({"p50": _r(quantile(raw, 0.5)), "p75": _r(quantile(raw, 0.75)), "p90": _r(quantile(raw, 0.9)),
                   "n": len(raw)} if raw else None),
        "rooms": per_room,
        "few": few,
    }


def _outline(g: dict) -> list[list[float]] | None:
    if g.get("type") == "circle":
        cx, cy, r = float(g["cx_m"]), float(g["cy_m"]), float(g["r_m"])
        return [[round(cx + r * math.cos(2 * math.pi * i / 16), 3), round(cy + r * math.sin(2 * math.pi * i / 16), 3)]
                for i in range(16)]
    pts = g.get("points_m") or []
    return [[float(p[0]), float(p[1])] for p in pts] if len(pts) >= 3 else None


def dock_ok(rec: dict) -> bool:
    """A dock reading's own gates: its frame checked, enough receivers, no error, and the robot still on its dock when
    it ended. One taken after a clean goes on if the robot sets off again: the owner's on 2026-12-12 and 2026-12-14
    ended 2.8 m and 6.3 m from the dock, cleaning, and said nothing about where the tag had been."""
    g = rec.get("gates") if isinstance(rec.get("gates"), dict) else gates(rec)
    off_m = _num((rec.get("truth") or {}).get("dock_m"))
    return (all(g.get(k) for k in ("frame", "rx3", "no_error")) and (off_m is None or off_m <= DOCK_NEAR_M)
            and (rec.get("robot") or {}).get("status1", "docked") == "docked")


def dock_kept(rec: dict, outings: dict, answers: dict) -> bool:
    """A dock reading as one of the tag on the robovac at its dock, THE rule for every reader of dock readings (the signal
    map, the location checks, the card's dock count): its own gates (dock_ok), not taken while the fell-off alarm stood
    ("tag_off"), and, one taken after a clean, only where that clean's readings may be used (refused: not after a clean
    whose tag came off or the owner said No for, whose map check failed, or that is not written). A dock reading needs no
    proof of its own that the tag is on (nothing moved to prove it by). A night dock reading is no clean's."""
    return dock_ok(rec) and not rec.get("tag_off") and not (rec.get("outing") and refused(rec, outings, answers))


def _dock(records: list[dict], outings: dict, answers: dict, floor_id: str) -> dict:
    docks = sorted((r for r in records or () if r.get("kind") == "dock"
                    and (r.get("truth") or {}).get("floor_id") == floor_id and dock_kept(r, outings, answers)),
                   key=lambda r: float(r.get("ts") or 0))
    right = 0
    for r in docks:
        a = published(r)
        if a is not None and a["floor_id"] == (r.get("truth") or {}).get("floor_id") \
                and a["room"] == ((r.get("truth") or {}).get("room") or ""):
            right += 1
    drift = None
    if len(docks) >= 2:
        first, last = fingerprint(docks[0]), fingerprint(docks[-1])
        shared = sorted(set(first) & set(last))
        if len(shared) >= SHARED_MIN:
            drift = round(statistics.median(abs(first[s] - last[s]) for s in shared), 1)
    return {"n": len(docks), "room_right": right, "drift_db": drift}


def results(records: list[dict], outings: dict, answers: dict, survey: list[dict], floor_id: str,
            rooms_flat: dict, dock_xy: Any, manifest: dict | None = None, innermost: bool = False) -> dict:
    """The answer of robot_beacon_results (fixture beacon_results.json): the
    scoreboard, the truncation curve, settling, the dock readings, the survey
    cells with their results, the rooms' outlines and the dock. manifest (the
    BeaconStore's) gives "bytes" and "rev"; without it they are 0."""
    out = scoreboard(records, outings, answers, survey, floor_id, rooms_flat, innermost)
    cells = _cells(records, outings, answers, survey, floor_id)
    chosen = [(rec, ans) for _c, _v, rec, ans in cells if rec is not None]
    refs = refs_of(records, outings, answers, survey)
    trunc = []
    if chosen:
        for s in CUTS:
            pub = [score(rec, a) for rec, _a in chosen if (a := published(rec, s)) is not None]
            raw = [score(rec, a)["err_m"] for rec, _a in chosen
                   if (a := raw_answer(rec, refs, rooms_flat, until_s=s, innermost=innermost)) is not None]
            trunc.append({"s": s, "floor_right": sum(1 for p in pub if p["floor_ok"]),
                          "room_right": sum(1 for p in pub if p["room_ok"]), "n": len(pub),
                          "p50_m": _r(quantile([p["err_m"] for p in pub], 0.5)),
                          "raw_p50_m": _r(quantile(raw, 0.5))})
    settles = [t for rec, _a in chosen if (t := settle_s(rec)) is not None]
    rows = []
    for c, visits, rec, ans in cells:
        if not visits:
            result, err = "none", None
        elif rec is None:
            result, err = "unscored", None
        else:
            s = score(rec, ans)
            result = "right" if s["room_ok"] else ("wrong_room" if s["floor_ok"] else "wrong_floor")
            err = _r(s["err_m"])
        rows.append({"id": c["id"], "x_m": c["x_m"], "y_m": c["y_m"], "room": c.get("room") or "",
                     "seq": int(c.get("seq") or 0), "visits": len(visits), "result": result, "err_m": err})
    outlines = []
    for name, g in (rooms_flat or {}).items():
        if isinstance(g, dict) and str(g.get("floor_id") or "") == floor_id:
            pts = _outline(g)
            if pts:
                outlines.append({"room": str(name), "points_m": pts})
    m = manifest or {}
    out.update({
        "truncation": trunc,
        "settle_s": {"p50": _r(quantile(settles, 0.5), 1), "n": len(settles)},
        "dock": _dock(records, outings, answers, floor_id),
        "cells": rows,
        "outlines": outlines,
        "dock_xy": [float(dock_xy[0]), float(dock_xy[1])] if dock_xy else None,
        "records": sum(1 for r in records or () if r.get("kind") in ("pause", "dock", "still")),
        "bytes": int(sum(int((v or {}).get("bytes") or 0) for v in (m.get("months") or {}).values())),
        "rev": int(m.get("rev") or 0),
    })
    return out


def empty(floor_id: str, floors: list[str] | None = None) -> dict:
    """The answer with no record yet, or when scoring failed (fixture beacon_results_empty.json)."""
    return results([], {}, {}, [], floor_id, {}, None) | {"floors": list(floors or [floor_id])}


def edge_m(rooms_flat: dict, room: str, x_m: float, y_m: float) -> float | None:
    """How far inside its room a point is (the record's truth "edge_m"); None in no room."""
    g = (rooms_flat or {}).get(room) if room else None
    if not isinstance(g, dict):
        return None
    try:
        return round(depth_m(g, x_m, y_m), 3)
    except (KeyError, TypeError, ValueError):
        return None
