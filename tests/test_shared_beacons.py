# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Several beacons sending one iBeacon id are several objects; one device that
changes its address is one, always (beacon_identity.SharedBeacons).

A pack of cheap beacons nobody set up sends one factory id. Merged by that id
they were one object that jumped between them and lent its readings to the
named ones. Everything here goes through the REAL snapshot builder, poll by
poll, with the object history, the labels and the saved files it keeps.
"""

from __future__ import annotations

import asyncio
import copy
import time
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import beacon_identity as BI
from custom_components.padspan_ha import snapshot_builder as SB
from custom_components.padspan_ha.const import (
    DATA_ALERTS, DATA_DEVICE_REGISTRY, DATA_MODEL, DATA_OBJECT_HISTORY, DATA_OBJECTS, DATA_SETTINGS, DOMAIN,
)
from custom_components.padspan_ha.device_registry import DeviceRegistry
from custom_components.padspan_ha.object_store import ObjectStore
from custom_components.padspan_ha.private_ble_resolver import PrivateBLEResolver

T0 = 1_800_000_000.0
POLL = 5.0
FACTORY = "e2c56db5-dffb-48d2-b060-d0f5a71096e0"        # a maker's default, shared by many beacons
OWN = "0a1b2c3d-0000-4000-8000-00000000beef"            # somebody's own
PACK_ID = f"ibeacon:{FACTORY}:5:6"
# One maker's prefix that also looks like a private address (top bits 01), as a
# quarter of all makers' do.
A, B, C, D = (f"48:00:00:00:0A:0{i}" for i in range(1, 5))
ROOMS = {"kit": "Kitchen", "off": "Office", "hall": "Hall", "bed": "Bedroom"}
AT = {A: {"kit": -50, "hall": -80}, B: {"off": -52, "hall": -78}, C: {"hall": -55, "kit": -82}, D: {"bed": -58, "off": -85}}


def _ib(uuid: str, major: int, minor: int, tx: int = -59) -> str:
    raw = bytes([2, 0x15]) + bytes.fromhex(uuid.replace("-", "")) + major.to_bytes(2, "big") + minor.to_bytes(2, "big")
    return " ".join(f"0x{b:02X}" for b in raw + tx.to_bytes(1, "big", signed=True))


class Disk:
    """Home Assistant's Store; what was saved is what a later run loads."""

    files: dict = {}
    saves: dict = {}

    def __init__(self, _hass, _version, key, *_a, **_kw) -> None:
        self.key = key

    async def async_load(self):
        return copy.deepcopy(Disk.files.get(self.key))

    async def async_save(self, data) -> None:
        Disk.files[self.key] = copy.deepcopy(data)
        Disk.saves[self.key] = Disk.saves.get(self.key, 0) + 1

    def async_delay_save(self, fn, delay=0) -> None:
        Disk.files[self.key] = copy.deepcopy(fn())
        Disk.saves[self.key] = Disk.saves.get(self.key, 0) + 1

    async def async_remove(self) -> None:
        Disk.files.pop(self.key, None)


class Air:
    """Who sends what, and when: `period` seconds apart from `on` until `off`."""

    def __init__(self) -> None:
        self.senders: list[dict] = []

    def add(self, mac, at, ident=(FACTORY, 5, 6), *, on=0.0, off=1e12, period=1.0, said=None, name="", eddystone_first=0.0):
        self.senders.append({"mac": mac, "at": at, "ident": ident, "on": on, "off": off, "period": period,
                             "said": said, "name": name, "eddy": eddystone_first})
        return self.senders[-1]

    def adverts(self, t: float) -> list[dict]:
        out = []
        for s in self.senders:
            last_t = min(t, s["off"])
            if last_t < s["on"]:
                continue
            age = t - (s["on"] + ((last_t - s["on"]) // s["period"]) * s["period"])
            if age > 14400:
                continue
            sent_id = t - s["on"] >= s["eddy"]
            for source, rssi in s["at"].items():
                out.append({"address": s["mac"], "source": source, "rssi": rssi, "age_s": age, "name": s["name"],
                            "manufacturer_data": {"76": _ib(*s["ident"])} if sent_id and s["ident"] else {},
                            "service_data": {} if sent_id else {"0000feaa-0000-1000-8000-00805f9b34fb": _UID_FRAME},
                            "service_uuids": [], "connectable": False, "address_type": s["said"]})
        newest: dict = {}       # one row for each address and receiver, as Home Assistant keeps them
        for a in sorted(out, key=lambda a: a["age_s"]):
            newest.setdefault((a["address"], a["source"]), a)
        return list(newest.values())


# An Eddystone-UID frame, the same from every beacon of the pack.
_UID_FRAME = " ".join(["0x00", "0xE8"] + ["0x41"] * 10 + ["0x42"] * 6)


class House:
    def __init__(self, monkeypatch, *, labels=None, followed=(), pins=None, alerts=None, history=None, rooms=None) -> None:
        self.air, self.rooms = Air(), rooms or ROOMS
        self.clock = {"t": T0}
        monkeypatch.setattr(time, "time", lambda: self.clock["t"])
        monkeypatch.setattr("homeassistant.helpers.storage.Store", Disk)
        self.monkeypatch = monkeypatch
        self.labels = {k.upper(): {"label": v} for k, v in (labels or {}).items()}
        self.settings = {"mac_rotation_bridging": True, "followed_addrs": list(followed)}
        self.pins = copy.deepcopy(pins or {})
        self.alerts = copy.deepcopy(alerts or {})
        self.registry: dict = {}
        if history is not None:
            Disk.files["padspan_ha.object_history"] = copy.deepcopy(history)
        self.loop = asyncio.new_event_loop()
        self.start()

    def start(self) -> None:
        """Home Assistant (re)started: memory is gone, the files are not."""
        hass = self.hass = SimpleNamespace(
            data={}, states=SimpleNamespace(async_all=lambda *a: [], get=lambda e: None),
            config_entries=SimpleNamespace(async_entries=lambda *a: []))

        async def _job(fn, *args):
            return fn(*args)
        hass.async_add_executor_job = _job
        objects = ObjectStore.__new__(ObjectStore)
        objects.hass, objects._data, objects._store = hass, self.labels, Disk(hass, 1, "labels")
        reg = DeviceRegistry.__new__(DeviceRegistry)
        reg.hass, reg._devices, reg._index, reg._dirty, reg._store = hass, self.registry, {}, False, Disk(hass, 1, "devices")
        reg._ephemeral = __import__("collections").OrderedDict()
        reg._rebuild_index()
        settings = SimpleNamespace(data=self.settings, get=lambda k, d=None: self.settings.get(k, d))

        async def _set(**kw):
            self.settings.update(kw)
        settings.async_set = _set
        model = SimpleNamespace(beacon_positions_m=lambda: dict(self.pins))

        async def _pin(key, x_m, y_m, floor_id, room="", kind="", label="", map_id=None, **_kw):
            self.pins[key] = {"x_m": x_m, "y_m": y_m, "floor_id": floor_id, "room": room, "kind": kind, "label": label}

        async def _unpin(key):
            self.pins.pop(key, None)
        model.async_set_beacon_position_m, model.async_remove_beacon_position_m = _pin, _unpin
        alerts = SimpleNamespace(data=self.alerts, get_config=lambda a: self.alerts.get(a))

        async def _alert(addr, cfg, padspan_id=None):
            self.alerts[addr] = cfg
        alerts.async_save_config = _alert
        hass.data[DOMAIN] = {DATA_SETTINGS: settings, DATA_OBJECTS: objects, DATA_DEVICE_REGISTRY: reg,
                             DATA_MODEL: model, DATA_ALERTS: alerts}
        resolver = PrivateBLEResolver(hass)

        async def _res(_h):
            return resolver
        bl = SimpleNamespace(
            known_type=lambda _a: None,
            get_snapshot=lambda max_ads=5000, max_age_s=14400: {
                "radios": [{"source": s, "name": s, "area_name": r} for s, r in self.rooms.items()],
                "advertisements": self.air.adverts(self.clock["t"] - T0), "diag": {"ok": True, "errors": []}})
        self.monkeypatch.setattr(SB, "get_bluetooth_live", lambda _h: bl)
        self.monkeypatch.setattr(SB, "_get_ble_resolver", _res)

    def at(self, t: float) -> dict:
        """One poll at `t` seconds: {object key: object}."""
        self.clock["t"] = T0 + t
        self.snap = self.loop.run_until_complete(SB._build_live_snapshot(self.hass))
        self.diag = self.snap["objects"]["summary"]["resolver"]
        assert not self.diag["errors"], self.diag["errors"]
        return {o["key"]: o for o in self.snap["objects"]["list"]}

    def run(self, start: float, end: float, each=None, step: float = POLL) -> dict:
        t, objs = start, {}
        while t <= end:
            objs = self.at(t)
            if each:
                each(t, objs)
            t += step
        return objs


@pytest.fixture(autouse=True)
def _files():
    Disk.files, Disk.saves = {}, {}


@pytest.fixture
def house(monkeypatch):
    made = []

    def _make(**kw):
        made.append(House(monkeypatch, **kw))
        return made[-1]
    yield _make
    for h in made:
        h.loop.close()


def _of(objs: dict, ident: str = PACK_ID) -> dict:
    """The objects of one beacon id, whatever their keys."""
    return {k: o for k, o in objs.items() if k == ident or k.startswith(ident + ":")}


def _pack(air: Air, macs=(A, B, C, D), ident=(FACTORY, 5, 6), **kw) -> None:
    for i, m in enumerate(macs):
        air.add(m, AT[m], ident, on=i * 0.13, **kw)


def _only_its_own(obj: dict, mac: str) -> None:
    assert obj["all_addresses"] == [mac]
    assert {s["source"]: s["rssi"] for s in obj["sources"]} == AT[mac]
    assert obj["rssi"] == max(AT[mac].values())
    assert obj["room"] == ROOMS[max(AT[mac], key=AT[mac].get)]


PROVEN_BY = 700.0       # seconds: ten minutes of both being heard, and a little


# ── (a) several beacons, one id ──────────────────────────────────────────────

@pytest.mark.parametrize("said", ["public", None])
def test_four_beacons_sharing_one_id_are_four_objects_with_their_own_readings(house, said) -> None:
    h = house()
    _pack(h.air, said=said)
    h.run(0, PROVEN_BY)

    def each(_t, objs):
        assert set(_of(objs)) == {f"{PACK_ID}:{m}" for m in (A, B, C, D)}
        for m in (A, B, C, D):
            _only_its_own(objs[f"{PACK_ID}:{m}"], m)
    h.run(PROVEN_BY + POLL, PROVEN_BY + 300, each)


def test_the_poll_gives_each_beacon_its_own_steady_room_and_spot(house) -> None:
    """Through the real poll (its smoothing, room vote and positions), in a
    drawn house: merged, the pack was one thing somewhere between its members,
    in whichever room was heard best just then."""
    from unittest.mock import MagicMock

    from custom_components.padspan_ha import presence_coordinator as PC
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    from tests import room_speed_sim as sim

    spots = {A: (2.0, 2.0, "Kitchen"), B: (8.0, 2.0, "Office"), C: (2.0, 8.0, "Lounge"), D: (8.0, 6.0, "Bedroom")}
    h = house(rooms={s: v[2] for s, v in sim.SCANNERS.items()})
    for i, (mac, (x, y, _room)) in enumerate(spots.items()):
        at = {s: round(sim.mean_rssi(sim.TAG, x, y, v[0], v[1])) for s, v in sim.SCANNERS.items()}
        h.air.add(mac, at, on=i * 0.13, said="public")
    clock, box = sim.Clock(), [None]
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=dict(DEFAULT_SETTINGS)), DATA_MODEL: sim.FakeModel()}}
    with sim._patched(clock, sim.FakeManager([]), box):
        poll = PC.PresenceCoordinator(hass)
        t, seen = 0.0, {m: set() for m in spots}
        while t <= PROVEN_BY + 300:
            clock.t = t
            h.at(t)
            box[0] = h.snap
            got = h.loop.run_until_complete(poll._async_update_data())
            if t > PROVEN_BY + 60:
                assert PACK_ID not in got
                for m in spots:
                    seen[m].add(got[f"{PACK_ID}:{m}"]["room"])
            t += POLL
    assert seen == {m: {room} for m, (_x, _y, room) in spots.items()}
    for m, (x, y, _room) in spots.items():
        o = got[f"{PACK_ID}:{m}"]
        assert abs(o["x_m"] - x) < 2.5 and abs(o["y_m"] - y) < 2.5, (m, o["x_m"], o["y_m"])


def test_static_random_beacons_are_kept_apart_too(house) -> None:
    """Two tags on fixed random addresses (top bits 11) with different starts."""
    one, two = "C4:10:00:00:00:01", "E3:20:00:00:00:02"
    h = house()
    h.air.add(one, AT[A], said="random")
    h.air.add(two, AT[B], on=0.3, said="random")
    h.run(0, PROVEN_BY)
    h.run(PROVEN_BY + POLL, PROVEN_BY + 120,
          lambda _t, o: _of(o).keys() == {f"{PACK_ID}:{one}", f"{PACK_ID}:{two}"} or pytest.fail(str(list(_of(o)))))


def test_once_apart_they_stay_apart_whoever_goes_quiet(house) -> None:
    """The house this came from: one beacon at home, the others in a bag, a
    tent and a drawer. Alone on the air it was the whole pack again."""
    h = house()
    h.air.add(A, AT[A], said="public")
    h.air.add(B, AT[B], said="public", on=0.2, off=PROVEN_BY)
    h.air.add(C, AT[C], said="public", on=0.4, off=PROVEN_BY - 30)
    h.air.add(B, AT[B], said="public", on=6 * 3600.0, off=6 * 3600.0 + 20)      # back for a moment
    h.run(0, PROVEN_BY)

    def each(_t, objs):
        assert PACK_ID not in objs, "the pack is one object again"
        _only_its_own(objs[f"{PACK_ID}:{A}"], A)
    h.run(PROVEN_BY + POLL, PROVEN_BY + 400, each)                  # B and C fall silent
    h.run(3600, 7 * 3600, each, step=60)


def test_a_beacon_that_joins_the_pack_later_is_its_own_from_its_first_advert(house) -> None:
    h = house()
    _pack(h.air, (A, B), said="public")
    h.air.add(D, AT[D], on=2000.0, said="public")
    h.run(0, PROVEN_BY)
    objs = h.at(2003.0)
    assert set(_of(objs)) == {f"{PACK_ID}:{m}" for m in (A, B, D)}
    _only_its_own(objs[f"{PACK_ID}:{D}"], D)


def test_a_beacon_set_apart_before_it_is_proven_takes_only_its_own_readings(house) -> None:
    """A slow pair is told apart at first sight; the third, quiet for over a
    minute, kept the readings of all three."""
    h = house()
    h.air.add(A, AT[A], said="public")
    h.air.add(B, AT[B], said="public", on=0.2)
    h.air.add(C, AT[C], said="public", off=-60.0, on=-300.0)
    left = _of(h.at(10.0))[PACK_ID]
    assert left["all_addresses"] == [C] and {s["source"]: s["rssi"] for s in left["sources"]} == AT[C]
    assert left["rssi"] == max(AT[C].values())


# ── (b), (c) one device, many addresses ──────────────────────────────────────

def _rotating(air: Air, ident, *, every: float, hours: float, said, overlap: float = 0.0, period: float = 3.7,
              first_byte=lambda n: 0x40 + n % 64) -> list[str]:
    macs, n, t = [], 0, 0.0
    while t < hours * 3600:
        # A new random address each time, all of it: no two share a maker's prefix.
        macs.append(f"{first_byte(n):02X}:{(n * 37 + 11) % 256:02X}:{(n * 91 + 5) % 256:02X}:{n // 256:02X}:{n % 256:02X}:7E")
        air.add(macs[-1], {"kit": -60, "off": -70}, ident, on=t, off=t + every + overlap, period=period, said=said)
        t, n = t + every, n + 1
    return macs


@pytest.mark.parametrize("ident", [(OWN, 100, 40004), (FACTORY, 5, 6)], ids=["its own id", "a factory id"])
@pytest.mark.parametrize("overlap", [0.0, 4.0], ids=["clean", "both addresses heard at the change"])
@pytest.mark.parametrize("said", ["random", None])
def test_a_phone_that_changes_its_address_is_one_object_at_every_poll(house, ident, overlap, said) -> None:
    """An Android phone changes every eight minutes. Both addresses sit in the
    last minute's adverts at each change, each heard again and again, and that
    was read as two devices: a ghost object at every change."""
    h = house()
    key = f"ibeacon:{ident[0]}:{ident[1]}:{ident[2]}"
    _rotating(h.air, ident, every=487.0, hours=0.6, said=said, overlap=overlap)
    h.run(0, 0.6 * 3600, lambda t, o: _of(o, key).keys() == {key} or pytest.fail(f"{t}: {list(_of(o, key))}"))


@pytest.mark.parametrize("first_byte", [lambda n: n % 64, lambda n: 0x40 + n % 64], ids=["non-resolvable", "resolvable"])
def test_a_keypad_changing_every_second_is_one_object(house, first_byte) -> None:
    """#63's keypad: a new address every 1.3 seconds."""
    h = house()
    _rotating(h.air, (FACTORY, 5, 6), every=1.3, hours=0.1, said="random", first_byte=first_byte)
    h.run(5, 0.1 * 3600, lambda t, o: _of(o).keys() == {PACK_ID} or pytest.fail(f"{t}: {len(_of(o))} objects"))


def test_a_tag_that_starts_on_a_new_fixed_address_is_the_same_tag(house) -> None:
    """A static random address changes when the battery does: it never goes back."""
    h = house()
    for i, m in enumerate(("C4:10:00:00:00:01", "E3:20:00:00:00:02", "D7:30:00:00:00:03")):
        h.air.add(m, AT[A], (OWN, 1, 2), on=i * 3000.0, off=i * 3000.0 + 2995, said="random")
    key = f"ibeacon:{OWN}:1:2"
    h.run(0, 8900, lambda t, o: _of(o, key).keys() == {key} or pytest.fail(f"{t}: {list(_of(o, key))}"), step=10)


def test_a_phone_sending_the_packs_id_is_one_object_beside_the_pack(house) -> None:
    """The id is proven shared, and one sender of it changes its address: it
    must not make an object at every change."""
    h = house()
    _pack(h.air, (A, B), said="public")
    _rotating(h.air, (FACTORY, 5, 6), every=487.0, hours=1.5, said="random")
    h.run(0, PROVEN_BY)
    h.run(PROVEN_BY + POLL, 5000,
          lambda t, o: _of(o).keys() == {f"{PACK_ID}:{x}" for x in (A, B, BI.CHANGING)} or pytest.fail(f"{t}: {list(_of(o))}"))
    _only_its_own(_of(h.at(5000))[f"{PACK_ID}:{A}"], A)


def test_the_rule_needs_both_addresses_over_the_same_ten_minutes() -> None:
    """The rule by itself: the same hearings one after the other prove nothing,
    and a private address needs three hours."""
    for said, need in (("public", BI.SHARED_S), ("random", BI.SHARED_MAY_ROTATE_S)):
        s = BI.SharedBeacons()
        for i in range(int(need / 60)):
            s.hear(PACK_ID, A, i * 60.0, said)
            s.hear(PACK_ID, B, i * 60.0 + 5, said)
            assert not s.prove(PACK_ID, T0) or i * 60.0 >= need
        s.hear(PACK_ID, A, need + 60, said)
        s.hear(PACK_ID, B, need + 65, said)
        assert s.prove(PACK_ID, T0) and s.is_shared(PACK_ID)
    s = BI.SharedBeacons()
    for i in range(2000):
        s.hear(PACK_ID, A if i < 1000 else B, i * 5.0, "public")
    assert not s.prove(PACK_ID, T0)


# ── (d) what a person made ───────────────────────────────────────────────────

def test_a_name_a_follow_and_a_pin_on_each_beacon_stay_with_it(house) -> None:
    """Names by address and by the beacon's own key, as both exist in a house."""
    pin = {"x_m": 1.0, "y_m": 2.0, "floor_id": "main", "room": "Hall", "kind": "ibeacon", "label": "Tent"}
    h = house(labels={A: "Toolbox", f"{PACK_ID}:{B}": "Wash bag", f"{PACK_ID}:{C}": "Tent"},
              followed=[A, f"{PACK_ID}:{B}".upper()], pins={f"{PACK_ID}:{C}": pin})
    before = copy.deepcopy((h.labels, h.settings["followed_addrs"], h.pins))
    _pack(h.air, said="public")
    objs = h.run(0, PROVEN_BY)
    assert {objs[f"{PACK_ID}:{m}"].get("user_label") for m in (A, B, C)} == {"Toolbox", "Wash bag", "Tent"}
    assert objs[f"{PACK_ID}:{A}"]["user_label"] == "Toolbox"
    assert not objs[f"{PACK_ID}:{D}"].get("user_label")
    assert (h.labels, h.settings["followed_addrs"], h.pins) == before


def test_beacons_a_person_named_apart_are_apart_from_the_first_poll(house) -> None:
    """Two of one maker's beacons, named as two things: nobody has to wait ten
    minutes, or for both to be at home. Only A is on the air here, the others
    known from the history an earlier version kept as one object."""
    row = {"key": PACK_ID, "kind": "ibeacon", "address": PACK_ID, "name": "iBeacon e2c56db5", "identified": True,
           "ibeacon_uuid": FACTORY, "ibeacon_major": 5, "ibeacon_minor": 6, "all_addresses": [A, B, C, D],
           "sources": [{"source": "off", "rssi": -40, "age_s": 3.0}], "rssi": -40, "age_s": 3.0,
           "_first_seen": T0 - 9e5, "_last_seen_ts": T0 - 60}
    h = house(labels={A: "Toolbox", f"{PACK_ID}:{B}": "Wash bag", PACK_ID: "iBeacon e2c56db5"},
              followed=[PACK_ID.upper(), A], history={PACK_ID: row})
    h.air.add(A, AT[A], said="public")

    def each(_t, objs):
        assert PACK_ID not in objs
        _only_its_own(objs[f"{PACK_ID}:{A}"], A)
        assert objs[f"{PACK_ID}:{A}"]["user_label"] == "Toolbox"
    h.run(0, 120, each)
    # C and D have no name; the marks on the one object are kept for one of
    # them, with the name it was shown by, for when it is heard again.
    assert h.settings["followed_addrs"][:2] == [PACK_ID.upper(), A]
    assert h.settings["followed_addrs"][2:] == [f"{PACK_ID}:{C}".upper()]
    h.air.add(C, AT[C], said="public", on=125.0)
    assert h.at(130.0)[f"{PACK_ID}:{C}"]["user_label"] == "iBeacon e2c56db5"


def test_names_prove_nothing_about_addresses_that_change(house) -> None:
    """A phone's old address named once and its next one named again: one phone."""
    h = house()
    macs = _rotating(h.air, (OWN, 1, 2), every=487.0, hours=0.6, said="random")
    h.labels.update({macs[0]: {"label": "My phone"}, macs[1]: {"label": "Pixel"}})
    key = f"ibeacon:{OWN}:1:2"
    h.run(0, 0.6 * 3600, lambda t, o: _of(o, key).keys() == {key} or pytest.fail(f"{t}: {list(_of(o, key))}"))


def _merged_house(house, **kw):
    """A pack PadSpan showed as one object, with a person's marks on it."""
    return house(labels={PACK_ID: "Keys", **kw.pop("labels", {})}, followed=[PACK_ID.upper()],
                 pins={PACK_ID: {"x_m": 1.0, "y_m": 2.0, "floor_id": "main", "room": "Kitchen", "kind": "", "label": "Keys"}},
                 alerts={PACK_ID: {"email": "", "on_arrive": True}}, **kw)


def test_marks_on_the_one_object_go_to_the_one_beacon_without_a_name(house) -> None:
    h = _merged_house(house, labels={A: "Toolbox"})
    h.settings.update({"atlas_3d_carries": {"person.sam": [f"ble:{C}", PACK_ID]}, "locate_self_key": "irk:ab",
                       "padspan_automations": [{"trigger": "arrive", "device_key": PACK_ID, "entity_id": "light.hall"}]})
    _pack(h.air, (A, B), said="public")
    objs = h.run(0, PROVEN_BY)
    mine = f"{PACK_ID}:{B}"
    assert h.settings["atlas_3d_carries"] == {"person.sam": [f"ble:{C}", mine]} and h.settings["locate_self_key"] == "irk:ab"
    assert h.settings["padspan_automations"] == [{"trigger": "arrive", "device_key": mine, "entity_id": "light.hall"}]
    assert objs[mine]["user_label"] == "Keys" and objs[mine]["was_key"] == PACK_ID
    assert objs[f"{PACK_ID}:{A}"]["user_label"] == "Toolbox" and "was_key" not in objs[f"{PACK_ID}:{A}"]
    assert mine.upper() in h.settings["followed_addrs"] and PACK_ID.upper() in h.settings["followed_addrs"]
    assert h.pins[mine]["room"] == "Kitchen" and PACK_ID not in h.pins
    assert h.alerts[mine]["on_arrive"] is True
    assert h.labels[PACK_ID.upper()]["label"] == "Keys", "the old name is never deleted"


def test_marks_go_to_the_beacon_that_already_wears_the_name(house) -> None:
    """A name on the pack's id and on one beacon of it is that beacon's."""
    h = _merged_house(house, labels={A: "Keys"})
    _pack(h.air, (A, B), said="public")
    objs = h.run(0, PROVEN_BY)
    assert objs[f"{PACK_ID}:{A}"]["was_key"] == PACK_ID
    assert not objs[f"{PACK_ID}:{B}"].get("user_label")
    assert f"{PACK_ID}:{A}".upper() in h.settings["followed_addrs"]


def test_with_every_beacon_named_the_old_name_and_pin_stay_where_they_are(house) -> None:
    h = _merged_house(house, labels={A: "Toolbox", B: "Wash bag"})
    _pack(h.air, (A, B), said="public")
    objs = h.run(0, PROVEN_BY)
    assert {o["user_label"] for o in _of(objs).values()} == {"Toolbox", "Wash bag"}
    assert set(h.pins) == {PACK_ID} and h.labels[PACK_ID.upper()]["label"] == "Keys"
    assert not any("was_key" in o for o in _of(objs).values())


def test_marks_are_carried_once(house) -> None:
    """Unfollowed or renamed afterwards, it stays so: after a restart too."""
    h = _merged_house(house)
    _pack(h.air, (A, B), said="public")
    h.run(0, PROVEN_BY)
    heir = next(k for k, o in _of(h.at(PROVEN_BY)).items() if o.get("was_key"))
    h.settings["followed_addrs"].remove(heir.upper())
    h.labels[heir.upper()]["label"] = "Spare keys"
    del h.alerts[heir]
    h.start()
    objs = h.run(PROVEN_BY + 60, PROVEN_BY + 90)
    assert heir.upper() not in h.settings["followed_addrs"] and heir not in h.alerts
    assert objs[heir]["user_label"] == "Spare keys"


def _label(h: House, monkeypatch, address: str, label: str | None) -> None:
    """The panel's own command: name a device, or (None) take its name away."""
    from unittest.mock import MagicMock

    from custom_components.padspan_ha import ws_objects as WO

    async def _res(_h):
        return SimpleNamespace(resolve_address=lambda _a: None)
    monkeypatch.setattr("custom_components.padspan_ha.private_ble_resolver.get_resolver", _res)
    conn = MagicMock()
    h.loop.run_until_complete(
        WO.ws_object_label_set(h.hass, conn, {"id": 1, "address": address, "label": label}) if label
        else WO.ws_object_label_delete(h.hass, conn, {"id": 1, "address": address}))
    conn.send_result.assert_called_once()


@pytest.mark.parametrize("by_address", [True, False], ids=["in Bluetooth, by address", "elsewhere, by its key"])
def test_a_name_on_the_address_and_on_the_key_is_one_name(house, monkeypatch, by_address) -> None:
    """Renamed or cleared under one of them, the other one's old name came back."""
    h = house(labels={A: "Toolbox", f"{PACK_ID}:{A}": "Toolbox", B: "Wash bag"})
    h.registry["ps_00000000000a"] = {"padspan_id": "ps_00000000000a", "label": "Toolbox",
                                     "identities": [{"kind": "mac", "value": A}]}
    h.start()
    _pack(h.air, (A, B), said="public")
    key = f"{PACK_ID}:{A}"
    assert h.run(0, 10)[key]["user_label"] == "Toolbox"
    _label(h, monkeypatch, A if by_address else key, "Big box")
    assert h.run(15, 20)[key]["user_label"] == "Big box"
    _label(h, monkeypatch, A if by_address else key, None)
    objs = h.run(25, 30)
    assert not objs[key].get("user_label") and objs[f"{PACK_ID}:{B}"]["user_label"] == "Wash bag"


def test_naming_one_beacon_never_names_the_pack(house, monkeypatch) -> None:
    """The panel names by address; the history still holds the merged object,
    which claims every address of the pack."""
    h = house()
    _pack(h.air, (A, B), (OWN, 5, 6), said="public")
    key = f"ibeacon:{OWN}:5:6"
    h.run(0, PROVEN_BY)
    h.hass.data[DOMAIN][DATA_OBJECT_HISTORY][key] = {"key": key, "kind": "ibeacon", "address": key, "ibeacon_uuid": OWN,
                                                    "ibeacon_major": 5, "ibeacon_minor": 6, "all_addresses": [A, B]}
    cache = h.hass.data[DOMAIN][DATA_OBJECT_HISTORY]
    h.hass.data[DOMAIN][DATA_OBJECT_HISTORY] = {key: cache[key], **cache}       # found first
    _label(h, monkeypatch, A, "Toolbox")
    assert key.upper() not in h.labels
    objs = h.run(PROVEN_BY + POLL, PROVEN_BY + 2 * POLL)
    assert objs[f"{key}:{A}"]["user_label"] == "Toolbox" and not objs[f"{key}:{B}"].get("user_label")


# ── (e) a restart ────────────────────────────────────────────────────────────

def test_a_restart_does_not_merge_them_again(house) -> None:
    h = house(labels={B: "Wash bag"})
    _pack(h.air, (A, B, C), said="public")
    h.run(0, PROVEN_BY)
    h.air.senders = []
    # After the restart A and B are heard by their other frame first, the same
    # from every beacon of the pack, and C not at all.
    h.air.add(A, AT[A], on=800.0, said="public", eddystone_first=12.0)
    h.air.add(B, AT[B], on=800.2, said="public", eddystone_first=12.0)
    h.start()

    def each(_t, objs):
        assert PACK_ID not in objs and not any(k.startswith("ble:48:") for k in objs), list(objs)
        for m in (A, B):
            _only_its_own(objs[f"{PACK_ID}:{m}"], m)
    h.run(802, 1000, each)


def test_the_proof_is_saved_once_not_at_every_poll(house) -> None:
    h = house()
    _pack(h.air, said="public")
    h.run(0, PROVEN_BY + 1800)
    assert Disk.saves["padspan_ha.shared_beacons"] <= 3


# ── (f) houses with none ─────────────────────────────────────────────────────

def test_a_house_without_a_shared_id_keeps_its_keys_and_writes_no_file(house) -> None:
    """Beacons with ids of their own, two from one maker, a phone and a plain
    tag: the same objects at every poll, and nothing saved about them."""
    h = house(labels={f"ibeacon:{OWN}:1:1": "Dog"}, followed=[f"IBEACON:{OWN.upper()}:1:1"])
    h.air.add(A, AT[A], (OWN, 1, 1), said="public")
    h.air.add(B, AT[B], (OWN, 1, 2), said="public")
    h.air.add(C, AT[C], (FACTORY, 7, 7), said="public")
    _rotating(h.air, (OWN, 100, 1), every=487.0, hours=0.5, said="random")
    h.air.add(D, AT[D], None, said="public", name="Scale")
    want = {f"ibeacon:{OWN}:1:1", f"ibeacon:{OWN}:1:2", f"ibeacon:{FACTORY}:7:7", f"ibeacon:{OWN}:100:1", f"ble:{D}"}
    objs = h.run(0, 1800, lambda t, o: set(o) == want or pytest.fail(f"{t}: {sorted(o)}"))
    assert objs[f"ibeacon:{OWN}:1:1"]["user_label"] == "Dog"
    assert "padspan_ha.shared_beacons" not in Disk.files
    assert not any("was_key" in o for o in objs.values())


# ── The sensors ──────────────────────────────────────────────────────────────

def _entities(monkeypatch, obj: dict, registered: dict[str, str]) -> list:
    """The sensors made for one object, with these unique ids registered."""
    import sys
    from unittest.mock import MagicMock

    from homeassistant.helpers import entity_registry as er

    from custom_components.padspan_ha import sensor as S
    monkeypatch.setattr(sys.modules["homeassistant.components.sensor"], "SensorStateClass",
                        SimpleNamespace(MEASUREMENT="measurement"), raising=False)
    reg = SimpleNamespace(async_get_entity_id=lambda _d, _p, uid: registered.get(uid), async_get=lambda _e: None)
    monkeypatch.setattr(er, "async_get", lambda _h: reg, raising=False)
    coord = MagicMock()
    coord.data = {obj["key"]: obj}
    devices = SimpleNamespace(get=lambda pid: {"padspan_id": pid} if pid == "ps_0123456789ab" else None, resolve=lambda _k: None)
    coord.hass = MagicMock()
    coord.hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={}), DATA_DEVICE_REGISTRY: devices,
                                "presence_coordinator": coord}}
    added: list = []
    asyncio.run(S.async_setup_entry(coord.hass, MagicMock(), added.extend))
    return [e.unique_id for e in added if e.unique_id.endswith("__area")]


def _uid(key: str) -> str:
    return f"padspan_ha__{key.replace(':', '_')}__area"


def test_the_one_objects_sensors_stay_with_the_beacon_that_took_its_name(monkeypatch) -> None:
    obj = {"key": f"{PACK_ID}:{B}", "kind": "ibeacon", "address": f"{PACK_ID}:{B}", "user_label": "Keys", "age_s": 1,
           "was_key": PACK_ID, "ibeacon_shared": True}
    assert _entities(monkeypatch, obj, {_uid(PACK_ID): "sensor.keys_area"}) == [_uid(PACK_ID)]
    # It had its own already: those stay.
    both = {_uid(PACK_ID): "sensor.keys_area_2", _uid(obj["key"]): "sensor.keys_area"}
    assert _entities(monkeypatch, obj, both) == [_uid(obj["key"])]


def test_a_beacon_whose_sensors_exist_twice_keeps_the_first_ones(monkeypatch) -> None:
    """Merged and split in turn, a beacon named by its address got a second set:
    sensor.toolbox_area, by its saved id, and sensor.toolbox_area_3, by its
    key. The one without a number is the one in people's automations."""
    obj = {"key": f"{PACK_ID}:{A}", "kind": "ibeacon", "address": f"{PACK_ID}:{A}", "user_label": "Toolbox", "age_s": 1,
           "padspan_id": "ps_0123456789ab", "ibeacon_shared": True}
    twice = {_uid("ps_0123456789ab"): "sensor.toolbox_area", _uid(obj["key"]): "sensor.toolbox_area_3"}
    assert _entities(monkeypatch, obj, twice) == [_uid("ps_0123456789ab")]
    # Nothing changes for a beacon with an id of its own.
    alone = {**obj, "key": f"ibeacon:{OWN}:1:2", "address": f"ibeacon:{OWN}:1:2"}
    del alone["ibeacon_shared"]
    twice = {_uid("ps_0123456789ab"): "sensor.toolbox_area", _uid(alone["key"]): "sensor.toolbox_area_3"}
    assert _entities(monkeypatch, alone, twice) == [_uid(alone["key"])]


# ── The factory reset ────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_a_factory_reset_forgets_them(monkeypatch) -> None:
    from unittest.mock import MagicMock

    from custom_components.padspan_ha.shared_beacons import async_shared_beacons
    from custom_components.padspan_ha.ws_factory_reset import ws_factory_reset
    from tests.test_telemetry import _hass
    monkeypatch.setattr("homeassistant.helpers.storage.Store", Disk)
    Disk.files["padspan_ha.shared_beacons"] = {"ids": {PACK_ID: {"why": "x", "since": T0, "macs": {A: T0, B: T0}}}}
    hass = _hass()
    assert (await async_shared_beacons(hass)).is_shared(PACK_ID)
    await ws_factory_reset(hass, MagicMock(), {"id": 1, "confirm": "FACTORY RESET"})
    assert not (await async_shared_beacons(hass)).is_shared(PACK_ID)


def test_a_beacon_given_an_id_of_its_own_leaves_the_pack(house) -> None:
    """The way out the manual gives: its own minor, in the maker's app. Its
    other frames are not taken for the old id for ever."""
    h = house(labels={A: "Toolbox"})
    _pack(h.air, (A, B), said="public")
    h.run(0, PROVEN_BY)
    h.air.senders[0]["off"] = PROVEN_BY
    h.air.add(A, AT[A], (FACTORY, 5, 7), said="public", on=PROVEN_BY + 10)
    objs = h.run(PROVEN_BY + 10, PROVEN_BY + 60)
    assert objs[f"ibeacon:{FACTORY}:5:7"]["user_label"] == "Toolbox"
    shared = h.hass.data[DOMAIN]["shared_beacons"]
    assert shared.id_of(A, T0 + 86400) and shared.id_of(A, T0 + 4 * 86400) is None


def test_a_damaged_file_is_an_empty_one() -> None:
    for bad in (None, [], {"ids": []}, {"ids": {PACK_ID: None, "x": {"macs": 3}}},
                {"ids": {PACK_ID: {"macs": {A: "yesterday"}}, "ibeacon:u:one:2": {"macs": {A: T0}}}}):
        s = BI.SharedBeacons(bad)
        assert not s.ids and s.key_for(PACK_ID, A) == PACK_ID
