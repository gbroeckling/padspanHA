# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""One beacon, or several? — the question behind every rotating-MAC decision.

Several physical beacons can share a UUID, major and minor: multi-packs ship
that way out of the box. One physical beacon can wear many MAC addresses: that
is what private-address rotation is. Both look identical in a snapshot — a set
of MACs advertising the same beacon identity — and getting the answer wrong is
expensive in opposite directions.

  Split when it is really ONE device
      Every rotation becomes a new object with a new key. The object key is the
      Kalman and vote key, so RSSI smoothing, the room vote, the confirmed room
      and floor stickiness all reset on every rotation. A device rotating every
      1.6 s never accumulates a single poll of smoothing and can never reach a
      vote threshold. It also creates objects without limit — about 54,000 a
      day at that rate.

  Merge when it is really SEVERAL devices
      A pack of beacons collapses into one object that appears to teleport
      between wherever its members are.

WHY THE OLD TEST WAS NOT ENOUGH
===============================
The previous rule asked whether the addresses looked like Resolvable Private
Addresses, with two overrides for cases where that heuristic misfires: a
factory-default UUID, and all MACs sharing one vendor OUI. Both overrides
force "these are separate devices".

That is wrong for exactly the device that hurts most. A cheap keypad using a
factory-default UUID *and* genuinely rotating its address hits the first
override and gets split on every rotation. The override was protecting people
with multi-packs, and it could not tell them apart.

THE TEST THAT CAN
=================
Persistence across polls, which is the thing that actually differs:

    a PACK        — every member keeps advertising, so the same MACs are
                    present poll after poll
    a ROTATOR     — each address is used once and abandoned; almost nothing
                    from the previous poll is still there
    a PHONE       — one live address for ~15 minutes, so during the brief
                    hand-over exactly ONE address carries over

So: split only when at least two addresses survived from the previous poll.
A pack satisfies that every poll. Neither a fast rotator nor a phone in
mid-rotation ever does.

The first time a group is seen there is nothing to compare against, so the old
heuristics still decide that poll and persistence takes over from the next one.

WHAT IS PROVEN IS KEPT
======================
decide_split answers for this minute's adverts, so a pack was one object again
as soon as only one of it was on the air, or after a restart. SharedBeacons
(below) is the lasting answer: what it takes to prove that an id is shared, and
which beacon each address then is. decide_split only speaks until it has.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Any

# How many addresses must survive a poll before a group is called several
# devices. Two, because one carried-over address is exactly what a single
# device looks like while it hands over from its old address to its new one.
PERSIST_SPLIT_MIN = 2

# How far an address's reported age must FALL between polls before it counts as
# having advertised again. Re-advertising resets the age to ~0, so a real drop
# is seconds; anything smaller is measurement jitter.
READVERTISE_DROP_S = 1.0


@dataclass(frozen=True)
class SplitDecision:
    """Whether to split, and the reason — which goes into diagnostics.

    The reason is not decoration. This decision changes how many objects exist
    and whether their smoothing survives, and when it is wrong the symptom
    (a beacon that will not settle) looks nothing like the cause.
    """

    split: bool
    reason: str


def decide_split(
    recent_macs: list[str],
    prev_macs: set[str] | None,
    *,
    all_rpa: bool,
    default_uuid: bool,
    same_oui: bool,
    settled: bool = True,
) -> SplitDecision:
    """Decide whether MACs sharing one beacon identity are separate devices.

    Args:
        recent_macs: addresses seen recently for this beacon identity.
        prev_macs: the same set from the previous poll, or None the first time
            this identity is seen.
        all_rpa: every recent address looks like a Resolvable Private Address.
            A heuristic — it false-positives on public addresses in the
            0x40-0x7F range, which is what `same_oui` exists to catch.
        default_uuid: the beacon uses a factory-default UUID, so the identity
            is not evidence of being one device.
        same_oui: every recent address shares one vendor prefix, which real
            address rotation would not produce.
        settled: whether enough polls have been observed for the ABSENCE of
            durable addresses to be evidence. Before that, an identity that has
            simply not been watched long enough looks identical to a rotator,
            and treating it as one would merge a real pack for a second or two
            before splitting it again. False keeps the first-sighting
            heuristics in force until there is something to reason from.

    `prev_macs` is the set of addresses this identity has been observed to
    RE-USE — not every address seen recently. The difference is the whole of
    issue #63: a rotator's abandoned addresses linger in a staleness window for
    many polls after they stop advertising, so a caller that passes "seen in the
    last 60s" hands over a set that overlaps itself poll after poll and every
    rotation reads as persistence.
    """
    if len(recent_macs) <= 1:
        return SplitDecision(False, "single address")

    if prev_macs is not None and (prev_macs or settled):
        survivors = len(set(recent_macs) & prev_macs)
        if survivors >= PERSIST_SPLIT_MIN:
            return SplitDecision(True, f"{survivors} addresses persisted — separate devices")
        # Nothing meaningful carried over: these addresses are being used once
        # and abandoned, which is rotation however the identity looks.
        return SplitDecision(False, f"only {survivors} persisted — one rotating device")

    # First sighting, or too early to tell: no history to reason from, so fall
    # back to the address heuristics. Deliberately conservative — splitting wrongly here costs one
    # poll, and the persistence test corrects it on the next.
    if default_uuid:
        return SplitDecision(True, "first sighting, factory-default UUID")
    if same_oui:
        return SplitDecision(True, "first sighting, one vendor prefix")
    if all_rpa:
        return SplitDecision(False, "first sighting, all addresses look private")
    return SplitDecision(True, "first sighting, addresses do not look private")


# ── Rotation bridging: only ever across a hand-over ─────────────────────────
#
# Bridging links a NEW address to an identified one that has DISAPPEARED, on
# the strength of a matching advertisement fingerprint. The fingerprint is
# weak evidence — a multi-pack shares one — and the RPA heuristic it is gated
# on false-positives on public OUIs in 0x40-0x7F. What makes a hand-over a
# hand-over is that the old address STOPS: a phone never advertises from two
# addresses at once. So the one thing a bridge must check is that the address
# it is bridging from has gone silent. Four CP27 beacons (48:87:2D:…, one
# fingerprint, all advertising every second) were chained into one object
# because it did not: the object's vector alternated between two closets and
# the room vote "flipped" between two beacons taking turns.
#
# Five seconds: a beacon at any sane interval is heard inside that; an
# address that has stopped ages past it on the very next poll.
BRIDGE_MIN_SILENCE_S = 5.0


def rotation_bridge_allowed(old_age_s: float | None, *, min_silence_s: float = BRIDGE_MIN_SILENCE_S) -> SplitDecision:
    """May a new address be bridged onto an identity whose last address has age old_age_s?

    old_age_s is None when the old address is no longer in the snapshot at
    all — the clearest hand-over there is. Returns SplitDecision with
    split=True meaning "these are two devices — do NOT bridge".
    """
    if old_age_s is None:
        return SplitDecision(False, "old address gone — hand-over")
    if old_age_s > min_silence_s:
        return SplitDecision(False, f"old address silent {old_age_s:.0f}s — hand-over")
    return SplitDecision(True, f"old address still advertising ({old_age_s:.0f}s ago) — two devices")


# ── A label is a name, not an identity ───────────────────────────────────────
#
# Two objects wearing the same user label are the same device only if they
# share an ADDRESS. The same-label dedup existed for a device that shows up as
# two object kinds at once (its bare MAC and its iBeacon key, say) — and those
# two share the MAC. Without that check, a live beacon that inherited a label
# through its address was folded into a stale cached ghost wearing the same
# label — the ghost had the higher (frozen) RSSI, so it won — and the live
# object vanished from the list every poll while its ghost aged in place.


def object_macs(obj: dict) -> set[str]:
    """Every MAC an object is known by: its address plus its address history."""
    out: set[str] = set()
    for a in [obj.get("address")] + list(obj.get("all_addresses") or []):
        s = str(a or "").upper()
        if len(s) == 17 and s.count(":") == 5:
            out.add(s)
    return out


def same_device_by_address(a: dict, b: dict) -> bool:
    """True when two objects share at least one MAC — the only evidence that
    a shared label means one device rather than one name on two things."""
    return bool(object_macs(a) & object_macs(b))


# ── Address memory ───────────────────────────────────────────────────────────
# The state decide_split() reasons from, kept here rather than inline in the
# snapshot loop so the two halves of the rule live together and the seam
# between them can be tested. Issue #63 was entirely in this half: the decision
# was right and the caller fed it "addresses seen in the last 60s", which for a
# fast rotator is a set that overlaps itself poll after poll.

def update_address_memory(
    prev_entry: dict | None,
    recent_macs: list[str],
    ages: dict[str, float],
) -> dict:
    """Fold one poll into an identity's address memory.

    An address becomes DURABLE the first time its age is seen to drop, which
    means the device advertised on it again. That is a property of the address,
    not of the poll, so once set it stays set while the address remains in the
    window: a beacon with a slow advertising interval cannot oscillate in and
    out of counting as a separate device.

    A rotator abandons each address after one use, so its age only ever climbs
    and it never becomes durable — at any rotation rate, which is what makes
    this independent of how fast the device is.
    """
    prev_entry = prev_entry or {}
    # A re-advertisement drops the age to near zero, which is a fall of whole
    # seconds. Reported ages jitter by milliseconds, and a bare `<` would read
    # that jitter as re-use and make a rotator's abandoned addresses durable —
    # reintroducing the bug in a subtler form. Demand a real fall.
    prev_addrs = prev_entry.get("addrs") or {}
    addrs: dict[str, dict] = {}
    for a in recent_macs:
        was = prev_addrs.get(a) or {}
        prev_age = was.get("age")
        raw = ages.get(a)
        # An UNKNOWN age is not an age of zero. Coercing it to 0.0 made every
        # missing reading look like a fall from whatever came before — which
        # is the exact evidence this rule exists to demand, manufactured out of
        # its absence. It marked a rotator's abandoned address durable and
        # split one device into several: issue #63 inverted.
        known = isinstance(raw, (int, float)) and not isinstance(raw, bool)
        age = float(raw) if known else prev_age
        readvertised = (known
                        and isinstance(prev_age, (int, float))
                        and age < prev_age - READVERTISE_DROP_S)
        addrs[a] = {"age": age, "durable": bool(was.get("durable")) or readvertised}
    return {"polls": int(prev_entry.get("polls") or 0) + 1, "addrs": addrs}


def durable_addresses(entry: dict | None) -> set[str] | None:
    """The addresses an identity has been observed to RE-USE.

    None when there is no memory at all, which decide_split reads as a first
    sighting and answers from the address heuristics instead.
    """
    if entry is None:
        return None
    return {a for a, v in (entry.get("addrs") or {}).items() if v.get("durable")}


def memory_is_settled(entry: dict | None, min_polls: int = 3) -> bool:
    """Whether the ABSENCE of a durable address is evidence yet.

    Before this, an identity that simply has not been watched long enough looks
    exactly like a rotator, and treating it as one would merge a real pack for
    a poll or two before splitting it again.
    """
    return int((entry or {}).get("polls") or 0) >= min_polls


# ── Which beacon sent it ─────────────────────────────────────────────────────

# How long two addresses that keep (stays) must both be in use before they are
# two beacons, and how many times each must have been heard.
SHARED_S = 600.0
SHARED_HEARD = 10
# The same for an address that may be a private one, which its device changes:
# every 15 minutes as a rule. Nothing keeps one for three hours.
SHARED_MAY_ROTATE_S = 3 * 3600.0
# An address silent this long, heard a few times at most or maybe a private one,
# was left behind; one that keeps is remembered for a week.
_ABANDONED_S = 900.0
_FORGOTTEN_S = 7 * 86400.0
_TIDY_S = 600.0
_IDS_MAX = 1000          # ids watched at once: every car in a street has its own
# Home Assistant's clock moved this much against the monotonic one between two
# builds: it was put right (a Pi has no clock of its own). Ages of what was
# heard before then may be wrong by the step for a while.
_CLOCK_STEP_S = 5.0
_CLOCK_SETTLES_S = 60.0
# Beacons told apart under one id. Addresses past it are listed as one object:
# a device nobody foresaw can't make objects without end (#63: 54,000 a day).
SHARED_MAX = 100
# In a shared id's key, the senders whose address may change (SharedBeacons).
CHANGING = "changing"


def stays(mac: str, said: Any) -> bool | None:
    """Does a device keep this address? True: a radio called it public, or its
    top bits say static random (11), which changes with the battery at most, or
    are ones no random address has (10). False: a radio called it random and it
    is a private one, made to be changed. None: nobody said, and it could be
    either (a quarter of all makers' prefixes look private)."""
    try:
        top = int(mac[:2], 16) >> 6
    except ValueError:
        return None
    if said == "public" or top == 3:
        return True
    if said == "random":
        return False
    return True if top == 2 else None


def _both_stay(a: str, said_a: Any, b: str, said_b: Any) -> bool:
    """Two addresses that keep. With no word from a radio, sharing a maker's
    prefix says so too: two private addresses do once in four million pairs."""
    kinds = stays(a, said_a), stays(b, said_b)
    return kinds == (True, True) or (False not in kinds and a[:8] == b[:8])


def two_stay(said: dict[str, Any]) -> bool:
    """Are two of these addresses ({address: what a radio said}) ones that keep?"""
    return any(_both_stay(a, said[a], b, said[b]) for a, b in combinations(said, 2))


def keeps_beside(mac: str, said: Any, beacons: Any) -> bool:
    """An address that keeps, beside beacons already told apart: known to, or
    nobody said and it has the maker's prefix of another one of them."""
    kind = stays(mac, said)
    return kind is True or (kind is None and any(m[:8] == mac[:8] for m in beacons if m != mac))


def own_address(key: Any) -> str:
    """The address in the key of a beacon told apart from others with its id
    (ibeacon:<uuid>:<major>:<minor>:<address>); "" for any other key."""
    parts = str(key or "").split(":")
    return ":".join(parts[4:]).upper() if parts[0].lower() == "ibeacon" and len(parts) == 10 else ""


class SharedBeacons:
    """Which physical beacon an iBeacon advert is from.

    An iBeacon is known by its id (UUID, major and minor), not by its address:
    phones, cars and many tags change their address, and one id on many
    addresses is one device. But beacons nobody set up all send their maker's
    id, and by the id alone they were one object that jumped from one to the
    next. key_for is the one answer to "which beacon is this", and the rule is:

    TWO ADDRESSES ARE TWO BEACONS WHEN BOTH WERE IN USE OVER THE SAME STRETCH
    OF TIME, from the first advert of the one that started later to the last
    advert of the one that stopped sooner:

      - at least ten minutes (SHARED_S), each heard at least ten times
        (SHARED_HEARD), for two addresses that keep (stays, _both_stay);
      - at least three hours (SHARED_MAY_ROTATE_S) if either may be a private
        address.

    A device that changes its address can't meet it at any rate of change: it
    stops using the old address when it takes the new one and never goes back,
    so the stretch its addresses share is nothing, or the second or two in
    which receivers still report the old one. What an address looks like only
    sets how long to watch, never the answer.

    OR WHEN A PERSON NAMED THEM APART: two different names (typed, not ones
    PadSpan made up) on two addresses that both keep and are from one maker, or
    that a radio called public. Then nobody has to wait for both to be at home.

    Time is the monotonic clock's, and Home Assistant's clock being put right
    starts the watching over: six hours put forward looked like six hours in
    use together for a phone's last two addresses.

    Once proven, an id is shared for good: it is saved, and neither silence nor
    a restart makes the beacons one again. Every address of it that keeps is a
    beacon of its own from its first advert, under the key
    ibeacon:<uuid>:<major>:<minor>:<address>. One that may be private is not: a
    phone sending the same id would be a new object at each change, so those
    stay one object together (CHANGING in place of the address), until one of
    them has been in use for three hours itself: then it is a beacon too. The
    id itself is no object any more. Where one device sends an id, its key is
    the id and nothing here changes anything.
    """

    def __init__(self, state: Any = None) -> None:
        # id -> {why, since, macs: {address: last heard}, heir, lasted}: the beacon that has what was made on the id
        # while it was one object (its name and pin among it), and the one that has what was made on CHANGING.
        self.ids: dict[str, dict[str, Any]] = self._read(state)
        self.dirty = False
        # Ids that may have marks on them that belong to one of their beacons (shared_beacons.py).
        self.unchecked: set[str] = set(self.ids)
        self._later: set[str] = set()
        # id -> {address: {first, last, n, said}}, on the monotonic clock: the addresses not told apart (yet).
        self._use: dict[str, dict[str, dict[str, Any]]] = {}
        self._wall, self._mono, self._tidied, self._deaf_until = 0.0, 0.0, None, 0.0

    @staticmethod
    def _read(state: Any) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        saved = state.get("ids") if isinstance(state, dict) else None
        for key, rec in (saved.items() if isinstance(saved, dict) else ()):
            try:
                _kind, _uuid, major, minor = key.split(":")
                int(major), int(minor)
                macs = {str(m): float(t) for m, t in rec["macs"].items()}
            except (AttributeError, KeyError, TypeError, ValueError):
                continue                             # a damaged entry is proven again, like a new one
            if macs:
                out[key] = {"why": str(rec.get("why") or ""), "since": rec.get("since") or 0.0, "macs": macs,
                            "heir": str(rec.get("heir") or ""), "lasted": str(rec.get("lasted") or "")}
        return out

    @property
    def data(self) -> dict[str, Any]:
        """What is saved, and what a backup holds (ws_backup)."""
        return {"ids": {k: {**r, "macs": dict(r["macs"])} for k, r in self.ids.items()}}

    @data.setter
    def data(self, state: Any) -> None:
        """A restore. What was proven since the backup stays proven; which
        beacon has the marks is the backup's word, as the marks are."""
        for key, rec in self._read(state).items():
            here = self.ids.get(key)
            if here:
                for mac, at in here["macs"].items():
                    rec["macs"][mac] = max(at, rec["macs"].get(mac, 0.0))
                rec["heir"], rec["lasted"] = rec["heir"] or here["heir"], rec["lasted"] or here["lasted"]
            self.ids[key] = rec
            self._use.pop(key, None)
        self.dirty = True

    def to_state(self) -> dict[str, Any]:
        return self.data

    def moved(self) -> dict[str, str]:
        """{a key something was made on while it was one object: the key of the
        beacon that has it now}."""
        return {old: f"{key}:{mac}" for key, r in self.ids.items()
                for old, mac in ((key, r["heir"]), (f"{key}:{CHANGING}", r["lasted"])) if mac}

    def is_shared(self, uuid_key: Any) -> bool:
        return uuid_key in self.ids

    def key_for(self, uuid_key: str, mac: str) -> str:
        """The key of the object an advert belongs to: the id itself, whatever
        the address, unless it is shared; then the beacon's own."""
        rec = self.ids.get(uuid_key)
        if rec is None:
            return uuid_key
        return f"{uuid_key}:{mac if mac in rec['macs'] else CHANGING}"

    def id_of(self, mac: str, now: float) -> dict[str, Any] | None:
        """What a beacon told apart sends, for an advert that came without it:
        many send other frames in turn, and those are the same from every
        beacon of a pack. None once it has not sent the id for two days (it
        may have been given one of its own)."""
        key = max((k for k, r in self.ids.items() if mac in r["macs"] and now - r["macs"][mac] < 2 * 86400),
                  key=lambda k: self.ids[k]["macs"][mac], default=None)
        if key is None:
            return None
        _kind, uuid, major, minor = key.split(":")
        return {"uuid": uuid, "major": int(major), "minor": int(minor), "tx_power": None}

    def tick(self, wall: float, mono: float) -> None:
        """What time it is, by Home Assistant's clock and by the monotonic one:
        once a build, before its adverts are handed to hear()."""
        stepped = self._tidied is not None and abs((wall - mono) - (self._wall - self._mono)) > _CLOCK_STEP_S
        self._wall, self._mono = wall, mono
        if stepped:
            self._use, self._deaf_until = {}, mono + _CLOCK_SETTLES_S
        if self._tidied is None or mono - self._tidied >= _TIDY_S:
            self._tidy()

    def hear(self, uuid_key: str, mac: str, age_s: float, said: Any) -> None:
        """One address's newest advert with this id, heard `age_s` ago."""
        rec = self.ids.get(uuid_key)
        if rec is not None and self.admit(uuid_key, mac, self._wall - max(age_s, 0.0), said):
            return
        if age_s < 0 or self._mono < self._deaf_until:
            return                                   # the clock was put right, and this is from before
        at = self._mono - age_s
        use = self._use.setdefault(uuid_key, {})
        u = use.setdefault(mac, {"first": at, "last": at, "n": 1, "said": said})
        u["said"] = said or u["said"]
        # A later advert, not the same one aged by another receiver's clock.
        if at > u["last"] + READVERTISE_DROP_S:
            u["last"], u["n"] = at, u["n"] + 1
        if (rec is not None and len(rec["macs"]) < SHARED_MAX and u["n"] >= SHARED_HEARD
                and u["last"] - u["first"] >= SHARED_MAY_ROTATE_S):
            # It kept its address longer than anything that changes one.
            rec["macs"][mac], self.dirty = self._wall - age_s, True
            del use[mac]
            if not rec["lasted"] and not any(at - v["last"] < _ABANDONED_S for v in use.values()):
                rec["lasted"] = mac                  # nobody else was that one object
                self.unchecked.add(uuid_key)

    def admit(self, uuid_key: str, mac: str, at: float, said: Any) -> bool:
        """Is this address that sent a shared id one of its beacons? It is if it
        keeps. `at`: when it was heard, by Home Assistant's clock."""
        macs = self.ids[uuid_key]["macs"]
        if mac not in macs:
            if len(macs) >= SHARED_MAX or not keeps_beside(mac, said, macs):
                return False
            macs[mac], self.dirty = at, True
        elif at - macs[mac] > 86400:                 # when it was last about, to the day: not a write a poll
            macs[mac], self.dirty = at, True
        return True

    def in_use_together(self, uuid_key: str, macs: Any) -> set[str]:
        """Those of `macs` in use beside another one of them, not just before
        or after it: what tells a pack from a device changing its address
        while both addresses are still in the last minute's adverts."""
        use = {m: u for m, u in self._use.get(uuid_key, {}).items() if m in macs}
        out: set[str] = set()
        for a, b in combinations(use, 2):
            if self._together(use[a], use[b]) > BRIDGE_MIN_SILENCE_S:
                out.update((a, b))
        return out

    @staticmethod
    def _together(a: dict[str, Any], b: dict[str, Any]) -> float:
        """The stretch in which both addresses were in use, in seconds; 0 or
        less when one came after the other."""
        return min(a["last"], b["last"]) - max(a["first"], b["first"])

    def prove(self, uuid_key: str, known: dict[str, Any], names: dict[str, str]) -> bool:
        """Whether this id is now proven to be shared (it wasn't before).

        `known`: every address that has sent it, as far as PadSpan remembers,
        with what a radio said of each; `names`: the names a person gave them."""
        if uuid_key in self.ids:
            return False
        use, known = self._use.get(uuid_key, {}), dict(known)
        for mac, u in use.items():
            known[mac] = known.get(mac) or u["said"]
        often = sorted(m for m, u in use.items() if u["n"] >= SHARED_HEARD)
        apart = {m for a, b in combinations(often, 2) if self._together(use[a], use[b]) >= (
            SHARED_S if _both_stay(a, known[a], b, known[b]) else SHARED_MAY_ROTATE_S) for m in (a, b)}
        why = "in use at the same time"
        if not apart:
            apart = {m for a, b in combinations(sorted(names), 2) if names[a] != names[b]
                     and _both_stay(a, known.get(a), b, known.get(b))
                     and (a[:8] == b[:8] or known.get(a) == known.get(b) == "public") for m in (a, b)}
            why = "named as two things"
        if not apart:
            return False
        macs = [*sorted(apart), *(m for m in sorted(known) if m not in apart and keeps_beside(m, known[m], apart))]
        self.ids[uuid_key] = {"why": why, "since": self._wall, "heir": "", "lasted": "", "macs": {
            m: self._wall - (self._mono - use[m]["last"]) if m in use else 0.0 for m in macs[:SHARED_MAX]}}
        self._use.pop(uuid_key, None)
        self.unchecked.add(uuid_key)
        self.dirty = True
        return True

    def again(self, uuid_key: str | None = None) -> None:
        """Look for marks on this id again in a few minutes (something could not
        be saved); with no id, on all of them at the next build (a restore)."""
        if uuid_key:
            self._later.add(uuid_key)
        else:
            self.unchecked = set(self.ids)

    def _tidy(self) -> None:
        """Forget addresses nothing can be proven by any more. A beacon on an
        address for each minute, or each second, has thousands a day, and half
        of all random ones look like ones that keep."""
        now, self._tidied = self._mono, self._mono
        self.unchecked |= self._later
        self._later = set()

        def _lasts(mac: str, u: dict[str, Any]) -> bool:
            idle = now - u["last"]
            return idle < _ABANDONED_S or (idle < _FORGOTTEN_S and u["n"] >= SHARED_HEARD and stays(mac, u["said"]) is True)
        left = {key: {m: use[m] for m in sorted(kept, key=lambda m: -use[m]["last"])[:SHARED_MAX]}
                for key, use in self._use.items() if (kept := [m for m, u in use.items() if _lasts(m, u)])}
        newest = sorted(left, key=lambda k: -max(u["last"] for u in left[k].values()))[:_IDS_MAX]
        self._use = {key: left[key] for key in newest}

    def heir(self, uuid_key: str, names: dict[str, str], old_name: str) -> tuple[str, bool]:
        """(The beacon that gets what a person made on the id while it was one
        object, whether its name and pin go too.) The one that got it before;
        else the one that wears the same name; else the one without a name, the
        last heard if several; else, each having a name of its own, the last
        heard, without name and pin."""
        macs = self.ids[uuid_key]["macs"]
        if self.ids[uuid_key]["heir"] in macs:
            return self.ids[uuid_key]["heir"], True
        same = [m for m in macs if old_name and names.get(m) == old_name]
        unnamed = [m for m in macs if not names.get(m)]
        return min(same or unnamed or macs, key=lambda m: (-macs[m], m)), bool(same or unnamed)
