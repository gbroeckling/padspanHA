"""Scans of one place, fix round 5g (the re-check of round 5f, 2026-12-29: B-1). Made-up scans only (no real house's data):
  - B-1  walls one scan measured and the other missed (glass, a half wall, a railing on the floor, furniture read as a
         wall) refuse no line-up when they only reach into the other's open floor or stand free in it, whatever their
         returns, corners, T-junctions or overlaps: two walls are joined once where they meet, a gap is bridged only in
         one wall's line, and a loop counts only where it closes round floor (a doorway's width squared). Every probe of
         the re-check is lined up, either order; round 5f's refusals stay (tests/test_scan_places_round5f.py)
"""
from __future__ import annotations

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_scan_history import _place_scan
from tests.test_scan_places_round5d import _ID, _rect

ROOM = _rect(0.0, 0.0, 6.0, 4.0)
O = 0.06      # an overshoot at a corner: a mesh's walls run long there (roomplan_import)

PROBES = {
    "return 0.5 m": [[[3.0, 0.0], [3.0, 2.5]], [[3.0, 2.5], [3.5, 2.5]]],
    "return 0.8 m": [[[3.0, 0.0], [3.0, 2.5]], [[3.0, 2.5], [3.8, 2.5]]],
    "return 0.9 m": [[[3.0, 0.0], [3.0, 2.5]], [[3.0, 2.5], [3.9, 2.5]]],
    "L, one arm overshooting": [[[3.0, 0.0], [3.0, 2.5 + O]], [[3.0, 2.5], [4.5, 2.5]]],
    "L, both arms overshooting": [[[3.0, 0.0], [3.0, 2.5 + O]], [[3.0 - O, 2.5], [4.5, 2.5]]],
    "free L (a sofa's back), overshooting": [[[2.0, 1.5], [2.0, 2.5 + O]], [[2.0 - O, 2.5], [3.5, 2.5]]],
    "T with a 1.6 m bar at its middle": [[[3.0, 0.0], [3.0, 2.5]], [[2.2, 2.5], [3.8, 2.5]]],
    "T with a 2 m bar 0.4 m from its end": [[[3.0, 0.0], [3.0, 2.5]], [[2.6, 2.5], [4.6, 2.5]]],
    "two pieces overlapping 0.1 m": [[[3.0, 0.0], [3.0, 1.6]], [[3.0, 1.5], [3.0, 2.5]]],
    "two partitions 0.8 m apart": [[[2.6, 0.0], [2.6, 2.5]], [[3.4, 0.0], [3.4, 2.5]]],
    "two partitions 0.9 m apart": [[[2.6, 0.0], [2.6, 2.5]], [[3.5, 0.0], [3.5, 2.5]]],
    "two free walls 0.8 m apart (a galley)": [[[2.0, 1.2], [4.0, 1.2]], [[2.0, 2.0], [4.0, 2.0]]],
    "free U, open side 0.85 m (a stair's railing)": [[[2.5, 1.0], [2.5, 2.6]], [[2.5, 1.0], [3.35, 1.0]], [[3.35, 1.0], [3.35, 2.6]]],
}


@pytest.mark.parametrize("name", sorted(PROBES))
def test_walls_one_scan_measured_that_only_reach_into_the_others_floor_refuse_no_line_up(name):
    """The re-check's probes on round 5e's 6 x 4 m room: the free-space test accepts them, and the second capture,
    placed 0.27 m off by its upload, lines up either order (d5cb741f6 refused each; c589e5dda lined up each)."""
    extra = PROBES[name]
    side = lambda lines: SH._side([{"line": q} for q in lines], [])  # noqa: E731
    assert SH.free_space(side(ROOM), side(ROOM + extra))(*_ID) is True, name
    moved = [[[a[0] + 0.27, a[1]], [b[0] + 0.27, b[1]]] for a, b in ROOM]
    for first, then in ((ROOM + extra, moved), (moved, ROOM + extra)):
        m = SH.build_place([_place_scan(1, first, day="2026-12-01"), _place_scan(2, then, day="2026-12-20")])
        assert m["scans"][1]["lined_up"] is True, (name, m["scans"][1])
