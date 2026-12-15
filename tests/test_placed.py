# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""How a device's spot was found, said honestly (views/placed.js, presence_coordinator._placed).

Until 2026-12-14 every screen said "Calibrated 94%" whatever had placed the device: mostly the receivers' own solve's
confidence, which read 94 to 100 % for a parked car drawn on the wrong floor. A percentage now shows only for a match with
the owner's calibration points, and a disagreement about the floor is said first.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator as Coordinator

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _placed(knn, spatial, used, floors=("main", "upper"), lead=None):
    c = object.__new__(Coordinator)
    c._floor_house, c._floor_lead = (None, {}) if lead is None else (object(), {"k": lead})
    c.hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: SimpleNamespace(point_floors=lambda: frozenset(floors))}})
    c._knn_position, c._spatial_position = ({"k": knn} if knn else {}), ({"k": spatial} if spatial else {})
    return c._placed("k", knn if used == "knn" else spatial)


def test_the_server_says_what_placed_it_and_when_the_two_disagree_on_the_floor():
    knn, up, down = {"floor_id": "main", "confidence": 0.5}, {"floor_id": "upper"}, {"floor_id": "main"}
    assert _placed(knn, None, "knn") == {"placed_by": "points"}
    assert _placed(None, up, "spatial") == {"placed_by": "receivers"}
    assert _placed(knn, down, "spatial") == {"placed_by": "receivers"}
    assert _placed(knn, up, "spatial") == {"placed_by": "receivers", "floor_split": True}
    assert _placed(knn, up, "knn") == {"placed_by": "points", "floor_split": True}
    # A match worth little says nothing about the floor, and neither does one where the solve's floor has no points:
    # every match is then on another floor.
    assert "floor_split" not in _placed({"floor_id": "main", "confidence": 0.2}, up, "spatial")
    assert "floor_split" not in _placed(knn, up, "spatial", floors=("main",))


def test_where_the_points_have_had_their_say_in_the_floor_only_a_close_call_is_unsure():
    """positioning_floor_choice in use (floor_choice.py): 6 dB is the lead a floor change needs, odds of three to one."""
    knn, up = {"floor_id": "main", "confidence": 0.5}, {"floor_id": "upper"}
    assert "floor_split" not in _placed(knn, up, "spatial", lead=9.0)
    assert _placed(knn, up, "spatial", lead=2.0)["floor_split"] is True
    assert _placed(knn, up, "spatial", lead=-1.0)["floor_split"] is True         # held on the floor it was on
    assert "floor_split" not in _placed({"floor_id": "upper", "confidence": 0.5}, up, "spatial", lead=2.0)


def test_the_floors_with_points_follow_the_points():
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    c = object.__new__(CalibrationStore)
    c.data = {"points": [{"floor_id": "main"}, {"floor_id": "main"}, {"floor_id": ""}]}
    assert c.point_floors() == {"main"}
    c.data["points"].append({"floor_id": "upper"})
    assert c.point_floors() == {"main", "upper"}


@pytest.fixture(scope="module")
def said():
    if _NODE is None:
        pytest.skip("node is not installed")
    at = {"x_m": 1.0, "y_m": 2.0, "knn_confidence": 0.94}
    cases = {"points": {**at, "placed_by": "points"}, "weak": {**at, "placed_by": "points", "knn_confidence": 0.2},
             "receivers": {**at, "placed_by": "receivers"}, "split": {**at, "placed_by": "receivers", "floor_split": True},
             "room": {"room": "Den", "knn_confidence": 0.94}, "older": at}
    js = ("const P = await import(process.argv[1]), c = JSON.parse(process.argv[2]);"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(c).map(([k, o]) => [k, [P.placedLine(o), P.placedWord(o)]]))));")
    r = subprocess.run([_NODE, "--input-type=module", "-e", js, (_WWW / "views" / "placed.js").as_uri(), json.dumps(cases)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_percentage_only_for_a_match_with_the_calibration_points(said):
    assert said["points"][0]["text"] == "Matches your calibration points: 94%" and said["points"][1]["text"] == "94%"
    assert said["receivers"][0]["text"] == "Placed from what the receivers hear" and said["receivers"][1]["text"] == "By signal"
    for k in ("receivers", "split", "room", "older"):
        assert "%" not in said[k][0]["text"] + said[k][1]["text"], k


def test_a_floor_the_two_disagree_on_is_said_first_and_ringed(said):
    assert said["split"][0]["text"].startswith("Floor unsure") and said["split"][1] == {"text": "Floor unsure", "colour": "#f59e0b", "poor": True}
    assert said["weak"][1]["poor"] is True and said["points"][1]["poor"] is False and said["receivers"][1]["poor"] is False
    assert said["room"] == [{"text": "", "colour": "#64748b"}, {"text": "Room only", "colour": "#64748b", "poor": True}]


def test_no_screen_says_calibrated_for_a_position_any_more():
    for name in ("views/overview.js", "views/follow.js", "views/objects.js", "panel.js"):
        src = (_WWW / name).read_text(encoding="utf-8")
        assert "Calibrated {pct}%" not in src and 't("Calibrated:' not in src and "placed.js" in src, name
