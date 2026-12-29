"""Scans of one place, fix round 2 (2026-12-27): the furniture and the fusion, each found by an independent review and
held here as a rule over made-up scans (no real house data, no names):
  - each piece is paired with the NEAREST piece it may be, each known piece once, the other file of its own capture
    first (two captures listing chairs in another order, a DXF listing three chairs backwards)
  - two captures' pieces are averaged only within the scans' error (OBJECT_AGREE_M); a chair moved further (within
    OBJECT_SAME_M) is one chair (round 3: never two, never halfway), standing where the newest capture that looks
    complete there saw it, else where the older did (round 4: the owner's "If they look complete the new one wins")
  - a capture decides a room part's furniture only where it holds object data there (a DXF with no furniture, or one
    whose furniture a crop dropped, never takes the older pieces away)
  - a scan whose plan's picture was cut, turned or extended since its upload: its record's places on the old picture
    (details, outlines, the plan's passages) are not used, never drawn at the wrong spots; the walk's frame neither
  - a piece a scan saw through an opening, mostly outside its own floor, is marked beyond: drawn lighter, said on the
    card, never left out, and never what decides a room part's furniture
  - which capture is the newer is its own time (the file's day where it says, else when it was uploaded), never the
    order the scans lined up in
  - a correction with the places unreadable hears every other scan of the floor, as before places were read
  - the rooms' links: an owner's edit of one of two duplicate scan links (one doorway said by two files) carries to
    the place's one link, and its duplicate goes; each derived link takes the nearest stored one
"""
from __future__ import annotations

import base64
import copy

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_scan_history import _box, _house, _place_scan, _recs, _square


def _walls(lines, **heights):
    return [{"line": [list(a), list(b)], **heights} for a, b in lines]


def _scan(i, walls, **more):
    s = _place_scan(i, [], **more)
    s["details"]["walls"] = walls
    return s


def _chair(x, y=1.0, **kw):
    return {"c": "chair", "poly": _box(x - 0.2, y - 0.2, x + 0.2, y + 0.2), "b": 0.0, "h": 0.9, **kw}


def _xs(m, kind="chair"):
    return sorted(round(SH._centre(x["poly"])[0], 2) for x in m["objects"] if x.get("c") == kind)


# ═══ A4: the nearest piece, each once ═════════════════════════════════════════

def test_two_captures_listing_the_same_chairs_in_another_order_pair_each_chair_with_itself():
    """Two chairs half a metre apart, the second capture listing them the other way round (a few centimetres off, within
    the scans' error): each chair fused with itself, never both halfway between on top of each other."""
    a = _scan(1, _walls(_square(), q="high"), objects=[_chair(2.0), _chair(2.5)], day="2026-12-01")
    b = _scan(2, _walls(_square(), q="high"), objects=[_chair(2.52), _chair(2.02)], day="2026-12-20")
    m = SH.build_place([a, b])
    assert _xs(m) == pytest.approx([2.01, 2.51], abs=0.006), m["objects"]
    assert all(x["captures"] == 2 for x in m["objects"])


def test_a_dxf_listing_three_chairs_backwards_with_its_json_gives_three_chairs():
    """Two files of one capture: the DXF (its pieces' kinds and heights guessed) lists three chairs in a row from the
    other end. Three chairs, each one voice of that capture, never four boxes with one drawn twice."""
    walls = _square()
    js = _scan(1, _walls(walls, foot=0.0, top=2.5, q="high"), objects=[_chair(1.0, q="high"), _chair(1.5, q="high"), _chair(2.0, q="high")])
    dxf = _scan(2, _walls(walls), objects=[{**_chair(x), "c": "storage", "h": 0.75, "g": 1} for x in (2.0, 1.5, 1.0)])
    for order in ([js, dxf], [dxf, js]):
        m = SH.build_place([{**s, "id": f"s{i}"} for i, s in enumerate(order, 1)])
        assert m["scans"][1]["same_capture_as"] == "s1"
        assert _xs(m) == [1.0, 1.5, 2.0] and len(m["objects"]) == 3, m["objects"]
        assert all(x["captures"] == 1 and x["c"] == "chair" and x["h"] == 0.9 and "g" not in x for x in m["objects"])


# ═══ B1: averaged only within the scans' error ════════════════════════════════

_ROOM = [{"poly": _box(0, 0, 4, 3)}]


def test_a_chair_moved_further_than_the_scans_error_is_one_chair_where_the_newest_complete_capture_saw_it():
    """The chair moved 0.4 m between two captures: one chair, never two and never halfway (review 2026-12-27, round 3:
    paired only within 15 cm, a newer capture's ordinary 20-40 cm scatter drew every piece twice). Where the newer
    capture saw the room whole, where it saw it; where it saw only a corner, where the older did (round 4: the owner's
    "If they look complete the new one wins"). The newer by its own time, never the heavier: the older said "high", the
    newer "low". A few centimetres apart (within OBJECT_AGREE_M): one chair, their weighted mean."""
    old = _scan(1, _walls(_square()), outlines=_ROOM, objects=[_chair(1.0, q="high")], day="2026-12-01")
    whole = _scan(2, _walls(_square()), outlines=_ROOM, objects=[_chair(1.4, q="low")], day="2026-12-20")
    m = SH.build_place([old, whole])
    assert _xs(m) == [1.4] and sorted(m["objects"][0]["seen_by"]) == ["s1", "s2"] and m["objects_gone"] == [], m["objects"]
    corner = _scan(2, _walls(_square()[:2]), outlines=[{"poly": _box(2.0, 0, 4, 1.5)}], objects=[_chair(1.4, q="low")], day="2026-12-20")
    m = SH.build_place([old, corner])
    assert _xs(m) == [1.0] and m["objects"][0]["captures"] == 2, "a newer scan that saw only part moves nothing, and draws a piece once"
    for gap in (0.2, 0.3, 0.55):                             # a scan's ordinary scatter, and as far as a piece is still that piece
        for outlines, want in ((_ROOM, round(1.0 + gap, 2)), ([{"poly": _box(2.0, 0, 4, 1.5)}], 1.0)):
            m = SH.build_place([old, _scan(2, _walls(_square()), outlines=outlines, objects=[_chair(1.0 + gap)], day="2026-12-20")])
            assert len(m["objects"]) == 1 and _xs(m) == [want], (gap, want)
    near = _scan(2, _walls(_square()), outlines=_ROOM, objects=[_chair(1.06)], day="2026-12-20")
    (chair,) = SH.build_place([old, near])["objects"]
    assert chair["captures"] == 2 and SH._centre(chair["poly"])[0] == pytest.approx(1.0 + 0.06 * 0.6 / 1.6, abs=0.005)
    # Listed the other way round (the newer first), the newer still wins: by its own time, never the order.
    m = SH.build_place([{**whole, "id": "s1"}, {**old, "id": "s2"}])
    assert _xs(m) == [1.4]
    # The fusion itself never averages two places further apart than the scans' error (a flight of stairs matched
    # further, as stairs are, too): the newest footprint of a capture that looks complete there, else the oldest.
    far = [{"c": "stairs", "poly": _box(1, 1, 2, 3), "b": 0.0, "h": 2.6, "_w": 1.0, "_n": 0, "_c": "a"},
           {"c": "stairs", "poly": _box(1.4, 1, 2.4, 3), "b": 0.0, "h": 2.6, "_w": 0.6, "_n": 1, "_c": "b"}]
    assert SH._fuse_object(far)["poly"] == _box(1, 1, 2, 3) and SH._fuse_object(far)["c"] == "stairs"
    assert SH._fuse_object(far, lambda c, P: True)["poly"] == _box(1.4, 1, 2.4, 3)
    assert SH._fuse_object(far, lambda c, P: c == "a")["poly"] == _box(1, 1, 2, 3)


# ═══ B2: a capture with no furniture there never decides it ═══════════════════

def test_a_newer_complete_capture_with_no_furniture_there_takes_nothing_away():
    """The older capture saw a sofa and a lamp. A newer one saw the room whole (its walls and its floor) but holds no
    furniture data: a DXF exported without pieces, or a plan whose furniture a crop dropped. It never decides: both
    pieces stay. With drawn rooms, a newer capture holding pieces in the back room only decides the back, never the
    front."""
    sofa = {"c": "sofa", "poly": _box(0.5, 0.5, 2.5, 1.4), "b": 0.0, "h": 0.8, "q": "high"}
    lamp = {"c": "storage", "poly": _box(3.0, 2.2, 3.6, 2.7), "b": 0.0, "h": 1.0, "q": "high"}
    old = _scan(1, _walls(_square()), outlines=_ROOM, objects=[sofa, lamp], day="2026-12-01")
    bare = _scan(2, _walls(_square()), outlines=_ROOM, objects=[], day="2026-12-20")
    m = SH.build_place([old, bare])
    assert sorted(x["c"] for x in m["objects"]) == ["sofa", "storage"] and m["objects_gone"] == []
    P = _box(0, 0, 7, 3)
    walls = [[P[i - 1], P[i]] for i in range(4)] + [[[4.0, 0.0], [4.0, 1.0]], [[4.0, 2.2], [4.0, 3.0]]]
    whole = [{"poly": P}]
    bed = {"c": "bed", "poly": _box(4.5, 0.5, 6.5, 2.0), "b": 0.0, "h": 0.5}
    old = _scan(1, _walls(walls), outlines=whole, objects=[sofa, lamp], day="2026-12-01")
    back = _scan(2, _walls(walls), outlines=whole, objects=[bed], day="2026-12-20")
    m = SH.build_place([old, back], drawn={"Front": _box(0, 0, 4, 3), "Back": _box(4, 0, 7, 3)})
    assert sorted(x["c"] for x in m["objects"]) == ["bed", "sofa", "storage"] and m["objects_gone"] == []


# ═══ B3: a plan whose picture was cut, turned or extended ═════════════════════

def _places(h, floor=None):
    from tests.test_house3d_store import _run
    return _run(SH.places_now(h, floor))


def test_a_scan_whose_picture_was_cropped_since_shows_nothing_at_the_wrong_spot(monkeypatch, tmp_path, disk):  # noqa: F811
    """The kitchen scan's table stands where it was scanned. Its plan's picture is then cropped (the left quarter cut
    away): the placement now lays the new picture, so the record's details, fractions of the old one, would land a
    metre off. They are not used, as the plan's own furniture and rooms are dropped: no table drawn at the wrong spot,
    no wall, no passage; the record itself is kept as it was written; and the phone walk's frame is refused, never
    laid wrong."""
    from custom_components.padspan_ha import ws_maps as WM
    from tests.test_house3d_store import _run
    from tests.test_plan_build import _call
    from tests.test_scan_history import _scan as kitchen_scan
    from tests.test_scan_history import _upload
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    sid = _upload(h, conn, kitchen_scan())["map"]["id"]
    (p,) = _places(h)
    (table,) = p["objects"]
    assert p["walls"] and _run(SH.async_arkit_now(h, sid)) is not None
    rec = copy.deepcopy(next(r for r in _recs(h).values() if r["map_id"] == sid))
    img = ms.get_map(sid)["image"]
    monkeypatch.setattr(ms, "image_file", lambda name, must_exist: tmp_path / name)     # the picture written beside the test
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"cropped").decode()
    out = _call(WM.ws_maps_replace_image, h, conn, map_id=sid, width=round(img["width"] * 0.75), height=img["height"], png_base64=png,
                crop={"fx0": 0.25, "fy0": 0.0, "fx1": 1.0, "fy1": 1.0})
    assert out.get("map"), out
    assert "rooms" not in ms.get_map(sid)["scan"], "the crop dropped the plan's rooms (maps_store._scan_stale)"
    (p,) = _places(h)
    assert p["objects"] == [] and p["walls"] == [] and p["passages"] == [], (table["at"], p["objects"][:1])
    assert next(r for r in _recs(h).values() if r["map_id"] == sid) == rec, "what it saw stays written"
    assert _run(SH.async_arkit_now(h, sid)) is None
    assert not SH.picture_kept(ms.get_map(sid)["scan"]) and SH.picture_kept({"rooms": []})


# ═══ F1: a piece seen through an opening, beyond the scanned room ══════════════

def _table(cx, cy=1.5, **kw):
    return {"c": "table", "poly": SH._box_poly(cx, cy, 1.09, 0.48, 0.0), "b": 0.0, "h": 0.75, "q": "high", **kw}


def test_a_piece_seen_through_an_opening_beyond_the_scanned_room_is_marked_and_never_decides():
    """RoomPlan saw a table through the doorway into the next room: its middle beyond the scan's own floor, one corner
    of four on it. Marked beyond (drawn lighter, said on the card, never left out); a sofa against the wall, its box 5 cm
    past the floor, is not. A newer capture that saw the room whole but holds only such a piece never decides the room's
    furniture: the older lamp stays. A capture that measured the room the table stands in makes it no longer beyond."""
    from custom_components.padspan_ha import ws_house3d_import as HI
    floor = [{"poly": _box(0, 0, 4, 3), "h": 0.0, "q": "high"}]
    sofa = {"c": "sofa", "poly": _box(3.2, 0.5, 4.05, 2.5), "b": 0.0, "h": 0.8, "q": "high"}
    lamp = {"c": "storage", "poly": _box(0.3, 2.2, 0.8, 2.7), "b": 0.0, "h": 1.0, "q": "high"}
    one = _scan(1, _walls(_square(), q="high"), floors=floor, objects=[sofa, _table(4.3)], day="2026-12-01")
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 10.0, "scale_y_m": 10.0}
    rec = {"s3": {"walls": [], "floors": [{"p": [[p[0] / 10, p[1] / 10] for p in floor[0]["poly"]], "h": 0.0}],
                  "objects": [{"c": o["c"], "p": [[p[0] / 10, p[1] / 10] for p in o["poly"]], "b": 0.0, "h": 0.8} for o in (sofa, _table(4.3))]}}
    assert [o["beyond"] for o in SH._house_details(rec, t)["objects"]] == [False, True], "each record against its own floor"
    m = SH.build_place([{**one, "details": {**one["details"], "objects": SH._beyond(one["details"]["objects"], [floor[0]["poly"]])}}])
    kinds = {x["c"]: x for x in m["objects"]}
    assert kinds["table"].get("beyond") is True and not kinds["sofa"].get("beyond")
    entry = SH._place_now({**m, "id": "imp_1", "floor_id": "main", "members": [], "gone": [], "replace": None})
    assert entry["counts"]["beyond"] == 1 and {o["c"]: o["beyond"] for o in entry["objects"]} == {"sofa": False, "table": True}
    seen = {p["recipe"]["kind"]: p["scan_seen"] for p in HI.scan_pieces_of([entry]).values()}
    assert seen["table"].get("beyond") is True and "beyond" not in seen["sofa"]
    # Never decides: the newer capture saw the room whole, its only piece the table through the doorway.
    old = _scan(1, _walls(_square()), floors=floor, objects=[lamp], day="2026-12-01")
    new = _scan(2, _walls(_square()), floors=floor, objects=[_table(4.3)], day="2026-12-20")
    mark = lambda s: {**s, "details": {**s["details"], "objects": SH._beyond(s["details"]["objects"], [floor[0]["poly"]])}}  # noqa: E731
    m = SH.build_place([mark(old), mark(new)])
    assert sorted(x["c"] for x in m["objects"]) == ["storage", "table"] and m["objects_gone"] == []
    # Seen inside the floor of a capture that measured the next room: no longer beyond.
    nxt = _scan(3, _walls(_square()), floors=[{"poly": _box(0, 0, 6, 3), "h": 0.0}], objects=[_table(4.31)], day="2026-12-21")
    m = SH.build_place([mark(old), mark(new), {**nxt, "details": {**nxt["details"], "objects": SH._beyond(nxt["details"]["objects"], [_box(0, 0, 6, 3)])}}])
    table = next(x for x in m["objects"] if x["c"] == "table")
    assert table["captures"] == 2 and not table.get("beyond")


# ═══ C: the newer capture by its own time ════════════════════════════════════════

def _rect_walls(x0, x1):
    P = _box(x0, 0, x1, 3)
    return [[P[i - 1], P[i]] for i in range(4)]


def test_the_newer_capture_is_the_later_captured_not_the_one_that_lined_up_last():
    """A scans the left room; B, uploaded next, the right room twelve metres off (it meets nothing known yet and waits);
    C, uploaded last, both rooms and the hall between, so B lines up only after C. B and C both saw the right room whole,
    its chair 0.5 m apart: one chair, and C is the newer (uploaded after B), so it stands where C saw it, never where B
    did for having lined up last. Where C's file says it was made before B, B is the newer and the chair stands where B
    saw it."""
    drawn = {"Left": _box(0, 0, 4, 3), "Right": _box(12, 0, 16, 3)}
    a = {**_scan(1, _walls(_rect_walls(0, 4)), outlines=[{"poly": _box(0, 0, 4, 3)}], objects=[_chair(1.0)]), "at": "2026-12-01T10:00:00Z"}
    b = {**_scan(2, _walls(_rect_walls(12, 16)), outlines=[{"poly": _box(12, 0, 16, 3)}], objects=[_chair(14.0)]), "at": "2026-12-10T10:00:00Z"}
    both = _rect_walls(0, 4) + _rect_walls(12, 16) + [[[4.0, 0.0], [12.0, 0.0]], [[4.0, 3.0], [12.0, 3.0]]]
    c = {**_scan(3, _walls(both), outlines=[{"poly": _box(0, 0, 16, 3)}], objects=[_chair(1.0), _chair(14.5)]), "at": "2026-12-20T10:00:00Z"}
    m = SH.build_place([a, b, c], drawn=drawn)
    assert all(r["lined_up"] for r in m["scans"])
    right = [x for x in m["objects"] if x["part"] == "Right"]
    assert [SH._centre(x["poly"])[0] for x in right] == pytest.approx([14.5]) and sorted(right[0]["seen_by"]) == ["s2", "s3"], right
    assert not [g for g in m["objects_gone"] if g["part"] == "Right"] and m["rank"] == {"s1": 0, "s2": 1, "s3": 2}
    m = SH.build_place([a, b, {**c, "day": "2026-12-05"}], drawn=drawn)
    right = [x for x in m["objects"] if x["part"] == "Right"]
    assert [SH._centre(x["poly"])[0] for x in right] == pytest.approx([14.0]) and m["rank"]["s2"] > m["rank"]["s3"], right


# ═══ C: a correction's other scans when the places can't be read ═══════════════

def test_a_correction_with_the_places_unreadable_still_hears_every_other_scan(monkeypatch, tmp_path, disk):  # noqa: F811
    """Three scanned rooms bear on the plan. Where the places can't be read (voices {}), no scan has a capture to be
    heard as, and each speaks for itself, as before places were read: all three rooms, never only the first other."""
    from tests.test_scan_correct_rooms import _RECT, _scan as room_scan, _trace, _two_rooms
    from tests.test_scan_correct import _preview

    async def unreadable(*_a, **_k):
        raise RuntimeError("the places can't be read")
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk, den=(3.0, 2.3))
    _trace(ms, "Study", 0.1, 0.6, 0.1 + 2.0 / 8.5, 0.6 + 3.0 / 6.4)
    room_scan(ms, mdl, "s3", "Study scan", [("Study", _RECT(2.0, 3.0))], created="2026-12-18", pick="Study")   # tied by its pick, never its name
    monkeypatch.setattr(SH, "places_now", unreadable)
    p = _preview(h, conn)
    assert p["joint"]["rooms"] == 3 and sorted(r["room"] for r in p["rooms_used"]) == ["Den", "Kitchen", "Study"], p["joint"]


# ═══ C: the rooms' links keep the owner's edit, never its duplicate ════════════════

def _ln(ref, x, **kw):
    from custom_components.padspan_ha import room_graph as rg
    return {**rg._link("opening", "Hall", "Living", "g", "g", "scan", ref, [[x, 4.0], [x + 0.9, 4.0]]), **kw}


def test_the_owners_edit_of_one_of_two_duplicate_links_carries_and_its_duplicate_goes():
    """Before a place was read as one, two files of one scan each gave a link at each of two openings between the hall
    and the living room, 0.9 m apart; the owner turned off one of the first opening's two. Now the place gives one link
    an opening (ids from the place). His edited link is the first opening's, untouched; its duplicate goes; the second
    opening keeps a link: never two at the first and none at the second, whatever order they come in. And where the
    derived link lies a hair nearer the duplicate than his, his is still it."""
    from custom_components.padspan_ha import room_graph as rg
    his = _ln("scan:m1:0", 0.0, enabled=False, edited=True)
    stored = {"links": [_ln("scan:m2:0", 0.0), his, _ln("scan:m1:1", 0.9), _ln("scan:m2:1", 0.9)]}
    new = [_ln("scan:imp_1:1", 0.9), _ln("scan:imp_1:0", 0.0)]
    for derived in (new, new[::-1]):
        got = rg.merge(stored, derived)[0]["links"]
        assert sorted((rg._mid(x)[0], x["enabled"], x.get("edited", False)) for x in got) == [(0.45, False, True), (1.35, True, False)], got
        assert his in got
    twin = {"links": [_ln("scan:m2:0", 0.0), {**his, "line_m": [[0.004, 4.0], [0.904, 4.0]]}]}
    got = rg.merge(twin, [_ln("scan:imp_1:0", 0.0)])[0]["links"]
    assert [(x["id"], x["enabled"]) for x in got] == [(his["id"], False)], got
