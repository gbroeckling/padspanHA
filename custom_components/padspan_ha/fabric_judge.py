# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The one test of the location fabric: is it better? (pure: no Home Assistant object, no I/O, no clock).

The owner, 2026-12-11: "have a cohesive strategy around enhancing the location fabric ... make sure it's all cohesive".
Everything that changes calibration or receivers is judged here, the same way, on what PadSpan's live positions use:
the solver with the receivers' places, the walls and the radio model (heldout.SpatialSite.locate), on spots whose place
is known and which the model has not seen:

  own    the owner's spots: every visit (radio_model.visits) that is not the robot's. What a person carries, at the
         height they carry it, so this is the set that decides.
  robot  the robot's exact spots (its points, and the Beacon program's readings whether or not they went into
         calibration). At floor level, so on their own they decide only in a house with too few of the owner's.

A spot's visit is left out of the model with every visit of the same kind within HOLD_M of it, as heldout.py does.
A spot's loss is half its error (capped at ERR_CAP_M) and half whether the room is wrong; a set's is their mean, 0 best
and 1 worst: a steadier number to choose by than a median or a share of few spots, both shown beside it.

Kinds of radio model (radio_model.py has what "visits" is): "default" (no calibration: the settings' numbers), "lines"
(one line per receiver, CalibrationStore.fit_path_loss), "visits" and "visits_robot" (the robot's visits in it too).
choose() keeps the kind in use unless another is clearly better on the deciding set and not worse on the other.
"""

from __future__ import annotations

import math
import random
import statistics
from typing import Any, Callable

from . import radio_model as rm
from .heldout import HELDOUT_RADIUS_M, SpatialSite
from .quiet_errors import note as _quiet_error

KINDS = ("default", "lines", "visits", "visits_robot")
HOLD_M = HELDOUT_RADIUS_M
ERR_CAP_M = 10.0
MIN_RX = 3                   # the solver asks for three receivers
MAX_SPOTS = 150              # tested per set
OWN_MIN, ROBOT_MIN = 10, 20  # spots a set needs to say anything
MARGIN = 0.02                # clearly better (or worse): this much of the loss
_SEED = 1211


def _sample(ix: list[int]) -> list[int]:
    return sorted(random.Random(_SEED).sample(ix, MAX_SPOTS)) if len(ix) > MAX_SPOTS else ix


def spot_loss(err: float | None, room_ok: bool | None) -> float:
    """One spot's loss: its error alone where no room is drawn. Not placed at all is the worst there is."""
    e = 1.0 if err is None else min(err, ERR_CAP_M) / ERR_CAP_M
    return e if room_ok is None else 0.5 * e + (0.0 if room_ok else 0.5)


def score(rows: list[tuple[float | None, bool | None]]) -> dict[str, Any]:
    """A set's answer from its spots' (error in metres or None, room right or None where none is drawn)."""
    errs = [e for e, _r in rows if e is not None]
    rooms = [r for _e, r in rows if r is not None]
    return {"spots": len(rows), "median_m": round(statistics.median(errs), 2) if errs else None,
            "room_spots": len(rooms), "rooms_right": sum(1 for r in rooms if r),
            "loss": round(sum(spot_loss(e, r) for e, r in rows) / len(rows), 3) if rows else None}


def judge(points: list[dict], site: SpatialSite, room_at: Callable[[float, float, str], str], *,
          readings: list[dict] | None = None, kinds: tuple[str, ...] = KINDS,
          excluded: frozenset[str] = frozenset(), leave: frozenset[str] | set[str] = frozenset(),
          floor_of: Callable[[dict], str] | None = None,
          each: Callable[[str, dict, str, str, tuple[float, float] | None, str], None] | None = None,
          pick: Callable[[list[dict]], list[int]] | None = None) -> dict[str, dict[str, dict]]:
    """{"own": {kind: score}, "robot": {kind: score}}. points: calibration's; readings: the robot's spots that are not
    calibration points (vacuum_findings.beacon_points), tested only, never learnt from. leave: points never tested
    (the ones a change is about, so before and after are asked of the same spots).
    floor_of: the floor is guessed too, for the spot (a visit), and a place on a wrong floor is in no right room;
    without it the floor is taken as known. each: told every answer (the set, the visit, its true room, the floor the
    guess is on, the guess or None, the guess's room). pick: which of a set's visits are tested (their indexes), where
    a caller needs other than MAX_SPOTS of them at random (room_graph.judge: whole sittings)."""
    train = rm.visits(points, excluded)
    extra = [v for v in rm.visits(readings or [], excluded) if v["robot"]]
    tests = [(v, "robot" if v["robot"] else "own") for v in train + extra
             if v["floor_id"] != "__outside__" and not leave.intersection(v["ids"]) and sum(1 for s in v["rx"] if s in site.positions) >= MIN_RX]
    sets: dict[str, list[dict]] = {}
    for name in ("own", "robot"):
        vs = [v for v, n in tests if n == name]
        sets[name] = [vs[i] for i in (pick(vs) if pick else _sample(list(range(len(vs)))))]
    tm = rm.terms(train, site)
    cells = {"visits": rm.cells(train, tm, lambda i: not train[i]["robot"]), "visits_robot": rm.cells(train, tm)}
    usable = [p for p in points if isinstance(p.get("x_m"), (int, float)) and isinstance(p.get("y_m"), (int, float))]
    lines = site.fit_terms(usable, excluded) if "lines" in kinds else {}
    out: dict[str, dict[str, dict]] = {}
    for name, vs in sets.items():
        rows: dict[str, list] = {k: [] for k in kinds}
        for t in vs:
            fl = t["floor_id"]
            near = [i for i, v in enumerate(train) if v["robot"] == t["robot"] and v["floor_id"] == fl
                    and math.hypot(v["x_m"] - t["x_m"], v["y_m"] - t["y_m"]) <= HOLD_M]
            true_room = room_at(t["x_m"], t["y_m"], fl)
            on = floor_of(t) if floor_of else fl
            for k in kinds:
                got = site.locate(t["rx"], on, _fits(k, near, train, tm, cells, lines, usable, t, site), t.get("h"), t["sender"])
                room = room_at(*got, on) if got else ""
                if each:
                    each(name, t, true_room, on, got, room)
                if got is None:
                    rows[k].append((None, False if true_room else None))
                else:
                    rows[k].append((math.dist(got, (t["x_m"], t["y_m"])), (on == fl and room == true_room) if true_room else None))
        out[name] = {k: score(r) for k, r in rows.items()}
    return out


def _fits(kind: str, near: list[int], train: list[dict], tm: list, cells: dict, lines: dict, usable: list[dict],
          t: dict, site: SpatialSite) -> dict[str, tuple[float, float]]:
    if kind == "default":
        return {}
    if kind == "lines":
        out_idx = {j for j, p in enumerate(usable) if str(p.get("floor_id") or "") == t["floor_id"]
                   and rm.is_robot_point(p.get("label")) == t["robot"]
                   and math.hypot(p["x_m"] - t["x_m"], p["y_m"] - t["y_m"]) <= HOLD_M}
        return site.fits_without(lines, out_idx)
    cs = {k: list(c) for k, c in cells[kind].items()}
    for i in near:
        if kind == "visits_robot" or not train[i]["robot"]:
            rm.add(cs, train[i], tm[i], -1.0)
    return rm.fits(rm.solve(cs, site), site)


def deciding(res: dict[str, dict[str, dict]]) -> str | None:
    """The set that decides: the owner's spots, the robot's where those are too few, or None."""
    for name, least in (("own", OWN_MIN), ("robot", ROBOT_MIN)):
        any_k = next(iter((res.get(name) or {}).values()), None)
        if any_k and any_k["spots"] >= least:
            return name
    return None


def choose(res: dict[str, dict[str, dict]], current: str) -> tuple[str, str]:
    """(the kind to use, why): "too_few" (nothing to go on: as it was), "kept", or "better"."""
    by = deciding(res)
    if by is None or current not in res[by]:
        return current, "too_few"
    other = "robot" if by == "own" else None
    if other and (next(iter((res.get(other) or {}).values()), None) or {}).get("spots", 0) < ROBOT_MIN:
        other = None
    now = res[by][current]["loss"]
    for k in sorted(res[by], key=lambda k: (res[by][k]["loss"], KINDS.index(k))):
        if k == current or res[by][k]["loss"] > now - MARGIN:
            break
        if other and res[other][k]["loss"] > res[other][current]["loss"] + MARGIN:
            continue
        return k, "better"
    return current, "kept"


def rooms(geometry: dict, innermost: bool = False) -> Callable[[float, float, str], str]:
    """The room drawn at a place, the lookup the live guess uses (innermost: positioning_innermost_room's)."""
    from .model_store import room_from_geometry  # noqa: PLC0415

    def at(x: float, y: float, fl: str) -> str:
        try:
            return str(room_from_geometry(geometry, x, y, fl, innermost) or "")
        except Exception:  # noqa: BLE001 - a broken outline: no room there
            _quiet_error("fabric_judge:rooms")
            return ""
    return at


def moved_receivers(site: SpatialSite, to: dict[str, dict]) -> SpatialSite:
    """The same site with receivers at other places ({source: {"x_m", "y_m", "floor_id"}}), tried and never stored."""
    import copy  # noqa: PLC0415
    s = copy.copy(site)
    s.positions, s.abs_z = dict(site.positions), dict(site.abs_z)
    for src, t in to.items():
        old = s.positions.get(src)
        fl = str(t.get("floor_id") or (old[2] if old else ""))
        if old and src in s.abs_z and old[2] in s.floor_bases and fl in s.floor_bases:
            s.abs_z[src] += s.floor_bases[fl] - s.floor_bases[old[2]]
        s.positions[src] = (float(t["x_m"]), float(t["y_m"]), fl)
    return s


def compared(before: dict, after: dict, kind: str) -> dict | None:
    """A change's answer for the card: {"spots", "n" (of them with a room drawn), "before", "after" (in the right
    room), "worse"}, over both sets. worse: the deciding set's loss up by MARGIN, or either's
    by twice that. None with nothing to test on."""
    if deciding(before) is None:
        return None
    b, a = [before[s][kind] for s in ("own", "robot")], [after[s][kind] for s in ("own", "robot")]
    if not sum(x["spots"] for x in b):
        return None
    main = deciding(before)

    def up(s: str) -> float:
        return (after[s][kind]["loss"] or 0.0) - (before[s][kind]["loss"] or 0.0)
    return {"n": sum(x["room_spots"] for x in b), "before": sum(x["rooms_right"] for x in b),
            "after": sum(x["rooms_right"] for x in a), "spots": sum(x["spots"] for x in b),
            "worse": up(main) >= MARGIN or max(up("own"), up("robot")) >= 2 * MARGIN}
