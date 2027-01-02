# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Different people in the house over the last 24 hours.

People in building (ws_occupancy) answers "how many now". At a party the
question is also "how many came": guests arrive and leave all evening, so no
single moment holds them all. Off by default (SETTING): the owner switches it
on for an event. While it is off nothing here runs and there is no file;
switching it off removes the file.

While on, each occupancy estimate is noted, and once a minute one is made if
nothing else asked (the sampler below). What is kept, for a day (one file,
VISITOR_LOG_STORE_KEY):
  known  {identity: {f, l, u, n, k, s}}: each known person the estimate
         counted home, by who they are (their person entity, else their
         phone's key, hashed), not by the name shown: first and last counted,
         u: at some estimate no device of theirs placed them (their phone was
         probably one of the rotating addresses), n: the name shown, k: the
         keys of the PadSpan phones that were theirs, each a one-way hash
         (_key_hash: an IRK phone's key holds its IRK), s: home while counting
         settled after it was switched on (SETTLE_S).
  addrs  {address: {f, l, fp0, fp1, p, n, d, h[, w]}}: each rotating phone or watch
         address the estimate weighed (unclaimed, inside, two receivers:
         ws_occupancy._phone_candidates), first and last heard, its
         fingerprint at the start (grown over FP0_GROW_S) and at the last
         tick, the address it carries on from (p), whether one carries on from
         it (n), whether its linking is over (d), and whether it is the
         household's own (h: heard while counting settled after it was
         switched on, or carried on from one that was), and the other address
         of its pair (w: one device sending two at once, _pair), when it has one.
  ticks  [[ts, known, devices, unplaced, 0, building, household]], one a
         minute at most: the known people counted, the devices heard then (one
         per chain, the household's and those not yet judged left out), the
         known people no device of theirs placed, a field no longer kept (it
         held the old lower end's devices heard all along), the count of the
         building then (People in building: Live Aboard's timeline,
         timeline()), and the household's devices heard then. A file from
         before keeps four, five or six; they still load (four or five draw no
         timeline, and without the seventh the household's devices heard are
         not known, so they count as none).
  started  when counting was switched on.

A phone changes its address about every 15 minutes, so a day's addresses are
many times its phones. One phone is one CHAIN: when an address goes quiet and a
new one was first heard within LINK_S of that, with a fingerprint within
LINK_DBM, the new one carries on the old one's phone. Whether an address has
gone quiet is judged only at a tick, on what was heard then, and only once
PadSpan has listened DEAD_S since it started. Each tick links as many ended
addresses as it can (a matching, the closest fingerprints breaking ties). A
wrong link between two guests' rotations changes nothing, as each still counts
once; a guest outside the receivers long enough to change address counts twice.
A device that comes and goes (a Mac, an iPad, a watch on its charger: a new
address at every wake) is followed across its silences too: _come_back. Some
of its wakes still link to nothing, so the day's count runs high and rises on
its own; the answer is a range (summary). Two addresses of a PAIR (first and
last heard together, one fingerprint: a device sending two streams at once)
are one device everywhere it counts.

While counting is on, this log also makes People in building's count
(ws_occupancy): by devices, not rooms. Nothing on the air tells a phone from
its watch, and fingerprints cannot: people side by side share one, so in a
crowd a room is one cluster (a crowd in a few rooms read one person for each
room with strangers in it). So the count is the devices heard at once
(devices plus household, one per chain, a pair one), less the HOUSE'S OWN
LEVEL, the devices that are there with nobody visiting, less two for each
known person no device of theirs placed (OWN_DEVICES: their phone and watch
may be among them), by
the scale below, plus the known people. Its level is the median of its last LEVEL_S of
minutes, so a device heard one minute and not the next does not move it.

The house's own level is a level, not a list: the household's marks do not
last (a Mac, an iPad or a watch on its charger takes a new address at each
wake, a household member's watch leaves and comes back, and some of those
never link back: at the first house they ran on, every mark was gone within
hours of switching on, and a day later every household device counted as a
guest's). So it is the devices heard at once at the house's quiet times: the
BACKGROUND_Q-lowest of the day's quarter-hours (each its median) with as many
of the known people home as now, which takes in the marked devices while their
marks last and the same devices after their chains break, and a household
member's watch once they are home, and is not raised by an event that fills
most of the day, an outage or a restart's first minutes. While the marks last
they are used too: the devices beyond them, beyond their own level, when that
is fewer. Right after switching on, it is what
was heard while counting settled, as the switch asks.

Only what announces itself is heard: iPhones, Apple Watches and the fitness
watches ws_occupancy names. Android phones mostly stay silent, and in a crowd
bodies take in the rest, so no count of devices reaches a crowd by itself: at
the first house a big evening raised the devices heard at once by about a
third of its guests. So beyond the house's own noise each device heard
stands for SCALE people, from what is known of the phones and watches guests
carry and how often a crowd lets two receivers hear them (the constant says
where from); within the noise a device is as heard (below it, a change is the
house's own devices coming and going, and scaled it would raise a quiet
house). A count the owner recorded of how many are here now (Record the real
count), at the busiest of its moments in the day, takes SCALE's place: one
scale, the count now and the day's both ends. It is kept with the count, so
once it has left the day it still scales the next event as it happens.

The day's range: how many came. At least: the most in the building that held
for HELD_S (a device that wakes for ten minutes never holds), never below the
count now or a real count the owner recorded. Up to: the people who came by
the count's rises, each rise after it had fallen (people who came after others
had left) and none under the house's own noise, at least the lower end; or,
once the owner has recorded how many came in all, that count and whoever the
rises say came after it. A count of how many came never scales: no way of
counting a night's total from rotating addresses is proven, and the rises'
guess at who left and came back (at a dance, bodies and a crowd stepping out
at midnight dip the count too) would go into every minute's count.
Neither counts a chain of addresses, so a phone whose chain breaks every 45
minutes is still one device at each minute, and a house that adds a few
devices an hour on its own (wakes that link to nothing) does not rise. People
leaving while others arrive, in the same quarter of an hour, are not seen: the
real number can be above the top, and a count of how many came says by how
much.
"""

from __future__ import annotations

import bisect
import hashlib
import logging
import math
import statistics
import time
from collections import deque
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DATA_SETTINGS, DOMAIN, VISITOR_LOG_STORE_KEY
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable

_LOGGER = logging.getLogger(__name__)

SETTING = "visitors_24h_enabled"
DATA_VISITOR_LOG = "visitor_log"
_DATA_UNSUB = "_visitor_log_unsub"
_DATA_BUILDING = "_visitor_log_building"   # the last estimate's count while counting is on (building_now)
# What of the day the live snapshot carries for Live Aboard's people chip and card (building_now).
DAY_ON_THE_SNAPSHOT = ("at_least", "up_to", "since", "full_day", "most", "most_at",
                       "scale", "scale_by", "scale_count", "scale_at", "total", "total_at")

WINDOW_S = 24 * 3600
MIN_TICK_S = 50.0      # estimates closer together than this add no tick (the Overview asks every 30 s)
SAMPLE_EVERY_S = 60    # the sampler makes an estimate when none came for this long
DEAD_S = 45.0          # an address not heard for this long has ended, when a look-alike has begun (from its
                       # own last advert, not the estimate's 120 s: waiting longer left every change of the
                       # last two minutes counted as one more phone, about eight at a party of fifty)
LINK_S = DEAD_S + SAMPLE_EVERY_S   # a new address first heard this soon after another ended can be that
                       # phone's next, and the ended one waits this long for it: its silence plus the one tick
                       # by which its next address's first-heard time is late. Longer (180 s), a guest leaving
                       # by the door took the next one arriving through it, about 7 % of a party's devices
LINK_EARLY_S = 30.0    # ... or this much before it: a phone heard every few seconds ends a little late
LINK_DBM = 15.0        # fingerprints this close (RMS dBm) at the change; looser than a cluster's 8, as
                       # the two are a tick apart and a receiver may hear only one of them
FP0_GROW_S = 120.0     # a new address's first fingerprint takes in the receivers that first hear it this long
                       # (the estimate's own window, ws_occupancy.PHONE_AD_MAX_AGE_S): at first sight it is
                       # often heard by fewer of them than the old address it carries on
ADDRESS_CHANGE_S = 900.0   # a phone keeps one address about this long
RESTART_GAP_S = ADDRESS_CHANGE_S   # silence while PadSpan was not listening (a restart) is not silence, up to one
                       # address change: past that, the next address heard is no longer its next
SETTLE_S = ADDRESS_CHANGE_S   # after switching on, what is heard this long is the household's: in one address
                       # change every device there shows itself, a phone heard all along at once, one that
                       # wakes now and then (a Mac, an iPad, a watch on its charger) when it next wakes
SETTLED_S = DEAD_S + LINK_S + 2 * SAMPLE_EVERY_S   # a tick's devices can change this long (links, claims)
JUDGED_S = LINK_S + SAMPLE_EVERY_S   # a new address counts from this old: by then a tick has given it its
                       # hand-over and its chance to be a device that comes and goes (_come_back)
TIMELINE_STEP_S = 300  # the day's timeline (timeline()) goes in buckets this long: 289 for a day, each its busiest minute
LEVEL_S = TIMELINE_STEP_S   # the building's count at a minute: the median of the devices heard over this long
QUARTER_S = ADDRESS_CHANGE_S   # the house's own level and the day's rises go by quarter-hours (each its median) ...
QUARTER_TICKS = 8      # ... of at least this many ticks (half of one): a restart's or the clock's part of one says little
BACKGROUND_Q = 0.10    # the house's own level: this far up its quarter-hours. A tenth of a day (2.4 h) may be an outage,
                       # a restart's first minutes or the household away, and an event under nine tenths of the day,
                       # or most of a young log after a quiet start, does not become the house's own
QUIET_Q = 0.25         # the house's own noise is measured in its quiet quarter-hours: those up to this far up them ...
NOISE_MADS = 3.0       # ... this many times the spread of their minutes (the median distance from the quarter-hour's
                       # median: an event's own rises never widen it, as they would the changes from one quarter-hour
                       # to the next in a log switched on just before guests came) ...
NOISE_MIN = 3.0        # ... and never under this many devices: a person carries up to about three that announce
                       # themselves (a phone, a watch, a tablet), so a visitor's set is never multiplied. A rise under it
                       # is not somebody arriving, and the scale goes only beyond it (a quiet house's own devices coming
                       # and going, and a visitor's few, stay as heard)
HELD_S = ADDRESS_CHANGE_S   # the day's lower end: the most the count held for this long (a wake of ten minutes never does)
# Which quiet devices a device back may be (VisitorLog._come_back): one that has come back more than once (for a
# new address nothing carried on), or also an address heard on its own or one that has come back once (for a
# device that has just shown it comes and goes).
TAKES_BACK, TAKES_LONE_OR_BACK = 0, 1
HEADCOUNT_NEAR_S = 120.0   # a real count of how many are here now is this log's when a tick was this close to it
MAX_ADDRS = 20000      # a day by a busy street; the oldest go first
DEVICES_PER_PERSON = 1.25       # within the house's own noise a device is as heard: one in four carries a watch as well
# Beyond it, with no real count, the people each device heard stands for. Of a guest's devices only an iPhone and an
# Apple Watch announce themselves under the rule ws_occupancy hears by (stock Android phones send no steady advert
# with a maker's number); in a packed crowd bodies and pockets cut what two receivers hear. Per adult guest at a
# Canadian house party: iPhone 0.57 (0.48-0.68), Apple Watch 0.15 (0.09-0.21) (StatCounter Canada, Dec 2026; Leger,
# Wearables 2024; CIRP), each heard in a given minute with a chance of 0.5-0.9 in a pocket in a crowd, 0.9-0.98 in a
# quiet house (Martin et al. 2019: iPhone Nearby 200+ a minute, locked or not): about 0.5 heard devices a guest
# (0.35-0.65), so 2 people a device (1.5-2.9). Estimates, not measured at a party, and they move with the crowd's age
# (the iPhone share is 74 % at 18-29, 40 % at 45-60, US): a real count takes over (the research notes "Bluetooth crowd
# counting device shares", 2027-01: device_ownership.md 7, ble_advertising.md "Upshot").
SCALE, SCALE_LOW, SCALE_HIGH = 2.0, 1.5, 2.9
SCALE_COUNTED_ERR = 0.22   # a scale from one real count is good to about this much: one headcount gave 22 % at a 2015
                           # motor show, seven 19 %; across venues the factor runs 1.15-5.03 (crowd_counting_methods.md 3)
OWN_DEVICES = 2        # a known person no device of theirs placed may be this many of the devices heard (a phone and a
                       # watch nobody claims): taken off, so they are not a second person
PAIR_S = 2.0           # two addresses of one device sending two at once: first heard and last heard this close ...
PAIR_DBM = 4.0         # ... and their fingerprints this close (one radio, heard alike by every receiver). Judged
                       # once both have ended: in a crowd every address new at a tick is first heard within a
                       # second or two of the others, and side by side guests share a fingerprint
SAVE_DELAY_S = 300
FP_KEEP_S = 3600       # an address that ended this long ago links nothing more: its fingerprints go, but a
                       # device's last address keeps its last for the day (a device asleep longer wakes to it)


def enabled(hass: Any) -> bool:
    st = (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(DATA_SETTINGS)
    return bool(st and (st.data or {}).get(SETTING))


def _fp(prints: dict[str, Any]) -> dict[str, int]:
    """A fingerprint as kept: whole dBm, the four strongest receivers."""
    best = sorted(prints.items(), key=lambda kv: kv[1], reverse=True)[:4]
    return {str(k): int(round(float(v))) for k, v in best}


def _distance(a: dict[str, Any], b: dict[str, Any]) -> float:
    from .ws_occupancy import _fp_distance  # noqa: PLC0415
    return _fp_distance({k: float(v) for k, v in a.items()}, {k: float(v) for k, v in b.items()})


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _print_ok(x: Any) -> bool:
    return isinstance(x, dict) and all(isinstance(k, str) and _num(v) for k, v in x.items())


def _addr_ok(r: Any) -> bool:
    return (isinstance(r, dict) and _num(r.get("f")) and _num(r.get("l"))
            and _print_ok(r.get("fp0")) and _print_ok(r.get("fp1"))
            and (r.get("p") is None or isinstance(r.get("p"), str))
            and (r.get("w") is None or isinstance(r.get("w"), str))
            and all(isinstance(r.get(k), bool) for k in ("n", "d", "h")))


def _known_ok(v: Any) -> bool:
    return (isinstance(v, dict) and _num(v.get("f")) and _num(v.get("l")) and isinstance(v.get("u"), bool)
            and isinstance(v.get("n"), str) and isinstance(v.get("k"), list)
            and all(isinstance(k, str) for k in v["k"]) and isinstance(v.get("s"), bool))


def _devices(t: list[Any]) -> int:
    """The devices nobody claims heard at a tick, the household's too (a tick
    from before the household's was kept: the others alone)."""
    return int(t[2]) + (int(t[6]) if len(t) > 6 else 0)


def _counts_of(headcounts: Any) -> list[tuple[float, int, bool]]:
    """The real counts the owner recorded, [(unix, people[, came])], as
    (unix, people, came), in time order; one not as written is left out."""
    out = []
    for c in headcounts or ():
        if isinstance(c, (list, tuple)) and len(c) in (2, 3) and _num(c[0]) and _num(c[1]) and c[1] > 0:
            out.append((float(c[0]), int(c[1]), len(c) == 3 and bool(c[2])))
    return sorted(out)


def _rises(levels: list[float], noise: float) -> float:
    """The fewest arrivals a run of levels can mean: each rise, from the last
    fall's bottom (from none at first) to the next top; a fall or a rise under
    `noise` is noise, not people leaving or coming."""
    total, bottom, top, rising = 0.0, 0.0, 0.0, True
    for e in levels:
        if rising:
            if e > top:
                top = e
            elif e < top - noise:
                total, bottom, rising = total + top - bottom, e, False
        elif e < bottom:
            bottom = e
        elif e > bottom + noise:
            top, rising = e, True
    return total + (top - bottom if rising else 0.0)


def _key_hash(key: str) -> str:
    """A phone's key as the log keeps it: one way, as only sameness is needed
    (an IRK phone's key holds its IRK, and the file goes into Home
    Assistant's backups while counting is on)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def _identity(p: dict[str, Any]) -> tuple[str, str, set[str]]:
    """Who a counted person is (their person entity, else their phone's key,
    else the name shown), the name shown, and their phones' keys, hashed."""
    name = str(p.get("name") or "").strip()
    keys = {_key_hash(str(k)) for k in (p.get("keys") or ()) if k}
    ident = str(p.get("entity_id") or "")
    if not ident and keys:
        ident = "key:" + sorted(keys)[0]
    if not ident and name:
        ident = "name:" + name
    return ident, name, keys


def _assign(cost: list[list[float]]) -> list[int]:
    """The least-cost assignment of rows to columns (rows <= columns): the
    Hungarian method. Returns each row's column."""
    n, m = len(cost), len(cost[0])
    inf = float("inf")
    u, v = [0.0] * (n + 1), [0.0] * (m + 1)
    p, way = [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv, used = [inf] * (m + 1), [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], inf, 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while j0:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
    out = [-1] * n
    for j in range(1, m + 1):
        if p[j]:
            out[p[j] - 1] = j - 1
    return out


def _most_links(rows: list[str], cols: list[str], dist: dict[tuple[str, str], float]) -> list[tuple[str, str]]:
    """As many (row, column) pairs from `dist` as can be made, each row and
    column at most once; among those, the least total distance."""
    if not dist:
        return []
    rset, cset = {r for r, _c in dist}, {c for _r, c in dist}
    rs, cs = [r for r in rows if r in rset], [c for c in cols if c in cset]
    # A link is worth more than any sum of distances, so the count comes first.
    worth = LINK_DBM * (min(len(rs), len(cs)) + 1) + 1.0
    cost = [[dist[(r, c)] - worth if (r, c) in dist else 0.0 for c in cs] for r in rs]
    flip = len(rs) > len(cs)
    if flip:
        cost = [list(col) for col in zip(*cost)]
    out = []
    for i, j in enumerate(_assign(cost)):
        pair = (rs[j], cs[i]) if flip else (rs[i], cs[j])
        if pair in dist:
            out.append(pair)
    return out


def _find(up: dict[str, str], a: str) -> str:
    """The device an address is joined to (_join), by its first address."""
    top = a
    while up.get(top, top) != top:
        top = up[top]
    while a != top:
        up[a], a = top, up[a]
    return top


def _join(up: dict[str, str], recs: dict[str, Any], a: str, b: str) -> None:
    """a and b are one device: its first address (the earlier first heard) stands for it."""
    x, y = _find(up, a), _find(up, b)
    if x == y:
        return
    if (float(recs[y]["f"]), y) < (float(recs[x]["f"]), x):
        x, y = y, x
    up[y] = x


class VisitorLog:
    def __init__(self, hass: HomeAssistant | None) -> None:
        self.hass = hass
        self.store = Store(hass, 1, VISITOR_LOG_STORE_KEY) if hass is not None else None
        self.known: dict[str, dict[str, Any]] = {}
        self.addrs: dict[str, dict[str, Any]] = {}
        self.ticks: list[list[Any]] = []
        self.started: float | None = None
        self.listen_from: float | None = None   # this run's first tick that heard anything: silence before it
                                                # is not silence
        self._mark = False                      # what is heard while settling (SETTLE_S) is the household's
        self._save_unsub: Any = None

    # ── Keeping ─────────────────────────────────────────────────────────────

    def start(self, now: float) -> None:
        """Counting switched on: an empty log from now, and what is heard while
        it settles (SETTLE_S) is the household's own."""
        self.known.clear()
        self.addrs.clear()
        self.ticks.clear()
        self.started = float(now)
        self._mark = True

    async def async_load(self) -> None:
        if self.store is None:
            return
        data = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        if not isinstance(data, dict):
            return
        known, addrs, ticks = data.get("known"), data.get("addrs"), data.get("ticks")
        # A row that is not as written is left out, the rest kept.
        self.known = {str(k): v for k, v in known.items() if _known_ok(v)} if isinstance(known, dict) else {}
        self.addrs = {str(k): v for k, v in addrs.items() if _addr_ok(v)} if isinstance(addrs, dict) else {}
        # Four fields from before the old lower end's (heard) was kept, five from before the building's, six from
        # before the household's devices heard, seven since.
        self.ticks = [t for t in ticks if isinstance(t, list) and len(t) in (4, 5, 6, 7)
                      and all(_num(x) for x in t)] if isinstance(ticks, list) else []
        self.started = float(data["started"]) if _num(data.get("started")) else None
        self._prune(time.time())

    def _data(self) -> dict[str, Any]:
        return {"known": self.known, "addrs": self.addrs, "ticks": self.ticks, "started": self.started}

    def _save_later(self) -> None:
        """Saved once within SAVE_DELAY_S of a change. Not Store.async_delay_save:
        that restarts its wait on every call, and a tick a minute against five
        minutes never saved (telemetry._persist_counters has the same)."""
        if self.store is None or self._save_unsub is not None:
            return
        try:
            from homeassistant.helpers.event import async_call_later  # noqa: PLC0415
            hass, store = self.hass, self.store

            # A callback: Home Assistant runs a plain function given to
            # async_call_later in a worker thread, where creating a task is refused.
            @callback
            def _due(_now: Any = None) -> None:
                self._save_unsub = None
                hass.async_create_task(store.async_save(self._data()))
            self._save_unsub = async_call_later(hass, SAVE_DELAY_S, _due)
        except Exception as err:
            self._save_unsub = None
            _quiet_error("visitor_log:save")
            _LOGGER.debug("Visitor log save not set: %s", err)

    def _cancel_save(self) -> None:
        unsub, self._save_unsub = self._save_unsub, None
        if callable(unsub):
            unsub()

    async def async_save_now(self) -> None:
        self._cancel_save()
        if self.store is not None:
            await self.store.async_save(self._data())

    async def async_remove(self) -> None:
        self._cancel_save()
        self.known.clear()
        self.addrs.clear()
        self.ticks.clear()
        self.started = None
        if self.store is not None:
            await self.store.async_remove()

    def last_tick(self) -> float:
        return float(self.ticks[-1][0]) if self.ticks else 0.0

    # ── Noting an estimate ──────────────────────────────────────────────────

    def note(self, people: list[dict[str, Any]], prints: dict[str, dict[str, float]],
             heard: dict[str, float], now: float | None = None, claimed: Any = (), building: Any = None,
             headcounts: Any = (), kept: Any = None) -> bool:
        """One occupancy estimate: who it counted home, and the rotating addresses
        it weighed ({address: {receiver: dBm}}) with when each was last heard
        (unix; an address missing is taken as heard now). `claimed`: the
        addresses PadSpan has recognised as a known phone's, which are nobody
        else's even when an earlier tick took one as a stranger's (it hears a
        phone's new address up to a poll before it knows whose it is).
        `building`: the count of the building, kept with the tick for the
        timeline; none given, this log's own (summary's building, by
        `headcounts` and `kept` as there). False when it came too soon after
        the last one to be a tick of its own."""
        now = time.time() if now is None else float(now)
        if now - self.last_tick() < MIN_TICK_S:
            return False
        if self.listen_from is None and prints:
            # Silence counts from the first tick that hears anything: after a
            # restart the receivers can take minutes to deliver again.
            self.listen_from = now
        mark = self._mark and (not self.ticks or now - float(self.started or now) <= SETTLE_S)
        self._mark = mark
        for addr in [a for a in claimed if a in self.addrs]:
            self._drop(addr)
        unplaced_now = 0
        for p in people:
            ident, name, keys = _identity(p)
            if not ident:
                continue
            own = self._fold(ident, keys)
            unplaced = not p.get("room") or bool(p.get("assumed"))
            cur = self.known.get(own)
            if cur is None:
                cur = self.known[own] = {"f": now, "l": now, "u": unplaced, "n": name, "k": sorted(keys), "s": mark}
            else:
                cur["l"], cur["u"] = now, cur["u"] or unplaced
                if own == ident:            # a phone counted as its person keeps the person's name
                    cur["n"] = name or cur["n"]
                cur["k"] = sorted(set(cur["k"]) | keys)
            # One home when counting began: their phone, if unplaced, is among
            # the household's devices already left out.
            unplaced_now += unplaced and not cur["s"]
        for addr, fp in prints.items():
            if addr in claimed:
                continue
            at = min(float(heard.get(addr, now)), now)
            rec = self.addrs.get(addr)
            if rec is None:
                self.addrs[addr] = {"f": at, "l": at, "fp0": _fp(fp), "fp1": _fp(fp),
                                    "p": None, "n": False, "d": False, "h": mark}
                continue
            if now - rec["f"] <= FP0_GROW_S:
                # Receivers it lacked are added; what it had stays as first heard,
                # beside the old address's last.
                rec["fp0"] = _fp({**fp, **rec["fp0"]})
            if at > rec["l"]:
                rec["l"], rec["fp1"], rec["d"] = at, _fp(fp), False
        self._link(now)
        # A new address nothing has carried on, LINK_S after it was first
        # heard: perhaps a device that comes and goes, awake longer this time.
        since = self.last_tick()
        self._come_back([a for a, r in self.addrs.items()
                         if r["p"] is None and since - LINK_S < r["f"] <= now - LINK_S], TAKES_BACK, now)
        tick = [now, len(people), 0, unplaced_now, 0, 0, 0]
        self.ticks.append(tick)
        self._count_devices(now, self._pair(now))
        if _num(building):
            tick[5] = int(building)
        else:
            crowd = self._crowd(now, headcounts, kept)
            tick[5] = crowd["building"] if crowd else len(people)
        self._prune(now)
        self._save_later()
        return True

    def _fold(self, ident: str, keys: set[str]) -> str:
        """The identity a person is kept under: a phone counted on its own
        before Home Assistant said its person was home (a person named after
        the phone) is that person, once the phone is known to be theirs."""
        if ident.startswith("key:"):
            owner = next((i for i, v in self.known.items()
                          if not i.startswith("key:") and keys & set(v["k"])), None)
            return owner or ident
        for k in keys:
            alone = self.known.pop("key:" + k, None)
            if alone is None:
                continue
            cur = self.known.get(ident)
            if cur is None:
                self.known[ident] = alone
            else:
                cur["f"], cur["l"] = min(cur["f"], alone["f"]), max(cur["l"], alone["l"])
                cur["u"], cur["s"] = cur["u"] or alone["u"], cur["s"] or alone["s"]
                cur["k"] = sorted(set(cur["k"]) | set(alone["k"]))
        return ident

    def _drop(self, addr: str) -> None:
        """An address recognised as a known phone's leaves the log; what it
        was linked to is open again."""
        rec = self.addrs.pop(addr)
        prev = self.addrs.get(rec["p"]) if rec["p"] else None
        if prev is not None:
            prev["n"], prev["d"] = False, False
        for r in self.addrs.values():
            if r["p"] == addr:
                r["p"] = None
            if r.get("w") == addr:
                del r["w"]

    def _link(self, now: float) -> None:
        """At a tick: each address that has ended hands its phone to a new
        address first heard around then with a close fingerprint, as many as
        can be linked. One with no successor yet waits LINK_S for one."""
        listen = self.listen_from if self.listen_from is not None else now

        def _end(r: dict[str, Any]) -> float:
            return self._end(r, listen)

        ended = []
        for a, r in self.addrs.items():
            if r["d"] or not self._ended(r, now, listen):
                continue
            if r["n"]:
                r["d"] = True
            else:
                ended.append(a)
        if not ended:
            return
        lo = min(float(self.addrs[a]["l"]) for a in ended) - LINK_EARLY_S
        hi = max(_end(self.addrs[a]) for a in ended) + LINK_S
        heads = [a for a, r in self.addrs.items() if r["p"] is None and lo <= r["f"] <= hi]
        dist: dict[tuple[str, str], float] = {}
        for a in ended:
            rec = self.addrs[a]
            for c in heads:
                cr = self.addrs[c]
                if c == a or cr["f"] <= rec["f"] or cr["l"] <= rec["l"]:
                    continue
                if not (rec["l"] - LINK_EARLY_S <= cr["f"] <= _end(rec) + LINK_S):
                    continue
                d = _distance(rec["fp1"], cr["fp0"])
                if d <= LINK_DBM:
                    dist[(a, c)] = d
        back = set()        # first addresses of devices that have just shown they come and go
        for a, c in _most_links(ended, heads, dist):
            self._carry(a, c)
            if self._went_quiet(self.addrs[a], self.addrs[c]):
                back.add(self._first(a))
        for a in ended:
            rec = self.addrs[a]
            if not rec["n"] and now - _end(rec) > LINK_S:
                # Gone quiet with nothing carrying it on: its device has shown it
                # comes and goes, whatever ticks fell in its silences (judged at
                # the ticks alone, the household's Mac waking twice in quick
                # succession stayed a device of its own for the day).
                rec["d"] = True
                back.add(self._first(a))
        self._come_back(sorted(back), TAKES_LONE_OR_BACK, now)

    @staticmethod
    def _end(r: dict[str, Any], listen: float) -> float:
        """When an address went quiet: silence while PadSpan was not listening
        (a restart) is not silence, up to RESTART_GAP_S."""
        last = float(r["l"])
        return max(last, listen) if listen - last <= RESTART_GAP_S else last

    def _ended(self, r: dict[str, Any], now: float, listen: float) -> bool:
        """Whether an address has ended: quiet DEAD_S. One last heard before
        this run listened (a restart) gets what a new address gets, its
        silence plus a tick: the receivers deliver again over the first
        ticks, not all at the first."""
        return now - self._end(r, listen) >= (LINK_S if float(r["l"]) < listen else DEAD_S)

    def _carry(self, a: str, c: str) -> None:
        """c carries on a's device."""
        rec, cr = self.addrs[a], self.addrs[c]
        cr["p"] = a
        cr["h"] = cr["h"] or rec["h"]
        rec["n"], rec["d"] = True, True

    def _first(self, a: str) -> str:
        """The first address of a's device."""
        seen = {a}
        while self.addrs[a]["p"] in self.addrs and self.addrs[a]["p"] not in seen:
            a = self.addrs[a]["p"]
            seen.add(a)
        return a

    def _went_quiet(self, prev: dict[str, Any], nxt: dict[str, Any]) -> bool:
        """Whether a device went quiet between two of its addresses: at the
        last tick before the next was first heard, the one before had not been
        heard for DEAD_S. A phone in a pocket never does: at each change its
        next address is heard at once. (A first-heard time is the freshest
        advert at the first tick that hears it, up to a tick late, so the two
        times alone take an ordinary change for a silence.)"""
        i = bisect.bisect_left(self.ticks, float(nxt["f"]), key=lambda t: float(t[0])) - 1
        return i >= 0 and float(self.ticks[i][0]) - float(prev["l"]) > DEAD_S

    def _came_back(self, a: str, times: int = 1) -> bool:
        """Whether a's device has gone quiet and come back (_went_quiet), at
        least `times` times."""
        seen = {a}
        r = self.addrs[a]
        while r["p"] in self.addrs and r["p"] not in seen:
            seen.add(r["p"])
            prev = self.addrs[r["p"]]
            if self._went_quiet(prev, r):
                times -= 1
                if times <= 0:
                    return True
            r = prev
        return False

    def _come_back(self, firsts: list[str], takes: int, now: float) -> None:
        """Devices first heard out of silence (each by its first address):
        each is a device that comes and goes, back where it went quiet, if one
        did there (a fingerprint within LINK_DBM, the closest; quiet before it
        began). Such a device (a Mac, an iPad, a watch on its charger) takes a
        new address each time it wakes: at the first house this was on, one
        woke every one to six minutes with two addresses at once, each heard
        for seconds, sometimes for ten minutes, and each wake more than LINK_S
        after the last counted as one more device: the day climbed with nobody
        arriving.
        Which quiet devices they may be (`takes`):
          TAKES_BACK: one that has gone quiet and come back more than once
            (_came_back), for a new address nothing carried on in its time to
            be, which may be a guest arriving: once is a guest's phone in a
            pocket for a minute, or a guest's chain gone quiet when they left
            and taken for an earlier one, a guest's and not a pattern;
          TAKES_LONE_OR_BACK: also an address heard on its own (first heard
            carrying on nothing, gone quiet with nothing carrying it on) or one
            that came back once, for a device that has just shown it comes and
            goes: its addresses gone quiet with nothing carrying them on, or
            one first heard after the one before had gone quiet at a tick.
        A guest heard all along is not taken for one who left where they
        arrive, nor for a stranger who passed there. Quiet longer than
        FP_KEEP_S, only a device heard on its own each time it wakes is waited
        for (a Mac's power nap). A guest who came and went within one address
        change, or who arrives where a device that comes and goes went quiet,
        can be taken for it."""
        from .ws_occupancy import _fp_distance  # noqa: PLC0415
        heads = [c for c in firsts if self.addrs[c]["fp0"]]
        if not heads:
            return
        tails = [a for a, r in self.addrs.items() if r["d"] and not r["n"] and r["fp1"]]
        by_rx: dict[str, list[str]] = {}
        for a in tails:
            for k in self.addrs[a]["fp1"]:
                by_rx.setdefault(k, []).append(a)
        # A receiver only one of two fingerprints has costs them this much
        # (ws_occupancy._fp_distance): with too many such, they are not close.
        apart = _fp_distance({"a": 0.0}, {"b": 0.0}) ** 2
        ok: dict[str, bool] = {}
        dist: dict[tuple[str, str], float] = {}
        for c in heads:
            cr = self.addrs[c]
            shared: dict[str, int] = {}
            for k in cr["fp0"]:
                for a in by_rx.get(k, ()):
                    shared[a] = shared.get(a, 0) + 1
            for a, n in shared.items():
                r = self.addrs[a]
                both = len(r["fp1"]) + len(cr["fp0"]) - n
                if r["l"] >= cr["f"] or (both - n) * apart > LINK_DBM ** 2 * both:
                    continue
                # The household's own goes back only to the household's: under
                # another device's first address it would count.
                if cr["h"] and not self.addrs[self._first(a)]["h"]:
                    continue
                d = _fp_distance(r["fp1"], cr["fp0"])
                if d > LINK_DBM:
                    continue
                if now - r["l"] > FP_KEEP_S:
                    # Asleep longer than an hour: only a device heard on its own
                    # each time it wakes (a Mac's power nap: this address and its
                    # last each a wake out of silence) is waited for so long; a
                    # guest's last address came by an ordinary change.
                    prev = self.addrs.get(r["p"]) if r["p"] else None
                    if takes == TAKES_LONE_OR_BACK and cr["p"] is None and not cr["n"] \
                            and (prev is None or self._went_quiet(prev, r)):
                        dist[(a, c)] = d
                    continue
                if a not in ok:
                    ok[a] = (r["p"] is None or self._came_back(a)) if takes == TAKES_LONE_OR_BACK else self._came_back(a, 2)
                if ok[a]:
                    dist[(a, c)] = d
        for a, c in _most_links(tails, heads, dist):
            self._carry(a, c)

    def _pair(self, now: float) -> float | None:
        """Pairs: one device sending two addresses at once (a Mac, an iPad or
        a watch on its charger, often at each wake) is one device, not two.
        Two addresses are a pair when they were first heard together, last
        heard together and alike at every receiver (PAIR_S, PAIR_DBM), judged
        once both have ended, while their last fingerprints are kept. Not by
        first heard alone: in a crowd every address new at a tick is first
        heard within a second or two of the others, and two guests' devices
        that began together end apart. The later (by first heard) keeps the
        earlier in w. Returns the earliest first-heard time of a pair judged
        now (its minutes are counted again), or None."""
        listen = self.listen_from if self.listen_from is not None else now
        ended = sorted((a for a, r in self.addrs.items()
                        if "w" not in r and (r["fp1"] or r["fp0"]) and now - self._end(r, listen) <= SETTLED_S
                        and self._ended(r, now, listen)),
                       key=lambda a: (float(self.addrs[a]["f"]), a))
        since = None
        for i, a in enumerate(ended):
            ra = self.addrs[a]
            for b in ended[i + 1:]:
                rb = self.addrs[b]
                if float(rb["f"]) - float(ra["f"]) > PAIR_S:
                    break
                if "w" in rb or abs(float(rb["l"]) - float(ra["l"])) > PAIR_S \
                        or _distance(ra["fp1"] or ra["fp0"], rb["fp1"] or rb["fp0"]) > PAIR_DBM:
                    continue
                rb["w"] = a
                since = float(ra["f"]) if since is None else min(since, float(ra["f"]))
        return since

    def _firsts(self, among: dict[str, Any], now: float) -> dict[str, str]:
        """Each address's device, by the device's first address: an address and
        the one carrying it on are one device (a chain), and two chains made of
        nothing but pairs' addresses, paired with each other, are one device
        (a device sending two at each wake, each stream followed). Only links
        within `among` (its keys: addresses) are followed.
        A chain can hold more than one device's addresses (a wake tied to a
        guest's ended phone, the guest's next address to a wake), so a chain
        with an address of no pair is somebody of its own and is never joined:
        joining at every pair ran a party's guests together, and dropping the
        other stream's chain lost the guest it held. An address whose pair
        can still be judged (_pair) is no such address yet: the device's wake
        now is one device while it is awake. A pair inside two such chains is
        one device at a minute (_count_devices)."""
        up: dict[str, str] = {}
        for a, r in among.items():
            if r["p"] is not None and r["p"] in among:
                _join(up, among, a, r["p"])
        chain = {a: _find(up, a) for a in among}
        edges = [(a, r["w"]) for a, r in among.items()
                 if r.get("w") is not None and r["w"] in among and chain[a] != chain[r["w"]]]
        paired = {x for e in edges for x in e}
        listen = self.listen_from if self.listen_from is not None else now
        mixed = {chain[a] for a, r in among.items() if a not in paired and now - self._end(r, listen) > SETTLED_S}
        for a, b in edges:
            if chain[a] not in mixed and chain[b] not in mixed:
                _join(up, among, a, b)
        return {a: _find(up, a) for a in among}

    def _count_devices(self, now: float, since: float | None = None) -> None:
        """The devices at each tick that can still change (and back to
        `since`, a pair's first heard, when one was judged now): t[2], one per
        device heard within DEAD_S of it, the household's left out (by the
        device's first address: one found to come and go can join the
        household's after its later addresses were linked), and a device not
        yet judged (JUDGED_S) left out until it is; t[6], the household's
        heard then, judged or not (the two are the devices at a minute: the
        household comes off as a level, so a device whose mark is lost still
        counts once). The two addresses of a pair heard at a tick are one
        device then. A tick from before the household's was kept (six fields)
        gets it; one from before the building's (four or five) keeps its
        devices alone."""
        lo = now - SETTLED_S if since is None else min(now - SETTLED_S, since)
        recent = [t for t in self.ticks if float(t[0]) >= lo]
        if not recent:
            return
        lo = float(recent[0][0])
        alive = [(a, r) for a, r in self.addrs.items() if r["l"] + DEAD_S >= lo]
        first = self._firsts(self.addrs, now)
        for t in recent:
            ts = float(t[0])
            here = {a for a, r in alive if r["f"] <= ts <= r["l"] + DEAD_S}
            up: dict[str, str] = {}
            for a in here:
                w = self.addrs[a].get("w")
                if w in here:
                    _join(up, self.addrs, first[a], first[w])
            heard = {_find(up, first[a]) for a in here}
            t[2] = sum(1 for f in heard if self._counts(self.addrs[f], now))
            if len(t) == 6:
                t.append(0)
            if len(t) > 6:
                t[6] = sum(1 for f in heard if self.addrs[f]["h"])

    @staticmethod
    def _counts(first: dict[str, Any], now: float) -> bool:
        """Whether a device (by its first address) counts now: not the
        household's, and judged: a new address can still be a known device's
        next, or a device that comes and goes back, until it is JUDGED_S old.
        Counted at once, the household's own Mac waking put two on the card a
        third of the time."""
        return not first["h"] and now - float(first["f"]) >= JUDGED_S

    def _prune(self, now: float) -> None:
        cutoff = now - WINDOW_S
        self.known = {k: v for k, v in self.known.items() if float(v["l"]) >= cutoff}
        self.ticks = [t for t in self.ticks if float(t[0]) >= cutoff]
        gone = [a for a, r in self.addrs.items() if float(r["l"]) < cutoff]
        if len(self.addrs) - len(gone) > MAX_ADDRS:
            out = set(gone)
            keep = sorted((a for a in self.addrs if a not in out), key=lambda a: self.addrs[a]["l"])
            gone += keep[:len(keep) - MAX_ADDRS]
        for a in gone:
            del self.addrs[a]
        # A day of a party is ~10,000 addresses: what the file keeps of each that
        # can link nothing more is its times and its link, and of a device's
        # last address (nothing carries it on) its last fingerprint, one a
        # device: a device that sleeps longer than FP_KEEP_S wakes to it.
        for r in self.addrs.values():
            if r["d"] and now - float(r["l"]) > FP_KEEP_S:
                if r["fp0"]:
                    r["fp0"] = {}
                if r["n"] and r["fp1"]:
                    r["fp1"] = {}

    # ── The answer ──────────────────────────────────────────────────────────

    def _crowd(self, now: float, headcounts: Any = (), kept: Any = None) -> dict[str, Any] | None:
        """People in building now and how many came, from the ticks alone (the
        module's words say why), or None before the first tick. Reads what the
        ticks decided, never links: between ticks the last-heard times are
        stale. `headcounts`: the real counts the owner recorded, [(unix,
        people)] or [(unix, people, came)], came: how many came in all rather
        than how many were here then. `kept`: the scale kept with the last
        count that gave one, used when no count in the day gives one."""
        cutoff = now - WINDOW_S
        ticks = [t for t in self.ticks if cutoff <= float(t[0]) <= now]
        if not ticks:
            return None
        n = len(ticks)
        ts = [float(t[0]) for t in ticks]
        devices = [_devices(t) for t in ticks]      # everyone's, the household's too
        others = [int(t[2]) for t in ticks]         # beyond the household's marks
        quarters: dict[int, list[int]] = {}
        for i, x in enumerate(ts):
            quarters.setdefault(int(x // QUARTER_S), []).append(i)
        whole = [idx for _q, idx in sorted(quarters.items()) if len(idx) >= QUARTER_TICKS]
        starts = [int(ts[idx[0]] // QUARTER_S) * QUARTER_S for idx in whole]

        home = [statistics.median([float(ticks[i][1]) for i in idx]) for idx in whole]

        def own_level(series: list[int]) -> dict[int, float]:
            """The house's own level of it with as many of the known people home (or more) as at a minute, by how
            many: a household member's watch nobody claims is the house's own once they are home, though the
            quietest quarter-hours were while they were out. A log without a whole quarter-hour yet (or none with
            that many home) goes by all it has: what is heard while counting settles is the household's, as the
            switch asks."""
            medians = [statistics.median([series[i] for i in idx]) for idx in whole]
            out = {}
            for k in {int(t[1]) for t in ticks}:
                lowest = sorted(m for m, h in zip(medians, home) if h >= k) or sorted(medians) \
                    or [statistics.median(series)]
                out[k] = float(lowest[int(BACKGROUND_Q * (len(lowest) - 1))])
            return out

        medians = [statistics.median([devices[i] for i in idx]) for idx in whole]
        lowest = sorted(medians) or [statistics.median(devices)]
        background, background_others = own_level(devices), own_level(others)
        quiet = lowest[int(QUIET_Q * (len(lowest) - 1))]
        spreads = [statistics.median([abs(devices[i] - m) for i in idx]) for idx, m in zip(whole, medians) if m <= quiet]
        noise = max(NOISE_MIN, NOISE_MADS * statistics.median(spreads)) if spreads else NOISE_MIN
        # A rise is somebody arriving only beyond the house's own swings from one quarter-hour to the next too (a Mac
        # awake for half an hour, a household member's watch home): in a log mostly of an event the steps are its
        # own, which only makes the rises fewer.
        steps = [abs(b - a) for a, b in zip(medians, medians[1:])]
        swing = max(noise, NOISE_MADS * statistics.median(steps)) if steps else noise

        def beyond(all_devices: float, unmarked: float, t: list[Any]) -> float:
            # Two over-counts, the smaller taken: everyone's beyond the house's own level (the household's devices
            # coming and going above it count), and those beyond the household's marks beyond their own level (a
            # household device whose mark is lost counts, until the level takes it in). While the marks last the
            # second is the household's to the device; once they are lost, the first. Less OWN_DEVICES for each
            # known person no device of theirs placed: theirs are among them.
            k = int(t[1])
            return max(0.0, min(all_devices - background[k], unmarked - background_others[k]) - OWN_DEVICES * float(t[3]))

        # The devices beyond the house's own at each minute, at its level (the median of its last LEVEL_S).
        level, j = [], 0
        for i in range(n):
            while ts[j] <= ts[i] - LEVEL_S:
                j += 1
            level.append(beyond(statistics.median(devices[j:i + 1]), statistics.median(others[j:i + 1]), ticks[i]))
        rises = [(start, statistics.median([beyond(devices[i], others[i], ticks[i]) for i in idx]))
                 for start, idx in zip(starts, whole)]

        def came(until: float) -> float:
            """The devices that came by the count's rises, up to `until`."""
            return _rises([e for start, e in rises if start <= until], swing)

        def known_by(until: float) -> int:
            return sum(1 for v in self.known.values() if float(v["l"]) >= cutoff and float(v["f"]) <= until)

        def people(known: float, devs: float, scale: float) -> float:
            # Within the house's own noise a device is as heard (DEVICES_PER_PERSON); beyond it, `scale` people.
            return float(known) + min(devs, noise) / DEVICES_PER_PERSON + scale * max(0.0, devs - noise)

        def scale_of(real: float, known: float, devs: float) -> float | None:
            """The scale a real count gives, or None when the log heard less than a device beyond its own noise."""
            if devs - noise < 1.0 or real <= known:
                return None
            return max(0.0, (real - known - min(devs, noise) / DEVICES_PER_PERSON) / (devs - noise))

        counts = [c for c in _counts_of(headcounts) if ts[0] - HEADCOUNT_NEAR_S <= c[0] <= now]
        # The scale: a count of how many are here now at the busiest of its moments (the latest of equals), against
        # this log's own level then; else the one kept with the last such count that gave one; else SCALE, what is
        # known of phones at a party. Only a count at a moment scales (one headcount near the busiest time does most
        # of the work: crowd_counting_methods.md 3, 7): a count of how many came is the day's own number, and as a
        # scale it would carry the rises' guess at who left and came back into every minute's count.
        best = None
        for c_ts, real, c_came in counts:
            if c_came:
                continue
            i = min(bisect.bisect_left(ts, c_ts), n - 1)
            if i > 0 and abs(ts[i - 1] - c_ts) <= abs(ts[i] - c_ts):
                i -= 1
            s = scale_of(real, float(ticks[i][1]), level[i]) if abs(ts[i] - c_ts) <= HEADCOUNT_NEAR_S else None
            if s is not None and (best is None or level[i] >= best[0]):
                best = (level[i], s, real, c_ts)
        kept_ok = _num(kept) and kept >= 0
        scale = best[1] if best else float(kept) if kept_ok else SCALE
        # The count's range: a scale from a count is as good as one count (SCALE_COUNTED_ERR); without one, SCALE's.
        low, high = ((scale * (1 - SCALE_COUNTED_ERR), scale * (1 + SCALE_COUNTED_ERR)) if best or kept_ok
                     else (SCALE_LOW, SCALE_HIGH))

        at = [people(ticks[i][1], level[i], scale) for i in range(n)]
        building = int(at[-1] + 0.5)
        # The most the count held for HELD_S, on minutes no longer recounted (SETTLED_S): a sliding minimum.
        most = most_at = None
        window: deque[int] = deque()
        j = 0
        for i in range(n):
            if ts[i] > now - SETTLED_S:
                break
            while window and at[window[-1]] >= at[i]:
                window.pop()
            window.append(i)
            while ts[j] < ts[i] - HELD_S:
                j += 1
            while window[0] < j:
                window.popleft()
            if ts[i] - ts[j] >= HELD_S - SAMPLE_EVERY_S and (most is None or at[window[0]] > most):
                most, most_at = at[window[0]], ts[i]
        most = int(most + 0.5) if most is not None else None
        # A count the owner took is a fact: at least that many came. The largest (the latest of equals).
        counted = max(((real, c_ts) for c_ts, real, _c in counts), default=None)
        at_least = max(building, most or 0, counted[0] if counted else 0)
        # How many came: by the count's rises, or the owner's own count of it (the latest) and whoever the rises
        # say came after it.
        total = max(((c_ts, real) for c_ts, real, c_came in counts if c_came), default=None)
        up_to = people(known_by(now), came(now), scale) if total is None else \
            total[1] + max(0.0, people(0, came(now), scale) - people(0, came(total[0]), scale))
        return {
            "building": building,
            "building_low": int(people(ticks[-1][1], level[-1], low) + 0.5),
            "building_high": int(people(ticks[-1][1], level[-1], high) + 0.5),
            "background": background[int(ticks[-1][1])],
            "noise": noise,
            "beyond": level[-1],
            "at_least": at_least,
            "up_to": max(at_least, int(up_to + 0.5)),
            "most": most,
            "most_at": most_at,
            "counted": counted[0] if counted else None,
            "counted_at": counted[1] if counted else None,
            "scale": round(scale, 2),
            "scale_by": "count" if best else "kept" if kept_ok else None,
            "scale_count": best[2] if best else None,
            "scale_at": best[3] if best else None,
            "total": total[1] if total else None,
            "total_at": total[0] if total else None,
            "since": max(cutoff, ts[0]),
            "full_day": ts[0] - cutoff < 3600,
        }

    def summary(self, now: float | None = None, headcounts: Any = (), kept: Any = None) -> dict[str, Any] | None:
        """People in building now and how many came over the last 24 hours (or
        since the log began), or None before the first tick (_crowd, with
        `headcounts` and `kept` as there), with the known people counted in the
        day (their names) and the day's chains: the phones and watches nobody
        claims, followed across their address changes, once judged, the
        household's apart. The chains are what the log followed, not how many
        came: a chain that breaks is one more, and a house adds a few an hour
        on its own."""
        now = time.time() if now is None else float(now)
        crowd = self._crowd(now, headcounts, kept)
        if crowd is None:
            return None
        cutoff = now - WINDOW_S
        known = sorted((k for k, v in self.known.items() if float(v["l"]) >= cutoff),
                       key=lambda k: self.known[k]["f"])
        live = {a: r for a, r in self.addrs.items() if float(r["l"]) >= cutoff}
        # One per device (its first address in the window), once judged.
        heads = [live[f] for f in set(self._firsts(live, now).values()) if now - live[f]["f"] >= JUDGED_S]
        household = sum(1 for r in heads if r["h"])
        return {**crowd, "known": [self.known[k]["n"] or k for k in known],
                "phones": len(heads) - household, "household": household}

    def keep_building(self, now: float, total: Any) -> None:
        """The count of the building the estimate answered at `now`, kept with
        that minute's tick for the timeline when it differs from this log's own
        (ws_occupancy: a sensed room nobody is placed in is somebody)."""
        if _num(total) and self.ticks and float(self.ticks[-1][0]) == float(now) and len(self.ticks[-1]) > 5:
            self.ticks[-1][5] = int(total)

    def timeline(self, now: float | None = None, headcounts: Any = ()) -> dict[str, Any] | None:
        """People in building over the last 24 hours (or since the ticks began
        keeping it), for Live Aboard's people chip, or None before its first
        tick. In TIMELINE_STEP_S buckets from the first one's, each its busiest
        minute: the building's count then and the known people of it (null: no
        tick, PadSpan was not running); the busiest minute of all; and the real
        counts the owner recorded for the whole house in that time, of how
        many were here then (`headcounts` as summary's: one of how many came
        in all is no point on this graph). Counts only, never a name."""
        now = time.time() if now is None else float(now)
        pts = [t for t in self.ticks if len(t) > 5 and now - WINDOW_S <= float(t[0]) <= now]
        if not pts:
            return None
        step = TIMELINE_STEP_S
        start = math.floor(float(pts[0][0]) / step) * step
        building: list[int | None] = [None] * (int((now - start) // step) + 1)
        known: list[int | None] = list(building)
        for t in pts:
            i = int((float(t[0]) - start) // step)
            if building[i] is None or int(t[5]) > building[i]:
                # The known people are part of the building's count (ws_occupancy: known plus unknown).
                building[i], known[i] = int(t[5]), min(int(t[1]), int(t[5]))
        peak = max(pts, key=lambda t: (int(t[5]), -float(t[0])))
        since = float(pts[0][0])
        counts = [{"at": int(ts), "n": real} for ts, real, came in _counts_of(headcounts) if not came and start <= ts <= now]
        return {"step": step, "start": start, "building": building, "known": known,
                "peak": int(peak[5]), "peak_at": float(peak[0]), "since": since,
                "full_day": since - (now - WINDOW_S) < 3600, "counts": counts}


def get_visitor_log(hass: HomeAssistant) -> VisitorLog | None:
    return hass.data.get(DOMAIN, {}).get(DATA_VISITOR_LOG)


def note_building(hass: Any, total: Any, day: dict[str, Any] | None, now: float,
                  timeline: dict[str, Any] | None = None) -> None:
    """An occupancy estimate made while counting is on (ws_occupancy): its
    count of the building, the day's range with the words the Overview's
    details give it (since when, the most held at once, the count it is
    scaled by), and the building's timeline (VisitorLog.timeline), kept for
    building_now."""
    if _num(total):
        hass.data.setdefault(DOMAIN, {})[_DATA_BUILDING] = (float(now), {
            "total_estimate": total,
            "visitors_24h": {k: day.get(k) for k in DAY_ON_THE_SNAPSHOT} if day else None,
            "timeline": timeline,
        })


def building_now(hass: Any, now: float) -> dict[str, Any] | None:
    """People in building, the day's range and the building's timeline for
    Live Aboard's people chip and its card, carried on the live snapshot it
    already reads (snapshot_builder): no read or timer of its own. Only
    while counting is on, from an estimate no older than three of the
    sampler's minutes (it makes one a minute while counting is on); else
    None. A day's timeline is about 1.6 KB, on each read while counting is on."""
    got = (getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(_DATA_BUILDING)
    if not enabled(hass) or not got or now - got[0] > 3 * SAMPLE_EVERY_S:
        return None
    return {"total_estimate": got[1]["total_estimate"],
            "visitors_24h": dict(got[1]["visitors_24h"]) if got[1]["visitors_24h"] else None,
            "timeline": dict(got[1]["timeline"]) if got[1].get("timeline") else None}


async def _async_begin(hass: HomeAssistant, fresh: bool) -> None:
    """The log and its sampler (once across reloads). fresh: counting was
    just switched on, so an empty log from now, the household's devices those
    heard while it settles."""
    from homeassistant.helpers.event import async_track_time_interval  # noqa: PLC0415
    from datetime import timedelta  # noqa: PLC0415

    dom = hass.data.setdefault(DOMAIN, {})
    if dom.get(_DATA_UNSUB):
        return
    log = dom.get(DATA_VISITOR_LOG)
    if log is None:
        log = VisitorLog(hass)
        if not fresh:
            await log.async_load()
        if fresh or log.started is None:
            log.start(time.time())
            log._mark = fresh
            await log.async_save_now()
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
    if fresh:
        hass.async_create_task(_run())


async def async_setup_visitor_log(hass: HomeAssistant) -> None:
    """At start: the day's log and its sampler, only while counting is on."""
    if enabled(hass):
        await _async_begin(hass, fresh=False)


async def async_apply_setting(hass: HomeAssistant) -> None:
    """Counting switched: on starts an empty log from now; off stops it and
    removes the log, from memory and disk."""
    try:
        if enabled(hass):
            await _async_begin(hass, fresh=True)
        else:
            await async_stop_visitor_log(hass, clear=True)
    except Exception as err:
        _quiet_error("visitor_log:apply")
        _LOGGER.debug("Visitor log not switched: %s", err)


async def async_stop_visitor_log(hass: HomeAssistant, clear: bool = False) -> None:
    """The sampler stops; the log is saved (an unload), or removed (clear:
    counting switched off, a factory reset), file and all."""
    dom = hass.data.get(DOMAIN, {})
    unsub = dom.pop(_DATA_UNSUB, None)
    if unsub is not None:
        unsub()
    dom.pop(_DATA_BUILDING, None)
    log = dom.pop(DATA_VISITOR_LOG, None) if clear else dom.get(DATA_VISITOR_LOG)
    if clear:
        await (log or VisitorLog(hass)).async_remove()
    elif log is not None:
        log.listen_from = None
        await log.async_save_now()
