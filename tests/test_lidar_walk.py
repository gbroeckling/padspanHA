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


def _scan_doc(reference=None) -> dict:
    doc = _moved(_room(0.0, 0.0, 4.0, 3.0), _T)          # its walls' feet and floor at Y 0 before the move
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
    for g in got:                                     # each corner on a Kitchen corner (a rectangle fits either way round)
        assert min(math.dist(g, k) for k in KITCHEN) < 0.05, (g, got)
    assert len({min(range(4), key=lambda j: math.dist(g, KITCHEN[j])) for g in got}) == 4
    # The affine is a turn with no stretch: a scan is in true metres.
    a = ak["to_house"]["a"]
    assert a[0][0] * a[1][1] - a[0][1] * a[1][0] == pytest.approx(1.0, abs=1e-3) or \
        a[0][0] * a[1][1] - a[0][1] * a[1][0] == pytest.approx(-1.0, abs=1e-3)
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

from custom_components.padspan_ha import lidar_walk as LW  # noqa: E402
from custom_components.padspan_ha import ws_backup as WB  # noqa: E402
from custom_components.padspan_ha.const import DATA_CALIBRATION  # noqa: E402

HALL = [(6.0, 1.0), (9.0, 1.0), (9.0, 7.0), (6.0, 7.0)]
_ID = {"a": [[1.0, 0.0], [0.0, 1.0]], "b": [0.0, 0.0]}             # a session whose world is the house's own metres
FLOOR_Y = -1.3                                                      # the scan's floor, 1.3 m under where it began
HAND_Y = FLOOR_Y + 1.2                                              # the phone held 1.2 m over it
RX = {"rx_a": (1.0, 1.0), "rx_b": (9.0, 7.0), "rx_c": (5.5, 4.0)}  # three receivers, each heard everywhere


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
    return LW.pair(poses, timed, offset=offset, to_house=kw.pop("to_house", _ID), floor_y=FLOOR_Y, up_m=kw.pop("up_m", 2.8),
                   floor_id="main", room_at=_room_at, **kw)


def test_a_walk_across_two_rooms_makes_points_where_the_phone_was_in_each():
    """Kitchen to Hall and back: points in both rooms, a metre or more apart in each, on the walked line, at the hand's
    height, every point heard by the three receivers."""
    poses = _path(1000.0, [(2.0, 2.5), (8.0, 2.5), (8.0, 5.5), (2.0, 2.5)])
    got = _pair(poses, _heard(poses, 0.0), 0.0)
    pts = got["points"]
    rooms = {p["room"] for p in pts}
    assert {"Kitchen", "Hall"} <= rooms and got["poses"] == len(poses)
    for r in ("Kitchen", "Hall"):
        mine = [p for p in pts if p["room"] == r]
        assert len(mine) >= 3
        assert all(_room_at(p["x_m"], p["y_m"]) == r for p in mine), "each point in the room it is filed under"
    for p in pts:
        assert p["floor_id"] == "main" and p["device_height_m"] == pytest.approx(1.2, abs=0.01)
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
    """Up the stairs and onto the floor above, then down below the scan's floor: those poses, and what was heard there,
    are never saved; the answer counts them, above and below."""
    flat = _path(0.0, [(2.0, 2.0), (4.0, 2.0)])
    t = flat[-1][0]
    up = [(t + 0.5 * i, 4.0, HAND_Y + 0.25 * i, 2.0) for i in range(1, 17)]          # 4 m up: past the next floor at 2.8
    down = [(up[-1][0] + 0.5 * i, 4.0, FLOOR_Y - 0.1 - 0.1 * i, 2.0) for i in range(1, 6)]
    poses = flat + up + down
    got = _pair(poses, _heard(poses, 0.0), 0.0, up_m=2.8)
    above = sum(1 for p in up if p[2] - FLOOR_Y >= 2.8)
    assert got["skipped"]["poses_above_floor"] == above > 0 and got["skipped"]["poses_below_floor"] == len(down)
    assert got["skipped"]["readings_off_floor"] > 0
    assert all(p["device_height_m"] < 2.8 for p in got["points"]) and got["points"]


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


def test_the_next_floor_up_bounds_the_floor_and_the_scans_walls_without_one():
    bases = {"basement": 0.0, "main": 2.9, "garden": 2.9, "upper": 5.8}
    assert LW.up_from(bases, "main", 4.1) == pytest.approx(2.9), "the floor above, not the garden on the same storey"
    assert LW.up_from(bases, "upper", 3.2) == 3.2, "no floor above: the top of the scan's walls"
    assert LW.up_from({}, "main", None) is None


# ── the commands, on the made-up house ─────────────────────────────────────────

from types import SimpleNamespace  # noqa: E402

from tests.test_plan_build_write import _backups  # noqa: E402

PHONE = "irk:test-phone"            # a made-up device id, as the app sends its own


def _walk_house(monkeypatch, tmp_path, disk, reruns=None):  # noqa: F811
    """The scan house with the scan uploaded into the Kitchen, a coordinator that hears PHONE on one address, and no
    background loop (each test steps the walk itself)."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    up = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(_scan_doc()), name="", room="Kitchen")
    assert up["ok"] and up["arkit"]["placed"] == "upload"
    seq = reruns if reruns is not None else []
    h.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(
        data={PHONE: {"key": PHONE, "address": "5A:00:00:00:00:01", "all_addresses": ["5A:00:00:00:00:01"]}},
        _heldout={"knn": {"rooms_right_pc": 60}}, heldout_rerun=lambda: seq.append(1) or len(seq))
    h.async_create_background_task = lambda coro, name=None: coro.close()
    return h, conn, mdl, ms, cal, up


def _kitchen_walk(t_end, up):
    """A walk round the Kitchen in the scan's own world (its house spots through the upload's to_house, back to world),
    its last pose at t_end: streamed as it is walked, the last pose arrives at once."""
    a, b = up["arkit"]["to_house"]["a"], up["arkit"]["to_house"]["b"]
    det = a[0][0] * a[1][1] - a[0][1] * a[1][0]

    def world(x, y):
        dx, dy = x - b[0], y - b[1]
        return (a[1][1] * dx - a[0][1] * dy) / det, (-a[1][0] * dx + a[0][0] * dy) / det
    legs = [world(*p) for p in [(1.8, 1.8), (4.2, 1.8), (4.2, 3.2), (1.8, 3.2), (1.8, 1.8)]]
    poses = _path(0.0, legs, y=up["arkit"]["floor_y_m"] + 1.2)
    return [(t_end - poses[-1][0] + t, x, y, z) for t, x, y, z in poses]


def _start(h, conn, up):
    out = _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=PHONE)
    assert out["ok"] is True, out
    return out


def _stream(h, conn, walk_id, poses):
    for t, x, y, z in poses:
        assert _call(LW.ws_walk_pose, h, conn, walk_id=walk_id, t=t, x=x, y=y, z=z, yaw=0.3)["ok"] is True


def _hear(h, walk_id, poses):
    """What the receivers heard during the walk, as its sampler took it (the phone's clock is Home Assistant's here)."""
    h.data[DOMAIN][LW.DATA_WALKS][walk_id].sampler.timed.update(_heard(poses, 0.0))


def test_a_walk_is_saved_after_a_backup_as_lidar_points_at_their_spots_and_floor(monkeypatch, tmp_path, disk):  # noqa: F811
    reruns: list = []
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk, reruns)
    start = _start(h, conn, up)
    assert start["map_id"] == up["map"]["id"] and start["floor_id"] == "main" and start["poll_s"] == 1.0
    assert start["addresses"] == 1 and start["arkit"]["to_house"] == up["arkit"]["to_house"]
    assert PHONE not in str(start), "the answer never repeats a device's key"
    before = copy.deepcopy(cal.data["points"])
    poses = _kitchen_walk(__import__("time").time(), up)
    _stream(h, conn, start["walk_id"], poses)
    _hear(h, start["walk_id"], poses)
    n_backups = len(_backups(tmp_path))
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert out["ok"] is True and out["saved"] >= 4 and out["rooms"] == ["Kitchen"], out
    # At most each receiver's first packet, heard the moment the walk began, a few ms before its first pose (the
    # clocks' difference is the shortest trip, a few ms here).
    assert set(out["skipped"]) <= {"readings_without_pose"} and out["skipped"].get("readings_without_pose", 0) <= 3
    assert set(out["why"]) == set(out["skipped"]) and out["poses"] == len(poses) and out["receivers"] == 3
    assert len(_backups(tmp_path)) == n_backups + 1 and out["backup_id"]
    new = [p for p in cal.data["points"] if p not in before]
    assert len(new) == out["saved"] and cal.data["points"][:len(before)] == before, "no other point touched"
    for p in new:
        assert p["source"] == "lidar_walk" and p["walk_id"] == start["walk_id"] and p["label"] == "[lidar] Kitchen"
        assert p["floor_id"] == "main" and p["room"] == "Kitchen" and p["device_id"] == PHONE
        assert 1.6 <= p["x_m"] <= 4.4 and 1.6 <= p["y_m"] <= 3.4 and p["device_height_m"] == pytest.approx(1.2, abs=0.02)
        assert p["map_id"] == "n1", "kept on the floor's plan too, never on the scan"
    assert reruns == [1] and out["heldout_seq"] == 1 and out["heldout_before"] == {"knn": {"rooms_right_pc": 60}}
    again = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    assert again == {**out, "again": True} and len(cal.data["points"]) == len(before) + out["saved"], "never saved twice"
    late = _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=poses[-1][0] + 0.5, x=0, y=0, z=0, yaw=0)
    assert late["error"] == "saved", "a pose after the stop: the walk was saved"


def test_a_walk_whose_app_goes_away_ends_with_nothing_saved(monkeypatch, tmp_path, disk):  # noqa: F811
    """No pose for SILENT_POSES of its intervals: its sampling stops, nothing is saved, and the app's late stop or pose
    hears that it ended."""
    import time as _t
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start = _start(h, conn, up)
    poses = _kitchen_walk(_t.time(), up)
    _stream(h, conn, start["walk_id"], poses[:20])
    w = h.data[DOMAIN][LW.DATA_WALKS][start["walk_id"]]
    _hear(h, start["walk_id"], poses[:20])
    assert w.silent_s() == pytest.approx(LW.SILENT_POSES * 0.5) and w.step() is True
    before, n_backups = copy.deepcopy(cal.data["points"]), len(_backups(tmp_path))
    w.last -= w.silent_s() + 1.0
    assert w.step() is False and w.sampler.stopped and start["walk_id"] not in h.data[DOMAIN][LW.DATA_WALKS]
    assert cal.data["points"] == before and len(_backups(tmp_path)) == n_backups, "no half-written points, no backup"
    assert _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])["error"] == "ended"
    assert _call(LW.ws_walk_pose, h, conn, walk_id=start["walk_id"], t=1.0, x=0, y=0, z=0, yaw=0)["error"] == "ended"
    assert _call(LW.ws_walk_stop, h, conn, walk_id="lw_never")["error"] == "not_found"


def test_poses_off_the_scans_floor_are_not_saved_and_the_answer_says_why(monkeypatch, tmp_path, disk):  # noqa: F811
    import time as _t
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    start = _start(h, conn, up)
    band = start["floor_band_m"]
    assert band[0] == 0.0 and band[1] > 1.2
    poses = _kitchen_walk(_t.time() - 10.0, up)
    t, x, y, z = poses[-1]
    climb = [(t + 0.5 * i, x, y + 0.3 * i, z) for i in range(1, 20)]           # up the stairs and on up
    _stream(h, conn, start["walk_id"], poses + climb)
    _hear(h, start["walk_id"], poses + climb)
    out = _call(LW.ws_walk_stop, h, conn, walk_id=start["walk_id"])
    high = sum(1 for p in climb if p[2] - up["arkit"]["floor_y_m"] >= band[1])
    assert out["skipped"]["poses_above_floor"] == high > 0 and "poses_above_floor" in out["why"]
    assert "scan a room there" in out["why"]["poses_above_floor"]
    assert all(p["device_height_m"] < band[1] for p in out["points"]) and out["saved"] > 0


def test_a_walk_needs_a_placed_scan_of_the_app_and_a_device_padspan_hears(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    assert _call(LW.ws_walk_start, h, conn, map_id="n1", device_id=PHONE)["error"] == "no_scan_world", "a plan, not a scan"
    assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id="irk:nobody")["error"] == "unknown_device"
    ms.get_map(up["map"]["id"])["scan"]["placed"] = {"fit": False}
    assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=PHONE)["error"] == "not_placed"
    ms.get_map(up["map"]["id"])["scan"]["placed"] = {"fit": True}
    first = _start(h, conn, up)
    second = _start(h, conn, up)
    assert first["walk_id"] != second["walk_id"] and list(h.data[DOMAIN][LW.DATA_WALKS]) == [second["walk_id"]], \
        "the same person starting again: the walk before ends, unsaved"
    other = copy.copy(conn)
    other.user = SimpleNamespace(is_admin=True, name="Sam", id="u2")
    assert _call(LW.ws_walk_start, h, other, map_id=up["map"]["id"], device_id=PHONE)["error"] == "busy"
    assert _call(LW.ws_walk_pose, h, other, walk_id=second["walk_id"], t=1.0, x=0, y=0, z=0, yaw=0)["error"] == "not_found"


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
                 device_id="irk:test-phone", weight=1.0)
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
    listed = await cu.async_check(home.hass)
    assert listed["walks"] == [] and listed["undo"][0]["walk"] is True and listed["undo"][0]["label"] == "Hall, Kitchen"
    await cu.async_undo(home.hass, done["undo"])
    back = [p for p in home.cal.data["points"] if p.get("source") == "lidar_walk"]
    assert sorted(back, key=lambda p: p["id"]) == sorted(walk, key=lambda p: p["id"]), "every point back exactly"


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
