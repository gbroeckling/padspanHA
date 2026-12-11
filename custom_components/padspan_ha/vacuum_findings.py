# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Find mistakes: where the robot's runs say a receiver really is.

The owner, 2026-11-24: "the robovac card could also have a mistake finder.
Since it can go anywhere, have it find where radios are placed incorrectly",
"maybe opening a separate card for finding only" (views/robovac_findings.js).

It reads only what the room location runs already stored (vacuum_run.py): each
robot point is an exact spot (where the robot itself said it stood) with each
receiver's RSSI of the tag on the robot. No extra driving, and nothing is
moved: it only says what it found.

A placed receiver is judged on its own floor when it was heard at MIN_SPOTS
robot spots or more, spread over MIN_SPREAD_M or more, and those spots lie
round it (in QUADRANTS of the four quarters about its placed spot: spots all on
one side, a run of one room, said nothing about where it is and raised false
alarms in review). The log-distance model rssi = A - 10 n log10(d) is fitted
(A and n by least squares) at the spot it is placed, and over the floor's rooms:
first every COARSE_M, then every GRID_M round the best few. It is flagged when
the best spot fits clearly better (its residual at most BETTER of the placed
spot's and BETTER_DB lower), lies more than FAR_M from where it is placed or in
another room, and is itself among the robot's spots (QUADRANTS round it too,
never a guess past their edge). A receiver placed on another floor that hears
the robot about as strongly as the receivers placed on the robot's floor do, at
the same spots (within SIMILAR_DB of the strongest of them, at STRONG_SPOTS
spots: research, 2026-11-24, in place of a fixed dBm), may be on the wrong
floor; a floor left empty is unknown, never "another". Otherwise: "not enough
readings", never a verdict.

found() (2026-11-29, the robot card's "What the robot found", views/robovac_found.js) adds the Beacon
improvement program's readings and tracks and four more groups: see "What the robot found" below.
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime, timezone
from collections import Counter
from typing import Any

from .calibration_store import is_robot_point
from .subzones import room_at

MIN_SPOTS = 6
MIN_SPREAD_M = 3.0
QUADRANTS = 3                # of the four quarters round a spot, at least this many hold robot spots
COARSE_M = 1.0               # the first search, then
GRID_M = 0.25                # this fine round the best COARSE_KEEP coarse cells
COARSE_KEEP = 3
BETTER = 0.65                # the best cell's residual at most this share of the placed spot's (~35 % lower)
BETTER_DB = 2.0              # and at least this many dB lower (a good fit is not "beaten" by noise)
FAR_M = 2.5
SIMILAR_DB = 6.0             # "about as strongly": this close to the robot's floor's strongest receiver
STRONG_SPOTS = 3
N_RANGE = (1.0, 6.0)         # the path-loss exponent a real house has
D_MIN_M = 0.3                # nearer than this, the model says nothing more
TAG_Z_M = 0.1                # the tag on the robot's top
RX_Z_M = 1.0                 # a receiver with no height: about this high
MARGIN_M = 2.0               # no rooms drawn: the robot's spots' box, this much wider


def _rssi(r: dict) -> float | None:
    v = r.get("mean_rssi")
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    s = [float(x) for x in (r.get("rssi_samples") or []) if isinstance(x, (int, float))]
    return statistics.median(s) if s else None


def fit(rssi: list[float], dist: list[float], groups: list | None = None) -> tuple[float, float, float]:
    """(A, n, rms): rssi = A - 10 n log10(d), n held within N_RANGE. groups: each reading's sender (the robot's tag, the
    owner's phone: radio_check.py), each with its own A and n shared (they send at different powers; the shape, not
    the level, says where the receiver is); A is then the first reading's group's. None: one sender, as always."""
    x = [-10.0 * math.log10(max(D_MIN_M, d)) for d in dist]
    g = groups if groups is not None else [0] * len(x)
    sums: dict = {}
    for gi, a, b in zip(g, x, rssi):
        t = sums.setdefault(gi, [0.0, 0.0, 0])
        t[0] += a
        t[1] += b
        t[2] += 1
    mean = {k: (t[0] / t[2], t[1] / t[2]) for k, t in sums.items()}
    vx = sum((a - mean[gi][0]) ** 2 for gi, a in zip(g, x))
    n = sum((a - mean[gi][0]) * (b - mean[gi][1]) for gi, a, b in zip(g, x, rssi)) / vx if vx > 1e-9 else 2.0
    n = min(N_RANGE[1], max(N_RANGE[0], n))
    level = {k: m[1] - n * m[0] for k, m in mean.items()}
    rms = math.sqrt(sum((b - level[gi] - n * c) ** 2 for gi, b, c in zip(g, rssi, x)) / len(x))
    return level[g[0]], n, rms


def surrounded(cx: float, cy: float, spots: list[tuple[float, float, float]]) -> bool:
    """Do the robot's spots lie round (cx, cy): in QUADRANTS of its four quarters?"""
    q = {(x >= cx, y >= cy) for x, y, _ in spots}
    return len(q) >= QUADRANTS


def _box(rooms: dict, floor_id: str, spots: list[tuple[float, float]]) -> tuple[list, tuple[float, float, float, float] | None]:
    """The floor's room outlines and the box to search (no rooms drawn: the spots' box, wider)."""
    pts = [p for g in rooms.values() if isinstance(g, dict) and str(g.get("floor_id") or "") == floor_id
           and g.get("type") == "poly" for p in (g.get("points_m") or [])]
    box = pts or spots
    if not box:
        return pts, None
    m = 0.0 if pts else MARGIN_M
    return pts, (min(p[0] for p in box) - m, min(p[1] for p in box) - m, max(p[0] for p in box) + m, max(p[1] for p in box) + m)


def _cells(rooms: dict, floor_id: str, box, step: float, has_rooms: bool) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = box
    out = []
    for i in range(int((x1 - x0) / step) + 1):
        for j in range(int((y1 - y0) / step) + 1):
            c = (x0 + (i + 0.5) * step, y0 + (j + 0.5) * step)
            if not has_rooms or room_at(rooms, floor_id, c[0], c[1]):
                out.append(c)
    return out


def _search(at, rooms: dict, floor_id: str, box, has_rooms: bool) -> tuple[float, float] | None:
    """The best-fitting spot: a COARSE_M grid, then GRID_M round its best few."""
    coarse = sorted(((at(*c), c) for c in _cells(rooms, floor_id, box, COARSE_M, has_rooms)))[:COARSE_KEEP]
    best = None
    k = int(COARSE_M / GRID_M)
    for _, (cx, cy) in coarse:
        for i in range(-k, k + 1):
            for j in range(-k, k + 1):
                c = (cx + i * GRID_M, cy + j * GRID_M)
                if has_rooms and not room_at(rooms, floor_id, c[0], c[1]):
                    continue
                e = at(*c)
                if best is None or e < best[0]:
                    best = (e, c)
    return best[1] if best else None


def cache_key(points: list[dict], positions: dict, rooms: dict) -> tuple:
    """What the findings depend on: the robot points (id, place), the receivers' places, the rooms."""
    pts = tuple(sorted((str(p.get("id")), p.get("x_m"), p.get("y_m"), str(p.get("floor_id") or ""))
                       for p in points if isinstance(p, dict) and is_robot_point(p.get("label"))))
    pos = tuple(sorted((k, v.get("x_m"), v.get("y_m"), v.get("z_m"), v.get("floor_id"))
                       for k, v in (positions or {}).items() if isinstance(v, dict)))
    rms = tuple(sorted((k, str(g.get("floor_id")), str(g.get("points_m"))) for k, g in (rooms or {}).items() if isinstance(g, dict)))
    return pts, pos, rms


OWNER_Z_M = 1.0              # an owner's point with no device height: a phone held about this high


def _wall_segments(walls: list[dict] | None, floor_id: str) -> list[tuple[tuple[float, float], tuple[float, float], float]]:
    """The floor's walls that weaken a signal (fabric rf_barriers_m, attenuation_dbm above 0), segment by segment."""
    out = []
    for w in walls or ():
        if not isinstance(w, dict) or str(w.get("floor_id") or "") != floor_id:
            continue
        att = w.get("attenuation_dbm")
        if not isinstance(att, (int, float)) or isinstance(att, bool) or not math.isfinite(att) or att <= 0:
            continue
        pts = [p for p in w.get("points_m") or () if isinstance(p, (list, tuple)) and len(p) >= 2]
        for a, b in zip(pts, pts[1:]):
            out.append(((float(a[0]), float(a[1])), (float(b[0]), float(b[1])), float(att)))
    return out


def _wall_loss(segs: list, ax: float, ay: float, bx: float, by: float) -> float:
    """The dB the walls between two spots take off a signal: each wall crossed, its own attenuation."""
    if not segs:
        return 0.0
    lo_x, hi_x, lo_y, hi_y = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
    loss = 0.0
    for (p, q, att) in segs:
        if max(p[0], q[0]) < lo_x or min(p[0], q[0]) > hi_x or max(p[1], q[1]) < lo_y or min(p[1], q[1]) > hi_y:
            continue
        if _cross((ax, ay), (bx, by), p, q):
            loss += att
    return loss


def find_mistakes(points: list[dict], positions: dict[str, dict], rooms: dict | None = None,
                  owner: list[dict] | None = None, walls: list[dict] | None = None) -> dict[str, Any]:
    """The findings from the robot runs' points. positions: model.scanner_positions_m;
    rooms: fabric's rooms_flat. owner: the owner's own calibration points, read with the robot's (each at its device
    height, its own 1 m level: fit's groups); walls: fabric rf_barriers_m, each wall crossed taking its attenuation off
    the signal (radio_check.py, 2026-12-11). Both None: the robot's spots alone, as the robot card has always had it.
    Pure: nothing is changed."""
    rooms = rooms or {}
    robot = [p for p in points if isinstance(p, dict) and is_robot_point(p.get("label"))
             and isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float))]
    mine = [p for p in owner or () if isinstance(p, dict) and not is_robot_point(p.get("label"))
            and isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float))]
    # source -> [(floor, x, y, rssi, spot (a robot spot's index, else None), sender, height)]
    heard: dict[str, list[tuple[str, float, float, float, int | None, str, float]]] = {}
    names: dict[str, str] = {}
    at_spot: dict[int, list[tuple[str, float]]] = {}                          # spot -> [(source, rssi)]
    for k, p in enumerate(robot):
        for r in p.get("scanner_readings") or []:
            v = _rssi(r) if isinstance(r, dict) else None
            src = str(r.get("source") or "") if isinstance(r, dict) else ""
            if v is None or not src:
                continue
            heard.setdefault(src, []).append((str(p.get("floor_id") or ""), float(p["x_m"]), float(p["y_m"]), v, k,
                                              "robot", TAG_Z_M))
            at_spot.setdefault(k, []).append((src, v))
            names.setdefault(src, str(r.get("name") or src))
    for p in mine:
        z = p.get("device_height_m")
        z = float(z) if isinstance(z, (int, float)) and not isinstance(z, bool) and math.isfinite(z) else OWNER_Z_M
        for r in p.get("scanner_readings") or []:
            v = _rssi(r) if isinstance(r, dict) else None
            src = str(r.get("source") or "") if isinstance(r, dict) else ""
            if v is None or not src:
                continue
            heard.setdefault(src, []).append((str(p.get("floor_id") or ""), float(p["x_m"]), float(p["y_m"]), v, None,
                                              "owner", z))
            names.setdefault(src, str(r.get("name") or src))
    # Per spot, the strongest receiver placed on the robot's own floor there.
    floor_of = {s: str((positions.get(s) or {}).get("floor_id") or "") for s in heard}
    same_best: dict[int, float] = {}
    for k, rows in at_spot.items():
        fl = str(robot[k].get("floor_id") or "")
        vals = [v for s, v in rows if floor_of.get(s) == fl and fl]
        if vals:
            same_best[k] = max(vals)
    floors = sorted({str(p.get("floor_id") or "") for p in robot + mine})
    boxes: dict[str, tuple] = {}
    findings, fine, thin = [], [], []
    for src in sorted(heard):
        pos = positions.get(src)
        if not isinstance(pos, dict) or not isinstance(pos.get("x_m"), (int, float)) or not isinstance(pos.get("y_m"), (int, float)):
            continue                                       # not placed: the Receivers page says so
        pf, px, py = str(pos.get("floor_id") or ""), float(pos["x_m"]), float(pos["y_m"])
        rz = float(pos["z_m"]) if isinstance(pos.get("z_m"), (int, float)) else RX_Z_M
        name = names.get(src) or src
        placed = {"x_m": round(px, 2), "y_m": round(py, 2), "floor_id": pf, "room": room_at(rooms, pf, px, py)}
        for fl in floors:
            rows = [h for h in heard[src] if h[0] == fl]
            spots = [(x, y, v) for _f, x, y, v, _k, _g, _z in rows]
            keys = [k for _f, _x, _y, _v, k, _g, _z in rows if k is not None]
            senders = [g for _f, _x, _y, _v, _k, g, _z in rows] if mine else None
            heights = [z for _f, _x, _y, _v, _k, _g, z in rows]
            segs = _wall_segments(walls, fl)
            if not spots:
                continue
            if fl not in boxes:
                outline, box = _box(rooms, fl, [(p["x_m"], p["y_m"]) for p in robot + mine if str(p.get("floor_id") or "") == fl])
                boxes[fl] = (box, bool(outline))
            box, has_rooms = boxes[fl]
            spread = max((math.dist(a[:2], b[:2]) for i, a in enumerate(spots) for b in spots[i + 1:]), default=0.0)
            enough = len(spots) >= MIN_SPOTS and spread >= MIN_SPREAD_M and box is not None
            rssi = [v for _, _, v in spots]
            robot_rssi = [v for (_x, _y, v), (_f, _x2, _y2, _v, k, _g, _z) in zip(spots, rows) if k is not None]

            def at(cx: float, cy: float) -> float:
                # What the walls between took off each reading is given back before the fit.
                level = [v + _wall_loss(segs, cx, cy, x, y) for x, y, v in spots] if segs else rssi
                return fit(level, [math.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (rz - z) ** 2)
                                   for (x, y, _v), z in zip(spots, heights)], senders)[2]

            def where(best: tuple[float, float]) -> dict:
                return {"x_m": round(best[0], 2), "y_m": round(best[1], 2), "floor_id": fl,
                        "room": room_at(rooms, fl, best[0], best[1])}

            if pf and fl and pf != fl:
                # Placed on another floor, yet heard here about as strongly as this floor's own receivers.
                strong = sum(1 for k, v in zip(keys, robot_rssi) if k in same_best and v >= same_best[k] - SIMILAR_DB)
                if strong >= STRONG_SPOTS:
                    best = _search(at, rooms, fl, box, has_rooms) if enough else None
                    findings.append({"source": src, "name": name, "kind": "other_floor", "placed": placed,
                                     "found": {**where(best), "distance_m": None} if best else {"floor_id": fl, "room": ""},
                                     "spots": len(spots), "strong": strong,
                                     "strongest_dbm": round(max(robot_rssi or rssi), 1),
                                     "rms_before": None, "rms_after": round(at(*best), 1) if best else None})
                continue
            if not enough:
                thin.append({"source": src, "name": name, "spots": len(spots), "why": "few"})
                continue
            if not surrounded(px, py, spots):
                thin.append({"source": src, "name": name, "spots": len(spots), "why": "around"})
                continue
            best = _search(at, rooms, fl, box, has_rooms)
            if best is None:
                continue
            after, before = at(*best), at(px, py)
            found = where(best)
            far = math.dist((px, py), best)
            other_room = bool(found["room"] and placed["room"] and found["room"] != placed["room"])
            if (after <= BETTER * before and before - after >= BETTER_DB and (far > FAR_M or other_room)
                    and surrounded(best[0], best[1], spots)):
                findings.append({"source": src, "name": name, "kind": "moved", "placed": placed,
                                 "found": {**found, "distance_m": round(far, 1)}, "spots": len(spots),
                                 "rms_before": round(before, 1), "rms_after": round(after, 1)})
            else:
                fine.append({"source": src, "name": name, "spots": len(spots), "rms": round(before, 1)})
    return {"findings": findings, "fine": fine, "thin": thin, "points": len(robot),
            "runs": len({str(p.get("label") or "").split(" ")[1] for p in robot if len(str(p.get("label") or "").split(" ")) > 1})}


# ── What the robot found (2026-11-29) ──────────────────────────────────────────────────────────────────────────────
# The owner, 2026-11-29: "Use this new data to find problems and make recommendations on what the system thinks are
# errors in the mapping data or radio placement/operation", and "Can the robovac also check where doors and non wall
# sections between rooms are. Ask if corrections are required to doors and open spaces with multiple rooms".
#
# The Beacon improvement program's records (robot_beacon_store.py) add to the runs' points: each pause, dock reading
# and natural still is an exact spot with each receiver's packets (beacon_points), and each clean's track is where the
# robot really drove (tracks). found() turns them, with the runs' points, into five groups of findings, each with an
# id, a confidence, its numbers and the actions it allows; the robot card words them (views/robovac_found.js):
#   placement    a receiver placed elsewhere than its readings say (find_mistakes: moved, other_floor)
#   operation    a receiver far weaker than its distance everywhere (weak) or on one side (weak_side), one never heard
#                near where it is placed (silent), one that catches few of the tag's packets (few_packets)
#   mapping      floor the robot drives that no room covers (no_room), or just past one room's edge (edge_out)
#   calibration  points whose room differs from the room drawn where they lie (cal_label), points that win the
#                fingerprint match for robot spots far away (cal_pull): listed only, never changed
#   doors        where the robot crosses between two rooms (opening), crosses freely along a long stretch
#                (open_space), crosses a wall PadSpan has (door_missing), or never uses a door or opening PadSpan
#                has between two rooms it cleans (door_unused): questions for the owner (plan_answer)
# Every kind has a minimum of evidence (the constants below); under it nothing is said. Pure: nothing is changed here.

from .calibration_store import KNN_K, MISSING_SCANNER_PENALTY_DB, ROBOT_LABEL  # noqa: E402
from .subzones import depth_m  # noqa: E402

MODEL_A, MODEL_N = -59.0, 2.5   # PadSpan's default path loss, only to compare receivers heard at the same spot
WEAK_DB = 12.0                  # this far below the other receivers at the same spots, for their distances
SIDE_OK_DB = 4.0                # "normal" on the other side
WEAK_SHARE = 0.8                # weak everywhere: at this share of its spots
NEAR_M = 6.0                    # packets and sides: spots this near its placed spot
SILENT_NEAR_M = 5.0
SILENT_SHARE = 0.1              # heard at no more than this share of the spots near it
FEW_PACKETS = 0.25              # under this share of the other receivers' packets at the same spots
FEW_READINGS = 3
PACKETS_MIN_DBM = -85.0         # a weak signal loses packets anyway: judged only where it is heard this well
CELL_M = 0.5                    # the track's grid
OUTSIDE_M = 0.2                 # a track point this far outside every room
NO_ROOM_M2 = 1.0
NO_ROOM_OUTINGS = 2             # ...in this many cleans, or NO_ROOM_POINTS track points in one
NO_ROOM_POINTS = 30
EDGE_M = 1.0                    # a strip no deeper than this, beside one room only: that room's edge
STEP_MAX_M = 1.5                # two track points further apart than this are no crossing
CROSS_MIN = 3                   # crossings before a door or an opening is asked about
CROSS_JOIN_M = 1.0
OPEN_SPACE_M = 2.0              # crossings spread this far along one boundary: an open space
DOOR_W = (0.7, 1.2)
UNUSED_OUTINGS = 3
MAX_CLEANS = 30                 # the tracks of the last this many cleans (a track is up to 4,000 positions)
UNUSED_NEAR_M = 1.0
CAL_NEAR_M = 1.0
PULL_M = 5.0
PULL_SPOTS = 2
GROUPS = ("placement", "operation", "doors", "mapping", "calibration")
SURE = {"high": 0, "medium": 1, "low": 2}
ANSWERS = ("door_open", "door_closed", "open_space", "merge", "wall", "later")


def _fid(kind: str, *key: Any) -> str:
    import hashlib  # noqa: PLC0415
    return "f_" + hashlib.sha1(("|".join([kind, *(str(k) for k in key)])).encode("utf-8")).hexdigest()[:10]


def beacon_points(records: list[dict]) -> list[dict]:
    """The Beacon program's readings as robot points: the robot's exact spot, each receiver's mean RSSI and its
    packets over the reading. A reading whose tag its clean's tag watch left out, or whose clean came off, is not
    one; one the watch had nothing to say about (a dock reading or a still on a clean with no pause) is."""
    from . import robot_beacon_score as S  # noqa: PLC0415
    data, outings, answers = S.split(records or [])
    out = []
    for r in data:
        tr = r.get("truth") or {}
        if not isinstance(tr.get("x_m"), (int, float)) or not isinstance(tr.get("y_m"), (int, float)):
            continue
        o = outings.get(r.get("outing") or "") or {}
        word = (o.get("tag") or {}).get(r.get("id"))
        if o.get("came_off") or word == "left_out" or (r.get("kind") == "pause" and not S.tag_ok(r, outings, answers)):
            continue
        rx = (r.get("readings") or {}).get("rx") or {}
        reads, top = [], 0
        for src, bins in sorted(rx.items()):
            rows = [b for b in bins or () if isinstance(b, (list, tuple)) and len(b) >= 3 and b[1]]
            n = sum(int(b[1]) for b in rows)
            if not n:
                continue
            top = max(top, max(int(b[0]) for b in rows) + 1)
            reads.append({"source": str(src), "name": str(src), "mean_rssi": round(sum(b[1] * b[2] for b in rows) / n, 1),
                          "packets": n})
        if reads:
            timed = (r.get("readings") or {}).get("sampler") in ("every", "poll")
            ts = r.get("ts")
            out.append({"id": f"beacon:{r.get('id')}", "label": f"{ROBOT_LABEL} beacon {tr.get('room') or ''}".strip(),
                        "x_m": float(tr["x_m"]), "y_m": float(tr["y_m"]), "floor_id": str(tr.get("floor_id") or ""),
                        "scanner_readings": reads, "span_s": float(top) if timed else None,
                        # When it was read (radio_check's "changed": a later reading of the same spot).
                        "collected_at": (datetime.fromtimestamp(float(ts), timezone.utc).replace(microsecond=0).isoformat()
                                         if isinstance(ts, (int, float)) else None)})
    return out


def tracks(records: list[dict]) -> list[tuple[str, str, list[tuple[float, float]]]]:
    """(the clean's id, its floor, the robot's track) for each of the last MAX_CLEANS cleans whose frame held."""
    out = []
    cleans = sorted((r for r in records or () if isinstance(r, dict) and r.get("kind") == "outing"),
                    key=lambda r: float(r.get("ts") or 0))[-MAX_CLEANS:]
    for r in cleans:
        if r.get("frame") not in (None, "ok"):
            continue
        pts = [(float(t[1]), float(t[2])) for t in r.get("track") or ()
               if isinstance(t, (list, tuple)) and len(t) >= 3 and isinstance(t[1], (int, float)) and isinstance(t[2], (int, float))]
        if len(pts) >= 2:
            out.append((str(r.get("id") or ""), str(r.get("floor_id") or ""), pts))
    return out


def _model(d: float) -> float:
    return MODEL_A - 10.0 * MODEL_N * math.log10(max(D_MIN_M, d))


def _relative(points: list[dict], positions: dict) -> dict[str, list[tuple[float, float, float]]]:
    """Per receiver placed on the spot's floor: (x, y, how much louder than the others there, for its distance).
    The others' median at the same spot takes out the tag's own power and height (3 receivers there at least)."""
    out: dict[str, list[tuple[float, float, float]]] = {}
    for p in points:
        fl, x, y = str(p.get("floor_id") or ""), float(p["x_m"]), float(p["y_m"])
        res = {}
        for r in p.get("scanner_readings") or ():
            pos = positions.get(str(r.get("source") or "")) if isinstance(r, dict) else None
            v = _rssi(r) if isinstance(r, dict) else None
            if v is None or not isinstance(pos, dict) or str(pos.get("floor_id") or "") != fl or not fl \
                    or not isinstance(pos.get("x_m"), (int, float)) or not isinstance(pos.get("y_m"), (int, float)):
                continue
            dz = (float(pos["z_m"]) if isinstance(pos.get("z_m"), (int, float)) else RX_Z_M) - TAG_Z_M
            d = math.sqrt((x - float(pos["x_m"])) ** 2 + (y - float(pos["y_m"])) ** 2 + dz * dz)
            res[str(r["source"])] = v - _model(d)
        if len(res) >= 3:
            mid = statistics.median(res.values())
            for s, v in res.items():
                out.setdefault(s, []).append((x, y, v - mid))
    return out


def operation(points: list[dict], positions: dict, rooms: dict, skip: set[str] | None = None) -> list[dict]:
    """Receivers far weaker than their distance (everywhere or on one side), and ones never heard near their spot."""
    skip = skip or set()
    out = []
    rel = _relative(points, positions)
    for src, rows in sorted(rel.items()):
        if src in skip or len(rows) < MIN_SPOTS:
            continue
        spread = max((math.dist(a[:2], b[:2]) for i, a in enumerate(rows) for b in rows[i + 1:]), default=0.0)
        if spread < MIN_SPREAD_M:
            continue
        pos = positions[src]
        fl = str(pos.get("floor_id") or "")
        vals = [v for _x, _y, v in rows]
        med = statistics.median(vals)
        placed = {"x_m": round(float(pos["x_m"]), 2), "y_m": round(float(pos["y_m"]), 2), "floor_id": fl,
                  "room": room_at(rooms, fl, float(pos["x_m"]), float(pos["y_m"]))}
        if med <= -WEAK_DB and sum(1 for v in vals if v <= -WEAK_DB / 2) >= WEAK_SHARE * len(vals):
            out.append({"id": _fid("weak", src), "kind": "weak", "group": "operation", "source": src, "placed": placed,
                        "confidence": "high" if len(rows) >= 2 * MIN_SPOTS else "medium",
                        "evidence": {"spots": len(rows), "weaker_db": round(-med, 1)}})
            continue
        weak = [r for r in rows if r[2] <= -WEAK_DB]
        fine = [r for r in rows if abs(r[2]) <= SIDE_OK_DB]
        if len(weak) >= 3 and len(fine) >= 3:
            where = [room_at(rooms, fl, x, y) for x, y, _v in weak]
            names = [n for n, _c in Counter(w for w in where if w).most_common(2)]
            out.append({"id": _fid("weak_side", src), "kind": "weak_side", "group": "operation", "source": src,
                        "placed": placed, "confidence": "medium" if len(weak) >= MIN_SPOTS else "low",
                        "evidence": {"spots": len(rows), "weak_spots": len(weak), "fine_spots": len(fine),
                                     "weaker_db": round(-statistics.median(v for _x, _y, v in weak), 1), "rooms": names}})
    # Never heard near where it is placed, while the robot stood there often.
    for src, pos in sorted((positions or {}).items()):
        if src in skip or src in rel or not isinstance(pos, dict) or not isinstance(pos.get("x_m"), (int, float)) \
                or not isinstance(pos.get("y_m"), (int, float)):
            continue
        fl = str(pos.get("floor_id") or "")
        near = [p for p in points if str(p.get("floor_id") or "") == fl and
                math.dist((float(p["x_m"]), float(p["y_m"])), (float(pos["x_m"]), float(pos["y_m"]))) <= SILENT_NEAR_M]
        heard = sum(1 for p in near if any(isinstance(r, dict) and r.get("source") == src for r in p.get("scanner_readings") or ()))
        if len(near) >= MIN_SPOTS and heard <= SILENT_SHARE * len(near):
            out.append({"id": _fid("silent", src), "kind": "silent", "group": "operation", "source": src,
                        "placed": {"x_m": round(float(pos["x_m"]), 2), "y_m": round(float(pos["y_m"]), 2), "floor_id": fl,
                                   "room": room_at(rooms, fl, float(pos["x_m"]), float(pos["y_m"]))},
                        "confidence": "high", "evidence": {"spots": len(near), "heard": heard}})
    return out


def packets(points: list[dict], positions: dict) -> list[dict]:
    """Receivers that catch far fewer of the tag's packets than the others at the same spots, where they hear it well."""
    shares: dict[str, list[tuple[float, float]]] = {}
    for p in points:
        span = p.get("span_s")
        if not span or span < 10:
            continue
        rates = {str(r["source"]): 60.0 * float(r.get("packets") or 0) / span for r in p.get("scanner_readings") or ()
                 if isinstance(r, dict) and r.get("packets")}
        if len(rates) < 4:
            continue
        for r in p.get("scanner_readings") or ():
            src = str(r.get("source") or "")
            pos = positions.get(src)
            v = _rssi(r)
            if src not in rates or v is None or v < PACKETS_MIN_DBM or not isinstance(pos, dict) \
                    or not isinstance(pos.get("x_m"), (int, float)) or str(pos.get("floor_id") or "") != str(p.get("floor_id") or "") \
                    or math.dist((float(p["x_m"]), float(p["y_m"])), (float(pos["x_m"]), float(pos["y_m"]))) > NEAR_M:
                continue
            others = statistics.median(x for s, x in rates.items() if s != src)
            if others > 0:
                shares.setdefault(src, []).append((rates[src] / others, rates[src]))
    out = []
    for src, rows in sorted(shares.items()):
        if len(rows) < FEW_READINGS:
            continue
        share = statistics.median(s for s, _r in rows)
        if share < FEW_PACKETS:
            per = statistics.median(r for _s, r in rows)
            out.append({"id": _fid("few_packets", src), "kind": "few_packets", "group": "operation", "source": src,
                        "confidence": "medium", "evidence": {"readings": len(rows), "per_min": round(per, 1),
                                                             "others_per_min": round(per / share, 1) if share else None}})
    return out


def _outside_m(rooms: dict, fl: str, x: float, y: float) -> float:
    """How far outside every room on the floor a point is (0 inside one)."""
    best = None
    for g in (rooms or {}).values():
        if isinstance(g, dict) and str(g.get("floor_id") or "") == fl and g.get("type") == "poly" and g.get("points_m"):
            try:
                d = depth_m(g, x, y)
            except (KeyError, TypeError, ValueError):
                continue
            if d >= 0:
                return 0.0
            best = -d if best is None else min(best, -d)
    return best if best is not None else 0.0


def mapping(trks: list[tuple[str, str, list[tuple[float, float]]]], rooms: dict) -> list[dict]:
    """Floor the robot drives that no room covers: a space with no room, or a strip just past one room's edge."""
    cells: dict[tuple[str, int, int], dict] = {}
    for oid, fl, pts in trks:
        if not any(isinstance(g, dict) and str(g.get("floor_id") or "") == fl for g in (rooms or {}).values()):
            continue                                       # no rooms drawn on its floor: nothing to compare with
        for x, y in pts:
            out_m = _outside_m(rooms, fl, x, y)
            if out_m < OUTSIDE_M:
                continue
            c = cells.setdefault((fl, int(math.floor(x / CELL_M)), int(math.floor(y / CELL_M))), {"o": set(), "n": 0, "d": 0.0})
            c["o"].add(oid)
            c["n"] += 1
            c["d"] = max(c["d"], out_m)
    out, seen = [], set()
    for key in sorted(cells):
        if key in seen:
            continue
        fl = key[0]
        group, todo = [], [key]
        seen.add(key)
        while todo:
            k = todo.pop()
            group.append(k)
            for di in (-1, 0, 1):
                for dj in (-1, 0, 1):
                    nk = (fl, k[1] + di, k[2] + dj)
                    if nk in cells and nk not in seen:
                        seen.add(nk)
                        todo.append(nk)
        area = len(group) * CELL_M * CELL_M
        outings = set().union(*(cells[k]["o"] for k in group))
        n = sum(cells[k]["n"] for k in group)
        if area < NO_ROOM_M2 or not (len(outings) >= NO_ROOM_OUTINGS or n >= NO_ROOM_POINTS):
            continue
        cx = statistics.fmean((k[1] + 0.5) * CELL_M for k in group)
        cy = statistics.fmean((k[2] + 0.5) * CELL_M for k in group)
        near = sorted({nm for nm, g in (rooms or {}).items() if isinstance(g, dict) and str(g.get("floor_id") or "") == fl
                       and g.get("type") == "poly" and g.get("points_m")
                       and any(depth_m(g, (k[1] + 0.5) * CELL_M, (k[2] + 0.5) * CELL_M) >= -EDGE_M for k in group)})
        deep = max(cells[k]["d"] for k in group)
        box = [round(min(k[1] for k in group) * CELL_M, 2), round(min(k[2] for k in group) * CELL_M, 2),
               round((max(k[1] for k in group) + 1) * CELL_M, 2), round((max(k[2] for k in group) + 1) * CELL_M, 2)]
        edge = len(near) == 1 and deep <= EDGE_M
        kind = "edge_out" if edge else "no_room"
        out.append({"id": _fid(kind, fl, *box), "kind": kind, "group": "mapping", "floor_id": fl,
                    "at": {"x_m": round(cx, 2), "y_m": round(cy, 2)}, "box": box, "rooms": near,
                    "confidence": "high" if len(outings) >= NO_ROOM_OUTINGS else "medium",
                    "evidence": {"area_m2": round(area, 1), "past_m": round(deep, 1), "cleans": len(outings), "points": n}})
    return out


def _cross(p1, p2, p3, p4) -> bool:
    d = (p2[0] - p1[0]) * (p4[1] - p3[1]) - (p2[1] - p1[1]) * (p4[0] - p3[0])
    if abs(d) < 1e-12:
        return False
    t = ((p3[0] - p1[0]) * (p4[1] - p3[1]) - (p3[1] - p1[1]) * (p4[0] - p3[0])) / d
    u = ((p3[0] - p1[0]) * (p2[1] - p1[1]) - (p3[1] - p1[1]) * (p2[0] - p1[0])) / d
    return 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0


def _seg_hit(a, b, pts) -> bool:
    return any(_cross(a, b, pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def crossings(trks, rooms: dict) -> list[dict]:
    """Each time the robot went from one room into another (through no room for a step or two, as between two
    rooms drawn a wall apart): where, which way, from which clean."""
    out = []
    for oid, fl, pts in trks:
        last = None                                          # (room, x, y)
        for x, y in pts:
            r = room_at(rooms, fl, x, y)
            if not r:
                if last and math.dist(last[1:], (x, y)) > STEP_MAX_M:
                    last = None
                continue
            if last and r != last[0] and math.dist(last[1:], (x, y)) <= STEP_MAX_M:
                out.append({"rooms": tuple(sorted((last[0], r))), "floor_id": fl, "outing": oid,
                            "a": (last[1], last[2]), "b": (x, y), "mid": ((last[1] + x) / 2, (last[2] + y) / 2)})
            last = (r, x, y)
    return out


def _barrier_ok(b: Any, fl: str) -> bool:
    return isinstance(b, dict) and str(b.get("floor_id") or "") == fl and len(b.get("points_m") or []) >= 2


def doors(trks, rooms: dict, barriers: list[dict]) -> list[dict]:
    """Questions about doors and openings, from where the robot crossed between rooms."""
    cx = crossings(trks, rooms)
    out = []
    pairs: dict[tuple, list[dict]] = {}
    for c in cx:
        pairs.setdefault((c["floor_id"], c["rooms"]), []).append(c)
    for (fl, rms), cs in sorted(pairs.items()):
        # The boundary's way: across the mean way the robot went (each crossing turned to point the same way).
        ux, uy = cs[0]["b"][0] - cs[0]["a"][0], cs[0]["b"][1] - cs[0]["a"][1]
        sx = sy = 0.0
        for c in cs:
            dx, dy = c["b"][0] - c["a"][0], c["b"][1] - c["a"][1]
            if dx * ux + dy * uy < 0:
                dx, dy = -dx, -dy
            sx, sy = sx + dx, sy + dy
        n_ = math.hypot(sx, sy) or 1.0
        vx, vy = -sy / n_, sx / n_                          # along the boundary
        proj = [c["mid"][0] * vx + c["mid"][1] * vy for c in cs]
        span = max(proj) - min(proj)
        if len(cs) >= 2 * CROSS_MIN and span >= OPEN_SPACE_M:
            mx, my = statistics.fmean(c["mid"][0] for c in cs), statistics.fmean(c["mid"][1] for c in cs)
            out.append({"id": _fid("open_space", fl, *rms), "kind": "open_space", "group": "doors", "floor_id": fl,
                        "rooms": list(rms), "at": {"x_m": round(mx, 2), "y_m": round(my, 2)},
                        "confidence": "high" if len(cs) >= 4 * CROSS_MIN else "medium",
                        "evidence": {"crossings": len(cs), "span_m": round(span, 1),
                                     "cleans": len({c["outing"] for c in cs})}})
            continue
        clusters: list[list[dict]] = []
        for c in cs:
            for g in clusters:
                gx, gy = statistics.fmean(q["mid"][0] for q in g), statistics.fmean(q["mid"][1] for q in g)
                if math.dist((gx, gy), c["mid"]) <= CROSS_JOIN_M:
                    g.append(c)
                    break
            else:
                clusters.append([c])
        for g in clusters:
            if len(g) < CROSS_MIN:
                continue
            mx, my = statistics.fmean(q["mid"][0] for q in g), statistics.fmean(q["mid"][1] for q in g)
            pr = [q["mid"][0] * vx + q["mid"][1] * vy for q in g]
            w = min(DOOR_W[1], max(DOOR_W[0], (max(pr) - min(pr)) + 0.5))
            seg = [[round(mx - vx * w / 2, 3), round(my - vy * w / 2, 3)], [round(mx + vx * w / 2, 3), round(my + vy * w / 2, 3)]]
            hit = None
            for b in barriers or ():
                if not _barrier_ok(b, fl) or str(b.get("material") or "").lower() == "open":
                    continue
                k = sum(1 for q in g if _seg_hit(q["a"], q["b"], b["points_m"]))
                if k >= 2 and (hit is None or k > hit[1]):
                    hit = (b, k)
            kind = "door_missing" if hit else "opening"
            # One id for the doorway whether PadSpan has a wall across it or not: an answer that cuts the wall (or
            # draws a door) is not asked again as the other kind.
            f = {"id": _fid("doorway", fl, *rms, round(mx), round(my)), "kind": kind, "group": "doors", "floor_id": fl,
                 "rooms": list(rms), "at": {"x_m": round(mx, 2), "y_m": round(my, 2)}, "seg": seg, "width_m": round(w, 2),
                 "confidence": "high" if len(g) >= 2 * CROSS_MIN else "medium",
                 "evidence": {"crossings": len(g), "cleans": len({q["outing"] for q in g})}}
            if hit:
                f["barrier"] = {"id": str(hit[0].get("id") or ""), "name": str(hit[0].get("name") or "")}
                f["evidence"]["through_wall"] = hit[1]
            out.append(f)
    # A door or an opening PadSpan has between two rooms the robot cleans often, and never goes through.
    visits: dict[tuple[str, str], set[str]] = {}
    for oid, fl, pts in trks:
        for x, y in pts[:: max(1, len(pts) // 400)]:
            r = room_at(rooms, fl, x, y)
            if r:
                visits.setdefault((fl, r), set()).add(oid)
    for b in barriers or ():
        fl = str((b or {}).get("floor_id") or "") if isinstance(b, dict) else ""
        if not _barrier_ok(b, fl):
            continue
        is_open = str(b.get("material") or "").lower() == "open"
        if not (is_open or b.get("linked_entity_id") or str(b.get("name") or "").lower().startswith("door")):
            continue
        p, q = b["points_m"][0], b["points_m"][-1]
        L = math.dist(p, q)
        if L < 0.3:
            continue
        mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
        nx, ny = -(q[1] - p[1]) / L, (q[0] - p[0]) / L
        a, c = room_at(rooms, fl, mx + nx * 0.4, my + ny * 0.4), room_at(rooms, fl, mx - nx * 0.4, my - ny * 0.4)
        if not a or not c or a == c:
            continue
        both = visits.get((fl, a), set()) & visits.get((fl, c), set())
        if len(both) < UNUSED_OUTINGS:
            continue
        if any(math.dist(x["mid"], (mx, my)) <= UNUSED_NEAR_M + L / 2 and set(x["rooms"]) == {a, c} for x in cx):
            continue
        out.append({"id": _fid("door_unused", b.get("id")), "kind": "door_unused", "group": "doors", "floor_id": fl,
                    "rooms": sorted((a, c)), "at": {"x_m": round(mx, 2), "y_m": round(my, 2)},
                    "barrier": {"id": str(b.get("id") or ""), "name": str(b.get("name") or ""), "open": is_open},
                    "confidence": "medium", "evidence": {"cleans": len(both)}})
    return out


def _fingerprint(p: dict) -> dict[str, float]:
    out = {}
    for r in p.get("scanner_readings") or ():
        v = _rssi(r) if isinstance(r, dict) else None
        if v is not None and r.get("source"):
            out[str(r["source"])] = v
    return out


def _match(q: dict[str, float], fps: list[tuple[dict, dict[str, float]]], skip: frozenset = frozenset()) -> list[tuple[float, dict]]:
    """calibration_store.knn_locate's distance from a spot's readings to each point's (mean-centred per point over the
    receivers both heard, a penalty for each heard by one only), nearest first. skip: receivers left out of both sides
    (Cleanup's radio-first test)."""
    if skip:
        q = {k: v for k, v in q.items() if k not in skip}
    scored = []
    for p, f in fps:
        if skip:
            f = {k: v for k, v in f.items() if k not in skip}
        sh = set(q) & set(f)
        if not sh:
            continue
        qm, pm = sum(q[k] for k in sh) / len(sh), sum(f[k] for k in sh) / len(sh)
        sq = sum(((q[k] - qm) - (f[k] - pm)) ** 2 for k in sh)
        miss = (len(q) - len(sh)) + (len(f) - len(sh))
        scored.append(((sq + miss * MISSING_SCANNER_PENALTY_DB ** 2) / (len(sh) + miss), p))
    scored.sort(key=lambda t: t[0])
    return scored


def _far(s: dict, p: dict) -> float | None:
    """How far a point lies from a robot spot (None: on another floor)."""
    if str(p.get("floor_id") or "") != str(s.get("floor_id") or ""):
        return None
    return math.dist((s["x_m"], s["y_m"]), (p["x_m"], p["y_m"]))


def _pulls(cal: list[dict], robot: list[dict], skip: frozenset = frozenset()) -> dict[str, list[tuple[dict, float]]]:
    """point id -> [(the robot spot, how far: -1 another floor)] for each spot whose KNN_K best matches it is, PULL_M
    or more away or on another floor."""
    fps = [(p, _fingerprint(p)) for p in cal]
    pulled: dict[str, list[tuple[dict, float]]] = {}
    for s in robot:
        q = _fingerprint(s)
        if len(q) < 4:
            continue
        for _d, p in _match(q, fps, skip)[:KNN_K]:
            far = _far(s, p)
            if far is None or far >= PULL_M:
                pulled.setdefault(str(p.get("id")), []).append((s, far if far is not None else -1.0))
    return pulled


CLEANUP_STRIKES = 4          # the owner, 2026-12-11: "If one calibration the existed before comes up very bad 4 times"
SPOT_SAME_M = 0.5            # two robot spots this near on one floor are one strike, not two


def cleanup_points(cal_points: list[dict], robot: list[dict], suspects: set[str] | frozenset = frozenset(),
                   dismissed: dict | None = None) -> dict[str, Any]:
    """Cleanup (the owner, 2026-12-11: "If one calibration the existed before comes up very bad 4 times add it to a
    list called cleanup, and add a button that allows a review of suspected bad points in old fabric"): the points
    that are not the robot's which won the fingerprint match for robot spots PULL_M or more away (or on another floor)
    at CLEANUP_STRIKES different spots or more. Radio first (radio_check.py): a strike that goes away with the suspect
    receivers left out of both sides is the radio's, not the point's, and counts for the radio instead. dismissed:
    point id -> its strikes when the owner said it is fine; listed again only after CLEANUP_STRIKES more.
    {"points": [{"id", "label", "room", "floor_id", "x_m", "y_m", "collected_at", "sender", "strikes", "away_m",
    "other_floor", "spots": [{"x_m", "y_m", "floor_id"}], "to": {"x_m", "y_m", "floor_id"} (where the robot's spots it
    matched lie: Move it's target, on one floor)}], "by_radio": {source: strikes it explains}}. Pure."""
    from .radio_check import sender  # noqa: PLC0415
    cal = [p for p in cal_points or () if isinstance(p, dict) and isinstance(p.get("x_m"), (int, float))
           and isinstance(p.get("y_m"), (int, float)) and not is_robot_point(p.get("label"))]
    sus = frozenset(suspects or ())
    raw = _pulls(cal, robot)
    clean = _pulls(cal, robot, sus) if sus else raw
    # Which suspect explains a strike: the one that, left out alone, takes it away (each its own share, never all).
    alone = {src: {(pid, id(s)) for pid, v in _pulls(cal, robot, frozenset({src})).items() for s, _f in v} for src in sus} \
        if sus else {}
    by_radio: dict[str, int] = {}
    index = {str(p.get("id")): p for p in cal}
    out = []
    for pid, hits in raw.items():
        kept_spots = {id(s) for s, _f in clean.get(pid, [])}
        strikes: list[tuple[dict, float]] = []
        for s, far in hits:
            if id(s) not in kept_spots:
                for src in sus:
                    if (pid, id(s)) not in alone[src]:
                        by_radio[src] = by_radio.get(src, 0) + 1
                continue
            if any(str(s.get("floor_id") or "") == str(t.get("floor_id") or "")
                   and math.dist((s["x_m"], s["y_m"]), (t["x_m"], t["y_m"])) <= SPOT_SAME_M for t, _f in strikes):
                continue
            strikes.append((s, far))
        base = int(((dismissed or {}).get(pid) or 0))
        if len(strikes) < CLEANUP_STRIKES + base:
            continue
        p = index[pid]
        same = [s for s, f in strikes if f >= 0]
        to = None
        if same:
            to = {"x_m": round(statistics.median(float(s["x_m"]) for s in same), 2),
                  "y_m": round(statistics.median(float(s["y_m"]) for s in same), 2), "floor_id": str(p.get("floor_id") or "")}
        ds = [f for _s, f in strikes if f >= 0]
        out.append({"id": pid, "label": str(p.get("label") or ""), "room": str(p.get("room") or ""),
                    "floor_id": str(p.get("floor_id") or ""), "x_m": p["x_m"], "y_m": p["y_m"],
                    "collected_at": p.get("collected_at"), "sender": sender(p), "weight": p.get("weight"),
                    "strikes": len(strikes), "away_m": round(statistics.median(ds), 1) if ds else None,
                    "other_floor": any(f < 0 for _s, f in strikes),
                    "spots": [{"x_m": round(float(s["x_m"]), 2), "y_m": round(float(s["y_m"]), 2),
                               "floor_id": str(s.get("floor_id") or "")} for s, _f in strikes[:20]], "to": to})
    out.sort(key=lambda r: (-r["strikes"], r["id"]))
    return {"points": out, "by_radio": by_radio}


def calibration(cal_points: list[dict], robot: list[dict], rooms: dict) -> list[dict]:
    """Calibration points the robot's spots say are wrong. Listed by id, never changed (calibration is the owner's)."""
    cal = [p for p in cal_points or () if isinstance(p, dict) and isinstance(p.get("x_m"), (int, float))
           and isinstance(p.get("y_m"), (int, float)) and not is_robot_point(p.get("label"))]
    out = []
    # 1. A room label that is not the room drawn where the point lies, where the robot stood near it.
    groups: dict[tuple, list[str]] = {}
    for p in cal:
        fl, lab = str(p.get("floor_id") or ""), str(p.get("room") or "")
        drawn = room_at(rooms, fl, float(p["x_m"]), float(p["y_m"]))
        if not lab or not drawn or lab == drawn:
            continue
        if any(str(s.get("floor_id") or "") == fl and math.dist((s["x_m"], s["y_m"]), (p["x_m"], p["y_m"])) <= CAL_NEAR_M
               and room_at(rooms, fl, s["x_m"], s["y_m"]) == drawn for s in robot):
            groups.setdefault((fl, lab, drawn), []).append(str(p.get("id")))
    for (fl, lab, drawn), ids in sorted(groups.items()):
        out.append({"id": _fid("cal_label", fl, lab, drawn), "kind": "cal_label", "group": "calibration", "floor_id": fl,
                    "label_room": lab, "drawn_room": drawn, "points": sorted(ids), "confidence": "high",
                    "evidence": {"points": len(ids)}})
    # 2. Points that win the fingerprint match (calibration_store.knn_locate's distance) for robot spots far away.
    pulled = {pid: [far for _s, far in v] for pid, v in _pulls(cal, robot).items()}
    by_place: dict[tuple, list[tuple[str, list[float]]]] = {}
    index = {str(p.get("id")): p for p in cal}
    for pid, ds in pulled.items():
        if len(ds) < PULL_SPOTS:
            continue
        p = index[pid]
        by_place.setdefault((str(p.get("floor_id") or ""), round(float(p["x_m"]), 1), round(float(p["y_m"]), 1),
                             str(p.get("room") or "")), []).append((pid, ds))
    for (fl, x, y, room), rows in sorted(by_place.items()):
        ds = [d for _pid, dd in rows for d in dd if d >= 0]
        out.append({"id": _fid("cal_pull", fl, x, y), "kind": "cal_pull", "group": "calibration", "floor_id": fl,
                    "at": {"x_m": x, "y_m": y}, "label_room": room, "points": sorted(pid for pid, _d in rows),
                    "confidence": "medium",
                    "evidence": {"points": len(rows), "spots": max(len(dd) for _pid, dd in rows),
                                 "away_m": round(statistics.median(ds), 1) if ds else None,
                                 "other_floor": any(d < 0 for _pid, dd in rows for d in dd)}})
    return out


def found(points: list[dict], positions: dict, rooms: dict | None, records: list[dict] | None,
          barriers: list[dict] | None, cal_points: list[dict] | None) -> dict[str, Any]:
    """Everything the robot found, ranked: find_mistakes' answer, and "found", each finding with its id, group,
    confidence and numbers. points: the runs' robot points and calibration's (as find_mistakes reads them);
    records: the Beacon program's; barriers: the walls (fabric rf_barriers_m). Pure."""
    rooms = rooms or {}
    bp = beacon_points(records or [])
    base = find_mistakes(list(points or []) + bp, positions or {}, rooms)
    robot = [p for p in list(points or []) + bp if isinstance(p, dict) and is_robot_point(p.get("label"))
             and isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float))]
    items = []
    for f in base["findings"]:
        if f["kind"] == "moved":
            sure = "high" if (f["rms_after"] <= 0.5 * f["rms_before"] and f["spots"] >= 2 * MIN_SPOTS) else "medium"
        else:
            sure = "medium"
        items.append({**f, "id": _fid(f["kind"], f["source"]), "group": "placement", "confidence": sure})
    flagged = {f["source"] for f in base["findings"]}
    trks = tracks(records or [])
    items += operation(robot, positions or {}, rooms, flagged)
    items += packets(robot, positions or {})
    items += doors(trks, rooms, barriers or [])
    items += mapping(trks, rooms)
    items += calibration(cal_points or [], robot, rooms)
    items.sort(key=lambda f: (SURE.get(f["confidence"], 3), GROUPS.index(f["group"]), f["id"]))
    return {**base, "found": items, "spots": len(robot), "cleans": len(trks)}


def finding_key(points: list[dict], records: list[dict] | None, barriers: list[dict] | None) -> tuple:
    """What found() depends on besides cache_key's: the Beacon records' ids and the walls."""
    recs = tuple(sorted(str(r.get("id")) for r in records or () if isinstance(r, dict)))
    bars = tuple(sorted((str(b.get("id")), str(b.get("material")), str(b.get("points_m"))) for b in barriers or ()
                        if isinstance(b, dict)))
    return recs, bars


# ── Answers: what an answer or Apply changes on the map (walls and a receiver's place), never calibration ──────────

def _project(pts: list, q) -> tuple[float, float]:
    """(arc length along the polyline to the point nearest q, its distance from q)."""
    best, run = (0.0, float("inf")), 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / L2))
        d = math.hypot(q[0] - a[0] - t * dx, q[1] - a[1] - t * dy)
        if d < best[1]:
            best = (run + t * math.sqrt(L2), d)
        run += math.sqrt(L2)
    return best


def _piece(pts: list, s0: float, s1: float) -> list[list[float]]:
    """The polyline between arc lengths s0 and s1."""
    out, run = [], 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        L = math.dist(a, b)
        lo, hi = max(s0, run), min(s1, run + L)
        if hi > lo or (L == 0 and s0 <= run <= s1):
            f0, f1 = ((lo - run) / L, (hi - run) / L) if L else (0.0, 0.0)
            p0 = [round(a[0] + (b[0] - a[0]) * f0, 3), round(a[1] + (b[1] - a[1]) * f0, 3)]
            p1 = [round(a[0] + (b[0] - a[0]) * f1, 3), round(a[1] + (b[1] - a[1]) * f1, 3)]
            if not out or out[-1] != p0:
                out.append(p0)
            out.append(p1)
        run += L
    return out if len(out) >= 2 and sum(math.dist(out[i], out[i + 1]) for i in range(len(out) - 1)) >= 0.05 else []


def _cut(b: dict, seg: list) -> list[dict] | None:
    """The barrier with the opening seg cut out of it (None when seg doesn't lie along it)."""
    pts = [list(map(float, p)) for p in b["points_m"]]
    s0, d0 = _project(pts, seg[0])
    s1, d1 = _project(pts, seg[1])
    if max(d0, d1) > 0.35:
        return None
    s0, s1 = min(s0, s1), max(s0, s1)
    total = sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    keep = {k: v for k, v in b.items() if k != "points_m"}
    fresh = {k: v for k, v in keep.items() if k != "id"}
    before, after = _piece(pts, 0.0, s0), _piece(pts, s1, total)
    if before and after:
        return [{**keep, "points_m": before}, {**fresh, "name": f"{b.get('name') or 'Wall'} (2)", "points_m": after}]
    return [{**keep, "points_m": before or after}] if (before or after) else []


def plan_answer(f: dict, answer: str, barriers: list[dict], rooms: dict) -> dict:
    """What an answer changes: {"set": barriers to store (new ones without an id), "remove": ids, "before": the
    barriers as they were (for Undo)}. Nothing for wall, merge and later: merging rooms is the owner's, in Mapping."""
    fl = str(f.get("floor_id") or "")
    here = [b for b in barriers or () if _barrier_ok(b, fl)]
    sets, removes, before = [], [], []
    seg = f.get("seg")
    if answer == "door_open" and seg:
        for b in here:
            if str(b.get("material") or "").lower() == "open":
                continue
            cut = _cut(b, seg)
            if cut is None:
                continue
            before.append(b)
            if not any(c.get("id") == b.get("id") for c in cut):
                removes.append(str(b.get("id")))
            sets += cut
    elif answer == "door_open" and f.get("kind") == "door_unused" and f.get("barrier", {}).get("id"):
        b = next((x for x in here if str(x.get("id")) == f["barrier"]["id"]), None)
        if b is not None and str(b.get("material") or "").lower() != "open":
            before.append(b)
            sets.append({**b, "material": "open", "attenuation_dbm": 0.0, "rail": "none"})
    elif answer == "door_closed" and f.get("kind") == "door_unused" and f.get("barrier", {}).get("id"):
        b = next((x for x in here if str(x.get("id")) == f["barrier"]["id"]), None)
        if b is not None and str(b.get("material") or "").lower() == "open" and not b.get("linked_entity_id"):
            before.append(b)
            sets.append({**b, "material": "custom", "attenuation_dbm": 6.0})
    elif answer == "door_closed" and seg:
        if not any(_seg_hit(seg[0], seg[1], b["points_m"]) or _cut(b, seg) is not None for b in here):
            sets.append({"name": "Door (robot)", "material": "custom", "attenuation_dbm": 6.0, "floor_id": fl,
                         "points_m": [list(seg[0]), list(seg[1])]})
    elif answer == "open_space" and len(f.get("rooms") or []) == 2:
        ga, gb = (rooms or {}).get(f["rooms"][0]), (rooms or {}).get(f["rooms"][1])
        if isinstance(ga, dict) and isinstance(gb, dict):
            for b in here:
                if str(b.get("material") or "").lower() == "open":
                    continue
                if all(depth_m(ga, p[0], p[1]) >= -0.4 and depth_m(gb, p[0], p[1]) >= -0.4 for p in b["points_m"]):
                    before.append(b)
                    sets.append({**b, "material": "open", "attenuation_dbm": 0.0, "rail": "none"})
    return {"set": sets, "remove": removes, "before": before}
