# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Every advertisement of the tag on the robot while it stands at a run's stop.

bluetooth_live fills its sample buffer (vacuum_import.tag_samples) from
bluetooth.async_register_callback, which fires only when a device's
advertisement data CHANGES (developers.home-assistant.io, core/bluetooth/api;
habluetooth's manager drops identical packets). A fixed-payload beacon, the kind
stuck on the robot, then gives a few samples per receiver in 20 s, not the ~100
it sends (research, 2026-11-24). So during a stop, and only then:

  every   Home Assistant 2026.10 and newer: bluetooth.async_register_advertisement_callback
          (hass, callback, address) fires once per packet each scanner hears,
          unchanged or not (home-assistant/core PR #182916, api.py).
  poll    older: once a second, each scanner's own latest record of the tag
          (habluetooth scanners' discovered_devices_and_advertisement_data and
          discovered_device_timestamps), a sample counted only when its time is
          new, so one packet is never counted twice.

The buffer's own samples stay the fallback: per receiver, whichever path heard
more is used (StopSampler.merged).

timed=True (the Beacon improvement program's 90 s readings, robot_beacon.py):
each packet's (time, RSSI) is kept as well, up to TIMED_MAX a receiver, so the
reading can be cut into per-second bins. Runs never pass it, so they behave
exactly as before.

DeviceSampler (the iPhone app's walk, lidar_walk.py, 2026-12-23): the same
StopSampler, timed, on every address one device uses while it is sampled. A
phone sends from a private address that changes every 15 minutes or so (each
resolves with its IRK), so each address it is seen on gets a StopSampler of
its own, polled at the same POLL_S, and their packets are taken into one list
a receiver at every tick, in wall-clock seconds: a walk is minutes long, and
the buffer keeps only 32 readings an address (bluetooth_live).
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

MAX_SAMPLES = 200            # per receiver per stop (a 100 ms beacon over 35 s is ~350; plenty)
TIMED_MAX = 3000             # (time, RSSI) pairs per receiver per reading: a 100 ms beacon over 90 s is ~900
POLL_S = 1.0                 # poll() once a second, as every caller of StopSampler does


class StopSampler:
    """The tag's RSSI per receiver while the robot stands at one stop."""

    def __init__(self, hass, tag: str, timed: bool = False) -> None:
        self.hass = hass
        self.tag = str(tag or "").strip().upper()
        self.samples: dict[str, list[float]] = {}
        self.timed_on = bool(timed)
        self.timed: dict[str, list[tuple[float, float]]] = {}   # only filled when timed: (monotonic s, RSSI)
        self.mode = "buffer"                 # every | poll | buffer (only the buffer's own samples)
        self._unsub = None
        self._last: dict[str, Any] = {}      # scanner source -> the record time last counted

    def _add(self, src: str, rssi: Any, t: float | None = None) -> None:
        if not src or src == "_unknown" or not isinstance(rssi, (int, float)):
            return
        s = self.samples.setdefault(str(src), [])
        if len(s) < MAX_SAMPLES:
            s.append(float(rssi))
        if self.timed_on:
            tt = self.timed.setdefault(str(src), [])
            if len(tt) < TIMED_MAX:
                tt.append((float(t) if t is not None else time.monotonic(), float(rssi)))

    def _on_adv(self, service_info: Any) -> None:
        try:
            self._add(getattr(service_info, "source", ""), getattr(service_info, "rssi", None), time.monotonic())
        except Exception:  # noqa: BLE001 — a bad packet is no sample; never raise into HA's dispatch
            _quiet_error("vacuum_sampler:on_adv")

    def start(self) -> None:
        """Every packet where Home Assistant can give them; else polling (poll())."""
        try:
            from homeassistant.components import bluetooth  # noqa: PLC0415
            reg = getattr(bluetooth, "async_register_advertisement_callback", None)
            if reg is not None:
                self._unsub = reg(self.hass, self._on_adv, self.tag)
                self.mode = "every"
                return
        except Exception:  # noqa: BLE001 — no Bluetooth: the buffer's samples alone
            _quiet_error("vacuum_sampler:register")
        self.mode = "poll"

    def poll(self) -> None:
        """Once a second without the every-packet callback: each scanner's own
        latest record of the tag, counted when its time is new."""
        if self.mode != "poll":
            return
        try:
            from habluetooth import get_manager  # noqa: PLC0415
            manager = get_manager()
            scanners = list(manager.async_current_scanners()) if manager else []
        except Exception:  # noqa: BLE001 — no habluetooth: the buffer's samples alone
            _quiet_error("vacuum_sampler:manager")
            self.mode = "buffer"
            return
        for sc in scanners:
            try:
                src = str(getattr(sc, "source", "") or "")
                found = (getattr(sc, "discovered_devices_and_advertisement_data", None) or {})
                hit = next(((dev, adv) for a, (dev, adv) in found.items() if str(a).upper() == self.tag), None)
                if not src or hit is None:
                    continue
                stamps = getattr(sc, "discovered_device_timestamps", None) or {}
                when = next((v for a, v in stamps.items() if str(a).upper() == self.tag), None)
                if when is None or self._last.get(src) == when:
                    continue
                self._last[src] = when
                # The scanner's own stamp (habluetooth's monotonic time) where it gives a number.
                self._add(src, getattr(hit[1], "rssi", None), when if isinstance(when, (int, float)) else None)
            except Exception:  # noqa: BLE001 — one scanner that can't be read
                _quiet_error("vacuum_sampler:scanner")

    def stop(self) -> None:
        if self._unsub:
            try:
                self._unsub()
            except Exception:  # noqa: BLE001
                _quiet_error("vacuum_sampler:unregister")
            self._unsub = None

    def merged(self, buffered: list[dict]) -> list[dict]:
        """Per receiver, this stop's samples or the buffer's, whichever has more."""
        out: dict[str, list[float]] = {s: list(v) for s, v in self.samples.items()}
        for r in buffered or []:
            src, vals = str(r.get("source") or ""), list(r.get("rssi_samples") or [])
            if src and len(vals) > len(out.get(src, [])):
                out[src] = vals
        return [{"source": s, "rssi_samples": v} for s, v in sorted(out.items()) if v]


class DeviceSampler:
    """One device's packets per receiver while it is sampled: a timed StopSampler on each address `addresses()` names
    at a tick (the device's addresses as PadSpan's last poll saw them), each address kept to the end once seen. tick()
    once every POLL_S: new addresses start, every sampler is polled, and its packets move into `timed`, {receiver:
    [(unix time, RSSI)]}, so no sampler reaches its TIMED_MAX. pause() and stop() take in what the samplers hold first
    (drain), so the last second is never lost; a paused one keeps `timed` and starts again at its next tick, a stopped
    one never. Nothing here reads a key or names one."""

    def __init__(self, hass, addresses: Callable[[], Any]) -> None:
        self.hass = hass
        self._addresses = addresses
        self._by: dict[str, StopSampler] = {}
        self._seen: set[str] = set()
        self._mode = "none"
        self.timed: dict[str, list[tuple[float, float]]] = {}
        self.stopped = False
        self.paused = False

    def tick(self) -> None:
        if self.stopped:
            return
        self.paused = False
        try:
            now = {str(a).strip().upper() for a in self._addresses() or () if a}
        except Exception:  # noqa: BLE001 — no addresses this tick: the ones known go on
            _quiet_error("vacuum_sampler:device_addresses")
            now = set()
        for a in sorted(now - set(self._by)):
            sm = StopSampler(self.hass, a, timed=True)
            sm.start()
            self._by[a] = sm
            self._seen.add(a)
        self.drain()

    def drain(self) -> None:
        """Every sampler polled, and the packets it holds moved into `timed`."""
        wall = time.time() - time.monotonic()     # the samplers' monotonic stamps on the wall clock
        for sm in self._by.values():
            sm.poll()
            for src, pairs in sm.timed.items():
                if pairs:
                    self.timed.setdefault(src, []).extend((t + wall, r) for t, r in pairs)
                    pairs.clear()
            sm.samples.clear()

    @property
    def addresses(self) -> int:
        return len(self._seen)

    @property
    def mode(self) -> str:
        """every, poll or buffer: the best any of its samplers has (none yet: none); a paused one's as it last was."""
        modes = {sm.mode for sm in self._by.values()}
        return next((m for m in ("every", "poll", "buffer") if m in modes), self._mode)

    def _halt(self) -> None:
        self._mode = self.mode                    # kept for the answer once its samplers are gone
        self.drain()
        for sm in self._by.values():
            sm.stop()
        self._by = {}

    def pause(self) -> None:
        """Sampling stopped until the next tick, what was taken kept."""
        if not self.stopped and not self.paused:
            self._halt()
            self.paused = True

    def stop(self) -> None:
        if not self.stopped:
            self._halt()
            self.stopped = True


def samples_bucket(n: int) -> str:
    """A receiver's samples at one stop, in the opt-in report's closed words."""
    return "rx_samples_0_2" if n < 3 else "rx_samples_3_9" if n < 10 else "rx_samples_10_29" if n < 30 else "rx_samples_30_plus"
