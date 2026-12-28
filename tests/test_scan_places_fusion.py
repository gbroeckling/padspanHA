"""Scans of one place, fix round 2 (2026-12-27): the furniture and the fusion, each found by an independent review and
held here as a rule over made-up scans (no real house data, no names):
  - each piece is paired with the NEAREST piece it may be, each known piece once, the other file of its own capture
    first (two captures listing chairs in another order, a DXF listing three chairs backwards)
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
