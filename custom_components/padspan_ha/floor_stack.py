# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Floor stacking: do the house's floors sit over one another as they do in the house? (Research "House mapping hard
cases", build 10: "The void and slab maths assumes the floors line up. Wi-Fi tools align floors on stairwells and
corners.")

Each floor's plans are lined up on their own, so an upper floor can sit a little off the one below and nothing says so.
Each indoor floor is checked against the storey directly below it in the house's stack (ModelStore.floor_stack_index:
Home Assistant's floor level, else the floor's conventional name, else its stored order; the order positioning counts
slabs by), never by base heights alone: two floors of one storey (equal heights, or none set) are side by side, never
one over the other, and the floors of the storey below are read together as what the floor stands on. A floor nothing
places (no level, a name no convention knows) is where that stack puts it; giving it its level in Home Assistant puts
it right for both. One method asks every kind of evidence the house holds the same question, where do the upper
floor's walls lie best on the lower floor's (a turn and a shift: scan_history.fit_lines), and each says where:
  scan      a room scan of several storeys (its record's other_storeys): one capture holds both floors in one frame, so
            its other storey's walls, placed through the drawn storey's own placement, are where that floor's walls ARE.
            The strongest evidence: it is a measurement. Only records in force speak (scan_history.in_force: a scan
            whose plan is gone says nothing), each storey on the floor scan_history.storey_floors gives, and every such
            capture speaks once (its two files, a JSON and a USDZ of one scanning session, one voice: the newest file
            of it; scan_history.voices_of): agreeing, the newest is the source's say; disagreeing, the source can't
            tell (_scans_say).
  stairs    a stairwell drawn as a room on both floors (a room named for stairs: the 3D import's own stair words): the
            same hole in both slabs, the line-up Wi-Fi planning tools use (Ekahau, Hamina).
  outline   the floors' outside walls (each room edge with a room on one side and none on the other): an upper floor
            stands on the walls below wherever it doesn't overhang or step back.
A source speaks only when enough of the upper floor's lines lie on the lower floor's once lined up (SUPPORT); it calls
the floors offset when that move shifts some of the upper floor's lines by at least a wall's thickness (SHIFT_SAID_M)
and lays on at least half of what lay off (GAIN), else lined up. The pair's answer is the strongest source
that spoke (scan, then stairs, then outline), and the others are said beside it, a disagreement plainly. What the
check reads is copied on the event loop and the fitting runs in the executor.

Nothing changes on its own. "Move <floor>" (the owner's press) moves the upper floor as a whole by the suggested turn and
shift the card showed (the press sends the check's token of it back, and the move is refused when the evidence now says
another: scan_history.same_as_shown; its Undo the same for the move it lists), after a backup: every plan on it (its placement, so each picture moves with it) and everything stored on that
floor in metres (rooms, receivers, lights and sensors, fixed beacons, signal walls, sub-zones, calibration points, the
3D house's furniture, stairs, drawn doors and Live Aboard's light runs). The robovac moves with it: its map's placement,
its link (the turn and shift that put its own map's units into the house's metres, with the dock and the link an
automatic line-up's Undo would put back), the points it recorded (calibration points and its walker's points waiting
for review) and its Wi-Fi readings. A scan's correction leaves those where they are because it changes a plan's SIZE,
which a robovac's lidar metres never share (scan_correct.py); a floor's move changes no size, only where the whole
floor lies, so the robovac's map and everything it recorded, moved alike, still agree with each other, with the floor,
and with every stop it records next through the moved link. The Beacon program's survey cells (its held-out test
spots, kept per floor in the house's metres) move with the floor, so a still recorded through the moved link is held
to the spots where they now lie. The rest of what it learned in cells (its floor reached) and its readings stay: a
reading recorded through another link than the robovac's now never becomes a point (robot_beacon._todo, the rule for
every way its readings go in), and the floor reached grows again from the next cleans. While a robovac cleans with the
Beacon program recording, or is on a room location run, a move and an Undo are refused plainly (_running). Pieces a draft
of Live Aboard holds from the Plans tool (plan_ai_pending) are not in the file to move: the 3D house refuses the note
on every save (house3d_store._piece), so only the editor's unsaved draft ever holds one.

What other presses left on that floor moves too, so each still answers as it did: a room scan's record (its placement
as added, which tells a line-up made since, and a Take's outlines and placements its Undo compares with the house:
scan_history.py; a record whose plan is gone is moved too, so it stays history in the house's frame), a room scan
place's re-place ledger (each moved plan's placement before and after the re-place, which its Undo and the place's
"placed by PadSpan" test compare with the plan), the lofts' and stairs' Keep (the room, edges and piece each wrote, which its Undo takes away
only while still as left: scan_lofts.py, scan_stairs.py), where each moved scan was left at its upload (lofts_pose,
stairs_pose: the lofts' and stairs' "lined up without doubt" gate compares it with the scan's placement, so a floor's
move must not open it), and carry-along's note of where a plan stood before it was moved (plans_moved_from, with where
everything stood then: plan_carry.py), so an offer still waiting is worked out in the house's new frame. A recorded
place the thing still stands at is given the thing's new place exactly (_carry), so a comparison to the millimetre
answers the same after the move.

A ledger (model store "floor_stack_moves": each floor's moves, newest last) keeps every record as it was; Undo puts
the newest back, each record only while it is still as the move left it, and is refused once a plan of the floor has
been moved again since. A doubtful suggestion (sources that disagree, or the outline alone with little support) is
said, and the move asks for a second press (accept_warning): gates inform, they don't block. The usage report counts
each in words only (telemetry.FLOOR_STACK_EVENTS).
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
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
from .const import (CALIBRATION_STORE_KEY, DATA_MAPS, DATA_MODEL, DATA_SCAN_HISTORY, DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY, HOUSE3D_STORE_KEY, MAPS_STORE_KEY,
                    MODEL_STORE_KEY, SCAN_HISTORY_STORE_KEY, SUBZONES_STORE_KEY)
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
# A scan's upload pose is the same as its placement within the lofts' own gate's tolerance (scan_lofts._lined_up: a
# coordinate differing by more than this is a line-up since): carried as the placement's new pose, the gate answers as
# before the move.
POSE_SAME = 1e-5
_LOCK = "floor_stack_lock"
RECORDS = "records"              # the ledger's name for the scan records' store (scan_history.async_get_store)
ROBOVAC = "vacuum:"              # ...and for a robovac's own store, with its robot id (robot_fleet)
BEACON = "beacon"                # ...and for the Beacon program's manifest (robot_beacon_store): its survey cells, per floor
LINK_FIELDS = (("to_m",), ("dock",), ("fit",), ("before_anchor",), ("auto_linked", "before"))   # what a move changes of a link
MOVES_KEPT = 5                   # each floor's moves its ledger keeps, the newest: an older one's way back is its backup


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


def _apart(a: dict, b: dict, lines: list) -> float:
    """How far apart two says' moves put these lines (at the farthest end): AGREE_M is the most two that agree differ by."""
    return max((math.dist(SH.moved(p, a["turn"], tuple(a["about"]), tuple(a["shift"])), SH.moved(p, b["turn"], tuple(b["about"]), tuple(b["shift"])))
                for q in lines for p in q), default=0.0)


def _scans_say(judged: list[tuple[Any, dict]], lines: list) -> dict[str, Any] | None:
    """Pure. The scans of both storeys weighed together, as the sources are (review 2026-12-22, finding 2.1: the oldest
    used to decide alone): those that can tell (not "unsure") speak; when every two of them put the upper floor within
    AGREE_M of each other they agree, and the newest of them is the scan source's say (the latest measurement of the
    house as it stands); when any two differ by more, the scans disagree: the source says "unsure" with split, never a
    move, and the pair says so (check_pair: a disagreement, so a move asks first). None: no scan to judge. `judged`:
    [(when the scan was added, its judge())]; `lines`: the upper floor's room edges, where the moves are compared."""
    if not judged:
        return None
    sure = [(at, j) for at, j in judged if j["verdict"] != "unsure"]
    if not sure:
        return max(judged, key=lambda x: str(x[0] or ""))[1]
    if any(_apart(a, b, lines) > AGREE_M for i, (_t, a) in enumerate(sure) for _u, b in sure[i + 1:]):
        newest = max(sure, key=lambda x: str(x[0] or ""))[1]
        return {**newest, "verdict": "unsure", "turn": 0.0, "shift": [0.0, 0.0], "split": True}
    return max(sure, key=lambda x: str(x[0] or ""))[1]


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
    # the lower floor's rooms (the upper floor must move the same way the lower floor's walls are found to lie). Every
    # such scan speaks (each one in force: floors_of), from either floor, and they are weighed together (_scans_say).
    judged = []
    for sc in lower.get("scans") or []:
        walls = (sc.get("other") or {}).get(upper["id"])
        if walls and upper.get("rooms"):
            j = judge(_edges(upper["rooms"]), walls)
            if j and j["verdict"] == "offset":
                t, a, s = _inverse(j["turn"], j["about"], j["shift"])
                j.update(turn=t, about=a, shift=s)
            if j:
                judged.append((sc.get("at"), j))
    for sc in upper.get("scans") or []:
        walls = (sc.get("other") or {}).get(lower["id"])
        if walls and lower.get("rooms"):
            j = judge(_edges(lower["rooms"]), walls)
            if j:
                judged.append((sc.get("at"), j))
    scan = _scans_say(judged, _edges(upper.get("rooms") or []))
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
        out["disagree"] = [k for k in others if far(says[k]) > AGREE_M] + (["scan"] if (says.get("scan") or {}).get("split") else [])
        if d["verdict"] == "offset":
            out["suggest"] = {"turn": d["turn"], "about": d["about"], "shift": d["shift"], "moves_m": round(_reach(lines, d["turn"], d["about"], d["shift"]), 2)}
    return out


def floors_of(inp: dict[str, Any]) -> list[dict[str, Any]]:
    """Pure (the executor's half of the check). Each indoor floor as check_pair reads it, with its storey in the house's
    stack (None: the stack doesn't hold it yet). Only scan records in force speak (scan_history.in_force: a record whose
    plan is gone is no evidence, wherever it stood). A scan's other storey goes on the floor scan_history.storey_floors
    gives (by the heights the scan measured, else its order among the storeys that hold something), and its walls go to
    every floor of that floor's storey. One vote a capture (2026-12-27): of the files of one scanning session (the
    places' voices, scan_history.voices_of: a snapshot taken with the drawn rooms shares their models), the newest speaks
    and the others say nothing, so a capture exported twice never outvotes another. Where the places can't be worked out,
    each record votes on its own, as before places were read: floor stacking never fails for a place."""
    snap = inp["snap"]
    every = [r for r in SH._records_of(snap) if SH.in_force(r, snap["maps"])]  # noqa: SLF001
    try:
        voices = SH.voices_of(SH.places_of(snap)) if isinstance(snap.get("rooms"), dict) else {}
    except Exception:  # noqa: BLE001 — a place that can't be built never breaks floor stacking: each record votes alone
        _quiet_error("floor_stack:voices")
        voices = {}
    newest: dict[str, dict] = {}
    for r in every:
        if r.get("other_storeys") and isinstance(r.get("level"), dict):
            cap = (voices.get(r["id"]) or {}).get("capture") or r["id"]
            if str(r.get("at") or "") >= str((newest.get(cap) or {}).get("at") or ""):
                newest[cap] = r
    every = [r for r in every if not r.get("other_storeys") or newest.get((voices.get(r["id"]) or {}).get("capture") or r["id"]) is r]
    on = {}
    for f in inp["floors"]:
        if f["storey"] is not None:
            on.setdefault(f["storey"], []).append(f["id"])
    storey_of = {f["id"]: f["storey"] for f in inp["floors"]}
    out = []
    for f in inp["floors"]:
        mine = [r for r in inp["rooms"] if r["floor_id"] == f["id"]]
        scans = []
        for rec in every if f["storey"] is not None else []:
            if rec.get("floor_id") != f["id"] or not rec.get("other_storeys") or not isinstance(rec.get("level"), dict):
                continue
            t = SH._where_s(snap, rec)  # noqa: SLF001
            goes = {o["id"]: o["floor_id"] for o in SH.storey_floors(inp["floors"], rec.get("levels") or [], rec["level"].get("id"), f["id"])}
            other: dict[str, list] = {}
            for o in rec["other_storeys"]:
                there = storey_of.get(goes.get(o.get("id")))
                if there is not None and there != f["storey"] and on.get(there):
                    lines = SH._lines_m(rec, t, source=o.get("walls") or [])  # noqa: SLF001
                    other.update(dict.fromkeys(on[there], lines))
            if other:
                scans.append({"map_id": rec.get("map_id"), "at": rec.get("at"), "other": other})
        out.append({"id": f["id"], "name": f["name"], "storey": f["storey"], "rooms": [r["points"] for r in mine],
                    "stairwells": [r["points"] for r in mine if r["stairwell"]], "scans": scans})
    return out


def stack_pairs(floors: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Pure. Each floor over the storey directly below it in the house's stack, bottom-up: [(lower, upper)]. Floors of
    one storey are never a pair; several on the storey below are read together (their rooms, stairwells and scans), the
    first in the stack's order naming the pair. A floor the stack doesn't hold has none."""
    placed = sorted((f for f in floors if f.get("storey") is not None), key=lambda f: f["storey"])     # a stable sort: the stack's order
    out = []
    for up in placed:
        below = [f for f in placed if f["storey"] < up["storey"]]
        if not below:
            continue
        lows = [f for f in below if f["storey"] == below[-1]["storey"]]
        lo = lows[0] if len(lows) == 1 else {"id": lows[0]["id"], "name": " + ".join(f["name"] for f in lows), "storey": lows[0]["storey"],
                                             **{k: [x for f in lows for x in f[k]] for k in ("rooms", "stairwells", "scans")}}
        out.append((lo, up))
    return out


def _check_all(inp: dict[str, Any]) -> list[dict[str, Any]]:
    """Pure, in the executor: every pair's row as the check answers it."""
    pairs = []
    for lo, up in stack_pairs(floors_of(inp)):
        p = check_pair(lo, up)
        row = {"lower": lo["id"], "upper": up["id"], "lower_name": lo["name"], "upper_name": up["name"], "verdict": p["verdict"],
               "source": p["source"], "disagree": p.get("disagree") or [],
               "sources": {k: {x: v[x] for x in ("verdict", "moves_m", "score", "before")} for k, v in p["sources"].items()},
               "missing": [k for k in SOURCES if k not in p["sources"]]}
        if p.get("suggest"):
            s = p["suggest"]
            row["suggest"] = {"shift_m": [round(s["shift"][0], 2), round(s["shift"][1], 2)], "turn_deg": round(math.degrees(s["turn"]), 2),
                              "moves_m": s["moves_m"]}
            row["shown"] = SH.shown_token(_move_said(p))
        pairs.append(row)
    return pairs


def _move_said(p: dict[str, Any]) -> dict[str, Any]:
    """The move a pair's check suggests, as Move would make it: the card's shown_token of it is what a Move press sends
    back (scan_history.same_as_shown). Rounded to the stores' own precision, so the same evidence gives the same token."""
    s = p.get("suggest") or {}
    return {"lower": p.get("lower"), "upper": p.get("upper"), "source": p.get("source"), "turn": round(float(s.get("turn") or 0.0), 6),
            "about": [round(float(v), 3) for v in s.get("about") or (0.0, 0.0)], "shift": [round(float(v), 4) for v in s.get("shift") or (0.0, 0.0)]}


def _undo_said(e: dict[str, Any]) -> dict[str, Any]:
    """A floor's move as its card lists it, for Undo's shown_token: Undo puts back only the newest move the card showed."""
    return {"at": e.get("at"), "lower": e.get("lower"), "moves_m": e.get("moves_m")}


def _pair_for(inp: dict[str, Any], floor_id: str) -> tuple[dict, tuple, dict]:
    """Pure, in the executor. The pair whose upper floor is `floor_id`, the move its check suggests, and its lower floor."""
    pair = next(((lo, up) for lo, up in stack_pairs(floors_of(inp)) if up["id"] == floor_id), None)
    if pair is None:
        raise Refused("no_pair", "There is no floor below this one to line it up with.")
    p = check_pair(*pair)
    if not p.get("suggest"):
        raise Refused("nothing", "This floor already sits over the one below as far as the house can tell, so there is nothing to move.")
    s = p["suggest"]
    return p, (s["turn"], tuple(s["about"]), tuple(s["shift"])), pair[0]


# ══ The house ══════════════════════════════════════════════════════════════════
def _stores(hass: HomeAssistant) -> dict[str, Any]:
    from .scan_correct import _stores as stores  # noqa: PLC0415 — the same stores by the same names as a scan's correction
    return stores(hass)


def _is_stairwell(name: str) -> bool:
    from .ws_house3d_import import _word_kind, words_of  # noqa: PLC0415 — the 3D import's own stair words
    return any(_word_kind(w) == "stairs" for w in words_of(name))


async def _input(hass: HomeAssistant) -> dict[str, Any]:
    """On the event loop: what the check reads, copied (the fitting runs in the executor, which must never read a store
    the loop may be changing): the indoor floors bottom-up with their storeys in the house's stack, their indoor rooms'
    outlines, and the scan records' snapshot (scan_history._snapshot, its records worked out off the loop)."""
    from .presence_rules import outdoor_kind  # noqa: PLC0415
    await SH.async_get_store(hass)
    mdl = _stores(hass)["model"]
    stack = mdl.floor_stack_index() or {}
    meta = mdl.room_meta() or {}
    rooms = []
    for name, g in (mdl.room_geometry_m() or {}).items():
        pts = g.get("points_m") if isinstance(g, dict) else None
        if not isinstance(pts, list) or len(pts) < 3:
            continue
        fl = str(g.get("floor_id") or DEFAULT_FLOOR_ID)
        if outdoor_kind(name, fl, (meta.get(name) or {}).get("space")) != "indoor":
            continue
        rooms.append({"floor_id": fl, "points": [[float(p[0]), float(p[1])] for p in pts], "stairwell": _is_stairwell(name)})
    return {"floors": [{"id": f["id"], "name": f["name"], "base_m": f["base_m"], "storey": stack.get(f["id"])} for f in SH.floor_order(hass)],
            "rooms": rooms, "snap": SH._snapshot(hass, rooms=True)}  # noqa: SLF001 — with the rooms: the places' voices


def _moves(mdl: Any, floor_id: str) -> list[dict[str, Any]]:
    """The floor's moves in its ledger, oldest first; one kept before moves were listed (a single entry) is a list of
    one."""
    led = mdl.data.get(LEDGER) if mdl is not None and isinstance(mdl.data.get(LEDGER), dict) else {}
    v = led.get(floor_id)
    return [v] if isinstance(v, dict) else [e for e in v if isinstance(e, dict)] if isinstance(v, list) else []


def _said(e: dict[str, Any]) -> dict[str, Any]:
    """A move as the card lists it."""
    return {"at": e.get("at"), "lower": e.get("lower"), "lower_name": e.get("lower_name"), "moves_m": e.get("moves_m"),
            "robovac": bool(e.get("robovac")), "shown": SH.shown_token(_undo_said(e))}


async def check(hass: HomeAssistant) -> dict[str, Any]:
    """The check for every pair of floors: {ok, pairs [{lower, upper, lower_name, upper_name, verdict, source, sources
    {name: {verdict, moves_m, score}}, suggest {shift_m, turn_deg, moves_m}, shown (Move's token), disagree}], moved
    {floor_id: [{at, lower, lower_name, moves_m, robovac, shown (Undo's token)}] oldest first}}."""
    st = _stores(hass)
    if st["model"] is None or st["maps"] is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        raise Refused(*store_refusal(hass, DATA_MODEL, DATA_MAPS))
    pairs = await hass.async_add_executor_job(_check_all, await _input(hass))
    led = st["model"].data.get(LEDGER) if isinstance(st["model"].data.get(LEDGER), dict) else {}
    moved = {k: [_said(e) for e in _moves(st["model"], k)] for k in led}
    return {"ok": True, "pairs": pairs, "moved": {k: v for k, v in moved.items() if v}}


async def _the_move(hass: HomeAssistant, floor_id: str) -> tuple[dict, tuple, dict]:
    """The pair whose upper floor is `floor_id`, the move its check suggests, and its lower floor (the check's
    arithmetic off the event loop, as the check's own)."""
    return await hass.async_add_executor_job(_pair_for, await _input(hass), floor_id)


# ══ Move a floor, and its Undo ═════════════════════════════════════════════════
def _robovac(hass: HomeAssistant, ms: Any) -> set[str]:
    from .scan_correct import _robovac_maps  # noqa: PLC0415 — the one rule for which plans are a robovac's map
    return _robovac_maps(hass, ms)


def _places(hass: HomeAssistant, floor: str) -> dict[str, Any]:
    """Where everything on the floor stands now, in the house's metres, by kind (copies): what a move starts from, and
    what it left (the ledgers' and notes' recorded places are carried against both: _carry). Points as [x, y], outlines
    and lines as lists of them."""
    from .calibration_store import ROBOT_LABEL  # noqa: PLC0415
    from .house3d_store import OPENING_ID  # noqa: PLC0415
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    on = lambda v: isinstance(v, dict) and str(v.get("floor_id") or DEFAULT_FLOOR_ID) == floor  # noqa: E731
    at = lambda v: on(v) and v.get("x_m") is not None and v.get("y_m") is not None  # noqa: E731
    xy = lambda v: [float(v["x_m"]), float(v["y_m"])]  # noqa: E731
    pts = lambda P: [[float(p[0]), float(p[1])] for p in P]  # noqa: E731
    out: dict[str, Any] = {k: {} for k in ("rooms", "circles", "receivers", "devices", "walls", "beacons", "zones", "points", "pieces", "openings",
                                           "runs", "placements")}
    for name, g in (mdl.room_geometry_m() or {}).items():
        if on(g) and isinstance(g.get("points_m"), list) and len(g["points_m"]) >= 3:
            out["rooms"][name] = pts(g["points_m"])
        elif on(g) and g.get("type") == "circle" and g.get("cx_m") is not None and g.get("cy_m") is not None:
            out["circles"][name] = {"type": "circle", "cx_m": float(g["cx_m"]), "cy_m": float(g["cy_m"]), "r_m": g.get("r_m")}
    for src, v in (mdl.scanner_positions_m() or {}).items():
        if at(v):
            out["receivers"][src] = xy(v)
    lights = mdl.light_positions_m() or {}
    for eid, v in lights.items():
        if at(v):
            out["devices"][eid] = xy(v)
    for b in mdl.rf_barriers_m() or []:
        if on(b) and b.get("id") and len(b.get("points_m") or []) >= 2:
            out["walls"][str(b["id"])] = pts(b["points_m"])
    for key, v in (mdl.beacon_positions_m() or {}).items():
        if at(v):
            out["beacons"][key] = xy(v)
    for zid, z in PC._zones(hass).items():  # noqa: SLF001
        zp = PC._zone_points(z)  # noqa: SLF001
        if zp and on(z):
            out["zones"][zid] = pts(zp)
    out["robovac_points"] = set()
    for p in ((getattr(cal, "data", None) or {}).get("points") or []) if cal is not None else []:
        if at(p) and p.get("id"):
            out["points"][str(p["id"])] = xy(p)
            if str(p.get("label") or "").startswith((ROBOT_LABEL, "[vacuum]")):
                out["robovac_points"].add(str(p["id"]))
    h3 = getattr(st["house3d"], "data", None) or {}
    for pid, pc in (h3.get("pieces") or {}).items() if isinstance(h3.get("pieces"), dict) else []:
        # plan_ai_pending never reaches the file (the module's words); one that did would be refused by the write.
        if at(pc) and not pc.get("plan_ai_pending"):
            out["pieces"][pid] = copy.deepcopy(pc)
    for oid, o in (h3.get("openings") or {}).items() if isinstance(h3.get("openings"), dict) else []:
        if on(o) and OPENING_ID.fullmatch(str(oid)) and isinstance(o.get("a_m"), list) and isinstance(o.get("b_m"), list):
            out["openings"][str(oid)] = [pts([o["a_m"]])[0], pts([o["b_m"]])[0]]
    for eid, e in (h3.get("lights") or {}).items() if isinstance(h3.get("lights"), dict) else []:
        run = e.get("run") if isinstance(e, dict) else None
        # A run's points are on its light's floor (house3d_store: x and y on that floor), unless it is on a piece of
        # furniture (then they are the piece's own, and move with it).
        if isinstance(run, dict) and not run.get("piece") and isinstance(run.get("pts"), list) and on(lights.get(eid)):
            out["runs"][eid] = copy.deepcopy(e)
    robo = _robovac(hass, ms)
    out["robovac_maps"] = set()
    for m in ms.list_maps():
        t = mdl.map_transform(m["id"]) if isinstance(m, dict) and m.get("id") else None
        if on(m) and fabric_truth.placement_is_readable(t):
            out["placements"][m["id"]] = copy.deepcopy(t)
            if m["id"] in robo:
                out["robovac_maps"].add(m["id"])
    return out


def _robots(hass: HomeAssistant, floor: str) -> list[tuple[Any, list[list]]]:
    """Each robovac with something of it on the floor, and what: [(its store, [path in its data])]: its link (on this
    floor), its walker's points waiting for review, its Wi-Fi readings (each kept with the floor it was read on)."""
    from . import robot_fleet as RF  # noqa: PLC0415
    on = lambda v: isinstance(v, dict) and str(v.get("floor_id") or "") == floor and v.get("x_m") is not None and v.get("y_m") is not None  # noqa: E731
    out = []
    for vs in RF.loaded(hass):
        d = getattr(vs, "data", None) or {}
        lk, wifi = d.get("link"), d.get("wifi") if isinstance(d.get("wifi"), dict) else {}
        paths = ([["link"]] if isinstance(lk, dict) and str(lk.get("floor_id") or DEFAULT_FLOOR_ID) == floor else []) \
            + ([["pending"]] if any(on(p) for p in d.get("pending") or []) else []) \
            + [["wifi", k] for k in ("readings", "moving") if any(on(r) for r in wifi.get(k) or [])]
        if paths and not getattr(vs, "gone", False):
            out.append((vs, paths))
    return out


def _what_moves(hass: HomeAssistant, floor: str, move: tuple, was: dict[str, Any] | None = None) -> dict[str, Any]:
    """Everything on the floor and where the move puts it, in plan_carry's shape, and the plans it carries (a
    robovac's map last)."""
    st = _stores(hass)
    ms = st["maps"]
    was = was if was is not None else _places(hass, floor)
    mv = lambda p: SH.moved(p, *move)  # noqa: E731
    plans = sorted((m for m in ms.list_maps() if isinstance(m, dict) and m.get("id") in was["placements"]),
                   key=lambda m: m["id"] in was["robovac_maps"])
    out: dict[str, Any] = {"map_id": plans[0]["id"] if plans else "", "name": "", "floor_id": floor, "at": None, "points_hand": 0, "shift_m": 0.0,
                           **{k: {} for k in (*PC.KINDS, *PC.MORE_KINDS)}}
    out["rooms"] = {n: [mv(p) for p in P] for n, P in was["rooms"].items()}
    for kind in ("receivers", "devices", "points"):
        out[kind] = {k: mv(p) for k, p in was[kind].items()}
    out["walls"] = {k: [mv(p) for p in P] for k, P in was["walls"].items()}
    out["beacons"] = {k: [mv(p)] for k, p in was["beacons"].items()}
    out["zones"] = {k: [mv(p) for p in P] for k, P in was["zones"].items()}
    out["openings"] = {k: [mv(a), mv(b)] for k, (a, b) in was["openings"].items()}
    circles = {}
    for name, c in was["circles"].items():                     # a room drawn as a circle: its middle moves, its size stays
        x, y = mv((c["cx_m"], c["cy_m"]))
        circles[name] = {**c, "cx_m": x, "cy_m": y}
    pieces = {pid: _moved_piece(pc, move) for pid, pc in was["pieces"].items()}
    runs = {}
    for eid, e in was["runs"].items():
        run = e["run"]
        runs[eid] = {**{k: e[k] for k in ("z_m", "kind") if k in e}, "run": {**run, "pts": [[*mv(p[:2]), p[2]] for p in run["pts"]]}}
    return {"carry": out, "pieces": pieces, "circles": circles, "runs": runs, "plans": plans, "robovac_points": len(was["robovac_points"]),
            "robovac_maps": len(was["robovac_maps"])}


def _moved_piece(pc: dict[str, Any], move: tuple) -> dict[str, Any]:
    x, y = SH.moved((pc["x_m"], pc["y_m"]), *move)
    return {**pc, "x_m": x, "y_m": y, "rotation": round((float(pc.get("rotation") or 0.0) + math.degrees(move[0])) % 360.0, 1) % 360.0}


def _warning(p: dict) -> dict | None:
    if p.get("disagree"):
        return {"code": "disagree", "message": "The house's evidence disagrees on where this floor sits. Check it before you move it."}
    if p["source"] == "outline" and (p["sources"]["outline"]["score"] < SUPPORT + 0.2):
        return {"code": "weak", "message": "Only the outside walls say so, and few of them line up. Check it before you move it."}
    return None


def _records_on(hass: HomeAssistant, floor: str) -> tuple[Any, list[str]]:
    """The scan records' store (loaded by the check: _input) and the ids of its records of scans on this floor, plan
    present or not (each record's placement is in the house's frame): a scan whose plan is on the house is on its plan's
    floor now (a plan moved to another floor takes its record with it, as it takes its place: scan_history._floor_now,
    review 2026-12-27, round 3), one whose plan is gone on the floor it was added to."""
    hs = hass.data.get(DOMAIN, {}).get(DATA_SCAN_HISTORY)
    every = (getattr(hs, "data", None) or {}).get(SH.KEY) if hs is not None else None
    ms = _stores(hass).get("maps")
    on = {str(m["id"]): str(m.get("floor_id") or DEFAULT_FLOOR_ID) for m in (ms.list_maps() if ms is not None else []) if isinstance(m, dict) and m.get("id")}
    return hs, [rid for rid, r in (every or {}).items()
                if isinstance(r, dict) and on.get(str(r.get("map_id")), str(r.get("floor_id") or DEFAULT_FLOOR_ID)) == floor]


def _replaces_on(hs: Any, plans: set[str]) -> list[str]:
    """The places (scan_places) whose re-place ledger names a plan of these: each member's placement before and after a
    re-place is in the house's frame, as a record's is, and its Undo and the place's "placed by PadSpan" test compare
    them with where the plan stands (scan_history.replace_undo, place_model)."""
    places = (getattr(hs, "data", None) or {}).get(SH.PLACES) if hs is not None else None
    return [pid for pid, d in (places or {}).items() if isinstance(d, dict) and any(
        isinstance(e, dict) and any(isinstance(m, dict) and str(m.get("map_id")) in plans for m in e.get("members") or []) for e in d.get("replaced") or [])]


def _moved_replaces(dec: dict[str, Any], move: tuple, stood: dict[str, tuple], was: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """A place's re-place ledger, moved (a new dict: an executor may hold the old one): each entry's member whose plan the
    move carried (`stood`: {map id: (its placement before the move, after)}), its placement before and after the
    re-place by the move (one the plan stood at exactly: the plan's own new placement, so it still stands at it) and
    its carry-along note (_moved_note). Another floor's members stay."""
    def carried(t: Any, mid: str) -> Any:
        if not fabric_truth.placement_is_readable(t):
            return t
        b, a = stood[mid]
        return copy.deepcopy(a) if SH._stands(b, t) and fabric_truth.placement_is_readable(a) else SH.compose(t, *move)  # noqa: SLF001
    led = []
    for e in dec.get("replaced") or []:
        if not isinstance(e, dict):
            led.append(e)
            continue
        led.append({**e, "members": [{**m, "before": carried(m.get("before"), str(m["map_id"])), "after": carried(m.get("after"), str(m["map_id"])),
                                      "note": _moved_note(m.get("note"), move, was, now)}
                                     if isinstance(m, dict) and str(m.get("map_id")) in stood else m for m in e.get("members") or []]})
    return {**dec, "replaced": led}


def _kept_maps(ms: Any, floor: str) -> list[str]:
    """The room scans holding a Keep that wrote onto this floor (a loft's room and edges, a stairs piece), whatever floor
    the scan is on: a scan of the floor below keeps its loft on this one."""
    out = []
    for m in ms.list_maps():
        sc = m.get("scan") if isinstance(m, dict) and isinstance(m.get("scan"), dict) else {}
        if any(isinstance(x, dict) and x.get("state") == "kept" and str((x.get("kept") or {}).get("floor_id") or "") == floor for x in sc.get("lofts") or []) \
                or any(isinstance(x, dict) and x.get("state") == "kept" and str(((x.get("kept") or {}).get("piece") or {}).get("floor_id") or "") == floor
                       for x in sc.get("stairs") or []):
            out.append(str(m["id"]))
    return out


async def preview_move(hass: HomeAssistant, floor_id: str) -> dict[str, Any]:
    """What "Move <floor>" would move: counts, the robovac's with them."""
    await _load_more(hass)
    p, move, lower = await _the_move(hass, floor_id)
    w = _what_moves(hass, floor_id, move)
    c = w["carry"]
    return {"ok": True, "lower": lower["name"], "plans": len(w["plans"]) - w["robovac_maps"], "receivers": len(c["receivers"]),
            "rooms": len(c["rooms"]) + len(w["circles"]), "points": len(c["points"]) - w["robovac_points"], "devices": len(c["devices"]),
            "walls": len(c["walls"]), "beacons": len(c["beacons"]), "zones": len(c["zones"]), "furniture": len(w["pieces"]), "openings": len(c["openings"]),
            "runs": len(w["runs"]), "robovac_points": w["robovac_points"], "robovac_maps": w["robovac_maps"],
            "robovacs": sum(1 for _vs, paths in _robots(hass, floor_id) if ["link"] in paths), "scans": len(_records_on(hass, floor_id)[1]),
            "moves": len(_moves(_stores(hass)["model"], floor_id)), "warning": _warning(p)}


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


# ── What other presses recorded on the floor, carried along ─────────────────────────────────────────────────────────
def _pt(v: Any) -> bool:
    return isinstance(v, (list, tuple)) and len(v) >= 2 and isinstance(v[0], (int, float)) and not isinstance(v[0], bool)


def _carry(rec: Any, was: Any, now: Any, move: tuple) -> Any:
    """A place a ledger or a note recorded (a point, or a list of them), carried along by the move: the thing's new place
    plus the recorded place's own offset from where the thing stood, turned with it. That is the move itself, made
    exact against the stores' rounding: a record that matched the thing to the millimetre still does, one that didn't
    still doesn't. Where the thing is gone or reshaped (no point for point), the move's own arithmetic."""
    one = _pt(rec)
    R = [rec] if one else rec
    W = [was] if _pt(was) else was
    N = [now] if _pt(now) else now
    c, s = math.cos(move[0]), math.sin(move[0])
    try:
        if isinstance(W, list) and isinstance(N, list) and len(R) == len(W) == len(N):
            out = [[round(float(n[0]) + c * (float(r[0]) - float(w[0])) - s * (float(r[1]) - float(w[1])), 4),
                    round(float(n[1]) + s * (float(r[0]) - float(w[0])) + c * (float(r[1]) - float(w[1])), 4)] for r, w, n in zip(R, W, N)]
        else:
            out = [SH.moved(p, *move) for p in R]
    except (TypeError, ValueError, IndexError):
        return rec
    return out[0] if one else out


def _moved_note(note: Any, move: tuple, was: dict[str, Any], now: dict[str, Any]) -> Any:
    """Carry-along's note of where a plan stood before it was moved (plan_carry.py), moved: that placement by the move,
    and where each thing of this floor stood then (`stood`) carried along (_carry), so an offer still waiting is worked
    out in the house's new frame. Another floor's things in it stay."""
    if not isinstance(note, dict):
        return note
    out = SH.compose(note, *move) if fabric_truth.placement_is_readable(note) else dict(note)
    stood = note.get("stood")
    if isinstance(stood, dict):
        out["stood"] = {kind: {k: _carry(v, was[kind][k], now.get(kind, {}).get(k), move) if k in was[kind] else v for k, v in items.items()}
                        if isinstance(items, dict) and isinstance(was.get(kind), dict) else items for kind, items in stood.items()}
    return out


def _moved_pose(rec: Any, before: Any, now: Any, move: tuple) -> Any:
    """Where an upload left a scan (scan_lofts.pose), carried along with its placement: the placement's new pose where
    it was the same (POSE_SAME), so the lofts' and stairs' gate stays as it was; else moved by the move."""
    from . import scan_lofts as SL  # noqa: PLC0415
    b, a = SL.pose(before), SL.pose(now)
    if not isinstance(rec, list) or b is None or a is None:
        return rec
    try:
        if all(abs(float(x) - y) <= POSE_SAME for x, y in zip(rec, b)):
            return a[:len(rec)]
        return SL.pose(SH.compose(dict(zip(SL.POSE_KEYS, (float(v) for v in rec))), *move))[:len(rec)]
    except (TypeError, ValueError):
        return rec


def _carry_scans(ms: Any, floor: str, place: dict[str, Any], was: dict[str, Any], now: dict[str, Any], move: tuple) -> None:
    """On the room scans' records (maps store): the upload's pose of each scan the move carried (lofts_pose and
    stairs_pose: B1 of the module's words), and each Keep that wrote onto this floor (a loft's room and edges, a stairs
    piece), carried along so its Undo still finds them as it left them. Values are replaced, never edited in place."""
    from . import scan_lofts as SL  # noqa: PLC0415
    for m in ms.list_maps():
        sc = m.get("scan") if isinstance(m, dict) and isinstance(m.get("scan"), dict) else None
        if sc is None:
            continue
        mid = str(m.get("id"))
        if mid in place:
            before, after = place[mid]["before"], now["placements"].get(mid)
            if isinstance(sc.get("lofts_pose"), list):
                sc["lofts_pose"] = _moved_pose(sc["lofts_pose"], before, after, move)
            elif (b := SL.pose(before)) is not None and all(abs(v) <= POSE_SAME for v in b[:3]) and SL.pose(after) is not None:
                sc["lofts_pose"] = SL.pose(after)       # never recorded, and where a new plan starts: the gate's own default
            if isinstance(sc.get("stairs_pose"), list):
                sc["stairs_pose"] = _moved_pose(sc["stairs_pose"], before, after, move)
            if isinstance(sc.get("floor_pose"), list):    # where it stood when moved to this floor (scan_history.mark_floor_move)
                sc["floor_pose"] = _moved_pose(sc["floor_pose"], before, after, move)
            hl = sc.get(SH.HAND_LINEUP)                  # the owner's line-up of it by hand (scan_history.async_mark_lined_up)
            if isinstance(hl, dict):
                sc[SH.HAND_LINEUP] = {**hl, **{k: _moved_pose(hl[k], before, after, move) for k in ("pose", "before") if isinstance(hl.get(k), list)}}
        for lf in sc.get("lofts") or []:
            k = lf.get("kept") if isinstance(lf, dict) and lf.get("state") == "kept" else None
            if not isinstance(k, dict) or str(k.get("floor_id") or "") != floor:
                continue
            new = dict(k)
            if isinstance(k.get("outline_m"), list):
                new["outline_m"] = _carry(k["outline_m"], was["rooms"].get(k.get("room")), now["rooms"].get(k.get("room")), move)
            if isinstance(k.get("barrier_points"), dict):
                new["barrier_points"] = {bid: _carry(P, was["walls"].get(bid), now["walls"].get(bid), move) for bid, P in k["barrier_points"].items()}
            lf["kept"] = new
        for fl in sc.get("stairs") or []:
            k = fl.get("kept") if isinstance(fl, dict) and fl.get("state") == "kept" else None
            pc = (k or {}).get("piece")
            if not isinstance(pc, dict) or str(pc.get("floor_id") or "") != floor or pc.get("x_m") is None or pc.get("y_m") is None:
                continue
            pid, same = k.get("piece_id"), ("floor_id", "x_m", "y_m", "rotation", "recipe")       # scan_stairs._take_away's test
            w, n = was["pieces"].get(pid), now["pieces"].get(pid)
            if w is not None and n is not None and all(pc.get(x) == w.get(x) for x in same):
                fl["kept"] = {**k, "piece": {**pc, **{x: n.get(x) for x in ("x_m", "y_m", "rotation")}}}
            else:
                fl["kept"] = {**k, "piece": _moved_piece(pc, move)}


def _moved_record(rec: dict[str, Any], move: tuple, was: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    """A room scan's record of this floor, moved (a new record: an executor may hold the old one): its placement as
    added, and each Take's outlines, placements and carry-along note its Undo compares with the house or puts back."""
    new = dict(rec)
    if fabric_truth.placement_is_readable(rec.get("placement")):
        new["placement"] = SH.compose(rec["placement"], *move)
    rooms = (rec.get("proposal") or {}).get("rooms") if isinstance(rec.get("proposal"), dict) else None
    if isinstance(rooms, dict) and any(isinstance(a, dict) and a.get("state") == "taken" for a in rooms.values()):
        moved = {}
        for room, a in rooms.items():
            if not (isinstance(a, dict) and a.get("state") == "taken"):
                moved[room] = a
                continue
            b = dict(a)
            if isinstance(a.get("outline_before"), list):
                b["outline_before"] = [SH.moved(p, *move) for p in a["outline_before"]]
            if isinstance(a.get("outline_after"), list):
                b["outline_after"] = _carry(a["outline_after"], was["rooms"].get(room), now["rooms"].get(room), move)
            for k in ("placement_before", "placement_after"):
                if fabric_truth.placement_is_readable(a.get(k)):
                    b[k] = SH.compose(a[k], *move)
            if isinstance(a.get("note"), dict):
                b["note"] = _moved_note(a["note"], move, was, now)
            moved[room] = b
        new["proposal"] = {**rec["proposal"], "rooms": moved}
    return new


def _moved_affine(aff: list, move: tuple) -> list[float]:
    """A robovac link's to_m (its own map's units to the house's metres: [a, b, c, d, e, f], vacuum_import._apply)
    followed by the move: the same rigid move every point of the floor takes."""
    turn, about, shift = move
    c, s = math.cos(turn), math.sin(turn)
    a, b, c0, d, e, f = (float(v) for v in aff)
    ox, oy = c0 - about[0], f - about[1]
    return [c * a - s * d, c * b - s * e, c * ox - s * oy + about[0] + shift[0],
            s * a + c * d, s * b + c * e, s * ox + c * oy + about[1] + shift[1]]


def _moved_link(lk: dict[str, Any], move: tuple) -> dict[str, Any]:
    """A robovac's link on this floor, moved: its to_m, its dock's place in the house and the fit it was made with,
    and the links it keeps to put back (an anchoring's, an automatic line-up's on this same floor), so each Undo of
    theirs puts back a link in the house's new frame."""
    out = dict(lk)
    if isinstance(lk.get("to_m"), list) and len(lk["to_m"]) == 6:
        out["to_m"] = _moved_affine(lk["to_m"], move)
    d = lk.get("dock")
    if isinstance(d, dict) and d.get("x_m") is not None and d.get("y_m") is not None:
        x, y = SH.moved((d["x_m"], d["y_m"]), *move)
        out["dock"] = {**d, "x_m": x, "y_m": y}
    if isinstance(lk.get("fit"), dict) and lk["fit"].get("origin_x_m") is not None:
        out["fit"] = SH.compose(lk["fit"], *move)
    if isinstance(lk.get("before_anchor"), dict):
        out["before_anchor"] = _moved_link(lk["before_anchor"], move)
    auto = lk.get("auto_linked")
    if isinstance(auto, dict) and isinstance(auto.get("before"), dict) \
            and str(auto["before"].get("floor_id") or DEFAULT_FLOOR_ID) == str(lk.get("floor_id") or DEFAULT_FLOOR_ID):
        out["auto_linked"] = {**auto, "before": _moved_link(auto["before"], move)}
    return out


def _moved_spots(items: Any, floor: str | None, move: tuple) -> Any:
    """A robovac's own records of where it stood (its walker's points, its Wi-Fi readings), those on this floor moved;
    floor None: every one (the Beacon program's survey cells, a list of the floor's own)."""
    if not isinstance(items, list):
        return items
    out = []
    for r in items:
        if _on_spot(r, floor):
            x, y = SH.moved((r["x_m"], r["y_m"]), *move)
            r = {**r, "x_m": x, "y_m": y}
        out.append(r)
    return out


def _on_spot(r: Any, floor: str | None) -> bool:
    """A record of where a robovac stood that a move of `floor` moves (floor None: a list of the floor's own)."""
    return isinstance(r, dict) and (floor is None or str(r.get("floor_id") or "") == floor) and r.get("x_m") is not None and r.get("y_m") is not None


def _list_floor(store: str, floor: str) -> str | None:
    """The floor a list's entries are tested for (_on_spot): the Beacon program's survey cells are kept per floor."""
    return None if store == BEACON else floor


def _back(p: Any, move: tuple) -> list[float]:
    """Where SH.moved's point stood before the move: the move turned back, to the millimetre the stores keep."""
    turn, about, shift = move
    c, s = math.cos(turn), math.sin(turn)
    x, y = float(p[0]) - shift[0] - about[0], float(p[1]) - shift[1] - about[1]
    return [round(about[0] + x * c + y * s, 3), round(about[1] - x * s + y * c, 3)]


def _spot_fp(r: dict) -> str:
    """One robovac record (a walker's point, a Wi-Fi reading), as a move left it: whether it is still that, there."""
    return hashlib.sha256(json.dumps(r, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _ledger_item(store: str, path: list, was: Any, now: Any, floor: str, move: tuple) -> dict[str, Any]:
    """What a move's Undo needs of a scan record or a robovac record it changed, never the whole record (a record's
    details, a robovac's thousands of readings): each field the move changed, as it was, with a fingerprint of how the
    move left it (a record: its placement and each room's Take; a link: LINK_FIELDS); for a list (a robovac's walker
    points, its Wi-Fi readings, the Beacon program's survey cells) each entry of the floor it moved, by a fingerprint of
    the entry as left, with where it stood only where turning the move back doesn't give it to the millimetre. A list's
    `was` and `now` pair entry for entry: the list as it stood when the move wrote it, and what it wrote (_moved_spots)."""
    from . import scan_correct as SC  # noqa: PLC0415
    item: dict[str, Any] = {"store": store, "path": path}
    if store == BEACON or path[0] in ("pending", "wifi"):
        fl = _list_floor(store, floor)
        entries = []
        for a, b in zip(was if isinstance(was, list) else [], now if isinstance(now, list) else []):
            if _on_spot(a, fl) and _on_spot(b, fl):
                e = [_spot_fp(b)]
                if json.dumps(_back((b["x_m"], b["y_m"]), move)) != json.dumps([a["x_m"], a["y_m"]]):
                    e += [a["x_m"], a["y_m"]]
                entries.append(e)
        item["entries"] = entries
        return item
    if store == RECORDS and path[0] == SH.PLACES:
        fields = [["replaced"]]                       # a place's re-place ledger (_moved_replaces)
    elif store == RECORDS:
        rooms = {**(((was if isinstance(was, dict) else {}).get("proposal") or {}).get("rooms") or {}),
                 **(((now if isinstance(now, dict) else {}).get("proposal") or {}).get("rooms") or {})}
        fields = [["placement"], *(["proposal", "rooms", r] for r in rooms)]
    else:
        fields = [list(f) for f in LINK_FIELDS]
    item["fields"] = []
    for at in fields:
        a = SC._get(was, at) if isinstance(was, dict) else SC._GONE  # noqa: SLF001
        b = SC._get(now, at) if isinstance(now, dict) else SC._GONE  # noqa: SLF001
        if SC._fp(a) != SC._fp(b):  # noqa: SLF001
            item["fields"].append({"at": at, "before": [] if a is SC._GONE else [copy.deepcopy(a)], "after": SC._fp(b)})  # noqa: SLF001
    return item


def _with(d: dict, at: list, value: Any) -> dict:
    """`d` with the field at `at` set to `value` (removed: _GONE), as a new dict down to it, never edited in place."""
    from . import scan_correct as SC  # noqa: PLC0415
    out = dict(d)
    if len(at) > 1:
        out[at[0]] = _with(d.get(at[0]) if isinstance(d.get(at[0]), dict) else {}, at[1:], value)
    elif value is SC._GONE:  # noqa: SLF001
        out.pop(at[0], None)
    else:
        out[at[0]] = copy.deepcopy(value)
    return out


def _put_back_item(it: dict, data: dict, floor: str, move: tuple | None, linked_back: bool = False) -> tuple[int, int]:
    """One compact ledger item (_ledger_item) put back on its store's data: each field still as the move left it, each
    list entry still that, there (the move turned back); (put back, left as changed since). A list's entry of the floor
    the ledger doesn't hold (recorded, or changed, since the move) is in the frame the move left: turned back with the
    rest where its robovac's link went back exactly (`linked_back`: what it recorded since went through the moved link),
    else left and counted. Records are replaced, never edited in place (an executor may be reading them)."""
    from . import scan_correct as SC  # noqa: PLC0415
    cur = SC._get(data, it["path"])  # noqa: SLF001
    done = left = 0
    if "entries" in it:
        if not isinstance(cur, list) or move is None:
            return 0, 0
        fl = _list_floor(it["store"], floor)
        want: dict[str, list] = {}
        for e in it["entries"]:
            want.setdefault(e[0], []).append(e[1:] or None)
        out = []
        for r in cur:
            if _on_spot(r, fl):
                spots = want.get(_spot_fp(r))
                if spots or linked_back:
                    was = (spots.pop() if spots else None) or _back((r["x_m"], r["y_m"]), move)
                    r = {**r, "x_m": was[0], "y_m": was[1]}
                    done += 1
                else:
                    left += 1
            out.append(r)
        if done:
            SC._put(data, it["path"], out)  # noqa: SLF001
        return done, left
    if not isinstance(cur, dict):
        return 0, len(it.get("fields") or [])
    new = cur
    for f in it.get("fields") or []:
        if SC._fp(SC._get(new, f["at"])) != f["after"]:  # noqa: SLF001
            left += 1
            continue
        new = _with(new, f["at"], f["before"][0] if f["before"] else SC._GONE)  # noqa: SLF001
        done += 1
    if new is not cur:
        SC._put(data, it["path"], new)  # noqa: SLF001
    return done, left


def _running(hass: HomeAssistant, stores: list) -> list[str]:
    """The robovacs (of these stores) with a room location run going or starting, or a clean the Beacon program has
    open or is still writing up (robot_beacon: its outing, then `closing` until its dock reading, record, floor reached,
    survey cells and points are written): each records where it stands through the link of the moment into records no
    move carries (a run's stops through a copy of its link taken at its start, vacuum_run; the program's pauses,
    stills, floor reached and survey cells in its own store), so a floor's move or Undo under it would leave them in
    the frame the floor left."""
    from . import robot_fleet as RF  # noqa: PLC0415
    from .vacuum_run import engine_now  # noqa: PLC0415
    out = []
    for vs in stores:
        eng = engine_now(hass, vs)
        bk = getattr(vs, "_beacon", None)
        if (eng is not None and (eng.running or getattr(eng, "_starting", False))) \
                or getattr(bk, "o", None) is not None or getattr(bk, "closing", None):
            out.append(RF.name_of(hass, vs))
    return out


def _refuse_running(names: list[str]) -> None:
    if names:
        raise Refused("robovac_running", "The robovac " + ", ".join(names) + " is cleaning or on a room location run. Let it finish, or "
                      "stop it on its card, then try again: nothing was changed.", robovac=", ".join(names))


def _more_stores(hass: HomeAssistant) -> dict[str, Any]:
    """The stores a floor's move writes beyond a scan's correction's (scan_correct._stores), by the ledger's names:
    the scan records', each robovac's, the Beacon program's manifest once loaded. Each holds `.data` and saves with
    async_save()."""
    from . import robot_beacon_store as BS  # noqa: PLC0415
    from . import robot_fleet as RF  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    return {RECORDS: dom.get(DATA_SCAN_HISTORY), **{ROBOVAC + str(vs.robot_id): vs for vs in RF.loaded(hass)}, BEACON: dom.get(BS.DATA_STORE)}


def _backup_keys(robots: list[str]) -> list[str]:
    """What a move's and an Undo's backups hold: the stores of the scan's correction, the scan records', and each
    robovac's whose records the move changes (robot ids)."""
    from .robot_fleet import store_key  # noqa: PLC0415
    return [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY,
            SCAN_HISTORY_STORE_KEY, *(store_key(r) for r in robots)]


async def move_floor(hass: HomeAssistant, floor_id: str, accept_warning: bool = False, shown: str | None = None) -> dict[str, Any]:
    """Move the upper floor `floor_id` as a whole by its check's suggestion, after a backup (the module's words), only
    where that is the move the card showed (`shown`, the pair's token: scan_history.same_as_shown): {ok, moved: {kind:
    n}, backup_id, lower}."""
    from . import house3d_store as H  # noqa: PLC0415
    from . import scan_correct as SC  # noqa: PLC0415 — its ledger's arithmetic: a copy of each record and its fingerprint
    from .ws_backup import _auto_backup  # noqa: PLC0415
    await _load_more(hass)
    try:
        p, move, lower = await _the_move(hass, floor_id)
    except Refused as err:
        if err.code == "nothing":
            _report(hass, ["refused_nothing"])
        raise
    SH.same_as_shown(shown, _move_said(p), lambda words: _report(hass, words))           # the evidence changed since the card was shown: nothing moves
    warn = _warning(p)
    if warn and not accept_warning:
        raise Refused(warn["code"], warn["message"], needs="accept_warning")
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    was = _places(hass, floor_id)
    w = _what_moves(hass, floor_id, move, was)
    carry, plans = w["carry"], w["plans"]
    hs, rec_ids = _records_on(hass, floor_id)
    rp_ids = _replaces_on(hs, {str(m["id"]) for m in plans})
    robots = _robots(hass, floor_id)
    # A robovac cleaning with the Beacon program recording, or on a room location run: refused plainly, never ended
    # (its clean and what it records stay whole).
    _refuse_running(_running(hass, [vs for vs, _paths in robots]))
    if robots:
        from . import robot_beacon_store as BS  # noqa: PLC0415
        await BS.store_for(hass)                      # the Beacon program's survey cells move with the floor (else: as loaded)
    backup_id = await _auto_backup(hass, "Before moving the floor '" + floor_id + "' over the floor below",
                                   _backup_keys([str(vs.robot_id) for vs, _paths in robots]))
    if not backup_id:
        _report(hass, ["refused_backup_failed"])
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    stores = {**st, **_more_stores(hass)}
    points = sorted(carry["points"])
    paths: list = []
    for path in SC._paths({**carry, "rooms": {**carry["rooms"], **w["circles"]}, "furniture": {k: [] for k in w["pieces"]}},  # noqa: SLF001
                          carry["map_id"], carry["map_id"], points) \
            + [("maps", ["maps", {"id": mid}]) for mid in [m["id"] for m in plans] + _kept_maps(ms, floor_id)] \
            + [("house3d", ["lights", eid]) for eid in w["runs"]] \
            + [(RECORDS, [SH.KEY, rid]) for rid in rec_ids] + [(RECORDS, [SH.PLACES, pid]) for pid in rp_ids]:
        if path not in paths:                         # each record once: a second copy would find the first put back
            paths.append(path)
    before = []
    for name, path in paths:
        s_ = stores.get(name)
        v = SC._get(getattr(s_, "data", None), path) if s_ is not None else SC._GONE  # noqa: SLF001
        before.append({"store": name, "path": path, "before": [] if v is SC._GONE else [copy.deepcopy(v)]})  # noqa: SLF001
    notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    place = {m["id"]: {"before": copy.deepcopy(mdl.map_transform(m["id"])), "note": copy.deepcopy(notes.get(m["id"]))} for m in plans}
    had, prior = LEDGER in mdl.data, mdl.data.get(LEDGER)
    moved: dict[str, int] = {}
    written: list[dict] = []                          # the robovacs' and the survey cells' ledger items, as written
    try:
        for m in plans:
            await mdl.async_put_map_placement(m["id"], SH.compose(place[m["id"]]["before"], *move), place[m["id"]]["note"])
        moved = dict(await PC.write_moves(hass, carry, [*PC.KINDS, "openings"]))
        for name, geo in w["circles"].items():
            if (await st["fabric"].async_correct_room(floor_id, name, geo)).get("ok"):
                moved["rooms"] = moved.get("rooms", 0) + 1
        house = st["house3d"]
        if (w["pieces"] or w["runs"]) and house is not None:
            async with house.lock:
                if await house.async_write(H.apply_edit(house.data, {k: v for k, v in (("pieces", w["pieces"]), ("lights", w["runs"])) if v})):
                    moved["furniture"], moved["runs"] = len(w["pieces"]), len(w["runs"])
        for m in plans:
            await mdl.async_rederive_map_fracs(m["id"], m)
        if cal is not None:
            for m in plans:
                await cal.async_remap_from_metres(m["id"])
            await cal.store.async_save(cal.data)
        # What other presses recorded on this floor, carried along against where everything now stands.
        now = _places(hass, floor_id)
        _carry_scans(ms, floor_id, place, was, now, move)
        await ms.store.async_save(ms.data)
        moved_notes = mdl.data.get("plans_moved_from")
        for mid, v in place.items():
            if v["note"] is not None and isinstance(moved_notes, dict):
                moved_notes[mid] = _moved_note(v["note"], move, was, now)
        if (rec_ids or rp_ids) and hs is not None:
            for rid in rec_ids:
                hs.data[SH.KEY][rid] = _moved_record(hs.data[SH.KEY][rid], move, was, now)
            # The re-places' ledgers too (review 2026-12-27, round 3): else a place re-placed before reads as lined up by
            # hand after the move, and its Undo as moved since.
            stood = {mid: (v["before"], mdl.map_transform(mid)) for mid, v in place.items()}
            for pid in rp_ids:
                hs.data[SH.PLACES][pid] = _moved_replaces(hs.data[SH.PLACES][pid], move, stood, was, now)
            await hs.async_save()
            if rec_ids:
                moved["scans"] = len(rec_ids)
        # The robovacs and the Beacon program's survey cells last: a last look at every robovac (one started since
        # refuses the move, everything put back below, nothing of any robovac yet changed), then each written with no
        # await from that look to the last write, its ledger item built from what stood there then and what the move
        # wrote, pair for pair (a reading added or dropped while the rest moved shifts no pair); then saved.
        robots = _robots(hass, floor_id)
        _refuse_running(_running(hass, [vs for vs, _qs in robots]))
        bst = stores.get(BEACON)
        cells = ((getattr(bst, "data", None) or {}).get("survey") or {}).get(floor_id)
        for name, data, q in [*((ROBOVAC + str(vs.robot_id), vs.data, q) for vs, qs in robots for q in qs),
                              *([(BEACON, bst.data, ["survey", floor_id])] if isinstance(cells, list) and cells else [])]:
            cur = SC._get(data, q)  # noqa: SLF001
            new = _moved_link(cur, move) if q == ["link"] else _moved_spots(cur, _list_floor(name, floor_id), move)
            data[q[0]] = new if len(q) == 1 else {**data[q[0]], q[1]: new}       # replaced, never edited in place
            written.append(_ledger_item(name, q, cur, new, floor_id, move))
        for vs, _qs in robots:
            await vs.async_save()
        if any(it["store"] == BEACON for it in written):
            await bst.async_save()
        moved.update(plans=len(plans) - w["robovac_maps"], robovac_maps=w["robovac_maps"], robovac_points=w["robovac_points"],
                     robovacs=sum(1 for _vs, qs in robots if ["link"] in qs))
        items = []
        for b in before:
            s_ = stores.get(b["store"])
            now_v = SC._get(getattr(s_, "data", None), b["path"]) if s_ is not None else SC._GONE  # noqa: SLF001
            if b["store"] == RECORDS:
                items.append(_ledger_item(b["store"], b["path"], b["before"][0] if b["before"] else SC._GONE, now_v, floor_id, move))  # noqa: SLF001
            else:
                items.append({**b, "after": SC._fp(now_v)})  # noqa: SLF001
        items += written
        s = p["suggest"]
        entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "lower": lower["id"], "lower_name": lower["name"], "backup_id": backup_id,
                 "items": items, "move": {"turn": move[0], "about": list(move[1]), "shift": list(move[2])}, "source": p["source"],
                 "moves_m": s["moves_m"], "robovac": w["robovac_maps"] + w["robovac_points"] + moved["robovacs"],
                 "placements": {mid: {**v, "after": SC._fp(mdl.map_transform(mid))} for mid, v in place.items()}}  # noqa: SLF001
        # The ledger replaced, never edited in place: on a failure below `prior` is what memory goes back to (C5).
        mdl.data[LEDGER] = {**(prior if isinstance(prior, dict) else {}), floor_id: [*_moves(mdl, floor_id), entry][-MOVES_KEPT:]}
        await mdl.store.async_save(mdl.data)
    except Exception as err:
        if not isinstance(err, Refused):
            _LOGGER.exception("PadSpan: moving a floor over the one below failed; putting everything back")
        if had:                                       # memory says no move happened, before any save below writes it
            mdl.data[LEDGER] = prior
        else:
            mdl.data.pop(LEDGER, None)
        # The robovacs only as far as they were written (what they recorded meanwhile with them, _put_back_item).
        await _put_back(hass, before + written, force=True, floor=floor_id, move={"turn": move[0], "about": list(move[1]), "shift": list(move[2])})
        for mid, v in place.items():
            await mdl.async_put_map_placement(mid, v["before"], v["note"], exact=True)
        if isinstance(err, Refused):
            raise
        _report(hass, ["refused_failed"])
        raise Refused("failed", "The move couldn't be finished, so everything was put back as it was.") from None
    _invalidate(hass)
    s = p["suggest"]
    _report(hass, ["moved", f"moved_by_{p['source']}", _band(s["moves_m"]), *(["turned"] if abs(s["turn"]) > 1e-4 else []),
                   *(["moved_warned"] if warn else [])])
    return {"ok": True, "moved": moved, "backup_id": backup_id, "lower": lower["name"]}


async def _put_back(hass: HomeAssistant, items: list[dict], force: bool = False, floor: str = "",
                    move: dict | None = None) -> tuple[int, int, list[str]]:
    """Each record put back while still as the move left it (`force`: a move cut short, from whole copies): a scan's
    correction's own put-back for its stores; for the scan records' and the robovacs' the ledger's fields and list
    entries one by one (_put_back_item: a robovac's link rewritten by its own work since, or readings added while it
    cleaned, never keep the rest from going back), the robovacs' first and at once, after a last look that none of them
    has a run going (_running); each robovac's link before its lists, so what it recorded since through the moved link
    goes back with it where the link went back exactly. (put back, left as changed since, the robovacs with something
    left so, by name)."""
    from . import robot_fleet as RF  # noqa: PLC0415
    from . import scan_correct as SC  # noqa: PLC0415 — the same put-back as a scan's correction: each record while still as left
    more = _more_stores(hass)
    is_mine = lambda it: it["store"] in (RECORDS, BEACON) or it["store"].startswith(ROBOVAC)  # noqa: E731
    mine = sorted((it for it in items if is_mine(it)), key=lambda it: it["path"] != ["link"])
    if not force:
        _refuse_running(_running(hass, [more[n] for n in dict.fromkeys(it["store"] for it in mine) if n.startswith(ROBOVAC) and more.get(n) is not None]))
    mv = (float(move["turn"]), tuple(move["about"]), tuple(move["shift"])) if isinstance(move, dict) else None
    done = left = 0
    touched: dict[str, Any] = {}
    names: list[str] = []
    linked_back: set[str] = set()
    for it in mine:
        s_ = more.get(it["store"])
        data = getattr(s_, "data", None)
        if data is None:
            continue
        if "fields" in it or "entries" in it:
            d, lf = _put_back_item(it, data, floor, mv, it["store"] in linked_back)
            if it["path"] == ["link"] and it["store"].startswith(ROBOVAC) and not lf:
                linked_back.add(it["store"])
        elif not force and SC._fp(SC._get(data, it["path"])) != it["after"]:  # noqa: SLF001
            d, lf = 0, 1
        else:
            SC._put(data, it["path"], it["before"][0] if it["before"] else SC._GONE)  # noqa: SLF001
            d, lf = 1, 0
        done, left = done + d, left + lf
        if d:
            touched[it["store"]] = s_
        if lf and it["store"].startswith(ROBOVAC) and RF.name_of(hass, s_) not in names:
            names.append(RF.name_of(hass, s_))
    d, lf = await SC._put_back(hass, [it for it in items if not is_mine(it)], force=force)  # noqa: SLF001
    # Every store put back is saved, one failed save never keeping the others from theirs, nor the caller from putting
    # the plans' placements back: memory is put back whole, and the next save of a store that failed writes it (the
    # records' raises, scan_history.ScanHistoryStore.async_save; SafeStore puts each failure in the log and Repairs).
    for s_ in touched.values():
        try:
            await s_.async_save()
        except Exception:  # noqa: BLE001
            _quiet_error("floor_stack:put_back_save")
    return done + d, left + lf, names


async def undo(hass: HomeAssistant, floor_id: str, shown: str | None = None) -> dict[str, Any]:
    """Put back everything the floor's newest move changed: {ok, put_back, left_as_is}. Only the move the card showed as
    the newest (`shown`, its token: scan_history.same_as_shown). Refused when a plan of the floor was moved again since
    (the backup taken before the move is then the way back). An older move of the floor is then the one its Undo puts
    back."""
    from . import scan_correct as SC  # noqa: PLC0415
    from .ws_backup import _auto_backup  # noqa: PLC0415
    st = _stores(hass)
    mdl = st["model"]
    moves = _moves(mdl, floor_id)
    if not moves:
        raise Refused("nothing", "There is no move of this floor to undo.")
    led = moves[-1]
    SH.same_as_shown(shown, _undo_said(led), lambda words: _report(hass, words))
    pl = led.get("placements") or {}
    if any(SC._fp(mdl.map_transform(mid)) != v.get("after") for mid, v in pl.items()):  # noqa: SLF001
        _report(hass, ["undo_refused"])
        raise Refused("moved_since", "A plan of this floor was moved again since, so the move can't be undone here. "
                      "Restore the backup made before it instead (Manage, Data, Backup & Restore).")
    await _load_more(hass)
    await SH.async_get_store(hass)
    if any(it.get("store") == BEACON for it in led.get("items") or []):
        from . import robot_beacon_store as BS  # noqa: PLC0415
        await BS.store_for(hass)                      # the survey cells the move carried go back too
    robots = sorted({it["store"][len(ROBOVAC):] for it in led.get("items") or [] if str(it.get("store") or "").startswith(ROBOVAC)})
    more = _more_stores(hass)
    _refuse_running(_running(hass, [more[ROBOVAC + r] for r in robots if more.get(ROBOVAC + r) is not None]))
    backup_id = await _auto_backup(hass, "Before undoing a floor's move over the floor below", _backup_keys(robots))
    if not backup_id:
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    try:
        done, left, names = await _put_back(hass, led.get("items") or [], floor=floor_id, move=led.get("move"))
        for mid, v in pl.items():
            await mdl.async_put_map_placement(mid, v["before"], v["note"], exact=True)
    except Refused:
        raise                                         # a run started since: nothing was put back
    except Exception:
        # The ledger keeps the move (memory and file as they were): a second Undo puts back what is still as it left.
        _LOGGER.exception("PadSpan: undoing a floor's move failed part way")
        _report(hass, ["refused_failed"])
        raise Refused("undo_failed", "The undo couldn't be finished. Restore the backup made before the move instead "
                      "(Manage, Data, Backup & Restore).") from None
    # Done: memory says so, whether or not the file's save below goes through (C5).
    ledger = {k: v for k, v in (mdl.data.get(LEDGER) or {}).items() if k != floor_id}
    if len(moves) > 1:
        ledger[floor_id] = moves[:-1]
    if ledger:
        mdl.data[LEDGER] = ledger
    else:
        mdl.data.pop(LEDGER, None)
    try:
        await mdl.store.async_save(mdl.data)
    except Exception:  # noqa: BLE001 — the undo stands; the next save of the model writes its ledger
        _LOGGER.exception("PadSpan: a floor's move was undone, but its ledger could not be saved")
    _invalidate(hass)
    _report(hass, ["undone"])
    return {"ok": True, "put_back": done, "left_as_is": left, "backup_id": backup_id, **({"left_robovac": ", ".join(names)} if names else {})}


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
    except SH.Refused as err:                          # its own, and scan_history's (same_as_shown)
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_check"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_check(hass: HomeAssistant, connection, msg) -> None:
    """Whether each floor sits over the one below, by the house's stairwells, outside walls and scans of several
    storeys, and the move suggested where one is off. Writes nothing."""
    async def work() -> dict[str, Any]:
        return await check(hass)
    await _answer(connection, msg, work)


_FLOOR = vol.All(str, vol.Length(min=1, max=64))
_SHOWN = vol.All(str, vol.Length(max=64))


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_preview", vol.Required("floor_id"): _FLOOR})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_preview(hass: HomeAssistant, connection, msg) -> None:
    """What moving a floor over the one below would move. Writes nothing."""
    async def work() -> dict[str, Any]:
        return await preview_move(hass, msg["floor_id"])
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_move", vol.Required("floor_id"): _FLOOR,
                                  vol.Optional("shown"): _SHOWN, vol.Optional("accept_warning", default=False): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_move(hass: HomeAssistant, connection, msg) -> None:
    """Move a floor as a whole by the check's suggestion, after a backup: its plans, everything on it and the robovac.
    shown: the pair's token from the check, refused when the move worked out now is another. The scan records' lock
    held too: a Take or a scan's answer meanwhile would work on the floor where it was."""
    async def work() -> dict[str, Any]:
        async with _lock(hass), SH._lock(hass):  # noqa: SLF001
            return await move_floor(hass, msg["floor_id"], msg.get("accept_warning", False), msg.get("shown"))
    await _answer(connection, msg, work)


@websocket_api.websocket_command({"type": "padspan_ha/floor_stack_undo", vol.Required("floor_id"): _FLOOR, vol.Optional("shown"): _SHOWN})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_floor_stack_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo a floor's newest move: each record put back while still as the move left it. shown: that move's token from
    the check, refused when the newest move is another."""
    async def work() -> dict[str, Any]:
        async with _lock(hass), SH._lock(hass):  # noqa: SLF001 — the scan records' lock too, as for the move
            return await undo(hass, msg["floor_id"], msg.get("shown"))
    await _answer(connection, msg, work)


WS_COMMANDS = (ws_floor_stack_check, ws_floor_stack_preview, ws_floor_stack_move, ws_floor_stack_undo)
