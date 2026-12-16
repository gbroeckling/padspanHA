# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""A robot that stops on an error in a clean is sent home (the owner, 2026-12-15: "The vacuum should return home on an
error, not crash out in my closet").

    robot_home.home_for(vs)   the one watch of a vacuum store, started and stopped with it

Which cleans: one PadSpan started, always (note_sent, from the one place every PadSpan start passes: the robot's card,
an Atlas screen, a preset); one started anywhere else only with robot.home_on_error_all, off until the owner turns it on
(ws_vacuum.ws_vacuum_robot_home_set). A room location run sends its robot home itself (vacuum_run).

While such a clean goes its status is read every POLL_S. An error that lasts ERROR_WAIT_S (most errors of a second go by
themselves) is answered with the robot's own go-home command. On the owner's, "brush" cleared and it drove off within
10 s, but after "drop" it stood paused with no error until a second one: paused or idle without an error AGAIN_S after
the first, it is sent once more, never a third time. Not moving TELL_S after the last one, the owner is told it needs a
hand. Nothing is sent to a robot someone has: one they had paused, or gave a command to from HANDS_S before the error
on. A wheel hanging and a robot carried read the same ("drop"), so the wait is what keeps a lift of a few seconds out.

What happened, and the room where that is known, is kept in robot.trouble for the robot's card and the Atlas
(robovac_beacon_line.js troubleWords) until it cleans again. Counted as robot_home:<word> (telemetry.ROBOT_HOME_WORDS),
never with a room or the error's words.
"""

from __future__ import annotations

import asyncio
import math
import time
from datetime import datetime, timezone
from typing import Any

from .const import DOMAIN
from . import vacuum_import as vi
from . import vacuum_run as vr
from .quiet_errors import note as _quiet_error
from .util import AddressRefused

POLL_S = 5.0
IDLE_POLL_S = 30.0           # with robot.home_on_error_all on and no clean going
ERROR_WAIT_S = 30.0
AGAIN_S = 10.0
TELL_S = 45.0
HANDS_S = 15.0
START_S = 300.0              # a clean noted that has not shown by then is no clean
END_S = 600.0                # docked or idle this long: over (a clean goes home to empty or charge in between)
WENT_ON_S = 20.0             # cleaning again this long: the error was seen to
ACTIVE = ("cleaning", "moving", "returning", "paused", "manual_control")
EVENT_CALL_SERVICE = "call_service"


def _mono() -> float:
    return time.monotonic()


async def _sleep(s: float) -> None:
    await asyncio.sleep(s)


class HomeWatch:
    def __init__(self, vs: vi.VacuumStore) -> None:
        self.vs, self.hass = vs, vs.hass
        self.by: str | None = None             # who started the clean watched: "padspan", "outside"
        self.room = ""                         # the last room it was seen in
        self.hands = -math.inf                 # someone's own command, when
        self.handled = False                   # this stop was answered already: nothing more is sent until it cleans
        self._task: asyncio.Task | None = None
        self._unsub = None

    def _robot(self) -> dict:
        return self.vs.data.setdefault("robot", {"url": ""})

    @property
    def all_on(self) -> bool:
        return self._robot().get("home_on_error_all") is True

    def trouble(self) -> dict | None:
        t = self._robot().get("trouble")
        return t if isinstance(t, dict) else None

    # ── lifecycle ──

    def start(self) -> None:
        """With the store: a clean of PadSpan's watched when Home Assistant restarted is watched on."""
        if self._robot().get("home_watch") is True:
            self.by = "padspan"
            self.handled = self.trouble() is not None
        if self.by or self.all_on:
            self._begin(seen=self.by is not None)

    def started(self) -> None:
        """PadSpan has just started a clean."""
        self.by, self.handled, self.room = "padspan", False, ""
        self._robot()["home_watch"] = True
        self._robot().pop("trouble", None)
        self._save()
        self.cancel()
        self._begin()

    def command(self) -> None:
        """Someone's own command (or PadSpan's Pause or Dock, pressed)."""
        self.hands = _mono()

    def _begin(self, seen: bool = False) -> None:
        if self._task is not None and not self._task.done():
            return
        bus = getattr(self.hass, "bus", None)
        if self._unsub is None and hasattr(bus, "async_listen"):
            from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module's neighbours
            self._unsub = bus.async_listen(
                EVENT_CALL_SERVICE, beacon_for(self.vs)._cb(lambda e: self.command() if beacon_for(self.vs).foreign(e) else None))
        self._task = self.hass.async_create_background_task(self._run(seen), "padspan_ha robovac home on an error")

    def cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None
        if callable(self._unsub):
            self._unsub()
        self._unsub = None

    def _save(self) -> None:
        self.hass.async_create_task(self.vs.async_save())

    # ── the watch ──

    async def _read(self) -> dict | None:
        try:
            return await vr.driver_for(self.hass, self.vs).state()
        except (vr.RobotError, vr.RunRefused, AddressRefused, vi.VacuumImportError):
            return None                                  # read again in a moment

    def _run_busy(self) -> bool:
        eng = vr.engine_now(self.hass, self.vs)
        return bool(eng is not None and (eng.running or getattr(eng, "_starting", False)))

    def _reading(self) -> bool:
        bk = getattr(self.vs, "_beacon", None)
        return bk is not None and bk.holding()

    def _place(self) -> None:
        live = self.vs.live
        if isinstance(live, dict) and time.time() - float(live.get("ts") or 0) <= vi.LIVE_STALE_S:
            self.room = vi.room_of(self.hass, str(live.get("floor_id") or ""), live["x_m"], live["y_m"]) or self.room

    async def _run(self, seen: bool) -> None:
        t0, rest, went_on, held = _mono(), None, None, False
        while True:
            try:
                st = None if self._run_busy() else await self._read()
                s, now = (st or {}).get("status"), _mono()
                if s in ACTIVE:
                    seen, rest = True, None
                    self.by = self.by or "outside"
                    self._place()
                    held = s == "paused" and not self._reading()             # someone paused it
                    went_on = (went_on or now) if s == "cleaning" else None
                    if went_on is not None and now - went_on >= WENT_ON_S and (self.handled or self.trouble()):
                        self.handled = False
                        self._tell(None)
                elif s == "error" and seen and (st or {}).get("charging") is not True:
                    if not self.handled:
                        self.handled = True
                        await self._error(st, held)
                    elif (self.trouble() or {}).get("what") == "going":
                        self._tell("again")
                        vi.count_event(self.hass, "robot_home:stopped_again")
                elif s in ("docked", "idle"):
                    rest = rest or now
                    if s == "docked" and (self.trouble() or {}).get("what") in ("sent", "going"):
                        self._tell("home")
                        vi.count_event(self.hass, "robot_home:got_home")
                    if now - rest >= END_S if seen else now - t0 >= START_S:
                        self.by, self.handled, seen, t0, rest = None, False, False, now, None
                        if self._robot().pop("home_watch", None):
                            self._save()
                        if not self.all_on:
                            return
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 — the watch goes on
                _quiet_error("robot_home:watch")
            await _sleep(POLL_S if self.by else IDLE_POLL_S)

    async def _error(self, st: dict, held: bool) -> None:
        """One stop on an error, answered (the module docstring)."""
        t = _mono()
        while _mono() - t < ERROR_WAIT_S:
            await _sleep(POLL_S)
            now = await self._read()
            if now is not None and now.get("status") != "error":
                self.handled = False
                return
        vi.count_event(self.hass, "robot_home:error_seen")
        if held or self.hands >= t - HANDS_S:
            return
        why = str(st.get("error") or "")[:80]
        if not vr.driver_for(self.hass, self.vs).buttons().get("home"):
            vi.count_event(self.hass, "robot_home:cannot")
            self._tell("cannot", why)
            return
        if not await self._send():
            self._tell("failed", why)
            return
        vi.count_event(self.hass, "robot_home:sent")
        self._tell("sent", why)
        t, again, s = _mono(), False, None
        while _mono() - t < TELL_S:
            await _sleep(2.0)
            s = (await self._read() or {}).get("status")
            if s in ("returning", "moving", "docked"):
                self._tell("going")
                return
            if s in ("paused", "idle") and not again and _mono() - t >= AGAIN_S and self.hands < t:
                again = True
                if not await self._send():
                    break
                vi.count_event(self.hass, "robot_home:sent_again")
                t = _mono()
        if s == "cleaning":
            return                                        # it went on with its clean: _run clears what was said
        vi.count_event(self.hass, "robot_home:no_move")
        self._tell("no_move")

    async def _send(self) -> bool:
        from .robot_beacon import beacon_for  # noqa: PLC0415 — it imports this module's neighbours
        try:
            await vr.driver_for(self.hass, self.vs).control("home", context=beacon_for(self.vs)._ctx())
            return True
        except Exception:  # noqa: BLE001 — refused or not reachable: said on the card
            _quiet_error("robot_home:send")
            vi.count_event(self.hass, "robot_home:failed")
            return False

    def _tell(self, what: str | None, why: str | None = None) -> None:
        """What the card and the Atlas say (None: nothing any more). why: a new stop, its error in the robot's words."""
        robot = self._robot()
        if what is None:
            robot.pop("trouble", None)
        elif why is not None:
            robot["trouble"] = {"at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "room": self.room,
                                "error": why, "what": what}
        elif self.trouble() is not None:
            robot["trouble"] = {**robot["trouble"], "what": what}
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
            home_for(vs).started()
        elif vs is not None:
            home_for(vs).command()
    except Exception:  # noqa: BLE001 — the command was sent all the same
        _quiet_error("robot_home:note")
