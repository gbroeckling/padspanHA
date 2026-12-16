# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The signal map at work in a house (positioning_signal_map, off until the owner turns it on).

- **The map** (signal_map.SignalMap) is made from everything kept (signal_evidence): the robots' cleans, the program's
  stands and dock readings, the owner's points. Made again in the executor when any of it, a room or a receiver's place
  changed: looked at every LOOK_S, never in the middle of a poll.
- **Every packet.** For the house's own devices each receiver's packets of the last WINDOW_S are averaged. Until
  2026-12-16 a poll used one packet a receiver and let the others go: a robot standing still was placed 1.6 m off by one
  packet a receiver, 0.8 m by all those of 15 s. Where Home Assistant cannot give every packet (before 2026.10), the
  poll's own reading is used.
- **The path** (signal_map.Path), one a device, a step a poll, worked out in the executor before the poll's own loop.

It speaks only where the map knows (speaks): enough evidence in the very room it names, the floor and the room clear.
Everywhere else PadSpan's other methods answer exactly as they did."""

from __future__ import annotations

import logging
import math
import time
from collections import deque
from datetime import datetime
from pathlib import Path as FilePath
from typing import Any

from . import robot_signal as RSIG
from . import signal_evidence as SE
from .const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error
from .signal_map import Path, SignalMap, cells_of
from .vacuum_sampler import StopSampler

_LOGGER = logging.getLogger(__name__)

SETTING = "positioning_signal_map"
LOOK_S = 120.0
WINDOW_S = 8.0               # a poll is 5 to 10 s: what was heard since about the last one
KEEP_S = 1800.0              # a device not heard this long starts afresh
DEVICES_MAX = 40
PACKETS_MAX = 160            # per receiver: 8 s of a 100 ms beacon and room to spare
KNOW_MIN = 2.0               # two good half-metre squares of evidence near by, in the room itself
FLOOR_MIN = 0.8
ROOM_MIN = 0.5
HEIGHT_M = 0.6               # between a robot's beacon and a pocket


def speaks(w: dict | None) -> bool:
    """Whether the map's answer stands: it was measured there, and it is sure of the floor and the room."""
    return bool(w) and w["know"] >= KNOW_MIN and w["floor_p"] >= FLOOR_MIN and w["room_p"] >= ROOM_MIN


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
        self._paths: dict[str, tuple[Path, float]] = {}
        self._ears: dict[str, tuple[Ears, float]] = {}
        self._key: tuple | None = None
        self._looked = -math.inf
        self._building = False
        self._files: dict[str, tuple[int, list]] = {}    # a clean's evidence, by its file's time

    def on(self) -> bool:
        st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        return ((st.data if st else {}) or {}).get(SETTING) is True

    def stop(self) -> None:
        for ears, _t in self._ears.values():
            ears.stop()
        self._ears, self._paths, self.now = {}, {}, {}

    # ── the map ──────────────────────────────────────────────────────────────

    def look(self) -> None:
        """Every LOOK_S: is there anything new to learn from? Then the map is made again beside the polls."""
        if self._building or time.monotonic() - self._looked < LOOK_S:
            return
        self._looked, self._building = time.monotonic(), True
        self.hass.async_create_task(self._async_refresh())

    async def _async_refresh(self) -> None:
        try:
            from . import robot_beacon_store as BS  # noqa: PLC0415
            from . import robot_fleet  # noqa: PLC0415
            dom = self.hass.data.get(DOMAIN, {})
            model, cal = dom.get(DATA_MODEL), dom.get(DATA_CALIBRATION)
            if model is None:
                return
            geo, pos = dict(model.room_geometry_m() or {}), dict(model.scanner_positions_m() or {})
            docks = {}
            for vs in robot_fleet.loaded(self.hass):
                lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else {}
                d = lk.get("dock")
                if isinstance(d, dict) and isinstance(d.get("x_m"), (int, float)) and isinstance(d.get("y_m"), (int, float)):
                    docks[str(lk.get("floor_id") or "")] = (float(d["x_m"]), float(d["y_m"]))
            store = await BS.store_for(self.hass)
            files = await self.hass.async_add_executor_job(RSIG.list_sync, store.dir)
            points = list(cal.true_points() if hasattr(cal, "true_points") else (cal.data.get("points") or [])) if cal is not None else []
            key = (tuple((f["outing"], f["at"]) for f in files), int(store.data.get("rev") or 0), len(points),
                   getattr(cal, "_rf_changes", 0), repr(sorted(geo.items(), key=lambda g: str(g[0]))), repr(sorted(pos.items())),
                   repr(sorted(docks.items())), tuple(sorted(cal.excluded_sources())) if cal is not None else ())
            if key == self._key:
                return
            records = await store.async_records(("pause", "still", "dock", "outing"))
            built = await self.hass.async_add_executor_job(
                self._build, geo, pos, model.floor_base_elevations_m(), model.floor_stack_index(), docks, store.dir, files,
                records, points, frozenset(key[-1]), time.time())
            self._key = key
            if built is not None:
                self.map, self.floors = built
                self._paths.clear()                      # a path is over one map's cells
        except Exception:  # noqa: BLE001 — without a map the other methods answer, as before
            _quiet_error("signal_locator:refresh")
        finally:
            self._building = False

    def _build(self, geo: dict, pos: dict, bases: dict, stack: dict, docks: dict, base: FilePath, files: list, records: list,
               points: list, excluded: frozenset, now: float) -> tuple[SignalMap, list[str]] | None:
        """Executor: the evidence read and the map made. None with no room or no evidence."""
        floors = sorted({str(g.get("floor_id") or "") for g in geo.values() if isinstance(g, dict)} - {""}
                        | {str(p.get("floor_id") or "") for p in pos.values()} - {""}, key=lambda f: (stack.get(f, 0), f))
        ix = {f: i for i, f in enumerate(floors)}
        rooms = [(str(n), ix[str(g["floor_id"])], outline(g)) for n, g in sorted(geo.items(), key=lambda t: str(t[0]))
                 if isinstance(g, dict) and str(g.get("floor_id") or "") in ix and not str(g.get("floor_id")).startswith("__")]
        cells = cells_of(rooms)
        if not cells:
            return None
        ev: list = []
        for f in files:
            kept = self._files.get(f["outing"])
            if kept is None or kept[0] != f["at"]:
                rec = RSIG.read_sync(base, f["outing"]) or {}
                fl = str(rec.get("floor_id") or "")
                kept = (f["at"], SE.from_clean(rec, ix[fl], docks.get(fl)) if fl in ix else [])
                self._files[f["outing"]] = kept
            ev += kept[1]
        self._files = {f["outing"]: self._files[f["outing"]] for f in files}
        outs = {str(r.get("id")): r for r in records if r.get("kind") == "outing"}
        whole = {f["outing"] for f in files if self._files[f["outing"]][1]}
        ev += SE.from_stands(records, outs, ix, whole) + SE.from_points(points, ix, now, _when)
        if excluded:
            ev = [(*e[:4], {r: v for r, v in e[4].items() if r not in excluded}, *e[5:]) for e in ev]
        if not ev:
            return None
        rx = {s: (float(p["x_m"]), float(p["y_m"]), ix[str(p["floor_id"])], float(p.get("z_m") or 2.0)) for s, p in pos.items()
              if s not in excluded and str(p.get("floor_id") or "") in ix and isinstance(p.get("x_m"), (int, float))
              and isinstance(p.get("y_m"), (int, float))}
        m = SignalMap(cells, rx, ev, [float(bases.get(f, 0.0)) for f in floors], HEIGHT_M, [int(stack.get(f, 0)) for f in floors])
        return (m, floors) if m.mu else None

    # ── a poll ───────────────────────────────────────────────────────────────

    async def async_poll(self, devices: dict[str, tuple[set[str], dict[str, float]]]) -> None:
        """Before the poll's own loop: each own device's step. devices: {key: (its addresses now, this poll's reading)}.
        Leaves the answers that stand in `now`. Never raises."""
        self.now = {}
        if not self.on():
            if self._ears or self._paths:
                self.stop()
            return
        try:
            self.look()
            t = time.monotonic()
            self._listen({a for adrs, _q in devices.values() for a in adrs}, t)
            m = self.map
            if m is None or not devices:
                return
            jobs = []
            for key, (adrs, one) in list(devices.items())[:DEVICES_MAX]:
                q = self._reading(adrs, t) or one
                if len(q) >= 2:
                    path = self._paths.get(key)
                    jobs.append((key, path[0] if path else Path(m), q))
            got = await self.hass.async_add_executor_job(self._run, jobs, t)
            for key, path, w in got:
                self._paths[key] = (path, t)
                if speaks(w):
                    self.now[key] = {"x_m": round(w["x"], 3), "y_m": round(w["y"], 3), "floor_id": self.floors[w["floor"]],
                                     "nearest_room": w["room"], "confidence": round(w["room_p"] * w["floor_p"], 3)}
            self._paths = {k: v for k, v in self._paths.items() if t - v[1] <= KEEP_S}
        except Exception:  # noqa: BLE001
            _quiet_error("signal_locator:poll")
            self.now = {}

    @staticmethod
    def _run(jobs: list, t: float) -> list:
        return [(key, path, path.step(t, q)) for key, path, q in jobs]

    def _listen(self, addresses: set[str], t: float) -> None:
        for a in sorted(addresses):
            got = self._ears.get(a)
            if got is None:
                if len(self._ears) >= 2 * DEVICES_MAX:
                    continue
                ears = Ears(self.hass, a)
                ears.start()
                got = (ears, t)
            self._ears[a] = (got[0], t)
            got[0].poll()
        for a, (ears, seen) in list(self._ears.items()):
            if t - seen > KEEP_S:
                ears.stop()
                del self._ears[a]

    def _reading(self, addresses: set[str], t: float) -> dict[str, float]:
        """Each receiver's mean over the last WINDOW_S, all the device's addresses together; {} with too little."""
        acc: dict[str, list[float]] = {}
        for a in addresses:
            for src, dq in (self._ears[a][0].heard if a in self._ears else {}).items():
                for at, v in reversed(dq):
                    if t - at > WINDOW_S:
                        break
                    s = acc.setdefault(src, [0, 0.0])
                    s[0] += 1
                    s[1] += v
        return {s: tot / n for s, (n, tot) in acc.items()} if len(acc) >= 2 else {}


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
