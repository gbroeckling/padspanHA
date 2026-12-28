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
    padspans(vs)             THE answer: the clean carries PadSpan's mark, within its time
    padspans(vs, sure=True)  and, after a restart, the same job is shown to have carried on over it (a count the robovac
                             kept, or carried_on(): a pause PadSpan left open and resumed). The Beacon program's, which
                             adds calibration points: it pauses only in such a clean (or any, with its own switch for
                             cleans started elsewhere on)
    home_answers(vs)         home on an error's (robot_home; or any clean, with the owner's switch for all cleans on): on a
                             robovac that reports its job (its job flag read in this clean), padspans(vs), as 0.38.381
                             had it, so PadSpan's clean that errors goes home at once; on one that doesn't, only when
                             sure, padspans(vs, sure=True)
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
  Assistant was away is not known).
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
# Its count is saved at most this often while it cleans (as the Beacon program saves a clean so far, SAVE_EVERY_S): a
# clean begun while Home Assistant was away counts from 0, so it reads as the same job only past PadSpan's count by then.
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


def _robot(vs: Any) -> dict:
    return vs.data.setdefault("robot", {"url": ""})


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def mark(vs: Any) -> dict | None:
    """The mark as kept (how, preset, rooms: what PadSpan started), whether or not its time is up; padspans() says.
    Only a well-formed one: anything else (a damaged file) is no mark."""
    m = (vs.data.get("robot") or {}).get(MARK)
    if not (isinstance(m, dict) and _num(m.get("at")) and isinstance(m.get("seen"), bool)
            and isinstance(m.get("shown"), bool) and (m.get("job") is None or isinstance(m.get("job"), dict))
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
    """Is the clean going PadSpan's? Only with its mark, within its time. sure: and, after a restart, not shown to be
    another (its first Cleaning since decides, fold: until then, at rest or standing, it is still waited for)."""
    m, now = mark(vs), _now()
    return (m is not None and now - float(m["at"]) < LIMIT_S and (m["seen"] or now - float(m["at"]) < START_S)
            and not (sure and m.get("restart") == "unproven"))


def home_answers(vs: Any) -> bool:
    """Is the clean going one home on an error answers as PadSpan's (the owner, 2026-12-28, "Only when sure", with his
    standing rule that PadSpan's clean that errors goes home at once)? A robovac that reports its job says so itself
    over a restart, as 0.38.381 read it: the mark as it stands. One that doesn't: only when sure."""
    m = mark(vs)
    return padspans(vs, sure=not (m is not None and m.get("flag") is True))


def _first_look(vs: Any, m: dict) -> bool:
    """The first look in this Home Assistant run at a mark saved before it: too old, ended (False); else kept, the
    same job to be shown over the restart ("check", decided at its first Cleaning)."""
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
            same = continued(m["job"], job)
            if m.get("restart") == "check":
                # Its first Cleaning since the restart: its count kept over it shows the same job, else unknown.
                m["restart"], changed = (None if same is True else "unproven"), True
            if a is None and same is False:
                end(vs)                                  # its count started again, or another task: another clean
                return
            area, t = job.get("area"), job.get("time")
            if _num(area) and _num(t):
                m["job"] = {"area": area, "time": t, "task": job.get("task")}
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
