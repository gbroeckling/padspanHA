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
