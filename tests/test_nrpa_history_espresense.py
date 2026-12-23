"""Throwaway addresses heard only by ESPresense leave the history too (#91).

0.38.307 promised that an object on a non-resolvable private address (NRPA)
drops off the list after 15 minutes of silence and is not kept in the object
history. A tester with three ESPresense receivers found 12,021 of them, all
named `sd:0xfef1`, still in the history after 19 hours: the history grew from
4.9 MB to 12.2 MB, and Home Assistant stalled again.

The cause: ESPresense's MQTT message carries no address type, so the test for
an NRPA fell back to the 0x02 bit of the first byte. An NRPA is "random, top
two bits 00"; the other 46 bits are random, so the 0x02 bit is clear on half of
them (first byte 0x1C, say) and those were taken for public addresses: listed
and saved in the history for as long as ESPresense held them, 4 hours. And
ESPresense held every one of the others too: each build made all of them
objects again (24,000 next to a street) only to drop all but the last 15
minutes' (about 1,300), a second's work each build.

ESPresense does say it, in the id it gives a device (BleFingerprint.cpp, the
same since v3.0.0): a public address takes its own MAC as its id at priority 55
(ID_TYPE_PUBLIC_MAC), and an id of lower priority never replaces it. So an id
of the generic kinds only ever set below 55 (`sd:`, `md:`, `ad:`, `msft:`) was
given to an address that was not public. (`name:` is not one: a GATT query
sets it at 160.) Here, driven through ESPresense's own MQTT messages and the
real snapshot build.
"""

from __future__ import annotations

import asyncio
import copy
import json
import random
from contextlib import contextmanager
from typing import Any, Iterator
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import bluetooth_live as _bl
from custom_components.padspan_ha import espresense_mqtt as em
from custom_components.padspan_ha import perf_sampler as ps
from custom_components.padspan_ha import snapshot_builder as SB
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import (
    DATA_CALIBRATION, DATA_ESPRESENSE_MQTT, DATA_OBJECT_HISTORY, DATA_OBJECTS, DATA_SETTINGS, DOMAIN,
)
from tests import golden_snapshot as gs
from tests import room_speed_sim as sim

CROWD = "sd:0xfef1"
PUBLIC = "24:0A:C4:11:22:33"        # an Espressif board: public, first byte < 0x40, 0x02 clear
RESOLVABLE = "5C:11:22:33:44:55"    # top two bits 01: a phone's resolvable address


class _Msg:
    def __init__(self, topic: str, payload: str) -> None:
        self.topic, self.payload = topic, payload


def _nrpa(rng: random.Random, bit02: bool) -> str:
    """A non-resolvable private address: top two bits 00, the rest random,
    with the 0x02 bit of the first byte as asked."""
    b = [rng.randrange(256) for _ in range(6)]
    b[0] = (b[0] & 0x3D) | (0x02 if bit02 else 0)
    return ":".join(f"{x:02X}" for x in b)


def _crowd(n: int = 40) -> list[str]:
    rng = random.Random(91)
    return [_nrpa(rng, bool(i % 2)) for i in range(n)]


class _House:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, history: dict | None, followed: list | None,
                 labels: dict | None) -> None:
        self.clock = sim.Clock()
        self.hass, self.stores = gs._house()
        dom = self.hass.data[DOMAIN]
        if history is not None:
            self.stores["history"].saved = copy.deepcopy(history)
        if followed:
            dom[DATA_SETTINGS].data["followed_addrs"] = list(followed)
        for addr, label in (labels or {}).items():
            dom[DATA_OBJECTS]._data[addr.upper()] = {"label": label}
        self.esp = em.EspresenseMqtt(MagicMock())
        dom[DATA_ESPRESENSE_MQTT] = self.esp
        monkeypatch.setattr(em, "_now", self.clock.now)
        self.bumped: list[tuple[str, int]] = []
        monkeypatch.setattr(T, "bump", lambda _h, event, n=1: self.bumped.append((event, n)) or True)
        self.build: Any = None

    def hear(self, mac: str, esp_id: str, node: str = "kitchen", rssi: int = -80) -> None:
        """One ESPresense devices/ message, as the node sends it."""
        payload = {"mac": mac.replace(":", "").lower(), "id": esp_id, "rssi": f"{rssi}.00",
                   "distance": "5.10", "rssi@1m": -59}
        self.esp._on_device_message(_Msg(f"espresense/devices/{esp_id}/{node}", json.dumps(payload)))

    @property
    def history(self) -> dict:
        return self.hass.data[DOMAIN].get(DATA_OBJECT_HISTORY) or {}


@contextmanager
def _house(monkeypatch: pytest.MonkeyPatch, history: dict | None = None, followed: list | None = None,
           labels: dict | None = None) -> Iterator[_House]:
    h = _House(monkeypatch, history, followed, labels)
    loop = asyncio.new_event_loop()
    bl_box: list = [None]
    try:
        with gs._pinned(h.clock, sim.FakeManager([]), [], bl_box, [gs.PrivateBLEResolver(h.hass)]):
            bl_box[0] = _bl.BluetoothLive(h.hass)
            h.build = lambda: loop.run_until_complete(SB._build_live_snapshot(h.hass))
            yield h
    finally:
        loop.close()


def _listed(snap: dict) -> set[str]:
    return {str(o.get("address")) for o in snap["objects"]["list"] if o.get("kind") == "ble"}


def _in_history(h: _House) -> set[str]:
    return {str(r.get("address")) for r in h.history.values()}


# ── The cause ────────────────────────────────────────────────────────────────

def test_an_nrpa_espresense_names_sd_is_one_whatever_its_0x02_bit() -> None:
    clear = {"kind": "ble", "address": "1C:4E:22:33:44:55", "espresense_id": CROWD, "name": CROWD}
    assert not int("1C", 16) & 0x02      # the half the old test missed
    assert SB._non_resolvable_private(clear)
    assert SB._non_resolvable_private({**clear, "address": "1E:4E:22:33:44:55"})


@pytest.mark.parametrize("esp_id", [CROWD, "sd:0000fe9f-25", "md:004c:23", "ad:0000feaa", "msft:cdp:0920"])
def test_every_espresense_id_below_a_public_mac_says_random(esp_id: str) -> None:
    assert SB._non_resolvable_private({"kind": "ble", "address": "1C:4E:22:33:44:55", "espresense_id": esp_id})


@pytest.mark.parametrize("obj", [
    # ESPresense's id for a public address is the address itself.
    {"address": PUBLIC, "espresense_id": "240ac4112233"},
    # Ids above a public MAC's priority can sit on a public address.
    {"address": PUBLIC, "espresense_id": "miTherm:240ac4112233"},
    {"address": PUBLIC, "espresense_id": "iBeacon:e2c56db5-dffb-48d2-b060-d0f5a71096e0-1-2"},
    {"address": PUBLIC, "espresense_id": "irk:9f2c"},
    # A GATT query names a public device "name:..." (priority 160).
    {"address": PUBLIC, "espresense_id": "name:living-room-tv"},
    # A radio that said public wins over any id.
    {"address": PUBLIC, "espresense_id": CROWD, "address_type": "public"},
    # No word from anyone (a Shelly, Tasmota, HA's mgmt channel): as before.
    {"address": PUBLIC},
    # A resolvable address is not a throwaway, whatever ESPresense calls it.
    {"address": RESOLVABLE, "espresense_id": CROWD},
    {"address": RESOLVABLE, "address_type": "random"},
    {"address": RESOLVABLE, "espresense_id": "irk:9f2c"},
    {"address": RESOLVABLE, "espresense_id": CROWD, "espresense_random": True},
], ids=["mac-id", "mitherm", "ibeacon", "irk", "queried-name", "radio-public", "untyped", "rpa-sd", "rpa-typed",
        "rpa-irk", "rpa-random-kind"])
def test_public_and_resolvable_addresses_are_never_taken_for_one(obj: dict) -> None:
    assert not SB._non_resolvable_private({"kind": "ble", **obj})


def test_the_crowd_espresense_hears_leaves_the_history_and_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tester's house: ESPresense alone, a crowd of `sd:0xfef1` NRPAs.
    Before the fix every one with the 0x02 bit clear stayed in the history."""
    crowd = _crowd()
    with _house(monkeypatch) as h:
        h.clock.t = 10.0
        for a in crowd:
            h.hear(a, CROWD)
        h.hear(PUBLIC, "240ac4112233", rssi=-60)
        h.hear(RESOLVABLE, CROWD, rssi=-70)
        first = h.build()
        # Listed while on the air, and never written into the history.
        assert set(crowd) <= _listed(first)
        assert not set(crowd) & _in_history(h), sorted(set(crowd) & _in_history(h))[:5]
        # Ten minutes on, still within the window: still listed.
        h.clock.t = 10.0 + 10 * 60
        assert set(crowd) <= _listed(h.build())
        # Sixteen: gone from the list (still in ESPresense's 4-hour cache).
        h.clock.t = 10.0 + 16 * 60
        later = h.build()
        assert not set(crowd) & _listed(later), sorted(set(crowd) & _listed(later))[:5]
        assert not set(crowd) & _in_history(h)
        assert later["raw_counts"].get("nrpa_dropped", 0) >= len(crowd)
        # The public board and the resolvable address stay, as any device does.
        assert {PUBLIC, RESOLVABLE} <= _listed(later)
        assert {PUBLIC, RESOLVABLE} <= _in_history(h)


def test_looked_after_throwaways_stay(monkeypatch: pytest.MonkeyPatch) -> None:
    crowd = _crowd()
    clear = [a for a in crowd if not int(a[:2], 16) & 0x02]
    followed, labelled = clear[0], clear[1]
    with _house(monkeypatch, followed=[followed], labels={labelled: "Gym tag"}) as h:
        h.clock.t = 10.0
        for a in crowd:
            h.hear(a, CROWD)
        h.build()
        h.clock.t = 10.0 + 16 * 60
        later = h.build()
        assert _listed(later) & set(crowd) == {followed, labelled}
        assert _in_history(h) & set(crowd) == {followed, labelled}
        # The gauge: what the history holds of them, someone's only.
        assert later["raw_counts"].get("nrpa_in_history") == 2


# ── The backlog an earlier version saved ─────────────────────────────────────

def _row(addr: str, silent_s: float, **kw: Any) -> dict:
    """A history row as versions since 0.38.307 wrote it for an ESPresense
    device: its age when last heard, and when that build ran."""
    return {"key": f"ble:{addr}", "kind": "ble", "address": addr, "name": CROWD, "espresense_id": CROWD,
            "rssi": -85, "age_s": 30.0, "_cache_age_s": 30.0, "sources": [], "manufacturer_data": {},
            "service_data": {}, "service_uuids": [], "_first_seen": sim.Clock.EPOCH0 - 86400.0,
            "_last_seen_ts": sim.Clock.EPOCH0 - silent_s + 30.0, **kw}


def _backlog() -> tuple[dict, list[str], str, str]:
    crowd = _crowd(60)
    clear = [a for a in crowd if not int(a[:2], 16) & 0x02]
    labelled, followed = clear[0], clear[1]
    hist = {**gs.HISTORY_ON_DISK}
    for a in crowd:
        hist[f"ble:{a}"] = _row(a, 2 * 3600)
    hist[f"ble:{labelled}"]["user_label"] = "Gym tag"
    # One an older version wrote without its times.
    for f in ("_last_seen_ts", "_cache_age_s", "_first_seen"):
        hist[f"ble:{crowd[-1]}"].pop(f)
    hist[f"ble:{PUBLIC}"] = {**_row(PUBLIC, 2 * 3600), "name": "esp32", "espresense_id": "240ac4112233"}
    return hist, crowd, labelled, followed


def test_the_backlog_is_purged_once_and_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    hist, crowd, labelled, followed = _backlog()
    with _house(monkeypatch, history=hist, followed=[followed], labels={labelled: "Gym tag"}) as h:
        h.clock.t = 10.0
        first = h.build()
        strangers = set(crowd) - {labelled, followed}
        assert not strangers & _in_history(h)
        assert {labelled, followed, PUBLIC, "C4:00:00:00:00:99"} <= _in_history(h)
        # Saved, the smaller history, in the same build.
        saved = h.stores["history"].saved
        assert not strangers & {r.get("address") for r in saved.values()}
        assert {labelled, followed, PUBLIC} <= {r.get("address") for r in saved.values()}
        # Counted once: the purge, not the per-build drop.
        purged = [n for e, n in h.bumped if e == "nrpa_history_purged"]
        assert purged == [len(strangers)]
        assert first["raw_counts"]["nrpa_history_purged"] == len(strangers)
        assert first["raw_counts"]["nrpa_in_history"] == 2
        h.clock.t = 20.0
        second = h.build()
        assert [e for e, _n in h.bumped].count("nrpa_history_purged") == 1
        # Still in the live snapshot's raw_counts for the rest of the run.
        assert second["raw_counts"]["nrpa_history_purged"] == len(strangers)
        assert "nrpa_history_dropped" not in second["raw_counts"]


def test_the_purge_waits_until_it_can_tell_whose_they_are(monkeypatch: pytest.MonkeyPatch) -> None:
    hist, crowd, labelled, followed = _backlog()
    with _house(monkeypatch, history=hist, followed=[followed], labels={labelled: "Gym tag"}) as h:
        dom = h.hass.data[DOMAIN]
        calibration = dom.pop(DATA_CALIBRATION)     # one store still loading: MergeGuard guards all
        h.clock.t = 10.0
        h.build()
        assert set(crowd) <= _in_history(h)
        assert "nrpa_history_purged" not in {e for e, _n in h.bumped}
        dom[DATA_CALIBRATION] = calibration
        h.clock.t = 20.0
        h.build()
        assert _in_history(h) & set(crowd) == {labelled, followed}
        assert [e for e, _n in h.bumped].count("nrpa_history_purged") == 1


def test_a_row_saved_while_the_stores_loaded_is_evicted_and_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    crowd = _crowd(10)
    with _house(monkeypatch) as h:
        dom = h.hass.data[DOMAIN]
        calibration = dom.pop(DATA_CALIBRATION)
        h.clock.t = 10.0
        for a in crowd:
            h.hear(a, CROWD)
        h.build()
        assert set(crowd) <= _in_history(h)      # nobody can say yet that they are strangers
        dom[DATA_CALIBRATION] = calibration
        h.clock.t = 20.0
        snap = h.build()
        assert not set(crowd) & _in_history(h)
        # Fresh rows: the per-build eviction counts them, not the backlog purge.
        assert snap["raw_counts"]["nrpa_history_dropped"] == len(crowd)
        assert ("nrpa_history_dropped", len(crowd)) in h.bumped
        assert "nrpa_history_purged" not in snap["raw_counts"]


# ── The opt-in report knows the names ────────────────────────────────────────

def test_the_report_takes_the_new_counters() -> None:
    for event in ("nrpa_history_purged", "nrpa_history_dropped", "nrpa_espresense_pruned"):
        assert T.event_allowed(event), event
    assert T.PERF_METRICS["nrpa_history_n"] == ("nrpa_hist", ("max",))


def test_the_gauge_reaches_the_perf_sizes() -> None:
    from types import SimpleNamespace as NS
    hass = NS(data={DOMAIN: {"snapshot_cache": (0.0, {"raw_counts": {"nrpa_in_history": 12021}})}})
    assert ps.padspan_sizes(hass, {}, estimate=False)["nrpa_hist"] == 12021


# ── A row that throws is kept, and the purge is still done once ──────────────

def test_one_bad_row_is_kept_and_the_rest_evicted() -> None:
    rows = {f"ble:{a}": _row(a, 3600) for a in _crowd(6)}
    bad = next(iter(rows))

    def stranger(row: dict) -> bool:
        if row["key"] == bad:
            raise ValueError("a row of an odd shape")
        return True

    assert SB.evict_nrpa_strangers(rows, stranger) == (5, 0, 1)
    assert list(rows) == [bad]


def test_a_row_that_throws_does_not_make_every_build_rescan(monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.padspan_ha.merge_guard import MergeGuard
    hist, crowd, labelled, followed = _backlog()
    bad = crowd[3]          # 0x02 set: neither the labelled nor the followed one
    real = MergeGuard.keeps_listed

    def guard(self, obj):
        if obj.get("address") == bad:
            raise ValueError("a row of an odd shape")
        return real(self, obj)

    monkeypatch.setattr(MergeGuard, "keeps_listed", guard)
    noted: list[str] = []
    monkeypatch.setattr(SB, "_quiet_error", lambda site: noted.append(site))
    with _house(monkeypatch, history=hist, followed=[followed], labels={labelled: "Gym tag"}) as h:
        h.clock.t = 10.0
        first = h.build()
        assert _in_history(h) & set(crowd) == {labelled, followed, bad}
        assert first["raw_counts"]["nrpa_history_purged"] == len(crowd) - 3
        assert "snapshot:nrpa_history_row" in noted
        assert h.hass.data[DOMAIN][SB._NRPA_PURGE_DONE] is True
        h.clock.t = 20.0
        h.build()
        assert [e for e, _n in h.bumped].count("nrpa_history_purged") == 1


# ── Ids that say nothing alone, and ids that change ──────────────────────────

@pytest.mark.parametrize("esp_id", ["iBeacon:e2c56db5-dffb-48d2-b060-d0f5a71096e0-1-2", "exp:20", "apple:iphone13-2",
                                    "apple:findmy", "smarttag:28"])
def test_an_id_a_public_address_can_get_says_nothing_alone(esp_id: str) -> None:
    # A 0x02-clear throwaway with one of these is untold: as before, not one.
    assert not SB._non_resolvable_private({"kind": "ble", "address": "1C:4E:22:33:44:55", "espresense_id": esp_id})
    # Once any node gave it a random-kind id, it is.
    assert SB._non_resolvable_private({"kind": "ble", "address": "1C:4E:22:33:44:55", "espresense_id": esp_id,
                                       "espresense_random": True})


@pytest.mark.parametrize("order", [("sd", "exp"), ("exp", "sd")], ids=["sd-first", "exp-first"])
def test_an_id_that_changes_kind_never_leaks_a_row(monkeypatch: pytest.MonkeyPatch, order: tuple) -> None:
    """Two nodes disagree: one names it by its service data, the other by a
    kind a public address can have. Once any node has said `sd:`, it stays
    one whichever id is freshest. (Heard only as `exp:`, nothing says what it
    is yet: it is kept as before until a node does.)"""
    addr = "1C:4E:22:33:44:55"
    ids = {"sd": CROWD, "exp": "exp:20"}
    with _house(monkeypatch) as h:
        t = 10.0
        for n in range(4):
            kind = order[n % 2]
            h.clock.t = t
            h.hear(addr, ids[kind], node="kitchen" if kind == "sd" else "lounge")
            h.clock.t = t + 1
            snap = h.build()
            assert addr in _listed(snap)
            if n or kind == "sd":
                assert addr not in _in_history(h), f"build {n}: freshest id {ids[kind]}"
            t += 30.0
        h.clock.t = t + 16 * 60
        later = h.build()
        assert addr not in _listed(later) and addr not in _in_history(h)
        assert addr not in h.esp._seen and addr not in h.esp._random_kind


# ── ESPresense lets go of them at the source ─────────────────────────────────

NODES = ("kitchen", "lounge", "office")
SPAN = 4 * 3600.0


def _fill(h: _House, n: int, now: float) -> list[tuple[str, float]]:
    """n throwaway addresses heard by every node, evenly over ESPresense's
    4 hours, the oldest first: the street outside the tester's house."""
    rng = random.Random(7)
    out = []
    for i in range(n):
        a = _nrpa(rng, bool(i % 2))
        t = now - SPAN + SPAN * i / n
        h.clock.t = t
        for node in NODES:
            h.hear(a, CROWD, node=node, rssi=-85)
        out.append((a, t))
    return out


def test_espresense_keeps_only_the_last_15_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    now = SPAN + 10.0
    at = now + 4.5          # the build: half a gap (9 s) off any address's 15-minute mark
    calls = [0]
    real_detail = SB._apply_detail

    def _counting(o, *a, **kw):
        calls[0] += 1
        return real_detail(o, *a, **kw)

    monkeypatch.setattr(SB, "_apply_detail", _counting)
    with _house(monkeypatch) as h:
        heard = _fill(h, 1600, now)
        # Someone's, among the oldest: followed and labelled.
        old_mine, old_labelled = heard[2][0], heard[3][0]
        h.hass.data[DOMAIN][DATA_SETTINGS].data["followed_addrs"] = [old_mine]
        h.hass.data[DOMAIN][DATA_OBJECTS]._data[old_labelled] = {"label": "Gym tag"}
        # Not throwaways, as long unheard: a public board (its MAC as its id)
        # and a phone ESPresense knows by its key, on a resolvable address.
        h.clock.t = now - 3600
        h.hear(PUBLIC, "240ac4112233")
        h.hear(RESOLVABLE, "irk:9f2c")
        recent = {a for a, t in heard if at - t <= SB._NRPA_LISTED_S}
        timed_out = {a for a, t in heard if at - t > SPAN}         # past the 4 hours: gone as before
        assert len(timed_out) == 1
        h.clock.t = at
        calls[0] = 0
        first = h.build()
        first_calls = calls[0]
        old = len(heard) - len(recent) - len(timed_out) - 2
        assert first["raw_counts"]["nrpa_espresense_pruned"] == old
        assert ("nrpa_espresense_pruned", old) in h.bumped
        # The cache: the last 15 minutes, someone's, and the rest as before.
        assert set(h.esp._seen) == recent | {old_mine, old_labelled, PUBLIC, RESOLVABLE}
        assert h.esp._random_kind == (recent | {old_mine, old_labelled})
        # The next build works on that alone.
        h.clock.t = at + 4
        calls[0] = 0
        second = h.build()
        esp_ads = [a for a in second["ble"]["advertisements"] if str(a.get("source")).startswith("espresense_")]
        assert {a["address"] for a in esp_ads} == recent | {old_mine, old_labelled, PUBLIC, RESOLVABLE}
        assert calls[0] < first_calls / 5, (calls[0], first_calls)
        assert second["raw_counts"].get("nrpa_dropped", 0) <= 1
        assert {old_mine, old_labelled, PUBLIC, RESOLVABLE} <= _listed(second)
        assert recent <= _listed(second)


def test_espresense_caps_its_adverts_by_address_the_newest_kept() -> None:
    from unittest.mock import MagicMock
    clock = sim.Clock()
    esp = em.EspresenseMqtt(MagicMock())
    real_now = em._now
    em._now = clock.now
    try:
        for i in range(30):
            clock.t = float(i)
            for node in ("kitchen", "lounge"):
                payload = json.dumps({"mac": f"c4000000{i:04x}", "id": f"c4000000{i:04x}", "rssi": "-70"})
                esp._on_device_message(_Msg(f"espresense/devices/x/{node}", payload))
        clock.t = 40.0
        snap = esp.get_snapshot(max_age_s=14400, max_ads=10)
    finally:
        em._now = real_now
    addrs = [a["address"] for a in snap["advertisements"]]
    assert len(addrs) == 20 and len(set(addrs)) == 10           # both nodes' readings, ten addresses
    assert set(addrs) == {em._normalize_mac(f"c4000000{i:04x}") for i in range(20, 30)}
    assert snap["diag"]["capped"] == 20


def test_the_build_caps_espresense_as_it_caps_home_assistants(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SB._low_memory, "snapshot_ads", lambda _h: 25)
    with _house(monkeypatch) as h:
        rng = random.Random(3)
        for i in range(60):
            h.clock.t = 10.0 + i
            h.hear(_nrpa(rng, True), CROWD)
        h.clock.t = 80.0
        snap = h.build()
        esp_addrs = {a["address"] for a in snap["ble"]["advertisements"]
                     if str(a.get("source")).startswith("espresense_")}
        assert len(esp_addrs) == 25


# ── forget() and the cap, round 2 ────────────────────────────────────────────

def test_an_advert_that_arrives_while_the_build_runs_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    crowd = _crowd(8)
    with _house(monkeypatch) as h:
        h.clock.t = 10.0
        for a in crowd:
            h.hear(a, CROWD)
        h.clock.t = 10.0 + 20 * 60
        back = crowd[0]
        real = h.esp.get_snapshot

        def _fetch_then_heard(*a, **kw):
            snap = real(*a, **kw)
            h.hear(back, CROWD)          # lands after the fetch, before forget()
            return snap

        monkeypatch.setattr(h.esp, "get_snapshot", _fetch_then_heard)
        snap = h.build()
        assert back in h.esp._seen and back in h.esp._random_kind
        assert set(h.esp._seen) & set(crowd) == {back}
        assert snap["raw_counts"]["nrpa_espresense_pruned"] == len(crowd) - 1


def test_forget_skips_an_address_heard_within_the_window(monkeypatch: pytest.MonkeyPatch) -> None:
    with _house(monkeypatch) as h:
        old, fresh = "1C:00:00:00:00:01", "1C:00:00:00:00:02"
        h.clock.t = 0.0
        h.hear(old, CROWD)
        h.hear(fresh, CROWD)
        h.clock.t = 1000.0
        h.hear(fresh, CROWD, node="lounge")           # one node heard it again
        assert h.esp.forget([old, fresh, "1C:00:00:00:00:03"], SB._NRPA_LISTED_S) == 1
        assert set(h.esp._seen) == {fresh}


def _protect(h: _House, linked: str, calibrated: str) -> None:
    dom = h.hass.data[DOMAIN]
    dom[SB._LABEL_LINKS].links[linked] = {"path": []}
    dom[DATA_CALIBRATION].data["points"].append({"id": "cp_91", "device_id": calibrated, "label": "",
                                                 "room": "Lounge"})


@pytest.mark.parametrize("cap", [0, 25], ids=["within-the-cap", "past-the-cap"])
def test_a_name_link_and_a_calibration_point_survive_forget(monkeypatch: pytest.MonkeyPatch, cap: int) -> None:
    if cap:
        monkeypatch.setattr(SB._low_memory, "snapshot_ads", lambda _h: cap)
    crowd = _crowd(60)
    linked, calibrated = crowd[0], crowd[1]           # the oldest: past any cap
    with _house(monkeypatch) as h:
        for i, a in enumerate(crowd):
            h.clock.t = 10.0 + i
            h.hear(a, CROWD)
        _protect(h, linked, calibrated)
        h.clock.t = 10.0 + 60 * 60
        h.build()
        assert set(h.esp._seen) & set(crowd) == {linked, calibrated}


def test_a_cache_bigger_than_the_cap_drains(monkeypatch: pytest.MonkeyPatch) -> None:
    """More quiet throwaway addresses than one build carries: all of them go
    anyway, judged by the same rule, so a street busier than the cap drains."""
    monkeypatch.setattr(SB._low_memory, "snapshot_ads", lambda _h: 25)
    rng = random.Random(5)
    quiet = [_nrpa(rng, bool(i % 2)) for i in range(120)]
    fresh = [_nrpa(rng, bool(i % 2)) for i in range(10)]
    with _house(monkeypatch, followed=[quiet[0]]) as h:
        for i, a in enumerate(quiet):
            h.clock.t = 10.0 + i
            h.hear(a, CROWD)
        h.clock.t = 10.0 + 3600
        for a in fresh:
            h.hear(a, CROWD)
        # Public and resolvable, as long unheard: never forgotten.
        h.clock.t = 20.0
        h.hear(PUBLIC, "240ac4112233")
        h.hear(RESOLVABLE, CROWD)
        h.clock.t = 10.0 + 3600 + 5
        sizes = []
        for n in range(3):
            snap = h.build()
            esp_addrs = {a["address"] for a in snap["ble"]["advertisements"]
                         if str(a.get("source")).startswith("espresense_")}
            assert len(esp_addrs) <= 25
            sizes.append(len(h.esp._seen))
            h.clock.t += 5
        assert set(h.esp._seen) == set(fresh) | {quiet[0], PUBLIC, RESOLVABLE}
        assert sizes[-1] == len(fresh) + 3


def test_low_memory_mode_carries_2000_espresense_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SB._low_memory, "enabled", lambda _h: True)
    assert SB._low_memory.snapshot_ads(None) == 2000
    rng = random.Random(9)
    with _house(monkeypatch) as h:
        for i in range(2100):
            h.clock.t = 10.0 + i * 0.01
            h.hear(_nrpa(rng, True), CROWD)
        h.clock.t = 40.0
        snap = h.build()
        esp_addrs = {a["address"] for a in snap["ble"]["advertisements"]
                     if str(a.get("source")).startswith("espresense_")}
        assert len(esp_addrs) == 2000
