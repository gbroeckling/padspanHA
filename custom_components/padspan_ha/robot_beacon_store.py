# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Where the Beacon improvement program keeps its readings (contracts §21.3).

- **Records**: `.storage/padspan_ha.robot_beacon_records/<YYYY-MM>.jsonl`, one
  JSON record per line (a pause, a dock reading, a natural still, an outing or
  an answer), appended and never rewritten, as capture_store does. The month is
  the record's UTC `ts` month. A torn last line from a crash is skipped on read.
- **The manifest**: a small Store (`padspan_ha.robot_beacon`) with no readings:
  the month files' sizes, the reached-floor raster, the survey cells, the
  visits, the reference cells, the last outings and counts,
  and per floor the cells its last seeding from a saved map added ("seeded").
  `rev` goes up on every write, so a results cache can key on it.
- **Retention**: 50 MB and 24 months, the oldest month first, never the
  current month.
- **Local only.** Nothing here is sent anywhere, and PadSpan's own backups do
  not carry it (it is not in ws_common._ALL_STORE_KEYS). An administrator can
  download it (robot_beacon_export pages through `async_read_month`).

It holds no name of a person and no address but the receivers' own source ids.
Nothing here writes calibration.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .capture_store import MAX_PAGE_BYTES, CaptureStore, build_header
from .const import DOMAIN, VERSION
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable

_LOGGER = logging.getLogger(__name__)

RECORD_DIR = "padspan_ha.robot_beacon_records"
STORE_KEY = "padspan_ha.robot_beacon"
SCHEMA = 1
DATA_STORE = "robot_beacon_store"      # hass.data[DOMAIN][DATA_STORE]: the BeaconStore, loaded on first use
MAX_BYTES = 50 * 1024 * 1024
MAX_MONTHS = 24
MAX_LINE = MAX_PAGE_BYTES              # a longer line could never be exported a page at a time
KINDS = ("pause", "dock", "still", "outing", "answer")
COUNTED = {"pause": "pauses", "dock": "docks", "still": "stills"}
_LOAD_LOCK = "_robot_beacon_store_lock"
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


def _now() -> float:
    return time.time()


def month_of(ts: float) -> str:
    return datetime.fromtimestamp(float(ts), timezone.utc).strftime("%Y-%m")


def _month_ix(month: str) -> int:
    y, m = month.split("-")
    return int(y) * 12 + int(m) - 1


def empty_manifest() -> dict[str, Any]:
    return {"v": SCHEMA, "rev": 0, "months": {}, "reached": {}, "survey": {}, "visits": {}, "reference": {},
            "outings": [], "counts": {"pauses": 0, "docks": 0, "stills": 0}, "seeded": {},
            # An added robot's own counts, by its id (robot_fleet.py): its card's; robot 1's are "counts" less these.
            "counts_by": {},
            # The cleans whose readings became calibration points, with each one's Undo (robot_beacon._add_points), and
            # the rules earlier cleans were last judged by, per robot (async_points_again). async_load keeps only what is
            # named here: until 2026-12-15 "added" was not, so a restart took every clean's Undo away.
            "added": {}, "judged": {}}


def _readable(d: Any) -> bool:
    return isinstance(d, dict) and isinstance(d.get("months", {}), dict)


class BeaconStore:
    """The month files and the manifest. Every disk call runs in the executor."""

    # capture_store's own line writer and page reader, reused (one path per job).
    _append_lines_sync = CaptureStore._append_lines_sync
    _read_lines_sync = CaptureStore._read_lines_sync

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, SCHEMA, STORE_KEY)     # the manifest ONLY, never a reading
        self.data: dict[str, Any] = empty_manifest()
        self._seg_dir = Path(hass.config.path(".storage", RECORD_DIR))
        self._lock = asyncio.Lock()
        self.points_lock = asyncio.Lock()      # readings going into calibration or out: one clean of one robot at a time

    @property
    def dir(self) -> Path:
        """Where the program's files are (robot_signal.py keeps its own beside them)."""
        return self._seg_dir

    # ── disk (executor) ───────────────────────────────────────────────────────

    def _path(self, month: str) -> Path:
        return self._seg_dir / f"{month}.jsonl"

    def _scan_sync(self) -> dict[str, int]:
        try:
            return {p.stem: int(p.stat().st_size) for p in self._seg_dir.glob("*.jsonl") if _MONTH_RE.match(p.stem)}
        except OSError:
            return {}

    def _count_sync(self, month: str) -> int:
        try:
            with open(self._path(month), encoding="utf-8") as fh:
                return sum(1 for line in fh if line.strip())
        except OSError:
            return 0

    def _write_sync(self, month: str, line: str) -> int:
        """One line appended (capture_store's writer); the file's size after it."""
        path = self._path(month)
        self._append_lines_sync(path, [line])
        return int(path.stat().st_size)

    def _unlink_sync(self, month: str) -> None:
        self._path(month).unlink(missing_ok=True)

    def _records_sync(self, months: list[str], kinds: tuple[str, ...] | None) -> list[dict]:
        out: list[dict] = []
        for month in months:
            try:
                fh = open(self._path(month), encoding="utf-8")
            except OSError:
                continue
            with fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue          # a torn line from a crash mid-append
                    if isinstance(rec, dict) and (kinds is None or rec.get("kind") in kinds):
                        out.append(rec)
        return out

    # ── the manifest ──────────────────────────────────────────────────────────

    async def async_load(self) -> None:
        loaded = await async_load_readable(self.store, _readable)
        data = empty_manifest()
        if isinstance(loaded, dict):
            for k, v in loaded.items():
                if k in data and isinstance(v, type(data[k])):
                    data[k] = v
            data["counts"] = {**empty_manifest()["counts"], **data["counts"]}
        # The files are the truth for their sizes: a crash between a line and the
        # manifest's save, or a file removed by hand, is put right here.
        on_disk = await self.hass.async_add_executor_job(self._scan_sync)
        months: dict[str, dict] = {}
        for month, size in sorted(on_disk.items()):
            old = data["months"].get(month) if isinstance(data["months"].get(month), dict) else None
            n = int(old["n"]) if old and int(old.get("bytes") or -1) == size else \
                await self.hass.async_add_executor_job(self._count_sync, month)
            months[month] = {"bytes": size, "n": n}
        data["months"] = months
        self.data = data

    async def _save(self) -> None:
        await self.store.async_save(self.data)

    async def async_save_manifest(self) -> None:
        """The engine changed the manifest (the raster, the survey, the visits,
        the outings): saved, and rev goes up."""
        async with self._lock:
            self.data["rev"] = int(self.data.get("rev") or 0) + 1
            await self._save()

    async_save = async_save_manifest       # the stores' common name: a floor's move and its Undo save the survey cells by it

    def months(self) -> list[str]:
        return sorted(self.data.get("months") or {})

    def bytes(self) -> int:
        return sum(int((v or {}).get("bytes") or 0) for v in (self.data.get("months") or {}).values())

    # ── records ───────────────────────────────────────────────────────────────

    async def async_append(self, rec: dict) -> bool:
        """One record as one line, then the manifest's counts, rev + 1, the
        retention and a save. False when it could not be written (counted)."""
        async with self._lock:
            try:
                line = json.dumps(rec, separators=(",", ":"), default=str)
                if len(line) > MAX_LINE:
                    raise ValueError(f"a beacon record of {len(line)} bytes is over {MAX_LINE}")
                month = month_of(rec["ts"])
                size = await self.hass.async_add_executor_job(self._write_sync, month, line)
            except Exception:  # noqa: BLE001 — a reading lost is the program's trouble, never the robot's
                _quiet_error("robot_beacon_store:write")
                return False
            m = self.data.setdefault("months", {}).setdefault(month, {"bytes": 0, "n": 0})
            m["bytes"] = size
            m["n"] = int(m.get("n") or 0) + 1
            key = COUNTED.get(str(rec.get("kind")))
            if key:
                counts = self.data.setdefault("counts", {})
                counts[key] = int(counts.get(key) or 0) + 1
                if rec.get("robot_id"):
                    # An added robot's own (robot_fleet.py): its card counts these; robot 1's are the rest.
                    mine = self.data.setdefault("counts_by", {}).setdefault(str(rec["robot_id"]), {})
                    mine[key] = int(mine.get(key) or 0) + 1
            self.data["rev"] = int(self.data.get("rev") or 0) + 1
            await self._prune()
            await self._save()
            return True

    async def _prune(self) -> None:
        """While over MAX_BYTES or holding a month MAX_MONTHS or more before the
        current one, the oldest month goes; the current month never."""
        current = month_of(_now())
        try:
            for month in self.months():
                over_age = _month_ix(current) - _month_ix(month) >= MAX_MONTHS
                if month >= current or not (over_age or self.bytes() > MAX_BYTES):
                    break
                await self.hass.async_add_executor_job(self._unlink_sync, month)
                self.data["months"].pop(month, None)
                _LOGGER.debug("Beacon readings of %s removed (retention)", month)
        except Exception:  # noqa: BLE001 — kept for the next write to try again
            _quiet_error("robot_beacon_store:prune")

    async def _read(self, fn: Any, *args: Any) -> Any:
        try:
            return await self.hass.async_add_executor_job(fn, *args)
        except Exception:  # noqa: BLE001 — an unreadable month reads as none
            _quiet_error("robot_beacon_store:read")
            return None

    async def async_read_month(self, month: str, offset: int = 0, limit: int = 500) -> dict:
        """One page of a month's lines, as robot_beacon_export sends it:
        {"lines", "offset", "total", "eof"}, capped at MAX_PAGE_BYTES (capture_store's page)."""
        if month not in (self.data.get("months") or {}):
            return {"lines": [], "offset": int(offset), "total": 0, "eof": True}
        page = await self._read(self._read_lines_sync, self._path(month), int(offset), int(limit))
        return page if isinstance(page, dict) else {"lines": [], "offset": int(offset), "total": 0, "eof": True}

    async def async_records(self, kinds: tuple[str, ...] | None = None, since: float = 0.0) -> list[dict]:
        """Every record of every month (or of these kinds), oldest month first. since: only the months from this
        time's on."""
        months = [m for m in self.months() if m >= month_of(since)] if since else self.months()
        out = await self._read(self._records_sync, months, kinds)
        return out if isinstance(out, list) else []


async def store_for(hass: HomeAssistant) -> BeaconStore:
    """The BeaconStore in hass.data, loaded on first use. Loading only reads."""
    dom = hass.data.setdefault(DOMAIN, {})
    st = dom.get(DATA_STORE)
    if isinstance(st, BeaconStore):
        return st
    async with dom.setdefault(_LOAD_LOCK, asyncio.Lock()):
        st = dom.get(DATA_STORE)
        if not isinstance(st, BeaconStore):
            st = BeaconStore(hass)
            await st.async_load()
            dom[DATA_STORE] = st
    return st


def new_id(prefix: str) -> str:
    """A record id: bo_ (outing), bp_ (pause), bd_ (dock), bs_ (still), ba_ (answer), then 8 hex."""
    return f"{prefix}_{os.urandom(4).hex()}"


def _h8(obj: Any) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:8]


def versions(hass: HomeAssistant, pc: Any, drv: Any) -> dict:
    """What "PadSpan's answer" meant for an outing (contracts §21.3.3
    "versions"), worked out once per outing: the PadSpan version, a hash of the
    positioning settings (capture_store.build_header's "set"), the calibration
    point count and hash, a hash of the receivers' offsets, the poll interval
    and the robot integration's version. adv_ms is the engine's, from the
    sampler's packets; mount is null (no setting for it yet)."""
    ui = getattr(pc, "update_interval", None)
    poll_s = float(ui.total_seconds()) if ui else None
    hdr = build_header(hass, pc, poll_s=poll_s or 5.0)
    cal = hdr.get("cal") or {}
    sets = hdr.get("set") or {}
    platform = str((getattr(drv, "prof", None) or {}).get("platform") or "")
    integ = (hass.data.get("integrations") or {}).get(platform) if platform else None
    ver = getattr(integ, "version", None)
    return {"padspan": VERSION, "settings": _h8(sets), "cal_n": int(cal.get("n") or 0),
            "cal": str(cal.get("sha1") or "")[:8], "offsets": _h8(sets.get("scanner_offsets") or {}),
            "poll_s": poll_s, "integration": str(ver) if ver is not None else None,
            "adv_ms": None, "mount": None}
