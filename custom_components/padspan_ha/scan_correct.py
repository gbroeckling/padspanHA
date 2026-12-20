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
  the scan's own plan    placed on the room (its placement's origin and turn).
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
"""
from __future__ import annotations

import copy
import hashlib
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
SQUARE = 0.03              # a picture within this of square pixels, or of the plan's own proportions, is taken as such
STEP_MAX_M = 1.0           # a scan off its rectangle by at most this, ...
STEP_SHARE = 0.5           # ...along at most this share of one side, is "a rectangle but for a step"
FACTOR = (0.25, 4.0)       # a correction outside this is not the same room
MATCH = 0.85               # a fitted scan and its traced room sharing less of their area than this: the scan can't say the scale
STRETCH = 0.15             # a correction leaving a metre this much more of the picture one way than the other, and more so
                           # than now (by more than SQUARE): it bends the plan to another room's shape
TIE = 0.03                 # two ways round this close in overlap: the scan fits both
SPAN = 0.6                 # a one-room scan's outline spans at least this share of its walls each way
LEDGER = "scan_corrections"
NO_ROOM = ("No plan of this floor has a room traced that this scan could be. Trace the room on the floor's plan "
           "(Mapping, Edit, Rooms), then check again.")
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


def _lopsided(r: float) -> float:
    """How much more of the picture a metre takes one way than the other (0: square pixels), from their ratio."""
    return max(r, 1 / r) - 1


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
    """How much two outlines (metres) cover each other: the area in both over the area in either, on a 10 cm grid."""
    a, b = RP._fill([[list(p[:2]) for p in A]]), RP._fill([[list(p[:2]) for p in B]])  # noqa: SLF001
    either = a | b
    return len(a & b) / len(either) if either else 0.0


def _turned(p: tuple[float, float], a: float) -> tuple[float, float]:
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def fit_plan(drawn: list, t: dict, img: tuple[int, int], scan: list, size: tuple[float, float] | None = None,
             turn: bool = False) -> dict[str, Any] | None:
    """Pure. A scanned room (`scan`, its outline in its own metres) laid on a room traced on a plan (`drawn`, fractions
    of its picture, `img` px wide and high) whose placement is `t`: the plan's corrected placement and where the scan
    goes. `size`: the room's true size (along the drawn room's across and down), typed by the owner; else the scan's.
    `turn`: the scan laid the other way round, where both ways were possible (both_ways). None when the outlines can't
    be read as rooms, or the plan would change by more than FACTOR: not the same room.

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
    picture one way, beyond STRETCH): the scan can't correct this room; fits_both_ways; shapes_m: {drawn, scanned,
    rectangle} in house metres}."""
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

    def scales(tw: float, th: float) -> tuple[float, float, str, str | None, float]:
        """The drawn room measuring tw x th: (ax, ay, how, why_one, the ratio a metre across to down would be, before
        it is taken as square or as kept)."""
        if shaped:
            f = math.sqrt(RP._poly_area(S) / RP._poly_area(DU))  # noqa: SLF001
            return f, f, "one", "shaped", r0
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
        if how == "measured":
            g = math.sqrt(ax * ay)
            if abs(raw - 1) <= SQUARE:
                how, ax, ay = "square", g * math.sqrt(r0), g / math.sqrt(r0)
            elif abs(raw / r0 - 1) <= SQUARE:
                how, ax, ay = "kept", g, g
        return ax, ay, how, why_one, raw

    within = lambda w: FACTOR[0] <= w[2] <= FACTOR[1] and FACTOR[0] <= w[3] <= FACTOR[1]  # noqa: E731
    bends = lambda w: _lopsided(r0 * w[3] / w[2]) > STRETCH and _lopsided(r0 * w[3] / w[2]) - _lopsided(r0) > SQUARE  # noqa: E731
    if size:
        if not (float(size[0]) > 0 and float(size[1]) > 0):
            return None
        ways = [(float(size[0]), float(size[1]), *scales(float(size[0]), float(size[1])), 0)]
    else:
        # The scan's sides along the drawn room's: as they are (0), or turned a quarter (1).
        ways = [(a, b, *scales(a, b), i) for i, (a, b) in enumerate(((rs["w"], rs["h"]), (rs["h"], rs["w"])))]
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
    tw, th, ax, ay, how, why_one = pick[:6]
    # The scan's own rectangle in the drawn room's terms (with a typed size: the way round closer to it).
    sw, sh = (tw, th) if not size else min(((rs["w"], rs["h"]), (rs["h"], rs["w"])), key=lambda q: abs(q[0] - tw) + abs(q[1] - th))
    # The new placement: the scales, and the origin that keeps the drawn room's middle where it is in the house.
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
    best = tries[0]
    a = math.atan2(math.sin(best[2]), math.cos(best[2]))
    o = _turned((rs["cx"], rs["cy"]), a)
    rw, rh = (tw, th) if abs(rd["w"] - tw) + abs(rd["h"] - th) <= abs(rd["w"] - th) + abs(rd["h"] - tw) else (th, tw)
    rect = [[centre[0] + q[0], centre[1] + q[1]] for q in (_turned((dx * rw / 2, dy * rh / 2), rd["angle"])
                                                            for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)))]
    # How well the scan says this room: the area they share, the scan's rectangle standing for it where it has a step
    # the drawing may not (its sides are what the scale was read from). A shaped room traced roughly, or another room,
    # shares less; another room of other proportions is matched only by bending the plan to it.
    match = max(best[0], overlap(rect, D)) if kind["kind"] == "stepped" else best[0]
    doubt = "match" if match < MATCH else "stretch" if bends(pick) else None
    return {"transform": new_t, "factor": [round(ax, 4), round(ay, 4)], "how": how, "why_one": why_one,
            "plan_m": {"now": [round(Sx, 3), round(Sy, 3)], "new": [new_t["scale_x_m"], new_t["scale_y_m"]]},
            "room_m": {"scan": [round(tw, 3), round(th, 3)], "plan": [round(w0, 3), round(h0, 3)]},
            "scan_rect": [round(sw, 3), round(sh, 3)], "outline": kind,
            "scan_placement": {"origin_x_m": round(centre[0] - o[0], 4), "origin_y_m": round(centre[1] - o[1], 4), "rotation_rad": round(a, 6)},
            "match": round(match, 3), "both_ways": both, "turned": pick is not fits[0], "doubt": doubt,
            "lopsided": round(_lopsided(r0 * ay / ax), 3), "fits_both_ways": len(tries) > 1 and tries[1][0] >= best[0] - TIE,
            "shapes_m": {"drawn": [[round(x, 3), round(y, 3)] for x, y in D], "scanned": [[round(x, 3), round(y, 3)] for x, y in best[3]],
                         "rectangle": [[round(x, 3), round(y, 3)] for x, y in rect]}}


def _frac(t: dict, p: tuple[float, float]) -> tuple[float, float]:
    """Where a spot in the house is on a plan's picture: the placement's inverse (ModelStore.metres_to_map_frac's)."""
    from types import SimpleNamespace  # noqa: PLC0415

    from .model_store import ModelStore  # noqa: PLC0415
    f = ModelStore.metres_to_map_frac(SimpleNamespace(data={"map_transforms": {"t": t}}), float(p[0]), float(p[1]), "t")
    return (float(f[0]), float(f[1])) if f else (0.0, 0.0)


# ══ The house ══════════════════════════════════════════════════════════════════

class Refused(Exception):
    """Why nothing was done: a code and a sentence for the owner (`extra`: more for the card, such as the rooms the
    scan could be, so another can be picked)."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra

    def answer(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "message": str(self), **self.extra}


def _stores(hass: HomeAssistant) -> dict[str, Any]:
    dom = hass.data.get(DOMAIN, {})
    return {"model": dom.get(DATA_MODEL), "maps": dom.get(DATA_MAPS), "cal": dom.get(DATA_CALIBRATION), "fabric": dom.get(DATA_FABRIC),
            "zones": dom.get(DATA_SUBZONES), "house3d": dom.get(DATA_HOUSE3D)}


def _words(s: str) -> set[str]:
    return {w for w in re.sub(r"([a-z])([A-Z])", r"\1 \2", str(s or "")).lower().replace("_", " ").split() if len(w) >= 3 and w.isalpha()}


def _compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def _scan_outline(ms: Any, mdl: Any, scan_id: str) -> tuple[dict, list]:
    """The scan's plan and its room's outline in its own metres (the largest room it holds), or Refused."""
    sm = ms.get_map(scan_id) if ms is not None else None
    if not isinstance(sm, dict) or sm.get("kind") != "scan":
        raise Refused("not_scan", "This plan is not a room scan.")
    t = mdl.map_transform(scan_id) if mdl is not None else None
    if not fabric_truth.placement_is_readable(t or {}):
        raise Refused("not_scan", "This room scan has no size.")
    Sx, Sy = float(t["scale_x_m"]), float(t["scale_y_m"])
    rooms = [[[float(p[0]) * Sx, float(p[1]) * Sy] for p in r.get("points") or [] if isinstance(p, list) and len(p) >= 2]
             for r in ((sm.get("scan") or {}).get("rooms") or []) if isinstance(r, dict)]
    rooms = [r for r in rooms if len(r) >= 3]
    if not rooms:
        raise Refused("no_room", "This scan has no room outline. Import the scan again with this version of PadSpan.")
    room = max(rooms, key=RP._poly_area)  # noqa: SLF001
    # A scan of one room: its outline spans its walls. One that covers little of them is something else (the owner's first
    # scan, 2026-12-18: an earlier version read OpenPlan3D's DXF and took the bed, 1.7 x 2.3 m, for the room).
    ends = [[float(p[0]) * Sx, float(p[1]) * Sy] for p in (sm.get("scan") or {}).get("corners") or [] if isinstance(p, list) and len(p) >= 2]
    if len(rooms) == 1 and len(ends) >= 3:
        box = lambda P: sorted([max(q[0] for q in P) - min(q[0] for q in P), max(q[1] for q in P) - min(q[1] for q in P)])  # noqa: E731
        (r0, r1), (w0, w1) = box(room), box(ends)
        if r0 < SPAN * w0 or r1 < SPAN * w1:
            raise Refused("not_the_room", "This scan's room outline covers only part of its walls, so it isn't the room (an earlier "
                          "version could take a piece of furniture for it). Import the scan again, then correct the plan from it.")
    return sm, room


def candidates(hass: HomeAssistant, scan_id: str) -> list[dict[str, Any]]:
    """The rooms traced on the plans of the scan's floor that the scan could be, the likeliest first: by name (the
    scan's own, and its rooms'), by where the scan stands if it was placed, by shape. [{map_id, plan, room, score,
    suggested}]: `suggested` on the first when its name or place says so."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    sm, S = _scan_outline(ms, mdl, scan_id)
    floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
    names = [str(sm.get("name") or "")] + [str(r.get("name") or "") for r in (sm.get("scan") or {}).get("rooms") or [] if isinstance(r, dict)]
    rs = rect_of(S)
    ar_s = max(rs["w"], rs["h"]) / min(rs["w"], rs["h"]) if rs else None
    st_t = mdl.map_transform(scan_id) or {}
    placed = bool(st_t.get("rotation_rad") or st_t.get("origin_x_m") or st_t.get("origin_y_m"))
    mid = None
    if placed:
        cx = sum(p[0] for p in S) / len(S) / float(st_t["scale_x_m"])
        cy = sum(p[1] for p in S) / len(S) / float(st_t["scale_y_m"])
        mid = fabric_truth.placement_metres(st_t, cx, cy)
    geo = mdl.room_geometry_m() or {}
    out = []
    for m in ms.data.get("maps") or []:
        if not isinstance(m, dict) or m.get("kind") == "scan" or str(m.get("floor_id") or DEFAULT_FLOOR_ID) != floor:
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
                        "score": round(3 * name + 2 * where + shape, 3), "said": name >= 1 or where > 0})
    out.sort(key=lambda c: -c["score"])
    for i, c in enumerate(out):
        c["suggested"] = i == 0 and c.pop("said")
        c.pop("said", None)
    return out[:80]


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
            raise Refused("size", "Type each length of the room, such as 4.04 m or 13' 3\".")
        out.append(float(v))
    return out[0], out[1]


def _plan_room(ms: Any, mdl: Any, map_id: str, room: str, floor: str) -> tuple[dict, dict, list]:
    m = ms.get_map(map_id)
    if not isinstance(m, dict) or m.get("kind") == "scan" or str(m.get("floor_id") or DEFAULT_FLOOR_ID) != floor:
        raise Refused("no_plan", "Pick a room on a plan of the scan's floor.")
    t = mdl.map_transform(map_id)
    if not fabric_truth.placement_is_readable(t or {}):
        raise Refused("no_scale", "That plan has no scale yet. Measure it first, then correct it from the scan.")
    b = (m.get("room_bounds") or {}).get(room)
    pts = b.get("points") if isinstance(b, dict) and b.get("type", "poly") == "poly" else None
    if not isinstance(pts, list) or len(pts) < 3:
        raise Refused("no_room", "That room is not traced on the plan.")
    return m, t, pts


def _doubt(fit: dict, name: str, **where: Any) -> Refused:
    """Why this scan can't correct the plan from this room, said plainly (fit_plan's doubt)."""
    if fit["doubt"] == "stretch":
        return Refused("not_this_room", f"Fitted to {name}, this scan would stretch the plan: a metre would take "
                       f"{round(fit['lopsided'] * 100)}% more of its picture one way than the other. So it is probably another room: "
                       "pick the room the scan is of. If it is this room, the plan's picture itself is stretched: measure it "
                       "across and down (Mapping, Edit, Measure).", **where)
    return Refused("poor_match", f"This scan and {name} as traced share only {round(fit['match'] * 100)}% of their area once "
                   f"fitted ({round(MATCH * 100)}% is needed), so the scan can't say the plan's size. It may be another room, or "
                   "the room is traced roughly; a room that isn't a rectangle, such as an L, has to be traced closely. Pick the "
                   "room the scan is of, or trace it again (Mapping, Edit, Rooms), then check again.", **where)


def _prepare(hass: HomeAssistant, scan_id: str, map_id: str | None, room: str | None, outline: str | None,
             across: Any, down: Any, turn: bool = False) -> dict[str, Any]:
    """The one reading preview and apply share: the room (the one asked for, else the suggested one), the fit, the
    outline chosen and everything that would move. {rooms, map_id: None} when no room is asked for or suggested.
    Refused, with the rooms the scan could be, when it can't correct the plan from that room."""
    st = _stores(hass)
    mdl, ms = st["model"], st["maps"]
    if mdl is None or ms is None:
        raise Refused("not_loaded", "PadSpan hasn't finished loading. Try again in a moment.")
    sm, S = _scan_outline(ms, mdl, scan_id)
    floor = str(sm.get("floor_id") or DEFAULT_FLOOR_ID)
    rooms = candidates(hass, scan_id)
    if not map_id or not room:
        pick = rooms[0] if rooms and rooms[0].get("suggested") else None
        if pick is None:
            return {"rooms": rooms, "map_id": None, "room": None}
        map_id, room = pick["map_id"], pick["room"]
    m, t, pts = _plan_room(ms, mdl, map_id, room, floor)
    img = ((m.get("image") or {}).get("width"), (m.get("image") or {}).get("height"))
    fit = fit_plan(pts, t, img, S, turn=turn)
    size = _size(hass, across, down, fit) if fit else None
    if size:
        fit = fit_plan(pts, t, img, S, size)
    where = {"rooms": rooms, "map_id": map_id, "room": room, "plan": str(m.get("name") or "")}
    if fit is None:
        raise Refused("no_fit", "The scan and this room are too different to be the same room. Pick the room the scan is of.", **where)
    if fit["doubt"]:
        raise _doubt(fit, room, **where)
    kind = fit["outline"]["kind"]
    options = ["drawn"] + (["rectangle"] if kind in ("rectangle", "stepped") else []) + (["scanned"] if kind in ("stepped", "shaped") else [])
    chosen = outline if outline in options else ("rectangle" if kind == "rectangle" else "drawn" if kind == "shaped" else None)
    plan = _moves(hass, map_id, t, fit, room, chosen)
    already = max(abs(fit["factor"][0] - 1), abs(fit["factor"][1] - 1)) < ALREADY and (plan or {}).get("shift_m", 0.0) < 0.01
    return {"rooms": rooms, "map_id": map_id, "room": room, "floor_id": floor, "map": m, "scan": sm, "t": t, "img": img, "fit": fit,
            "pts": pts, "options": options, "chosen": chosen, "plan": plan, "already": already}


def preview(hass: HomeAssistant, scan_id: str, map_id: str | None = None, room: str | None = None, outline: str | None = None,
            across: Any = None, down: Any = None, turn: bool = False) -> dict[str, Any]:
    """What a correction from this scan would do; nothing is written. {ok, rooms (candidates), map_id, room, fit,
    outline: {kind, options, chosen}, changes: {kind: n}, shift_m, overlay: fractions of the plan's picture, undo}."""
    st = _stores(hass)
    p = _prepare(hass, scan_id, map_id, room, outline, across, down, turn)
    undo_info = _undo_info(st["model"], st["maps"], scan_id)
    if p["map_id"] is None:
        return {"ok": True, "rooms": p["rooms"], "map_id": None, "room": None, "undo": undo_info,
                **({} if p["rooms"] else {"message": NO_ROOM})}
    fit, plan = p["fit"], p["plan"]
    # Drawn as the plan stands now: the traced room on its picture, and the scan's true room where the plan's present
    # scale puts it (the two share their middle, which the correction keeps where it is).
    to_frac = lambda P: [[round(v, 4) for v in _frac(p["t"], q)] for q in P]  # noqa: E731
    shapes = {k: [[round(float(v), 4) for v in q[:2]] for q in p["pts"]] if k == "drawn" else to_frac(v) for k, v in fit["shapes_m"].items()}
    xs = [q[0] for P in shapes.values() for q in P]
    ys = [q[1] for P in shapes.values() for q in P]
    pad = 0.25 * max(max(xs) - min(xs), max(ys) - min(ys))
    crop = [max(0.0, min(xs) - pad), max(0.0, min(ys) - pad), min(1.0, max(xs) + pad), min(1.0, max(ys) + pad)]
    changes = {k: len(plan.get(k) or {}) for k in (*PC.KINDS, *PC.MORE_KINDS)} if plan else {}
    return {"ok": True, "rooms": p["rooms"], "map_id": p["map_id"], "plan": str(p["map"].get("name") or ""), "room": p["room"],
            "floor_id": p["floor_id"], "fit": {k: v for k, v in fit.items() if k not in ("transform", "shapes_m")},
            "outline": {**fit["outline"], "options": p["options"], "chosen": p["chosen"]},
            "changes": changes, "shift_m": (plan or {}).get("shift_m", 0.0), "already": p["already"],
            "kept": {"robovac_points": _robovac_points(st["cal"], p["floor_id"], p["t"])},
            "overlay": {"crop": [round(v, 4) for v in crop], **shapes}, "undo": undo_info}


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


def _moves(hass: HomeAssistant, map_id: str, t: dict, fit: dict, room: str, outline: str | None) -> dict[str, Any] | None:
    """Everything on the plan and where it goes (plan_carry.moves_between, at the millimetre), the room taking the
    scan's outline when the owner chose one."""
    plan = PC.moves_between(hass, map_id, t, fit["transform"], loose=True, more=True, min_shift_m=0.0005)
    if outline in ("rectangle", "scanned"):
        mdl = _stores(hass)["model"]
        g = (mdl.room_geometry_m() or {}).get(room)
        if isinstance(g, dict) and str(g.get("floor_id") or DEFAULT_FLOOR_ID) == str((_stores(hass)["maps"].get_map(map_id) or {}).get("floor_id") or DEFAULT_FLOOR_ID):
            if plan is None:
                m = _stores(hass)["maps"].get_map(map_id)
                plan = {"map_id": map_id, "name": str(m.get("name") or ""), "floor_id": str(m.get("floor_id") or DEFAULT_FLOOR_ID), "at": None,
                        **{k: {} for k in (*PC.KINDS, *PC.MORE_KINDS)}, "points_hand": 0, "shift_m": 0.0}
            new = fit["shapes_m"][outline]
            was = [[float(q[0]), float(q[1])] for q in g.get("points_m") or []]
            # How far the outline changes: the furthest corner of either from the other's edges (whatever their order).
            d = max([PC._edge_dist(x, y, was) for x, y in new] + [PC._edge_dist(x, y, new) for x, y in was]) if len(was) >= 3 else math.inf  # noqa: SLF001
            if d >= 0.0005:
                plan["rooms"][room] = new
                plan["shift_m"] = round(max(plan.get("shift_m", 0.0), d), 2)
            else:                                    # the room already has that outline: it stays as it is
                plan["rooms"].pop(room, None)
                if not any(plan.get(k) for k in (*PC.KINDS, *PC.MORE_KINDS)):
                    return None
    return plan


def _undo_info(mdl: Any, ms: Any, scan_id: str) -> dict[str, Any] | None:
    """The correction this scan made that can still be undone: {map_id, plan, room, at}."""
    for map_id, led in ((mdl.data.get(LEDGER) or {}) if mdl is not None else {}).items():
        if isinstance(led, dict) and led.get("scan_id") == scan_id:
            return {"map_id": map_id, "plan": str((ms.get_map(map_id) or {}).get("name") or ""), "room": led.get("room"), "at": led.get("at")}
    return None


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


async def apply(hass: HomeAssistant, scan_id: str, map_id: str, room: str, outline: str | None, across: Any = None, down: Any = None,
                turn: bool = False) -> dict[str, Any]:
    """Correct the plan from the scan, after a backup: {ok, moved: {kind: n}, backup_id, plan_m}."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    await _load_more(hass)
    p = _prepare(hass, scan_id, map_id, room, outline, across, down, turn)
    if p["map_id"] != map_id or p["room"] != room:
        raise Refused("no_room", "Pick the room the scan is of.")
    chosen = p["chosen"]
    if p["already"]:
        raise Refused("already", "This plan already has the size this scan says, so there is nothing to correct.")
    if chosen is None or (outline and outline != chosen):
        raise Refused("pick_outline", "Choose the room's outline first: the rectangle, as scanned, or as drawn.")
    st = _stores(hass)
    mdl, ms, cal = st["model"], st["maps"], st["cal"]
    m, sm, t, fit, plan = p["map"], p["scan"], p["t"], p["fit"], p["plan"]
    backup_id = await _auto_backup(hass, "Before correcting '" + (str(m.get("name") or "") or "a plan") + "' from a room scan",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    points = [str(p.get("id")) for p in ((getattr(cal, "data", None) or {}).get("points") or [])
              if isinstance(p, dict) and p.get("id") and p.get("map_id") in (map_id, scan_id)]
    paths = _paths(plan, map_id, scan_id, points)
    before = []
    for name, path in paths:
        s = st.get(name)
        v = _get(getattr(s, "data", None), path) if s is not None else _GONE
        before.append({"store": name, "path": path, "before": [] if v is _GONE else [copy.deepcopy(v)]})
    moved_notes = mdl.data.get("plans_moved_from") if isinstance(mdl.data.get("plans_moved_from"), dict) else {}
    place = {"plan": {"before": copy.deepcopy(t), "note": copy.deepcopy(moved_notes.get(map_id))},
             "scan": {"before": copy.deepcopy(mdl.map_transform(scan_id)), "note": copy.deepcopy(moved_notes.get(scan_id))}}
    new_t = {**fit["transform"], "reference_measurements": [*(t.get("reference_measurements") or []),
                                                             *_measured(fit, p["img"], time.strftime("%Y-%m-%d", time.gmtime()))]}
    sp = fit["scan_placement"]
    new_s = {**place["scan"]["before"], **sp, "origin_anchored": True}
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
        if cal is not None:
            for mid in (map_id, scan_id):
                await cal.async_remap_from_metres(mid)
            await cal.store.async_save(cal.data)
        await ms.store.async_save(ms.data)
        items = []
        for b in before:
            s = st.get(b["store"])
            items.append({**b, "after": _fp(_get(getattr(s, "data", None), b["path"]) if s is not None else _GONE)})
        led = mdl.data.setdefault(LEDGER, {})
        led[map_id] = {"scan_id": scan_id, "room": room, "outline": chosen, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                       "backup_id": backup_id, "items": items,
                       "placements": {k: {**v, "after": _fp(mdl.map_transform(i))} for k, v, i in
                                      (("plan", place["plan"], map_id), ("scan", place["scan"], scan_id))}}
        await mdl.store.async_save(mdl.data)
    except Exception:
        _LOGGER.exception("PadSpan: a plan's correction from a room scan failed; putting everything back")
        await _put_back(hass, before, force=True)
        await mdl.async_put_map_placement(map_id, place["plan"]["before"], place["plan"]["note"], exact=True)
        await mdl.async_put_map_placement(scan_id, place["scan"]["before"], place["scan"]["note"], exact=True)
        raise Refused("failed", "The correction couldn't be finished, so everything was put back as it was.") from None
    _invalidate(hass)
    return {"ok": True, "moved": moved, "backup_id": backup_id, "plan_m": fit["plan_m"], "map_id": map_id, "room": room}


async def undo(hass: HomeAssistant, map_id: str) -> dict[str, Any]:
    """Put back everything the plan's last correction from a scan changed: {ok, put_back, left_as_is}. Refused when the
    plan was moved or measured since (the backup taken before the correction is then the way back)."""
    from .ws_backup import _auto_backup  # noqa: PLC0415
    st = _stores(hass)
    mdl = st["model"]
    led = ((mdl.data.get(LEDGER) or {}) if mdl is not None else {}).get(map_id)
    if not isinstance(led, dict):
        raise Refused("nothing", "There is no correction from a scan to undo on this plan.")
    pl = led.get("placements") or {}
    if _fp(mdl.map_transform(map_id)) != (pl.get("plan") or {}).get("after"):
        raise Refused("moved_since", "This plan was moved or measured again since it was corrected, so it can't be undone here. "
                      "Restore the backup made before the correction instead (Manage, Data, Backup & Restore).")
    await _load_more(hass)
    backup_id = await _auto_backup(hass, "Before undoing a plan's correction from a room scan",
                                   [MODEL_STORE_KEY, FABRIC_STORE_KEY, MAPS_STORE_KEY, CALIBRATION_STORE_KEY, SUBZONES_STORE_KEY, HOUSE3D_STORE_KEY])
    if not backup_id:
        raise Refused("backup_failed", "The safety backup couldn't be made, so nothing was changed. Check Home Assistant's storage and try again.")
    done, left = await _put_back(hass, led.get("items") or [])
    await mdl.async_put_map_placement(map_id, pl["plan"]["before"], pl["plan"]["note"], exact=True)
    scan = pl.get("scan") or {}
    if scan.get("before") and _fp(mdl.map_transform(led.get("scan_id"))) == scan.get("after"):
        await mdl.async_put_map_placement(led["scan_id"], scan["before"], scan["note"], exact=True)
    ledger = mdl.data.get(LEDGER) or {}
    ledger.pop(map_id, None)
    if not ledger:
        mdl.data.pop(LEDGER, None)
    await mdl.store.async_save(mdl.data)
    _invalidate(hass)
    return {"ok": True, "put_back": done, "left_as_is": left, "backup_id": backup_id}


def _invalidate(hass: HomeAssistant) -> None:
    try:
        from .ws_common import _invalidate_snapshot_cache  # noqa: PLC0415
        _invalidate_snapshot_cache(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("scan_correct:invalidate")


# ══ Websocket ══════════════════════════════════════════════════════════════════

def _answer(connection, msg, fn) -> None:
    try:
        connection.send_result(msg["id"], fn())
    except Refused as err:
        connection.send_result(msg["id"], err.answer())


@websocket_api.websocket_command({"type": "padspan_ha/scan_correct_preview", vol.Required("scan_id"): str, vol.Optional("map_id"): str,
                                  vol.Optional("room"): str, vol.Optional("outline"): vol.In(OUTLINES),
                                  vol.Optional("across"): vol.All(str, vol.Length(max=40)), vol.Optional("down"): vol.All(str, vol.Length(max=40)),
                                  vol.Optional("turn"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_correct_preview(hass: HomeAssistant, connection, msg) -> None:
    """What correcting a plan from this room scan would do: the room it is of, how far off the plan is, what moves."""
    await _load_more(hass)
    _answer(connection, msg, lambda: preview(hass, msg["scan_id"], msg.get("map_id"), msg.get("room"), msg.get("outline"),
                                             msg.get("across"), msg.get("down"), bool(msg.get("turn"))))


@websocket_api.websocket_command({"type": "padspan_ha/scan_correct_apply", vol.Required("scan_id"): str, vol.Required("map_id"): str,
                                  vol.Required("room"): str, vol.Optional("outline"): vol.In(OUTLINES),
                                  vol.Optional("across"): vol.All(str, vol.Length(max=40)), vol.Optional("down"): vol.All(str, vol.Length(max=40)),
                                  vol.Optional("turn"): bool})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_scan_correct_apply(hass: HomeAssistant, connection, msg) -> None:
    """Correct the plan from the room scan, after a backup; everything on it stays on its spot of the picture."""
    try:
        res = await apply(hass, msg["scan_id"], msg["map_id"], msg["room"], msg.get("outline"), msg.get("across"), msg.get("down"),
                          bool(msg.get("turn")))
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
        connection.send_result(msg["id"], {"ok": False, "code": "not_found", "message": "That plan isn't there any more."})
        return
    if not m.get("size_note_hidden"):
        m["size_note_hidden"] = True
        await ms.store.async_save(ms.data)
    connection.send_result(msg["id"], {"ok": True})


WS_COMMANDS = (ws_scan_correct_preview, ws_scan_correct_apply, ws_scan_correct_undo, ws_scan_correct_hide_note)
