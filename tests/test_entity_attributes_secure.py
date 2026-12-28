# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security in PadSpan's own entities (entity_attributes.py).

Home Assistant shows every entity's attributes to everyone signed in. With the
switch on, an entity carries only the attributes its class lists as safe for
anyone; with it off, every attribute is exactly as before. The lists are of
what MAY pass, so an attribute added later is left out until it is listed, and
this file holds each class's list and what it leaves out: a new attribute
fails here until somebody puts it on one side.
"""

from __future__ import annotations

import asyncio
import enum
import importlib
import pkgutil
import re
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import entity_attributes as EA
from custom_components.padspan_ha import guest_tags
from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN

# The binary_sensor and light platforms need Home Assistant modules the suite's stand-ins lack.
_bs = types.ModuleType("homeassistant.components.binary_sensor")
_bs.BinarySensorEntity = type("BinarySensorEntity", (), {})
_bs.BinarySensorDeviceClass = SimpleNamespace(OCCUPANCY="occupancy")
sys.modules.setdefault("homeassistant.components.binary_sensor", _bs)
_li = types.ModuleType("homeassistant.components.light")
_li.LightEntity = type("LightEntity", (), {})
_li.ColorMode = SimpleNamespace(COLOR_TEMP="color_temp", HS="hs")
_li.LightEntityFeature = enum.IntFlag("LightEntityFeature", {"EFFECT": 4, "TRANSITION": 32})
sys.modules.setdefault("homeassistant.components.light", _li)

from custom_components.padspan_ha import binary_sensor, device_tracker, light, sensor  # noqa: E402

ADDR = "AA:BB:CC:DD:EE:01"
ADDR2 = "AA:BB:CC:DD:EE:02"
SRC = "C4:7C:8D:6A:12:34"           # a receiver, by its Bluetooth address (Home Assistant's source)
PSID = "ps_0123456789ab"
UUID = "fda50693-a4e2-4fb1-afcf-c6eb07647825"
RSSI = -61.5
K = "ble:" + ADDR
OBJ = {
    "key": K, "kind": "ble", "address": ADDR, "padspan_id": PSID, "user_label": "Keys", "rssi": RSSI,
    "tx_power": -59, "age_s": 3.2, "sources": [{"source": SRC, "rssi": RSSI, "age_s": 3.2}],
    "_source_rssi": {SRC: RSSI}, "room": "Kitchen", "room_confidence": 0.8, "rssi_margin_confidence": 0.6,
    "room_unsure": "few_scanners", "ibeacon_uuid": UUID, "ibeacon_major": 100, "ibeacon_minor": 1,
    "all_addresses": [ADDR, ADDR2], "room_scores": {"Kitchen": RSSI, "Hall": -70.25},
    # Floor unsure (presence_coordinator._placed): so the Area sensor writes floor_unsure and floor_unsure_or.
    "floor_split": True, "floor_or": [{"floor_id": "upstairs", "room": "Bedroom"}],
}
REASON = {"votes_won": 3, "votes_needed": 3, "vote_window": 5, "gate_active": False, "current_room_bias": True,
          "source": "rssi", "positioning": "outside_by_coverage:best=-62,recent=-70,floor=-90,area=none"}
# What must never show with the switch on: the addresses, the PadSpan ID, the iBeacon id, the receiver, the signal.
RADIO = (ADDR, ADDR2, PSID, UUID, SRC, "-61.5", "-70.25", "-59", "best=")

# class -> (what passes with the switch on, what it leaves out). "x.y": key y of attribute x; "x.*.y": key y of each
# value of attribute x. An attribute holding dicts is listed by its keys.
EXPECTED: dict[str, tuple[set[str], set[str]]] = {
    "PadSpanAreaSensor": (
        {"kind", "age_s", "home", "last_room", "room_confidence", "rssi_margin_confidence", "room_unsure",
         "num_addresses", "floor_unsure", "floor_unsure_or.floor_id", "floor_unsure_or.room", "room_reason.votes_won", "room_reason.votes_needed", "room_reason.vote_window",
         "room_reason.gate_active", "room_reason.current_room_bias", "room_reason.source", "room_reason.room_held"},
        {"address", "padspan_id", "rssi", "sources", "ibeacon_uuid", "ibeacon_major", "ibeacon_minor",
         "all_addresses", "room_reason.positioning", "room_reason.top_room_scores"},
    ),
    "PadSpanDistanceSensor": ({"age_s", "room"}, {"rssi", "tx_power"}),
    "PadSpanScannerDistanceSensor": ({"age_s", "room"}, {"scanner", "rssi"}),
    "PadSpanOccupancySensor": (
        {"minimum", "maximum", "confidence", "known", "unknown", "people.name", "people.room", "people.kind",
         "rooms.*.people", "rooms.*.phones", "rooms.*.occupancy", "rooms.*.motion"},
        set(),
    ),
    "PadSpanSubzoneWhoSensor": ({"people", "count", "room", "floor_id", "subzone_id"}, set()),
    "PadSpanSubzoneOccupied": ({"people", "count", "room", "floor_id", "subzone_id"}, set()),
    "PadSpanDeviceTracker": (
        {"age_s", "user_label", "home", "last_room", "guest_session", "guest_name", "guest_since", "guest_until",
         "guest_off_limits", "guest_in_off_limits"},
        {"address", "padspan_id", "rssi"},
    ),
    "PadSpanVacationMode": (
        {"since", "routine", "source", "paused_someone_home", "ends", "intensity", "after_dark_only",
         "pause_when_home", "bedtime", "max_on_minutes", "max_lights_at_once", "anchor_lights", "last_off",
         "last_off_by"},
        set(),
    ),
    "PadSpanGuestHome": ({"guests.name", "guests.tag", "guests.home", "guests.room"}, set()),
    "PadSpanTeamLight": (
        {"padspan_power_team", "team_id", "power", "bulbs", "phase", "missing", "follows_the_day", "turns_off",
         "waking", "fading", "brightness_follows", "going_off",
         "colour_only.light", "colour_only.power", "colour_only.phase", "colour_only.own_colour"},
        set(),
    ),
}
CLASSES = {c.__name__: c for c in (
    sensor.PadSpanAreaSensor, sensor.PadSpanDistanceSensor, sensor.PadSpanScannerDistanceSensor,
    sensor.PadSpanOccupancySensor, sensor.PadSpanSubzoneWhoSensor, binary_sensor.PadSpanSubzoneOccupied,
    device_tracker.PadSpanDeviceTracker, binary_sensor.PadSpanVacationMode, binary_sensor.PadSpanGuestHome,
    light.PadSpanTeamLight)}


def _chosen(on: bool | None) -> dict:
    """The switch as `on`, set by a press PadSpan recorded (settings_store.security_choice_recorded): the home's
    choice is on record, so with it on the entities are cut (ws_common.entities_hidden). None: never set."""
    return {} if on is None else {"enhanced_security": on,
                                  "enhanced_security_presses": [{"at": 1_798_000_000, "on": on, "by": "settings"}]}


def _store(on: bool | None) -> MagicMock:
    st = MagicMock()
    st.data = {"room_reason_attribute": True, **_chosen(on)}
    return st


def _hass(on: bool | None) -> MagicMock:
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: _store(on)}}
    return hass


@pytest.fixture(autouse=True)
def _the_rest_of_the_house(monkeypatch):
    """A guest tag lent now, a guest staying, a power team: so every attribute shows."""
    monkeypatch.setattr(guest_tags, "tracker_attributes", lambda hass, obj: {
        "guest_session": "s1", "guest_name": "Robin", "guest_since": "2026-12-20T18:00:00+00:00",
        "guest_until": None, "guest_off_limits": ["Office"], "guest_in_off_limits": False})
    guest_store = SimpleNamespace(active=lambda: [{"name": "Robin", "pid": "p1", "live": {"present": True, "room": "Den"}}],
                                  tags=lambda: {"p1": {"label": "Guest tag"}})
    monkeypatch.setattr(guest_tags, "store_if_loaded", lambda hass: guest_store)
    colour = SimpleNamespace(view=lambda: {"light": "light.lamp", "power": None, "phase": "ready", "own_colour": False})
    team = SimpleNamespace(cfg={"id": "t1", "power": "light.dimmer", "bulbs": ["light.b1", "light.b2"], "off": "power"},
                           phase="ready", missing=[], effect=None, waking=False, fading=False, brightness_follows=True,
                           _off_at=None, colour_only=[colour])
    monkeypatch.setattr(light, "manager", lambda hass: SimpleNamespace(teams={"t1": team}))


def _entity(name: str, hass: MagicMock):
    """The class's entity at its fullest, in the house `hass`."""
    cls = CLASSES[name]
    if name.startswith("PadSpanSubzone"):
        cls = type("Z", (cls,), {"_zone": {"name": "Bed", "room": "Bedroom", "floor_id": "upstairs"},
                                 "_people": ["Alex", "Sam"]})
    ent = cls.__new__(cls)
    coord = MagicMock()
    coord.hass = hass
    coord.data = {K: dict(OBJ)}
    coord.room_reason.return_value = dict(REASON)
    if name == "PadSpanOccupancySensor":
        coord.data = {"total_estimate": 2, "total_low": 1, "total_high": 3, "confidence": "high", "known": 1,
                      "unknown": 1, "people": [{"name": "Alex", "room": "Kitchen", "kind": "phone"}],
                      "rooms": [{"room": "Kitchen", "people": ["Alex"], "phones": 1, "occupancy": True, "motion": False}]}
    if name in ("PadSpanVacationMode", "PadSpanGuestHome", "PadSpanTeamLight"):
        ent.hass = hass
        ent.tid = "t1"
    else:
        ent.coordinator = coord
        ent._key = K
        ent._source = SRC
        ent._zid = "z1"
    return ent


def _leaves(name: str, attrs: dict) -> list[tuple[str, object]]:
    """(name, value) of what an entity wrote, each as its lists name it: an attribute they name by key is its keys,
    "x.y" (of a dict, or of each dict in a list), and "x.*.y" for each value's keys where they name it by "*"."""
    listed = EXPECTED[name][0] | EXPECTED[name][1]

    def walk(value: dict, prefix: str) -> list[tuple[str, object]]:
        star = any(n.startswith(prefix + "*.") or n == prefix + "*" for n in listed)
        out: list[tuple[str, object]] = []
        for k, v in value.items():
            here = prefix + ("*" if star else k)
            if not any(n.startswith(here + ".") for n in listed):
                out.append((here, v))
                continue
            for item in (v if isinstance(v, list) else [v]):
                if isinstance(item, dict):
                    out += walk(item, here + ".")
        return out
    return walk(attrs, "")


def _written(name: str, attrs: dict) -> set[str]:
    """The names an entity wrote, as its lists name them (_leaves)."""
    return {n for n, _v in _leaves(name, attrs)}


def _holds_dicts(value: object) -> bool:
    return isinstance(value, dict) or (isinstance(value, list) and any(isinstance(i, dict) for i in value))


def _attributes(name: str, on: bool | None) -> dict:
    return _entity(name, _hass(on)).extra_state_attributes


# ── every entity is decided on ──────────────────────────────────────────────

PKG = "custom_components.padspan_ha"


def _entity_classes() -> dict[str, type]:
    """Every entity class in the package, found at run time: each module imported, each class of its own that is a
    Home Assistant entity (the entity bases the platforms build on, as this suite's stand-ins give them;
    tests_ha/test_entity_attributes.py does the same with Home Assistant's own Entity)."""
    import custom_components.padspan_ha as pkg
    entity = tuple(b for b in (sensor.CoordinatorEntity, sensor.SensorEntity, device_tracker.TrackerEntity,
                               binary_sensor.BinarySensorEntity, light.LightEntity) if isinstance(b, type))
    found: dict[str, type] = {}
    for m in pkgutil.walk_packages(pkg.__path__, PKG + "."):
        mod = importlib.import_module(m.name)
        for c in vars(mod).values():
            if isinstance(c, type) and c.__module__ == mod.__name__ and issubclass(c, entity):
                found[c.__name__] = c
    return found


def test_every_entity_class_is_listed_here():
    """An entity class added anywhere in the package has to be decided on here."""
    assert set(_entity_classes()) == set(EXPECTED) == set(CLASSES)


def test_every_entity_class_writes_its_attributes_through_the_list():
    """Home Assistant writes state_attributes and capability_attributes too, and _attr_extra_state_attributes
    instead of the property: none of the package's may bypass @shown_to_everyone."""
    for name, cls in _entity_classes().items():
        assert getattr(cls.extra_state_attributes.fget, "shown_to_everyone", None) is not None, name
        for k in cls.__mro__:
            if k.__module__.startswith(PKG):
                assert not {"state_attributes", "capability_attributes", "_attr_extra_state_attributes"} & set(vars(k)), \
                    (name, k.__name__)
    root = ROOT / "custom_components" / "padspan_ha"
    assert not [p.name for p in root.rglob("*.py") if "_attr_extra_state_attributes" in p.read_text(encoding="utf-8")]


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_each_class_lets_through_exactly_its_list(name):
    fget = CLASSES[name].extra_state_attributes.fget
    assert getattr(fget, "shown_to_everyone", None) == frozenset(EXPECTED[name][0]), \
        "the class's @shown_to_everyone and this file's list must be the same"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_attribute_is_listed_as_shown_or_left_out(name):
    shown, left_out = EXPECTED[name]
    assert not shown & left_out
    leaves = _leaves(name, _attributes(name, False))
    written = {n for n, _v in leaves}
    undecided = written - shown - left_out
    assert not undecided, f"{name} writes {sorted(undecided)}: add each to its @shown_to_everyone or to the left out here"
    assert left_out <= written, f"{name} never writes {sorted(left_out - written)}"
    assert shown <= written, f"{name} never writes {sorted(shown - written)}"
    # Shown whole, an attribute holding dicts would let a key added to them later through: list it by its keys.
    whole = sorted(n for n, v in leaves if n in shown and _holds_dicts(v))
    assert not whole, f"{name} shows {whole} whole, holding dicts: list each key ('x.y', or 'x.*.y' for each value)"


# ── on, off, and the switch between ─────────────────────────────────────────

@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_with_it_on_only_the_list_passes(name):
    shown, left_out = EXPECTED[name]
    off, on = _attributes(name, False), _attributes(name, True)
    assert _written(name, on) <= shown and not _written(name, on) & left_out
    # What passes passes as it is; a class that leaves nothing out writes the same either way, its keys and all.
    assert all(on[k] == off[k] for k in on if not any(n.startswith(k + ".") for n in shown))
    assert on == off or left_out
    text = repr(on)
    assert not [r for r in RADIO if r in text], f"{name} still carries radio data with the switch on: {on}"


@pytest.mark.parametrize("name", sorted(EXPECTED))
@pytest.mark.parametrize("on", [False, None])
def test_with_it_off_every_attribute_is_as_before(name, on):
    ent = _entity(name, _hass(on))
    assert ent.extra_state_attributes == CLASSES[name].extra_state_attributes.fget.__wrapped__(ent)


def test_the_area_sensor_keeps_why_this_room_without_the_readings():
    reason = _attributes("PadSpanAreaSensor", True)["room_reason"]
    assert reason == {"votes_won": 3, "votes_needed": 3, "vote_window": 5, "gate_active": False,
                      "current_room_bias": True, "source": "rssi", "room_held": False}


@pytest.mark.parametrize("name", ["PadSpanAreaSensor", "PadSpanDistanceSensor", "PadSpanScannerDistanceSensor"])
def test_the_state_is_the_same_either_way(name):
    """A room, or a distance: automations on the state keep working."""
    assert _entity(name, _hass(True)).native_value == _entity(name, _hass(False)).native_value is not None


def test_a_distance_sensor_for_one_receiver_is_unavailable_while_it_is_on():
    """Its state is that receiver's reading turned into metres, so the signal can be worked back out of it (the
    owner, 2026-12-22): unavailable with the switch on, as before with it off. The room and the distance to the
    nearest receiver stay available; the press writes it at once (rewrite_all)."""
    assert _entity("PadSpanScannerDistanceSensor", _hass(True)).available is False
    for on in (False, None):
        assert _entity("PadSpanScannerDistanceSensor", _hass(on)).available is True
    for name in ("PadSpanAreaSensor", "PadSpanDistanceSensor", "PadSpanDeviceTracker"):
        assert _entity(name, _hass(True)).available is True, name
    hass = _hass(False)
    ent = _entity("PadSpanScannerDistanceSensor", hass)
    assert ent.available is True
    hass.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] = True
    assert ent.available is False


def test_the_tracker_s_state_is_the_same_either_way():
    assert _entity("PadSpanDeviceTracker", _hass(True)).state == _entity("PadSpanDeviceTracker", _hass(False)).state == "Kitchen"


def test_the_attributes_follow_the_switch_with_no_restart():
    hass = _hass(False)
    ent = _entity("PadSpanAreaSensor", hass)
    assert ent.extra_state_attributes["address"] == ADDR
    hass.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] = True
    assert "address" not in ent.extra_state_attributes and "rssi" not in ent.extra_state_attributes
    hass.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] = False
    assert ent.extra_state_attributes["address"] == ADDR and ent.extra_state_attributes["rssi"] == RSSI


def test_only_on_counts_as_on():
    """A switch that is not True (missing, False, a stray value) changes nothing."""
    hass = _hass(None)
    for value in (False, None, "yes", 1):
        hass.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] = value
        assert _entity("PadSpanAreaSensor", hass).extra_state_attributes["address"] == ADDR


def test_with_no_home_assistant_to_ask_it_is_cut():
    """The switch can't be read: taken as on, never as off."""
    @EA.shown_to_everyone("room")
    def attrs(self):
        return {"room": "Kitchen", "rssi": RSSI}
    assert attrs(SimpleNamespace()) == {"room": "Kitchen"}


def test_only_cuts_a_dict_and_each_dict_of_a_list_by_key():
    allowed = frozenset({"a", "b.x", "c.x"})
    attrs = {"a": [1], "b": {"x": 1, "y": 2}, "c": [{"x": 1, "y": 2}, "loose", {"y": 3}], "d": 4}
    assert EA.only(attrs, allowed) == {"a": [1], "b": {"x": 1}, "c": [{"x": 1}, {}]}
    assert attrs["b"] == {"x": 1, "y": 2}, "what the entity built is left as it was"


def test_only_cuts_each_value_of_a_dict_by_key_and_new_keys_stay_out():
    """"x.*.y": a dict by room, each room cut to the keys listed. A key added later passes nowhere until listed."""
    allowed = frozenset({"rooms.*.people", "rooms.*.phones", "people.name", "deep.a.b"})
    attrs = {"rooms": {"Kitchen": {"people": ["Alex"], "phones": 1, "rssi": -60}, "Hall": {"phones": 0}, "Den": 3},
             "people": [{"name": "Alex", "address": ADDR}], "deep": {"a": {"b": 1, "c": 2}, "z": 3}}
    assert EA.only(attrs, allowed) == {"rooms": {"Kitchen": {"people": ["Alex"], "phones": 1}, "Hall": {"phones": 0}},
                                       "people": [{"name": "Alex"}], "deep": {"a": {"b": 1}}}


# ── the owner's press: every entity at once ─────────────────────────────────

def test_rewrite_all_writes_every_padspan_entity(monkeypatch):
    written: list[str] = []

    def entity(name: str, fails: bool = False):
        def write():
            if fails:
                raise RuntimeError("removed meanwhile")
            written.append(name)
        return SimpleNamespace(async_write_ha_state=write)
    platforms = [SimpleNamespace(entities={"sensor.keys_area": entity("area"), "sensor.gone": entity("gone", True)}),
                 SimpleNamespace(entities={"device_tracker.keys": entity("tracker")})]
    asked = []
    monkeypatch.setattr(sys.modules["homeassistant.helpers.entity_platform"], "async_get_platforms",
                        lambda hass, domain: asked.append(domain) or platforms, raising=False)
    before = Q.COUNTS["entity_attributes:rewrite"]
    EA.rewrite_all(MagicMock())
    assert asked == [DOMAIN] and written == ["area", "tracker"]
    assert Q.COUNTS["entity_attributes:rewrite"] == before + 1


@pytest.mark.parametrize("start,message,rewrites", [
    (False, {"enhanced_security": True}, 1),
    (True, {"enhanced_security": False}, 1),
    (None, {"enhanced_security": True}, 1),
    (True, {"enhanced_security": True}, 0),       # pressed to what it already is
    (False, {"enhanced_security": False}, 0),
    (True, {"light_theme": True}, 0),             # another setting
])
def test_settings_set_writes_the_entities_when_the_switch_changes(monkeypatch, start, message, rewrites):
    from custom_components.padspan_ha import ws_settings as WS
    from tests.test_enhanced_security import _conn, _house

    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    h, conn = _house(None), _conn(True)
    h.data[DOMAIN][DATA_SETTINGS].data.update(_chosen(start))
    asyncio.run(WS.ws_settings_set(h, conn, {"id": 1, **message}))
    conn.send_error.assert_not_called()
    assert len(calls) == rewrites and all(c is h for c in calls)


def _restored(monkeypatch, tmp_path, live: dict, backup: dict) -> tuple:
    """`backup`'s settings restored through the real ws_store_backup_restore into a house whose settings are `live`:
    the house, and how often every entity was written again."""
    import homeassistant.helpers.storage as hs
    from custom_components.padspan_ha import ws_backup
    from custom_components.padspan_ha.const import SETTINGS_STORE_KEY
    from tests.test_backup_store_locks import _restore_msg
    from tests.test_house3d_store import _FakeStore, _house

    _FakeStore.saved, _FakeStore.events = {}, []
    monkeypatch.setattr(hs, "Store", _FakeStore)
    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    h = _house(tmp_path)
    h.data[DOMAIN][DATA_SETTINGS].data.update(live, room_reason_attribute=True)
    asyncio.run(ws_backup.ws_store_backup_restore(h, MagicMock(), _restore_msg(monkeypatch, {SETTINGS_STORE_KEY: backup})))
    assert all(c is h for c in calls)
    return h, len(calls)


@pytest.mark.parametrize("start,restored,rewrites", [(False, True, 1), (True, False, 1), (True, True, 0)])
def test_a_restore_that_changes_the_switch_writes_the_entities_at_once(monkeypatch, tmp_path, start, restored,
                                                                        rewrites):
    """As a press does: a distance sensor for one receiver is unavailable from that moment, not from its next poll.
    The backup's switch was set by a recorded press, so it is a choice on record."""
    h, n = _restored(monkeypatch, tmp_path, _chosen(start), _chosen(restored))
    assert h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security"] is restored
    assert n == rewrites


# A restore puts a choice on record only when the backup has one: a backup's "on" with nothing on record (every
# backup from a stable 0.38.274 to 0.38.360 first run) hides nothing (settings_store.security_record_kept).
OLD_BACKUP = {"enhanced_security": True, "onboarding": {"setup_ts": 1_796_126_400}}     # set up 2026-12-01 12:00 UTC


def test_a_house_that_turned_it_off_restoring_an_old_backup_keeps_it_off(monkeypatch, tmp_path):
    h, n = _restored(monkeypatch, tmp_path, {"enhanced_security": False, "enhanced_security_ask": "off",
                                             "enhanced_security_presses": [{"at": 1_798_000_000, "on": False,
                                                                            "by": "card"}]}, OLD_BACKUP)
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is False and data["enhanced_security_ask"] == "off"
    assert len(data["enhanced_security_presses"]) == 1 and n == 0
    for name in EXPECTED:
        assert _as_off(name, h), name


def test_a_house_with_nothing_on_record_restoring_an_old_backup_is_on_not_hidden_and_asked(monkeypatch, tmp_path):
    from custom_components.padspan_ha.ws_common import entities_hidden
    h, n = _restored(monkeypatch, tmp_path, {}, OLD_BACKUP)
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "due"
    assert not data.get("enhanced_security_presses") and n == 0 and entities_hidden(h) is False
    for name in EXPECTED:
        assert _as_off(name, h), name
    assert _entity("PadSpanScannerDistanceSensor", h).available is True


def test_a_house_that_kept_it_on_is_not_undone_by_an_old_backup_with_it_off(monkeypatch, tmp_path):
    """The mirror of the above: a backup's "off" with nothing on record never undoes this home's recorded choice."""
    kept = {"enhanced_security": True, "enhanced_security_ask": "kept",
            "enhanced_security_presses": [{"at": 1_798_000_000, "on": True, "by": "card"}]}
    h, n = _restored(monkeypatch, tmp_path, kept, {**OLD_BACKUP, "enhanced_security": False})
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "kept"
    assert data["enhanced_security_presses"] == kept["enhanced_security_presses"] and n == 0
    for name in EXPECTED:
        assert _cut(name, h), name
    assert _entity("PadSpanScannerDistanceSensor", h).available is False


def test_a_due_house_restoring_an_old_backup_with_it_off_goes_off_unanswered(monkeypatch, tmp_path):
    """Off, as the backup has it, but the one question stays unanswered: nobody pressed the card."""
    h, n = _restored(monkeypatch, tmp_path, {"enhanced_security": True, "enhanced_security_ask": "due"},
                     {**OLD_BACKUP, "enhanced_security": False})
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is False and data["enhanced_security_ask"] == "due" and n == 0
    assert data["enhanced_security_presses"][-1]["by"] == "restore"
    for name in EXPECTED:
        assert _as_off(name, h), name


def test_a_backup_that_kept_it_on_brings_that_choice_hidden_at_once(monkeypatch, tmp_path):
    h, n = _restored(monkeypatch, tmp_path, {}, {**OLD_BACKUP, "enhanced_security_ask": "kept",
                                                 "enhanced_security_presses": [{"at": 1_798_000_000, "on": True,
                                                                                "by": "card"}]})
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] != "due"
    assert data["enhanced_security_presses"][-1]["by"] == "restore" and n == 1
    for name in EXPECTED:
        assert _cut(name, h), name
    assert _entity("PadSpanScannerDistanceSensor", h).available is False


@pytest.mark.parametrize("start,rewrites", [(True, 1), (False, 0)])
def test_a_factory_reset_that_turns_the_switch_off_writes_the_entities_at_once(monkeypatch, start, rewrites):
    import homeassistant.helpers.storage as hs
    from custom_components.padspan_ha.ws_factory_reset import ws_factory_reset
    from tests.test_house3d_store import _FakeStore
    from tests.test_telemetry import _hass

    _FakeStore.saved, _FakeStore.events = {}, []
    monkeypatch.setattr(hs, "Store", _FakeStore)
    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    h = _hass()
    h.data[DOMAIN][DATA_SETTINGS].data.update(_chosen(start))
    asyncio.run(ws_factory_reset(h, MagicMock(), {"id": 1, "confirm": "FACTORY RESET"}))
    assert h.data[DOMAIN][DATA_SETTINGS].data.get("enhanced_security") is not True
    assert len(calls) == rewrites


def test_a_member_s_refused_press_writes_nothing(monkeypatch):
    from custom_components.padspan_ha import ws_settings as WS
    from tests.test_enhanced_security import _conn, _house

    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    asyncio.run(WS.ws_settings_set(_house(True), _conn(False), {"id": 1, "enhanced_security": False}))
    assert calls == []


# ── asked first: nothing hidden in the entities until the home's choice is on record (the owner, 2026-12-25) ──────
# PadSpan 0.38.270 to 0.38.367 turned the switch on at a first run and recorded nothing, and 0.38.360 (the stable
# before) hid nothing in the entities. A home with it on and no choice on record keeps every entity as with it off,
# and is asked once; "Keep it on" cuts them at once, "Turn it off" turns it off (ws_common.entities_hidden).

def _day(iso: str) -> float:
    import datetime as dt
    return dt.datetime.fromisoformat(iso).timestamp()


# What a stable house's 0.38.360 left on disk: a first run of 0.38.270-0.38.367 wrote the switch on and its setup_ts;
# a home set up before has it only if the owner pressed it (0.38.360 recorded no press).
STABLE_HOMES = {
    "set up Dec 1": {"enhanced_security": True, "onboarding": {"setup_ts": _day("2026-12-01T12:00:00+00:00")}},
    "set up Dec 23": {"enhanced_security": True, "onboarding": {"setup_ts": _day("2026-12-23T12:00:00+00:00")}},
    "set up Dec 25": {"enhanced_security": True, "onboarding": {"setup_ts": _day("2026-12-25T20:00:00+00:00")}},
    "set up before Nov 19, the owner turned it on": {"enhanced_security": True,
                                                      "onboarding": {"setup_ts": _day("2026-11-15T12:00:00+00:00")}},
}


def _loaded(stored: dict):
    """The house `stored` as this version's first start loads it (SettingsStore.async_load), ready for settings_set."""
    from tests.test_enhanced_security import _house as _ws_house
    from tests.test_enhanced_security import _load
    data, _saved = _load(False, dict(stored))
    h = _ws_house(None)
    h.data[DOMAIN][DATA_SETTINGS].data.clear()
    h.data[DOMAIN][DATA_SETTINGS].data.update(data, room_reason_attribute=True)
    return h


def _as_off(name: str, h) -> bool:
    ent = _entity(name, h)
    return ent.extra_state_attributes == CLASSES[name].extra_state_attributes.fget.__wrapped__(ent)


def _cut(name: str, h) -> bool:
    ent = _entity(name, h)
    full = CLASSES[name].extra_state_attributes.fget.__wrapped__(ent)
    return ent.extra_state_attributes == EA.only(full, frozenset(EXPECTED[name][0]))


@pytest.mark.parametrize("home", list(STABLE_HOMES))
def test_a_stable_house_hides_nothing_in_its_entities_and_is_asked(home):
    from custom_components.padspan_ha.ws_common import entities_hidden
    h = _loaded(STABLE_HOMES[home])
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "due"
    assert entities_hidden(h) is False
    for name in EXPECTED:
        assert _as_off(name, h), name
    assert _entity("PadSpanScannerDistanceSensor", h).available is True
    assert _entity("PadSpanAreaSensor", h).extra_state_attributes["rssi"] == RSSI


@pytest.mark.parametrize("home", list(STABLE_HOMES))
def test_keep_it_on_hides_them_at_once(monkeypatch, home):
    from tests.test_enhanced_security import _answer
    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    h = _loaded(STABLE_HOMES[home])
    scanner = _entity("PadSpanScannerDistanceSensor", h)
    assert scanner.available is True
    data, conn = _answer(h, True, enhanced_security_ask="kept")
    conn.send_error.assert_not_called()
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == "kept"
    assert calls == [h], "every entity written at once, no restart"
    assert scanner.available is False
    for name in EXPECTED:
        assert _cut(name, h), name


@pytest.mark.parametrize("home", list(STABLE_HOMES))
def test_turn_it_off_turns_it_off_and_hides_nothing(monkeypatch, home):
    from tests.test_enhanced_security import _answer
    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    h = _loaded(STABLE_HOMES[home])
    data, conn = _answer(h, True, enhanced_security_ask="off")
    conn.send_error.assert_not_called()
    assert data["enhanced_security"] is False and data["enhanced_security_ask"] == "off"
    assert calls == [], "nothing was hidden, so nothing to write again"
    for name in EXPECTED:
        assert _as_off(name, h), name
    assert _entity("PadSpanScannerDistanceSensor", h).available is True


def test_a_beta_house_that_kept_it_stays_hidden_and_is_not_asked():
    h = _loaded({"enhanced_security": True, "enhanced_security_ask": "kept",
                 "enhanced_security_presses": [{"at": 1_798_000_000, "on": True, "by": "card"}],
                 "onboarding": {"setup_ts": _day("2026-12-01T12:00:00+00:00")}})
    assert h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security_ask"] == "kept"
    for name in EXPECTED:
        assert _cut(name, h), name
    assert _entity("PadSpanScannerDistanceSensor", h).available is False


def test_a_house_that_pressed_it_on_since_presses_are_recorded_stays_hidden_and_is_not_asked():
    h = _loaded({"enhanced_security": True,
                 "enhanced_security_presses": [{"at": 1_798_000_000, "on": True, "by": "settings"}],
                 "onboarding": {"setup_ts": _day("2026-12-24T12:00:00+00:00")}})
    assert h.data[DOMAIN][DATA_SETTINGS].data["enhanced_security_ask"] == ""
    assert _entity("PadSpanScannerDistanceSensor", h).available is False
    assert "rssi" not in _entity("PadSpanAreaSensor", h).extra_state_attributes


@pytest.mark.parametrize("stored", [{"enhanced_security": False, "onboarding": {"setup_ts": _day("2026-12-01T12:00:00+00:00")}},
                                    {"onboarding": {"setup_ts": _day("2026-11-15T12:00:00+00:00")}}])
def test_a_house_with_it_off_is_left_as_it_is(stored):
    h = _loaded(stored)
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["enhanced_security"] is False and data["enhanced_security_ask"] == "" \
        and data["enhanced_security_presses"] == []
    for name in EXPECTED:
        assert _as_off(name, h), name


def test_turning_it_on_by_hand_from_now_on_hides_them_at_once(monkeypatch):
    from tests.test_enhanced_security import _answer
    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    h = _loaded({"enhanced_security": False})
    scanner = _entity("PadSpanScannerDistanceSensor", h)
    assert scanner.available is True
    data, _conn = _answer(h, True, enhanced_security=True)
    assert data["enhanced_security"] is True and data["enhanced_security_ask"] == ""
    assert calls == [h] and scanner.available is False
    # and off again by hand: available again at once, no restart
    data, _conn = _answer(h, True, enhanced_security=False)
    assert calls == [h, h] and scanner.available is True
    assert _as_off("PadSpanAreaSensor", h)


# ── the words ───────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]


def test_the_card_says_what_the_entities_carry_and_what_stays_in_home_assistant():
    src = (ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "settings.js").read_text(encoding="utf-8")
    card = src[src.index("// ── Enhanced security"):src.index("// ── Help improve PadSpan")]
    assert "What PadSpan sends everyone else: for each screen, only the details it may show them, such as where people " \
           "and things are" in card
    assert "The entities PadSpan makes in Home Assistant, for everyone, automations too: their attributes leave out" in card
    assert "Their state stays: the room, or the distance to the nearest receiver. A distance sensor for one receiver " \
           "shows unavailable" in card
    # What it leaves as it is, said plainly: the ids (an iBeacon's id and an address as before, never a phone's IRK:
    # the owner's choice of 2026-12-23, phones' keys only), the device list, the receivers' sensors, a follow with no
    # name, the history kept, and MQTT and the tags, whose ids show the device's key in Home Assistant's Tags list.
    for words in ("What everyone signed in to Home Assistant still sees:",
                  "Entity unique IDs and device identifiers: an iBeacon's ID or a Bluetooth address as before, which the "
                  "device broadcasts openly, but never a phone's private key (its IRK), as a phone added by its private "
                  "key goes by its PadSpan ID",
                  "The device list, which keeps each device's Bluetooth address and PadSpan ID",
                  "A distance sensor for one receiver, named after that receiver, often by its address",
                  "A device followed with no name of its own, labelled with its address",
                  "stays there until it is purged (10 days unless set otherwise)",
                  "MQTT Publishing and Room-change tag events, both off by default, are outside it too",
                  "Home Assistant's Tags list shows each Room-change tag under the device's key, a phone's private key "
                  "(IRK) too"):
        assert words in card, words


# Which ids hold what, in each place that says it (the owner's choices of 2026-12-23): only a phone's private key
# leaves the ids, an iBeacon's and an address stay as they were, and the Room-change tags still show the key.
_IDS_WORDS = {
    "changelog.d/enhanced-security-entities.md": (
        "Only phones' private keys move: an iBeacon's UUID and a Bluetooth address stay in the IDs as they were",
        "Home Assistant's Tags list shows each tag under the device's key, a phone's private key (IRK) too",
        "For a phone added by its private key, it makes a second set of entities",
        "the second device holds the phone's PadSpan ID with `__2` after it"),
    "docs/manual/03-install-update-uninstall.md": (
        "Only phones' private keys move: an iBeacon's UUID and a Bluetooth address stay in the IDs as they were",
        "For a phone added by its private key it makes a second set of entities",
        "the second device holds the phone's PadSpan ID with `__2` after it"),
    "docs/manual/de/03-install-update-uninstall.md": (
        "Nur die privaten Schlüssel von Handys ändern sich: Die UUID eines iBeacons und eine Bluetooth-Adresse "
        "bleiben in den IDs, wie sie waren",
        "Für ein Handy, das über seinen privaten Schlüssel hinzugefügt wurde, legt sie einen zweiten Satz Entitäten an",
        "das zweite Gerät trägt die PadSpan-ID des Handys mit `__2` dahinter"),
    "docs/manual/21-users-and-security.md": (
        "An iBeacon's UUID and a Bluetooth address stay in them as they were",
        "Home Assistant's Tags list shows that key to everyone signed in, a phone's private key (IRK) too"),
    "docs/manual/de/21-users-and-security.md": (
        "Die UUID eines iBeacons und eine Bluetooth-Adresse bleiben darin, wie sie waren",
        "zeigt die Tags-Liste von Home Assistant diesen Schlüssel allen, die angemeldet sind, auch den privaten "
        "Schlüssel (IRK) eines Handys"),
    "docs/NONADMIN_DATA_AUDIT.md": ("Home Assistant keeps each renamed entity's old unique_id in its entity registry file "
                                    "as `previous_unique_id`",),
    "SECURITY.md": ("Entity unique IDs and device identifiers never hold a phone's private key (IRK)",
                    "a start whose device list cannot be loaded keeps an older version's IDs, IRK and all",
                    "which Home Assistant's Tags list shows to every signed-in user, a phone's IRK too"),
    "docs/GETTING_STARTED.md": ("never hold a phone's private key (IRK",
                                "which Home Assistant's Tags list shows to everyone signed in, a phone's IRK too"),
}


@pytest.mark.parametrize("name", list(_IDS_WORDS))
def test_each_doc_says_only_a_phone_s_key_leaves_the_ids_and_the_tags_still_show_keys(name):
    path = ROOT / name
    if name.startswith("changelog.d/") and not path.exists():
        pytest.skip("the note is gathered into CHANGELOG.md by the release")
    text = " ".join(path.read_text(encoding="utf-8").split())
    for words in _IDS_WORDS[name]:
        assert words in text, (name, words)


# The Entity Type Library's cards (manage.js), by the class each describes.
LIBRARY = {"device_tracker.{label}": "PadSpanDeviceTracker", "sensor.{label}_area": "PadSpanAreaSensor",
           "sensor.{label}_distance": "PadSpanDistanceSensor", "sensor.{label}_distance_{scanner}": "PadSpanScannerDistanceSensor"}


def test_the_entity_type_library_marks_what_the_switch_leaves_out():
    """Every attribute a card lists is marked (its third item, true) exactly when its class leaves it out."""
    src = (ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "manage.js").read_text(encoding="utf-8")
    lib = src[src.index("function _haEntityLibrary("):src.index("function _entityCard(")]
    seen = set()
    for card in lib.split("_entityCard(el, {")[1:]:
        cid = re.search(r'id: "([^"]+)"', card).group(1)
        shown, left_out = EXPECTED[LIBRARY[cid]]
        rows = re.findall(r'\["(\w+)", t\("(?:[^"\\]|\\.)*"\)(, true)?\]', card[:card.index("examples:")])
        assert rows, cid
        for attr, mark in rows:
            assert attr in shown | left_out, (cid, attr, "an attribute the class doesn't write")
            assert bool(mark) == (attr in left_out), (cid, attr, "marked" if mark else "not marked")
        seen.add(cid)
    assert seen == set(LIBRARY)


@pytest.mark.parametrize("name", ["SECURITY.md", "docs/GETTING_STARTED.md", "docs/manual/21-users-and-security.md",
                                  "docs/manual/de/21-users-and-security.md", "docs/NONADMIN_DATA_AUDIT.md"])
def test_no_doc_says_the_entities_are_outside_the_switch(name):
    p = ROOT / name
    if not p.exists():
        pytest.skip("not in this build")
    text = " ".join(p.read_text(encoding="utf-8").split())
    for old in ("still show to every signed-in user", "their attributes still show to everyone",
                "so everyone signed in still sees those", "die sieht weiterhin jeder, der angemeldet ist",
                "so this change leaves them; it is a decision for the owner"):
        assert old not in text, (name, old)
