"""A room adjusted, and what stands in it (plan_carry.place_in_room, frame_of, rooms_adjust; the owner, 2026-12-27).

"When a plan's room is adjusted, items in that room generally should be placed in x and y to the closest wall, on those
two planes, the same distance as before the resize/shift. Better than have it maybe now sit outside the room."

Held here: the rule itself on random rooms (rectangles and L-shaped rooms, shifts, resizes, hard shrinks): each thing in
the room is inside it after, on x and y its distance to its nearest wall kept, its share of the way across kept where the
room shrank past it; the edge cases decided once (exactly between two walls, a wall split, a turn, a round room); each
thing's frame (the room and the plan it was given in) and its record; the room editor's Save moving what stands in the
room and nothing else, calibration points by the store's one way (backup first, Undo), shown before the press; and the
week review's two carry-along findings (2026-12-22, section 7, B1 and B2). No real house data.
"""
from __future__ import annotations

import math
from types import SimpleNamespace
import random

import pytest

from custom_components.padspan_ha import plan_carry as C
from custom_components.padspan_ha.const import DATA_HOUSE3D, DATA_SUBZONES, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups


def _rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _rule(v, a, b, a2, b2):
    """The owner's rule on one axis, written out apart from the code: a thing between walls at a and b (now a2, b2)
    keeps its distance to the nearer; exactly between them, or where that distance would take it past the middle of the
    room as it now is, it keeps its share of the way across."""
    d_lo, d_hi, span = v - a, b - v, b2 - a2
    if abs(d_lo - d_hi) < 0.001 or min(d_lo, d_hi) > span / 2:
        return a2 + span * d_lo / (d_lo + d_hi)
    return a2 + d_lo if d_lo < d_hi else b2 - d_hi


def _within(q, P):
    return C._inside(q[0], q[1], P) or C._edge_dist(q[0], q[1], P) <= 0.0015  # noqa: SLF001


# ── The rule, on random rooms ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("seed", range(60), ids=[f"rect{i}" for i in range(60)])
def test_in_a_rectangle_each_thing_keeps_its_distance_to_its_nearest_walls_and_stays_inside(seed):
    rnd = random.Random(seed)
    x0, y0, w, h = rnd.uniform(-6, 6), rnd.uniform(-6, 6), rnd.uniform(1.5, 9), rnd.uniform(1.5, 9)
    how = ("shift", "resize", "shrink")[seed % 3]
    dx, dy = rnd.uniform(-3, 3), rnd.uniform(-3, 3)
    if how == "shift":
        nx0, ny0, nx1, ny1 = x0 + dx, y0 + dy, x0 + w + dx, y0 + h + dy
    elif how == "resize":                                   # each wall on its own, the room never inside out
        nx0, ny0 = x0 + rnd.uniform(-2, 1), y0 + rnd.uniform(-2, 1)
        nx1, ny1 = max(nx0 + 0.6, x0 + w + rnd.uniform(-1, 2)), max(ny0 + 0.6, y0 + h + rnd.uniform(-1, 2))
    else:                                                   # to a fifth or less: most things are past the middle
        nx0, ny0 = x0 + dx, y0 + dy
        nx1, ny1 = nx0 + w * rnd.uniform(0.1, 0.2), ny0 + h * rnd.uniform(0.1, 0.2)
    A, B = _rect(x0, y0, x0 + w, y0 + h), _rect(nx0, ny0, nx1, ny1)
    pts = [[rnd.uniform(x0 + 0.01, x0 + w - 0.01), rnd.uniform(y0 + 0.01, y0 + h - 0.01)] for _ in range(40)]
    pts += [[x0, y0 + h / 3], [x0 + w, y0 + h / 2], [x0 + w / 2, y0]]          # on a wall: it stays on it
    for p, q in zip(pts, C.place_in_room(A, B, pts)):
        assert _within(q, B), (p, q, B)
        assert q[0] == pytest.approx(_rule(p[0], x0, x0 + w, nx0, nx1), abs=0.0011), (how, p, q)
        assert q[1] == pytest.approx(_rule(p[1], y0, y0 + h, ny0, ny1), abs=0.0011), (how, p, q)
        if how == "shift":
            assert q == pytest.approx([p[0] + dx, p[1] + dy], abs=0.0011), "a pure shift moves it with the room"


def _ell(xs, ys):
    """An L-shaped room: x breaks x0 < x1 < x2 and y breaks y0 < y1 < y2, the corner above x1 and y1 cut away."""
    (x0, x1, x2), (y0, y1, y2) = xs, ys
    return [[x0, y0], [x2, y0], [x2, y1], [x1, y1], [x1, y2], [x0, y2]]


@pytest.mark.parametrize("seed", range(60), ids=[f"ell{i}" for i in range(60)])
def test_in_an_l_shaped_room_the_nearest_walls_are_the_ones_across_the_thing_and_it_stays_inside(seed):
    """For a room that is not a rectangle, the walls a thing keeps its distance to are the ones a line along x (and
    along y) from it meets first; after the change they are the same walls, wherever they now are."""
    rnd = random.Random(1000 + seed)
    xs = sorted(rnd.uniform(-5, 8) for _ in range(3))
    ys = sorted(rnd.uniform(-5, 8) for _ in range(3))
    if min(b - a for a, b in zip(xs, xs[1:])) < 0.5 or min(b - a for a, b in zip(ys, ys[1:])) < 0.5:
        xs, ys = [0.0, 3.0, 7.0], [0.0, 2.5, 6.0]
    shift = [rnd.uniform(-2, 2), rnd.uniform(-2, 2)]
    grow = [[rnd.uniform(0.3, 1.8) for _ in range(2)] for _ in range(2)]        # each arm's length times this
    nxs = [xs[0] + shift[0], xs[0] + shift[0] + (xs[1] - xs[0]) * grow[0][0]]
    nxs.append(nxs[1] + (xs[2] - xs[1]) * grow[0][1])
    nys = [ys[0] + shift[1], ys[0] + shift[1] + (ys[1] - ys[0]) * grow[1][0]]
    nys.append(nys[1] + (ys[2] - ys[1]) * grow[1][1])
    A, B = _ell(xs, ys), _ell(nxs, nys)
    pts = []
    while len(pts) < 40:
        p = [rnd.uniform(xs[0], xs[2]), rnd.uniform(ys[0], ys[2])]
        if C._inside(p[0], p[1], A) and C._edge_dist(p[0], p[1], A) > 0.01:  # noqa: SLF001
            pts.append(p)
    for p, q in zip(pts, C.place_in_room(A, B, pts)):
        assert _within(q, B), (p, q, A, B)
        # The walls across it: on x the west wall and, below the cut, the far east wall, above it the inner one.
        right, right2 = (xs[2], nxs[2]) if p[1] < ys[1] else (xs[1], nxs[1])
        top, top2 = (ys[1], nys[1]) if p[0] > xs[1] else (ys[2], nys[2])
        want = [_rule(p[0], xs[0], right, nxs[0], right2), _rule(p[1], ys[0], top, nys[0], top2)]
        if C._inside(want[0], want[1], B) and C._edge_dist(want[0], want[1], B) > 0.002:  # noqa: SLF001
            assert q == pytest.approx(want, abs=0.0011), (p, q, want)


# ── The edge cases, each decided once ─────────────────────────────────────────────────────────────────────────────

def test_exactly_between_two_walls_it_stays_in_the_middle():
    A, B = _rect(0, 0, 4, 2), _rect(0, 0, 10, 2)
    assert C.place_in_room(A, B, [[2, 1], [1, 1], [3, 1]]) == [[5.0, 1.0], [1.0, 1.0], [9.0, 1.0]]


def test_a_room_shrunk_past_a_thing_keeps_its_share_of_the_way_across_and_never_crosses_the_middle():
    A, B = _rect(0, 0, 10, 2), _rect(0, 0, 3, 2)
    got = C.place_in_room(A, B, [[2, 1], [8, 1], [1, 1], [9.5, 1]])
    # 2 m from the west wall would be past the middle of a 3 m room: a fifth of the way across, as it was. 1 m and 0.5 m
    # are not, so they keep their distance.
    assert got == [[0.6, 1.0], [2.4, 1.0], [1.0, 1.0], [2.5, 1.0]]
    assert all(q[0] < 1.5 for q in got[::2]) and all(q[0] > 1.5 for q in got[1::2]), "each stays in its half"


def test_a_wall_split_or_removed_uses_the_rooms_extent():
    A = _rect(0, 0, 4, 4)
    B = [[0, 0], [6, 0], [6, 2], [6, 4], [0, 4]]               # the east wall split in two: five corners, not four
    assert C.place_in_room(A, B, [[1, 1], [3.5, 3]]) == [[1.0, 1.0], [5.5, 3.0]]
    assert C.place_in_room(B, A, [[5.5, 3]]) == [[3.5, 3.0]]


@pytest.mark.parametrize("deg", (-30, 12, 40), ids=["minus30", "plus12", "plus40"])
def test_a_turned_room_carries_what_stands_in_it_round_with_it(deg):
    """A turn under 45 degrees (a quarter turn can't be told from an outline listed from another corner: _paired)."""
    A = _rect(1, 1, 5, 3)
    c, a = [3.0, 2.0], math.radians(deg)
    B = [[q[0] + 2, q[1] - 1] for q in (C._rot(p, c, a) for p in A)]  # noqa: SLF001
    p = [1.5, 2.5]
    want = [v + d for v, d in zip(C._rot(p, c, a), (2, -1))]  # noqa: SLF001
    assert C.place_in_room(A, B, [p])[0] == pytest.approx(want, abs=0.0011)


def test_a_round_room_is_read_as_its_walls():
    A = C.room_polygon({"type": "circle", "cx_m": 0, "cy_m": 0, "r_m": 2})
    B = C.room_polygon({"type": "circle", "cx_m": 1, "cy_m": 0, "r_m": 3})
    assert len(A) == len(B) == C.CIRCLE_SIDES
    assert C.place_in_room(A, B, [[1.5, 0]])[0] == pytest.approx([3.5, 0.0], abs=0.0011), "0.5 m from its east wall, still"


def test_a_frame_record_holds_while_the_thing_stands_where_it_saw_it():
    rooms = {"Kitchen": _rect(1, 1, 5, 4), "Hall": _rect(6, 1, 9, 7)}
    both = lambda x, y: ["g1", "n1"]  # noqa: E731
    assert C.frame_of([[2, 2]], rooms) == {"room": "Kitchen", "map_id": None}
    assert C.frame_of([[0.5, 7]], rooms, reach=lambda x, y: ["n1"]) == {"room": None, "map_id": "n1"}
    assert C.frame_of([[0.5, 7]], rooms, reach=both) == {"room": None, "map_id": None}, "two plans hold it: neither says it is theirs"
    rec = {"room": None, "map_id": "n1", "at": [[0.5, 7]]}
    assert C.frame_of([[0.5, 7]], rooms, record=rec, reach=both) == {"room": None, "map_id": "n1"}, "it remembers the plan it was given on"
    assert C.frame_of([[0.6, 7]], rooms, record=rec, reach=both)["map_id"] is None, "placed again since: decided afresh"
    assert C.frame_of([[2, 2]], rooms, record={"room": "Gone", "map_id": None, "at": [[2, 2]]})["room"] == "Kitchen", "a room since removed"
    assert C.frame_of([[7, 2]], rooms, record={"room": None, "map_id": "n1", "at": [[7, 2]]})["room"] == "Hall", "a room drawn round it since"
    assert C.frame_of([[2, 2]], rooms, recorded_map="")["map_id"] == "", "a point recorded on no plan keeps that"
    assert C.frame_of([[6.2, 7.3]], rooms)["room"] == "Hall", "just outside a wall: that wall's room"
    assert C.frame_of([[5.5, 0]], rooms)["room"] is None


# ── The room editor's Save (rooms_adjust) on a made-up house ─────────────────────────────────────────────────────

def _house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_correct import _house as scan_house
    h, conn, mdl, ms, cal = scan_house(monkeypatch, tmp_path, disk)
    _run(mdl.async_set_scanner_position_m("UP:01", 2.0, 2.0, 2.4, "upper"))          # another floor, the same x and y
    return h, conn, mdl, ms, cal


_NEW = {"type": "poly", "points_m": [[2, 0], [8, 0], [8, 4], [2, 4]]}          # the kitchen, x 1-5 y 1-4, to x 2-8 y 0-4


def test_saving_an_adjusted_room_moves_what_stands_in_it_and_nothing_else(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    xy = lambda v: [v["x_m"], v["y_m"]]  # noqa: E731
    before = {"hall": xy(mdl.scanner_positions_m()["CC:DD"]), "up": xy(mdl.scanner_positions_m()["UP:01"]),
              "porch": xy(mdl.light_positions_m()["light.porch"]), "pts": {p["id"]: xy(p) for p in cal.data["points"]}}
    seen = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Kitchen": _NEW}, dry_run=True)
    assert seen == {"ok": True, "moves": {"receivers": 1, "points": 2, "devices": 1, "walls": 1, "beacons": 1, "zones": 2, "furniture": 1},
                    "points_hand": 1, "shift_m": seen["shift_m"]}, seen
    assert xy(mdl.scanner_positions_m()["AA:BB"]) == [2.0, 2.0] and cal.changes() == [], "saying what would move moves nothing"
    out = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Kitchen": _NEW})
    assert out["ok"] is True and out["rooms"] == ["Kitchen"] and out["moved"] == seen["moves"] and out["backup_id"], out
    assert [list(p[:2]) for p in mdl.room_geometry_m()["Kitchen"]["points_m"]] == _NEW["points_m"]
    # Each on x and y the same distance to its nearest walls: 1 m from the west wall stays 1 m from it.
    assert xy(mdl.scanner_positions_m()["AA:BB"]) == [3.0, 1.0]
    assert xy(mdl.light_positions_m()["light.kitchen"]) == [5.0, 3.0], "half way across stays half way across"
    assert xy(mdl.beacon_positions_m()["bk"]) == [3.0, 3.5]
    assert {b["name"]: b["points_m"] for b in mdl.rf_barriers_m()}["Kitchen north"] == [[2.0, 0.0], [8.0, 0.0]], "on its wall still"
    zs = {z["name"]: z for z in h.data[DOMAIN][DATA_SUBZONES].zones().values()}
    assert zs["Desk"]["points_m"] == [[3.0, 1.0], [5.0, 1.0], [5.0, 3.0]] and [zs["Sink"]["cx_m"], zs["Sink"]["cy_m"]] == [7.0, 3.0]
    assert xy(h.data[DOMAIN][DATA_HOUSE3D].data["pieces"]["fur_00000001"]) == [3.5, 2.0]
    by = {p["id"]: p for p in cal.data["points"]}
    assert xy(by["cp_a"]) == [3.0, 3.0] and xy(by["cp_b"]) == [7.0, 1.0]
    # Nothing else: the hall's, another floor's, a thing in no room, the robovac's point (its own map placed it).
    assert xy(mdl.scanner_positions_m()["CC:DD"]) == before["hall"] and xy(mdl.scanner_positions_m()["UP:01"]) == before["up"]
    assert xy(mdl.light_positions_m()["light.porch"]) == before["porch"] and xy(mdl.light_positions_m()["light.hall"]) == [8.0, 2.0]
    assert xy(by["cp_r"]) == before["pts"]["cp_r"] and xy(by["cp_c"]) == before["pts"]["cp_c"]
    assert all(_within(xy(v), _NEW["points_m"]) for v in (mdl.scanner_positions_m()["AA:BB"], mdl.light_positions_m()["light.kitchen"], by["cp_a"], by["cp_b"]))
    # Its frame kept, with where it now stands.
    assert mdl.data[C.FRAMES_KEY]["receivers"]["AA:BB"] == {"room": "Kitchen", "map_id": None, "at": [[3.0, 1.0]]}
    assert mdl.data[C.FRAMES_KEY]["points"]["cp_r"]["map_id"] == ""


def test_points_moved_with_a_room_go_the_stores_one_way_and_undo_puts_them_back(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha.calibration_store import BACKUP_SLOT
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    pts0 = {p["id"]: [p["x_m"], p["y_m"]] for p in cal.data["points"]}
    out = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Kitchen": _NEW})
    ch = cal.changes()
    assert len(ch) == 1 and ch[0]["by"] == "rooms_adjust" and sorted(ch[0]["moved"]) == ["cp_a", "cp_b"] and not ch[0]["done"]
    assert out["ok"] is True and out["points_change"] == ch[0]["id"], "the panel offers this change's Undo under Save"
    kept = next(c for c in cal.data["undo"] if c["id"] == ch[0]["id"])
    bk = {b["id"]: b for b in _backups(tmp_path)}
    assert kept["backup_id"] in bk and bk[kept["backup_id"]].get("slot") == BACKUP_SLOT, "calibration's own backup, taken first"
    assert _run(cal.async_undo_change(ch[0]["id"])) == {"restored": 0, "moved": 2}
    assert {p["id"]: [p["x_m"], p["y_m"]] for p in cal.data["points"]} == pts0


def test_no_calibration_backup_nothing_is_saved(monkeypatch, tmp_path, disk):  # noqa: F811
    import json

    from custom_components.padspan_ha.calibration_store import PointsChangeRefused
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)

    async def refused(note):
        raise PointsChangeRefused("backup_failed")

    monkeypatch.setattr(cal, "async_backup_first", refused)
    before = json.dumps([mdl.room_geometry_m(), mdl.scanner_positions_m(), mdl.light_positions_m(), cal.data], sort_keys=True, default=str)
    out = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Kitchen": _NEW})
    assert out["ok"] is False and out["code"] == "backup_failed"
    assert json.dumps([mdl.room_geometry_m(), mdl.scanner_positions_m(), mdl.light_positions_m(), cal.data], sort_keys=True, default=str) == before


def test_what_the_owner_placed_by_hand_in_the_same_press_is_his(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    seen = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Kitchen": _NEW}, keep={"receivers": ["AA:BB"]}, dry_run=True)
    assert seen["moves"]["receivers"] == 0 and seen["moves"]["devices"] == 1
    assert _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Bogus": {"type": "poly", "points_m": [[0, 0], [1, 0]]}})["code"] == "invalid"


@pytest.mark.parametrize("seed", range(8), ids=[f"house{i}" for i in range(8)])
def test_on_a_house_things_in_the_adjusted_room_follow_it_and_nothing_outside_it_moves(monkeypatch, tmp_path, disk, seed):  # noqa: F811
    """Random receivers in the kitchen, in the hall, in no room and on another floor; the kitchen shifted and resized at
    random: each kitchen one by the rule and inside the kitchen after, none of the others in the moves."""
    from tests.test_plan_carry import _house as carry_house
    rnd = random.Random(500 + seed)
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    K = _rect(1, 1, 5, 4)
    inside = {f"K{i}": [round(rnd.uniform(1.05, 4.95), 3), round(rnd.uniform(1.05, 3.95), 3)] for i in range(12)}
    others = {f"H{i}": [round(rnd.uniform(6.05, 8.95), 3), round(rnd.uniform(1.05, 6.95), 3)] for i in range(6)}
    others |= {f"F{i}": [round(rnd.uniform(-3, 0.3), 3), round(rnd.uniform(-3, 0.3), 3)] for i in range(4)}
    for k, (x, y) in {**inside, **others}.items():
        _run(mdl.async_set_scanner_position_m(k, x, y, 2.4, "main"))
    for i in range(4):
        _run(mdl.async_set_scanner_position_m(f"U{i}", rnd.uniform(1.05, 4.95), rnd.uniform(1.05, 3.95), 2.4, "basement"))
    nx0, ny0 = 1 + rnd.uniform(-1.5, 1.5), 1 + rnd.uniform(-1.5, 1.5)
    nx1, ny1 = nx0 + 4 * rnd.uniform(0.3, 1.8), ny0 + 3 * rnd.uniform(0.3, 1.8)
    plan = C.rooms_change(h, "main", {"Kitchen": {"type": "poly", "points_m": _rect(nx0, ny0, nx1, ny1)}})
    got = plan["receivers"]
    assert not set(got) & (set(others) | {f"U{i}" for i in range(4)} | {"CC:DD"}), got
    for k, p in inside.items():
        q = got.get(k, p)
        want = [_rule(p[0], 1, 5, nx0, nx1), _rule(p[1], 1, 4, ny0, ny1)]
        assert q == pytest.approx(want, abs=0.0011) and _within(q, _rect(nx0, ny0, nx1, ny1)), (k, p, q, want)
    assert C._within(2.0, 2.0, K)  # noqa: SLF001


# ── The week review's carry-along findings (2026-12-22, section 7) ────────────────────────────────────────────────

def test_review_b1_an_open_offer_after_a_correction_moves_no_point_a_second_time(monkeypatch, tmp_path, disk):  # noqa: F811
    """A plan moved and carry-along not answered; then a room scan corrects the plan, moving its calibration points. The
    offer stays open, and before it offered those points again (0.62 m and 0.37 m) to spots that were neither where they
    were nor where they are. Each thing is checked against where it stood when the note was made, points too."""
    from tests.test_plan_carry import _move
    from tests.test_scan_correct import _apply, _preview
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _move(mdl, ms, cal, origin_x_m=0.5)
    assert C.carry_plan(h, "n1")["points"], "the note's offer, before the correction: the points are in it"
    pv = _preview(h, conn, map_id="n1", room="Kitchen")
    out = _apply(h, conn, outline=(pv.get("outline") or {}).get("chosen") or "drawn", accept_warning=True)
    assert out["ok"] is True and out["moved"]["points"] == 2, out
    assert (mdl.data.get(C.MOVED_KEY) or {}).get("n1"), "the note is kept by the correction"
    plan = C.carry_plan(h, "n1")
    assert plan is None or plan["points"] == {}, plan and plan["points"]


def test_review_b2_the_hall_receiver_stays_in_the_hall(monkeypatch, tmp_path, disk):  # noqa: F811
    """On a floor with one plan, a receiver in a room drawn elsewhere (the robovac's import, Layout) went from x 8.0 to
    10.6 when the plan was widened by a fifth: out of its room, while the room and its light stayed."""
    from tests.test_plan_carry import _POSE, _move
    from tests.test_plan_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    ms.get_map("g1")["floor_id"] = "basement"
    mdl.data["map_transforms"]["g1"] = {**mdl.data["map_transforms"]["g1"], "floor_id": "basement"}
    _run(mdl.async_rederive_map_fracs("n1", ms.get_map("n1")))
    _move(mdl, ms, cal, **_POSE)
    assert "CC:DD" not in C.carry_plan(h, "n1")["receivers"]
    assert _call(C.ws_plan_carry_apply, h, conn, map_id="n1", kinds=list(C.KINDS))["ok"] is True
    v = mdl.scanner_positions_m()["CC:DD"]
    assert (v["x_m"], v["y_m"]) == (8.0, 6.0) and _within([v["x_m"], v["y_m"]], [list(p[:2]) for p in mdl.room_geometry_m()["Hall"]["points_m"]])


def test_the_room_editors_save_says_what_moves_then_saves_through_the_one_rule():
    """Mapping → Layout's Save corrections asks the server what would move (the same rooms_change as the save), says how
    many and how many are calibration points before the press, and saves the rooms and what stands in them in one call;
    what was dragged by hand in the same draft is kept."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "maps.js").read_text(encoding="utf-8")
    save = src[src.index('const saveBtn = el("button", {'):]
    save = save[:save.index('t("💾 Save corrections")')]
    first, second = save.index('"padspan_ha/rooms_adjust", { floor_id: floorId, rooms, keep, dry_run: true }'), save.index('"padspan_ha/rooms_adjust", { floor_id: floorId, rooms, keep })')
    asked = save.index("confirm(")
    assert save.index("if (!seen || seen.ok === false)") < asked, "no answer to the question, no save (review of 0.38.382, C1)"
    refused = save[save.index("if (!seen || seen.ok === false)"):asked]
    assert "return; }" in refused and "rooms_adjust" not in refused
    assert first < asked < second and "seen.moves.points" in save and "calibration point" in save[asked:second]
    assert "keep = { receivers: movedScanners, beacons: movedBeacons, walls:" in save
    assert '"padspan_ha/fabric_correct_room"' not in save, "the rooms are saved with what stands in them, not apart"
    assert "mapState._roomsPointsUndo = { id: res.points_change" in save
    undo = src[src.index("const pu = mapState._roomsPointsUndo;"):]
    assert '"padspan_ha/calibration_change_undo", { change_id: pu.id }' in undo[:undo.index("Put the {n} calibration points back")]


@pytest.mark.parametrize("start", range(4), ids=[f"corner{i}" for i in range(4)])
def test_an_outline_from_elsewhere_pairs_its_walls_whatever_corner_it_starts_at(start):
    """A scan's outline may list its corners from another corner, or the other way round: the walls are still paired
    with the room's own (no quarter turn of everything in it)."""
    A, B = _rect(1, 1, 5, 4), _rect(1.3, 1.3, 4.7, 3.7)
    for nb in (B[start:] + B[:start], (B[start:] + B[:start])[::-1]):
        assert C.place_in_room(A, nb, [[2, 2], [4.5, 3.8]], same_corners=False) == [[2.3, 2.3], [4.2, 3.5]], nb


# ── Review of 0.38.382, B2: the room a thing is in is decided at each change, from where it stands ───────────────

@pytest.mark.parametrize("case", ("drawn_round", "closet_inside", "drawn_round_then_moved"), ids=["drawn_round", "closet_inside", "moved"])
def test_review_382_b2_a_room_drawn_round_a_thing_later_takes_it_in(monkeypatch, tmp_path, disk, case):  # noqa: F811
    """A Save writes every thing's record. A thing that was in no room then (or in the bedroom, before a closet was drawn
    inside it) belongs to the room drawn round it afterwards, so that room's change takes it along, and it is never left
    outside a room it stood in."""
    from tests.test_plan_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    fab = h.data[DOMAIN][C.DATA_FABRIC]
    _run(fab.async_remove_room("Hall"))
    at = (4.6, 3.6) if case == "closet_inside" else (7.0, 2.0)
    _run(mdl.async_set_scanner_position_m("RX", *at, 2.4, "main"))
    assert _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Kitchen": {"type": "poly", "points_m": _rect(1, 1, 5.2, 4)}})["ok"] is True
    rec = mdl.data[C.FRAMES_KEY]["receivers"]["RX"]
    xy = lambda: [mdl.scanner_positions_m()["RX"]["x_m"], mdl.scanner_positions_m()["RX"]["y_m"]]  # noqa: E731
    if case == "closet_inside":
        assert rec["room"] == "Kitchen"
        _run(fab.async_correct_room("main", "Closet", {"type": "poly", "points_m": _rect(4, 3, 5, 4)}))
        new = _rect(4, 3, 4.5, 4)
        out = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Closet": {"type": "poly", "points_m": new}})
        assert out["ok"] is True and out["moved"]["receivers"] == 1 and xy() == [4.3, 3.6], xy()
    else:
        assert rec["room"] is None
        _run(fab.async_correct_room("main", "Hall", {"type": "poly", "points_m": _rect(6, 1, 9, 7)}))
        if case == "drawn_round_then_moved":
            _run(mdl.async_set_scanner_position_m("RX", 8.5, 2.0, 2.4, "main"))
        new = _rect(6, 1, 6.8, 7)
        out = _call(C.ws_rooms_adjust, h, conn, floor_id="main", rooms={"Hall": {"type": "poly", "points_m": new}})
        # x 7.0: 1 m from the west wall, 2 m from the east; a 0.8 m room is too narrow for 1 m, so a third of the way
        # across. 8.5: 0.5 m from the east wall, and 0.5 m is more than half the room: five sixths of the way across.
        want = [6.267, 2.0] if case == "drawn_round" else [6.667, 2.0]
        assert out["ok"] is True and out["moved"]["receivers"] >= 1 and xy() == want, xy()
    assert _within(xy(), new)
    assert mdl.data[C.FRAMES_KEY]["receivers"]["RX"]["room"] == ("Closet" if case == "closet_inside" else "Hall")


# ── Review of 0.38.382, B1: a plan's own move keeps the picture; the wall rule is for walls changed against it ──────

def test_review_382_b1_a_plan_widened_by_27_percent_keeps_everything_on_its_spot_on_the_picture(monkeypatch, tmp_path, disk):  # noqa: F811
    """The owner's basement (2026-11): a plan widened by 27 %. A 10 x 6 m room traced on it; a receiver and a calibration
    point 4.5 m from its west wall. The wall rule would keep 4.5 m (1.21 m off the spot on the picture, the very error
    carry-along was built to put right); the picture says 5.715 m."""
    from tests.test_plan_carry import _house as carry_house
    from tests.test_plan_carry import _move
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    fab = h.data[DOMAIN][C.DATA_FABRIC]
    for r in ("Kitchen", "Hall"):
        _run(fab.async_remove_room(r))
    _run(fab.async_correct_room("main", "Basement", {"type": "poly", "points_m": _rect(0, 0, 10, 6)}))
    ms.get_map("n1")["room_bounds"] = {"Basement": {"type": "poly", "points": [[0, 0], [1, 0], [1, 0.75], [0, 0.75]]}}
    _run(mdl.async_set_scanner_position_m("RX", 4.5, 3.0, 2.4, "main"))
    cal.data["points"] = [{"id": "cp_t", "label": "Phone", "room": "Basement", "map_id": "n1", "floor_id": "main", "x_m": 4.5, "y_m": 1.5,
                           "x_frac": 0.45, "y_frac": 0.1875, "scanner_readings": {"RX": -60}, "collected_at": "2026-01-01T00:00:00+00:00"}]
    _move(mdl, ms, cal, scale_x_m=12.7)
    plan = C.carry_plan(h, "n1")
    assert plan["rooms"]["Basement"] == [[0.0, 0.0], [12.7, 0.0], [12.7, 6.0], [0.0, 6.0]]
    assert plan["receivers"]["RX"] == [5.715, 3.0] and plan["points"]["cp_t"] == [5.715, 1.5], plan


@pytest.mark.parametrize("deg", (90, 60, 30), ids=["turn90", "turn60", "turn30"])
def test_review_382_b1_a_plan_turned_carries_everything_round_with_its_picture(monkeypatch, tmp_path, disk, deg):  # noqa: F811
    """A plan turned (a quarter turn too): a thing 0.5 m from the kitchen's west and north walls goes where the turn puts
    its spot on the picture, not to the opposite corner (3 m off in the review's run)."""
    from custom_components.padspan_ha import fabric_truth
    from custom_components.padspan_ha.model_store import ModelStore
    from tests.test_plan_carry import _house as carry_house
    from tests.test_plan_carry import _move
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    _run(mdl.async_set_scanner_position_m("RX", 1.5, 3.5, 2.4, "main"))
    cal.data["points"] = []                         # a turn that takes points off the picture is refused (#56's guard)
    was = dict(mdl.map_transform("n1"))
    _move(mdl, ms, cal, rotation_rad=math.radians(deg))
    now = mdl.map_transform("n1")
    f = ModelStore.metres_to_map_frac(SimpleNamespace(data={"map_transforms": {"w": was}}), 1.5, 3.5, "w")
    want = [round(v, 3) for v in fabric_truth.placement_metres(now, f[0], f[1])]
    plan = C.carry_plan(h, "n1")
    assert plan["receivers"]["RX"] == pytest.approx(want, abs=0.0011) and _within(plan["receivers"]["RX"], plan["rooms"]["Kitchen"]), (plan["receivers"], want)


def test_review_382_b1_a_scans_outline_moves_things_from_where_the_plans_move_left_the_room(monkeypatch, tmp_path, disk):  # noqa: F811
    """Both kinds in one change (room_change): the plan widened by a fifth (the kitchen to x 2.2 to 7 m, each thing to its
    spot on the picture), then the scan's outline pulls the east wall in to 6 m: a thing by the east wall keeps its
    distance to it, one by the west wall stays."""
    from tests.test_plan_carry import _POSE
    from tests.test_plan_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    was = dict(mdl.map_transform("n1"))
    plan = C.moves_between(h, "n1", was, {**was, **_POSE}, rooms_to={"Kitchen": _rect(2.2, 1, 6, 4)})
    assert plan["rooms"]["Kitchen"] == _rect(2.2, 1, 6, 4)
    assert plan["receivers"]["AA:BB"] == [3.4, 2.0], "1.2 m from the west wall on the picture, and still"
    assert plan["points"]["cp_b"] == [4.8, 2.0], "1.2 m from the east wall on the picture, and 1.2 m from the new one"
    assert C.room_change([[0, 0]], moved=[[1, 1]])["walls"] is None and C.room_change([[0, 0]], outline=[[1, 1]])["picture"] is False
