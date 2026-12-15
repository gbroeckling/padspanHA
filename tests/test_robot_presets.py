"""Cleaning presets of PadSpan's rooms (robot_presets.py; robot_driver_plan §14, §16; robot contracts §2.2, §7, §20
and §24): what is stored, which of the robot's own rooms each PadSpan room is, and the zones a room
becomes in the robot's map frame when the robot has no room of its own for it.

The zone geometry is checked on a made-up floor through the owner's P10 fit (180°, not mirrored, mm; the transform
test_robot_driver.py already turns round), and through a quarter turn in centimetres, as a fit onto a floor can be.
"""

from __future__ import annotations

import asyncio
import math
import re

import pytest
import voluptuous as vol

from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import subzones
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from tests.test_vacuum_run import _Valetudo, _house_with, _ws

P10 = [-0.001, 0.0, 7.12, 0.0, 0.001, -6.27]      # robot mm → world m: x_m = 7.12 − x_mm/1000, y_m = y_mm/1000 − 6.27
QUARTER = [0.0, -0.01, 5.0, 0.01, 0.0, 0.0]       # robot cm → world m, turned a quarter


def _poly(*pts, floor="main"):
    return {"type": "poly", "points_m": [list(p) for p in pts], "floor_id": floor}


def _rect(x0, y0, x1, y1, floor="main"):
    return _poly((x0, y0), (x1, y0), (x1, y1), (x0, y1), floor=floor)


# A made-up floor: two rooms side by side, an L-shaped one below them, a closet too small for a zone once kept clear
# of its neighbours, a round nook, and a room upstairs.
ROOMS = {
    "Hall": _rect(0, 0, 4, 3),
    "Kitchen": _rect(4, 0, 8, 3),
    "Den": _poly((0, 3), (6, 3), (6, 5), (3, 5), (3, 7), (0, 7)),
    "Closet": _rect(6, 3, 6.4, 3.4),
    "Nook": {"type": "circle", "cx_m": 7.2, "cy_m": 5.2, "r_m": 0.9, "floor_id": "main"},
    "Office": _rect(0, 0, 3, 3, floor="upper"),
}
MAIN = rp.floor_rooms(ROOMS, "main")
LINK = {"map_id": "m1", "floor_id": "main", "format": "attrs", "to_m": P10, "dock": {"x_m": 7.12, "y_m": -6.27}}


def _world(rect, to_m=P10):
    """A rectangle's corners in world metres."""
    x1, y1, x2, y2 = rect
    return [vi._apply(to_m, x, y) for x, y in ((x1, y1), (x2, y1), (x2, y2), (x1, y2))]


def _inside(rect, name, to_m=P10, slack=0.0):
    """Every corner in the room (at most `slack` outside its edge)."""
    return all(subzones.depth_m(ROOMS[name], x, y) >= -slack for x, y in _world(rect, to_m))


def _clear(rect, name, to_m=P10, gap=rp.ZONE_MARGIN_M - 0.03):
    """The rectangle keeps `gap` from every other room of its floor (sampled along its edges and inside)."""
    xs = [rect[0] + (rect[2] - rect[0]) * k / 10 for k in range(11)]
    ys = [rect[1] + (rect[3] - rect[1]) * k / 10 for k in range(11)]
    for x in xs:
        for y in ys:
            wx, wy = vi._apply(to_m, x, y)
            for other, g in MAIN.items():
                if other != name and subzones.depth_m(g, wx, wy) > -gap:
                    return False
    return True


def _area_m2(rect, to_m=P10):
    m = math.sqrt(abs(to_m[0] * to_m[4] - to_m[1] * to_m[3]))
    return (rect[2] - rect[0]) * (rect[3] - rect[1]) * m * m


# ── zones from PadSpan's rooms ──────────────────────────────────────────────

def test_a_rectangular_room_is_one_zone_pulled_in_only_from_its_neighbours():
    rects = rp.room_zones(MAIN, "Hall", P10)
    assert len(rects) == 1
    (r,) = rects
    assert r[0] < r[2] and r[1] < r[3] and all(isinstance(v, int) for v in r)
    assert _inside(r, "Hall") and _clear(r, "Hall")
    xs, ys = [p[0] for p in _world(r)], [p[1] for p in _world(r)]
    # Its outer walls (x 0, y 0) are cleaned up to; the Kitchen (x 4) and the Den (y 3) are kept 150 mm off.
    assert min(xs) == pytest.approx(0.0, abs=0.06) and min(ys) == pytest.approx(0.0, abs=0.06)
    assert max(xs) == pytest.approx(4 - rp.ZONE_MARGIN_M, abs=0.06)
    assert max(ys) == pytest.approx(3 - rp.ZONE_MARGIN_M, abs=0.06)
    # In the P10's own frame: millimetres, x falling as the house's x rises (its 180° turn).
    assert r == pytest.approx([3270, 6270, 7120, 9120], abs=60)


def test_an_l_shaped_room_is_two_zones_each_inside_it_and_clear_of_the_rest():
    rects = rp.room_zones(MAIN, "Den", P10)
    assert len(rects) == 2
    assert all(_inside(r, "Den") and _clear(r, "Den") for r in rects)
    # Together they cover the room but for the strips kept off the Hall, the Kitchen, the closet and the edges' grid.
    den = 6 * 2 + 3 * 2
    assert sum(_area_m2(r) for r in rects) > 0.8 * den
    assert _area_m2(rects[0]) >= _area_m2(rects[1])                # the largest first


def test_a_room_too_small_once_kept_clear_of_its_neighbours_has_no_zone():
    assert rp.room_zones(MAIN, "Closet", P10) == []


def test_a_round_room_and_another_floor():
    rects = rp.room_zones(MAIN, "Nook", P10)
    assert rects and all(_inside(r, "Nook", slack=0.05) for r in rects)
    # Rooms on another floor are no neighbours: the Office upstairs lies over the Hall and changes nothing.
    assert "Office" not in MAIN and _plan(["Hall"])["rects"] == rp.room_zones(MAIN, "Hall", P10)


def test_a_fit_turned_a_quarter_still_gives_rectangles_in_the_robots_frame():
    rects = rp.room_zones(MAIN, "Kitchen", QUARTER)
    assert len(rects) == 1 and _inside(rects[0], "Kitchen", QUARTER) and _clear(rects[0], "Kitchen", QUARTER)
    assert _area_m2(rects[0], QUARTER) == pytest.approx((4 - 0.15) * (3 - 0.15), rel=0.06)


def test_a_link_that_cannot_be_turned_round_is_refused():
    with pytest.raises(vi.VacuumImportError):
        rp.room_zones(MAIN, "Hall", [1, 2, 0, 2, 4, 0])


def test_the_zones_of_one_clean_fit_what_the_robot_takes():
    a, b, c = [[0, 0, 10, 10], [0, 0, 5, 5]], [[0, 0, 8, 8]], [[0, 0, 9, 9], [0, 0, 7, 7], [0, 0, 1, 1]]
    assert rp.fit_zones([a, b], 4) == a + b
    # Each room its largest first; then the largest of the rest.
    assert rp.fit_zones([a, b, c], 4) == [a[0], b[0], c[0], c[1]]
    assert rp.fit_zones([a, b, c, b], 4) == [a[0], b[0], c[0], b[0]]
    assert rp.fit_zones([b] * 5, 4) is None


# ── the robot's own rooms ───────────────────────────────────────────────────

def test_each_robot_room_is_the_padspan_room_the_link_matched_else_the_one_of_its_name():
    segs = [{"id": "16", "name": "Room 16"}, {"id": "17", "name": "kitchen "}, {"id": "18", "name": "Study"},
            {"id": "19", "name": "Hall"}]
    lk = {**LINK, "room_match": [{"segment_id": "16", "robot_name": "Room 16", "room": "Den"},
                                 {"segment_id": "19", "robot_name": "Hall", "room": "Office"}]}   # upstairs: not here
    assert rp.segment_rooms(segs, lk, ROOMS) == [
        {"id": "16", "name": "Room 16", "room": "Den"}, {"id": "17", "name": "kitchen ", "room": "Kitchen"},
        {"id": "18", "name": "Study", "room": ""}, {"id": "19", "name": "Hall", "room": "Hall"}]
    # The id a map import gave a robot room (Roborock's "{map}_{id}" drops its map, RobotDriver.segment_key).
    got = rp.segment_rooms([{"id": "1_16", "name": "Room 16"}], lk, ROOMS, key=lambda i: re.sub(r"^\d+_", "", i))
    assert got[0]["room"] == "Den"
    assert rp.segment_rooms(segs, None, ROOMS)[1]["room"] == "" and rp.segment_rooms(None, lk, ROOMS) == []


def test_after_a_hand_split_the_imports_matches_never_reach_the_new_rooms():
    """Brief 2026-12-05 item 12: after a split in the robot's own app the link still holds the import's matches (its
    rooms 5 and 6, gone now; 11 and 12 new, unnamed). Nothing of 5 or 6 reaches 11 or 12; a room of a name takes it."""
    lk = {**LINK, "room_match": [{"segment_id": "5", "robot_name": "Kitchen", "room": "Kitchen"},
                                 {"segment_id": "6", "robot_name": "Den", "room": "Den"},
                                 {"segment_id": "7", "robot_name": "Hall", "room": "Hall"}],
          "robot_rooms": {"5": [6.0, 1.5], "6": [2.0, 5.0], "7": [2.0, 1.5]}}
    now = [{"id": "7", "name": "Hall"}, {"id": "11", "name": ""}, {"id": "12", "name": "Room 12"},
           {"id": "13", "name": "Kitchen"}]
    assert [(s["id"], s["room"]) for s in rp.segment_rooms(now, lk, ROOMS)] == [
        ("7", "Hall"), ("11", ""), ("12", ""), ("13", "Kitchen")]
    # One half keeping the old id under a new name: the match no longer describes it.
    assert rp.segment_rooms([{"id": "5", "name": "Room 5"}], lk, ROOMS)[0]["room"] == ""


def test_a_match_counts_only_while_it_still_describes_that_robot_room():
    # The link's import matched 16 (the robot's "Kitchen") to the Kitchen and 17 ("Hall") to the Hall. The robot's
    # rooms renumbered since, 16 and 17 swapped (review 2026-12-03): each takes the room of its name now, never the
    # other's match.
    lk = {**LINK, "room_match": [{"segment_id": "16", "robot_name": "Kitchen", "room": "Kitchen"},
                                 {"segment_id": "17", "robot_name": "Hall", "room": "Hall"},
                                 {"segment_id": "18", "robot_name": "Room 18", "room": "Den"}]}
    now = [{"id": "16", "name": "Hall"}, {"id": "17", "name": "Kitchen"}, {"id": "18", "name": ""},
           {"id": "19", "name": "Pantry"}]
    assert [s["room"] for s in rp.segment_rooms(now, lk, ROOMS)] == ["Hall", "Kitchen", "Den", ""]
    # Renamed to a name of no PadSpan room: none, rather than the match's.
    assert rp.segment_rooms([{"id": "16", "name": "Laundry"}], lk, ROOMS)[0]["room"] == ""
    # Another of its maps (RobotDriver.links_map_now false): no match at all, the names alone.
    assert [s["room"] for s in rp.segment_rooms(now[:3], lk, ROOMS, same_map=False)] == ["Hall", "Kitchen", ""]
    # A saved preset's rooms, as saved (not the robot's now): the match as it is.
    saved = [{"id": "16", "name": ""}, {"id": "17", "name": ""}]
    assert [s["room"] for s in rp.segment_rooms(saved, lk, ROOMS, current=False)] == ["Kitchen", "Hall"]


# ── how a preset cleans ─────────────────────────────────────────────────────

def _plan(rooms, segs=None, *, can_rooms=True, can_zones=True, lk=LINK, frames=("attrs",), most=4):
    return rp.plan_clean({"id": "p_000001", "name": "x", "rooms": rooms}, lk, ROOMS,
                         rp.segment_rooms(segs, lk, ROOMS) if segs else None,
                         can_rooms=can_rooms, can_zones=can_zones, frames=frames, most=most)


SEGS = [{"id": "3", "name": "Hall"}, {"id": "5", "name": "Kitchen"}, {"id": "6", "name": "Kitchen"}]


def test_a_preset_cleans_the_robots_own_rooms_when_every_room_has_one():
    assert _plan(["Kitchen", "Hall"], SEGS) == {"how": "rooms", "ids": ["5", "6", "3"]}


def test_else_it_cleans_zones_from_padspans_rooms():
    # The Den has no robot room: the whole preset goes as zones (one clean cannot be both).
    got = _plan(["Hall", "Den"], SEGS)
    assert got["how"] == "zones" and len(got["rects"]) == 3
    assert _inside(got["rects"][0], "Hall") and all(_inside(r, "Den") for r in got["rects"][1:])
    # No robot rooms at all (the owner's P10: an unsaved map, map_count 0), or a robot that cleans none of its own.
    assert _plan(["Hall"])["how"] == "zones" and _plan(["Hall"], SEGS, can_rooms=False)["how"] == "zones"


@pytest.mark.parametrize("kw, rooms, code", [
    ({"lk": None}, ["Hall"], "no_map"),
    ({"lk": {**LINK, "to_m": [1, 2]}}, ["Hall"], "no_map"),
    ({}, ["Hall", "Pantry"], "preset_stale"),                    # renamed or gone
    ({}, ["Office"], "preset_stale"),                            # upstairs, the robot's map is on the main floor
    ({}, [], "preset_stale"),
    ({"can_zones": False}, ["Den"], "not_supported"),
    ({"frames": ("valetudo",)}, ["Den"], "not_supported"),       # the link's units are not the ones it cleans zones in
    ({}, ["Closet"], "no_zones"),
    ({"most": 2}, ["Hall", "Kitchen", "Nook"], "too_many_zones"),
])
def test_what_a_preset_cannot_do_is_said(kw, rooms, code):
    with pytest.raises(vr.RunRefused) as got:
        _plan(rooms, **kw)
    assert got.value.code == code


def _plan_segs(ids, segs=SEGS, **kw):
    kw = {"can_rooms": True, "can_zones": True, "frames": ("attrs",), "most": 4, **kw}
    return rp.plan_clean({"id": "p_000003", "name": "x", "segments": [{"id": i, "name": ""} for i in ids]}, LINK,
                         ROOMS, rp.segment_rooms(segs, LINK, ROOMS) if segs is not None else None, **kw)


def test_a_preset_of_the_robots_own_rooms_is_cleaned_as_it_is():
    # The editor's kind while the robot's map has rooms of its own (contracts §20.1): its ids, in its order.
    assert _plan_segs(["6", "3"]) == {"how": "rooms", "ids": ["6", "3"]}
    for ids, segs, kw, code in ((["6", "9"], SEGS, {}, "preset_stale"),       # a room the robot no longer has
                                ([], SEGS, {}, "preset_stale"),
                                (["6"], None, {}, "not_supported"),            # its rooms not known
                                (["6"], SEGS, {"can_rooms": False}, "not_supported")):
        with pytest.raises(vr.RunRefused) as got:
            _plan_segs(ids, segs, **kw)
        assert got.value.code == code, (ids, kw)


def test_a_saved_robot_room_is_held_to_its_name_and_floor_once_saved_with_them():
    """Brief 2026-12-05 item 7: a preset saved since 2026-12-06 holds each robot room's name and floor (None where the
    robot gives none); a start refuses it preset_stale once the room of that id is another."""
    def plan(saved, now):
        return rp.plan_clean({"id": "p_000004", "name": "x", "segments": [saved]}, LINK, ROOMS,
                             rp.segment_rooms([now], LINK, ROOMS), can_rooms=True, can_zones=True,
                             frames=("attrs",), most=4)
    unnamed = {"id": "3", "name": "Room 3", "area": 12.0}
    for now, why in (({"id": "3", "name": "", "area": 12.4}, "unnamed either way, a little more floor"),
                     ({"id": "3", "name": "room 3 ", "area": 9.1}, "24 % less"),
                     ({"id": "3", "name": "Room 3"}, "no floor now: its name alone"),
                     ({"id": "3", "name": "Kitchen", "area": 12.0}, "named since, the same floor: renamed")):
        assert plan(unnamed, now) == {"how": "rooms", "ids": ["3"]}, why
    for now, why in (({"id": "3", "name": "", "area": 6.0}, "split, unnamed"),
                     ({"id": "3", "name": "Room 3", "area": 24.5}, "joined"),
                     ({"id": "3", "name": "Room 3", "area": 4.2}, "a new map's room 3")):
        with pytest.raises(vr.RunRefused) as got:
            plan(unnamed, now)
        assert got.value.code == "preset_stale", why
    # A named room split loses its name (Valetudo); a small room's floor moves by less than ROOM_AREA_M2.
    assert rp.room_changed({"id": "4", "name": "Pantry", "area": 1.2}, {"id": "4", "name": "", "area": 0.6})
    assert not rp.room_changed({"id": "4", "name": "Pantry", "area": 1.2}, {"id": "4", "name": "Pantry", "area": 1.6})
    # Renamed (the robot's app, Valetudo, PadSpan's Name the rooms): the same floor under another name is that room.
    # Its name gone is a split or a join, whatever the floor: a small room split off a big one moves it little.
    assert not rp.room_changed({"id": "9", "name": "Kitchen", "area": 20.0}, {"id": "9", "name": "Kitchen + pantry", "area": 20.0})
    assert rp.room_changed({"id": "9", "name": "Kitchen", "area": 20.0}, {"id": "9", "name": "", "area": 17.0})
    assert rp.room_changed({"id": "9", "name": "Kitchen", "area": 20.0}, {"id": "9", "name": "Room 9", "area": 20.0})
    # A robot that gives no floor (Home Assistant's rooms): its name alone.
    assert not rp.room_changed({"id": "5", "name": "Den", "area": None}, {"id": "5", "name": "den", "area": 30.0})
    assert rp.room_changed({"id": "5", "name": "Den", "area": None}, {"id": "5", "name": "Office"})
    # Saved before (no "area"): its id alone, as it always was.
    assert not rp.room_changed({"id": "3", "name": "Kitchen"}, {"id": "3", "name": "", "area": 2.0})
    assert _plan_segs(["3"], [{"id": "3", "name": "Den"}]) == {"how": "rooms", "ids": ["3"]}
    assert rp.holds_area({"segments": [{"id": "3", "area": 12.0}]})
    assert not rp.holds_area({"segments": [{"id": "3", "area": None}]}) and not rp.holds_area({"rooms": ["Den"]})


def test_a_valetudo_maps_rooms_carry_their_floor():
    """vacuum_run.segments_of: the metaData.area Valetudo gives every layer (cm²), else its pixels counted."""
    vmap = {"pixelSize": 5, "layers": [
        {"type": "segment", "metaData": {"segmentId": "16", "name": "Kitchen", "area": 158000}, "compressedPixels": [0, 0, 1]},
        {"type": "segment", "metaData": {"segmentId": 17}, "compressedPixels": [0, 0, 40, 0, 1, 40]},
        {"type": "segment", "metaData": {"segmentId": "18", "area": "lots"}},
        {"type": "floor", "compressedPixels": [0, 0, 3]}]}
    assert vr.segments_of(vmap) == [{"id": "16", "name": "Kitchen", "area": 15.8},
                                    {"id": "17", "name": "Room 17", "area": 0.2},
                                    {"id": "18", "name": "Room 18", "area": None}]


# ── what is stored ──────────────────────────────────────────────────────────

def test_presets_keep_their_ids_draw_new_ones_and_list_a_room_once():
    got = rp.normalise([{"id": "p_1a2b3c", "name": "  Kitchen + hall ", "rooms": ["Kitchen", " Hall", "Kitchen"]},
                        {"id": "p_1a2b3c", "name": "Again", "rooms": ["Den"]},            # an id given twice
                        {"id": "kitchen", "name": "Mine", "rooms": ["Den"]},              # not one of ours
                        {"name": "New", "segments": [{"id": "16", "name": "Kitchen"}, {"id": "16", "name": ""},
                                                     {"id": "17", "name": ""}]}])
    assert got[0] == {"id": "p_1a2b3c", "name": "Kitchen + hall", "rooms": ["Kitchen", "Hall"]}
    assert got[3]["segments"] == [{"id": "16", "name": ""}, {"id": "17", "name": ""}] and "rooms" not in got[3]
    ids = [p["id"] for p in got]
    assert len(set(ids)) == 4 and all(rp.PRESET_ID.match(i) for i in ids)
    assert [rp.size(p) for p in got] == [2, 1, 1, 2]


def test_a_robot_rooms_floor_is_kept_where_the_card_sent_one():
    """Since 2026-12-06 the card's editor sends each robot room's floor (null where the robot gives none); a preset
    saved before is sent back without one and stays so (brief 2026-12-05 item 7)."""
    got = rp.normalise([{"name": "New", "segments": [{"id": "16", "name": "Kitchen", "area": 15.804},
                                                     {"id": 17, "name": "", "area": None}]},
                        {"id": "p_1a2b3c", "name": "Old", "segments": [{"id": "16", "name": "Kitchen"}]}])
    assert got[0]["segments"] == [{"id": "16", "name": "Kitchen", "area": 15.8}, {"id": "17", "name": "", "area": None}]
    assert got[1]["segments"] == [{"id": "16", "name": "Kitchen"}]


def _field(name):
    for key, validator in wsv.ws_vacuum_robot_set.ws_schema.items():
        if str(getattr(key, "schema", key)) == name:
            return vol.Schema(validator)
    raise AssertionError(name)


def _ok(value) -> bool:
    try:
        _field("presets")(value)
    except vol.Invalid:
        return False
    return True


def test_the_schema_bounds_the_presets():
    one = {"name": "Kitchen + hall", "rooms": ["Kitchen", "Hall"]}
    own = {"name": "Kitchen + hall", "segments": [{"id": 16, "name": "Kitchen"}, {"id": "17"}]}
    assert _ok([]) and _ok([one] * 6 + [own] * 6) and _ok([{**one, "id": "p_1a2b3c"}])
    assert _ok([{"name": "n" * 40, "rooms": ["é" * 60] * 40}])
    # A Valetudo robot's ids are any text: its mock robot's "foo_id" and a 36-character uuid.
    assert _ok([{"name": "x", "segments": [{"id": "foo_id"}, {"id": "6d5e8b2f-5a0c-4c2e-9f3a-1b2c3d4e5f60"}]}])
    # A robot room's floor (brief 2026-12-05 item 7): m², or null where the robot gives none.
    assert _ok([{"name": "x", "segments": [{"id": "16", "name": "Kitchen", "area": 15.8}, {"id": "17", "area": None},
                                           {"id": "18", "area": 0}]}])
    for area in (True, "lots", -1, 10001, float("nan"), float("inf"), [1]):
        assert not _ok([{"name": "x", "segments": [{"id": "16", "area": area}]}]), area
    for bad in ([one] * 13, [{"name": "", "rooms": ["Kitchen"]}], [{"name": "n" * 41, "rooms": ["Kitchen"]}],
                [{"name": "x", "rooms": []}], [{"name": "x", "rooms": ["r"] * 41}], [{"name": "x", "rooms": [""]}],
                [{"name": "x", "rooms": ["a\x00b"]}], [{"name": "x", "rooms": ["r" * 61]}], [{"name": "x"}],
                [{"name": "x", "rooms": ["Kitchen"], "segments": [{"id": "1"}]}],          # both kinds
                [{"name": "x", "segments": []}], [{"name": "x", "segments": [{"id": ""}]}],
                [{"name": "x", "segments": [{"id": "i" * 41}]}], [{"name": "x", "segments": [{"name": "Kitchen"}]}],
                "Kitchen"):
        assert not _ok(bad), bad


def test_an_administrator_saves_the_whole_list_and_the_robot_is_sent_nothing(monkeypatch):
    rob = _Valetudo()
    h, vs, _cal, _ = _house_with(monkeypatch, rob)
    r = asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, presets=[{"name": "Kitchen + hall", "rooms": ["Kitchen", "Hall"]}]))
    sent = lambda: [e for e in rob.log if e[0] != "GET"]      # the answer reads its state, as every robot_set does
    assert r.error is None and sent() == []
    (p,) = vs.data["robot"]["presets"]
    assert p["name"] == "Kitchen + hall" and p["rooms"] == ["Kitchen", "Hall"] and rp.PRESET_ID.match(p["id"])
    assert r.result["presets"]["list"] == [p]
    # Saved again with its id, the id stays; an empty list takes them all away.
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, presets=[{**p, "name": "Downstairs"}]))
    assert vs.data["robot"]["presets"] == [{**p, "name": "Downstairs"}]
    asyncio.run(_ws(wsv.ws_vacuum_robot_set, h, presets=[]))
    assert vs.data["robot"]["presets"] == [] and sent() == []


def test_no_preset_is_stored_until_one_is_saved():
    assert "presets" not in vi._default_data()["robot"]


# ── the Atlas's room buttons (the owner, 2026-12-03: "Card lists every room itself") ──

def _ids(rooms):
    return [(r["id"], r["name"]) for r in rooms]


def test_the_robots_own_rooms_each_by_the_room_it_is_else_its_own_name_sorted():
    segs = [{"id": "7", "name": "living Room", "room": "Den"}, {"id": "3", "name": "", "room": "Hall"},
            {"id": "9", "name": "", "room": ""}, {"id": "1", "name": "  ", "room": "Kitchen"},
            {"id": "4", "name": "Bedroom Closet", "room": ""}]
    got = rp.room_presets(segs, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None, scope="Map 1")
    # The PadSpan room it is first, as the card's preset editor names it, else its own name; with neither (segment 9)
    # left out; by name, whatever the case. Its id: the kind, its map, its id, its own name and that label.
    assert _ids(got) == [("room:s:Map%201:4:Bedroom%20Closet:Bedroom%20Closet", "Bedroom Closet"),
                         ("room:s:Map%201:7:living%20Room:Den", "Den"), ("room:s:Map%201:3::Hall", "Hall"),
                         ("room:s:Map%201:1::Kitchen", "Kitchen")]
    # Each holds that one robot room, as a saved preset of it does (the robot's own name kept, "" too).
    assert got[2] == {"id": "room:s:Map%201:3::Hall", "name": "Hall", "segments": [{"id": "3", "name": ""}],
                      "padspan_rooms": ["Hall"]}
    assert got[0]["padspan_rooms"] == []                    # labelled with its own name: no PadSpan room
    assert got[1]["segments"] == [{"id": "7", "name": "living Room"}]
    # The same choice the editor offers: never the zones' rooms beside them.
    assert all("rooms" not in r for r in got)
    # Renumbered, renamed by the robot, matched to another room, or on another map: another id, so a button drawn
    # before matches none of them.
    before = {r["id"] for r in got}
    for change in ({"id": "8"}, {"name": "Den"}, {"room": "Office"}):
        moved = [{**segs[0], **change}]
        assert {r["id"] for r in rp.room_presets(moved, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None,
                                                  scope="Map 1")}.isdisjoint(before), change
    assert {r["id"] for r in rp.room_presets(segs, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None,
                                              scope="Map 2")}.isdisjoint(before)


def test_two_robot_rooms_of_one_room_each_say_which():
    segs = [{"id": "5", "name": "Den 1", "room": "Den"}, {"id": "6", "name": "Den 2", "room": "Den"},
            {"id": "8", "name": "Den", "room": "Den"}, {"id": "3", "name": "Hall", "room": "Hall"}]
    got = rp.room_presets(segs, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None)
    assert [r["name"] for r in got] == ["Den (8)", "Den (Den 1)", "Den (Den 2)", "Hall"]
    assert len({r["id"] for r in got}) == 4
    # Two of one name in one room too: their ids, so no two buttons read the same.
    same = [{"id": "5", "name": "Den 2", "room": "Den"}, {"id": "6", "name": "Den 2", "room": "Den"},
            {"id": "7", "name": "Den 1", "room": "Den"}]
    got = rp.room_presets(same, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None)
    assert [r["name"] for r in got] == ["Den (5)", "Den (6)", "Den (Den 1)"] and len({r["id"] for r in got}) == 3


def test_else_padspans_rooms_on_the_linked_floor_or_home_assistants_areas():
    # A robot cleaning zones (or its own rooms, its map having none yet): the linked floor's rooms, by name.
    for segs in (None, []):
        got = rp.room_presets(segs, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None)
        assert _ids(got) == [(f"room:z:{n}", n) for n in ("Closet", "Den", "Hall", "Kitchen", "Nook")]
        assert got[0] == {"id": "room:z:Closet", "name": "Closet", "rooms": ["Closet"]}
    # Through Home Assistant's own room cleaning: PadSpan's rooms that are areas, any floor.
    areas = [{"id": "office", "name": "office"}, {"id": "hall", "name": "Hall"}]
    assert _ids(rp.room_presets(None, None, ROOMS, can_rooms=False, can_zones=False, areas=areas)) == [
        ("room:a:Hall", "Hall"), ("room:a:Office", "Office")]
    # Nothing it cleans from here: no room at all.
    assert rp.room_presets(None, LINK, ROOMS, can_rooms=False, can_zones=False, areas=None) == []
    assert rp.room_presets(None, None, ROOMS, can_rooms=True, can_zones=False, areas=None) == []
    # A PadSpan room named "16" is never the robot's room 16: each kind its own ids.
    zone16 = rp.room_presets(None, LINK, {"16": _rect(0, 0, 3, 3)}, can_rooms=False, can_zones=True, areas=None)
    own16 = rp.room_presets([{"id": "16", "name": "16", "room": ""}], LINK, ROOMS, can_rooms=True, can_zones=True,
                            areas=None)
    assert zone16[0]["id"] != own16[0]["id"] and zone16[0]["name"] == own16[0]["name"] == "16"


def test_a_room_id_is_safe_in_a_data_attribute_and_fits_the_command():
    rooms = {'Kid\'s "room" <b>&': _rect(0, 0, 3, 3), "Ä" * 30: _rect(3, 0, 6, 3), "x" * 300: _rect(6, 0, 9, 3),
             "Гостиная комната на втором этаже, у окна": _rect(9, 0, 12, 3), "主卧室" * 10: _rect(12, 0, 15, 3)}
    got = rp.room_presets(None, LINK, rooms, can_rooms=False, can_zones=True, areas=None)
    # Every room keeps its button: one whose quoted id is too long gets a hash of it instead, as exact.
    assert sorted(r["name"] for r in got) == sorted(rooms)
    assert all(re.fullmatch(r"room:[sza]:([A-Za-z0-9%._~:-]+|#[0-9a-f]{32})", r["id"]) and len(r["id"]) <= 200
               for r in got)
    ids = {r["name"]: r["id"] for r in got}
    assert ids["Ä" * 30].startswith("room:z:%C3%84") and ids["x" * 300].startswith("room:z:#")
    assert ids["Гостиная комната на втором этаже, у окна"].startswith("room:z:#") and ids["主卧室" * 10].startswith("room:z:#")
    assert len(set(ids.values())) == len(ids)
    # The same room the same id each time; another name, another id.
    again = rp.room_presets(None, LINK, rooms, can_rooms=False, can_zones=True, areas=None)
    assert [r["id"] for r in again] == [r["id"] for r in got]
    other = rp.room_presets(None, LINK, {"x" * 299 + "y": _rect(6, 0, 9, 3)}, can_rooms=False, can_zones=True,
                            areas=None)
    assert other[0]["id"] != ids["x" * 300]
    assert ids['Kid\'s "room" <b>&'] == "room:z:Kid%27s%20%22room%22%20%3Cb%3E%26"


def test_a_saved_preset_of_one_room_by_that_rooms_name_is_the_same():
    segs = [{"id": "3", "name": "Hall", "room": "Hall"}, {"id": "5", "name": "Den", "room": "Den"},
            {"id": "7", "name": "Den 2", "room": "Den"}, {"id": "8", "name": "Bedroom", "room": ""}]
    own = rp.room_presets(segs, LINK, ROOMS, can_rooms=True, can_zones=True, areas=None)
    same = lambda p, rooms=own, s=segs: rp.same_room(p, rooms, s)  # noqa: E731
    assert same({"id": "p_000001", "name": "Hall", "segments": [{"id": "3", "name": "Hall"}]})["id"] == "room:s::3:Hall:Hall"
    assert same({"id": "p_000002", "name": " hall", "rooms": ["Hall"]})          # the one robot room that is the Hall
    # The same room under another name stays an administrator's own: "Kids room" for the Bedroom, "Hallway".
    assert same({"id": "p_000009", "name": "Kids room", "segments": [{"id": "8", "name": "Bedroom"}]}) is None
    assert same({"id": "p_00000a", "name": "Hallway", "rooms": ["Hall"]}) is None
    assert same({"id": "p_000003", "name": "Den", "rooms": ["Den"]}) is None       # two robot rooms: not one button
    assert same({"id": "p_000004", "name": "Hall", "segments": [{"id": "3", "name": ""}, {"id": "5", "name": ""}]}) is None
    assert same({"id": "p_000005", "name": "Gone", "segments": [{"id": "9", "name": ""}]}) is None
    assert same({"id": "p_000006", "name": "Kitchen", "rooms": ["Kitchen"]}) is None   # no robot room for it: zones
    zones = rp.room_presets(None, LINK, ROOMS, can_rooms=False, can_zones=True, areas=None)
    assert same({"id": "p_000007", "name": "Kitchen", "rooms": ["Kitchen"]}, zones, None)
    assert same({"id": "p_000008", "name": "K + H", "rooms": ["Kitchen", "Hall"]}, zones, None) is None
    assert same({"id": "p_000007", "name": "Kitchen", "rooms": ["Kitchen"]}, [], None) is None
