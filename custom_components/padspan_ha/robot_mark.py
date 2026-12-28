# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Whose clean is it: the one answer to "is the clean going PadSpan's?" (the owner's pick of 2026-12-27, "Robovac: whose
clean": "One mark from start to dock instead; a robovac that can't say is treated as unknown").

    start(vs, how, preset)   PadSpan's own start (robot_beacon.note_sent, note_mapping): the clean it starts carries the mark
    fold(vs, job)            one reading of the robovac (robot_home's watch, the Beacon program): may end the mark
    padspans(vs)             THE answer. robot_home sends home on an error only such a clean (or any, with the owner's
                             switch for all cleans on); the Beacon program pauses only in such a clean (or any, with its
                             own switch for cleans started elsewhere on)
    end(vs)                  a start refused (Map this floor)

The mark is robot.clean_mark in the vacuum store, saved with it, so a Home Assistant restart in the middle of a clean
keeps it. It ends at the first of:
- its first Cleaning is not what PadSpan started: the robovac's own schedule (scheduled), or a mapping run for a clean
  or a clean for a mapping run (Map this floor's mark, how MAPPING);
- not out on it within START_S of the start: the start was refused, or not taken;
- at rest (docked, or idle on the floor) once it has been out, where the robovac says its job is over (active False);
- at rest on a robovac that doesn't say whether its job goes on (active None) and gives no count of its clean (area
  and time): there and then. What follows can't be told from a clean started in its maker's app, so it is unknown, and
  unknown is never PadSpan's. One that gives its count goes on with PadSpan's clean only where continued() says the
  same job carried on (its area and time not started again, its task the same);
- cleaning on such a robovac with its count started again or its task changed: it switched to another clean;
- LIMIT_S after the start, whatever it says; and RESTART_S, read first after a restart (what it did while Home
  Assistant was away is not known).
A robovac that says its job goes on (active True: Dreame's started, Valetudo's while cleaning, paused, returning,
moving or resumable) keeps the mark through a recharge or a mop wash on its dock, and a stop on the floor; a switch to
another clean from its maker's app in the middle, its flag staying on, is not seen. A Roborock through Home Assistant
has such a word, its binary sensor in_cleaning, not read yet: it must first be seen on a real Roborock to stay on through
a recharge or a mop wash in the middle of a clean. No battery
number decides any of it (review of the week of 2026-12-22: two rounds of battery thresholds read the app's clean as
PadSpan's and PadSpan's own as the app's).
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


def mark(vs: Any) -> dict | None:
    """The mark as kept (how, preset, rooms: what PadSpan started), whether or not its time is up; padspans() says."""
    m = (vs.data.get("robot") or {}).get(MARK)
    return m if isinstance(m, dict) else None


def _save(vs: Any) -> None:
    vs.hass.async_create_task(vs.async_save())


def start(vs: Any, how: str | None = None, preset: str | None = None) -> None:
    """PadSpan has just started a clean (or a mapping run, how MAPPING), or gone on with one: the mark, anew."""
    _robot(vs)[MARK] = {"at": _now(), "how": how or "card", "preset": preset, "seen": False, "shown": False, "job": None}
    vs._mark_known = True
    _save(vs)


def end(vs: Any) -> None:
    if _robot(vs).pop(MARK, None) is not None:
        _save(vs)


def padspans(vs: Any) -> bool:
    """Is the clean going PadSpan's? Only with its mark, within its time."""
    m, now = mark(vs), _now()
    return m is not None and now - float(m["at"]) < LIMIT_S and (m["seen"] or now - float(m["at"]) < START_S)


def fold(vs: Any, job: dict) -> None:
    """One reading of the robovac (beacon_job's shape), the module's rules. Never sends anything."""
    m = mark(vs)
    if m is None:
        return
    fresh, vs._mark_known = not getattr(vs, "_mark_known", False), True
    if not padspans(vs) or (fresh and _now() - float(m["at"]) >= RESTART_S):
        end(vs)
        return
    s, a = job.get("status"), job.get("active")
    docked = s == "docked" or job.get("on_power") is True
    changed = False
    if s == "cleaning" and not m["shown"]:
        if job.get("scheduled") is True or (m["how"] == MAPPING) != (job.get("kind") == MAPPING):
            end(vs)
            return
        m["shown"] = changed = True
    if s in OUT and not docked:
        if not m["seen"]:
            m["seen"] = changed = True
        if s == "cleaning" and a is None:
            if continued(m["job"], job) is False:
                end(vs)                                  # its count started again, or another task: another clean
                return
            # Its count so far, saved with the next change (a restart's older count is lower: still the same job).
            area, t = job.get("area"), job.get("time")
            if isinstance(area, (int, float)) and isinstance(t, (int, float)):
                m["job"] = {"area": area, "time": t, "task": job.get("task")}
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
