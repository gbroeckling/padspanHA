# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Readings with a known place, from everything PadSpan keeps: what signal_map.SignalMap is made of (pure).

- A robot's clean (robot_signal.py's file): its tag's packets every two seconds and the robot's own track. Every
  WINDOW_S of it is a reading, taken where the robot was in the middle of it: the drive itself, not only its stops.
- The Beacon improvement program's stands (robot_beacon_store's "pause" and "still" records), from before cleans were kept
  whole; and its readings at the dock, where the robot is most of the day and its base changes what is heard.
  Of both, only what the one rule for a clean's readings lets through (robot_beacon_score.refused and drive_rule): not
  what its tag was shown off for, not its map check failed, never the robovac's held-out survey cells.
- The owner's calibration points. A reading that is one number repeated (stale: the last one remembered, not heard, as
  points from before 2026-07-16 often hold) is left out, and an old point is believed less than a fresh one; none is ever
  changed or removed. Where nothing newer speaks for a place, it still does."""

from __future__ import annotations

import bisect
import math
from collections.abc import Callable, Iterable

from .calibration_store import contact, is_beacon_auto_point, is_robot_point, receiver_at
from .robot_beacon_score import dock_ok, refused
from .signal_map import Evidence

WINDOW_S = 6.0
GAP_S = 20.0                 # the track silent this long with the robot elsewhere after it: no place for what came between
STAND_M = 0.4                # ...unless it had hardly moved
DOCK_M = 0.6                 # at its dock the robot stands in the base: told apart from the floor beside it
TAG_HEIGHT_M = 0.1
CARRY_HEIGHT_M = 1.0
DRIVE_SD = 4.0               # one reading of a drive, dB
STAND_SD = 3.0
POINT_SD = 4.0
OLD_SD = 8.0                 # an own point more than OLD_DAYS old: receivers have moved or changed since
OLD_DAYS = 120.0
STALE_N = 3                  # this many samples of one number: remembered, not heard
MIN_RX = 3


def place_at(track: list, t: float) -> tuple[float, float] | None:
    """Where the robot was t seconds into its clean, between two places of its track; None where that is not known."""
    ts = [float(p[0]) for p in track]
    i = bisect.bisect_right(ts, t)
    if i == 0 or i == len(track):
        return None
    a, b = track[i - 1], track[i]
    if b[0] - a[0] > GAP_S and math.hypot(b[1] - a[1], b[2] - a[2]) > STAND_M:
        return None
    f = (t - a[0]) / max(1e-6, b[0] - a[0])
    return a[1] + f * (b[1] - a[1]), a[2] + f * (b[2] - a[2])


def windows(rec: dict, floor: int, dock: tuple[float, float] | None) -> list[tuple[float, float, Evidence]]:
    """Every WINDOW_S of one clean's file with a place: (from, to (epoch s), its evidence), none left out yet: what
    from_clean keeps of it is the clean's rule's (cached per file by the caller, the rule asked at each build)."""
    track, rows, rx = rec.get("track") or [], rec.get("rows") or [], rec.get("rx") or []
    t0 = rec.get("t0")
    if len(track) < 2 or not rows or not isinstance(t0, (int, float)):
        return []
    bin_s, out, win = float(rec.get("bin_s") or 2.0), [], {}
    for b, got in rows:
        w = win.setdefault(int(b * bin_s // WINDOW_S), {})
        for i, n, mean in got:
            if 0 <= i < len(rx) and n > 0:
                a = w.setdefault(rx[i], [0, 0.0])
                a[0] += n
                a[1] += n * mean
    for k, w in sorted(win.items()):
        at = place_at(track, (k + 0.5) * WINDOW_S)
        if at is None or len(w) < MIN_RX or (dock and math.dist(at, dock) < DOCK_M):
            continue
        out.append((float(t0) + k * WINDOW_S, float(t0) + (k + 1) * WINDOW_S,
                    (at[0], at[1], floor, TAG_HEIGHT_M, {r: s / n for r, (n, s) in w.items()}, DRIVE_SD, str(rec.get("outing") or ""))))
    return out


def from_clean(wins: list[tuple[float, float, Evidence]], ok: Callable[[float, float, float, float], bool] | None) -> list[Evidence]:
    """One clean's windows (windows) as evidence, each where its clean's rule allows it (robot_beacon_score.drive_rule:
    None, nothing of it: its map check failed, or no record of the clean)."""
    if ok is None:
        return []
    return [e for a, b, e in wins if ok(a, b, e[0], e[1])]


def from_stands(records: Iterable[dict], outings: dict, answers: dict, floors: dict[str, int], whole: set[str],
                survey: dict[str, list[dict]]) -> list[Evidence]:
    """The program's stands, and its dock readings. whole: the cleans kept whole, whose stands are in them already. A room
    reading (robot_beacon.ROOM_READ_M2) is a drive round a small room, no stand: its clean's file has it as the drive it
    was. A reading of a clean (a dock reading after one too) only where its rule allows it (robot_beacon_score.refused;
    survey: each floor's cells as the program uses them); a night dock reading is no clean's."""
    out: list[Evidence] = []
    for r in records:
        tr, oid = r.get("truth") or {}, str(r.get("outing") or "")
        if (oid or r.get("kind") != "dock") and refused(r, outings, answers, survey.get(str(tr.get("floor_id") or "")) or []):
            continue
        dock = r.get("kind") == "dock" and dock_ok(r) and not r.get("tag_off")
        if not dock and (r.get("kind") not in ("pause", "still") or r.get("room_read") or oid in whole
                         or float(tr.get("dock_m") or 9.0) < DOCK_M):
            continue
        if tr.get("floor_id") not in floors or not all(isinstance(tr.get(k), (int, float)) for k in ("x_m", "y_m")):
            continue
        q = {}
        for src, rows in ((r.get("readings") or {}).get("rx") or {}).items():
            n = sum(int(b[1]) for b in rows or () if len(b) >= 3)
            if n >= 2:
                q[str(src)] = sum(int(b[1]) * float(b[2]) for b in rows if len(b) >= 3) / n
        if len(q) >= MIN_RX:
            out.append((float(tr["x_m"]), float(tr["y_m"]), floors[tr["floor_id"]], TAG_HEIGHT_M, q, STAND_SD, "dock" if dock else oid))
    return out


def from_points(points: Iterable[dict], floors: dict[str, int], now: float, when: Callable[[str], float | None],
                positions: dict | None = None) -> list[Evidence]:
    """The owner's own calibration points and a pinned beacon's (the robot's come from its cleans). when: an ISO time as
    epoch seconds; positions: the receivers' places (scanner_positions_m), for the readings taken right at one, which
    are contact and left out (calibration_store.contact): a point with no height of its own is carried at
    CARRY_HEIGHT_M here, so the map's own look at its squares cannot tell."""
    out: list[Evidence] = []
    ats = {str(s): a for s, pos in (positions or {}).items() if (a := receiver_at(pos)) is not None}
    for p in points:
        if not isinstance(p, dict) or is_robot_point(p.get("label")) or p.get("floor_id") not in floors \
                or not all(isinstance(p.get(k), (int, float)) for k in ("x_m", "y_m")):
            continue
        q = {}
        for r in p.get("scanner_readings") or ():
            s = r.get("rssi_samples") or []
            if r.get("source") and isinstance(r.get("mean_rssi"), (int, float)) and not (len(s) >= STALE_N and len(set(s)) == 1) \
                    and not contact(p, r["source"], ats.get(str(r["source"]))):
                q[str(r["source"])] = float(r["mean_rssi"])
        if len(q) < 2:
            continue
        t = when(str(p.get("collected_at") or ""))
        sd = POINT_SD if t is not None and now - t <= OLD_DAYS * 86400.0 else OLD_SD
        h = p.get("device_height_m")
        # A pinned beacon's many copies of its one spot are one look at it, whatever day each was taken.
        who = "pinned:" + str(p.get("device_id") or "") if is_beacon_auto_point(p.get("label")) else "own:" + str(p.get("id") or "")
        out.append((float(p["x_m"]), float(p["y_m"]), floors[p["floor_id"]], float(h) if isinstance(h, (int, float)) else CARRY_HEIGHT_M,
                    q, sd, who))
    return out
