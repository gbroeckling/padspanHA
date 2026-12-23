# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Has a device's signal changed, or is it ordinary noise? (pure: no Home Assistant object, no I/O, no clock).

A thing that lies still is heard a few dB up and down all day, and each swing was a fresh chance at another room or
floor; one swing that got through then held, because a floor is only left again on a clear lead the other way. Here
every receiver's last WINDOW_S of a device are compared with what that receiver heard of it before (step()):

  how loud    its mean against its own mean, in its own spread;
  how often   the share of polls it heard the device in against its own share before. A receiver that never heard it and
              does now says as much as a loud one, and so does one that always heard it and no longer does, as long as it
              still hears anything at all (`alive`): one that went off says nothing.

All receivers together, past what noise usually does to this device, say it moved. Weak signals are told by the second
more than by the first: two spots may have no receiver in common.

While nothing has changed, everything heard since is about one place, so it is judged together:

  floor     each floor's mean score since the signal last changed, over the polls that scored it: a poll with no number
            for a floor says nothing about it (_lead). The lead another floor needs is the ordinary one, shrinking once
            both have been scored for SMALL_AFTER windows (the doubt in a mean shrinks with the square root of what is
            in it; sooner, a thing carried slowly about the house would be sent up and down by it).
  room      a new room also has to lead the shown one in all those votes by more than chance, and is one on that floor,
            whatever named it. (The floor follows the room shown: adaptive learning, taught by a wrong
            answer, could vote for that room in every near tie and so hold the wrong floor for days.)

So a wrong first answer is put right by what the device goes on sending, and a swing changes nothing. A device is
judged this way only once its signal has been the same for SETTLED_WINDOWS; until then, and from the poll its signal
changes, everything is as it is without this, but for adaptive learning's tie-break, which stays on the solve's floor.

A move can be missed: the next room over may read the same. So nothing is held against steady evidence the other way: a
floor that leads by the ordinary lead in each of RECENT_WINDOWS is taken, and a room that has every vote of VOTE_WINDOWS. And
noise can look like a move: what was known before is kept aside for BACK_WINDOWS, and taken up again when the signal is
back to it by then (step()).

No device is marked as fixed, nothing is learned from one that stands still and nothing is stored: a state is a few
minutes of one device's readings, and it starts again when they change.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Any

WINDOW_S = 40.0         # what is looked at together; everything below is counted in these, so in time, not in polls
WINDOW_MIN = 3          # polls in one, at least
SETTLED_WINDOWS = 4     # the same signal for this long before a device is judged on all of it
KEEP_WINDOWS = 15       # what is judged together reaches about this far back
SMALL_AFTER = 5         # a lead smaller than the ordinary one moves a device to another floor only after this long
BACK_WINDOWS = 1        # a signal back to what it was within this long was a swing
RECENT_WINDOWS = 2      # steady evidence for this long is never held back: a floor's lead in each of them,
VOTE_WINDOWS = 3        # ...and every vote of a room in these
REF_WINDOWS = 15        # what a receiver heard before: about this far back
MIN_READINGS = 3        # readings, or polls, before a receiver has something to compare with
SPREAD_MIN = 4.0        # dB squared: no receiver is steadier than 2 dB
SPREAD_LEAN = 3.0       # readings' worth of the settings' noise under each spread
HEARD_LEAN = 0.5        # polls' worth of "heard" and of "not heard" under each receiver's share
USUAL = 1.5             # what noise does to a device until it has shown its own: neighbouring polls fade together
USUAL_MAX = 4.0         # one poll's say in that, at most
CHANGED = 3.0           # standard deviations past it, all receivers together
ROOM_SIGMAS = 2.0       # standard deviations a new room's lead in the votes has to be past an even split


def window_polls(poll_s: float) -> int:
    return max(WINDOW_MIN, round(WINDOW_S / max(1.0, poll_s)))


def fresh(window: int, usual: float = USUAL) -> dict[str, Any]:
    """window: polls in one. looks: each window's [polls, {floor: [sum of its scores, polls that scored it]}], newest last. ref: {receiver: [readings, mean, spread, polls it could have heard, polls it did]}, what it
    was before; last: the window's polls; now: {receiver: [sum, readings, polls it could have]} of them."""
    return {"window": window, "calm": 0, "polls": 0.0, "ref": {}, "last": deque(), "now": {}, "usual": usual, "before": None,
            "votes": deque(maxlen=KEEP_WINDOWS * window), "looks": deque(maxlen=KEEP_WINDOWS), "floor": "", "held": ""}


_JUDGED = ("calm", "polls", "ref", "votes", "looks", "floor")      # what a false alarm gives back


def step(st: dict[str, Any], readings: dict[str, float], noise: float, alive: set[str] | None = None) -> bool:
    """This poll's new adverts ({receiver: dBm}) taken in. True when they say the device moved: what was judged
    together starts again. A poll with nothing new says nothing. noise: the settings' measurement noise (dB squared),
    a receiver's spread until it has shown its own. alive: the receivers that heard anything new this poll, whatever it
    was; without it no receiver's silence counts."""
    if not readings:
        return False
    _push(st, readings, alive, noise)
    if st["calm"] >= st["window"]:
        far, k = _sums(st["now"], st["ref"], st["polls"])
        if _past(far, k, st["usual"]) > CHANGED:
            before = st["before"] or {f: st[f] for f in _JUDGED}
            st.update(fresh(st["window"], st["usual"]), before=before)
            _push(st, readings, alive, noise)
            return True
        if k:
            st["usual"] = max(1.0, st["usual"] + (min(USUAL_MAX, far / k) - st["usual"]) / (KEEP_WINDOWS * st["window"]))
    st["calm"] += 1
    old = st["before"]
    if old is not None and st["calm"] >= st["window"]:
        far, k = _sums(st["now"], old["ref"], old["polls"])
        if k and _past(far, k, st["usual"]) <= CHANGED:         # back to what it was: a swing, not a move
            st.update(old, calm=old["calm"] + st["calm"], before=None)
        elif st["calm"] >= BACK_WINDOWS * st["window"]:
            st["before"] = None
    return False


def _push(st: dict[str, Any], readings: dict[str, float], alive: set[str] | None, noise: float) -> None:
    could = readings.keys() if alive is None else alive | readings.keys()
    st["last"].append((dict(readings), frozenset(could)))
    now = st["now"]
    for src in could:
        w = now.setdefault(src, [0.0, 0, 0])
        w[2] += 1
        if src in readings:
            w[0] += readings[src]
            w[1] += 1
    while len(st["last"]) > st["window"]:
        old, could = st["last"].popleft()
        for src in could:
            w = now[src]
            w[2] -= 1
            if src in old:
                w[0] -= old[src]
                w[1] -= 1
            if not w[2]:
                del now[src]
        _take(st, old, could, noise)


def _take(st: dict[str, Any], readings: dict[str, float], could: Any, noise: float) -> None:
    """One poll that has left the window, into what was before it."""
    keep = float(REF_WINDOWS * st["window"])
    st["polls"] = min(keep, st["polls"] + 1.0)
    for src in could:
        r = st["ref"].get(src)
        if r is None:
            r = st["ref"][src] = [0.0, 0.0, noise, 0.0, 0.0]
        if r[3] >= keep:
            r[4] *= (keep - 1.0) / keep
            r[3] = keep - 1.0
        r[3] += 1.0
        if src not in readings:
            continue
        r[4] += 1.0
        r[0] = min(keep, r[0] + 1.0)
        d = readings[src] - r[1]
        r[1] += d / r[0]
        if r[0] > 1.0:
            b = 1.0 / (r[0] + SPREAD_LEAN)
            r[2] = max(SPREAD_MIN, (1.0 - b) * r[2] + b * d * d)


def _sums(now: dict[str, list], ref: dict[str, list[float]], polls: float) -> tuple[float, int]:
    """How far these polls are from before them, and over how many comparisons: each receiver's mean against its own,
    squared in its own spread, and the polls it heard the device in against its own share (twice the log of how much
    likelier they are at the share they have than at the one before)."""
    total, k = 0.0, 0
    for src, (s, c, n) in now.items():
        r = ref.get(src)
        if c and r is not None and r[0] >= MIN_READINGS:
            d = s / c - r[1]
            total += d * d / (r[2] * (1.0 / c + 1.0 / r[0]))
            k += 1
        tried, did = (r[3], r[4]) if r is not None and r[3] >= MIN_READINGS else (polls, 0.0 if r is None else r[4])
        if tried < MIN_READINGS or (not c and did < 1.0):   # one that never heard it and still doesn't is no comparison:
            continue                                        # counted, each raised the bar for the others
        p = (did + HEARD_LEAN) / (tried + 2.0 * HEARD_LEAN)
        g = (c * math.log(c / (n * p)) if c else 0.0) + ((n - c) * math.log((n - c) / (n * (1.0 - p))) if n > c else 0.0)
        total += 2.0 * g
        k += 1
    return total, k


def _past(far: float, k: int, usual: float) -> float:
    """That, as standard deviations past what noise usually does to this device."""
    return (far / usual - k) / math.sqrt(2.0 * k) if k else 0.0


def settled(st: dict[str, Any]) -> bool:
    return st["calm"] >= SETTLED_WINDOWS * st["window"]


def same_as_before(st: dict[str, Any] | None, readings: dict[str, float], noise: float) -> bool:
    """A device heard again after a gap: do these first readings say it is where it was? The readings from before the
    gap are compared with, never counted as new. Only a receiver that heard it before can say so."""
    if not st or st["calm"] < st["window"] or not readings:
        return False
    while st["last"]:
        old, could = st["last"].popleft()
        _take(st, old, could, noise)
    st["now"] = {}
    known = [s for s in readings if (st["ref"].get(s) or (0.0,))[0] >= MIN_READINGS]
    far, k = _sums({s: [v, 1, 1] for s, v in readings.items()}, st["ref"], st["polls"])
    return bool(known) and _past(far, k, st["usual"]) <= CHANGED


def floor(st: dict[str, Any], scores: dict[str, float], shown: str, lead_db: float) -> str | None:
    """The floor all of it together says, or None while the device is not settled (then it is as without this).
    scores: every floor's score this poll, in dB; shown: the floor it is on now; lead_db: the lead another floor needs
    on one look."""
    looks = st["looks"]
    if not looks or looks[-1][0] >= st["window"]:
        looks.append([0, {}])
    looks[-1][0] += 1
    for f, v in scores.items():
        w = looks[-1][1].setdefault(f, [0.0, 0])
        w[0] += v
        w[1] += 1
    now = st["floor"] or shown
    if not settled(st) or now not in scores:
        st["floor"] = ""
        return None
    mean = means(st)
    best = max(scores, key=lambda f: mean[f])
    if best != now:
        lead, polls = _lead(looks, best, now)
        if lead < lead_db / math.sqrt(max(1, -(-polls // st["window"]) - SMALL_AFTER)):
            best = now
    if best == now:
        full = [look for look in looks if look[0] >= st["window"]][-RECENT_WINDOWS:]
        for f in scores:                    # steady for this long: a move the signal did not show
            if f != now and len(full) == RECENT_WINDOWS and all(_lead([look], f, now)[0] >= lead_db for look in full):
                best = f
        if best != now:
            while len(looks) > RECENT_WINDOWS + 1:
                looks.popleft()
    if best != now:
        st["votes"].clear()                 # the rooms of the floor it leaves have no say in this one's
    st["floor"] = best
    return best


def means(st: dict[str, Any]) -> dict[str, float]:
    """Each floor's mean score over what is judged together."""
    return {f: _mean(st["looks"], f)[0] for f in st["looks"][-1][1]} if st["looks"] else {}


def _mean(looks: Any, f: str) -> tuple[float, int]:
    """Floor f's mean score over these looks, and the polls in it: only those that scored it. A poll with no number for
    a floor says nothing about it; counted as 0 dB, louder than any real score, it took a still device to that floor."""
    s, n = 0.0, 0
    for _polls, sums in looks:
        if f in sums:
            s, n = s + sums[f][0], n + sums[f][1]
    return (s / n if n else -math.inf), n


def _lead(looks: Any, f: str, than: str) -> tuple[float, int]:
    """How far floor f's mean is ahead of floor than's over these looks, and the polls in the one with fewer. A floor no
    poll scored has nothing to say, so then neither leads."""
    (a, n), (b, m) = _mean(looks, f), _mean(looks, than)
    return (a - b, min(n, m)) if n and m else (-math.inf, 0)


def vote(st: dict[str, Any], room: str) -> None:
    st["votes"].append(room)


def allows(st: dict[str, Any], shown: str, new: str) -> bool:
    """May the room change? Always for a device that is not settled."""
    if not settled(st):
        return True
    a, b = st["votes"].count(shown), st["votes"].count(new)
    if b - a >= ROOM_SIGMAS * math.sqrt(a + b):
        return True
    last = list(st["votes"])[-VOTE_WINDOWS * st["window"]:]         # steady for this long: a move the signal did not show
    return len(last) == VOTE_WINDOWS * st["window"] and last.count(new) == len(last)
