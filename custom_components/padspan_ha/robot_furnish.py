# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Furniture from the robot vacuum's map (the owner, 2026-11-30: "bring up the robomap and identify shapes that are
furniture by selecting").

The robot drives round furniture, so its map has the furniture's footprint in it: a block it never reached with
floor all round (a bed, an island), a block it never reached against a wall (a counter run), and small specks it
drove between (a table's and its chairs' legs). This module finds them and offers them to Furnish as guides beside
the 3D file, never in it, the way a phone scan's furniture is (ws_house3d_import.scan_pieces); a person picks one and
it goes into Furnish's draft like any piece, kept only by Save (origin "import", source "robot").

  grid_of        a map picture (vacuum_import.map_masks: the floor it reached, the walls it saw) as CELL_M cells:
                 unknown, floor or wall
  extract        the shapes in one grid, in PadSpan's metres through the link: holes enclosed by reached floor; blocks
                 never reached inside a PadSpan room at least CORE_M in from its walls; leg clusters (specks under
                 LEG_SPAN_M touching no unknown, LEG_MIN or more within LEG_GROUP_M) as a rectangle LEG_PAD_M round
                 them; each a minimum-area rectangle, an L where a rectangle fits it badly (fill under L_FILL).
                 Outdoor rooms and rooms the robot barely reached are left out. The robot's own furniture (Tasshack's
                 camera attribute `furnitures`) comes first and named; its `obstacles` of type Leg count as legs
  rank           each shape's likely kinds, by its room, size and shape, and a confidence word
  record         a new render into the floor's history (RENDERS_KEPT renders, never the pictures: only the shapes
                 found in each, matched across renders into tracks), so a shape is offered only once SEEN_MIN renders
                 or more have it: a chair pushed out for one clean, a bag on the floor, is never offered
  robot_pieces   the tracks seen often enough, as pieces in scan_pieces' shape, for house3d_get, only where Furnish
                 can show them (allowed: PadSpan Pro with Live Aboard on, the Robot Vacuum Import switch on and a robot
                 linked). Nothing is read, and nothing changes, for any other house

Why a history of shapes, not of grids: a few hundred bytes a shape against a few hundred kilobytes a map, and no
picture of the house kept past its next read (the underlay keeps only the latest render, coarse: UNDERLAY_M cells).
A render is read after each clean the link's tick sees end (vacuum_import.VacuumStore.async_tick) and, at most every
READ_EVERY_S, when the 3D view reads its file; a render the same as the last (its cells unchanged) is not a new one.
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
import time
from collections import deque
from typing import Any

UNK, FLOOR, WALL = 0, 1, 2
CELL_M = 0.05             # the grid's cells (the owner's P10 draws a 50 mm cell)
CORE_M = 0.20             # a never-reached block counts this far in from a PadSpan room's walls (the link's fit error)
MIN_HOLE_M2 = 0.12        # an enclosed hole smaller than this is noise
MIN_BLOCK_M2 = 0.25       # so is a never-reached block smaller than this...
MIN_BLOCK_SHORT_M = 0.25  # ...or thinner (a robot wall line drawn inside a PadSpan room's edge)
MAX_LONG_M = 7.5          # longer than a counter run: not furniture
MAX_AREA_M2 = 12.0
# The robot's rugs (its carpet sensor's, or drawn in its app): a big area rug is larger than any furniture (the
# owner's house, 2026-12-13: 14 and 16 m² rugs, and no fitted carpet anywhere), so a rug has caps of its own; one
# smaller than RUG_MIN_M2 is a speck of the sensor.
RUG_MAX_AREA_M2, RUG_MAX_LONG_M, RUG_MIN_M2 = 40.0, 9.0, 0.3
LEG_SPAN_M = 0.30         # a speck under this each way is a leg
LEG_GROUP_M = 0.9         # legs this near each other are one piece's (and its chairs')
LEG_MIN = 3
LEG_PAD_M = 0.08          # a leg cluster's rectangle this much round the legs
L_FILL = 0.6              # a rectangle filled less than this is tried as an L...
L_GOOD = 0.75             # ...and is one when its two arms fill this much of themselves
L_ARM_M = 0.4             # each arm at least this thick
ROOM_REACHED_MIN = 0.3    # a room the robot reached less of than this is left out (a closed door)
ROOM_HOLE_MAX = 0.6       # a hole this much of its room is the room, never entered
EDGE_OUT_M = 0.15         # an edge's outside is read this far out
RENDERS_KEPT = 6          # the renders a floor's history keeps
SEEN_MIN = 2              # renders a shape must be in to be offered (the owner's decision 2)
MATCH_M = 0.5             # a shape in two renders: centres this near...
MATCH_SIZE = 0.35         # ...and long sides within this share of each other
TRACKS_MAX = 80
SAME_PIECE_M = 0.5        # two robots' pieces with centres this near (or inside each other) are one piece of furniture
READ_EVERY_S = 3600       # the 3D view's read asks for a new render at most this often...
RETRY_S = 600             # ...and after a read that failed (an offline robot, no map yet), at most this often
L_CELLS_MAX = 3000        # an L is looked for on at most this many of a shape's cells (an even sample of a bigger one)
UNDERLAY_M = 0.10         # the robot map drawn under Furnish's plan: cells this big

# The clear-cut ones "Place all plain ones" places (the owner's decision 3): these kinds, named or likely.
PLAIN_KINDS = ("bed", "sofa", "table", "base_cabinet", "rug")

_ROOM_WORDS = {
    "kitchen": ("kitchen", "küche", "kuche", "cuisine", "keuken", "cocina", "cucina"),
    "bath": ("bath", "badezimmer", "salle de bain", "badkamer", "ensuite", "shower"),
    "wc": ("powder", "toilet", "wc", "lavatory"),
    "closet": ("closet", "wardrobe", "ankleide", "dressing", "walk-in", "walk in"),
    "bedroom": ("bed", "schlafzimmer", "chambre", "slaapkamer", "suite", "nursery", "kinderzimmer"),
    "living": ("living", "family", "lounge", "den", "great", "wohn", "salon", "séjour", "sejour", "woonkamer", "media", "tv"),
    "dining": ("dining", "ess", "salle à manger", "eetkamer"),
    "office": ("office", "study", "büro", "buro", "bureau", "kantoor", "arbeits"),
    "laundry": ("laundry", "utility", "wasch", "buanderie", "wasruimte"),
}
# Tasshack's furniture types (dreame types.py FurnitureType, as its English names read) and the kind each is.
_ROBOT_TYPES = (("rug", "rug"), ("carpet", "rug"), ("bed", "bed"), ("sofa", "sofa"), ("arm chair", "chair"), ("armchair", "chair"), ("nightst", "nightstand"),
                ("dining table", "table"), ("coffee table", "table"), ("table", "table"), ("toilet", "wc"),
                ("refrigerator", "fridge"), ("washing machine", "washer"), ("tv cabinet", "tv"), ("bookshelf", "shelf"),
                ("shoe cabinet", "dresser"), ("wardrobe", "wardrobe"), ("greenery", "plant"))


# ── affines: [a, b, c, d, e, f]: x' = a x + b y + c, y' = d x + e y + f ─────────────────────────────────────────────
def apply(m: list[float], x: float, y: float) -> tuple[float, float]:
    return m[0] * x + m[1] * y + m[2], m[3] * x + m[4] * y + m[5]


def compose(outer: list[float], inner: list[float]) -> list[float]:
    """outer ∘ inner."""
    a, b, c, d, e, f = outer
    p, q, r, s, t, u = inner
    return [a * p + b * s, a * q + b * t, a * r + b * u + c, d * p + e * s, d * q + e * t, d * r + e * u + f]


def invert(m: list[float]) -> list[float] | None:
    a, b, c, d, e, f = m
    det = a * e - b * d
    if abs(det) < 1e-15:
        return None
    return [e / det, -b / det, (b * f - c * e) / det, -d / det, a / det, (c * d - a * f) / det]


# ── the grid ────────────────────────────────────────────────────────────────────────────────────────────────────────
def grid_of(png: bytes, m_per_px: float) -> dict[str, Any] | None:
    """A robot's map picture as CELL_M cells, {w, h, cells (bytearray, row by row: UNK, FLOOR, WALL), cell_px: a cell's
    side in the picture's pixels}: a cell is wall where a quarter of it is the walls the robot saw, floor where half of
    it is floor it reached, else unknown. None when the picture says too little (vacuum_import.map_masks)."""
    from PIL import Image  # noqa: PLC0415 — Home Assistant ships Pillow
    from .vacuum_import import map_masks  # noqa: PLC0415
    got = map_masks(png, m_per_px)
    if got is None:
        return None
    w, h, foot, walls, _ = got
    k = max(1, int(round(CELL_M / m_per_px)))
    gw, gh = w // k, h // k
    if gw < 4 or gh < 4:
        return None
    box = (0, 0, gw * k, gh * k)
    f = foot.resize((gw, gh), Image.BOX, box=box).tobytes()
    wl = walls.resize((gw, gh), Image.BOX, box=box).tobytes()
    cells = bytearray(gw * gh)
    for n in range(gw * gh):
        cells[n] = WALL if wl[n] >= 64 else FLOOR if f[n] >= 128 else UNK
    return {"w": gw, "h": gh, "cells": cells, "cell_px": k}


def signature(grid: dict[str, Any]) -> str:
    """A render's cells, short: the same picture twice is one render."""
    return hashlib.sha1(bytes(grid["cells"]) + f"{grid['w']}x{grid['h']}".encode()).hexdigest()[:16]


def _label(mask: bytearray, w: int, h: int, eight: bool) -> list[list[int]]:
    """The connected groups of mask's set cells (cell indices), 4- or 8-connected."""
    seen = bytearray(len(mask))
    steps = [(-1, 0), (1, 0), (0, -1), (0, 1)] + ([(-1, -1), (-1, 1), (1, -1), (1, 1)] if eight else [])
    out = []
    for start in range(len(mask)):
        if not mask[start] or seen[start]:
            continue
        seen[start] = 1
        q, comp = deque([start]), []
        while q:
            n = q.popleft()
            comp.append(n)
            i, j = n % w, n // w
            for di, dj in steps:
                ii, jj = i + di, j + dj
                if 0 <= ii < w and 0 <= jj < h:
                    m = jj * w + ii
                    if mask[m] and not seen[m]:
                        seen[m] = 1
                        q.append(m)
        out.append(comp)
    return out


def _outside(cells: bytearray, w: int, h: int) -> bytearray:
    """The unknown cells reached from the picture's edge through unknown cells (4-connected): not enclosed."""
    out = bytearray(len(cells))
    q = deque()
    for i in range(w):
        for j in (0, h - 1):
            n = j * w + i
            if cells[n] == UNK and not out[n]:
                out[n] = 1
                q.append(n)
    for j in range(h):
        for i in (0, w - 1):
            n = j * w + i
            if cells[n] == UNK and not out[n]:
                out[n] = 1
                q.append(n)
    while q:
        n = q.popleft()
        i, j = n % w, n // w
        for ii, jj in ((i - 1, j), (i + 1, j), (i, j - 1), (i, j + 1)):
            if 0 <= ii < w and 0 <= jj < h:
                m = jj * w + ii
                if cells[m] == UNK and not out[m]:
                    out[m] = 1
                    q.append(m)
    return out


def _img(mask, w: int, h: int):
    from PIL import Image  # noqa: PLC0415
    return Image.frombytes("L", (w, h), bytes(mask))


def _grow(mask, w: int, h: int) -> bytes:
    """mask (0/1 a cell) grown by one cell each way, 8-connected."""
    from PIL import ImageFilter  # noqa: PLC0415
    return _img(mask, w, h).filter(ImageFilter.MaxFilter(3)).tobytes()


def _rooms(rooms: list[dict], back: list[float], w: int, h: int):
    """The rooms drawn in the grid's cells through back (world → cell units): an "L" picture, each cell the number of
    the first room it is in (1, 2, …; 0 in none). Pillow draws them, so a big house is quick."""
    from PIL import Image, ImageDraw  # noqa: PLC0415
    im = Image.new("L", (w, h), 0)
    dr = ImageDraw.Draw(im)
    for k in range(min(len(rooms), 254) - 1, -1, -1):
        pts = [apply(back, float(p[0]), float(p[1])) for p in rooms[k]["pts"]]
        dr.polygon([(x - 0.5, y - 0.5) for x, y in pts], fill=k + 1)
    return im


# ── shapes ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo: list = []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    up: list = []
    for p in reversed(pts):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def min_rect(points: list[tuple[float, float]]) -> dict[str, float] | None:
    """The minimum-area rectangle round points (metres): {cx, cy, long, short, axis: the long side's direction in
    degrees, [0, 180)}."""
    hp = _hull(points)
    if len(hp) < 3:
        return None
    best = None
    for i in range(len(hp)):
        ex, ey = hp[(i + 1) % len(hp)][0] - hp[i][0], hp[(i + 1) % len(hp)][1] - hp[i][1]
        th = math.atan2(ey, ex)
        c, s = math.cos(th), math.sin(th)
        us = [x * c + y * s for x, y in hp]
        vs = [-x * s + y * c for x, y in hp]
        a = (max(us) - min(us)) * (max(vs) - min(vs))
        if best is None or a < best[0] - 1e-12:
            best = (a, th, min(us), max(us), min(vs), max(vs))
    _, th, u0, u1, v0, v1 = best
    c, s = math.cos(th), math.sin(th)
    mu, mv = (u0 + u1) / 2, (v0 + v1) / 2
    cx, cy = mu * c - mv * s, mu * s + mv * c
    lu, lv, axis = u1 - u0, v1 - v0, math.degrees(th)
    if lv > lu:
        lu, lv, axis = lv, lu, axis + 90.0
    return {"cx": cx, "cy": cy, "long": lu, "short": lv, "axis": axis % 180.0}


def _l_shape(centres: list[tuple[float, float]], half: float) -> dict[str, Any] | None:
    """An L over cell centres (metres; each cell 2·half across): the turn whose two arms (one split of the shape, along
    either axis, into two rectangles) cover it best, when they fill L_GOOD of themselves and each arm is L_ARM_M thick
    or more; with the outer rectangle, the empty corner and the arms' thicknesses. None when no L fits."""
    n = len(centres)
    if n < 8:
        return None
    area = n * (2 * half) ** 2
    best = None
    for deg in range(0, 90, 2):
        th = math.radians(deg)
        c, s = math.cos(th), math.sin(th)
        st = [(x * c + y * s, -x * s + y * c) for x, y in centres]
        for ax in (0, 1):
            vals = sorted(st, key=lambda p: p[ax])
            other = 1 - ax
            pre_lo, pre_hi, lo, hi = [], [], math.inf, -math.inf
            for p in vals:
                lo, hi = min(lo, p[other]), max(hi, p[other])
                pre_lo.append(lo)
                pre_hi.append(hi)
            suf_lo, suf_hi, lo, hi = [0.0] * n, [0.0] * n, math.inf, -math.inf
            for k in range(n - 1, -1, -1):
                lo, hi = min(lo, vals[k][other]), max(hi, vals[k][other])
                suf_lo[k], suf_hi[k] = lo, hi
            a0, a1 = vals[0][ax] - half, vals[-1][ax] + half
            for k in range(1, n):
                if vals[k][ax] - vals[k - 1][ax] < 1e-9:
                    continue
                cut = (vals[k][ax] + vals[k - 1][ax]) / 2
                ra = ((a0, cut), (pre_lo[k - 1] - half, pre_hi[k - 1] + half))
                rb = ((cut, a1), (suf_lo[k] - half, suf_hi[k] + half))
                tot = sum((r[0][1] - r[0][0]) * (r[1][1] - r[1][0]) for r in (ra, rb))
                if best is None or tot < best[0]:
                    best = (tot, th, ax, ra, rb)
    if best is None or area / best[0] < L_GOOD:
        return None
    _, th, ax, ra, rb = best
    # Both rectangles in (along ax, along other); the outer box and the corner neither covers.
    o0 = (min(ra[0][0], rb[0][0]), max(ra[0][1], rb[0][1]))
    o1 = (min(ra[1][0], rb[1][0]), max(ra[1][1], rb[1][1]))
    eps = 1e-6
    empty = []
    for e0 in o0:
        for e1 in o1:
            p = (e0 - eps if e0 == o0[1] else e0 + eps, e1 - eps if e1 == o1[1] else e1 + eps)
            if not any(r[0][0] <= p[0] <= r[0][1] and r[1][0] <= p[1] <= r[1][1] for r in (ra, rb)):
                empty.append((e0, e1))
    if len(empty) != 1:
        return None
    e0, e1 = empty[0]
    near = ra if e0 == o0[0] else rb                 # the part on the empty corner's end, short of it along other
    gap_other = (o1[1] - near[1][1]) if e1 == o1[1] else (near[1][0] - o1[0])
    gap_ax = near[0][1] - near[0][0]
    len_ax, len_other = o0[1] - o0[0], o1[1] - o1[0]
    thick_ax = len_other - gap_other                 # the arm along ax: its thickness across
    thick_other = len_ax - gap_ax                    # the arm along other: its thickness along ax
    if min(thick_ax, thick_other) < L_ARM_M or gap_other <= 0 or gap_ax <= 0:
        return None
    c, s = math.cos(th), math.sin(th)
    sv, tv = (c, s), (-s, c)                         # world directions of the turned frame's s and t
    axis_v, other_v = (sv, tv) if ax == 0 else (tv, sv)
    m0, m1 = (o0[0] + o0[1]) / 2, (o1[0] + o1[1]) / 2
    cx = m0 * axis_v[0] + m1 * other_v[0]
    cy = m0 * axis_v[1] + m1 * other_v[1]
    return {"cx": cx, "cy": cy, "len_ax": len_ax, "len_other": len_other, "axis_v": axis_v, "other_v": other_v,
            "empty_ax": 1 if e0 == o0[1] else -1, "empty_other": 1 if e1 == o1[1] else -1,
            "thick_ax": thick_ax, "thick_other": thick_other, "fill": area / (len_ax * len_other)}


def rot_facing(fx: float, fy: float) -> float:
    """The piece rotation (degrees) whose front points (fx, fy) (views/live_aboard_pieces.js rotFacing)."""
    return round(math.degrees(math.atan2(-fx, fy)) % 360.0, 1) % 360.0


def _sofa_of_l(L: dict[str, Any]) -> dict[str, Any]:
    """An L as a sectional sofa (views/live_aboard_furniture.js sofa: sectional l_left / l_right, run_d_m,
    return_w_m; width_m the overall width, depth_m the overall depth): its main run along the longer side, its back
    the edge away from the empty corner, the return on the side away from it."""
    if L["len_ax"] >= L["len_other"]:
        run_v, across_v, e_run, e_across = L["other_v"], L["axis_v"], L["empty_other"], L["empty_ax"]
        width, depth, run_d, ret_w = L["len_ax"], L["len_other"], L["thick_ax"], L["thick_other"]
    else:
        run_v, across_v, e_run, e_across = L["axis_v"], L["other_v"], L["empty_ax"], L["empty_other"]
        width, depth, run_d, ret_w = L["len_other"], L["len_ax"], L["thick_other"], L["thick_ax"]
    front = (run_v[0] * e_run, run_v[1] * e_run)                   # towards the empty corner
    rot = rot_facing(*front)
    u = (math.cos(math.radians(rot)), math.sin(math.radians(rot)))
    ret = (-across_v[0] * e_across, -across_v[1] * e_across)       # away from the empty corner
    side = "l_left" if ret[0] * u[0] + ret[1] * u[1] < 0 else "l_right"
    return {"width_m": round(width, 2), "depth_m": round(depth, 2), "rotation": rot,
            "params": {"sectional": side, "run_d_m": round(min(1.2, max(0.6, run_d)), 2),
                       "return_w_m": round(min(1.2, max(0.6, ret_w)), 2)}}


# ── one render ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _room_kind(name: str) -> str:
    n = str(name or "").lower()
    for kind in ("closet", "wc", "bath", "kitchen", "laundry", "office", "dining", "bedroom", "living"):
        if any(w in n for w in _ROOM_WORDS[kind]):
            return kind
    return ""


def _in_poly(x: float, y: float, pts: list) -> bool:
    inside = False
    for k in range(len(pts)):
        (x1, y1), (x2, y2) = pts[k - 1][:2], pts[k][:2]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _edge_dist(x: float, y: float, pts: list) -> float:
    """How far a point is from a polygon's nearest edge."""
    best = math.inf
    for k in range(len(pts)):
        (x1, y1), (x2, y2) = pts[k - 1][:2], pts[k][:2]
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy or 1e-12)))
        best = min(best, math.hypot(x - x1 - t * dx, y - y1 - t * dy))
    return best


def _poly_dist(x: float, y: float, pts: list) -> float:
    """0 inside a polygon, else how far from it."""
    return 0.0 if _in_poly(x, y, pts) else _edge_dist(x, y, pts)


def extract(grid: dict[str, Any], to_world: list[float], rooms: list[dict], legs_extra: list | None = None,
            robot_furniture: list[dict] | None = None) -> list[dict[str, Any]]:
    """The furniture shapes in one render, in PadSpan's metres. grid: grid_of's; to_world: cell units (a cell's corner
    at its (i, j)) → PadSpan metres; rooms: the link floor's rooms [{name, pts (metres), indoor}]; legs_extra: more leg
    spots (metres; the robot's own Leg obstacles); robot_furniture: the robot's own named pieces [{kind, corners}]
    (metres). Each shape: {src: "robot" | "hole" | "block" | "legs", cx, cy, long, short, axis, fill, room, legs?,
    kind?, l?: an L's sofa (_sofa_of_l), rot_long / rot_short: a piece's rotation with its width along the long / the
    short side and its front towards the floor the robot reached, against_wall}."""
    w, h, cells = grid["w"], grid["h"], grid["cells"]
    back = invert(to_world)
    if back is None:
        return []
    cell_m = math.sqrt(abs(to_world[0] * to_world[4] - to_world[1] * to_world[3]))
    cell_a = cell_m * cell_m
    half = cell_m / 2
    indoor = [r for r in rooms if r.get("indoor", True) and len(r.get("pts") or []) >= 3]
    outdoor = [r for r in rooms if not r.get("indoor", True) and len(r.get("pts") or []) >= 3]
    from PIL import Image, ImageChops, ImageFilter  # noqa: PLC0415
    labels = _rooms(indoor, back, w, h)
    room_of = [v - 1 for v in labels.tobytes()]
    outside_any = _rooms(outdoor, back, w, h).point(lambda v: 1 if v else 0).tobytes()
    # Rooms the robot barely reached are left out (a door kept shut, a room it never went in).
    n_room = labels.histogram()
    floor_img = _img(bytes(1 if c == FLOOR else 0 for c in cells), w, h)
    n_reach = Image.composite(labels, Image.new("L", (w, h), 0), floor_img.point(lambda v: 255 if v else 0)).histogram()
    ok_room = [n_room[k + 1] > 0 and n_reach[k + 1] / n_room[k + 1] >= ROOM_REACHED_MIN for k in range(len(indoor))]
    core_k = max(0, int(math.ceil(CORE_M / cell_m - 1e-9)))
    core_img = Image.new("L", (w, h), 0)
    for k in range(len(indoor)):
        if ok_room[k]:
            one = labels.point(lambda v, n=k + 1: 1 if v == n else 0)
            core_img = ImageChops.lighter(core_img, one.filter(ImageFilter.MinFilter(2 * core_k + 1)) if core_k else one)
    core = core_img.tobytes()
    centre = lambda n: apply(to_world, n % w + 0.5, n // w + 0.5)  # noqa: E731

    def cell_at(x: float, y: float) -> int:
        u, v = apply(back, x, y)
        i, j = int(math.floor(u)), int(math.floor(v))
        return cells[j * w + i] if 0 <= i < w and 0 <= j < h else UNK

    def room_at(x: float, y: float) -> int:
        u, v = apply(back, x, y)
        i, j = int(math.floor(u)), int(math.floor(v))
        return room_of[j * w + i] if 0 <= i < w and 0 <= j < h else -1

    def shape(src: str, comp: list[int], extra: dict | None = None) -> dict[str, Any] | None:
        corners = []
        for n in comp:
            i, j = n % w, n // w
            corners += [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
        hull = [apply(to_world, *p) for p in _hull(corners)]
        rect = min_rect(hull)
        if rect is None:
            return None
        rect["fill"] = len(comp) * cell_a / max(rect["long"] * rect["short"], 1e-9)
        rect["src"] = src
        if rect["long"] > MAX_LONG_M + 1.0 or len(comp) * cell_a > MAX_AREA_M2:
            return None                      # no furniture is this big: never worth the L search below
        if rect["fill"] < L_FILL:
            step = max(1, -(-len(comp) // L_CELLS_MAX))
            L = _l_shape([centre(n) for n in comp[::step]], half * step ** 0.5)
            if L is not None:
                # An L is measured by its own box (the minimum-area rectangle of an L can lie across it).
                rect["l"] = _sofa_of_l(L)
                v = L["axis_v"] if L["len_ax"] >= L["len_other"] else L["other_v"]
                rect.update(cx=L["cx"], cy=L["cy"], long=max(L["len_ax"], L["len_other"]), short=min(L["len_ax"], L["len_other"]),
                            axis=math.degrees(math.atan2(v[1], v[0])) % 180.0, fill=L["fill"])
        if extra:
            rect.update(extra)
        return rect

    found: list[dict[str, Any]] = []
    # 1. Holes: unknown enclosed by what the robot reached, with the wall cells drawn round them.
    outside = _outside(cells, w, h)
    enclosed = bytearray(1 if cells[n] == UNK and not outside[n] else 0 for n in range(w * h))
    hole_cells = bytearray(w * h)
    for comp in _label(enclosed, w, h, eight=False):
        ring = set(comp)                     # the hole and the wall drawn round it: the piece's footprint
        for n in comp:
            i, j = n % w, n // w
            for jj in (j - 1, j, j + 1):
                for ii in (i - 1, i, i + 1):
                    if 0 <= ii < w and 0 <= jj < h and cells[jj * w + ii] == WALL:
                        ring.add(jj * w + ii)
        if len(ring) * cell_a < MIN_HOLE_M2:
            continue
        rooms_in = [room_of[n] for n in comp if room_of[n] >= 0]
        if not rooms_in:
            continue
        k = max(set(rooms_in), key=rooms_in.count)
        if not ok_room[k] or len(rooms_in) >= ROOM_HOLE_MAX * n_room[k + 1]:
            continue
        for n in comp:
            hole_cells[n] = 1
        s = shape("hole", sorted(ring), {"room_k": k})
        if s:
            found.append(s)
    # 2. Blocks: never reached, inside a room's core, not a hole already.
    near_hole = _grow(hole_cells, w, h)
    block = bytearray(1 if core[n] and cells[n] != FLOOR and not near_hole[n] and not outside_any[n] else 0
                      for n in range(w * h))
    for comp in _label(block, w, h, eight=False):
        if len(comp) * cell_a < MIN_BLOCK_M2:
            continue
        rooms_in = [room_of[n] for n in comp if room_of[n] >= 0]
        k = max(set(rooms_in), key=rooms_in.count) if rooms_in else -1
        s = shape("block", comp, {"room_k": k})
        if s and s["short"] >= MIN_BLOCK_SHORT_M:
            found.append(s)
    # 3. Legs: wall specks under LEG_SPAN_M touching no unknown, inside a room the robot reached.
    walls = bytearray(1 if c == WALL else 0 for c in cells)
    unk_near = _grow(bytes(1 if c == UNK else 0 for c in cells), w, h)
    span = LEG_SPAN_M / cell_m
    specks = [tuple(p) for p in legs_extra or []]
    for comp in _label(walls, w, h, eight=True):
        if len(comp) > span * span:
            continue
        iis, jjs = [n % w for n in comp], [n // w for n in comp]
        if max(iis) - min(iis) + 1 >= span or max(jjs) - min(jjs) + 1 >= span or any(unk_near[n] for n in comp):
            continue
        x = sum(centre(n)[0] for n in comp) / len(comp)
        y = sum(centre(n)[1] for n in comp) / len(comp)
        k = room_at(x, y)
        if k >= 0 and ok_room[k]:
            specks.append((x, y))
    left = list(range(len(specks)))
    while left:
        grp = [left.pop(0)]
        q = list(grp)
        while q:
            i = q.pop()
            near = [j for j in left if math.dist(specks[i], specks[j]) <= LEG_GROUP_M]
            for j in near:
                left.remove(j)
                grp.append(j)
                q.append(j)
        if len(grp) < LEG_MIN:
            continue
        pts = []
        for i in grp:
            x, y = specks[i]
            pts += [(x + dx, y + dy) for dx in (-LEG_PAD_M, LEG_PAD_M) for dy in (-LEG_PAD_M, LEG_PAD_M)]
        rect = min_rect(pts)
        if rect:
            rect.update(src="legs", legs=len(grp), fill=1.0, room_k=room_at(rect["cx"], rect["cy"]))
            found.append(rect)
    # 4. The robot's own furniture, named.
    for rf in robot_furniture or []:
        rect = min_rect([tuple(p) for p in rf.get("corners") or []])
        if rect:
            rect.update(src="robot", kind=rf["kind"], fill=1.0, room_k=room_at(rect["cx"], rect["cy"]))
            found.append(rect)

    # Each shape's room, its sides' outsides, and the shapes no furniture is.
    out = []
    for s in found:
        rug = s.get("kind") == "rug"
        area = s["fill"] * s["long"] * s["short"]
        if (s["long"] > (RUG_MAX_LONG_M if rug else MAX_LONG_M) or area > (RUG_MAX_AREA_M2 if rug else MAX_AREA_M2)
                or (rug and area < RUG_MIN_M2)):
            continue
        k = s.pop("room_k", -1)
        if k < 0 or not ok_room[k]:
            continue
        s["room"] = str(indoor[k].get("name") or "")
        a = math.radians(s["axis"])
        lv, sv = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))

        def outside_floor(nv, half_len, along, dist):
            got = tot = 0
            steps = max(2, int(2 * half_len / 0.1))
            for t in range(steps + 1):
                off = -half_len + 2 * half_len * t / steps
                x = s["cx"] + nv[0] * dist + along[0] * off
                y = s["cy"] + nv[1] * dist + along[1] * off
                tot += 1
                got += cell_at(x, y) == FLOOR
            return got / tot
        hl, hs = s["long"] / 2, s["short"] / 2
        f_pos = outside_floor(sv, hl * 0.8, lv, hs + EDGE_OUT_M)          # beyond the long side on +sv
        f_neg = outside_floor((-sv[0], -sv[1]), hl * 0.8, lv, hs + EDGE_OUT_M)
        e_pos = outside_floor(lv, hs * 0.8, sv, hl + EDGE_OUT_M)          # beyond the short side on +lv
        e_neg = outside_floor((-lv[0], -lv[1]), hs * 0.8, sv, hl + EDGE_OUT_M)
        front_l = sv if f_pos >= f_neg else (-sv[0], -sv[1])
        front_s = lv if e_pos >= e_neg else (-lv[0], -lv[1])
        s["against_wall"] = min(f_pos, f_neg) < 0.4
        if s["src"] == "block" and s["against_wall"]:
            # A block never reached against a wall stops CORE_M short of the room's wall (the core): out to the wall.
            bx, by = s["cx"] - front_l[0] * hs, s["cy"] - front_l[1] * hs
            d = _edge_dist(bx, by, indoor[k]["pts"])
            if 0 < d <= CORE_M + 0.1:
                s["cx"], s["cy"] = s["cx"] - front_l[0] * d / 2, s["cy"] - front_l[1] * d / 2
                s["short"] += d
                if s["short"] > s["long"]:
                    s["long"], s["short"], s["axis"] = s["short"], s["long"], (s["axis"] + 90.0) % 180.0
        s["rot_long"] = rot_facing(*front_l)
        s["rot_short"] = rot_facing(*front_s)
        s["free_standing"] = min(f_pos, f_neg, e_pos, e_neg) >= 0.5
        for key in ("cx", "cy", "long", "short", "axis", "fill"):
            s[key] = round(s[key], 3)
        out.append(s)
    return out


# ── kinds ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def rank(shape: dict[str, Any], others: list[dict[str, Any]], rooms: list[dict]) -> tuple[list[dict[str, Any]], str]:
    """A shape's kinds, likeliest first ([{kind, label?, params?}]), and how sure: "named" (the robot said), "likely",
    "maybe" or "unsure". By its room, size and shape: the robot's own name first; an L a sectional sofa; legs a table;
    a large free-standing block in or by a kitchen with legs at one end (stools) an island (a base cabinet labelled
    Island, the owner's decision 5); a strip against a wall a counter run in a kitchen; a bed-sized block in a bedroom
    a bed; a long shallow block in a living room a sofa; a small block by a bed a nightstand; else a box."""
    lo, sh, room = shape["long"], shape["short"], _room_kind(shape.get("room", ""))
    sofa = {"kind": "sofa"}
    if shape.get("src") == "robot":
        return [{"kind": shape["kind"]}, {"kind": "other"}], "named"
    if shape.get("l"):
        return [{"kind": "sofa", "params": dict(shape["l"]["params"])}, {"kind": "base_cabinet"}, {"kind": "other"}], \
            "likely" if room in ("living", "") or room == "dining" else "maybe"
    if shape.get("src") == "legs":
        conf = "likely" if shape.get("legs", 0) >= 4 and sh >= 0.5 else "maybe"
        return [{"kind": "table"}, {"kind": "desk"} if room == "office" else {"kind": "chair"}, {"kind": "bench"}], conf
    kitchens = [r for r in rooms if r.get("indoor", True) and _room_kind(r.get("name", "")) == "kitchen"]
    by_kitchen = room == "kitchen" or any(_poly_dist(shape["cx"], shape["cy"], r["pts"]) <= 2.0 for r in kitchens)
    if by_kitchen and shape.get("free_standing") and lo >= 1.8 and sh >= 0.8 and shape.get("fill", 1.0) >= L_FILL:
        a = math.radians(shape["axis"])
        ends = [(shape["cx"] + sg * math.cos(a) * lo / 2, shape["cy"] + sg * math.sin(a) * lo / 2) for sg in (-1, 1)]
        stools = any(o.get("src") == "legs" and min(math.dist((o["cx"], o["cy"]), e) for e in ends) <= 1.2 for o in others)
        return [{"kind": "base_cabinet", "label": "Island"}, {"kind": "table"}, {"kind": "other"}], "likely" if stools else "maybe"
    if room == "kitchen" and lo >= 1.2 and sh <= 0.9:
        return [{"kind": "base_cabinet"}, {"kind": "fridge"}, {"kind": "other"}], "likely" if shape.get("against_wall") else "maybe"
    if room == "bath" and 1.4 <= lo <= 2.2 and 0.6 <= sh <= 1.2:
        return [{"kind": "bath"}, {"kind": "other"}], "likely"
    if room == "wc" and lo <= 0.9:
        return [{"kind": "wc"}, {"kind": "other"}], "maybe"
    if room == "bedroom" and 1.8 <= lo <= 2.9 and 0.9 <= sh <= 2.6:
        return [{"kind": "bed"}, {"kind": "other"}], "likely"
    if room in ("living", "") and shape.get("fill", 1.0) < L_FILL and lo >= 2.0:
        # A big block that fills its rectangle badly and is no clean L: a curved or angled sectional, most often.
        return [sofa, {"kind": "other"}, {"kind": "table"}], "maybe"
    if lo <= 0.75:
        by_bed = any(o is not shape and o.get("_top") == "bed" and math.dist((o["cx"], o["cy"]), (shape["cx"], shape["cy"]))
                     <= o["long"] / 2 + 0.9 for o in others)
        if by_bed or room == "bedroom":
            return [{"kind": "nightstand"}, {"kind": "plant"}, {"kind": "ottoman"}, {"kind": "other"}], "likely" if by_bed else "maybe"
        return [{"kind": "plant"}, {"kind": "ottoman"}, {"kind": "chair"}, {"kind": "other"}], "unsure"
    if room in ("living", "") and 1.6 <= lo <= 3.8 and 0.6 <= sh <= 1.3:
        return [sofa, {"kind": "bench"}, {"kind": "tv"}, {"kind": "other"}], "likely" if room == "living" else "maybe"
    if room == "closet":
        return [{"kind": "wardrobe"}, {"kind": "shelf"}, {"kind": "other"}], "maybe"
    if room == "laundry" and lo <= 2.0:
        return [{"kind": "washer"}, {"kind": "base_cabinet"}, {"kind": "other"}], "maybe"
    if room == "office" and 1.0 <= lo <= 2.4 and sh <= 1.0:
        return [{"kind": "desk"}, {"kind": "shelf"}, {"kind": "other"}], "maybe"
    if shape.get("against_wall") and sh <= 0.7:
        return [{"kind": "dresser"}, {"kind": "shelf"}, {"kind": "base_cabinet"}, {"kind": "other"}], "maybe"
    if room == "dining" and lo <= 3.0:
        return [{"kind": "table"}, {"kind": "other"}], "maybe"
    return [{"kind": "other"}, {"kind": "table"}, {"kind": "dresser"}], "unsure"


def ranked(shapes: list[dict[str, Any]], rooms: list[dict]) -> list[dict[str, Any]]:
    """Every shape with its kinds and confidence (rank), beds first so a nightstand can be told by one."""
    for s in shapes:
        s.pop("_top", None)
    order = sorted(shapes, key=lambda s: 0 if s.get("src") == "robot" else 1 if s["long"] >= 1.8 else 2)
    for s in order:
        s["kinds"], s["confidence"] = rank(s, shapes, rooms)
        s["_top"] = s["kinds"][0]["kind"]
    for s in shapes:
        s.pop("_top", None)
    return shapes


# ── the ways it drove from room to room ─────────────────────────────────────────────────────────────────────────────
# Any robot whose map PadSpan reads (2026-12-13, the owner: "the whole list"; a Dreame or MOVA robot's map data names
# its doors itself, other robots' don't): along each wall two of the floor's rooms share, the stretches where the
# robot's map has floor it reached right across the wall line (PASS_ACROSS_M each side, no wall cell, most of it floor)
# are passages it drove through, PASS_MIN_M long at least: a doorway, or an opening where long.
PASS_ACROSS_M = 0.3       # looked at this far each side of a shared wall (the link's error, a wall's thickness)
PASS_FLOOR = 0.6          # this share of those cells reached floor, and none a wall: open there
PASS_MIN_M = 0.45         # a robot fits through 35 cm: shorter is a gap in the map, not a way through
PASS_PARALLEL = math.cos(math.radians(10))
PASS_NEAR_M = 0.3         # two rooms' edges this near, running the same way, are one wall between them


def passages(grid: dict[str, Any], to_world: list[float], rooms: list[dict]) -> list[list[float]]:
    """The passages the robot drove through between two of the floor's indoor rooms: [[ax, ay, bx, by]] in metres,
    each on the wall the two share. Pure."""
    back = invert(to_world)
    if back is None:
        return []
    w, h, cells = grid["w"], grid["h"], grid["cells"]
    cell_m = max(math.hypot(to_world[0], to_world[3]), 0.01)

    def at(x: float, y: float) -> int:
        i, j = apply(back, x, y)
        i, j = int(math.floor(i)), int(math.floor(j))
        return cells[j * w + i] if 0 <= i < w and 0 <= j < h else UNK

    edges = []
    for k, r in enumerate(x for x in rooms if x.get("indoor", True) and len(x.get("pts") or []) >= 3):
        P = r["pts"]
        for n in range(len(P)):
            a, b = P[n - 1][:2], P[n][:2]
            L = math.dist(a, b)
            if L >= PASS_MIN_M:
                edges.append((k, a, b, L))
    out: list[list[float]] = []
    for e1 in range(len(edges)):
        k1, a1, b1, L1 = edges[e1]
        ux, uy = (b1[0] - a1[0]) / L1, (b1[1] - a1[1]) / L1
        for e2 in range(e1 + 1, len(edges)):
            k2, a2, b2, L2 = edges[e2]
            if k2 == k1:
                continue
            vx, vy = (b2[0] - a2[0]) / L2, (b2[1] - a2[1]) / L2
            if abs(ux * vx + uy * vy) < PASS_PARALLEL:
                continue
            off = lambda p: (p[0] - a1[0]) * -uy + (p[1] - a1[1]) * ux  # noqa: E731
            if abs(off(a2)) > PASS_NEAR_M or abs(off(b2)) > PASS_NEAR_M:
                continue
            ta, tb = sorted(((a2[0] - a1[0]) * ux + (a2[1] - a1[1]) * uy, (b2[0] - a1[0]) * ux + (b2[1] - a1[1]) * uy))
            t0, t1 = max(0.0, ta), min(L1, tb)
            if t1 - t0 < PASS_MIN_M:
                continue
            mid = (off(a2) + off(b2)) / 4          # half way between the two edges
            nx, ny = -uy, ux
            run: list[float] = []
            steps = int((t1 - t0) / cell_m) + 1
            for q in range(steps + 1):
                t = min(t1, t0 + q * cell_m)
                cx, cy = a1[0] + ux * t + nx * mid, a1[1] + uy * t + ny * mid
                reach = int(PASS_ACROSS_M / cell_m)
                seen = [at(cx + nx * i * cell_m, cy + ny * i * cell_m) for i in range(-reach, reach + 1)]
                # Open: no wall across, most of it reached floor, and the wall line itself reached (it drove there).
                open_ = (WALL not in seen and seen.count(FLOOR) >= PASS_FLOOR * len(seen)
                         and all(v == FLOOR for v in seen[reach - 1:reach + 2]))
                if open_:
                    run.append(t)
                if (not open_ or q == steps) and run:
                    if run[-1] - run[0] >= PASS_MIN_M:
                        s0, s1 = run[0], run[-1]
                        out.append([round(a1[0] + ux * s0 + nx * mid, 3), round(a1[1] + uy * s0 + ny * mid, 3),
                                    round(a1[0] + ux * s1 + nx * mid, 3), round(a1[1] + uy * s1 + ny * mid, 3)])
                    run = []
    return out


def robot_named(attrs: dict[str, Any], to_world: list[float]) -> tuple[list[dict], list[tuple[float, float]]]:
    """The robot's own furniture and leg spots from its camera's attributes (Tasshack's `furnitures`: type, x, y,
    width, height in its units, angle in degrees; `obstacles` of type Leg), through to_world (robot units → PadSpan
    metres): ([{kind, corners}], [(x, y)]). A type it has no kind for is left out. Most robots publish neither (the
    owner's has none today): then nothing."""
    named = []
    for f in attrs.get("furnitures") or []:
        if not isinstance(f, dict):
            continue
        word = str(f.get("type") or "").lower().replace("_", " ")
        kind = next((k for w, k in _ROBOT_TYPES if w in word), None)
        try:
            x, y, fw, fh = (float(f[k]) for k in ("x", "y", "width", "height"))
            ang = math.radians(float(f.get("angle") or 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if kind is None or fw <= 0 or fh <= 0:
            continue
        c, s = math.cos(ang), math.sin(ang)
        corners = [apply(to_world, x + c * dx - s * dy, y + s * dx + c * dy)
                   for dx, dy in ((-fw / 2, -fh / 2), (fw / 2, -fh / 2), (fw / 2, fh / 2), (-fw / 2, fh / 2))]
        named.append({"kind": kind, "corners": corners})
    # Its carpets (2026-12-13): the ones its carpet sensor found (`detected_carpets`) and the ones drawn in its app
    # (`carpets`), less those deleted there, each a rug where it lies: the floor that is carpet, not hard.
    gone = [c for c in (_carpet_corners(v) for v in attrs.get("deleted_carpets") or []) if c]
    for v in list(attrs.get("detected_carpets") or []) + list(attrs.get("carpets") or []):
        c = _carpet_corners(v)
        if not c:
            continue
        mx, my = sum(p[0] for p in c) / 4, sum(p[1] for p in c) / 4
        if any(_in_poly(mx, my, g) for g in gone):
            continue
        named.append({"kind": "rug", "corners": [apply(to_world, x, y) for x, y in c]})
    legs = []
    obs = attrs.get("obstacles")
    for o in (obs.values() if isinstance(obs, dict) else obs or []):
        if isinstance(o, dict) and str(o.get("type") or "").strip().lower() == "leg":
            try:
                legs.append(apply(to_world, float(o["x"]), float(o["y"])))
            except (KeyError, TypeError, ValueError):
                continue
    return named, legs


def _carpet_corners(v: Any) -> list[tuple[float, float]] | None:
    """A carpet's four corners in the robot's units: Tasshack's attribute {x0, y0, ..., x3, y3}, or its map data's
    list (the corners first); None for anything else."""
    try:
        if isinstance(v, dict):
            pts = [(float(v[f"x{i}"]), float(v[f"y{i}"])) for i in range(4)]
        elif isinstance(v, (list, tuple)) and len(v) >= 8:
            pts = [(float(v[2 * i]), float(v[2 * i + 1])) for i in range(4)]
        else:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return pts if max(xs) - min(xs) > 0 and max(ys) - min(ys) > 0 else None


def underlay(grid: dict[str, Any], to_world: list[float]) -> dict[str, Any]:
    """The render as a small picture to draw under Furnish's plan: UNDERLAY_M cells, the floor reached faint and the
    walls darker, the rest clear; {png_base64, w, h, to_m: its pixels (a corner at (i, j)) → PadSpan metres}."""
    from PIL import Image  # noqa: PLC0415
    w, h, cells = grid["w"], grid["h"], grid["cells"]
    cell_m = math.sqrt(abs(to_world[0] * to_world[4] - to_world[1] * to_world[3])) or CELL_M
    k = max(1, int(round(UNDERLAY_M / cell_m)))
    uw, uh = max(1, w // k), max(1, h // k)
    px = bytearray(uw * uh)
    for j in range(uh * k):
        row = j * w
        for i in range(uw * k):
            c = cells[row + i]
            if c:
                n = (j // k) * uw + i // k
                if c > px[n]:
                    px[n] = c
    im = Image.frombytes("P", (uw, uh), bytes(px))
    im.putpalette([0, 0, 0, 94, 234, 212, 226, 240, 232] + [0] * (256 * 3 - 9))
    buf = io.BytesIO()
    im.save(buf, "PNG", transparency=0, optimize=True)
    return {"png_base64": base64.b64encode(buf.getvalue()).decode("ascii"), "w": uw, "h": uh,
            "to_m": [round(v, 6) for v in compose(to_world, [k, 0.0, 0.0, 0.0, k, 0.0])]}


# ── the history ─────────────────────────────────────────────────────────────────────────────────────────────────────
def link_sig(lk: dict[str, Any]) -> str:
    """A link's frame, short: a new link (or one fitted again) starts a new history."""
    to_m = lk.get("to_m") or []
    return f"{lk.get('map_id')}|{lk.get('floor_id')}|" + ",".join(repr(float(v)) for v in to_m)


def _same_shape(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The same piece in two renders: centres near and long sides alike. Legs drift more (a chair pushed in or out
    moves a table's cluster): LEG_GROUP_M and half the size."""
    if (a.get("kind") == "rug") != (b.get("kind") == "rug"):
        return False                   # a rug lies under furniture: never the same piece as what stands on it
    legs = a.get("src") == "legs" and b.get("src") == "legs"
    return (math.dist((a["cx"], a["cy"]), (b["cx"], b["cy"])) <= (LEG_GROUP_M if legs else MATCH_M)
            and abs(a["long"] - b["long"]) <= (0.5 if legs else MATCH_SIZE) * max(a["long"], b["long"]))


def record(hist: dict[str, Any] | None, lk: dict[str, Any], sig: str, shapes: list[dict[str, Any]],
           now: float, under: dict[str, Any] | None = None) -> dict[str, Any]:
    """A render into a floor's history ({link, floor_id, renders: [{ts, sig}], tracks: [{id, seen: [ts], shape}],
    read_at, underlay}), the history returned (a new one for a new link). The same cells as the last render: not a
    new render (only read_at moves). Each shape joins the track it matches (_same_shape; the newest shape kept) or
    starts one; a track is kept while one of its renders is."""
    ls = link_sig(lk)
    if not isinstance(hist, dict) or hist.get("link") != ls:
        hist = {"link": ls, "floor_id": lk.get("floor_id"), "renders": [], "tracks": [], "read_at": 0.0, "underlay": None}
    hist["read_at"] = now
    if hist["renders"] and hist["renders"][-1].get("sig") == sig:
        # The same picture: no new render, but what the robot names itself (its furniture, its rugs) comes in at once,
        # as seen in the last render, so a rug it found shows without waiting for the map to change.
        last = hist["renders"][-1]["ts"]
        if under is not None:
            hist["underlay"] = under            # the same picture, read now: its passages too (Furnish's doorways)
        for s in shapes:
            if s.get("src") == "robot" and not any(_same_shape(t["shape"], s) for t in hist["tracks"]):
                tid = "rb_" + hashlib.sha1(f"{ls}|{last}|{s['cx']}|{s['cy']}".encode()).hexdigest()[:8]
                hist["tracks"].append({"id": tid, "seen": [last], "shape": s})
        return hist
    hist["renders"] = (hist["renders"] + [{"ts": now, "sig": sig}])[-RENDERS_KEPT:]
    kept = {r["ts"] for r in hist["renders"]}
    tracks = hist["tracks"]
    used: set[int] = set()
    for s in shapes:
        best = None
        for n, t in enumerate(tracks):
            if n not in used and _same_shape(t["shape"], s):
                d = math.dist((t["shape"]["cx"], t["shape"]["cy"]), (s["cx"], s["cy"]))
                if best is None or d < best[0]:
                    best = (d, n)
        if best is None:
            tid = "rb_" + hashlib.sha1(f"{ls}|{now}|{s['cx']}|{s['cy']}".encode()).hexdigest()[:8]
            tracks.append({"id": tid, "seen": [now], "shape": s})
            used.add(len(tracks) - 1)
        else:
            t = tracks[best[1]]
            t["seen"].append(now)
            t["shape"] = s
            used.add(best[1])
    tracks = [{**t, "seen": [x for x in t["seen"] if x in kept]} for t in tracks]
    tracks = [t for t in tracks if t["seen"]]
    if len(tracks) > TRACKS_MAX:
        # Too many: the ones seen in SEEN_MIN renders or more stay first (the furniture that is really there, and
        # the ids a browser was told to forget), then the newest seen; one-off shapes go.
        keep = set(map(id, sorted(tracks, key=lambda t: (len(t["seen"]) >= SEEN_MIN, max(t["seen"]), len(t["seen"])),
                                  reverse=True)[:TRACKS_MAX]))
        tracks = [t for t in tracks if id(t) in keep]
    hist["tracks"] = tracks
    if under is not None:
        hist["underlay"] = under
    return hist


def offered(hist: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The tracks seen in SEEN_MIN renders or more ({id, seen: how many, shape}), and the robot's own named pieces and
    rugs from their first render: the robot said what they are, so a second clean adds nothing (and a map that comes
    out the same after a clean is no new render)."""
    if not isinstance(hist, dict):
        return []
    return [{"id": t["id"], "seen": len(t["seen"]), "shape": t["shape"]} for t in hist.get("tracks") or []
            if len(t.get("seen") or []) >= SEEN_MIN or (t.get("shape") or {}).get("src") == "robot"]


def piece_of(tid: str, shape: dict[str, Any], floor_id: str, seen: int, defaults) -> dict[str, Any]:
    """A track as a guide piece in scan_pieces' shape (ws_house3d_import.scan_pieces), its recipe the likeliest kind's
    at the shape's size, its height that kind's own (defaults(kind) → a recipe); and what Furnish offers for it: robot
    {kinds, confidence, plain, src, room, seen, long, short, rot_long, rot_short, l?, legs?}."""
    first = shape["kinds"][0]
    kind = first["kind"]
    base = defaults(kind)                  # a kind the builders lack comes back a box (house3d_builders.clamp_recipe)
    if kind == "sofa" and shape.get("l"):
        L = shape["l"]
        w, d, rot = L["width_m"], L["depth_m"], L["rotation"]
    elif kind in ("bed", "bath"):
        w, d, rot = (shape["short"], shape["long"], shape["rot_short"]) if kind == "bed" else (shape["long"], shape["short"], shape["rot_long"])
    else:
        w, d, rot = shape["long"], shape["short"], shape["rot_long"]
    recipe = {**base, "kind": kind, "params": {**(base.get("params") or {}), **(first.get("params") or {})},
              "width_m": round(w, 3), "depth_m": round(d, 3), "height_m": base.get("height_m") or 0.75}
    plain = shape["confidence"] in ("named", "likely") and kind in PLAIN_KINDS
    info = {"kinds": shape["kinds"], "confidence": shape["confidence"], "plain": plain, "src": shape["src"],
            "room": shape.get("room") or "", "seen": seen, "long": shape["long"], "short": shape["short"],
            "rot_long": shape["rot_long"], "rot_short": shape["rot_short"]}
    for k in ("l", "legs"):
        if shape.get(k) is not None:
            info[k] = shape[k]
    return {"id": tid, "recipe": recipe, "origin": "robot", "label": first.get("label") or "", "library_id": None,
            "submission_id": None, "floor_id": floor_id, "x_m": round(shape["cx"], 3), "y_m": round(shape["cy"], 3),
            "z_m": 0.0, "rotation": rot, "entity_id": None, "entity_reg_id": None, "robot": info}


# ── Home Assistant ──────────────────────────────────────────────────────────────────────────────────────────────────
def _store(hass):
    from .const import DOMAIN  # noqa: PLC0415
    from .vacuum_import import DATA_VACUUM  # noqa: PLC0415
    return hass.data.get(DOMAIN, {}).get(DATA_VACUUM)


def allowed(hass, vs=None) -> bool:
    """Where Furnish can show the robot's furniture: PadSpan Pro (Furnish is Pro's; it holds the Robot vacuum add-on)
    with Live Aboard on, the house's Robot Vacuum Import switch on, and a robot linked (its link on). Otherwise nothing
    of this is read or shown. Opening Furnish to a house with the add-on alone is a later change."""
    from .const import DATA_SETTINGS, DOMAIN  # noqa: PLC0415
    from .house3d_store import enabled  # noqa: PLC0415
    from .licence import hass_tier_at_least  # noqa: PLC0415
    from .vacuum_import import licensed  # noqa: PLC0415
    vs = vs if vs is not None else _store(hass)
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    on = (getattr(st, "data", None) or {}).get("vacuum_import_enabled") is True
    lk = vs.data.get("link") if vs is not None else None
    return bool(on and vs is not None and vs.link_on() and isinstance(lk, dict) and isinstance(lk.get("to_m"), list)
                and len(lk["to_m"]) == 6 and hass_tier_at_least(hass, "pro") and licensed(hass) and enabled(hass))


def rooms_for(hass, floor_id: str) -> list[dict[str, Any]]:
    """The link floor's rooms [{name, pts, indoor}]: indoor unless presence_rules.outdoor_kind says otherwise."""
    from .const import DATA_FABRIC, DATA_MODEL, DOMAIN  # noqa: PLC0415
    from .presence_rules import outdoor_kind  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {})
    fab, mdl = dom.get(DATA_FABRIC), dom.get(DATA_MODEL)
    flat = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
    meta = mdl.room_meta() if mdl is not None and hasattr(mdl, "room_meta") else {}
    out = []
    for name, g in (flat or {}).items():
        if not isinstance(g, dict) or str(g.get("floor_id") or "") != str(floor_id) or len(g.get("points_m") or []) < 3:
            continue
        space = (meta.get(name) or {}).get("space") if isinstance(meta.get(name), dict) else None
        out.append({"name": name, "pts": [p[:2] for p in g["points_m"]],
                    "indoor": outdoor_kind(name, floor_id, space) == "indoor"})
    return out


def render_shapes(cand: dict[str, Any], attrs: dict[str, Any], lk: dict[str, Any], rooms: list[dict]):
    """Pure, for the executor: one render (a map candidate, vacuum_import's) as (signature, ranked shapes, underlay),
    or None when its picture says too little."""
    grid = grid_of(cand["png"], cand["m_per_px"])
    back = invert(cand.get("to_m") or [])
    if grid is None or back is None:
        return None
    px = grid["cell_px"] * cand["m_per_px"]
    to_world = compose(lk["to_m"], compose(back, [px, 0.0, 0.0, 0.0, px, 0.0]))
    named, legs = robot_named(attrs or {}, lk["to_m"])
    shapes = ranked(extract(grid, to_world, rooms, legs, named), rooms)
    under = underlay(grid, to_world)
    under["passages"] = passages(grid, to_world, rooms)      # the ways it drove from room to room (Furnish's doorways)
    return signature(grid), shapes, under


async def async_read(hass, vs=None, force: bool = False) -> bool:
    """Read the linked robot's map now and record it (record), unless one was read less than READ_EVERY_S ago, or a
    read was tried less than RETRY_S ago (force: a clean just ended). True when a render was recorded. Never raises: a
    map that cannot be read is tried again after RETRY_S."""
    import logging  # noqa: PLC0415
    from .quiet_errors import note as _quiet_error  # noqa: PLC0415
    from . import vacuum_import as vi  # noqa: PLC0415
    vs = vs if vs is not None else _store(hass)
    if vs is None or not allowed(hass, vs):
        return False
    lk = vs.data["link"]
    fur = vs.data.setdefault("furnish", {})
    hist = fur.get(str(lk.get("floor_id")))
    now = time.time()
    if not force and isinstance(hist, dict) and hist.get("link") == link_sig(lk) and now - float(hist.get("read_at") or 0) < READ_EVERY_S:
        return False
    if not force and now - float(getattr(vs, "_furnish_tried", 0.0) or 0.0) < RETRY_S:
        return False                  # the 3D view reads its file several times a page: one try per RETRY_S
    if getattr(vs, "_furnish_busy", False):
        return False
    vs._furnish_busy = True
    vs._furnish_tried = now
    try:
        got = await vi.read_link_map(hass, lk, vs.basic_auth())
        if got is None:
            return False
        cand, attrs = got
        rooms = rooms_for(hass, str(lk.get("floor_id") or ""))
        res = await hass.async_add_executor_job(render_shapes, cand, attrs, lk, rooms)
        if res is None:
            return False
        sig, shapes, under = res
        fur.clear()                     # one floor: the link's (a new link's floor starts afresh)
        fur[str(lk.get("floor_id"))] = record(hist, lk, sig, shapes, now, under)
        vs.schedule_save()
        return True
    except vi.VacuumImportError:
        return False
    except Exception:  # noqa: BLE001 — a robot that cannot be read is not an error
        _quiet_error("robot_furnish:read")
        logging.getLogger(__name__).debug("PadSpan: the robot's map could not be read for furniture", exc_info=True)
        return False
    finally:
        vs._furnish_busy = False


def _stores(hass) -> list:
    """Every robot's store where Furnish can show its furniture (allowed), robot 1 first (robot_fleet.py)."""
    from .robot_fleet import loaded  # noqa: PLC0415 — it imports vacuum_import
    stores = loaded(hass) or [s for s in (_store(hass),) if s is not None]
    return [vs for vs in stores if allowed(hass, vs)]


def any_allowed(hass) -> bool:
    """allowed for any of the house's robots (one robot: robot 1's allowed, as before)."""
    return bool(_stores(hass))


def robot_pieces(hass, defaults=None) -> dict[str, Any]:
    """The furniture the robots' maps show, offered (offered) as guide pieces {id: piece} on each link's floor, for
    house3d_get beside the file, never in it; {} wherever allowed() is not. defaults(kind) → that kind's recipe
    (house3d_builders.recipe_defaults). With several robots, every robot's (robot 1's first where two name one id)."""
    out: dict[str, Any] = {}
    earlier: list[dict[str, Any]] = []        # the pieces of the robots before this one
    for vs in _stores(hass):
        lk = vs.data["link"]
        fid = str(lk.get("floor_id") or "")
        hist = (vs.data.get("furnish") or {}).get(fid)
        if not isinstance(hist, dict) or hist.get("link") != link_sig(lk):
            continue
        if defaults is None:
            from .house3d_builders import recipe_defaults as defaults  # noqa: PLC0415
        # One robot's own pieces exactly as before the fleet, near each other or not (a chair under a small table,
        # two stools: review round 2, 2026-12-01).
        mine = {t["id"]: piece_of(t["id"], t["shape"], fid, t["seen"], defaults) for t in offered(hist)}
        # Two robots on one floor see the same furniture (review 2026-12-01: Furnish offered it twice, and Place all
        # placed two): an earlier robot's piece (robot 1 first) stands for a later one's. A piece already placed from
        # either is matched by Furnish by where it stands (live_aboard_furnish.js robotLeft), not by its id, so the
        # one kept is hidden all the same.
        for tid, p in mine.items():
            if tid in out or any(_same_piece(p, q) for q in earlier):
                continue
            out[tid] = p
        earlier.extend(mine.values())
    return out


def furnish_block(hass, vs) -> dict[str, Any]:
    """For the robot's card (ws_vacuum robot status), its Build furniture from its map and Floors from the robot:
    {allowed (Furnish can show this robot's map: allowed()), pieces (the shapes offered on its floor now), plain (the
    clear-cut ones it would place in one step: a bed, a sofa, a table, a counter, a rug, named by the robot or likely),
    floors (Furnish offers Floors from the robot for it: its map read and its link the Dreame integration's camera, as
    robot_map's dreame; and it is the house's first robot Furnish can show, the one robot_map and robot_floors read, so
    a second robot's card never offers another robot's floors)}. Reads only what the last read of its map recorded."""
    # The card's Rugs and Furniture switches (settings robot_build_rugs / robot_build_furniture, both on by default):
    # what Build lays out; plain_rugs, how many of the plain ones are rugs.
    from .const import DATA_SETTINGS, DOMAIN  # noqa: PLC0415
    _sd = getattr((getattr(hass, "data", None) or {}).get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {}
    pick = {"rugs": _sd.get("robot_build_rugs") is not False, "furniture": _sd.get("robot_build_furniture") is not False}
    ok = vs is not None and allowed(hass, vs)
    if not ok:
        return {"allowed": False, "pieces": 0, "plain": 0, "plain_rugs": 0, "floors": False, **pick}
    lk = vs.data["link"]
    hist = (vs.data.get("furnish") or {}).get(str(lk.get("floor_id") or ""))
    fresh = isinstance(hist, dict) and hist.get("link") == link_sig(lk)
    shapes = [t["shape"] for t in offered(hist)] if fresh else []
    plain = [s for s in shapes if s.get("confidence") in ("named", "likely") and (s.get("kinds") or [{}])[0].get("kind") in PLAIN_KINDS]
    got = arrived(hass, _link_camera(lk))
    return {"allowed": True, "pieces": len(shapes), "plain": len(plain), **pick, **({"arrived": got} if got else {}),
            "plain_rugs": sum(1 for s in plain if (s.get("kinds") or [{}])[0].get("kind") == "rug"),
            "floors": bool(fresh and hist.get("underlay") and _link_camera(lk) and (_stores(hass) or [None])[0] is vs
                           and _dreame(hass, _link_camera(lk)))}


def arrived(hass, camera: str | None) -> dict[str, int] | None:
    """What the robot's map camera really carries now, counted: {rooms, rugs, furniture, obstacles, photos}, for the card
    to say (2026-12-14: its photos were offered for floor colours for two days while none ever came). None for a camera
    whose map names none of these (not the Dreame integration's). A key its data leaves out is 0: nothing came."""
    states = getattr(hass, "states", None)
    st = states.get(camera) if camera and states is not None else None
    if st is None or not _dreame(hass, camera):
        return None
    a = st.attributes or {}

    def n(*keys: str) -> int:
        return sum(len(a[k]) for k in keys if isinstance(a.get(k), (dict, list, tuple)))
    return {"rooms": n("rooms"), "rugs": n("detected_carpets", "carpets"), "furniture": n("furnitures"),
            "obstacles": n("obstacles"), "photos": n("obstacle_picture")}


def _same_piece(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two guide pieces are one piece of furniture: the same floor, and either's centre inside the other's footprint
    (its larger side as a radius, at least SAME_PIECE_M)."""
    if a.get("floor_id") != b.get("floor_id") or (a["recipe"].get("kind") == "rug") != (b["recipe"].get("kind") == "rug"):
        return False
    ra = max(float(a["recipe"].get("width_m") or 0), float(a["recipe"].get("depth_m") or 0)) / 2.0
    rb = max(float(b["recipe"].get("width_m") or 0), float(b["recipe"].get("depth_m") or 0)) / 2.0
    d = ((a["x_m"] - b["x_m"]) ** 2 + (a["y_m"] - b["y_m"]) ** 2) ** 0.5
    return d <= max(SAME_PIECE_M, min(ra, rb))


def robot_map(hass) -> dict[str, Any] | None:
    """The latest render's underlay ({floor_id, png_base64, w, h, to_m}) where robot_pieces would offer anything: the
    first robot's that has one (robot 1 first). A link that reads a camera adds it (camera) and the link itself
    (robot_to_m: the robot's units to the floor's metres), for Furnish's doorways and openings from the robot's map
    data (live_aboard_draft.js robotOpenings), read by the browser from the camera the way the link's own preview is."""
    for vs in _stores(hass):
        lk = vs.data["link"]
        hist = (vs.data.get("furnish") or {}).get(str(lk.get("floor_id") or ""))
        if isinstance(hist, dict) and hist.get("link") == link_sig(lk) and hist.get("underlay"):
            out = {"floor_id": str(lk.get("floor_id") or ""), **hist["underlay"]}
            cam = _link_camera(lk)
            if cam:
                out["camera"] = cam
                out["robot_to_m"] = [float(v) for v in lk["to_m"]]
                out["dreame"] = _dreame(hass, cam)
            return out
    return None


def _link_camera(lk: dict[str, Any]) -> str | None:
    """The camera a link reads its map from, or None (an image, a file)."""
    if lk.get("read") in ("camera_png", "camera_attrs") and str(lk.get("ref") or "").startswith("camera."):
        return str(lk["ref"])
    return None


def _dreame(hass, camera: str) -> bool:
    """The Dreame integration's camera (a Dreame or MOVA robot): its map data names doors, its rooms their floor type.
    Only then does Furnish offer Doorways and openings and Floors from the robot."""
    from .robot_floors import looks_dreame  # noqa: PLC0415
    from .vacuum_import import plain_attrs  # noqa: PLC0415
    states = getattr(hass, "states", None)
    st = states.get(camera) if states is not None else None
    return bool(st is not None and looks_dreame(plain_attrs(st.attributes)[0]))


async def async_read_all(hass) -> None:
    """async_read for every robot Furnish can show (house3d_get's read, off its answer)."""
    for vs in _stores(hass):
        await async_read(hass, vs)
