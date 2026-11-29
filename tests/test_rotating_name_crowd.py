"""One name on a crowd of rotating addresses stays one bounded device (#91).

An install with three ESPresense receivers had one object, `sd:0xfef1` (the
name ESPresense gives a service's adverts when there is no other), holding
7,957 non-resolvable private addresses, about 25 more a minute: every
passer-by's, grouped by the same-name merge (D3). Each build gathered all of
them into the leading address, shipped them in every snapshot and saved them
in the object history whenever the lead was an address the history had not
kept yet. And no rule could hide it: its key is the address it wears now.

Here: that crowd, heard over several builds with the lead changing, next to a
few ordinary devices. On non-resolvable addresses (as it was) the merges keep
every one apart and the history keeps none: nothing ties them to each other.
On resolvable ones (unresolved here: no key for them) the name groups them as
before, and the cap keeps that group small.
"""

from __future__ import annotations

import asyncio
import builtins
import random

import pytest

from custom_components.padspan_ha import bluetooth_live as _bl
from custom_components.padspan_ha import snapshot_builder as SB
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_OBJECT_HISTORY, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.ws_common import _ALL_ADDR_CAP
from tests import golden_snapshot as gs
from tests import room_speed_sim as sim

CROWD = "sd:0xfef1"
FIRST = 600          # heard before the first build
EACH = 30            # new addresses between builds
BUILDS = 6
PLAIN = "C4:00:00:00:00:E1"   # a public address, a name of its own


def _crowd_address(rng: random.Random, nrpa: bool = False) -> str:
    """A private address, the random bit set: resolvable (top two bits 01) or,
    with nrpa, non-resolvable (top two bits 00)."""
    b = [rng.randrange(256) for _ in range(6)]
    b[0] = (b[0] & 0x3F) | (0x02 if nrpa else 0x42)
    return ":".join(f"{x:02X}" for x in b)


def _run(monkeypatch: pytest.MonkeyPatch, rules: list | None = None, later: list | None = None,
         nrpa: bool = False, later_s: float = 5 * 3600, followed: list | None = None) -> dict:
    """The builds; with `later`, one more later_s on with those rules (five
    hours: every advert gone, older than the 4-hour BLE timeout, the history
    kept, a day)."""
    rng = random.Random(91)
    clock = sim.Clock()
    scanners = {gs.KITCHEN: gs.ESPHomeScanner(gs.KITCHEN, "Kitchen Proxy", "active"),
                gs.LOUNGE: gs.ESPHomeScanner(gs.LOUNGE, "lounge-proxy")}
    manager = sim.FakeManager(list(scanners.values()))
    hass, _stores = gs._house()
    if rules is not None:
        hass.data[DOMAIN][DATA_SETTINGS].data["ingest_rules"] = rules
    if followed is not None:
        hass.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = followed
    bumped: list[tuple[str, int]] = []
    monkeypatch.setattr(T, "bump", lambda _h, event, n=1: bumped.append((event, n)) or True)
    sorted_items = [0]
    real_sorted = builtins.sorted

    def _counting_sorted(it, *a, **kw):
        out = real_sorted(it, *a, **kw)
        sorted_items[0] += len(out)
        return out

    out: dict = {"builds": [], "bumped": bumped, "crowd": []}
    loop = asyncio.new_event_loop()
    bl_box: list = [None]
    try:
        with gs._pinned(clock, manager, list(scanners.values()), bl_box, [gs.PrivateBLEResolver(hass)]):
            bl = bl_box[0] = _bl.BluetoothLive(hass)
            t = 10.0
            for i in range(FIRST):
                a = _crowd_address(rng, nrpa)
                out["crowd"].append(a)
                gs._hear(gs._h(t - 9 + i * 0.01, a, {gs.KITCHEN: rng.randrange(-95, -60)}, name=CROWD),
                         clock, scanners, bl)
            for n in range(BUILDS):
                latest = []
                for i in range(EACH if n else 0):
                    a = _crowd_address(rng, nrpa)
                    latest.append(a)
                    # Stronger than any before it, so the lead changes each build.
                    gs._hear(gs._h(t + i * 0.01, a, {gs.KITCHEN: -59 + n}, name=CROWD), clock, scanners, bl)
                out["crowd"] += latest
                # Ordinary devices: a doorbell, and one car on two random addresses.
                gs._hear(gs._h(t + 1, PLAIN, {gs.LOUNGE: -45}, name="Doorbell"), clock, scanners, bl)
                gs._hear(gs._h(t + 1.1, gs.CAR_A, {gs.LOUNGE: -75}, name="EX90"), clock, scanners, bl)
                gs._hear(gs._h(t + 1.2, gs.CAR_B, {gs.LOUNGE: -74}, name="EX90"), clock, scanners, bl)
                clock.t = t + 2
                sorted_items[0] = 0
                monkeypatch.setattr(SB, "sorted", _counting_sorted, raising=False)
                snap = loop.run_until_complete(SB._build_live_snapshot(hass))
                monkeypatch.delattr(SB, "sorted", raising=False)
                hist = hass.data[DOMAIN].get(DATA_OBJECT_HISTORY) or {}
                out["builds"].append({
                    "snap": snap, "latest": latest, "sorted_items": sorted_items[0],
                    "heard": list(out["crowd"]),
                    "history": {k: list(v.get("all_addresses") or ()) for k, v in hist.items()},
                })
                t += 5.0
            if later is not None:
                hass.data[DOMAIN][DATA_SETTINGS].data["ingest_rules"] = later
                clock.t = t + later_s
                out["later"] = loop.run_until_complete(SB._build_live_snapshot(hass))
    finally:
        loop.close()
    return out


def _crowd_objects(snap: dict) -> list[dict]:
    return [o for o in snap["objects"]["list"] if o.get("name") == CROWD]


def test_the_crowd_is_one_device_that_keeps_its_freshest_addresses_only(monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(monkeypatch)
    crowd = set(run["crowd"])
    leads = set()
    for n, b in enumerate(run["builds"]):
        objs = _crowd_objects(b["snap"])
        assert len(objs) == 1, f"build {n}: {len(objs)} crowd objects"
        addrs = objs[0]["all_addresses"]
        leads.add(objs[0]["key"])
        # Bounded, in the snapshot and in the history, whoever leads.
        assert len(addrs) == _ALL_ADDR_CAP, f"build {n}: {len(addrs)} addresses on one device"
        assert addrs == sorted(set(addrs)) and set(addrs) <= crowd
        for key, kept in b["history"].items():
            assert len(kept) <= _ALL_ADDR_CAP, f"build {n}: history row {key} holds {len(kept)}"
        # The freshest are the ones kept: everything heard since the last build.
        assert set(b["latest"]) <= set(addrs), f"build {n}: a just-heard address was dropped"
        # The work stays linear in the adverts: a few sorts of the crowd, not
        # one per member (merged one by one it was the square: ~180,000 here).
        assert b["sorted_items"] < 20 * len(crowd), f"build {n}: {b['sorted_items']} list items sorted"
    assert len(leads) > 1, "the lead never changed, so the uncapped path was never taken"
    # The opt-in report counts it: once a build, at its literal name.
    capped = [n for e, n in run["bumped"] if e == "merge_addresses_capped"]
    assert len(capped) == BUILDS and all(n >= 1 for n in capped)
    assert all(b["snap"]["raw_counts"].get("addresses_capped", 0) >= 1 for b in run["builds"])


@pytest.mark.parametrize("nrpa", [False, True], ids=["resolvable", "non-resolvable"])
def test_ordinary_devices_merge_exactly_as_before(monkeypatch: pytest.MonkeyPatch, nrpa: bool) -> None:
    run = _run(monkeypatch, nrpa=nrpa)
    for b in run["builds"]:
        objs = {o["key"]: o for o in b["snap"]["objects"]["list"]}
        bell = [o for o in objs.values() if o.get("address") == PLAIN]
        assert len(bell) == 1 and bell[0].get("all_addresses") in (None, [], [PLAIN])
        car = [o for o in objs.values() if o.get("name") == "EX90"]
        assert len(car) == 1
        assert car[0]["all_addresses"] == sorted([gs.CAR_A, gs.CAR_B])
        assert car[0]["_dedup_reason"] == "same_name:EX90"
    # Nothing but the crowd is ever capped.
    assert "merge_addresses_capped" not in {e for e, _n in _run_without_crowd(monkeypatch)}


def _run_without_crowd(monkeypatch: pytest.MonkeyPatch) -> list:
    global FIRST, EACH
    saved = FIRST, EACH
    FIRST, EACH = 0, 0
    try:
        return _run(monkeypatch)["bumped"]
    finally:
        FIRST, EACH = saved


def test_a_rule_on_the_name_hides_the_crowd_whatever_address_it_wears(monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(monkeypatch, rules=[{"reason": "fef1 crowd", "match": {"names": [CROWD]}}])
    for b in run["builds"]:
        assert _crowd_objects(b["snap"]) == []
        assert not set(run["crowd"]) & {a for kept in b["history"].values() for a in kept}
        names = {o.get("name") for o in b["snap"]["objects"]["list"]}
        assert {"Doorbell", "EX90"} <= names
    assert ("merge_addresses_capped", 1) not in run["bumped"]


def test_a_rule_on_the_name_also_hides_what_the_history_kept_of_the_crowd(monkeypatch: pytest.MonkeyPatch) -> None:
    # Off the air, the crowd comes back from the history as any device does...
    assert _crowd_objects(_run(monkeypatch, later=[])["later"])
    # ...until a rule names it: no live advert is left to mask it by address.
    hidden = _run(monkeypatch, later=[{"reason": "fef1 crowd", "match": {"names": [CROWD]}}])["later"]
    assert _crowd_objects(hidden) == []


# ── Non-resolvable private addresses: never grouped, never kept ──────────────

def _first_crowd_address(nrpa: bool) -> str:
    return _crowd_address(random.Random(91), nrpa)


def test_non_resolvable_addresses_are_never_grouped(monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(monkeypatch, nrpa=True)
    crowd = set(run["crowd"])
    assert all(int(a[:2], 16) >> 6 == 0 for a in crowd)
    for n, b in enumerate(run["builds"]):
        objs = _crowd_objects(b["snap"])
        # One object for each address heard, each holding its own address only.
        assert sorted(o["address"] for o in objs) == sorted(b["heard"]), f"build {n}"
        for o in objs:
            assert o.get("all_addresses") in (None, [], [o["address"]]), f"build {n}: {o['key']} grouped"
            assert "_dedup_reason" not in o and "rotations" not in str(o.get("name"))
        # The history keeps none of them, as a row or inside one.
        assert not crowd & {k.split(":", 1)[1] for k in b["history"]}, f"build {n}: a row kept"
        assert not crowd & {a for kept in b["history"].values() for a in kept}, f"build {n}: kept in a row"
        assert b["snap"]["raw_counts"].get("nrpa_kept_apart") == len(objs)
        assert "addresses_capped" not in b["snap"]["raw_counts"]
    # The opt-in report: once a build, at its literal name; nothing capped.
    events = [e for e, _n in run["bumped"]]
    assert events.count("merge_nrpa_kept_apart") == BUILDS
    assert "merge_addresses_capped" not in events


def test_non_resolvable_addresses_leave_the_list_once_unheard(monkeypatch: pytest.MonkeyPatch) -> None:
    # Sixteen minutes on, every advert still in the BLE cache (4 hours): only
    # what someone looks after (followed here) is still listed.
    mine = _first_crowd_address(True)
    later = _run(monkeypatch, nrpa=True, later=[], later_s=16 * 60, followed=[mine])["later"]
    assert [o["address"] for o in _crowd_objects(later)] == [mine]
    assert later["raw_counts"].get("nrpa_dropped", 0) >= FIRST + EACH * (BUILDS - 1) - 1
    names = {o.get("name") for o in later["objects"]["list"]}
    assert {"Doorbell", "EX90"} <= names
    # Ten minutes on, they are all still there: heard within the window.
    soon = _run(monkeypatch, nrpa=True, later=[], later_s=10 * 60)["later"]
    assert len(_crowd_objects(soon)) == FIRST + EACH * (BUILDS - 1)


def test_resolvable_crowd_still_comes_back_from_the_history(monkeypatch: pytest.MonkeyPatch) -> None:
    # The non-resolvable crowd is in no history to come back from.
    assert _crowd_objects(_run(monkeypatch, later=[], nrpa=False)["later"])
    assert not _crowd_objects(_run(monkeypatch, later=[], nrpa=True)["later"])
