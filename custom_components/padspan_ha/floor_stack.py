# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Floor stacking: do the house's floors sit over one another as they do in the house? (Research "House mapping hard
cases", build 10: "The void and slab maths assumes the floors line up. Wi-Fi tools align floors on stairwells and
corners.")

Each floor's plans are lined up on their own, so an upper floor can sit a little off the one below and nothing says so.
For each pair of indoor floors, the lower and the one above it (scan_history.floor_order), one method asks every kind
of evidence the house holds the same question, where do the upper floor's walls lie best on the lower floor's (a turn
and a shift: scan_history.fit_lines), and each says where:
  scan      a room scan of several storeys (its record's other_storeys): one capture holds both floors in one frame, so
            its other storey's walls, placed through the drawn storey's own placement, are where that floor's walls ARE.
            The strongest evidence: it is a measurement.
  stairs    a stairwell drawn as a room on both floors (a room named for stairs: the 3D import's own stair words): the
            same hole in both slabs, the line-up Wi-Fi planning tools use (Ekahau, Hamina).
  outline   the floors' outside walls (each room edge with a room on one side and none on the other): an upper floor
            stands on the walls below wherever it doesn't overhang or step back.
A source speaks only when enough of the upper floor's lines lie on the lower floor's once lined up (SUPPORT); it calls
the floors offset when that move shifts some of the upper floor's lines by at least a wall's thickness (SHIFT_SAID_M)
and lays on at least half of what lay off (GAIN), else lined up. The pair's answer is the strongest source
that spoke (scan, then stairs, then outline), and the others are said beside it, a disagreement plainly.

Nothing changes on its own. "Move <floor>" (the owner's press) moves the upper floor as a whole by the suggested turn and
shift, after a backup: every plan on it (its placement, so each picture moves with it) and everything stored on that
floor in metres (rooms, receivers, lights and sensors, fixed beacons, signal walls, sub-zones, calibration points, the
3D house's furniture, stairs and drawn doors). The robovac's map and the points the robovac recorded stay where they are,
as a scan's correction leaves them (scan_correct.py: they came from the robovac's own map through its link) and the card
says so. A ledger (model store "floor_stack_moves") keeps every record as it was; Undo puts each back while it is still
as the move left it, and is refused once a plan of the floor has been moved again. A doubtful suggestion (sources that
disagree, or the outline alone with little support) is said, and the move asks for a second press (accept_warning):
gates inform, they don't block. The usage report counts each in words only (telemetry.FLOOR_STACK_EVENTS).
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from . import plan_carry as PC
from . import roomplan_import as RP
from . import scan_history as SH
from .const import (CALIBRATION_STORE_KEY, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY, HOUSE3D_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY,
                    NOT_LOADED_MESSAGE, SUBZONES_STORE_KEY)
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

LEDGER = "floor_stack_moves"
SOURCES: tuple[str, ...] = ("scan", "stairs", "outline")    # strongest first
SUPPORT = 0.5          # a source speaks when at least half of the upper floor's lines lie on the lower floor's, lined up
GAIN = 0.5             # ...and calls them off only where the move lays on at least half of what lay off: lines that only
                       # slide along themselves (a floor of walls running one way) gain nothing, a real offset gains it all
SHIFT_SAID_M = 0.15    # a move shifting some of the upper floor's lines this much or more is an offset: a wall's thickness
                       # (a 2x4 stud wall with its boards, 0.12-0.15 m); less is within the drawing's own precision
AGREE_M = 0.3          # two sources whose moves put the upper floor this close (at its farthest line) agree
EDGE_PROBE_M = 0.4     # an edge is an outside wall when this far out from it is no room: rooms traced inside their walls
                       # leave a gap of a wall's thickness (up to about 0.3 m) between them, which is not outside
FIT_TURN = math.radians(5)
FIT_SHIFT_M = 2.0
_LOCK = "floor_stack_lock"


class Refused(SH.Refused):
    pass


# ══ The check (pure) ═══════════════════════════════════════════════════════════
def _inside_any(p: tuple[float, float], polys: list, boxes: list) -> bool:
    return any(b[0] <= p[0] <= b[1] and b[2] <= p[1] <= b[3] and RP._inside(list(p), P) for P, b in zip(polys, boxes))  # noqa: SLF001


def outside_walls(polys: list, step: float = 0.1) -> list[list[list[float]]]:
    """Pure. A floor's outside walls: the runs of its rooms' edges with a room on one side (EDGE_PROBE_M in) and none
    on the other, as lines."""
    polys = [[[float(p[0]), float(p[1])] for p in P] for P in polys if len(P) >= 3]
    boxes = RP._boxes(polys)  # noqa: SLF001
    out = []
    for P in polys:
        for i in range(len(P)):
            a, b = P[i - 1], P[i]
            ux, uy, ln = SH._unit(a, b)  # noqa: SLF001
            if ln < 0.3:
                continue
            k = max(1, int(ln / step))
            run: list | None = None
            for j in range(k + 1):
                t = ln * j / k
                p = (a[0] + ux * t, a[1] + uy * t)
                left = _inside_any((p[0] - uy * EDGE_PROBE_M, p[1] + ux * EDGE_PROBE_M), polys, boxes)
                right = _inside_any((p[0] + uy * EDGE_PROBE_M, p[1] - ux * EDGE_PROBE_M), polys, boxes)
                if left != right:
                    run = [run[0] if run else list(p), list(p)]
                    continue
                if run and math.dist(run[0], run[1]) >= 0.3:
                    out.append(run)
                run = None
            if run and math.dist(run[0], run[1]) >= 0.3:
                out.append(run)
    return out


def _edges(polys: list) -> list[list[list[float]]]:
    return [[list(P[i - 1][:2]), list(P[i][:2])] for P in polys if len(P) >= 3 for i in range(len(P))]


def _reach(lines: list, turn: float, about: Any, shift: Any) -> float:
    """How far a move shifts the farthest of these lines' ends."""
    return max((math.dist(p, SH.moved(p, turn, tuple(about), tuple(shift))) for q in lines for p in q), default=0.0)


def judge(fixed: list, moving: list) -> dict[str, Any] | None:
    """Pure. One source's say: where `moving` lines lie best on `fixed` ones. {verdict, turn, about, shift (that move),
    moves_m (how far it shifts the farthest moving line), score, before}; None with nothing to fit. Its verdict:
      unsure    fewer than SUPPORT of the moving lines lie on the fixed ones even lined up: they don't share enough to tell
      lined_up  the move shifts no line by SHIFT_SAID_M, or lays on less than GAIN of what lay off: lines that run one
                way can slide along themselves, and that is no offset
      offset    the move shifts lines by SHIFT_SAID_M or more and lays on at least GAIN of what lay off."""
    fit = SH.fit_lines(fixed, moving, turn_max=FIT_TURN, shift_max=FIT_SHIFT_M)
    if fit is None:
        return None
    turn, about, shift = fit["turn"], fit["about"], fit["shift"]
    moves = _reach(moving, turn, about, shift)
    out = {"score": fit["score"], "before": fit["before"], "moves_m": round(moves, 2), "about": about}
    if fit["score"] < SUPPORT:
        return {**out, "verdict": "unsure", "turn": 0.0, "shift": [0.0, 0.0]}
    if moves < SHIFT_SAID_M or fit["score"] - fit["before"] < GAIN * max(1e-9, 1.0 - fit["before"]):
        return {**out, "verdict": "lined_up" if fit["before"] >= SUPPORT else "unsure", "turn": 0.0, "shift": [0.0, 0.0]}
    return {**out, "verdict": "offset", "turn": turn, "shift": shift}


def _inverse(turn: float, about: Any, shift: Any) -> tuple[float, list[float], list[float]]:
    """The move undoing (turn about `about`, then shift): turn back about where `about` went."""
    to = [about[0] + shift[0], about[1] + shift[1]]
    return -turn, to, [-shift[0], -shift[1]]


def check_pair(lower: dict[str, Any], upper: dict[str, Any]) -> dict[str, Any]:
    """Pure. One pair of floors. Each floor: {rooms: [outlines] (indoor), stairwells: [outlines], scans: [{walls (this
    floor's own, metres), other: {floor_id: walls of that floor, placed through this floor's scan}}]}. {sources: {name:
    say}, verdict, source (the one that decides), suggest {turn, about, shift} for the upper floor, disagree}."""
    says: dict[str, Any] = {}
    # A scan of both storeys: drawn on the lower floor, its upper storey's walls onto the upper floor's rooms (the upper
    # floor is off by that move: its correction is the inverse); drawn on the upper floor, its lower storey's walls onto
    # the lower floor's rooms (the upper floor must move the same way the lower floor's walls are found to lie).
    scan = None
    for sc in lower.get("scans") or []:
        walls = (sc.get("other") or {}).get(upper["id"])
        if walls and upper.get("rooms"):
            j = judge(_edges(upper["rooms"]), walls)
            if j and j["verdict"] == "offset":
                t, a, s = _inverse(j["turn"], j["about"], j["shift"])
                j.update(turn=t, about=a, shift=s)
            scan = scan or j
    for sc in upper.get("scans") or []:
        walls = (sc.get("other") or {}).get(lower["id"])
        if walls and lower.get("rooms") and scan is None:
            scan = judge(_edges(lower["rooms"]), walls)
    if scan:
        says["scan"] = scan
    if lower.get("stairwells") and upper.get("stairwells"):
        j = judge(_edges(lower["stairwells"]), _edges(upper["stairwells"]))
        if j:
            says["stairs"] = j
    if lower.get("rooms") and upper.get("rooms"):
        j = judge(outside_walls(lower["rooms"]), outside_walls(upper["rooms"]))
        if j:
            says["outline"] = j
    deciding = next((k for k in SOURCES if k in says and says[k]["verdict"] != "unsure"), None)
    out: dict[str, Any] = {"lower": lower["id"], "upper": upper["id"], "sources": says,
                           "verdict": says[deciding]["verdict"] if deciding else ("unsure" if says else "no_evidence"), "source": deciding}
    if deciding:
        d = says[deciding]
        others = [k for k in SOURCES if k != deciding and k in says and says[k]["verdict"] != "unsure"]
        lines = _edges(upper.get("rooms") or [])
        far = lambda s: max((math.dist(SH.moved(p, d["turn"], tuple(d["about"]), tuple(d["shift"])),  # noqa: E731
                                       SH.moved(p, s["turn"], tuple(s["about"]), tuple(s["shift"]))) for q in lines for p in q), default=0.0)
        out["disagree"] = [k for k in others if far(says[k]) > AGREE_M]
        if d["verdict"] == "offset":
            out["suggest"] = {"turn": d["turn"], "about": d["about"], "shift": d["shift"], "moves_m": round(_reach(lines, d["turn"], d["about"], d["shift"]), 2)}
    return out


# ══ The house ══════════════════════════════════════════════════════════════════
def _stores(hass: HomeAssistant) -> dict[str, Any]:
    from .scan_correct import _stores as stores  # noqa: PLC0415 — the same stores by the same names as a scan's correction
    return stores(hass)


def _is_stairwell(name: str) -> bool:
    from .ws_house3d_import import _word_kind, words_of  # noqa: PLC0415 — the 3D import's own stair words
    return any(_word_kind(w) == "stairs" for w in words_of(name))


def floors_for_check(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Each indoor floor, bottom-up, as check_pair reads it."""
    from .presence_rules import outdoor_kind  # noqa: PLC0415
    st = _stores(hass)
    mdl = st["model"]
    order = SH.floor_order(hass)
    meta = mdl.room_meta() or {}
    every = SH.records(hass)
    ids = [f["id"] for f in order]
    out = []
    for f in order:
        rooms, wells = [], []
        for name, g in (mdl.room_geometry_m() or {}).items():
            pts = g.get("points_m") if isinstance(g, dict) else None
            if str((g or {}).get("floor_id") or DEFAULT_FLOOR_ID) != f["id"] or not isinstance(pts, list) or len(pts) < 3:
                continue
            if outdoor_kind(name, f["id"], (meta.get(name) or {}).get("space")) != "indoor":
                continue
            P = [[float(p[0]), float(p[1])] for p in pts]
            rooms.append(P)
            if _is_stairwell(name):
                wells.append(P)
        scans = []
        for rec in every:
            if rec.get("floor_id") != f["id"] or not rec.get("other_storeys") or not rec.get("level"):
                continue
            t = SH._where(mdl, rec)  # noqa: SLF001
            other: dict[str, list] = {}
            for o in rec["other_storeys"]:
                i = ids.index(f["id"]) + int(o.get("n") or 0) - int(rec["level"].get("n") or 0)
                if 0 <= i < len(ids) and i != ids.index(f["id"]):
                    other[ids[i]] = SH._lines_m(rec, t, source=o.get("walls") or [])  # noqa: SLF001
            if other:
                scans.append({"map_id": rec.get("map_id"), "other": other})
        out.append({"id": f["id"], "name": f["name"], "rooms": rooms, "stairwells": wells, "scans": scans})
    return out


def check(hass: HomeAssistant) -> dict[str, Any]:
    """The check for every pair of floors: {ok, pairs [{lower, upper, lower_name, upper_name, verdict, source, sources
    {name: {verdict, moves_m, score}}, suggest {shift_m, turn_deg, moves_m}, disagree}], moved {floor_id: {at}}}."""
    st = _stores(hass)
    if st["model"] is None or st["maps"] is None:
        raise Refused("not_loaded", NOT_LOADED_MESSAGE)
    floors = floors_for_check(hass)
    led = st["model"].data.get(LEDGER) if isinstance(st["model"].data.get(LEDGER), dict) else {}
    pairs = []
    for lo, up in zip(floors, floors[1:]):
        p = check_pair(lo, up)
        row = {"lower": lo["id"], "upper": up["id"], "lower_name": lo["name"], "upper_name": up["name"], "verdict": p["verdict"],
               "source": p["source"], "disagree": p.get("disagree") or [],
               "sources": {k: {x: v[x] for x in ("verdict", "moves_m", "score", "before")} for k, v in p["sources"].items()},
               "missing": [k for k in SOURCES if k not in p["sources"]]}
        if p.get("suggest"):
            s = p["suggest"]
            row["suggest"] = {"shift_m": [round(s["shift"][0], 2), round(s["shift"][1], 2)], "turn_deg": round(math.degrees(s["turn"]), 2),
                              "moves_m": s["moves_m"]}
        pairs.append(row)
    return {"ok": True, "pairs": pairs, "moved": {k: {"at": v.get("at"), "lower": v.get("lower")} for k, v in led.items() if isinstance(v, dict)}}


# ══ Move a floor, and its Undo ═════════════════════════════════════════════════
def _robovac(hass: HomeAssistant, ms: Any) -> set[str]:
    from .scan_correct import _robovac_maps  # noqa: PLC0415 — the one rule for which plans are a robovac's map
    return _robovac_maps(hass, ms)


def _what_moves(hass: HomeAssistant, floor: str, move: tuple) -> dict[str, Any]:
    """Everything on the floor and where the move puts it, in plan_carry's shape, and the plans it carries."""
    from .calibration_store import ROBOT_LABEL  # noqa: PLC0415
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    on = lambda v: isinstance(v, dict) and str(v.get("floor_id") or DEFAULT_FLOOR_ID) == floor  # noqa: E731
    mv = lambda p: SH.moved(p, *move)  # noqa: E731
    robo = _robovac(hass, ms)
    plans = [m for m in ms.list_maps() if isinstance(m, dict) and str(m.get("floor_id") or DEFAULT_FLOOR_ID) == floor and m.get("id") not in robo
             and fabric_truth.placement_is_readable(mdl.map_transform(m["id"]))]
    out: dict[str, Any] = {"map_id": plans[0]["id"] if plans else "", "name": "", "floor_id": floor, "at": None, "points_hand": 0, "shift_m": 0.0,
                           **{k: {} for k in (*PC.KINDS, *PC.MORE_KINDS)}}
    circles: dict[str, dict] = {}
    for name, g in (mdl.room_geometry_m() or {}).items():
        if on(g) and isinstance(g.get("points_m"), list) and len(g["points_m"]) >= 3:
            out["rooms"][name] = [mv(p) for p in g["points_m"]]
        elif on(g) and g.get("type") == "circle" and g.get("cx_m") is not None and g.get("cy_m") is not None:
            x, y = mv((g["cx_m"], g["cy_m"]))                # a room drawn as a circle: its middle moves, its size stays
            circles[name] = {"type": "circle", "cx_m": x, "cy_m": y, "r_m": g.get("r_m")}
    for src, v in (mdl.scanner_positions_m() or {}).items():
        if on(v) and v.get("x_m") is not None and v.get("y_m") is not None:
            out["receivers"][src] = mv((v["x_m"], v["y_m"]))
    for eid, v in (mdl.light_positions_m() or {}).items():
        if on(v) and v.get("x_m") is not None and v.get("y_m") is not None:
            out["devices"][eid] = mv((v["x_m"], v["y_m"]))
    for b in mdl.rf_barriers_m() or []:
        if on(b) and b.get("id") and len(b.get("points_m") or []) >= 2:
            out["walls"][str(b["id"])] = [mv(p) for p in b["points_m"]]
    for key, v in (mdl.beacon_positions_m() or {}).items():
        if on(v) and v.get("x_m") is not None and v.get("y_m") is not None:
            out["beacons"][key] = [mv((v["x_m"], v["y_m"]))]
    for zid, z in PC._zones(hass).items():  # noqa: SLF001
        pts = PC._zone_points(z)  # noqa: SLF001
        if pts and on(z):
            out["zones"][zid] = [mv(p) for p in pts]
    robo_points = 0
    for p in ((getattr(cal, "data", None) or {}).get("points") or []) if cal is not None else []:
        if not (on(p) and p.get("id") and p.get("x_m") is not None and p.get("y_m") is not None):
            continue
        if str(p.get("label") or "").startswith((ROBOT_LABEL, "[vacuum]")):
            robo_points += 1
            continue
        out["points"][str(p["id"])] = mv((p["x_m"], p["y_m"]))
    h3 = getattr(st["house3d"], "data", None) or {}
    from .house3d_store import OPENING_ID  # noqa: PLC0415
    pieces = {}
    for pid, pc in (h3.get("pieces") or {}).items() if isinstance(h3.get("pieces"), dict) else []:
        if on(pc) and pc.get("x_m") is not None and pc.get("y_m") is not None and not pc.get("plan_ai_pending"):
            x, y = mv((pc["x_m"], pc["y_m"]))
            pieces[pid] = {**pc, "x_m": x, "y_m": y, "rotation": round((float(pc.get("rotation") or 0.0) + math.degrees(move[0])) % 360.0, 1) % 360.0}
    for oid, o in (h3.get("openings") or {}).items() if isinstance(h3.get("openings"), dict) else []:
        if on(o) and OPENING_ID.fullmatch(str(oid)) and isinstance(o.get("a_m"), list) and isinstance(o.get("b_m"), list):
            out["openings"][str(oid)] = [mv(o["a_m"]), mv(o["b_m"])]
    return {"carry": out, "pieces": pieces, "circles": circles, "plans": plans, "robovac_points": robo_points, "robovac_maps": len([m for m in ms.list_maps()
            if isinstance(m, dict) and m.get("id") in robo and str(m.get("floor_id") or DEFAULT_FLOOR_ID) == floor])}


def _the_move(hass: HomeAssistant, floor_id: str) -> tuple[dict, tuple, dict]:
    """The pair whose upper floor is `floor_id`, the move its check suggests, and the check's say on it."""
    floors = floors_for_check(hass)
    ids = [f["id"] for f in floors]
    if floor_id not in ids or ids.index(floor_id) == 0:
        raise Refused("no_pair", "There is no floor below this one to line it up with.")
    i = ids.index(floor_id)
    p = check_pair(floors[i - 1], floors[i])
    if not p.get("suggest"):
        raise Refused("nothing", "This floor already sits over the one below as far as the house can tell, so there is nothing to move.")
    s = p["suggest"]
    return p, (s["turn"], tuple(s["about"]), tuple(s["shift"])), floors[i - 1]


def _warning(p: dict) -> dict | None:
    if p.get("disagree"):
        return {"code": "disagree", "message": "The house's evidence disagrees on where this floor sits. Check it before you move it."}
    if p["source"] == "outline" and (p["sources"]["outline"]["score"] < SUPPORT + 0.2):
        return {"code": "weak", "message": "Only the outside walls say so, and few of them line up. Check it before you move it."}
    return None


async def preview_move(hass: HomeAssistant, floor_id: str) -> dict[str, Any]:
    """What "Move <floor>" would move: counts, and what stays (the robovac's map and points)."""
    await _load_more(hass)
    p, move, lower = await hass.async_add_executor_job(_the_move, hass, floor_id)
    w = _what_moves(hass, floor_id, move)
    c = w["carry"]
    return {"ok": True, "lower": lower["name"], "plans": len(w["plans"]), "receivers": len(c["receivers"]),
            "rooms": len(c["rooms"]) + len(w["circles"]), "points": len(c["points"]), "devices": len(c["devices"]), "walls": len(c["walls"]), "beacons": len(c["beacons"]), "zones": len(c["zones"]),
            "furniture": len(w["pieces"]), "openings": len(c["openings"]), "robovac_points": w["robovac_points"], "robovac_maps": w["robovac_maps"],
            "warning": _warning(p)}


async def _load_more(hass: HomeAssistant) -> None:
    from .scan_correct import _load_more as more  # noqa: PLC0415 — sub-zones and the 3D house loaded where they are on
    await more(hass)


def _report(hass: HomeAssistant, words: list[str]) -> None:
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in words:
            bump(hass, "floor_stack:" + w)
    except Exception:  # noqa: BLE001 — the report never stops a press
        _quiet_error("floor_stack:report")


def _band(m: float) -> str:
    return "shift_lt20" if m < 0.2 else "shift_20_50" if m <= 0.5 else "shift_gt50"


async def move_floor(hass: HomeAssistant, floor_id: str, accept_warning: bool = False) -> dict[str, Any]:
    """Move the upper floor `floor_id` as a whole by its check's suggestion, after a backup (the module's words): {ok,
    moved: {kind: n}, backup_id}."""
    from . import house3d_store as H  # noqa: PLC0415
    from . import scan_correct as SC  # noqa: PLC0415 — its ledger's arithmetic: a copy of each record and its fingerprint
    from .ws_backup import _auto_backup  # noqa: PLC0415
    await _load_more(hass)
    try:                                              # the check's arithmetic off the event loop, as the check's own
        p, move, lower = await hass.async_add_executor_job(_the_move, hass, floor_id)
    except Refused as err:
        if err.code == "nothing":
            _report(hass, ["refused_nothing"])
        raise
    warn = _warning(p)
    if warn and not accept_warning:
        raise Refused(warn["code"], warn["message"], needs="accept_warning")
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    w = _what_moves(hass, floor_id, move)
    carry, plans = w["carry"], w["plans"]
    backup_id = await _auto_backup(hass, "Before moving the floor '" + floor_id + "' over the floor below",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    stores = st
    points = sorted(carry["points"])
    paths: list = []
    for path in SC._paths({**carry, "rooms": {**carry["rooms"], **w["circles"]}, "furniture": {k: [] for k in w["pieces"]}},
                          carry["map_id"], carry["map_id"], points) \
            + [("maps", ["maps", {"id": m["id"]}]) for m in plans]:  # noqa: SLF001
        if path not in paths:                         # each record once: a second copy would find the first put back
            paths.append(path)
    before = []
    for name, path in paths:
        s_ = stores.get(name)
        v = SC._get(getattr(s_, "data", None), path) if s_ is not None else SC._GONE  # noqa: SLF001
        before.append({"store": name, "path": path, "before": [] if v is SC._GONE else [copy.deepcopy(v)]})  # noqa: SLF001
    notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    place = {m["id"]: {"before": copy.deepcopy(mdl.map_transform(m["id"])), "note": copy.deepcopy(notes.get(m["id"]))} for m in plans}
    moved: dict[str, int] = {}
    try:
        for m in plans:
            await mdl.async_put_map_placement(m["id"], SH.compose(place[m["id"]]["before"], *move), place[m["id"]]["note"])
        kinds = [k for k in (*PC.KINDS, "openings")]
        moved = dict(await PC.write_moves(hass, carry, kinds))
        for name, geo in w["circles"].items():
            if (await st["fabric"].async_correct_room(floor_id, name, geo)).get("ok"):
                moved["rooms"] = moved.get("rooms", 0) + 1
        house = st["house3d"]
        if w["pieces"] and house is not None:
            async with house.lock:
                if await house.async_write(H.apply_edit(house.data, {"pieces": w["pieces"]})):
                    moved["furniture"] = len(w["pieces"])
        for m in plans:
            await mdl.async_rederive_map_fracs(m["id"], m)
        if cal is not None:
            for m in plans:
                await cal.async_remap_from_metres(m["id"])
            await cal.store.async_save(cal.data)
        await ms.store.async_save(ms.data)
        items = []
        for b in before:
            s_ = stores.get(b["store"])
            items.append({**b, "after": SC._fp(SC._get(getattr(s_, "data", None), b["path"]) if s_ is not None else SC._GONE)})  # noqa: SLF001
        mdl.data.setdefault(LEDGER, {})[floor_id] = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "lower": lower["id"], "backup_id": backup_id, "items": items,
            "move": {"turn": move[0], "about": list(move[1]), "shift": list(move[2])}, "source": p["source"],
            "placements": {mid: {**v, "after": SC._fp(mdl.map_transform(mid))} for mid, v in place.items()}}  # noqa: SLF001
        await mdl.store.async_save(mdl.data)
    except Exception:
        _LOGGER.exception("PadSpan: moving a floor over the one below failed; putting everything back")
        await _put_back(hass, before, force=True)
        for mid, v in place.items():
            await mdl.async_put_map_placement(mid, v["before"], v["note"], exact=True)
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The move couldn't be finished, so everything was put back as it was.") from None
    _invalidate(hass)
    s = p["suggest"]
    _report(hass, ["moved", f"moved_by_{p['source']}", _band(s["moves_m"]), *(["turned"] if abs(s["turn"]) > 1e-4 else []),
                   *(["moved_warned"] if warn else [])])
    return {"ok": True, "moved": moved, "backup_id": backup_id, "lower": lower["name"]}


async def _put_back(hass: HomeAssistant, items: list[dict], force: bool = False) -> tuple[int, int]:
    from . import scan_correct as SC  # noqa: PLC0415 — the same put-back as a scan's correction: each record while still as left
    return await SC._put_back(hass, items, force=force)  # noqa: SLF001


async def undo(hass: HomeAssistant, floor_id: str) -> dict[str, Any]:
    """Put back everything the floor's last move changed: {ok, put_back, left_as_is}. Refused when a plan of the floor
    was moved again since (the backup taken before the move is then the way back)."""
    from . import scan_correct as SC  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    st = _stores(hass)
    mdl = st["model"]
    led = ((mdl.data.get(LEDGER) or {}) if mdl is not None else {}).get(floor_id)
    if not isinstance(led, dict):
        raise Refused("nothing", "There is no move of this floor to undo.")
    pl = led.get("placements") or {}
    if any(SC._fp(mdl.map_transform(mid)) != v.get("after") for mid, v in pl.items()):  # noqa: SLF001
        _report(hass, ["undo_refused"])
        raise Refused("moved_since", "A plan of this floor was moved again since, so the move can't be undone here. "
                      "Restore the backup made before it instead (Manage, Data, Backup & Restore).")
    await _load_more(hass)
    backup_id = await _auto_backup(hass, "Before undoing a floor's move over the floor below",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    done, left = await _put_back(hass, led.get("items") or [])
    for mid, v in pl.items():
        await mdl.async_put_map_placement(mid, v["before"], v["note"], exact=True)
    ledger = mdl.data.get(LEDGER) or {}
    ledger.pop(floor_id, None)
    if not ledger:
        mdl.data.pop(LEDGER, None)
    await mdl.store.async_save(mdl.data)
    _invalidate(hass)
    _report(hass, ["undone"])
    return {"ok": True, "put_back": done, "left_as_is": left, "backup_id": backup_id}


def _invalidate(hass: HomeAssistant) -> None:
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("floor_stack:invalidate")


def _lock(hass: HomeAssistant) -> asyncio.Lock:
    dom = hass.data.setdefault(DOMAIN, {})
    if not isinstance(dom.get(_LOCK), asyncio.Lock):
        dom[_LOCK] = asyncio.Lock()
    return dom[_LOCK]


# ══ Websocket ══════════════════════════════════════════════════════════════════
async def _answer(connection, msg, work) -> None:
    try:
        res = await work()
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_check"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_check(hass: HomeAssistant, connection, msg) -> None:
    """Whether each floor sits over the one below, by the house's stairwells, outside walls and scans of several
    storeys, and the move suggested where one is off. Writes nothing."""
    async def work() -> dict[str, Any]:
        return await hass.async_add_executor_job(check, hass)
    await _answer(connection, msg, work)


_FLOOR = vol.All(str, vol.Length(min=1, max=64))


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_preview", vol.Required("floor_id"): _FLOOR})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_preview(hass: HomeAssistant, connection, msg) -> None:
    """What moving a floor over the one below would move, and what stays. Writes nothing."""
    async def work() -> dict[str, Any]:
        return await preview_move(hass, msg["floor_id"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_move", vol.Required("floor_id"): _FLOOR,
                                  vol.Optional("accept_warning", default=False): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_move(hass: HomeAssistant, connection, msg) -> None:
    """Move a floor as a whole by the check's suggestion, after a backup: its plans and everything on it."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await move_floor(hass, msg["floor_id"], msg.get("accept_warning", False))
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_undo", vol.Required("floor_id"): _FLOOR})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo a floor's move: each record put back while still as the move left it."""
    async def work() -> dict[str, Any]:
        async with _lock(hass):
            return await undo(hass, msg["floor_id"])
    await _answer(connection, msg, work)


WS_COMMANDS = (ws_floor_stack_check, ws_floor_stack_preview, ws_floor_stack_move, ws_floor_stack_undo)
