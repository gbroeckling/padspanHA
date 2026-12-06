"""RL: a robot's map linked onto a floor that already has a plan and rooms, keeping the rooms (robot contracts §8,
extended by plan §16 for a robot map with no rooms of its own).

A synthetic house holds every rule here, every run: its robot picture is drawn the way a Dreame map camera draws
one (the floor it reached light blue, its walls grey, the rest clear, y up through its calibration points), turned
and placed by a known fit, with a hall it reached that is no room and a garage it never entered.

The owner's real P10 map and his floors' rooms are not in this public repository. The tests that hold the fit on them
read the alignment's own files from outside it (PADSPAN_P10_ALIGN, else the temp folder the alignment was made in:
inputs.json, robot_grid.npz and the map picture inputs.json names) and are skipped where those files are not.
"""

from __future__ import annotations

import ast
import asyncio
import io
import json
import math
import os
import random
import re
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image, ImageDraw

from custom_components.padspan_ha import roomplan_import as RP
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_MAPS, DATA_MODEL, DOMAIN
from custom_components.padspan_ha.fabric_truth import placement_metres
from tests.test_robot_contract import _same_tree
from tests.test_vacuum_import import _call, _hass, _Maps, _Model, _vstore
from tests.test_vacuum_run import PS, _house, _house_with, _start_and_wait, _Valetudo, _ws, fast  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "custom_components" / "padspan_ha"
FIX = Path(__file__).resolve().parent / "fixtures" / "robot"

# ── a synthetic house, and its robot's map as a Dreame camera draws it ─────────────────────────────────────────────
FLOOR_RGBA, WALL_RGBA = (153, 191, 255, 255), (159, 159, 159, 255)
MAIN = {"Living": [[0, 0], [6, 0], [6, 5], [0, 5]],
        "Kitchen": [[6, 0], [9.5, 0], [9.5, 3], [6, 3]],
        "Bedroom": [[6, 4.2], [9.5, 4.2], [9.5, 8], [6, 8]],
        "Bath": [[3.5, 5], [6, 5], [6, 7], [3.5, 7]],
        "Office": [[9.5, 0], [12, 0], [12, 2.5], [9.5, 2.5]],
        "Garage": [[0, 5], [3.5, 5], [3.5, 9], [0, 9]]}                 # its door shut: never reached
HALL = [[6, 3], [9.5, 3], [9.5, 4.2], [6, 4.2]]                         # reached, and drawn as no room
REACHED = ("Living", "Kitchen", "Bedroom", "Bath", "Office")
BASEMENT = {"Rec": [[0, 0], [9, 0], [9, 6], [0, 6]], "Storage": [[9, 0], [12, 0], [12, 3], [9, 3]],
            "Laundry": [[0, 6], [4, 6], [4, 9], [0, 9]], "Utility": [[9, 3], [12, 3], [12, 6], [9, 6]]}
DOCK_W = (7.0, 3.6)                                                     # the dock, in the hall
MM_PER_PX = 12.5


def _rooms_flat() -> dict:
    out = {n: {"type": "poly", "floor_id": "main", "points_m": p} for n, p in MAIN.items()}
    out.update({n: {"type": "poly", "floor_id": "basement", "points_m": p} for n, p in BASEMENT.items()})
    return out


def _robot_to_world(alpha_deg: float, dock=DOCK_W) -> list[float]:
    """The robot's own millimetres (y up, its dock at 0, 0) to world metres: R(alpha)·(x, −y)/1000 + the dock."""
    c, s = math.cos(math.radians(alpha_deg)), math.sin(math.radians(alpha_deg))
    return [c / 1000, s / 1000, dock[0], s / 1000, -c / 1000, dock[1]]


def _png(im: Image.Image) -> bytes:
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def _picture(alpha_deg: float, *, mirror: bool = False) -> tuple[bytes, list]:
    """The robot's map of MAIN as its camera draws it, 12.5 mm a pixel and y up, and its calibration_points."""
    inv = vi.invert(_robot_to_world(alpha_deg))
    mm = [[vi._apply(inv, x, y) for x, y in P] for P in [MAIN[n] for n in REACHED] + [HALL]]
    xs, ys = [p[0] for P in mm for p in P], [p[1] for P in mm for p in P]
    x0, y1 = min(xs) - 500, max(ys) + 500
    px = lambda x, y: ((x - x0) / MM_PER_PX, (y1 - y) / MM_PER_PX)  # noqa: E731
    im = Image.new("RGBA", (int((max(xs) + 500 - x0) / MM_PER_PX), int((y1 - min(ys) + 500) / MM_PER_PX)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for P in mm:
        d.polygon([px(*p) for p in P], fill=FLOOR_RGBA)
    for P in mm[:-1]:
        d.line([px(*p) for p in P + P[:1]], fill=WALL_RGBA, width=3)
    if mirror:                                   # drawn the wrong way round for its calibration
        im = im.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    cal = [{"vacuum": {"x": vx, "y": vy}, "map": dict(zip("xy", px(vx, vy)))} for vx, vy in ((0, 0), (1000, 0), (0, 1000))]
    return _png(im), cal


def _cand(alpha_deg: float = 180.0, **kw) -> dict:
    png, cal = _picture(alpha_deg, **kw)
    return vi.parse_calibrated_camera({"calibration_points": cal, "charger_position": {"x": 0, "y": 0}}, png)


def _err_m(to_m: list[float], want: list[float], corners_mm) -> float:
    return max(math.dist(vi._apply(to_m, x, y), vi._apply(want, x, y)) for x, y in corners_mm)


def _house_corners_mm(alpha_deg: float):
    inv = vi.invert(_robot_to_world(alpha_deg))
    return [vi._apply(inv, x, y) for x, y in ((0, 0), (12, 0), (12, 8), (0, 8))]


@pytest.fixture(scope="module")
def p180():
    """The synthetic P10-like map (turned 180°): its candidate, as fit_to_floor sees it."""
    return _cand(180.0)


# ── the arithmetic ──────────────────────────────────────────────────────────

def test_fit_point_is_the_placement_the_commit_writes_and_compose_fit_follows_it():
    rnd = random.Random(7)
    for _ in range(40):
        fit = {"origin_x_m": rnd.uniform(-20, 20), "origin_y_m": rnd.uniform(-20, 20), "rotation_rad": rnd.uniform(0, 6.3)}
        sx, sy, fx, fy = rnd.uniform(2, 30), rnd.uniform(2, 30), rnd.random(), rnd.random()
        t = {**fit, "shear_rad": 0.0, "scale_x_m": sx, "scale_y_m": sy}
        got, want = vi.fit_point(fit, fx * sx, fy * sy), placement_metres(t, fx, fy)
        assert abs(got[0] - want[0]) < 1e-9 and abs(got[1] - want[1]) < 1e-9
        to_m = [rnd.uniform(-0.01, 0.01) for _ in range(2)] + [rnd.uniform(-5, 5)] + \
               [rnd.uniform(-0.01, 0.01) for _ in range(2)] + [rnd.uniform(-5, 5)]
        x, y = rnd.uniform(-9000, 9000), rnd.uniform(-9000, 9000)
        a, b = vi._apply(vi.compose_fit(to_m, fit), x, y), vi.fit_point(fit, *vi._apply(to_m, x, y))
        assert abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9


def test_floor_rooms_m_is_the_expression_suggest_a_fit_had():
    flat = {**_rooms_flat(), "Hall": {"type": "poly", "points_m": [[0, 0, 1], [1, 0, 1], [1, 1, 1]]},     # no floor: main
            "Round": {"type": "circle", "floor_id": "main", "cx_m": 1, "cy_m": 1, "r_m": 1}, "Bad": "x"}
    for floor in ("main", "basement", "upper"):
        for skip in ((), {"Living", "Hall"}):
            old = {n: [p[:2] for p in (g.get("points_m") or [])] for n, g in flat.items()
                   if isinstance(g, dict) and str(g.get("floor_id") or "main") == floor and n not in skip}
            assert RP.floor_rooms_m(flat, floor, skip=skip) == old
    src = (CC / "ws_maps.py").read_text(encoding="utf-8")
    assert "RP.floor_rooms_m(mdl.room_geometry_m() or {}, floor, skip=on_it)" in src


# ── a robot map with no rooms: the floor it reached and its walls ───────────

@pytest.mark.parametrize("alpha", [180.0, 33.0, 277.0])
def test_a_robot_map_with_no_rooms_fits_by_the_floor_it_reached_at_any_turn(alpha):
    cand = _cand(alpha)
    assert cand["rooms"] == []                                          # an unsaved map: no segments
    reached = vi.reached_of(cand["png"], cand["m_per_px"])
    assert len(reached["floor"]) > 100 and len(reached["walls"]) > 100 and len(reached["outline"]) >= 4
    fit = RP.fit_to_floor({}, RP.floor_rooms_m(_rooms_flat(), "main"), reached)
    assert fit and fit["mirrored"] is False and fit["score"] >= RP.REACH_MIN
    turn = (math.degrees(fit["rotation_rad"]) - alpha + 180) % 360 - 180
    assert abs(turn) < 0.6, fit
    assert _err_m(vi.compose_fit(cand["to_m"], fit), _robot_to_world(alpha), _house_corners_mm(alpha)) < 0.1


def test_the_basement_is_not_the_floor_it_reached(p180):
    reached = vi.reached_of(p180["png"], p180["m_per_px"])
    assert RP.fit_to_floor({}, RP.floor_rooms_m(_rooms_flat(), "basement"), reached) is None
    got = vi.fit_robot_map(p180, _rooms_flat(), "basement")
    assert got["fit"] is None
    assert got["fit_needs"] == {"robot_rooms": 0, "floor_rooms": 4, "why": "other_floor", "floor_best": "main"}


def test_a_map_drawn_mirrored_for_its_calibration_is_said_and_never_offered():
    got = vi.fit_robot_map(_cand(180.0, mirror=True), _rooms_flat(), "main")
    assert got["fit"] is None and got["fit_needs"]["why"] == "mirrored"


def test_a_floor_it_fits_nowhere_on_says_so():
    flat = {**_rooms_flat(), **{n: {"type": "poly", "floor_id": "upper", "points_m": p} for n, p in
                                {"A": [[0, 0], [2, 0], [2, 2], [0, 2]], "B": [[2, 0], [4, 0], [4, 2], [2, 2]],
                                 "C": [[0, 2], [4, 2], [4, 3], [0, 3]]}.items()}}
    got = vi.fit_robot_map(_cand(180.0), {n: g for n, g in flat.items() if g["floor_id"] == "upper"}, "upper")
    assert got == {"fit": None, "fit_needs": {"robot_rooms": 0, "floor_rooms": 3, "why": "no_place", "floor_best": None}}


def test_the_picture_is_read_in_any_colours_and_a_blank_one_gives_nothing(p180):
    from PIL import ImageChops
    im = Image.open(io.BytesIO(p180["png"])).convert("RGBA")

    def where(col):                                                     # 255 where the picture is exactly col
        r, g, b, a = ImageChops.difference(im, Image.new("RGBA", im.size, col)).split()
        return ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, a)).point(lambda v: 255 if v == 0 else 0)
    dark = Image.new("RGBA", im.size, (20, 30, 40, 255))               # an opaque background, other colours
    dark.paste((110, 110, 110, 255), mask=where(FLOOR_RGBA))
    dark.paste((64, 64, 64, 255), mask=where(WALL_RGBA))
    a, b = vi.reached_of(p180["png"], p180["m_per_px"]), vi.reached_of(_png(dark), p180["m_per_px"])
    assert a["floor"] == b["floor"] and a["walls"] == b["walls"]
    assert vi.reached_of(_png(Image.new("RGBA", (200, 200), (0, 0, 0, 0))), 0.0125) is None
    assert vi.reached_of(b"not a picture", 0.0125) is None


# ── the preview shows the fit; the commit writes what was shown ─────────────

class _Fab:
    def __init__(self, flat):
        self.flat = flat
        self.calls = []
        self.data = {"floors": {}}
        for n, g in flat.items():
            self.data["floors"].setdefault(g["floor_id"], {"rooms": {}})["rooms"][n] = g

    def rooms_flat(self):
        return self.flat

    async def async_correct_room(self, *a, **kw):
        self.calls.append(a)
        return {"ok": True}


def _camera_house(monkeypatch, cand_png: bytes, cal: list, *, flat=None):
    ms, mdl, fab = _Maps([{"id": "plan", "floor_id": "main"}]), _Model(), _Fab(flat or _rooms_flat())
    h = _hass(**{DATA_MAPS: ms, DATA_MODEL: mdl, DATA_FABRIC: fab})
    st = SimpleNamespace(state="idle", attributes={"calibration_points": cal, "charger_position": {"x": 0, "y": 0},
                                                   "vacuum_position": {"x": 0, "y": 0, "a": 90}})
    h.states = SimpleNamespace(get=lambda eid: st if eid == "camera.robot_map" else None)
    monkeypatch.setattr(vi, "camera_image", AsyncMock(return_value=cand_png))
    counted: list = []
    from custom_components.padspan_ha import telemetry as T
    monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: counted.append(ev) or True)
    return h, _vstore(h), ms, mdl, fab, counted


def _link_counts(counted: list) -> list:
    return [e.split(":", 1)[1] for e in counted if e.startswith("robot_link:")]


# What RL's preview gives beyond the contract's fixtures (its note at the end of the contracts): the fit's two parts
# and its overlay, and why there is no fit and which floor fits better.
FIT_EXTRAS, NEEDS_EXTRAS = ("inside", "walls", "outline_m", "dock_m"), ("why", "floor_best")
# A camera's candidate also carries WP5's robot_rooms and robot_map_id, None allowed (contracts §4.1, §20.8); the
# fixtures are a Valetudo candidate's and the P10's, so these two are held apart.
CAMERA_KEYS = ("robot_rooms", "robot_map_id")


def _base(answer: dict) -> dict:
    out = json.loads(json.dumps(answer))
    if (out.get("read") or {}).get("read") in ("camera_attrs", "camera_png"):
        for k in CAMERA_KEYS:
            out.pop(k)                                                  # each one there
    for key, extras in (("fit", FIT_EXTRAS), ("fit_needs", NEEDS_EXTRAS)):
        if isinstance(out.get(key), dict):
            for k in extras:
                out[key].pop(k)                                         # each one there
    return out


def _fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def test_the_preview_shows_the_fit_and_the_commit_writes_it_keeping_the_rooms(monkeypatch):
    png, cal = _picture(180.0)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, png, cal)
    conn = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main")
    assert conn.error is None
    got = conn.result
    assert got["floor"] == {"id": "main", "empty": False} and got["fit_needs"] is None
    fit = got["fit"]
    assert fit["linkable"] is True and fit["matches"] == [] and len(fit["outline_m"]) >= 4
    assert math.dist(fit["dock_m"], DOCK_W) < 0.1
    # The fit is fit_to_floor's own, on the floor's rooms (one matcher).
    direct = RP.fit_to_floor({}, RP.floor_rooms_m(_rooms_flat(), "main"), vi.reached_of(png, vs.preview["m_per_px"]))
    assert {k: fit[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad", "score")} == \
           {k: direct[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad", "score")}
    assert _link_counts(counted) == ["fit_shown"] and ms.added == [] and fab.calls == []     # a preview writes nothing
    to_m, fp = vs.preview["to_m"], vs.preview.get("footprint")
    _same_tree(_base(got), _fixture("preview_fit.json"))
    _same_tree(_base(got), _fixture("preview_fit_floor.json"))           # the P10's shape: no rooms, a robot

    # keep_rooms on a floor that has rooms, include_rooms left at its default: no floor_not_empty, no room added.
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", name="Robot vacuum map", keep_rooms=True,
                 vacuum_entity="vacuum.robot")
    assert conn.error is None, conn.error
    assert conn.result == {"ok": True, "map": ms.added[0], "rooms_added": [], "rooms_skipped": [], "linkable": True,
                           "kept_rooms": True, "relinked": False, "old_map_id": None}
    assert fab.calls == []
    t = mdl.data["map_transforms"]["new0"]
    assert (t["origin_x_m"], t["origin_y_m"], t["rotation_rad"]) == (fit["origin_x_m"], fit["origin_y_m"], fit["rotation_rad"])
    lk = vs.data["link"]
    assert lk["to_m"] == vi.compose_fit(to_m, fit)
    assert _err_m(lk["to_m"], _robot_to_world(180.0), _house_corners_mm(180.0)) < 0.1
    assert lk["kept_rooms"] is True and lk["enabled"] is False and lk["vacuum_entity"] == "vacuum.robot"
    assert lk["fit"] == {k: fit[k] for k in ("origin_x_m", "origin_y_m", "rotation_rad", "score")} and lk["room_match"] == []
    assert (lk["read"], lk["ref"], lk["format"]) == ("camera_attrs", "camera.robot_map", "attrs")
    assert math.dist((lk["dock"]["x_m"], lk["dock"]["y_m"]), DOCK_W) < 0.1 and "x_frac" in lk["dock"]
    assert "robot_rooms" not in lk and "robot_map_id" not in lk
    # WP5's note 8: the floor the robot had reached at this preview goes with the new link (its frame check's own).
    assert lk["footprint"] == fp and isinstance(fp, dict)
    assert vs.preview is None and _link_counts(counted) == ["fit_shown", "linked"]
    # The robot's spot reads through the new link, in world metres.
    assert math.dist(vi._apply(lk["to_m"], 0, 0), DOCK_W) < 0.1
    # The Mapping block reads the link whole (vacuum_status): RL's keys, as the UI lane's fixture has them; the
    # robot's map id comes with the Dreame driver (WP5), its dock's pose with the link's fingerprint (2026-11-30).
    assert lk["dock_pose"] == {"x": 0.0, "y": 0.0, "a": None}          # this camera's charger: no heading
    want = _fixture("vacuum_status_linked.json")["link"]
    _same_tree({k: v for k, v in json.loads(json.dumps(lk)).items() if k not in ("footprint", "dock_pose")},
               {k: v for k, v in want.items() if k != "robot_map_id"}, "link")

    # Linked again: the earlier map stays, the link keeps being on and its vacuum entity.
    lk["enabled"] = True
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main").error is None
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", keep_rooms=True, vacuum_entity="vacuum.other")
    assert conn.error is None
    assert conn.result["relinked"] is True and conn.result["old_map_id"] == "new0"
    assert [m["id"] for m in ms.data["maps"]] == ["plan", "new0", "new1"]                    # nothing deleted
    assert vs.data["link"]["enabled"] is True and vs.data["link"]["vacuum_entity"] == "vacuum.robot"
    assert _link_counts(counted) == ["fit_shown", "linked", "fit_shown", "relinked"]
    _same_tree(json.loads(json.dumps(conn.result)), _fixture("commit_relinked.json"))


def test_a_link_made_again_from_a_map_picture_is_off(monkeypatch):
    # Roborock Custom Map's image (calibration_points and rooms, never vacuum_position: rcm/image.py:478-482) never says
    # where the robot is. Linked again from it, a link that was on goes off: no 10 s read looking for a place that never
    # comes, and the Mapping block (no live box for an image) and its walker box show it as it is (review 2026-12-06).
    png, cal = _picture(180.0)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, png, cal)
    states = {"camera.robot_map": h.states.get("camera.robot_map"),
              "image.robot_map_custom": SimpleNamespace(state="2026-12-06T10:00:00+00:00",
                                                        attributes={"calibration_points": cal})}
    h.states = SimpleNamespace(get=states.get)
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main").error is None
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", keep_rooms=True, vacuum_entity="vacuum.robot")
    assert conn.error is None, conn.error
    vs.data["link"]["enabled"] = True                                   # its place shown live, from the camera
    assert vs.link_on()
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="image.robot_map_custom", floor_id="main").error is None
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", keep_rooms=True)
    assert conn.error is None and conn.result["relinked"] is True, conn.error
    lk = vs.data["link"]
    assert (lk["read"], lk["ref"]) == ("camera_attrs", "image.robot_map_custom")
    assert lk["enabled"] is False and not vs.link_on() and lk["vacuum_entity"] == "vacuum.robot"


def test_a_floor_another_fits_better_is_not_offered_and_its_commit_writes_nothing(monkeypatch):
    png, cal = _picture(180.0)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, png, cal)
    got = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="basement").result
    assert got["fit"] is None and got["fit_needs"]["why"] == "other_floor" and got["fit_needs"]["floor_best"] == "main"
    assert _link_counts(counted) == ["fit_other_floor"]
    _same_tree(_base(got), _fixture("preview_no_fit.json"))
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="basement", keep_rooms=True)
    assert conn.error[0] == "no_fit" and ms.added == [] and vs.data["link"] is None and mdl.data["map_transforms"] == {}


def test_keep_rooms_refuses_another_floor_and_a_pasted_map_before_writing(monkeypatch):
    png, cal = _picture(180.0)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, png, cal)
    shown = {"fit": {"origin_x_m": 1.0, "origin_y_m": 2.0, "rotation_rad": 0.5, "score": 0.7, "inside": 0.9, "walls": 0.5,
                     "matches": [], "outline_m": [], "dock_m": None}, "fit_needs": None}
    monkeypatch.setattr(vi, "fit_robot_map", lambda cand, flat, floor: json.loads(json.dumps(shown)))
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main").error is None
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="basement", keep_rooms=True)          # shown for main
    assert conn.error[0] == "no_fit"
    vmap = _house()
    got = _call(wsv.ws_vacuum_import_preview, h, json_text=json.dumps(vmap), floor_id="main").result
    assert got["fit"]["linkable"] is False                              # a pasted file never links
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", keep_rooms=True)
    assert conn.error[0] == "no_link" and "file" in conn.error[1]
    assert ms.added == [] and vs.data["link"] is None and mdl.data["map_transforms"] == {}
    # Without floor_id, or onto an empty floor, the preview is as it was: no floor, no fit.
    got = _call(wsv.ws_vacuum_import_preview, h, json_text=json.dumps(vmap)).result
    assert not {"floor", "fit", "fit_needs"} & set(got)
    got = _call(wsv.ws_vacuum_import_preview, h, json_text=json.dumps(vmap), floor_id="upper").result
    assert got["floor"] == {"id": "upper", "empty": True} and "fit" not in got


def test_an_administrator_moves_the_fit_or_places_the_map_by_hand(monkeypatch):
    png, cal = _picture(180.0)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, png, cal)
    shown = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main").result["fit"]
    to_m = vs.preview["to_m"]
    moved = {"origin_x_m": shown["origin_x_m"] + 0.3, "origin_y_m": shown["origin_y_m"], "rotation_rad": shown["rotation_rad"]}
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="main", keep_rooms=True, fit=moved)
    assert conn.error is None, conn.error
    lk = vs.data["link"]
    assert lk["to_m"] == vi.compose_fit(to_m, moved) and lk["fit"] == {**moved, "score": None, "adjusted": True}
    assert {k: mdl.data["map_transforms"]["new0"][k] for k in moved} == moved
    assert _link_counts(counted) == ["fit_shown", "linked", "adjusted"]
    # With no fit of its own (another floor fits better), placed by hand on the floor it was read for.
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="basement").result["fit"] is None
    by_hand = {"origin_x_m": 1.0, "origin_y_m": 2.0, "rotation_rad": 0.0}
    conn = _call(wsv.ws_vacuum_import_commit, h, floor_id="basement", keep_rooms=True, fit=by_hand)
    assert conn.error is None and conn.result["relinked"] is True and vs.data["link"]["floor_id"] == "basement"
    # A placement for another floor than the one read, or onto an empty floor: no_fit, nothing written.
    n = len(ms.added)
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main").error is None
    assert _call(wsv.ws_vacuum_import_commit, h, floor_id="basement", keep_rooms=True, fit=by_hand).error[0] == "no_fit"
    assert _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="upper").error is None
    assert _call(wsv.ws_vacuum_import_commit, h, floor_id="upper", keep_rooms=True, fit=by_hand).error[0] == "no_fit"
    assert len(ms.added) == n


def test_a_placement_sent_is_three_finite_numbers_in_range():
    import voluptuous as vol
    schema = next(vol.Schema(v) for k, v in wsv.ws_vacuum_import_commit.ws_schema.items() if str(getattr(k, "schema", k)) == "fit")
    assert schema({"origin_x_m": "1.5", "origin_y_m": -2, "rotation_rad": 3.14}) == {"origin_x_m": 1.5, "origin_y_m": -2.0,
                                                                                     "rotation_rad": 3.14}
    for bad in ({"origin_x_m": float("nan"), "origin_y_m": 0, "rotation_rad": 0},
                {"origin_x_m": float("inf"), "origin_y_m": 0, "rotation_rad": 0},
                {"origin_x_m": 1001, "origin_y_m": 0, "rotation_rad": 0}, {"origin_x_m": 0, "origin_y_m": 0, "rotation_rad": 7},
                {"origin_x_m": 0, "origin_y_m": 0}, {"origin_x_m": 0, "origin_y_m": 0, "rotation_rad": 0, "score": 1}):
        with pytest.raises(vol.Invalid):
            schema(bad)


def test_a_valetudo_map_gives_each_room_its_segment_id():
    cand = vi.parse_valetudo(_house())
    assert [(r["name"], r["segment_id"]) for r in cand["rooms"]] == [("Kitchen", "1"), ("Hall", "2"), ("Closet", "3"),
                                                                    ("Pantry", "4")]


# ── the frame, before every clean ───────────────────────────────────────────

def _remapped(alpha_deg: float, turn_deg: float = 0.0, shift_mm=(0.0, 0.0), dock_mm=(0, 0)) -> dict:
    """The same house mapped again in a new frame: the robot's units turned turn_deg about its dock and shifted."""
    png, cal = _picture(alpha_deg)
    c, s = math.cos(math.radians(turn_deg)), math.sin(math.radians(turn_deg))
    old = vi._solve_affine([((p["vacuum"]["x"], p["vacuum"]["y"]), (p["map"]["x"], p["map"]["y"])) for p in cal])
    new = []
    for vx, vy in ((0, 0), (1000, 0), (0, 1000)):
        ox, oy = vx - shift_mm[0], vy - shift_mm[1]
        new.append({"vacuum": {"x": vx, "y": vy}, "map": dict(zip("xy", vi._apply(old, c * ox + s * oy, -s * ox + c * oy)))})
    return vi.parse_calibrated_camera({"calibration_points": new, "charger_position": dict(zip("xy", dock_mm))}, png)


def _kept_link(alpha_deg: float = 180.0) -> dict:
    to_w = _robot_to_world(alpha_deg)
    return {"enabled": True, "map_id": "m1", "floor_id": "main", "to_m": to_w, "read": "camera_attrs",
            "ref": "camera.robot_map", "format": "attrs", "dock": {"x_m": DOCK_W[0], "y_m": DOCK_W[1]},
            "kept_rooms": True, "fit": {"origin_x_m": 0, "origin_y_m": 0, "rotation_rad": 0, "score": 0.7}, "room_match": []}


@pytest.mark.parametrize("change,want", [
    ({}, None),
    ({"turn_deg": 90.0}, "map_changed"),                                # the frame turned about an unchanged dock
    ({"turn_deg": 8.0}, "map_changed"),                                 # its far corner 1.1 m off (FRAME_MOVED_M 0.5)
    ({"shift_mm": (900.0, 0.0)}, "map_changed"),
    ({"dock_mm": (800, 0)}, "map_changed"),                            # the dock is off the link's
], ids=["same", "turned-90", "turned-8", "shifted", "dock-moved"])
def test_a_map_made_again_in_another_frame_is_caught(change, want):
    house = RP.floor_rooms_m(_rooms_flat(), "main")
    assert vr.frame_check(_kept_link(), _remapped(180.0, **change), house) == want


def test_a_picture_that_says_too_little_is_not_a_known_frame(p180):
    blank = {**p180, "png": _png(Image.new("RGBA", (300, 300), (0, 0, 0, 0)))}
    assert vr.frame_check(_kept_link(), blank, RP.floor_rooms_m(_rooms_flat(), "main")) == "map_unknown"
    assert vr.frame_check(_kept_link(), p180, {}) == "map_unknown"


def test_frame_moved_reads_the_camera_only_for_a_kept_link(monkeypatch):
    png, cal = _picture(180.0)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, png, cal)
    lk = _kept_link()
    assert asyncio.run(vr.frame_moved(h, lk)) is None
    assert vi.camera_image.await_count == 1
    assert asyncio.run(vr.frame_moved(h, {**lk, "kept_rooms": False})) is None
    assert asyncio.run(vr.frame_moved(h, None)) is None
    assert vi.camera_image.await_count == 1                             # any other link reads nothing
    assert asyncio.run(vr.frame_moved(h, {**lk, "to_m": _turn_about(lk["to_m"], 90.0, DOCK_W)})) == "map_changed"
    monkeypatch.setattr(vi, "camera_image", AsyncMock(side_effect=RuntimeError("camera gone")))
    assert asyncio.run(vr.frame_moved(h, lk)) == "map_unknown"         # not known: nothing is sent on it


# ── a run on a kept link: the frame first, then PadSpan's room names ────────

def _turn_about(to_m: list[float], deg: float, about) -> list[float]:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    a = to_m
    return [c * a[0] - s * a[3], c * a[1] - s * a[4], c * (a[2] - about[0]) - s * (a[5] - about[1]) + about[0],
            s * a[0] + c * a[3], s * a[1] + c * a[4], s * (a[2] - about[0]) + c * (a[5] - about[1]) + about[1]]


def _rest_kept(monkeypatch, rob):
    """A robot running Valetudo, linked onto a floor whose rooms PadSpan already had, under its own names."""
    h, vs, cal, _ = _house_with(monkeypatch, rob)
    fit = {"origin_x_m": 20.0, "origin_y_m": 5.0, "rotation_rad": math.pi / 2}
    to_m = vi.compose_fit([0.01, 0, 0, 0, 0.01, 0], fit)                # the robot's cm to the floor's metres
    names = {"Kitchen": "Cuisine", "Hall": "Hallway", "Closet": "Cupboard", "Pantry": "Larder"}
    flat = {}
    for lay in _house()["layers"]:
        if lay["type"] == "segment":
            px = vi._layer_pixels(lay)
            x0, x1 = min(p[0] for p in px) * PS, (max(p[0] for p in px) + 1) * PS
            y0, y1 = min(p[1] for p in px) * PS, (max(p[1] for p in px) + 1) * PS
            flat[names[lay["metaData"]["name"]]] = {
                "type": "poly", "floor_id": "main",
                "points_m": [list(vi._apply(to_m, x, y)) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]}
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: flat)
    dock = vi._apply(to_m, 150 * PS, 70 * PS)
    vs.data["link"].update(to_m=to_m, dock={"x_m": dock[0], "y_m": dock[1]}, kept_rooms=True,
                           fit={**fit, "score": 0.8},
                           room_match=[{"segment_id": str(i + 1), "robot_name": n, "room": names[n]}
                                       for i, n in enumerate(("Kitchen", "Hall", "Closet", "Pantry"))])
    return h, vs, dock


def test_a_run_on_a_kept_link_checks_the_frame_and_says_padspans_rooms(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, dock = _rest_kept(monkeypatch, rob)
    conn, _ = asyncio.run(_start_and_wait(h))
    assert conn.error is None, conn.error
    run = vs.data["runs"][-1]
    assert set(run["rooms"]) == {"Cuisine", "Hallway", "Larder"} and run["small"] == ["Cupboard"]
    assert rob.sent(vr.GOTO_PATH)
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert st["map_check"] is None and st["link"]["kept_rooms"] is True
    assert set(st["rooms"]) == {"Cuisine", "Hallway", "Larder"}
    # One room by PadSpan's name.
    conn, _ = asyncio.run(_start_and_wait(h, "Larder"))
    assert conn.error is None and vs.data["runs"][-1]["rooms"] == ["Larder"]


def test_a_kept_link_whose_robot_mapped_again_turned_about_its_dock_is_refused(monkeypatch, fast):
    rob = _Valetudo()
    h, vs, dock = _rest_kept(monkeypatch, rob)
    vs.data["link"]["to_m"] = _turn_about(vs.data["link"]["to_m"], 90.0, dock)   # its dock rule alone can't tell
    assert vr.map_check(vs.data["link"], rob.vmap) is None
    counted: list = []
    from custom_components.padspan_ha import telemetry as T
    monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: counted.append(ev) or True)
    conn, _ = asyncio.run(_start_and_wait(h))
    assert conn.error[0] == "map_changed" and rob.sent(vr.GOTO_PATH) == []
    assert [p for _, p, _ in rob.log] == [vr.ATTRS_PATH, vr.MAP_PATH]        # nothing more asked of the robot
    assert "robot_link:frame_moved" in counted
    st = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert st["map_check"] == "map_changed"                             # the card offers the re-fit (§22.7)


def test_padspans_room_names_on_a_kept_link():
    lk = {"floor_id": "main", "to_m": [1, 0, 0, 0, 1, 0],
          "room_match": [{"segment_id": "3", "robot_name": "Closet", "room": "Cupboard"},
                         {"segment_id": "9", "robot_name": "Shed", "room": ""}]}
    sq = lambda x0, y0, x1, y1: {"type": "poly", "floor_id": "main", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}  # noqa: E731
    flat = {"Cuisine": sq(0, 0, 4, 4), "Hallway": sq(4, 0, 8, 4), "Cupboard": sq(0, 4, 1, 5), "Garage": sq(9, 9, 12, 12),
            "Attic": {**sq(0, 0, 9, 9), "floor_id": "upper"}}
    plan = {"spots": [{"room": "Kitchen", "x": 1, "y": 1}, {"room": "Kitchen", "x": 4.5, "y": 1},    # lands in Hallway
                      {"room": "Hall", "x": 6, "y": 2}, {"room": "Nowhere", "x": 20, "y": 20}],
            "rooms": ["Kitchen", "Hall", "Nowhere"], "small": ["Closet", "Shed", "Garage"]}
    got = vr.padspan_rooms(plan, lk, flat, None)
    assert [s["room"] for s in got["spots"]] == ["Cuisine", "Hallway", "Hallway"] and got["rooms"] == ["Cuisine", "Hallway"]
    # Cupboard by the robot's name for it; Garage is a small room the plan made on PadSpan's own rooms; the robot's
    # Shed is in no PadSpan room, and the Attic is on another floor: never listed.
    assert got["small"] == ["Cupboard", "Garage"]
    one = vr.padspan_rooms(plan, lk, flat, "Hallway")
    assert [s["room"] for s in one["spots"]] == ["Hallway", "Hallway"] and one["rooms"] == ["Hallway"] and one["small"] == []
    assert vr.padspan_rooms(plan, lk, flat, "Cupboard")["small"] == ["Cupboard"]


# ── counters ────────────────────────────────────────────────────────────────

_EVENT_SITE = re.compile(r'count_event(?:_daily)?\([^,()]*,\s*"(robot_link):([a-z0-9_]+)"')


def test_every_link_word_has_one_literal_site_and_is_a_count_only():
    from custom_components.padspan_ha import telemetry as T
    found: list = []
    for path in sorted(CC.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        found += [w for _, w in _EVENT_SITE.findall(src)]
        assert not re.search(r'count_event(?:_daily)?\([^)]*[(,]\s*f"', src), path.name
    assert sorted(found) == sorted(T.ROBOT_LINK_WORDS) and len(set(found)) == len(found)
    for w in T.ROBOT_LINK_WORDS:
        assert T.event_allowed(f"robot_link:{w}")
    assert not T.event_allowed("robot_link:Kitchen") and not T.event_allowed("robot_link:main")
    tel = (CC / "telemetry.py").read_text(encoding="utf-8").lower()
    assert "bssid" not in tel.replace("never an ssid or bssid", "") and "robot_ip" not in tel


# ── the owner's P10 on his main floor (read from outside the repository) ────

_ALIGN = Path(os.environ.get("PADSPAN_P10_ALIGN") or Path(tempfile.gettempdir()) / "claude" / "shades" / "p10align")
_P10 = [-0.001, 0.0, 7.12, 0.0, 0.001, -6.27]                         # p10align/final.json: 180°, not mirrored


def _inputs() -> dict:
    p = _ALIGN / "inputs.json"
    if not p.is_file():
        pytest.skip("the owner's P10 alignment is not on this machine")
    return json.loads(p.read_text(encoding="utf-8"))


def _owners_rooms(d: dict) -> dict:
    return {f"{f['id']}/{r['name']}": {"type": "poly", "floor_id": f["id"], "points_m": r["points_m"]}
            for f in d["padspan"]["floors"] for r in f["rooms"] if r.get("type") == "poly" and r.get("points_m")}


def _npy(zf: zipfile.ZipFile, name: str) -> tuple[tuple[int, int], bytes]:
    """A uint8 array from an .npz, read without numpy: (shape, its bytes, row by row)."""
    raw = zf.read(name + ".npy")
    assert raw[:6] == b"\x93NUMPY"
    hl = int.from_bytes(raw[8:10], "little") if raw[6] == 1 else int.from_bytes(raw[8:12], "little")
    start = 10 + hl if raw[6] == 1 else 12 + hl
    head = ast.literal_eval(raw[start - hl:start].decode("latin1"))
    assert head["descr"] in ("|u1", "<u1") and not head["fortran_order"]
    return tuple(head["shape"]), raw[start:]


def _footprint(d: dict) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = d["robot_map"]["footprint_bbox_robot_mm"]
    return [(x, y) for x in (x0, (x0 + x1) / 2, x1) for y in (y0, (y0 + y1) / 2, y1)] + [(0.0, 0.0)]


def test_the_owners_p10_grid_fits_his_main_floor_and_not_the_basement():
    """robot_grid.npz: the P10's map picture cleaned into 50 mm cells (1 floor reached, 2 wall, 4 clutter)."""
    d = _inputs()
    p = _ALIGN / "robot_grid.npz"
    if not p.is_file():
        pytest.skip("the owner's P10 grid is not on this machine")
    with zipfile.ZipFile(p) as zf:
        (rows, cols), grid = _npy(zf, "grid")
    cell = 0.05
    at = lambda r, c: grid[r * cols + c]  # noqa: E731
    floor, walls, edge = [], [], set()
    for r in range(0, rows - 5, 6):                                     # 0.3 m blocks, most of them reached
        for c in range(0, cols - 5, 6):
            if sum(at(r + i, c + j) in (1, 2, 4) for i in range(6) for j in range(6)) >= 18:
                floor.append(((c + 3) * cell, (r + 3) * cell))
    for r in range(0, rows - 1, 2):                                     # 0.1 m blocks with a wall in them
        for c in range(0, cols - 1, 2):
            cells = [at(r + i, c + j) for i in range(2) for j in range(2)]
            if 2 in cells:
                walls.append(((c + 1) * cell, (r + 1) * cell))
            if sum(v in (1, 2, 4) for v in cells) >= 2:
                edge.add((c // 2, r // 2))
    ring = [(x * 0.1, y * 0.1) for x, y in vi._outline(edge)]
    reached = {"floor": floor, "walls": walls, "edges": [(ring[i - 1], ring[i]) for i in range(len(ring))]}
    flat = _owners_rooms(d)
    fit = RP.fit_to_floor({}, RP.floor_rooms_m(flat, "main"), reached)
    assert fit and fit["mirrored"] is False
    assert abs(math.degrees(fit["rotation_rad"]) - 180.0) < 1.0, fit
    # The grid's frame is the picture's: robot mm to its metres by the calibration (12.5 mm a pixel, y up).
    pairs = [((q["vacuum"]["x"], q["vacuum"]["y"]), (q["map"]["x"], q["map"]["y"])) for q in d["robot_map"]["calibration_points"]]
    to_m = [v * 0.0125 for v in vi._solve_affine(pairs)]
    assert _err_m(vi.compose_fit(to_m, fit), _P10, _footprint(d)) < 0.2
    assert RP.fit_to_floor({}, RP.floor_rooms_m(flat, "basement"), reached) is None


def test_the_owners_p10_picture_links_to_his_main_floor_through_the_import(monkeypatch):
    d = _inputs()
    pic = Path(d["robot_map"]["picture"])
    if not pic.is_file():
        pytest.skip("the owner's P10 map picture is not on this machine")
    flat = _owners_rooms(d)
    h, vs, ms, mdl, fab, counted = _camera_house(monkeypatch, pic.read_bytes(), d["robot_map"]["calibration_points"],
                                                 flat=flat)
    got = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="basement").result
    assert got["fit"] is None and got["fit_needs"]["why"] == "other_floor" and got["fit_needs"]["floor_best"] == "main"
    got = _call(wsv.ws_vacuum_import_preview, h, entity_id="camera.robot_map", floor_id="main").result
    fit = got["fit"]
    assert fit and abs(math.degrees(fit["rotation_rad"]) - 180.0) < 1.0
    assert _call(wsv.ws_vacuum_import_commit, h, floor_id="main", keep_rooms=True).error is None
    lk = vs.data["link"]
    assert _err_m(lk["to_m"], _P10, _footprint(d)) < 0.2
    # Its next map, in the same frame, keeps the link; one turned 5° about the dock does not.
    house = RP.floor_rooms_m(flat, "main")
    same = vi.parse_calibrated_camera({"calibration_points": d["robot_map"]["calibration_points"]}, pic.read_bytes())
    assert vr.frame_check(lk, same, house) is None
    turned = _turn_about(lk["to_m"], 5.0, vi._apply(lk["to_m"], 0, 0))
    assert vr.frame_check({**lk, "to_m": turned}, same, house) == "map_changed"


def test_a_camera_map_with_no_rooms_has_no_note_about_its_rooms():
    """The owner's P10 (an unsaved map, no rooms) showed "Rooms from this camera are rectangles" over 0 rooms
    (2026-11-29); a camera with rooms still says it."""
    png, cal = _picture(180.0)
    assert vi.parse_calibrated_camera({"calibration_points": cal}, png)["warnings"] == []
    roomed = vi.parse_calibrated_camera({"calibration_points": cal,
                                         "rooms": {"1": {"x0": 0, "y0": 0, "x1": 2000, "y1": 2000, "name": "Hall"}}}, png)
    assert [r["name"] for r in roomed["rooms"]] == ["Hall"]
    assert roomed["warnings"] == ["Rooms from this camera are rectangles (its rooms attribute is bounding boxes only)"]
