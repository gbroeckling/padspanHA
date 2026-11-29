# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Ingest policy — one place that decides whether an advertisement becomes an object.

WHY THIS IS A MODULE AND NOT AN `if` STATEMENT
==============================================
The immediate problem is one device: a garage keypad that rotates its private
address every 1.6 seconds. Constant UUID/major/minor, stationary, uninteresting
— and about **54,000 objects a day** from one piece of hardware. No history TTL
holds that back, because the TTL bounds how long an object lives, not how fast
they arrive.

The general problem is the one a commercial site has. A large building contains
hundreds of devices nobody wants to track: staff phones, contractor tags,
digital signage, POS terminals, wireless peripherals. Each costs CPU on every
poll, memory in the cache, bytes in every live_snapshot, and rows in history.
**The cost driver is churn rate, not device count** — a static beacon costs one
object; a fast rotator costs tens of thousands. Ten bad devices can cost more
than ten thousand good ones.

At that scale, a list of individual devices is unmaintainable: you cannot ask a
facilities manager to enumerate MACs that change every second. So the policy
matches on things that DON'T change — the stable beacon identity, the vendor
OUI, an iBeacon UUID across every major/minor — and it is one function so that
every future capability (auto-detected noise candidates, per-site templates,
churn budgets) plugs in here rather than scattering checks through the ingest
path.

TWO RULES THIS MODULE WILL NOT BREAK
====================================
1. **A mask is never a delete.** Nothing is removed, forgotten or rewritten.
   Clear the policy and every device returns on the next poll, with its
   history intact. This is the same promise `excluded_scanners` makes.
2. **Masking is measured.** Every decision increments a counter with a reason,
   so an operator can answer "what is this saving me, and what have I hidden?"
   A silent filter is indistinguishable from a bug.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

# Actions a rule can take. Deliberately only two for now: the interesting
# question is WHAT to match, not what to do about it, and every additional
# action is a new thing to explain.
ALLOW = "allow"
MASK = "mask"


@dataclass(frozen=True)
class Identity:
    """What is known about an advertiser at the moment of ingest.

    Everything here except `addr` is stable across a MAC rotation, which is the
    whole point: `addr` is the one field a rotating device changes, so it is the
    one field a durable rule must not depend on.
    """

    addr: str = ""            # the MAC being worn right now
    key: str = ""             # stable identity, e.g. "ibeacon:uuid:major:minor"
    uuid: str = ""            # iBeacon UUID, stable across major/minor
    name: str = ""            # advertised/local name, when there is one
    also: tuple = ()          # other keys the same thing is listed under

    def key_forms(self) -> tuple:
        """Every way this thing can be written in a list of keys.

        Its key, any other key it is listed under (one beacon of a pack is
        "ibeacon:<uuid>:<major>:<minor>:<address>"), and its address: bare, as
        the object list shows a plain device's address, or "ble:<address>", a
        plain device's key. A key copied from the object list hides the object
        it was copied from, whichever of these it is.
        """
        a = (self.addr or "").upper()
        forms = [(self.key or "").upper(), *(str(k).upper() for k in self.also if k)]
        if a:
            forms += [a, "BLE:" + a]
        return tuple(f for f in forms if f)

    @property
    def oui(self) -> str:
        """Vendor prefix of the current MAC.

        Only meaningful for a PUBLIC address. A resolvable private address has
        random top bits, so its OUI is noise — `matches()` therefore never uses
        the OUI on its own to mask something; a rule must ask for it.
        """
        a = (self.addr or "").upper()
        return a[:8] if len(a) >= 8 else ""


@dataclass(frozen=True)
class Rule:
    """One match → one action, with a reason a human can read back.

    A rule with no match fields matches nothing. That is deliberate: an empty
    rule that matched everything would be a way to silence a whole site by
    accident, and this is exactly the kind of setting that gets pasted between
    installs.
    """

    action: str = MASK
    reason: str = ""
    keys: frozenset = field(default_factory=frozenset)   # exact stable keys
    uuids: frozenset = field(default_factory=frozenset)  # iBeacon UUID, any major/minor
    ouis: frozenset = field(default_factory=frozenset)   # vendor prefix, public MACs
    addrs: frozenset = field(default_factory=frozenset)  # exact MACs, for static devices
    # Exact advertised names. For what has nothing else that lasts: one name
    # ESPresense gave a service's adverts ("sd:0xfef1") on thousands of
    # non-resolvable private addresses (#91). Its key is the address it wears
    # now and its OUI is random, so no other field can hold it.
    names: frozenset = field(default_factory=frozenset)

    def matches(self, ident: Identity) -> bool:
        if not (self.keys or self.uuids or self.ouis or self.addrs or self.names):
            return False
        if self.keys and any(k in self.keys for k in ident.key_forms()):
            return True
        if self.uuids and (ident.uuid or "").upper() in self.uuids:
            return True
        if self.addrs and (ident.addr or "").upper() in self.addrs:
            return True
        if self.ouis and ident.oui and ident.oui in self.ouis:
            return True
        if self.names and (ident.name or "").strip().upper() in self.names:
            return True
        return False


def _upper_set(values: Iterable[Any]) -> frozenset:
    return frozenset(str(v).strip().upper() for v in (values or []) if str(v).strip())


class IngestPolicy:
    """The decision, plus what it cost.

    Built fresh from settings each poll — the same contract `excluded_scanners`
    has, so toggling a rule takes effect on the next snapshot rather than at the
    next restart.
    """

    def __init__(self, rules: list[Rule] | None = None) -> None:
        self.rules: list[Rule] = list(rules or [])
        self.masked: dict[str, int] = {}   # reason → count, this poll
        # Everything any rule matches on, for could_match(): a rule matches
        # when one of its lists does, so "some rule matches" is the same
        # tests against the lists of all the rules together.
        self._keys = frozenset().union(*(r.keys for r in self.rules))
        self._uuids = frozenset().union(*(r.uuids for r in self.rules))
        self._ouis = frozenset().union(*(r.ouis for r in self.rules))
        self._addrs = frozenset().union(*(r.addrs for r in self.rules))
        self._names = frozenset().union(*(r.names for r in self.rules))

    @classmethod
    def from_settings(cls, data: dict[str, Any] | None) -> "IngestPolicy":
        """Read `excluded_objects` and `ingest_rules` out of the settings dict.

        `excluded_objects` is the simple form — a flat list of keys, one per
        device, each written as the object list shows it: an object's key or
        its address (Identity.key_forms). `ingest_rules` is the general form.
        Both end up as Rules so there is only ever one thing to evaluate.
        """
        d = data or {}
        rules: list[Rule] = []

        simple = _upper_set(d.get("excluded_objects"))
        if simple:
            rules.append(Rule(action=MASK, reason="excluded by the user", keys=simple))

        for raw in (d.get("ingest_rules") or []):
            if not isinstance(raw, dict):
                continue
            match = raw.get("match") if isinstance(raw.get("match"), dict) else {}
            rule = Rule(
                action=MASK if str(raw.get("action") or MASK) == MASK else ALLOW,
                reason=str(raw.get("reason") or "ingest rule"),
                keys=_upper_set(match.get("keys")),
                uuids=_upper_set(match.get("uuids")),
                ouis=_upper_set(match.get("ouis")),
                addrs=_upper_set(match.get("addrs")),
                names=_upper_set(match.get("names")),
            )
            # A rule that matches nothing is dropped rather than stored, so the
            # diagnostics count reflects rules that can actually fire.
            if rule.keys or rule.uuids or rule.ouis or rule.addrs or rule.names:
                rules.append(rule)
        return cls(rules)

    def decide(self, ident: Identity, count: bool = True) -> tuple[str, str]:
        """Return (action, reason). First matching rule wins.

        ALLOW rules are honoured and stop evaluation, so a broad mask can be
        given a narrow exception — "mask this whole vendor except the two tags
        we actually issued" — without inverting the whole list.

        count=False asks without counting: for a device this poll has already
        counted, met again in another form (its row in the object history).
        """
        if self.could_match(ident.addr, (ident.key, *ident.also), ident.uuid, ident.name):
            for rule in self.rules:
                if rule.matches(ident):
                    if rule.action == MASK and count:
                        self.masked[rule.reason] = self.masked.get(rule.reason, 0) + 1
                    return rule.action, rule.reason
        return ALLOW, ""

    def could_match(self, addr: str, keys: Iterable[str], uuid: str = "", name: str = "") -> bool:
        """Whether any rule, MASK or ALLOW, matches a thing with this address,
        these keys (its key and any other it is listed under), this iBeacon
        UUID and this name: exactly when decide() would find a rule for it.

        A few set lookups whatever the number of rules, and no Identity to
        build. The object history is asked row by row on every poll, and
        nearly every row of a long one is named by no rule.
        """
        a = (addr or "").upper()
        if a:
            if a in self._addrs or a in self._keys or ("BLE:" + a) in self._keys:
                return True
            if self._ouis and len(a) >= 8 and a[:8] in self._ouis:
                return True
        if uuid and self._uuids and uuid.upper() in self._uuids:
            return True
        if name and self._names and name.strip().upper() in self._names:
            return True
        if self._keys:
            for k in keys:
                if k and str(k).upper() in self._keys:
                    return True
        return False

    def is_masked(self, ident: Identity, count: bool = True) -> bool:
        return self.decide(ident, count)[0] == MASK

    @property
    def active(self) -> bool:
        """True when there is anything to evaluate.

        The ingest path checks this to skip the work entirely on the
        overwhelming majority of installs, which have no rules at all.
        """
        return bool(self.rules)

    def diagnostics(self) -> dict[str, Any]:
        """What was hidden, and why — never a silent filter."""
        return {
            "rules": len(self.rules),
            "masked_total": sum(self.masked.values()),
            "masked_by_reason": dict(sorted(self.masked.items(), key=lambda kv: -kv[1])),
        }
