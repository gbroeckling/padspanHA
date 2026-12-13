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


@pytest.mark.parametrize("prefix", ["tone:", "gloss:", "doors:", "robot:", "seats:", "walk:", "floor:"])
def test_each_part_runs_and_passes(run, prefix) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)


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
