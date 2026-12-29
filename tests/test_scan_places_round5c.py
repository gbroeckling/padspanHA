"""Scans of one place, fix round 5c (a re-check of round 5, 2026-12-28). Made-up scans only (no real house's data):
  - B    a scan's walls agree with the place's within a wall's thickness (FIT_AGREE_M): a whole floor's scan with both
         faces of every inner wall lines up with its own room's scan, either order, at an inner wall's 11 and 15 cm
  - C-1  a place of one scan off the plan (a plan traced on the outer walls' lines) that its upload fitted keeps its room
         links, drawn lighter all the same; the usage report counts the scans that won't line up and the places off
         the plan (bands), and a walk refused because its scan was moved to another floor apart from one not placed
  - C-2  two files of one capture are never two of one kind: two JSONs a minute apart are two captures
"""
from __future__ import annotations

import pytest

from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_scan_history import _box, _place_scan
from tests.test_scan_places_round3 import _rec, _snap


# ═══ B: a wall's other face agrees ═════════════════════════════════════════════

def _rect(x0, y0, x1, y1):
    P = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return [[P[i - 1], P[i]] for i in range(4)]


def _floor(th):
    """A whole floor of 3 x 3 rooms of 4 x 3 m, each room's walls its own: both faces of every inner wall, th apart."""
    h = th / 2
    return [w for i in range(3) for j in range(3) for w in _rect(i * 4 + h, j * 3 + h, (i + 1) * 4 - h, (j + 1) * 3 - h)]


@pytest.mark.parametrize("th", [0.11, 0.15])
def test_a_whole_floors_scan_with_both_faces_of_its_walls_lines_up_with_its_rooms_scan_either_order(th):
    h = th / 2
    room = _rect(4 + h, 3 + h, 8 - h, 6 - h)                      # the middle room, scanned on its own
    for first, then in ((room, _floor(th)), (_floor(th), room)):
        fit = SH.fit_lines(first, then)
        assert fit["agree"] >= SH.REG_AGREE, (th, fit)
        m = SH.build_place([_place_scan(1, first, day="2026-12-01"), _place_scan(2, then, day="2026-12-20")])
        assert m["scans"][1]["lined_up"] is True and not m["scans"][1].get("left_out"), (th, m["scans"][1])


# ═══ C-1: a fitted scan off the plan keeps its links; the counts ═══════════════

def test_a_fitted_scan_off_the_plan_keeps_its_room_links_and_is_drawn_lighter():
    """A scan alone in its place, off the plan's rooms where it stands (a plan traced on the outer walls' lines, a wall's
    thickness and more off): placed by its upload, it keeps its passage (its room link); drawn lighter, its card offering
    the line-up, never re-placed by itself. One nobody fitted loses it."""
    rooms = {"Living": ("main", _box(1.0, 0.0, 8.3, 10.2)), "Nook": ("main", _box(8.3, 0.0, 10.3, 10.2))}
    for fit, links in ((True, 1), (False, 0)):
        snap = _snap([_rec(1, 5.3, 2.0, 7.3, 10.0, objects=[("table", (7.3, 3.0, 8.5, 3.8))])], rooms)
        snap["maps"]["s1"]["fit"] = fit
        snap["maps"]["s1"]["plan"] = {"passages": [{"a": [0.4, 0.5], "b": [0.4, 0.55], "confirm": False}], "furniture": []}
        (p,) = SH.places_of(snap)
        assert p["off_plan"] is True and p["not_lined_up"] is True and len(p["passages"]) == links, (fit, p["passages"])
        assert all(o["unsure"] and o["not_lined_up"] for o in p["objects"])
        assert SH.counts_of([p])["off_plan"] == 1
        assert len(WM.scan_passages_m([p])) == links


def test_the_usage_report_counts_scans_not_lined_up_and_places_off_the_plan_as_bands():
    got = T.plan_sources([{"id": "s", "kind": "scan", "floor_id": "main"}], {},
                         {"places": 2, "captures": 3, "files": 4, "not_lined_up": 1, "off_plan": 2})
    assert got["scan_not_lined_up_n"] == "1" and got["scan_off_plan_n"] == "2_3" and got["scan_places_n"] == "2_3"
    none = T.plan_sources([{"id": "s", "kind": "scan", "floor_id": "main"}], {}, {"places": 1, "captures": 1, "not_lined_up": 0, "off_plan": 0})
    assert "scan_not_lined_up_n" not in none and "scan_off_plan_n" not in none
    assert {"lidar_walk:start_refused_line_up_here", "lidar_walk:stop_refused_line_up_here"} <= T.IPHONE_APP_EVENTS


def test_a_walk_refused_because_its_scan_moved_floors_is_counted_apart(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import lidar_walk as LW
    from tests.test_lidar_walk import PHONE, _walk_house
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    seen: list = []
    monkeypatch.setattr(LW, "_count", lambda hass, word: seen.append(word))
    _call(WM.ws_maps_update, h, conn, map_id=up["map"]["id"], floor_id="upper")
    assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=PHONE)["error"] == "line_up_here"
    assert seen == ["start_refused_line_up_here"]


# ═══ C-2: two files of one kind are never one capture ═══════════════════════════

def test_two_jsons_of_one_room_a_minute_apart_are_two_captures():
    a, b = _rec(1, 0.0, 0.0, 4.0, 3.0), _rec(2, 0.0, 0.0, 4.0, 3.0)
    a["at"], b["at"] = "2026-12-21T10:00:00Z", "2026-12-21T10:01:00Z"
    (p,) = SH.places_of(_snap([a, b], {}))
    assert sorted(sorted(c["map_ids"]) for c in p["captures"]) == [["s1"], ["s2"]]
    b["file"] = "usdz"                                          # the same capture's USDZ beside its JSON: one
    (p,) = SH.places_of(_snap([a, b], {}))
    assert [sorted(c["map_ids"]) for c in p["captures"]] == [["s1", "s2"]]
