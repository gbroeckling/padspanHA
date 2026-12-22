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
                        the other set no worse by as much (fabric_judge.choose's rule). One candidate each, chosen
                        before the test: the house's own floor value where it has enough readings, else the prior.
                        In a fixed order: floor loss against today, then heights against what would be used without
                        them (floor loss in it where that is used), so what runs together was judged together
  stairs                a gate on time cannot be judged on spots one at a time. It is judged on the robovac's cleans
                        (the Beacon program's records: what PadSpan showed each poll and the floor the room vote
                        named, where the robovac truly was), replayed from what was shown, with the gate on top
                        against without; a clean recorded while the gate was in use is left out (its floors are the
                        gate's already). Both sides are counted:
                        the polls it puts on the true floor that were not (fixed), and the ones it holds on a wrong
                        floor that were right (held: a genuine change it held back). Polls come in long runs (one
                        wrong stretch is many polls in a row), so a clean is the unit: it is used only where
                        STAIRS_MIN_CLEANS cleans over STAIRS_MIN_DAYS days and STAIRS_MIN_POLLS polls are there, the
                        cleans it put more polls right in outnumber the ones it put more wrong in by more than chance
                        would (a sign test, one-sided, at STAIRS_SIGN_P: five to none at the least), and STAIRS_BETTER
                        more polls are right with it.
                        The robovac's tag is the only device whose true floor the house knows, so live the gate is
                        for now used only for devices of its class, floor (presence_coordinator). The test is made
                        again with each run of the radio model (cheap: a replay of the kept cleans)

Too few spots or polls to judge: not used, as floor_choice.py. No calibration point is changed anywhere here.

The rest is the few reads of Home Assistant's data these need (Inputs), the live objects the coordinator uses (Live),
and the opt-in report's counts (count, count_judged).
"""

from __future__ import annotations

import copy
import hashlib
import math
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
STAIRS_MIN_CLEANS = 5         # ...in this many cleans
STAIRS_MIN_DAYS = 3           # ...over this many days
STAIRS_SIGN_P = 0.05          # cleans it helps against cleans it hurts: a sign test at this
STAIRS_BETTER = 0.01          # ...and the share of the polls it must put right besides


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
        from .presence_rules import is_outdoor_floor  # noqa: PLC0415
        return sg.Stairs(self.pieces, self.stack, outdoor=is_outdoor_floor)

    def sig(self) -> str:
        """What the answers were worked out from beyond the radio model's own inputs (the receivers' places and heights,
        the walls: fabric_refresh's): "" with every choice off. With floor loss or heights on, the rooms' outlines,
        the floors' heights and their order too; with the stairs on, the floors' order (which floors a stair joins)."""
        if not self.on:
            return ""
        shape = repr((sorted((str(k), repr(v)) for k, v in (self.geometry or {}).items()), sorted(self.bases.items()),
                      sorted(self.stack.items()))) if {"floor_loss", "heights"} & set(self.on) else ""
        # The stairs only where a choice reads them (async_inputs reads the 3D file only then).
        stairs = sorted(repr((p.get("floor_id"), p.get("x_m"), p.get("y_m"), p.get("rotation"), p.get("recipe")))
                        for p in (self.pieces.values() if isinstance(self.pieces, dict) else self.pieces or ())
                        if isinstance(p, dict) and isinstance(p.get("recipe"), dict) and p["recipe"].get("kind") == "stairs"
                        ) if {"floor_loss", "stairs"} & set(self.on) else []
        meta = sorted((str(k), repr(sorted(v.items()))) for k, v in (self.room_meta or {}).items() if isinstance(v, dict))
        order = sorted(self.stack.items()) if "stairs" in self.on else []
        return hashlib.sha1(repr((self.on, stairs, meta, sorted(self.classes.items()), sorted(self.robots),
                                  self.carried_m, self.window_s, shape, order)).encode()).hexdigest()[:10]


addresses = dh.addresses     # an object's addresses, for Live.class_of (device_heights.addresses)


def robot_tags(hass) -> tuple[str, ...]:
    """Every robovac's tag (its walker's), upper case: a bare address (device_heights.names matches it to an object's
    key and addresses, as device_heights.find finds its object)."""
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
                     kind: str, inp: Inputs, before: dict) -> tuple[dict[str, Any], dict | None]:
    """The floors charged only where they are, at one value chosen before the test: this house's own
    (floor_loss.learn) where it has enough readings through a floor, else the prior. Used only where clearly better
    than today (before: fabric_judge.judge's answer for today, kind among its kinds). (answer, the test's own
    answer with it, for what is judged on top of it)."""
    slabs = inp.slabs()
    s = copy.copy(site)
    s.slabs = slabs
    vs = [v for v in rm.visits(points, excluded) if kind == "visits_robot" or not v["robot"]]
    learnt = fl.learn(vs, s)
    out: dict[str, Any] = {"use": False, "why": "too_few", "db": learnt["db"], "learnt": learnt["db"],
                           "from_fit": learnt["learnt"], "rows": learnt["rows"], "open": learnt["open"],
                           "holes": slabs.holes, "before": _scores(before, kind), "after": None}
    if fj.deciding(before) is None:
        return out, None
    s.slabs = slabs.with_db(float(learnt["db"]))
    res = fj.judge(points, s, room_at, readings=readings, excluded=excluded, kinds=(kind,))
    use, why = clearly_better(before, res, kind)
    out.update(use=use, why=why, after=_scores(res, kind))
    return out, res


def judge_heights(points: list[dict], site: Any, room_at: Callable, readings: list[dict], excluded: frozenset[str],
                  kind: str, inp: Inputs, before: dict) -> dict[str, Any]:
    """Rooms' raises and devices' height classes on top of site (what would be used without them), judged against
    before (the test's answer for that site) as judge_floor_loss is."""
    s = with_heights(site, inp.heights())
    out: dict[str, Any] = {"use": False, "why": "too_few", "raised": s.shape_heights.raised, "before": _scores(before, kind),
                           "after": None, "with_floor_loss": getattr(site, "slabs", None) is not None}
    if fj.deciding(before) is None:
        return out
    res = fj.judge(points, s, room_at, readings=readings, excluded=excluded, kinds=(kind,))
    use, why = clearly_better(before, res, kind)
    out.update(use=use, why=why, after=_scores(res, kind))
    return out


def with_heights(site: Any, heights: dh.Heights) -> Any:
    """The site with the heights in it: each receiver lifted by its room's raise."""
    s = copy.copy(site)
    s.shape_heights = heights
    s.abs_z = heights.receivers_z(site.abs_z, site.positions)
    return s


def stairs_polls(records: list[dict]) -> list[list[tuple[float, str, str, tuple[float, float] | None, str]]]:
    """The robovac's cleans as PadSpan showed them without the stairs gate: per clean, in time order, each poll's (time,
    floor shown, floor the room vote named ("" none), place, the floor the robovac truly was on). From the Beacon
    program's records (robot_beacon_store; a poll is robot_beacon._poll_into's list): the vote's floor is its tenth
    field, an older record's poll has none and gives the floor shown. A clean with any poll recorded while the gate was
    in use (its eleventh field) is left out: its floors are already the gate's."""
    by: dict[str, list] = {}
    gated: set[str] = set()
    for r in records or ():
        if not isinstance(r, dict):
            continue
        tr = r.get("truth") or {}
        t0 = (r.get("readings") or {}).get("t0") if isinstance(r.get("readings"), dict) else None
        if not isinstance(tr, dict) or not tr.get("floor_id") or not isinstance(t0, (int, float)):
            continue
        clean = str(r.get("outing") or r.get("id"))
        for p in r.get("polls") or ():
            if isinstance(p, (list, tuple)) and len(p) >= 4 and isinstance(p[0], (int, float)) and p[3]:
                if len(p) > 10 and p[10]:
                    gated.add(clean)
                xy = (float(p[1]), float(p[2])) if isinstance(p[1], (int, float)) and isinstance(p[2], (int, float)) else None
                vote = str(p[9] or "") if len(p) > 9 else str(p[3])
                by.setdefault(clean, []).append((float(t0) + float(p[0]), str(p[3]), vote, xy, str(tr["floor_id"])))
    return [sorted(v) for k, v in sorted(by.items()) if k not in gated]


def judge_stairs(cleans: list[list[tuple]], stairs: sg.Stairs, window_s: float) -> dict[str, Any]:
    """The gate on the robovac's cleans (stairs_polls), each replayed from what PadSpan showed at its first poll
    (stairs_gate.replay: the calls live positions make): {"use", "why", "polls", "cleans", "days", "before" (polls on
    the true floor as shown), "after" (with the gate), "fixed" (polls it put on the true floor that were not), "held"
    (polls it kept off the true floor that were on it: a genuine change held back), "helped" / "hurt" (cleans with
    more polls right / wrong with it), "crossings" (true floor changes in the cleans)}. The robovac's class is floor,
    the only class the gate is used for live."""
    n = a = b = fixed = held = helped = hurt = crossings = used = 0
    days: set[int] = set()
    for polls in cleans:
        if not polls:
            continue
        used += 1
        days.add(int(polls[0][0] // 86400))
        gated = sg.replay([(t, f, v, xy) for t, f, v, xy, _tf in polls], stairs, window_s, "floor")
        d = 0
        for i, ((_t, f, _v, _xy, tf), g) in enumerate(zip(polls, gated)):
            n += 1
            a += f == tf
            b += g == tf
            fixed += f != tf and g == tf
            held += f == tf and g != tf
            d += (g == tf) - (f == tf)
            crossings += i > 0 and tf != polls[i - 1][4]
        helped += d > 0
        hurt += d < 0
    out: dict[str, Any] = {"use": False, "why": "too_few", "polls": n, "cleans": used, "days": len(days), "before": a,
                           "after": b, "fixed": fixed, "held": held, "helped": helped, "hurt": hurt,
                           "crossings": crossings, "flights": len(stairs.flights)}
    if n < STAIRS_MIN_POLLS or used < STAIRS_MIN_CLEANS or len(days) < STAIRS_MIN_DAYS or not stairs.flights:
        return out
    better = sign_p(helped, hurt) <= STAIRS_SIGN_P and b - a >= STAIRS_BETTER * n
    out.update(use=better, why="better" if better else "kept")
    return out


def sign_p(helped: int, hurt: int) -> float:
    """How likely at least `helped` of helped + hurt cleans go one way by chance (each way even): 1 with none."""
    n = helped + hurt
    return sum(math.comb(n, k) for k in range(helped, n + 1)) / 2 ** n if n else 1.0


def judge_all(points: list[dict], site: Any, geometry: dict, readings: list[dict], excluded: frozenset[str], kind: str,
              inp: Inputs, before: dict, cleans: list | None = None,
              room_at: Callable | None = None) -> tuple[dict[str, Any], Any]:
    """Every choice switched on, judged: ({key: answer}, the site with the used ones in it, for the radio model and
    the floor choice made after it). room_at: the room lookup `before` was judged with (fabric_judge.rooms)."""
    room_at = room_at or fj.rooms(geometry)
    out: dict[str, Any] = {}
    used, base = site, before
    if "floor_loss" in inp.on:
        out["floor_loss"], res = judge_floor_loss(points, site, room_at, readings, excluded, kind, inp, before)
        if out["floor_loss"]["use"] and res is not None:
            used = copy.copy(used)
            used.slabs = inp.slabs(out["floor_loss"]["db"])
            base = res
    if "heights" in inp.on:
        # On top of the floor loss where that is used: what runs together is judged together.
        out["heights"] = judge_heights(points, used, room_at, readings, excluded, kind, inp, base)
        if out["heights"]["use"]:
            used = with_heights(used, inp.heights())
    if "stairs" in inp.on:
        out["stairs"] = judge_stairs(cleans or [], inp.stairs(), inp.window_s)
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

    def class_of(self, key: str | None, addrs: Any = ()) -> str:
        """A device's height class by its key and its object's addresses (addresses)."""
        hs_ = self.kinds or self.heights
        return hs_.class_of(key, addrs) if hs_ else dh.DEFAULT


def shaped(site: Any, live: Live | None) -> Any:
    """The solver's site with what positions use of the house's shape in it (live: the coordinator's), as live
    positions are solved; the site itself where nothing is used."""
    if live is None or (live.slabs is None and live.heights is None):
        return site
    s = with_heights(site, live.heights) if live.heights is not None else copy.copy(site)
    s.slabs = live.slabs
    return s


def in_site(live: Live | None) -> bool:
    """Whether positions solve with the house's shape in the site (floor loss or heights used): the radio model and
    the floor choice made with it ("shaped") hold then."""
    return live is not None and (live.slabs is not None or live.heights is not None)


def site_chosen(radio: dict | None, on: tuple) -> bool:
    """in_site by the stored answers, where no Live is at hand: floor loss or heights switched on (on: wanted) and
    chosen by the house's test, as live_of uses them."""
    r = radio or {}
    return any(k in on and isinstance(r.get(k), dict) and r[k].get("use") is True for k in ("floor_loss", "heights"))


def made_with(radio: dict | None, in_use: bool) -> dict:
    """The radio model positions solve with ({"rx", "level", "house"}): the one made with the house's shape
    ("shaped") while that is in use and one was made, else the one made without it."""
    r = radio or {}
    s = r.get("shaped")
    return s if in_use and isinstance(s, dict) and isinstance(s.get("rx"), dict) else r


def floors_answer(radio: dict | None, in_use: bool) -> dict:
    """The floor choice's answer (floor_choice.judge) for the site positions solve with: the one judged with the
    house's shape ("shaped") while that is in use, else the one judged without it ({} where none was judged)."""
    r = radio or {}
    f = (r.get("shaped") if in_use else r) or {}
    f = f.get("floors") if isinstance(f, dict) else None
    return f if isinstance(f, dict) else {}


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
