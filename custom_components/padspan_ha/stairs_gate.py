# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The stairs are the way between floors: a soft gate on a device's floor (pure: no Home Assistant object, no I/O,
no clock read; the caller passes the time).

The owner, 2026-12-21 (House mapping hard cases, build 2). A floor change was held back only by how long a device had
been in its room. People change floors on the stairs, so with positioning_stairs on:

  at the stairs   a device placed within NEAR_M of a stair's footprint, on the floor it is shown on, within the last
                  MEMORY_WINDOWS vote windows, changes floor as it always did
  anywhere else   a change to a floor the stairs lead to waits until every vote in the window says that floor, and has
                  said it for HOLD_WINDOWS vote windows. Never refused: a missed stair, a restart, a device carried
                  while PadSpan was not listening, all come right once the evidence has held
  on the floor    a device whose height class is "floor" (device_heights.py: a robovac's tag) climbs no stairs: being
                  near them is no reason, it always waits

The rule and where its numbers come from (one rule for every house; nothing here is any house's):

  - Kim, Kim & Li 2021 (a room-state filter whose moves follow the building): a move the building does not offer gets a
    probability "much smaller than" a connected one, never zero. Here the connected move is a floor change at the
    stairs, and it needs what a floor change always needed. A floor change elsewhere needs every vote of a window,
    HOLD_WINDOWS windows in a row: three times the evidence, held, instead of a majority once.
  - The times are the house's own: one vote window is its Room Change Delay (room_change_delay_s), the time a room
    change takes to be believed there. MEMORY_WINDOWS: from the last place at the stairs, a floor change has that many
    windows to show (one to climb and be heard on the new floor, one to be voted in, one spare for a missed poll).
  - NEAR_M: a stair's footprint and its landing. Building codes ask for a landing at least as deep as the stair is
    wide, 36 in (0.91 m) at the least (IRC R311.7.6); 1.2 m is a usual one.

Floors no drawn stair joins (outdoors, or a house with no stairs drawn) are as before. The stairs are Live Aboard's
(house3d pieces, recipe kind "stairs"): a stair stands on its floor and reaches to_floor (none: the next one up); its
footprint is at the stairs on both. Nothing here is stored beyond each device's last few minutes.
"""

from __future__ import annotations

import math
from typing import Any

from .subzones import piece_footprint

NEAR_M = 1.2                 # a stair's landing: this close to its footprint is at the stairs
MEMORY_WINDOWS = 3           # ...and counts for this many vote windows after
HOLD_WINDOWS = 3             # a floor change away from the stairs: every vote has said it this many windows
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
    """Each stair's footprint and the floors it joins."""

    def __init__(self, pieces: Any, floors: list[str] | tuple[str, ...], stack_idx: dict[str, int]) -> None:
        order = sorted((f for f in floors if f in stack_idx), key=lambda f: (stack_idx[f], f))
        self.flights: list[tuple[str, str, list[list[float]]]] = []
        items = pieces.values() if isinstance(pieces, dict) else (pieces or ())
        for p in items:
            r = (p or {}).get("recipe") if isinstance(p, dict) else None
            if not isinstance(r, dict) or r.get("kind") != "stairs":
                continue
            lo = str(p.get("floor_id") or "")
            to = str((r.get("params") or {}).get("to_floor") or "") if isinstance(r.get("params"), dict) else ""
            if not to and lo in stack_idx:
                to = next((f for f in order if stack_idx[f] == stack_idx[lo] + 1), "")
            if not lo or not to or to == lo:
                continue
            try:
                self.flights.append((lo, to, piece_footprint(p)))
            except (TypeError, ValueError):
                continue

    def joins(self, a: str, b: str) -> bool:
        """Whether a drawn stair goes between these two floors."""
        return any({lo, to} == {a, b} for lo, to, _f in self.flights)

    def near(self, floor_id: str, x: float, y: float) -> set[str]:
        """The floors a stair at (x, y) on this floor leads to (at either of its ends); empty: not at the stairs."""
        return {to if floor_id == lo else lo for lo, to, foot in self.flights
                if floor_id in (lo, to) and _dist_to_poly(x, y, foot) <= NEAR_M}


def seen(state: dict, now: float, shown_floor: str, place: tuple[float, float, str] | None, stairs: Stairs) -> None:
    """One poll: the device's place this poll (x, y, floor) or None. Only a place on the floor it is shown on counts:
    a solve on another floor says nothing about where on its own floor it was."""
    if place is not None and place[2] == shown_floor:
        for to in stairs.near(place[2], place[0], place[1]):
            state.setdefault("near", {})[to] = now


def allows(state: dict, now: float, shown_floor: str, new_floor: str, all_votes: bool, stairs: Stairs,
           cls: str = "carried", window_s: float = 40.0) -> tuple[bool, str]:
    """Whether a change from shown_floor to new_floor may go through now, and why: "no_stairs" (no stair joins them:
    as before), "stairs" (it was at the stairs lately), "held" (not yet: strong evidence must hold), "lasting" (away
    from the stairs, every vote has said the new floor long enough). all_votes: every vote in the window names a room
    on new_floor; window_s: the house's vote window (limits). The state keeps when that began."""
    if not shown_floor or not new_floor or shown_floor == new_floor or not stairs.joins(shown_floor, new_floor):
        state.pop("since", None)
        return True, "no_stairs"
    memory_s, hold_s = limits(window_s)
    if cls != "floor" and now - float((state.get("near") or {}).get(new_floor, -math.inf)) <= memory_s:
        return True, "stairs"
    if not all_votes:
        state.pop("since", None)
        return False, "held"
    if state.get("to") != new_floor or "since" not in state:
        state["to"], state["since"] = new_floor, now
    if now - float(state["since"]) >= hold_s:
        return True, "lasting"
    return False, "held"


def moved(state: dict) -> None:
    """The floor changed: what was being waited for is done."""
    state.pop("since", None)
    state.pop("to", None)


def replay(polls: list[tuple[float, str, tuple[float, float] | None]], stairs: Stairs, window_s: float, cls: str,
           start: str | None = None) -> list[str]:
    """A device's published floors (time, floor, place or None), in order, with the gate on top: the floor it would
    have been shown on at each. The first poll's floor (or start) is where it begins. For the house's own test of the
    gate (stairs_judge) and the owner's offline check."""
    st: dict[str, Any] = {}
    shown = start if start is not None else (polls[0][1] if polls else "")
    out: list[str] = []
    last: list[tuple[float, str]] = []
    for t, fl, xy in polls:
        last = [(a, f) for a, f in last if t - a < max(MIN_WINDOW_S, window_s)] + [(t, fl)]
        if xy is not None:
            seen(st, t, shown, (xy[0], xy[1], fl), stairs)
        if fl and fl != shown:
            ok, _why = allows(st, t, shown, fl, all(f == fl for _a, f in last), stairs, cls, window_s)
            if ok:
                shown = fl
                moved(st)
        elif fl == shown:
            st.pop("since", None)
        out.append(shown)
    return out
