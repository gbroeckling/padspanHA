# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Has a device's signal changed, or is it ordinary noise? (pure: no Home Assistant object, no I/O, no clock).

A thing that lies still is heard a few dB up and down all day, and each swing was a fresh chance at another room or
floor; one swing that got through then held, because a floor is only left again on a clear lead the other way. Here
every receiver's new readings of a device are compared with that receiver's own recent readings of it: their mean and
their own spread. Only all receivers together, well past that spread, say it moved (step()).

While nothing has changed, everything heard since is about one place, so it is judged together:

  floor     each floor's mean score since the signal last changed. The lead another floor needs is the ordinary one,
            shrinking with how long that has been (the doubt in a mean shrinks with the square root of what is in it).
  room      a new room also has to lead the shown one in the votes of all that time, by more than chance, and is one on
            that floor, whatever named it. (The floor follows the room shown: adaptive learning, taught by a wrong
            answer, could vote for that room in every near tie and so hold the wrong floor for days.)

So a wrong first answer is put right by what the device goes on sending, and a swing changes nothing. A device is
judged this way only once its signal has been the same for SETTLED_WINDOWS; until then, and from the poll its signal
changes, everything is as it is without this, but for adaptive learning's tie-break, which stays on the solve's floor.

No device is marked as fixed, nothing is learned from one that stands still and nothing is stored: a state is a few
minutes of one device's readings, and it starts again when they change.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Any

WINDOW_MIN = 3          # polls looked at together, at least (else as many as Room Change Delay is)
SETTLED_WINDOWS = 4     # the same signal for this many of those before a device is judged on all of it
KEEP_WINDOWS = 10       # what is judged together reaches about this far back
MIN_READINGS = 3        # a receiver's readings before it has a spread to compare with
KEEP_READINGS = 60      # its mean and spread follow about this many
SPREAD_MIN = 4.0        # dB squared: no receiver is steadier than 2 dB
SPREAD_LEAN = 3.0       # readings' worth of the settings' noise under each spread
CHANGED = 3.0           # standard deviations past ordinary noise, all receivers together
ROOM_SIGMAS = 2.0       # standard deviations a new room's lead in the votes has to be past an even split


def fresh(window: int) -> dict[str, Any]:
    return {"window": max(WINDOW_MIN, window), "calm": 0, "ref": {}, "last": deque(), "votes": {}, "floors": {}, "n": 0.0, "floor": "",
            "held": ""}


def step(st: dict[str, Any], readings: dict[str, float], noise: float) -> bool:
    """This poll's new adverts ({receiver: dBm}) taken in. True when they say the device moved: what was judged
    together starts again. A poll with nothing new says nothing. noise: the settings' measurement noise (dB squared),
    a receiver's spread until it has shown its own."""
    if not readings:
        return False
    last = st["last"]
    last.append(dict(readings))
    if st["calm"] >= st["window"] and (beyond(last, st["ref"]) or 0.0) > CHANGED:
        st.update(fresh(st["window"]), last=deque([dict(readings)]))
        return True
    st["calm"] += 1
    while len(last) > st["window"]:
        _take(st["ref"], last.popleft(), noise)
    return False


def _take(ref: dict[str, list[float]], readings: dict[str, float], noise: float) -> None:
    for src, v in readings.items():
        r = ref.get(src)
        if r is None:
            ref[src] = [1.0, v, noise]
            continue
        r[0] = min(KEEP_READINGS, r[0] + 1.0)
        d = v - r[1]
        r[1] += d / r[0]
        b = 1.0 / (r[0] + SPREAD_LEAN)
        r[2] = max(SPREAD_MIN, (1.0 - b) * r[2] + b * d * d)


def beyond(last: Any, ref: dict[str, list[float]]) -> float | None:
    """How far these polls' readings are from before them: each receiver's mean against its own mean, in its own
    spread, squared and added up, as standard deviations past what noise alone gives. None: nothing to compare."""
    got: dict[str, list[float]] = {}
    for rd in last:
        for src, v in rd.items():
            got.setdefault(src, []).append(v)
    total, k = 0.0, 0
    for src, vs in got.items():
        r = ref.get(src)
        if r is None or r[0] < MIN_READINGS:
            continue
        d = sum(vs) / len(vs) - r[1]
        total += d * d / (r[2] * (1.0 / len(vs) + 1.0 / r[0]))
        k += 1
    return (total - k) / math.sqrt(2.0 * k) if k else None


def settled(st: dict[str, Any]) -> bool:
    return st["calm"] >= SETTLED_WINDOWS * st["window"]


def same_as_before(st: dict[str, Any] | None, readings: dict[str, float], noise: float) -> bool:
    """A device heard again after a gap: do these first readings say it is where it was? The readings from before the
    gap are compared with, never counted as new."""
    if not st or st["calm"] < st["window"] or not readings:
        return False
    while st["last"]:
        _take(st["ref"], st["last"].popleft(), noise)
    far = beyond([readings], st["ref"])
    return far is not None and far <= CHANGED


def _faded(st: dict[str, Any], sums: dict[str, float], count: float) -> float:
    """What is judged together, kept to about KEEP_WINDOWS: older polls count less and less."""
    keep = float(KEEP_WINDOWS * st["window"])
    if count <= keep:
        return count
    for k in sums:
        sums[k] *= keep / count
    return keep


def floor(st: dict[str, Any], scores: dict[str, float], shown: str, lead_db: float) -> str | None:
    """The floor all of it together says, or None while the device is not settled (then it is as without this).
    scores: every floor's score this poll, in dB; shown: the floor it is on now; lead_db: the lead another floor needs
    on one look."""
    for f, v in scores.items():
        st["floors"][f] = st["floors"].get(f, 0.0) + v
    st["n"] = _faded(st, st["floors"], st["n"] + 1.0)
    now = st["floor"] or shown
    if not settled(st) or now not in st["floors"]:
        st["floor"] = ""
        return None
    best = max(st["floors"], key=lambda f: st["floors"][f])
    if best != now and (st["floors"][best] - st["floors"][now]) / st["n"] >= lead_db / math.sqrt(st["n"] / st["window"]):
        now, st["votes"] = best, {}         # the rooms of the floor it leaves have no say in this one's
    st["floor"] = now
    return now


def means(st: dict[str, Any]) -> dict[str, float]:
    """Each floor's mean score over what is judged together."""
    return {f: v / st["n"] for f, v in st["floors"].items()} if st["n"] else {}


def vote(st: dict[str, Any], room: str) -> None:
    v = st["votes"]
    v[room] = v.get(room, 0.0) + 1.0
    _faded(st, v, sum(v.values()))


def allows(st: dict[str, Any], shown: str, new: str) -> bool:
    """May the room change? Always for a device that is not settled."""
    if not settled(st):
        return True
    a, b = st["votes"].get(shown, 0.0), st["votes"].get(new, 0.0)
    return b - a >= ROOM_SIGMAS * math.sqrt(a + b)
