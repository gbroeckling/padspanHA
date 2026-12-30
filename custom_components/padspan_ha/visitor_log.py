# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Different people in the house over the last 24 hours.

People in building (ws_occupancy) answers "how many now". At a party the
question is also "how many came": guests arrive and leave all evening, so no
single moment holds them all. Each occupancy estimate is noted here, and once
a minute one is made if nothing else asked (the sampler below).

What is kept, for a day (one file, VISITOR_LOG_STORE_KEY):
  known  {name: [first, last, unplaced]}: each known person the estimate
         counted home; unplaced: at some estimate no device of theirs placed
         them, so their phone was probably one of the rotating addresses.
  addrs  {address: {f, l, fp0, fp1, p, n, d}}: each rotating phone or watch
         address the estimate weighed (unclaimed, inside, two receivers:
         ws_occupancy._phone_candidates), first and last heard, its
         fingerprint then, the address it carries on from (p), whether one
         carries on from it (n), and whether its end was looked at (d).
  ticks  [[ts, known, devices, unplaced]], one a minute at most: the known
         people counted, the rotating addresses heard in the last DEAD_S (a
         phone's last address, still in the estimate's two minutes, is not
         two devices), and the known people no device of theirs placed.

A phone changes its address about every 15 minutes, so a day's addresses are
many times its phones. One phone is one CHAIN: when an address goes quiet and a
new one was first heard within LINK_S of that, with a fingerprint within
LINK_DBM, the new one carries on the old one's phone. A wrong link between two
guests' rotations changes nothing, as each still counts once; a guest outside
the receivers long enough to change address counts twice.

The count: known people, plus the people the phones and watches nobody claims
stand for, less the known people whose own phone was probably among them.
Nothing on the air tells a phone from its watch, and fingerprints cannot:
people side by side share one, so in a crowd a room is one cluster (a party of
50 in four rooms clustered to 5). So devices become people by a stated share:
the top of the range counts every device as a person (DEVICES_PER_PERSON_HIGH),
the estimate takes one guest in four wearing a watch as well, the bottom every
guest. Never below the most there were at once, by the same estimate's share.

Only what announces itself is heard: iPhones, Apple Watches and the fitness
watches ws_occupancy names. Android phones mostly stay silent, so their owners
are counted only when PadSpan knows them (a person, a phone key).
"""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, VISITOR_LOG_STORE_KEY
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable

_LOGGER = logging.getLogger(__name__)

DATA_VISITOR_LOG = "visitor_log"
_DATA_UNSUB = "_visitor_log_unsub"

WINDOW_S = 24 * 3600
MIN_TICK_S = 50.0      # estimates closer together than this add no tick (the Overview asks every 30 s)
SAMPLE_EVERY_S = 60    # the sampler makes an estimate when none came for this long
DEAD_S = 45.0          # an address not heard for this long has ended, when a look-alike has begun (from its
                       # own last advert, not the estimate's 120 s: waiting longer left every change of the
                       # last two minutes counted as one more phone, about eight at a party of fifty)
LINK_S = 180.0         # a new address first heard this soon after another ended can be that phone's next
LINK_EARLY_S = 30.0    # ... or this much before it: a phone heard every few seconds ends a little late
LINK_DBM = 15.0        # fingerprints this close (RMS dBm) at the change; looser than a cluster's 8, as
                       # the two are a tick apart and a receiver may hear only one of them
MAX_ADDRS = 20000      # a day by a busy street; the oldest go first
DEVICES_PER_PERSON_HIGH = 1.0   # the top of the range: every device a person
DEVICES_PER_PERSON = 1.25       # the estimate: one in four carries a watch as well
DEVICES_PER_PERSON_LOW = 2.0    # the bottom: everyone carries a watch as well
SAVE_DELAY_S = 300
FP_KEEP_S = 3600       # an address that ended this long ago links nothing more: its fingerprints go
_FIELDS = frozenset({"f", "l", "fp0", "fp1", "p", "n", "d"})


def _fp(prints: dict[str, Any]) -> dict[str, int]:
    """A fingerprint as kept: whole dBm, the four strongest receivers."""
    best = sorted(prints.items(), key=lambda kv: kv[1], reverse=True)[:4]
    return {str(k): int(round(float(v))) for k, v in best}


def _distance(a: dict[str, Any], b: dict[str, Any]) -> float:
    from .ws_occupancy import _fp_distance  # noqa: PLC0415
    return _fp_distance({k: float(v) for k, v in a.items()}, {k: float(v) for k, v in b.items()})


class VisitorLog:
    def __init__(self, hass: HomeAssistant | None) -> None:
        self.hass = hass
        self.store = Store(hass, 1, VISITOR_LOG_STORE_KEY) if hass is not None else None
        self.known: dict[str, list[Any]] = {}
        self.addrs: dict[str, dict[str, Any]] = {}
        self.ticks: list[list[Any]] = []

    # ── Keeping ─────────────────────────────────────────────────────────────

    async def async_load(self) -> None:
        if self.store is None:
            return
        data = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        if not isinstance(data, dict):
            return
        known, addrs, ticks = data.get("known"), data.get("addrs"), data.get("ticks")
        self.known = {str(k): list(v) for k, v in known.items()
                      if isinstance(v, list) and len(v) == 3} if isinstance(known, dict) else {}
        self.addrs = {str(k): v for k, v in addrs.items()
                      if isinstance(v, dict) and _FIELDS <= set(v)} if isinstance(addrs, dict) else {}
        self.ticks = [t for t in ticks if isinstance(t, list) and len(t) == 4
                      and all(isinstance(x, (int, float)) for x in t)] if isinstance(ticks, list) else []
        self._prune(time.time())

    def _data(self) -> dict[str, Any]:
        return {"known": self.known, "addrs": self.addrs, "ticks": self.ticks}

    def _save_later(self) -> None:
        if self.store is not None:
            self.store.async_delay_save(self._data, SAVE_DELAY_S)

    async def async_save_now(self) -> None:
        if self.store is not None:
            await self.store.async_save(self._data())

    async def async_clear(self) -> None:
        self.known.clear()
        self.addrs.clear()
        self.ticks.clear()
        await self.async_save_now()

    def last_tick(self) -> float:
        return float(self.ticks[-1][0]) if self.ticks else 0.0

    # ── Noting an estimate ──────────────────────────────────────────────────

    def note(self, people: list[dict[str, Any]], prints: dict[str, dict[str, float]],
             heard: dict[str, float], now: float | None = None) -> bool:
        """One occupancy estimate: who it counted home, and the rotating addresses
        it weighed ({address: {receiver: dBm}}) with when each was last heard
        (unix; an address missing is taken as heard now). False when it came too
        soon after the last one to be a tick of its own."""
        now = time.time() if now is None else float(now)
        if now - self.last_tick() < MIN_TICK_S:
            return False
        unplaced_now = 0
        for p in people:
            name = str(p.get("name") or "").strip()
            if not name:
                continue
            unplaced = not p.get("room") or bool(p.get("assumed"))
            unplaced_now += unplaced
            cur = self.known.get(name)
            if cur is None:
                self.known[name] = [now, now, unplaced]
            else:
                cur[1] = now
                cur[2] = bool(cur[2]) or unplaced
        devices = 0
        for addr, fp in prints.items():
            at = min(float(heard.get(addr, now)), now)
            devices += now - at <= DEAD_S
            rec = self.addrs.get(addr)
            if rec is None:
                self.addrs[addr] = {"f": at, "l": at, "fp0": _fp(fp), "fp1": _fp(fp), "p": None, "n": False, "d": False}
            elif at >= rec["l"]:
                rec["l"], rec["fp1"], rec["d"] = at, _fp(fp), False
        self._link(now)
        self.ticks.append([now, len(people), devices, unplaced_now])
        self._prune(now)
        self._save_later()
        return True

    def _link(self, now: float) -> None:
        """Each address that has ended hands its phone to the new address first
        heard around then whose fingerprint is closest, if close enough."""
        ended = sorted((a for a, r in self.addrs.items() if not r["d"] and now - r["l"] >= DEAD_S),
                       key=lambda a: self.addrs[a]["l"])
        if not ended:
            return
        open_ = [a for a, r in self.addrs.items() if r["p"] is None]
        for addr in ended:
            rec = self.addrs[addr]
            rec["d"] = True
            if rec["n"]:
                continue
            best, best_d = None, LINK_DBM
            for cand in open_:
                c = self.addrs[cand]
                if cand == addr or c["p"] is not None or c["f"] <= rec["f"] or c["l"] <= rec["l"]:
                    continue
                if not (rec["l"] - LINK_EARLY_S <= c["f"] <= rec["l"] + LINK_S):
                    continue
                d = _distance(rec["fp1"], c["fp0"])
                if d <= best_d:
                    best, best_d = cand, d
            if best is not None:
                self.addrs[best]["p"] = addr
                rec["n"] = True

    def _prune(self, now: float) -> None:
        cutoff = now - WINDOW_S
        self.known = {k: v for k, v in self.known.items() if float(v[1]) >= cutoff}
        self.ticks = [t for t in self.ticks if float(t[0]) >= cutoff]
        gone = [a for a, r in self.addrs.items() if float(r["l"]) < cutoff]
        if len(self.addrs) - len(gone) > MAX_ADDRS:
            out = set(gone)
            keep = sorted((a for a in self.addrs if a not in out), key=lambda a: self.addrs[a]["l"])
            gone += keep[:len(keep) - MAX_ADDRS]
        for a in gone:
            del self.addrs[a]
        # A day of a party is ~10,000 addresses: what the file keeps of each that
        # can link nothing more is its times and its link.
        for r in self.addrs.values():
            if r["d"] and now - float(r["l"]) > FP_KEEP_S and (r["fp0"] or r["fp1"]):
                r["fp0"], r["fp1"] = {}, {}

    # ── The answer ──────────────────────────────────────────────────────────

    def summary(self, now: float | None = None) -> dict[str, Any] | None:
        """Different people over the last 24 hours (or since the log began), or
        None before the first estimate."""
        now = time.time() if now is None else float(now)
        cutoff = now - WINDOW_S
        ticks = [t for t in self.ticks if float(t[0]) >= cutoff]
        if not ticks:
            return None
        self._link(now)
        known = sorted((k for k, v in self.known.items() if float(v[1]) >= cutoff),
                       key=lambda k: self.known[k][0])
        absorbed = sum(1 for k in known if self.known[k][2])
        live = {a: r for a, r in self.addrs.items() if float(r["l"]) >= cutoff}
        phones = sum(1 for r in live.values() if r["p"] is None or r["p"] not in live)

        def _others(devices: float, per: float, absorb: float) -> int:
            return max(0, int(devices / per + 0.5) - int(absorb))

        def _at_once(t: list[Any]) -> int:
            return int(t[1]) + _others(t[2], DEVICES_PER_PERSON, t[3])

        peak_tick = max(ticks, key=lambda t: (_at_once(t), -float(t[0])))
        peak = _at_once(peak_tick)
        others = _others(phones, DEVICES_PER_PERSON, absorbed)
        others_low = _others(phones, DEVICES_PER_PERSON_LOW, absorbed)
        others_high = _others(phones, DEVICES_PER_PERSON_HIGH, absorbed)
        estimate = max(peak, len(known) + others)
        return {
            "estimate": estimate,
            "low": min(estimate, len(known) + others_low),
            "high": max(estimate, len(known) + others_high),
            "known": known,
            "others": others,
            "others_low": others_low,
            "others_high": others_high,
            "phones": phones,
            "absorbed": absorbed,
            "peak": peak,
            "peak_at": float(peak_tick[0]),
            "since": max(cutoff, float(ticks[0][0])),
            "full_day": float(ticks[0][0]) - cutoff < 3600,
        }


def get_visitor_log(hass: HomeAssistant) -> VisitorLog | None:
    return hass.data.get(DOMAIN, {}).get(DATA_VISITOR_LOG)


async def async_setup_visitor_log(hass: HomeAssistant) -> None:
    """Load the day's log and start the sampler (once across reloads)."""
    from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
    from datetime import timedelta  # noqa: PLC0415

    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_DATA_UNSUB):
        return
    if dom.get(DATA_VISITOR_LOG) is None:
        log = VisitorLog(hass)
        await log.async_load()
        dom[DATA_VISITOR_LOG] = log

    async def _run(_now: Any = None) -> None:
        log = get_visitor_log(hass)
        if log is None or time.time() - log.last_tick() < SAMPLE_EVERY_S - 5:
            return
        try:
            from .ws_occupancy import compute_occupancy_estimate  # noqa: PLC0415
            await compute_occupancy_estimate(hass)
        except Exception as err:
            _quiet_error("visitor_log:sample")
            _LOGGER.debug("Visitor log sample failed: %s", err)

    dom[_DATA_UNSUB] = async_track_time_interval(hass, _run, timedelta(seconds=SAMPLE_EVERY_S))


async def async_stop_visitor_log(hass: HomeAssistant) -> None:
    dom = hass.data.get(DOMAIN, {})
    unsub = dom.pop(_DATA_UNSUB, None)
    if unsub is not None:
        unsub()
    log = dom.get(DATA_VISITOR_LOG)
    if log is not None:
        await log.async_save_now()
