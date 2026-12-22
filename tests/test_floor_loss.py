# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Floor loss only where a floor is, at the house's own value (floor_loss.py; positioning_floor_loss).

Every floor between a receiver and a device cost 10 dB, through an open stairwell and over a room that rises into the
floor above too. Now a path is charged only for the floors it really crosses, where the drawn stairs and the rooms'
heights say there is one, at a value the house's own visits are fitted with (ITU-R P.1238's 5 dB the prior). Off, every
number is what it was. Nothing here is anybody's house.
"""

from __future__ import annotations

import copy
import math
import random

import pytest

from custom_components.padspan_ha import floor_loss as fl
from custom_components.padspan_ha import radio_model as rm
from custom_components.padspan_ha.heldout import SpatialSite
from custom_components.padspan_ha.presence_rules import is_outdoor_floor


def _rect(x0, y0, x1, y1, floor):
    return {"type": "poly", "floor_id": floor, "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


STACK = {"main": 0, "upper": 1}
BASES = {"main": 0.0, "upper": 3.0}
# A tall hall (x 0..4) and a room beside it (x 4..10) downstairs; upstairs a room over the room (4..10) and a
# gallery over the hall's west half (0..2) only; a stair in the room's far corner.
GEOMETRY = {"Hall": _rect(0, 0, 4, 6, "main"), "Room": _rect(4, 0, 10, 6, "main"),
            "Gallery": _rect(0, 0, 2, 6, "upper"), "Above": _rect(4, 0, 10, 6, "upper")}
META = {"Hall": {"height_m": 5.5}}
STAIR = {"fur_00000001": {"recipe": {"kind": "stairs", "params": {"shape": "straight", "to_floor": "upper"},
                                     "width_m": 1.0, "depth_m": 3.0, "height_m": 3.0},
                          "floor_id": "main", "x_m": 9.0, "y_m": 4.0, "rotation": 0.0}}


def _slabs(db=fl.PRIOR_DB, meta=META, pieces=STAIR, geometry=GEOMETRY):
    return fl.Slabs(geometry, meta, BASES, STACK, pieces, db=db, outdoor=is_outdoor_floor)


def test_a_floor_counts_only_where_the_path_goes_through_one():
    s = _slabs()
    rx = (9.0, 4.0, 5.4)                                  # a receiver upstairs, right over the stair
    assert s.crossed("upper", rx, "main", (9.0, 4.0, 1.0)) == 0.0      # straight up the stairwell
    assert s.crossed("upper", rx, "main", (6.0, 1.0, 1.0)) == 1.0      # through the room's ceiling
    # The tall hall's east half has no floor over it; its west half has the gallery's.
    assert s.crossed("upper", (3.0, 3.0, 5.4), "main", (3.0, 3.0, 1.0)) == 0.0
    assert s.crossed("upper", (1.0, 3.0, 5.4), "main", (1.0, 3.0, 1.0)) == 1.0
    # A hall of the floor's own height has a floor over it everywhere.
    assert _slabs(meta={}).crossed("upper", (3.0, 3.0, 5.4), "main", (3.0, 3.0, 1.0)) == 1.0
    # No stairs drawn: that path goes through the room's ceiling.
    assert _slabs(pieces={}).crossed("upper", rx, "main", (9.0, 4.0, 1.0)) == 1.0
    assert s.loss("upper", rx, "main", (6.0, 1.0, 1.0)) == fl.PRIOR_DB


def test_where_the_line_crosses_is_where_it_reaches_that_floor_a_raised_room_higher():
    """The line from a device on the floor of the room to a receiver high in the gallery reaches the upper floor's
    height over the room: a floor. Raise the room upstairs by a metre and the line reaches that room's floor only past
    its edge, over the open half of the tall hall: none."""
    a, b = (1.0, 3.0, 6.5), (8.0, 3.0, 0.2)
    assert _slabs(pieces={}).crossed("upper", a, "main", b) == 1.0
    raised = _slabs(pieces={}, meta={**META, "Above": {"floor_raise_m": 1.0}})
    assert raised.crossed("upper", a, "main", b) == 0.0


def test_a_place_not_known_counts_every_floor_and_stacking_not_known_counts_one():
    s = _slabs()
    assert s.crossed("upper", (9.0, 4.0, 5.4), "main", (None, None, 1.0)) == 1.0
    assert s.crossed("attic", (9.0, 4.0, 5.4), "main", (9.0, 4.0, 1.0)) == 1.0
    assert s.crossed("main", (9.0, 4.0, 2.0), "main", (1.0, 1.0, 1.0)) == 0.0


def test_off_the_loss_is_the_flat_rule_it_always_was():
    site = SpatialSite(positions={"r": (1.0, 1.0, "upper")}, fit_sources={"r"}, ref=-59.0, n_exp=2.5,
                       stack_idx={"b": 0, "main": 1, "upper": 2}, abs_z={}, floor_bases={})
    for fa, fb in (("upper", "main"), ("upper", "b"), ("upper", "nowhere"), ("main", "main")):
        a, b = site.stack_idx.get(fa), site.stack_idx.get(fb)
        old = rm.SLAB_DB * (1 if a is None or b is None else abs(a - b))
        assert fl.between(site, (1.0, 1.0, fa), 2.4, 3.0, 3.0, 1.0, fb) == old


def _house_site(slabs=None):
    pos = {"m1": (1.0, 1.0, "main"), "m2": (9.0, 1.0, "main"), "m3": (5.0, 5.0, "main"),
           "u1": (1.0, 5.0, "upper"), "u2": (9.0, 5.0, "upper"), "u3": (5.0, 1.0, "upper")}
    return SpatialSite(positions=pos, fit_sources=set(pos), ref=-59.0, n_exp=2.5, stack_idx=STACK,
                       abs_z={s: BASES[p[2]] + 2.4 for s, p in pos.items()}, floor_bases=BASES, dev_h=1.0, slabs=slabs)


def _visits(true_db: float, seed: int = 4, n: int = 60) -> list[dict]:
    """Calibration points of a house whose floors take true_db, read through the model the fit assumes."""
    rng, site = random.Random(seed), _house_site()
    slabs = _slabs(db=true_db, pieces={}, meta={})
    pts = []
    for i in range(n):
        f = ("main", "upper")[i % 2]
        x, y = rng.uniform(0.5, 9.5), rng.uniform(0.5, 5.5)
        rd = []
        for s, (sx, sy, sf) in site.positions.items():
            z = BASES[f] + 1.0
            d = math.sqrt((x - sx) ** 2 + (y - sy) ** 2 + (site.abs_z[s] - z) ** 2)
            r = -60.0 - 25.0 * math.log10(max(0.3, d)) - slabs.loss(sf, (sx, sy, site.abs_z[s]), f, (x, y, z)) + rng.gauss(0, 1.0)
            rd.append({"source": s, "mean_rssi": round(r, 1)})
        pts.append({"id": f"p{i}", "device_id": f"tag{i % 3}", "x_m": x, "y_m": y, "floor_id": f, "scanner_readings": rd})
    return rm.visits(pts)


def test_what_is_kept_of_a_floor_is_the_floor_itself():
    """Live positions ask the floors for every receiver of every device each poll, so what a floor is at a spot is
    kept per square: away from an edge it is what working it out exactly gives."""
    sl = _slabs()
    rng = random.Random(2)
    for _ in range(2000):
        x, y = rng.uniform(-1.0, 11.0), rng.uniform(-1.0, 7.0)
        near_edge = min(abs(x - v) for v in (0.0, 2.0, 4.0, 8.5, 9.5, 10.0)) < fl.GRID_M or \
            min(abs(y - v) for v in (0.0, 2.5, 5.5, 6.0)) < fl.GRID_M
        if not near_edge:
            assert sl._open(0, x, y) == sl.open_at(0, x, y), (x, y)
    assert len(sl._cells) > 0 and all(k[0] == 0 for k in sl._cells)


def test_what_is_kept_of_the_floors_is_begun_again_at_its_limit(monkeypatch):
    """At most GRID_MAX squares are kept (a few MB at the most): the next square begins it again, and what is asked
    after that is still what working it out exactly gives."""
    assert fl.GRID_MAX <= 50_000
    monkeypatch.setattr(fl, "GRID_MAX", 5)
    sl = _slabs()
    xs = [2.05 + 0.1 * i for i in range(5)]
    for x in xs:
        sl._cell(0, x, 3.05)
    assert len(sl._cells) == 5
    assert sl._cell(0, 7.05, 3.05) == (sl._raise_above(0, 7.05, 3.05), sl.open_at(0, 7.05, 3.05))
    assert list(sl._cells) == [(0, 70, 30)]
    assert sl._cell(0, xs[0], 3.05) == (sl._raise_above(0, xs[0], 3.05), sl.open_at(0, xs[0], 3.05)) and len(sl._cells) == 2


def test_the_value_learnt_reads_each_reading_through_its_floors_once():
    """learn puts each reading back at no value and at 1 dB a floor, and every other value from those two: the same
    readings as working each value out again."""
    vs = _visits(6.0)
    site = _house_site(_slabs(pieces={}, meta={}))
    s = copy.copy(site)
    s.slabs = site.slabs.with_db(0.0)
    t0 = rm.terms(vs, s)
    s.slabs = site.slabs.with_db(1.0)
    t1 = rm.terms(vs, s)
    s.slabs = site.slabs.with_db(7.5)
    t75 = rm.terms(vs, s)
    for r0, r1, r in zip(t0, t1, t75):
        assert [(a, x, pytest.approx(y0 + 7.5 * (y1 - y0))) for (a, x, y0), (_a, _x, y1) in zip(r0, r1)] == r


@pytest.mark.parametrize("true_db", [4.0, 9.0])
def test_the_house_value_is_learnt_from_its_own_readings(true_db):
    vs = _visits(true_db)
    got = fl.learn(vs, _house_site(_slabs(pieces={}, meta={})))
    assert got["learnt"] is True and got["rows"] >= fl.MIN_ROWS
    assert abs(got["db"] - true_db) <= 1.5, got


def test_too_few_readings_through_a_floor_keep_the_prior_and_the_value_stays_in_bounds():
    vs = _visits(9.0, n=4)
    got = fl.learn(vs, _house_site(_slabs(pieces={}, meta={})))
    assert got == {**got, "db": fl.PRIOR_DB, "learnt": False}
    big = fl.learn(_visits(40.0), _house_site(_slabs(pieces={}, meta={})))
    assert fl.DB_MIN <= big["db"] <= fl.DB_MAX


def test_the_radio_model_charges_a_floor_only_where_the_site_says_one_is():
    """radio_model.row puts back what the floors took: 10 dB a floor off, the house's value through real floors on."""
    v = {"sender": "t", "floor_id": "main", "x_m": 9.0, "y_m": 4.0, "h": None, "rx": {"u": -70.0}}
    pos = {"u": (9.0, 4.0, "upper")}
    off = SpatialSite(positions=pos, fit_sources={"u"}, ref=-59.0, n_exp=2.5, stack_idx=STACK, abs_z={"u": 5.4},
                      floor_bases=BASES, dev_h=1.0)
    on = SpatialSite(positions=pos, fit_sources={"u"}, ref=-59.0, n_exp=2.5, stack_idx=STACK, abs_z={"u": 5.4},
                     floor_bases=BASES, dev_h=1.0, slabs=_slabs(db=6.0))
    assert rm.row(v, "u", off)[1] == -70.0 + rm.SLAB_DB
    assert rm.row(v, "u", on)[1] == -70.0                      # up the stairwell: nothing to put back
    assert rm.row({**v, "x_m": 6.0, "y_m": 1.0}, "u", on)[1] == -64.0
