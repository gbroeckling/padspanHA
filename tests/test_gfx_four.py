# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The owner's four graphics pieces and the robot's floors (2026-12-13): tests/js/gfx_four.mjs for the views, and the
server's part here (the floor read's answers, the robot's floor types, photos and carpets, the 3D file's floor colour,
the report's words)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import house3d_store as HS
from custom_components.padspan_ha import robot_floors as RFL
from custom_components.padspan_ha import robot_furnish as RF
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_house3d_photo as P

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "gfx_four.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=240)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["tone:", "gloss:", "doors:", "robot:", "seats:", "walk:", "still:", "floor:"])
def test_each_part_runs_and_passes(run, prefix) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)


def test_stronger_contrast_is_each_houses_own_to_turn_on() -> None:
    """The owner's pick of 2026-12-13 was drawn in every house without Showcase (48 of the 50 houses with the 3D house in
    the opt-in reports, 2026-12-14). Now a tick of its own, off unless the house turns it on: the view makes the tone
    mapping only with it, and lets it go when it is unticked."""
    from unittest.mock import MagicMock

    from custom_components.padspan_ha import ws_settings as WS
    from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    from tests.test_telemetry import _hass as _house_hass
    import asyncio
    assert DEFAULT_SETTINGS["atlas_3d_contrast"] is False
    h, conn = _house_hass(), MagicMock()
    for want in (True, False):
        asyncio.run(WS.ws_settings_set(h, conn, {"id": 1, "atlas_3d_contrast": want}))
        assert not conn.send_error.called and h.data[DOMAIN][DATA_SETTINGS].data["atlas_3d_contrast"] is want
        assert conn.send_result.call_args[0][1]["settings"]["atlas_3d_contrast"] is want
    la = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    assert "const want = contrast && !!TONE && !!renderer && !studio &&" in la and "let contrast = false;" in la
    assert "contrast = p.contrast3d === true; requestRender();" in la
    assert "contrast3d: h3.settings.atlas_3d_contrast === true," in (_VIEWS / "lights_map.js").read_text(encoding="utf-8")
    assert "atlas_3d_contrast: s.atlas_3d_contrast," in (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert 'tick("atlas_3d_contrast", t("Stronger contrast"), settings.atlas_3d_contrast === true,' in (
        _VIEWS / "settings.js").read_text(encoding="utf-8")


def test_a_floor_read_from_any_ai_ends_the_same_way() -> None:
    """Structured or in its own words, a cloud model's or a small local one's: a material from the list and a colour."""
    assert P.parse("floor", None, {"material": "tile", "colour": "#D8D2C8"}) == {
        "ok": True, "target": "floor", "floor": "tile", "colour": "#d8d2c8", "what": None}
    light = P.parse("floor", None, {"material": "wood", "colour": "#c9a77c", "what_it_is": "light oak boards"})
    dark = P.parse("floor", None, {"material": "wood", "colour": "#5a3a22"})
    assert light["floor"] == "light_wood" and light["what"] == "light oak boards" and dark["floor"] == "wood"
    # Its own words, no fields: the words decide, the colour is found in the text.
    words = P.parse("floor", None, "It looks like grey porcelain tile, about #8a8c8e.")
    assert words["ok"] and words["floor"] == "tile" and words["colour"] == "#8a8c8e"
    assert P.parse("floor", None, {"material": "laminate"})["floor"] == "wood"
    assert P.parse("floor", None, {"what_it_is": "beige carpet", "colour": "nope"}) == {
        "ok": True, "target": "floor", "floor": "carpet", "colour": None, "what": "beige carpet"}
    assert P.parse("floor", None, {"material": "lava"})["ok"] is False and P.parse("floor", None, None)["ok"] is False
    instr, structure = P.request("floor", None)
    assert "floor" in instr and set(structure) == {"material", "colour", "what_it_is"} and "floor" in P.TARGETS
    # Every material it can answer is one the 3D file keeps.
    words_out = {m for _w, m in P.FLOOR_WORDS} | {"light_wood"}
    assert words_out <= set(HS.FLOOR_MATERIALS)


def test_the_robots_floor_types_photos_and_carpets() -> None:
    to_m = [0.001, 0.0, 0.0, 0.0, 0.001, 0.0]
    rooms = [{"name": "Kitchen", "pts": [[0, 0], [4, 0], [4, 4], [0, 4]], "indoor": True},
             {"name": "Den", "pts": [[4, 0], [8, 0], [8, 4], [4, 4]], "indoor": True}]
    attrs = {"rooms": {"1": {"x": 2000, "y": 2000, "floor_material": "Tile"}, "2": {"x": 6000, "y": 2000, "floor_material": "Wood"},
                       "3": {"x": 20000, "y": 2000, "floor_material": "Wood"}, "4": {"x": 2500, "y": 2500, "floor_material": "None"}},
             "obstacle_picture": {f"{i}: Shoe": f"/api/camera_map_obstacle_proxy/camera.r?token=t&index={i}&v=1" for i in range(1, 6)},
             "obstacles": {"1": {"x": 1000, "y": 1000}, "2": {"x": 1500, "y": 1500}, "3": {"x": 2000, "y": 1000},
                           "4": {"x": 5000, "y": 1000}, "5": {"x": 30000, "y": 1000}},
             "detected_carpets": [{"x0": 4500, "y0": 500, "x1": 6500, "y1": 500, "x2": 6500, "y2": 1700, "x3": 4500, "y3": 1700},
                                  {"x0": 500, "y0": 500, "x1": 1500, "y1": 500, "x2": 1500, "y2": 1500, "x3": 500, "y3": 1500}],
             "deleted_carpets": [{"x0": 400, "y0": 400, "x1": 1600, "y1": 400, "x2": 1600, "y2": 1600, "x3": 400, "y3": 1600}]}
    assert RFL.floor_types(attrs, to_m, rooms) == {"Kitchen": "tile", "Den": "wood"}
    shots = RFL.stills_of(attrs, to_m, rooms)
    assert [s["room"] for s in shots] == ["Kitchen", "Kitchen", "Den"] and [s["index"] for s in shots] == ["1", "2", "4"]
    assert RFL.merged([{"room": "Den", "floor": "wood", "colour": "#806040"}, {"room": "Den", "floor": "wood", "colour": "#a08060"},
                       {"room": "Den", "floor": "tile", "colour": "#ffffff"}]) == {"Den": {"floor": "wood", "colour": "#a08060", "n": 3}}
    named, _legs = RF.robot_named(attrs, to_m)
    rugs = [n for n in named if n["kind"] == "rug"]
    assert len(rugs) == 1 and abs(rugs[0]["corners"][0][0] - 4.5) < 1e-9, "the deleted carpet is left out"
    assert "rug" in RF.PLAIN_KINDS and "rug" in T.HOUSE3D_ROBOT_KINDS


def test_the_3d_file_keeps_a_floor_colour() -> None:
    owned, out, _ = HS._room_finish_entry("Den", {"floor": "tile", "floor_colour": "#AABBCC"})
    assert out == {"floor": "tile", "floor_colour": "#aabbcc"} and "floor_colour" in owned
    with pytest.raises(HS.EditError):
        HS._room_finish_entry("Den", {"floor_colour": "beige"})


def test_the_reports_new_words() -> None:
    for w in ("house3d_finish:photo", "house3d_finish:robot", "house3d_robot:openings", "photo_subject:floor", "house3d_robot:picked:rug"):
        assert w in T.HOUSE3D_EVENTS or w in T.PHOTO_EVENTS, w
    fin = (_VIEWS / "live_aboard_finish.js").read_text(encoding="utf-8")
    assert '"outside", "photo", "robot"].map(w => `house3d_finish:${w}`)' in fin


def test_the_floor_reads_go_through_the_houses_own_ai_task() -> None:
    """Never a model of PadSpan's own: the photo and the robot's photos are read by the AI Task chosen in Settings → AI."""
    src = (_ROOT / "custom_components" / "padspan_ha" / "robot_floors.py").read_text(encoding="utf-8")
    assert "P.ai_task(hass, with_backup=True)" in src and "P.ask_ai(hass, ai," in src
    # The robot's photos come from its integration's own camera: PadSpan fetches no address for them.
    assert 'getattr(ent, "obstacle_image", None)' in src and "aiohttp" not in src and "get_url" not in src
    for bad in ("ollama", "openai", "anthropic", "gemini", "11434", "192.168."):
        assert bad not in src.lower(), bad
    fur = (_VIEWS / "live_aboard_furnish.js").read_text(encoding="utf-8")
    assert 'type: "padspan_ha/house3d_from_photo", target: "floor"' in fur and 'type: "padspan_ha/house3d_robot_floors"' in fur


def test_a_robot_photo_is_asked_of_its_cameras_own_method() -> None:
    import asyncio
    from types import SimpleNamespace

    calls = []

    async def obstacle_image(index, box, crop, color):
        calls.append((index, box, crop, color))
        return b"\xff\xd8jpeg", "obj.jpg"

    cam = SimpleNamespace(obstacle_image=obstacle_image)
    hass = SimpleNamespace(data={"camera": SimpleNamespace(get_entity=lambda eid: cam if eid == "camera.r" else None)})
    assert asyncio.run(RFL._still_bytes(hass, "camera.r", "3")) == b"\xff\xd8jpeg"
    assert calls == [("3", False, False, None)], "the whole picture: no box drawn round what it found, not cropped"
    assert asyncio.run(RFL._still_bytes(hass, "camera.other", "3")) is None
    assert asyncio.run(RFL._still_bytes(SimpleNamespace(data={}), "camera.r", "3")) is None


def _robot_ws(monkeypatch, *, ai_ready=True, photos=True, answers=None, fail=None):
    """robot_floors' command against a stand-in house: a linked robot whose camera lists two obstacle photos in the
    Kitchen and one in the Den, the AI Task chosen, its answers (or an error) given."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    rooms = [{"name": "Kitchen", "pts": [[0, 0], [4, 0], [4, 4], [0, 4]], "indoor": True},
             {"name": "Den", "pts": [[4, 0], [8, 0], [8, 4], [4, 4]], "indoor": True}]
    attrs = {"rooms": {"1": {"x": 2000, "y": 2000, "floor_material": "Tile"}, "2": {"x": 6000, "y": 2000, "floor_material": 2}}}
    if photos:
        attrs["obstacle_picture"] = {f"{i}: Sock": f"/api/camera_map_obstacle_proxy/camera.r?token=t&index={i}&v=1" for i in (1, 2, 3)}
        attrs["obstacles"] = {"1": {"x": 1000, "y": 1000}, "2": {"x": 2000, "y": 2000}, "3": {"x": 6000, "y": 1000}}
    vs = SimpleNamespace(data={"link": {"read": "camera_attrs", "ref": "camera.r", "floor_id": "main", "to_m": [0.001, 0, 0, 0, 0.001, 0]}})
    hass = SimpleNamespace(data={}, states=SimpleNamespace(get=lambda eid: SimpleNamespace(attributes=attrs) if eid == "camera.r" else None))
    monkeypatch.setattr(RF, "_stores", lambda h: [vs])
    monkeypatch.setattr(RF, "rooms_for", lambda h, fid: rooms)
    monkeypatch.setattr(P, "ai_task", lambda h, with_backup=False: {"ready": ai_ready, "ai_task": "ai_task.cloud", "name": "Cloud AI", "local": False}
                        if ai_ready else {"ready": False, "message": "none"})
    sent = []

    async def ask_ai(h, ai, instr, structure, raw, mime, task_name="", *, count=True, timeout_s=None):
        sent.append(raw)
        if fail:
            raise fail
        return (answers or {}).get(len(sent), {"material": "wood", "colour": "#c9a77c"}), ai["ai_task"]

    async def still(h, cam, index):
        return f"photo{index}".encode()

    monkeypatch.setattr(P, "ask_ai", ask_ai)
    monkeypatch.setattr(RFL, "_still_bytes", still)

    def run(**kw):
        conn = MagicMock()
        asyncio.run(RFL.ws_house3d_robot_floors(hass, conn, {"id": 1, "type": "padspan_ha/house3d_robot_floors", **kw}))
        return conn.send_result.call_args[0][1]
    return run, sent, hass


def test_the_robots_photos_go_to_the_ai_only_when_asked(monkeypatch) -> None:
    run, sent, _hass = _robot_ws(monkeypatch)
    first = run()
    assert first["types"] == {"Kitchen": "tile", "Den": "wood"} and first["photos"] == 3 and sent == []
    assert first["ai_name"] == "Cloud AI" and first["ai_local"] is False and first["why"] is None
    second = run(stills=True)
    assert len(sent) == 3 and second["read"] == 3 and second["stills"]["Kitchen"]["floor"] == "light_wood"


def test_the_robots_photos_stop_at_the_first_ai_failure_and_one_read_at_a_time(monkeypatch) -> None:
    run, sent, hass = _robot_ws(monkeypatch, fail=TimeoutError("the AI took too long"))
    got = run(stills=True)
    assert len(sent) == 1 and got["why"] == "ai_failed" and got["read"] == 0 and got["message"]   # the AI's own words for it
    run2, sent2, hass2 = _robot_ws(monkeypatch)
    from custom_components.padspan_ha.const import DOMAIN
    hass2.data.setdefault(DOMAIN, {})[RFL._BUSY] = True
    assert run2(stills=True)["why"] == "busy" and sent2 == []
    no_ai, sent3, _ = _robot_ws(monkeypatch, ai_ready=False)
    assert no_ai(stills=True)["why"] == "no_ai" and sent3 == []
    no_pics, sent4, _ = _robot_ws(monkeypatch, photos=False)
    assert no_pics(stills=True)["why"] == "no_photos" and sent4 == []


def test_fitted_carpet_the_robots_number_for_a_floor_and_whether_its_the_dreame_integration() -> None:
    to_m = [0.001, 0.0, 0.0, 0.0, 0.001, 0.0]
    rooms = [{"name": "Den", "pts": [[0, 0], [4, 0], [4, 4], [0, 4]], "indoor": True}]
    fitted = {"detected_carpets": {"7": {"x0": 100, "y0": 100, "x1": 3900, "y1": 100, "x2": 3900, "y2": 3900, "x3": 100, "y3": 3900}}}
    assert RFL.floor_types(fitted, to_m, rooms) == {"Den": "carpet"}
    assert RFL.floor_types({"rooms": [{"x": 2000, "y": 2000, "floor_material": 1}]}, to_m, rooms) == {"Den": "tile"}
    assert RFL.looks_dreame({"rooms": {"1": {"floor_material": "Tile"}}}) and RFL.looks_dreame({"detected_carpets": []})
    assert not RFL.looks_dreame({"rooms": {"1": {"name": "Den"}}, "calibration_points": []})
    # One oak floor, read light in one photo and dark in another: one material, light or not by their middle colour.
    m = RFL.merged([{"room": "Den", "floor": "light_wood", "colour": "#c9a77c"}, {"room": "Den", "floor": "wood", "colour": "#b08a60"},
                    {"room": "Den", "floor": "tile", "colour": "#ffffff"}])
    assert m["Den"]["floor"] in ("wood", "light_wood") and m["Den"]["n"] == 3


def test_free_text_floors_the_word_said_first_never_a_rug_or_one_said_as_absent() -> None:
    for text, want in (("oak floor with a grey rug", "wood"), ("no carpet, porcelain tile", "tile"), ("not wood but vinyl tile", "tile"),
                       ("vinyl plank flooring", "wood"), ("light oak boards under a rug", "wood"), ("without carpet: polished concrete", "concrete")):
        assert P.parse("floor", None, text)["floor"] in (want, "light_" + want), text
    assert P.parse("floor", None, "a grey rug")["ok"] is False


def _grid(w, h, fill):
    """A robot map grid w x h cells of 0.1 m (cell (i, j) at metres (i/10, j/10)), each cell fill(i, j)."""
    cells = bytearray(w * h)
    for j in range(h):
        for i in range(w):
            cells[j * w + i] = fill(i, j)
    return {"w": w, "h": h, "cells": cells, "cell_px": 1}


def test_any_robot_its_passages_where_it_drove_through_a_shared_wall() -> None:
    """Two rooms side by side, the wall at x = 4 m: a wall all along but a 0.9 m door (y 1.0 to 1.9) and a 2.5 m
    opening (y 5.0 to 7.5) where the robot's map has floor right across; a 0.2 m gap is a speck; floor it never reached
    (unknown) is no way through."""
    to_world = [0.1, 0.0, 0.0, 0.0, 0.1, 0.0]
    rooms = [{"name": "West", "pts": [[0, 0], [4, 0], [4, 9], [0, 9]], "indoor": True},
             {"name": "East", "pts": [[4, 0], [8, 0], [8, 9], [4, 9]], "indoor": True}]

    def fill(i, j):
        x, y = (i + 0.5) / 10, (j + 0.5) / 10
        if abs(x - 4) < 0.1:
            if 1.0 <= y <= 1.9 or 5.0 <= y <= 7.5 or 3.0 <= y <= 3.2:
                return RF.FLOOR
            if 8.0 <= y <= 9.0:
                return RF.UNK
            return RF.WALL
        return RF.FLOOR
    got = RF.passages(_grid(80, 90, fill), to_world, rooms)
    spans = sorted(round(abs(p[3] - p[1]), 1) for p in got)
    assert len(got) == 2 and all(abs(p[0] - 4) < 0.05 and abs(p[2] - 4) < 0.05 for p in got), got
    assert spans[0] >= 0.8 and spans[0] <= 1.0 and spans[1] >= 2.3, spans
    assert RF.passages(_grid(80, 90, lambda i, j: RF.WALL if abs((i + 0.5) / 10 - 4) < 0.1 else RF.FLOOR), to_world, rooms) == []


def test_rugs_any_size_a_room_has_a_speck_left_out_and_named_ones_offered_at_once() -> None:
    to_world = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0]
    rug = lambda x0, y0, x1, y1: {"kind": "rug", "corners": [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]}  # noqa: E731
    big, speck = rug(1, 1, 5.2, 5.1), rug(7, 7, 7.4, 7.4)
    grid = _grid(10, 10, lambda i, j: RF.FLOOR)
    rooms = [{"name": "Living Room", "pts": [[0, 0], [10, 0], [10, 10], [0, 10]], "indoor": True}]
    shapes = RF.extract(grid, to_world, rooms, [], [big, speck])
    rugs = [s for s in shapes if s.get("kind") == "rug"]
    assert len(rugs) == 1 and rugs[0]["long"] > 4 and rugs[0]["short"] > 3.9, "a 4.2 x 4.1 m rug stays; the speck goes"
    lk = {"floor_id": "main", "to_m": [0.001, 0, 0, 0, 0.001, 0], "read": "camera_attrs", "ref": "camera.r"}
    ranked = RF.ranked(shapes, rooms)
    hist = RF.record(None, lk, "sig1", ranked, 100.0)
    assert any(t["shape"].get("kind") == "rug" for t in RF.offered(hist)), "the robot's own rug is offered on its first render"
    # The same picture read again with a rug it found since: no new render, the rug comes in all the same.
    later = RF.ranked(RF.extract(grid, to_world, rooms, [], [big, rug(6, 1, 8, 2)]), rooms)
    hist = RF.record(hist, lk, "sig1", later, 200.0)
    assert len(hist["renders"]) == 1 and sum(1 for t in RF.offered(hist) if t["shape"].get("kind") == "rug") == 2


def test_a_carpet_is_fitted_only_where_it_covers_nearly_all_of_its_room() -> None:
    to_m = [0.001, 0.0, 0.0, 0.0, 0.001, 0.0]
    bath = [{"name": "Bath", "pts": [[0, 0], [2, 0], [2, 1.7], [0, 1.7]], "indoor": True}]
    mat = {"detected_carpets": [{"x0": 200, "y0": 200, "x1": 1500, "y1": 200, "x2": 1500, "y2": 1600, "x3": 200, "y3": 1600}]}
    assert RFL.floor_types(mat, to_m, bath) == {}, "a bath mat over half the floor is a rug (the owner's house, 52 %)"
    wall_to_wall = {"detected_carpets": [{"x0": 0, "y0": 0, "x1": 2000, "y1": 0, "x2": 2000, "y2": 1650, "x3": 0, "y3": 1650}]}
    assert RFL.floor_types(wall_to_wall, to_m, bath) == {"Bath": "carpet"}


def test_the_robot_cards_build_counts_what_furnish_would_place(monkeypatch) -> None:
    from types import SimpleNamespace
    lk = {"floor_id": "main", "to_m": [0.001, 0, 0, 0, 0.001, 0], "read": "camera_attrs", "ref": "camera.r"}
    shape = lambda kind, conf, src: {"cx": 1.0, "cy": 1.0, "long": 2.0, "short": 1.0, "kinds": [{"kind": kind}], "confidence": conf, "src": src}  # noqa: E731
    hist = {"link": RF.link_sig(lk), "floor_id": "main", "renders": [{"ts": 1.0, "sig": "a"}], "read_at": 1.0, "underlay": None,
            "tracks": [{"id": "rb_1", "seen": [1.0], "shape": shape("rug", "named", "robot")},
                       {"id": "rb_2", "seen": [1.0, 2.0], "shape": shape("bed", "likely", "hole")},
                       {"id": "rb_3", "seen": [1.0, 2.0], "shape": shape("nightstand", "maybe", "hole")},
                       {"id": "rb_4", "seen": [1.0], "shape": shape("table", "likely", "legs")}]}       # once only: not offered yet
    vs = SimpleNamespace(data={"link": lk, "furnish": {"main": hist}})
    monkeypatch.setattr(RF, "allowed", lambda hass, v=None: True)
    assert RF.furnish_block(None, vs) == {"allowed": True, "pieces": 3, "plain": 2, "plain_rugs": 1,
                                         "rugs": True, "furniture": True, "floors": False}
    # Floors from the robot: its map read (an underlay) through the Dreame integration's camera, as Furnish offers it.
    hist["underlay"] = {"png_base64": "x", "w": 1, "h": 1, "to_m": [1, 0, 0, 0, 1, 0]}
    cams = {"camera.r": SimpleNamespace(attributes={})}
    hass = SimpleNamespace(states=SimpleNamespace(get=cams.get))
    monkeypatch.setattr(RFL, "looks_dreame", lambda a: True)
    monkeypatch.setattr(RF, "_stores", lambda h: [vs])
    assert RF.furnish_block(hass, vs)["floors"] is True
    # What really came, counted for the card: no obstacles and no photos in the map's data is said as 0, never left out.
    cams["camera.r"].attributes = {"rooms": {"1": {}, "2": {}}, "detected_carpets": [{}, {}, {}], "carpets": [], "furnitures": [{}]}
    assert RF.furnish_block(hass, vs)["arrived"] == {"rooms": 2, "rugs": 3, "furniture": 1, "obstacles": 0, "photos": 0}
    cams["camera.r"].attributes = {"obstacles": {"0": {}}, "obstacle_picture": {"Shoes": "/x?index=0"}}
    assert RF.furnish_block(hass, vs)["arrived"] == {"rooms": 0, "rugs": 0, "furniture": 0, "obstacles": 1, "photos": 1}
    cams["camera.r"].attributes = {}
    # A second robot's card: Furnish and robot_floors read the house's first robot, so it offers no floors.
    monkeypatch.setattr(RF, "_stores", lambda h: [SimpleNamespace(data={}), vs])
    assert RF.furnish_block(hass, vs)["floors"] is False
    monkeypatch.setattr(RF, "_stores", lambda h: [vs])
    monkeypatch.setattr(RFL, "looks_dreame", lambda a: False)
    assert RF.furnish_block(hass, vs)["floors"] is False
    monkeypatch.setattr(RF, "allowed", lambda hass, v=None: False)
    assert RF.furnish_block(None, vs) == {"allowed": False, "pieces": 0, "plain": 0, "plain_rugs": 0, "floors": False,
                                         "rugs": True, "furniture": True}
    src = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    assert '(what !== "build" && what !== "floors")' in src and "this.state._robotBuild = { at: Date.now(), what };" in src
