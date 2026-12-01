# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A small house, a clean's track and beacon records for the Beacon improvement
program's tests (robot_beacon_plan, robot_beacon_score, robot_beacon_store),
and the owner's real P10 data when the run is given it.

The house is the fixtures' own (beacon_results.json "outlines"): Kitchen
(0-4 x 0-3), Hall (4-8 x 0-3) and Office (0-5 x 3-6) on floor "main", the
dock at (0.3, 5.6).

The real data (the robot's map fitted onto the plan, its reached-floor grid
and the 2026-11-27 dwell tour) is the owner's house, so it is never committed:
set PADSPAN_P10_DATA to the folder holding p10align\\ and groundtruth\\dwells\\
to run those tests; without it they are skipped.
"""

from __future__ import annotations

import ast
import json
import math
import os
import struct
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "robot" / "beacon"
FLOOR = "main"
DOCK = (0.3, 5.6)


def poly(x0: float, y0: float, x1: float, y1: float, floor_id: str = FLOOR) -> dict:
    return {"floor_id": floor_id, "type": "poly", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


ROOMS = {"Kitchen": poly(0, 0, 4, 3), "Hall": poly(4, 0, 8, 3), "Office": poly(0, 3, 5, 6)}


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def lawnmower(x0: float, y0: float, x1: float, y1: float, lane: float = 0.3, step: float = 0.25) -> list:
    """A robot's centre track over a rectangle: lanes `lane` apart, a sample every `step`."""
    out, y, flip = [], y0, False
    while y <= y1 + 1e-9:
        n = int(round((x1 - x0) / step))
        xs = [x0 + i * step for i in range(n + 1)]
        out += [(x, y) for x in (reversed(xs) if flip else xs)]
        y += lane
        flip = not flip
    return out


def rx(*sources: tuple[str, float], seconds: int = 90, per_s: int = 2) -> dict:
    """Per-second bins [t, n, mean, min, max] for each (source, rssi)."""
    return {src: [[t, per_s, float(v), int(v) - 1, int(v) + 1] for t in range(seconds)] for src, v in sources}


def polls(x: float, y: float, room: str, floor_id: str = FLOOR, *, every: float = 10.0, start: float = 4.0,
          until: float = 90.0, age: float = 1.0) -> list:
    """PadSpan's answer every poll: [t, x_m, y_m, floor_id, room, room_confidence, src, age_s].
    Every other poll sits 1 cm over, so none repeats the one before."""
    out, t, k = [], start, 0
    while t <= until:
        out.append([round(t, 1), round(x + 0.01 * (k % 2), 3), y, floor_id, room, 0.7, "spatial", age])
        t += every
        k += 1
    return out


SRC = ("aa:bb:cc:dd:ee:01", "aa:bb:cc:dd:ee:02", "aa:bb:cc:dd:ee:03", "aa:bb:cc:dd:ee:04")


def pause(rid: str, x: float, y: float, room: str, *, cell: str | None = None, stream: str = "survey",
          ts: float = 1_796_000_000.0, outing: str = "bo_00000001", answer: tuple | None = None,
          fp: tuple | None = None, floor_id: str = FLOOR, edge_m: float | None = 0.8, **truth: Any) -> dict:
    """A pause record shaped as contracts §21.3.3, every gate passing. answer:
    (x, y, room[, floor]) of PadSpan's published answer (default: the truth)."""
    from custom_components.padspan_ha import robot_beacon_plan as P
    ax, ay, aroom, *af = answer or (x, y, room)
    fp = fp or tuple((s, -70.0 - 3 * i - x) for i, s in enumerate(SRC))
    rec = {"v": 1, "kind": "pause", "id": rid, "ts": ts, "outing": outing, "stream": stream,
           "cell": cell or P.cell_of(floor_id, x, y), "value": 1.0, "n": 1, "of": 3,
           "truth": {"x_m": x, "y_m": y, "spread_m": 0.02, "drift_m": 0.01, "floor_id": floor_id, "room": room,
                     "edge_m": edge_m, "a0": 87.0, "a1": 87.0, "positions": 9, "map_id": "m_1",
                     "robot_map_id": "2", "link": "3f2a9c01", "frame": "ok", "dock_m": 4.8, **truth},
           "robot": {"kind": "dreame", "by": "padspan", "how": "zones", "mode": "vacuum", "status0": "cleaning",
                     "task0": "zone_cleaning", "status1": "cleaning", "task1": "zone_cleaning", "battery0": 71,
                     "battery1": 71, "sent": ts - 120, "settled": ts - 117, "resume_sent": ts - 27,
                     "resumed": ts - 24, "job0": {"area": 12.0, "time": 540.0},
                     "job1": {"area": 12.0, "time": 600.0}, "continued": True, "retried": False, "cut": None},
           "readings": {"t0": ts - 117, "sampler": "every", "rx": rx(*fp), "silent": []},
           "polls": polls(ax, ay, aroom, af[0] if af else floor_id),
           "psm": [], "context": {"hour": 14, "people_home": 2},
           "versions": {"padspan": "0.38.307", "poll_s": 10.0},
           "tag": "pending"}
    from custom_components.padspan_ha import robot_beacon_score as S
    rec["gates"] = S.gates(rec)
    return rec


def outing(oid: str, tags: dict, *, ts: float = 1_796_000_500.0, came_off: bool = False, frame: str | None = "ok") -> dict:
    """An outing record as robot_beacon writes it: its frame check's word with it (ok, or moved)."""
    return {"v": 1, "kind": "outing", "id": oid, "ts": ts, "tag": tags, "came_off": came_off,
            "pauses": list(tags), "frame": frame}


def answer(oid: str, on: bool, ts: float = 1_796_001_000.0) -> dict:
    return {"v": 1, "kind": "answer", "id": "ba_00000001", "ts": ts, "outing": oid, "on": on}


def key_tree(v: Any) -> Any:
    """The keys and JSON types of a value: what both builders' answers must share."""
    if isinstance(v, dict):
        return {k: key_tree(x) for k, x in v.items()}
    if isinstance(v, list):
        return [key_tree(v[0])] if v else []
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    return "null" if v is None else type(v).__name__


# ── the owner's real P10 data (never committed) ──────────────────────────────

def _npy(z: zipfile.ZipFile, name: str) -> tuple[dict, bytes]:
    raw = z.read(name + ".npy")
    hl = int.from_bytes(raw[8:10], "little")
    return ast.literal_eval(raw[10:10 + hl].decode("latin1")), raw[10 + hl:]


def p10() -> SimpleNamespace:
    """The owner's P10 data: the fit, the grid, the tour, the plan's rooms and
    stairs. Skips the test when PADSPAN_P10_DATA is not set."""
    base = os.environ.get("PADSPAN_P10_DATA", "")
    if not base or not (Path(base) / "p10align" / "final.json").is_file():
        pytest.skip("the owner's P10 data is not committed: set PADSPAN_P10_DATA to run this")
    base = Path(base)
    fit = json.loads((base / "p10align" / "final.json").read_text(encoding="utf-8"))
    z = zipfile.ZipFile(base / "p10align" / "robot_grid.npz")
    hdr, grid = _npy(z, "grid")
    assert hdr["descr"] == "|u1" and not hdr["fortran_order"]
    rows, cols = hdr["shape"]
    (ox, oy) = struct.unpack("<2d", _npy(z, "origin_px")[1])
    px_mm = struct.unpack("<d", _npy(z, "px_mm")[1])[0]
    cell_px = struct.unpack("<q", _npy(z, "cell_px")[1])[0]
    (mxx, mxy), (myx, myy) = fit["transform"]["robot_mm_to_padspan_m"]["matrix"]
    assert mxy == 0 and myx == 0, "the fit is axis-aligned (theta snapped to 180)"
    tx, ty = fit["transform"]["robot_mm_to_padspan_m"]["offset_m"]

    def to_m(x_mm: float, y_mm: float) -> tuple[float, float]:
        return mxx * x_mm + mxy * y_mm + tx, myx * x_mm + myy * y_mm + ty

    def cell_mm(r: int, c: int) -> tuple[float, float]:
        return (cell_px * c + cell_px / 2 - ox) * px_mm, (oy - (cell_px * r + cell_px / 2)) * px_mm

    def to_rc(x_m: float, y_m: float) -> tuple[int, int]:
        """The grid cell (row, col) a PadSpan point falls in (the fit's matrix is axis-aligned)."""
        x_mm, y_mm = (x_m - tx) / mxx, (y_m - ty) / myy
        return int((oy - y_mm / px_mm) // cell_px), int((x_mm / px_mm + ox) // cell_px)

    tour = [json.loads(line) for f in sorted((base / "groundtruth" / "dwells").glob("tour_*.jsonl"))
            for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
    mg = base / "p10align" / "model_get.json"
    h3 = base / "p10align" / "house3d_get.json"
    return SimpleNamespace(
        fit=fit, grid=grid, rows=rows, cols=cols, to_m=to_m, to_rc=to_rc, cell_mm=cell_mm, tour=tour,
        cell_m=cell_px * px_mm / 1000.0,
        rooms={r["name"]: {"floor_id": fit["floor"]["padspan_floor_id"], "type": "poly",
                           "points_m": r["polygon_padspan_m"]} for r in fit["rooms"]},
        floor_id=fit["floor"]["padspan_floor_id"],
        dock=to_m(0.0, 0.0),
        geometry=json.loads(mg.read_text(encoding="utf-8"))["result"]["room_geometry_m"] if mg.is_file() else None,
        pieces=json.loads(h3.read_text(encoding="utf-8"))["result"]["data"]["pieces"] if h3.is_file() else None)


def p10_centre_tracks(d: SimpleNamespace) -> list[list[tuple[float, float]]]:
    """Where the robot's centre can be on its own map: floor (grid label 1) with
    no other label within the robot's half width, row by row as tracks. A full
    coverage clean's truth track, in PadSpan metres through the fit."""
    from custom_components.padspan_ha import robot_beacon_plan as P
    reach = int(math.ceil(P.ROBOT_R_M / d.cell_m))
    offs = [(dr, dc) for dr in range(-reach, reach + 1) for dc in range(-reach, reach + 1)
            if math.hypot(dr, dc) * d.cell_m <= P.ROBOT_R_M]
    g, rows, cols = d.grid, d.rows, d.cols
    tracks = []
    for r in range(rows):
        track: list = []
        for c in range(cols):
            ok = g[r * cols + c] == 1 and all(0 <= r + dr < rows and 0 <= c + dc < cols
                                              and g[(r + dr) * cols + c + dc] == 1 for dr, dc in offs)
            if ok:
                track.append(d.to_m(*d.cell_mm(r, c)))
            elif track:
                tracks.append(track)
                track = []
        if track:
            tracks.append(track)
    return tracks
