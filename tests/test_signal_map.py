# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The signal map and the path (signal_map.py), on a made-up house whose truth is known: two floors, walls and furniture
that bend every receiver's signal by up to 10 dB away from any distance law, readings with 4 dB of noise. A device is moved
through it and the answer is measured against where it really was."""

from __future__ import annotations

import math
import random
import statistics

import pytest

from custom_components.padspan_ha import signal_map as sm

ROOMS = [("Living", 0, [(0, 0), (8, 0), (8, 5), (0, 5)]), ("Kitchen", 0, [(8, 0), (12, 0), (12, 5), (8, 5)]),
         ("Hall", 0, [(0, 5), (12, 5), (12, 7), (0, 7)]),
         ("Bedroom", 1, [(0, 0), (6, 0), (6, 7), (0, 7)]), ("Office", 1, [(6, 0), (12, 0), (12, 7), (6, 7)])]
FLOOR_Z = [0.0, 2.8]
RX = {"a": (0.3, 0.3, 0, 2.2), "b": (7.7, 4.7, 0, 1.0), "c": (11.7, 0.4, 0, 2.2), "d": (4.0, 6.8, 0, 0.5), "e": (11.5, 6.7, 0, 2.0),
      "f": (0.4, 6.6, 1, 2.2), "g": (6.1, 0.4, 1, 1.0), "h": (11.6, 6.6, 1, 2.2)}
CELLS = sm.cells_of(ROOMS)


def _field(rng):
    """What each receiver hears beyond the law, place by place: the walls and the furniture, the same every day."""
    bumps = {r: [(rng.uniform(0, 12), rng.uniform(0, 7), rng.randrange(2), rng.gauss(0, 7), rng.uniform(1.2, 2.5)) for _ in range(26)]
             for r in RX}

    def heard(r, x, y, f, h=0.5):
        px, py, pf, pz = RX[r]
        d = max(0.5, math.sqrt((x - px) ** 2 + (y - py) ** 2 + (FLOOR_Z[f] + h - FLOOR_Z[pf] - pz) ** 2))
        bent = sum(a * math.exp(-((x - u) ** 2 + (y - v) ** 2) / (2 * w * w)) for u, v, g, a, w in bumps[r] if g == f)
        return -60.0 - 24.0 * math.log10(d) - 10.0 * abs(f - pf) + max(-10.0, min(10.0, bent))
    return heard


def _reading(heard, rng, x, y, f, noise=4.0, weaker=0.0, h=0.5):
    q = {r: heard(r, x, y, f, h) - weaker + rng.gauss(0, noise) for r in RX}
    return {r: v for r, v in q.items() if v > -97}


def _drive(floor=0, lane=1.0):
    """Back and forth over a floor, a reading every 2.5 m or so of lane (10 s at a robot's pace)."""
    out, x, k = [], 0.5, 0
    while x < 12:
        ys = [0.6 + 0.6 * j for j in range(10)]
        out += [(x, y, floor) for y in (ys if k % 2 == 0 else ys[::-1])]
        x, k = x + lane, k + 1
    return out


def _walk(rng, n=120, floor=0):
    """Somebody moving: 0.2 m/s towards one place after another."""
    x, y, out = 2.0, 2.0, []
    tx, ty = 10.0, 6.0
    for _ in range(n):
        d = math.hypot(tx - x, ty - y)
        if d < 2.0:
            tx, ty = rng.uniform(0.5, 11.5), rng.uniform(0.5, 6.5)
            d = math.hypot(tx - x, ty - y)
        x, y = x + 2.0 * (tx - x) / max(d, 2.0), y + 2.0 * (ty - y) / max(d, 2.0)
        out.append((x, y, floor))
    return out


def _room(x, y, f):
    return next((n for n, g, p in ROOMS if g == f and p[0][0] <= x < p[2][0] and p[0][1] <= y < p[2][1]), "")


def _follow(m, walk, heard, rng, **kw):
    """(typical error in metres, share of readings in the right room, share on the right floor, the path)"""
    p, e, ok, fl = sm.Path(m), [], 0, 0
    for k, (x, y, f) in enumerate(walk):
        w = p.step(1000.0 + 10 * k, _reading(heard, rng, x, y, f, **kw))
        if k < 3:
            continue                                    # it starts knowing nothing
        fl += w["floor"] == f
        ok += w["room"] == _room(x, y, f)
        e.append(math.hypot(w["x"] - x, w["y"] - y) if w["floor"] == f else 99.0)
    return statistics.median(e), ok / len(e), fl / len(e), p


@pytest.fixture(scope="module")
def house():
    rng = random.Random(7)
    heard = _field(rng)
    drive = [(x, y, f, 0.5, _reading(heard, rng, x, y, f), 4.0, "clean1") for x, y, f in _drive(0)]
    return heard, drive, sm.SignalMap(CELLS, RX, drive, FLOOR_Z, 0.5)


def test_a_moving_device_is_followed_within_a_metre_or_so_where_a_robot_has_driven(house):
    heard, _drive_, m = house
    err, room, floor, _p = _follow(m, _walk(random.Random(3)), heard, random.Random(4))
    assert err < 1.3 and room > 0.75 and floor > 0.97, (err, room, floor)


def test_it_is_the_evidence_and_the_path_that_do_it(house):
    """Each half alone is worse: the law without evidence; and every reading a fresh guess, which a device that stands
    or strolls jumps about by (it is typically as near, but far off far more often)."""
    heard, _drive_, m = house
    walk = _walk(random.Random(3))
    assert _follow(_Law(), walk, heard, random.Random(4))[0] > 1.5 * _follow(m, walk, heard, random.Random(4))[0]
    rng, p, path, alone = random.Random(4), sm.Path(m), [], []
    for k, (x, y, f) in enumerate([c for c in _drive(0, 2.0) for _ in range(3)]):       # 0.6 m every 30 s
        q = _reading(heard, rng, x, y, f, noise=6.0)
        for out, w in ((path, p.step(10.0 * k, q)), (alone, sm.Path(m).step(0.0, q))):
            out.append(math.hypot(w["x"] - x, w["y"] - y) if w["floor"] == f else 99.0)
    far = [sorted(e)[int(0.8 * len(e))] for e in (path, alone)]
    assert far[0] < 0.8 * far[1] and statistics.median(path) < statistics.median(alone), far


class _Law(sm.SignalMap):
    """Free space and nothing else."""

    def __init__(self):
        self.cells, self.know, self.squares = CELLS, [0.0] * len(CELLS), 0
        self.mu = {r: [sm.LAW[0] + sm.LAW[1] * math.log10(max(0.5, math.sqrt((x - px) ** 2 + (y - py) ** 2
                       + (FLOOR_Z[f] + 0.5 - FLOOR_Z[pf] - pz) ** 2))) + sm.LAW[2] * abs(f - pf) for x, y, f, _n in CELLS]
                   for r, (px, py, pf, pz) in RX.items()}
        self.var = {r: [sm.SPREAD_DB ** 2] * len(CELLS) for r in RX}
        self.noise, self.ix, self.coarse = {}, {sm._ix(c): n for n, c in enumerate(CELLS)}, range(len(CELLS))


def test_one_good_minute_in_each_room_is_worth_a_lot_without_a_robot(house):
    heard, _drive_, _m = house
    rng = random.Random(9)
    spots = [(4, 2.5, 0), (10, 2.5, 0), (3, 6, 0), (9, 6, 0), (3, 3.5, 1), (9, 3.5, 1)]
    ev = [(x, y, f, 0.5, _reading(heard, rng, x, y, f), 4.0, f"spot{i}") for i, (x, y, f) in enumerate(spots) for _ in range(6)]
    m = sm.SignalMap(CELLS, RX, ev, FLOOR_Z, 0.5)
    walk = _walk(random.Random(3))
    err, _room_, floor, _p = _follow(m, walk, heard, random.Random(4))
    assert m.squares == 6, "a minute in one spot is one look at it"
    assert err < _follow(_Law(), walk, heard, random.Random(4))[0] and floor > 0.95, (err, floor)


def test_upstairs_stays_upstairs_though_only_downstairs_was_driven(house):
    heard, _drive_, m = house
    walk = _walk(random.Random(5), 60, 1)
    _err, _r, floor, _p = _follow(m, walk, heard, random.Random(6))
    assert floor > 0.9, floor
    w = _p.where()
    assert w["know"] < 0.05, "and it says that nothing is known there, for the caller to leave it to the older methods"


def test_where_nothing_was_measured_the_law_stands_with_its_doubt(house):
    _h, drive, m = house
    up = [c for c, cell in enumerate(CELLS) if cell[2] == 1]
    assert all(m.know[c] == 0 and m.var["a"][c] == sm.SPREAD_DB ** 2 for c in up)
    down = [c for c, cell in enumerate(CELLS) if cell[2] == 0]
    assert statistics.fmean(m.know[c] for c in down) > 1 and max(m.var["a"][c] for c in down) < 0.8 * sm.SPREAD_DB ** 2
    assert sm.SignalMap(CELLS, RX, [], FLOOR_Z).mu == {} and sm.Path(sm.SignalMap(CELLS, RX, [], FLOOR_Z)).step(0, {"a": -60, "b": -70}) is None


def test_old_doubtful_points_give_way_to_fresh_ones_and_stay_where_there_are_none(house):
    """The owner's old points (one stale number a receiver) beside a drive: the same answer as without them. No purge needed."""
    heard, drive, m = house
    rng = random.Random(11)
    old = [(x, y, 0, 1.0, {r: -75.0 + rng.gauss(0, 9) for r in ("a", "b", "c")}, 12.0, f"own{i}")
           for i, (x, y) in enumerate((rng.uniform(0.5, 11.5), rng.uniform(0.5, 6.5)) for _ in range(40))]
    walk = _walk(random.Random(3))
    with_old = _follow(sm.SignalMap(CELLS, RX, drive + old, FLOOR_Z, 0.5), walk, heard, random.Random(4))[0]
    assert with_old < _follow(m, walk, heard, random.Random(4))[0] + 0.25, with_old


def test_a_phone_heard_weaker_than_the_robots_beacon_is_followed_too_and_its_strength_learned(house):
    heard, _drive_, m = house
    err, _room_, floor, p = _follow(m, _walk(random.Random(3)), heard, random.Random(4), weaker=9.0)
    assert err < 1.5 and floor > 0.9 and -13 < p.strength < -4, (err, floor, p.strength)


def test_a_device_not_heard_for_a_while_can_be_anywhere_again(house):
    heard, _drive_, m = house
    rng, p = random.Random(1), sm.Path(m)
    for k in range(6):
        p.step(10.0 * k, _reading(heard, rng, 1.0, 1.0, 0))
    w = p.step(50.0 + sm.LOST_S + 10, _reading(heard, rng, 11.0, 1.0, 0, noise=0.5))
    assert w["x"] > 8, w
    p = sm.Path(m)
    for k in range(6):
        p.step(10.0 * k, _reading(heard, rng, 1.0, 1.0, 0))
    assert p.step(60.0, {"a": -50.0}) is None and p.p is not None, "one receiver says too little; what is known stays"


def test_a_path_gone_wrong_finds_itself_again(house):
    heard, _drive_, m = house
    rng, p = random.Random(2), sm.Path(m)
    for k in range(8):
        p.step(10.0 * k, _reading(heard, rng, 1.0, 1.0, 0))
    for k in range(8, 12):                              # carried to the far corner in a pocket nobody heard
        w = p.step(10.0 * k, _reading(heard, rng, 11.0, 4.0, 0, noise=2.0))
    assert math.hypot(w["x"] - 11, w["y"] - 4) < 2.5, w


def test_a_path_goes_on_over_a_newer_map_of_the_same_house(house):
    heard, drive, m = house
    rng, p = random.Random(2), sm.Path(m)
    for k in range(6):
        p.step(10.0 * k, _reading(heard, rng, 3.0, 2.5, 0, weaker=8.0))
    was, newer = (p.where(), p.strength), sm.SignalMap(CELLS, RX, drive[::2], FLOOR_Z, 0.5)
    assert p.onto(newer) and p.m is newer and (p.where()["x"], p.strength) == (was[0]["x"], was[1])
    assert not p.onto(sm.SignalMap(CELLS[:-1], RX, drive, FLOOR_Z, 0.5)) and p.m is newer, "another house: it starts afresh"


def test_the_reading_alone_says_how_sure_it_is_of_the_floor_whatever_the_path_believes(house):
    """Reviewed 2026-12-16: on floors nobody measured a path talked itself onto the measured one, reading by reading."""
    heard, _drive_, m = house
    rng, p = random.Random(3), sm.Path(m)
    for k in range(10):
        w = p.step(10.0 * k, _reading(heard, rng, 3.0, 2.5, 0))
    assert w["floor"] == 0 and w["alone"] > 0.8
    up = _reading(heard, rng, 3.0, 3.0, 1, noise=1.0)
    w = p.step(101.0, up)
    q = sm.Path(m).step(0.0, up)
    other = w["alone"] if w["floor"] == q["floor"] else 1 - w["alone"]
    assert q["floor"] == 1 and abs(other - q["alone"]) < 0.1, (w, q)


def test_a_receiver_that_swings_from_day_to_day_counts_for_less(house):
    """Its noise is what two cleans' readings of one place differ by."""
    heard, _drive_, _m = house
    rng, ev = random.Random(8), []
    for n in range(3):
        day = rng.choice((-9.0, 9.0)) if n else 0.0
        ev += [(x, y, f, 0.5, {r: v + (day if r == "a" else 0.0) for r, v in _reading(heard, rng, x, y, f).items()}, 4.0, f"clean{n}")
               for x, y, f in _drive(0)]
    m = sm.SignalMap(CELLS, RX, ev, FLOOR_Z, 0.5)
    assert sm.READ_MIN <= m.noise["b"] < m.noise["a"] <= sm.READ_MAX, m.noise
    assert sm.SignalMap(CELLS, RX, ev[:3], FLOOR_Z, 0.5).noise == {}, "too little to say"


def test_readings_closer_together_weigh_less_each(house):
    heard, _drive_, m = house
    q = _reading(heard, random.Random(1), 3.0, 2.5, 0)
    full, half = sm.Path(m), sm.Path(m)
    full.step(0.0, q)
    half.step(0.0, q, 0.5)
    half.step(0.5, q, 0.5)
    once = sm.Path(m)
    once.step(0.0, q, 0.5)
    assert max(once.p) < max(half.p) and abs(max(half.p) - max(full.p)) < 0.35 * max(full.p)


def test_what_was_measured_next_door_is_no_knowledge_of_this_room(house):
    """The owner's garage, 2026-12-16: a robot in the laundry beside it, and the garage passed for known."""
    heard, _drive_, _m = house
    rng = random.Random(5)
    ev = [(7.75, 0.25 + 0.5 * k, 0, 0.5, _reading(heard, rng, 7.75, 0.25 + 0.5 * k, 0), 4.0, "clean") for k in range(9)]
    m = sm.SignalMap(CELLS, RX, ev, FLOOR_Z, 0.5)
    by = {c[3]: max(m.know[i] for i, d in enumerate(CELLS) if d[3] == c[3]) for c in CELLS}
    assert by["Living"] > 2 and by["Kitchen"] == 0, by
    near = {n: next(i for i, c in enumerate(CELLS) if c[:3] == (x, 2.25, 0)) for n, x in (("this side", 7.25), ("that side", 8.25))}
    assert m.var["a"][near["this side"]] < m.var["a"][near["that side"]] < sm.SPREAD_DB ** 2, "a hint of it, through the wall"


def test_cells_fill_the_rooms_and_the_smallest_room_has_one():
    assert {c[3] for c in CELLS} == {r[0] for r in ROOMS}
    assert abs(sum(c[3] == "Living" for c in CELLS) * sm.CELL_M ** 2 - 40) < 2
    assert sm.cells_of([("Closet", 0, [(0.05, 0.05), (0.2, 0.05), (0.2, 0.2), (0.05, 0.2)]), ("Line", 0, [(0, 0), (1, 1)])]) \
        == [(0.25, 0.25, 0, "Closet")], "on the house's own grid, so a path can go in and out of it"


def test_the_same_evidence_gives_the_same_map_whatever_its_order(house):
    _h, drive, m = house
    again = sm.SignalMap(CELLS, RX, drive[::-1], FLOOR_Z, 0.5)
    assert all(abs(a - b) < 1e-6 for r in m.mu for a, b in zip(m.mu[r], again.mu[r], strict=True))


def test_a_room_measured_under_rooms_never_measured_names_them_and_one_measured_on_both_floors_nothing(house):
    """SignalMap.unmeasured_stacked, for "Floor unsure" (2026-12-22). The owner's house: a phone in the office upstairs
    reads as one in the Entry under it, the only floor a robovac measured, and the map named the Entry as if it were
    sure. Whatever lies over or under most of a measured room, and was never measured itself, is where it may be too."""
    heard, drive, m = house
    assert m.unmeasured_stacked(0.5, 0.5) == {"Living": [(1, "Bedroom")], "Kitchen": [(1, "Office")], "Hall": [(1, "Bedroom")]}
    rng = random.Random(5)
    up = [(x, y, f, 0.5, _reading(heard, rng, x, y, f), 4.0, "clean2") for x, y, f in _drive(1)]
    assert sm.SignalMap(CELLS, RX, drive + up, FLOOR_Z, 0.5).unmeasured_stacked(0.5, 0.5) == {}, "measured on both floors"


def _book(rooms, measured, storeys):
    """A map's bookkeeping alone: its cells, what is measured where, the storeys."""
    m = sm.SignalMap.__new__(sm.SignalMap)
    m.cells, m.storeys = sm.cells_of(rooms), storeys
    m.ix, m.know = {sm._ix(c): n for n, c in enumerate(m.cells)}, [3.0 if c[3] in measured else 0.0 for c in m.cells]
    return m


@pytest.mark.parametrize("loft,want", [(3.0, [(0, "Suite")]), (6.0, [(0, "Suite"), (2, "Loft")])])
def test_any_floor_over_or_under_the_basement_too_where_most_of_the_room_is_stacked(loft, want):
    """Floors 0 to 3: basement, main, upper, and a garden on the main floor's storey (no slab between them: its patio,
    drawn where the den is, is neither over nor under it). Only a room the map measured, and only most of it: a loft
    over 3 of the den's 8 m is a corner of it. Each side's room covers the most of it, the side covering more first."""
    rooms = [("Den", 1, [(0, 0), (8, 0), (8, 5), (0, 5)]), ("Kitchen", 1, [(8, 0), (12, 0), (12, 5), (8, 5)]),
             ("Hall", 1, [(0, 5), (12, 5), (12, 7), (0, 7)]), ("Suite", 0, [(0, 0), (8, 0), (8, 5), (0, 5)]),
             ("Loft", 2, [(0, 0), (loft, 0), (loft, 5), (0, 5)]), ("Office", 2, [(8, 0), (12, 0), (12, 5), (8, 5)]),
             ("Study", 2, [(0, 5), (12, 5), (12, 7), (0, 7)]), ("Patio", 3, [(0, 0), (8, 0), (8, 5), (0, 5)])]
    m = _book(rooms, {"Den", "Kitchen", "Hall", "Study"}, [0, 1, 2, 1])
    assert m.unmeasured_stacked(0.5, 0.5) == {"Den": want, "Kitchen": [(2, "Office")]}
    m = _book(rooms, {"Suite"}, [0, 1, 2, 1])
    assert m.unmeasured_stacked(0.5, 0.5) == {"Suite": [(1, "Den")]}, "a measured basement: the room over it"
    assert _book(rooms, set(), [0, 1, 2, 1]).unmeasured_stacked(0.5, 0.5) == {}, "nothing measured: nothing to say"


def _box(x0, x1, y0=0, y1=5):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_over_a_room_is_what_the_nearest_storey_with_anything_there_has_over_each_part_of_it():
    """A hall two storeys high: over most of it the loft, a storey further up; a gallery over the rest of it is the
    nearest storey there. Each cell looks as far as the first storey with anything drawn over it."""
    rooms = [("Hall", 0, _box(0, 8)), ("Gallery", 1, _box(0, 2)), ("Loft", 2, _box(0, 8))]
    m = _book(rooms, {"Hall", "Gallery"}, [0, 1, 2])
    assert m.unmeasured_stacked(0.5, 0.5) == {"Hall": [(2, "Loft")], "Gallery": [(2, "Loft")]}
    m = _book(rooms, {"Hall"}, [0, 1, 2])
    assert m.unmeasured_stacked(0.5, 0.5) == {"Hall": [(2, "Loft")]}, "the gallery unmeasured too, the loft over more"
    m = _book([("Hall", 0, _box(0, 8)), ("Gallery", 1, _box(0, 6)), ("Loft", 2, _box(0, 8))], {"Hall", "Gallery"}, [0, 1, 2])
    assert m.unmeasured_stacked(0.5, 0.5) == {"Gallery": [(2, "Loft")]}, \
        "a measured gallery over most of the hall: only a quarter of it has the loft as the nearest thing over it"


def test_a_part_of_a_room_counts_once_whatever_floors_share_the_storey_over_it():
    """A garden on the main floor's storey, its patio drawn where the den is: a basement suite under both counts each
    of its cells once. Den and patio cover three eighths of it, the kitchen (measured) the rest: not most of it."""
    rooms = [("Suite", 0, _box(0, 8)), ("Den", 1, _box(0, 3)), ("Kitchen", 1, _box(3, 8)), ("Patio", 2, _box(0, 3))]
    assert _book(rooms, {"Suite", "Kitchen"}, [0, 1, 1]).unmeasured_stacked(0.5, 0.5) == {}
    m = _book(rooms, {"Suite"}, [0, 1, 1])
    assert m.unmeasured_stacked(0.5, 0.5) == {"Suite": [(1, "Kitchen")]}, "the room over the most of it"
