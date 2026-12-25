# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The signal map at work in a house (positioning_signal_map, off until the owner turns it on).

- **The map** (signal_map.SignalMap) is made from everything kept (signal_evidence): the robots' cleans, the program's
  stands and dock readings, the owner's points. Made again in the executor when any of it, a room or a receiver's place
  changed: looked at every LOOK_S, made at most every REMAKE_S and never while a robot cleans (a clean is judged by what
  was known before it). A poll takes a new map at its start, so one poll never sees two.
- **Every packet.** For the house's own devices each receiver's packets of the last WINDOW_S are averaged. Until
  2026-12-16 a poll used one packet a receiver and let the others go: a robot standing still was placed 1.6 m off by one
  packet a receiver, 0.8 m by all those of 15 s. Where Home Assistant cannot give every packet (before 2026.10, or a
  receiver that is none of its Bluetooth adapters, as an ESPresense node), the poll's own reading is used.
- **The path** (signal_map.Path), one a device, a step a poll, worked out in the executor before the poll's own loop.

It speaks only where the map knows (speaks): enough evidence in the very room it names, the floor and the room clear, the
floor by this poll's reading alone too. It begins after two such polls and goes on through three less sure (Voice).
Everywhere else PadSpan's other methods answer exactly as they did."""

from __future__ import annotations

import copy
import logging
import math
import time
from collections import deque
from datetime import datetime
from pathlib import Path as FilePath
from typing import Any

from . import robot_beacon_score as S
from . import robot_signal as RSIG
from . import signal_evidence as SE
from .const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error
from .signal_map import Path, SignalMap, cells_of
from .vacuum_sampler import StopSampler

_LOGGER = logging.getLogger(__name__)

SETTING = "positioning_signal_map"
LOOK_S = 120.0
REMAKE_S = 600.0
WINDOW_S = 10.0
KEEP_S = 1800.0              # a device not heard this long starts afresh
EARS_S = 300.0               # an address not seen this long is listened to no more: phones change theirs every 15 minutes
DEVICES_MAX = 40
EARS_MAX = 2 * DEVICES_MAX
PACKETS_MAX = 160            # per receiver: 10 s of a 100 ms beacon and room to spare
KNOW_MIN = 0.5               # a good half-metre square of evidence 1.6 m off, in the room itself
KNOW_WELL = 2.0              # two right there
FLOOR_MIN = 0.8
ROOM_MIN, ROOM_LITTLE = 0.5, 0.8      # how sure of the room: where much was measured, and where little was
HEIGHT_M = 0.6               # between a robot's beacon and a pocket
BEGIN, HOLD, HOLD_S = 2, 3, 60.0      # polls, polls, seconds: Voice
CLEAN_MAX_S = 6 * 3600.0     # a robot left in an error or on pause is not cleaning for ever
STACKED = 0.5                # of a room, under or over rooms of the next floor it never measured: "Floor unsure"


def speaks(w: dict | None) -> bool:
    """Whether the map's answer stands: it was measured there, and it is sure of the floor and the room. Of the floor by
    this reading alone as well: along its path it can talk itself onto the one floor that was measured.

    Measured 2026-12-16 on one house's recorded cleans, as if it had no robot but n good minutes of calibration a room
    (today's methods where the map is silent; today alone: 2.6 m, the right room 50 %): one minute 2.2 m and 72 %, three
    1.7 m and 78 %. Asking KNOW_WELL everywhere, the map would have been silent in such a house."""
    if not w or w["know"] < KNOW_MIN or min(w["floor_p"], w["alone"]) < FLOOR_MIN:
        return False
    return w["room_p"] >= (ROOM_MIN if w["know"] >= KNOW_WELL else ROOM_LITTLE)


class Voice:
    """One device: whether its place is the map's to say. Poll by poll `speaks` goes back and forth where it is nearly
    sure, and every change showed the place of another method, 2.9 m away. So the map begins after BEGIN sure polls in a
    row on one floor and goes on through HOLD unsure ones there, and through polls with nothing to step with (a beacon
    that sends every 30 s), until HOLD_S after the last sure one. Measured 2026-12-16 on one house's recorded cleans: 97
    changes in 2,855 polls, none so; in made-up houses the wrong floor half as often."""

    def __init__(self) -> None:
        self.row = self.left = 0                         # sure polls in a row; unsure ones it may still go through
        self.sure_at = -math.inf
        self.sure_floor: int | None = None               # of the last sure poll
        self.floor: int | None = None                    # the one it speaks for
        self.said: dict | None = None                    # the last answer

    def hears(self, w: dict | None, t: float, answer: dict | None = None) -> dict | None:
        """What to show after this poll's step at time t (w None: there was nothing to step with), or None."""
        on = self.said is not None and self.left > 0 and t - self.sure_at <= HOLD_S
        if w is None:
            return self.said if on else None
        if speaks(w):
            self.row = self.row + 1 if w["floor"] == self.sure_floor else 1
            self.sure_at, self.sure_floor = t, w["floor"]
            if self.row >= BEGIN or (on and w["floor"] == self.floor):
                self.left, self.floor, self.said = HOLD + 1, w["floor"], answer
                return answer
            if on:                                       # sure of another floor, once: one look more before it goes there
                return self.said
            self.left = 0
            return None
        self.row = 0
        self.left = self.left - 1 if on and w["floor"] == self.floor else 0
        if self.left <= 0:
            self.said = None
            return None
        self.said = answer
        return answer


class Ears(StopSampler):
    """One address: every packet of the last seconds, per receiver."""

    def __init__(self, hass, address: str) -> None:
        super().__init__(hass, address)
        self.heard: dict[str, deque] = {}

    def _add(self, src: str, rssi: Any, t: float | None = None) -> None:
        if src and src != "_unknown" and isinstance(rssi, (int, float)) and not isinstance(rssi, bool) and -127 <= rssi < 0:
            self.heard.setdefault(str(src), deque(maxlen=PACKETS_MAX)).append((time.monotonic() if t is None else float(t), float(rssi)))


class SignalLocator:
    """The house's map and its devices' paths. Everything but _build and _run is called on the event loop."""

    def __init__(self, hass) -> None:
        self.hass = hass
        self.map: SignalMap | None = None
        self.floors: list[str] = []
        self.now: dict[str, dict] = {}                   # {device key: the answer of this poll, where it speaks}
        self._made: list[tuple[SignalMap, list[str]] | None] = []   # made beside the polls, for the next one to take
        self._paths: dict[str, tuple[Path, float]] = {}
        self._voices: dict[str, Voice] = {}
        self._turn = 0                                   # counts fresh starts: a step begun before one is not kept
        self._ears: dict[str, tuple[Ears, float]] = {}
        self._gives: set[str] = set()                    # the receivers that give every packet
        self.held_decided: dict[str, tuple[bool, bool]] = {}   # positioning_held_readings: held readings changed the
                                                         # floor, the room of this poll's step (_run)
        self._key: tuple | None = None
        self._looked = self._remade = -math.inf
        self._building = self._stepping = self._over = False
        self._files: dict[str, tuple[int, list]] = {}    # a clean's windows, by its file's time
        self._points: tuple | None = None                # (what the store counts, the points' hash)
        self._stacked: tuple | None = None               # (the map, its rooms stacked with ones it never measured)

    def on(self) -> bool:
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        return ((st.data if st else {}) or {}).get(SETTING) is True

    def stop(self) -> None:
        """PadSpan is being taken down: nothing listens any more, and nothing under way starts it again."""
        self._over = True
        self._forget()

    def fresh(self) -> None:
        """Every device's path from the start; the map stays."""
        self._paths, self._voices, self.now = {}, {}, {}
        self._turn += 1

    def rest(self) -> None:
        """The databases are suspended: it listens to nothing and says nothing until they are back."""
        for ears, _t in self._ears.values():
            ears.stop()
        self._ears = {}
        self.fresh()
        if not self.on():
            self._forget()

    def _forget(self) -> None:
        for ears, _t in self._ears.values():
            ears.stop()
        self.fresh()
        self._ears, self._made, self._files, self._gives = {}, [], {}, set()
        self.map, self._key, self._points, self._stacked = None, None, None, None
        self._looked = self._remade = -math.inf

    # ── the map ──────────────────────────────────────────────────────────────

    def look(self) -> None:
        """Every LOOK_S: is there anything new to learn from? Then the map is made again beside the polls."""
        t = time.monotonic()
        if self._building or self._over or t - self._looked < LOOK_S or t - self._remade < REMAKE_S:
            return
        self._looked, self._building = t, True
        self.hass.async_create_background_task(self._async_refresh(), "padspan_ha signal map")

    async def _async_refresh(self) -> None:
        try:
            from . import robot_beacon_store as BS  # noqa: PLC0415
            from . import robot_fleet  # noqa: PLC0415
            from .fabric_refresh import points_hash  # noqa: PLC0415
            from .robot_beacon import beacon_for  # noqa: PLC0415
            dom = self.hass.data.get(DOMAIN, {})
            model, cal = dom.get(DATA_MODEL), dom.get(DATA_CALIBRATION)
            if model is None:
                return
            geo, pos = dict(model.room_geometry_m() or {}), dict(model.scanner_positions_m() or {})
            docks, open_, cleaning = {}, set(), False
            for vs in robot_fleet.loaded(self.hass):
                if (o := beacon_for(vs).o) is not None:
                    open_.add(str(o.get("id") or ""))
                    cleaning = cleaning or time.time() - float(o.get("t_start") or 0.0) < CLEAN_MAX_S
                lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else {}
                d = lk.get("dock")
                if isinstance(d, dict) and isinstance(d.get("x_m"), (int, float)) and isinstance(d.get("y_m"), (int, float)):
                    docks[str(lk.get("floor_id") or "")] = (float(d["x_m"]), float(d["y_m"]))
            if cleaning and self.map is not None:
                return
            store = await BS.store_for(self.hass)
            files = [f for f in await self.hass.async_add_executor_job(RSIG.list_sync, store.dir) if f["outing"] not in open_]
            points = list(cal.data.get("points") or []) if cal is not None else []
            st = dom.get(DATA_SETTINGS)
            adjusted = frozenset(str(s) for s, v in ((getattr(st, "data", None) or {}).get("scanner_offsets") or {}).items() if v)
            seen = (getattr(cal, "_rf_changes", 0), len(points))
            if self._points is None or self._points[0] != seen:      # a pinned beacon's newest copy of its spot is no news
                self._points = (seen, await self.hass.async_add_executor_job(points_hash, points))
            key = (tuple((f["outing"], f["at"]) for f in files), int(store.data.get("rev") or 0), self._points[1],
                   repr(sorted(geo.items(), key=lambda g: str(g[0]))), repr(sorted(pos.items())),
                   repr(sorted(docks.items())), repr((model.floor_base_elevations_m(), model.floor_stack_index())),
                   tuple(sorted(adjusted)), tuple(sorted(cal.excluded_sources())) if cal is not None else ())
            if key == self._key:
                return
            self._remade = time.monotonic()
            records = await store.async_records(("pause", "still", "dock", "outing", "answer"))
            built = await self.hass.async_add_executor_job(
                self._build, geo, pos, model.floor_base_elevations_m(), model.floor_stack_index(), docks, store.dir, files,
                records, points, frozenset(key[-1]), adjusted, time.time())
            if self._over or not self.on():
                return
            self._key = key
            self._made = [built]
        except Exception:  # noqa: BLE001 — without a map the other methods answer, as before
            _quiet_error("signal_locator:refresh")
        finally:
            self._building = False

    def _build(self, geo: dict, pos: dict, bases: dict, stack: dict, docks: dict, base: FilePath, files: list, records: list,
               points: list, excluded: frozenset, adjusted: frozenset, now: float) -> tuple[SignalMap, list[str]] | None:
        """Executor: the evidence read and the map made. None with no room or no evidence. adjusted: the receivers with
        an adjustment, which a pinned beacon's points have in them: left out of those, all else is as heard. A robovac's
        clean only as far as its rule lets it be used (robot_beacon_score.drive_rule and refused: never what its tag was
        shown off for, nor its map check failed); a clean not written yet (one going) gives nothing."""
        floors = sorted({str(g.get("floor_id") or "") for g in geo.values() if isinstance(g, dict)} - {""}
                        | {str(p.get("floor_id") or "") for p in pos.values()} - {""}, key=lambda f: (stack.get(f, 0), f))
        ix = {f: i for i, f in enumerate(floors)}
        rooms = [(str(n), ix[str(g["floor_id"])], outline(g)) for n, g in sorted(geo.items(), key=lambda t: str(t[0]))
                 if isinstance(g, dict) and str(g.get("floor_id") or "") in ix and not str(g.get("floor_id")).startswith("__")]
        cells = cells_of(rooms)
        if not cells:
            return None
        data, outs, answers = S.split(records)
        mine: dict[str, list] = {}
        for r in data:
            mine.setdefault(str(r.get("outing") or ""), []).append(r)
        ev: list = []
        whole = set()
        for f in files:
            kept = self._files.get(f["outing"])
            if kept is None or kept[0] != f["at"]:
                rec = RSIG.read_sync(base, f["outing"]) or {}
                fl = str(rec.get("floor_id") or "")
                kept = (f["at"], SE.windows(rec, ix[fl], docks.get(fl)) if fl in ix else [])
                self._files[f["outing"]] = kept
            got = SE.from_clean(kept[1], S.drive_rule(outs.get(f["outing"]), mine.get(f["outing"], []), answers))
            if got:
                whole.add(f["outing"])
            ev += got
        self._files = {f["outing"]: self._files[f["outing"]] for f in files}
        ev += SE.from_stands(records, outs, answers, ix, whole) + SE.from_points(points, ix, now, _when, pos)
        if excluded or adjusted:
            ev = [(*e[:4], {r: v for r, v in e[4].items() if r not in excluded and not (r in adjusted and e[6].startswith("pinned:"))},
                   *e[5:]) for e in ev]
        if not ev:
            return None
        rx = {s: (float(p["x_m"]), float(p["y_m"]), ix[str(p["floor_id"])], float(p.get("z_m") or 2.0)) for s, p in pos.items()
              if s not in excluded and str(p.get("floor_id") or "") in ix and isinstance(p.get("x_m"), (int, float))
              and isinstance(p.get("y_m"), (int, float))}
        m = SignalMap(cells, rx, ev, [float(bases.get(f, 0.0)) for f in floors], HEIGHT_M, [int(stack.get(f, 0)) for f in floors])
        return (m, floors) if m.mu else None

    def unmeasured(self, room: str | None) -> list[dict[str, str]]:
        """The rooms right above and below a room the map measured that it never did, where they lie over or under most
        of it (SignalMap.unmeasured_stacked): [{"floor_id", "room"}], the floors a device shown in that room may be on
        as well (presence_coordinator._placed: "Floor unsure"). [] for any other room, and without a map."""
        m = self.map
        if m is None or not room:
            return []
        if self._stacked is None or self._stacked[0] is not m:
            self._stacked = (m, m.unmeasured_stacked(KNOW_MIN, STACKED))
        return [{"floor_id": self.floors[f], "room": r} for f, r in self._stacked[1].get(room, ())]

    # ── a poll ───────────────────────────────────────────────────────────────

    def _take(self) -> None:
        """The newest map made, from this poll on; a device's path goes on over it where the house's cells are the same.
        None: there is nothing left to make one from, and what the old one says is no longer so."""
        if not self._made:
            return
        built, floors = self._made.pop(), self.floors
        self._made = []
        self.map, self.floors = built or (None, [])
        if self.map is None or self.floors != floors:
            self.fresh()
        else:
            self._paths = {k: v for k, v in self._paths.items() if v[0].onto(self.map)}

    async def async_poll(self, devices: dict[str, tuple[set[str], dict[str, float]]]) -> None:
        """Before the poll's own loop: each own device's step. devices: {key: (its addresses now, this poll's reading)},
        or (..., {receiver: (the reading the smoothing holds, its age in seconds)}) with positioning_held_readings on.
        Leaves the answers that stand in `now`, and where held readings changed one, held_decided. Never raises."""
        self.now, self.held_decided = {}, {}
        if self._over or self._stepping:                 # a poll that overtook one still at it: that one's answers go
            return
        if not self.on():
            if self._ears or self._paths or self.map is not None or self._made:
                self._forget()
            return
        self._stepping = True
        try:
            self._take()
            self.look()
            t = time.monotonic()
            self._listen({a for adrs, *_q in devices.values() for a in adrs}, t)
            m, floors, turn = self.map, self.floors, self._turn
            if m is None or not devices:
                return
            jobs = []
            for key, (adrs, one, *held) in list(devices.items())[:DEVICES_MAX]:
                q = self._reading(adrs, t, one, held[0] if held else None)
                if len(q) >= 2:
                    path = self._paths.get(key)
                    bare = self._reading(adrs, t, one) if held else q
                    jobs.append((key, path[0] if path else Path(m), q, None if bare == q else bare))
            got = await self.hass.async_add_executor_job(self._run, jobs, t)
            if self._over or self._turn != turn:
                return
            stepped = {}
            for key, path, w, *bare in got:
                if bare and w is not None:
                    self.held_decided[key] = (bare[0] is None or bare[0]["floor"] != w["floor"],
                                              bare[0] is not None and bare[0]["room"] != w["room"])
                if path is None:
                    self._paths.pop(key, None)
                    self._voices.pop(key, None)
                else:
                    self._paths[key], stepped[key] = (path, t), w
            for key in devices:
                if key not in self._paths:
                    continue
                w = stepped.get(key)
                answer = None if w is None else {
                    "x_m": round(w["x"], 3), "y_m": round(w["y"], 3), "floor_id": floors[w["floor"]],
                    "nearest_room": w["room"], "confidence": round(w["room_p"] * w["floor_p"], 3)}
                if (says := self._voices.setdefault(key, Voice()).hears(w, t, answer)) is not None:
                    self.now[key] = says
            self._paths = {k: v for k, v in self._paths.items() if t - v[1] <= KEEP_S}
            self._voices = {k: v for k, v in self._voices.items() if k in self._paths}
        except Exception:  # noqa: BLE001
            _quiet_error("signal_locator:poll")
            self.now = {}
        finally:
            self._stepping = False

    @staticmethod
    def _run(jobs: list, t: float) -> list:
        """Executor: one step a device. A device whose step fails starts afresh; the others have theirs. Where held
        readings went into a reading (positioning_held_readings), the same step from the same path without them too:
        the place it would have given (or None), to tell whether a held reading decided the answer."""
        out = []
        for key, path, q, bare in jobs:
            try:
                # Two polls 5 s apart share half their packets: together they say what one of 10 s says.
                since = t - path.t if path.p is not None else WINDOW_S
                weight = min(1.0, max(0.1, since / WINDOW_S))
                other = copy.copy(path).step(t, bare, weight) if bare is not None else None
                out.append((key, path, path.step(t, q, weight), *((other,) if bare is not None else ())))
            except Exception:  # noqa: BLE001
                _quiet_error("signal_locator:step")
                out.append((key, None, None))
        return out

    def _listen(self, addresses: set[str], t: float) -> None:
        """Every packet of these addresses from now on; the ones not seen for EARS_S let go, and the longest unseen where
        there are too many."""
        for a in addresses & set(self._ears):
            self._ears[a] = (self._ears[a][0], t)
        new = sorted(addresses - set(self._ears))
        for a, (ears, seen) in sorted(self._ears.items(), key=lambda e: e[1][1]):
            if t - seen > EARS_S or (seen < t and len(self._ears) + len(new) > EARS_MAX):
                ears.stop()
                del self._ears[a]
        for a in new[:max(0, EARS_MAX - len(self._ears))]:
            ears = Ears(self.hass, a)
            ears.start()
            self._ears[a] = (ears, t)

    def _reading(self, addresses: set[str], t: float, one: dict[str, float],
                 held: dict[str, tuple[float, float]] | None = None) -> dict[str, float]:
        """Each receiver's mean over the last WINDOW_S, all the device's addresses together, with `one`, the poll's own
        reading, for the receivers that give no packets; `one` alone where too few were heard. held (positioning_held_
        readings): {receiver: (the reading the rest of positioning still holds, its age in seconds)}, taken for a
        receiver this reading has nothing of (no packet in the window, and no reading of its own where it gives none:
        one that gives packets and was heard only before the window has nothing else). Without them a receiver that reports
        every half minute, or in bursts, was missing from most readings, and the far receivers alone placed the device
        beside it, even on another floor."""
        acc: dict[str, list[float]] = {}
        for a in addresses:
            for src, dq in (self._ears[a][0].heard if a in self._ears else {}).items():
                self._gives.add(src)
                for at, v in reversed(dq):
                    if t - at > WINDOW_S:
                        break
                    s = acc.setdefault(src, [0, 0.0])
                    s[0] += 1
                    s[1] += v
        got = {**{s: v for s, v in one.items() if s not in self._gives}, **{s: tot / n for s, (n, tot) in acc.items()}}
        if held:
            got = {**{s: v for s, (v, _age) in held.items() if s not in got}, **got}
        return got if len(got) >= 2 else one


def outline(g: dict) -> list[tuple[float, float]]:
    """A room's outline in metres: its polygon, or its circle as one."""
    if g.get("type") == "circle":
        try:
            cx, cy, r = float(g["cx_m"]), float(g["cy_m"]), float(g["r_m"])
        except (KeyError, TypeError, ValueError):
            return []
        return [(cx + r * math.cos(math.pi * k / 12), cy + r * math.sin(math.pi * k / 12)) for k in range(24)]
    return [(float(p[0]), float(p[1])) for p in g.get("points_m") or []]


def _when(s: str) -> float | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
