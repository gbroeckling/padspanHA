# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""A robot that stops on an error in a clean is sent home (the owner, 2026-12-15: "The vacuum should return home on an
error, not crash out in my closet").

    robot_home.home_for(vs)   the one watch of a vacuum store, started and stopped with it

Three things, kept in robot.home_clean so a restart knows them: THIS CLEAN, THIS STOP in it, and HAS IT MOVED.

This clean. One PadSpan started, as long as robot_mark says it is (the one answer to "is this clean PadSpan's?", read
by the Beacon program too: its mark from PadSpan's start until it is docked with its job over, or, on a robovac that
doesn't say whether its job goes on, until it is docked or idle, unless its clean's own count says the same job carried
on; never a battery number). One started anywhere else only with robot.home_on_error_all, off until the owner turns it
on (ws_vacuum.ws_vacuum_robot_home_set): such a clean is over once the robot is at rest with no word that its job goes on
(the next Cleaning opens anew), or LIMIT_S old. So on a robovac that can't say, an error after its own clean went back
to its dock is answered only with robot.home_on_error_all on: what follows can't be told from a clean started in its
maker's app (Home Assistant never sees the app's start), and unknown is never PadSpan's. After a restart such a clean is
still watched, but sent home only once what the robovac reports has shown it is the same job (robot_mark.home_answers:
"Only when sure", the owner, 2026-12-28); a stop before that is said to stand. A robovac that reports its job is
answered after a restart as before. A stop already being answered is answered to its end. A room location run sends its
robot home itself.

This stop. The first error while it is out on that clean, until it cleans, docks or is on its way. It lasts
ERROR_WAIT_S (most errors of a second go by themselves; one that turns into a robot standing paused has not gone), then
the robot's own go-home command is sent. On the owner's, "brush" took one command; "drop" cleared on it, but the robot
stood paused until a second: paused or idle with no error AGAIN_S after the first, it is sent once more, never a third
time. Left to the person who has it: paused straight out of the clean, or given a command by someone from HANDS_S
before the error on. A wheel hanging and a robot carried read the same ("drop"), so the wait is what keeps a lift of a
few seconds out. After a restart nothing is sent for an error PadSpan had not seen before it; the card says it stands.

Has it moved. The word "returning" proves nothing: Tasshack's dreame_vacuum writes it itself before it sends the command
(device.py 4740) and reads the robot again 10 s later. It is on its way once its place has changed by MOVED_M, or it
docks; only a robot that gives no place is taken at its word, at the end of the wait. Not so TELL_S after the last
command: the owner is told it needs a hand.

What happened, and the room where that is known, is in robot.trouble for the robot's card and the Atlas
(robovac_beacon_line.js troubleWords). Cleaning again clears it, and so does its dock, but for "PadSpan sent it home, and
it is back on its dock", which stays until the next clean: that one was not finished. Counted as robot_home:<word>
(telemetry.ROBOT_HOME_WORDS), never with a room or the error's words.
"""

from __future__ import annotations

import asyncio
import math
import time
from datetime import datetime, timezone
from typing import Any

from .const import DOMAIN
from . import robot_mark as RM
from . import vacuum_import as vi
from . import vacuum_run as vr
from .quiet_errors import note as _quiet_error
from .util import AddressRefused

POLL_S = 5.0
FAST_S = 2.0                 # while a command waits to show
IDLE_POLL_S = 30.0           # with robot.home_on_error_all on and no clean going
ERROR_WAIT_S = 30.0
AGAIN_S = 10.0
TELL_S = 45.0
HANDS_S = 15.0
MOVED_M = 0.5                # its place this far on: a robot standing still wobbles less (0.3 m on the owner's)
WENT_ON_S = 20.0             # cleaning again this long: the error was seen to
LIMIT_S = RM.LIMIT_S
RESTART_S = RM.RESTART_S
OUT = RM.OUT
EVENT_CALL_SERVICE = "call_service"


def _now() -> float:
    return time.time()


async def _sleep(s: float) -> None:
    await asyncio.sleep(s)


class HomeWatch:
    def __init__(self, vs: vi.VacuumStore) -> None:
        self.vs, self.hass = vs, vs.hass
        self.known = False                     # robot.home_clean is this run's own, or looked at since the restart
        self.hands = -math.inf                 # someone's own command, when
        self.room = ""                         # the last room it was seen in
        self.prev: str | None = None           # what it was doing before ("docked", "idle", "paused", "out")
        self.at_send: tuple[float, float] | None = None
        self.going_on: float | None = None
        self.down: float | None = None         # on its way home, and standing on an error since
        self._task: asyncio.Task | None = None
        self._unsub = None

    # ── what is kept ──

    def _robot(self) -> dict:
        return self.vs.data.setdefault("robot", {"url": ""})

    @property
    def clean(self) -> dict | None:
        c = self._robot().get("home_clean")
        return c if isinstance(c, dict) else None

    @property
    def all_on(self) -> bool:
        return self._robot().get("home_on_error_all") is True

    def trouble(self) -> dict | None:
        t = self._robot().get("trouble")
        return t if isinstance(t, dict) else None

    def _save(self) -> None:
        self.hass.async_create_task(self.vs.async_save())

    # ── lifecycle ──

    def start(self) -> None:
        """With the store (a restart, or its link saved), and when the switch is turned on."""
        if self.clean is not None or self.all_on:
            self._begin()

    def started(self) -> None:
        """PadSpan has just started a clean, or gone on with one."""
        self.cancel()
        self._open("padspan")
        self._begin()

    def switch_off(self) -> None:
        """Cleans started elsewhere are no longer watched, the one going neither."""
        if (self.clean or {}).get("by") != "padspan":
            self._over()
            self.cancel()

    def command(self) -> None:
        """Someone's own command (or PadSpan's Pause or Dock, pressed)."""
        self.hands = _now()

    def seen(self, status: str | None) -> None:
        """The card or the Atlas has read it: with no stop being answered, what it says may be out of date."""
        if (self.clean or {}).get("stop") is None:
            self._settle(status, status == "docked")

    def _begin(self) -> None:
        if self._task is not None and not self._task.done():
            return
        bus = getattr(self.hass, "bus", None)
        if self._unsub is None and hasattr(bus, "async_listen"):
            from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module's neighbours
            bk = beacon_for(self.vs)
            self._unsub = bus.async_listen(EVENT_CALL_SERVICE, bk._cb(lambda e: self.command() if bk.foreign(e) else None))
        self._task = self.hass.async_create_background_task(self._run(), "padspan_ha robovac home on an error")

    def cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None
        self._unlisten()

    def _unlisten(self) -> None:
        if callable(self._unsub):
            self._unsub()
        self._unsub = None

    def _open(self, by: str) -> dict:
        c = self._robot()["home_clean"] = {"by": by, "at": _now(), "seen": False, "stop": None}
        self.known, self.prev, self.room = True, None, ""
        self.hands = -math.inf                           # its own start is nobody's hand on it
        self.going_on = self.down = None
        self._tell(None)
        self._save()
        return c

    def _over(self) -> None:
        self.going_on = self.down = self.prev = None
        if self._robot().pop("home_clean", None) is not None:
            self._save()

    # ── the watch ──

    async def _run(self) -> None:
        while self.clean is not None or self.all_on:
            try:
                eng = vr.engine_now(self.hass, self.vs)
                if eng is None or not (eng.running or getattr(eng, "_starting", False)):
                    j = await self._read()
                    if j is not None:
                        await self._step(j, _now())
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — the watch goes on
                _quiet_error("robot_home:watch")
            stop = (self.clean or {}).get("stop") or {}
            await _sleep(IDLE_POLL_S if self.clean is None else FAST_S if stop.get("sent") and not stop.get("going") else POLL_S)
        self._task = None
        self._unlisten()

    async def _read(self) -> dict | None:
        try:
            return await vr.driver_for(self.hass, self.vs).beacon_job()
        except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError):
            return None                                  # read again in a moment; nothing is decided on no answer

    async def _pose(self) -> tuple[float, float] | None:
        """Where it stands, in metres of its own map, or None: it doesn't say."""
        drv = vr.driver_for(self.hass, self.vs)
        try:
            p = await drv.pose()
            lk = self.vs.data.get("link")
            per = drv.units_per_m(lk if isinstance(lk, dict) else None)
            return (float(p["x"]) / per, float(p["y"]) / per) if p else None
        except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError, KeyError, TypeError, ValueError):
            return None

    async def _step(self, j: dict, now: float) -> None:
        s, docked = j.get("status"), j.get("status") == "docked" or j.get("on_power") is True
        RM.fold(self.vs, j)                               # whose clean this is: robot_mark's one rule
        c = self.clean
        fresh, self.known = not self.known, True          # the first look since a restart
        if s == "manual_control":
            self.hands = now                              # driven by its maker's app remote
        if c is not None and c.get("stop") is None and not self._ours(c, s, j):
            self._over()                                  # the clean it watched is over
            c = None
        if c is None:
            self._settle(s, docked)
            if not (self.all_on and s == "cleaning" and j.get("kind") != "mapping"):
                return
            c = self._open("outside")
        stop = c.get("stop")
        if s in OUT and not docked and not c["seen"]:
            c["seen"] = True
            self._save()
        if now - c["at"] >= (RESTART_S if fresh else LIMIT_S):
            self._over()
        elif docked or (s == "idle" and stop is None):
            self._resting(c, stop, j, docked)
        elif stop is None:
            if s == "error":
                self._stopped(c, j, fresh, now)
            else:
                self._settle(s, False)
                self._place()
                if s == "paused":
                    self.prev = "out" if self._reading() else "paused"      # the Beacon program's own, or someone's
                else:
                    self.prev = "out"
        else:
            if fresh and stop["sent"]:
                stop["sent"], stop["at_sent"], self.at_send = 2, now, None   # a restart since: nothing more is sent
            elif fresh and s != "error" and not stop["left"]:
                stop["left"] = True                       # not as PadSpan left it: someone may have it
                self._tell("stands", stop)
            elif fresh and not stop["left"] and not (stop.get("reports") is True and "sure" in stop):
                stop["sure"] = RM.home_answers(self.vs)   # asked again: a robovac that doesn't report its job (S1), or a
                self._save()                              # stop saved without its answer (by 0.38.383)
            await self._answer(c, stop, s, now)

    def _resting(self, c: dict, stop: dict | None, j: dict, docked: bool) -> None:
        """Docked, or stopped out on the floor with no error: the clean over, or having a rest in the middle of it."""
        if stop is not None:
            if docked and stop["sent"]:
                self._tell("home", stop)
                vi.count_event(self.hass, "robot_home:got_home")
            c["stop"] = None
            self._save()
        self._settle(j.get("status"), docked)
        self.prev = "docked" if docked else "idle"
        if not self._ours(c, j.get("status"), j):
            self._over()

    def _ours(self, c: dict, s: str | None, j: dict) -> bool:
        """Is the clean it watches still going? PadSpan's: as long as it carries robot_mark's mark (whether a stop in it
        may be sent home is the stop's own answer, "sure"). Someone else's (robot.home_on_error_all): until it is at
        rest with no word that its job goes on; the next Cleaning opens anew."""
        if c["by"] == "padspan":
            return RM.padspans(self.vs)
        at_rest = s in ("docked", "idle") or j.get("on_power") is True
        return not (c["seen"] and at_rest and j.get("active") is not True)

    def _stopped(self, c: dict, j: dict, fresh: bool, now: float) -> None:
        if not c["seen"] or self.prev in ("docked", "idle"):
            return                                        # on its dock, or stopped by someone before it: not this clean's
        left = self.prev == "paused" or self.hands >= now - HANDS_S
        # Is it PadSpan's clean, sure (robot_mark.home_answers)? Asked once, here, and kept with the stop, so a stop
        # already being answered is answered to its end whatever its clean's mark does meanwhile (review of the round
        # after 0.38.383, B1); after a restart asked again only where the robovac doesn't report its job. Acted on
        # only where the send would be (_answer).
        c["stop"] = stop = {"at": now, "room": self.room, "error": str(j.get("error") or "")[:80], "sent": 0, "at_sent": None,
                            "left": left or fresh, "counted": False, "going": False, "told": False,
                            "sure": RM.home_answers(self.vs), "reports": (RM.mark(self.vs) or {}).get("flag") is True}
        self.going_on = self.down = None
        if fresh and not left:
            self._tell("stands", stop)
        self._save()

    def _not_sure(self, stop: dict) -> None:
        """Where it would be sent: not sure the clean is PadSpan's (after a restart, not yet shown to be the same job),
        and the switch for all cleans off. Never sent; it stands."""
        stop["left"] = True
        vi.count_event(self.hass, "robot_home:not_sure")
        self._tell("stands", stop)

    async def _answer(self, c: dict, stop: dict, s: str | None, now: float) -> None:
        if s == "cleaning" or (s == "moving" and not stop["sent"]):
            self.going_on = self.going_on or now
            if now - self.going_on >= WENT_ON_S:
                c["stop"], self.prev = None, "out"
                self._settle("cleaning", False)
                self._save()
            return
        self.going_on = None
        if self.hands >= stop["at"] - HANDS_S and not stop["left"]:
            stop["left"] = True
            self._save()
        if now - stop["at"] < ERROR_WAIT_S:
            return
        if not stop["counted"]:
            stop["counted"] = True
            vi.count_event(self.hass, "robot_home:error_seen")
        if not stop["sent"]:
            if not stop["left"] and s != "returning" and not (c["by"] != "padspan" and not self.all_on) and self._allowed():
                if c["by"] != "padspan" or self.all_on or stop.get("sure") is True:     # the switch read now
                    await self._send(stop, now)
                else:
                    self._not_sure(stop)
        elif not stop["going"]:
            await self._shows(stop, s, now)
        elif s in ("error", "paused", "idle"):
            self.down = self.down or now
            if now - self.down >= ERROR_WAIT_S and (self.trouble() or {}).get("what") != "again":
                self._tell("again", stop)
                vi.count_event(self.hass, "robot_home:stopped_again")
        else:
            self.down = None

    async def _shows(self, stop: dict, s: str | None, now: float) -> None:
        """A command was sent: on its way, sent once more, or said to need a hand."""
        here = await self._pose()
        self.at_send = self.at_send or here
        if here is not None and math.dist(here, self.at_send) >= MOVED_M:
            stop["going"] = True
            self._tell("going", stop)
            return
        waited = now - float(stop["at_sent"])
        if s in ("paused", "idle") and stop["sent"] == 1 and waited >= AGAIN_S and not stop["left"]:
            await self._send(stop, now)
        elif waited >= TELL_S and not stop["told"]:
            stop["told"] = True
            if here is None and s in ("returning", "moving"):
                stop["going"] = True                      # it doesn't say where it is: taken at its word
                self._tell("going", stop)
            elif stop["left"]:
                self._tell(None)                          # someone has it now
            else:
                vi.count_event(self.hass, "robot_home:no_move")
                self._tell("failed" if stop.get("lost") else "no_move", stop)

    async def _send(self, stop: dict, now: float) -> None:
        from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module's neighbours
        drv = vr.driver_for(self.hass, self.vs)
        if not drv.buttons().get("home"):
            stop["left"] = True                           # nothing more to try
            vi.count_event(self.hass, "robot_home:cannot")
            self._tell("cannot", stop)
            return
        self.at_send = await self._pose()
        stop.update(sent=stop["sent"] + 1, at_sent=now)
        if stop["sent"] == 1:
            vi.count_event(self.hass, "robot_home:sent")
        else:
            vi.count_event(self.hass, "robot_home:sent_again")
        self._tell("sent", stop)
        try:
            await drv.control("home", context=beacon_for(self.vs)._ctx())
            stop["lost"] = False
        except Exception:  # noqa: BLE001 — refused, or its answer lost: it may have gone all the same, so it is watched
            _quiet_error("robot_home:send")
            vi.count_event(self.hass, "robot_home:failed")
            stop["lost"] = True
        if self.hands >= now:
            stop["left"] = True                           # someone's command while this one was on its way

    # ── what it needs to know ──

    def _allowed(self) -> bool:
        """The Robot vacuum add-on, and the house's Robot Vacuum Import switch (as the Beacon program's own gate)."""
        from .robot_beacon import _switch_on  # noqa: PLC0415 — it imports this module's neighbours
        return vi.licensed(self.hass) and _switch_on(self.hass)

    def _reading(self) -> bool:
        bk = getattr(self.vs, "_beacon", None)
        return bk is not None and bk.holding()

    def _place(self) -> None:
        live = self.vs.live
        if isinstance(live, dict) and time.time() - float(live.get("ts") or 0) <= vi.LIVE_STALE_S:
            self.room = vi.room_of(self.hass, str(live.get("floor_id") or ""), live["x_m"], live["y_m"]) or self.room

    # ── what is said ──

    def _settle(self, status: str | None, docked: bool) -> None:
        """No stop being answered: cleaning again, or docked, clears what was said."""
        what = (self.trouble() or {}).get("what")
        if what is not None and (status == "cleaning" or (docked and what != "home")):
            self._tell(None)

    def _tell(self, what: str | None, stop: dict | None = None) -> None:
        robot = self._robot()
        if what is None and robot.pop("trouble", None) is None:
            return
        if what is not None:
            at = datetime.fromtimestamp(stop["at"], timezone.utc).replace(microsecond=0).isoformat()
            robot["trouble"] = {"at": at, "room": stop["room"], "error": stop["error"], "what": what}
        self._save()
        from .ws_robot_atlas import forget  # noqa: PLC0415 — it imports this module's neighbours
        forget(self.hass, getattr(self.vs, "robot_id", None))


def home_for(vs: vi.VacuumStore) -> HomeWatch:
    hw = getattr(vs, "_home", None)
    if hw is None:
        hw = vs._home = HomeWatch(vs)
    return hw


def note_sent(hass, vs, action: str) -> None:
    """One of PadSpan's own controls was sent (robot_beacon.note_sent). Never raises into the press."""
    try:
        vs = vs if vs is not None else hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM)
        if vs is not None and action in ("preset", "start"):
            home_for(vs).started()                        # robot_mark.start has marked the clean (robot_beacon.note_sent)
        elif vs is not None:
            home_for(vs).command()
    except Exception:  # noqa: BLE001 — the command was sent all the same
        _quiet_error("robot_home:note")


def seen(vs: Any, status: str | None) -> dict | None:
    """What there is to say of the robot's last stop (robot.trouble), its state just read. Never raises."""
    try:
        home_for(vs).seen(status)
        return home_for(vs).trouble()
    except Exception:  # noqa: BLE001 — the card's answer never fails for it
        _quiet_error("robot_home:seen")
        return None
