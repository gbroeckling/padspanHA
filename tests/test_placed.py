# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""How a device's spot was found, said honestly (views/placed.js, presence_coordinator._placed).

Until 2026-12-14 every screen said "Calibrated 94%" whatever had placed the device: mostly the receivers' own solve's
confidence, which read 94 to 100 % for a parked car drawn on the wrong floor. A percentage now shows only for a match with
the owner's calibration points, and a disagreement about the floor is said first.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import presence_coordinator as pc
from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator as Coordinator

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _placed(knn, spatial, used, floors=("main", "upper"), lead=None):
    c = object.__new__(Coordinator)
    c._floor_house, c._floor_lead = (None, {}) if lead is None else (object(), {"k": lead})
    c._floor_unsure = {}
    c.hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: SimpleNamespace(point_floors=lambda: frozenset(floors))}})
    c._knn_position, c._spatial_position = ({"k": knn} if knn else {}), ({"k": spatial} if spatial else {})
    return c._placed("k", knn if used == "knn" else spatial)


def test_the_server_says_what_placed_it_and_when_the_two_disagree_on_the_floor():
    knn, up, down = {"floor_id": "main", "confidence": 0.5}, {"floor_id": "upper"}, {"floor_id": "main"}
    assert _placed(knn, None, "knn") == {"placed_by": "points"}
    assert _placed(None, up, "spatial") == {"placed_by": "receivers"}
    assert _placed(knn, down, "spatial") == {"placed_by": "receivers"}
    assert _placed(knn, up, "spatial") == {"placed_by": "receivers", "floor_split": True, "points_split": True}
    assert _placed(knn, up, "knn") == {"placed_by": "points", "floor_split": True, "points_split": True}
    # A match worth little says nothing about the floor, and neither does one where the solve's floor has no points:
    # every match is then on another floor.
    assert "floor_split" not in _placed({"floor_id": "main", "confidence": 0.2}, up, "spatial")
    assert "floor_split" not in _placed(knn, up, "spatial", floors=("main",))


def test_where_the_points_have_had_their_say_in_the_floor_only_a_close_call_is_unsure():
    """positioning_floor_choice in use (floor_choice.py): 6 dB is the lead a floor change needs, odds of three to one."""
    knn, up = {"floor_id": "main", "confidence": 0.5}, {"floor_id": "upper"}
    assert "floor_split" not in _placed(knn, up, "spatial", lead=9.0)
    assert _placed(knn, up, "spatial", lead=2.0)["floor_split"] is True
    assert _placed(knn, up, "spatial", lead=-1.0)["floor_split"] is True         # held on the floor it was on
    assert "floor_split" not in _placed({"floor_id": "upper", "confidence": 0.5}, up, "spatial", lead=2.0)


def _blind_coord(pos, used="map", heard=None):
    """A coordinator whose signal map measured the Entry and never the office over it, and the Garage and never the
    workshop under it nor the loft over it (signal_locator.unmeasured). heard: this poll's loudest two of each floor's
    receivers (_floor_heard); None: fewer than three heard it. Polled every 5 s (presence_poll_interval_s's default)."""
    c = object.__new__(Coordinator)
    c.update_interval = timedelta(seconds=5)
    c._floor_house, c._floor_lead, c._floor_unsure, c._floor_unsure_flips = None, {}, {}, 0
    c._suspend_permanent, c._suspend_until = False, 0.0
    c._known_objs = {"k": {"key": "k", "identified": True}}
    c._floor_heard = {} if heard is None else {"k": heard}
    c._floor_rooms = {"main": {"Entry", "Kitchen", "Garage"}, "upper": {"Office", "Loft"}, "basement": {"Workshop"}}
    c.hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: SimpleNamespace(point_floors=lambda: frozenset({"main"}))}})
    c._knn_position, c._spatial_position = {}, ({"k": pos} if used == "receivers" else {})
    blind = {"Entry": [{"floor_id": "upper", "room": "Office"}],
             "Garage": [{"floor_id": "basement", "room": "Workshop"}, {"floor_id": "upper", "room": "Loft"}]}
    c.signal = SimpleNamespace(map=object(), now={"k": pos} if used == "map" else {}, unmeasured=lambda r: blind.get(r, []))
    return c


def _blind(pos, room, used="map", heard=None, linked=None):
    """_placed after two polls the hold's time apart (_FLOOR_UNSURE_ON_S), the same each time."""
    c = _blind_coord(pos, used, heard)
    c._placed("k", pos, room, 1000.0, linked)
    return c._placed("k", pos, room, 1000.0 + pc._FLOOR_UNSURE_ON_S, linked)


def test_a_room_the_map_measured_under_rooms_it_never_did_is_floor_unsure_where_that_floor_hears_it_as_well():
    """The owner's pick, 2026-12-22: a phone upstairs read as one in the room under it, the only floor a robovac had
    measured, and the map named that room as if it were sure. Floor unsure, with the room it may be in as well, where
    the receivers of that floor hear it as well as the room's own floor's or better, by the loudest two of each: an
    unmeasured floor alone is no sign of anything (in the owner's house it marked 74 % of every placed minute, as the
    basement lies under the whole main floor; this, 0.95 % before the hold, and 15 of the 16 minutes the owner's phone
    was upstairs)."""
    spot, alt = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, [{"floor_id": "upper", "room": "Office"}]
    up = {"main": -80.0, "upper": -71.5}
    assert _blind(spot, "Entry", heard=up) == {"placed_by": "map", "floor_split": True, "floor_or": alt}
    assert _blind(spot, "Entry", "receivers", heard=up) == {"placed_by": "receivers", "floor_split": True, "floor_or": alt}
    assert _blind(spot, "Entry", heard={"main": -80.0, "upper": -80.0})["floor_or"] == alt, "as well: a tie"
    assert _blind(spot, "Entry", heard={"main": -80.0, "upper": -80.5}) == {"placed_by": "map"}, \
        "fainter upstairs: a floor's loss, as from a device on this floor"
    assert _blind(spot, "Entry", heard={"main": -80.0, "basement": -60.0}) == {"placed_by": "map"}, "nobody upstairs heard it"
    assert _blind(spot, "Entry", heard={"upper": -95.0}) == {"placed_by": "map"}, \
        "its own floor's receivers did not hear it: nothing to say it is as well heard there"
    assert _blind(spot, "Entry") == {"placed_by": "map"}, "fewer than three receivers this poll: nothing to go by"
    assert _blind(spot, "Kitchen", heard=up) == {"placed_by": "map"}, "nothing unmeasured over or under it"
    assert _blind(spot, None, heard=up) == {"placed_by": "map"}, "a pinned beacon is where the owner put it"
    assert _blind(spot, "Garage", heard={"main": -75.0, "upper": -74.0, "basement": -90.0})["floor_or"] == \
        [{"floor_id": "upper", "room": "Loft"}], "each floor by its own receivers"
    assert _blind(spot, "Garage", heard={"main": -75.0, "upper": -74.0, "basement": -70.0})["floor_or"] == \
        [{"floor_id": "basement", "room": "Workshop"}, {"floor_id": "upper", "room": "Loft"}]


def test_the_report_counts_the_points_and_the_receivers_disagreeing_with_or_without_the_rooms_it_may_be_in():
    """health.placed_by.floor_split (telemetry._positioning_now) counts the points and the solve on different floors,
    as before the signal map's Floor unsure: in the owner's upstairs office, where the map did not place the phone,
    both are said at once, and the count once left it out. Floor unsure where the map never measured alone is not
    counted there (floor_unsure:unmeasured counts it)."""
    from custom_components.padspan_ha import telemetry as T
    spot, up = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, {"main": -80.0, "upper": -71.5}

    def counted(knn):
        c = _blind_coord(spot, "receivers", up)
        c._knn_position = {"k": knn}
        c._placed("k", spot, "Entry", 1000.0)
        got = c._placed("k", spot, "Entry", 1000.0 + pc._FLOOR_UNSURE_ON_S)
        assert got["floor_or"] == [{"floor_id": "upper", "room": "Office"}]
        return T._positioning_now(SimpleNamespace(data={"k": {**spot, **got}}, is_identified_object=lambda _k: True))
    assert counted({"floor_id": "upper", "confidence": 0.5})["floor_split"] == 1, "both"
    assert counted({"floor_id": "main", "confidence": 0.5})["floor_split"] == 0, "the rooms it may be in alone"


def test_never_while_it_cannot_be_said():
    """Without a map (only then is the map's own answer silent), and with the databases suspended (signal_locator.rest:
    the map's answer is silent then too), nothing, and what was held is let go."""
    spot, up = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, {"main": -80.0, "upper": -71.5}
    for off in ("no map", "suspended"):
        c = _blind_coord(spot, heard=up)
        c._placed("k", spot, "Entry", 1000.0)
        assert c._placed("k", spot, "Entry", 1000.0 + pc._FLOOR_UNSURE_ON_S)["floor_or"]
        if off == "no map":
            c.signal.map = None
        else:
            c._suspend_permanent = True
        assert c._placed("k", spot, "Entry", 1060.0) == {"placed_by": "map"}, off
        assert c._floor_unsure == {}, off


def test_a_robovac_s_beacon_on_the_floor_its_link_names_is_never_floor_unsure():
    """A robovac's link names the floor it cleans (robot_fleet.beacon_floors, _linked_floors): what its receivers hear
    says nothing more of that. The owner's robovac was marked 106 of its 10,296 minutes in the week, every one wrong."""
    spot, up = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, {"main": -80.0, "upper": -71.5}
    assert _blind(spot, "Entry", heard=up, linked="main") == {"placed_by": "map"}
    assert _blind(spot, "Entry", heard=up, linked="upper")["floor_or"] == [{"floor_id": "upper", "room": "Office"}], \
        "shown on another floor than its link's: as any device"


def test_the_floor_a_robovac_s_link_names_is_read_for_its_beacon_however_it_is_kept():
    """Its tag found as positions find it (device_heights.find): an iBeacon's key names no address, its address is
    among all_addresses. Only a link that is on and names a floor."""
    from custom_components.padspan_ha import vacuum_import as vi

    def robot(tag, link):
        vs = SimpleNamespace(data={"walker": {"tag": tag}, "link": link})
        vs.link_on = lambda: vi.VacuumStore.link_on(vs)
        return vs
    c = object.__new__(Coordinator)
    on = {"enabled": True, "map_id": "m1", "floor_id": "main"}
    objects = [{"key": "ibeacon:0a1b:1:2", "kind": "ibeacon", "all_addresses": ["C0:FF:EE:00:00:21"]},
               {"key": "ble:AA:BB:CC:DD:EE:FF", "kind": "ble", "address": "AA:BB:CC:DD:EE:FF"}]
    for vs, want in ((robot("c0:ff:ee:00:00:21", on), {"ibeacon:0a1b:1:2": "main"}),
                     (robot("aa:bb:cc:dd:ee:ff", {**on, "floor_id": "upper"}), {"ble:AA:BB:CC:DD:EE:FF": "upper"}),
                     (robot("C0:FF:EE:00:00:21", {**on, "enabled": False}), {}),
                     (robot("C0:FF:EE:00:00:21", {**on, "floor_id": ""}), {}),
                     (robot("C0:FF:EE:00:00:99", on), {}), (robot("", on), {})):
        c.hass = SimpleNamespace(data={DOMAIN: {vi.DATA_VACUUM: vs}})
        assert c._linked_floors(objects) == want
    c.hass = SimpleNamespace(data={DOMAIN: {}})
    assert c._linked_floors(objects) == {}, "no robovac"


def test_it_comes_after_the_other_floor_has_been_heard_as_well_for_a_while_and_goes_a_minute_after():
    """Shown at once and gone at once, on the owner's week it came or went 478 times, 199 of the 251 times it showed for
    a minute only. Held: on after _ON_S of it poll after poll, in one room, and off at the first poll without it _OFF_S
    or more after the last one with it; each change counted for the house's own devices."""
    on_s, off_s = pc._FLOOR_UNSURE_ON_S, pc._FLOOR_UNSURE_OFF_S
    spot, tie, no = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, {"main": -80.0, "upper": -71.5}, {"main": -70.0, "upper": -80.0}
    c = _blind_coord(spot)

    def poll(t, heard, room="Entry"):
        c._floor_heard = {"k": heard}
        return bool(c._placed("k", spot, room, t).get("floor_or"))
    t0 = 1000.0
    assert [poll(t0 + s, tie) for s in range(0, int(on_s), 10)] == [False] * len(range(0, int(on_s), 10))
    assert poll(t0 + on_s, tie) and c._floor_unsure_flips == 1
    last = t0 + on_s
    assert all(poll(last + s, no) for s in range(10, int(off_s), 10)), "held through polls without it"
    assert not poll(last + off_s, no) and c._floor_unsure_flips == 2
    # Broken before _ON_S: from the start.
    t1 = last + 600.0
    for s in (0, 10, 20):
        poll(t1 + s, tie)
    poll(t1 + 30, no)
    assert not any(poll(t1 + 40 + s, tie) for s in range(0, int(on_s), 10))
    assert poll(t1 + 40 + on_s, tie)
    # Shown in another room: from the start there.
    assert not poll(t1 + 100, {"main": -75.0, "upper": -74.0, "basement": -90.0}, "Garage")
    assert c._floor_unsure["k"]["room"] == "Garage"
    flips = c._floor_unsure_flips
    # A stranger's device: shown the same, never counted.
    c._known_objs["k"] = {"key": "k"}
    for s in range(0, int(on_s) + 10, 10):
        poll(t1 + 200 + s, tie)
    assert c._floor_unsure["k"]["shown"] and c._floor_unsure_flips == flips


@pytest.mark.parametrize("poll_s", [5.0, 30.0, 60.0])
def test_it_holds_the_same_at_every_poll_interval(poll_s):
    """The owner can poll every 1 to 60 s (presence_poll_interval_s, 5 by default). Judged by seconds alone, a poll a
    minute came _OFF_S after the last one with it every time, so it never showed, and polls 30 to 59 s apart lost it at
    one poll without it and showed it again a poll or two later. Gone is said only at a poll without it; a poll with it
    starts over only where nothing placed the device for longer than _OFF_S and a poll."""
    on_s, off_s = pc._FLOOR_UNSURE_ON_S, pc._FLOOR_UNSURE_OFF_S
    spot, tie, no = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, {"main": -80.0, "upper": -71.5}, {"main": -70.0, "upper": -80.0}
    first, ends = math.ceil(on_s / poll_s), math.ceil(off_s / poll_s)       # polls into it / without it

    def run(steps, late=0.0):
        """steps: (polls since the one before, heard): what each poll shows, every poll `late` s late."""
        c = _blind_coord(spot)
        c.update_interval = timedelta(seconds=poll_s)
        t, out = 1000.0, []
        for n, heard in steps:
            t += n * (poll_s + late)
            c._floor_heard = {"k": heard}
            out.append(bool(c._placed("k", spot, "Entry", t).get("floor_or")))
        return out, c._floor_unsure_flips
    for late in (0.0, 0.05):
        assert run([(1, tie)] * (first + 3), late) == ([False] * first + [True] * 3, 1), \
            ("shown at the first poll _ON_S into it", late)
    shown, flips = run([(1, tie)] * (first + 1) + [(1, no)] + [(1, tie)] * 3)
    if poll_s < off_s:
        assert shown == [False] * first + [True] * 5 and flips == 1, "one poll without it, under _OFF_S: held"
    else:
        assert shown == [False] * first + [True, False, False, True, True] and flips == 3, \
            "a poll a minute: one without it is _OFF_S without it, and it starts over"
    assert run([(1, tie)] * (first + 1) + [(1, no)] * ends)[0][first:] == [True] * ends + [False], \
        "gone at the first poll without it _OFF_S or more after the last one with it"
    gap = math.ceil((off_s + poll_s) / poll_s)
    assert run([(1, tie)] * (first + 1) + [(gap, tie)] + [(1, tie)] * first)[0][first:] == [True] + [False] * first + [True], \
        "nothing placed it for longer than _OFF_S and a poll: from the start"


def test_the_floors_with_points_follow_the_points():
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    c = object.__new__(CalibrationStore)
    c.data = {"points": [{"floor_id": "main"}, {"floor_id": "main"}, {"floor_id": ""}]}
    assert c.point_floors() == {"main"}
    c.data["points"].append({"floor_id": "upper"})
    assert c.point_floors() == {"main", "upper"}


@pytest.fixture(scope="module")
def said():
    if _NODE is None:
        pytest.skip("node is not installed")
    at = {"x_m": 1.0, "y_m": 2.0, "knn_confidence": 0.94}
    cases = {"points": {**at, "placed_by": "points"}, "weak": {**at, "placed_by": "points", "knn_confidence": 0.2},
             "receivers": {**at, "placed_by": "receivers"}, "split": {**at, "placed_by": "receivers", "floor_split": True},
             "room": {"room": "Den", "knn_confidence": 0.94}, "older": at,
             "blind": {**at, "placed_by": "map", "floor_split": True, "room": "Entry", "floor_or": [{"floor_id": "upper", "room": "Office"}]},
             "blind2": {**at, "placed_by": "receivers", "floor_split": True, "room": "Garage",
                        "floor_or": [{"floor_id": "basement", "room": "Workshop"}, {"floor_id": "upper", "room": "Loft"}]},
             "blind_no_room": {**at, "placed_by": "map", "floor_split": True, "room": "", "floor_or": [{"floor_id": "upper", "room": "Office"}]},
             "blind2_no_room": {**at, "placed_by": "map", "floor_split": True,
                                "floor_or": [{"floor_id": "basement", "room": "Workshop"}, {"floor_id": "upper", "room": "Loft"}]}}
    js = ("const P = await import(process.argv[1]), c = JSON.parse(process.argv[2]);"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(c).map(([k, o]) => [k, [P.placedLine(o), P.placedWord(o)]]))));")
    r = subprocess.run([_NODE, "--input-type=module", "-e", js, (_WWW / "views" / "placed.js").as_uri(), json.dumps(cases)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_percentage_only_for_a_match_with_the_calibration_points(said):
    assert said["points"][0]["text"] == "Matches your calibration points: 94%" and said["points"][1]["text"] == "94%"
    assert said["receivers"][0]["text"] == "Placed from what the receivers hear" and said["receivers"][1]["text"] == "By signal"
    for k in ("receivers", "split", "room", "older"):
        assert "%" not in said[k][0]["text"] + said[k][1]["text"], k


def test_a_floor_the_two_disagree_on_is_said_first_and_ringed(said):
    assert said["split"][0]["text"].startswith("Floor unsure") and said["split"][1] == {"text": "Floor unsure", "colour": "#f59e0b", "poor": True}
    assert said["weak"][1]["poor"] is True and said["points"][1]["poor"] is False and said["receivers"][1]["poor"] is False
    assert said["room"] == [{"text": "", "colour": "#64748b"}, {"text": "Room only", "colour": "#64748b", "poor": True}]


def test_floor_unsure_names_the_rooms_over_or_under_it_the_map_never_measured(said):
    """Every screen that says how a spot was found (the Atlas, Objects, Devices, Follow) says it with placedLine."""
    assert said["blind"][0] == {"text": "Floor unsure: Entry or Office", "colour": "#f59e0b"}
    assert said["blind2"][0]["text"] == "Floor unsure: Garage, Workshop or Loft"
    assert said["blind"][1] == said["blind2"][1] == {"text": "Floor unsure", "colour": "#f59e0b", "poor": True}
    assert said["split"][0]["text"] == "Floor unsure: your calibration points say another floor", "the points' own words stay"
    # Where else it may be, with no room of its own to name: never the calibration points' words, which are not why.
    assert said["blind_no_room"][0] == {"text": "Floor unsure: maybe Office", "colour": "#f59e0b"}
    assert said["blind2_no_room"][0]["text"] == "Floor unsure: maybe Workshop or Loft"


def test_the_atlas_tag_card_says_it_under_the_room():
    """Live Aboard's and the Atlas's tapped tag (live_aboard_tracked.tagCard); a sure one's card is as it was."""
    if _NODE is None:
        pytest.skip("node is not installed")
    js = ("const T = await import(process.argv[1]);"
          "const o = (x) => ({ key: 'AA:BB', kind: 'ble', user_label: 'Keys', x_m: 1, y_m: 2, floor_id: 'main', room: 'Entry',"
          "  age_s: 3, sources: [], ...x });"
          "const card = (x) => { const s = { objects: { list: [o(x)] } }; const tr = T.trackedOf(s)[0];"
          "  return { unsure: tr.unsure ?? null, lines: T.wantedOf({ model: {}, snapshot: s, tags: true, people: false })"
          "    .find(w => w.kind === 'beacon').card.lines }; };"
          "console.log(JSON.stringify({ sure: card({}), blind: card({ placed_by: 'map', floor_split: true,"
          "  floor_or: [{ floor_id: 'upper', room: 'Office' }] }) }));")
    r = subprocess.run([_NODE, "--input-type=module", "-e", js, (_WWW / "views" / "live_aboard_tracked.js").as_uri()],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["blind"]["lines"][:2] == ["In Entry", "Floor unsure: Entry or Office"]
    assert got["sure"]["unsure"] is None and got["sure"]["lines"][1:] == got["blind"]["lines"][2:]


def test_the_room_sensor_says_floor_unsure_and_where_else_and_keeps_it_out_of_the_history():
    from custom_components.padspan_ha.sensor import PadSpanAreaSensor
    obj = {"key": "k", "kind": "ble", "room": "Entry", "age_s": 2.0, "x_m": 1.0, "y_m": 1.0, "floor_split": True,
           "floor_or": [{"floor_id": "upper", "room": "Office"}]}
    s = PadSpanAreaSensor.__new__(PadSpanAreaSensor)
    s._key, s.coordinator = "k", SimpleNamespace(data={"k": obj}, hass=MagicMock(), last_update_success=True)
    s.coordinator.hass.data = {DOMAIN: {}}
    attrs = s.extra_state_attributes
    assert attrs["floor_unsure"] is True and attrs["floor_unsure_or"] == [{"floor_id": "upper", "room": "Office"}]
    assert {"floor_unsure", "floor_unsure_or"} <= PadSpanAreaSensor._unrecorded_attributes
    assert s.native_value == "Entry"
    obj.pop("floor_split"), obj.pop("floor_or")
    assert not {"floor_unsure", "floor_unsure_or"} & set(s.extra_state_attributes), "sure: as it always was"


_OTHER = {"basement": "main", "main": "upper", "upper": "main"}
_PROOF = {   # name: (house, settings, the map places it)
    "plain": ("NEAREST_ABOVE", {}, False),
    "stay put": ("NEAREST_ABOVE", {"positioning_stay_put": True}, False),
    "the room's own floor": ("NEAREST_ABOVE", {"positioning_room_floor": True}, False),
    "the map places it": ("NEAREST_ABOVE", {}, True),
    "stay put, the map places it": ("NEAREST_ABOVE", {"positioning_stay_put": True}, True),
    "the floor choice": ("THIN", {"positioning_floor_choice": True}, False),
    "the floor choice and stay put, the map places it": ("THIN", {"positioning_floor_choice": True,
                                                                  "positioning_stay_put": True}, True),
}


def _proof_run(name, how):
    """Real polls over a made-up house (tests/floor_sim.py) with the signal map as `how` says: "none", "measured" (a map
    that measured every room over and under every other) or "blind" (every room over or under one on another floor
    that it never measured). Where the map places the device, it does as one that measured the main floor alone: its
    answer each poll is the spot the device is at, on the main floor, in the main floor's room there. The floor choice
    is made from the house's own test (tests/test_floor_choice.py) and is in use."""
    from custom_components.padspan_ha.sensor import PadSpanAreaSensor
    from tests import floor_sim as fs
    house_name, settings, map_places = _PROOF[name]
    house = getattr(fs, house_name)
    if house_name == "NEAREST_ABOVE":
        # Over the thin floor, at the main floor's east end, the receivers upstairs are heard as well or better.
        stays, points, radio = [(120.0, (2.0, 2.0, "main")), (120.0, (9.0, 6.0, "main")), (120.0, (3.0, 6.0, "upper")),
                                (120.0, (6.0, 2.0, "main"))], None, None
    else:
        from tests.test_floor_choice import _judge, _radio
        stays, points = [(120.0, (8.0, 3.0, "basement")), (120.0, (3.0, 2.0, "upper")), (120.0, (6.0, 6.0, "main")),
                         (120.0, (9.0, 6.0, "basement"))], fs.points(house)
        radio = _radio(house, points, _judge(house, points))
    coord = fs.coordinator(house, settings, points=points, radio=radio)
    ends, polls = [sum(s for s, _p in stays[:i + 1]) for i in range(len(stays))], [0]

    async def speak(_devices):                      # the map as set here; once a poll, as the walk's clock goes
        t, polls[0] = polls[0] * coord.update_interval.total_seconds(), polls[0] + 1
        if map_places:
            x, y, _f = next(spot for end, (_s, spot) in zip(ends, stays, strict=True) if t < end)
            coord.signal.now = {fs.KEY: {"x_m": x, "y_m": y, "floor_id": "main", "confidence": 0.9,
                                         "nearest_room": f"main {int(x // (fs.W / 3))}{int(y // (fs.D / 2))}"}}
    coord.signal.async_poll = speak
    if how != "none":
        coord.signal.map = object()
        coord.signal.unmeasured = (lambda r: [{"floor_id": _OTHER[r.split()[0]], "room": f"{_OTHER[r.split()[0]]} {r.split()[1]}"}]
                                   if r else []) if how == "blind" else (lambda _r: [])
    moves, said, real = [], [], coord._placed

    async def record(_result):
        moves.append(list(coord._pending_room_changes))
    coord._record_movement = record

    def spy(key, pos, room=None, now=None, linked=None):
        got = real(key, pos, room, now, linked)
        said.append((got, room, dict(coord._floor_heard.get(key) or {}), now))
        return got
    coord._placed = spy
    rows = [(r.t, r.room, r.floor, r.x, r.confidence) for r in fs.walk(coord, house, stays)]
    s = PadSpanAreaSensor.__new__(PadSpanAreaSensor)
    s._key, s.coordinator = fs.KEY, SimpleNamespace(data={fs.KEY: coord._known_objs[fs.KEY]}, hass=coord.hass,
                                                    last_update_success=True)
    kept = {k: v for k, v in s.extra_state_attributes.items() if k not in PadSpanAreaSensor._unrecorded_attributes}
    state = (dict(coord._confirmed_room), {k: list(v) for k, v in coord._room_votes.items()}, dict(coord._device_floor),
             dict(coord._room_confidence), dict(coord._spatial_position), dict(coord._knn_position))
    return (rows, moves, s.native_value, kept, state), said, coord


@pytest.mark.parametrize("name", list(_PROOF))
def test_the_room_its_vote_and_its_history_stay_exactly_as_they_were(name):
    """The same real polls with no map, with one that measured everything and with one where every room lies over or
    under one it never measured: the room and floor shown, the vote and its confidence, the spot, every room change
    recorded, the floor held, the room sensor's state and recorded attributes are the same, poll for poll, with Stay
    put, the room's own floor, the floor choice and the map placing the device. Only the words differ, and only on the
    polls where the other floor's receivers have heard it as well as its room's own floor's, held (_floor_unsure_hold);
    what placed it, and the points' and the receivers' own floor split, stay as they were."""
    none, said0, _c = _proof_run(name, "none")
    measured, said1, _c = _proof_run(name, "measured")
    blind, said2, coord = _proof_run(name, "blind")
    rows, moves = none[0], none[1]
    assert len({r[1] for r in rows} - {None}) >= 2 and moves
    assert none == measured == blind
    assert ("map" in {x["placed_by"] for x, *_ in said2}) == _PROOF[name][2]
    if "positioning_floor_choice" in _PROOF[name][1]:
        assert coord._floor_house is not None, "the floor choice is in use"
    assert not any(h for _x, _r, h, _t in said0), "no map: the floors' scores are not even worked out"
    assert not any("floor_or" in x for x, *_ in said0 + said1)
    assert len(said0) == len(said1) == len(said2)
    for (a, *_), (b, *_) in zip(said1, said2, strict=True):
        assert a["placed_by"] == b["placed_by"] and (a.get("floor_split") is True) <= (b.get("floor_split") is True)
        assert b.get("floor_split") is a.get("floor_split") or b.get("floor_or")
    flagged = [bool(x.get("floor_or")) for x, *_ in said2]
    assert any(flagged) and not all(flagged), "some polls, not every one"
    tie = [bool(room) and room.split()[0] in heard and heard.get(_OTHER[room.split()[0]], float("-inf")) >= heard[room.split()[0]]
           for _x, room, heard, _t in said2]
    for i, (x, room, _h, t) in enumerate(said2):
        back = []                                   # this poll and those before it in the same room, the latest first
        for j in range(i, -1, -1):
            if said2[j][1] != room:
                break
            back.append(j)
        if x.get("floor_or"):
            assert any(tie[j] and t - said2[j][3] < pc._FLOOR_UNSURE_OFF_S for j in back), ("shown without it", name, i)
        run = []
        for j in back:
            if not tie[j]:
                break
            run.append(j)
        if run and t - said2[run[-1]][3] >= pc._FLOOR_UNSURE_ON_S:
            assert x.get("floor_or"), ("not shown after it held", name, i)


def test_no_screen_says_calibrated_for_a_position_any_more():
    for name in ("views/overview.js", "views/follow.js", "views/objects.js", "panel.js"):
        src = (_WWW / name).read_text(encoding="utf-8")
        assert "Calibrated {pct}%" not in src and 't("Calibrated:' not in src and "placed.js" in src, name
