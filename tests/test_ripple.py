# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Ripple's Zigbee motion as room evidence (ripple.py, issue #108).

Ripple (ripple_presence) makes three motion sensors (its binary_sensor.py and
entity.py): a room's (RoomOccupancy, on a service device "Ripple - <room>"
whose identifiers hold (ripple_presence, room_<id>)), a switch's (SwitchMotion,
on the receiving Zigbee device, with detected_by and last_line_on) and, on
firmware 5.0.5+, a line's (LineMotion, on the receiving switch's device too,
with sender and sender_ieee). They are told apart by the entity registry's
platform, the device's identifiers and those attributes, never by entity id or
device class (all three are motion). Only the room speaks for its area; a
switch's or a line's motion may be someone in the sender's room, so it is kept
out, and a room is motion even when Home Assistant has been told it is
occupancy.

Ripple support is part of an add-on (ripple.RIPPLE_ADDON) and off by default
(ripple_enabled): without the add-on, switched off or without Ripple, a house
reads exactly as before, Ripple's sensors being motion like any other.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import energy as E
from custom_components.padspan_ha import lights_follow as L
from custom_components.padspan_ha import ripple as R
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_occupancy
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
from tests.test_occupancy_people import _estimate, _hass, _state, _the_house

KITCHEN_SWITCH = "0x00124b0029a1b2c3"     # a TLSR8258 wall switch in the kitchen (sender)
LIVING_SWITCH = "0x00124b0029d4e5f6"      # one in the living room (receiver)

# Ripple's real shapes: the state attributes its entities write. The entity ids are the owner's own names, nothing
# Ripple-shaped, and all three are motion: neither may decide what a sensor is.
RIPPLE_ROOM = _state("binary_sensor.kitchen_presence", "on", device_class="motion",
                     friendly_name="Ripple - Kitchen Motion", switches=["Kitchen switch"],
                     motion_from=["Kitchen switch"], detected_by=["Kitchen switch → Living room switch"],
                     trigger_mode="any", threshold=1, active_lines=1, total_lines=2)
RIPPLE_SWITCH = _state("binary_sensor.living_room_wall", "on", device_class="motion",
                       friendly_name="Living room switch Motion", detected_by=["Kitchen switch"],
                       last_line_on="Kitchen switch")
RIPPLE_LINE = _state("binary_sensor.living_room_wall_2", "on", device_class="motion",
                     friendly_name="Living room switch Motion from Kitchen switch", sender="Kitchen switch",
                     sender_ieee=KITCHEN_SWITCH)
RIPPLE_STATES = [RIPPLE_ROOM, RIPPLE_SWITCH, RIPPLE_LINE]
AREAS = {RIPPLE_ROOM.entity_id: "Kitchen", RIPPLE_SWITCH.entity_id: "Living Room", RIPPLE_LINE.entity_id: "Living Room"}
RIPPLE_SENSORS = [(s, AREAS[s.entity_id]) for s in RIPPLE_STATES]

# The devices HA keeps: Ripple's service device for the kitchen room, and the living-room switch as ZHA made it.
DEVICES = {
    "dev_ripple_kitchen": ("kitchen", {(R.DOMAIN, "room_r1")}),
    "dev_living_switch": ("living_room", {("zha", "00:12:4b:00:29:d4:e5:f6")}),
}


def _entry(state, device_id, platform=R.DOMAIN, unique_id="u"):
    return SimpleNamespace(entity_id=state.entity_id, platform=platform, unique_id=unique_id, device_id=device_id,
                           area_id=None, disabled_by=None, device_class=None,
                           original_device_class=state.attributes.get("device_class"))


def _ripple_entries():
    return [_entry(RIPPLE_ROOM, "dev_ripple_kitchen"), _entry(RIPPLE_SWITCH, "dev_living_switch"),
            _entry(RIPPLE_LINE, "dev_living_switch")]


class _Reg:
    """Area, device and entity registries: Ripple's kitchen room device and the living-room switch."""

    def __init__(self, entries, devices=DEVICES):
        self.areas = {"kitchen": "Kitchen", "living_room": "Living Room"}
        self.devices = dict(devices)
        self.entities = {e.entity_id: e for e in entries}

    def install(self, monkeypatch):
        from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
        reg = self
        area_reg = SimpleNamespace(
            async_list_areas=lambda: [SimpleNamespace(id=k, name=v) for k, v in reg.areas.items()],
            async_get_area=lambda aid: SimpleNamespace(id=aid, name=reg.areas[aid]) if aid in reg.areas else None)
        dev_reg = SimpleNamespace(async_get=lambda did: SimpleNamespace(
            id=did, area_id=reg.devices[did][0], identifiers=reg.devices[did][1]) if did in reg.devices else None)
        ent_reg = SimpleNamespace(async_get=lambda eid: reg.entities.get(eid), entities=reg.entities)
        monkeypatch.setattr(ar, "async_get", lambda hass: area_reg)
        monkeypatch.setattr(dr, "async_get", lambda hass: dev_reg)
        monkeypatch.setattr(er, "async_get", lambda hass: ent_reg)
        monkeypatch.setattr(er, "async_entries_for_area", lambda r, aid: [
            e for e in reg.entities.values() if e.area_id == aid])
        monkeypatch.setattr(dr, "async_entries_for_area", lambda r, aid: [
            SimpleNamespace(id=d) for d, (a, _i) in reg.devices.items() if a == aid])
        monkeypatch.setattr(er, "async_entries_for_device", lambda r, did: [
            e for e in reg.entities.values() if e.device_id == did])
        return self


# An add-on key carrying Ripple's add-on, and Ripple switched on: what a house that bought it and turned it on has.
def _addon_key(*names):
    return {"forensics_license_key": "PSPAN-TEST-0000-0000-0002", "license_tier": "free",
            "forensics_license_expires": "2099-12-31 00:00:00", "license_addons": list(names)}


ON = {**_addon_key(R.RIPPLE_ADDON), R.SETTING: True}


def _reg_hass(states, settings=ON, components=("zha", R.DOMAIN)):
    by_id = {s.entity_id: s for s in states}
    return SimpleNamespace(
        config=SimpleNamespace(components=set(components)),
        data={DOMAIN: {DATA_SETTINGS: SimpleNamespace(data=dict(settings))}},
        states=SimpleNamespace(get=by_id.get, async_all=lambda domain=None: [
            s for s in states if domain is None or s.entity_id.startswith(domain + ".")]))


def _occ_hass(monkeypatch, sensors=RIPPLE_SENSORS, settings=ON, entries=None):
    """The occupancy estimate's house with Ripple loaded and its registry entries."""
    h = _hass(monkeypatch, sensors=sensors, settings=settings)
    h.config.components = {"zha", R.DOMAIN}
    _Reg(_ripple_entries() if entries is None else entries).install(monkeypatch)
    return h


# ── the shapes ──────────────────────────────────────────────────────────────

def test_ripples_three_shapes_by_device_and_attributes_and_nothing_else():
    room_dev = SimpleNamespace(identifiers={(R.DOMAIN, "room_r1")})
    zha_dev = SimpleNamespace(identifiers={("zha", "00:12:4b:00:29:d4:e5:f6")})
    dev_mode = SimpleNamespace(identifiers={(R.DOMAIN, LIVING_SWITCH)})     # Ripple's own device for a switch
    ripple = SimpleNamespace(platform=R.DOMAIN)
    assert R.kind_of(ripple, room_dev, RIPPLE_ROOM.attributes) == R.ROOM
    assert R.kind_of(ripple, zha_dev, RIPPLE_SWITCH.attributes) == R.DEVICE
    assert R.kind_of(ripple, dev_mode, RIPPLE_SWITCH.attributes) == R.DEVICE
    assert R.kind_of(ripple, zha_dev, RIPPLE_LINE.attributes) == R.LINE
    # A switch or line Ripple has no reading for yet writes no attributes: still kept out, never a room.
    assert R.kind_of(ripple, zha_dev, {}) == R.DEVICE
    assert R.kind_of(ripple, None, None) == R.DEVICE
    # Any other integration's sensor, whatever its device or attributes say, is not Ripple's.
    assert R.kind_of(SimpleNamespace(platform="zha"), room_dev, RIPPLE_ROOM.attributes) is None
    assert R.kind_of(SimpleNamespace(platform="mqtt"), zha_dev, RIPPLE_LINE.attributes) is None
    assert R.kind_of(None, room_dev, {}) is None


def test_kinds_reads_the_registry_never_the_entity_id(monkeypatch):
    _Reg(_ripple_entries()).install(monkeypatch)
    h = _reg_hass(RIPPLE_STATES)
    assert R.kinds(h) == {RIPPLE_ROOM.entity_id: R.ROOM, RIPPLE_SWITCH.entity_id: R.DEVICE,
                          RIPPLE_LINE.entity_id: R.LINE}
    # A Ripple-looking entity id on another integration's entry is not Ripple's.
    fake = _state("binary_sensor.ripple_presence_room_r9_occupancy", "on", device_class="motion")
    _Reg(_ripple_entries() + [_entry(fake, "dev_living_switch", platform="zha")]).install(monkeypatch)
    assert fake.entity_id not in R.kinds(_reg_hass(RIPPLE_STATES + [fake]))


# ── the gate: the add-on, the switch, Ripple loaded ─────────────────────────

@pytest.mark.parametrize("settings, read", [
    ({}, False),                                                          # a free house
    ({R.SETTING: True}, False),                                           # switched on, no add-on
    (_addon_key(R.RIPPLE_ADDON), False),                                  # the add-on, still off (off by default)
    ({**_addon_key("audio", "energy"), R.SETTING: True}, False),          # other add-ons only
    (ON, True),
    ({"forensics_license_key": "PSPAN-TEST-0000-0000-0003", "license_tier": "pro",
      "forensics_license_expires": "2099-12-31 00:00:00", R.SETTING: True}, True),     # Pro includes every add-on
])
def test_ripple_is_read_only_with_its_add_on_and_switched_on(monkeypatch, settings, read):
    _Reg(_ripple_entries()).install(monkeypatch)
    h = _reg_hass(RIPPLE_STATES, settings=settings)
    assert R.active(h) is read
    assert bool(R.kinds(h)) is read
    assert R.kinds(_reg_hass(RIPPLE_STATES, settings=settings, components=("zha",))) == {}   # Ripple not loaded


def test_the_add_on_is_one_constant(monkeypatch):
    """The owner's pick of add-on is RIPPLE_ADDON alone: moved, the gate moves with it."""
    _Reg(_ripple_entries()).install(monkeypatch)
    assert R.RIPPLE_ADDON == "insights"
    monkeypatch.setattr(R, "RIPPLE_ADDON", "audio")
    assert R.active(_reg_hass(RIPPLE_STATES, settings={**_addon_key("audio"), R.SETTING: True})) is True
    assert R.active(_reg_hass(RIPPLE_STATES, settings=ON)) is False
    assert R.panel_state(_reg_hass(RIPPLE_STATES)) == {"addon": "audio", "active": False}
    assert R.panel_state(_reg_hass(RIPPLE_STATES, components=("zha",))) is None


def test_the_switch_is_off_by_default_and_admin_only_in_settings():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    from custom_components.padspan_ha import ws_settings as WS
    assert DEFAULT_SETTINGS[R.SETTING] is False
    assert R.SETTING not in WS._EVERYONE_KEYS


# ── the occupancy estimate ──────────────────────────────────────────────────

def test_a_line_and_a_switch_are_not_motion_in_the_receivers_room(monkeypatch):
    """Someone in the kitchen: Ripple's kitchen room, the living-room switch and its line from the kitchen switch all
    turn on. Only the kitchen has motion; the living room, where the receiver hangs, has none."""
    res = _estimate(_occ_hass(monkeypatch))
    assert res["evidence"]["motion_rooms"] == ["Kitchen"]
    assert [r["room"] for r in res["rooms"]] == ["Kitchen"]
    assert [(p["room"], p["via"]) for p in res["people"]] == [("Kitchen", "motion")]


@pytest.mark.parametrize("settings", [{}, _addon_key(R.RIPPLE_ADDON), {R.SETTING: True}])
def test_without_the_add_on_or_switched_off_ripple_is_plain_motion(monkeypatch, settings):
    """Exactly as before: each of Ripple's sensors is motion in the area it sits in."""
    res = _estimate(_occ_hass(monkeypatch, settings=settings))
    assert res["evidence"]["motion_rooms"] == ["Kitchen", "Living Room"]
    monkeypatch.setattr(ws_occupancy, "_ripple_kinds", lambda hass: {})
    assert _estimate(_occ_hass(monkeypatch, settings=settings)) == res


def test_a_ripple_room_is_motion_even_when_ha_calls_it_occupancy(monkeypatch):
    """Ripple measures motion, not someone sitting still: a room re-classed as occupancy in HA is still motion
    (it does not raise the floor of people the way an occupancy sensor does)."""
    room = _state(RIPPLE_ROOM.entity_id, "on", device_class="occupancy", friendly_name="Ripple - Kitchen Motion")
    ev = _estimate(_occ_hass(monkeypatch, sensors=[(room, "Kitchen")], entries=[_entry(room, "dev_ripple_kitchen")]))["evidence"]
    assert ev["occupancy_rooms"] == [] and ev["motion_rooms"] == ["Kitchen"]


def test_a_ble_only_house_reads_as_before_and_never_asks_the_registry(monkeypatch):
    """Without Ripple loaded nothing is looked up, and the estimate is what it was without this code."""
    from homeassistant.helpers import entity_registry as er
    asked: list[int] = []
    monkeypatch.setattr(er, "async_get", lambda hass: asked.append(1))
    now = _estimate(_the_house(monkeypatch, settings=ON))
    assert asked == []
    monkeypatch.setattr(ws_occupancy, "_ripple_kinds", lambda hass: {})
    assert _estimate(_the_house(monkeypatch, settings=ON)) == now
    assert now["evidence"]["occupancy_rooms"] == ["Living Room", "Bedroom"]


def test_a_zigbee_sensor_that_is_not_ripples_still_counts(monkeypatch):
    """Ripple beside an ordinary ZHA motion sensor on the same living-room device: that one is still the room's."""
    zha = _state("binary_sensor.living_room_pir", "on", device_class="motion")
    entries = _ripple_entries() + [_entry(zha, "dev_living_switch", platform="zha")]
    h = _occ_hass(monkeypatch, sensors=RIPPLE_SENSORS + [(zha, "Living Room")], entries=entries)
    assert _estimate(h)["evidence"]["motion_rooms"] == ["Kitchen", "Living Room"]
    assert R.kinds(h).get(zha.entity_id) is None


# ── HA's registries, for the coordinator, Lights follow people and Energy ───

def test_sensor_fusion_and_learning_take_no_ground_truth_from_a_line(monkeypatch):
    """The coordinator's corroboration (positioning_sensor_fusion, adaptive learning): the living room's only motion
    is the switch and its line from the kitchen, so the living room has no motion sensor of its own; the kitchen has."""
    _Reg(_ripple_entries()).install(monkeypatch)
    me = SimpleNamespace(hass=_reg_hass(RIPPLE_STATES))
    assert PresenceCoordinator._room_corroborated(me, "Living Room") is None
    assert PresenceCoordinator._room_corroborated(me, "Kitchen") is True
    me = SimpleNamespace(hass=_reg_hass(RIPPLE_STATES, settings={}))          # no add-on: as before
    assert PresenceCoordinator._room_corroborated(me, "Living Room") is True


def test_lights_follow_never_starts_a_room_with_a_line_and_names_ripples_sensors(monkeypatch):
    _Reg(_ripple_entries()).install(monkeypatch)
    h = _reg_hass(RIPPLE_STATES)
    _lights, sensors = L._area_entities(h)
    assert sensors == {"Kitchen": [RIPPLE_ROOM.entity_id]}
    assert L.status(h)["ripple"] == R.kinds(h) != {}
    # Without the add-on: every sensor suggested by its area, as before, and no labels.
    h = _reg_hass(RIPPLE_STATES, settings={})
    assert L._area_entities(h)[1] == {"Kitchen": [RIPPLE_ROOM.entity_id],
                                      "Living Room": sorted([RIPPLE_SWITCH.entity_id, RIPPLE_LINE.entity_id])}
    assert L.status(h)["ripple"] == {}


def test_energy_reads_the_kitchen_not_the_receivers_room(monkeypatch):
    _Reg(_ripple_entries()).install(monkeypatch)
    got = E._room_sensors(_reg_hass(RIPPLE_STATES), ["Kitchen", "Living Room"])
    assert set(got) == {E._key("Kitchen")} and len(got[E._key("Kitchen")]) == 1
    got = E._room_sensors(_reg_hass(RIPPLE_STATES, settings={}), ["Kitchen", "Living Room"])
    assert set(got) == {E._key("Kitchen"), E._key("Living Room")}


# ── the settings payload and the Settings card ──────────────────────────────

def test_the_settings_payload_names_the_add_on_only_in_a_house_with_ripple():
    from custom_components.padspan_ha.ws_common import _get_settings
    h = _reg_hass([], settings={})
    h.data[DOMAIN][DATA_SETTINGS].store = None
    assert _get_settings(h)["ripple"] == {"addon": R.RIPPLE_ADDON, "active": False}
    h.config.components = {"zha"}
    assert "ripple" not in _get_settings(h)


# ── the opt-in report ───────────────────────────────────────────────────────

def test_the_report_counts_rooms_switches_and_lines_and_nothing_else(monkeypatch):
    """Counted from any house with Ripple, read or not (the add-on's demand); numbers only."""
    unmapped = _state("binary_sensor.den", "off", device_class="motion")
    devices = {**DEVICES, "dev_ripple_den": (None, {(R.DOMAIN, "room_r2")})}
    _Reg(_ripple_entries() + [_entry(unmapped, "dev_ripple_den")], devices).install(monkeypatch)
    for settings in (ON, {}):
        h = _reg_hass(RIPPLE_STATES + [unmapped], settings=settings)
        rep = R.report(h, lambda eid: ws_occupancy._entity_area_name(h, eid))
        base = {k: v for k, v in rep.items() if not k.startswith("links_")}
        assert base == {"rooms": 2, "rooms_used": 1, "rooms_unused": 1, "devices": 1, "lines": 1}
        # The link overlay's counts only while Ripple is read (here its registry has no device list: nothing drawn).
        assert set(rep) - set(base) == ({f"links_{k}" for k in R.LINK_KEYS} if settings is ON else set())
    T.assert_shareable({"install_id": "", "env": {"ripple": rep}})
    with pytest.raises(ValueError):
        T.assert_shareable({"install_id": "", "env": {"ripple": {"rooms": "Kitchen"}}})
    with pytest.raises(ValueError):
        T.assert_shareable({"install_id": "", "env": {"ripple": {"sender": 1}}})
    assert R.report(_reg_hass([], components=("zha",)), lambda eid: None) is None


def test_the_report_carries_env_ripple_only_from_a_house_with_ripple(monkeypatch):
    from tests.test_telemetry import _hass as _tel_hass
    h = _tel_hass()
    assert "ripple" not in T.build_payload(h)["env"]
    monkeypatch.setattr(R, "_scan", lambda hass: {RIPPLE_ROOM.entity_id: R.ROOM, RIPPLE_LINE.entity_id: R.LINE})
    monkeypatch.setattr(ws_occupancy, "_entity_area_name", lambda hass, eid: "Kitchen")
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["env"]["ripple"] == {"rooms": 1, "rooms_used": 1, "rooms_unused": 0, "devices": 0, "lines": 1}


# ── the panel (views/lights_follow.js sensorLabel, views/settings.js _rippleCard) ──

_NODE = shutil.which("node")
_VIEWS = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"


@pytest.mark.skipif(_NODE is None, reason="node not installed")
def test_the_picker_says_which_sensor_is_ripples():
    script = (
        "import { pathToFileURL } from 'node:url';"
        f"const m = await import(pathToFileURL({json.dumps(str(_VIEWS / 'lights_follow.js'))}).href);"
        "const rp = { 'binary_sensor.a': 'room', 'binary_sensor.b': 'device', 'binary_sensor.c': 'line' };"
        "process.stdout.write(JSON.stringify(['a', 'b', 'c', 'd'].map(x => m.sensorLabel('binary_sensor.' + x, x, rp))"
        ".concat([m.sensorLabel('binary_sensor.a', 'a', undefined)])));"
    )
    out = subprocess.run([_NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60,
                         encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["a · Ripple room", "b · Ripple device", "c · Ripple link", "d", "a"]


def test_the_settings_card_is_shown_only_with_ripple_and_saves_its_switch():
    src = (_VIEWS / "settings.js").read_text(encoding="utf-8")
    assert ('if (settings.ripple && settings.ripple.addon) put("integrations", _rippleCard(ctx, el, settings));'
            in src)
    card = src[src.index("export function _rippleCard"):]
    card = card[:card.index("\n}\n") if "\n}\n" in card else card.index("\r\n}\r\n")]
    assert "const allowed = addonAllowed(settings, addon);" in card and "toggle.disabled = !allowed;" in card
    assert "settingsSet({ ripple_enabled: toggle.checked })" in card
    assert "proOrAddon(addon)" in card and '"insights"' not in card      # the add-on comes from the server only


# ── the link overlay (#108: "The link overlay and Spatial Context are still to come") ──────────────────────────────

KITCHEN_ZHA, LIVING_ZHA = "00:12:4b:00:29:a1:b2:c3", "00:12:4b:00:29:d4:e5:f6"
DEN_ZHA, UPPER_ZHA = "00:12:4b:00:29:00:00:01", "00:12:4b:00:29:00:00:02"
ROOMS_M = {
    "Kitchen": {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [4, 0], [4, 4], [0, 4]]},
    "Hall": {"type": "poly", "floor_id": "main", "points_m": [[4.1, 0], [6, 0], [6, 4], [4.1, 4]]},
    "Living Room": {"type": "poly", "floor_id": "main", "points_m": [[6.1, 0], [10, 0], [10, 4], [6.1, 4]]},
    "Bedroom": {"type": "poly", "floor_id": "upper", "points_m": [[0, 0], [4, 0], [4, 4], [0, 4]]},
}


def _dev(did, idents=(), area=None, name=None, conns=()):
    return SimpleNamespace(id=did, identifiers=set(idents), connections=set(conns), area_id=area, name=name or did,
                           name_by_user=None, disabled_by=None, via_device_id="coordinator")


def _line_uid(rx, tx):
    return f"{R.DOMAIN}_{rx}_line_{tx}"


LINK_DEVICES = [
    _dev("kitchen_zha", {("zha", KITCHEN_ZHA)}, "kitchen", "Kitchen switch (ZHA)"),
    _dev("kitchen_z2m", {("mqtt", "zigbee2mqtt_0x00124b0029a1b2c3")}, "kitchen", "Kitchen switch"),
    _dev("living_zha", {("zha", LIVING_ZHA)}, "living_room", "Living room switch"),
    _dev("den_zha", {("zha", DEN_ZHA)}, None, "Den switch"),
    _dev("upper_zha", {("zha", UPPER_ZHA)}, None, "Bedroom switch"),
]
LINK_ENTITIES = {"kitchen_z2m": ["light.kitchen_switch"], "kitchen_zha": ["light.kitchen_switch_zha"],
                 "living_zha": ["light.living_switch"], "den_zha": ["light.den"], "upper_zha": ["light.bedroom"]}
PLACED = {"light.kitchen_switch": {"x_m": 1.0, "y_m": 2.0, "floor_id": "main"},
          "light.bedroom": {"x_m": 2.0, "y_m": 2.0, "floor_id": "upper"}}
AREA_NAMES = {"kitchen": "Kitchen", "living_room": "living room"}


def _lines():
    return [
        # On the living-room switch: motion from the kitchen switch; and the other way round, on the kitchen switch.
        ("binary_sensor.living_from_kitchen", LIVING_ZHA.replace(":", ""), "living_zha", KITCHEN_ZHA.replace(":", ""), "Kitchen switch"),
        ("binary_sensor.kitchen_from_living", KITCHEN_ZHA.replace(":", ""), "kitchen_zha", LIVING_ZHA.replace(":", ""), "Living room switch"),
        ("binary_sensor.living_from_den", LIVING_ZHA.replace(":", ""), "living_zha", DEN_ZHA.replace(":", ""), "Den switch"),
        ("binary_sensor.kitchen_from_bedroom", KITCHEN_ZHA.replace(":", ""), "kitchen_zha", UPPER_ZHA.replace(":", ""), "Bedroom switch"),
    ]


def test_a_line_is_known_by_the_unique_id_ripple_gives_it_even_unavailable():
    """Unavailable, a line writes no attributes; its unique id (ripple_presence_<receiver>_line_<sender>) still says it."""
    e = SimpleNamespace(platform=R.DOMAIN, unique_id=_line_uid(LIVING_ZHA, KITCHEN_ZHA))
    assert R.line_ends(e) == (LIVING_ZHA.replace(":", ""), KITCHEN_ZHA.replace(":", ""))
    assert R.kind_of(e, SimpleNamespace(identifiers={("zha", LIVING_ZHA)}), {}) == R.LINE
    # A switch's own motion (key "motion"), another integration's entity with that shape, nonsense: none is a line.
    assert R.line_ends(SimpleNamespace(platform=R.DOMAIN, unique_id=f"{R.DOMAIN}_{LIVING_ZHA}_motion")) is None
    assert R.line_ends(SimpleNamespace(platform="zha", unique_id=_line_uid(LIVING_ZHA, KITCHEN_ZHA))) is None
    assert R.line_ends(SimpleNamespace(platform=R.DOMAIN, unique_id=_line_uid("kitchen", "den"))) is None
    assert R.kind_of(SimpleNamespace(platform=R.DOMAIN, unique_id=f"{R.DOMAIN}_{LIVING_ZHA}_motion"), None, {}) == R.DEVICE


def test_the_overlay_draws_each_pair_once_with_the_rooms_it_crosses():
    got = R.link_map(_lines(), LINK_DEVICES, LINK_ENTITIES, PLACED, ROOMS_M, AREA_NAMES)
    by = {tuple(sorted((lk["a"]["name"], lk["b"]["name"]))): lk for lk in got["links"]}
    assert len(got["links"]) == 3
    # Both ways between the kitchen and the living room: one pair, both lines on it. The kitchen switch is the
    # Zigbee2MQTT copy (zigbee_twins keeps it), placed on the map; the living-room switch is in no place, so it stands at
    # its area's room's centre (the area's name matched as rooms are), only near.
    lk = by[("Kitchen switch", "Living room switch")]
    assert lk["entities"] == ["binary_sensor.kitchen_from_living", "binary_sensor.living_from_kitchen"]
    assert lk["drawn"] is True and lk["floor_id"] == "main" and lk["why"] is None
    ends = {e["name"]: e for e in (lk["a"], lk["b"])}
    assert ends["Kitchen switch"]["how"] == "placed" and (ends["Kitchen switch"]["x_m"], ends["Kitchen switch"]["room"]) == (1.0, "Kitchen")
    assert ends["Living room switch"]["how"] == "room" and ends["Living room switch"]["room"] == "Living Room"
    # The rooms the line crosses, in order from a to b: never just the receiver's.
    rooms = lk["rooms"] if lk["a"]["name"] == "Kitchen switch" else lk["rooms"][::-1]
    assert rooms == ["Kitchen", "Hall", "Living Room"]
    # The den's switch is on no map (no place, no area): listed, not drawn. The bedroom's is upstairs: not drawn.
    assert by[("Den switch", "Living room switch")]["why"] == "unplaced"
    assert by[("Bedroom switch", "Kitchen switch")]["why"] == "floors"
    assert got["counts"] == {"pairs": 3, "drawn": 1, "near": 1, "unplaced": 1, "floors": 1}


def test_an_end_placed_by_any_copy_of_its_device_and_nothing_placed_means_nothing_drawn():
    got = R.link_map(_lines()[:1], LINK_DEVICES, LINK_ENTITIES, {}, ROOMS_M, AREA_NAMES)
    lk = got["links"][0]
    assert {lk["a"]["how"], lk["b"]["how"]} == {"room"} and lk["drawn"] is True     # both at their rooms' centres
    assert R.link_map(_lines()[:1], LINK_DEVICES, LINK_ENTITIES, {}, {}, AREA_NAMES)["counts"]["unplaced"] == 1
    assert R.link_map([], LINK_DEVICES, LINK_ENTITIES, PLACED, ROOMS_M, AREA_NAMES) == {
        "links": [], "counts": {"pairs": 0, "drawn": 0, "near": 0, "unplaced": 0, "floors": 0}}


def test_the_rooms_along_a_line_are_the_rooms_live_positions_name():
    from custom_components.padspan_ha import room_graph as rg
    rooms = {**ROOMS_M, "Pantry": {"type": "poly", "floor_id": "main", "points_m": [[1, 1], [2, 1], [2, 3], [1, 3]]}}
    h = rg.House(rooms, None, None, True)
    assert rg.along(h, "main", [0.5, 2], [9, 2], 0.1) == ["Kitchen", "Pantry", "Kitchen", "Hall", "Living Room"]
    assert rg.along(rg.House(rooms, None, None, False), "main", [0.5, 2], [9, 2], 0.1) == ["Kitchen", "Hall", "Living Room"]
    assert rg.along(h, "upper", [0.5, 2], [9, 2], 0.1) == ["Bedroom"]
    assert rg.along(h, "main", None, [9, 2], 0.1) == [] and rg.along(h, "main", [0, 0], [1, 1], 0) == []


def test_the_overlay_is_nothing_while_ripple_is_not_read(monkeypatch):
    _Reg(_ripple_entries()).install(monkeypatch)
    empty = {"links": [], "counts": dict.fromkeys(R.LINK_KEYS, 0)}
    for settings in ({}, {R.SETTING: True}, _addon_key(R.RIPPLE_ADDON)):
        assert R.links(_reg_hass(RIPPLE_STATES, settings=settings)) == empty
    assert R.links(_reg_hass(RIPPLE_STATES, components=("zha",))) == empty


def test_the_overlay_reads_home_assistant_while_ripple_is_read(monkeypatch):
    line = _state("binary_sensor.living_room_wall_2", "unavailable", device_class="motion")
    entries = [_entry(RIPPLE_ROOM, "dev_ripple_kitchen"), _entry(RIPPLE_SWITCH, "dev_living_switch"),
               _entry(line, "dev_living_switch", unique_id=_line_uid(LIVING_ZHA, KITCHEN_ZHA))]
    devices = {**DEVICES, "dev_kitchen_switch": ("kitchen", {("zha", KITCHEN_ZHA)})}
    reg = _Reg(entries, devices).install(monkeypatch)
    from homeassistant.helpers import device_registry as dr
    dev_reg = dr.async_get(None)
    dev_reg.devices = {d: SimpleNamespace(id=d, area_id=a, identifiers=i, connections=set(), name=d, name_by_user=None,
                                          disabled_by=None, via_device_id="c") for d, (a, i) in reg.devices.items()}
    h = _reg_hass([RIPPLE_ROOM, RIPPLE_SWITCH, line])
    got = R.links(h)
    assert got["counts"] == {"pairs": 1, "drawn": 0, "near": 0, "unplaced": 1, "floors": 0}    # no map in this house
    assert got["links"][0]["entities"] == [line.entity_id]
    rep = R.report(h, lambda eid: None)
    assert rep["lines"] == 1 and rep["links_pairs"] == 1 and rep["links_unplaced"] == 1 and R.report_ok(rep)
    assert "links_pairs" not in R.report(_reg_hass([RIPPLE_ROOM, RIPPLE_SWITCH, line], settings={}), lambda eid: None)


def test_the_overlay_command_is_registered_for_anyone_and_the_atlas_switch_is_off_by_default():
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    from custom_components.padspan_ha import ws_settings as WS
    assert R.ws_ripple_links in R.WS_COMMANDS and not getattr(R.ws_ripple_links, "_ws_require_admin", False)
    src = (Path(R.__file__).parent / "websocket.py").read_text(encoding="utf-8")
    assert "from .ripple import WS_COMMANDS as _ripple_commands" in src
    assert DEFAULT_SETTINGS[R.ATLAS_SETTING] is False and R.ATLAS_SETTING not in WS._EVERYONE_KEYS
    assert T._FEATURE_ON_ONLY[R.ATLAS_SETTING] == "ripple_links"


@pytest.mark.skipif(_NODE is None, reason="node not installed")
def test_the_atlas_draws_each_link_in_its_state_now():
    """views/ripple_links.js: a line bright while one of its lines senses motion, faint while none does, grey and dotted
    while none reads, dashed where an end stands only at its room's centre; a dot at each end, filled where placed."""
    script = (
        "import { pathToFileURL } from 'node:url';"
        f"const m = await import(pathToFileURL({json.dumps(str(_VIEWS / 'ripple_links.js'))}).href);"
        "const a = {how: 'placed', x_m: 1, y_m: 2}, b = {how: 'room', x_m: 8, y_m: 2};"
        "const data = {links: [{drawn: true, floor_id: 'main', entities: ['binary_sensor.l1', 'binary_sensor.l2'], a, b},"
        "  {drawn: true, floor_id: 'main', entities: ['binary_sensor.l3'], a, b: {...b, how: 'placed'}},"
        "  {drawn: false, why: 'unplaced', entities: ['binary_sensor.l4'], a, b: {how: 'none'}}]};"
        "const st = {'binary_sensor.l1': {state: 'off'}, 'binary_sensor.l2': {state: 'on'}, 'binary_sensor.l3': {state: 'unavailable'}};"
        "const u = m.underlayOf(data, st);"
        "process.stdout.write(JSON.stringify({lines: u.filter(x => !x.closed).map(x => [x.floor_id, x.pts, x.color, x.dash || '']),"
        " dots: u.filter(x => x.closed).map(x => [x.fill, x.pts.length]),"
        " states: [m.lineState(['x'], {x: {state: 'off'}}), m.lineState([], {}), m.lineState(['x', 'y'], {y: {state: 'on'}})],"
        " why: [m.whyNone(null), m.whyNone(data), m.whyNone({links: []}).length > 0, m.whyNone({links: [data.links[2]]}).length > 0]}));"
    )
    out = subprocess.run([_NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60,
                         encoding="utf-8")
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["lines"] == [["main", [[1, 2], [8, 2]], "#fbbf24", "7,5"],      # one line on: bright; an end near: dashed
                            ["main", [[1, 2], [8, 2]], "#94a3b8", "2,5"]]      # none reads: grey, dotted
    assert got["dots"] == [[0.9, 10], [0, 10], [0.9, 10], [0.9, 10]]           # the end only near is a ring
    assert got["states"] == ["off", "gone", "on"]
    assert got["why"] == ["", "", True, True]


def test_the_overlay_is_offered_only_where_ripple_is_read_and_drawn_only_when_ticked():
    www = _VIEWS.parent
    panel = (www / "lights_panel.js").read_text(encoding="utf-8")
    assert "_rippleHouse(){ return !!RIPPLE && this.state._rippleRead === true; }" in panel
    assert 'if (s.ripple_enabled !== undefined) this.state._rippleRead = !!(s.ripple && s.ripple.active === true);' in panel
    assert '...(this._rippleHouse() ? ["ripple_links"] : []),' in panel
    assert "ripple: this._rippleHouse() ? this._ripple() : null," in panel and "rippleOn: this.state._rippleAtlas === true," in panel
    lm = (_VIEWS / "lights_map.js").read_text(encoding="utf-8")
    assert 'const rippleOn = () => !!host.ripple && (DISPLAY ? flatShow("ripple_links") === true : host.rippleOn === true);' in lm
    assert "...(rippleOn() ? host.ripple.underlay() : [])]" in lm
    show = (_VIEWS / "live_aboard_show.js").read_text(encoding="utf-8")
    assert '{ key: "ripple_links", group: "motion",' in show and 'link: "place", flat: true, dflt: false }' in show
    assert 'g.rows = g.rows.filter(r => r.key !== "ripple_links");' in (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    st = (_VIEWS / "settings.js").read_text(encoding="utf-8")
    assert 'if (settings.ripple.active === true) kids.push(_rippleLinksList(ctx, el));' in st
    assert 'if (settings.ripple && settings.ripple.active === true) {\n    roomPartRow("atlas_ripple_enabled",' in st
    assert '"padspan_ha/ripple_links"' in st and "ripple_links" in (www / "panel.js").read_text(encoding="utf-8")


def test_the_overlay_carries_no_zigbee_address():
    """It goes to anyone as it is (Enhanced security's reads that carry none): names, places and rooms, never an address,
    even for a sender Home Assistant has no device for, which Ripple names by its address."""
    import re
    lines = _lines() + [("binary_sensor.living_from_stranger", LIVING_ZHA.replace(":", ""), "living_zha", "00124b0029ffffff",
                         "0x00124b0029ffffff")]
    got = R.link_map(lines, LINK_DEVICES, LINK_ENTITIES, PLACED, ROOMS_M, AREA_NAMES)
    text = json.dumps(got)
    assert not re.search(r"(?i)(?:[0-9a-f]{2}:){7}[0-9a-f]{2}|0x[0-9a-f]{16}|[0-9a-f]{16}", text), text
    assert "Unnamed device" in {lk["b"]["name"] for lk in got["links"]} | {lk["a"]["name"] for lk in got["links"]}
