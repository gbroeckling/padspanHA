# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""A room scan corrects its room and its floor plan's scale (owner, 2026-12-18: "That is the purpose of the lidar";
"Get the lidar data and correct the room").

A room scan (ws_maps.ws_maps_scan_create: a RoomPlan JSON or USDZ, or a DXF; saved as a plan of kind "scan") is in
true metres. A room traced on a floor plan is only as true as the plan's scale, and a plan's scale is often a guess
(the owner's upper floor was given the main floor's size and came out about a third too big). So the scan is matched
to a room traced on a plan of its floor, laid over it, and says how far off the plan is; and, when the owner presses
"Correct the plan from this scan", the plan takes the scale the room says.

What is stored where, and what a correction changes:
  the plan's placement   model store map_transforms[id] (origin, the two scales, turn, lean): the one link between
                         the picture's fractions and the house's metres. Its two scales change, and its origin so the
                         room stays where it is in the house; its turn and lean stay.
  what is drawn on it    maps store, fractions of the picture: room_bounds (the rooms traced on it) never change,
                         but for the one room whose outline the owner takes from the scan.
  what stands on it      metres, the truth every view reads: the rooms' shapes, receivers, lights and sensors, fixed
                         beacons and signal walls (fabric store); calibration points' places (calibration store, their
                         readings never touched); sub-zones; Live Aboard's furniture and drawn doors and windows. Each
                         is moved to where its spot on the picture now is (plan_carry.moves_between: carry-along's
                         own arithmetic and its own writers).
  the scan's own plan    carried with the plan where it already lies (its turn kept), laid on the room only where it
                         doesn't yet; other scans used carried, or left where not placed (the section "Where a scan lies").
What stays: the calibration points the robovac recorded (a run's or a clean's stops, the walker's accepted points). Their
places never came from a click on this picture: each is where the robovac's own map, in its lidar's true metres, said it
stood, carried into the house by its link (vacuum_import: a turn and a shift, no scale; vacuum_use.stop_point stores
them with no plan of their own, map_id ""). Moved with the picture they would shrink with it, no longer agree with the
robovac's map or with every later stop it records through the same link, and no line-up could put that right. Left
where they are, they sit off the corrected rooms by as much as the plan moved under them: little near the scanned room,
which stays where it is, more the further from it. Lining the robovac's map up again (robot_lineup.py) puts the stops it
records from then on on the corrected rooms; it never moves a point already recorded (calibration is never touched
there). The preview counts them (kept.robovac_points) so the card can say so.
Nothing changes until the owner presses. A backup is taken first, and a ledger (model store "scan_corrections", the
last correction of each plan) holds a copy of every record as it was, so one Undo puts each back exactly, unless it has
been changed since; the plan moved or measured again since stops the Undo whole.

The fit, pure (fit_plan): both outlines are read as rectangles from their walls (rect_of: on each side the line the
most wall runs along), so a short stretch of wall the scanner put too far out, or a notch traced on the plan, does not
move a side. The drawn room's rectangle at the plan's present scale against the scan's gives the plan's two new scales:
each direction its own where the room's walls run along the picture's edges (within AXIS_DEG), one for both otherwise
(the room cannot tell the two apart: a second room could). A picture within SQUARE of square pixels, or of the plan's
own proportions, is taken as such: a traced outline is not more exact than that. The scan lies on the drawn room the way
round that leaves a metre closest to the same share of the picture both ways (both_ways where the other is possible
too, and the owner may turn it). A room that is not a rectangle (an L) takes one scale from the two areas. A scan that,
fitted, shares less than MATCH of its area with the traced room, or would bend the plan beyond STRETCH, is refused: it
can't say this room's size (another room, or a rough tracing).

By hand (the section of that name below): where the fit has a question, or the owner doubts it, he lines the scan up
himself, laid over the plan or by tie points, and his line-up goes through the same preview, backup, carry-along and Undo.

Several rooms (the section of that name): one rectangle can't check its own stretch, so where other scanned rooms bear on
the plan (other scans matched to other rooms traced on it, or the other rooms of a scan of several), the plan's two
scales come from all of them together, each room's way round settled by the others where they can, each room's own say
shown beside the rooms' together, one that disagrees named (left out only by the owner's tick). A scan of a room the plan
was not corrected from checks the correction already made (`check`). One correction, one ledger, one Undo.

Rooms picked together (2026-12-21: the owner's open-plan living room and kitchen, one scan round both): the scan is fitted
to the outline the picked rooms make together on one drawn plan (roomplan_import.union_outline), through the same fit,
warnings, size note, rooms together and way round; each room keeps its own traced outline. Rooms traced on different
plans are a whole floor's (the section of that name): each plan corrected by its own rooms in one correction. A scan
with no room outline is refused with what is wrong (_no_outline_words), and lined up by hand by its walls instead
(_walls_box).

The opt-in usage report counts each correction by how it was made and how far off the plan was, and each Undo, in words
and bands only (report_words; telemetry.SCAN_CORRECT_EVENTS): never a room, a plan, a size or an id.
"""
from __future__ import annotations

import calendar
import copy
import hashlib
import itertools
import json
import logging
import math
import re
import time
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from . import fabric_truth
from . import plan_carry as PC
from . import roomplan_import as RP
from .const import (CALIBRATION_STORE_KEY, DATA_CALIBRATION, DATA_FABRIC, DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DATA_SUBZONES,
                    DEFAULT_FLOOR_ID, DOMAIN, FABRIC_STORE_KEY, HOUSE3D_STORE_KEY, MAPS_STORE_KEY, MODEL_STORE_KEY,
                    SUBZONES_STORE_KEY)
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

SIDE_TOL_M = 0.15          # walls within this of one another are one line of a room's side
AXIS_DEG = 20.0            # a room whose walls run within this of the picture's edges measures each direction apart
SQUARE = 0.03              # a picture within this of square pixels is taken as such (within plan_ai.SCALE_AXES_AGREE of
                           # the plan's own proportions: one scale, the plan's size alone; _axes_agree)
STEP_MAX_M = 1.0           # a scan off its rectangle by at most this, ...
STEP_SHARE = 0.5           # ...along at most this share of one side, is "a rectangle but for a step"
FACTOR = (0.25, 4.0)       # a correction outside this is not the same room
MATCH = 0.85               # a fitted scan and its traced room sharing less of their area than this: the scan can't say the scale
STRETCH = 0.15             # a correction leaving a metre this much more of the picture one way than the other, and more so
                           # than now (by more than SQUARE): it bends the plan to another room's shape
TIE = 0.03                 # two ways round this close in overlap: the scan fits both
SPAN = 0.6                 # a one-room scan's outline spans at least this share of its walls each way (only for a scan whose
                           # walls were kept nowhere: _scan_rooms says why it remains)
LEDGER = "scan_corrections"
OUTLINES: tuple[str, ...] = ("drawn", "rectangle", "scanned")
ALREADY = 0.005            # a plan within this of the scan's scale both ways, nothing on it moving a centimetre: already right


# ══ The fit (pure) ═════════════════════════════════════════════════════════════

def rect_of(P: list) -> dict[str, Any] | None:
    """The rectangle a room's outline is, read from its walls: their main direction (by length, modulo a quarter turn),
    and on each of its four sides the line the most wall runs along (walls within SIDE_TOL_M of one another are one
    line), so a short step or notch off a side does not move it. {angle, cx, cy, w, h, box}: w along `angle` (within
    ±45°), h across it; box the sides in the turned frame. None with no wall each way on each side."""
    if not isinstance(P, list) or len(P) < 3:
        return None
    turn = RP._main_turn([(P[i - 1], P[i]) for i in range(len(P))])  # noqa: SLF001
    c, s = math.cos(turn), math.sin(turn)
    Q = [(float(x) * c - float(y) * s, float(x) * s + float(y) * c) for x, y, *_ in P]
    lim = math.sin(math.radians(15))
    across: list[tuple[float, float]] = []
    down: list[tuple[float, float]] = []
    for a, b in zip(Q[-1:] + Q[:-1], Q):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        if ln < 1e-9:
            continue
        if abs(dy) <= ln * lim:
            across.append(((a[1] + b[1]) / 2, ln))
        elif abs(dx) <= ln * lim:
            down.append(((a[0] + b[0]) / 2, ln))

    def side(lines: list, lo: float, hi: float, low: bool) -> float | None:
        mid = (lo + hi) / 2
        cand = sorted((p, ln) for p, ln in lines if (p < mid) == low)
        best: tuple[float, float] | None = None
        i = 0
        while i < len(cand):
            j = i
            while j + 1 < len(cand) and cand[j + 1][0] - cand[i][0] <= SIDE_TOL_M:
                j += 1
            grp = cand[i:j + 1]
            tot = sum(ln for _, ln in grp)
            if best is None or tot > best[1] + 1e-9:
                best = (sum(p * ln for p, ln in grp) / tot, tot)
            i = j + 1
        return best[0] if best else None
    xs, ys = [q[0] for q in Q], [q[1] for q in Q]
    x0, x1 = side(down, min(xs), max(xs), True), side(down, min(xs), max(xs), False)
    y0, y1 = side(across, min(ys), max(ys), True), side(across, min(ys), max(ys), False)
    if None in (x0, x1, y0, y1) or x1 - x0 <= 1e-6 or y1 - y0 <= 1e-6:
        return None
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return {"angle": -turn, "cx": mx * c + my * s, "cy": -mx * s + my * c, "w": x1 - x0, "h": y1 - y0, "box": (x0, y0, x1, y1)}


def _extent(P: list) -> dict[str, Any] | None:
    """An outline's bounding rectangle along its walls' main direction, in rect_of's terms: for an outline that is not
    a rectangle (an L), on whose sides no one wall line can say where the side is."""
    if not isinstance(P, list) or len(P) < 3:
        return None
    turn = RP._main_turn([(P[i - 1], P[i]) for i in range(len(P))])  # noqa: SLF001
    c, s = math.cos(turn), math.sin(turn)
    Q = [(float(x) * c - float(y) * s, float(x) * s + float(y) * c) for x, y, *_ in P]
    x0, x1, y0, y1 = min(q[0] for q in Q), max(q[0] for q in Q), min(q[1] for q in Q), max(q[1] for q in Q)
    if x1 - x0 <= 1e-6 or y1 - y0 <= 1e-6:
        return None
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    return {"angle": -turn, "cx": mx * c + my * s, "cy": -mx * s + my * c, "w": x1 - x0, "h": y1 - y0, "box": (x0, y0, x1, y1)}


def _axes_agree() -> float:
    """plan_ai.SCALE_AXES_AGREE: across and down within this of each other are one scale (no stretch said), as Plan AI
    and Mapping's Measure have it. Imported where it is asked for (plan_ai is a large module)."""
    from .plan_ai import SCALE_AXES_AGREE  # noqa: PLC0415
    return SCALE_AXES_AGREE


def size_said(factor: list, rooms: int = 1, agree: bool = True) -> dict[str, Any]:
    """Pure. A correction's two factors said apart, as size and stretch (owner, 2026-12-20): `overall`, the factor of the
    plan's size (the two's geometric mean); `stretch`, across's factor over down's (above 1: the plan is drawn too tall
    for its width, below: too wide); `stretched`, past _axes_agree (else one scale, and no stretch to say); `rooms`, how
    many rooms say it: a stretch from one room is not yet confirmed, one several rooms say together is (`agree`: they
    do, each within ROOMS_AGREE of the rest)."""
    kx, ky = float(factor[0]), float(factor[1])
    st = kx / ky
    return {"overall": round(math.sqrt(kx * ky), 4), "stretch": round(st, 4), "stretched": abs(st - 1) > _axes_agree(), "rooms": rooms,
            "agree": agree}


def _lopsided(r: float) -> float:
    """How much more of the picture a metre takes one way than the other (0: square pixels), from their ratio."""
    return max(r, 1 / r) - 1


def _bends(r0: float, ax: float, ay: float) -> bool:
    """A correction by (ax, ay) of a picture whose metre is now `r0` more of it across than down bends it: a metre left
    more than STRETCH more of the picture one way than the other, and more so than now by more than SQUARE."""
    lop = _lopsided(r0 * ay / ax)
    return lop > STRETCH and lop - _lopsided(r0) > SQUARE


def outline_kind(P: list, R: dict) -> dict[str, Any]:
    """How a scanned outline stands to its rectangle: "rectangle" (every corner on it), "stepped" (the corners off it
    all off one side, by at most STEP_MAX_M, along at most STEP_SHARE of it: {step_m, along_m}), else "shaped"."""
    turn = -R["angle"]
    c, s = math.cos(turn), math.sin(turn)
    x0, y0, x1, y1 = R["box"]
    Q = [(float(x) * c - float(y) * s, float(x) * s + float(y) * c) for x, y, *_ in P]
    off: list[tuple[str, float, float]] = []          # (side, how far, where along it)
    for qx, qy in Q:
        out = [k for k, d in (("left", x0 - qx), ("right", qx - x1), ("top", y0 - qy), ("bottom", qy - y1)) if d > SIDE_TOL_M]
        if len(out) > 1:
            return {"kind": "shaped"}
        if out:
            d = {"left": x0 - qx, "right": qx - x1, "top": y0 - qy, "bottom": qy - y1}[out[0]]
            off.append((out[0], d, qy if out[0] in ("left", "right") else qx))
            continue
        near = min((("left", qx - x0), ("right", x1 - qx), ("top", qy - y0), ("bottom", y1 - qy)), key=lambda kv: kv[1])
        if near[1] > SIDE_TOL_M:
            off.append((near[0], near[1], qy if near[0] in ("left", "right") else qx))
    if not off:
        return {"kind": "rectangle"}
    sides = {o[0] for o in off}
    if len(sides) > 1:
        return {"kind": "shaped"}
    side = off[0][0]
    span = (y1 - y0) if side in ("left", "right") else (x1 - x0)
    lo, hi = (y0, y1) if side in ("left", "right") else (x0, x1)
    # The stretch off the side runs from its corners off it to the nearest corner ON the side either way (a square bay's
    # own foot corners, a slanted bay's wider ones).
    line = {"left": lambda q: abs(q[0] - x0), "right": lambda q: abs(q[0] - x1), "top": lambda q: abs(q[1] - y0),
            "bottom": lambda q: abs(q[1] - y1)}[side]
    on = [q[1] if side in ("left", "right") else q[0] for q in Q if line(q) <= SIDE_TOL_M]
    at = sorted(o[2] for o in off)
    a = max([lo] + [p for p in on if p <= at[0] + 1e-6])
    b = min([hi] + [p for p in on if p >= at[-1] - 1e-6])
    along = min(b, hi) - max(a, lo)
    step = max(o[1] for o in off)
    if step > STEP_MAX_M or along > STEP_SHARE * span + SIDE_TOL_M:
        return {"kind": "shaped"}
    return {"kind": "stepped", "step_m": round(step, 2), "along_m": round(along, 2), "side_m": round(span, 2)}


def overlap(A: list, B: list) -> float:
    """How much two outlines (metres) cover each other: the area in both over the area in either, on a 10 cm grid. Each
    corner taken to the micrometre: a corner a float's rounding off a grid line is on it, so one outline laid two ways
    that are the same (a rectangle and its half turn) covers the same cells, and their tie is seen as one (review
    2026-12-29 B1: a half turn's 1e-15 off a line dropped a row, 4 %, and the fit took the first way unasked)."""
    um = lambda P: [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in P]  # noqa: E731
    a, b = RP._fill([um(A)]), RP._fill([um(B)])  # noqa: SLF001
    either = a | b
    return len(a & b) / len(either) if either else 0.0


def _turned(p: tuple[float, float], a: float) -> tuple[float, float]:
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def _settle(ax: float, ay: float, r0: float) -> tuple[float, float, str]:
    """Two measured factors as fit_plan takes them (one room's, or several rooms' together): within SQUARE of square
    pixels, square ("square"); within _axes_agree of the plan's own proportions, one scale ("kept"); else each its own
    ("measured"). `r0`: how much more of the picture a metre across is than a metre down, now."""
    raw = r0 * ay / ax
    g = math.sqrt(ax * ay)
    if abs(raw - 1) <= SQUARE:
        return g * math.sqrt(r0), g / math.sqrt(r0), "square"
    if abs(raw / r0 - 1) <= _axes_agree():
        return g, g, "kept"
    return ax, ay, "measured"


def fit_plan(drawn: list, t: dict, img: tuple[int, int], scan: list, size: tuple[float, float] | None = None,
             turn: bool = False, orient: int | None = None, factor: tuple | None = None, onto: dict | None = None,
             lay: int | None = None) -> dict[str, Any] | None:
    """Pure. A scanned room (`scan`, its outline in its own metres) laid on a room traced on a plan (`drawn`, fractions
    of its picture, `img` px wide and high) whose placement is `t`: the plan's corrected placement and where the scan
    goes. `size`: the room's true size (along the drawn room's across and down), typed by the owner; else the scan's.
    `turn`: the scan laid the other way round, where both ways were possible (both_ways). None when the outlines can't
    be read as rooms, or the plan would change by more than FACTOR: not the same room.
    Several rooms (the section of that name below): `orient` lays the scan one way round whatever this room alone
    prefers (0: its sides as they are along the drawn room's, 1: turned a quarter); `factor` (ax, ay, how, why_one) gives
    the plan the factors several rooms say together, the plan still keeping this room's middle where it is; `onto` gives
    the plan's whole new placement (another room's correction), this room only laid and matched on it. `lay`: the owner's
    pick among ways that lay the scan on the drawn room about as well (`lays`), else ignored.

    Which way round the scan lies on the drawn room (its sides along the drawn room's, as they are or turned a quarter):
    the way that leaves a metre the closest to the same share of the picture both ways, as on a drawing to scale. The
    room's long side on the drawn room's long side is no guide on a near-square room traced on a plan off by different
    amounts across and down (review 2026-12-20: 3.4 x 3.0 m traced 3.88 x 3.99, the plan set 12 % wrong each way); it
    only settles a tie. A room that is not a rectangle (an L, "shaped") has no one wall line on a side: one scale both
    ways, from the two areas.

    {transform: the new placement (every field of `t` kept, but its scales and origin), factor: [ax, ay], how:
    "measured" (each direction its own) | "square" (square pixels) | "kept" (the plan's own proportions) | "one" (one
    scale both ways: why_one "turned", "leaning" or "shaped"), plan_m: [now, new] sizes, room_m: {scan, plan}: the
    room's size, true and as the plan has it now, across x down; scan_rect: the scan's own rectangle across x down;
    outline: how the scan stands to its rectangle; scan_placement: {origin_x_m, origin_y_m, rotation_rad}; match: how
    much of their area the placed scan and the drawn room share; both_ways: the scan could also lie turned a quarter
    (turned: it does, as asked); doubt: None, "match" (below MATCH) or "stretch" (a metre left `lopsided` more of the
    picture one way, beyond STRETCH): the scan can't correct this room; fits_both_ways: another way lays the scan on the
    drawn room within TIE as well; lays: those ways where there are several ([{lay, match, scan_placement, scanned: its
    outline so laid, house metres}], the best first; else []); shapes_m: {drawn, scanned,
    rectangle} in house metres; orient: the way round it lies (0 or 1, as `orient`); orients: the ways it could lie
    (the one it prefers first, the other where both_ways); own: this room's own say as it lies, {factor: its two
    factors before they are taken as square or as kept, how: "measured" or "one", lengths: its true size across and
    down}}."""
    try:
        Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
        rho, sig = float(t.get("rotation_rad") or 0.0), float(t.get("shear_rad") or 0.0)
        W, H = float(img[0]), float(img[1])
    except (KeyError, TypeError, ValueError):
        return None
    if not (Sx > 0 and Sy > 0 and W > 0 and H > 0) or len(drawn) < 3 or len(scan) < 3:
        return None
    # The drawn room in the plan's own metres (before its turn): the picture's axes at its present scale, with its lean.
    sn, cs = math.sin(sig), math.cos(sig)
    lean = lambda u, v: (u - v * sn, v * cs)  # noqa: E731
    U = [(float(f[0]) * Sx, float(f[1]) * Sy) for f in drawn]
    DU = [lean(u, v) for u, v in U]
    S = [(float(p[0]), float(p[1])) for p in scan]
    rd0 = rect_of(DU)
    rs = rect_of([list(p) for p in S])
    if rd0 is None or rs is None:
        return None
    kind = outline_kind(S, rs)
    # Shaped by the scan's own outline, which is true: a traced outline is rough (the owner's bedroom, traced by hand
    # with a step and a notch, reads "shaped" and is read right by its walls), and the match below says when it isn't.
    shaped = kind["kind"] == "shaped"
    box = _extent if shaped else rect_of
    if shaped:
        rd0, rs = _extent(DU), _extent(S)
        if rd0 is None or rs is None or RP._poly_area(DU) <= 1e-9:  # noqa: SLF001
            return None
    w0, h0 = rd0["w"], rd0["h"]
    r0 = (W / Sx) / (H / Sy)                         # how much more of the picture a metre across is than a metre down, now

    def scales(tw: float, th: float) -> tuple:
        """The drawn room measuring tw x th: (ax, ay, how, why_one, the ratio a metre across to down would be, before
        it is taken as square or as kept; and the two factors and how, before)."""
        if shaped:
            f = math.sqrt(RP._poly_area(S) / RP._poly_area(DU))  # noqa: SLF001
            return f, f, "one", "shaped", r0, f, f, "one"
        f = math.sqrt(tw * th / (w0 * h0))
        ax = ay = f
        how, why_one = "one", None
        if abs(sig) > math.radians(0.5):
            why_one = "leaning"
        elif abs(math.degrees(rd0["angle"])) > AXIS_DEG:
            why_one = "turned"
        else:
            for _ in range(8):
                r = rect_of([(ax * u, ay * v) for u, v in U])
                if r is None:
                    break
                c, s = math.cos(r["angle"]), math.sin(r["angle"])
                wx, wy = r["w"] * c / ax, r["w"] * s / ay
                hx, hy = -r["h"] * s / ax, r["h"] * c / ay
                det = wx * wx * hy * hy - wy * wy * hx * hx
                if abs(det) < 1e-12:
                    break
                X = (tw * tw * hy * hy - th * th * wy * wy) / det
                Y = (th * th * wx * wx - tw * tw * hx * hx) / det
                if not (X > 0 and Y > 0):
                    break
                ax, ay = math.sqrt(X), math.sqrt(Y)
            else:
                how = "measured"
            if how != "measured":
                ax = ay = f
                why_one = why_one or "unclear"
        raw = r0 * ay / ax                           # ...and as the room says
        mx, my, mhow = ax, ay, how
        if how == "measured":
            ax, ay, how = _settle(ax, ay, r0)
        return ax, ay, how, why_one, raw, mx, my, mhow

    within = lambda w: FACTOR[0] <= w[2] <= FACTOR[1] and FACTOR[0] <= w[3] <= FACTOR[1]  # noqa: E731
    bends = lambda w: _bends(r0, w[2], w[3])  # noqa: E731
    # Each way: (tw, th, ax, ay, how, why_one, raw, which way, the room's own ax, ay and how).
    if size:
        if not (float(size[0]) > 0 and float(size[1]) > 0):
            return None
        sc = scales(float(size[0]), float(size[1]))
        ways = [(float(size[0]), float(size[1]), *sc[:5], 0, *sc[5:])]
    else:
        # The scan's sides along the drawn room's: as they are (0), or turned a quarter (1).
        ways = [(a, b, *sc[:5], i, *sc[5:]) for i, (a, b) in enumerate(((rs["w"], rs["h"]), (rs["h"], rs["w"]))) for sc in [scales(a, b)]]
    longest = 0 if (w0 >= h0) == (rs["w"] >= rs["h"]) else 1
    # The room's way round leaves a metre the same share of the picture both ways, or the share it has now (a picture
    # whose pixels are themselves stretched, measured right): the nearer of the two decides; long side to long side
    # only breaks a tie.
    near = lambda w: min(abs(math.log(w[6])), abs(math.log(w[6] / r0)))  # noqa: E731
    fits = sorted((w for w in ways if within(w)), key=lambda w: (round(near(w), 6), w[7] != longest))
    if not fits:
        return None
    other = fits[1] if len(fits) > 1 else None
    both = (other is not None and fits[0][4] != "one" and not bends(other)
            and max(abs(fits[0][2] - other[2]), abs(fits[0][3] - other[3])) >= 0.01)
    pick = other if turn and both else fits[0]
    if orient is not None:
        pick = next((w for w in fits if w[7] == orient), None)
        if pick is None:
            return None
    tw, th, ax, ay, how, why_one = pick[:6]
    if onto is not None:
        ax, ay = float(onto["scale_x_m"]) / Sx, float(onto["scale_y_m"]) / Sy
        how, why_one = (factor[2], factor[3]) if factor else ("measured", None)
    elif factor is not None:
        ax, ay, how, why_one = float(factor[0]), float(factor[1]), factor[2], factor[3]
    # The scan's own rectangle in the drawn room's terms (with a typed size: the way round closer to it).
    sw, sh = (tw, th) if not size else min(((rs["w"], rs["h"]), (rs["h"], rs["w"])), key=lambda q: abs(q[0] - tw) + abs(q[1] - th))
    # The new placement: the scales, and the origin that keeps the drawn room's middle where it is in the house.
    if onto is not None:
        new_t = {**t, **{k: onto[k] for k in ("scale_x_m", "scale_y_m", "origin_x_m", "origin_y_m")}}
    else:
        mid = (t.get("origin_x_m") or 0.0, t.get("origin_y_m") or 0.0)
        cr = _turned((rd0["cx"], rd0["cy"]), rho)
        m_c = (float(mid[0]) + cr[0], float(mid[1]) + cr[1])
        new_t = {**t, "scale_x_m": round(Sx * ax, 4), "scale_y_m": round(Sy * ay, 4)}
        fc = _frac(t, m_c)
        at0 = fabric_truth.placement_metres({**new_t, "origin_x_m": 0.0, "origin_y_m": 0.0}, fc[0], fc[1])
        new_t["origin_x_m"], new_t["origin_y_m"] = round(m_c[0] - at0[0], 4), round(m_c[1] - at0[1], 4)
    D = [list(fabric_truth.placement_metres(new_t, float(p[0]), float(p[1]))) for p in drawn]
    rd = box(D)
    if rd is None:
        return None
    centre = (rd["cx"], rd["cy"])
    # Where the scan goes: its rectangle's middle on the drawn room's, turned so its sides lie along the drawn room's
    # sides of their lengths, whichever way round covers the drawn room most (the side with a step on the side the
    # drawing has one); a near-square or shaped room, any of the four.
    near_square = max(rs["w"], rs["h"]) / min(rs["w"], rs["h"]) < 1.15
    even = abs(rd["w"] - rs["w"]) + abs(rd["h"] - rs["h"]) <= abs(rd["w"] - rs["h"]) + abs(rd["h"] - rs["w"])
    tries = []
    for k in range(4):
        if not (near_square or shaped) and (k % 2 == 0) != even:
            continue
        a = rd["angle"] - rs["angle"] + k * math.pi / 2
        placed = [[centre[0] + q[0], centre[1] + q[1]] for q in (_turned((p[0] - rs["cx"], p[1] - rs["cy"]), a) for p in S)]
        tries.append((overlap(placed, D), k, a, placed))
    tries.sort(key=lambda x: -x[0])
    # Ways that cover the drawn room within TIE of the best are a tie: the owner's to pick (`lay`, one of them), never
    # the fit's (the section "Where a scan lies").
    tied = [x for x in tries if x[0] >= tries[0][0] - TIE]
    best = next((x for x in tries if x[1] == lay), tries[0])

    def placement_of(x: tuple) -> dict[str, float]:
        a = math.atan2(math.sin(x[2]), math.cos(x[2]))
        o = _turned((rs["cx"], rs["cy"]), a)
        return {"origin_x_m": round(centre[0] - o[0], 4), "origin_y_m": round(centre[1] - o[1], 4), "rotation_rad": round(a, 6)}

    a = math.atan2(math.sin(best[2]), math.cos(best[2]))
    rw, rh = (tw, th) if abs(rd["w"] - tw) + abs(rd["h"] - th) <= abs(rd["w"] - th) + abs(rd["h"] - tw) else (th, tw)
    rect = [[centre[0] + q[0], centre[1] + q[1]] for q in (_turned((dx * rw / 2, dy * rh / 2), rd["angle"])
                                                            for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)))]
    # How well the scan says this room: the area they share, the scan's rectangle standing for it where it has a step
    # the drawing may not (its sides are what the scale was read from). A shaped room traced roughly, or another room,
    # shares less; another room of other proportions is matched only by bending the plan to it.
    match = max(best[0], overlap(rect, D)) if kind["kind"] == "stepped" else best[0]
    doubt = "match" if match < MATCH else "stretch" if bends((tw, th, ax, ay)) else None
    return {"transform": new_t, "factor": [round(ax, 4), round(ay, 4)], "how": how, "why_one": why_one,
            "orient": pick[7], "orients": [fits[0][7]] + ([other[7]] if both else []),
            "own": {"factor": [round(pick[8], 4), round(pick[9], 4)], "how": pick[10], "lengths": [round(tw, 3), round(th, 3)]},
            "plan_m": {"now": [round(Sx, 3), round(Sy, 3)], "new": [new_t["scale_x_m"], new_t["scale_y_m"]]},
            "room_m": {"scan": [round(tw, 3), round(th, 3)], "plan": [round(w0, 3), round(h0, 3)]},
            "scan_rect": [round(sw, 3), round(sh, 3)], "outline": kind,
            "scan_placement": placement_of(best),
            "lays": [{"lay": x[1], "match": round(x[0], 3), "scan_placement": placement_of(x), "scanned": [[round(p, 3) for p in q] for q in x[3]]}
                     for x in tied] if len(tied) > 1 else [],
            "tries": [{"lay": x[1], "match": round(x[0], 3), "scan_placement": placement_of(x), "scanned": [[round(p, 3) for p in q] for q in x[3]]}
                      for x in tries],
            "match": round(match, 3), "both_ways": both, "turned": pick is not fits[0], "doubt": doubt,
            "lopsided": round(_lopsided(r0 * ay / ax), 3), "fits_both_ways": len(tied) > 1,
            "shapes_m": {"drawn": [[round(x, 3), round(y, 3)] for x, y in D], "scanned": [[round(x, 3), round(y, 3)] for x, y in best[3]],
                         "rectangle": [[round(x, 3), round(y, 3)] for x, y in rect]}}


def _frac(t: dict, p: tuple[float, float]) -> tuple[float, float]:
    """Where a spot in the house is on a plan's picture: the placement's inverse (ModelStore.metres_to_map_frac's)."""
    from types import SimpleNamespace  # noqa: PLC0415

    from .model_store import ModelStore  # noqa: PLC0415
    f = ModelStore.metres_to_map_frac(SimpleNamespace(data={"map_transforms": {"t": t}}), float(p[0]), float(p[1]), "t")
    return (float(f[0]), float(f[1])) if f else (0.0, 0.0)


# ══ Several rooms (owner, 2026-12-20, by form: "Learn the stretch from several rooms") ═══════════════════════════════
# One rectangle can't check its own stretch: two scales lay any rectangle on any rectangle at either quarter turn with
# no error left, and a tracing slip or a wall's thickness reads as a stretch. The stretch is a fact about the whole
# plan. So where more than one scanned room bears on a plan (several scans, each matched to another room traced on it
# by evidence of where it is, never by its name: _bearing; or one scan of several rooms in one frame), the plan's two
# scales come from them together: each room's own two
# factors as it lies, each direction weighed by the room's true length that way squared (a wall's error is about the
# same few centimetres however long it is, so a long wall says its factor more exactly: least squares on the lengths),
# then taken as square or as kept as one room's are (_settle: under plan_ai.SCALE_AXES_AGREE, one scale).
# Which way round each lies: a room that can lie only one way (an elongated one) says the stretch, and a near-square
# room takes the way that agrees with the rest; the rooms of one scan lie one way together, and where the others fall
# with the scan laid on one of them can say which (layout). Every combination of ways is tried; those whose rooms agree
# with the rest within ROOMS_AGREE stand, and only when they still give the plan stretches further apart than that is
# the owner asked which way his room lies (which_way), as with one room. A room that disagrees with the others beyond
# ROOMS_AGREE is said, by name, with its own size and stretch; leaving it out is his tick, never done for him.
ROOMS_AGREE = 0.04         # rooms whose own size or stretch differ by more than this disagree: more than a phone's scan (about
                           # 1.5 % between its two directions) and a tracing (a 3 px slip on 300 px moves a scale 1.4 %) explain
ROOMS_MAX = 12             # rooms one plan's correction learns from
ROOM_MATCH = 0.5           # a scan's room laid on a traced room sharing this much of their area is that room (a scan of several)
LAYOUT_CLEAR = 0.5         # one way round laying this much more room on traced rooms than the other: the scan's rooms say which
TURNS_MAX = 8              # scans whose way round is tried both ways together (2^8 combinations at most)


def room_reading(drawn: list, t: dict, img: tuple, scan: list, every: bool = False) -> dict[str, Any] | None:
    """Pure. One room's own say each way round it could lie: {orients: fit_plan's (the one it prefers first), by: {way:
    its fit that way}}; `every`: both ways, plausible or not (the upload found its turn unsure). None when it can't be
    read as the room (fit_plan's None)."""
    f = fit_plan(drawn, t, img, scan)
    if f is None:
        return None
    by = {f["orient"]: f}
    for o in ([1 - f["orient"]] if every else f["orients"][1:]):
        g = fit_plan(drawn, t, img, scan, orient=o)
        if g is not None:
            by[o] = g
    return {"orients": [o for o in (f["orient"], 1 - f["orient"]) if o in by], "by": by}


def joint_of(said: list) -> tuple[float, float] | None:
    """Pure. The plan's two factors several rooms say together, from [(factor [ax, ay], lengths [across, down] in true
    metres)]: each direction's factors weighed by their lengths squared. None with no room."""
    wx, wy = sum(L[0] ** 2 for _, L in said), sum(L[1] ** 2 for _, L in said)
    if not said or wx <= 0 or wy <= 0:
        return None
    return sum(L[0] ** 2 * f[0] for f, L in said) / wx, sum(L[1] ** 2 * f[1] for f, L in said) / wy


def _apart(said: list, i: int) -> tuple[float, float] | None:
    """How far room i's own size and stretch are from what the other rooms say together (each a log of the ratio, so
    0.04 is about 4 %); None for a room alone."""
    rest = joint_of([s for k, s in enumerate(said) if k != i])
    if rest is None:
        return None
    f = said[i][0]
    return abs(math.log(math.sqrt(f[0] * f[1] / (rest[0] * rest[1])))), abs(math.log(f[0] / f[1] * rest[1] / rest[0]))


def solve_rooms(rooms: list[dict], primary: str, said: dict | None = None, layout_ways: dict | None = None,
                ask: bool = False) -> dict[str, Any] | None:
    """Pure. The plan's two factors from several rooms, and which way round each lies. `rooms`: [{room, group (its
    scan), reading (room_reading), used (ticked)}], the owner's room's group `primary`; `said`: {group: way} said by the
    owner (or kept with a correction); `layout_ways`: {group: way} a scan's rooms' layout makes clear.
    {assign: {group: way}, opts: {group: the ways it could lie}, open: the owner's room could lie either way and the
    plan's stretch depends on it (which_way), open_groups: other scans whose way can't be told (they can't say the
    stretch, so they are not used for it), factor: (ax, ay) as measured | None (no room says a stretch), n: the rooms
    that say it, one: the factor of rooms read with one scale (no room says a stretch), agree, worst: the room off the
    most (three or more), rooms: [{room, own (fit_plan's own, as it lies), stretch (it says one), open, apart: (size,
    stretch) | None, disagrees}]}. None when no room is ticked. `ask`: the owner's room's way is asked whenever it could
    lie either way (the upload found its turn unsure), whatever the other rooms say."""
    said, layout_ways = said or {}, layout_ways or {}
    if not any(r["used"] for r in rooms):
        return None
    pref = lambda r: r["reading"]["orients"][0]  # noqa: E731
    two = lambda r, o: o in r["reading"]["by"] and r["reading"]["by"][o]["own"]["how"] == "measured"  # noqa: E731
    groups = list(dict.fromkeys(r["group"] for r in rooms))
    opts: dict[str, list] = {}
    for g in groups:
        mine = [r for r in rooms if r["group"] == g and two(r, pref(r))]
        mine = [r for r in mine if r["used"]] or mine          # a room unticked says nothing of its scan's way round either
        if not mine:
            opts[g] = [pref(next(r for r in rooms if r["group"] == g))]
            continue
        can = set.intersection(*[set(r["reading"]["orients"]) for r in mine]) or {pref(mine[0])}
        for hint in (layout_ways.get(g), said.get(g)):
            if hint in can:
                can = {hint}
        opts[g] = sorted(can, key=lambda o: o != pref(mine[0]))
    both = [g for g in groups if len(opts[g]) == 2][:TURNS_MAX]
    base = {g: opts[g][0] for g in groups}

    def own(r: dict, A: dict) -> dict:
        return r["reading"]["by"][A[r["group"]] if two(r, A[r["group"]]) else pref(r)]["own"]

    def saying(A: dict, skip: set) -> list:
        return [r for r in rooms if r["used"] and r["group"] not in skip and two(r, A[r["group"]])]

    tried = []
    for combo in itertools.product(*[opts[g] for g in both]):
        A = {**base, **dict(zip(both, combo))}
        rs = saying(A, set())
        pairs = [(own(r, A)["factor"], own(r, A)["lengths"]) for r in rs]
        left = max([0.0] + [d[1] for i, r in enumerate(rs) if r["group"] in both for d in [_apart(pairs, i)] if d])
        tried.append((A, joint_of(pairs), left))
    low = min(x[2] for x in tried)
    pool = [x for x in tried if x[2] <= ROOMS_AGREE] or [x for x in tried if x[2] <= low + ROOMS_AGREE]
    stretch = lambda x: x[1][0] / x[1][1] if x[1] else 1.0  # noqa: E731
    spread = lambda P: max(abs(math.log(stretch(a) / stretch(b))) for a in P for b in P)  # noqa: E731
    best = min(pool, key=lambda x: (round(x[2], 6), sum(x[0][g] != opts[g][0] for g in both)))
    A = best[0]
    is_open = primary in both and (ask or (len({x[0][primary] for x in pool}) > 1 and spread(pool) > ROOMS_AGREE))
    rest = [x for x in pool if x[0][primary] == A[primary]]
    vary = {g for g in both if g != primary and len({x[0][g] for x in rest}) > 1}
    shut = vary if vary and spread(rest) > ROOMS_AGREE else set()
    rs = saying(A, shut)
    pairs = [(own(r, A)["factor"], own(r, A)["lengths"]) for r in rs]
    J = joint_of(pairs)
    one = None
    if J is None:
        flat = [own(r, A) for r in rooms if r["used"]]
        w = [L[0] ** 2 + L[1] ** 2 for L in (o["lengths"] for o in flat)]
        one = sum(wi * math.sqrt(o["factor"][0] * o["factor"][1]) for wi, o in zip(w, flat)) / sum(w) if sum(w) > 0 else None
    at = {id(r): i for i, r in enumerate(rs)}
    out = []
    for r in rooms:
        o = own(r, A)
        say = id(r) in at
        ap = _apart(pairs, at[id(r)]) if say else None
        if not say and r["used"] and J is not None and r["group"] not in shut:
            ap = (abs(math.log(math.sqrt(o["factor"][0] * o["factor"][1] / (J[0] * J[1])))), None)
        dis = bool(ap) and (ap[0] > ROOMS_AGREE or (ap[1] or 0.0) > ROOMS_AGREE)
        out.append({"room": r["room"], "own": o, "stretch": two(r, A[r["group"]]), "open": r["group"] in shut or (is_open and r["group"] == primary),
                    "apart": ap, "disagrees": dis})
    worst = None
    if len(rs) >= 3 and any(x["disagrees"] for x in out):
        worst = max((x for x in out if x["disagrees"]), key=lambda x: max(v or 0.0 for v in x["apart"]))["room"]
    return {"assign": A, "opts": opts, "open": is_open, "open_groups": shut, "factor": J, "n": len(rs), "one": one,
            "agree": not any(x["disagrees"] for x in out), "worst": worst, "rooms": out}


def _laid(sp: dict, P: list) -> list[tuple[float, float]]:
    """A scan's outline (its own metres) where a scan placement lays it in the house."""
    a, o = float(sp["rotation_rad"]), (float(sp["origin_x_m"]), float(sp["origin_y_m"]))
    return [(o[0] + q[0], o[1] + q[1]) for q in (_turned((float(p[0]), float(p[1])), a) for p in P)]


def _half_turned(sp: dict, c: tuple[float, float]) -> dict[str, float]:
    """A scan placement turned a half turn about the spot `c` of the house."""
    a = float(sp["rotation_rad"]) + math.pi
    return {"origin_x_m": round(2 * c[0] - float(sp["origin_x_m"]), 4), "origin_y_m": round(2 * c[1] - float(sp["origin_y_m"]), 4),
            "rotation_rad": round(math.atan2(math.sin(a), math.cos(a)), 6)}


def _on_plan(t: dict, pts: list) -> list[list[float]]:
    """A traced outline (fractions of a plan's picture) in house metres, as the placement `t` puts it."""
    return [list(fabric_truth.placement_metres(t, float(p[0]), float(p[1]))) for p in pts]


def _match(sp: dict, others: list, drawn_m: dict) -> tuple[dict, float]:
    """A scan's rooms (others: [(key, outline)]) laid by `sp`, each matched to the traced room (drawn_m: {name: house
    metres}) it shares the most area with, ROOM_MATCH at least, one to one, the best first. ({key: name}, area shared)."""
    got: dict = {}
    taken: set = set()
    score = 0.0
    cand = sorted(((overlap(Q, D), k, n) for k, P in others for Q in [_laid(sp, P)] for n, D in drawn_m.items()), key=lambda c: -c[0])
    for ov, k, n in cand:
        if ov < ROOM_MATCH or k in got or n in taken:
            continue
        got[k] = n
        taken.add(n)
        score += ov
    return got, score


def layout(drawn: dict, t: dict, img: tuple, rooms: list, anchor: int, anchor_room: str, taken: set) -> dict[str, Any]:
    """Pure. A scan of several rooms (`rooms`: [(index, outline in its own metres)]) laid on the plan by its room
    `anchor` matched to `anchor_room`: its other rooms matched to the rooms traced on the plan (`drawn`, those in `taken`
    already matched) where they fall, each way round the anchor could lie and each half turn; the one that lays the most
    of them on traced rooms stands. {matches: {position in rooms: traced room}, orient: the way round the layout makes
    clear (LAYOUT_CLEAR more room laid than any the other way), else None}."""
    S = rooms[anchor][1]
    rs = _room_box(S)
    others = [(i, P) for i, (_, P) in enumerate(rooms) if i != anchor]
    free = {n: p for n, p in drawn.items() if n != anchor_room and n not in taken}
    if rs is None or not others or not free:
        return {"matches": {}, "orient": None}
    tries = []
    for o in (0, 1):
        f = fit_plan(drawn[anchor_room], t, img, S, orient=o)
        if f is None:
            continue
        D = {n: _on_plan(f["transform"], p) for n, p in free.items()}
        sp = f["scan_placement"]
        c = _laid(sp, [(rs["cx"], rs["cy"])])[0]
        for way in (sp, _half_turned(sp, c)):
            got, score = _match(way, others, D)
            tries.append((score, o, got))
    if not tries:
        return {"matches": {}, "orient": None}
    best = max(tries, key=lambda x: x[0])
    rival = max([x[0] for x in tries if x[1] != best[1]] + [0.0])
    return {"matches": best[2], "orient": best[1] if best[2] and best[0] - rival >= LAYOUT_CLEAR else None}


def _group_placement(fit: dict, S: list, members: list, new_t: dict) -> dict[str, float]:
    """Where a scan of several rooms goes: as its anchor room's fit lays it, or a half turn round, whichever lays its
    matched rooms (members: [(outline, traced fractions)]) on more of them."""
    sp = fit["scan_placement"]
    rs = _room_box(S)
    if rs is None or len(members) < 2:
        return sp
    D = [_on_plan(new_t, pts) for _, pts in members]
    score = lambda w: sum(overlap(_laid(w, P), d) for (P, _), d in zip(members, D))  # noqa: E731
    alt = _half_turned(sp, _laid(sp, [(rs["cx"], rs["cy"])])[0])
    return alt if score(alt) > score(sp) + 1e-6 else sp


# ══ The house ══════════════════════════════════════════════════════════════════

# Every sentence the correction says to the owner, by a fixed id (`why`), in English with the values it names. The panel
# words it in its own language from views/scan_words.js (the same ids, the same English: tests/test_scan_words.py), and
# every answer carries the English too, for a page still running an older panel (a cached one during an update).
# Values: a number or a name as it is; a plan with no name is {"word": NAMELESS's id}, worded by the panel too.
WORDS: dict[str, str] = {
    "not_scan": "This plan is not a room scan.",
    "no_size": "This room scan has no size.",
    "outline_corner_gap": "PadSpan couldn't close this scan's outline: two of its walls stop {gap_m:.1f} m short of the corner they "
                          "would meet at, further than a doorway is wide ({passage_m:g} m at most), so where the room ends isn't known. "
                          "Line it up by hand instead: lay it over the plan, or tap the same points on both.",
    "outline_gap": "PadSpan couldn't close this scan's outline: its walls leave a gap {gap_m:.1f} m wide, wider than a doorway "
                   "({passage_m:g} m at most), so where the room ends isn't known. Line it up by hand instead: lay it over the plan, "
                   "or tap the same points on both.",
    "outline_stray": "PadSpan couldn't close this scan's outline: more of its walls stand outside the outline than a room has, so it "
                     "may be one room of a floor's walls. Line it up by hand instead: lay it over the plan, or tap the same points on both.",
    "outline_old_dxf": "PadSpan couldn't close this scan's outline: it was added by an earlier version of PadSpan, which closed an "
                       "outline only where the walls meet. This version also closes it across an open passage up to {passage_m:g} m "
                       "wide, such as between a kitchen and a living room: import the file again and it may be read. Or line it up by "
                       "hand instead: lay it over the plan, or tap the same points on both.",
    "outline_no_room": "PadSpan couldn't close this scan's outline: its walls don't run round a room. Line it up by hand instead: lay "
                       "it over the plan, or tap the same points on both.",
    "not_the_room": "This scan's room outline covers only part of its walls, so it isn't the room (an earlier version could take a "
                    "piece of furniture for it). Import the scan again, then correct the plan from it.",
    "size": "Type each length of the room, such as 4.04 m or 13' 3\".",
    "no_plan": "Pick a room on a plan of the scan's floor.",
    "no_scale": "That plan has no scale yet. Measure it first, then correct it from the scan.",
    "room_not_traced": "That room is not traced on the plan.",
    "rooms_not_touching": "{rooms}, picked for this scan, aren't traced side by side on {plan}, so they make no one outline to fit it "
                          "to. Trace them touching (Mapping, Edit, Rooms), or line the scan up by hand.",
    "stretch_room": "Fitted to {name}, the room picked for this scan, it would stretch {plan}: a metre would take {lopsided}% more of "
                    "its picture one way than the other. The plan's picture itself may be stretched: measure it across and down "
                    "(Mapping, Edit, Measure), line the scan up by hand, or correct it anyway.",
    "stretch_rooms": "Fitted to {name}, the rooms picked for this scan, it would stretch {plan}: a metre would take {lopsided}% more "
                     "of its picture one way than the other. The plan's picture itself may be stretched: measure it across and down "
                     "(Mapping, Edit, Measure), line the scan up by hand, or correct it anyway.",
    "poor_match_room": "This scan and {name}, the room picked for it, share only {match}% of their area once fitted ({usual}% is "
                       "usual), so the size it gives may be off: the room may be drawn roughly, and one that isn't a rectangle, such "
                       "as an L, has to be drawn closely. Trace it again (Mapping, Edit, Rooms), line the scan up by hand, or correct "
                       "it anyway.",
    "poor_match_rooms": "This scan and {name}, the rooms picked for it, share only {match}% of their area once fitted ({usual}% is "
                        "usual), so the size it gives may be off: the room may be drawn roughly, and one that isn't a rectangle, such "
                        "as an L, has to be drawn closely. Trace it again (Mapping, Edit, Rooms), line the scan up by hand, or correct "
                        "it anyway.",
    "not_this_room": "Fitted to {name}, this scan would stretch {plan}: a metre would take {lopsided}% more of its picture one way "
                     "than the other. So it may be another room: pick the room the scan is of. If it is this room, the plan's picture "
                     "itself may be stretched: measure it across and down (Mapping, Edit, Measure), line the scan up by hand, or "
                     "correct it anyway.",
    "poor_match": "This scan and {name} as traced share only {match}% of their area once fitted ({usual}% is usual for the same "
                  "room), so the size it gives may be wrong. It may be another room, or the room is traced roughly; a room that isn't "
                  "a rectangle, such as an L, has to be traced closely. Pick the room the scan is of, trace it again (Mapping, Edit, "
                  "Rooms), line the scan up by hand, or correct it anyway.",
    "hand_unreadable": "The line-up sent isn't readable. Start it again.",
    "hand_off_picture": "A point is off the picture. Remove it and tap it again.",
    "hand_pick_map": "Pick the map to line the scan up with.",
    "hand_too_many": "Up to {n} pairs of points can be tied. Remove some.",
    "hand_stretched": "Stretched like this, the plan would be more than four times bigger or smaller than it is: that isn't the "
                      "room. Start the line-up again.",
    "hand_lined_too_big": "Lined up like this, the plan would be more than four times bigger or smaller than it is: that isn't the "
                          "room. Check the points, or start again.",
    "map_not_usable": "That map isn't on the scan's floor, or has no size yet. Pick another.",
    "map_not_pressed": "Line the scan up with the map you pressed it for.",
    "measured_too": "{name} is measured too, so its size can't change: tie points on it instead.",
    "points_close": "The points are too close together, on the scan or on the other map, to say how it lies. Tap them further apart.",
    "points_close_scan": "The points on the scan are too close together, or don't agree, to say the plan's size. Tap them further "
                         "apart, at corners you can find on both.",
    "tick_room": "Tick at least one room to correct the plan from.",
    "tick_plan": "Tick at least one plan to correct from the scan.",
    "rooms_too_different": "The scan and {rooms} together are too different to be the same rooms. Pick the rooms the scan is of, or "
                           "line it up by hand.",
    "plan_rooms_not_touching": "The rooms on {plan} make no one outline to fit the scan to. Trace them touching (Mapping, Edit, "
                               "Rooms), or line the scan up by hand.",
    "plan_rooms_too_different": "The scan and the rooms on {plan} are too different to be the same rooms. Untick that plan, or line "
                                "the scan up by hand.",
    "not_ready": "PadSpan hasn't finished loading. Try again in a moment.",
    "not_loaded": "PadSpan could not load this when Home Assistant started. Restart Home Assistant; if it happens again, look "
                  "for PadSpan in its log.",
    "measured_map": "{plan} can't be resized from a scan: it's a measured map (the robovac's own or another scan), or a plan with "
                    "no picture. Line the scan up with it by hand instead.",
    "picked_room_not_traced": "{room}, the room picked for this scan, isn't traced on {plan}, so the plan can't be checked from it. "
                              "Trace the room on the plan (Mapping, Edit, Rooms) and check again, or line the scan up by hand.",
    "picked_rooms_not_traced": "{rooms}, picked for this scan, isn't traced on {plan}, so the plan can't be checked from the rooms "
                               "together. Trace it on the plan (Mapping, Edit, Rooms) and check again, or line the scan up by hand.",
    "room_too_different": "The scan and this room are too different to be the same room. Pick the room the scan is of.",
    "no_room_on_floor": "No plan of this floor has a room traced that this scan could be. Trace the room on the floor's plan "
                        "(Mapping, Edit, Rooms), then check again.",
    "already_lies": "This scan already lies where that map has it, so there is nothing to change.",
    "already_size": "This plan already has the size this scan says, so there is nothing to correct.",
    "backup_failed": "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.",
    "lineup_failed": "The line-up couldn't be finished, so everything was put back as it was.",
    "correction_failed": "The correction couldn't be finished, so everything was put back as it was.",
    "lineup_empty": "Line the scan up first: drag it over the plan, or tie two points or more.",
    "pick_room": "Pick the room the scan is of.",
    "which_way": "This room could lie either way round on the traced one, and each way gives the plan another size. Pick which way "
                 "it lies first.",
    "which_lay": "This scan could lie more than one way round in the room, and nothing says which. Pick the way it lies first: "
                 "compare its walls and doors with the plan's.",
    "pick_outline": "Choose the room's outline first: the rectangle, as scanned, or as drawn.",
    "nothing_to_undo": "There is no correction from a scan to undo on this plan.",
    "moved_since": "This plan was moved or measured again since it was corrected, so it can't be undone here. Restore the backup "
                   "made before the correction instead (Manage, Data, Backup & Restore).",
    "plan_gone": "That plan isn't there any more.",
}
# A plan with no name, as a sentence names it where its name would be.
NAMELESS: dict[str, str] = {"this_plan": "this plan", "that_map": "That map", "a_plan": "a plan", "the_plan": "the plan"}


def _name(name: Any, nameless: str) -> Any:
    """A plan's name as a value of a sentence: the name, or with none NAMELESS's id."""
    return str(name) if name else {"word": nameless}


def say(why: str, values: dict[str, Any] | None = None) -> str:
    """The sentence `why` in English, with its values."""
    return WORDS[why].format(**{k: NAMELESS[v["word"]] if isinstance(v, dict) else v for k, v in (values or {}).items()})


class Refused(Exception):
    """Why nothing was done: a code (what the card does next, and the usage report's word), the sentence for the owner
    by its id in WORDS with its values, and `extra`: more for the card, such as the rooms the scan could be, so another
    can be picked."""

    def __init__(self, code: str, why: str, values: dict[str, Any] | None = None, **extra: Any) -> None:
        super().__init__(say(why, values))
        self.code = code
        self.why = why
        self.values = dict(values or {})
        self.extra = extra

    def said(self) -> dict[str, Any]:
        """The sentence as an answer gives it: the English, its id and its values."""
        return {"message": str(self), "why": self.why, "args": self.values}

    def answer(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, **self.said(), **self.extra}


def _stores(hass: HomeAssistant) -> dict[str, Any]:
    dom = hass.data.get(DOMAIN, {})
    return {"model": dom.get(DATA_MODEL), "maps": dom.get(DATA_MAPS), "cal": dom.get(DATA_CALIBRATION), "fabric": dom.get(DATA_FABRIC),
            "zones": dom.get(DATA_SUBZONES), "house3d": dom.get(DATA_HOUSE3D)}


def _words(s: str) -> set[str]:
    return {w for w in re.sub(r"([a-z])([A-Z])", r"\1 \2", str(s or "")).lower().replace("_", " ").split() if len(w) >= 3 and w.isalpha()}


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _scan_rooms(ms: Any, mdl: Any, scan_id: str) -> tuple[dict, list[tuple[int, list]], int]:
    """The scan's plan, its rooms' outlines in its own metres [(their place in its list of rooms, outline)] (a scan of
    several rooms holds them in one frame), and which of them is the largest (the room a scan of one room is), or
    Refused."""
    sm = ms.get_map(scan_id) if ms is not None else None
    if not isinstance(sm, dict) or sm.get("kind") != "scan":
        raise Refused("not_scan", "not_scan")
    t = mdl.map_transform(scan_id) if mdl is not None else None
    if not fabric_truth.placement_is_readable(t or {}):
        raise Refused("not_scan", "no_size")
    Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
    rooms = [(j, [[float(p[0]) * Sx, float(p[1]) * Sy] for p in r.get("points") or [] if isinstance(p, list) and len(p) >= 2])
             for j, r in enumerate((sm.get("scan") or {}).get("rooms") or []) if isinstance(r, dict)]
    rooms = [(j, r) for j, r in rooms if len(r) >= 3]
    if not rooms:
        raise Refused("no_outline", *_no_outline_words(sm))
    big = max(range(len(rooms)), key=lambda i: RP._poly_area(rooms[i][1]))  # noqa: SLF001
    # Whether its outline is its room was decided at its upload, where its walls are known (plan_file_import's
    # holds_its_walls: a thing inside a room, such as a bed an earlier version took for it, holds too little of them),
    # or for a scan added before that check, the first time it was used (_check_old_scans). Never again here from the
    # box round every wall end it kept: a wall seen through a doorway is no wall of the room (review 2026-12-22 B5).
    # One that failed is as a new upload that fails: no outline, the line-up by hand offered.
    verdict = (sm.get("scan") or {}).get(ROOM_CHECKED, True)
    if len(rooms) == 1 and verdict == "stray":
        raise Refused("no_outline", *_no_outline_words(sm))
    # A scan whose walls were kept nowhere (added before scan records, 0.38.369) can't get that check, and a good one
    # corrected fine on 0.38.381: it must not start being refused (the owner's rule, 2026-12-28: new behaviour never
    # changes what a house does unless its owner chose it). So for those scans only, 0.38.381's own check stays as it was:
    # the outline against the box round its walls' ends (SPAN, tuned to the owner's first scan, the bed 1.7 x 2.3 m).
    if len(rooms) == 1 and verdict == "unknown":
        ends = [[float(p[0]) * Sx, float(p[1]) * Sy] for p in (sm.get("scan") or {}).get("corners") or [] if isinstance(p, list) and len(p) >= 2]
        if len(ends) >= 3:
            box = lambda P: sorted([max(q[0] for q in P) - min(q[0] for q in P), max(q[1] for q in P) - min(q[1] for q in P)])  # noqa: E731
            (r0, r1), (w0, w1) = box(rooms[big][1]), box(ends)
            if r0 < SPAN * w0 or r1 < SPAN * w1:
                raise Refused("not_the_room", "not_the_room")
    return sm, rooms, big


# A scan added before its room was checked at its upload (0.38.382) never went through that check: an earlier version
# could take a piece of furniture for the room (the owner's first scan, 2026-12-18: the bed, 1.7 x 2.3 m, of a 4.04 x
# 6.13 m room), and 0.38.381 refused such a scan here by a number tuned to it (review of 0.38.382, B2). So the first
# time such a scan is used it gets the same check (plan_file_import.holds_its_walls) on the walls its record kept, and
# the answer is kept on the scan (ROOM_CHECKED): True where it holds them, "stray" where it doesn't. An outline the
# outline method read from its walls already went through it (scan.outline has its "gaps"). A scan whose walls were
# kept nowhere (added before scan records, 2026-12-21) can't be checked: "unknown", and it keeps 0.38.381's check.
ROOM_CHECKED = "room_checked"


def _old_verdict(hass: HomeAssistant, m: dict, t: Any, SH: Any) -> bool | str:
    """The upload's check for a scan added before it: True, "stray" or "unknown" (_check_old_scans)."""
    from .plan_file_import import holds_its_walls  # noqa: PLC0415
    sc = m.get("scan") or {}
    if isinstance(sc.get("outline"), dict) and "gaps" in sc["outline"]:
        return True                                  # read from its walls by the outline method, which holds this rule
    rec = SH.record_of(hass, str(m.get("id"))) if SH is not None else None
    walls = [q["w"] for q in ((rec or {}).get("s3") or {}).get("walls") or [] if isinstance(q, dict) and len(q.get("w") or []) == 4] \
        if rec and not rec.get("backfilled") else []
    if not walls or not fabric_truth.placement_is_readable(t or {}):
        return "unknown"
    Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
    ring = [[float(p[0]) * Sx, float(p[1]) * Sy] for r in sc.get("rooms") or [] if isinstance(r, dict) for p in r.get("points") or []
            if isinstance(p, list) and len(p) >= 2]
    return True if holds_its_walls(ring, [((w[0] * Sx, w[1] * Sy), (w[2] * Sx, w[3] * Sy)) for w in walls]) else "stray"


async def _check_old_scans(hass: HomeAssistant, ms: Any, mdl: Any) -> None:
    """Each scan of one room added before the upload's check, checked once and the answer kept (the section above)."""
    todo = [m for m in ms.data.get("maps") or [] if isinstance(m, dict) and m.get("kind") == "scan" and isinstance(m.get("scan"), dict)
            and ROOM_CHECKED not in m["scan"]
            and sum(1 for r in m["scan"].get("rooms") or [] if isinstance(r, dict) and len(r.get("points") or []) >= 3) == 1]
    if not todo:
        return
    try:
        from . import scan_history as SH  # noqa: PLC0415
        await SH.async_get_store(hass)
    except Exception:  # noqa: BLE001 — no records: those scans are "unknown", checked as 0.38.381 checked them
        _quiet_error("scan_correct:old_scans")
        SH = None  # noqa: N806
    for m in todo:
        m["scan"][ROOM_CHECKED] = _old_verdict(hass, m, mdl.map_transform(str(m.get("id"))), SH)
    await ms.store.async_save(ms.data)


# A scan with no room outline (2026-12-21: the owner's open-plan living room and kitchen, its walls open where the two
# rooms meet): what is wrong, said plainly from what its upload kept (ws_maps: scan.outline, plan_file_import._outline),
# and the line-up by hand offered, which needs no outline (_walls_box). A DXF scan added before scan.outline was kept was
# read when an outline closed only where its walls met: this version closes one across an open passage too, so importing
# the file again may read it.
def _no_outline_words(sm: dict) -> tuple[str, dict[str, Any]]:
    """Why this scan has no room outline, and what to do: the sentence's id in WORDS and its values."""
    from .plan_file_import import PASSAGE_M  # noqa: PLC0415
    sc = sm.get("scan") or {}
    if sc.get(ROOM_CHECKED) == "stray":                # an earlier version's outline, checked on its walls (_check_old_scans)
        return "outline_stray", {}
    why = sc.get("outline") if isinstance(sc.get("outline"), dict) else None
    gap = {"gap_m": round(float((why or {}).get("gap_m") or 0), 1), "passage_m": PASSAGE_M}
    if why and why.get("why") == "gap" and why.get("corner"):     # closed only round a corner the scan missed (review C1)
        return "outline_corner_gap", gap
    if why and why.get("why") == "gap":
        return "outline_gap", gap
    if why and why.get("why") == "stray":
        return "outline_stray", {}
    if why is None and sc.get("source") == "dxf":
        return "outline_old_dxf", {"passage_m": PASSAGE_M}
    return "outline_no_room", {}


def _walls_box(sm: dict, t: dict) -> list[list[float]]:
    """A scan with no room outline, for the line-up by hand: the box round its walls' ends (scan.corners) in its own
    metres (its walls already run along its picture's edges: roomplan_import.plan_frame), else its whole picture. Refused
    plainly, as _scan_rooms refuses it, where the scan has no placement to give it a size (review 2026-12-21 C8)."""
    if not fabric_truth.placement_is_readable(t or {}):
        raise Refused("not_scan", "no_size")
    Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
    ends = [(float(p[0]) * Sx, float(p[1]) * Sy) for p in (sm.get("scan") or {}).get("corners") or [] if isinstance(p, list) and len(p) >= 2]
    if len(ends) < 3 or len({round(p[0], 2) for p in ends}) < 2 or len({round(p[1], 2) for p in ends}) < 2:
        ends = [(0.0, 0.0), (Sx, Sy)]
    x0, x1, y0, y1 = min(p[0] for p in ends), max(p[0] for p in ends), min(p[1] for p in ends), max(p[1] for p in ends)
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _scan_outline(ms: Any, mdl: Any, scan_id: str) -> tuple[dict, list]:
    """The scan's plan and its room's outline in its own metres (the largest room it holds), or Refused."""
    sm, rooms, big = _scan_rooms(ms, mdl, scan_id)
    return sm, rooms[big][1]


def candidates(hass: HomeAssistant, scan_id: str) -> list[dict[str, Any]]:
    """The rooms traced on the plans of the scan's floor that the scan could be, the likeliest first: by name (the
    scan's own, and its rooms'), by where the scan stands if it was placed, by shape. [{map_id, plan, room, score,
    suggested}]: `suggested` on the first when its name or place says so."""
    out = _candidates(hass, scan_id)
    for i, c in enumerate(out):
        c["suggested"] = i == 0 and c.pop("said")
        c.pop("said", None)
        c.pop("at", None)
    return out


def _candidates(hass: HomeAssistant, scan_id: str) -> list[dict[str, Any]]:
    """candidates' list, each with `said`: its name or the scan's place says it is this room (a suggestion to the owner),
    and `at`: the scan's place alone says so (it is placed, its middle in the room: evidence of where it is)."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    sm, S = _scan_outline(ms, mdl, scan_id)
    floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
    names = [str(sm.get("name") or "")] + [str(r.get("name") or "") for r in (sm.get("scan") or {}).get("rooms") or [] if isinstance(r, dict)]
    rs = rect_of(S)
    ar_s = max(rs["w"], rs["h"]) / min(rs["w"], rs["h"]) if rs else None
    st_t = mdl.map_transform(scan_id) or {}
    placed = _is_placed(st_t)
    mid = None
    if placed:
        cx = sum(p[0] for p in S) / len(S) / float(st_t["scale_x_m"])
        cy = sum(p[1] for p in S) / len(S) / float(st_t["scale_y_m"])
        mid = fabric_truth.placement_metres(st_t, cx, cy)
    geo = mdl.room_geometry_m() or {}
    out = []
    robo = _robovac_maps(hass, ms)
    for m in ms.data.get("maps") or []:
        if not isinstance(m, dict) or str(m.get("floor_id") or DEFAULT_FLOOR_ID) != floor or not _correctable(hass, ms, m, robo):
            continue
        t = mdl.map_transform(str(m.get("id")))
        if not fabric_truth.placement_is_readable(t or {}):
            continue
        for room, b in (m.get("room_bounds") or {}).items():
            pts = b.get("points") if isinstance(b, dict) and b.get("type", "poly") == "poly" else None
            if not isinstance(pts, list) or len(pts) < 3:
                continue
            name = 0.0
            for n in names:
                if _compact(room) and _compact(room) in _compact(n):
                    name = max(name, 2.0)
                elif _words(room) & _words(n):
                    name = max(name, len(_words(room) & _words(n)) / max(1, len(_words(room))))
            where = 0.0
            g = geo.get(room)
            if mid is not None and isinstance(g, dict) and isinstance(g.get("points_m"), list) and len(g["points_m"]) >= 3:
                where = 1.0 if PC._inside(mid[0], mid[1], g["points_m"]) else 0.0  # noqa: SLF001
            rd = rect_of([[float(p[0]) * float(t["scale_x_m"]), float(p[1]) * float(t["scale_y_m"])] for p in pts])
            shape = 0.0
            if rd and ar_s:
                ar_d = max(rd["w"], rd["h"]) / min(rd["w"], rd["h"])
                shape = min(ar_d, ar_s) / max(ar_d, ar_s)
            out.append({"map_id": str(m["id"]), "plan": str(m.get("name") or ""), "room": str(room),
                        "score": round(3 * name + 2 * where + shape, 3), "said": name >= 1 or where > 0, "at": where > 0})
    out.sort(key=lambda c: -c["score"])
    return out[:80]


def _traced(m: dict) -> dict[str, list]:
    """The rooms traced on a plan: {name: outline in fractions of its picture}."""
    out = {}
    for room, b in (m.get("room_bounds") or {}).items():
        pts = b.get("points") if isinstance(b, dict) and b.get("type", "poly") == "poly" else None
        if isinstance(pts, list) and len(pts) >= 3:
            out[str(room)] = pts
    return out


def _led_rooms(led: Any) -> list[dict[str, Any]]:
    """The rooms a plan's correction was learnt from, as its ledger keeps them: [{scan_id, room, j, orient, used}] (a
    correction from one room, before several were learnt from: that room)."""
    if not isinstance(led, dict):
        return []
    if isinstance(led.get("rooms"), list):
        return [r for r in led["rooms"] if isinstance(r, dict)]
    return [{"scan_id": led.get("scan_id"), "room": led.get("room"), "j": None, "orient": None, "used": True}] if led.get("room") else []


def _bearing(hass: HomeAssistant, map_id: str, m: dict, t: dict, img: tuple, sm: dict, rooms: list, big: int,
             room: str, pts: list | None = None, own: tuple | None = None, voices: dict | None = None
             ) -> tuple[list[dict], dict[str, int], dict[str, int], list[dict]]:
    """The rooms that bear on this plan's size, the owner's first: the room of this scan matched to `room`, its other
    rooms (a scan of several: where they fall, layout), and each other room scan of the floor matched to another room
    traced on the plan, only by evidence of which room it measured: the plan's last correction, the room picked for it
    at its upload, or where it stands if it is placed (its room over the traced one, ROOM_MATCH, else its middle in the
    house's room); its other rooms by layout. Never by its name alone (review 2026-12-22 B6: "Den closet" joined as the
    Den, and the plan went 8 % wrong): an unplaced scan nothing ties to a room is offered to the owner instead
    (`unplaced`). One traced room to one scanned room; `pts`, the owner's room as the fit reads it (the house's outline
    where the plan doesn't trace it). `own`: several rooms picked for this scan (its room `room` their names joined):
    (the scan's outline, the rooms' names), the rooms all taken, its other rooms laid out by none. ([{room, group (the
    scan's id), scan (its name), j, S, pts}], {group: the way its rooms' layout makes clear}, {group: the way kept with
    the plan's last correction}, [{scan_id, scan}] the unplaced scans with a room outline that nothing ties to one). One
    voice a capture (2026-12-27, the owner: "a double scan is smart enough to choose the best info from both scans"):
    `voices` (scan_history.voices_of: the capture each scan is heard as) leaves out this scan's other file (the same
    rooms said again, never another room bearing on the plan, where its room is taken and it would be matched to a
    neighbour), and takes one file of each other capture, its newest that matches a room. Another capture is another
    measurement and speaks (a place is found by where scans stand, and scans not yet placed all stand at one spot, so a
    place is no proof of the same rooms; a capture, its walls the same to the centimetre, is). None given, each scan
    alone."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    drawn = _traced(m)
    floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
    out: list[dict] = []
    ways: dict[str, int] = {}
    taken: set = set()

    def add(gsm: dict, grooms: list, anchor: int, aroom: str, apts: list | None = None, aown: tuple | None = None) -> None:
        sid, name = str(gsm["id"]), str(gsm.get("name") or "")
        out.append({"room": aroom, "group": sid, "scan": name, "j": grooms[anchor][0], "S": aown[0] if aown else grooms[anchor][1],
                    "pts": apts or drawn[aroom]})
        taken.update(aown[1] if aown else [aroom])
        if len(grooms) > 1 and not aown:
            lay = layout(drawn, t, img, grooms, anchor, aroom, taken)
            for i, n in sorted(lay["matches"].items()):
                if len(out) < ROOMS_MAX and n not in taken:
                    out.append({"room": n, "group": sid, "scan": name, "j": grooms[i][0], "S": grooms[i][1], "pts": drawn[n]})
                    taken.add(n)
            if lay["orient"] is not None:
                ways[sid] = lay["orient"]

    add(sm, rooms, big, room, pts, own)
    kept = _led_rooms((mdl.data.get(LEDGER) or {}).get(map_id))
    said: dict[str, int] = {}
    others = sorted((o for o in ms.data.get("maps") or [] if isinstance(o, dict) and o.get("kind") == "scan" and str(o.get("id")) != str(sm["id"])
                     and str(o.get("floor_id") or DEFAULT_FLOOR_ID) == floor), key=lambda o: str(o.get("created") or ""), reverse=True)
    capture = lambda mid: ((voices or {}).get(str(mid)) or {}).get("capture")  # noqa: E731
    heard = {capture(sm["id"])} - {None}
    unplaced: list[dict] = []
    for o in others:
        if len(out) >= ROOMS_MAX:
            break
        oid = str(o["id"])
        if capture(oid) in heard:
            continue                                   # its capture speaks already (this scan's own, or its newer file)
        try:
            _, grooms, gbig = _scan_rooms(ms, mdl, oid)
        except Refused:
            continue
        anchor = aroom = None
        for k in kept:
            pos = next((i for i, (j, _) in enumerate(grooms) if j == k.get("j")), gbig if k.get("j") is None else None)
            if str(k.get("scan_id")) == oid and pos is not None and k.get("room") in drawn and k["room"] not in taken:
                anchor, aroom = pos, str(k["room"])
                if k.get("orient") in (0, 1):
                    said[oid] = int(k["orient"])
                break
        pick = _pick_names(o)
        if anchor is None and len(pick) == 1 and len(grooms) == 1 and pick[0] in drawn and pick[0] not in taken:
            anchor, aroom = gbig, pick[0]
        st2 = mdl.map_transform(oid) or {}
        placed = _is_placed(st2)
        if anchor is None and placed:
            Sx2, Sy2 = float(st2["scale_x_m"]), float(st2["scale_y_m"])
            Q = [fabric_truth.placement_metres(st2, x / Sx2, y / Sy2) for x, y in grooms[gbig][1]]
            best = max(((overlap(Q, _on_plan(t, p)), n) for n, p in drawn.items() if n not in taken), default=(0.0, None))
            if best[0] >= ROOM_MATCH:
                anchor, aroom = gbig, best[1]
            else:
                c = next((c for c in _candidates(hass, oid) if c["map_id"] == map_id and c["at"] and c["room"] in drawn and c["room"] not in taken), None)
                if c is not None:
                    anchor, aroom = gbig, c["room"]
        if anchor is not None:
            add(o, grooms, anchor, aroom)
            if capture(oid) is not None:               # a scan heard in no place speaks for itself alone (voices {}: as before)
                heard.add(capture(oid))
        elif not placed and not pick:
            unplaced.append({"scan_id": oid, "scan": str(o.get("name") or "")})
    return out, ways, said, unplaced


def _size(hass: HomeAssistant, across: Any, down: Any, fit: dict | None) -> tuple[float, float] | None:
    """The room's size the owner typed (across, down), read as Measure reads a length; None when nothing was typed."""
    if not str(across or "").strip() and not str(down or "").strip():
        return None
    from . import plan_geom as G  # noqa: PLC0415
    from .plan_ai_write import feet_on  # noqa: PLC0415
    ref = (fit or {}).get("scan_rect") or [None, None]
    out = []
    for text, expect in ((across, ref[0]), (down, ref[1])):
        v = G.parse_length(str(text or "").strip() or (str(expect) if expect else ""), expect_m=expect, feet=feet_on(hass))
        if v is None or not 0.3 <= v <= 60:
            raise Refused("size", "size")
        out.append(float(v))
    return out[0], out[1]


def _correctable(hass: HomeAssistant, ms: Any, m: dict, robo: set[str] | None = None) -> bool:
    """A map whose size a correction may change: a drawn plan with its picture. Never a room scan or the robovac's own
    map (both measured: only turned and moved, never resized), a blank plan, or one whose picture is missing (review
    2026-12-20: a room picked on a floor set up from the robovac resized the robovac's map)."""
    return (m.get("kind") not in ("scan", "blank") and bool((m.get("image") or {}).get("filename"))
            and not (m.get("image") or {}).get("missing") and str(m.get("id")) not in (_robovac_maps(hass, ms) if robo is None else robo))


def _plan_room(ms: Any, mdl: Any, map_id: str, room: str, floor: str) -> tuple[dict, dict, list]:
    """The plan, its placement and the room traced on it (fractions of its picture). Only a room traced on the plan's
    picture can say how far off the picture is: the house's own outline of a room says nothing about it (review
    2026-12-20: corrected from it, the plan never settled, and a second press shrank it again)."""
    m = ms.get_map(map_id)
    if not isinstance(m, dict) or m.get("kind") == "scan" or str(m.get("floor_id") or DEFAULT_FLOOR_ID) != floor:
        raise Refused("no_plan", "no_plan")
    t = mdl.map_transform(map_id)
    if not fabric_truth.placement_is_readable(t or {}):
        raise Refused("no_scale", "no_scale")
    b = (m.get("room_bounds") or {}).get(room)
    pts = b.get("points") if isinstance(b, dict) and b.get("type", "poly") == "poly" else None
    if not isinstance(pts, list) or len(pts) < 3:
        raise Refused("no_room", "room_not_traced")
    return m, t, pts


async def _plan_rooms(hass: HomeAssistant, ms: Any, mdl: Any, map_id: str, names: list[str], floor: str) -> tuple[dict, dict, list]:
    """_plan_room for several rooms picked for one scan: the outline they make together on the plan (fractions of its
    picture: roomplan_import.union_outline in its own metres), or Refused where one isn't traced on it or they aren't
    traced side by side."""
    m = t = None
    shapes = []
    for n in names:
        m, t, pts = _plan_room(ms, mdl, map_id, n, floor)
        shapes.append(pts)
    Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
    U = await hass.async_add_executor_job(RP.union_outline, [[[float(p[0]) * Sx, float(p[1]) * Sy] for p in pts] for pts in shapes])
    if U is None:
        raise Refused("no_fit", "rooms_not_touching", {"rooms": ROOMS_JOIN.join(names), "plan": _name(m.get("name"), "this_plan")})
    return m, t, [[round(x / Sx, 5), round(y / Sy, 5)] for x, y in U]


# ══ The room picked at upload (feat/lidar-scan-first-run, 2026-12-20: "Which room is this?") ═══════════════════════
# A one-room scan's record carries the room the owner said it is (scan.room_pick: its key in the model's
# room_geometry_m, a room drawn on the scan's floor), or None when he left PadSpan to work it out; older scans have no
# such field. Picked, that room is the one: the card opens on it, the fit uses it alone, and its warnings never say the
# scan may be another room. It is looked for on the floor's plans in the house's own order (fabric_truth.room_precedence,
# the oldest plan first; never by a room's source_map_id, which nothing may decide by), among drawn plans with a picture
# only (never a robovac's own map, a scan or a blank: a measured map is never resized). On a plan that doesn't trace it
# the check is refused with a plain reason (trace it, or line the scan up by hand): the house's own outline of a room
# says nothing about a picture. A pick that names a
# room the house no longer has (renamed or removed since) is said, and the room is found as before. Never picked for a
# scan of several rooms. Where the upload found the scan's turn in its room unsure (placed.turn_unsure), both ways are
# shown and the owner picks, whatever the fit thinks.

def _turn_unsure(sm: dict) -> bool:
    """The upload said the scan's way round in its room is unsure: `placed.turn_unsure` kept with the scan (on its scan
    record, or on the map record itself)."""
    return any(isinstance(p, dict) and p.get("turn_unsure") is True for p in ((sm.get("scan") or {}).get("placed"), sm.get("placed")))


ROOMS_JOIN = " + "         # several rooms picked for one scan, as one room's name: the card shows it and sends it back
PICK_MAX = 6               # rooms one scan is said to cover at most (ws_maps.SCAN_PICK_MAX)


def _pick_names(sm: dict) -> list[str]:
    """The rooms picked for a scan at its upload (scan.room_pick: a list since 2026-12-21, one room's name before)."""
    pick = (sm.get("scan") or {}).get("room_pick")
    pick = [pick] if isinstance(pick, str) else pick
    return list(dict.fromkeys(n for n in pick if isinstance(n, str) and n.strip()))[:PICK_MAX] if isinstance(pick, list) else []


def _covers(sm: dict) -> tuple[list[str], bool]:
    """The rooms a scan covers: those picked at upload, else those its upload found it over together (scan.placed.rooms,
    an open-plan scan left to PadSpan: review 2026-12-21, never one of them alone). (names, found by the placing)."""
    names = _pick_names(sm)
    if names:
        return names, False
    placed = next((p for p in ((sm.get("scan") or {}).get("placed"), sm.get("placed")) if isinstance(p, dict) and isinstance(p.get("rooms"), list)), {})
    found = list(dict.fromkeys(n for n in placed.get("rooms") or [] if isinstance(n, str) and n.strip()))[:PICK_MAX]
    return (found, True) if len(found) >= 2 else ([], False)


def _picked(hass: HomeAssistant, sm: dict, srooms: list, floor: str) -> dict[str, Any] | None:
    """The room the owner picked for this scan at its upload: {room, gone: renamed or removed since (or moved to
    another floor), traced_on: the oldest drawn plan of the floor tracing it, map_id: that
    plan, else the oldest whose picture the room's outline lies on}. None with no pick (None, no field, a scan of
    several rooms, or a room with no outline to fit, such as a circle).
    Several rooms picked (an open-plan living room and kitchen in one scan): `room` their names joined (ROOMS_JOIN),
    `rooms` the names; traced_on the oldest plan tracing them all; gone where any is. (Rooms traced on different plans
    are a whole floor's: _floor_rooms.) Nothing picked, the rooms the upload placed it over together stand for a pick
    (_covers), `found` True, never said to be the owner's."""
    names, found = _covers(sm)
    if not names or (len(names) == 1 and len(srooms) != 1):
        return None
    label, several = ROOMS_JOIN.join(names), ({"rooms": names, **({"found": True} if found else {})} if len(names) > 1 else {})
    mdl = _stores(hass)["model"]
    geo = mdl.room_geometry_m() or {}
    if any(not isinstance(geo.get(n), dict) or str(geo[n].get("floor_id") or DEFAULT_FLOOR_ID) != floor for n in names):
        return {"room": label, **several, "gone": True}
    shapes = [[[float(q[0]), float(q[1])] for q in geo[n].get("points_m") or [] if isinstance(q, (list, tuple)) and len(q) >= 2] for n in names]
    if any(len(shape) < 3 for shape in shapes):
        return None
    plans = _plans_of(hass, floor)
    traced = next((str(m["id"]) for m in plans if all(n in _traced(m) for n in names)), None)
    shown = next((str(m["id"]) for m in plans if all(-0.05 <= v <= 1.05 for shape in shapes for q in shape for v in _frac(mdl.map_transform(str(m["id"])), q))), None)
    return {"room": label, **several, "gone": False, "traced_on": traced, "map_id": traced or shown}


def _doubt(fit: dict, name: str, picked: bool = False, rooms: bool = False, plan: Any = None, **where: Any) -> Refused:
    """Why this scan may not say this plan's size, said plainly (fit_plan's doubt). A warning, not a refusal (the owner's
    rule, 2026-12-20: gates inform, they don't block, where there is a backup and an Undo): the preview says it, and
    apply asks for it to be accepted (`accept_warning`). The room the owner picked for the scan (`picked`) is never
    said to be maybe another room. `rooms`: several rooms were picked, and are said so. `plan`: the plan a stretch would
    bend, named where a whole floor's correction has several (else "the plan")."""
    plan = plan if plan is not None else _name(None, "the_plan")
    if picked and fit["doubt"] == "stretch":
        return Refused("stretch", "stretch_rooms" if rooms else "stretch_room", {"name": name, "plan": plan, "lopsided": round(fit["lopsided"] * 100)}, **where)
    if picked:
        return Refused("poor_match", "poor_match_rooms" if rooms else "poor_match_room", {"name": name, "match": round(fit["match"] * 100), "usual": round(MATCH * 100)}, **where)
    if fit["doubt"] == "stretch":
        return Refused("not_this_room", "not_this_room", {"name": name, "plan": plan, "lopsided": round(fit["lopsided"] * 100)}, **where)
    return Refused("poor_match", "poor_match", {"name": name, "match": round(fit["match"] * 100), "usual": round(MATCH * 100)}, **where)


# ══ By hand (owner, 2026-12-20: "when there is a question about the map and lidar scan, have a tool for overlay
# alignment and maybe tie point to another map") ═════════════════════════════════════════════════════════════════════
# The owner lines the scan up himself, where the fit has a question or he doubts it: the scan laid over the plan's
# picture, dragged and turned, the plan stretched under it (`overlay`: the plan's two factors, the scan's turn on the
# plan, the spot of the picture under the scan's room's middle); or the same points tapped on the scan and on a map of
# its floor (`pairs`). Either is read into the same correction as the automatic one (hand_fit: the plan's two scales
# and its origin, its turn and lean as they are, the scan's room staying where it is in the house), and goes the same
# way: preview, backup, carry-along, one Undo. Against a map that is itself measured (another room scan, a robovac's
# map: true metres) no size can change: the tie points turn and move the scan alone (solve_rigid, `place`).

PAIRS_MAX = 24             # tie points one line-up takes
CLOSE_M = 0.2              # tie points on the scan all within this of one another can't say a size or a turn
SPREAD_M = 1.0             # tie points on the plan reaching this far across (down) give that direction its own scale
ROBOVAC_PICTURE = "vacuum_map.png"   # the picture a robovac's map is imported as (ws_vacuum.commit_candidate)
MEASURED_AGREE = 0.03      # a scan and a measured map whose tie points disagree on size by more than this: one is off, said
CORNERS_MAX = 400          # corners a picture offers its taps to snap to


def _robovac_maps(hass: HomeAssistant, ms: Any) -> set[str]:
    """The maps that are a robovac's own map: each robot's linked one, and any imported from a robovac (an earlier
    one stays on the floor, never deleted)."""
    ids = {str(m.get("id")) for m in (ms.data.get("maps") or []) if isinstance(m, dict)
           and str((m.get("image") or {}).get("original_filename") or "") == ROBOVAC_PICTURE}
    try:
        from . import robot_fleet as RF  # noqa: PLC0415
        for vs in RF.loaded(hass):
            lk = (getattr(vs, "data", None) or {}).get("link")
            if isinstance(lk, dict) and lk.get("map_id"):
                ids.add(str(lk["map_id"]))
    except Exception:  # noqa: BLE001 — a robot that can't be read is a plan picture like any other
        _quiet_error("scan_correct:robovac_maps")
    return ids


def floor_maps(hass: HomeAssistant, sm: dict) -> list[dict[str, Any]]:
    """The maps of the scan's floor it can be lined up with: [{id, name, kind}], kind "plan" (a drawn plan: its size
    can be corrected), "scan" (another room scan) or "robovac" (a robovac's map), both measured. Each placed and with a
    picture to tap on; a blank floor has none. Plans first."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
    robovac = _robovac_maps(hass, ms)
    out = []
    for m in ms.data.get("maps") or []:
        if not isinstance(m, dict) or str(m.get("id")) == str(sm.get("id")) or str(m.get("floor_id") or DEFAULT_FLOOR_ID) != floor \
                or m.get("kind") == "blank" or (m.get("image") or {}).get("missing"):
            continue
        if not fabric_truth.placement_is_readable(mdl.map_transform(str(m.get("id"))) or {}):
            continue
        kind = "scan" if m.get("kind") == "scan" else "robovac" if str(m.get("id")) in robovac else "plan"
        out.append({"id": str(m["id"]), "name": str(m.get("name") or ""), "kind": kind})
    out.sort(key=lambda o: ("plan", "scan", "robovac").index(o["kind"]))
    return out[:40]


def _num(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise Refused("hand", "hand_unreadable")
    return float(v)


def _xy(v: Any, lo: float = -0.25, hi: float = 1.25) -> tuple[float, float]:
    """A spot of a picture (fractions), a little past its edges at most."""
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise Refused("hand", "hand_unreadable")
    x, y = _num(v[0]), _num(v[1])
    if not (lo <= x <= hi and lo <= y <= hi):
        raise Refused("hand", "hand_off_picture")
    return x, y


def _hand_in(hand: Any) -> dict[str, Any]:
    """The owner's line-up, read and checked: {with, pairs: [((scan fx, fy), (map fx, fy), used: True, False or "check")]
    | None, overlay: {factor,
    turn_rad, at} | None}. Refused when it isn't numbers (finite), the points are off their pictures, or the plan's
    factors are beyond FACTOR."""
    if not isinstance(hand, dict) or not isinstance(hand.get("with"), str) or not hand["with"]:
        raise Refused("hand", "hand_pick_map")
    pairs = ov = None
    if hand.get("pairs") is not None:
        raw = hand["pairs"]
        if not isinstance(raw, list) or len(raw) > PAIRS_MAX:
            raise Refused("hand", "hand_too_many", {"n": PAIRS_MAX})
        pairs = []
        for pr in raw:
            if not isinstance(pr, (list, tuple)) or len(pr) not in (2, 3) or (len(pr) == 3 and pr[2] not in (True, False, "check")):
                raise Refused("hand", "hand_unreadable")
            pairs.append((_xy(pr[0]), _xy(pr[1]), pr[2] if len(pr) == 3 else True))
    if hand.get("overlay") is not None:
        o = hand["overlay"]
        if not isinstance(o, dict):
            raise Refused("hand", "hand_unreadable")
        k = _xy(o.get("factor"), -math.inf, math.inf)
        if not all(FACTOR[0] <= v <= FACTOR[1] for v in k):
            raise Refused("hand_size", "hand_stretched")
        ov = {"factor": k, "turn_rad": _num(o.get("turn_rad")), "at": _xy(o.get("at"), -1.0, 2.0)}
    return {"with": hand["with"], "pairs": pairs, "overlay": ov}


def _local(t: dict, f: tuple[float, float], k: tuple[float, float] = (1.0, 1.0)) -> tuple[float, float]:
    """A spot of a plan's picture in the plan's own metres (before its turn), its scales times `k`: the placement's
    model (fabric_truth.placement_metres) without the origin and the turn."""
    sig = float(t.get("shear_rad") or 0.0)
    u, v = float(f[0]) * float(t["scale_x_m"]) * k[0], float(f[1]) * float(t["scale_y_m"]) * k[1]
    return (u - v * math.sin(sig), v * math.cos(sig))


def _unlocal(t: dict, p: tuple[float, float], k: tuple[float, float] = (1.0, 1.0)) -> tuple[float, float]:
    sig = float(t.get("shear_rad") or 0.0)
    v = p[1] / math.cos(sig)
    u = p[0] + v * math.sin(sig)
    return (u / (float(t["scale_x_m"]) * k[0]), v / (float(t["scale_y_m"]) * k[1]))


def _centred(P: list) -> tuple[tuple[float, float], list[tuple[float, float]]]:
    c = (sum(p[0] for p in P) / len(P), sum(p[1] for p in P) / len(P))
    return c, [(p[0] - c[0], p[1] - c[1]) for p in P]


def _line(xs: list, ys: list) -> tuple[float, float] | None:
    """A straight line through points by least squares: (slope, intercept), None when the xs don't spread."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1e-12:
        return None
    m = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return m, my - m * mx


def _fit_pairs(t: dict, dims: tuple[float, float], pairs: list, one: bool = False) -> dict[str, Any] | None:
    """Pure. The tie points' fit, every pair used (solve_points's). The scan lies on the plan a quarter turn at a time
    (its walls run along its picture's edges, roomplan_import.plan_frame, as a plan's run along its own): of the four,
    the one that leaves least. Then each direction is one straight line: down, the plan's spot against the scan's;
    across the same (with down's part of a lean taken off first). Two pairs, or points that spread neither way, give
    one scale both ways; points that spread one way only give that direction its own, the other the same (`guess`).
    Two scales within _axes_agree of each other are one (`one`: the fit made so, why_one "agree")."""
    if len(pairs) < 2:
        return None
    A, D = float(dims[0]), float(dims[1])
    q = [(g[0] * A, g[1] * D) for g, _ in pairs]
    if max(math.dist(a, b) for a in q for b in q) < CLOSE_M:
        return None
    sig = float(t.get("shear_rad") or 0.0)
    sn, cs = math.sin(sig), math.cos(sig)
    u = [(f[0] * float(t["scale_x_m"]), f[1] * float(t["scale_y_m"])) for _, f in pairs]
    w = [(x - y * sn, y * cs) for x, y in u]
    n = len(pairs)
    across = max(p[0] for p in u) - min(p[0] for p in u) >= SPREAD_M
    down = max(p[1] for p in u) - min(p[1] for p in u) >= SPREAD_M
    best = None
    for quarter in range(4):
        a = quarter * math.pi / 2
        r = [_turned(p, a) for p in q]
        guess = why = None
        if n >= 3 and across and down and not one:
            dl = _line([y * cs for _, y in u], [p[1] for p in r])
            if dl is None:
                continue
            ky, ty = dl[0], -dl[1]
            al = _line([x for x, _ in u], [p[0] + ky * y * sn for (_, y), p in zip(u, r)])
            if al is None:
                continue
            kx, tx = al[0], -al[1]
        elif n >= 3 and (across or down) and not one:
            i = 0 if across else 1
            fl = _line([p[i] for p in w], [p[i] for p in r])
            if fl is None:
                continue
            kx = ky = fl[0]
            tx, ty = kx * sum(p[0] for p in w) / n - sum(p[0] for p in r) / n, ky * sum(p[1] for p in w) / n - sum(p[1] for p in r) / n
            guess = "down" if across else "across"
        else:
            wc, W = _centred(w)
            rc, R = _centred(r)
            ww = sum(p[0] ** 2 + p[1] ** 2 for p in W)
            if ww < 1e-12:
                continue
            kx = ky = sum(a_[0] * b[0] + a_[1] * b[1] for a_, b in zip(W, R)) / ww
            tx, ty = kx * wc[0] - rc[0], ky * wc[1] - rc[1]
            why = "agree" if one and n >= 3 and across and down else "two_points" if n == 2 else "not_spread"
        if not (kx > 0 and ky > 0):
            continue
        res = [math.hypot(kx * x - ky * y * sn - tx - p[0], ky * y * cs - ty - p[1]) for (x, y), p in zip(u, r)]
        if best is None or sum(e * e for e in res) < sum(e * e for e in best["errors"]) - 1e-12:
            best = {"k": (kx, ky), "a": math.atan2(math.sin(a), math.cos(a)), "tau": (tx, ty), "errors": res, "quarter": quarter,
                    "scales": "two" if kx != ky else "one", "why_one": why, "guess": guess}
    if best is not None and not one and best["scales"] == "two" and abs(best["k"][0] / best["k"][1] - 1) <= _axes_agree():
        return _fit_pairs(t, dims, pairs, one=True) or best
    return best


def _miss(fit: dict, t: dict, dims: tuple[float, float], pair: tuple) -> float:
    """How far a tie point is from where a fit puts it, in metres (on the plan corrected by that fit)."""
    (g, f) = pair[0], pair[1]
    sig = float(t.get("shear_rad") or 0.0)
    x, y = f[0] * float(t["scale_x_m"]), f[1] * float(t["scale_y_m"])
    r = _turned((g[0] * float(dims[0]), g[1] * float(dims[1])), fit["a"])
    kx, ky = fit["k"]
    return math.hypot(kx * x - ky * y * math.sin(sig) - fit["tau"][0] - r[0], ky * y * math.cos(sig) - fit["tau"][1] - r[1])


def solve_points(t: dict, dims: tuple[float, float], pairs: list) -> dict[str, Any] | None:
    """Pure. Tie points: each the same spot tapped on the scan (fractions of its picture, `dims` metres across and down)
    and on the plan (fractions of its picture, placed by `t`), and whether it is used (a third item: True, used; False,
    left out by the owner; "check", a check point, never used: both are still checked against the rest). The fit of the pairs used (_fit_pairs: the plan's factors k, the
    scan's turn `a` on the plan, a quarter turn, and its offset `tau`: k·plan spot = turn(a)·scan spot + tau, in the
    plan's own corrected metres), and each pair's miss in metres: from a fit made WITHOUT it (leave-one-out), so one bad
    tap can't spread over the good ones; a pair left out, from the fit of the rest; None while two pairs are used (no
    check yet). None when the pairs used can't say a size (fewer than two, all within CLOSE_M on the scan)."""
    used = [p for p in pairs if len(p) < 3 or p[2] is True]
    fit = _fit_pairs(t, dims, [p[:2] for p in used])
    if fit is None:
        return None
    misses: list[float | None] = []
    for p in pairs:
        if len(p) >= 3 and p[2] is not True:
            misses.append(_miss(fit, t, dims, p))
        elif len(used) < 3:
            misses.append(None)
        else:
            rest = _fit_pairs(t, dims, [o[:2] for o in used if o is not p])
            misses.append(_miss(rest, t, dims, p) if rest is not None else None)
    return {**fit, "misses": misses, "used": len(used), "via": "points"}


def _rigid(q: list, p: list) -> tuple[float, tuple[float, float]]:
    """The turn and shift that lay points q on points p, by least squares."""
    qc, Q = _centred(q)
    pc, Pp = _centred(p)
    a = math.atan2(sum(x[0] * y[1] - x[1] * y[0] for x, y in zip(Q, Pp)), sum(x[0] * y[0] + x[1] * y[1] for x, y in zip(Q, Pp)))
    rq = _turned(qc, a)
    return a, (pc[0] - rq[0], pc[1] - rq[1])


def solve_rigid(dims: tuple[float, float], mt: dict, pairs: list) -> dict[str, Any] | None:
    """Pure. Tie points from the scan to a measured map (placed by `mt`): both in true metres, so only the scan's turn
    and place, never a size (a least-squares turn and shift). A pair's third item not True (left out, or a check point)
    is not used, and still checked. {rotation_rad, origin: the scan's new placement's, misses: each pair's in metres,
    from the fit of the others (None while two pairs are used), size: how much bigger the map has what the scan has
    (the points' own scale, never applied: two measured maps that disagree, one of them is off)}. None when the pairs
    used can't say a turn (fewer than two, or all within CLOSE_M on the scan or on the map)."""
    A, D = float(dims[0]), float(dims[1])
    q = [(g[0] * A, g[1] * D) for g, *_ in pairs]
    p = [fabric_truth.placement_metres(mt, h[0], h[1]) for _, h, *_ in pairs]
    on = [i for i, pr in enumerate(pairs) if len(pr) < 3 or pr[2] is True]
    if len(on) < 2 or max(math.dist(q[i], q[j]) for i in on for j in on) < CLOSE_M \
            or max(math.dist(p[i], p[j]) for i in on for j in on) < CLOSE_M:
        return None
    a, o = _rigid([q[i] for i in on], [p[i] for i in on])
    at = lambda i, a_, o_: math.dist((o_[0] + _turned(q[i], a_)[0], o_[1] + _turned(q[i], a_)[1]), p[i])  # noqa: E731
    misses: list[float | None] = []
    for i in range(len(pairs)):
        if i not in on:
            misses.append(at(i, a, o))
        elif len(on) < 3:
            misses.append(None)
        else:
            rest = [j for j in on if j != i]
            ai, oi = _rigid([q[j] for j in rest], [p[j] for j in rest])
            misses.append(at(i, ai, oi))
    _, Q = _centred([q[i] for i in on])
    _, Pp = _centred([p[i] for i in on])
    size = math.hypot(sum(x[0] * y[1] - x[1] * y[0] for x, y in zip(Q, Pp)), sum(x[0] * y[0] + x[1] * y[1] for x, y in zip(Q, Pp))) \
        / sum(x[0] ** 2 + x[1] ** 2 for x in Q)
    return {"rotation_rad": a, "origin": o, "misses": misses, "size": size}


def _corners(hass: HomeAssistant, m: dict, t: dict, kind: str) -> list[list[float]]:
    """The known corners on a map's picture a tap snaps to (fractions): a room scan's wall ends and its room's corners;
    a plan's traced rooms' corners; on a robovac's map, the rooms an import made, where they lie on its picture (the
    robovac's own rooms, imported from it). [] where there are none: taps there place freely."""
    pts: list = []
    if m.get("kind") == "scan":
        sc = m.get("scan") or {}
        pts = list(sc.get("corners") or []) + [q for r in sc.get("rooms") or [] if isinstance(r, dict) for q in r.get("points") or []]
    elif kind == "robovac":
        fab = _stores(hass)["fabric"]
        floor = str(m.get("floor_id") or DEFAULT_FLOOR_ID)
        for g in (fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}).values():
            if isinstance(g, dict) and g.get("committed_by") == "external_import" and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == floor:
                pts += [list(_frac(t, (float(q[0]), float(q[1])))) for q in g.get("points_m") or [] if isinstance(q, list) and len(q) >= 2]
    else:
        pts = [q for b in (m.get("room_bounds") or {}).values() if isinstance(b, dict) and b.get("type", "poly") == "poly"
               for q in b.get("points") or []]
    out: dict[tuple, list] = {}
    for q in pts:
        if isinstance(q, (list, tuple)) and len(q) >= 2 and all(isinstance(v, (int, float)) for v in q[:2]) \
                and -0.02 <= q[0] <= 1.02 and -0.02 <= q[1] <= 1.02:
            out.setdefault((round(float(q[0]), 4), round(float(q[1]), 4)), [round(float(q[0]), 4), round(float(q[1]), 4)])
    return list(out.values())[:CORNERS_MAX]


def map_ident(hass: HomeAssistant, map_id: str, measured: bool) -> dict[str, Any]:
    """Which map a line-up was made against, to tell later whether it has changed since: its picture, the robovac's
    own map id where a robovac is linked through it (robot_lineup: a robot that mapped again has another), and, for a
    measured map (whose place a correction never changes), where it is placed."""
    st = _stores(hass)
    m = st["maps"].get_map(map_id) if st["maps"] is not None else None
    img = (m or {}).get("image") or {}
    out = {"id": map_id, "picture": [img.get("filename"), img.get("width"), img.get("height"), img.get("sha256")], "robot_map_id": None}
    try:
        from . import robot_fleet as RF  # noqa: PLC0415
        for vs in RF.loaded(hass):
            lk = (getattr(vs, "data", None) or {}).get("link")
            if isinstance(lk, dict) and str(lk.get("map_id") or "") == map_id and lk.get("robot_map_id"):
                out["robot_map_id"] = str(lk["robot_map_id"])
    except Exception:  # noqa: BLE001 — a robot that can't be read says nothing about the map
        _quiet_error("scan_correct:map_ident")
    if measured:
        out["placement"] = _fp(st["model"].map_transform(map_id) if st["model"] is not None else None)
    return out


def _room_box(S: list) -> dict[str, Any] | None:
    """The scan's room as a rectangle (rect_of, or its extent where its walls don't read as one)."""
    return rect_of(S) or _extent(S)


def hand_fit(t: dict, img: tuple, scan: list, rel: dict, drawn: list | None = None) -> dict[str, Any] | None:
    """Pure. The owner's line-up (`rel`: solve_points's, or an overlay's) as a correction, in fit_plan's terms, so the
    rest is the automatic correction's: the plan's two scales times rel's factors, its turn and lean as they are, its
    origin keeping the spot of its picture under the scan's room's middle where it is in the house (the scanned room
    stays where it is; the plan grows or shrinks around it); the scan placed as lined up. `drawn`: the room traced on
    the plan, when there is one (its outline is then the owner's to choose). None when the scan can't be read."""
    try:
        Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
        rho = float(t.get("rotation_rad") or 0.0)
        W, H = float(img[0]), float(img[1])
    except (KeyError, TypeError, ValueError):
        return None
    rs = _room_box(scan)
    if rs is None or not (Sx > 0 and Sy > 0 and W > 0 and H > 0):
        return None
    kx, ky = float(rel["k"][0]), float(rel["k"][1])
    why_one = rel.get("why_one")
    if kx != ky and abs(kx / ky - 1) <= _axes_agree():
        kx = ky = math.sqrt(kx * ky)                 # across and down within plan_ai.SCALE_AXES_AGREE: one scale, its size alone
        why_one = "agree"
    a, tau = float(rel["a"]), (float(rel["tau"][0]), float(rel["tau"][1]))
    c = _turned((rs["cx"], rs["cy"]), a)
    keep = _unlocal(t, (c[0] + tau[0], c[1] + tau[1]), (kx, ky))
    new_t = {**t, "scale_x_m": round(Sx * kx, 4), "scale_y_m": round(Sy * ky, 4)}
    m_c = fabric_truth.placement_metres(t, keep[0], keep[1])
    at0 = fabric_truth.placement_metres({**new_t, "origin_x_m": 0.0, "origin_y_m": 0.0}, keep[0], keep[1])
    new_t["origin_x_m"], new_t["origin_y_m"] = round(m_c[0] - at0[0], 4), round(m_c[1] - at0[1], 4)
    o = _turned(tau, rho)
    origin_s = (new_t["origin_x_m"] + o[0], new_t["origin_y_m"] + o[1])
    rot_s = math.atan2(math.sin(rho + a), math.cos(rho + a))
    house = lambda p: (origin_s[0] + _turned(p, rot_s)[0], origin_s[1] + _turned(p, rot_s)[1])  # noqa: E731
    corners = [(rs["cx"] + q[0], rs["cy"] + q[1]) for q in (_turned((dx * rs["w"] / 2, dy * rs["h"] / 2), rs["angle"])
                                                             for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)))]
    rect = [house(p) for p in corners]
    placed = [house((float(p[0]), float(p[1]))) for p in scan]
    now = [fabric_truth.placement_metres(t, *_frac(new_t, p)) for p in rect]
    D = [list(fabric_truth.placement_metres(new_t, float(f[0]), float(f[1]))) for f in drawn] if drawn else None
    r0 = (W / Sx) / (H / Sy)
    kind = outline_kind(scan, rs) if rect_of(scan) else {"kind": "shaped"}
    r3 = lambda P: [[round(x, 3), round(y, 3)] for x, y in P]  # noqa: E731
    return {"transform": new_t, "factor": [round(kx, 4), round(ky, 4)], "how": "hand", "why_one": None,
            "hand": {"scales": "one" if abs(kx - ky) < 1e-9 else "two", "why_one": why_one, "via": rel.get("via"),
                     "guess": rel.get("guess"), "used": rel.get("used")},
            "plan_m": {"now": [round(Sx, 3), round(Sy, 3)], "new": [new_t["scale_x_m"], new_t["scale_y_m"]]},
            "room_m": {"scan": [round(rs["w"], 3), round(rs["h"], 3)],
                       "plan": [round(math.dist(now[0], now[1]), 3), round(math.dist(now[1], now[2]), 3)]},
            "scan_rect": [round(rs["w"], 3), round(rs["h"], 3)], "outline": kind,
            "scan_placement": {"origin_x_m": round(origin_s[0], 4), "origin_y_m": round(origin_s[1], 4), "rotation_rad": round(rot_s, 6)},
            "match": round(overlap(placed, D), 3) if D else None, "both_ways": False, "turned": False, "doubt": None,
            "lopsided": round(_lopsided(r0 * ky / kx), 3), "fits_both_ways": False,
            "shapes_m": {**({"drawn": r3(D)} if D else {}), "scanned": r3(placed), "rectangle": r3(rect)}}


def _overlay_rel(t: dict, scan: list, ov: dict) -> dict[str, Any] | None:
    """An overlay as solve_points's terms: the scan's room's middle on the plan's spot `at`, turned `turn_rad`, the plan
    stretched by `factor`."""
    rs = _room_box(scan)
    if rs is None:
        return None
    k = (ov["factor"][0], ov["factor"][1])
    at = _local(t, ov["at"], k)
    c = _turned((rs["cx"], rs["cy"]), ov["turn_rad"])
    return {"k": k, "a": ov["turn_rad"], "tau": (at[0] - c[0], at[1] - c[1]), "misses": None,
            "scales": "one" if abs(k[0] - k[1]) < 1e-9 else "two", "why_one": None, "via": "overlay"}


def _overlay_of(t: dict, fit: dict, scan: list) -> dict[str, Any]:
    """A correction as the overlay that draws it: the plan's factors, the scan's turn on it, the plan's spot under the
    scan's room's middle (as the corrected plan has it), so the line-up starts where the fit is."""
    rs = _room_box(scan) or {"cx": 0.0, "cy": 0.0}
    sp = fit["scan_placement"]
    c = _turned((rs["cx"], rs["cy"]), float(sp["rotation_rad"]))
    at = _frac(fit["transform"], (float(sp["origin_x_m"]) + c[0], float(sp["origin_y_m"]) + c[1]))
    a = float(sp["rotation_rad"]) - float(fit["transform"].get("rotation_rad") or 0.0)
    return {"factor": [round(float(v), 4) for v in fit["factor"]], "turn_rad": round(math.atan2(math.sin(a), math.cos(a)), 6),
            "at": [round(v, 5) for v in at]}


def _start(t: dict, img: tuple, scan: list, scan_t: dict, pts: list | None) -> dict[str, Any]:
    """Where the overlay starts on a plan: the automatic fit on the room traced on it, where there is one (even one
    with a question); else where the scan stands on the plan, if it is placed on its picture; else on the traced room's
    middle, or the picture's, the plan's size as it is."""
    fit = fit_plan(pts, t, img, scan) if pts else None
    if fit is not None:
        return _overlay_of(t, fit, scan)
    rs = _room_box(scan) or {"cx": 0.0, "cy": 0.0}
    rot = float(scan_t.get("rotation_rad") or 0.0)
    if rot or scan_t.get("origin_x_m") or scan_t.get("origin_y_m"):
        c = _turned((rs["cx"], rs["cy"]), rot)
        f = _frac(t, (float(scan_t.get("origin_x_m") or 0.0) + c[0], float(scan_t.get("origin_y_m") or 0.0) + c[1]))
        if 0 <= f[0] <= 1 and 0 <= f[1] <= 1:
            a = rot - float(t.get("rotation_rad") or 0.0)
            return {"factor": [1.0, 1.0], "turn_rad": round(math.atan2(math.sin(a), math.cos(a)), 6), "at": [round(v, 5) for v in f]}
    at = [sum(float(p[0]) for p in pts) / len(pts), sum(float(p[1]) for p in pts) / len(pts)] if pts else [0.5, 0.5]
    return {"factor": [1.0, 1.0], "turn_rad": 0.0, "at": [round(v, 5) for v in at]}


def _prepare_hand(hass: HomeAssistant, sm: dict, S: list, floor: str, rooms: list, map_id: str | None, room: str | None,
                  outline: str | None, hand: Any, box: bool = False) -> dict[str, Any]:
    """_prepare for the owner's own line-up (`hand`): the map he lines the scan up with (one of floor_maps), and what
    his line-up would do. A drawn plan ("plan" mode): its correction, as _prepare's (the room traced on it, if `room`
    is, for its outline). A measured map ("place" mode): the scan's new turn and place. With neither points nor an
    overlay yet: where the overlay starts (`start`). `box`: the scan has no room outline, and `S` is the box round its
    walls (_walls_box): the room traced on the plan keeps its own outline."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    h = _hand_in(hand)
    maps = floor_maps(hass, sm)
    o = next((m for m in maps if m["id"] == h["with"]), None)
    where = {"rooms": rooms, "maps": maps, "floor_id": floor}         # what a refusal says besides its words
    base = {**where, "scan": sm, "box": box}
    if o is None:
        raise Refused("no_map", "map_not_usable", **where)
    if map_id and map_id != o["id"]:
        raise Refused("no_map", "map_not_pressed", **where)
    om, ot = ms.get_map(o["id"]), mdl.map_transform(o["id"])
    scan_t = mdl.map_transform(str(sm["id"])) or {}
    dims = (float(scan_t["scale_x_m"]), float(scan_t["scale_y_m"]))
    rs = _room_box(S) or {"cx": 0.0, "cy": 0.0}
    base.update({"with": o, "map": om, "outline_m": [[round(float(x), 3), round(float(y), 3)] for x, y, *_ in S],
                 "centre_m": [round(rs["cx"], 3), round(rs["cy"], 3)], "pairs": h["pairs"],
                 "corners": {"scan": _corners(hass, sm, scan_t, "scan"), "other": _corners(hass, om, ot, o["kind"])},
                 "ident": map_ident(hass, o["id"], o["kind"] != "plan")})
    few = h["pairs"] is not None and sum(1 for pr in h["pairs"] if pr[2] is True) < 2
    if o["kind"] != "plan":
        if h["overlay"] is not None:
            raise Refused("measured", "measured_too", {"name": o["name"]}, **where)
        if h["pairs"] is None or few:
            return {**base, "mode": "place", "map_id": o["id"], "room": None, "fit": None}
        rig = solve_rigid(dims, ot, h["pairs"])
        if rig is None:
            raise Refused("close", "points_close", **where)
        new_s = {"origin_x_m": round(rig["origin"][0], 4), "origin_y_m": round(rig["origin"][1], 4), "rotation_rad": round(rig["rotation_rad"], 6)}
        mid_was = fabric_truth.placement_metres(scan_t, 0.5, 0.5)
        mid_now = fabric_truth.placement_metres({**scan_t, **new_s}, 0.5, 0.5)
        turned = math.degrees(math.atan2(math.sin(new_s["rotation_rad"] - float(scan_t.get("rotation_rad") or 0.0)),
                                         math.cos(new_s["rotation_rad"] - float(scan_t.get("rotation_rad") or 0.0))))
        moved = math.dist(mid_was, mid_now)
        fit = {"how": "placed", "scan_placement": new_s, "moved_m": round(moved, 2), "turned_deg": round(turned, 1), "factor": [1.0, 1.0]}
        # Never applied (a measured map's size is its own), but said when the two disagree: one of them is off.
        off = rig["size"] - 1
        return {**base, "mode": "place", "map_id": o["id"], "room": None, "fit": fit, "misses": rig["misses"], "t": ot,
                "already": moved < 0.01 and abs(turned) < 0.1, "size_off_pct": round(off * 100, 1) if abs(off) > MEASURED_AGREE else None}
    t = ot
    img = ((om.get("image") or {}).get("width"), (om.get("image") or {}).get("height"))
    b = (om.get("room_bounds") or {}).get(room) if room else None
    pts = b.get("points") if isinstance(b, dict) and b.get("type", "poly") == "poly" else None
    if not isinstance(pts, list) or len(pts) < 3:
        pts, room = None, None
    base.update({"mode": "plan", "map_id": o["id"], "room": room, "t": t, "img": img, "pts": pts})
    if (h["pairs"] is None or few) and h["overlay"] is None:
        return {**base, "fit": None, "start": _start(t, img, S, scan_t, pts)}
    if h["overlay"] is not None:
        rel = _overlay_rel(t, S, h["overlay"])
    else:
        rel = solve_points(t, dims, h["pairs"])
        if rel is None:
            raise Refused("close", "points_close_scan", **where)
    fit = hand_fit(t, img, S, rel, pts) if rel else None
    if fit is None:
        raise Refused("hand", "hand_unreadable", **where)
    if not all(FACTOR[0] <= v <= FACTOR[1] for v in fit["factor"]):
        raise Refused("hand_size", "hand_lined_too_big", **where)
    options, chosen = ["drawn"], "drawn"
    if pts and not box:
        kind = fit["outline"]["kind"]
        options = ["drawn"] + (["rectangle"] if kind in ("rectangle", "stepped") else []) + (["scanned"] if kind in ("stepped", "shaped") else [])
        chosen = outline if outline in options else ("rectangle" if kind == "rectangle" else "drawn" if kind == "shaped" else None)
    plan = _moves(hass, o["id"], t, fit, room, chosen)
    already = max(abs(fit["factor"][0] - 1), abs(fit["factor"][1] - 1)) < ALREADY and (plan or {}).get("shift_m", 0.0) < 0.01
    # The owner's line-up decides where the scan lies (the section "Where a scan lies"): it goes where he lined it up.
    lined = {k: fit["scan_placement"][k] for k in ("origin_x_m", "origin_y_m", "rotation_rad")}
    placing = {"scans": {str(sm["id"]): {"placement": lined, "why": "lined up", "name": str(sm.get("name") or ""), "moved_m": None}}, "left": []}
    return {**base, "fit": fit, "misses": rel.get("misses"), "options": options if pts else [], "chosen": chosen, "plan": plan,
            "already": already, "overlay_now": _overlay_of(t, fit, S), "hand_in": h, "placing": placing}


def _joint(hass: HomeAssistant, map_id: str, m: dict, t: dict, img: tuple, sm: dict, srooms: list, big: int, room: str,
           turn: bool | None, leave_out: Any, pts: list | None = None, unsure: bool = False, own: tuple | None = None,
           voices: dict | None = None, bearing: tuple | None = None, lay: int | None = None, placed_way: int | None = None
           ) -> dict[str, Any] | None:
    """The correction several rooms say together (the section "Several rooms"), the owner's room (`room`, this scan's)
    first; None when no other room bears on the plan, and the one room's own correction stands as it always has.
    `leave_out`: the rooms (traced names) the owner unticked; `pts`: his room as the fit reads it; `unsure`: its way
    round asked whatever the rooms say (_turn_unsure); `own`: several rooms picked for this scan (_bearing's). {fit: the
    owner's room laid on the plan as the rooms correct it, ways / which_way / turn as one room's (the rooms together leaving his room's way open), rooms_used: each
    room as it says, joint: {rooms, agree, worst, disagree}, places: {this scan: where the fit lays it}, others: [(scan
    id, name)] each other scan whose rooms are used (carried with the plan or left: _where_scans_go), own_rooms: this
    scan's rooms matched (two or more: they say how it lies)}. `voices`: who speaks for each scan (_bearing's); `bearing`:
    _bearing's answer, where the caller has it already; `lay`: the owner's pick of how his scan lies (fit_plan's);
    `placed_way`: the way round his scan already lies on his room (_way_lies), the answer where the rooms together leave
    it open and he hasn't said (`turn_placed`)."""
    # `lay` is the owner's pick of how his scan lies, and stays his: what the scans' own rooms' layout makes clear is
    # another thing (`layout_ways`), read only for which way round each scan's rooms lie (review 2026-12-29 A1).
    found, layout_ways, said, _unplaced = bearing or _bearing(hass, map_id, m, t, img, sm, srooms, big, room, pts, own, voices)
    if len(found) < 2:
        return None
    leave = {str(x) for x in (leave_out or ())}
    entries = [{**e, "reading": rd, "used": e["room"] not in leave} for i, e in enumerate(found)
               for rd in [room_reading(e["pts"], t, img, e["S"], every=unsure and i == 0)] if rd is not None]
    primary = str(sm["id"])
    if len(entries) < 2 or (entries[0]["group"], entries[0]["room"]) != (primary, room):
        return None
    r0 = (float(img[0]) / float(t["scale_x_m"])) / (float(img[1]) / float(t["scale_y_m"]))
    base = solve_rooms(entries, primary, said, layout_ways, ask=unsure)
    if base is None:
        raise Refused("no_rooms_used", "tick_room")
    head = entries[0]

    def fit_of(sol: dict) -> dict | None:
        if sol["factor"] is not None:
            ax, ay, how = _settle(sol["factor"][0], sol["factor"][1], r0)
            why = None
        else:
            ax = ay = sol["one"]
            how, why = "one", head["reading"]["by"][head["reading"]["orients"][0]]["why_one"] or "unclear"
        f = fit_plan(head["pts"], t, img, head["S"], orient=sol["assign"][primary], factor=(ax, ay, how, why), lay=lay)
        if f is not None:
            f["said_by"] = {"rooms": sol["n"], "agree": sol["agree"]}
        return f

    sol, ways, placed = base, None, False
    if base["open"]:
        ways = []
        for o in base["opts"][primary]:
            s_o = solve_rooms(entries, primary, {**said, primary: o}, layout_ways, ask=unsure)
            ways.append((s_o, fit_of(s_o)))
        if any(f is None for _, f in ways):
            return None
        placed = turn is None and placed_way in base["opts"][primary]
        if placed:                                   # the way his scan already lies: the section "Where a scan lies"
            turn = base["opts"][primary].index(placed_way) == 1
        if turn is not None:
            sol = ways[1 if turn else 0][0]
    fit = fit_of(sol)
    if fit is None:
        return None
    # The owner's scan as the fit lays it (where it is laid at all: _where_scans_go), its rooms laid on theirs together;
    # each other scan used, to be carried with the plan or left (never laid again: the section "Where a scan lies").
    mine = [e for e in entries if e["group"] == primary]
    places = {primary: _group_placement(fit, mine[0]["S"], [(e["S"], e["pts"]) for e in mine], fit["transform"])}
    others = []
    for g in dict.fromkeys(e["group"] for e in entries):
        members = [e for e in entries if e["group"] == g]
        if g != primary and any(e["used"] for e in members) and g not in sol["open_groups"]:
            others.append((g, members[0]["scan"]))   # a scan not used, or whose way round can't be told, is not written
    by = {x["room"]: x for x in sol["rooms"]}
    used = []
    for e in entries:
        x = by[e["room"]]
        used.append({"room": e["room"], "scan_id": e["group"], "scan": e["scan"], "j": e["j"], "orient": sol["assign"][e["group"]],
                     "primary": e["group"] == primary, "used": e["used"], "scan_m": x["own"]["lengths"], "factor": x["own"]["factor"],
                     "size": size_said(x["own"]["factor"]), "stretch": x["stretch"], "open": x["open"], "disagrees": x["disagrees"],
                     "apart_pct": [None if v is None else round(v * 100, 1) for v in x["apart"]] if x["apart"] else None})
    return {"fit": fit, "ways": [f for _, f in ways] if ways else None, "which_way": bool(ways) and turn is None, "turn": turn if ways else None,
            "turn_placed": bool(ways) and placed,
            "rooms_used": used, "places": places, "others": others, "own_rooms": len(mine),
            "joint": {"rooms": sol["n"], "agree": sol["agree"], "worst": sol["worst"], "disagree": [x["room"] for x in sol["rooms"] if x["disagrees"]]}}


# ══ Where a scan lies (review 2026-12-29: the Laundry's correction laid the living room's scan again, half round) ══
# Where a scan lies is decided once: by its upload's placing, or by the owner's own line-up. A correction never decides
# it again. Every placed scan a correction writes is CARRIED: its turn kept exactly, moved only as the corrected plan
# moves the spot of its picture under the scan's middle (plan_carry's "its plan moved": the same spot on the picture, the
# rule for everything given on a plan). A scan is LAID afresh by the fit only where the owner pressed it and it does not
# yet lie on the room he pressed it for (unplaced, or lying on another room): then ways that lay it about as well
# (fit_plan's `lays`, within TIE) are shown and asked, never picked. Another scan used for the plan's size but not placed
# (tied to its room only by its upload's pick) is LEFT where it is, for its own press, and named on the card. The ledger
# keeps which of these happened to each scan (`why` on its placement; `left`), so Undo and the scan's card can say it.
# One place decides it for every correction (_where_scans_go); "placed" and "lies on" are one rule each (_is_placed,
# _lies_on, ROOM_MATCH: the evidence that joins a placed scan to a room by where it lies, _bearing).
# Review 2026-12-29 of the fix: a scan lying on its room also says which way round it lies (_way_lies): where both ways
# fit, that is the answer (said, not asked: `turn_placed`); the owner's other answer is his press, and the scan turns with
# it (laid), so the plan and the scan never disagree; a scan a quarter turn off its long room doesn't lie on it. The
# owner's pick of how a laid scan lies (`lay`) is the one value every later step reads. What the card draws of the scan,
# and the outline a room takes from it, are the scan where it goes (_as_placed). A whole floor reads one placement for
# everything (_floor_geometry). Placing a scan is its own act (_placed_alone): with no plan left to correct, the scan
# pressed is still laid on its room, or put where the owner lined it up, with its own backup, ledger and Undo.

def _is_placed(st: Any) -> bool:
    """A scan placed in the house (by its upload, a line-up or a correction): a placement off where a new one starts."""
    st = st if isinstance(st, dict) else {}
    return bool(st.get("rotation_rad") or st.get("origin_x_m") or st.get("origin_y_m"))


def _in_house(st: dict, S: list) -> list[tuple[float, float]]:
    """A scan's outline (its own metres) where its placement `st` lays it in the house."""
    Sx, Sy = float(st["scale_x_m"]), float(st["scale_y_m"])
    return [fabric_truth.placement_metres(st, float(x) / Sx, float(y) / Sy) for x, y, *_ in S]


def _lies_on(st: Any, S: list, room_m: list) -> bool:
    """Pure. A scan placed (_is_placed) with its outline `S` over the room `room_m` (house metres), ROOM_MATCH of their
    area shared: it lies on that room."""
    return _is_placed(st) and fabric_truth.placement_is_readable(st) and overlap(_in_house(st, S), room_m) >= ROOM_MATCH


def _way_lies(drawn: list, t: dict, scan: list, st: Any) -> int | None:
    """Pure. Which way round (fit_plan's `orient`) a scan placed by `st` lies on a room traced on a plan placed by `t`
    (`drawn`, fractions of its picture): 0, the scan's sides as they are along the traced room's (rect_of's `w` along
    `w`), 1 turned a quarter. None where either outline can't be read as a rectangle. A placed scan lying on its room
    already says which way round it lies: the answer fit_plan's both ways would otherwise ask."""
    try:
        Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
        rho, sig = float(t.get("rotation_rad") or 0.0), float(t.get("shear_rad") or 0.0)
    except (KeyError, TypeError, ValueError):
        return None
    rd = rect_of([[float(f[0]) * Sx - float(f[1]) * Sy * math.sin(sig), float(f[1]) * Sy * math.cos(sig)] for f in drawn])
    rs = rect_of([[float(p[0]), float(p[1])] for p in scan])
    if rd is None or rs is None:
        return None
    return int(round((float(st.get("rotation_rad") or 0.0) + rs["angle"] - rho - rd["angle"]) / (math.pi / 2))) % 2


def _plan_move(t: dict, new_t: dict) -> Any:
    """A plan's move as a correction makes it: a spot of the house to where the spot of the picture under it goes."""
    return lambda p: fabric_truth.placement_metres(new_t, *_frac(t, p))


def _carried(st: dict, S: list, move: Any) -> dict[str, float]:
    """Pure. A placed scan carried by a plan's move (`move`, _plan_move's): its turn exactly as it is, shifted as the move
    takes the middle of its outline `S`."""
    mid = _middle(_in_house(st, S))
    to = move(mid)
    return {"origin_x_m": round(float(st.get("origin_x_m") or 0.0) + to[0] - mid[0], 4),
            "origin_y_m": round(float(st.get("origin_y_m") or 0.0) + to[1] - mid[1], 4), "rotation_rad": float(st.get("rotation_rad") or 0.0)}


def _where_scans_go(mdl: Any, ms: Any, scan_id: str, S: list, lies: bool, fresh: dict, move: Any, others: list) -> dict[str, Any]:
    """THE one place a correction decides where each scan it writes goes (the section "Where a scan lies"). The pressed
    scan (`scan_id`, its outline `S`): carried by the plan's `move` where it already lies on the room it was pressed for
    (`lies`), else laid where the fit lays it (`fresh`). Each other scan whose rooms the correction uses (`others`:
    [(scan id, name)]): carried where it is placed, else left as it is. {scans: {id: {placement, why: "carried" |
    "laid", name, moved_m: how far its middle moves, None where it was not placed}}, left: [{scan_id, scan}]}."""
    todo = [(scan_id, str((ms.get_map(scan_id) or {}).get("name") or ""), S, lies)]
    left: list[dict] = []
    for oid, name in others:
        if not _is_placed(mdl.map_transform(oid)):
            left.append({"scan_id": oid, "scan": name})
            continue
        try:
            _sm, rooms, big = _scan_rooms(ms, mdl, oid)
        except Refused:
            continue
        todo.append((oid, name, rooms[big][1], True))
    out: dict[str, dict] = {}
    for sid, name, P, carry in todo:
        st = mdl.map_transform(sid) or {}
        sp = _carried(st, P, move) if carry else {k: fresh[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad")}
        was = _is_placed(st) and fabric_truth.placement_is_readable(st)
        out[sid] = {"placement": sp, "why": "carried" if carry else "laid", "name": name,
                    "moved_m": round(math.dist(_middle(_in_house(st, P)), _middle(_in_house({**st, **sp}, P))), 3) if was else None,
                    "turned_deg": round(math.degrees(math.atan2(math.sin(float(sp["rotation_rad"]) - float(st.get("rotation_rad") or 0.0)),
                                                                math.cos(float(sp["rotation_rad"]) - float(st.get("rotation_rad") or 0.0)))), 1) if was else None}
    return {"scans": out, "left": left}


def _as_placed(fit: dict, to: dict) -> dict[str, Any]:
    """Pure. A fit with its shapes of the scan ("scanned", "rectangle": house metres) moved with the scan from where the
    fit laid it (its scan_placement) to where it goes (`to`, _where_scans_go's), and that placement as its own: what the
    card draws and what the room's outline takes is the scan as it is written, never the fit's own try (review
    2026-12-29 B3: a carried scan drawn, and its room given, its bay on the other wall)."""
    at = fit["scan_placement"]
    to = {k: to[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad")}
    moved = lambda P: [[round(v, 3) for v in _laid(to, [_unlaid(at, p)])[0]] for p in P]  # noqa: E731
    return {**fit, "scan_placement": to, "shapes_m": {**fit["shapes_m"], **{k: moved(fit["shapes_m"][k]) for k in ("scanned", "rectangle") if k in fit["shapes_m"]}}}


def _placed_alone(p: dict, now: Any) -> dict[str, Any] | None:
    """Where a correction with no plan to correct (`already`: the plan has the size the scan says) still places the scan
    pressed: laid on its room (not lying on it yet: unplaced, or on another room) or lined up by the owner, somewhere it
    doesn't stand now. Placing a scan is its own act, never a size correction (review 2026-12-29 B5: a scan left by
    another room's correction, its "Place it" refused as "already the size"). {scan_placement, why, moved_m: how far its
    middle moves (None where it wasn't placed), turned_deg}, or None: nothing to place. `now`: its placement now."""
    own = ((p.get("placing") or {}).get("scans") or {}).get(str(p["scan"]["id"]))
    if not own or own["why"] not in ("laid", "lined up"):
        return None
    now = now if isinstance(now, dict) else {}
    sp = own["placement"]
    turned = math.degrees(math.atan2(math.sin(float(sp["rotation_rad"]) - float(now.get("rotation_rad") or 0.0)),
                                     math.cos(float(sp["rotation_rad"]) - float(now.get("rotation_rad") or 0.0))))
    moved = own["moved_m"]
    if moved is None and _is_placed(now) and fabric_truth.placement_is_readable(now):     # a line-up says none: its picture's middle
        moved = round(math.dist(fabric_truth.placement_metres(now, 0.5, 0.5), fabric_truth.placement_metres({**now, **sp}, 0.5, 0.5)), 3)
    if moved is not None and moved < 0.01 and abs(turned) < 0.1:
        return None
    return {"scan_placement": dict(sp), "why": own["why"], "moved_m": moved, "turned_deg": round(turned, 1)}


def _placing_said(p: dict) -> dict[str, Any] | None:
    """The card's part of where the scans go: {scan: {why, moved_m} (the pressed one), others: [{scan_id, scan, moved_m}]
    (carried with the plan), left: [{scan_id, scan}] (not placed yet: left for their own press)}."""
    pl = p.get("placing")
    if not pl:
        return None
    sid = str(p["scan"]["id"])
    own = pl["scans"].get(sid) or {}
    return {"scan": {"why": own.get("why"), "moved_m": own.get("moved_m"), "turned_deg": own.get("turned_deg")},
            "others": [{"scan_id": k, "scan": v["name"], "moved_m": v["moved_m"]} for k, v in pl["scans"].items() if k != sid],
            "left": list(pl["left"])}


def _lay_asked(lays: list, lay: int | None) -> dict[str, Any]:
    """A scan laid afresh whose ways tie (fit_plan's `lays`, two or more): {lays, which_lay: until `lay` names one of
    them, lay: the one named}. Nothing to ask: {lays: []}."""
    if len(lays) < 2:
        return {"lays": [], "which_lay": False, "lay": None}
    named = lay in [x["lay"] for x in lays]
    return {"lays": lays, "which_lay": not named, "lay": lay if named else None}


# ══ A whole floor (owner, 2026-12-21: "Add it now") ═════════════════════════════
# One scan may go round rooms drawn on several plans of its floor (a house drawn as pages of one set: the bedrooms on one
# plan, the living room and kitchen on another). Its rooms, picked at upload or, with nothing picked, found under the
# scan where it is placed, are grouped by the plan that traces each (the oldest drawn plan with a picture, found as one
# room's pick is: _correctable, fabric_truth.room_precedence), and each plan is corrected by its own rooms, in one
# correction: one backup, every plan's results said, one Undo putting every plan back.
#   each      the scan holds an outline for each room (or group of rooms) and each falls on rooms of one plan: each
#             plan's rooms are fitted to their own scanned rooms (fit_plan), the scan laid where the first plan puts it
#   together  the scan has one outline round rooms of several plans (an open plan, or a file with no walls between its
#             rooms), so it can't tell the plans apart: it is fitted to their rooms together as the house has them, and
#             every plan takes the same correction, the floor growing or shrinking about its middle (a plan turned or
#             leaning on the floor its size alone, one scale). Said so, plainly; and where the rooms together could lie
#             either way round, both ways are shown and the owner says which, as for one room.
# A plan the owner unticks (leave_plans) is left as it is: in "each" its rooms say nothing; in "together" they still
# count as part of the scanned floor. Only a drawn plan with its picture is resized, as ever.
FLOOR_INSIDE = RP.ROOM_COVERED   # a room this much inside the placed scan is under it (rooms found with nothing picked)...
FLOOR_BIGGER = 1.5         # ...when those rooms add up to this much more than the largest of them (a scan of more than one room)
FLOOR_OWN = 0.8            # a scanned room is one plan's where this share of what it covers of the rooms is that plan's
FLOOR_CLOSE = (0.35, 0.6, 1.0)   # the gaps closed to make the rooms of several plans one outline


def _plans_of(hass: HomeAssistant, floor: str) -> list[dict]:
    """The floor's drawn plans with a picture and a scale, the oldest first (the house's own order)."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    robo = _robovac_maps(hass, ms)
    return sorted((m for m in ms.data.get("maps") or [] if isinstance(m, dict) and _correctable(hass, ms, m, robo)
                   and str(m.get("floor_id") or DEFAULT_FLOOR_ID) == floor and fabric_truth.placement_is_readable(mdl.map_transform(str(m.get("id"))) or {})),
                  key=fabric_truth.room_precedence)


def _scan_in_house(mdl: Any, sm: dict, srooms: list) -> list | None:
    """The scan's rooms' outlines where its placement lays them in the house (each apart: what they cover together is
    their cells together, no outline drawn round them), or None while it isn't placed."""
    st = mdl.map_transform(str(sm["id"])) or {}
    if not _is_placed(st):
        return None
    Sx, Sy = float(st["scale_x_m"]), float(st["scale_y_m"])
    return [[list(fabric_truth.placement_metres(st, float(x) / Sx, float(y) / Sy)) for x, y in r] for _j, r in srooms]


def _rooms_under(laid: list, drawn: dict[str, list]) -> list[str] | None:
    """Pure, and run in the executor (review 2026-12-21 C5: every room of the floor drawn on a 10 cm grid): the rooms of
    `drawn` ({name: outline in house metres}) a placed scan's rooms (`laid`) lie over (FLOOR_INSIDE, FLOOR_BIGGER), or
    None unless two or more. Which rooms a scan covers is the one rule a place's model asks too (roomplan_import.
    rooms_covered)."""
    under = [(n, RP._poly_area(drawn[n])) for n in RP.rooms_covered(laid, drawn)]  # noqa: SLF001
    if len(under) < 2 or sum(a for _, a in under) < FLOOR_BIGGER * max(a for _, a in under):
        return None
    return [n for n, _ in under]


async def _floor_rooms(hass: HomeAssistant, sm: dict, srooms: list, floor: str) -> dict[str, list[str]] | None:
    """A whole floor's scan: its rooms by the plan tracing each ({map_id: [room, ...]}, the plans in the order of their
    first room, picked or the house's): the rooms picked at upload, or with nothing picked those under the placed scan
    (_rooms_under, in the executor); a room traced on no such plan left out. None unless they are on two plans or more."""
    st = _stores(hass)
    mdl = st["model"]
    geo = mdl.room_geometry_m() or {}
    names, _found = _covers(sm)
    if len(names) == 1:
        return None
    if not names:
        laid = _scan_in_house(mdl, sm, srooms)
        if not laid:
            return None
        drawn = {}
        for n, g in geo.items():
            pts = [[float(q[0]), float(q[1])] for q in (g or {}).get("points_m") or [] if isinstance(q, (list, tuple)) and len(q) >= 2] if isinstance(g, dict) else []
            if len(pts) >= 3 and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == floor:
                drawn[n] = pts
        names = await hass.async_add_executor_job(_rooms_under, laid, drawn)
        if not names:
            return None
    groups: dict[str, list[str]] = {}
    plans = _plans_of(hass, floor)
    for n in names:
        on = next((str(m["id"]) for m in plans if n in _traced(m)), None)
        if on is not None:
            groups.setdefault(on, []).append(n)
    return groups if len(groups) >= 2 else None


def _plan_union(t: dict, outlines: list) -> list[list[float]] | None:
    """Rooms traced on one plan (fractions) as the one outline they make together, in fractions of its picture."""
    if len(outlines) == 1:
        return [[float(q[0]), float(q[1])] for q in outlines[0]]
    Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
    U = RP.union_outline([[[float(p[0]) * Sx, float(p[1]) * Sy] for p in pts] for pts in outlines], FLOOR_CLOSE, largest=True)
    return [[round(x / Sx, 5), round(y / Sy, 5)] for x, y in U] if U else None


# The floor's one transform model (review 2026-12-21: "one transform model for a floor, not per-case fixes"): the scan is
# laid in the house once (the shared placement); each plan takes its own factors, and its rooms' middle goes where that
# placement puts the part of the scan they are. "together": the factors are the floor's (K, on the plan's own axes: its
# across along the floor's down where it is turned a quarter; one scale, the floor's size alone, where it is turned past
# FLOOR_TURN of a quarter turn or leans), its rooms' middle where the floor's mapping p -> c + K (p - c) takes it (c the
# middle the fit keeps); "each": the factors are its own rooms' fit, its rooms' middle where the first plan's laying of the
# scan puts the scan's point that fit lays there. The first plan of "each" stays as its own fit has it.
# Each plan's stretch is judged on its own picture (review 2026-12-21 C3: a metre the same share of the floor's metres
# both ways says nothing of a picture whose pixels are not square, or of a plan taking one scale): _bends, as fit_plan.
FLOOR_TURN = math.radians(5)     # a plan turned within this of the floor, or of a quarter turn of it, takes the floor's two
                                 # factors on its own axes (they differ by under sin 5° of the stretch); further, or leaning
                                 # at all, one scale
FLOOR_LEAN = math.radians(0.5)   # ...a lean of this or less is none (fit_plan's own)


def _middle(P: list) -> tuple[float, float]:
    return ((min(p[0] for p in P) + max(p[0] for p in P)) / 2, (min(p[1] for p in P) + max(p[1] for p in P)) / 2)


def _placed_at(t: dict, k: tuple[float, float], at_m: tuple[float, float], to_m: tuple[float, float]) -> dict:
    """A plan's placement with its scales times `k`, its turn and lean as they are, and its origin such that the spot of
    its picture now at `at_m` (house metres) is at `to_m`."""
    f = _frac(t, at_m)
    new_t = {**t, "scale_x_m": round(float(t["scale_x_m"]) * k[0], 4), "scale_y_m": round(float(t["scale_y_m"]) * k[1], 4)}
    at0 = fabric_truth.placement_metres({**new_t, "origin_x_m": 0.0, "origin_y_m": 0.0}, f[0], f[1])
    new_t["origin_x_m"], new_t["origin_y_m"] = round(to_m[0] - at0[0], 4), round(to_m[1] - at0[1], 4)
    return new_t


def _unlaid(sp: dict, p: tuple[float, float]) -> tuple[float, float]:
    """The spot of the scan (its own metres) a scan placement lays at `p` (house metres)."""
    a = float(sp["rotation_rad"])
    return _turned((p[0] - float(sp["origin_x_m"]), p[1] - float(sp["origin_y_m"])), -a)


def _floor_geometry(plans: list[dict], srooms: list, big: int, turn: bool | None = False, turns: dict | None = None,
                    now: dict | None = None, lay: int | None = None) -> dict[str, Any] | None:
    """Pure, and run in the executor: a whole floor's fit (_prepare_floor's), from each plan's {map_id, t, img, traced
    (its rooms' outlines, fractions), used}. {mode, why, sp: where the scan is written, whole: the rooms together's fit,
    both_ways: the rooms together ("together") could lie either way round (fit_plan's both_ways; `turn` lays them the
    other way, None: as the scan lies, `turn_placed`, else as fitted), or a plan's own rooms ("each") could, with nothing
    of the scan to say which, plans: {map_id: {pts, fit, own (its rooms' own fit, "each"), ways ("each", only where
    nothing of the scan says its way round: its fit as laid and turned), match, turned ("together": one scale, turned or
    leaning on the floor)}}}, or {"no_union": map_id} where a plan's rooms make no one outline, or None where the scan and
    the rooms are too different. A plan asked its own way round answers in `turns` {map_id: True (turned) | False}, never
    another plan's (review 2026-12-22 B3).
    Where the scan lies decides the floor (the section "Where a scan lies", review 2026-12-29 B1): `now`, its placement
    where it is placed. Lying on the rooms together (_lies_on, the way round they are corrected), that placement; else
    where the rooms together's fit lays it, its ties `lays` (fit_plan's, `lay` the owner's pick), never decided for him.
    Which scanned room is which plan's, each plan's way round, where each plan goes and where the scan is written all
    read that one placement, never a plan's own fit's try (two assignments of the scan's rooms to the plans, one of them
    12 % off, decided by where the phone started). The scan is carried where it lies (`lies`, by `move` at the outline
    `S`: the floor's mapping, "together"; the first plan's move at its own part of the scan, "each", review B2)."""
    out: dict[str, dict] = {}
    for q in plans:
        pts = _plan_union(q["t"], q["traced"])
        if pts is None:
            return {"no_union": q["map_id"]}
        out[q["map_id"]] = {"pts": pts, "house": [_on_plan(q["t"], P) for P in q["traced"]]}
    S_all = RP.union_outline([r for _, r in srooms], FLOOR_CLOSE, largest=True) if len(srooms) > 1 else srooms[big][1]
    U = RP.union_outline([P for g in out.values() for P in g["house"]], FLOOR_CLOSE, largest=True)
    one_t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 1.0, "scale_y_m": 1.0, "rotation_rad": 0.0}
    if not (U and S_all):
        return None
    Um = [list(p) for p in U]
    on = now is not None and _lies_on(now, S_all, Um)
    way_now = _way_lies(Um, one_t, S_all, now) if on else None
    whole = fit_plan(Um, one_t, (1, 1), S_all, turn=bool(turn), lay=lay)
    if whole is None:
        return None
    placed_turn = turn is None and way_now is not None and whole["both_ways"]
    if placed_turn and whole["orient"] != way_now:   # the rooms together's way round as the scan lies on them
        whole = fit_plan(Um, one_t, (1, 1), S_all, turn=True, lay=lay) or whole
        placed_turn = whole["orient"] == way_now
    lies = on and (whole["own"]["how"] != "measured" or way_now is None or whole["orient"] == way_now)
    # The ways the rooms together fit alike (their half turn, or quarter turns) say which scanned room is which plan's, so
    # they are shown whether the scan is placed or not (recheck 2026-12-29 A-1: a scan placed half round put its rooms on
    # the wrong plans, 3.5-6 % off, unseen). Placed, its own way is pre-picked (`lay_placed`), the B4 rule; the owner's
    # other pick lays the scan that way, the plans following.
    # Re-check B-1: tie or not. Placed, every way the rooms together could take the scan is shown, the way it lies marked
    # (`placed`): pre-picked where it fits about as well as the best (within TIE, fit_plan's own measure), else asked,
    # the best marked too (`best`): a clear fit preference never overrides a placed scan unseen, nor the scan the fit.
    lays, lay_placed = whole.get("lays") or [], None
    tries = whole.get("tries") or []
    if lies and len(tries) > 1:
        r_now = float(now.get("rotation_rad") or 0.0)
        mine = max(tries, key=lambda x: math.cos(float(x["scan_placement"]["rotation_rad"]) - r_now))
        agree = mine["match"] >= tries[0]["match"] - TIE
        lays = [{**x, **({"placed": True} if x is mine else {}), **({"best": True} if x is tries[0] and not agree else {})} for x in tries]
        lay_placed = mine["lay"] if agree else None
        lies = lay is None or lay == mine["lay"]
    K = (float(whole["factor"][0]), float(whole["factor"][1]))
    R = (_extent if whole["outline"]["kind"] == "shaped" else rect_of)(Um) or _extent(Um)
    c = (R["cx"], R["cy"])                           # the middle the rooms together's fit keeps where it is
    floor_map = lambda p: (c[0] + K[0] * (p[0] - c[0]), c[1] + K[1] * (p[1] - c[1]))  # noqa: E731
    # The one placement, and the plans' frame it is in: the scan's own, the plans as they are; or the fit's, the floor
    # as the rooms together correct it.
    place, frame = (now, lambda p: p) if lies else (whole["scan_placement"], floor_map)
    # "each" where the scan holds its rooms apart and each falls on one plan's rooms, where that placement lays them.
    mode, why, mine = "together", "one_outline" if len(srooms) < 2 else "mixed", {}
    if len(srooms) >= 2:
        drawn = [(mid, RP._fill([[list(frame(p)) for p in P]])) for mid, g in out.items() for P in g["house"]]  # noqa: SLF001
        clean = True
        for _j, P in srooms:
            cells = RP._fill([[list(p) for p in _laid(place, P)]])  # noqa: SLF001
            by: dict[str, int] = {}
            for mid, D in drawn:
                by[mid] = by.get(mid, 0) + len(cells & D)
            if sum(by.values()):
                best = max(by, key=by.get)
                clean = clean and by[best] >= FLOOR_OWN * sum(by.values())
                mine.setdefault(best, []).append(P)
        if clean and all(mine.get(q["map_id"]) for q in plans if q["used"]):
            mode, why = "each", None
    used = [q for q in plans if q["used"]]
    move, S_moved, pos = floor_map, S_all, None
    if mode == "each":
        for q in used:
            mid = q["map_id"]
            S_q = RP.union_outline(mine[mid], FLOOR_CLOSE, largest=True) if len(mine[mid]) > 1 else mine[mid][0]
            if not S_q:
                return {"no_fit": mid}
            out[mid]["S"] = S_q
            # Its way round as the scan lies on it; asked only where nothing of the scan says it, or where he said it.
            way = _way_lies(out[mid]["pts"], q["t"], S_q, place)      # one rigid scan: never turned for one plan (re-check C-f)
            own = fit_plan(out[mid]["pts"], q["t"], q["img"], S_q, orient=way) if way is not None else None
            if own is not None and own["both_ways"]:     # shown, as the scan lays it (pre-picked), the other his to pick
                other = fit_plan(out[mid]["pts"], q["t"], q["img"], S_q, orient=1 - way)
                if other is not None:
                    out[mid].update(ways=[other, own] if own["turned"] else [own, other], turn=bool(own["turned"]), turn_placed=True)
            if own is None:
                mine_turn = bool((turns or {}).get(mid, False))
                own = fit_plan(out[mid]["pts"], q["t"], q["img"], S_q, turn=mine_turn)
                if own is None:
                    return {"no_fit": mid}
                if own["both_ways"]:                 # both its ways, to ask: as laid first, then turned
                    other = fit_plan(out[mid]["pts"], q["t"], q["img"], S_q, turn=not mine_turn)
                    if other is not None:
                        out[mid]["ways"] = [other, own] if mine_turn else [own, other]
            out[mid]["own"] = own
        # Every plan goes where the one placement lays its part of the scan, the first plan keeping its rooms' middle
        # where its own fit has it (`pos`); the scan is written carried by the first plan's move at its own part, or laid
        # as the one placement turns it, its first part on the first plan's rooms.
        q1, g1 = used[0], out[used[0]["map_id"]]
        at1 = fabric_truth.placement_metres(g1["own"]["transform"], *_frac(q1["t"], _middle([p for P in g1["house"] for p in P])))
        m1 = _unlaid(g1["own"]["scan_placement"], at1)
        put = _turned(m1, float(place["rotation_rad"]))
        pos = {"origin_x_m": at1[0] - put[0], "origin_y_m": at1[1] - put[1], "rotation_rad": float(place["rotation_rad"])}
        move, S_moved = _plan_move(q1["t"], g1["own"]["transform"]), g1["S"]
    sp = _carried(now, S_moved, move) if lies else pos or whole["scan_placement"]
    sp = {k: round(float(sp[k]), 6 if k == "rotation_rad" else 4) for k in ("origin_x_m", "origin_y_m", "rotation_rad")}
    for q in used:
        t, g = q["t"], out[q["map_id"]]
        mid_m = _middle([p for P in g["house"] for p in P])
        if mode == "each":
            own = g["own"]
            k = (float(own["factor"][0]), float(own["factor"][1]))
            # Where its own fit lays its rooms' middle, the scan's spot there, and where the one placement lays that.
            at = fabric_truth.placement_metres(own["transform"], *_frac(t, mid_m))
            to = _laid(pos, [_unlaid(own["scan_placement"], at)])[0]
            base = _as_placed(own, sp)
        else:
            rho = float(t.get("rotation_rad") or 0.0)
            quarter = round(rho / (math.pi / 2))
            turned = abs(rho - quarter * math.pi / 2) > FLOOR_TURN or abs(float(t.get("shear_rad") or 0.0)) > FLOOR_LEAN
            k = (math.sqrt(K[0] * K[1]),) * 2 if turned else (K[1], K[0]) if quarter % 2 else K
            to = floor_map(mid_m)
            W, H = (float(v or 0) for v in q["img"])
            r0 = (W / float(t["scale_x_m"])) / (H / float(t["scale_y_m"])) if W > 0 and H > 0 else 1.0
            base = {**_as_placed(whole, sp), "how": "one" if turned else whole["how"], "why_one": "turned" if turned else whole["why_one"],
                    "doubt": "match" if whole["match"] < MATCH else "stretch" if _bends(r0, *k) else None,
                    "lopsided": round(_lopsided(r0 * k[1] / k[0]), 3)}
            g["turned"] = turned
        new_t = _placed_at(t, k, mid_m, to)
        g["fit"] = {**{kk: v for kk, v in base.items() if kk not in ("transform", "plan_m", "factor", "orient", "orients", "own", "scan_placement")},
                    "transform": new_t, "factor": [round(new_t["scale_x_m"] / float(t["scale_x_m"]), 4), round(new_t["scale_y_m"] / float(t["scale_y_m"]), 4)],
                    "plan_m": {"now": [round(float(t["scale_x_m"]), 3), round(float(t["scale_y_m"]), 3)], "new": [new_t["scale_x_m"], new_t["scale_y_m"]]},
                    "scan_placement": sp}
        area = RP._fill([_on_plan(new_t, P) for P in q["traced"]])  # noqa: SLF001
        cells = RP._fill([[list(p) for p in _laid(sp, S_all)]])  # noqa: SLF001
        g["match"] = round(len(area & cells) / len(area), 3) if area else None
    # Either way round: the rooms together ("together"), or a plan's own rooms that nothing of the scan says ("each",
    # review C6: never decided silently; each plan asked its own, B3).
    both = bool(whole["both_ways"]) if mode == "together" else any(out[q["map_id"]].get("ways") and not out[q["map_id"]].get("turn_placed") for q in used)
    return {"mode": mode, "why": why, "sp": sp, "whole": whole, "plans": out, "both_ways": both, "lies": lies, "move": move, "S": S_moved,
            "lays": lays, "lay_placed": lay_placed if lay is None else None, "turn": bool(whole["turned"]),
            "turn_placed": bool(placed_turn) and mode == "together"}


async def _prepare_floor(hass: HomeAssistant, sm: dict, srooms: list, big: int, floor: str, groups: dict[str, list[str]], label: str,
                         rooms: list, maps: list, leave_plans: Any, turn: bool | None = None, turns: dict | None = None,
                         lay: int | None = None) -> dict[str, Any]:
    """_prepare for a whole floor's scan (the section "A whole floor"): the first plan ticked is the card's (`map_id`,
    its fit `fit`, its moves `plan`), and `floor` says every plan's: {mode: "each" | "together", why: "one_outline" |
    "mixed" (together, and why), plans: [{map_id, map, t, img, rooms, pts, used, fit, own, match, moves, turned}]}. The
    geometry is _floor_geometry's, and each plan's moves, in the executor (review 2026-12-21 C5), from a copy of the
    stores taken here (B3). Rooms together that could lie either way round (review B3: a near-square floor fitted 0.854
    both ways) are asked as one room is (_prepare): `ways`, each the fit that way of the first plan ticked that could
    (`way_map`), and `which_way` until `turn` says which, or the scan lying on them says it (`turn_placed`). "each":
    every plan ticked whose own rooms could lie either way with nothing of the scan to say which (C6) is asked its own
    (review 2026-12-22 B3): its `ways` on its own entry of `floor`, its answer in `turns` ({map_id: bool}), and
    `which_way` until each is said; where the scan lies, or the rooms together lay it, its way round on each plan is
    that (the section "Where a scan lies"). A warning is the first plan ticked whose own picture the
    correction would stretch (C3), or the scan's poor match. Where the scan goes is _where_scans_go's (`placing`), from
    the geometry's `lies` and `move`; laid afresh, its ties are asked (`lays`, `which_lay` until `lay`)."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    leave = {str(x) for x in (leave_plans or ())}
    where = {"rooms": rooms, "maps": maps, "floor_id": floor}
    first = next((k for k in groups if k not in leave), None)
    if first is None:
        raise Refused("no_rooms_used", "tick_plan", **where)
    plans: list[dict] = []
    for mid, names in groups.items():
        m, t = ms.get_map(mid), mdl.map_transform(mid)
        traced = _traced(m)
        plans.append({"map_id": mid, "map": m, "t": copy.deepcopy(t), "img": ((m.get("image") or {}).get("width"), (m.get("image") or {}).get("height")),
                      "rooms": names, "traced": [copy.deepcopy(traced[n]) for n in names], "used": mid not in leave})
    plans.sort(key=lambda q: q["map_id"] != first)   # the first plan ticked first: "each" lays the scan by it
    args = ([{k: q[k] for k in ("map_id", "t", "img", "traced", "used")} for q in plans], copy.deepcopy(srooms), big)
    turns = {str(k): bool(v) for k, v in (turns or {}).items()}
    now = mdl.map_transform(str(sm["id"]))
    now = copy.deepcopy(now) if _is_placed(now) and fabric_truth.placement_is_readable(now) else None
    geo = await hass.async_add_executor_job(_floor_geometry, *args, turn, turns, now, lay)
    named = lambda mid: next(_name(q["map"].get("name"), "a_plan") for q in plans if q["map_id"] == mid)  # noqa: E731
    if geo is None:
        raise Refused("no_fit", "rooms_too_different", {"rooms": label}, **where)
    if geo.get("no_union"):
        raise Refused("no_fit", "plan_rooms_not_touching", {"plan": named(geo["no_union"])}, **where)
    if geo.get("no_fit"):
        raise Refused("no_fit", "plan_rooms_too_different", {"plan": named(geo["no_fit"])}, **where)
    ways, way_map, asked = None, first, []
    if geo.get("both_ways") and geo["mode"] == "together":   # the other way round too, both said, neither taken for him
        other = await hass.async_add_executor_job(_floor_geometry, *args, not geo["turn"], turns, now, lay)
        if other and other.get("both_ways"):
            ways = [g["plans"][way_map]["fit"] for g in ((other, geo) if geo["turn"] else (geo, other))]
    for q in plans:
        q.update(geo["plans"][q["map_id"]])
    used = [q for q in plans if q["used"]]
    if geo["mode"] == "each":                        # each plan its own way round: asked, never borrowed
        asked = [q["map_id"] for q in used if q.get("ways") and not q.get("turn_placed")]
        for q in used:
            q["turn"] = turns.get(q["map_id"]) if q.get("ways") and not q.get("turn_placed") else q.get("turn") if q.get("ways") else None
    moves = await hass.async_add_executor_job(_floor_moves, PC.snapshot(hass), [(q["map_id"], q["t"], q["fit"]) for q in used])
    for q in plans:
        q["moves"] = moves.get(q["map_id"])
    head = plans[0]
    fit = head["fit"]
    warn = next((q for q in used if q["fit"]["doubt"]), None)
    warning = None
    if warn:
        w = _doubt(warn["fit"], label, picked=bool(_pick_names(sm)), rooms=True, plan=named(warn["map_id"]))
        warning = {"code": w.code, **w.said()}
    already = all(max(abs(q["fit"]["factor"][0] - 1), abs(q["fit"]["factor"][1] - 1)) < ALREADY and (q["moves"] or {}).get("shift_m", 0.0) < 0.01 for q in used)
    picks = _pick_names(sm)
    pm = head["map"]
    return {"rooms": [{"map_id": first, "plan": str(pm.get("name") or ""), "room": label, "score": None, "suggested": True,
                       **({"picked": True} if picks else {})}, *({**c, "suggested": False} for c in rooms)],
            "maps": maps, "map_id": first, "room": label, "floor_id": floor, "map": pm, "scan": sm, "t": head["t"], "img": head["img"],
            "fit": fit, "pts": head["pts"], "options": ["drawn"], "chosen": "drawn", "plan": head["moves"], "already": already, "ways": ways,
            "which_way": (bool(ways) and turn is None and not geo["turn_placed"]) or any(mid not in turns for mid in asked),
            "turn": geo["turn"] if ways and (turn is not None or geo["turn_placed"]) else None, "turn_placed": bool(ways) and geo["turn_placed"],
            "way_map": way_map if ways else None,
            "turns": {mid: turns[mid] for mid in asked if mid in turns} if asked else None,
            "warning": warning, "joint": None, "check": None,
            "pick": {"room": label, "state": "traced"} if picks else None, "pick_rooms": picks or None,
            "floor": {"mode": geo["mode"], "why": geo["why"], "plans": plans},
            "placing": _where_scans_go(mdl, ms, str(sm["id"]), geo["S"], geo["lies"], geo["sp"], geo["move"], []),
            **_lay_asked(geo["lays"], lay if lay is not None else geo["lay_placed"]), "lay_placed": lay is None and geo["lay_placed"] is not None}


def _floor_moves(hass: Any, wanted: list[tuple[str, dict, dict]]) -> dict[str, Any]:
    """Run in the executor: each plan's moves ({map_id: _moves'}), from [(map_id, its placement now, its fit)], a test of
    every item against every room of the floor for each plan (review 2026-12-21 C5). `hass`: plan_carry.snapshot's
    copy of the stores, taken on the event loop, never the live ones (B3)."""
    return {mid: _moves(hass, mid, t, fit, "", "drawn") for mid, t, fit in wanted}


def _floor_said(p: dict) -> dict[str, Any]:
    """The card's part of a whole floor's correction: each plan, its rooms, whether it is ticked, its size now and as
    corrected, how far off it is (size_said), how much of its rooms the scan covers once corrected, what moves with it,
    and `turned` where, corrected with the others, it takes one scale (turned or leaning on the floor: their size, not
    their stretch)."""
    out = []
    for q in p["floor"]["plans"]:
        f = q.get("fit") or {}
        asks = p["floor"]["mode"] == "each" and q["used"] and q.get("ways")   # its own way round, asked on its own row
        out.append({"map_id": q["map_id"], "plan": str(q["map"].get("name") or ""), "rooms": q["rooms"], "used": q["used"],
                    **({"turned": True} if f and q.get("turned") else {}),
                    **({"ways": _ways_said(q["t"], q["pts"], q["ways"]), "turn": q.get("turn"), **({"turn_placed": True} if q.get("turn_placed") else {})}
                       if asks else {}),
                    **({"now": f["plan_m"]["now"], "new": f["plan_m"]["new"], "factor": f["factor"], "size": size_said(f["factor"]),
                        "match": q.get("match"), "shift_m": (q.get("moves") or {}).get("shift_m", 0.0),
                        "changes": {k: len((q.get("moves") or {}).get(k) or {}) for k in (*PC.KINDS, *PC.MORE_KINDS)}} if f else {})})
    return {"mode": p["floor"]["mode"], "why": p["floor"]["why"], "plans": out}


def _check(mdl: Any, ms: Any, map_id: str, scan_id: str, fit: dict, voices: dict | None = None) -> dict[str, Any] | None:
    """A plan already corrected (its ledger), checked by a scan it was not corrected from: this room's own say against
    the plan as it is now. {agrees: within ROOMS_AGREE both ways, off_pct: the most it is off either way, size: its own
    size and stretch (size_said), from: the scans the correction was made from, at}. A check needs another capture
    (2026-12-27): a scan of the same capture as one the correction was made from (its other file: `voices`,
    scan_history.voices_of) says the same again, and is no check of it."""
    _head, led = _led_head(mdl.data.get(LEDGER) or {}, map_id)
    if not isinstance(led, dict) or map_id == scan_id:
        return None
    scans = list(dict.fromkeys([str(led.get("scan_id") or led.get("floor_scan") or "")] + [str(r.get("scan_id") or "") for r in _led_rooms(led) if r.get("used", True)]))
    capture = lambda mid: ((voices or {}).get(str(mid)) or {}).get("capture")  # noqa: E731
    if scan_id in scans or (capture(scan_id) is not None and capture(scan_id) in {capture(x) for x in scans}):
        return None
    own = fit["own"]["factor"]
    off = max(abs(math.log(own[0])), abs(math.log(own[1])))
    return {"agrees": off <= ROOMS_AGREE, "off_pct": round(off * 100, 1), "size": size_said(own), "at": led.get("at"),
            "from": [str((ms.get_map(s) or {}).get("name") or "") for s in scans if s]}


async def _prepare(hass: HomeAssistant, scan_id: str, map_id: str | None, room: str | None, outline: str | None,
                   across: Any, down: Any, turn: bool | None = None, hand: Any = None, leave_out: Any = None,
                   leave_plans: Any = None, turns: dict | None = None, lay: int | None = None) -> dict[str, Any]:
    """The one reading preview and apply share: the room (the one asked for, else the suggested one), the fit, the
    outline chosen and everything that would move. {rooms, map_id: None} when no room is asked for or suggested.
    Refused, with the rooms the scan could be, only when it can't be the room at all (no_fit: beyond FACTOR, or no
    outline to read); a poor match or a stretch is a `warning`. A room that could lie either way round (fit_plan's
    both_ways) has both `ways` and no default: `which_way` until `turn` (True or False) says which. `hand`: the owner's
    own line-up instead of the fit (_prepare_hand). Where other scanned rooms bear on the plan, the rooms together
    (_joint: `joint`, `leave_out` the rooms he unticked); on a plan corrected before from other scans, `check`. The room
    picked for the scan at its upload (_picked) is the one asked for when none is, and `pick` says how it was found.
    A whole floor's scan, its rooms on several plans: _prepare_floor (`leave_plans`, the plans the owner unticked).
    Rooms drawn together as one outline (roomplan_import.union_outline, drawn on a fine grid) are worked out in the
    executor, never on the event loop (review 2026-12-21: a floor of them took seconds).
    Where each scan it writes goes is _where_scans_go's (`placing`): the scan pressed laid afresh only where it does not
    yet lie on the room, and then ways that lay it about as well are `lays`, `which_lay` until `lay` says which."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    if mdl is None or ms is None:
        from .ws_common import store_refusal  # noqa: PLC0415
        _code, _words = store_refusal(hass, DATA_MODEL, DATA_MAPS)    # its sentence is WORDS[code], as each Refused's
        raise Refused(_code, "not_loaded" if _code == "not_loaded" else "not_ready")
    await _check_old_scans(hass, ms, mdl)
    try:
        sm, srooms, big = _scan_rooms(ms, mdl, scan_id)
    except Refused as err:
        # No room outline to fit (or one that isn't the room): said, with the line-up by hand, which needs none. The
        # scan's walls stand in for its outline there (_walls_box); its size and stretch come from the owner's line-up.
        sm = ms.get_map(scan_id)
        if err.code not in ("no_outline", "not_the_room"):
            raise
        floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
        if hand is None:
            err.extra.update(maps=floor_maps(hass, sm), floor_id=floor)
            raise
        return _prepare_hand(hass, sm, _walls_box(sm, mdl.map_transform(scan_id)), floor, [], map_id, room, outline, hand, box=True)
    S = srooms[big][1]
    floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
    rooms = candidates(hass, scan_id)
    if hand is not None:
        return _prepare_hand(hass, sm, S, floor, rooms, map_id, room, outline, hand)
    maps = floor_maps(hass, sm)
    picked = _picked(hass, sm, srooms, floor)
    groups = await _floor_rooms(hass, sm, srooms, floor)
    if groups is not None:                           # a whole floor's scan, its rooms on several plans: each plan corrected
        label = ROOMS_JOIN.join(n for names_ in groups.values() for n in names_)
        if not map_id or not room or room == label:
            return await _prepare_floor(hass, sm, srooms, big, floor, groups, label, rooms, maps, leave_plans, turn, turns, lay)
    live = picked if picked and not picked["gone"] and picked["map_id"] else None
    if live:                                         # the room picked at upload first, the others still to pick from
        pm = ms.get_map(live["map_id"]) or {}
        rooms = [{"map_id": live["map_id"], "plan": str(pm.get("name") or ""), "room": live["room"], "score": None, "suggested": True,
                  "picked": not live.get("found")},
                 *({**c, "suggested": False} for c in rooms if (c["map_id"], c["room"]) != (live["map_id"], live["room"]))]
    if not map_id or not room:
        pick = live or (rooms[0] if rooms and rooms[0].get("suggested") else None)
        if pick is None:
            return {"rooms": rooms, "maps": maps, "map_id": None, "room": None, "pick": _pick_said(picked, None, None)}
        map_id, room = pick["map_id"], pick["room"]
    on_pick = bool(live) and room == live["room"]
    names = live["rooms"] if on_pick and live.get("rooms") else None     # several rooms picked: their outline together
    pm = ms.get_map(map_id) or {}
    if pm and not _correctable(hass, ms, pm):
        raise Refused("measured", "measured_map", {"plan": _name(pm.get("name"), "that_map")},
                      rooms=rooms, maps=maps, map_id=map_id, room=room, plan=str(pm.get("name") or ""))
    if on_pick and not names and room not in _traced(pm):
        raise Refused("no_room", "picked_room_not_traced", {"room": room, "plan": _name(pm.get("name"), "this_plan")},
                      rooms=rooms, maps=maps, map_id=map_id, room=room, plan=str(pm.get("name") or ""))
    if names and any(n not in _traced(pm) for n in names):
        missing = ROOMS_JOIN.join(n for n in names if n not in _traced(pm))
        raise Refused("no_room", "picked_rooms_not_traced", {"rooms": missing, "plan": _name(pm.get("name"), "this_plan")},
                      rooms=rooms, maps=maps, map_id=map_id, room=room, plan=str(pm.get("name") or ""))
    try:
        m, t, pts = await _plan_rooms(hass, ms, mdl, map_id, names, floor) if names else _plan_room(ms, mdl, map_id, room, floor)
    except Refused as err:
        err.extra.update(rooms=rooms, maps=maps, map_id=map_id, room=room, plan=str(pm.get("name") or ""))
        raise
    if names and len(srooms) > 1:                    # a scan of several rooms for several rooms: its rooms together
        S = await hass.async_add_executor_job(RP.union_outline, [r for _, r in srooms]) or S
    unsure = _turn_unsure(sm) and len(srooms) == 1
    img = ((m.get("image") or {}).get("width"), (m.get("image") or {}).get("height"))
    fit = fit_plan(pts, t, img, S, turn=bool(turn), lay=lay)
    size = _size(hass, across, down, fit) if fit else None
    if size:
        fit = fit_plan(pts, t, img, S, size, lay=lay)
    where = {"rooms": rooms, "maps": maps, "map_id": map_id, "room": room, "plan": str(m.get("name") or "")}
    if fit is None:
        raise Refused("no_fit", "room_too_different", **where)
    # One rectangle can't tell a plan off evenly from one off unevenly with the room a quarter turn round (review
    # 2026-12-20: 3.24 x 3.0 m on a plan 14 % too big across and 33 % down ties both ways, and long side to long side
    # took the wrong one). Where both are plausible neither is taken for the owner: he says which, unless other
    # scanned rooms of the plan say it (_joint).
    # The upload found the scan's turn in its room unsure (_turn_unsure): both ways shown, whatever the fit thinks.
    # A scan already lying on the room says which way round it lies (the section "Where a scan lies"): that is the answer
    # where both ways fit and the owner hasn't said (`turn_placed`), never where the upload itself found it unsure. His
    # answer otherwise is his press: the scan turns with it (laid afresh, below), so the plan and the scan agree.
    voices = await _voices(hass, floor)
    own = (S, names) if names else None
    now = mdl.map_transform(scan_id)
    on = _lies_on(now, S, _on_plan(t, pts))
    way_now = _way_lies(pts, t, S, now) if on else None
    placed_way = None if unsure or size else way_now
    placed_turn = False
    bearing = None if size else _bearing(hass, map_id, m, t, img, sm, srooms, big, room, pts, own, voices)
    joint = None if size else _joint(hass, map_id, m, t, img, sm, srooms, big, room, turn, leave_out, pts, unsure, own, voices, bearing, lay,
                                     placed_way)
    if joint:
        fit, ways, which, turned, placed_turn = joint["fit"], joint["ways"], joint["which_way"], joint["turn"], joint["turn_placed"]
    else:
        ways = [fit_plan(pts, t, img, S, turn=w, lay=lay) for w in (False, True)] if fit["both_ways"] and not size else None
        if unsure and not ways and not size:
            first = fit_plan(pts, t, img, S, lay=lay)
            other = fit_plan(pts, t, img, S, orient=1 - first["orient"], lay=lay)
            if other is not None:
                ways = [first, other]
                fit = other if turn else first
        if ways and turn is None and placed_way is not None and placed_way in [w["orient"] for w in ways]:
            turn, placed_turn = ways[1]["orient"] == placed_way, True
            fit = ways[1 if turn else 0]
        which, turned = bool(ways) and turn is None, turn if ways else None
    warning = None
    if fit["doubt"]:
        w = _doubt(fit, room, picked=on_pick and not live.get("found"), rooms=bool(names))
        warning = {"code": w.code, **w.said()}
    kind = fit["outline"]["kind"]
    options = ["drawn"] + (["rectangle"] if kind in ("rectangle", "stepped") else []) + (["scanned"] if kind in ("stepped", "shaped") else [])
    if names:                                        # rooms together: each keeps its own outline (no one room takes the scan's)
        options = ["drawn"]
    chosen = outline if outline in options else "drawn" if names else ("rectangle" if kind == "rectangle" else "drawn" if kind == "shaped" else None)
    # Where each scan goes (the section "Where a scan lies"): this scan carried where it already lies on the room the way
    # round the plan is corrected (a typed size, or one scale both ways, takes no way round from it), else laid, and a
    # tie in how it lies asked, unless its own rooms laid on theirs say how (two or more matched). What the card draws of
    # it, and the outline the room takes from it, are the scan where it goes (_as_placed), each way round's too.
    lies_for = lambda f: on and (bool(size) or f["own"]["how"] != "measured" or way_now is None or f["orient"] == way_now)  # noqa: E731
    goes = lambda f, fresh, others=(): _where_scans_go(mdl, ms, scan_id, S, lies_for(f), fresh, _plan_move(t, f["transform"]), list(others))  # noqa: E731
    lies = lies_for(fit)
    placing = goes(fit, (joint or {}).get("places", {}).get(scan_id) or fit["scan_placement"], (joint or {}).get("others") or [])
    fit = _as_placed(fit, placing["scans"][scan_id]["placement"])
    if ways:
        ways = [_as_placed(w, goes(w, w["scan_placement"])["scans"][scan_id]["placement"]) for w in ways]
    lays = [] if lies or (joint or {}).get("own_rooms", 1) > 1 else fit.get("lays") or []
    plan = _moves(hass, map_id, t, fit, room, chosen)
    already = max(abs(fit["factor"][0] - 1), abs(fit["factor"][1] - 1)) < ALREADY and (plan or {}).get("shift_m", 0.0) < 0.01
    return {"rooms": rooms, "maps": maps, "map_id": map_id, "room": room, "floor_id": floor, "map": m, "scan": sm, "t": t, "img": img,
            "fit": fit, "pts": pts, "options": options, "chosen": chosen, "plan": plan, "already": already, "ways": ways,
            "which_way": which, "turn": turned, "turn_placed": placed_turn, "warning": warning, "joint": joint,
            "check": _check(mdl, ms, map_id, scan_id, fit, voices),
            "pick": _pick_said(picked, room, m), "pick_rooms": names if names and not live.get("found") else None,
            "unplaced": bearing[3] if bearing else [], "placing": placing, **_lay_asked(lays, lay)}


async def _voices(hass: HomeAssistant, floor: str) -> dict[str, dict]:
    """Who speaks for each scan of the floor (scan_history.voices_of over places_now: its place and its capture), so a
    correction reads a place's scans together, one voice a place and a capture; {} where they can't be read (each scan
    then alone, as before places were read)."""
    try:
        from . import scan_history as SH  # noqa: PLC0415
        return SH.voices_of(await SH.places_now(hass, floor))
    except Exception:  # noqa: BLE001 — each scan alone
        _quiet_error("scan_correct:voices")
        return {}


def _pick_said(picked: dict | None, room: str | None, m: dict | None) -> dict[str, Any] | None:
    """How the room picked at upload stands, for the card: {room, state: "traced" (on this plan), "gone" (renamed or
    removed since: found as before), or None (another room is asked for, or no plan's picture holds it)}. None with no
    pick. (A picked room not traced on the plan is refused before this, in _prepare.)"""
    if not picked:
        return None
    if picked.get("found"):                          # the rooms the upload placed it over: no pick of the owner's to say
        return None
    if picked["gone"]:
        return {"room": picked["room"], "state": "gone"}
    if room != picked["room"] or not picked["map_id"] or m is None:
        return {"room": picked["room"], "state": None}
    return {"room": picked["room"], "state": "traced" if all(n in _traced(m) for n in picked.get("rooms") or [picked["room"]]) else None}


def _hand_out(p: dict) -> dict[str, Any]:
    """The line-up's own part of a preview: the map it is with, each tie point's leftover error in cm, the overlay that
    draws it now (or where it starts), the scan's room outline in its own metres and its middle, for the overlay."""
    out = {"with": p["with"], "mode": p["mode"], "outline_m": p["outline_m"], "centre_m": p["centre_m"], "corners": p["corners"],
           **({"box": True} if p.get("box") else {})}
    if p.get("size_off_pct") is not None:
        out["size_off_pct"] = p["size_off_pct"]
    if p.get("pts"):
        out["drawn"] = [[round(float(v), 4) for v in q[:2]] for q in p["pts"]]
    if p.get("misses") is not None:
        out["misses_cm"] = [None if e is None else round(e * 100, 1) for e in p["misses"]]
    if p.get("start") is not None or p.get("overlay_now") is not None:
        out["overlay"] = p.get("overlay_now") or p["start"]
    fit = p.get("fit") or {}
    if fit.get("hand"):
        out.update(fit["hand"])
    return out


def _drawn_over(t: dict, pts: list | None, fit: dict) -> dict[str, Any]:
    """A fit drawn as the plan stands now: the traced room on its picture, and the scan's true room where the plan's
    present scale puts it (the two share their middle, which the correction keeps where it is). Fractions of the
    plan's picture, and the part of it to show (`crop`)."""
    to_frac = lambda P: [[round(v, 4) for v in _frac(t, q)] for q in P]  # noqa: E731
    shapes = {k: [[round(float(v), 4) for v in q[:2]] for q in pts] if k == "drawn" and pts else to_frac(v) for k, v in fit["shapes_m"].items()}
    xs = [q[0] for P in shapes.values() for q in P]
    ys = [q[1] for P in shapes.values() for q in P]
    pad = 0.25 * max(max(xs) - min(xs), max(ys) - min(ys))
    crop = [max(0.0, min(xs) - pad), max(0.0, min(ys) - pad), min(1.0, max(xs) + pad), min(1.0, max(ys) + pad)]
    return {"crop": [round(v, 4) for v in crop], **shapes}


_SAID = ("factor", "how", "why_one", "room_m", "plan_m", "match", "doubt", "lopsided")


def _ways_said(t: dict, pts: list | None, fits: list) -> list[dict[str, Any]]:
    """Both ways round as the card shows them (as laid, then turned): each said and drawn on its plan's picture."""
    return [{"turn": w, **{k: f[k] for k in _SAID}, "size": size_said(f["factor"], **f.get("said_by", {})), "overlay": _drawn_over(t, pts, f)}
            for w, f in zip((False, True), fits)]


def _lays_said(t: dict, pts: list | None, fit: dict, lays: list, scan_t: dict) -> list[dict[str, Any]]:
    """The ways a scan laid afresh could lie that tie (fit_plan's `lays`), as the card shows them: each its quarter turn
    (`lay`, sent back as the owner's pick), how much of the room it covers, and drawn on the plan's picture as the ways
    round are (_drawn_over), with `picture`: where the scan's own picture (its walls and doors) would lie, its corners
    at its top left, top right and bottom left in fractions of the plan's picture, so he can tell the ways apart."""
    out = []
    for x in lays:
        at = {**scan_t, **x["scan_placement"]}
        corners = [[round(v, 4) for v in _frac(t, fabric_truth.placement_metres(at, *c))] for c in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))]
        out.append({"lay": x["lay"], "match": x["match"], **{k: True for k in ("placed", "best") if x.get(k)}, "overlay": {**_drawn_over(t, pts, {**fit, "shapes_m": {**fit["shapes_m"], "scanned": x["scanned"]}}),
                                                                       "picture": corners}})
    return out


async def preview(hass: HomeAssistant, scan_id: str, map_id: str | None = None, room: str | None = None, outline: str | None = None,
                  across: Any = None, down: Any = None, turn: bool | None = None, hand: Any = None, leave_out: Any = None,
                  leave_plans: Any = None, turns: dict | None = None, lay: int | None = None) -> dict[str, Any]:
    """What a correction from this scan would do; nothing is written. {ok, rooms (candidates), maps (floor_maps),
    map_id, room, fit, outline: {kind, options, chosen}, changes: {kind: n}, shift_m, overlay: fractions of the plan's
    picture, undo; warning: {code, message} (a poor match or a stretch: said, and to be accepted to correct); ways:
    both ways round, each said and drawn, which_way while neither is picked (`turn`)}. `hand`: the owner's own line-up
    (_prepare_hand), its part said in `hand`; a placement of the scan alone ("place") changes nothing else, and says
    how far it moves and turns. Where other scanned rooms bear on the plan: `rooms_used` (each room, its scan, its own
    size and stretch, whether it is ticked, how far it is from the rest) and `joint` ({rooms that say the stretch,
    agree, worst, disagree}); `leave_out` the rooms unticked. A plan corrected before from other scans: `check`. A whole
    floor's scan: `floor` (_floor_said), each plan's say, `leave_plans` the plans unticked, `turns` each plan's own way
    round where it is asked ({map_id: bool}). Where the scans go (_placing_said): `placing`; the scan laid afresh with ways
    that tie: `lays` (each said and drawn, with the scan's picture where it would lie), `which_lay` until `lay` says
    which."""
    st = _stores(hass)
    try:
        p = await _prepare(hass, scan_id, map_id, room, outline, across, down, turn, hand, leave_out, leave_plans, turns, lay)
    except Refused as err:
        # A refused check still says the last correction from this scan, so its Undo stays on the card (review
        # 2026-12-20: corrected by hand after a "not traced" refusal, the card lost its Undo).
        if "undo" not in err.extra and st.get("model") is not None and st.get("maps") is not None:
            err.extra["undo"] = _undo_info(st["model"], st["maps"], scan_id, hass)
        raise
    undo_info = _undo_info(st["model"], st["maps"], scan_id, hass)
    if hand is not None and p.get("fit") is None:
        return {"ok": True, "rooms": p["rooms"], "maps": p["maps"], "map_id": p["map_id"], "room": p["room"], "floor_id": p["floor_id"],
                "plan": p["with"]["name"], "undo": undo_info, "hand": _hand_out(p)}
    if hand is not None and p["mode"] == "place":
        return {"ok": True, "rooms": p["rooms"], "maps": p["maps"], "map_id": p["map_id"], "room": None, "floor_id": p["floor_id"],
                "plan": p["with"]["name"], "fit": p["fit"], "changes": {}, "shift_m": p["fit"]["moved_m"], "already": p["already"],
                "kept": {"robovac_points": 0}, "undo": undo_info, "hand": _hand_out(p)}
    if p["map_id"] is None:
        return {"ok": True, "rooms": p["rooms"], "maps": p["maps"], "map_id": None, "room": None, "undo": undo_info,
                **({} if p["rooms"] else {"message": WORDS["no_room_on_floor"], "why": "no_room_on_floor", "args": {}}), **({"pick": p["pick"]} if p.get("pick") else {})}
    fit, plan = p["fit"], p["plan"]
    changes = {k: len(plan.get(k) or {}) for k in (*PC.KINDS, *PC.MORE_KINDS)} if plan else {}
    shift = (plan or {}).get("shift_m", 0.0)
    kept = _robovac_points(st["cal"], p["floor_id"], p["t"])
    extra: dict[str, Any] = {}
    if p.get("floor"):                               # every plan ticked moves its own: counted together, each said apart
        used = [q for q in p["floor"]["plans"] if q["used"]]
        changes = {k: sum(len((q.get("moves") or {}).get(k) or {}) for q in used) for k in (*PC.KINDS, *PC.MORE_KINDS)}
        shift = max([(q.get("moves") or {}).get("shift_m", 0.0) for q in used] + [0.0])
        kept = sum(_robovac_points(st["cal"], p["floor_id"], q["t"]) for q in used)
        extra["floor"] = _floor_said(p)
    if hand is not None:
        extra["hand"] = _hand_out(p)
    if p.get("ways"):
        on = next((q for q in (p.get("floor") or {}).get("plans", []) if q["map_id"] == p.get("way_map")), p)   # the plan asked about
        extra.update(which_way=p["which_way"], turn=p["turn"], **({"ways_map_id": on["map_id"]} if p.get("way_map") else {}),
                     ways=_ways_said(on["t"], on["pts"], p["ways"]), **({"turn_placed": True} if p.get("turn_placed") else {}))
    elif p.get("turns") is not None:                 # a whole floor "each": each plan's ways on its own row (_floor_said)
        extra.update(which_way=p["which_way"], turns=p["turns"])
    if p.get("warning"):
        extra["warning"] = p["warning"]
    if p.get("joint"):
        extra.update(rooms_used=p["joint"]["rooms_used"], joint=p["joint"]["joint"])
    if p.get("check"):
        extra["check"] = p["check"]
    if p.get("pick"):
        extra["pick"] = p["pick"]
    if p.get("unplaced"):                            # scans nothing ties to a room: offered to place, never joined
        extra["unplaced"] = p["unplaced"]
    if p.get("placing"):
        extra["placing"] = _placing_said(p)
    if p.get("lays"):                                # how the scan lies, a tie: both said and drawn, his to pick
        extra.update(which_lay=p["which_lay"], lay=p["lay"], lays=_lays_said(p["t"], p["pts"], fit, p["lays"], st["model"].map_transform(scan_id)),
                     **({"lay_placed": True} if p.get("lay_placed") else {}))
    return {"ok": True, "rooms": p["rooms"], "map_id": p["map_id"], "plan": str(p["map"].get("name") or ""), "room": p["room"],
            "floor_id": p["floor_id"], "fit": {**{k: v for k, v in fit.items() if k not in ("transform", "shapes_m", "said_by")},
                                               "size": size_said(fit["factor"], **fit.get("said_by", {}))},
            "outline": {**fit["outline"], "options": p["options"], "chosen": p["chosen"]},
            "changes": changes, "shift_m": shift, "already": p["already"],
            "kept": {"robovac_points": kept},
            "overlay": _drawn_over(p["t"], p["pts"], fit), "undo": undo_info, "maps": p["maps"], **extra}


def _robovac_points(cal: Any, floor: str, t: dict) -> int:
    """The calibration points the robovac recorded that stand on this plan's picture: they stay (the module's docstring)."""
    from .calibration_store import ROBOT_LABEL  # noqa: PLC0415
    n = 0
    for q in (getattr(cal, "data", None) or {}).get("points") or []:
        if not isinstance(q, dict) or not str(q.get("label") or "").startswith((ROBOT_LABEL, "[vacuum]")) \
                or str(q.get("floor_id") or DEFAULT_FLOOR_ID) != floor or q.get("x_m") is None or q.get("y_m") is None:
            continue
        f = _frac(t, (float(q["x_m"]), float(q["y_m"])))
        n += 0 <= f[0] <= 1 and 0 <= f[1] <= 1
    return n


def _measured(fit: dict, img: tuple, today: str) -> list[dict[str, Any]]:
    """The room's two true lengths as the plan's measurements (Measure's own record: two points on the picture, the
    length between them): a corrected plan is a measured one."""
    t = fit["transform"]
    R = [_frac(t, p) for p in fit["shapes_m"]["rectangle"]]
    out = []
    for (a, b), d in zip(((R[0], R[1]), (R[1], R[2])), fit["room_m"]["scan"]):
        px = math.hypot((b[0] - a[0]) * img[0], (b[1] - a[1]) * img[1])
        out.append({"p1": [round(a[0], 4), round(a[1], 4)], "p2": [round(b[0], 4), round(b[1], 4)], "distance_m": round(float(d), 4),
                    "px_per_meter": round(px / float(d), 2),
                    "angle_deg": round(math.degrees(math.atan2((b[1] - a[1]) * img[1], (b[0] - a[0]) * img[0])), 1),
                    "date": today, "source": "scan"})
    return out


def _measured_rooms(t: dict, traced: list, img: tuple, today: str) -> list[dict[str, Any]]:
    """A plan corrected with the rooms of others (a whole floor's, together): its two lengths across and down its own
    rooms' box as the correction makes them, kept as Measure keeps a length (_measured's records)."""
    xs, ys = [float(p[0]) for P in traced for p in P], [float(p[1]) for P in traced for p in P]
    (x0, x1), (y0, y1) = (min(xs), max(xs)), (min(ys), max(ys))
    out = []
    for a, b in (((x0, y0), (x1, y0)), ((x0, y0), (x0, y1))):
        d = math.dist(fabric_truth.placement_metres(t, *a), fabric_truth.placement_metres(t, *b))
        px = math.hypot((b[0] - a[0]) * img[0], (b[1] - a[1]) * img[1])
        if d > 0 and px > 0:
            out.append({"p1": [round(a[0], 4), round(a[1], 4)], "p2": [round(b[0], 4), round(b[1], 4)], "distance_m": round(d, 4),
                        "px_per_meter": round(px / d, 2), "angle_deg": round(math.degrees(math.atan2((b[1] - a[1]) * img[1], (b[0] - a[0]) * img[0])), 1),
                        "date": today, "source": "scan"})
    return out


def _drop_pointers(led: dict, map_id: str) -> None:
    """A plan's ledger written over: the whole floor's other plans that pointed at its last correction point at nothing."""
    for k in [k for k, v in led.items() if isinstance(v, dict) and v.get("with") == map_id]:
        led.pop(k, None)


def _led_head(ledger: dict, map_id: str) -> tuple[str, Any]:
    """A plan's correction in the ledger: its own, or the whole floor's it was one plan of (followed only where that
    correction lists the plan). (the key it is under, the entry or None)."""
    led = ledger.get(map_id)
    if isinstance(led, dict) and led.get("with"):
        head = ledger.get(str(led["with"]))
        if isinstance(head, dict) and map_id in ((head.get("floor") or {}).get("plans") or []):
            return str(led["with"]), head
        return map_id, None
    return map_id, led


def _moves(hass: HomeAssistant, map_id: str, t: dict, fit: dict, room: str, outline: str | None) -> dict[str, Any] | None:
    """Everything on the plan and where it goes (plan_carry.moves_between, at the millimetre), the room taking the
    scan's outline when the owner chose one: what stands in it follows that outline as in any room's change."""
    return PC.moves_between(hass, map_id, t, fit["transform"], more=True, min_shift_m=0.0005,
                            rooms_to={room: fit["shapes_m"][outline]} if outline in ("rectangle", "scanned") and room else None)


def _undo_info(mdl: Any, ms: Any, scan_id: str, hass: HomeAssistant | None = None) -> dict[str, Any] | None:
    """The correction this scan made that can still be undone, the latest of them: {map_id, plan, room, at}; a line-up
    of the scan alone with a measured map (keyed by the scan itself) also says that map: `lined_up_with`; the scan placed
    alone on its room of a plan that had its size already (_placed_alone) says that room: `placed_on`."""
    best = None
    for map_id, led in ((mdl.data.get(LEDGER) or {}) if mdl is not None else {}).items():
        mine = isinstance(led, dict) and not led.get("with") and (scan_id in (led.get("scan_id"), led.get("floor_scan"))
                                                                  or any(r.get("scan_id") == scan_id and r.get("used", True) for r in _led_rooms(led)))
        if mine and (best is None or str(led.get("at") or "") >= str(best[1].get("at") or "")):
            best = (map_id, led)
    if best is None:
        return None
    map_id, led = best
    names = [str((ms.get_map(m) or {}).get("name") or "") for m in ((led.get("floor") or {}).get("plans") or [led.get("on") or map_id])]
    out = {"map_id": map_id, "plan": ", ".join(names), "room": led.get("room"), "at": led.get("at")}
    if map_id == scan_id and (led.get("hand") or {}).get("with"):
        out["lined_up_with"] = str((ms.get_map(led["hand"]["with"]) or {}).get("name") or "")
    elif map_id == scan_id and led.get("on"):
        out["placed_on"] = str(led.get("room") or out["plan"])
    if isinstance(led.get("hand"), dict):
        out["hand"] = dict(led["hand"])
        was = led["hand"].get("map")
        if hass is not None and isinstance(was, dict):
            # The map the line-up was made against, as it is now: another picture, another robovac map, or (a measured
            # map) moved since, and its points may not match it any more.
            out["hand"]["changed"] = map_ident(hass, str(was.get("id") or ""), "placement" in was) != was
    for k in ("turn", "accepted"):
        if k in led:
            out[k] = led[k]
    # What the correction did with this scan (the section "Where a scan lies"): "laid", "carried", "lined up", or "left".
    pl = led.get("placements") if isinstance(led.get("placements"), dict) else {}
    key = "plan" if map_id == scan_id else "scan" if scan_id in (led.get("scan_id"), led.get("floor_scan")) else "scan:" + scan_id
    why = pl[key].get("why") if isinstance(pl.get(key), dict) else None
    if why or scan_id in (led.get("left") or []):
        out["placed"] = why or "left"
    return out


# ── The ledger: a copy of every record as it was, and a fingerprint of it as the correction left it ──────────────────
_GONE = object()


# On a plan's record but no part of its drawing: never taken for an edit, and kept as it is by an Undo.
_NOT_DRAWING = ("size_note_hidden",)


def _drawing(v: Any) -> Any:
    return {k: x for k, x in v.items() if k not in _NOT_DRAWING} if isinstance(v, dict) else v


def _fp(v: Any) -> str:
    return hashlib.sha256(json.dumps(None if v is _GONE else _drawing(v), sort_keys=True, default=str).encode()).hexdigest()[:20] + ("" if v is not _GONE else "-")


def _at(data: Any, path: list, make: bool = False) -> tuple[Any, Any]:
    """The container of a path's last step and the key (or list index, None if not there) in it; (None, None) when the
    path doesn't reach. A step {"id": x} is the entry of a list with that id."""
    cur = data
    for i, k in enumerate(path):
        last = i == len(path) - 1
        if isinstance(k, dict):
            if not isinstance(cur, list):
                return None, None
            j = next((n for n, e in enumerate(cur) if isinstance(e, dict) and e.get("id") == k.get("id")), None)
            if last:
                return cur, j
            if j is None:
                return None, None
            cur = cur[j]
        else:
            if not isinstance(cur, dict):
                return None, None
            if last:
                return cur, k
            if k not in cur:
                if not make:
                    return None, None
                cur[k] = {}
            cur = cur[k]
    return None, None


def _get(data: Any, path: list) -> Any:
    c, k = _at(data, path)
    if isinstance(c, list):
        return c[k] if k is not None else _GONE
    return c.get(k, _GONE) if isinstance(c, dict) else _GONE


def _put(data: Any, path: list, value: Any) -> None:
    c, k = _at(data, path, make=value is not _GONE)
    if isinstance(c, list):
        if value is _GONE:
            if k is not None:
                del c[k]
        elif k is None:
            c.append(copy.deepcopy(value))
        else:
            c[k] = copy.deepcopy(value)
    elif isinstance(c, dict):
        if value is _GONE:
            c.pop(k, None)
        else:
            c[k] = copy.deepcopy(value)


def _paths(plan: dict | None, map_id: str, scan_id: str, points: list) -> list[tuple[str, list]]:
    """The records a correction writes: (store, path)."""
    plan = plan or {}
    floor = plan.get("floor_id") or DEFAULT_FLOOR_ID
    out: list[tuple[str, list]] = [("maps", ["maps", {"id": map_id}]), ("maps", ["maps", {"id": scan_id}]), ("fabric", ["history"])]
    out += [("fabric", ["floors", floor, "rooms", n]) for n in plan.get("rooms") or {}]
    out += [("fabric", ["scanner_positions_m", s]) for s in plan.get("receivers") or {}]
    out += [("fabric", ["light_positions_m", e]) for e in plan.get("devices") or {}]
    out += [("fabric", ["beacon_positions_m", b]) for b in plan.get("beacons") or {}]
    out += [("fabric", ["rf_barriers_m", {"id": w}]) for w in plan.get("walls") or {}]
    out += [("zones", ["zones", z]) for z in plan.get("zones") or {}]
    out += [("house3d", ["pieces", p]) for p in plan.get("furniture") or {}]
    out += [("house3d", ["openings", o]) for o in plan.get("openings") or {}]
    out += [("cal", ["points", {"id": p}, f]) for p in points for f in ("x_m", "y_m", "x_frac", "y_frac")]
    # What plan_carry.write_moves keeps beside the places: each thing's frame, and the calibration change's own Undo.
    out += [("model", [PC.FRAMES_KEY])] + ([("cal", ["undo"])] if plan.get("points") else [])
    return out


async def _save(hass: HomeAssistant, st: dict[str, Any], stores: set[str], data3d: dict | None = None) -> None:
    for name in sorted(stores):
        s = st.get(name)
        if s is None:
            continue
        if name == "house3d":
            if data3d is not None:
                async with s.lock:
                    await s.async_write(data3d)
        else:
            await s.store.async_save(s.data)
        if name == "cal" and callable(getattr(s, "rf_points_changed", None)):
            s.rf_points_changed()


async def _put_back(hass: HomeAssistant, items: list[dict], force: bool = False) -> tuple[int, int]:
    """Each record put back as the ledger copied it, when it is still as the correction left it (`force`: whatever
    it is now: a correction cut short). (put back, left as they are)."""
    st = _stores(hass)
    done = left = 0
    touched: set[str] = set()
    data3d = copy.deepcopy(st["house3d"].data) if st.get("house3d") is not None else None
    for it in items:
        s = st.get(it["store"])
        data = data3d if it["store"] == "house3d" else getattr(s, "data", None)
        if data is None:
            continue
        now = _get(data, it["path"])
        if not force and _fp(now) != it["after"]:
            left += 0 if it["path"] == ["history"] else 1
            continue
        back = it["before"][0] if it["before"] else _GONE
        if isinstance(back, dict) and isinstance(now, dict):
            back = {**_drawing(back), **{k: now[k] for k in _NOT_DRAWING if k in now}}
        _put(data, it["path"], back)
        touched.add(it["store"])
        done += 1
    await _save(hass, st, touched, data3d if "house3d" in touched else None)
    return done, left


async def _load_more(hass: HomeAssistant) -> None:
    """Sub-zones and Live Aboard, where they are on: loaded, so what stands in them is found."""
    try:
        from . import house3d_store as H  # noqa: PLC0415
        if H.enabled(hass):
            await H.async_get_store(hass)
        from . import subzones as Z  # noqa: PLC0415
        if Z.enabled(hass):
            await Z.async_get_store(hass)
    except Exception:  # noqa: BLE001 — what can't be read is not moved, and says so in the counts
        _quiet_error("scan_correct:load_more")


async def _apply_place(hass: HomeAssistant, scan_id: str, p: dict, hand: Any = None, accepted: bool = False) -> dict[str, Any]:
    """The scan alone turned and moved, after a backup, with its own Undo (the ledger keyed by the scan: its placement is
    the one record of a placement that changes): onto a measured map ("place" mode), or onto its room on a plan that
    already has the size it says (`already`; _placed_alone: placing a scan is its own act, never a size correction,
    review 2026-12-29 B5). Nothing else moves; no size changes, neither the scan's nor the map's."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    measured = p.get("mode") == "place"
    if measured and p["already"]:
        raise Refused("already", "already_lies")
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    alone = None if measured else _placed_alone(p, mdl.map_transform(scan_id))
    if not measured and alone is None:
        raise Refused("already", "already_size")
    sm, fit = p["scan"], (p["fit"] if measured else {**p["fit"], **alone})
    onto = p["with"]["name"] if measured else (p["room"] or str(p["map"].get("name") or ""))
    backup_id = await _auto_backup(hass, ("Before lining up the room scan '" if measured else "Before placing the room scan '") + str(sm.get("name") or "")
                                   + ("' with '" if measured else "' on '") + onto + "'", [MODEL_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "backup_failed")
    points = [str(q.get("id")) for q in ((getattr(cal, "data", None) or {}).get("points") or [])
              if isinstance(q, dict) and q.get("id") and q.get("map_id") == scan_id]
    paths = [("maps", ["maps", {"id": scan_id}])] + [("cal", ["points", {"id": q}, f]) for q in points for f in ("x_m", "y_m", "x_frac", "y_frac")]
    before = []
    for name, path in paths:
        s = st.get(name)
        v = _get(getattr(s, "data", None), path) if s is not None else _GONE
        before.append({"store": name, "path": path, "before": [] if v is _GONE else [copy.deepcopy(v)]})
    moved_notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    place = {"before": copy.deepcopy(mdl.map_transform(scan_id)), "note": copy.deepcopy(moved_notes.get(scan_id))}
    try:
        await mdl.async_put_map_placement(scan_id, {**place["before"], **fit["scan_placement"], "origin_anchored": True}, place["note"])
        await mdl.async_rederive_map_fracs(scan_id, sm)
        if cal is not None:
            await cal.async_remap_from_metres(scan_id)
            await cal.store.async_save(cal.data)
        await ms.store.async_save(ms.data)
        items = []
        for b in before:
            s = st.get(b["store"])
            items.append({**b, "after": _fp(_get(getattr(s, "data", None), b["path"]) if s is not None else _GONE)})
        said = ({"hand": {"with": p["with"]["id"], "via": "points", "map": p["ident"], "pairs": [[list(a), list(b), on] for a, b, on in p["pairs"]]}}
                if measured else {**_said_with(p, hand, accepted), "on": p["map_id"]})
        mdl.data.setdefault(LEDGER, {})[scan_id] = {
            "scan_id": scan_id, "room": None if measured else p["room"], "outline": None, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "backup_id": backup_id, "items": items, **said,
            "placements": {"plan": {**place, "after": _fp(mdl.map_transform(scan_id)), "why": "lined up" if measured else alone["why"]}}}
        await mdl.store.async_save(mdl.data)
    except Exception:
        _LOGGER.exception("PadSpan: lining up a room scan with a measured map failed; putting everything back")
        await _put_back(hass, before, force=True)
        await mdl.async_put_map_placement(scan_id, place["before"], place["note"], exact=True)
        raise Refused("failed", "lineup_failed") from None
    _invalidate(hass)
    _report(hass, lambda: report_words(p, True, False) if measured else ["placed"])
    return {"ok": True, "moved": {}, "backup_id": backup_id, "map_id": scan_id, "room": None if measured else p["room"],
            "placed": {"with": p["with"]["name"] if measured else str(p["map"].get("name") or ""), "moved_m": fit["moved_m"],
                       "turned_deg": fit["turned_deg"], **({} if measured else {"room": onto})}}


# ── The usage report (telemetry.SCAN_CORRECT_SERVER; owner, 2026-12-20: "track there use and success") ──────────────
# Words and bands only, counted when a correction is made or undone: never a room, a plan, a size in metres or an id.
# The bands' edges (telemetry.SCAN_CORRECT_BANDS has their words, one more each): how far off the plan's overall size
# and its stretch were, how much of the traced room the scan shared, the worst tie point's miss in metres.
_BAND_EDGES = {"size": (0.05, 0.15, 0.30), "stretch": (0.03, 0.10), "match": (0.85, 0.95), "miss": (0.10, 0.30)}


def _band(kind: str, v: float) -> str:
    from .telemetry import SCAN_CORRECT_BANDS  # noqa: PLC0415
    return f"{kind}_{SCAN_CORRECT_BANDS[kind][sum(v >= e for e in _BAND_EDGES[kind])]}"


def _worst_miss(misses: Any, pairs: Any) -> float | None:
    """The tie points' worst miss in metres, of those used or kept as a check (one the owner left out is his to say)."""
    got = [float(m) for m, pr in zip(misses or [], pairs or []) if m is not None and (len(pr) < 3 or pr[2] is not False)]
    return max(got) if got else None


def report_words(p: dict, hand: Any, accepted: bool) -> list[str]:
    """Pure. What a correction just made says to the usage report: how it was made (the fit, tie points, an overlay, or
    the scan placed on a measured map), a warning accepted by its code, the room picked at upload used, several rooms
    together, and in bands how far off the plan was (its overall size, its stretch), how much of the traced room the scan
    shared, the rooms the fit learnt from and the worst tie point's miss. `p`: _prepare's (or _prepare_hand's) reading."""
    if p.get("mode") == "place":
        miss = _worst_miss(p.get("misses"), p.get("pairs"))
        return ["placed", *([_band("miss", miss)] if miss is not None else [])]
    fit = p["fit"]
    out = ["applied_" + (fit["hand"]["via"] if hand is not None else "fit")]
    if accepted and p.get("warning"):
        out.append("anyway_" + p["warning"]["code"])
    if hand is None:
        if (p.get("pick") or {}).get("state") == "traced":
            out.append("pick_used")
        if p.get("pick_rooms"):
            out.append("pick_several")
        used = sum(1 for r in p["joint"]["rooms_used"] if r.get("used")) if p.get("joint") else 1
        out += (["rooms_joint"] if p.get("joint") else []) + ["rooms_" + ("3up" if used >= 3 else str(used))]
        if p.get("floor"):                           # a whole floor's: its plans each by its rooms, or together
            out.append("plans_" + p["floor"]["mode"])
    kx, ky = float(fit["factor"][0]), float(fit["factor"][1])
    st = kx / ky
    out += [_band("size", abs(1 / math.sqrt(kx * ky) - 1)), _band("stretch", max(st, 1 / st) - 1)]
    if fit.get("match") is not None:
        out.append(_band("match", float(fit["match"])))
    if hand is not None and fit["hand"]["via"] == "points":
        miss = _worst_miss(p.get("misses"), (p.get("hand_in") or {}).get("pairs"))
        if miss is not None:
            out.append(_band("miss", miss))
    return out


def _report(hass: HomeAssistant, words: Any) -> None:
    """Each word counted once (telemetry.bump: nothing while the report is off, a word not on its list dropped).
    `words` a list, or a function giving one: worked out inside the guard, so a saved correction never fails on its
    report (review 2026-12-20)."""
    try:
        from .telemetry import bump  # noqa: PLC0415
        for w in (words() if callable(words) else words):
            bump(hass, "scan_correct:" + w)
    except Exception:  # noqa: BLE001 — the report must never be what stops a correction
        _quiet_error("scan_correct:report")


def _said_with(p: dict, hand: Any, accepted: bool) -> dict[str, Any]:
    """What the owner said for a correction, kept in its ledger so the card can open it again: the way round he picked,
    the warning he accepted, his line-up (the map, the tie points with which were used, or the overlay)."""
    out: dict[str, Any] = {}
    if p.get("turn") is not None and not p.get("turn_placed"):    # his answer, not the way the scan already lay
        out["turn"] = bool(p["turn"])
    if p.get("turns"):
        out["turns"] = dict(p["turns"])
    if p.get("lay") is not None and not p.get("lay_placed"):      # his pick, not the way the scan already lay
        out["lay"] = int(p["lay"])
    if accepted and p.get("warning"):
        out["accepted"] = p["warning"]["code"]
    if hand is not None:
        h = p["hand_in"]
        out["hand"] = {"with": h["with"], "via": p["fit"]["hand"]["via"], "map": p["ident"],
                       **({"pairs": [[list(a), list(b), on] for a, b, on in h["pairs"]]} if h["pairs"] is not None else {}),
                       **({"overlay": {"factor": list(h["overlay"]["factor"]), "turn_rad": h["overlay"]["turn_rad"],
                                       "at": list(h["overlay"]["at"])}} if h["overlay"] is not None else {})}
    return out


async def _apply_floor(hass: HomeAssistant, scan_id: str, p: dict, accepted: bool) -> dict[str, Any]:
    """A whole floor's correction (the section "A whole floor"): every plan ticked takes its own new placement, and
    everything on it its same spot on the picture, after one backup; the scan laid where the correction puts it. One
    ledger under the first plan keeps every record as it was and every plan's placement; each other plan's points to it,
    so the Undo on any of them puts the whole correction back. Each plan corrected is a measured one: its two true lengths
    kept as Measure keeps them (its own rooms' fit's, or, the plans together, across its rooms as corrected).
    Its shape is one an earlier PadSpan finds no Undo in (review 2026-12-21: it would put back every record but one
    plan's placement): the scan under `floor_scan`, not `scan_id`, every plan's placement under "plan:<id>", none under
    "plan"."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    sm, first = p["scan"], p["map_id"]
    used = [q for q in p["floor"]["plans"] if q["used"]]
    ids = [q["map_id"] for q in used]
    backup_id = await _auto_backup(hass, "Before correcting " + ", ".join("'" + str(q["map"].get("name") or "") + "'" for q in used) + " from a room scan",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "backup_failed")
    points = [str(c.get("id")) for c in ((getattr(cal, "data", None) or {}).get("points") or [])
              if isinstance(c, dict) and c.get("id") and c.get("map_id") in (*ids, scan_id)]
    paths: list[tuple[str, list]] = []
    for q in used:
        for path in _paths(q["moves"] or {"floor_id": p["floor_id"]}, q["map_id"], scan_id, points if q is used[0] else []):
            if path not in paths:
                paths.append(path)
    before = []
    for name, path in paths:
        s_ = st.get(name)
        v = _get(getattr(s_, "data", None), path) if s_ is not None else _GONE
        before.append({"store": name, "path": path, "before": [] if v is _GONE else [copy.deepcopy(v)]})
    notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    place = {"plan:" + q["map_id"]: {"before": copy.deepcopy(q["t"]), "note": copy.deepcopy(notes.get(q["map_id"]))} for q in used}
    place["scan"] = {"before": copy.deepcopy(mdl.map_transform(scan_id)), "note": copy.deepcopy(notes.get(scan_id))}
    key = lambda q: "plan:" + q["map_id"]  # noqa: E731
    today = time.strftime("%Y-%m-%d", time.gmtime())
    moved: dict[str, int] = {}
    try:
        for q in used:
            measured = _measured(q["own"], q["img"], today) if q.get("own") else _measured_rooms(q["fit"]["transform"], q["traced"], q["img"], today)
            await mdl.async_put_map_placement(q["map_id"], {**q["fit"]["transform"], "reference_measurements": [
                *(q["t"].get("reference_measurements") or []), *measured]}, place[key(q)]["note"])
        for q in used:
            for k, n in ((await PC.write_moves(hass, q["moves"], [*PC.KINDS, *PC.MORE_KINDS])) if q["moves"] else {}).items():
                moved[k] = moved.get(k, 0) + int(n or 0)
        for q in used:
            await mdl.async_rederive_map_fracs(q["map_id"], q["map"])
        await mdl.async_put_map_placement(scan_id, {**place["scan"]["before"], **p["placing"]["scans"][scan_id]["placement"], "origin_anchored": True},
                                          place["scan"]["note"])
        await mdl.async_rederive_map_fracs(scan_id, sm)
        if cal is not None:
            for mid in (*ids, scan_id):
                await cal.async_remap_from_metres(mid)
            await cal.store.async_save(cal.data)
        await ms.store.async_save(ms.data)
        items = []
        for b in before:
            s_ = st.get(b["store"])
            items.append({**b, "after": _fp(_get(getattr(s_, "data", None), b["path"]) if s_ is not None else _GONE)})
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        led = mdl.data.setdefault(LEDGER, {})
        for mid in ids:
            _drop_pointers(led, mid)                 # a correction of a plan written over: what pointed at it is gone
        led[first] = {"floor_scan": scan_id, "room": p["room"], "outline": "drawn", "at": at, "backup_id": backup_id, "items": items,
                      **_said_with(p, None, accepted),
                      "floor": {"mode": p["floor"]["mode"], "plans": ids},
                      "placements": {k: {**v, "after": _fp(mdl.map_transform(scan_id if k == "scan" else k[5:])),
                                         **({"why": p["placing"]["scans"][scan_id]["why"]} if k == "scan" else {})} for k, v in place.items()}}
        for mid in ids[1:]:
            led[mid] = {"with": first, "room": p["room"], "at": at}
        await mdl.store.async_save(mdl.data)
    except Exception:
        _LOGGER.exception("PadSpan: a whole floor's correction from a room scan failed; putting everything back")
        await _put_back(hass, before, force=True)
        for q in used:
            await mdl.async_put_map_placement(q["map_id"], place[key(q)]["before"], place[key(q)]["note"], exact=True)
        await mdl.async_put_map_placement(scan_id, place["scan"]["before"], place["scan"]["note"], exact=True)
        raise Refused("failed", "correction_failed") from None
    _invalidate(hass)
    _report(hass, lambda: report_words(p, None, accepted))
    return {"ok": True, "moved": moved, "backup_id": backup_id, "plan_m": p["fit"]["plan_m"], "map_id": first, "room": p["room"],
            "plans": [{"map_id": q["map_id"], "plan": str(q["map"].get("name") or ""), "plan_m": q["fit"]["plan_m"]} for q in used]}


async def apply(hass: HomeAssistant, scan_id: str, map_id: str, room: str | None, outline: str | None, across: Any = None, down: Any = None,
                turn: bool | None = None, hand: Any = None, accept_warning: bool = False, leave_out: Any = None,
                leave_plans: Any = None, turns: dict | None = None, lay: int | None = None) -> dict[str, Any]:
    """Correct the plan from the scan, after a backup: {ok, moved: {kind: n}, backup_id, plan_m}. Refused while a room
    that could lie either way round has no `turn` said (which_way), and while a warning (a poor match, a stretch) is not
    accepted (`accept_warning`). `hand`: as the owner lined it up (_prepare_hand) instead of the fit; the same backup,
    carry-along, ledger and Undo. Where several rooms say it (_joint, `leave_out` the rooms unticked): one correction,
    one ledger keeping the rooms it was learnt from. Each scan goes where _where_scans_go says (the section "Where a scan
    lies": carried with the plan, laid, or left), refused while a tie in how the scan is laid has no `lay` said
    (which_lay); the ledger keeps why for each. A whole floor's scan: every plan ticked at once (_apply_floor),
    `leave_plans` the plans left as they are. A plan that already has the size the scan says: the scan alone placed, where
    it isn't yet (_apply_place, _placed_alone), else refused (already_size)."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    await _load_more(hass)
    p = await _prepare(hass, scan_id, map_id, room, outline, across, down, turn, hand, leave_out, leave_plans, turns, lay)
    if hand is not None:
        if p.get("fit") is None:
            raise Refused("hand_empty", "lineup_empty")
        if p["mode"] == "place":
            return await _apply_place(hass, scan_id, p)
        room = p["room"]
    elif p["map_id"] != map_id or p["room"] != room:
        raise Refused("no_room", "pick_room")
    if p.get("which_way"):
        raise Refused("which_way", "which_way")
    if p.get("which_lay"):
        raise Refused("which_way", "which_lay")
    if p.get("warning") and not accept_warning:
        raise Refused(p["warning"]["code"], p["warning"]["why"], p["warning"]["args"], needs="accept_warning")
    chosen = p["chosen"]
    if p["already"]:                                 # no plan to correct: the scan may still be placed (_placed_alone)
        return await _apply_place(hass, scan_id, p, hand, accept_warning)
    if chosen is None or (outline and outline != chosen):
        raise Refused("pick_outline", "pick_outline")
    if p.get("floor"):
        return await _apply_floor(hass, scan_id, p, accept_warning)
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    m, sm, t, fit, plan = p["map"], p["scan"], p["t"], p["fit"], p["plan"]
    places = p["placing"]["scans"]                   # where each scan goes, and why (_where_scans_go)
    others = [o for o in places if o != scan_id]
    backup_id = await _auto_backup(hass, "Before correcting '" + (str(m.get("name") or "") or "a plan") + "' from a room scan",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "backup_failed")
    points = [str(p.get("id")) for p in ((getattr(cal, "data", None) or {}).get("points") or [])
              if isinstance(p, dict) and p.get("id") and p.get("map_id") in (map_id, scan_id, *others)]
    paths = _paths(plan, map_id, scan_id, points) + [("maps", ["maps", {"id": o}]) for o in others]
    before = []
    for name, path in paths:
        s = st.get(name)
        v = _get(getattr(s, "data", None), path) if s is not None else _GONE
        before.append({"store": name, "path": path, "before": [] if v is _GONE else [copy.deepcopy(v)]})
    moved_notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    place = {"plan": {"before": copy.deepcopy(t), "note": copy.deepcopy(moved_notes.get(map_id))},
             "scan": {"before": copy.deepcopy(mdl.map_transform(scan_id)), "note": copy.deepcopy(moved_notes.get(scan_id))},
             **{"scan:" + o: {"before": copy.deepcopy(mdl.map_transform(o)), "note": copy.deepcopy(moved_notes.get(o))} for o in others}}
    new_t = {**fit["transform"], "reference_measurements": [*(t.get("reference_measurements") or []),
                                                             *_measured(fit, p["img"], time.strftime("%Y-%m-%d", time.gmtime()))]}
    new_s = {**place["scan"]["before"], **places[scan_id]["placement"], "origin_anchored": True}
    try:
        # The plan's scale first, then everything on it to its spot on the picture, the room's outline if chosen, the
        # pictures' own copies of where things are, and the scan on the room.
        await mdl.async_put_map_placement(map_id, new_t, place["plan"]["note"])
        moved = await PC.write_moves(hass, plan, [*PC.KINDS, *PC.MORE_KINDS]) if plan else {}
        if chosen in ("rectangle", "scanned"):
            rb = copy.deepcopy(m.get("room_bounds") or {})
            rb[room] = {"type": "poly", "points": [[round(min(1.0, max(0.0, v)), 4) for v in _frac(new_t, p)] for p in fit["shapes_m"][chosen]]}
            await ms.async_update_map(map_id, room_bounds=rb)
        await mdl.async_rederive_map_fracs(map_id, m)
        await mdl.async_put_map_placement(scan_id, new_s, place["scan"]["note"])
        await mdl.async_rederive_map_fracs(scan_id, sm)
        for o in others:                             # each other scan whose rooms are used, carried with the plan
            await mdl.async_put_map_placement(o, {**place["scan:" + o]["before"], **places[o]["placement"], "origin_anchored": True}, place["scan:" + o]["note"])
            await mdl.async_rederive_map_fracs(o, ms.get_map(o))
        if cal is not None:
            for mid in (map_id, scan_id, *others):
                await cal.async_remap_from_metres(mid)
            await cal.store.async_save(cal.data)
        await ms.store.async_save(ms.data)
        items = []
        for b in before:
            s = st.get(b["store"])
            items.append({**b, "after": _fp(_get(getattr(s, "data", None), b["path"]) if s is not None else _GONE)})
        led = mdl.data.setdefault(LEDGER, {})
        _drop_pointers(led, map_id)
        led[map_id] = {"scan_id": scan_id, "room": room, "outline": chosen, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                       "backup_id": backup_id, "items": items, **_said_with(p, hand, accept_warning),
                       **({"rooms": [{k: r[k] for k in ("scan_id", "room", "j", "orient", "used")} for r in p["joint"]["rooms_used"]]} if p.get("joint") else {}),
                       "placements": {k: {**v, "after": _fp(mdl.map_transform(i)), **({"why": places[i]["why"]} if i in places else {})} for k, v, i in
                                      (("plan", place["plan"], map_id), ("scan", place["scan"], scan_id),
                                       *(("scan:" + o, place["scan:" + o], o) for o in others))},
                       **({"left": [u["scan_id"] for u in p["placing"]["left"]]} if p["placing"]["left"] else {})}
        await mdl.store.async_save(mdl.data)
    except Exception:
        _LOGGER.exception("PadSpan: a plan's correction from a room scan failed; putting everything back")
        await _put_back(hass, before, force=True)
        await mdl.async_put_map_placement(map_id, place["plan"]["before"], place["plan"]["note"], exact=True)
        await mdl.async_put_map_placement(scan_id, place["scan"]["before"], place["scan"]["note"], exact=True)
        for o in others:
            await mdl.async_put_map_placement(o, place["scan:" + o]["before"], place["scan:" + o]["note"], exact=True)
        raise Refused("failed", "correction_failed") from None
    _invalidate(hass)
    _report(hass, lambda: report_words(p, hand, accept_warning))
    return {"ok": True, "moved": moved, "backup_id": backup_id, "plan_m": fit["plan_m"], "map_id": map_id, "room": room}


async def undo(hass: HomeAssistant, map_id: str) -> dict[str, Any]:
    """Put back everything the plan's last correction from a scan changed: {ok, put_back, left_as_is}. Refused when the
    plan was moved or measured since (the backup taken before the correction is then the way back)."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    st = _stores(hass)
    mdl = st["model"]
    # One plan of a whole floor's correction: the whole correction (_led_head).
    map_id, led = _led_head((mdl.data.get(LEDGER) or {}) if mdl is not None else {}, map_id)
    if not isinstance(led, dict):
        raise Refused("nothing", "nothing_to_undo")
    pl = led.get("placements") or {}
    plans = {(map_id if k == "plan" else k[5:]): v for k, v in pl.items() if k == "plan" or k.startswith("plan:")}
    if not plans or any(_fp(mdl.map_transform(o)) != (v or {}).get("after") for o, v in plans.items()):
        _report(hass, ["undo_refused"])
        raise Refused("moved_since", "moved_since")
    await _load_more(hass)
    backup_id = await _auto_backup(hass, "Before undoing a plan's correction from a room scan",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "backup_failed")
    done, left = await _put_back(hass, led.get("items") or [])
    for o, v in plans.items():                       # the plan, or every plan of a whole floor's correction
        await mdl.async_put_map_placement(o, v["before"], v["note"], exact=True)
    scan, sid = pl.get("scan") or {}, led.get("scan_id") or led.get("floor_scan")
    if scan.get("before") and _fp(mdl.map_transform(sid)) == scan.get("after"):
        await mdl.async_put_map_placement(sid, scan["before"], scan["note"], exact=True)
    for k, v in pl.items():                          # the other scans a correction from several rooms laid on their rooms
        if k.startswith("scan:") and isinstance(v, dict) and v.get("before") and _fp(mdl.map_transform(k[5:])) == v.get("after"):
            await mdl.async_put_map_placement(k[5:], v["before"], v["note"], exact=True)
    ledger = mdl.data.get(LEDGER) or {}
    ledger.pop(map_id, None)
    for k in [k for k, v in ledger.items() if isinstance(v, dict) and v.get("with") == map_id]:
        ledger.pop(k, None)
    if not ledger:
        mdl.data.pop(LEDGER, None)
    await mdl.store.async_save(mdl.data)
    _invalidate(hass)
    _report(hass, ["undone", *(["undone_within_day"] if _within_day(led.get("at")) else [])])
    return {"ok": True, "put_back": done, "left_as_is": left, "backup_id": backup_id}


def _within_day(at: Any, now: float | None = None) -> bool:
    """A ledger's `at` (UTC, to the second) less than a day before `now`: a correction undone that soon didn't hold."""
    try:
        return (time.time() if now is None else now) - calendar.timegm(time.strptime(str(at), "%Y-%m-%dT%H:%M:%SZ")) < 86400
    except (TypeError, ValueError, OverflowError):
        return False


def _invalidate(hass: HomeAssistant) -> None:
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("scan_correct:invalidate")


# ══ Websocket ══════════════════════════════════════════════════════════════════

_LEAVE_OUT = vol.All([vol.All(str, vol.Length(max=200))], vol.Length(max=ROOMS_MAX))
_LEAVE_PLANS = vol.All([vol.All(str, vol.Length(max=64))], vol.Length(max=40))
_TURNS = vol.All({vol.All(str, vol.Length(max=64)): bool}, vol.Length(max=40))    # a whole floor "each": each plan's own way round
_LAY = vol.All(int, vol.Range(min=0, max=3))      # how the scan lies on its room, of the ways that tie (fit_plan's quarter turns)


@websocket_api.websocket_command({"type": "padspan_ha/scan_correct_preview", vol.Required("scan_id"): str, vol.Optional("map_id"): str,
                                  vol.Optional("room"): str, vol.Optional("outline"): vol.In(OUTLINES),
                                  vol.Optional("across"): vol.All(str, vol.Length(max=40)), vol.Optional("down"): vol.All(str, vol.Length(max=40)),
                                  vol.Optional("turn"): bool, vol.Optional("hand"): dict, vol.Optional("leave_out"): _LEAVE_OUT,
                                  vol.Optional("leave_plans"): _LEAVE_PLANS, vol.Optional("turns"): _TURNS, vol.Optional("lay"): _LAY})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_correct_preview(hass: HomeAssistant, connection, msg) -> None:
    """What correcting a plan from this room scan would do: the room it is of, how far off the plan is, what moves.
    `hand`: as the owner lines it up ({with, pairs | overlay}, read by _hand_in); `leave_out`: the rooms he unticked,
    where several rooms say the plan's size; `leave_plans`: the plans he unticked, a whole floor's scan."""
    await _load_more(hass)
    try:
        res = await preview(hass, msg["scan_id"], msg.get("map_id"), msg.get("room"), msg.get("outline"), msg.get("across"), msg.get("down"),
                            msg.get("turn"), msg.get("hand"), msg.get("leave_out"), msg.get("leave_plans"), msg.get("turns"), msg.get("lay"))
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/scan_correct_apply", vol.Required("scan_id"): str, vol.Required("map_id"): str,
                                  vol.Optional("room"): str, vol.Optional("outline"): vol.In(OUTLINES),
                                  vol.Optional("across"): vol.All(str, vol.Length(max=40)), vol.Optional("down"): vol.All(str, vol.Length(max=40)),
                                  vol.Optional("turn"): bool, vol.Optional("hand"): dict, vol.Optional("accept_warning"): bool,
                                  vol.Optional("leave_out"): _LEAVE_OUT, vol.Optional("leave_plans"): _LEAVE_PLANS, vol.Optional("turns"): _TURNS,
                                  vol.Optional("lay"): _LAY})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_correct_apply(hass: HomeAssistant, connection, msg) -> None:
    """Correct the plan from the room scan, after a backup; everything on it stays on its spot of the picture. `turn`:
    which way round, said (needed where the room could lie either way); `accept_warning`: corrected despite a warning;
    `hand`: as the owner lined it up; the room is then the one traced on that plan, if any; `lay`: how the scan lies, where
    ways tie."""
    try:
        res = await apply(hass, msg["scan_id"], msg["map_id"], msg.get("room"), msg.get("outline"), msg.get("across"), msg.get("down"),
                          msg.get("turn"), msg.get("hand"), bool(msg.get("accept_warning")), msg.get("leave_out"), msg.get("leave_plans"),
                          msg.get("turns"), msg.get("lay"))
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/scan_correct_undo", vol.Required("map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_correct_undo(hass: HomeAssistant, connection, msg) -> None:
    """Put back everything the plan's last correction from a room scan changed."""
    try:
        res = await undo(hass, msg["map_id"])
    except Refused as err:
        res = err.answer()
    connection.send_result(msg["id"], res)


@websocket_api.websocket_command({"type": "padspan_ha/scan_correct_hide_note", vol.Required("map_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_correct_hide_note(hass: HomeAssistant, connection, msg) -> None:
    """Hide a plan's "This plan's size looks wrong" note for good (on the plan's own record, as Later ends its scale nudge)."""
    ms = _stores(hass)["maps"]
    m = ms.get_map(msg["map_id"]) if ms is not None else None
    if not isinstance(m, dict):
        connection.send_result(msg["id"], {"ok": False, "code": "not_found", "message": say("plan_gone"), "why": "plan_gone", "args": {}})
        return
    if not m.get("size_note_hidden"):
        m["size_note_hidden"] = True
        await ms.store.async_save(ms.data)
    connection.send_result(msg["id"], {"ok": True})


WS_COMMANDS = (ws_scan_correct_preview, ws_scan_correct_apply, ws_scan_correct_undo, ws_scan_correct_hide_note)
