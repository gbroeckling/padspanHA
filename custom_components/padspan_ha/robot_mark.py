# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Whose clean is it: the one answer to "is the clean going PadSpan's?" (the owner's picks: 2026-12-27, "Robovac:
whose clean": "One mark from start to dock instead; a robovac that can't say is treated as unknown"; 2026-12-28, "Only
when sure": PadSpan sends home only a clean it knows is its own, nothing in the unclear case, and the owner can turn on
"Also for cleans started outside PadSpan").

    start(vs, how, preset)   PadSpan's own start (robot_beacon.note_sent, note_mapping): the clean it starts carries the mark
    fold(vs, job)            one reading of the robovac (robot_home's watch, the Beacon program): may end the mark
    padspans(vs)             the clean carries PadSpan's mark, within its time: so long, it is watched as PadSpan's
    padspans(vs, sure=True)  THE answer for acting on it: and no restart since the start that is not decided yet, or not
                             shown to be the same job (same_job at its first Cleaning since, or carried_on(): a pause
                             PadSpan left open and resumed). The Beacon program's, which adds calibration points: it
                             pauses only in such a clean (or any, with its own switch for cleans started elsewhere on)
    home_answers(vs)         may home on an error send it (robot_home; or any clean, with the owner's switch for all
                             cleans on): on a robovac that reports its job (its job flag read in this clean), padspans(vs),
                             as 0.38.381 had it, so PadSpan's clean that errors goes home at once; on one that doesn't,
                             only when sure, padspans(vs, sure=True). Keeping the watch asks padspans(vs)
    end(vs)                  a start refused (Map this floor, only the mark its own press set)

The mark is robot.clean_mark in the vacuum store, saved with it, so a Home Assistant restart in the middle of a clean
keeps it; one not well formed (a damaged file) is no mark. It ends at the first of:
- Map this floor's mark (how MAPPING) whose first Cleaning is a clean, not its mapping run;
- not out on it within START_S of the start: the start was refused, or not taken;
- at rest (docked, or idle on the floor) once it has been out, where the robovac says its job is over (active False);
- at rest on a robovac that doesn't say whether its job goes on (active None) and gives no count of its clean (area
  and time): there and then. What follows can't be told from a clean started in its maker's app, so it is unknown, and
  unknown is never PadSpan's. One that gives its count goes on with PadSpan's clean only where continued() says the
  same job carried on (its area and time not started again, its task the same);
- cleaning on such a robovac with its count started again or its task changed: it switched to another clean;
- LIMIT_S after the start, whatever it says; and RESTART_S, read first after a restart (what it did while Home
  Assistant was away is not known);
- after a restart, on a robovac that doesn't say whether its job goes on, its first Cleaning not shown to be the same job
  (same_job): nothing could show it later, so it is unknown. One that says it keeps the mark, never sure again.
The robovac's own schedule flag (scheduled) never ends it: a clean PadSpan's press just started is PadSpan's, the press
the stronger word. The Beacon program opens an outing on a scheduled first Cleaning as someone else's, as it always did.
A robovac that says its job goes on (active True: Dreame's started, Valetudo's while cleaning, paused, returning,
moving or resumable) keeps the mark through a recharge or a mop wash on its dock, and a stop on the floor; a switch to
another clean from its maker's app in the middle, its flag staying on, is not seen. A Roborock through Home Assistant
has such a word, its binary sensor in_cleaning, not read yet: it must first be seen on a real Roborock to stay on through
a recharge or a mop wash in the middle of a clean. No battery number decides any of it (review of the week of
2026-12-22: two rounds of battery thresholds read the app's clean as PadSpan's and PadSpan's own as the app's).
"""

from __future__ import annotations

import time
from typing import Any

MARK = "clean_mark"            # in vs.data["robot"]
MAPPING = "mapping"            # the mark's how for Map this floor (robot_beacon.MAPPING)
START_S = 300.0                # a start the robovac has not shown within this was not taken
LIMIT_S = 12 * 3600.0          # no clean lasts this long
RESTART_S = 3 * 3600.0         # started longer ago than this before a restart: it can't be told from another one by now
OUT = ("cleaning", "moving", "returning", "paused", "manual_control")
# Its count is saved at most this often while it cleans (as the Beacon program saves a clean so far, SAVE_EVERY_S), with
# when it was read, so the count kept over a restart can be this much older than the last one read (same_job).
COUNT_SAVE_S = 180.0


def _now() -> float:
    return time.time()


def continued(before: dict | None, after: dict | None) -> bool | None:
    """Did the same job carry on (contracts §21.4.6)? None when its area or time was unknown before."""
    b, a = before or {}, after or {}
    if not isinstance(b.get("area"), (int, float)) or not isinstance(b.get("time"), (int, float)):
        return None
    if a.get("status") not in ("cleaning", "returning", "docked"):
        return False
    # Heading home or at its dock, the task word follows the status (Dreame's returning or charging, Valetudo's
    # returning/none): only a robot cleaning again on another task has begun a new job.
    if a["status"] == "cleaning" and b.get("task") and a.get("task") and a["task"] != b["task"]:
        return False
    if isinstance(a.get("area"), (int, float)) and a["area"] < b["area"] - 0.01:
        return False
    if isinstance(a.get("time"), (int, float)) and a["time"] < b["time"]:
        return False
    return True


def same_job(before: dict | None, after: dict | None, now: float) -> bool:
    """After a restart: is the job the robovac reports now the one PadSpan read before it (before: the count kept with
    the mark, and "at", when it was read)? Only where what it reports shows it: continued(), and its own time longer
    than the time since that reading. A clean's own time never runs faster than the clock, so such a job was already
    going when PadSpan read its count, and the job going then was PadSpan's. A clean begun while Home Assistant was away
    has less; a count kept from before the restart can't tell the two apart by itself, once the other's count has passed
    it (review of 0.38.382, C-new-8). A clean's time stands still on its dock while the clock runs, so after a restart
    in a stay on its dock longer than the clean had run so far it is not shown (not sure). A clock that reads earlier
    than that reading was stepped back, and the time since is unknown: not sure either. A smaller step back can't be
    told from outside, and can make a clean begun while Home Assistant was away read as the same."""
    b, a = before or {}, after or {}
    return (continued(before, after) is True and _num(b.get("at")) and _num(a.get("time"))
            and now >= b["at"] and a["time"] > now - b["at"])


def _robot(vs: Any) -> dict:
    return vs.data.setdefault("robot", {"url": ""})


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


# Every key start() writes, and what it must be: fold and the Beacon program read them by key. The ones added later
# (flag, restart, rest, rooms) are read with get, so a mark is whole without them.
_FORM = {"at": _num, "how": lambda v: isinstance(v, str), "preset": lambda v: v is None or isinstance(v, str),
         "seen": lambda v: isinstance(v, bool), "shown": lambda v: isinstance(v, bool),
         "job": lambda v: v is None or isinstance(v, dict)}


def mark(vs: Any) -> dict | None:
    """The mark as kept (how, preset, rooms: what PadSpan started), whether or not its time is up; padspans() says.
    Only a well-formed one, every key of _FORM there and as it must be: anything else (a damaged file) is no mark."""
    m = (vs.data.get("robot") or {}).get(MARK)
    if not (isinstance(m, dict) and all(k in m and ok(m[k]) for k, ok in _FORM.items())
            and isinstance(m.get("flag", False), bool)):
        return None
    return m


def _save(vs: Any) -> None:
    vs.hass.async_create_task(vs.async_save())


def start(vs: Any, how: str | None = None, preset: str | None = None) -> None:
    """PadSpan has just started a clean (or a mapping run, how MAPPING), or gone on with one: the mark, anew."""
    _robot(vs)[MARK] = {"at": _now(), "how": how or "card", "preset": preset, "seen": False, "shown": False, "job": None}
    vs._mark_known, vs._mark_count_t = True, None
    _save(vs)


def end(vs: Any) -> None:
    if _robot(vs).pop(MARK, None) is not None:
        _save(vs)


def padspans(vs: Any, sure: bool = False) -> bool:
    """Is the clean going PadSpan's? Only with its mark, within its time: so long, it is still waited for. sure: and no
    restart since its start that is not decided yet ("check": its first Cleaning since decides, fold) or not shown to
    be the same job ("unproven"). Not sure is never acted on as PadSpan's."""
    m, now = mark(vs), _now()
    return (m is not None and now - float(m["at"]) < LIMIT_S and (m["seen"] or now - float(m["at"]) < START_S)
            and not (sure and m.get("restart")))


def home_answers(vs: Any) -> bool:
    """May home on an error send the clean going home as PadSpan's (the owner, 2026-12-28, "Only when sure", with his
    standing rule that PadSpan's clean that errors goes home at once)? A robovac that reports its job says so itself
    over a restart, as 0.38.381 read it: the mark as it stands. One that doesn't: only when sure, so not after a
    restart until its first Cleaning since has shown the same job."""
    m = mark(vs)
    return padspans(vs, sure=not (m is not None and m.get("flag") is True))


def _first_look(vs: Any, m: dict) -> bool:
    """The first look in this Home Assistant run at a mark saved before it: too old, ended (False); else kept, the
    same job to be shown over the restart ("check", not sure until its first Cleaning decides it, fold)."""
    if getattr(vs, "_mark_known", False):
        return True
    vs._mark_known = True
    if _now() - float(m["at"]) >= RESTART_S:
        end(vs)
        return False
    if m.get("restart") != "unproven":                  # once unproven, a later restart never proves it
        m["restart"] = "check"
    return True


def carried_on(vs: Any) -> None:
    """After a restart, the same job is shown to have carried on: a pause PadSpan itself left open, resumed
    (robot_beacon's restart recovery)."""
    m = mark(vs)
    if m is not None and padspans(vs) and _first_look(vs, m):
        m.pop("restart", None)
        _save(vs)


def fold(vs: Any, job: dict) -> None:
    """One reading of the robovac (beacon_job's shape), the module's rules. Never sends anything."""
    m = mark(vs)
    if m is None:
        return
    if not padspans(vs):
        end(vs)
        return
    if not _first_look(vs, m):
        return
    s, a = job.get("status"), job.get("active")
    docked = s == "docked" or job.get("on_power") is True
    changed = False
    if isinstance(a, bool) and not m.get("flag"):
        m["flag"] = changed = True                       # it reports its job (home_answers)
    if s == "cleaning" and not m["shown"]:
        if m["how"] == MAPPING and job.get("kind") != MAPPING:
            end(vs)                                      # Map this floor's mark: a clean is never its run
            return
        m["shown"] = changed = True
    if s in OUT and not docked:
        if not m["seen"]:
            m["seen"] = changed = True
        if s == "cleaning":
            if m.get("restart") == "check":
                # Its first Cleaning since the restart: what it reports shows the same job (same_job), else unknown.
                m["restart"], changed = (None if same_job(m["job"], job, _now()) else "unproven"), True
                if m["restart"] and not m.get("flag"):
                    end(vs)                              # nothing it says could show it later: never PadSpan's
                    return
            if a is None and continued(m["job"], job) is False:
                end(vs)                                  # its count started again, or another task: another clean
                return
            area, t = job.get("area"), job.get("time")
            if _num(area) and _num(t):
                m["job"] = {"area": area, "time": t, "task": job.get("task"), "at": _now()}
                last = getattr(vs, "_mark_count_t", None)
                if last is None or t < last or t - last >= COUNT_SAVE_S:
                    vs._mark_count_t, changed = t, True
        if m.get("rest"):
            m["rest"], changed = False, True
    elif (docked or s == "idle") and m["seen"]:
        if a is False or (a is None and m["job"] is None):
            end(vs)                                      # its job over, or nothing to tell what follows by: unknown
            return
        if not m.get("rest"):
            m["rest"] = changed = True                   # saved once as it comes to rest: its count, for when it goes on
    if changed:
        _save(vs)
