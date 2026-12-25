# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Everything PadSpan keeps as readings with a known place (signal_evidence.py): a clean's drive, the program's stands, the
owner's points; and what is no reading of a place left out."""

from __future__ import annotations

from datetime import datetime, timezone

from custom_components.padspan_ha import robot_beacon_score as S
from custom_components.padspan_ha import signal_evidence as se

FL = {"main": 0, "upper": 1}
NOW = datetime(2026, 12, 16, tzinfo=timezone.utc).timestamp()


def when(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


T0 = 1.8e9


def clean(**kw):
    """Two minutes east at 0.25 m/s, four receivers heard every two seconds."""
    return {"v": 1, "outing": "bo_1", "t0": T0, "bin_s": 2.0, "frame": "ok", "rx": ["a", "b", "c", "d"],
            "track": [[2.0 * k, 0.5 * k, 1.0, 0.0] for k in range(61)],
            "rows": [[b, [[0, 2, -60.0 - b], [1, 1, -70.0], [2, 3, -80.0], [3, 1, -90.0]]] for b in range(60)], **kw}


def drive(rec, dock=None, **outing):
    """A clean's file as evidence, by its record's rule (S.drive_rule); outing: its record's facts."""
    o = {"id": "bo_1", "frame": "ok", "came_off": False, "tag": {}, "judged": 3, **outing}
    return se.from_clean(se.windows(rec, 0, dock), S.drive_rule(o, [], {}, []))


def test_a_drive_is_a_reading_every_few_seconds_where_the_robot_was_then():
    ev = drive(clean())
    assert len(ev) == 20
    x, y, f, h, q, sd, who = ev[3]                       # 18 to 24 s: bins 9, 10 and 11
    assert abs(x - 0.25 * 21) < 1e-6 and (y, f, h, sd, who) == (1.0, 0, se.TAG_HEIGHT_M, se.DRIVE_SD, "bo_1")
    assert abs(q["a"] + 70.0) < 1e-6 and q["c"] == -80.0


def test_more_packets_weigh_more_and_too_few_receivers_say_nothing():
    rec = clean(rows=[[0, [[0, 9, -60.0], [1, 1, -70.0], [2, 1, -80.0]]], [1, [[0, 1, -80.0]]], [6, [[0, 5, -60.0], [1, 5, -61.0]]]])
    [(*_rest, q, _sd, _who)] = drive(rec)
    assert q["a"] == -62.0


def test_no_place_no_reading():
    assert drive(clean(), frame="moved") == [] and drive(clean(), frame=None) == [], "its record's map check"
    assert se.from_clean(se.windows(clean(), 0, None), None) == [], "no record of the clean"
    assert drive(clean(track=[])) == [] and drive(clean(rows=[])) == []
    gap = clean(track=[[0, 0, 0, 0], [10, 1, 0, 0], [60, 9, 0, 0], [70, 10, 0, 0]])
    assert {int(e[0]) for e in drive(gap)} <= {0, 1, 9}, "nobody knows where it was in between"
    stood = clean(track=[[0, 5, 5, 0], [100, 5.1, 5, 0]])
    assert len(drive(stood)) == 17, "silent because it stood"
    near = drive(clean(), (0.75, 1.0))
    assert len(near) == 19 and all(e[0] > 0.75 for e in near), "not from inside its dock"


def still(**kw):
    return {"kind": "still", "outing": "bo_0", "truth": {"x_m": 2.0, "y_m": 3.0, "floor_id": "main", "dock_m": 4.0, **kw.pop("truth", {})},
            "readings": {"rx": {"a": [[0, 6, -60.0, -62, -58]], "b": [[0, 2, -70.0, 0, 0], [1, 2, -74.0, 0, 0]], "c": [[0, 2, -80.0, 0, 0]],
                                "d": [[0, 1, -90.0, 0, 0]]}}, **kw}


def test_the_programs_stands_from_before_cleans_were_kept_whole():
    outs = {"bo_0": {"frame": "ok"}, "bo_x": {"frame": "moved"}, "bo_f": {"frame": "ok", "came_off": True}}
    [e] = se.from_stands([still()], outs, {}, FL, set(), {})
    assert e[:4] == (2.0, 3.0, 0, se.TAG_HEIGHT_M) and e[4] == {"a": -60.0, "b": -72.0, "c": -80.0} and e[6] == "bo_0"
    for r in (still(outing="bo_x"), still(outing="bo_f"), still(outing="gone"), still(kind="dock"), still(truth={"dock_m": 0.1}),
              still(truth={"x_m": None}), still(truth={"floor_id": "attic"})):
        assert se.from_stands([r], outs, {}, FL, set(), {}) == [], r
    assert se.from_stands([still()], outs, {}, FL, {"bo_0"}, {}) == [], "its whole clean says it already"


def point(**kw):
    return {"id": "cp_1", "label": "Phone", "x_m": 1.0, "y_m": 2.0, "floor_id": "upper", "collected_at": "2026-12-01T10:00:00Z",
            "scanner_readings": [{"source": "a", "mean_rssi": -60.0, "rssi_samples": [-60, -62, -58]},
                                 {"source": "b", "mean_rssi": -70.0, "rssi_samples": [-70, -71, -69]},
                                 {"source": "c", "mean_rssi": -91.0, "rssi_samples": [-91] * 55}], **kw}


def test_the_owners_points_count_for_what_was_really_heard_and_old_ones_less():
    [e] = se.from_points([point()], FL, NOW, when)
    assert e[:4] == (1.0, 2.0, 1, se.CARRY_HEIGHT_M) and set(e[4]) == {"a", "b"} and e[5] == se.POINT_SD, "a remembered number is no reading"
    [old] = se.from_points([point(collected_at="2026-03-13T01:36:00Z")], FL, NOW, when)
    assert old[5] == se.OLD_SD and se.from_points([point(collected_at="?")], FL, NOW, when)[0][5] == se.OLD_SD
    src = point()
    se.from_points([src], FL, NOW, when)
    assert src == point(), "nothing of the owner's is changed"


def test_what_is_no_point_of_the_owners_here():
    for p in (point(label="[robot] bo_1 Kitchen (tag 0.1 m above the floor)"), point(floor_id="attic"), point(x_m=None),
              point(scanner_readings=[]), None):
        assert se.from_points([p], FL, NOW, when) == [], p
    pins = [point(id=f"a{k}", label="[auto] TV", device_id="tv") for k in range(50)]
    assert {e[6] for e in se.from_points(pins, FL, NOW, when)} == {"pinned:tv"}, "fifty copies of one spot: one look at it"
