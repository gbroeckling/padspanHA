# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Every signal of a robot's clean, kept with where the robot was.

The owner, 2026-12-16: "improved logic and data collection". The Beacon improvement program (robot_beacon.py) kept the
moments the robot stood still, about a fifth of a clean, and one reading a receiver. But the robot knows where it is all
the way, and each receiver hears its tag several times in a few seconds. Replayed on one house's recorded cleans, readings
taken while driving placed the tag 1.0 m off where the program's stands placed it 1.5 m; and standing still, every packet
of 15 s placed it 0.8 m off where one packet a receiver placed it 1.6 m.

SignalLog listens from a clean's first minute to its last, pauses too, and keeps per receiver and BIN_S seconds how many
packets came and their mean. It is written beside the program's records (never into them: they are 50 MB of readings that
must not be pushed out), one small file a clean, the newest KEEP of them, every SAVE_EVERY_S while the clean goes on, so an
error or a restart costs a few minutes at most. Nothing here changes a position, a point or the robot's clean; nothing
leaves Home Assistant (the opt-in report counts files, robot_dwell:signal_kept)."""

from __future__ import annotations

import asyncio
import gzip
import json
import math
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .quiet_errors import note as _quiet_error
from .vacuum_sampler import StopSampler

BIN_S = 2.0                  # seconds a bin: a robot at 0.3 m/s drives 0.6 m
SAVE_EVERY_S = 300.0
KEEP = 40                    # cleans; about 150 kB each for two hours
MAX_BINS = 4 * 3600          # 8 hours
TAIL_MAX_S = 900.0
SUB = "signal"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


class SignalLog(StopSampler):
    """The tag's packets through one clean, per receiver and BIN_S seconds: {bin: {receiver: [packets, sum of RSSI]}}."""

    def __init__(self, hass, tag: str, t0: float, clock: Callable[[], float] = time.time) -> None:
        super().__init__(hass, tag)
        self.clock = clock
        self.t0 = float(t0)
        self.bins: dict[int, dict[str, list[float]]] = {}
        self.saved_at = float(t0)
        self.closed = False
        self.lock = asyncio.Lock()              # one save at a time: the last one never under an earlier one

    def stop(self) -> None:
        super().stop()
        self.closed = True

    def poll(self) -> None:
        if not self.closed:
            super().poll()

    def _add(self, src: str, rssi: Any, t: float | None = None) -> None:
        """t: when it was heard (monotonic), where the older once-a-poll reading found it later."""
        if self.closed or not src or src == "_unknown" or isinstance(rssi, bool) or not isinstance(rssi, (int, float)) \
                or not math.isfinite(rssi) or not -127 <= rssi < 0:
            return
        late = max(0.0, time.monotonic() - t) if isinstance(t, (int, float)) and not isinstance(t, bool) else 0.0
        b = int((self.clock() - late - self.t0) // BIN_S)
        if b < 0 or (b not in self.bins and len(self.bins) >= MAX_BINS):
            return
        c = self.bins.setdefault(b, {}).setdefault(str(src), [0, 0.0])
        c[0] += 1
        c[1] += float(rssi)

    def rows(self, since_s: float | None = None) -> tuple[list[str], list[list]]:
        """(the receivers, [[bin, [[receiver's place in the list, packets, mean RSSI], ...]], ...] oldest first);
        since_s: only bins that began this long after the clean did, or later."""
        first = 0 if since_s is None else int(max(0.0, since_s) // BIN_S)
        keep = {b: dict(v) for b, v in list(self.bins.items()) if b >= first}
        rx = sorted({s for v in keep.values() for s in v})
        ix = {s: i for i, s in enumerate(rx)}
        return rx, [[b, [[ix[s], int(n), round(tot / n, 1)] for s, (n, tot) in sorted(v.items())]]
                    for b, v in sorted(keep.items())]


def record(log: SignalLog, o: dict) -> dict:
    """A clean's file: its signal, the robot's track and what PadSpan showed, all in seconds from its start (t0)."""
    rx, rows = log.rows()
    return {"v": 1, "outing": o["id"], "t0": round(log.t0, 1), "floor_id": o.get("floor_id"), "frame": o.get("frame"),
            "bin_s": BIN_S, "mode": log.mode, "rx": rx, "rows": rows, "track": [list(p) for p in o.get("track") or []],
            "published": [list(p) for p in o.get("published") or []]}


def tail(log: SignalLog, o: dict, seconds: float, now: float) -> dict:
    """The last seconds of a clean going on, as record() has them."""
    since = now - log.t0 - min(TAIL_MAX_S, max(BIN_S, float(seconds)))
    rx, rows = log.rows(since)
    return {"outing": o["id"], "t0": round(log.t0, 1), "now": round(now, 1), "floor_id": o.get("floor_id"),
            "frame": o.get("frame"), "bin_s": BIN_S, "mode": log.mode, "rx": rx, "rows": rows,
            "track": [list(p) for p in o.get("track") or [] if p[0] >= since],
            "published": [list(p) for p in o.get("published") or [] if p[0] >= since]}


# ── the files (executor) ─────────────────────────────────────────────────────

def _dir(base: Path) -> Path:
    return Path(base) / SUB


def save_sync(base: Path, rec: dict) -> int:
    """One clean's file written whole (a new one beside it, then in its place), the oldest past KEEP let go. Its size."""
    if not _ID.match(str(rec.get("outing") or "")):
        raise ValueError("no outing")
    d = _dir(base)
    d.mkdir(parents=True, exist_ok=True)
    path, new = d / f"{rec['outing']}.json.gz", d / f"{rec['outing']}.json.gz.new"
    new.write_bytes(gzip.compress(json.dumps(rec, separators=(",", ":")).encode("utf-8"), 6))
    new.replace(path)
    files = sorted(d.glob("*.json.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[KEEP:]:
        old.unlink(missing_ok=True)
    return int(path.stat().st_size)


def save_clean(base: Path, log: SignalLog, o: dict) -> int:
    """record() and save_sync() in one go, off the event loop (rows() copies what it reads)."""
    return save_sync(base, record(log, o))


def list_sync(base: Path) -> list[dict]:
    """The cleans kept, newest first: {"outing", "at": when it was last written, "bytes"}."""
    out = []
    for p in _dir(base).glob("*.json.gz") if _dir(base).is_dir() else ():
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({"outing": p.name[:-len(".json.gz")], "at": int(st.st_mtime), "bytes": int(st.st_size)})
    return sorted(out, key=lambda x: x["at"], reverse=True)


def read_sync(base: Path, outing: str) -> dict | None:
    if not _ID.match(str(outing or "")):
        return None
    try:
        rec = json.loads(gzip.decompress((_dir(base) / f"{outing}.json.gz").read_bytes()))
    except (OSError, ValueError, EOFError):
        return None
    return rec if isinstance(rec, dict) else None


def start(hass, tag: str, t0: float, clock: Callable[[], float] = time.time) -> SignalLog | None:
    """Listening from now, or None: a clean without its signal is a clean as before."""
    try:
        log = SignalLog(hass, tag, t0, clock)
        log.start()
        return log
    except Exception:  # noqa: BLE001
        _quiet_error("robot_signal:start")
        return None
