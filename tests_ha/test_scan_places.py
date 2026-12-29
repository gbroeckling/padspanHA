# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Scans of one place in a real Home Assistant (2026-12-27, the owner: "a double scan is smart enough to choose the best
info from both scans"): two files of one capture uploaded through padspan_ha/maps_scan_create are one voice, so the 3D
house's "Furniture from scans" (house3d_get's scan_pieces) holds one set of furniture, never two, and the place's card
says two files from one capture. A made-up room only (no real house's data)."""

from __future__ import annotations

import base64
import json
import math

from .conftest import call


def _wall_tf(cx: float, cz: float, angle_deg: float, cy: float = 1.25) -> list[float]:
    """A vertical surface (RoomPlan's column-major transform): right = (cos, 0, sin), up = +Y."""
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    return [c, 0, s, 0, 0, 1, 0, 0, -s, 0, c, 0, cx, cy, cz, 1]


def _surface(category: dict, tf: list, dims: list, n: int, **extra) -> dict:
    return {"identifier": f"00000000-0000-0000-0000-{n:012d}", "category": category, "confidence": {"high": {}}, "dimensions": dims,
            "transform": tf, "completedEdges": [], "parentIdentifier": None, "curve": None, "story": 0, **extra}


def _piece(category: str, cx: float, cz: float, dims: list, n: int) -> dict:
    return {"identifier": f"22222222-2222-2222-2222-{n:012d}", "category": {category: {}}, "confidence": {"high": {}}, "dimensions": dims,
            "transform": _wall_tf(cx, cz, 0, cy=dims[1] / 2), "parentIdentifier": None, "attributes": {}, "story": 0}


def _kitchen(w: float = 4.0, d: float = 3.0) -> dict:
    """A RoomPlan JSON export of a w x d m kitchen: its four walls, a door, its floor, a table and a sofa."""
    hw, hd = w / 2, d / 2
    return {"identifier": "11111111-1111-1111-1111-111111111111", "story": 0, "version": 2,
            "walls": [_surface({"wall": {}}, _wall_tf(hw, 0, 0), [w, 2.5, 0], 1), _surface({"wall": {}}, _wall_tf(w, hd, 90), [d, 2.5, 0], 2),
                      _surface({"wall": {}}, _wall_tf(hw, d, 180), [w, 2.5, 0], 3), _surface({"wall": {}}, _wall_tf(0, hd, 270), [d, 2.5, 0], 4)],
            "doors": [_surface({"door": {"isOpen": True}}, _wall_tf(1.0, 0, 0, cy=1.0), [0.9, 2.0, 0], 5)],
            "windows": [], "openings": [],
            "floors": [_surface({"floor": {}}, [1, 0, 0, 0, 0, 0, 1, 0, 0, -1, 0, 0, hw, 0, hd, 1], [w, d, 0], 6,
                                polygonCorners=[[-hw, -hd, 0], [hw, -hd, 0], [hw, hd, 0], [-hw, hd, 0]])],
            "objects": [_piece("table", 2.0, 1.5, [1.2, 0.75, 0.8], 1), _piece("sofa", 1.4, 2.4, [2.0, 0.85, 0.9], 2)],
            "sections": [{"label": {"kitchen": {}}, "center": [hw, 0, hd], "story": 0}]}


async def test_two_files_of_one_capture_draw_one_set_of_furniture(hass, admin, monkeypatch):
    # Furniture from scans is Advanced map creation's (or Pro's) once that add-on is on sale: open for this house, so the
    # answer is the furniture's own, whatever the day.
    from custom_components.padspan_ha import licence  # noqa: PLC0415
    monkeypatch.setattr(licence, "addon_on_sale", lambda name, now=None: False)
    raw = json.dumps(_kitchen()).encode("utf-8")
    ids = []
    for body in (raw, raw):                                     # the same file of one capture added twice: one voice (two
                                                                # files of one kind are never one capture's otherwise)
        reply = await call(admin, {"type": "padspan_ha/maps_scan_create", "floor_id": "main", "name": "Kitchen scan",
                                   "file_base64": base64.b64encode(body).decode("ascii")})
        assert reply["success"] and reply["result"]["ok"] is True, reply
        ids.append(reply["result"]["map"]["id"])
    await hass.async_block_till_done()
    got = await call(admin, {"type": "padspan_ha/house3d_get"})
    assert got["success"], got
    pieces = got["result"].get("scan_pieces") or {}
    kinds = sorted(p["recipe"]["kind"] for p in pieces.values())
    assert kinds == ["sofa", "table"], f"one set of furniture, never two: {kinds}"
    assert all(p["origin"] == "scan" and p["floor_id"] == "main" and p["scan_seen"]["captures"] == 1 for p in pieces.values())
    # Asked again, the same pieces under the same ids (their place's and their detail's).
    again = await call(admin, {"type": "padspan_ha/house3d_get"})
    assert sorted(again["result"].get("scan_pieces") or {}) == sorted(pieces)
    card = await call(admin, {"type": "padspan_ha/scan_rescan_preview", "map_id": ids[1]})
    assert card["success"] and card["result"]["ok"] is True, card
    counts = card["result"]["counts"]
    assert (counts["files"], counts["captures"], counts["twins"]) == (2, 1, 1), counts
