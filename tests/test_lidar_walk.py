"""The PadSpan iPhone app's server side (2026-12-23).

1. How a room scan's own world sits in the house (scan_history.arkit, in maps_scan_create's answer): a pose of the AR
   session that made the scan lands where the scan's own walls landed, through the chain every point of the scan takes.
2. Walk for true positions (lidar_walk.py): the phone's readings sampled live while the app streams its poses, paired by
   time, laid on the house through the scan's placement and saved as calibration points marked as a LiDAR walk, at the
   spot and on the floor, after a backup; poses off the scan's floor never saved; nothing saved by a walk that ends
   without its stop.
3. The Cleanup card lists each walk and removes it with the card's own backup and Undo; the house test treats walk
   points as the owner's.

Held on the made-up house of tests/test_plan_carry.py (Kitchen and Hall on the main floor) with scans made in code in
RoomPlan's JSON encoding. No real house data.
"""
from __future__ import annotations

import base64
import copy
import math

import pytest

from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_maps as WM
from custom_components.padspan_ha.const import DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_roomplan_import import _bytes, _room

KITCHEN = [(1.0, 1.0), (5.0, 1.0), (5.0, 4.0), (1.0, 4.0)]          # the test house's Kitchen (tests/test_plan_carry.py)


def _matmul(a: list[float], b: list[float]) -> list[float]:
    """Two simd_float4x4 as RoomPlan writes them (16 numbers, column-major): a · b."""
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


def _world(phi_deg: float, dx: float, dy: float, dz: float) -> list[float]:
    """A turn about +Y and a shift, as the AR session's world would differ from the scan's made-up one."""
    c, s = math.cos(math.radians(phi_deg)), math.sin(math.radians(phi_deg))
    return [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, dx, dy, dz, 1]


def _moved(doc: dict, T: list[float]) -> dict:
    """Every surface and object of a scan moved by T: the same room scanned from another start."""
    doc = copy.deepcopy(doc)
    for key in ("walls", "doors", "windows", "openings", "floors", "objects"):
        for el in doc.get(key) or []:
            el["transform"] = _matmul(T, el["transform"])
    return doc


def _apply(T: list[float], p: tuple[float, float, float]) -> tuple[float, float, float]:
    return tuple(T[r] * p[0] + T[4 + r] * p[1] + T[8 + r] * p[2] + T[12 + r] for r in range(3))


def _house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _house as scan_house
    return scan_house(monkeypatch, tmp_path, disk)


def _b64(doc: dict) -> str:
    for i, k in enumerate(("walls", "doors", "windows", "floors")):
        for j, e in enumerate(doc[k]):
            e["identifier"] = f"00000000-0000-0000-{i:04d}-{j:012d}"
    return base64.b64encode(_bytes(doc)).decode("ascii")


def _to_house(arkit: dict, X: float, Z: float) -> tuple[float, float]:
    a, b = arkit["to_house"]["a"], arkit["to_house"]["b"]
    return a[0][0] * X + a[0][1] * Z + b[0], a[1][0] * X + a[1][1] * Z + b[1]


# The scan's world: the 4 x 3 m room of tests/test_roomplan_import._room, its floor 1.3 m under where the session began,
# turned 30 degrees and shifted, as a phone that started elsewhere sees it.
_T = _world(30.0, 2.5, -1.3, -1.75)
_ROOM_CORNERS = [(0.0, 0.0), (4.0, 0.0), (4.0, 3.0), (0.0, 3.0)]


def _scan_doc(reference=None, top=None) -> dict:
    room = _room(0.0, 0.0, 4.0, 3.0)
    for w in room["walls"] if top else ():                 # walls `top` high, their feet where they were
        w["dimensions"][1], w["transform"][13] = top, top / 2
    doc = _moved(room, _T)                                 # its walls' feet and floor at Y 0 before the move
    if reference is not None:
        doc["referenceOriginTransform"] = reference
    return doc


def _corner_world(i: int) -> tuple[float, float, float]:
    x, z = _ROOM_CORNERS[i]
    return _apply(_T, (x, 0.0, z))


def test_the_scan_answer_lays_the_sessions_poses_where_the_scans_own_walls_landed(monkeypatch, tmp_path, disk):  # noqa: F811
    """Uploaded into the Kitchen, the scan's four corners in the AR session's world land on the Kitchen's four corners
    through the answer's to_house; its floor is where its walls stand; nothing else changes in the answer."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_scan_doc()), name="", room="Kitchen")
    assert out["ok"] is True and out["placed"]["fit"] is True, out
    ak = out["arkit"]
    assert ak["frame"] == "arkit_world" and ak["map_id"] == out["map"]["id"] and ak["floor_id"] == "main" and ak["placed"] == "upload"
    assert ak["floor_y_m"] == pytest.approx(-1.3, abs=1e-3), "the floor where the walls stand, in the session's world"
    got = [_to_house(ak, _corner_world(i)[0], _corner_world(i)[2]) for i in range(4)]
    # Each corner on its own Kitchen corner: the upload's fit lays the scan's (0, 0) on the Kitchen's (1, 1) and goes
    # round the same way, so neither a mirror nor a half turn would pass.
    for g, k in zip(got, KITCHEN):
        assert math.dist(g, k) < 0.05, (g, k, got)
    # The affine is a turn with no stretch and no mirror: a scan is in true metres, seen from above as it is.
    a = ak["to_house"]["a"]
    assert a[0][0] * a[1][1] - a[0][1] * a[1][0] == pytest.approx(1.0, abs=1e-3)
    rec = next(r for r in h.data[DOMAIN]["scan_history"].data[SH.KEY].values() if r["map_id"] == out["map"]["id"])
    assert rec["frame"]["floor_y_m"] == pytest.approx(-1.3, abs=1e-3) and "reference_origins" not in rec["frame"]


def test_the_reference_origin_is_kept_and_never_applied(monkeypatch, tmp_path, disk):  # noqa: F811
    """An iOS 17 export's referenceOriginTransform (a turn about +Y and a shift, not public API): on the record and in
    the answer as it is, and the house transform the same as without it."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    plain = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_scan_doc()), name="", room="Kitchen")
    ref = _world(-15.86, 0.027, -0.306, -0.253)
    with_ref = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_scan_doc(ref)), name="", room="Kitchen")
    (ro,) = with_ref["arkit"]["reference_origins"]
    assert ro["at_m"] == [0.027, -0.306, -0.253] and ro["turn_rad"] == pytest.approx(math.radians(15.86), abs=1e-5)
    for i in range(4):
        X, _Y, Z = _corner_world(i)
        assert _to_house(with_ref["arkit"], X, Z) == pytest.approx(_to_house(plain["arkit"], X, Z), abs=1e-3)


def test_a_plan_from_another_app_has_no_sessions_world(monkeypatch, tmp_path, disk):  # noqa: F811
    """A scan read with no heights (no floor to stand a pose on): no arkit in the answer, as before."""
    rec = {"frame": {"turn_rad": 0.0, "shift_m": [0.0, 0.0]}, "size_m": [4.0, 3.0]}
    t = {"origin_x_m": 1.0, "origin_y_m": 1.0, "rotation_rad": 0.0, "scale_x_m": 4.0, "scale_y_m": 3.0}
    assert SH.arkit(rec, t) is None
    rec["frame"]["floor_y_m"] = -1.2
    assert SH.arkit(rec, {"scale_x_m": None}) is None, "a placement that can't be read"
    got = SH.arkit(rec, t)
    assert got["to_house"] == {"a": [[1.0, 0.0], [0.0, 1.0]], "b": [1.0, 1.0]}




# ═══ 2. the walk ══════════════════════════════════════════════════════════════

from custom_components.padspan_ha import device_heights as DH  # noqa: E402
from custom_components.padspan_ha import lidar_walk as LW  # noqa: E402
from custom_components.padspan_ha.const import DATA_DEVICE_REGISTRY  # noqa: E402

HALL = [(6.0, 1.0), (9.0, 1.0), (9.0, 7.0), (6.0, 7.0)]
_ID = {"a": [[1.0, 0.0], [0.0, 1.0]], "b": [0.0, 0.0]}             # a session whose world is the house's own metres
FLOOR_Y = -1.3                                                      # the scan's floor, 1.3 m under where it began
CARRY = 1.2                                                         # the phone held 1.2 m over the floor
HAND_Y = FLOOR_Y + CARRY
RX = {"rx_a": (1.0, 1.0), "rx_b": (9.0, 7.0), "rx_c": (5.5, 4.0)}  # three receivers, each heard everywhere
FLAT = {"main": 0.0, "upper": 2.8}                                  # a floor above, 2.8 m up; none below
NO_RAISE = lambda _f, _x, _y: 0.0  # noqa: E731


def _inside(P, x, y):
    return min(p[0] for p in P) <= x <= max(p[0] for p in P) and min(p[1] for p in P) <= y <= max(p[1] for p in P)


def _room_at(x, y):
    return "Kitchen" if _inside(KITCHEN, x, y) else "Hall" if _inside(HALL, x, y) else ""


def _path(t0, legs, speed=0.5, dt=0.5, y=HAND_Y):
    """Poses (t, X, Y, Z) along straight legs [(x, z), ...] at `speed`, every dt."""
    out, t = [], t0
    for (xa, za), (xb, zb) in zip(legs, legs[1:]):
        n = max(1, round(math.dist((xa, za), (xb, zb)) / speed / dt))
        for i in range(n):
            f = i / n
            out.append((t, xa + f * (xb - xa), y, za + f * (zb - za)))
            t += dt
    out.append((t, legs[-1][0], y, legs[-1][1]))
    return out


def _where(poses, tau):
    """Where the walk put the phone at phone time tau, straight between its poses."""
    for (t0, x0, _y0, z0), (t1, x1, _y1, z1) in zip(poses, poses[1:]):
        if t0 <= tau <= t1:
            f = (tau - t0) / (t1 - t0)
            return x0 + f * (x1 - x0), z0 + f * (z1 - z0)
    return None


def _heard(poses, offset, every=0.2, rx=RX, only=None):
    """Each receiver's packets every `every` s over the walk, on Home Assistant's clock (the phone's + offset), the
    RSSI falling with distance."""
    out = {}
    t0, t1 = poses[0][0], poses[-1][0]
    for src, (rx_x, rx_y) in rx.items():
        k = 0
        while t0 + k * every <= t1:
            tau = t0 + k * every
            k += 1
            x, y = _where(poses, tau)
            if only and not only(src, tau, x, y):
                continue
            out.setdefault(src, []).append((tau + offset, round(-45.0 - 20.0 * math.log10(max(0.5, math.dist((x, y), (rx_x, rx_y)))), 1)))
    return out


def _pair(poses, timed, offset, **kw):
    """pair on the scan taken in the Kitchen (its outline the Kitchen's, or `outlines`), its walls' top storey_m; holds:
    where another floor's rooms are drawn (none)."""
    bases, raise_at, scan_raise, storey = (kw.pop("bases", FLAT), kw.pop("raise_at", NO_RAISE), kw.pop("scan_raise", 0.0),
                                           kw.pop("storey_m", None))
    top = LW.room_top(kw.pop("outlines", [KITCHEN]), bases, "main", raise_at, kw.pop("holds", lambda _f, _x, _y: False),
                      scan_raise, storey)
    return LW.pair(poses, timed, offset=offset, to_house=kw.pop("to_house", _ID), floor_y=FLOOR_Y, floor_id="main",
                   room_at=kw.pop("room_at", _room_at), surface=LW.surfaces(bases, "main", raise_at, scan_raise, storey),
                   top=top, **kw)


def test_a_walk_across_two_rooms_makes_points_where_the_phone_was_in_each():
    """Kitchen to Hall and back: points in both rooms, a metre or more apart in each, on the walked line, at the hand's
    height, every point heard by the three receivers."""
    poses = _path(1000.0, [(2.0, 2.5), (8.0, 2.5), (8.0, 5.5), (2.0, 2.5)])
    got = _pair(poses, _heard(poses, 0.0), 0.0)
    pts = got["points"]
    rooms = {p["room"] for p in pts}
    assert {"Kitchen", "Hall"} <= rooms and got["poses"] == len(poses) and got["carry_m"] == pytest.approx(CARRY)
    for r in ("Kitchen", "Hall"):
        mine = [p for p in pts if p["room"] == r]
        assert len(mine) >= 3
        assert all(_room_at(p["x_m"], p["y_m"]) == r for p in mine), "each point in the room it is filed under"
    for p in pts:
        assert p["floor_id"] == "main" and p["device_height_m"] == pytest.approx(CARRY, abs=0.01)
        assert len(p["scanner_readings"]) == 3 and all(len(r["rssi_samples"]) >= 3 for r in p["scanner_readings"])
    assert not got["skipped"]["poses_below_floor"] and not got["skipped"]["poses_above_floor"]


def test_points_are_spaced_as_the_walkers_and_a_still_phone_is_one_spot():
    """Spots seeded a WALK_APART_M apart (vacuum_import's walker); standing still at one place for a while: one point,
    every packet of it in that one."""
    from custom_components.padspan_ha.vacuum_import import WALK_APART_M
    poses = _path(0.0, [(1.5, 2.0), (4.5, 2.0)]) + [(15.0 + i * 0.5, 4.5, HAND_Y, 2.0) for i in range(1, 41)]
    got = _pair(poses, _heard(poses, 0.0), 0.0)
    xs = sorted(p["x_m"] for p in got["points"])
    assert len(xs) == pytest.approx(3.0 / WALK_APART_M + 1, abs=1)
    still = max(got["points"], key=lambda p: sum(len(r["rssi_samples"]) for r in p["scanner_readings"]))
    assert still["x_m"] == pytest.approx(4.5, abs=0.3) and still["duration_s"] > 15


def test_the_clocks_difference_is_taken_from_the_poses_arrivals():
    """Home Assistant's clock 2 s ahead of the phone's: a receiver heard only while the phone stood near x 3 is filed at
    x 3 with the offset the arrivals give, a metre off without it."""
    poses = _path(500.0, [(1.5, 2.0), (4.5, 2.0)])
    arrivals = [(t + 2.0 + 0.04 + (0.3 if i % 7 == 0 else 0.0), t) for i, (t, *_r) in enumerate(poses)]
    offset = LW.clock_offset(arrivals)
    assert offset == pytest.approx(2.04, abs=1e-6)
    mark = {"rx_mark": (3.0, 2.0)}
    timed = {**_heard(poses, 2.0), **_heard(poses, 2.0, every=0.05, rx=mark, only=lambda s, tau, x, y: abs(x - 3.0) < 0.15)}

    def where_mark(off):
        pts = [p for p in _pair(poses, timed, off)["points"] if any(r["source"] == "rx_mark" for r in p["scanner_readings"])]
        return [p["x_m"] for p in pts]
    assert all(abs(x - 3.0) < 0.6 for x in where_mark(offset))
    assert any(abs(x - 3.0) >= 0.6 for x in where_mark(0.0)), "without the clocks' difference it is filed elsewhere"


def test_the_floor_guard_saves_nothing_off_the_scans_floor_and_says_how_many():
    """Up the stairs and onto the floor above, then down below the scan's floor: by the feet (the phone less the
    walk's carry height), a pose whose feet are nearer the floor above (2.8 m) than this one counts as above, and one
    nearer a storey down (none drawn: a room's of unknown height, device_heights.CEILING_M) as below; those poses, and
    what was heard there, are never saved, and the answer counts them."""
    flat = _path(0.0, [(2.0, 2.0), (4.0, 2.0)])
    t = flat[-1][0]
    up = [(t + 0.5 * i, 4.0, HAND_Y + 0.25 * i, 2.0) for i in range(1, 17)]          # 4 m up: past the next floor at 2.8
    down = [(up[-1][0] + 0.5 * i, 4.0, HAND_Y - 1.3 - 0.1 * i, 2.0) for i in range(1, 6)]
    poses = flat + up + down
    got = _pair(poses, _heard(poses, 0.0), 0.0)
    feet = lambda p: p[2] - FLOOR_Y - CARRY  # noqa: E731
    assert got["skipped"]["poses_above_floor"] == sum(1 for p in up if feet(p) > 1.4) > 0
    assert got["skipped"]["poses_below_floor"] == sum(1 for p in down if feet(p) < -DH.CEILING_M / 2) == len(down)
    assert got["skipped"]["readings_off_floor"] > 0
    assert all(p["device_height_m"] <= CARRY + 1.4 for p in got["points"]) and got["points"]


def test_a_split_level_floor_just_above_saves_nothing_from_it_and_everything_under_it():
    """A split level set up as a floor 1.2 m above (review 2026-12-23: the phone's own height was read as the floor,
    so a walk carried at 1.3 m saved nothing at all): carried at 1.3 m on the main floor, every pose is on it; the
    feet on the split level, 1.2 m up, are off it."""
    bases = {"main": 0.0, "split": 1.2, "upper": 2.9}
    flat = _path(0.0, [(2.0, 2.0), (4.5, 2.0), (4.5, 3.5)], y=FLOOR_Y + 1.3)
    got = _pair(flat, _heard(flat, 0.0), 0.0, bases=bases)
    assert got["skipped"]["poses_above_floor"] == 0 and got["points"] and got["carry_m"] == pytest.approx(1.3)
    t = flat[-1][0]
    on_split = [(t + 0.5 * i, 4.5, FLOOR_Y + 1.2 + 1.3, 3.5 - 0.1 * i) for i in range(1, 11)]
    got = _pair(flat + on_split, _heard(flat + on_split, 0.0), 0.0, bases=bases)
    assert got["skipped"]["poses_above_floor"] == len(on_split)


def test_the_stairs_count_by_the_feet_halfway_each_way():
    """Up a 2.9 m storey and down to a basement 2.9 m under: the feet's halfway (1.45 m) decides either way, the same
    distance up as down."""
    bases = {"basement": -2.9, "main": 0.0, "upper": 2.9}
    flat = _path(0.0, [(2.0, 2.0), (4.0, 2.0)])
    t = flat[-1][0]
    steps = [1.0, 1.4, 1.5, 2.0, -1.0, -1.4, -1.5, -2.0]                   # the feet over the floor, each a pose
    stairs = [(t + 0.5 * (i + 1), 4.0, HAND_Y + f, 2.0) for i, f in enumerate(steps)]
    got = _pair(flat + stairs, {}, 0.0, bases=bases)
    assert got["skipped"]["poses_above_floor"] == 2 and got["skipped"]["poses_below_floor"] == 2


def test_the_carry_height_is_the_scans_rooms_so_a_long_while_upstairs_stays_upstairs():
    """The walk starts in its scan's room, then spends most of its time on the floor above, over that room too: the
    carry height is still the one it was carried at in the scan's room, so the time upstairs is off the floor, not the
    other way round."""
    first = _path(0.0, [(2.0, 2.0), (4.5, 2.0)])                            # the Kitchen, right after the scan
    t = first[-1][0]
    upstairs = _path(t + 0.5, [(4.5, 3.5), (2.0, 3.5), (2.0, 2.0), (4.5, 2.0), (6.5, 2.0), (8.5, 6.5)], y=HAND_Y + 2.8)
    got = _pair(first + upstairs, _heard(first + upstairs, 0.0), 0.0)
    assert len(upstairs) > 2 * len(first)
    assert got["carry_m"] == pytest.approx(CARRY) and got["skipped"]["poses_above_floor"] == len(upstairs)
    assert got["points"] and all(p["x_m"] <= 4.6 and p["y_m"] < 2.6 for p in got["points"]), "only the first stretch"


STAIRS_X = 7.5                                                      # the stairs, in the Hall: from z 2.0 up to z 6.0
STOREY = FLAT["upper"]


def _stairs(t0, feet_from, feet_to, z_from, z_to, n=15):
    """n poses on the Hall's stairs, every 0.5 s from t0, the feet going from feet_from to feet_to over the scan's
    floor, the phone carried CARRY over them."""
    return [(t0 + 0.5 * i, STAIRS_X, HAND_Y + feet_from + (feet_to - feet_from) * i / (n - 1),
             z_from + (z_to - z_from) * i / (n - 1)) for i in range(n)]


def _then(walk, more):
    """more, moved on in time to start half a pose interval after walk ends (its own spacing kept)."""
    d = walk[-1][0] + 0.5 - more[0][0]
    return walk + [(t + d, x, y, z) for t, x, y, z in more]


@pytest.mark.parametrize("begun", ["a storey up", "mid-stairs", "a storey down"])
def test_a_walk_begun_off_the_scans_floor_saves_nothing_from_there_and_keeps_the_kitchen(begun):
    """Review 2026-12-23 (B): the carry height was the walk's first poses', taken to be on the scan's floor. The app
    picks the best-placed room of its AR session for a walk, whatever its floor, and a walk can begin on the stairs:
    begun a storey up over the Kitchen, up there was taken for the scan's floor and the Kitchen walked after for a floor
    below, and its points saved on the wrong floor. The carry height comes only from poses that can be nowhere but on
    the scan's floor: in the scan's own room, as high over its floor as a hand holds a phone, under its walls' top. The
    same a storey down (review, C): a long start in the basement right under the Kitchen measures no carry either."""
    feet = lambda p: p[2] - FLOOR_Y - CARRY  # noqa: E731
    storey = -STOREY if begun == "a storey down" else STOREY
    loop = [(2.0, 2.0), (4.5, 2.0), (4.5, 3.5), (2.0, 3.5), (2.0, 2.0)]
    kitchen = _path(0.0, [(STAIRS_X, 2.0), (4.5, 2.5), (2.0, 2.5), (2.0, 3.5), (4.5, 3.5)])
    stairs = _stairs(0.0, storey, 0.0, 6.0, 2.0, 16)                       # no pose with its feet at the halfway
    # 40 s and more a storey up over the Kitchen (or down, under it), over to the stairs' end, along them, round the
    # Kitchen.
    there = _path(0.0, loop + loop[1:] + [(STAIRS_X, 6.0)], y=HAND_Y + storey)
    # Begun halfway up the stairs: up them, a while up there over the Hall and the Kitchen, down, round the Kitchen.
    up_there = _path(0.0, [(STAIRS_X, 6.0), (6.5, 3.0)] + loop + [(STAIRS_X, 6.0)], y=HAND_Y + STOREY)
    first = _then(_stairs(0.0, 1.6, STOREY, 4.0, 6.0, 7), up_there) if begun == "mid-stairs" else there
    walk = _then(_then(first, stairs), kitchen)
    assert len(first) * 0.5 >= 20.0
    got = _pair(walk, _heard(walk, 0.0), 0.0, bases={**FLAT, "basement": -STOREY})
    off, other = ("poses_below_floor", "poses_above_floor") if storey < 0 else ("poses_above_floor", "poses_below_floor")
    assert got["carry_m"] == pytest.approx(CARRY), got["carry_m"]
    assert got["skipped"][off] == sum(1 for p in walk if abs(feet(p)) > STOREY / 2) >= len(first) - 3
    assert got["skipped"][other] == 0 and got["skipped"]["readings_off_floor"] > 0
    mine = [p for p in got["points"] if p["room"] == "Kitchen"]
    assert len(mine) >= 4 and all(p["device_height_m"] == pytest.approx(CARRY, abs=0.02) for p in mine), mine
    assert all(abs(p["device_height_m"] - CARRY) < STOREY / 2 for p in got["points"]), "nothing heard there saved"


def test_a_walk_never_in_the_scans_room_has_no_carry_and_keeps_what_every_carry_puts_on_its_floor():
    """No pose in the scan's own room as a hand holds a phone there: the carry height is not known (carry_m None) and
    none is put in for it (review 2026-12-23: the house's is a pocketed phone's). A pose is kept only where it is on the
    scan's floor carried at both ends of HELD_M: a walk wholly a storey up saves nothing, one wholly in the Hall saves its
    points at the height they were held. The walls' top bounds the room: a phone over it measures no carry."""
    up = _path(0.0, [(2.0, 2.0), (4.5, 2.0), (4.5, 3.5)], y=HAND_Y + STOREY)
    got = _pair(up, _heard(up, 0.0), 0.0)
    assert got["carry_m"] is None and got["skipped"]["poses_above_floor"] == len(up) and got["points"] == []
    hall = _path(0.0, [(6.5, 2.0), (8.5, 2.0), (8.5, 6.0)])
    got = _pair(hall, _heard(hall, 0.0), 0.0)
    assert got["carry_m"] is None and not got["skipped"]["poses_floor_unknown"] and got["points"]
    assert all(p["device_height_m"] == pytest.approx(CARRY, abs=0.02) for p in got["points"])
    low = _path(0.0, [(2.0, 2.0), (4.5, 2.0)], y=FLOOR_Y + 1.9)                # a ceiling at 1.8 m: over the walls
    assert _pair(low, {}, 0.0, storey_m=1.8)["carry_m"] is None
    assert _pair(low, {}, 0.0, storey_m=2.5)["carry_m"] == pytest.approx(1.9)


@pytest.mark.parametrize("down, held", [(1.2, 1.8), (1.2, 1.6), (0.76, 1.45), (0.76, 1.8), (-1.2, 1.2)])
def test_a_walk_wholly_on_a_floor_just_below_or_above_saves_nothing_on_the_scans_floor(down, held):
    """Review 2026-12-23 (B): with no pose in the scan's room the carry height was the house's, a pocketed phone's
    1.0 m, where a walk holds the phone up (1.4 to 2 m), so a split level drawn as a floor 0.76 or 1.2 m under the
    scan's (as the manual tells owners to draw one) was taken for the scan's floor, and a walk wholly in its Den saved
    its points there. Unmeasured, a pose that any height a hand holds a phone at puts on another floor is not saved:
    nothing of the Den, nor of one 1.2 m up carried low (the span's low end tells that one). Through the Kitchen first,
    the carry is measured, and the Den is off the floor; the Hall walked on the scan's floor at 1.8 m over a floor
    below still saves, measured or not."""
    off = "poses_below_floor" if down > 0 else "poses_above_floor"
    bases = {"main": 0.0, "split": -down, "upper": 2.8}
    den = _path(0.0, [(6.5, 2.0), (8.5, 2.0), (8.5, 6.0), (6.5, 6.0)], y=FLOOR_Y - down + held)
    got = _pair(den, _heard(den, 0.0), 0.0, bases=bases)
    sk = got["skipped"]
    assert got["carry_m"] is None and got["points"] == [] and sk["readings_off_floor"] > 0, got
    assert sk["poses_floor_unknown"] + sk[off] == len(den) and sk["poses_floor_unknown"] > 0, sk
    walk = _then(_path(0.0, [(2.0, 2.0), (4.5, 2.0), (4.5, 3.5), (2.0, 3.5)], y=FLOOR_Y + held), den)
    got = _pair(walk, _heard(walk, 0.0), 0.0, bases=bases)
    assert got["carry_m"] == pytest.approx(held) and got["skipped"][off] == len(den), got["skipped"]
    assert got["points"] and not [p for p in got["points"] if _inside(HALL, p["x_m"], p["y_m"])], got["points"]
    if down > 0:
        hall = _path(0.0, [(6.5, 2.0), (8.5, 2.0), (8.5, 6.0)], y=FLOOR_Y + 1.8)
        got = _pair(hall, _heard(hall, 0.0), 0.0, bases=bases)
        assert got["carry_m"] is None and got["points"] and not got["skipped"]["poses_floor_unknown"], got["skipped"]


def test_the_carry_height_is_over_the_floor_under_the_phone_where_the_scan_spans_a_sunk_room():
    """Review 2026-12-23 (C): a scan's outline can span rooms of different raises (a record keeps up to 12, its raise
    the first one's). Carried 1.7 m over each floor, most of the time in the Hall sunk 0.7 m: the carry is 1.7 m over
    the floor under the phone, not 1.0 m over the Kitchen's, which would take a Den 1.2 m down for the scan's floor."""
    raise_at = lambda f, x, y: -0.7 if f == "main" and _inside(HALL, x, y) else 0.0  # noqa: E731
    bases = {"main": 0.0, "lower": -1.2, "upper": 2.8}
    kitchen = _path(0.0, [(2.0, 2.5), (4.5, 2.5)], y=FLOOR_Y + 1.7)
    hall = _path(0.0, [(6.5, 2.0), (8.5, 2.0), (8.5, 6.5), (6.5, 6.5), (6.5, 2.0)], y=FLOOR_Y - 0.7 + 1.7)
    den = _path(0.0, [(10.0, 2.0), (12.0, 2.0), (12.0, 4.0)], y=FLOOR_Y - 1.2 + 1.7)
    walk = _then(_then(kitchen, hall), den)
    assert len(hall) > 2 * len(kitchen)
    got = _pair(walk, _heard(walk, 0.0), 0.0, bases=bases, raise_at=raise_at, outlines=[KITCHEN, HALL])
    assert got["carry_m"] == pytest.approx(1.7), got["carry_m"]
    assert got["skipped"]["poses_below_floor"] == len(den) and not got["skipped"]["poses_above_floor"], got["skipped"]
    assert {p["room"] for p in got["points"]} == {"Kitchen", "Hall"}
    assert all(p["device_height_m"] == pytest.approx(1.7, abs=0.02) for p in got["points"] if p["room"] == "Hall")


@pytest.mark.parametrize("upper", [True, False], ids=["the floor above drawn", "no floor above drawn"])
def test_a_tall_scan_with_no_room_drawn_upstairs_takes_no_carry_from_up_there(upper):
    """Review 2026-12-23 (C): the scan's walls 5 m high (a double-height part), the floor above drawn with no room over
    the Kitchen, or not drawn at all; the walk begins with a long while upstairs over the Kitchen's outline, under the
    walls' top. A phone 4 m over the Kitchen's floor is in no hand on it (HELD_M), so the carry height is the
    Kitchen's, and the time upstairs is off the floor."""
    loop = [(2.0, 2.0), (4.5, 2.0), (4.5, 3.5), (2.0, 3.5), (2.0, 2.0)]
    upstairs = _path(0.0, loop + loop[1:] + [(STAIRS_X, 6.0)], y=HAND_Y + STOREY)
    kitchen = _path(0.0, [(STAIRS_X, 2.0), (4.5, 2.5), (2.0, 2.5), (2.0, 3.5), (4.5, 3.5)])
    walk = _then(_then(upstairs, _stairs(0.0, STOREY, 0.0, 6.0, 2.0, 16)), kitchen)
    assert len(upstairs) > len(kitchen)
    got = _pair(walk, _heard(walk, 0.0), 0.0, bases=FLAT if upper else {"main": 0.0}, storey_m=5.0)
    assert got["carry_m"] == pytest.approx(CARRY) and got["skipped"]["poses_above_floor"] >= len(upstairs), got
    mine = [p for p in got["points"] if p["room"] == "Kitchen"]
    assert len(mine) >= 4 and all(p["device_height_m"] == pytest.approx(CARRY, abs=0.02) for p in mine), mine


def test_a_phone_held_down_a_long_while_in_the_scans_room_measures_no_carry():
    """The phone held down at the side a long while in the Kitchen (0.7 m: under any hand that holds a phone up to
    look through it, HELD_M), then the Kitchen walked at the hand's height, a split level 0.9 m up next door: the carry
    height is the hand's, so the Kitchen walked is on its floor, not taken for the split level."""
    bases = {"main": 0.0, "split": 0.9, "upper": 2.9}
    hanging = [(0.5 * i, 3.0, FLOOR_Y + 0.7, 2.5) for i in range(120)]
    kitchen = _path(0.0, [(2.0, 2.0), (4.5, 2.0), (4.5, 3.5), (2.0, 3.5)])
    walk = _then(hanging, kitchen)
    assert len(hanging) > len(kitchen)
    got = _pair(walk, _heard(walk, 0.0), 0.0, bases=bases)
    assert got["carry_m"] == pytest.approx(CARRY) and not got["skipped"]["poses_above_floor"], got["skipped"]
    assert any(p["device_height_m"] == pytest.approx(CARRY, abs=0.02) for p in got["points"]), got["points"]


def test_a_loft_drawn_over_the_scans_tall_room_is_off_its_floor_however_long_the_walk_is_up_there():
    """A mezzanine drawn as a floor 2.75 m up inside a tall hall's scan (its walls 8.25 m, as a gym's; the loft's room
    drawn over the Kitchen's west part): a phone up there is in the scan's outline and under its walls' top, but over
    a floor drawn over the place (Heights.holds), so the carry height never comes from it, and a walk begun up there
    for longer than it then walks the floor saves nothing from up there."""
    loft = [(1.0, 1.0), (3.0, 1.0), (3.0, 4.0), (1.0, 4.0)]
    heights = DH.Heights({"Loft": {"type": "poly", "floor_id": "mezz", "points_m": loft}}, {})
    assert heights.holds("mezz", 2.0, 2.0) and not heights.holds("mezz", 4.0, 2.0) and not heights.holds("main", 2.0, 2.0)
    bases = {"main": 0.0, "mezz": 2.75}
    up = _path(0.0, [(1.5, 1.5), (2.5, 1.5), (2.5, 3.5), (1.5, 3.5), (1.5, 1.5), (2.5, 1.5), (2.5, 3.5)], y=HAND_Y + 2.75)
    below = _path(0.0, [(3.5, 2.0), (4.5, 2.0), (4.5, 3.5), (3.5, 3.5), (2.0, 2.5)])    # the hall, partly under the loft
    walk = _then(up, below)
    assert len(up) > len(below)
    got = _pair(walk, _heard(walk, 0.0), 0.0, bases=bases, storey_m=8.25, holds=heights.holds)
    assert got["carry_m"] == pytest.approx(CARRY) and got["skipped"]["poses_above_floor"] == len(up), got["skipped"]
    assert got["points"] and all(p["device_height_m"] < CARRY + 2.75 / 2 for p in got["points"]), got["points"]


def test_a_raised_or_sunk_room_keeps_the_phones_height_over_its_own_floor():
    """A den sunk 0.6 m (room_meta floor_raise_m, a step-down room) and one sunk 1.3 m, the phone carried 1.2 m over
    each den's own floor: every point there says 1.2 m (Heights.device_z adds the den's raise), and none is dropped as
    below the floor; a scan taken in a room raised 0.5 m gives its unraised neighbour 0.5 m more."""
    for sunk in (-0.6, -1.3):
        raise_at = lambda _f, x, y, s=sunk: s if _inside(HALL, x, y) else 0.0  # noqa: E731
        kitchen = _path(0.0, [(2.0, 2.5), (4.5, 2.5)])
        t = kitchen[-1][0]
        den = _path(t + 0.5, [(6.5, 2.5), (8.5, 2.5), (8.5, 5.5)], y=HAND_Y + sunk)
        got = _pair(kitchen + den, _heard(kitchen + den, 0.0), 0.0, raise_at=raise_at)
        assert not got["skipped"]["poses_below_floor"], (sunk, got["skipped"])
        hall = [p for p in got["points"] if p["room"] == "Hall"]
        assert hall and all(p["device_height_m"] == pytest.approx(CARRY, abs=0.02) for p in hall), (sunk, hall)
        heights = DH.Heights({"Hall": {"type": "poly", "floor_id": "main", "points_m": HALL}}, {"Hall": {"floor_raise_m": sunk}})
        assert heights.device_z(0.0, "main", 7.0, 3.0, own=hall[0]["device_height_m"]) == pytest.approx(CARRY + sunk, abs=0.02)
    raised = lambda _f, x, y: 0.5 if _inside(KITCHEN, x, y) else 0.0  # noqa: E731
    walk = _path(0.0, [(2.0, 2.5), (4.5, 2.5)]) + _path(10.0, [(6.5, 2.5), (8.5, 2.5)])
    got = _pair(walk, _heard(walk, 0.0), 0.0, raise_at=raised, scan_raise=0.5)
    by = {r: {p["device_height_m"] for p in got["points"] if p["room"] == r} for r in ("Kitchen", "Hall")}
    assert by["Kitchen"] == {CARRY} and by["Hall"] == {CARRY + 0.5}, by


def test_the_floor_band_is_halfway_to_the_next_floors_and_a_storey_without_one():
    bases = {"basement": 0.0, "main": 2.9, "garden": 2.9, "upper": 5.8}
    assert LW.floor_band(bases, "main") == [-1.45, 1.45], "the floors above and below, not the garden on the same storey"
    assert LW.floor_band(bases, "upper", storey_m=3.2) == [-1.45, 1.6], "no floor above: a storey of the scan's walls"
    assert LW.floor_band({}, "main") == [-DH.CEILING_M / 2, DH.CEILING_M / 2]


def test_a_reading_in_a_room_no_pose_stood_in_starts_its_own_spot():
    """A reading placed between two poses in a sliver of a room walked only far away (review 2026-12-23: it joined
    that room's spot 9 m off) starts a spot of its own there; the far spot keeps only what was heard near it."""
    room_at = lambda x, y: "C" if x < 2.0 or 9.8 <= x < 9.9 else "A" if x < 9.8 else "B"  # noqa: E731
    poses = _path(0.0, [(0.5, 2.0), (10.2, 2.0)])
    got = _pair(poses, _heard(poses, 0.0, every=0.05), 0.0, room_at=room_at)
    near = [p for p in got["points"] if p["room"] == "C" and p["x_m"] < 2.5]
    assert near and all(p["x_m"] < 2.0 and p["duration_s"] < 4.0 for p in near), near


def test_a_gap_in_the_poses_places_nothing_heard_in_it():
    """A pose missing (the app's tracking lost for 3 s): what was heard then has no place and is not saved."""
    a = _path(0.0, [(2.0, 2.0), (3.0, 2.0)])
    b = [(p[0] + 3.0, p[1] + 1.5, p[2], p[3]) for p in _path(a[-1][0], [(3.0, 2.0), (4.0, 2.0)])]
    poses = a + b[1:]
    timed = {s: [(t, r) for t in [poses[0][0] + 0.2 * k for k in range(int((poses[-1][0] - poses[0][0]) / 0.2))]
                 for r in [-60.0]] for s in RX}
    got = _pair(poses, timed, 0.0)
    gap = (a[-1][0], b[1][0])
    assert got["skipped"]["readings_without_pose"] >= 3 * int((gap[1] - gap[0]) / 0.2) - 6


def test_a_spot_heard_by_one_receiver_is_not_saved():
    poses = _path(0.0, [(2.0, 2.0), (4.0, 2.0)])
    got = _pair(poses, _heard(poses, 0.0, rx={"rx_a": RX["rx_a"]}), 0.0)
    assert got["points"] == [] and got["skipped"]["spots_too_few_readings"] > 0


def test_the_sampler_takes_its_last_second_in_at_a_pause_and_a_stop_and_starts_again_after_a_pause():
    """DeviceSampler: what its samplers hold is taken in before they go (a stop's last second was lost, review
    2026-12-23); paused, it keeps what it took and starts again at its next tick; stopped, never."""
    import time as _t
    from types import SimpleNamespace as NS
    from custom_components.padspan_ha.vacuum_sampler import DeviceSampler
    ds = DeviceSampler(NS(), lambda: ["5a:00:00:00:00:01"])
    ds.tick()
    assert ds.addresses == 1 and not ds.paused
    ds._by["5A:00:00:00:00:01"].timed["rx_a"] = [(_t.monotonic(), -61.0)]
    ds.pause()
    assert ds.paused and ds._by == {} and [r for _t0, r in ds.timed["rx_a"]] == [-61.0]
    ds.tick()
    assert not ds.paused and list(ds._by) == ["5A:00:00:00:00:01"] and ds.addresses == 1
    ds._by["5A:00:00:00:00:01"].timed["rx_a"] = [(_t.monotonic(), -62.0)]
    ds.stop()
    assert ds.stopped and [r for _t0, r in ds.timed["rx_a"]] == [-61.0, -62.0]
    ds.tick()
    assert ds._by == {}, "stopped for good"


# ── the commands, on the made-up house ─────────────────────────────────────────

from types import SimpleNamespace  # noqa: E402

from custom_components.padspan_ha.calibration_store import PointsChangeRefused  # noqa: E402
from tests.test_plan_build import _run  # noqa: E402
from tests.test_plan_build_write import _backups  # noqa: E402

KEY = "irk:made-up-phone"           # PadSpan's own object key for the phone (never sent by the app)
ADDRESS = "5A:00:00:00:00:01"       # the address it is heard on now
PHONE = "ps_0a1b2c3d4e5f"           # its padspan_id, as the live snapshot gives it: what the app sends


def _walk_house(monkeypatch, tmp_path, disk, reruns=None, doc=None):  # noqa: F811
    """The scan house with the scan (doc, else _scan_doc's) uploaded into the Kitchen, a coordinator that hears the
    phone on one address, a device registry that knows it as PHONE, and no background loop (each test steps the walk
    itself)."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    up = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(doc or _scan_doc()), name="", room="Kitchen")
    assert up["ok"] and up["arkit"]["placed"] == "upload"
    seq = reruns if reruns is not None else []
    h.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(
        data={KEY: {"key": KEY, "address": ADDRESS, "all_addresses": [ADDRESS]}},
        _heldout={"knn": {"rooms_right_pc": 60}}, heldout_rerun=lambda: seq.append(1) or len(seq))
    h.data[DOMAIN][DATA_DEVICE_REGISTRY] = SimpleNamespace(
        resolve=lambda k: PHONE if str(k).upper() in (KEY.upper(), ADDRESS) else None)
    h.async_create_background_task = lambda coro, name=None: coro.close()
    return h, conn, mdl, ms, cal, up


def _kitchen_walk(t_end, up, spots=((1.8, 1.8), (4.2, 1.8), (4.2, 3.2), (1.8, 3.2), (1.8, 1.8)), lift=0.0):
    """A walk round the Kitchen (by its house spots) in the scan's own world (through the upload's to_house, back to
    world), carried CARRY over the floor and `lift` more, its last pose at t_end: streamed as it is walked, the last
    pose arrives at once."""
    a, b = up["arkit"]["to_house"]["a"], up["arkit"]["to_house"]["b"]
    det = a[0][0] * a[1][1] - a[0][1] * a[1][0]

    def world(x, y):
        dx, dy = x - b[0], y - b[1]
        return (a[1][1] * dx - a[0][1] * dy) / det, (-a[1][0] * dx + a[0][0] * dy) / det
    legs = [world(*p) for p in spots]
    poses = _path(0.0, legs, y=up["arkit"]["floor_y_m"] + CARRY + lift)
    return [(t_end - poses[-1][0] + t, x, y, z) for t, x, y, z in poses]


def _start(h, conn, up, device=PHONE):
    out = _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=device)
    assert out["ok"] is True, out
    return out


def _stream(h, conn, walk_id, poses):
    for t, x, y, z in poses:
        assert _call(LW.ws_walk_pose, h, conn, walk_id=walk_id, t=t, x=x, y=y, z=z, yaw=0.3)["ok"] is True


def _hear(h, walk_id, poses):
    """What the receivers heard during the walk, as its sampler took it: between its first pose and its last, on Home
    Assistant's clock as the walk's own poses' arrivals tell it (review 2026-12-23: streaming the poses takes a while
    on a busy machine, and taken as no difference, the first readings fell before the first pose)."""
    w = h.data[DOMAIN][LW.DATA_WALKS][walk_id]
    t0, t1 = poses[0][0], poses[-1][0]
    w.sampler.timed.update(_heard(poses, LW.clock_offset(w.arrivals), only=lambda _s, tau, _x, _y: t0 < tau < t1))


def _walked(h, conn, up, t_end=None):
    """A walk started, streamed and heard round the Kitchen: (start answer, poses)."""
    import time as _t
    start = _start(h, conn, up)
    poses = _kitchen_walk(_t.time() if t_end is None else t_end, up)
    _stream(h, conn, start["walk_id"], poses)
    _hear(h, start["walk_id"], poses)
    return start, poses


def _unplace(monkeypatch, ms, up, placed: bool) -> None:
    """The scan placed, or not, as the house says (its fit; no line-up by hand since)."""
    ms.get_map(up["map"]["id"])["scan"]["placed"] = {"fit": placed}
    monkeypatch.setattr(SH, "_placed", lambda rec, m, t: "upload" if m.get("fit") else False)


def test_a_walk_is_saved_after_a_backup_as_lidar_points_at_their_spots_and_floor(monkeypatch, tmp_path, disk):  # noqa: F811
    reruns: list = []
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk, reruns)
    before = copy.deepcopy(cal.data["points"])
    start, poses = _walked(h, conn, up)
    assert start["map_id"] == up["map"]["id"] and start["floor_id"] == "main" and start["poll_s"] == 1.0
    assert start["addresses"] == 1 and start["arkit"] == up["arkit"], "the same arkit block as the upload's"
    assert start["silent_s"] == LW.SILENT_S == 65.0 and start["hold_s"] == LW.HOLD_S and "silent_poses" not in start
    assert KEY not in str(start) and ADDRESS not in str(start), "the answer never repeats a device's key or address"
    n_backups = len(_backups(tmp_path))
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] >= 4 and out["rooms"] == ["Kitchen"], out
    # Every packet heard between the first pose and the last has its place, however long the poses took to arrive.
    assert out["skipped"] == {} and out["why"] == {}, out["skipped"]
    assert out["poses"] == len(poses) and out["receivers"] == 3
    assert out["carry_m"] == pytest.approx(CARRY) and "heldout_before" not in out
    assert len(_backups(tmp_path)) == n_backups + 1 and out["backup_id"]
    new = [p for p in cal.data["points"] if p not in before]
    assert len(new) == out["saved"] and cal.data["points"][:len(before)] == before, "no other point touched"
    for p in new:
        assert p["source"] == "lidar_walk" and p["walk_id"] == start["walk_id"] and p["label"] == "[lidar] Kitchen"
        assert p["floor_id"] == "main" and p["room"] == "Kitchen" and p["device_id"] == KEY
        assert 1.6 <= p["x_m"] <= 4.4 and 1.6 <= p["y_m"] <= 3.4 and p["device_height_m"] == pytest.approx(CARRY, abs=0.02)
        assert p["map_id"] == "n1", "kept on the floor's plan too, never on the scan"
    assert reruns == [1] and out["heldout_seq"] == 1
    again = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert again == {**out, "again": True} and len(cal.data["points"]) == len(before) + out["saved"], "never saved twice"
    late = _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=poses[-1][0] + 0.5, x=0, y=0, z=0, yaw=0)
    assert late["error"] == "saved", "a pose after the stop: the walk was saved"
    other = copy.copy(conn)
    other.user = SimpleNamespace(is_admin=True, name="Sam", id="u2")
    assert _call(LW.ws_walk_stop, h, other, walk_id=start["walk_id"])["error"] == "not_found", "another's walk: none"


def test_the_phone_goes_by_its_padspan_id_and_an_address_is_still_taken(monkeypatch, tmp_path, disk):  # noqa: F811
    """walk_start's device_id: the padspan_id the live snapshot gives the phone (the registry's, or the one its key
    gets when the registry has none), so the app never sends a key; an address it uses now (the app's first builds)."""
    from custom_components.padspan_ha.device_registry import _ephemeral_padspan_id, _normalize_key
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    first = _start(h, conn, up, PHONE)
    walks = h.data[DOMAIN][LW.DATA_WALKS]
    assert walks[first["walk_id"]].key == KEY
    assert walks[_start(h, conn, up, ADDRESS)["walk_id"]].key == KEY
    h.data[DOMAIN][DATA_DEVICE_REGISTRY] = SimpleNamespace(resolve=lambda k: None)
    assert walks[_start(h, conn, up, _ephemeral_padspan_id(_normalize_key(KEY)))["walk_id"]].key == KEY
    for nobody in ("ps_000000000000", "5A:00:00:00:00:99"):
        assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=nobody)["error"] == "unknown_device"


def test_a_quiet_app_pauses_the_sampling_and_its_stop_still_saves_the_walk(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-23: a call or a lost connection made the app quiet, and 15 s later the walk was thrown away.
    Now: after SILENT_S without a word, sampling pauses with what it took kept; the next word starts it again; the
    owner's Stop saves the walk, whenever it comes within HOLD_S."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start, poses = _walked(h, conn, up)
    w = h.data[DOMAIN][LW.DATA_WALKS][start["walk_id"]]
    assert w.step() is True and not w.sampler.paused
    before, n_backups = copy.deepcopy(cal.data["points"]), len(_backups(tmp_path))
    w.last -= LW.SILENT_S + 1.0
    assert w.step() is True and w.sampler.paused and start["walk_id"] in h.data[DOMAIN][LW.DATA_WALKS]
    assert cal.data["points"] == before and len(_backups(tmp_path)) == n_backups, "nothing written without the Stop"
    assert w.sampler.timed, "what was heard is kept"
    assert _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=poses[-1][0] + 60, lost=True)["ok"] is True
    assert w.step() is True and not w.sampler.paused, "sampling again once the app is heard"
    w.last -= LW.HOLD_S - 10.0
    assert w.step() is True and w.sampler.paused
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] >= 4, out


def test_a_walk_held_an_hour_with_no_word_ends_and_says_why(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start, poses = _walked(h, conn, up)
    w = h.data[DOMAIN][LW.DATA_WALKS][start["walk_id"]]
    before = copy.deepcopy(cal.data["points"])
    w.last -= LW.HOLD_S + 1.0
    assert w.step() is False and w.sampler.stopped and start["walk_id"] not in h.data[DOMAIN][LW.DATA_WALKS]
    assert cal.data["points"] == before
    late = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert late["error"] == "ended" and "heard nothing from the app for an hour" in late["message"]
    assert _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=1.0, x=0, y=0, z=0, yaw=0)["error"] == "ended"
    assert _call(LW.ws_walk_stop, h, conn, walk_id="lw_never")["error"] == "not_found"
    first = _start(h, conn, up)
    second = _start(h, conn, up)
    gone = _call(LW.ws_walk_stop, h, conn, walk_id=first["walk_id"])
    assert gone["error"] == "ended" and "new walk of the same phone" in gone["message"] and second["walk_id"] != first["walk_id"]


def test_a_lost_keep_alive_keeps_the_walk_and_places_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    """walk_pose {lost: true} while ARKit's tracking is limited: the app is heard (no pause), no pose is added, so what
    was heard then has no place; a pose with no place and no lost is refused on its own."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start = _start(h, conn, up)
    w = h.data[DOMAIN][LW.DATA_WALKS][start["walk_id"]]
    w.last -= LW.SILENT_S - 1.0
    out = _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=100.0, lost=True)
    assert out == {"ok": True, "poses": 0} and w.poses == [] and w.arrivals == []
    w.last -= 2.0
    assert w.step() is True and not w.sampler.paused, "the keep-alive counted as the app's word"
    bad = _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=100.5, x=1.0, y=0.0)
    assert bad["error"] == "invalid_format" and w.poses == []


def test_a_stop_that_cant_save_keeps_the_walk_for_another_stop(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-23: the stop re-checks what the start did (a scan no longer placed is refused, nothing written),
    and a backup that fails keeps the walk; each refusal says its own reason; the Stop again saves it."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start, poses = _walked(h, conn, up)
    before = copy.deepcopy(cal.data["points"])
    _unplace(monkeypatch, ms, up, False)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["error"] == "not_placed" and "stop the walk again" in out["message"] and cal.data["points"] == before
    _unplace(monkeypatch, ms, up, True)
    real = cal.async_add_lidar_walk
    calls = []

    async def refuse(points, walk_id):
        calls.append(1)
        raise PointsChangeRefused("no backup")
    monkeypatch.setattr(cal, "async_add_lidar_walk", refuse)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["error"] == "backup_failed" and "stop it again" in out["message"] and calls == [1]
    assert cal.data["points"] == before and start["walk_id"] in h.data[DOMAIN][LW.DATA_WALKS]
    monkeypatch.setattr(cal, "async_add_lidar_walk", real)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] >= 4


def test_a_walk_saved_is_saved_whatever_fails_after_and_two_stops_save_once(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-23: the held-out test failing after the save made the walk read as ended, nothing saved (and a
    walk again would add its points twice). Saved, a stop again says saved; a stop while one is saving hears so."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start, poses = _walked(h, conn, up)
    w = h.data[DOMAIN][LW.DATA_WALKS][start["walk_id"]]
    w.saving = True
    assert _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])["error"] == "stopping"
    assert _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=1.0, x=0, y=0, z=0, yaw=0)["error"] == "stopping"
    w.saving = False

    def boom():
        raise RuntimeError("held-out test failed")
    h.data[DOMAIN]["presence_coordinator"].heldout_rerun = boom
    n = len(cal.data["points"])
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] >= 4 and len(cal.data["points"]) == n + out["saved"]
    again = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert again["again"] is True and again["saved"] == out["saved"] and len(cal.data["points"]) == n + out["saved"]


def test_poses_off_the_scans_floor_are_not_saved_and_the_answer_says_why(monkeypatch, tmp_path, disk):  # noqa: F811
    import time as _t
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start = _start(h, conn, up)
    band = start["floor_band_m"]
    assert band[0] < 0.0 < band[1]
    poses = _kitchen_walk(_t.time() - 10.0, up)
    t, x, y, z = poses[-1]
    climb = [(t + 0.5 * i, x, y + 0.3 * i, z) for i in range(1, 20)]           # up the stairs and on up
    _stream(h, conn, start["walk_id"], poses + climb)
    _hear(h, start["walk_id"], poses + climb)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    high = sum(1 for p in climb if p[2] - up["arkit"]["floor_y_m"] - CARRY > band[1])
    assert out["skipped"]["poses_above_floor"] == high > 0 and "poses_above_floor" in out["why"]
    assert "scan a room there" in out["why"]["poses_above_floor"] and out["floor_band_m"] == band
    assert all(p["device_height_m"] <= CARRY + band[1] for p in out["points"]) and out["saved"] > 0


@pytest.mark.parametrize("lift", [STOREY, -STOREY], ids=["a storey up", "a storey down"])
def test_a_walk_begun_a_storey_up_or_down_saves_the_kitchen_walked_after_and_nothing_from_there(monkeypatch, tmp_path, disk, lift):  # noqa: F811
    """The review's probe (2026-12-23) through the commands: the Kitchen's scan, the walk's first 45 s a storey up over
    the Kitchen (or down, under it), then round the Kitchen. Before, the Stop saved points as the Kitchen's at 3.0 m and
    dropped every real Kitchen pose as below the floor; now the Kitchen's poses are saved at the hand's height and the
    time up (down) there is off the floor. Wholly up (down) there, no carry is measured, and nothing is saved."""
    import time as _t
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    off = "poses_above_floor" if lift > 0 else "poses_below_floor"
    start = _start(h, conn, up)
    kitchen = _kitchen_walk(_t.time(), up)
    span = kitchen[-1][0] - kitchen[0][0] + 0.5
    there = [(t - k * span, x, y + lift, z) for k in (3, 2, 1) for t, x, y, z in kitchen]
    _stream(h, conn, start["walk_id"], there + kitchen)
    _hear(h, start["walk_id"], there + kitchen)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["rooms"] == ["Kitchen"] and out["carry_m"] == pytest.approx(CARRY), out
    assert out["skipped"][off] == len(there) and set(out["skipped"]) <= {off, "readings_off_floor"}, out["skipped"]
    assert out["saved"] >= 4 and all(p["device_height_m"] == pytest.approx(CARRY, abs=0.02) for p in out["points"])
    n = len(cal.data["points"])
    start = _start(h, conn, up)
    only = [(t - kitchen[-1][0] + _t.time(), x, y, z) for t, x, y, z in there]
    _stream(h, conn, start["walk_id"], only)
    _hear(h, start["walk_id"], only)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] == 0 and out["carry_m"] is None, out
    assert out["skipped"][off] == len(only) and len(cal.data["points"]) == n


@pytest.mark.parametrize("down, held", [(1.2, 1.8), (1.2, 1.6), (0.76, 1.45)])
def test_a_walk_wholly_on_a_floor_below_never_in_the_scanned_room_writes_nothing(monkeypatch, tmp_path, disk, down, held):  # noqa: F811
    """The review's probe (2026-12-23) through the commands: the Kitchen's scan on main, a floor drawn `down` under it,
    the walk wholly on that floor where the Hall is above, never in the Kitchen, the phone held at `held`, the house's
    carry height left at its default. Before, the Stop saved 11 points as main's, with no room, at 0.4-0.7 m. Now it
    saves nothing, says why, and every point stays as it was."""
    import time as _t
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    bases = dict(mdl.floor_base_elevations_m() or {})
    bases["lower"] = bases.get("main", 0.0) - down
    monkeypatch.setattr(mdl, "floor_base_elevations_m", lambda: bases)
    before = copy.deepcopy(cal.data["points"])
    start = _start(h, conn, up)
    den = _kitchen_walk(_t.time(), up, spots=((6.5, 2.0), (8.5, 2.0), (8.5, 6.0), (6.5, 6.0), (6.5, 2.0)),
                        lift=held - down - CARRY)
    _stream(h, conn, start["walk_id"], den)
    _hear(h, start["walk_id"], den)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] == 0 and out["points"] == [] and out["carry_m"] is None, out
    assert out["skipped"]["poses_floor_unknown"] == len(den) and "scanned room" in out["why"]["poses_floor_unknown"]
    assert out["backup_id"] is None and cal.data["points"] == before, "nothing written, no backup taken for nothing"


def test_a_walk_begun_on_a_loft_drawn_over_a_tall_scanned_room_saves_only_its_floor(monkeypatch, tmp_path, disk):  # noqa: F811
    """Through the commands: the Kitchen scanned as a tall hall (its walls 8.25 m), a loft drawn as a floor 2.75 m up
    over its west part (the house's own floors and rooms, Heights.holds), the walk's longer first stretch up there:
    the carry height is the hall floor's, the loft's poses are off the floor, and nothing heard up there is saved."""
    import time as _t
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk, doc=_scan_doc(top=8.25))
    bases = dict(mdl.floor_base_elevations_m() or {})
    bases["loft"] = bases.get("main", 0.0) + 2.75                                  # the house's bases are its own heights
    rooms = {**(mdl.room_geometry_m() or {}),
             "Loft": {"type": "poly", "floor_id": "loft", "points_m": [[1.0, 1.0], [3.0, 1.0], [3.0, 4.0], [1.0, 4.0]]}}
    monkeypatch.setattr(mdl, "floor_base_elevations_m", lambda: bases)
    monkeypatch.setattr(mdl, "room_geometry_m", lambda: rooms)
    start = _start(h, conn, up)
    kitchen = _kitchen_walk(_t.time(), up)
    loop = ((1.5, 1.5), (2.7, 1.5), (2.7, 3.5), (1.5, 3.5))
    loft = _kitchen_walk(kitchen[0][0] - 0.5, up, spots=loop + loop + loop[:1], lift=2.75)
    assert len(loft) > len(kitchen)
    _stream(h, conn, start["walk_id"], loft + kitchen)
    w = h.data[DOMAIN][LW.DATA_WALKS][start["walk_id"]]
    w.sampler.timed.update(_heard(loft + kitchen, LW.clock_offset(w.arrivals)))
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["rooms"] == ["Kitchen"] and out["carry_m"] == pytest.approx(CARRY), out
    assert out["skipped"]["poses_above_floor"] == len(loft) and out["saved"] >= 4, out
    assert all(p["device_height_m"] < CARRY + 2.75 / 2 for p in out["points"]), out["points"]


def test_a_walk_needs_a_placed_scan_of_the_app_and_a_device_padspan_hears(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    assert _call(LW.ws_walk_start, h, conn, map_id="n1", device_id=PHONE)["error"] == "no_scan_world", "a plan, not a scan"
    _unplace(monkeypatch, ms, up, False)
    assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=PHONE)["error"] == "not_placed"
    _unplace(monkeypatch, ms, up, True)
    first = _start(h, conn, up)
    second = _start(h, conn, up)
    assert first["walk_id"] != second["walk_id"] and list(h.data[DOMAIN][LW.DATA_WALKS]) == [second["walk_id"]], \
        "the same person starting again: the walk before ends, unsaved"
    other = copy.copy(conn)
    other.user = SimpleNamespace(is_admin=True, name="Sam", id="u2")
    assert _call(LW.ws_walk_start, h, other, map_id=up["map"]["id"], device_id=PHONE)["error"] == "busy"
    assert _call(LW.ws_walk_pose, h, other, walk_id=second["walk_id"], t=1.0, x=0, y=0, z=0, yaw=0)["error"] == "not_found"


def test_scan_arkit_reads_the_scans_placement_as_it_stands_now(monkeypatch, tmp_path, disk):  # noqa: F811
    """padspan_ha/scan_arkit: the same block as maps_scan_create's arkit, worked out again from the placement as it
    stands (the scan lined up again: its to_house moves with it); a plan is no scan world; nothing is written."""
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    got = _call(LW.ws_scan_arkit, h, conn, map_id=up["map"]["id"])
    assert got == {"ok": True, "arkit": up["arkit"]}
    t = dict(mdl.map_transform(up["map"]["id"]))
    t["origin_x_m"] += 1.0
    _run(mdl.async_set_map_transform(up["map"]["id"], t, reanchor=True))
    moved = _call(LW.ws_scan_arkit, h, conn, map_id=up["map"]["id"])["arkit"]
    assert moved["to_house"]["b"][0] == pytest.approx(up["arkit"]["to_house"]["b"][0] + 1.0, abs=1e-3)
    assert moved["to_house"]["a"] == up["arkit"]["to_house"]["a"] and moved["placed"] == "hand"
    assert _call(LW.ws_scan_arkit, h, conn, map_id="n1")["error"] == "no_scan_world"


# ═══ 3. the Cleanup card and the house test ═══════════════════════════════════

from unittest.mock import MagicMock  # noqa: E402

from custom_components.padspan_ha import cleanup as cu  # noqa: E402
from custom_components.padspan_ha import vacuum_import as vi  # noqa: E402
from custom_components.padspan_ha import ws_cleanup as WC  # noqa: E402
from tests.test_cleanup import home  # noqa: E402,F401  (the Cleanup card's made-up house)


def _walk_points(walk_id="lw_t1", spots=((2.0, 2.0, "Kitchen"), (3.2, 2.1, "Kitchen"), (6.5, 3.0, "Hall"))):
    from tests.test_radio_check import _point
    out = []
    for i, (x, y, room) in enumerate(spots):
        p = _point(500 + i, x, y, "owner", 41)
        p.update(id=f"cp_w{walk_id}{i}", label=f"[lidar] {room}", room=room, source="lidar_walk", walk_id=walk_id,
                 device_id=KEY, weight=1.0)
        out.append(p)
    return out


async def test_the_card_lists_each_walk_and_removes_it_whole_after_its_backup_with_an_undo(home, monkeypatch):  # noqa: F811
    """A walk is one row: its rooms, its points. Removed without the Robot vacuum add-on (a walk is the owner's, not the
    robot's evidence), after the card's own backup; its Undo puts every point back exactly; a suspect's change still
    needs the add-on."""
    walk = _walk_points()
    home.cal.data["points"] += copy.deepcopy(walk)
    out = await cu.async_check(home.hass)
    (row,) = out["walks"]
    assert row["id"] == "lw_t1" and row["n"] == 3 and row["rooms"] == ["Hall", "Kitchen"] and row["sender"] == "lidar"
    assert sorted(row["ids"]) == sorted(p["id"] for p in walk)
    pv = await cu.async_preview(home.hass, "lw_t1", "delete")
    assert pv["n"] == 3 and pv["owner"] is False, "its points were not placed by hand"
    for action in ("less", "move", "keep"):
        with pytest.raises(cu.CleanupRefused) as e:
            await cu.async_act(home.hass, "lw_t1", action)
        assert e.value.code == "bad_action"
    monkeypatch.setattr(vi, "licensed", lambda h: False)
    conn = MagicMock()
    await WC.ws_cleanup_act(home.hass, conn, {"id": 1, "point": "owner_bad", "action": "delete"})
    assert conn.send_error.call_args[0][1] == "addon_required"
    conn = MagicMock()
    await WC.ws_cleanup_act(home.hass, conn, {"id": 2, "point": "lw_t1", "action": "delete"})
    done = conn.send_result.call_args[0][1]
    assert done["done"] == "delete" and home.backups[-1][2] == "cleanup"
    assert not [p for p in home.cal.data["points"] if p.get("source") == "lidar_walk"]
    assert "robot_cleanup:point_deleted" not in home.counted, "a walk's removal is not counted as a suspect's"
    assert "robot_cleanup:walk_removed" in home.counted                    # its own word (telemetry.IPHONE_APP_EVENTS)
    listed = await cu.async_check(home.hass)
    assert listed["walks"] == [] and listed["undo"][0]["walk"] is True and listed["undo"][0]["label"] == "Hall, Kitchen"
    await cu.async_undo(home.hass, done["undo"])
    back = [p for p in home.cal.data["points"] if p.get("source") == "lidar_walk"]
    assert sorted(back, key=lambda p: p["id"]) == sorted(walk, key=lambda p: p["id"]), "every point back exactly"


async def test_the_add_on_goes_by_what_the_row_is_not_by_its_id(home, monkeypatch):  # noqa: F811
    """Review 2026-12-23: the add-on was skipped for any id starting lw_. A suspected point listed under such an id still
    needs it; nothing is written without it."""
    for p in home.cal.data["points"]:
        if p["id"] == "owner_bad":
            p["id"] = "lw_owner_bad"
    out = await cu.async_check(home.hass, force=True)
    assert [p["id"] for p in out["points"]] == ["lw_owner_bad"] and out["walks"] == []
    monkeypatch.setattr(vi, "licensed", lambda h: False)
    before = copy.deepcopy(home.cal.data["points"])
    conn = MagicMock()
    await WC.ws_cleanup_act(home.hass, conn, {"id": 1, "point": "lw_owner_bad", "action": "delete"})
    assert conn.send_error.call_args[0][1] == "addon_required" and home.cal.data["points"] == before


def test_a_room_rename_renames_a_lidar_walks_label_too():
    from custom_components.padspan_ha.area_rename import rename_in_calibration
    data = {"points": _walk_points() + [{"room": "Kitchen", "label": "[walk] Kitchen"}, {"room": "Kitchen", "label": "By the sofa"}]}
    assert rename_in_calibration(data, "Kitchen", "Galley") == 4
    assert [p["label"] for p in data["points"]] == ["[lidar] Galley", "[lidar] Galley", "[lidar] Hall", "[walk] Galley", "By the sofa"]


def test_a_walk_point_is_its_own_sender():
    from custom_components.padspan_ha.radio_check import sender
    p = _walk_points()[0]
    assert sender(p) == "lidar" and sender({**p, "source": None, "label": "By the sofa"}) == "owner"


def test_the_house_test_reads_walk_points_as_any_point_the_owner_took():
    """The held-out test and the one test of the fabric: a LiDAR walk's points are test spots and visits like the
    owner's own, where a room walk's (at the room's middle) are neither."""
    from custom_components.padspan_ha import heldout as H
    from custom_components.padspan_ha import radio_model as RM
    from tests.test_heldout_fair import _spread, room_at
    pts = _spread("West", 0.0, 4.0, 9) + _spread("East", 4.5, 9.5, 9)
    as_walk = [dict(p, source="lidar_walk", walk_id="lw_1", label="[lidar] " + p["room"]) if p["room"] == "East" else p for p in pts]
    as_room_walk = [dict(p, source="room_walk", walk_id="rw_1", label="[walk] " + p["room"]) if p["room"] == "East" else p for p in pts]
    for p in pts + as_walk + as_room_walk:
        for r in p["scanner_readings"]:
            r.setdefault("rssi_samples", [r["mean_rssi"]] * 3)
    spots = lambda ps: H.evaluate(ps, room_at=room_at)["knn"]["spots"]  # noqa: E731
    assert spots(as_walk) == spots(pts) > spots(as_room_walk)
    assert len(RM.visits(as_walk)) == len(RM.visits(pts)) > len(RM.visits(as_room_walk))
