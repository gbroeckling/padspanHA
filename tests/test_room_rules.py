"""Rooms and walls for the radio (2026-12-21), three switches, each off by default:

  positioning_innermost_room   where room outlines overlap, the smallest holding a point is its room
                               (model_store.room_from_geometry; before, the first stored, so a closet drawn inside
                               its bedroom could be hidden for good)
  positioning_outdoor_rooms    a deck, patio or balcony of the house is outdoors for the radio, as an Outside floor's
                               rooms are (presence_rules.outdoor_rooms, the panel's own rule)
  positioning_wall_materials   a correction per class of wall learnt from the house's readings, used only where its
                               held-out spots say clearly better (materials.py)

Held here: each rule on a made-up house, the panel's twin of each (node), off is exactly what it was, the switches
declared, validated and admin-only under Enhanced security, and the opt-in report's words closed. A made-up house
only: no real house data.
"""

from __future__ import annotations

import json
import math
import random
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import fabric_judge as fj
from custom_components.padspan_ha import fabric_refresh as fr
from custom_components.padspan_ha import materials as mat
from custom_components.padspan_ha import presence_rules as PR
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.heldout import SpatialSite
from custom_components.padspan_ha.model_store import room_choice, room_from_geometry
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")
_SWITCHES = ("positioning_innermost_room", "positioning_outdoor_rooms", "positioning_wall_materials")


def _poly(x0, y0, x1, y1, floor="main"):
    return {"type": "poly", "floor_id": floor, "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


def _node(script: str) -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout.strip().splitlines()[-1])


def _url(name: str) -> str:
    return (_WWW / "views" / name).resolve().as_uri()


# ═══ 5. The innermost room ══════════════════════════════════════════════════

# The bedroom drawn first, its closet inside it after: first-stored named the closet's floor "Bedroom" for good.
_NESTED = {"Bedroom": _poly(0, 0, 5, 4), "Closet": _poly(3, 2.5, 5, 4), "Hall": _poly(5, 0, 7, 4)}


def test_a_closet_drawn_inside_its_bedroom_is_the_closet():
    assert room_from_geometry(_NESTED, 4, 3, "main") == "Bedroom", "off: the first stored, as it always was"
    assert room_from_geometry(_NESTED, 4, 3, "main", innermost=True) == "Closet"
    assert room_from_geometry(_NESTED, 1, 1, "main", innermost=True) == "Bedroom"
    assert room_from_geometry(_NESTED, 6, 1, "main", innermost=True) == "Hall"
    assert room_from_geometry(_NESTED, 9, 9, "main", innermost=True) == ""
    assert room_choice(_NESTED, 4, 3, "main") == ("Bedroom", "Closet")
    # Stored the other way round, the answer is the same: the order no longer decides.
    flipped = {k: _NESTED[k] for k in ("Closet", "Bedroom", "Hall")}
    assert room_from_geometry(flipped, 4, 3, "main", innermost=True) == "Closet"


def test_ties_go_to_the_first_stored_and_circles_count_by_their_area():
    same = {"A": _poly(0, 0, 2, 2), "B": _poly(0, 0, 2, 2)}
    assert room_from_geometry(same, 1, 1, "main", innermost=True) == "A"
    ring = {"Big": _poly(0, 0, 10, 10), "Nook": {"type": "circle", "floor_id": "main", "cx_m": 5, "cy_m": 5, "r_m": 1}}
    assert room_from_geometry(ring, 5, 5.5, "main", innermost=True) == "Nook"
    assert room_from_geometry(ring, 5, 5.5, "main") == "Big"
    other_floor = {"Up": _poly(0, 0, 1, 1, "upper"), "Down": _poly(0, 0, 9, 9)}
    assert room_from_geometry(other_floor, 0.5, 0.5, "main", innermost=True) == "Down"


def test_a_house_with_no_rooms_over_each_other_sees_no_change():
    house = {"Kitchen": _poly(0, 0, 4, 4), "Living": _poly(4, 0, 10, 6), "Den": _poly(0, 4, 4, 8),
             "Round": {"type": "circle", "floor_id": "main", "cx_m": 14, "cy_m": 3, "r_m": 2}}
    rnd = random.Random(5)
    for _ in range(500):
        x, y = rnd.uniform(-1, 17), rnd.uniform(-1, 9)
        assert room_from_geometry(house, x, y, "main", innermost=True) == room_from_geometry(house, x, y, "main")


def test_an_area_is_worked_out_only_where_outlines_overlap_and_once_for_a_bulk_lookup(monkeypatch):
    from custom_components.padspan_ha import model_store as MS
    areas = MS.room_areas(_NESTED)
    assert areas == {"Bedroom": 20.0, "Closet": 3.0, "Hall": 8.0}
    assert MS.room_areas({"Bad": {"points_m": [["x", 0], [1, 1], [0, 1]]}}) == {"Bad": math.inf}

    def no_area(_geo):
        raise AssertionError("an area worked out")
    monkeypatch.setattr(MS, "outline_area_m2", no_area)
    assert room_choice(_NESTED, 1, 1, "main") == ("Bedroom", "Bedroom") and room_choice(_NESTED, 9, 9, "main") == ("", "")
    assert room_choice(_NESTED, 4, 3, "main", areas=areas) == ("Bedroom", "Closet"), "the areas given, none worked out"


def test_the_judge_and_the_live_guess_name_rooms_the_same_way():
    assert fj.rooms(_NESTED)(4, 3, "main") == "Bedroom"
    assert fj.rooms(_NESTED, innermost=True)(4, 3, "main") == "Closet"


def _coord(**kw):
    c = SimpleNamespace(_innermost=False, _outdoor_rooms=frozenset(), _rules_did=set(), **kw)
    for name in ("_room_at", "_is_outdoor_room"):
        setattr(c, name, getattr(PresenceCoordinator, name).__get__(c))
    return c


def test_the_live_lookup_follows_the_switch_and_notes_a_decision():
    model = MagicMock()
    model.room_geometry_m.return_value = _NESTED
    model.beacon_room_from_geometry.side_effect = lambda x, y, f: room_from_geometry(_NESTED, x, y, f)
    c = _coord()
    assert c._room_at(model, 4, 3, "main") == "Bedroom" and not c._rules_did
    c._innermost = True
    assert c._room_at(model, 1, 1, "main") == "Bedroom" and not c._rules_did, "no overlap there: nothing decided"
    assert c._room_at(model, 4, 3, "main") == "Closet" and c._rules_did == {"innermost_decided"}


def test_every_room_lookup_takes_the_same_rule():
    """subzones.room_at (the robovac's places, its plans, findings, sub-zones) and plan_ai's lookups name the room
    model_store.room_choice does once innermost is asked for, and the first stored without it."""
    from custom_components.padspan_ha import plan_ai as A
    from custom_components.padspan_ha.subzones import room_at
    rnd = random.Random(3)
    for _ in range(300):
        x, y = rnd.uniform(-1, 8), rnd.uniform(-1, 5)
        first, inner = room_choice(_NESTED, x, y, "main")
        assert room_at(_NESTED, "main", x, y) == first and room_at(_NESTED, "main", x, y, True) == inner, (x, y)
    snap = {"rooms": {k: {"floor_id": g["floor_id"], "points_m": g["points_m"]} for k, g in _NESTED.items()}}
    assert A._room_at(snap, "main", 4, 3) == "Bedroom" and A._room_at({**snap, "innermost": True}, "main", 4, 3) == "Closet"  # noqa: SLF001
    assert A._room_lookup(snap["rooms"])(4, 3, "main") == "Bedroom"  # noqa: SLF001
    assert A._room_lookup(snap["rooms"], True)(4, 3, "main") == "Closet"  # noqa: SLF001


def test_the_robovacs_own_rooms_floors_and_imported_receivers_follow_the_switch():
    """robot_names.shares (the robovac's own rooms matched to PadSpan's), robot_floors._room_of (its floor types and
    photos) and the ESPresense Companion import's receivers name a place by model_store.room_choice: with the switch
    on, a closet drawn inside its bedroom gets its own floor."""
    from custom_components.padspan_ha import robot_floors as RFL
    from custom_components.padspan_ha import robot_names as rn
    pts = [(x / 10, y / 10) for x in range(31, 50) for y in range(26, 40)]   # all inside the closet
    ident = [1, 0, 0, 0, 1, 0]
    assert rn.shares(pts, ident, _NESTED) == ({"Bedroom": len(pts)}, len(pts))
    assert rn.shares(pts, ident, _NESTED, True) == ({"Closet": len(pts)}, len(pts))
    assert rn.shares([(1, 1), (6, 1), (9, 9)], ident, _NESTED, True) == ({"Bedroom": 1, "Hall": 1}, 3)
    rooms = [{"name": n, "pts": g["points_m"], "indoor": True} for n, g in _NESTED.items()]
    assert RFL._room_of(rooms, 4, 3) == "Bedroom" and RFL._room_of(rooms, 4, 3, True) == "Closet"  # noqa: SLF001
    assert RFL._room_of(rooms, 1, 1, True) == "Bedroom" and RFL._room_of(rooms, 9, 9, True) is None  # noqa: SLF001
    rooms[1]["indoor"] = False
    assert RFL._room_of(rooms, 4, 3, True) == "Bedroom", "an outdoor room is never the robovac's floor"  # noqa: SLF001
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_devices.py").read_text(encoding="utf-8")
    assert "room = mdl.beacon_room_from_geometry(x_m, y_m, fl_id, innermost)" in src and "innermost = innermost_on(hass)" in src


def test_the_one_room_rule_has_one_home():
    """model_store.room_choice is the only place the smallest outline is picked; fabric_refresh is imported where it
    is used, as everywhere else."""
    import inspect

    from custom_components.padspan_ha import plan_ai as A
    from custom_components.padspan_ha import robot_beacon as RB
    from custom_components.padspan_ha import subzones as SZ
    assert not hasattr(A, "_first_or_innermost") and "outline_area_m2" not in inspect.getsource(SZ)
    assert not hasattr(RB, "innermost_on")


def test_the_cleanup_check_is_made_again_when_the_walls_correction_changes():
    from custom_components.padspan_ha import cleanup as CL
    inp = {"points": [], "positions": {}, "walls": [], "runs": [], "program": [], "innermost": False, "wall_fix": None}
    st = {"dismissed": {}, "radios_ok": {}}
    assert CL._key(inp, st) == CL._key(dict(inp), st)  # noqa: SLF001
    assert CL._key(inp, st) != CL._key({**inp, "wall_fix": {"metal": -3.0}}, st)  # noqa: SLF001


def test_the_robovacs_rooms_follow_the_switch():
    """vacuum_import.room_of (where the robovac stood: the truth its readings are scored by) reads the switch."""
    from custom_components.padspan_ha import vacuum_import as vi
    from custom_components.padspan_ha.const import DATA_FABRIC
    fab = SimpleNamespace(rooms_flat=lambda: _NESTED)
    settings = SimpleNamespace(data={})
    hass = SimpleNamespace(data={DOMAIN: {DATA_FABRIC: fab, DATA_SETTINGS: settings}})
    assert vi.room_of(hass, "main", 4, 3) == "Bedroom"
    settings.data["positioning_innermost_room"] = True
    assert vi.room_of(hass, "main", 4, 3) == "Closet" and vi.room_of(hass, "main", 1, 1) == "Bedroom"


def test_the_robovacs_score_and_tightening_name_a_closet_by_the_same_rule():
    """A pantry drawn inside the Kitchen after it. The robovac stood in it (its truth, named by room_of with the switch
    on); its own fingerprint answer and the guesses tightening corrects are named by the same rule, so a right answer
    scores right and a correction is the pantry's, not the kitchen's."""
    from custom_components.padspan_ha import robot_beacon_score as S
    from custom_components.padspan_ha import robot_beacon_tighten as RT
    from tests.robot_beacon_world import FLOOR, ROOMS, SRC, outing, pause, poly
    rooms = {**ROOMS, "Pantry": poly(2.0, 0.5, 4.0, 2.0)}

    def fp(*v):
        return tuple(zip(SRC, v))
    q = pause("bp_q", 2.25, 1.25, "Pantry", fp=fp(-70, -75, -80, -85))
    a = pause("bp_a", 1.25, 1.25, "Kitchen", stream="probe", fp=fp(-70, -75, -80, -86))
    b = pause("bp_b", 3.25, 1.25, "Pantry", stream="probe", fp=fp(-71, -75, -80, -85))
    off, on = S.raw_answer(q, [a, b], rooms), S.raw_answer(q, [a, b], rooms, innermost=True)
    assert off["room"] == "Kitchen" and on["room"] == "Pantry"
    assert S.score(q, off)["room_ok"] is False and S.score(q, on)["room_ok"] is True
    spots = [(2.25, 1.25), (2.75, 1.75), (3.25, 1.25), (2.75, 0.75), (3.5, 1.5), (2.5, 1.0)]
    recs = [pause(f"bp_{i}", x, y, "Pantry", ts=1_796_000_000.0 + 100 * i, outing="bo_1", answer=(x + 0.1, y, "Pantry", FLOOR))
            for i, (x, y) in enumerate(spots)]
    for r in recs:
        for poll in r["polls"]:
            poll[6] = "spatial"
    outs = {"bo_1": outing("bo_1", {r["id"]: "proven" for r in recs}, ts=1_796_900_000.0)}
    assert {r["room"] for r in RT._rows(recs, outs, {}, rooms)} == {"Kitchen"}  # noqa: SLF001
    assert {r["room"] for r in RT._rows(recs, outs, {}, rooms, True)} == {"Pantry"}  # noqa: SLF001
    assert {e["room"] for e in RT.build(recs, outs, {}, rooms, True)["rooms"]} == {"Pantry"}


def test_calibration_labels_its_points_by_the_same_rule():
    """views/calibration.js _detectRoom (a new point's room label, k-NN's vote) is the server's rule in picture
    fractions: off, the first stored; on, the smallest."""
    src = (_WWW / "views" / "calibration.js").read_text(encoding="utf-8")
    body = src[src.index("let _innermostRooms = false;"):src.index("function _roomCentroid(")]
    pip = src[src.index("function _pointInPoly("):]
    pip = pip[:pip.index("\n}\n") + 3]
    bounds = {"Bedroom": {"type": "poly", "points": [[0, 0], [0.5, 0], [0.5, 0.4], [0, 0.4]]},
              "Closet": {"type": "poly", "points": [[0.3, 0.25], [0.5, 0.25], [0.5, 0.4], [0.3, 0.4]]}}
    got = _node(body + pip + f"""
const m = {{ room_bounds: {json.dumps(bounds)} }};
const off = _detectRoom(0.4, 0.3, m); _innermostRooms = true;
console.log(JSON.stringify([off, _detectRoom(0.4, 0.3, m), _detectRoom(0.1, 0.1, m), _detectRoom(0.9, 0.9, m)]));""")
    assert got == ["Bedroom", "Closet", "Bedroom", ""]
    assert "_innermostRooms = ctx.state.settings?.positioning_innermost_room === true;" in src


def test_nested_rooms_are_counted_for_the_report():
    assert PR.nested_rooms(_NESTED) == 1
    assert PR.nested_rooms({"A": _poly(0, 0, 4, 4), "B": _poly(4, 0, 8, 4), "C": _poly(3.9, 1, 4.1, 2)}) == 0


# ═══ 6. Outdoor rooms ═══════════════════════════════════════════════════════

_FLOORS = [{"id": "basement", "floor_to_floor_m": 3.0}, {"id": "main", "floor_to_floor_m": 2.7},
           {"id": "upper"}, {"id": "outside"}]
_ELEV = {"basement": 0.0, "main": 3.0, "upper": 5.7, "outside": 3.0}
_HOUSE = {
    "Living Room": _poly(0, 0, 8, 6, "main"),
    "Back Deck": _poly(8, 0, 12, 6, "main"),                 # outdoors by its name, nothing over it: open
    "Patio": _poly(8, 0, 12, 6, "basement"),                 # under the deck: covered
    "Hall": _poly(0, 0, 6, 6, "basement"),
    "Deck A": _poly(1, 1, 3, 3, "main"),                     # a gallery called "Deck A" in a hall that rises past it
    "Sunroom": _poly(12, 0, 14, 6, "main"),                  # chosen open by hand
    "Porch Office": _poly(0, 6, 3, 9, "main"),               # its name says porch, chosen indoor by hand
    "Shed": _poly(20, 20, 22, 22, "outside"),                # on the Outside floor: ground, already outdoors
}
_META = {"Hall": {"height_m": 6.0}, "Sunroom": {"space": "open"}, "Porch Office": {"space": "indoor"}}


def test_the_house_outdoor_rooms_by_the_one_rule():
    assert PR.outdoor_rooms(_HOUSE, _META, _FLOORS, _ELEV) == {"Back Deck": "open", "Patio": "covered", "Sunroom": "open"}
    # Nothing chosen: the porch office is outdoors by its name, and the hall no longer rises past "Deck A".
    assert PR.outdoor_rooms(_HOUSE, {}, _FLOORS, _ELEV) == {"Back Deck": "open", "Patio": "covered", "Porch Office": "open",
                                                             "Deck A": "open"}


def test_the_server_and_the_panel_agree_on_which_rooms_are_outdoors():
    model = {"room_geometry_m": _HOUSE, "room_meta": _META, "floors": _FLOORS, "floor_elevations": _ELEV}
    got = _node(f"""
const S = await import({json.dumps(_url("outdoor_space.js"))});
const m = {json.dumps(model)};
const f = S.houseFacts(m, (id) => id === "outside");
const out = {{}};
for (const [n, x] of Object.entries(f)) {{
  const k = S.outdoorKind({{ name: n, ground: x.ground, stored: S.storedSpace(m, n), within: x.within, over: x.over }});
  if (k === "open" || k === "covered") out[n] = k;
}}
console.log(JSON.stringify(out));""")
    assert got == PR.outdoor_rooms(_HOUSE, _META, _FLOORS, _ELEV)


def test_a_receiver_on_the_deck_names_where_a_device_outside_is():
    live = {"rx_deck": -70.0, "rx_in": -60.0}
    areas, floors = {"rx_deck": "Back Deck", "rx_in": "Living Room"}, {"rx_deck": "main", "rx_in": "main"}
    assert PR.outdoor_attribution(live, areas, floors) is None, "off: as it always was"
    assert PR.outdoor_attribution(live, areas, floors, frozenset({"Back Deck"})) == "Back Deck"


def test_the_deck_is_outdoors_to_the_moves_only_while_on():
    c = _coord()
    assert not c._is_outdoor_room("Back Deck", "main") and c._is_outdoor_room("Shed", "outside")
    c._outdoor_rooms = frozenset({"Back Deck"})
    assert c._is_outdoor_room("Back Deck", "main") and not c._is_outdoor_room("Living Room", "main")


def _cov_coord(outdoor: frozenset, points: list[dict]) -> SimpleNamespace:
    cal = SimpleNamespace(data={"points": points})
    hass = SimpleNamespace(data={DOMAIN: {"calibration": cal, DATA_SETTINGS: SimpleNamespace(data={})}})
    c = SimpleNamespace(hass=hass, _outdoor_rooms=outdoor, _scanner_positions={"a": (1, 1, "main")}, _floor_stack_idx={},
                        _coverage_stamp=None, _coverage_seen=None, _coverage_floor=None, _coverage_floor_src="", _innermost=False)
    c._indoor_only = PresenceCoordinator._indoor_only
    return c


def test_the_coverage_floor_is_learnt_from_indoor_spots_only_while_on(monkeypatch):
    """With the deck outdoors, the "outside the house" rule (a device heard only weakly is outside) wakes only where
    something can hear outside: a receiver standing on the deck, as one on an Outside floor. A deck no receiver is on
    leaves the rule asleep, so weak spots indoors are never called outside for it."""
    from custom_components.padspan_ha import presence_coordinator as PC
    monkeypatch.setattr(PC, "DATA_CALIBRATION", "calibration")
    model = MagicMock()
    model.room_geometry_m.return_value = {k: g for k, g in _HOUSE.items() if k != "Shed"}

    def pt(x, y, best, room=""):
        return {"x_m": x, "y_m": y, "floor_id": "main", "room": room,
                "scanner_readings": [{"source": "a", "mean_rssi": best}, {"source": "b", "mean_rssi": best - 6}]}
    # 40 spots in the living room at -60, 25 on the deck at -85 (one by its label, the rest by where they were taken).
    points = [pt(0.5 + i % 8, 0.5 + i // 8, -60.0) for i in range(40)] + [pt(9 + (i % 3), 1 + i // 5, -85.0, "Back Deck" if i == 0 else "")
                                                                           for i in range(25)]
    off = _cov_coord(frozenset(), points)
    PresenceCoordinator._refresh_coverage_floor(off, model, {"a": "main"})
    assert off._coverage_floor_src == "inactive:no_outdoors", "off, and no Outside floor: the rule sleeps, as before"
    on = _cov_coord(frozenset({"Back Deck"}), points)
    PresenceCoordinator._refresh_coverage_floor(on, model, {"a": "main"}, {"a": "Living Room"})
    assert on._coverage_floor is None and on._coverage_floor_src == "inactive:no_outdoors", "no receiver on the deck"
    PresenceCoordinator._refresh_coverage_floor(on, model, {"a": "main", "d": "main"}, {"a": "Living Room", "d": "Back Deck"})
    assert on._coverage_floor == -60.0 and on._coverage_floor_src == "measured:40pts"
    # A spot's room by positioning_innermost_room as everywhere else: the four spots in "Deck A", drawn inside the
    # Living Room after it, are the Living Room's while that is off and Deck A's while it is on.
    mine = points[:40]
    assert len(PresenceCoordinator._indoor_only(mine, model, frozenset({"Deck A"}))) == 40
    assert len(PresenceCoordinator._indoor_only(mine, model, frozenset({"Deck A"}), True)) == 36
    # With an Outside floor the rule ran before as well, its floor dragged down by the deck's spots.
    model.room_geometry_m.return_value = {**_HOUSE, "Shed": _HOUSE["Shed"]}
    was = _cov_coord(frozenset(), points)
    PresenceCoordinator._refresh_coverage_floor(was, model, {"a": "main", "z": "outside"})
    assert was._coverage_floor < -60.0


class _Watched(list):
    """The stored points, counting every time something reads them through."""
    reads = 0

    def __iter__(self):
        type(self).reads += 1
        return super().__iter__()


def test_a_poll_where_nothing_changed_touches_no_calibration_point(monkeypatch):
    """The coverage floor runs every poll in a house with an outdoor floor or outdoor rooms, on the event loop: its cost
    must not grow with the points (the review of 2026-12-24: reading every point for contact before the check took 7 ms
    a poll at 245 points, 158 ms at 10,000). It reads them again only when the store counts a change, the list is
    another, or a receiver moved (what is contact there may change)."""
    from custom_components.padspan_ha import presence_coordinator as PC
    monkeypatch.setattr(PC, "DATA_CALIBRATION", "calibration")
    model = MagicMock()
    model.room_geometry_m.return_value = {**_HOUSE}
    model.scanner_positions_m.return_value = {"a": {"x_m": 1.0, "y_m": 1.0, "floor_id": "main", "z_m": 1.0}}
    pts = _Watched({"x_m": 0.5 + i % 8, "y_m": 0.5 + i // 8, "floor_id": "main",
                    "scanner_readings": [{"source": "a", "mean_rssi": -60.0}]} for i in range(40))
    c = _cov_coord(frozenset(), pts)
    cal = c.hass.data[DOMAIN]["calibration"]
    cal._rf_changes = 0

    def poll() -> int:
        was = _Watched.reads
        PresenceCoordinator._refresh_coverage_floor(c, model, {"a": "main", "z": "outside"})
        return _Watched.reads - was
    assert poll() >= 1 and c._coverage_floor is not None
    assert [poll() for _ in range(5)] == [0] * 5, "nothing changed: no point read"
    cal._rf_changes = 1                                  # the store counts a change (add, edit, remove)
    assert poll() >= 1 and poll() == 0
    model.scanner_positions_m.return_value = {"a": {"x_m": 0.5, "y_m": 0.5, "floor_id": "main", "z_m": 1.0}}
    assert poll() >= 1 and poll() == 0, "a receiver moved: what is contact may change"


# ═══ 7. Wall materials ══════════════════════════════════════════════════════

def test_the_palette_is_one_list_on_both_sides():
    js = _node(f"""const W = await import({json.dumps(_url("wall_materials.js"))});
console.log(JSON.stringify({{walls: W.WALLS, order: W.PICK_ORDER, colours: Object.keys(W.COLOURS),
  glass: ["glass", "glass_low_e", "stud", "Glass_Low_E", "wood"].map(W.isGlass), cls: W.wallClass("wood")}}));""")
    assert {k: [v[0], v[1]] for k, v in mat.WALLS.items()} == js["walls"]
    assert sorted(js["order"]) == sorted(mat.WALLS) == sorted(js["colours"])
    assert js["glass"] == [True, True, False, True, False] and js["cls"] == "other"
    assert set(mat.CLASSES) == {c for _db, c, _s in mat.WALLS.values() if c} == set(T.WALL_FIX_CLASSES)
    # The words a house already has keep their numbers; every word says where its number comes from.
    assert [mat.wall_db(w) for w in ("metal", "concrete", "brick", "custom", "open")] == [12.0, 8.0, 4.0, 6.0, 0.0]
    assert all(len(src) > 20 for _db, _c, src in mat.WALLS.values() if _c)
    # Each source says what kind of figure its number is: a vendor table, an inference, or PadSpan's own.
    assert all(re.search(r"vendor table|inference|PadSpan's own|the owner", src) for _db, _c, src in mat.WALLS.values() if _c)


def test_the_3d_house_and_the_doors_draw_the_new_words():
    from custom_components.padspan_ha.plan_ai import _barrier_kind
    got = _node(f"""const H = await import({json.dumps(_url("live_aboard_house.js"))});
const D = await import({json.dumps(_url("door_types.js"))});
const k = (m, name = "Wall") => H.barrierKind({{ material: m, name }});
const pc = (mat) => ({{ x0: 0, y0: 0, x1: 0.9, y1: 0, nx: 0, ny: 1, mat, barrier: {{ name: "Door" }} }});
console.log(JSON.stringify([k("glass"), k("glass_low_e"), k("stud"), k("exterior_efficient"), k("open"),
  D.guessDoorType(pc("glass_low_e"), []).type, D.guessDoorType(pc("stud"), []).type]));""")
    assert got == ["window", "window", "wall", "wall", "open", "sliding", "hinged"]
    for m, want in (("glass", "window"), ("glass_low_e", "window"), ("stud", "wall"), ("exterior", "wall"), ("open", "open")):
        assert _barrier_kind({"material": m, "name": "Wall"}) == want, m


def test_the_maps_wall_tools_offer_every_word_in_the_panels_language():
    src = (_WWW / "views" / "maps.js").read_text(encoding="utf-8")
    assert "const WM = await import(`./wall_materials.js${new URL(import.meta.url).search}`);" in src
    assert "for(const mat of WM.PICK_ORDER){" in src, "the signal wall tool"
    assert '["metal", ...WM.PICK_ORDER.filter(m => m !== "metal" && m !== "open"), "open"]' in src, "the door/window mark"
    word = src[src.index("const _matWord = "):src.index("// Custom is the one material")]
    for w in mat.WALLS:
        assert re.search(rf"\b{w}: t\(", word), w
    assert word.count("t(") == 2 * len(mat.WALLS)


# A made-up house: one floor 12 x 8 m, a stud wall down the middle drawn at 3 dB, six receivers. Its real wall takes
# `true_db`; the readings follow the usual curve with a little noise, three tags.
_RX = {"r1": (0.5, 0.5), "r2": (11.5, 0.5), "r3": (0.5, 7.5), "r4": (11.5, 7.5), "r5": (3.0, 4.0), "r6": (9.0, 4.0)}
_ROOMS = {"West": _poly(0, 0, 6, 8), "East": _poly(6, 0, 12, 8)}


def _site(drawn: float = 3.0, kind: str = "visits") -> SpatialSite:
    pos = {s: (x, y, "main") for s, (x, y) in _RX.items()}
    return SpatialSite(positions=pos, fit_sources=set(pos), ref=-59.0, n_exp=2.5, stack_idx={"main": 0},
                       abs_z={s: 2.4 for s in pos}, floor_bases={"main": 0.0}, dev_h=1.0, kind=kind, max_range_m=30.0,
                       barriers=[{"points": [(6.0, 0.0), (6.0, 8.0)], "attenuation_dbm": drawn, "floor_id": "main",
                                  "material": "stud"}])


def _points(true_db: float, seed: int = 7) -> list[dict]:
    rnd, out = random.Random(seed), []
    for i, (x, y) in enumerate((0.75 + 1.5 * a, 0.75 + 1.5 * b) for a in range(8) for b in range(5)):
        rx = []
        for s, (sx, sy) in _RX.items():
            d = math.sqrt((x - sx) ** 2 + (y - sy) ** 2 + 1.4 ** 2)
            cross = (x - 6.0) * (sx - 6.0) < 0
            rx.append({"source": s, "mean_rssi": round(-59 - 25 * math.log10(d) - (true_db if cross else 0) + rnd.gauss(0, 1.5), 1)})
        out.append({"id": f"p{i}", "x_m": x, "y_m": y, "floor_id": "main", "room": "West" if x < 6 else "East",
                    "label": "spot", "device_id": f"tag{i % 3}", "collected_at": f"2026-12-0{1 + i % 9}T10:00:00+00:00",
                    "weight": 1.0, "scanner_readings": rx})
    return out


def test_a_class_learns_what_its_walls_really_take():
    vs = mat._learning_visits(_points(true_db=9.0), [], frozenset())
    got = mat.learn(vs, _site())
    # Toward the truth (6 dB more than drawn), leaning on the palette: never past it.
    assert set(got["corr"]) == {"interior"} and 3.0 <= got["corr"]["interior"] < 6.0, got
    assert got["rows"]["interior"] >= mat.MIN_ROWS
    same = mat.learn(mat._learning_visits(_points(true_db=3.0), [], frozenset()), _site())
    assert abs(same["corr"].get("interior", 0.0)) < 1.5, same
    # Bounded either way, and leaning on none: a wall drawn at 30 that takes 3 learns no more than CORR_MAX.
    far = mat.learn(mat._learning_visits(_points(true_db=3.0), [], frozenset()), _site(drawn=30.0))
    assert far["corr"]["interior"] == -mat.CORR_MAX
    few = mat.learn(mat._learning_visits(_points(true_db=9.0)[:3], [], frozenset()), _site())
    assert few["corr"] == {} and few["rows"]["interior"] < mat.MIN_ROWS


def test_a_mixed_class_learns_only_what_every_wall_of_it_can_take():
    """Clear glass drawn at 3 dB and low-E at 15 dB are one class, and the low-E really takes 3. The class's correction
    may not take the clear glass below nothing: corrected() stops a wall at 0, and a learning that went on counting the
    whole correction drifted to about -5 dB here. It stops at -3 dB, and every wall then takes its drawn dB plus it."""
    walls = [{"points": [(4.0, 0.0), (4.0, 8.0)], "attenuation_dbm": 3.0, "floor_id": "main", "material": "glass"},
             {"points": [(8.0, 0.0), (8.0, 8.0)], "attenuation_dbm": 15.0, "floor_id": "main", "material": "glass_low_e"}]
    site = _site()
    site.barriers = walls
    assert mat.bounds(site) == {"glass": (-3.0, mat.CORR_MAX)}
    rnd, points = random.Random(11), []
    for i, (x, y) in enumerate((0.75 + 1.5 * a, 0.75 + 1.5 * b) for a in range(8) for b in range(5)):
        rx = []
        for s, (sx, sy) in _RX.items():
            d = math.sqrt((x - sx) ** 2 + (y - sy) ** 2 + 1.4 ** 2)
            loss = 3.0 * (((x - 4.0) * (sx - 4.0) < 0) + ((x - 8.0) * (sx - 8.0) < 0))
            rx.append({"source": s, "mean_rssi": round(-59 - 25 * math.log10(d) - loss + rnd.gauss(0, 1.0), 1)})
        points.append({"id": f"p{i}", "x_m": x, "y_m": y, "floor_id": "main", "label": "spot", "device_id": f"tag{i % 3}",
                       "collected_at": f"2026-12-0{1 + i % 9}T10:00:00+00:00", "weight": 1.0, "scanner_readings": rx})
    got = mat.learn(mat._learning_visits(points, [], frozenset()), site)
    assert got["corr"]["glass"] == -3.0, got
    assert [w["attenuation_dbm"] for w in mat.corrected(walls, got["corr"])] == [0.0, 12.0]
    # A class's heaviest wall is never taken past MAX_DB either.
    heavy = _site()
    heavy.barriers = [{**walls[0], "material": "custom", "attenuation_dbm": 36.0},
                      {**walls[1], "material": "custom", "attenuation_dbm": 45.0}]
    assert mat.bounds(heavy) == {"other": (-mat.CORR_MAX, 0.0)}
    assert [w["attenuation_dbm"] for w in mat.corrected(heavy.barriers, {"other": -2.0})] == [34.0, 43.0]


def test_the_correction_is_used_only_where_held_out_spots_say_clearly_better():
    # Drawn far stronger than it is (12 dB for a stud wall that takes 3): the rooms by it go wrong, and the correction
    # puts them right on spots it never learnt from.
    better = mat.judge(_points(true_db=3.0), _site(drawn=12.0), fj.rooms(_ROOMS))
    assert better["use"] is True and better["why"] == "better", better
    assert better["corr"]["interior"] < -2.0
    assert better["after"]["own"]["loss"] <= better["before"]["own"]["loss"] - fj.MARGIN
    assert better["after"]["own"]["rooms_right"] > better["before"]["own"]["rooms_right"]
    kept = mat.judge(_points(true_db=3.0), _site(), fj.rooms(_ROOMS))
    assert kept["use"] is False and kept["why"] in ("kept", "too_few"), kept
    bare = _site()
    bare.barriers = []
    assert mat.judge(_points(true_db=9.0), bare, fj.rooms(_ROOMS))["why"] == "no_walls"


def test_a_correction_moves_no_drawn_number_and_spares_what_takes_nothing():
    walls = [{"points": [(0, 0), (1, 0)], "attenuation_dbm": 3.0, "material": "stud"},
             {"points": [(0, 0), (1, 0)], "attenuation_dbm": 0.0, "material": "open"},
             {"points": [(0, 0), (1, 0)], "attenuation_dbm": 0.0, "material": "metal"},        # a linked door, open
             {"points": [(0, 0), (1, 0)], "attenuation_dbm": 12.0, "material": "metal"},
             {"points": [(0, 0), (1, 0)], "attenuation_dbm": 6.0, "material": "plaster"}]       # a word not in the list
    before = json.dumps(walls)
    got = mat.corrected(walls, {"interior": 2.5, "metal": -20.0, "other": 1.0})
    assert [b["attenuation_dbm"] for b in got] == [5.5, 0.0, 0.0, 0.0, 7.0]
    assert json.dumps(walls) == before, "the walls given are left alone"
    assert mat.corrected(walls, None) is walls and mat.corrected(walls, {}) is walls
    site = _site()
    assert mat.with_corrections(site, None) is site


def test_only_a_proven_correction_reaches_live_positions_and_only_while_on():
    radio = {"materials": {"use": True, "corr": {"interior": 2.0, "metal": 99, "nope": 1.0, "glass": True}}}
    assert mat.in_use(False, radio) is None
    assert mat.in_use(True, radio) == {"interior": 2.0, "metal": mat.CORR_MAX}
    assert mat.in_use(True, {"materials": {"use": False, "corr": {"interior": 2.0}}}) is None
    assert mat.in_use(True, {}) is None


def test_the_refresh_learns_beside_the_model_only_while_on():
    points = _points(true_db=3.0)
    off = fr.work(points, _site(drawn=12.0), _ROOMS, [], frozenset(), "visits")
    assert "materials" not in off
    on = fr.work(points, _site(drawn=12.0), _ROOMS, [], frozenset(), "visits", materials=True)
    assert on["materials"]["use"] is True and on["materials"]["corr"]["interior"] < -2.0
    # Every kind is judged with the walls live positions will then use: the corrected ones.
    assert on["scores"]["own"]["loss"] < off["scores"]["own"]["loss"]
    # A correction coming into use, or going, is a change for good (fabric_refresh "since").
    assert fr.moved_on({"kind": "x"}, {"kind": "x", "materials": on["materials"]}, False) is True
    assert fr.moved_on({"kind": "x", "materials": on["materials"]}, {"kind": "x", "materials": on["materials"]}, False) is False


def _refresh_house(monkeypatch, walls: list[dict]):
    """A house the radio model is made for by itself (fabric_refresh.watch), the switches in its settings."""
    from unittest.mock import AsyncMock
    from custom_components.padspan_ha import robot_tighten, vacuum_import
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.data = {"points": _points(true_db=3.0), "model": {"path_loss": {}}}
    cs.store = SimpleNamespace(async_save=AsyncMock())
    cs._rf_changes = 0
    positions = {s: {"x_m": x, "y_m": y, "z_m": 2.4, "floor_id": "main"} for s, (x, y) in _RX.items()}
    mdl = SimpleNamespace(scanner_positions_m=lambda: positions, rf_barriers_m=lambda: walls, room_geometry_m=lambda: _ROOMS)
    cs._model = mdl
    settings = SimpleNamespace(data={})
    hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cs, DATA_MODEL: mdl, DATA_SETTINGS: settings}})
    cs.hass = hass

    async def _exec(fn, *a):
        return fn(*a)
    hass.async_add_executor_job = _exec
    h = SimpleNamespace(hass=hass, cal=cs, settings=settings.data, tasks=[], now=1000.0, walls=walls)
    hass.async_create_background_task = lambda coro, name: h.tasks.append(coro)

    def site(src, walls=None, learned=True):        # the walls as drawn (learned=False is what the refresh asks)
        out = _site()
        out.barriers = [{"points": [tuple(p) for p in w["points_m"]], "attenuation_dbm": float(w["attenuation_dbm"]),
                         "floor_id": w["floor_id"], "material": w.get("material")} for w in walls or []]
        return out
    h.coord = SimpleNamespace(hass=hass, spatial_site=site)
    monkeypatch.setattr(fr.time, "monotonic", lambda: h.now)

    async def _none(_hass):
        return []
    monkeypatch.setattr(fr, "_readings", _none)
    monkeypatch.setattr(vacuum_import, "count_event_daily", lambda *_a: None)
    monkeypatch.setattr(robot_tighten, "async_fabric_changed", AsyncMock())

    async def settle(seconds=fr.SETTLE_S + fr.LOOK_S):
        end = h.now + seconds
        while h.now <= end:
            fr.watch(h.coord)
            h.now += 10.0
        n = len(h.tasks)
        while h.tasks:
            await h.tasks.pop(0)
        return n
    h.settle = settle
    return h


async def test_turning_the_wall_correction_off_makes_the_model_again_without_it(monkeypatch):
    wall = {"id": "w", "points_m": [[6.0, 0.0], [6.0, 8.0]], "attenuation_dbm": 12.0, "floor_id": "main", "material": "stud"}
    h = _refresh_house(monkeypatch, [wall])
    h.settings["positioning_wall_materials"] = True
    assert await h.settle(fr.FIRST_S + 120) == 1
    on = dict(h.cal.data["radio"])
    assert on["materials"]["use"] is True and mat.in_use(True, on)["interior"] < -2.0
    assert await h.settle(600) == 0, "nothing changed: not made again"
    # Off: made again, without the correction, and the guesses have changed for good (fabric_refresh "since").
    h.settings["positioning_wall_materials"] = False
    assert await h.settle() == 1
    off = h.cal.data["radio"]
    assert "materials" not in off and off["since"] > on["since"]
    assert off["scores"]["own"]["loss"] > on["scores"]["own"]["loss"], "every kind judged with the walls as drawn again"
    assert await h.settle(600) == 0
    # On again: made again with it.
    h.settings["positioning_wall_materials"] = True
    assert await h.settle() == 1 and h.cal.data["radio"]["materials"]["use"] is True
    # Relabelling a wall while on learns its class again; while off, a material is not what the model is made from.
    wall["material"] = "exterior"
    assert await h.settle() == 1 and set(h.cal.data["radio"]["materials"]["corr"]) == {"exterior"}
    h.settings["positioning_wall_materials"] = False
    assert await h.settle() == 1
    wall["material"] = "stud"
    assert await h.settle(600) == 0


async def test_the_switches_alone_make_the_model_again(monkeypatch):
    """No wall at all: turning the correction off or on changes no wall, and is still a making (the test's verdict is
    kept exactly while on). Innermost rooms change the rooms spots are judged in: a making each way."""
    h = _refresh_house(monkeypatch, [])
    assert await h.settle(fr.FIRST_S + 120) == 1 and "materials" not in h.cal.data["radio"]
    h.settings["positioning_wall_materials"] = True
    assert await h.settle() == 1 and h.cal.data["radio"]["materials"]["why"] == "no_walls"
    h.settings["positioning_wall_materials"] = False
    assert await h.settle() == 1 and "materials" not in h.cal.data["radio"]
    h.settings["positioning_innermost_room"] = True
    assert await h.settle() == 1
    h.settings["positioning_innermost_room"] = False
    assert await h.settle() == 1
    assert await h.settle(600) == 0


def test_with_both_switches_off_the_model_is_made_from_what_it_always_was():
    import hashlib
    pos = {"a": {"x_m": 1, "y_m": 2, "z_m": 2.4, "floor_id": "main"}}
    walls = [{"id": "w", "points_m": [[0, 0], [1, 0]], "attenuation_dbm": 3.0, "floor_id": "main", "material": "stud"}]
    mdl = SimpleNamespace(scanner_positions_m=lambda: pos, rf_barriers_m=lambda: walls)
    before = hashlib.sha1(repr(([("a", (1, 2, 2.4, "main"))], [repr(("w", [[0, 0], [1, 0]], 3.0, "main"))], [])).encode())
    assert fr._geo_hash(mdl, frozenset()) == before.hexdigest()[:12], "no house is made again by the upgrade"  # noqa: SLF001
    on = fr._geo_hash(mdl, frozenset(), materials=True)  # noqa: SLF001
    walls[0]["material"] = "glass"
    assert fr._geo_hash(mdl, frozenset(), materials=True) != on  # noqa: SLF001
    assert fr._geo_hash(mdl, frozenset()) == before.hexdigest()[:12]  # noqa: SLF001
    assert fr._geo_hash(mdl, frozenset(), innermost=True) != fr._geo_hash(mdl, frozenset())  # noqa: SLF001


def _real_house(settings: dict, radio: dict):
    """A coordinator over a real ModelStore and FabricStore: a bedroom with its closet drawn inside it after it, a back
    deck, one stud wall, a receiver on the deck; the calibration store holding `radio` (fabric_refresh.radio)."""
    from unittest.mock import AsyncMock
    from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DATA_MODEL
    from custom_components.padspan_ha.fabric_store import FabricStore
    from custom_components.padspan_ha.model_store import ModelStore
    from tests.test_poll_level import make_coordinator
    fab = FabricStore.__new__(FabricStore)
    fab.store = AsyncMock()
    fab.data = {"floors": {"main": {"rooms": {"Bedroom": {**_poly(0, 0, 5, 4), "revision": 1},
                                              "Closet": {**_poly(3, 2.5, 5, 4), "revision": 1},
                                              "Back Deck": {**_poly(5, 0, 9, 4), "revision": 1}}, "committed": True}},
                "scanner_positions_m": {"rx_bed": {"x_m": 1, "y_m": 1, "z_m": 2.4, "floor_id": "main"},
                                        "rx_deck": {"x_m": 7, "y_m": 2, "z_m": 2.4, "floor_id": "main"}},
                "rf_barriers_m": [{"id": "w1", "name": "Wall", "material": "stud", "attenuation_dbm": 3.0, "floor_id": "main",
                                   "points_m": [[5, 0], [5, 4]]}],
                "beacon_positions_m": {}, "light_positions_m": {}, "history": []}
    mdl = ModelStore.__new__(ModelStore)
    mdl.store = AsyncMock()
    mdl.data = {"floors": [{"id": "main", "name": "Main"}], "room_meta": {}}
    mdl.fabric = fab
    coord = make_coordinator(settings)
    cal = MagicMock()
    cal.data = {"points": [], "radio": radio}
    coord.hass.data[DOMAIN].update({DATA_MODEL: mdl, DATA_FABRIC: fab, DATA_CALIBRATION: cal})
    return coord, mdl


def test_a_poll_on_a_real_house_uses_the_proven_correction_and_the_rooms_rules():
    from tests.test_poll_level import run_poll, snapshot
    radio = {"materials": {"use": True, "corr": {"interior": 2.0}}}
    on = {k: True for k in _SWITCHES}
    coord, mdl = _real_house(on, radio)
    run_poll(coord, snapshot([]))
    assert coord._wall_fix == {"interior": 2.0} and coord._rf_barriers[0]["attenuation_dbm"] == 5.0
    assert coord._innermost is True and coord._room_at(mdl, 4, 3, "main") == "Closet"
    assert coord._outdoor_rooms == frozenset({"Back Deck"})
    assert mdl.fabric.data["rf_barriers_m"][0]["attenuation_dbm"] == 3.0, "nothing drawn changes"
    # Off: the same house as it always was, whatever the calibration store still holds.
    coord, mdl = _real_house({}, radio)
    run_poll(coord, snapshot([]))
    assert coord._wall_fix is None and coord._rf_barriers[0]["attenuation_dbm"] == 3.0
    assert coord._room_at(mdl, 4, 3, "main") == "Bedroom" and coord._outdoor_rooms == frozenset()
    # On, but not proven: the walls as drawn.
    coord, _mdl = _real_house(on, {"materials": {"use": False, "corr": {"interior": 2.0}}})
    run_poll(coord, snapshot([]))
    assert coord._wall_fix is None and coord._rf_barriers[0]["attenuation_dbm"] == 3.0


def test_spatial_site_keeps_the_drawn_numbers_while_off():
    coord = SimpleNamespace(hass=SimpleNamespace(data={DOMAIN: {}}), _rf_barriers=[], _scanner_positions={}, _floor_stack_idx={},
                            _scanner_abs_z={}, _scanner_heights={}, _floor_bases={}, _max_range_m=30.0, _wall_fix=None)
    walls = [{"points_m": [[0, 0], [1, 0]], "attenuation_dbm": 12, "material": "metal", "floor_id": "main"}]
    site = PresenceCoordinator.spatial_site(coord, [], walls=walls)
    assert site.barriers == [{"points": [(0.0, 0.0), (1.0, 0.0)], "attenuation_dbm": 12.0, "floor_id": "main", "material": "metal"}]
    coord._wall_fix = {"metal": -4.0}
    assert PresenceCoordinator.spatial_site(coord, [], walls=walls).barriers[0]["attenuation_dbm"] == 8.0
    assert PresenceCoordinator.spatial_site(coord, [], walls=walls, learned=False).barriers[0]["attenuation_dbm"] == 12.0


# ═══ The switches and the report ════════════════════════════════════════════

def test_three_switches_off_by_default_declared_and_admin_only_under_enhanced_security():
    from tests.test_enhanced_security import _set
    from custom_components.padspan_ha import ws_settings as WS
    for key in _SWITCHES:
        assert DEFAULT_SETTINGS[key] is False
        assert key not in WS._EVERYONE_KEYS  # noqa: SLF001
        data, conn = _set(True, False, **{key: True})
        assert conn.send_error.call_args.args[1] == "admin_only" and data.get(key) is not True
        data, conn = _set(False, False, **{key: True})
        conn.send_error.assert_not_called()
        assert data[key] is True
    js = (_WWW / "views" / "settings.js").read_text(encoding="utf-8")
    for key in _SWITCHES:
        assert f'["{key}", t(' in js
    assert all(T._FEATURE_ON_ONLY[k] for k in _SWITCHES)  # noqa: SLF001


def test_the_report_words_are_closed_and_name_nothing():
    h = MagicMock()
    h.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"telemetry_enabled": True})}}
    new = T.ROOM_RULES_EVENTS | T.WALL_FIX_EVENTS
    for name in sorted(new):
        assert re.fullmatch(r"[a-z_]+:[a-z_]+", name) and T.event_allowed(name) and T.bump(h, name), name
    for bad in ("room_rules:Bedroom", "wall_fix:metal_-8", "wall_fix:kitchen_up", "room_rules:"):
        assert not T.event_allowed(bad), bad
    assert T.wall_fix_words({"why": "kept", "corr": {"metal": -8.0, "interior": 0.4, "glass": 2.0, "x": 9, "other": True}}) == \
        ["wall_fix:kept", "wall_fix:glass_up", "wall_fix:interior_flat", "wall_fix:metal_down_big"]
    assert [T.wall_fix_band(d) for d in (-8, -4, -2, -1, 0, 0.99, 1, 3.9, 4, 8)] == \
        ["down_big", "down_big", "down", "down", "flat", "flat", "up", "up", "up_big", "up_big"]
    model = MagicMock()
    model.room_geometry_m.return_value = _NESTED
    model.outdoor_rooms.return_value = PR.outdoor_rooms(_HOUSE, _META, _FLOORS, _ELEV)
    env = T._rooms_and_walls(model, [{"material": "metal"}, {"material": "open"}, {"material": "stud"}, {"material": "stud"},  # noqa: SLF001
                                     {"material": "wood"}, {}])
    assert env == {"wall_classes": {"metal": 1, "open": 1, "interior": 2, "other": 2}, "nested_rooms": 1,
                   "outdoor_rooms": {"open": 2, "covered": 1}}
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "usage": {n: 1 for n in new},
                        "env": env})


def test_the_install_base_and_the_summary_name_every_word():
    ib = (_WWW / "views" / "installbase.js").read_text(encoding="utf-8")
    for w in T.ROOM_RULES_WORDS + T.WALL_FIX_VERDICTS:
        prefix = "room_rules" if w in T.ROOM_RULES_WORDS else "wall_fix"
        assert f'"{prefix}:{w}":' in ib, w
    assert all(f'["{c}", ' in ib for c in T.WALL_FIX_CLASSES) and all(f'["{b}", ' in ib for b in T.WALL_FIX_BANDS)
    for feat in ("innermost_room", "outdoor_rooms", "wall_materials"):
        assert f"{feat}: " in ib
    for field in ("wall_classes", "nested_rooms", "outdoor_rooms"):
        assert f"{field}: " in ib
    import importlib.util
    path = _ROOT / "server" / "telemetry_summary.py"
    if not path.is_file():
        pytest.skip("no server/ in this tree")
    spec = importlib.util.spec_from_file_location("telemetry_summary", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    latest = {"a": {"features": {"wall_materials": True}, "env": {"wall_classes": {"metal": 4}, "nested_rooms": 1,
                                                                    "outdoor_rooms": {"open": 1}}}}
    text = "\n".join(mod.room_rules_section(latest, [{"install_id": "a", "usage": {"wall_fix:kept": 1, "room_rules:walls_used": 2}}]))
    assert "learns what each kind of wall costs: on in 1 installs" in text and "wall_fix:kept" in text and "metal 4" in text
    assert "room_rules_section(latest, reports)" in path.read_text(encoding="utf-8")
