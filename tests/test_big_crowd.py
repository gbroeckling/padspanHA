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
from custom_components.padspan_ha.merge_guard import MergeGuard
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
    """n strangers last heard 1 to 20 hours before the first build."""
    out = {}
    for i in range(n):
        addr = "C4:5A:%02X:%02X:%02X:%02X" % ((i >> 16) & 0xFF, (i >> 8) & 0xFF, i & 0xFF, (i * 7) & 0xFF)
        out["ble:" + addr] = _row(addr, 3600.0 + (i * 37) % (19 * 3600))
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


def _house(monkeypatch, n: int) -> None:
    history = {**gsn.HISTORY_ON_DISK, **_crowd(n), **_folding()}
    history.update({"ble:" + a: _row(a, age) for a, age in (
        (LABELLED_ONLY, 7200.0), (FOLLOWED, 7200.0), (SOON, 840.0), (NOW, 120.0))})
    history["ble:" + HA_DEVICE] = _row(HA_DEVICE, 7200.0, device={"id": "d_x", "name": "Fridge"})
    history["ble:" + LINKED] = _row(LINKED, 7200.0, linked_entities=["sensor.fridge_door"])
    monkeypatch.setattr(gsn, "HISTORY_ON_DISK", history)
    monkeypatch.setattr(gsn, "LABELS", {**gsn.LABELS, LABELLED_ONLY: "Spare remote"})
    monkeypatch.setattr(gsn, "SETTINGS", {**gsn.SETTINGS, "followed_addrs": [*gsn.SETTINGS["followed_addrs"], FOLLOWED]})


def _builds(monkeypatch, n: int, over: int | None = None, under: int | None = None,
            start_on: bool = False) -> list[dict]:
    """The golden house's six builds with n strangers: each build's snapshot,
    the held answer at that moment (with that snapshot, as the websocket gives
    it) and the history's strangers. `start_on`: the switch was on before."""
    _house(monkeypatch, n)
    if over is not None:
        monkeypatch.setattr(SB, "HOLD_STRANGERS_OVER", over)
    if under is not None:
        monkeypatch.setattr(SB, "HOLD_STRANGERS_UNDER", under)
    orig = SB._build_live_snapshot
    out: list[dict] = []

    async def build(hass):
        if start_on and not out:
            hass.data[DOMAIN][SB._HOLD_ON] = True
        snap = await orig(hass)
        answer = await SB.held_objects(hass, snap)
        dom = hass.data[DOMAIN]
        hist = dom[DATA_OBJECT_HISTORY]
        held_keys = list(dom[SB._HELD][0]) if dom.get(SB._HELD) else []
        out.append({"snap": snap, "held": answer["list"], "merged": answer["merged"], "absorbed": answer["absorbed"],
                    "held_keys": held_keys,
                    "held_since": min((hist[k]["_last_seen_ts"] for k in held_keys if k in hist), default=None),
                    "hass": hass,
                    "held_ads": list(await SB.held_adverts(hass, snap)),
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


def test_below_the_count_every_stranger_is_listed_as_before(monkeypatch):
    builds = _builds(monkeypatch, 1500)
    for b in builds:
        snap = b["snap"]
        assert b["strangers"] <= SB.HOLD_STRANGERS_OVER
        assert "held_old" not in snap["objects"]["summary"] and "objects_held" not in snap.get("raw_counts", {})
        assert snap["objects"]["summary"]["total"] == len(snap["objects"]["list"])
        assert b["held"] == [] and b["merged"] == {}
        assert SB._HELD not in b["hass"].data[DOMAIN] and SB._HELD_DEDUP not in b["hass"].data[DOMAIN]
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


def test_the_counts_are_the_lists_before(big, before):
    """The counts the update gives are the ones the list before gave, the
    held strangers folded by the guessing merges as it folded them, though
    the merges aren't run each build (_held_fold, kept while the rows that
    could merge are the same)."""
    for b, w in zip(big, before):
        sm, was = b["snap"]["objects"]["summary"], w["snap"]["objects"]["summary"]
        for k in ("total", "identified", "unidentified", "entities", "ble", "private_ble", "ibeacon"):
            assert sm.get(k) == was.get(k), (k, sm.get(k), was.get(k))
        assert sm["held_old"] == len(b["held_keys"]) == b["snap"]["raw_counts"]["objects_held"] > 2000
        assert sm["held_shown"] == len(b["held"])
        assert sm["held_since_ts"] == b["held_since"]
        assert not _keys(b["held"]) & _keys(b["snap"]["objects"]["list"])
    # The folds: the 30 into the device heard a minute ago, the 20 into one of them.
    # (and one of each MERGE_KINDS' held pairs, both of D3, D5, D6, D7's)
    assert big[0]["snap"]["objects"]["summary"]["held_shown"] == big[0]["snap"]["objects"]["summary"]["held_old"] - 30 - 19 - 9


def _shown(b: dict) -> dict:
    """What the panel shows with the answer in: the update's devices, the
    answer's merges laid over them (their "now"), the ones the answer's rows
    took left out, and the answer's rows."""
    gone = set(b["absorbed"])
    shown = {o["key"]: {**o, **(b["merged"].get(o["key"]) or {}).get("now", {})}
             for o in b["snap"]["objects"]["list"] if o["key"] not in gone}
    for o in b["held"]:
        shown[o["key"]] = dict(o)
    return shown


def test_shown_with_the_answer_the_list_is_what_it_was_before(big, before):
    """The same rows as the list before, each the same, but for the away
    marking the panel's update gives every row (ws_live_snapshot), held_ts
    (when the row was last written, for the panel to let it go) and the
    reading (sources, age, signal) of a listed device the merges added to."""
    for b_new, b_old in zip(big, before):
        old_rows = {o["key"]: o for o in b_old["snap"]["objects"]["list"]}
        shown = _shown(b_new)
        assert set(shown) == set(old_rows)
        for k, got in shown.items():
            got, want = dict(got), dict(old_rows[k])
            got.pop("held_ts", None)
            if k in _keys(b_new["held"]):
                assert got.pop("away") is True and got.pop("room") == ""
                assert not {"_first_seen", "_last_seen_ts", "_cache_age_s"} & set(got)
            if k in b_new["merged"]:
                for f in SB._LIVE_FIELDS:
                    got.pop(f, None), want.pop(f, None)
            want.pop("room", None), got.pop("room", None)
            assert got == want, k
    # The folds themselves: the 30 into the device heard a minute ago, the 20 into the freshest of them.
    lead = big[0]["merged"]["ble:" + FOLD_LEAD]["now"]
    assert len(lead["all_addresses"]) == 31 and lead["_dedup_reason"] == "same_manuf_data"
    assert "all_addresses" in big[0]["merged"]["ble:" + FOLD_LEAD]["was"]       # what the update has
    held_leads = [o for o in big[0]["held"] if o.get("manufacturer_data") == FOLD_HELD_MD]
    assert len(held_leads) == 1 and len(held_leads[0]["all_addresses"]) == 20
    # Newest first, each with its row's time.
    for b in big:
        ts = [o["held_ts"] for o in b["held"]]
        assert ts == sorted(ts, reverse=True)


def test_each_merge_kind_between_a_listed_device_and_held_rows_folds_as_before(big, before):
    """D2 (an Eddystone ID: the louder held row leads and takes the listed one,
    which the answer names so the panel doesn't show it twice), D3, D5, D6 and
    D7 (the listed device leads; the answer's merge is laid over it). The
    whole list is compared with the one before in the test above; here, that
    each kind did fold."""
    b, w = big[0], before[0]
    old = {o["key"]: o for o in w["snap"]["objects"]["list"]}
    for kind, (shape, _extra) in MERGE_KINDS.items():
        keys = ["ble:" + shape % i for i in range(3)]
        shown_before = [k for k in keys if k in old]
        assert len(shown_before) == 1, (kind, shown_before)
        if kind == "D2":
            assert keys[0] in b["absorbed"] and shown_before[0] in _keys(b["held"])
        else:
            assert shown_before == [keys[0]] and len(b["merged"][keys[0]]["now"]["all_addresses"]) == 3, kind
    assert big[0]["merged"]["ble:" + MERGE_KINDS["D7"][0] % 0]["now"]["name"] == "Unknown BLE (3 rotations)"


def test_the_fold_is_worked_out_again_only_when_the_rows_that_could_merge_change(big):
    dom = big[-1]["hass"].data[DOMAIN]
    info, held = dom[SB._HELD_INFO], dom[SB._HELD]
    runs = []

    def dedup(objs, absorbed):
        runs.append(len(objs))
        return objs
    dom.pop(SB._HELD_FOLD, None)
    guard = lambda o: False             # noqa: E731
    first = SB._held_fold(dom, info, held[1], dom[DATA_OBJECT_HISTORY], SB.time.time(), dedup, guard)
    again = SB._held_fold(dom, info, held[1], dom[DATA_OBJECT_HISTORY], SB.time.time(), dedup, guard)
    assert again is first and len(runs) == 1
    fewer = {"listed": info["listed"], "cand": info["cand"][1:]}
    SB._held_fold(dom, fewer, held[1], dom[DATA_OBJECT_HISTORY], SB.time.time(), dedup, guard)
    assert len(runs) == 2
    # Only rows that could merge are given to the merges: a third of the crowd's
    # addresses have 0x02 set, none of the 0xC4 ones.
    assert not any(k.startswith("ble:C4:5A") for k in info["cand"])


def test_the_answer_is_worked_out_once_a_build_and_not_again_for_a_quick_second_ask(monkeypatch, big):
    b = big[-1]
    hass, dom = b["hass"], b["hass"].data[DOMAIN]
    loop = asyncio.new_event_loop()
    first = loop.run_until_complete(SB.held_objects(hass, b["snap"]))
    assert loop.run_until_complete(SB.held_objects(hass, b["snap"])) is first
    calls = []
    real = SB._held_answer

    async def counted(*a, **k):
        calls.append(1)
        return await real(*a, **k)
    monkeypatch.setattr(SB, "_held_answer", counted)
    hass.data[DOMAIN][SB._DATA_SNAPSHOT_CACHE] = (SB.time.monotonic(), b["snap"])
    dom[SB._HELD] = (dom[SB._HELD][0], dom[SB._HELD][1])     # a new build: the answer isn't its
    sent = []
    conn, other = NS(send_result=lambda i, p: sent.append(p)), NS(send_result=lambda i, p: sent.append(p))
    loop.run_until_complete(SB.ws_objects_held(hass, conn, {"id": 1}))
    assert len(calls) == 1
    dom[SB._HELD] = (dom[SB._HELD][0], dom[SB._HELD][1])     # and another, two seconds later
    loop.run_until_complete(SB.ws_objects_held(hass, conn, {"id": 2}))
    assert len(calls) == 1 and sent[1] is sent[0]    # the same connection: the answer it had
    loop.run_until_complete(SB.ws_objects_held(hass, other, {"id": 3}))
    assert len(calls) == 2                           # another one: worked out for this build


def test_the_report_counts_the_list_as_it_was(monkeypatch, big, before):
    """objects_total, objects_by_kind and object_detail count the update's list
    with the held answer in it (folded, the absorbed listed device out), as
    they counted the list before."""
    from tests import test_telemetry as TT
    b, w = big[0], before[0]
    h = TT._hass()
    h.data[DOMAIN]["snapshot_cache"] = (0.0, b["snap"])
    held = tuple(b["held_keys"]), ()
    h.data[DOMAIN][SB._HELD] = held
    h.data[DOMAIN][SB._HELD_ANSWER] = (held, {"list": b["held"], "merged": b["merged"], "absorbed": b["absorbed"]})
    env = T.build_payload(h)["env"]
    h.data[DOMAIN]["snapshot_cache"] = (0.0, w["snap"])
    for k in (SB._HELD, SB._HELD_ANSWER):
        h.data[DOMAIN].pop(k)
    was = T.build_payload(h)["env"]
    assert env["objects_total"] == was["objects_total"] == len(w["snap"]["objects"]["list"])
    assert env["objects_by_kind"] == was["objects_by_kind"]
    assert env["object_detail"]["total"] == was["object_detail"]["total"]


def test_clearing_the_history_or_a_factory_reset_lets_go_of_what_was_kept_about_its_rows():
    import inspect
    from custom_components.padspan_ha import ws_factory_reset, ws_objects
    for k in (SB._NRPA_MEMO, SB._MERGE_MEMO, SB._HELD_FOLD, SB._HELD_ANSWER):
        assert f'"{k}"' in inspect.getsource(ws_objects.ws_objects_clear_history), k
        assert f'"{k}"' in inspect.getsource(ws_factory_reset), k


def test_the_update_carries_the_adverts_of_now_and_of_what_it_lists(big):
    for b in big:
        ble = b["snap"]["ble"]
        listed = set()
        for o in b["snap"]["objects"]["list"]:
            listed.update(str(a).upper() for a in (o.get("address"), o.get("current_address"), *(o.get("all_addresses") or ())) if a)
        assert all(a["age_s"] <= 900 or a["address"].upper() in listed for a in ble["advertisements"])
        assert ble["held_ads"] == len(b["held_ads"])
        if b["held_ads"]:
            assert ble["held_oldest_s"] == max(a["age_s"] for a in b["held_ads"])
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
            if set(a["_xref"] or ()) == {"key", "kind", "label"}:          # its device is held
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
    asyncio.new_event_loop().run_until_complete(SB.held_objects(big[-1]["hass"], big[-1]["snap"]))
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


def test_the_answer_comes_over_the_websocket(big):
    b = big[-1]
    hass = b["hass"]
    sent = []
    conn = NS(send_result=lambda mid, payload: sent.append((mid, payload)))
    hass.data[DOMAIN][SB._DATA_SNAPSHOT_CACHE] = (SB.time.monotonic(), b["snap"])
    asyncio.new_event_loop().run_until_complete(SB.ws_objects_held(hass, conn, {"id": 7}))
    assert sent and sent[0][0] == 7 and len(sent[0][1]["list"]) == len(b["held"])
    assert set(sent[0][1]["merged"]) == set(b["merged"])
    asyncio.new_event_loop().run_until_complete(SB.ws_adverts_held(hass, conn, {"id": 8}))
    assert sent[1][0] == 8 and len(sent[1][1]["advertisements"]) == len(b["held_ads"]) > 0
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


# ── MergeGuard.quick: the same answer, quicker ───────────────────────────────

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


def test_quick_gives_the_guards_answer_for_every_spelling():
    from custom_components.padspan_ha import const as C
    assert (C.DATA_OBJECTS, C.DATA_DEVICE_REGISTRY, C.DATA_SETTINGS, C.DATA_CALIBRATION, C.DATA_MODEL) == (
        "objects", "device_registry", "settings", "calibration", "model")
    trues = 0
    for seed in range(40):
        hass, objs = _guard_house(random.Random(seed))
        guard = MergeGuard(hass)
        assert guard.ready
        for o in objs:
            want = guard(o)
            assert guard.quick(o) == want, (seed, o)
            trues += want
    assert trues > 500                    # the stores did name a good share of them


def test_quick_asks_the_guard_when_a_store_cannot_list_its_keys():
    asked = []
    store = NS(get=lambda k: None)                      # no all(): no quick no
    reg = NS(resolve=lambda k: asked.append(k), get=lambda p: None)
    hass = NS(data={DOMAIN: {"objects": store, "device_registry": reg, "settings": NS(data={}),
                             "calibration": NS(data={}), "model": NS(beacon_positions_m=dict)}})
    assert MergeGuard(hass).quick({"key": "ble:C4:00:00:00:00:01", "address": "C4:00:00:00:00:01"}) is False
    assert asked
