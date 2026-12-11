# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Tightening: the robot's beacon readings make PadSpan's guesses closer (the Beacon improvement program, stage 3;
pure: no Home Assistant object, no I/O, no clock read).

The owner, 2026-11-29: "Build it now": the readings feed corrections into positioning, the floor decided separately
from the room, plus per-room corrections from the robot's stops; off by default, with undo, choices on the robot
card; his calibration points stay untouched. Two corrections, each behind its own switch:

1. **The room's floor, decided on its own** (`room_floor_step`; the deep dig's top fix). Today one floor choice
   (the mean of each floor's two loudest receivers, sticky by 6 dB) picks both the receivers that solve the x/y and
   the floor whose rooms the x/y is looked up in. Next to an open stairwell the floor above hears the room below
   louder than that room's own floor does, so a robot on the Entry floor was named in the office above 81-87 % of
   the time, even with its x/y within 0.25 m. The fix keeps the solve as it is and adds a second floor choice, used
   only to name the room (and so the floor PadSpan shows): each floor's single loudest receiver, and a floor taken
   from another must lead it by ROOM_FLOOR_UP_DB for ROOM_FLOOR_POLLS polls, and gives it back once its lead falls
   below ROOM_FLOOR_DOWN_DB for as many polls. Replayed on the owner's runs: the Entry floor 19 % -> 95 %, the
   upstairs control and his one likely-real office visit kept upstairs (deep dig §3.1).

2. **Room corrections** (`build`, `shifted`). For each room, the robot's readings whose guess (PadSpan's own,
   before any correction) landed in that room say where the robot really was. When enough of them, from enough
   spots and cleans, agree on one steady offset, PadSpan moves later guesses that land in that room by it (capped,
   and fading to nothing at the room's walls so a guess never jumps at a line). Rooms whose readings disagree, or
   whose guesses are already close, get nothing. A correction is a shift of the published x/y only: the solve, the
   receivers, the smoothing and every calibration point are as they were, and switching it off gives back exactly
   what PadSpan said before.

**The minimum data rule** (a room's correction is worked out only from MIN_READINGS readings or more, from
MIN_SPOTS different spots (0.5 m cells) or more, over MIN_OUTINGS different cleans or more): the error at a spot is
steady (the Bedroom Bath sat 3.14 m off with 0.55 m spread), so the spots, not the polls, are the evidence; one
clean's conditions (a door, people home) must not set it alone; and readings from one spot (the dock) count as one.

**Measured honestly** (`heldout`): a batch is made after each clean from the readings so far, and every later
reading is judged against the newest batch made without it, twice: PadSpan's own guess, and the same guess with
that batch's correction. Because the correction is a pure function of the guess, the "with" number is exactly what
PadSpan would have published. A room whose recent judged readings got worse by WORSE_M or more is held back (not
corrected) until they recover.

Only readings that pass the program's quality gates and tag check (robot_beacon_score.scorable) count, pauses and
after-clean dock readings only (a natural still may have a person beside the robot), and only readings whose guess
was on the right floor (a wrong floor is the floor fix's job: a shift learnt there would move people upstairs by
the robot's numbers). Nothing here writes calibration (contracts R10).

**Calibration changed under it** (2026-12-11, the robot calibration slider): new points in a room move PadSpan's
guesses there, and a correction learnt from the guesses before them would push the same way again. So a room's
correction is worked out only from readings newer than the newest calibration point in that room (`cal_since`: any
point, the robot's or the owner's), a reading counted out if either its guess's room or its true room changed since.
"""

from __future__ import annotations

import hashlib
import math
import statistics
from typing import Any, Callable

from . import robot_beacon_plan as P
from . import robot_beacon_score as S
from .fabric_truth import inside_building_footprint
from .subzones import depth_m, room_at

# ── 1. the room's floor ───────────────────────────────────────────────────────
ROOM_FLOOR_UP_DB = 8.0       # a floor takes the room's floor from another by this lead of its loudest receiver...
ROOM_FLOOR_DOWN_DB = 4.0     # ...and gives it back once its lead falls below this
ROOM_FLOOR_POLLS = 2         # each for this many polls in a row

# ── 2. room corrections ───────────────────────────────────────────────────────
KINDS = ("pause", "dock")    # natural stills are not used: a person who stopped the robot may stand beside it
MIN_READINGS = 4
MIN_SPOTS = 3
MIN_OUTINGS = 2
AGREE_M = 1.0                # the spots' offsets lie within this (median) of their common offset
CLOSE_M = 0.5                # an offset smaller than this is left alone: the guesses there are already close
MAX_SHIFT_M = 2.5            # the largest move a correction makes (a room's width; more says a receiver is wrong)
FADE_M = 0.3                 # a correction fades from full at this depth inside the room to nothing at its wall
HELDOUT_MIN = 3              # judged readings a room needs before its effect is shown or acted on
HELDOUT_WINDOW = 10          # a room is held back on its last this many judged readings, so it can recover
WORSE_M = 0.25               # new readings this much worse (median): the room is held back
STATUSES = ("waiting", "disagree", "close", "applied")


# ── 1. the room's floor ───────────────────────────────────────────────────────

def _lead(top1: dict[str, float], a: str, b: str) -> float:
    """How far floor a's loudest receiver is above floor b's (dB); b unheard: a leads by everything."""
    va, vb = top1.get(a), top1.get(b)
    if vb is None:
        return math.inf
    if va is None:
        return -math.inf
    return float(va) - float(vb)


def room_floor_step(state: dict | None, base: str, top1: dict[str, float],
                    is_outdoor: Callable[[str], bool] | None = None) -> tuple[str, dict]:
    """One poll of the room's floor. state: the last answer of this function for this device (None at first);
    base: the solve's floor this poll (presence_coordinator._select_floor); top1: each floor's loudest fresh
    positioned receiver (dBm). Answers (the floor to name the room on, the new state).

    A floor with no "prior" is held as it is: another floor takes it only when the solve's floor has moved there
    too and that floor's loudest receiver leads by ROOM_FLOOR_UP_DB, ROOM_FLOOR_POLLS polls in a row. A floor taken
    that way keeps the floor it was taken from as "prior" and gives the room back to it once its lead falls below
    ROOM_FLOOR_DOWN_DB, or the solve's floor leaves it, for ROOM_FLOOR_POLLS polls. The first answer, and any
    answer involving an outdoor floor, is the solve's floor itself: the outdoor rules stay as they are."""
    out = (lambda f: False) if is_outdoor is None else is_outdoor
    st = dict(state or {})
    cur = str(st.get("floor") or "")
    if not cur or not base or out(base) or out(cur):
        return base, {"floor": base, "prior": None, "n": 0}
    prior = st.get("prior") or None
    n = int(st.get("n") or 0)
    if prior:
        if _lead(top1, cur, prior) < ROOM_FLOOR_DOWN_DB or base != cur:
            n += 1
            if n >= ROOM_FLOOR_POLLS:
                new = base if base != cur else prior
                return new, {"floor": new, "prior": None, "n": 0}
            return cur, {"floor": cur, "prior": prior, "n": n}
        return cur, {"floor": cur, "prior": prior, "n": 0}
    if base != cur and _lead(top1, base, cur) >= ROOM_FLOOR_UP_DB:
        n += 1
        if n >= ROOM_FLOOR_POLLS:
            return base, {"floor": base, "prior": cur, "n": 0}
        return cur, {"floor": cur, "prior": None, "n": n}
    return cur, {"floor": cur, "prior": None, "n": 0}


# ── 2. room corrections ───────────────────────────────────────────────────────

def guess(rec: dict) -> dict | None:
    """PadSpan's own guess for a reading, before any correction: the median x and y of the polls from
    robot_beacon_score.PUBLISHED_FROM_S that came from the spatial solve, were fresh and were no repeat, on the floor
    most of them gave. A poll a correction moved carries the guess it moved as its ninth field ([x, y]); that is
    used. {"x_m", "y_m", "floor_id", "n"} or None."""
    use = []
    for p, rep in S._fresh_polls(rec):
        if rep or float(p[0]) < S.PUBLISHED_FROM_S or p[6] != "spatial":
            continue
        x, y = float(p[1]), float(p[2])
        if len(p) > 8 and isinstance(p[8], (list, tuple)) and len(p[8]) == 2:
            fx, fy = S._num(p[8][0]), S._num(p[8][1])
            if fx is not None and fy is not None:
                x, y = fx, fy
        use.append((x, y, p[3]))
    if not use:
        return None
    floor = S._most([u[2] for u in use])
    pts = [u for u in use if u[2] == floor]
    return {"x_m": round(statistics.median(u[0] for u in pts), 3), "y_m": round(statistics.median(u[1] for u in pts), 3),
            "floor_id": floor, "n": len(pts)}


def _floor_rooms(rooms_flat: dict, floor_id: str) -> dict:
    return {r: g for r, g in (rooms_flat or {}).items()
            if isinstance(g, dict) and str(g.get("floor_id") or "") == floor_id}


def _rows(data: list[dict], outings: dict, answers: dict, rooms_flat: dict) -> list[dict]:
    """The readings a correction may use or be judged on: scorable pauses and after-clean dock readings with a
    truth and a guess. Each: {"id", "ts", "outing", "floor_id", "room" (the guess's room), "truth_room", "cell"
    (the truth's), "tx", "ty", "gx", "gy", "same_floor"}."""
    out = []
    for rec in data or ():
        if rec.get("kind") not in KINDS or not S.scorable(rec, outings, answers):
            continue
        tr = rec.get("truth") or {}
        tx, ty = S._num(tr.get("x_m")), S._num(tr.get("y_m"))
        g = guess(rec)
        if tx is None or ty is None or g is None:
            continue
        fl = str(g["floor_id"] or "")
        out.append({"id": rec.get("id"), "ts": float(rec.get("ts") or 0.0), "outing": rec.get("outing"),
                    "floor_id": fl, "room": room_at(rooms_flat, fl, g["x_m"], g["y_m"]),
                    "truth_room": str(tr.get("room") or ""), "cell": P.cell_of(str(tr.get("floor_id") or ""), tx, ty),
                    "tx": tx, "ty": ty, "gx": g["x_m"], "gy": g["y_m"],
                    "same_floor": fl == str(tr.get("floor_id") or "")})
    return out


def _room_entry(floor_id: str, room: str, rs: list[dict]) -> dict:
    """One room's correction, or why it has none, from its readings (each already on the right floor)."""
    spots: dict[str, list[tuple[float, float]]] = {}
    for r in rs:
        spots.setdefault(r["cell"], []).append((r["tx"] - r["gx"], r["ty"] - r["gy"]))
    outs = {r["outing"] for r in rs}
    e = {"floor_id": floor_id, "room": room, "readings": len(rs), "spots": len(spots), "outings": len(outs),
         "err_m": round(statistics.median(math.hypot(r["tx"] - r["gx"], r["ty"] - r["gy"]) for r in rs), 2),
         "status": "waiting", "need": None, "dx": None, "dy": None, "shift_m": None, "offset_m": None,
         "spread_m": None, "capped": False}
    need = {"readings": max(0, MIN_READINGS - len(rs)), "spots": max(0, MIN_SPOTS - len(spots)),
            "outings": max(0, MIN_OUTINGS - len(outs))}
    if any(need.values()):
        e["need"] = need
        return e
    vec = [(statistics.fmean(v[0] for v in vs), statistics.fmean(v[1] for v in vs)) for vs in spots.values()]
    bx, by = statistics.median(v[0] for v in vec), statistics.median(v[1] for v in vec)
    spread = statistics.median(math.hypot(v[0] - bx, v[1] - by) for v in vec)
    size = math.hypot(bx, by)
    e.update(offset_m=round(size, 2), spread_m=round(spread, 2))
    if spread > AGREE_M:
        e["status"] = "disagree"
    elif size < CLOSE_M:
        e["status"] = "close"
    else:
        k = min(1.0, MAX_SHIFT_M / size)
        e.update(status="applied", dx=round(bx * k, 3), dy=round(by * k, 3), shift_m=round(size * k, 2), capped=k < 1.0)
    return e


def _ts(v: Any) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        from datetime import datetime  # noqa: PLC0415
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def cal_since(points: list[dict], rooms_flat: dict) -> dict[tuple[str, str], float]:
    """(floor, room) -> when its newest calibration point went in (collected_at; a point with no room by where it
    lies). Readings at or before it were guessed against calibration as it was before."""
    out: dict[tuple[str, str], float] = {}
    for p in points or ():
        if not isinstance(p, dict):
            continue
        t = _ts(p.get("collected_at"))
        fl = str(p.get("floor_id") or "")
        room = str(p.get("room") or "")
        if not room and S._num(p.get("x_m")) is not None and S._num(p.get("y_m")) is not None:
            room = room_at(rooms_flat, fl, float(p["x_m"]), float(p["y_m"]))
        if t is None or not room:
            continue
        if t > out.get((fl, room), -math.inf):
            out[(fl, room)] = t
    return out


def build(data: list[dict], outings: dict, answers: dict, rooms_flat: dict,
          since: dict[tuple[str, str], float] | None = None) -> dict:
    """A batch of room corrections from every usable reading so far: {"until" (the newest reading's ts, so later
    ones are held out), "used" (readings), "hash" (of their ids: the same readings make the same batch),
    "rooms": [room entries, by floor and room]}. Wrong-floor readings are left out, and so is a reading from before
    calibration last changed in its guess's room or its true room (since: cal_since)."""
    since = since or {}
    rows = [r for r in _rows(data, outings, answers, rooms_flat) if r["same_floor"] and r["room"]
            and r["ts"] > since.get((r["floor_id"], r["room"]), -math.inf)
            and r["ts"] > since.get((r["floor_id"], r["truth_room"]), -math.inf)]
    by: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        by.setdefault((r["floor_id"], r["room"]), []).append(r)
    rooms = [_room_entry(fl, rm, rs) for (fl, rm), rs in sorted(by.items())]
    ids = sorted(str(r["id"]) for r in rows)
    return {"until": max((r["ts"] for r in rows), default=0.0), "used": len(rows),
            "hash": hashlib.sha1("|".join(ids).encode()).hexdigest()[:8], "rooms": rooms}


def room_key(floor_id: str, room: str) -> str:
    """heldout's key for a room: its floor and name (a line break never appears in either)."""
    return floor_id + chr(10) + room


def shifts_of(batch: dict | None, held_back: set | frozenset = frozenset()) -> dict[tuple[str, str], tuple[float, float]]:
    """{(floor_id, room): (dx, dy)} of a batch's applied rooms, less those held back."""
    out = {}
    for e in (batch or {}).get("rooms") or ():
        key = (str(e.get("floor_id") or ""), str(e.get("room") or ""))
        if e.get("status") == "applied" and key not in held_back and e.get("dx") is not None:
            out[key] = (float(e["dx"]), float(e["dy"]))
    return out


def shifted(shifts: dict, room_of: Callable[[float, float, str], str | None], floor_rooms: dict | None,
            floor_id: str, x: float, y: float) -> tuple[float, float] | None:
    """A guess moved by its room's correction, or None when nothing moves it: no correction for the room the
    guess is in (room_of(x, y, floor_id)), the guess on the room's wall (the move fades from full at FADE_M inside
    to nothing at the wall), or the moved guess outside the building (fabric_truth.inside_building_footprint, the
    rule the solve itself keeps). The coordinator and the held-out check both call this, so the check measures
    exactly what PadSpan publishes."""
    if not shifts:
        return None
    room = room_of(x, y, floor_id) or ""
    s = shifts.get((floor_id, room))
    if not s:
        return None
    geo = (floor_rooms or {}).get(room)
    try:
        d = depth_m(geo, x, y) if isinstance(geo, dict) else FADE_M
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        d = FADE_M
    w = max(0.0, min(1.0, d / FADE_M))
    if w <= 0.0:
        return None
    nx, ny = x + s[0] * w, y + s[1] * w
    if not inside_building_footprint(nx, ny, floor_rooms):
        return None
    return nx, ny


def heldout(data: list[dict], outings: dict, answers: dict, rooms_flat: dict, batches: list[dict]) -> dict:
    """The corrections judged on readings they never saw: each reading is scored against the newest batch (not
    rolled back) made from older readings only (its "until" before the reading), twice: PadSpan's own guess, and
    the same guess with that batch's correction. Per room corrected, {"n", "without_m", "with_m" (median errors),
    "gain_m" (the median of each reading's error without minus with: more is closer), "room_without", "room_with"
    (right room on the right floor, by the room outlines), "recent_gain_m" (the same over its last HELDOUT_WINDOW)},
    and "all" over every judged reading. Rooms are the guess's room."""
    out: dict[str, Any] = {"rooms": {}, "all": None}
    usable = sorted((b for b in batches or () if not b.get("rolled_back")), key=lambda b: float(b.get("until") or 0))
    if not usable:
        return out
    cache: dict[Any, dict] = {}
    per: dict[tuple[str, str], list[tuple[float, float, float, bool, bool]]] = {}
    for r in _rows(data, outings, answers, rooms_flat):
        if not r["room"]:
            continue
        b = next((x for x in reversed(usable) if float(x.get("until") or 0) < r["ts"]), None)
        if b is None:
            continue
        shifts = cache.setdefault(b.get("v"), shifts_of(b))
        key = (r["floor_id"], r["room"])
        if key not in shifts:
            continue
        fr = _floor_rooms(rooms_flat, r["floor_id"])
        moved = shifted(shifts, lambda x, y, f: room_at(rooms_flat, f, x, y), fr, r["floor_id"], r["gx"], r["gy"])
        cx, cy = moved if moved else (r["gx"], r["gy"])
        e0 = math.hypot(r["tx"] - r["gx"], r["ty"] - r["gy"])
        e1 = math.hypot(r["tx"] - cx, r["ty"] - cy)
        ok0 = r["same_floor"] and r["room"] == r["truth_room"]
        ok1 = r["same_floor"] and room_at(rooms_flat, r["floor_id"], cx, cy) == r["truth_room"]
        per.setdefault(key, []).append((r["ts"], e0, e1, ok0, ok1))

    def summ(v: list[tuple[float, float, float, bool, bool]]) -> dict:
        v = sorted(v)
        last = v[-HELDOUT_WINDOW:]
        return {"n": len(v), "without_m": round(statistics.median(x[1] for x in v), 2),
                "with_m": round(statistics.median(x[2] for x in v), 2),
                "gain_m": round(statistics.median(x[1] - x[2] for x in v), 2),
                "recent_gain_m": round(statistics.median(x[1] - x[2] for x in last), 2), "recent_n": len(last),
                "room_without": sum(1 for x in v if x[3]), "room_with": sum(1 for x in v if x[4])}
    for (fl, rm), v in sorted(per.items()):
        out["rooms"][room_key(fl, rm)] = {"floor_id": fl, "room": rm, **summ(v)}
    every = [x for v in per.values() for x in v]
    out["all"] = summ(every) if every else None
    return out


def held_back(ho: dict) -> set[tuple[str, str]]:
    """The rooms whose last HELDOUT_WINDOW judged readings (HELDOUT_MIN or more) got WORSE_M or more worse."""
    return {(e["floor_id"], e["room"]) for e in (ho.get("rooms") or {}).values()
            if e["recent_n"] >= HELDOUT_MIN and e["recent_gain_m"] <= -WORSE_M}


def bucket(ho: dict) -> str | None:
    """The held-out effect in a closed word for the opt-in counter, once HELDOUT_MIN new readings were corrected:
    "worse", "same", "closer" (0.25-1 m) or "closer_1m"; None before."""
    a = ho.get("all")
    if not a or a["n"] < HELDOUT_MIN:
        return None
    g = a["gain_m"]
    if g <= -WORSE_M:
        return "worse"
    if g < WORSE_M:
        return "same"
    return "closer" if g < 1.0 else "closer_1m"
