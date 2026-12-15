# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""How often PadSpan is right, day by day (pure: no Home Assistant object, no I/O, no clock).

PadSpan names a room, a floor and a place for everything and never checked itself: a parked car was shown upstairs for
days and nothing said so (2026-12-14). Here its answers are held against things whose spot is really known at that
moment, and only those:

  dock   the robovac's tag while it sits on its dock (the Beacon program's dock readings, robot_beacon.py);
  clean  the tag at the program's pauses and natural stills, its place given by the robovac, the tag proven on it;
  spots  the owner's calibration spots, each held out (fabric_judge.py): the score of a house with no robovac.

Never a pinned beacon, a TV or a thing that merely hasn't moved: beacons are things people carry, so where one was put
says nothing about where it is now.

dock and clean are PadSpan's own published answer, read and scored by the Beacon program (robot_beacon_score.published,
score and its gates): nothing is scored a second way here. spots are not a published answer but what the live solve
makes of the readings taken at the spot, once, with the points around it left out. heldout.py takes the floor as known,
which hides every floor error; here the floor is guessed first, by the live rule (live_floor; where this house weighs
more than its loudest receivers, by that, floor_choice.held_out), and a place on a wrong floor is in no right room.

A day's row, per source: {"n": checks, "floor": right floors, "room_n": checks where a room is drawn, "room": right
rooms, "m": the median distance off (as the crow flies, whichever floor), "rooms": {room: [right, there, said]}}.
"there" is how often the thing was in the room, "said" how often PadSpan said so, "right" both. Rows are kept for
KEEP_DAYS, their rooms for ROOM_DAYS.

What is read from them:
  week()        the last WEEK_DAYS in one answer, the robovac's checks first, else the spots (the newest day's alone:
                the same spots are tested every day, so adding days up would count each one again);
  wrong_rooms() the rooms whose adaptive learning is held back (adaptive_store.py): PadSpan's published answers about
                them were right less than RIGHT_SHARE of ENOUGH or more times, over at least DAYS_ENOUGH days;
  worst_room()  the room most worth looking at.
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any, Callable, Iterable

from . import robot_beacon_score as S

SOURCES = ("dock", "clean", "spots")
ROBOVAC = ("dock", "clean")     # PadSpan's own published answer, at a spot the robovac gives
KEEP_DAYS = 366
ROOM_DAYS = 30                  # the rooms' counts are kept, and read, this long
WEEK_DAYS = 7
WEEK_MIN = 5                    # the robovac's checks a week's answer needs...
SPOTS_MIN = 10                  # ...and the spots a house without them needs (fabric_judge.OWN_MIN)
WELL_FLOOR, WELL_ROOM = 95, 85  # right this often (percent) or more: nothing to say
ENOUGH = 10                     # checks about a room before its learning is judged...
DAYS_ENOUGH = 2                 # ...on at least this many days: one bad evening decides nothing
RIGHT_SHARE = 2 / 3             # right at least this often: what is learned there counts
WORST_MIN = 5                   # times a thing was in a room before that room is named
WORST_SHARE = 0.5               # right there less often than this: named


# ── The checks ────────────────────────────────────────────────────────────────

def _check(day: str, source: str, floor_ok: bool, room_ok: bool | None, err: float | None, room: str, said: str) -> dict:
    """One answer held against the truth. room: where the thing was ("": in no drawn room, room_ok None)."""
    return {"day": day, "source": source, "floor_ok": floor_ok, "room_ok": room_ok if room else None, "err": err,
            "room": room, "said": said}


def robovac_checks(records: list[dict], day_of: Callable[[float], str]) -> list[dict]:
    """The Beacon program's readings as checks, each by its own gates: a pause or a still only when the program counts
    it (robot_beacon_score.scorable), a dock reading by the dock's (dock_ok). A dock reading needs no proof of its own
    that the tag is on (nothing moved to prove it by), so one taken with the fell-off alarm standing, or after a clean
    it came off in or whose map check failed, is left out. A reading PadSpan gave no answer for is no check."""
    data, outings, answers = S.split(records)
    out = []
    for r in data:
        tr = r.get("truth") or {}
        if not isinstance(tr.get("x_m"), (int, float)) or not isinstance(tr.get("y_m"), (int, float)):
            continue
        if r.get("kind") == "dock":
            o = outings.get(r.get("outing") or "")
            if r.get("tag_off") or not S.dock_ok(r) or (o is not None and (o.get("came_off") or o.get("frame") != "ok")):
                continue
        elif not S.scorable(r, outings, answers):
            continue
        a = S.published(r)
        if a is None:
            continue
        s = S.score(r, a)
        out.append(_check(day_of(float(r["ts"])), "dock" if r["kind"] == "dock" else "clean", s["floor_ok"],
                          s["room_ok"], s["err_m"], str(tr.get("room") or ""), str(a.get("room") or "")))
    return out


class _NeverPlaced:
    """What PresenceCoordinator._select_floor reads of a coordinator, for a device it has never placed."""

    def __init__(self) -> None:
        self._floor_evidence: dict[str, float] = {}
        self._spatial_debug: dict[str, str] = {}


def live_floor(readings: dict[str, float], positions: dict[str, tuple[float, float, str]],
               scores: dict[str, float] | None = None) -> str:
    """The floor the live solve picks for these readings with nothing to hold on to: its own rule, not a copy. scores:
    every floor's, where the house weighs more than its loudest receivers."""
    from .presence_coordinator import PresenceCoordinator  # noqa: PLC0415
    heard = [(s, *positions[s][:2], v, positions[s][2]) for s, v in readings.items() if s in positions]
    return PresenceCoordinator._select_floor(_NeverPlaced(), "", heard, "", scores)  # type: ignore[arg-type]


def spot_checks(points: list[dict], site: Any, room_at: Callable[[float, float, str], str], kind: str, day: str, *,
                pinned: Iterable[str] = (), excluded: frozenset[str] = frozenset(),
                weighed: tuple[dict, tuple[float, ...]] | None = None) -> list[dict]:
    """The owner's calibration spots, each with the points around it left out, as checks of the live solve. Never a
    point PadSpan took by itself, the robovac's, or one taken with a beacon that is pinned now (`pinned`, their keys):
    such a beacon's spot is where somebody said it is. Fewer than SPOTS_MIN spots: none. weighed: (the rooms, the
    weights) where this house picks floors by more than its loudest receivers (floor_choice.py)."""
    from . import fabric_judge as fj  # noqa: PLC0415
    from .calibration_store import is_owner_point  # noqa: PLC0415
    fixed = {_address(k) for k in pinned}
    leave = {str(p.get("id")) for p in points
             if not is_owner_point(p.get("label")) or (p.get("device_id") and _address(p["device_id"]) in fixed)}
    out: list[dict] = []

    def each(name: str, spot: dict, room: str, floor: str, at: tuple[float, float] | None, said: str) -> None:
        if name != "own":
            return
        ok = floor == spot["floor_id"]
        err = None if at is None else round(((at[0] - spot["x_m"]) ** 2 + (at[1] - spot["y_m"]) ** 2) ** 0.5, 3)
        out.append(_check(day, "spots", ok, ok and said == room, err, room, said))
    scores = None
    if weighed:
        from . import floor_choice as fc  # noqa: PLC0415
        scores = fc.held_out(points, site, weighed[0], weighed[1], kind=kind, excluded=excluded)
    fj.judge(points, site, room_at, kinds=(kind,), excluded=excluded, leave=leave,
             floor_of=lambda spot: live_floor(spot["rx"], site.positions, scores(spot) if scores else None), each=each)
    return out if len(out) >= SPOTS_MIN else []


def _address(key: Any) -> str:
    """A device key without its "ble:" (a calibration point has it or not, for the same device)."""
    k = str(key)
    return (k[4:] if k.startswith("ble:") else k).upper()


# ── The days ──────────────────────────────────────────────────────────────────

def day_rows(checks: list[dict]) -> dict[str, dict[str, dict]]:
    """{day: {source: row}} of these checks."""
    by: dict[tuple[str, str], list[dict]] = {}
    for c in checks:
        by.setdefault((c["day"], c["source"]), []).append(c)
    out: dict[str, dict[str, dict]] = {}
    for (day, source), cs in sorted(by.items()):
        errs = [c["err"] for c in cs if c["err"] is not None]
        rooms: dict[str, list[int]] = {}
        for c in cs:
            if not c["room"]:
                continue                        # in no drawn room: nothing to be right about
            there = rooms.setdefault(c["room"], [0, 0, 0])
            there[0] += 1 if c["room_ok"] else 0
            there[1] += 1
            if c["said"]:
                rooms.setdefault(c["said"], [0, 0, 0])[2] += 1
        known = [c for c in cs if c["room_ok"] is not None]
        out.setdefault(day, {})[source] = {
            "n": len(cs), "floor": sum(1 for c in cs if c["floor_ok"]), "room_n": len(known),
            "room": sum(1 for c in known if c["room_ok"]),
            "m": round(statistics.median(errs), 2) if errs else None, "rooms": rooms}
    return out


def kept(days: dict[str, dict], rows: dict[str, dict], since: str, today: str) -> dict[str, dict]:
    """The stored days with these rows in: the robovac's checks of every day from `since` are these (a clean's readings
    can be proven, or taken back, days later), the spots' are the days they were tested. Earlier days stay as they are.
    What is past KEEP_DAYS goes, and the rooms' counts past ROOM_DAYS."""
    out: dict[str, dict] = {}
    oldest, rooms_from = _back(today, KEEP_DAYS - 1), _back(today, ROOM_DAYS - 1)
    for day in sorted(set(days) | set(rows)):
        if day < oldest or day > today:
            continue
        old = {s: r for s, r in (days.get(day) or {}).items() if day < since or s not in ROBOVAC}
        new = {s: r for s, r in (rows.get(day) or {}).items() if day >= since or s not in ROBOVAC}
        row = {**old, **new}
        if row:
            out[day] = row if day >= rooms_from else {s: {k: v for k, v in r.items() if k != "rooms"} for s, r in row.items()}
    return out


def _back(today: str, n: int) -> str:
    return (date.fromisoformat(today) - timedelta(days=n)).isoformat()


# ── What the days say ─────────────────────────────────────────────────────────

def _rows(days: dict[str, dict], today: str, span: int, sources: tuple[str, ...]) -> list[tuple[str, dict]]:
    """(day, row) of these sources over the last `span` days; of the spots, the newest day's alone."""
    first = _back(today, span - 1)
    rows = [(d, r) for d in sorted(days) if first <= d <= today for s, r in days[d].items() if s in sources]
    return rows[-1:] if sources == ("spots",) else rows


def _pc(k: int, n: int) -> int | None:
    return int(round(100.0 * k / n)) if n else None


def week(days: dict[str, dict], today: str) -> dict | None:
    """{"source": "robovac" or "spots", "checks", "floor_pc", "room_pc" (None where too few stood in a drawn room),
    "well"} for the last WEEK_DAYS, or None with too little to say."""
    for word, sources, least in (("robovac", ROBOVAC, WEEK_MIN), ("spots", ("spots",), SPOTS_MIN)):
        rows = [r for _d, r in _rows(days, today, WEEK_DAYS, sources)]
        n, room_n = sum(r["n"] for r in rows), sum(r["room_n"] for r in rows)
        if n < least:
            continue
        floor = _pc(sum(r["floor"] for r in rows), n)
        room = _pc(sum(r["room"] for r in rows), room_n) if room_n >= least else None
        return {"source": word, "checks": n, "floor_pc": floor, "room_pc": room,
                "well": floor >= WELL_FLOOR and (room is None or room >= WELL_ROOM)}
    return None


def _room_counts(days: dict[str, dict], today: str, sources: tuple[str, ...]) -> dict[str, tuple[int, int, int, int]]:
    """{room: (right, there, said, days with either)} over the last ROOM_DAYS."""
    out: dict[str, list] = {}
    for day, r in _rows(days, today, ROOM_DAYS, sources):
        for room, (right, there, said) in (r.get("rooms") or {}).items():
            c = out.setdefault(room, [0, 0, 0, set()])
            c[0] += right
            c[1] += there
            c[2] += said
            c[3].add(day)
    return {room: (c[0], c[1], c[2], len(c[3])) for room, c in out.items()}


def wrong_rooms(days: dict[str, dict], today: str) -> frozenset[str]:
    """The rooms PadSpan is too often wrong about for what it learned there to count. A check is about a room when the
    thing was in it or PadSpan said it was: learning that files another room's signals under this one is as wrong as
    learning that misses this one's. Each is judged by itself (right 8 times in 10 both ways is 8 in 10, not 2 in 3).
    PadSpan's published answers only (ROBOVAC): the spots test the solve alone, on fewer points than it has, and say
    little about what is published. Too few checks: not named, as if there were none."""
    out = set()
    for room, (right, there, said, n_days) in _room_counts(days, today, ROBOVAC).items():
        about = there + said - right
        if about >= ENOUGH and n_days >= DAYS_ENOUGH and right < RIGHT_SHARE * max(there, said):
            out.add(room)
    return frozenset(out)


def worst_room(days: dict[str, dict], today: str, source: str) -> dict | None:
    """{"room", "right", "there"}: the room things were in and PadSpan least often said so (under WORST_SHARE of at
    least WORST_MIN times), by the checks week() answered from; None with no such room."""
    counts = _room_counts(days, today, ROBOVAC if source == "robovac" else ("spots",))
    bad = [(right / there, -there, room, right, there) for room, (right, there, _s, _d) in counts.items()
           if there >= WORST_MIN and right < WORST_SHARE * there]
    if not bad:
        return None
    _share, _n, room, right, there = min(bad)
    return {"room": room, "right": right, "there": there}


def rename_room(days: dict[str, dict], old: str, new: str) -> int:
    """A Home Assistant area renamed (area_rename.py): the rooms' counts follow it. How many rows changed."""
    n = 0
    for row in days.values():
        for r in row.values():
            rooms = r.get("rooms") if isinstance(r, dict) else None
            if isinstance(rooms, dict) and old in rooms and new not in rooms:
                rooms[new] = rooms.pop(old)
                n += 1
    return n


def report_buckets(days: dict[str, dict], today: str) -> dict[str, str] | None:
    """The opt-in report (env.location_truth): where the week's checks come from, and the right floors and rooms as a
    bucket word each (heldout.ROOM_BUCKETS). None with too little to say. Never a room, a place or a count."""
    from .heldout import room_bucket  # noqa: PLC0415
    w = week(days, today)
    if w is None:
        return None
    out = {"by": w["source"], "floor": room_bucket(w["floor_pc"])}
    if w["room_pc"] is not None:
        out["room"] = room_bucket(w["room_pc"])
    return out
