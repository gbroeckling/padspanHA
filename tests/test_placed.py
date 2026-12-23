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
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator as Coordinator

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _placed(knn, spatial, used, floors=("main", "upper"), lead=None):
    c = object.__new__(Coordinator)
    c._floor_house, c._floor_lead = (None, {}) if lead is None else (object(), {"k": lead})
    c.hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: SimpleNamespace(point_floors=lambda: frozenset(floors))}})
    c._knn_position, c._spatial_position = ({"k": knn} if knn else {}), ({"k": spatial} if spatial else {})
    return c._placed("k", knn if used == "knn" else spatial)


def test_the_server_says_what_placed_it_and_when_the_two_disagree_on_the_floor():
    knn, up, down = {"floor_id": "main", "confidence": 0.5}, {"floor_id": "upper"}, {"floor_id": "main"}
    assert _placed(knn, None, "knn") == {"placed_by": "points"}
    assert _placed(None, up, "spatial") == {"placed_by": "receivers"}
    assert _placed(knn, down, "spatial") == {"placed_by": "receivers"}
    assert _placed(knn, up, "spatial") == {"placed_by": "receivers", "floor_split": True}
    assert _placed(knn, up, "knn") == {"placed_by": "points", "floor_split": True}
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


def _blind(pos, room, used="map", heard=None):
    """_placed where the signal map measured the Entry and never the office over it, and the Garage and never the
    workshop under it nor the loft over it (signal_locator.unmeasured). heard: this poll's loudest two of each floor's
    receivers (_floor_heard); None: fewer than three heard it."""
    c = object.__new__(Coordinator)
    c._floor_house, c._floor_lead = None, {}
    c._floor_heard = {} if heard is None else {"k": heard}
    c._floor_rooms = {"main": {"Entry", "Kitchen", "Garage"}, "upper": {"Office", "Loft"}, "basement": {"Workshop"}}
    c.hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: SimpleNamespace(point_floors=lambda: frozenset({"main"}))}})
    c._knn_position, c._spatial_position = {}, ({"k": pos} if used == "receivers" else {})
    blind = {"Entry": [{"floor_id": "upper", "room": "Office"}],
             "Garage": [{"floor_id": "basement", "room": "Workshop"}, {"floor_id": "upper", "room": "Loft"}]}
    c.signal = SimpleNamespace(now={"k": pos} if used == "map" else {}, unmeasured=lambda r: blind.get(r, []))
    return c._placed("k", pos, room)


def test_a_room_the_map_measured_under_rooms_it_never_did_is_floor_unsure_where_that_floor_hears_it_as_well():
    """The owner's pick, 2026-12-22: a phone upstairs read as one in the room under it, the only floor a robovac had
    measured, and the map named that room as if it were sure. Floor unsure, with the room it may be in as well, where
    the receivers of that floor hear it as well as the room's own floor's or better, by the loudest two of each: an
    unmeasured floor alone is no sign of anything (in the owner's house it marked 74 % of every placed minute, as the
    basement lies under the whole main floor; this, 1.2 %, and 15 of the 16 minutes the owner's phone was upstairs)."""
    spot, alt = {"x_m": 1.0, "y_m": 1.0, "floor_id": "main"}, [{"floor_id": "upper", "room": "Office"}]
    up = {"main": -80.0, "upper": -71.5}
    assert _blind(spot, "Entry", heard=up) == {"placed_by": "map", "floor_split": True, "floor_or": alt}
    assert _blind(spot, "Entry", "receivers", heard=up) == {"placed_by": "receivers", "floor_split": True, "floor_or": alt}
    assert _blind(spot, "Entry", heard={"main": -80.0, "upper": -80.0})["floor_or"] == alt, "as well: a tie"
    assert _blind(spot, "Entry", heard={"main": -80.0, "upper": -80.5}) == {"placed_by": "map"}, \
        "fainter upstairs: a floor's loss, as from a device on this floor"
    assert _blind(spot, "Entry", heard={"main": -80.0, "basement": -60.0}) == {"placed_by": "map"}, "nobody upstairs heard it"
    assert _blind(spot, "Entry", heard={"upper": -95.0})["floor_or"] == alt, "only upstairs did"
    assert _blind(spot, "Entry") == {"placed_by": "map"}, "fewer than three receivers this poll: nothing to go by"
    assert _blind(spot, "Kitchen", heard=up) == {"placed_by": "map"}, "nothing unmeasured over or under it"
    assert _blind(spot, None, heard=up) == {"placed_by": "map"}, "a pinned beacon is where the owner put it"
    assert _blind(spot, "Garage", heard={"main": -75.0, "upper": -74.0, "basement": -90.0})["floor_or"] == \
        [{"floor_id": "upper", "room": "Loft"}], "each floor by its own receivers"
    assert _blind(spot, "Garage", heard={"main": -75.0, "upper": -74.0, "basement": -70.0})["floor_or"] == \
        [{"floor_id": "basement", "room": "Workshop"}, {"floor_id": "upper", "room": "Loft"}]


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


def test_the_room_its_vote_and_its_history_stay_exactly_as_they_were():
    """Real polls over a made-up two-floor house (tests/floor_sim.py), every room under or over one never measured, and
    the same polls without that: the room and floor shown, the vote's confidence, the spot, every room change recorded
    and the room sensor's state and recorded attributes are the same, poll for poll. Only the words differ, and only
    on the polls where the other floor's receivers heard the device as well as its room's own floor's."""
    from tests import floor_sim as fs
    stays = [(120.0, (2.0, 2.0, "main")), (120.0, (10.0, 6.0, "main")), (120.0, (2.0, 6.0, "upper")), (120.0, (6.0, 2.0, "main"))]
    other = {"main": "upper", "upper": "main"}

    def run(blind):
        coord = fs.coordinator(fs.EVEN)
        if blind:
            coord.signal.unmeasured = lambda r: [{"floor_id": other[r.split()[0]], "room": other[r.split()[0]] + " " + r.split()[1]}] if r else []
        moves, said, real = [], [], coord._placed

        async def record(_result):
            moves.append(list(coord._pending_room_changes))
        coord._record_movement = record
        coord._placed = lambda key, pos, room=None: said.append((got := real(key, pos, room), room, dict(coord._floor_heard.get(key) or {}))) or got
        rows = [(r.t, r.room, r.floor, r.x, r.confidence) for r in fs.walk(coord, fs.EVEN, stays)]
        from custom_components.padspan_ha.sensor import PadSpanAreaSensor
        s = PadSpanAreaSensor.__new__(PadSpanAreaSensor)
        s._key, s.coordinator = fs.KEY, SimpleNamespace(data={fs.KEY: coord._known_objs[fs.KEY]}, hass=coord.hass,
                                                        last_update_success=True)
        kept = {k: v for k, v in s.extra_state_attributes.items() if k not in PadSpanAreaSensor._unrecorded_attributes}
        return rows, moves, s.native_value, kept, said
    rows, moves, state, kept, said = run(False)
    assert len({r[1] for r in rows}) >= 3 and moves and not any("floor_or" in x for x, _r, _h in said)
    rows2, moves2, state2, kept2, said2 = run(True)
    assert (rows2, moves2, state2, kept2) == (rows, moves, state, kept)
    assert len(said2) == len(said)
    flagged = [bool(x.get("floor_or")) for x, _r, _h in said2]
    assert any(flagged) and not all(flagged), "some polls, not every one"
    for (x, room, heard), f in zip(said2, flagged, strict=True):
        alt = other[room.split()[0]] if room else ""
        assert f == (alt in heard and heard[alt] >= heard.get(room.split()[0], float("-inf"))), (room, heard, x)


def test_no_screen_says_calibrated_for_a_position_any_more():
    for name in ("views/overview.js", "views/follow.js", "views/objects.js", "panel.js"):
        src = (_WWW / name).read_text(encoding="utf-8")
        assert "Calibrated {pct}%" not in src and 't("Calibrated:' not in src and "placed.js" in src, name
