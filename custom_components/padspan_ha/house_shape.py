# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""What the drawn house tells positioning, behind three Positioning Choices, each judged by the house's own test
before it is used (House mapping hard cases, builds 1, 2 and 4; the owner, 2026-12-21).

  positioning_floor_loss   floor loss only where a floor is, at this house's value (floor_loss.py)
  positioning_heights      rooms' raises and each device's height class in the solver's heights (device_heights.py)
  positioning_stairs       the stairs as the way between floors, a soft gate on a device's floor (stairs_gate.py)

All three are off by default. With one on, fabric_refresh.py asks this house's own test about it in the same run that
makes the radio model again, and the answer is kept beside the model ("floor_loss", "heights", "stairs" in the
calibration store's "radio"). Positions use a choice only where its answer is "better":

  floor_loss, heights   fabric_judge.judge on the house's spots held out with their neighbours, as the radio model's
                        kinds are judged; used only where the deciding set is clearly better (fabric_judge.MARGIN) and
                        the other set no worse by as much (fabric_judge.choose's rule)
  stairs                a gate on time cannot be judged on spots one at a time. It is judged on the robovac's cleans
                        (the Beacon program's records: what PadSpan showed each poll, where the robovac truly was):
                        its floors with the gate on top against without, used only where at least STAIRS_MIN_POLLS
                        polls say it puts the robovac on its true floor more often by STAIRS_BETTER of them

Too few spots or polls to judge: not used, as floor_choice.py. No calibration point is changed anywhere here.

The rest is the few reads of Home Assistant's data these need (Inputs), the live objects the coordinator uses (Live),
and the opt-in report's counts (count, count_judged).
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass, field
from typing import Any, Callable

from . import device_heights as dh
from . import fabric_judge as fj
from . import floor_loss as fl
from . import radio_model as rm
from . import stairs_gate as sg
from .quiet_errors import note as _quiet_error

SWITCHES: dict[str, str] = {"floor_loss": "positioning_floor_loss", "heights": "positioning_heights",
                            "stairs": "positioning_stairs"}
STAIRS_MIN_POLLS = 100        # robovac polls the gate's test needs
STAIRS_BETTER = 0.01          # ...and the share of them it must put right besides


def wanted(settings: dict | None) -> tuple[str, ...]:
    """The choices switched on (keys of SWITCHES)."""
    d = settings or {}
    return tuple(k for k, s in SWITCHES.items() if d.get(s) is True)


@dataclass
class Inputs:
    """What the three read of the house, copied once on the event loop."""
    geometry: dict
    room_meta: dict
    bases: dict
    stack: dict
    pieces: Any
    carried_m: float = 1.0
    classes: dict = field(default_factory=dict)
    robots: tuple = ()
    window_s: float = 40.0
    on: tuple = ()

    def slabs(self, db: float = fl.PRIOR_DB) -> fl.Slabs:
        from .presence_rules import is_outdoor_floor  # noqa: PLC0415
        return fl.Slabs(self.geometry, self.room_meta, self.bases, self.stack, self.pieces, db=db, outdoor=is_outdoor_floor)

    def heights(self) -> dh.Heights:
        gaps: dict[str, float] = {}
        for f, i in self.stack.items():
            up = [b for g, b in self.bases.items() if self.stack.get(g) == i + 1]
            if f in self.bases and up:
                gaps[f] = min(up) - self.bases[f]
        return dh.Heights(self.geometry, self.room_meta, self.carried_m, self.classes, self.robots, gaps)

    def stairs(self) -> sg.Stairs:
        return sg.Stairs(self.pieces, list(self.stack), self.stack)

    def sig(self) -> str:
        """What the answers were worked out from beyond the radio model's own inputs: "" with every choice off."""
        if not self.on:
            return ""
        # The stairs only where a choice reads them (async_inputs reads the 3D file only then).
        stairs = sorted(repr((p.get("floor_id"), p.get("x_m"), p.get("y_m"), p.get("rotation"), p.get("recipe")))
                        for p in (self.pieces.values() if isinstance(self.pieces, dict) else self.pieces or ())
                        if isinstance(p, dict) and isinstance(p.get("recipe"), dict) and p["recipe"].get("kind") == "stairs"
                        ) if {"floor_loss", "stairs"} & set(self.on) else []
        meta = sorted((str(k), repr(sorted(v.items()))) for k, v in (self.room_meta or {}).items() if isinstance(v, dict))
        return hashlib.sha1(repr((self.on, stairs, meta, sorted(self.classes.items()), sorted(self.robots),
                                  self.carried_m, self.window_s)).encode()).hexdigest()[:10]


def robot_tags(hass) -> tuple[str, ...]:
    """Every robovac's tag (its walker's), upper case."""
    try:
        from .robot_fleet import loaded  # noqa: PLC0415
        return tuple(sorted({str((vs.data.get("walker") or {}).get("tag") or "").strip().upper()
                             for vs in loaded(hass)} - {""}))
    except Exception:  # noqa: BLE001 - no robovac read: none
        _quiet_error("house_shape:robot_tags")
        return ()


async def async_inputs(hass, model: Any) -> Inputs | None:
    """The house as these read it, or None with every choice off (nothing is read then)."""
    from .const import DATA_SETTINGS, DOMAIN  # noqa: PLC0415
    from .presence_rules import room_change_delay_s  # noqa: PLC0415
    st = getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    on = wanted(st)
    if not on or model is None:
        return None
    pieces: Any = {}
    if "floor_loss" in on or "stairs" in on:
        from .house3d_store import async_get_store  # noqa: PLC0415
        try:
            pieces = dict(((await async_get_store(hass)).data or {}).get("pieces") or {})
        except Exception:  # noqa: BLE001 - a 3D file that can't be read: no stairs
            _quiet_error("house_shape:pieces")
            pieces = {}
    return Inputs(geometry=copy.deepcopy(model.room_geometry_m() or {}), room_meta=copy.deepcopy(model.room_meta() or {}),
                  bases=dict(model.floor_base_elevations_m() or {}), stack=dict(model.floor_stack_index() or {}),
                  pieces=pieces, carried_m=carried_m(st), classes=dh.clean(st.get("device_heights")), robots=robot_tags(hass),
                  window_s=room_change_delay_s(st), on=on)


def carried_m(st: dict) -> float:
    """The house's carry height (assumed_device_height_m), as the solver reads it."""
    try:
        return max(0.0, min(3.0, float(st.get("assumed_device_height_m", 1.0))))
    except (TypeError, ValueError):
        return 1.0


# ── the house's own test ──────────────────────────────────────────────────────

def _scores(res: dict, kind: str) -> dict:
    return {s: v.get(kind) for s, v in res.items()}


def clearly_better(before: dict, after: dict, kind: str) -> tuple[bool, str]:
    """(use, why) for one change judged on the same spots: "too_few" (nothing to decide on), "better" (the deciding
    set's loss down by fabric_judge.MARGIN and the other set's not up by as much), else "kept"."""
    by = fj.deciding(before)
    if by is None or kind not in before.get(by, {}) or kind not in after.get(by, {}):
        return False, "too_few"
    b, a = before[by][kind]["loss"], after[by][kind]["loss"]
    if a is None or b is None or a > b - fj.MARGIN:
        return False, "kept"
    other = "robot" if by == "own" else "own"
    ob, oa = (before.get(other) or {}).get(kind), (after.get(other) or {}).get(kind)
    least = fj.ROBOT_MIN if other == "robot" else fj.OWN_MIN
    if ob and oa and ob["spots"] >= least and (oa["loss"] or 0.0) > (ob["loss"] or 0.0) + fj.MARGIN:
        return False, "kept"
    return True, "better"


def judge_floor_loss(points: list[dict], site: Any, room_at: Callable, readings: list[dict], excluded: frozenset[str],
                     kind: str, inp: Inputs, before: dict) -> dict[str, Any]:
    """The floors charged only where they are: this house's value learnt (floor_loss.learn), then the holes at that
    value and at the old FLAT_DB each judged; the better of the two is the answer, used only where clearly better
    than today (before: fabric_judge.judge's answer for today, kind among its kinds)."""
    slabs = inp.slabs()
    s = copy.copy(site)
    s.slabs = slabs
    vs = [v for v in rm.visits(points, excluded) if kind == "visits_robot" or not v["robot"]]
    learnt = fl.learn(vs, s)
    out: dict[str, Any] = {"use": False, "why": "too_few", "db": learnt["db"], "learnt": learnt["db"],
                           "from_fit": learnt["learnt"], "rows": learnt["rows"], "open": learnt["open"],
                           "holes": slabs.holes, "before": _scores(before, kind), "after": None}
    if fj.deciding(before) is None:
        return out
    best: tuple[float, float, dict] | None = None
    for db in sorted({float(learnt["db"]), fl.FLAT_DB}):
        s.slabs = slabs.with_db(db)
        res = fj.judge(points, s, room_at, readings=readings, excluded=excluded, kinds=(kind,))
        by = fj.deciding(res) or "own"
        loss = (res.get(by) or {}).get(kind, {}).get("loss")
        if loss is not None and (best is None or loss < best[1]):
            best = (db, loss, res)
    if best is None:
        return out
    use, why = clearly_better(before, best[2], kind)
    out.update(use=use, why=why, db=best[0], after=_scores(best[2], kind))
    return out


def judge_heights(points: list[dict], site: Any, room_at: Callable, readings: list[dict], excluded: frozenset[str],
                  kind: str, inp: Inputs, before: dict) -> dict[str, Any]:
    """Rooms' raises and devices' height classes, judged as judge_floor_loss is."""
    s = with_heights(site, inp.heights())
    out: dict[str, Any] = {"use": False, "why": "too_few", "raised": s.heights.raised, "before": _scores(before, kind),
                           "after": None}
    if fj.deciding(before) is None:
        return out
    res = fj.judge(points, s, room_at, readings=readings, excluded=excluded, kinds=(kind,))
    use, why = clearly_better(before, res, kind)
    out.update(use=use, why=why, after=_scores(res, kind))
    return out


def with_heights(site: Any, heights: dh.Heights) -> Any:
    """The site with the heights in it: each receiver lifted by its room's raise."""
    s = copy.copy(site)
    s.heights = heights
    s.abs_z = heights.receivers_z(site.abs_z, site.positions)
    return s


def stairs_polls(records: list[dict]) -> list[list[tuple[float, str, tuple[float, float] | None, str]]]:
    """The robovac's cleans as PadSpan showed them: per clean, in time order, each poll's (time, floor shown, place,
    the floor the robovac truly was on). From the Beacon program's records (robot_beacon_store)."""
    by: dict[str, list] = {}
    for r in records or ():
        if not isinstance(r, dict):
            continue
        tr = r.get("truth") or {}
        t0 = (r.get("readings") or {}).get("t0") if isinstance(r.get("readings"), dict) else None
        if not isinstance(tr, dict) or not tr.get("floor_id") or not isinstance(t0, (int, float)):
            continue
        for p in r.get("polls") or ():
            if isinstance(p, (list, tuple)) and len(p) >= 4 and isinstance(p[0], (int, float)) and p[3]:
                xy = (float(p[1]), float(p[2])) if isinstance(p[1], (int, float)) and isinstance(p[2], (int, float)) else None
                by.setdefault(str(r.get("outing") or r.get("id")), []).append((float(t0) + float(p[0]), str(p[3]), xy, str(tr["floor_id"])))
    return [sorted(v) for _k, v in sorted(by.items())]


def judge_stairs(cleans: list[list[tuple]], stairs: sg.Stairs, window_s: float) -> dict[str, Any]:
    """The gate on the robovac's cleans: {"use", "why", "polls", "before" (on the true floor as shown), "after" (with
    the gate)}. The robovac's class is floor: the gate's strict side is what is tested."""
    n = a = b = 0
    for polls in cleans:
        if not polls:
            continue
        gated = sg.replay([(t, f, xy) for t, f, xy, _tf in polls], stairs, window_s, "floor", start=polls[0][3])
        for (_t, f, _xy, tf), g in zip(polls, gated):
            n += 1
            a += f == tf
            b += g == tf
    out: dict[str, Any] = {"use": False, "why": "too_few", "polls": n, "before": a, "after": b,
                           "flights": len(stairs.flights)}
    if n < STAIRS_MIN_POLLS or not stairs.flights:
        return out
    better = b - a >= STAIRS_BETTER * n
    out.update(use=better, why="better" if better else "kept")
    return out


def judge_all(points: list[dict], site: Any, geometry: dict, readings: list[dict], excluded: frozenset[str], kind: str,
              inp: Inputs, before: dict, cleans: list | None = None) -> tuple[dict[str, Any], Any]:
    """Every choice switched on, judged: ({key: answer}, the site with the used ones in it, for the radio model and
    the floor choice made after it)."""
    room_at = fj.rooms(geometry)
    out: dict[str, Any] = {}
    used = site
    if "floor_loss" in inp.on:
        out["floor_loss"] = judge_floor_loss(points, site, room_at, readings, excluded, kind, inp, before)
    if "heights" in inp.on:
        out["heights"] = judge_heights(points, site, room_at, readings, excluded, kind, inp, before)
    if "stairs" in inp.on:
        out["stairs"] = judge_stairs(cleans or [], inp.stairs(), inp.window_s)
    if (out.get("floor_loss") or {}).get("use"):
        used = copy.copy(used)
        used.slabs = inp.slabs(out["floor_loss"]["db"])
    if (out.get("heights") or {}).get("use"):
        used = with_heights(used, inp.heights())
    return out, used


# ── live ──────────────────────────────────────────────────────────────────────

@dataclass
class Live:
    """What positions use now, of the three: each None where its choice is off or its answer not "better"."""
    slabs: fl.Slabs | None = None
    heights: dh.Heights | None = None
    stairs: sg.Stairs | None = None
    window_s: float = 40.0
    kinds: dh.Heights | None = None     # each device's height class, for the stairs gate (a robovac climbs none)

    @property
    def any(self) -> bool:
        return self.slabs is not None or self.heights is not None or self.stairs is not None

    def class_of(self, key: str | None) -> str:
        return (self.kinds or self.heights).class_of(key) if (self.kinds or self.heights) else dh.DEFAULT


def shaped(site: Any, live: Live | None) -> Any:
    """The solver's site with what positions use of the house's shape in it (live: the coordinator's), as live
    positions are solved; the site itself where nothing is used."""
    if live is None or (live.slabs is None and live.heights is None):
        return site
    s = with_heights(site, live.heights) if live.heights is not None else copy.copy(site)
    s.slabs = live.slabs
    return s


def live_of(inp: Inputs | None, radio: dict | None) -> Live | None:
    """The live objects from the house and its test's answers, or None where nothing is used."""
    if inp is None:
        return None
    r = radio or {}
    out = Live(window_s=inp.window_s)
    ans = r.get("floor_loss") if isinstance(r.get("floor_loss"), dict) else {}
    if "floor_loss" in inp.on and ans.get("use") is True:
        out.slabs = inp.slabs(float(ans.get("db") or fl.PRIOR_DB))
    ans = r.get("heights") if isinstance(r.get("heights"), dict) else {}
    if "heights" in inp.on and ans.get("use") is True:
        out.heights = inp.heights()
    ans = r.get("stairs") if isinstance(r.get("stairs"), dict) else {}
    if "stairs" in inp.on and ans.get("use") is True:
        st = inp.stairs()
        out.stairs = st if st.flights else None
        out.kinds = inp.heights()
    return out if out.any else None


# ── the opt-in report (telemetry.HOUSE_SHAPE_EVENTS) ──────────────────────────

def _rooms_band(before: dict | None, after: dict | None) -> str | None:
    """How the deciding set's rooms-right share moved, in bands: down, same (within 2 points), up."""
    by = fj.deciding({k: {"x": v} for k, v in (before or {}).items() if isinstance(v, dict)})
    b, a = (before or {}).get(by or ""), (after or {}).get(by or "")
    if not b or not a or not b.get("room_spots") or not a.get("room_spots"):
        return None
    d = 100.0 * (a["rooms_right"] / a["room_spots"] - b["rooms_right"] / b["room_spots"])
    return "down" if d < -2.0 else "up" if d > 2.0 else "same"


def _db_band(db: float) -> str:
    return "lt4" if db < 4 else "4_7" if db < 7 else "7_10" if db < 10 else "ge10"


# Every word the report can get from here, written out (telemetry.HOUSE_SHAPE_EVENTS; never built from data).
_JUDGED_WORDS: dict[tuple[str, str], str] = {
    ("floor_loss", "better"): "floor_loss:better", ("floor_loss", "kept"): "floor_loss:kept",
    ("floor_loss", "too_few"): "floor_loss:too_few", ("floor_loss", "down"): "floor_loss:rooms_down",
    ("floor_loss", "same"): "floor_loss:rooms_same", ("floor_loss", "up"): "floor_loss:rooms_up",
    ("floor_loss", "lt4"): "floor_loss:db_lt4", ("floor_loss", "4_7"): "floor_loss:db_4_7",
    ("floor_loss", "7_10"): "floor_loss:db_7_10", ("floor_loss", "ge10"): "floor_loss:db_ge10",
    ("heights", "better"): "heights:better", ("heights", "kept"): "heights:kept", ("heights", "too_few"): "heights:too_few",
    ("heights", "down"): "heights:rooms_down", ("heights", "same"): "heights:rooms_same", ("heights", "up"): "heights:rooms_up",
    ("stairs", "better"): "stairs:better", ("stairs", "kept"): "stairs:kept", ("stairs", "too_few"): "stairs:too_few",
    ("stairs", "down"): "stairs:robovac_down", ("stairs", "same"): "stairs:robovac_same", ("stairs", "up"): "stairs:robovac_up",
}
_GATE_WORDS: dict[str, str] = {"held": "stairs:held", "stairs": "stairs:at_stairs", "lasting": "stairs:lasting"}


def count_judged(hass, got: dict) -> None:
    """What the house's own test said of each choice switched on, once a day each: its answer, the deciding set's
    rooms right moved down, the same or up, and (floor loss) the value in bands. Never a score, a floor or a room."""
    from . import vacuum_import as vi  # noqa: PLC0415
    for key in SWITCHES:
        ans = got.get(key)
        if not isinstance(ans, dict) or ans.get("why") not in ("better", "kept", "too_few"):
            continue
        words = [ans["why"]]
        if key == "stairs":
            if ans.get("polls"):
                d = (ans["after"] - ans["before"]) / ans["polls"]
                words.append("up" if d > 0.005 else "down" if d < -0.005 else "same")
        else:
            band = _rooms_band(ans.get("before"), ans.get("after"))
            if band:
                words.append(band)
            if key == "floor_loss" and ans.get("why") != "too_few":
                words.append(_db_band(float(ans.get("db") or 0.0)))
        for w in words:
            event = _JUDGED_WORDS[(key, w)]
            vi.count_event_daily(hass, event)


def count(hass, did: list[str]) -> None:
    """The stairs gate's decisions since the last poll's count (stairs_gate.allows' words but no_stairs)."""
    if not did:
        return
    from .telemetry import bump  # noqa: PLC0415
    for w, event in _GATE_WORDS.items():
        if w in did:
            bump(hass, event, did.count(w))
