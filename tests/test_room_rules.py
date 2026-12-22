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
                        _coverage_stamp=None, _coverage_floor=None, _coverage_floor_src="")
    c._indoor_only = PresenceCoordinator._indoor_only
    return c


def test_the_coverage_floor_is_learnt_from_indoor_spots_only_while_on(monkeypatch):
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
    PresenceCoordinator._refresh_coverage_floor(on, model, {"a": "main"})
    assert on._coverage_floor == -60.0 and on._coverage_floor_src == "measured:40pts"
    # With an Outside floor the rule ran before as well, its floor dragged down by the deck's spots.
    model.room_geometry_m.return_value = {**_HOUSE, "Shed": _HOUSE["Shed"]}
    was = _cov_coord(frozenset(), points)
    PresenceCoordinator._refresh_coverage_floor(was, model, {"a": "main", "z": "outside"})
    assert was._coverage_floor < -60.0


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
    assert [mat.floor_db(w) for w in ("floor_wood", "floor_slab", "floor_ducts", "carpet")] == [5.0, 10.0, 14.0, None]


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


def test_spatial_site_keeps_the_drawn_numbers_while_off():
    coord = SimpleNamespace(hass=SimpleNamespace(data={DOMAIN: {}}), _rf_barriers=[], _scanner_positions={}, _floor_stack_idx={},
                            _scanner_abs_z={}, _floor_bases={}, _max_range_m=30.0, _wall_fix=None)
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
