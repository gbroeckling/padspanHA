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

import ast
import asyncio
import enum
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
}
REASON = {"votes_won": 3, "votes_needed": 3, "vote_window": 5, "gate_active": False, "current_room_bias": True,
          "source": "rssi", "positioning": "outside_by_coverage:best=-62,recent=-70,floor=-90,area=none"}
# What must never show with the switch on: the addresses, the PadSpan ID, the iBeacon id, the receiver, the signal.
RADIO = (ADDR, ADDR2, PSID, UUID, SRC, "-61.5", "-70.25", "-59", "best=")

# class -> (what passes with the switch on, what it leaves out). "x.y": key y of attribute x.
EXPECTED: dict[str, tuple[set[str], set[str]]] = {
    "PadSpanAreaSensor": (
        {"kind", "age_s", "home", "last_room", "room_confidence", "rssi_margin_confidence", "room_unsure",
         "num_addresses", "room_reason.votes_won", "room_reason.votes_needed", "room_reason.vote_window",
         "room_reason.gate_active", "room_reason.current_room_bias", "room_reason.source", "room_reason.room_held"},
        {"address", "padspan_id", "rssi", "sources", "ibeacon_uuid", "ibeacon_major", "ibeacon_minor",
         "all_addresses", "room_reason.positioning", "room_reason.top_room_scores"},
    ),
    "PadSpanDistanceSensor": ({"age_s", "room"}, {"rssi", "tx_power"}),
    "PadSpanScannerDistanceSensor": ({"age_s", "room"}, {"scanner", "rssi"}),
    "PadSpanOccupancySensor": ({"minimum", "maximum", "confidence", "known", "unknown", "people", "rooms"}, set()),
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
    "PadSpanGuestHome": ({"guests"}, set()),
    "PadSpanTeamLight": (
        {"padspan_power_team", "team_id", "power", "bulbs", "phase", "missing", "follows_the_day", "turns_off",
         "waking", "fading", "brightness_follows", "going_off", "colour_only"},
        set(),
    ),
}
CLASSES = {c.__name__: c for c in (
    sensor.PadSpanAreaSensor, sensor.PadSpanDistanceSensor, sensor.PadSpanScannerDistanceSensor,
    sensor.PadSpanOccupancySensor, sensor.PadSpanSubzoneWhoSensor, binary_sensor.PadSpanSubzoneOccupied,
    device_tracker.PadSpanDeviceTracker, binary_sensor.PadSpanVacationMode, binary_sensor.PadSpanGuestHome,
    light.PadSpanTeamLight)}


def _store(on: bool | None) -> MagicMock:
    st = MagicMock()
    st.data = {"room_reason_attribute": True, **({"enhanced_security": on} if on is not None else {})}
    return st


def _hass(on: bool | None) -> MagicMock:
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: _store(on)}}
    return hass


@pytest.fixture(autouse=True)
def _the_rest_of_the_house(monkeypatch):
    """A guest tag lent now, a guest staying, a power team: so every attribute shows."""
    monkeypatch.setattr(guest_tags, "tracker_attributes", lambda hass, obj: {
        "guest_session": "s1", "guest_name": "Jennie", "guest_since": "2026-12-20T18:00:00+00:00",
        "guest_until": None, "guest_off_limits": ["Office"], "guest_in_off_limits": False})
    guest_store = SimpleNamespace(active=lambda: [{"name": "Jennie", "pid": "p1", "live": {"present": True, "room": "Den"}}],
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


def _written(name: str, attrs: dict) -> set[str]:
    """The names an entity wrote, with "x.y" for each key of an attribute its lists name by key."""
    listed = EXPECTED[name][0] | EXPECTED[name][1]
    out: set[str] = set()
    for k, v in attrs.items():
        if not any(n.startswith(k + ".") for n in listed):
            out.add(k)
        else:
            items = v if isinstance(v, list) else [v]
            out |= {f"{k}.{ik}" for item in items if isinstance(item, dict) for ik in item}
    return out


def _attributes(name: str, on: bool | None) -> dict:
    return _entity(name, _hass(on)).extra_state_attributes


# ── every entity is decided on ──────────────────────────────────────────────

def test_every_entity_class_is_listed_here():
    """Read from the source: an entity class added to a platform has to be decided on here."""
    root = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
    seen = set()
    for f in ("sensor.py", "binary_sensor.py", "device_tracker.py", "light.py"):
        for node in ast.walk(ast.parse((root / f).read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef) and any("Entity" in ast.unparse(b) for b in node.bases):
                seen.add(node.name)
    assert seen == set(EXPECTED) == set(CLASSES)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_each_class_lets_through_exactly_its_list(name):
    fget = CLASSES[name].extra_state_attributes.fget
    assert getattr(fget, "shown_to_everyone", None) == frozenset(EXPECTED[name][0]), \
        "the class's @shown_to_everyone and this file's list must be the same"


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_every_attribute_is_listed_as_shown_or_left_out(name):
    shown, left_out = EXPECTED[name]
    assert not shown & left_out
    written = _written(name, _attributes(name, False))
    undecided = written - shown - left_out
    assert not undecided, f"{name} writes {sorted(undecided)}: add each to its @shown_to_everyone or to the left out here"
    assert left_out <= written, f"{name} never writes {sorted(left_out - written)}"
    assert {n for n in shown if "." not in n} <= written, "a name on the list the entity never writes"


# ── on, off, and the switch between ─────────────────────────────────────────

@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_with_it_on_only_the_list_passes(name):
    shown, left_out = EXPECTED[name]
    off, on = _attributes(name, False), _attributes(name, True)
    assert _written(name, on) <= shown and not _written(name, on) & left_out
    # What passes passes as it is.
    assert all(on[k] == off[k] for k in on if not any(n.startswith(k + ".") for n in shown))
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
    h, conn = _house(start), _conn(True)
    asyncio.run(WS.ws_settings_set(h, conn, {"id": 1, **message}))
    conn.send_error.assert_not_called()
    assert len(calls) == rewrites and all(c is h for c in calls)


def test_a_member_s_refused_press_writes_nothing(monkeypatch):
    from custom_components.padspan_ha import ws_settings as WS
    from tests.test_enhanced_security import _conn, _house

    calls = []
    monkeypatch.setattr(EA, "rewrite_all", lambda hass: calls.append(hass))
    asyncio.run(WS.ws_settings_set(_house(True), _conn(False), {"id": 1, "enhanced_security": False}))
    assert calls == []


# ── the words ───────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]


def test_the_card_says_what_the_entities_carry_and_what_stays_in_home_assistant():
    src = (ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "settings.js").read_text(encoding="utf-8")
    card = src[src.index("// ── Enhanced security"):src.index("// ── Help improve PadSpan")]
    assert "in PadSpan's screens everyone else sees where people and things are" in card
    assert "The entities PadSpan makes in Home Assistant, for everyone, automations too: their attributes leave out" in card
    assert "Their state stays: the room, or a distance." in card
    assert "Home Assistant's own device list still holds a device's Bluetooth address and PadSpan ID" in card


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
