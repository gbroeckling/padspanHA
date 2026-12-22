# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The stairs are the way between floors: a soft gate on a device's floor (pure: no Home Assistant object, no I/O,
no clock read; the caller passes the time).

The owner, 2026-12-21 (House mapping hard cases, build 2). A floor change was held back only by how long a device had
been in its room. With positioning_stairs on:

  at the stairs   a device placed within NEAR_M of a stair's footprint, on the floor it is shown on, within the last
                  MEMORY_WINDOWS vote windows, changes floor as it always did (to any floor that stair leads to, also
                  through the floors beyond it)
  anywhere else   a change to a floor the stairs lead to waits until the room vote, by the house's usual threshold, has
                  named that floor, and not the shown one, for HOLD_WINDOWS vote windows: since the vote first named
                  it. A poll whose vote names no floor (a dropout, a split vote) neither ends nor restarts the wait, so
                  it counts for the change; only a vote for the floor it is shown on ends it. As the usual vote names a
                  new floor about half a window after a move, a change away from the stairs shows about HOLD_WINDOWS
                  and a half windows after it. Never refused: a missed stair, a restart, a device carried while PadSpan
                  was not listening, a device no solve places, all come right once the vote has held
  on the floor    a device whose height class is "floor" (device_heights.py: a robovac's tag) climbs no stairs: being
                  near them is no reason, it always waits

Live, for now only a device of class floor is gated (presence_coordinator): the house's test replays the robovac's
cleans, so the floor class is what it measures. A carried device's floor change goes as without the gate; "at the
stairs" is kept here for the day the test measures carried devices too.

The rule and where its numbers come from (one rule for every house; nothing here is any house's):

  - Kim, Kim & Li 2021 (a room-state filter whose moves follow the building): a move the building does not offer gets a
    probability "much smaller than" a connected one, never zero. Here the connected move is a floor change at the
    stairs, and it needs what a floor change always needed. A floor change elsewhere needs the vote to have named the
    new floor, and not the shown one, for HOLD_WINDOWS windows instead of once.
  - The times are the house's own: one vote window is its Room Change Delay (room_change_delay_s), the time a room
    change takes to be believed there. MEMORY_WINDOWS: from the last place at the stairs, a floor change has that many
    windows to show (one to climb and be heard on the new floor, one to be voted in, one spare for a missed poll).
  - NEAR_M: a stair's footprint and its landing. Building codes ask for a landing at least as deep as the stair is
    wide, 36 in (0.91 m) at the least (IRC R311.7.6); 1.2 m is a usual one.

The stairs are Live Aboard's (house3d pieces, recipe kind "stairs"), read in the floor order floor_loss.stairs_between
reads them: a stair joins places in the floor stack (the floors of one storey are one place), from the floor it stands
on to to_floor (none: the next one up); its footprint is at the stairs on both. Two floors are joined where any chain
of stairs goes between them. Floors no drawn stair joins (outdoors, or a house with no stairs drawn) are as before.

Live positions (presence_coordinator) and the house's own test (replay) take each poll through the same two calls:
heard (where the poll placed it, and the floor the vote names) and, where the vote would change the floor, allows. The
replay is fed the floor the vote named at each poll as the Beacon program recorded it (robot_beacon: beside the floor
shown), never the floor shown in its place.
Nothing here is stored beyond each device's last few minutes.
"""

from __future__ import annotations

import math
from typing import Any

NEAR_M = 1.2                 # a stair's landing: this close to its footprint is at the stairs
MEMORY_WINDOWS = 3           # ...and counts for this many vote windows after
HOLD_WINDOWS = 3             # a floor change away from the stairs: the vote has named it this many windows
MIN_WINDOW_S = 20.0          # a vote window shorter than this (a Room Change Delay of a poll or two) counts as this


def limits(window_s: float) -> tuple[float, float]:
    """(how long being at the stairs counts, how long a floor change away from them must hold), in seconds, from the
    house's vote window (its Room Change Delay)."""
    w = max(MIN_WINDOW_S, float(window_s or 0.0))
    return MEMORY_WINDOWS * w, HOLD_WINDOWS * w


def _dist_to_poly(x: float, y: float, pts: list) -> float:
    """0 inside the footprint, else the distance to its nearest edge."""
    from .floor_loss import _inside  # noqa: PLC0415
    if _inside(x, y, pts):
        return 0.0
    best = math.inf
    n = len(pts)
    for i in range(n):
        ax, ay = pts[i]
        bx, by = pts[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        t = 0.0 if L <= 1e-12 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L))
        best = min(best, math.hypot(x - (ax + t * dx), y - (ay + t * dy)))
    return best


class Stairs:
    """Each stair's footprint and the places in the floor stack it joins (floor_loss.stairs_between). outdoor: a
    floor_id -> bool; an outdoor floor is joined to none."""

    def __init__(self, pieces: Any, stack_idx: dict[str, int], outdoor: Any = None) -> None:
        from .floor_loss import stairs_between  # noqa: PLC0415
        out = outdoor or (lambda _f: False)
        self.stack: dict[str, int] = {str(f): int(i) for f, i in (stack_idx or {}).items() if not out(f)}
        self.flights: list[tuple[int, int, list[list[float]]]] = stairs_between(pieces, self.stack)
        self._next: dict[int, set[int]] = {}
        for lo, hi, _f in self.flights:
            self._next.setdefault(lo, set()).add(hi)
            self._next.setdefault(hi, set()).add(lo)

    def _beyond(self, start: int, without: int | None = None) -> set[int]:
        """The places a chain of stairs reaches from start (start among them), never passing through without."""
        seen_, todo = {start}, [start]
        while todo:
            for j in self._next.get(todo.pop(), ()):
                if j not in seen_ and j != without:
                    seen_.add(j)
                    todo.append(j)
        return seen_

    def place(self, floor_id: str) -> int | None:
        return self.stack.get(str(floor_id or ""))

    def joins(self, a: str, b: str) -> bool:
        """Whether a drawn stair, or a chain of them, goes between these two floors."""
        ia, ib = self.place(a), self.place(b)
        return ia is not None and ib is not None and ia != ib and ib in self._beyond(ia)

    def near(self, floor_id: str, x: float, y: float) -> set[int]:
        """The places a stair at (x, y) on this floor leads to (at either of its ends, and on through the stairs
        beyond it); empty: not at the stairs."""
        i = self.place(floor_id)
        out: set[int] = set()
        if i is None:
            return out
        for lo, hi, foot in self.flights:
            if i in (lo, hi) and _dist_to_poly(x, y, foot) <= NEAR_M:
                out |= self._beyond(hi if i == lo else lo, without=i)
        return out


def _end(state: dict) -> None:
    for k in ("to", "since", "held_to"):
        state.pop(k, None)


def heard(state: dict, now: float, shown_floor: str, vote_floor: str | None,
          place: tuple[float, float, str] | None, stairs: Stairs) -> None:
    """One poll. place: where it placed the device (x, y, floor) or None; only a place on the floor it is shown on
    counts (a solve on another floor says nothing about where on its own floor it was). vote_floor: the floor the room
    vote names by the house's usual threshold, None where it names none (a dropout, a split vote): the wait goes on
    as it was. A vote for the shown floor ends any wait (and what was counted of it, held_to); one for another floor
    starts the wait for it, or keeps it."""
    if place is not None and place[2] == shown_floor:
        for to in stairs.near(place[2], place[0], place[1]):
            state.setdefault("near", {})[to] = now
    if not vote_floor:
        return
    if vote_floor == shown_floor:
        _end(state)
    elif state.get("to") != vote_floor:
        _end(state)
        state["to"], state["since"] = vote_floor, now


def allows(state: dict, now: float, shown_floor: str, new_floor: str, stairs: Stairs, cls: str = "carried",
           window_s: float = 40.0) -> tuple[bool, str]:
    """Whether a change from shown_floor to new_floor, the floor the vote names (heard first), may go through now, and
    why: "no_stairs" (no stair joins them: as before), "stairs" (it was at the stairs lately), "held" (not yet),
    "lasting" (away from the stairs, the vote has named the new floor long enough). window_s: the house's vote window
    (limits)."""
    if not shown_floor or not new_floor or shown_floor == new_floor or not stairs.joins(shown_floor, new_floor):
        return True, "no_stairs"
    memory_s, hold_s = limits(window_s)
    if cls != "floor" and now - float((state.get("near") or {}).get(stairs.place(new_floor), -math.inf)) <= memory_s:
        return True, "stairs"
    if state.get("to") != new_floor or "since" not in state:
        _end(state)
        state["to"], state["since"] = new_floor, now
    if now - float(state["since"]) >= hold_s:
        return True, "lasting"
    return False, "held"


def moved(state: dict) -> None:
    """The floor changed: what was being waited for is done."""
    _end(state)


def replay(polls: list[tuple[float, str, str, tuple[float, float] | None]], stairs: Stairs, window_s: float, cls: str,
           start: str | None = None) -> list[str]:
    """A device's polls recorded without the gate (time, floor shown or "" for a poll with none, the floor the room vote
    named by the usual threshold or "" for none, place or None), in order, with the gate on top: the floor it would
    have been shown on at each. Each poll goes through the calls live positions make: heard with the vote's floor, and
    allows where the vote names another floor that was shown without the gate (the vote passed the other checks a
    floor change needs then). An older record, with no vote kept, gives the floor shown for both. It begins on start,
    else the first poll's floor. For the house's own test of the gate (house_shape.judge_stairs) and the owner's
    offline check."""
    st: dict[str, Any] = {}
    shown = start if start is not None else next((f for _t, f, _v, _xy in polls if f), "")
    out: list[str] = []
    for t, fl, vote, xy in polls:
        heard(st, t, shown, vote or None, (xy[0], xy[1], fl) if xy is not None and fl else None, stairs)
        if vote and vote != shown and vote == fl:
            ok, _why = allows(st, t, shown, vote, stairs, cls, window_s)
            if ok:
                shown = vote
                moved(st)
        out.append(shown)
    return out
