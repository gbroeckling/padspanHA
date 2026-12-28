"""Scans of one place, fix round 2 (2026-12-27): the furniture and the fusion, each found by an independent review and
held here as a rule over made-up scans (no real house data, no names):
  - each piece is paired with the NEAREST piece it may be, each known piece once, the other file of its own capture
    first (two captures listing chairs in another order, a DXF listing three chairs backwards)
  - two captures' pieces are averaged only within the scans' error (OBJECT_AGREE_M); a chair moved further is the
    owner's rule's to decide: the newer capture that looks complete there wins, else both stand
  - a capture decides a room part's furniture only where it holds object data there (a DXF with no furniture, or one
    whose furniture a crop dropped, never takes the older pieces away)
"""
from __future__ import annotations

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_scan_history import _box, _place_scan, _square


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


def test_a_chair_moved_further_than_the_scans_error_is_never_drawn_halfway():
    """The chair moved 0.4 m between two captures. The newer saw the room whole: its chair stands where it saw it, the
    older one is gone, nothing drawn halfway where it never stood. The newer saw only a corner: both stand (it removes
    nothing). A few centimetres apart (within OBJECT_AGREE_M): one chair, their weighted mean."""
    old = _scan(1, _walls(_square()), outlines=_ROOM, objects=[_chair(1.0)], day="2026-12-01")
    whole = _scan(2, _walls(_square()), outlines=_ROOM, objects=[_chair(1.4)], day="2026-12-20")
    m = SH.build_place([old, whole])
    assert _xs(m) == [1.4] and m["objects"][0]["seen_by"] == ["s2"], m["objects"]
    assert m["objects_gone"] == [{"uid": "s1#0", "c": "chair", "part": None, "by": "s2"}]
    corner = _scan(2, _walls(_square()[:2]), outlines=[{"poly": _box(2.0, 0, 4, 1.5)}], objects=[_chair(1.4)], day="2026-12-20")
    assert _xs(SH.build_place([old, corner])) == [1.0, 1.4], "a newer scan that saw only part removes nothing: both stand"
    near = _scan(2, _walls(_square()), outlines=_ROOM, objects=[_chair(1.06)], day="2026-12-20")
    (chair,) = SH.build_place([old, near])["objects"]
    assert chair["captures"] == 2 and SH._centre(chair["poly"])[0] == pytest.approx(1.03, abs=0.005)
    # The fusion itself never averages two places further apart than the scans' error (a flight of stairs matched
    # further, as stairs are, takes the heaviest's own footprint).
    far = [{"c": "stairs", "poly": _box(1, 1, 2, 3), "b": 0.0, "h": 2.6, "_w": 1.0, "_n": 0},
           {"c": "stairs", "poly": _box(1.4, 1, 2.4, 3), "b": 0.0, "h": 2.6, "_w": 0.6, "_n": 1}]
    assert SH._fuse_object(far)["poly"] == _box(1, 1, 2, 3)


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
