# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A big Bluetooth crowd (#91): past HOLD_STRANGERS_OVER strangers in the
object history, each live update carries what was heard in the last 15
minutes, everything someone looks after and every entity. The older strangers
stay in the history and come on request (snapshot_builder.held_objects,
padspan_ha/objects_held), each as the list showed it before, folded by the
guessing merges as it was. Once on it stays on down to HOLD_STRANGERS_UNDER.
Below the count nothing changes (tests/test_golden_snapshot.py holds the house
without a crowd byte for byte).

Built in the golden house (tests/golden_snapshot.py) with strangers added to
its history file, as the bench for #91 does. The crowd's first byte is 0xC4:
a static random address, not a throwaway one, and with 0x02 clear none of the
guessing merges takes it, so each is one row in either list. FOLD and
FOLD_HELD are strangers the merges do take (one maker payload on random
addresses, D4): one group led by a device heard a minute ago, one with no
member heard for hours.
"""

from __future__ import annotations

import asyncio
import random
from collections import OrderedDict
from types import SimpleNamespace as NS

import pytest

from custom_components.padspan_ha import snapshot_builder as SB
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_OBJECT_HISTORY, DOMAIN
from custom_components.padspan_ha.device_registry import DeviceRegistry
from custom_components.padspan_ha.merge_guard import MergeGuard, looked_after
from custom_components.padspan_ha.object_store import ObjectStore
from tests import golden_snapshot as gsn
from tests import golden_tools as gt
from tests import room_speed_sim as sim

pytestmark = gt.FULL_EDITION_ONLY

# Not heard for 15 minutes or more at the first build, each looked after one way.
LABELLED_ONLY = "C4:EE:00:00:00:01"      # a label in the store, none in its row
FOLLOWED = "C4:EE:00:00:00:02"           # followed
HA_DEVICE = "C4:EE:00:00:00:03"          # on a Home Assistant device
LINKED = "C4:EE:00:00:00:04"             # with a linked entity
SOON = "C4:EE:00:00:00:05"               # a stranger 14 minutes old at the first build
NOW = "C4:EE:00:00:00:06"                # a stranger 2 minutes old
FOLD_LEAD = "D6:EE:00:00:00:07"          # heard a minute ago; FOLD's payload
FOLD_MD = {"117": "0x42 0x04 0x01 0x80 0x20 0x60"}
FOLD_HELD_MD = {"6": "0x01 0x09 0x20 0x02 0x22"}
# One listed device (heard a minute ago) and held ones each merge kind folds
# together (D2 an Eddystone ID, the held one louder; D3 a name; D5 Apple's
# kind of advert, D6 a service, D7 nothing at all, all three with no
# receiver's reading, so the same "scanner set").
EDDY = {"0000feaa-0000-1000-8000-00805f9b34fb": "0x00 0xe7" + " 0x11" * 10 + " 0x22" * 6}
MERGE_KINDS = {
    "D2": ("E2:EE:00:00:00:%02X", dict(service_data=EDDY)),
    "D3": ("DA:EE:00:00:01:%02X", dict(name="Galaxy Buds2")),
    "D5": ("DA:EE:00:00:02:%02X", dict(manufacturer_data={"76": "0x10 0x05 0x01 0x1c 0x2a 0x3b"}, sources=[])),
    "D6": ("DA:EE:00:00:03:%02X", dict(service_uuids=["0000fe9f-0000-1000-8000-00805f9b34fb"], sources=[])),
    "D7": ("DA:EE:00:00:04:%02X", dict(sources=[])),
}


def _row(addr: str, age_s: float, **extra) -> dict:
    seen = sim.Clock.EPOCH0 - age_s
    return {"key": "ble:" + addr, "kind": "ble", "address": addr, "name": addr, "rssi": -82,
            "sources": [{"source": gsn.OFFICE, "rssi": -82, "age_s": 0.0}], "manufacturer_data": {},
            "service_data": {}, "service_uuids": [], "connectable": False, "identified": False,
            "linked_entities": [], "device": None, "_first_seen": seen - 600.0, "_last_seen_ts": seen,
            "_cache_age_s": 0.0, **extra}


def _crowd(n: int) -> dict:
    """n strangers last heard 1 to 20 hours before the first build; a radio
    said the address type of every third (type_known_pc counts them)."""
    out = {}
    for i in range(n):
        addr = "C4:5A:%02X:%02X:%02X:%02X" % ((i >> 16) & 0xFF, (i >> 8) & 0xFF, i & 0xFF, (i * 7) & 0xFF)
        out["ble:" + addr] = _row(addr, 3600.0 + (i * 37) % (19 * 3600), **({"address_type": "random"} if i % 3 == 0 else {}))
    return out


def _folding() -> dict:
    """Strangers the guessing merges fold: 30 on FOLD_MD (their lead heard a
    minute ago, so listed) and 20 on FOLD_HELD_MD, all hours old."""
    out = {"ble:" + FOLD_LEAD: _row(FOLD_LEAD, 60.0, manufacturer_data=dict(FOLD_MD))}
    for i in range(30):
        a = "D6:5A:00:00:01:%02X" % i
        out["ble:" + a] = _row(a, 3600.0 + 97 * i, manufacturer_data=dict(FOLD_MD))
    for i in range(20):
        a = "D6:5A:00:00:02:%02X" % i
        out["ble:" + a] = _row(a, 5000.0 + 97 * i, manufacturer_data=dict(FOLD_HELD_MD))
    for shape, extra in MERGE_KINDS.values():
        for i, age in enumerate((60.0, 4000.0, 6000.0)):
            a = shape % i
            row = _row(a, age, **{k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
                                  for k, v in extra.items()})
            if shape.startswith("E2"):
                row["rssi"] = -95 if i == 0 else -45      # the held ones louder: one of them leads
            out["ble:" + a] = row
    return out


def _house(monkeypatch, n: int, extra: dict | None = None) -> None:
    history = {**gsn.HISTORY_ON_DISK, **_crowd(n), **_folding(), **(extra or {})}
    history.update({"ble:" + a: _row(a, age) for a, age in (
        (LABELLED_ONLY, 7200.0), (FOLLOWED, 7200.0), (SOON, 840.0), (NOW, 120.0))})
    history["ble:" + HA_DEVICE] = _row(HA_DEVICE, 7200.0, device={"id": "d_x", "name": "Fridge"})
    history["ble:" + LINKED] = _row(LINKED, 7200.0, linked_entities=["sensor.fridge_door"])
    monkeypatch.setattr(gsn, "HISTORY_ON_DISK", history)
    monkeypatch.setattr(gsn, "LABELS", {**gsn.LABELS, LABELLED_ONLY: "Spare remote"})
    monkeypatch.setattr(gsn, "SETTINGS", {**gsn.SETTINGS, "followed_addrs": [*gsn.SETTINGS["followed_addrs"], FOLLOWED]})


def _builds(monkeypatch, n: int, over: int | None = None, under: int | None = None,
            start_on: bool = False, extra: dict | None = None, prep=None) -> list[dict]:
    """The golden house's six builds with n strangers (and `extra` history
    rows): each build's snapshot, its held state, the held answer and adverts
    at that moment and the history's strangers. `start_on`: the switch was
    on before. `prep(hass)`: run before the first build."""
    _house(monkeypatch, n, extra)
    if over is not None:
        monkeypatch.setattr(SB, "HOLD_STRANGERS_OVER", over)
    if under is not None:
        monkeypatch.setattr(SB, "HOLD_STRANGERS_UNDER", under)
    orig = SB._build_live_snapshot
    out: list[dict] = []

    async def build(hass):
        if start_on and not out:
            hass.data[DOMAIN][SB._HOLD_ON] = True
        if prep is not None and not out:
            prep(hass)
        snap = await orig(hass)
        answer = await SB.held_objects(hass)
        hs = hass.data[DOMAIN].get(SB._HELD)
        out.append({"snap": snap, "held": answer["list"], "log": answer["log"], "hs": hs,
                    "held_keys": list(hs["ts"]) if hs else [],
                    "hass": hass,
                    "held_ads": list(await SB.held_adverts(hass)),
                    "strangers": SB._history_strangers(hass.data[DOMAIN][DATA_OBJECT_HISTORY])})
        return snap
    monkeypatch.setattr(SB, "_build_live_snapshot", build)
    gsn.run()
    return out


@pytest.fixture(scope="module")
def big():
    mp = pytest.MonkeyPatch()
    try:
        return _builds(mp, 2500)
    finally:
        mp.undo()


@pytest.fixture(scope="module")
def before():
    """The same house with the switch out of reach: the list as it was."""
    mp = pytest.MonkeyPatch()
    try:
        return _builds(mp, 2500, over=10**9)
    finally:
        mp.undo()


def _keys(objs) -> set[str]:
    return {o.get("key") for o in objs}


def _shown(b: dict) -> dict:
    """What the panel shows with the answer in: the update's devices, then
    the answer's, each key once."""
    shown = {o["key"]: o for o in b["snap"]["objects"]["list"]}
    for o in b["held"]:
        assert o["key"] not in shown, o["key"]
        shown[o["key"]] = o
    return shown


def _as_before(b_new: dict, b_old: dict) -> None:
    """The update's devices and the answer's are the list before, row for row
    and field for field, but for the away marking the panel's update gives
    every row (ws_live_snapshot; the answer's held rows have it) and held_ts
    (a row's time, for the panel); the counts and the merges' report counts
    are the ones before."""
    old_rows = {o["key"]: o for o in b_old["snap"]["objects"]["list"]}
    shown = _shown(b_new)
    assert set(shown) == set(old_rows), sorted(set(shown) ^ set(old_rows))[:6]
    held = _keys(b_new["held"])
    for k, got in shown.items():
        got, want = dict(got), dict(old_rows[k])
        if k in held:
            assert got.pop("held_ts") == b_new["hs"]["ts"][k]
            assert got.pop("away") is True and got.pop("room") == ""
            want.pop("room", None)
            assert not {"_first_seen", "_last_seen_ts", "_cache_age_s"} & set(got)
        else:
            got.pop("held_ts", None)
        assert got == want, (k, sorted(f for f in set(got) | set(want) if got.get(f) != want.get(f)))
    sm, was = b_new["snap"]["objects"]["summary"], b_old["snap"]["objects"]["summary"]
    assert {k: v for k, v in sm.items() if not k.startswith("held_")} == was
    assert sm["total"] == len(old_rows)
    raw = dict(b_new["snap"].get("raw_counts") or {})
    assert raw.pop("objects_held") == sm["held_old"]
    assert raw == (b_old["snap"].get("raw_counts") or {})


def test_below_the_count_every_stranger_is_listed_as_before(monkeypatch):
    builds = _builds(monkeypatch, 1500)
    for b in builds:
        snap = b["snap"]
        assert b["strangers"] <= SB.HOLD_STRANGERS_OVER
        assert not [k for k in snap["objects"]["summary"] if k.startswith("held_")]
        assert "objects_held" not in snap.get("raw_counts", {}) and "held_log" not in snap["ble"]
        assert snap["objects"]["summary"]["total"] == len(snap["objects"]["list"])
        assert b["held"] == [] and b["hs"] is None
        assert not {SB._HELD, SB._HELD_ANSWER, SB._MERGE_MEMO, SB._HELD_ADS} & set(b["hass"].data[DOMAIN])
    listed = _keys(builds[0]["snap"]["objects"]["list"])
    assert set(_crowd(1500)) <= listed


def test_past_the_count_the_update_carries_what_is_around_now_and_everyones_own(big):
    for b in big:
        objs = b["snap"]["objects"]["list"]
        assert b["strangers"] > SB.HOLD_STRANGERS_OVER
        # No stranger older than 15 minutes in the update.
        old = [o["key"] for o in objs if o.get("kind") in ("ble", "ibeacon") and not o.get("identified")
               and not o.get("user_label") and (o.get("age_s") or 0) > 900 and not o.get("device")
               and not o.get("linked_entities") and o["key"] != "ble:" + FOLLOWED]
        assert old == [], old[:5]
        keys = _keys(objs)
        # What someone looks after stays, however long unheard.
        for a in (LABELLED_ONLY, FOLLOWED, HA_DEVICE, LINKED, "C4:00:00:00:00:99"):
            assert "ble:" + a in keys, a
        # Every entity, and what was heard now.
        assert {o["key"] for o in objs if o.get("kind") == "entity"}
        assert all(any(o.get("entity_id") == e for o in objs) for e in ("device_tracker.tile_keys",))
    first = _keys(big[0]["snap"]["objects"]["list"])
    assert "ble:" + NOW in first and "ble:" + SOON in first and "ble:" + FOLD_LEAD in first
    assert len(big[0]["snap"]["objects"]["list"]) < 200
    # Fourteen minutes old at the first build, left out once past 15.
    assert "ble:" + SOON not in _keys(big[0]["held"])
    assert "ble:" + SOON not in _keys(big[2]["snap"]["objects"]["list"]) and "ble:" + SOON in _keys(big[2]["held"])


def test_shown_with_the_answer_the_list_and_its_counts_are_what_they_were_before(big, before):
    """The update's devices and the answer's are the list before, the merges'
    work in both (a listed device that took held rows carries them in the
    update, as it did), the counts and the report's merge counts too
    (merge_same_name, merge_same_data, dedup_absorbed, cached_objects, ...)."""
    for b_new, b_old in zip(big, before):
        _as_before(b_new, b_old)
        sm = b_new["snap"]["objects"]["summary"]
        assert sm["held_old"] > 2000 and sm["held_shown"] == len(b_new["held"]) == len(b_new["held_keys"])
        assert sm["held_since_ts"] == min(o["held_ts"] for o in b_new["held"])
        # Newest first.
        ts = [o["held_ts"] for o in b_new["held"]]
        assert ts == sorted(ts, reverse=True)
    # The folds: the 30 into the device heard a minute ago (in the update), the
    # 20 into the freshest of them; one of each MERGE_KINDS' held pairs too, both
    # of D3, D5, D6 and D7's.
    sm = big[0]["snap"]["objects"]["summary"]
    assert sm["held_shown"] == sm["held_old"] - 30 - 19 - 9
    lead = {o["key"]: o for o in big[0]["snap"]["objects"]["list"]}["ble:" + FOLD_LEAD]
    assert len(lead["all_addresses"]) == 31 and lead["_dedup_reason"] == "same_manuf_data"
    held_leads = [o for o in big[0]["held"] if o.get("manufacturer_data") == FOLD_HELD_MD]
    assert len(held_leads) == 1 and len(held_leads[0]["all_addresses"]) == 20


def test_each_merge_kind_between_a_listed_device_and_held_rows_folds_as_before(big, before):
    """D2 (an Eddystone ID: a louder held row leads and takes the listed one,
    which leaves the update), D3, D5, D6 and D7 (the listed device leads and
    carries the held ones in the update)."""
    b, w = big[0], before[0]
    old = {o["key"]: o for o in w["snap"]["objects"]["list"]}
    upd = {o["key"]: o for o in b["snap"]["objects"]["list"]}
    held = {o["key"]: o for o in b["held"]}
    for kind, (shape, _extra) in MERGE_KINDS.items():
        keys = ["ble:" + shape % i for i in range(3)]
        shown_before = [k for k in keys if k in old]
        assert len(shown_before) == 1, (kind, shown_before)
        if kind == "D2":
            assert shown_before[0] in held and keys[0] not in upd and len(held[shown_before[0]]["all_addresses"]) == 3
        else:
            assert shown_before == [keys[0]] and len(upd[keys[0]]["all_addresses"]) == 3, kind
    assert upd["ble:" + MERGE_KINDS["D7"][0] % 0]["name"] == "Unknown BLE (3 rotations)"


# Several listed rows in one group with held ones (a short timeout, just after a
# restart), and a merge that changes what a later one takes.
D7X = "DA:EE:00:00:09:%02X"
L1, L2, H1 = "DA:EE:00:00:0A:01", "DA:EE:00:00:0A:02", "DA:EE:00:00:0A:03"
APPLE_NEAR = {"76": "0x10 0x05 0x01 0x1c 0x2a 0x3b"}
MS_PAYLOAD = {"6": "0x01 0x09 0x20 0x02 0x22 0x77"}


def _groups() -> dict:
    """Two listed bare rows and two held ones on one scanner set, with
    MERGE_KINDS' D7 three (D7: the old single pass makes one device of all
    seven); L1 (Apple and another maker's payload, heard a minute ago), L2
    (Apple's only) and H1 (the other maker's, held): D4 gives L1 H1's
    receiver, so D5 no longer puts L1 with L2 and MERGE_KINDS' D5 three, and
    L1 stays a device of its own, as before."""
    out = {"ble:" + D7X % i: _row(D7X % i, age, sources=[]) for i, age in enumerate((60.0, 300.0, 4000.0, 6000.0))}
    out["ble:" + L1] = _row(L1, 60.0, manufacturer_data={**APPLE_NEAR, **MS_PAYLOAD}, sources=[])
    out["ble:" + L2] = _row(L2, 120.0, manufacturer_data=dict(APPLE_NEAR), sources=[])
    out["ble:" + H1] = _row(H1, 5000.0, manufacturer_data=dict(MS_PAYLOAD))
    return out


def test_several_listed_rows_in_a_group_and_a_merge_that_changes_the_next_fold_as_the_old_single_pass(monkeypatch):
    new = _builds(monkeypatch, 2500, extra=_groups())
    mp = pytest.MonkeyPatch()
    try:
        old = _builds(mp, 2500, over=10**9, extra=_groups())
    finally:
        mp.undo()
    for b_new, b_old in zip(new, old):
        _as_before(b_new, b_old)
    first, was = _shown(new[0]), {o["key"]: o for o in old[0]["snap"]["objects"]["list"]}
    d7 = ["ble:" + D7X % i for i in range(4)] + ["ble:" + MERGE_KINDS["D7"][0] % i for i in range(3)]
    assert [k for k in d7 if k in first] == ["ble:" + MERGE_KINDS["D7"][0] % 0]
    assert first[d7[4]]["name"] == was[d7[4]]["name"] == "Unknown BLE (7 rotations)"
    assert len(first[d7[4]]["all_addresses"]) == 7
    assert "ble:" + L1 in first and "ble:" + L2 not in first and "ble:" + H1 not in first
    assert first["ble:" + L1]["all_addresses"] == [L1, H1] and first["ble:" + L1]["_dedup_reason"] == "same_manuf_data"


# A followed Eddystone beacon heard a minute ago, and two louder held rows with its
# ID: D2 (no guard, the loudest stored signal leads) folds the followed one into a
# held row, as the list before did.
EDDY_FOLLOWED = "E2:EE:00:00:05:00"
EDDY_2 = {"0000feaa-0000-1000-8000-00805f9b34fb": "0x00 0xe7" + " 0x33" * 10 + " 0x44" * 6}


def _eddy_rows() -> dict:
    out = {}
    for i, (age, rssi) in enumerate(((60.0, -95), (4000.0, -45), (6000.0, -50))):
        a = "E2:EE:00:00:05:%02X" % i
        out["ble:" + a] = _row(a, age, service_data=dict(EDDY_2), rssi=rssi)
    return out


def test_a_held_device_a_merge_gave_something_someone_looks_after_stays_listed(monkeypatch):
    """The held lead that took the followed beacon is in the update (with the
    followed address), not held: everything someone looks after is in every
    update. The list with the answer is still the one before."""
    followed = {**gsn.SETTINGS, "followed_addrs": [*gsn.SETTINGS["followed_addrs"], EDDY_FOLLOWED]}
    monkeypatch.setattr(gsn, "SETTINGS", followed)
    new = _builds(monkeypatch, 2500, extra=_eddy_rows())
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(gsn, "SETTINGS", followed)
        old = _builds(mp, 2500, over=10**9, extra=_eddy_rows())
    finally:
        mp.undo()
    for b_new, b_old in zip(new, old):
        _as_before(b_new, b_old)
        upd = {o["key"]: o for o in b_new["snap"]["objects"]["list"]}
        lead = [o for o in upd.values() if EDDY_FOLLOWED in (o.get("all_addresses") or ())]
        assert [o["key"] for o in lead] == ["ble:E2:EE:00:00:05:01"], [o["key"] for o in lead]
        assert not {"ble:E2:EE:00:00:05:0%d" % i for i in range(3)} & _keys(b_new["held"])


def test_the_background_count_counts_the_held_devices(big, before):
    """presence_coordinator's background count (the report's background_n): the
    update's background objects and the held devices, as the whole list counted."""
    from tests.test_poll_level import make_coordinator, run_poll, snapshot
    fields = ("key", "kind", "address", "age_s", "identified", "user_label")
    counts = []
    for objs, held_shown in ((before[0]["snap"]["objects"]["list"], 0),
                             (big[0]["snap"]["objects"]["list"], len(big[0]["held"]))):
        snap = snapshot([{f: o.get(f) for f in fields if f in o} for o in objs])
        snap["objects"]["summary"] = {"held_shown": held_shown} if held_shown else {}
        coord = make_coordinator({"followed_addrs": [FOLLOWED]})
        run_poll(coord, snap)
        counts.append(coord.last_object_counts)
    assert counts[0] == counts[1] and counts[0]["background"] > 2000


# Name links (label_follow.py): followed devices on rotating addresses, unheard
# for hours; one's link says it uses another address now, a question is open
# about the other's. LONE is a stranger like them with no link. 0x48: a
# rotating address with 0x02 clear, so no guessing merge takes any of them.
NAMED_ROOT, NAMED_NOW = "48:EE:00:00:00:20", "48:EE:00:00:00:21"
ASKED_ROOT, ASKED = "48:EE:00:00:00:22", "48:EE:00:00:00:23"
LONE = "48:EE:00:00:00:24"


def test_a_name_links_addresses_are_never_held(monkeypatch):
    """The address a name link says a named device uses now, and the one a
    question is open about, are in every update however long unheard (the link
    and the question show on the device's own row), never in the held ones; the
    same kind of stranger with no link is held."""
    monkeypatch.setattr(gsn, "SETTINGS", {**gsn.SETTINGS,
                                          "followed_addrs": [*gsn.SETTINGS["followed_addrs"], NAMED_ROOT, ASKED_ROOT]})
    t0 = sim.Clock.EPOCH0

    def links(hass):
        ll = hass.data[DOMAIN][SB._LABEL_LINKS]
        ll.links[NAMED_ROOT] = {"path": [{"a": NAMED_NOW, "by": "you", "ts": t0 - 9000.0}]}
        ll.asks[ASKED_ROOT] = {"a": ASKED, "why": "late", "ts": t0 - 600.0}

    extra = {"ble:" + a: _row(a, age) for a, age in (
        (NAMED_ROOT, 10800.0), (NAMED_NOW, 7200.0), (ASKED_ROOT, 10800.0), (ASKED, 7200.0), (LONE, 7200.0))}
    builds = _builds(monkeypatch, 2500, extra=extra, prep=links)
    ll = builds[-1]["hass"].data[DOMAIN][SB._LABEL_LINKS]
    assert ll.current(NAMED_ROOT) == NAMED_NOW and ll.asks[ASKED_ROOT]["a"] == ASKED      # in place throughout
    for b in builds:
        assert b["strangers"] > SB.HOLD_STRANGERS_OVER
        listed, held = _keys(b["snap"]["objects"]["list"]), set(b["held_keys"]) | _keys(b["held"])
        for a in (NAMED_NOW, ASKED, NAMED_ROOT, ASKED_ROOT):
            assert "ble:" + a in listed and "ble:" + a not in held, a
        assert "ble:" + LONE in held and "ble:" + LONE not in listed


# Looked after by a store the hold did not use to ask (merge_guard.KEEPERS):
# an alert set in Manage, a robovac's tag, the Locate tab's "you". Unheard for
# two hours; LONE_TOO is the same kind of stranger with none of them.
ALERTED, ROBOVAC_TAG, LOCATE_ME = "C4:EE:00:00:00:31", "C4:EE:00:00:00:32", "C4:EE:00:00:00:33"
LONE_TOO = "C4:EE:00:00:00:34"


def test_a_device_any_store_looks_after_is_never_held(monkeypatch):
    """In a big crowd it stays in every update, so the coordinator keeps its
    room and its next move sends the alert; the stranger beside it is held."""
    from custom_components.padspan_ha.alert_store import AlertStore
    from custom_components.padspan_ha.const import DATA_ALERTS
    from custom_components.padspan_ha.vacuum_import import DATA_VACUUM
    monkeypatch.setattr(gsn, "SETTINGS", {**gsn.SETTINGS, "locate_self_key": "ble:" + LOCATE_ME})

    def stores(hass):
        alerts = AlertStore.__new__(AlertStore)
        alerts.data = {ALERTED: {"on_room_change": True, "notify_service": "notify.mobile_app_phone"}}
        hass.data[DOMAIN][DATA_ALERTS] = alerts
        hass.data[DOMAIN][DATA_VACUUM] = NS(data={"walker": {"tag": ROBOVAC_TAG.lower()}})

    extra = {"ble:" + a: _row(a, 7200.0) for a in (ALERTED, ROBOVAC_TAG, LOCATE_ME, LONE_TOO)}
    builds = _builds(monkeypatch, 2500, extra=extra, prep=stores)
    for b in builds:
        assert b["strangers"] > SB.HOLD_STRANGERS_OVER
        listed, held = _keys(b["snap"]["objects"]["list"]), set(b["held_keys"]) | _keys(b["held"])
        for a in (ALERTED, ROBOVAC_TAG, LOCATE_ME):
            assert "ble:" + a in listed and "ble:" + a not in held, a
        assert "ble:" + LONE_TOO in held and "ble:" + LONE_TOO not in listed


def test_an_advert_of_a_held_ibeacon_keeps_its_ids(big):
    """The sub-label and the UUID search read an advert's ibeacon_uuid, major and
    minor from its link, a held device's too."""
    row = {"key": "ibeacon:u1:1:2", "kind": "ibeacon", "name": "iBeacon u1", "ibeacon_uuid": "u1",
           "ibeacon_major": 1, "ibeacon_minor": 2}
    ad = {"address": "C4:66:00:00:00:01", "source": gsn.OFFICE, "age_s": 4000.0, "rssi": -80}
    SB._enrich_adverts(big[-1]["hass"].data[DOMAIN], [ad], {ad["address"]: row}, False, lambda a, s=None: None, {id(row)})
    assert ad["_xref"] == {"key": row["key"], "kind": "ibeacon", "label": "iBeacon u1", "ibeacon_uuid": "u1",
                           "ibeacon_major": 1, "ibeacon_minor": 2}


def test_only_rows_a_merge_could_take_are_replayed_into_the_merges(big):
    """The held rows no merge can take (the crowd's 0xC4 addresses: 0x02
    clear) are not replayed into the merges; the ones one can are, each
    row's answer worked out once (kept by row from one build to the next)."""
    hs = big[-1]["hs"]
    plain = {r["key"] for r in hs["plain"]}
    assert any(k.startswith("ble:C4:5A") for k in plain)
    assert not any(k.startswith(("ble:D6:5A", "ble:DA:EE", "ble:E2:EE")) for k in plain)
    assert all(r is big[-1]["hass"].data[DOMAIN][DATA_OBJECT_HISTORY][r["key"]] for r in hs["plain"])
    memo = big[-1]["hass"].data[DOMAIN][SB._MERGE_MEMO]
    assert not any(k.startswith("ble:C4:5A") and v[1] for k, v in memo.items())
    hist = big[-1]["hass"].data[DOMAIN][DATA_OBJECT_HISTORY]
    assert all(v[0] is hist[k] for k, v in memo.items() if k in hist)


def _keep_this_build(monkeypatch, b):
    """The ws commands build the update first (_live_snapshot), and its cache
    lasts a few seconds: on a slow machine the test outlasts it and a new build
    brings new held sets. These tests are about the answer, so the build stays
    this one."""
    async def _same(hass):
        return b["snap"]
    monkeypatch.setattr(SB, "_live_snapshot", _same)


def test_the_answer_is_worked_out_once_a_build_and_a_screen_gets_a_recent_one(monkeypatch, big):
    """Once a build; a screen asking within 10 s of the last one worked out
    gets that one (any build's: its log says which), never an empty one, and
    the 10 s run from when it was worked out, not from the last ask."""
    b = big[-1]
    hass, dom = b["hass"], b["hass"].data[DOMAIN]
    loop = asyncio.new_event_loop()
    _keep_this_build(monkeypatch, b)
    first = loop.run_until_complete(SB.held_objects(hass))
    assert loop.run_until_complete(SB.held_objects(hass)) is first
    runs = []
    real = SB._held_row
    monkeypatch.setattr(SB, "_held_row", lambda hs, o, plain: runs.append(1) or real(hs, o, plain))
    sent = []
    conn = NS(send_result=lambda i, p: sent.append(p))
    monkeypatch.setitem(dom, SB._HELD, dict(dom[SB._HELD]))         # the next build
    at = dom[SB._HELD_ANSWER]["at"] = SB.time.monotonic()
    loop.run_until_complete(SB.ws_objects_held(hass, conn, {"id": 1}))
    assert runs == [] and sent[0]["list"] is first["list"] and sent[0]["log"] == first["log"]
    assert dom[SB._HELD_ANSWER]["at"] == at                          # asking moved nothing
    dom[SB._HELD_ANSWER]["at"] = at - 11                             # 11 s after it was worked out
    loop.run_until_complete(SB.ws_objects_held(hass, conn, {"id": 2}))
    assert len(runs) == len(sent[1]["list"]) == len(first["list"]) and sent[1]["built_s_ago"] >= 0
    assert loop.run_until_complete(SB.held_objects(hass))["list"] is sent[1]["list"]
    assert not [k for k in dom if "asked" in k]


def test_a_quick_second_ask_for_the_adverts_gets_the_last_complete_answer(monkeypatch, big):
    b = big[-1]
    hass, dom = b["hass"], b["hass"].data[DOMAIN]
    loop = asyncio.new_event_loop()
    _keep_this_build(monkeypatch, b)
    # The build's own answer is stamped by the golden run's pretend clock (its
    # monotonic starts at 10,000 s), which can't be set against the real one:
    # on a machine up less than that, as GitHub's runners are, it looked recent
    # however far back it was put. This test works out its own.
    monkeypatch.delitem(dom, SB._HELD_ADS_ANSWER, raising=False)
    sent = []
    conn = NS(send_result=lambda i, p: sent.append(p))
    monkeypatch.setitem(dom, SB._HELD_ADS, {**dom[SB._HELD_ADS], "ads": [dict(a) for a in dom[SB._HELD_ADS]["ads"]],
                                            "done": False})
    loop.run_until_complete(SB.ws_adverts_held(hass, conn, {"id": 1}))
    first = sent[0]["advertisements"]
    assert len(first) == len(b["held_ads"]) > 0 and all("_xref" in a for a in first)
    # The next build keeps its own held adverts, not enriched yet: the screen
    # opened two seconds later gets the last complete answer, not none.
    nxt = {**dom[SB._HELD_ADS], "ads": [{k: v for k, v in a.items() if k != "_xref"} for a in first], "done": False}
    monkeypatch.setitem(dom, SB._HELD_ADS, nxt)
    loop.run_until_complete(SB.ws_adverts_held(hass, conn, {"id": 2}))
    assert sent[1]["advertisements"] is first and nxt["done"] is False
    dom[SB._HELD_ADS_ANSWER]["at"] = SB.time.monotonic() - 11       # worked out 11 s ago
    loop.run_until_complete(SB.ws_adverts_held(hass, conn, {"id": 3}))
    assert sent[2]["advertisements"] is nxt["ads"] and nxt["done"] is True and all("_xref" in a for a in nxt["ads"])


def test_the_report_counts_a_builds_listed_and_held_devices_together_and_works_nothing_out(monkeypatch, big, before):
    """objects_total, objects_by_kind, object_detail and the rest count a
    build's update and its held answer together, as they counted the list
    before: the answer ensure_snapshot worked out and the update of its build,
    also when a build has landed since; the report itself works nothing out
    (no row finished on the event loop)."""
    from tests import test_telemetry as TT
    from custom_components.padspan_ha.const import DATA_SETTINGS

    def boom(*_a, **_k):
        raise AssertionError("the report worked held rows out")
    monkeypatch.setattr(SB, "_finish_held", boom)
    monkeypatch.setattr(SB, "_held_row", boom)

    def report(snap, answer_of):
        h = TT._hass()
        st = h.data[DOMAIN][DATA_SETTINGS]
        st.get = lambda k, d=None: st.data.get(k, d)      # as SettingsStore reads
        h.data[DOMAIN]["snapshot_cache"] = (0.0, snap)
        if answer_of is not None:
            h.data[DOMAIN][SB._HELD_ANSWER] = {"held": answer_of["hs"], "answer": {"list": answer_of["held"]}, "at": 0.0}
        return T.build_payload(h)["env"]
    for n in (0, 1):
        was = report(before[n]["snap"], None)
        # The answer is this build's, then an earlier one's (a build landed in between).
        for env in (report(big[n]["snap"], big[n]), report(big[n + 1]["snap"], big[n])):
            assert env["objects_total"] == was["objects_total"] == len(before[n]["snap"]["objects"]["list"])
            for k in ("objects_identified", "objects_by_kind", "object_detail"):
                assert env[k] == was[k], k


def test_clearing_the_history_or_a_factory_reset_lets_go_of_what_was_kept_about_its_rows(monkeypatch):
    import homeassistant.helpers.storage as _hs
    from unittest.mock import MagicMock
    from custom_components.padspan_ha.ws_factory_reset import ws_factory_reset
    from custom_components.padspan_ha.ws_objects import ws_objects_clear_history
    from tests.test_conversion import _FakeStore
    from tests.test_telemetry import _hass
    monkeypatch.setattr(_hs, "Store", _FakeStore)
    loop = asyncio.new_event_loop()
    for call, msg in ((ws_objects_clear_history, {"id": 1}), (ws_factory_reset, {"id": 1, "confirm": "FACTORY RESET"})):
        h = _hass()
        dom = h.data[DOMAIN]
        dom[DATA_OBJECT_HISTORY] = {"ble:" + NOW: _row(NOW, 60.0)}
        for k in SB._HISTORY_MEMOS:
            dom[k] = {"kept": True}
        dom[SB._HELD_LOG] = log = {"seq": 3, "events": [], "cur": {"ble:" + NOW: 1.0}}
        loop.run_until_complete(call(h, MagicMock(), msg))
        assert not set(SB._HISTORY_MEMOS) & set(dom), call.__name__
        # The log stays; the next build starts it again (a new epoch): a screen asks again.
        assert dom[SB._HELD_LOG] is log


def test_the_update_carries_the_adverts_of_now_and_of_what_it_lists(big):
    for b in big:
        ble = b["snap"]["ble"]
        listed = set()
        for o in b["snap"]["objects"]["list"]:
            listed.update(str(a).upper() for a in (o.get("address"), o.get("current_address"), *(o.get("all_addresses") or ())) if a)
        assert all(a["age_s"] <= 900 or a["address"].upper() in listed for a in ble["advertisements"])
        assert ble["held_ads"] == len(b["held_ads"])
        if b["held_ads"]:
            assert ble["held_since_ts"] == min(ble["held_at"] - a["age_s"] for a in b["held_ads"])
            assert ble["held_at"] == b["hs"]["now"]
        # Each receiver that heard a held advert says so; the others don't.
        assert {r["source"] for r in ble["radios"] if r.get("held_ads")} == {a["source"] for a in b["held_ads"]}
        assert all(a["age_s"] > 900 and a["address"].upper() not in listed for a in b["held_ads"])
    assert big[-1]["snap"]["ble"]["held_ads"] > 0          # adverts heard at the start are past 15 minutes by the end


def test_with_the_held_adverts_the_list_is_what_it_was_before(big, before):
    """The update's adverts and the held ones: every advert of the list
    before, each with its maker, type and services and the link to its device
    as before. An advert whose device is held carries that device's key, kind
    and label, and its own name and type (the device isn't in the update for
    the screen to read them from)."""
    for b_new, b_old in zip(big, before):
        old = {(a["address"], a["source"]): a for a in b_old["snap"]["ble"]["advertisements"]}
        new = {(a["address"], a["source"]): a for a in b_new["snap"]["ble"]["advertisements"] + b_new["held_ads"]}
        assert set(new) == set(old)
        held = set(b_new["held_keys"])
        listed = _keys(b_new["snap"]["objects"]["list"])
        for k, a in new.items():
            w = old[k]
            if a["_xref"] and "identified" not in a["_xref"]:              # its device is held
                assert (a["_xref"]["key"], a["_xref"]["kind"]) == (w["_xref"]["key"], w["_xref"]["kind"])
                assert a.get("best_name") and a.get("company_name") == w.get("company_name")
            elif a != w:
                # Before, the list's last row with the address won, an hours-old
                # row now held (a beacon pack's split twin); the update's own
                # device has it now. Nothing else differs.
                assert w["_xref"]["key"] in held and a["_xref"]["key"] in listed, k
                assert {f: v for f, v in a.items() if f != "_xref"} == {f: v for f, v in w.items() if f != "_xref"}, k


def test_below_the_count_the_adverts_are_as_before(monkeypatch):
    b = _builds(monkeypatch, 1500)[-1]
    assert "held_ads" not in b["snap"]["ble"] and not any("held_ads" in r for r in b["snap"]["ble"]["radios"])
    assert b["held_ads"] == [] and SB._HELD_ADS not in b["hass"].data[DOMAIN]


def test_asking_changes_nothing_in_the_history(big):
    hist = big[-1]["hass"].data[DOMAIN][DATA_OBJECT_HISTORY]
    fold = [r for r in hist.values() if r.get("manufacturer_data") in (FOLD_MD, FOLD_HELD_MD)]
    before = [(dict(r["manufacturer_data"]), list(r.get("all_addresses") or [])) for r in fold]
    asyncio.new_event_loop().run_until_complete(SB.held_objects(big[-1]["hass"]))
    assert [(dict(r["manufacturer_data"]), list(r.get("all_addresses") or [])) for r in fold] == before


def test_the_switch_stays_on_down_to_the_lower_count():
    over, under = SB.HOLD_STRANGERS_OVER, SB.HOLD_STRANGERS_UNDER
    assert (over, under) == (2000, 1800)
    assert SB._hold_next(False, over) is False and SB._hold_next(False, over + 1) is True
    assert SB._hold_next(True, under) is True and SB._hold_next(True, under - 1) is False
    assert SB._hold_next(True, over + 500) is True and SB._hold_next(False, under - 500) is False


def test_a_house_between_the_two_counts_keeps_what_it_had(monkeypatch, big):
    n = big[0]["strangers"]                    # this house's count, about 2,550
    # On before, and still above the lower count: stays on though not past the upper.
    on = _builds(monkeypatch, 2500, over=n + 100, under=n - 100, start_on=True)
    assert all(b["snap"]["objects"]["summary"].get("held_old") for b in on)
    assert all(b["hass"].data[DOMAIN][SB._HOLD_ON] is True for b in on[-1:])


def test_off_below_the_lower_count_and_not_on_again_until_past_the_upper(monkeypatch, big):
    n = big[0]["strangers"]
    off = _builds(monkeypatch, 2500, over=n + 100, under=n + 50, start_on=True)
    assert all("held_old" not in b["snap"]["objects"]["summary"] for b in off)
    assert off[-1]["hass"].data[DOMAIN][SB._HOLD_ON] is False


def test_the_held_log_says_what_joined_and_left_and_not_what_aged_out():
    dom: dict = {}
    # A new log (the build before held nothing) starts empty, with its own epoch.
    first = SB._held_log(dom, "log", 1000.0, {"k1": 10.0, "k2": 20.0}, set(), 10.0)
    assert first["events"] == [] and (first["seq"], first["from"]) == (0, 1) and first["epoch"]
    one = SB._held_log(dom, "log", 1002.0, {"k1": 10.0, "k2": 20.0, "k4": 25.0}, set(), 10.0)
    assert one["events"] == [["k4", 1]] and (one["seq"], one["from"]) == (1, 1) and one["epoch"] == first["epoch"]
    # k1 left by age (older than the oldest still held), k2 otherwise (a merge
    # took it, the history let go of it, a mask), k4 is listed again, k3 joined.
    nxt = SB._held_log(dom, "log", 1005.0, {"k3": 30.0}, {"k4"}, 15.0)
    assert nxt["events"] == [["k4", 1], ["k3", 1], ["k2", 0]] and nxt["seq"] == 3
    # The last 30 s only: a screen that has seen fewer than from - 1 missed some.
    late = SB._held_log(dom, "log", 1036.0, {"k3": 30.0}, set(), 30.0)
    assert late["events"] == [] and (late["seq"], late["from"]) == (3, 4)
    # At most _HELD_LOG_CAP entries.
    many = SB._held_log(dom, "log", 1040.0, {f"m{i}": 40.0 for i in range(SB._HELD_LOG_CAP + 20)}, set(), 40.0)
    assert len(many["events"]) == SB._HELD_LOG_CAP and many["from"] == many["seq"] - SB._HELD_LOG_CAP + 1
    # Holding again after a build that held nothing: a new log, a new epoch.
    again = SB._held_log(dom, "log", 1045.0, {"k9": 45.0}, set(), 45.0, again=True)
    assert again["events"] == [] and again["seq"] == 0 and again["epoch"] != first["epoch"]


def test_the_update_logs_each_stranger_that_became_held_and_each_held_one_that_left_otherwise(big):
    """Each build's log entries: the devices held now and not at the build
    before (SOON, 14 minutes old at the first build, in the build whose update
    leaves it out), and the ones held before that are neither held nor listed
    now and didn't leave by age. The adverts' log the same, by address|source."""
    soon = False
    for prev, b in zip(big, big[1:]):
        log, was = b["snap"]["objects"]["summary"]["held_log"], prev["snap"]["objects"]["summary"]["held_log"]
        assert log == b["hs"]["log"] and b["log"] == {"epoch": log["epoch"], "seq": log["seq"]} and log["epoch"] == was["epoch"]
        listed = _keys(b["snap"]["objects"]["list"])
        mine = [e for n, e in enumerate(log["events"]) if log["from"] + n > was["seq"]]
        assert len(mine) == log["seq"] - was["seq"]
        cur, old, since = b["hs"]["ts"], prev["hs"]["ts"], b["hs"]["since"]
        assert {k for k, j in mine if j} == set(cur) - set(old)
        assert {k for k, j in mine if not j} == {k for k, t in old.items() if k not in cur and k not in listed and t >= since}
        soon = soon or ["ble:" + SOON, 1] in mine
        ads, ads_was = b["snap"]["ble"]["held_log"], prev["snap"]["ble"]["held_log"]
        mine_ads = [e for n, e in enumerate(ads["events"]) if ads["from"] + n > ads_was["seq"]]
        now_ads = {f"{a['address']}|{a['source']}" for a in b["held_ads"]}
        was_ads = {f"{a['address']}|{a['source']}" for a in prev["held_ads"]}
        assert {k for k, j in mine_ads if j} == now_ads - was_ads
    assert soon


def test_the_answer_comes_over_the_websocket(monkeypatch, big):
    b = big[-1]
    hass = b["hass"]
    sent = []
    conn = NS(send_result=lambda mid, payload: sent.append((mid, payload)))
    _keep_this_build(monkeypatch, b)
    hass.data[DOMAIN].pop(SB._HELD_ANSWER, None)
    asyncio.new_event_loop().run_until_complete(SB.ws_objects_held(hass, conn, {"id": 7}))
    assert sent and sent[0][0] == 7 and len(sent[0][1]["list"]) == len(b["held"])
    assert sent[0][1]["log"] == b["log"] and sent[0][1]["built_s_ago"] >= 0
    asyncio.new_event_loop().run_until_complete(SB.ws_adverts_held(hass, conn, {"id": 8}))
    assert sent[1][0] == 8 and len(sent[1][1]["advertisements"]) == len(b["held_ads"]) > 0
    assert sent[1][1]["log"]["seq"] == b["snap"]["ble"]["held_log"]["seq"]
    from custom_components.padspan_ha import websocket as W
    assert W.ws_objects_held is SB.ws_objects_held and W.ws_adverts_held is SB.ws_adverts_held


def test_the_history_keeps_its_rows_and_its_expiry():
    """Held rows stay in the history: nothing is dropped for being held."""
    hist = {**_crowd(10)}
    assert SB._history_strangers(hist) == 10
    hist["ble:" + LABELLED_ONLY] = _row(LABELLED_ONLY, 10.0, user_label="x")
    hist["ent"] = {"kind": "entity"}
    hist["irk:1"] = {"kind": "private_ble"}
    assert SB._history_strangers(hist) == 10


def test_the_report_field_for_the_held_strangers():
    assert T.PERF_METRICS["objects_held_n"] == ("obj_held", ("p50", "max"))
    from custom_components.padspan_ha import perf_sampler as ps
    hass = NS(data={DOMAIN: {"snapshot_cache": (0.0, {"raw_counts": {"objects_held": 8800}})}})
    assert ps.padspan_sizes(hass, {}, estimate=False)["obj_held"] == 8800


# ── _non_resolvable_private, once per row ────────────────────────────────────

def _nrpa_rows() -> dict:
    rows = {}
    for i, (first, extra) in enumerate([
            (0x12, {}), (0x10, {"address_type": "random"}), (0x10, {}), (0x10, {"espresense_random": True}),
            (0x2A, {"address_type": "public"}), (0x2A, {"eddystone_uid": "eddy:1:2"}), (0x48, {}), (0xC4, {}),
            (0x10, {"espresense_id": "apple:iphone13-4"}), (0x30, {"kind": "entity"})]):
        addr = "%02X:00:00:00:00:%02X" % (first, i)
        rows["ble:" + addr] = {"key": "ble:" + addr, "kind": "ble", "address": addr, **extra}
    return rows


def test_the_sweep_gives_the_same_answers_with_the_memo_and_works_each_row_out_once(monkeypatch):
    rows = _nrpa_rows()
    plain = dict(rows)
    want = SB.evict_nrpa_strangers(plain, lambda r: r["address"].endswith("00"))
    calls = []
    real = SB._non_resolvable_private
    monkeypatch.setattr(SB, "_non_resolvable_private", lambda r: calls.append(r["key"]) or real(r))
    memo: dict = {}
    first = dict(rows)
    assert SB.evict_nrpa_strangers(first, lambda r: r["address"].endswith("00"), memo) == want
    assert first == plain
    n = len(calls)
    assert n == len(rows)
    # The next build: the same rows, no answer worked out again.
    assert SB.evict_nrpa_strangers(first, lambda r: False, memo)[1:] == (want[1], 0)
    assert len(calls) == n
    # A row heard again is a new dict: its answer is worked out again, and can change.
    k = next(k for k, r in first.items() if r.get("address_type") == "random")
    first[k] = {**first[k], "address_type": "public"}
    assert SB.evict_nrpa_strangers(first, lambda r: False, memo)[1] == want[1] - 1
    assert calls[n:] == [k]


def test_the_memo_lets_go_of_rows_that_left_the_history():
    memo = {f"gone{i}": ({}, False) for i in range(1500)}
    SB.evict_nrpa_strangers(_nrpa_rows(), lambda r: False, memo)
    assert set(memo) == set(_nrpa_rows())


# ── MergeGuard.looks_after: the stores' answer, at once ──────────────────────

def _guard_house(rnd: random.Random):
    macs = ["%02X:%02X:00:00:00:%02X" % (rnd.choice((0xC4, 0x10, 0x4A)), i % 7, i) for i in range(60)]

    def spell(a: str) -> str:
        return rnd.choice((a, a.lower(), "ble:" + a, "BLE:" + a.lower(), " " + a + " ", "ble: " + a,
                           "ibeacon:0000-1:2:3", "irk:" + a.replace(":", "").lower()))
    labels = ObjectStore.__new__(ObjectStore)
    labels._data = {spell(a).upper(): {"label": rnd.choice(("x", ""))} for a in rnd.sample(macs, 12)}
    reg = DeviceRegistry.__new__(DeviceRegistry)
    reg._devices, reg._index, reg._ephemeral, reg._dirty = {}, {}, OrderedDict(), False
    for i, a in enumerate(rnd.sample(macs, 10)):
        reg._devices[f"ps_{i:012x}"] = {"padspan_id": f"ps_{i:012x}", "identities": [{"kind": "mac", "value": spell(a)}]}
    reg._rebuild_index()
    for a in rnd.sample(macs, 8):
        reg.resolve_or_create(spell(a))          # ephemeral: no saved device
    settings = {"followed_addrs": [spell(a) for a in rnd.sample(macs, 5)]}
    hass = NS(data={DOMAIN: {
        "objects": labels, "device_registry": reg, "settings": NS(data=settings),
        "calibration": NS(data={"points": [{"device_id": spell(a)} for a in rnd.sample(macs, 4)]}),
        "model": NS(beacon_positions_m=lambda: {spell(a): {} for a in macs[:3]}),
    }})
    objs = []
    for a in macs:
        for _ in range(4):
            objs.append({"key": spell(a), "address": rnd.choice((a, a.lower(), "", None)),
                         "canonical_id": rnd.choice((None, spell(a))),
                         "all_addresses": rnd.sample([spell(a), spell(rnd.choice(macs))], rnd.randint(0, 2))})
    return hass, objs


def test_the_quick_answer_is_the_stores_answer_for_every_spelling():
    """looks_after answers a stranger from the keys the stores list, written
    loosely; asked of the stores one by one (_asked, with the kept keys), the
    answer is the same."""
    from custom_components.padspan_ha import const as C
    assert (C.DATA_OBJECTS, C.DATA_DEVICE_REGISTRY, C.DATA_SETTINGS, C.DATA_CALIBRATION, C.DATA_MODEL) == (
        "objects", "device_registry", "settings", "calibration", "model")
    trues = 0
    for seed in range(40):
        hass, objs = _guard_house(random.Random(seed))
        guard = MergeGuard(hass)
        assert guard.ready
        for o in objs:
            want = looked_after(o, guard._kept_keys()) or guard._asked(o)
            assert guard.looks_after(o) == want, (seed, o)
            trues += want
    assert trues > 500                    # the stores did name a good share of them


def test_the_stores_are_asked_one_by_one_when_one_cannot_list_its_keys():
    asked = []
    store = NS(get=lambda k: None)                      # no all(): no quick no
    reg = NS(resolve=lambda k: asked.append(k), get=lambda p: None)
    hass = NS(data={DOMAIN: {"objects": store, "device_registry": reg, "settings": NS(data={}),
                             "calibration": NS(data={}), "model": NS(beacon_positions_m=dict)}})
    assert MergeGuard(hass).looks_after({"key": "ble:C4:00:00:00:00:01", "address": "C4:00:00:00:00:01"}) is False
    assert asked
