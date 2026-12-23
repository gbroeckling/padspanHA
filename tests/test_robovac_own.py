# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The robot's map and its own settings on the robovac card (views/robovac_own.js; tests/js/robovac_own.mjs runs it
through the card), and the status's floor_map it draws the house from (ws_vacuum._robot_status).

2026-11-30, the owner: the card must have "any and all options", "and also the ability to see the map the robovac
made"; and "Can you make a map that shows either the house map, robo map, or overlayed?"
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import ws_vacuum as wsv

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_own.mjs"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["map-robot", "map-none", "map-views", "map-both-fit", "settings-list", "settings-names", "settings-calls", "settings-groups", "map-rest", "in-3d",
                                  "german", "map-data", "mode"])
def test_robovac_own(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_parts_are_optional_and_come_right_after_the_robot_s_controls():
    card = _src("robovac_card.js")
    assert "const O = await import(`./robovac_own.js${_shared}`)\n  .catch(() => import(`./robovac_own.js${new URL(import.meta.url).search}`)).catch(() => null);" in card
    hook = "if (O) for (const part of [O.mapPart(kit, s, st), O.settingsPart(kit, s, st)]) if (part) sheet.appendChild(part);"
    assert card.count(hook) == 1
    # The full card's order (the owner, 2026-11-30): the robot's buttons, its presets to start, its map and settings,
    # walls included; then the wall's return, and Setup and results after it.
    i = card.index('if (has("home")) row.append(button(t("Dock")')
    j = card.index("const pr = presetsToStart();")
    k = card.index(hook)
    w = card.index("if (wall) return;\n    sheet.appendChild(mk(\"div\", `${C.h};font-size:15px;color:#5eead4;margin-top:20px`, t(\"Setup and results\")));")
    assert i < j < k < w
    assert card.count("if (wall) return;") == 1
    assert "if (rooms) st.floorMap = (s && s.floor_map) || null;" in card


def test_it_reaches_only_home_assistants_own_services_and_draws_with_the_links_code():
    src = _src("robovac_own.js")
    assert "fetch(" not in src and "callWS" not in src and not re.search(r"(?<![.\w])call\(", src)
    assert set(re.findall(r'svc\("([a-z]+)", (?:"([a-z_]+)"|on \? "(turn_off)" : "(turn_on)")', src)) == {
        ("select", "select_option", "", ""), ("number", "set_value", "", ""), ("time", "set_value", "", ""),
        ("button", "press", "", ""), ("switch", "", "turn_off", "turn_on")}
    # One path: the floor's rooms, the drawing and the camera's transform are robovac_link.js's.
    assert "const L = await import(`./robovac_link.js${_shared}`)\n  .catch(() => import(`./robovac_link.js${new URL(import.meta.url).search}`)).catch(() => null);" in src
    for use in ("L.roomShapes(", "L.cameraToWorld(", "L.houseSvg(", "L.viewBox("):
        assert use in src, use
    link = _src("robovac_link.js")
    assert "const floorRooms = (ctx, floorId) => roomShapes(" in link
    assert "const svg = (rooms, cand, place, vb, md) => houseSvg(rooms, vb, (u) => {" in link
    # The robot's map from its own data, read and drawn by the link's code (one path), never the picture's labels.
    for use in ("L.readMapData(", "L.mapDataSvg(", "L.gridToRobot(", "L.svgMatrix("):
        assert use in src, use
    # The map camera is the one the backend picked for the robot (robot_ha._companions), never a guess here.
    assert "cam = d && d.kind !== \"valetudo_mqtt\" ? d.camera : null" in src


def _status(h, rooms):
    return json.loads(json.dumps(asyncio.run(_ws(h, rooms)).result))


def _ws(h, rooms):
    from tests.test_robot_atlas import _wsc
    return _wsc(wsv.ws_vacuum_robot_status, h, rooms=rooms)


def test_the_status_carries_the_linked_floor_on_a_read_with_the_rooms(monkeypatch):
    """floor_map: the floor the link has, its to_m and that floor's rooms (their outline only), on a read with the
    rooms; not on the reads between, and not without a floor to draw."""
    from tests.test_robot_atlas import ROOMS, _p10, _rest
    h, vs, _rob = _p10(monkeypatch)
    got = _status(h, True)
    fm = got["floor_map"]
    assert fm["floor_id"] == "main" and fm["to_m"] == vs.data["link"]["to_m"]
    want = {n for n, g in ROOMS.items() if str(g.get("floor_id") or "") == "main"}
    assert set(fm["rooms"]) == want and want
    for g in fm["rooms"].values():
        assert set(g) <= {"type", "points_m", "cx_m", "cy_m", "r_m", "floor_id"}
    assert "floor_map" not in _status(h, False)
    vs.data["link"] = None
    assert "floor_map" not in _status(h, True)
    # A robot running Valetudo at its address, its link without a to_m: nothing to draw the house from.
    h, vs, _rob = _rest(monkeypatch)
    lk = vs.data.get("link")
    if isinstance(lk, dict) and isinstance(lk.get("to_m"), list) and lk.get("floor_id") and lk.get("map_id"):
        assert _status(h, True)["floor_map"]["floor_id"] == lk["floor_id"]
    else:
        assert "floor_map" not in _status(h, True)
