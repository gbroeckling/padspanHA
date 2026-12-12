# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The radio model: how far away each receiver's reading means (pure: no Home Assistant object, no I/O, no clock).

The owner, 2026-12-11: "Make sure we are not patching everywhere, and the we have a cohesive strategy around enhancing
the location fabric", and "You keep not using beacons that are portable properly". The fabric is layers, each made
from the ones before it: the map, the receivers' places, the points, THIS MODEL, the robot's room corrections. Live
positions are solved with the receivers' places and this model, so calibration only reaches them through it.

The older fit (CalibrationStore.fit_path_loss) is one line per receiver through every point at once. It got portable
beacons wrong twice, and on the owner's house 16 of 19 receivers had no usable line from 690 points:

  - Every beacon has its own strength. One line through a strong tag near a receiver and a weak one far away comes out
    flat or upside down. Here each SENDER has its own level, learned over every receiver at once, and a receiver adds
    only its own offset and slope.
  - A beacon that sat somewhere is ONE look at that place, not fifty: a pinned beacon adds a point every ten minutes.
    Here a VISIT is one sender at one spot, its readings the median of its points there, and it counts once. What a
    portable beacon heard while it sat there stays true of that place after it is carried on.

    reading = level(sender) + offset(receiver) - 10 * n(receiver) * log10(distance) - walls and floors between

Offsets lean on 0 and slopes on the house's own setting until there is data (OFFSET_LEAN, SLOPE_LEAN), so a receiver
with two readings is close to the default instead of thrown away.
"""

from __future__ import annotations

import hashlib
import math
import statistics
from typing import Any, Callable

from .calibration_store import is_beacon_auto_point, is_robot_point
from .room_walk import is_walk_point

CELL_M = 0.5                 # one spot
HEARD_SHARE = 0.3            # a receiver counts for a visit where this share of its points heard it
LEVEL_LEAN = 2.0             # readings' worth of the default level under each sender's own
OFFSET_LEAN = 3.0            # ...and of no offset under each receiver's
SLOPE_LEAN = 0.4             # ...and of the default slope (in summed squared log-distance)
N_MIN, N_MAX = 1.5, 4.5      # a slope a house can have (path_loss_by_source's own gate)
OFFSET_MAX = 15.0
ROUNDS = 12
MIN_VISITS = 8               # fewer than this say nothing about a house
MIN_SENDER = 4               # readings a sender's own level needs before it says how strong this house's tags are
AWAY_DB = 7.0                # a pinned beacon's readings this far from its spot's own: it was carried off
SLAB_DB = 10.0               # a floor between (the solver's own)


def stays_put(*names: Any) -> bool:
    """A TV, by the name TVs give themselves over Bluetooth ("[TV] Samsung ..."). Every other beacon is portable (the
    owner, 2026-12-11: "in general all beacons are portable, except the tv of course")."""
    return any("[TV]" in str(n or "") for n in names)


def visits(points: list[dict], excluded: frozenset[str] | set[str] = frozenset()) -> list[dict]:
    """The points as visits: one sender at one spot once, however many points it left there. Each: {"sender",
    "floor_id", "x_m", "y_m", "h" (tag height or None), "rx": {source: median reading}, "w", "ids" and "index" (its points'),
    "robot", "auto"}.
    A room walk's points are left out: they sit at the room's middle, not where they were heard."""
    by: dict[tuple, list[tuple[int, dict]]] = {}
    for i, p in enumerate(points or ()):
        if not isinstance(p, dict) or is_walk_point(p) or not isinstance(p.get("x_m"), (int, float)) \
                or not isinstance(p.get("y_m"), (int, float)):
            continue
        rob = is_robot_point(p.get("label"))
        # No device named: nothing says two such points are one sender's, so each is its own stay. The room is part of
        # the place: two sides of a wall are two spots.
        who = str(p.get("device_id") or "") or ("robot" if rob else f"?{i}")
        key = (who, rob, str(p.get("floor_id") or ""), round(p["x_m"] / CELL_M), round(p["y_m"] / CELL_M), str(p.get("room") or ""))
        by.setdefault(key, []).append((i, p))
    out = []
    for (who, rob, fl, _cx, _cy, _room), members in by.items():
        ps = [p for _i, p in members]
        heard: dict[str, list[float]] = {}
        for p in ps:
            for r in p.get("scanner_readings") or ():
                if isinstance(r, dict) and r.get("source") and r["source"] not in excluded \
                        and isinstance(r.get("mean_rssi"), (int, float)):
                    heard.setdefault(str(r["source"]), []).append(float(r["mean_rssi"]))
        rx = {s: statistics.median(v) for s, v in heard.items() if len(v) >= HEARD_SHARE * len(ps)}
        if not rx:
            continue
        hs = [float(p["device_height_m"]) for p in ps if isinstance(p.get("device_height_m"), (int, float))]
        # The robot's visits weigh what the owner's slider says. Everything else counts in full, however heavy it is in
        # the fingerprint match, or less where the owner said so (Cleanup's Count it less).
        ws = [float(p.get("weight") or 1.0) for p in ps]
        w = min(1.0, sum(ws) if rob else statistics.median(ws))
        out.append({"sender": "?" if who[0] == "?" else who, "floor_id": fl, "x_m": statistics.median(float(p["x_m"]) for p in ps),
                    "y_m": statistics.median(float(p["y_m"]) for p in ps), "h": hs[0] if hs else None, "rx": rx, "w": w,
                    "ids": [str(p.get("id")) for p in ps], "index": [i for i, _p in members], "robot": rob,
                    "auto": any(is_beacon_auto_point(p.get("label")) for p in ps)})
    return out


def merged(points: list[dict], copies_only: bool = False) -> list[dict]:
    """The points with each stay of a beacon at a spot as ONE point, its readings the medians, newest date and label:
    for the checks that look at points one by one (radio_check, vacuum_findings.cleanup_points). "ids": the points it
    stands for; its own "id" is the point's where it is one, else the stay's, the same however many copies come and go.
    A room walk's points stay as they are. copies_only: only a pinned beacon's own points are copies of each other
    (the fingerprint match: each point the owner took on purpose is a vote of its own there)."""
    points = [p for p in points or () if isinstance(p, dict)]
    alone = [p for p in points if is_walk_point(p) or (copies_only and not is_beacon_auto_point(p.get("label")))]
    out = [{**p, "ids": [str(p.get("id"))]} for p in alone]
    if alone:
        left = {id(p) for p in alone}
        points = [p for p in points if id(p) not in left]
    for v in visits(points):
        ps = [points[i] for i in v["index"]]
        if len(ps) == 1:
            out.append({**ps[0], "ids": [str(ps[0].get("id"))]})
            continue
        new = max(ps, key=lambda p: str(p.get("collected_at") or ""))
        key = hashlib.sha1(repr((v["sender"], v["robot"], v["floor_id"], round(v["x_m"] / CELL_M),
                                 round(v["y_m"] / CELL_M), str(new.get("room") or ""))).encode()).hexdigest()[:10]
        names = {str(r.get("source")): r.get("name") for p in ps for r in p.get("scanner_readings") or () if isinstance(r, dict)}
        # The robot's passes over a spot share its weight (vacuum_use.py), so together they weigh it; else the heaviest.
        ws = [float(p.get("weight") or 1.0) for p in ps]
        out.append({**new, "id": f"stay_{key}", "ids": v["ids"], "x_m": v["x_m"], "y_m": v["y_m"],
                    "weight": min(10.0, sum(ws)) if v["robot"] else max(ws), "scanner_readings": [
            {"source": s, "name": names.get(s) or s, "mean_rssi": r} for s, r in v["rx"].items()]})
    return out


def row(v: dict, src: str, site: Any) -> tuple[float, float] | None:
    """(log10 of the slant distance, the reading with the walls' and floors' loss put back), or None. site: the
    solver's own inputs (heldout.SpatialSite: the receivers' places and heights, the floors, the walls)."""
    pos = site.positions.get(src)
    if not pos:
        return None
    fl = v["floor_id"]
    d_sq = (v["x_m"] - pos[0]) ** 2 + (v["y_m"] - pos[1]) ** 2
    z, base = site.abs_z.get(src), site.floor_bases.get(fl)
    if z is not None and base is not None:
        d_sq += (z - (base + (v["h"] if v.get("h") is not None else site.dev_h))) ** 2
    if d_sq < 0.09:     # under 0.3 m
        return None
    if pos[2] == fl:
        from .presence_coordinator import _barrier_attenuation  # noqa: PLC0415
        loss = _barrier_attenuation(pos[0], pos[1], fl, v["x_m"], v["y_m"], fl, site.barriers) if site.barriers else 0.0
    else:
        a, b = site.stack_idx.get(pos[2]), site.stack_idx.get(fl)
        loss = SLAB_DB * (1 if a is None or b is None else abs(a - b))
    return 0.5 * math.log10(d_sq), float(v["rx"][src]) + loss


def terms(vs: list[dict], site: Any) -> list[list[tuple[str, float, float]]]:
    """Each visit's rows, (receiver, log distance, reading), worked out once: a fit without some visits reuses them."""
    out = []
    for v in vs:
        rows = []
        for src in v["rx"]:
            r = row(v, src, site)
            if r is not None:
                rows.append((src, r[0], r[1]))
        out.append(rows)
    return out


def cells(vs: list[dict], tm: list[list[tuple]], use: Callable[[int], bool] | None = None) -> dict[tuple[str, str], list[float]]:
    """(sender, receiver) -> [w, wx, wy, wxx, wxy, rows]: all a fit needs, so leaving a visit out is a subtraction."""
    out: dict[tuple[str, str], list[float]] = {}
    for i, v in enumerate(vs):
        if use is None or use(i):
            add(out, v, tm[i], 1.0)
    return out


def add(cs: dict, v: dict, rows: list[tuple], sign: float) -> None:
    w = v["w"] * sign
    for src, x, y in rows:
        c = cs.setdefault((v["sender"], src), [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        c[0] += w
        c[1] += w * x
        c[2] += w * y
        c[3] += w * x * x
        c[4] += w * x * y
        c[5] += sign


def solve(cs: dict[tuple[str, str], list[float]], site: Any) -> dict[str, Any]:
    """The model: {"rx": {source: (offset, n, rows)}, "level": {sender: dBm at 1 m}, "house": the usual
    strength of this house's tags}. Alternating least squares over the cells."""
    by_rx: dict[str, list[tuple[str, list[float]]]] = {}
    by_tx: dict[str, list[tuple[str, list[float]]]] = {}
    for (tx, rx), c in cs.items():
        if c[5] > 0.5 and c[0] > 1e-9:
            by_rx.setdefault(rx, []).append((tx, c))
            by_tx.setdefault(tx, []).append((rx, c))
    off = {rx: 0.0 for rx in by_rx}
    n = {rx: site.n_exp for rx in by_rx}
    level: dict[str, float] = {}
    for _ in range(ROUNDS):
        for tx, rows in by_tx.items():
            num = sum(c[2] - off[rx] * c[0] + 10.0 * n[rx] * c[1] for rx, c in rows)
            level[tx] = (num + LEVEL_LEAN * site.ref) / (sum(c[0] for _rx, c in rows) + LEVEL_LEAN)
        for rx, rows in by_rx.items():
            sw = sum(c[0] for _tx, c in rows)
            sx = sum(c[1] for _tx, c in rows)
            sy = sum(c[2] - level[tx] * c[0] for tx, c in rows)
            sxx = sum(c[3] for _tx, c in rows) - sx * sx / sw
            sxy = sum(c[4] - level[tx] * c[1] for tx, c in rows) - sx * sy / sw
            nn = (-sxy / 10.0 + SLOPE_LEAN * site.n_exp) / (max(0.0, sxx) + SLOPE_LEAN)
            n[rx] = max(N_MIN, min(N_MAX, nn))
            off[rx] = max(-OFFSET_MAX, min(OFFSET_MAX, (sy + 10.0 * n[rx] * sx) / (sw + OFFSET_LEAN)))
    known = {tx: round(v, 1) for tx, v in level.items() if sum(c[5] for _rx, c in by_tx[tx]) >= MIN_SENDER - 0.5}
    return {"rx": {rx: (round(off[rx], 1), round(n[rx], 2), int(round(sum(c[5] for _tx, c in rows)))) for rx, rows in by_rx.items()},
            "level": known, "house": round(statistics.median([*known.values(), site.ref, site.ref]), 1)}


def fits(model: dict | None) -> dict[str, tuple[float, float]]:
    """{receiver: (dBm at 1 m, n)} for a tag of the house's usual strength: what the solver uses."""
    return {rx: (round(model["house"] + v[0], 1), v[1]) for rx, v in model["rx"].items()} if model else {}


def at_spot(home: dict[str, float], now: dict[str, float], online: set[str]) -> bool | None:
    """Is a pinned beacon still where it was pinned, by what is heard of it now against what was heard there before?
    None: too little to say. Portable beacons get carried: what they hear elsewhere is no reading of their spot.
    Compared as the fingerprint match does (each side's mean over the shared receivers taken off, so a weaker battery
    or a pocket is not a move). Measured on the owner's house between cleans (2026-12-11): the same spot read twice
    was never AWAY_DB apart (594 pairs), spots 8 m or more apart were 93 % of the time."""
    there = set(home) & online
    shared = there & set(now)
    if len(there) < 3:
        return None
    if 2 * len(shared) < len(there):
        return False
    if len(shared) < 3:
        return None
    a, b = sum(home[s] for s in shared) / len(shared), sum(now[s] for s in shared) / len(shared)
    return math.sqrt(sum(((home[s] - a) - (now[s] - b)) ** 2 for s in shared) / len(shared)) <= AWAY_DB


def r_squared(vs: list[dict], tm: list[list[tuple]], model: dict, src: str) -> float:
    """How much of a receiver's readings the model explains, each sender's own strength taken off (0 to 1)."""
    off, n, _rows = model["rx"][src]
    ys, res = [], []
    for v, rows in zip(vs, tm):
        lv = model["level"].get(v["sender"], model["house"])
        for s, x, y in rows:
            if s == src:
                ys.append(y - lv)
                res.append(y - lv - off + 10.0 * n * x)
    if len(ys) < 3:
        return 0.0
    m = sum(ys) / len(ys)
    tot = sum((y - m) ** 2 for y in ys)
    return round(max(0.0, 1.0 - sum(r * r for r in res) / tot), 3) if tot > 1e-9 else 0.0
