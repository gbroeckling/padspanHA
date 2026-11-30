# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The coordinator's side of tightening (presence_coordinator.py): the room's floor decided on its own
(positioning_room_floor) and the robot's room corrections (robot_tighten.py), both off by default.

The house is the owner's stairwell case in small (deep dig §2.1): an Entry on "main" under an Office on "upper",
an open stairwell between them. In the Entry the two loudest receivers are upstairs on the stairwell's edge; the
Entry's own floor hears it with one receiver 5-8 m away. A short burst lets today's top-2 rule take the solve
upstairs, and the Entry's floor never wins it back (it needs a 6 dB lead); the room is then looked up upstairs.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import robot_tighten as RT
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha.const import DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator


def _poly(x0, y0, x1, y1, f):
    return {"type": "poly", "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "floor_id": f}


GEO = {"main": {"Entry": _poly(0, 0, 4, 5, "main"), "Living": _poly(4, 0, 12, 4, "main")},
       "upper": {"Office": _poly(0, 0, 4, 5, "upper"), "Loft": _poly(4, 0, 12, 4, "upper")}}
S2A = {"m1": "Living", "m2": "Living", "m3": "Living", "u1": "Office", "u2": "Office", "u3": "Office"}
S2F = {"m1": "main", "m2": "main", "m3": "main", "u1": "upper", "u2": "upper", "u3": "upper"}
ADDR = "AA:BB:CC:DD:EE:01"

# The tag in the Living Room: the main floor clear.
LIVING = {"m1": -55.0, "m2": -62.0, "m3": -66.0, "u1": -82.0, "u2": -83.0, "u3": -88.0}
# A burst at the Entry: upstairs' two stairwell receivers about 10 dB above main's top two, yet their loudest only
# 6 dB above main's loudest.
BURST = {"m1": -76.0, "m2": -84.0, "m3": -86.0, "u1": -70.0, "u2": -70.5, "u3": -84.0}
# Then the Entry as measured: upstairs leads by about 3.5 dB.
ENTRY = {"m1": -78.5, "m2": -84.0, "m3": -86.0, "u1": -75.1, "u2": -75.3, "u3": -84.0}


def _room_of(x, y, f):
    for name, g in GEO.get(f, {}).items():
        (x0, y0), _b, (x1, y1), _d = g["points_m"]
        if x0 <= x <= x1 and y0 <= y <= y1:
            return name
    return None


def _coord(settings=None) -> PresenceCoordinator:
    hass = MagicMock()
    st = MagicMock()
    st.data = {"kalman_q": 0.125, "kalman_r": 8.0, **(settings or {})}
    model = MagicMock()
    model.beacon_room_from_geometry.side_effect = _room_of
    hass.data = {DOMAIN: {DATA_SETTINGS: st, DATA_MODEL: model}}
    c = PresenceCoordinator(hass)
    c.update_interval = timedelta(seconds=10)
    c._pending_room_changes = []
    c._use_metres = True
    c._scanner_positions = {"m1": (9.0, 2.0, "main"), "m2": (11.0, 3.5, "main"), "m3": (6.0, 3.8, "main"),
                            "u1": (2.5, 4.5, "upper"), "u2": (3.5, 4.5, "upper"), "u3": (1.0, 0.5, "upper")}
    c._floor_stack_idx = {"main": 0, "upper": 1}
    c._floor_bases = {"main": 0.0, "upper": 2.8}
    c._scanner_abs_z = {s: c._floor_bases[p[2]] + 2.2 for s, p in c._scanner_positions.items()}
    c._floor_bounds = {f: (0.0, 0.0, 12.0, 5.0) for f in GEO}
    c._floor_rooms = GEO
    c._room_centroids = {}
    return c


def _walk(c, key="tag"):
    for rssi, n in ((LIVING, 12), (BURST, 14), (ENTRY, 24)):
        for _ in range(n):
            c._smooth_room(key, ADDR, {ADDR: dict(rssi)}, S2A, 2, 2, S2F, {"Entry", "Living", "Office", "Loft"})
    return c._spatial_position.get(key), c._confirmed_room.get(key)


@pytest.fixture(autouse=True)
def _counted(monkeypatch):
    seen = {"n": [], "d": []}
    monkeypatch.setattr(vi, "count_event", lambda hass, ev: seen["n"].append(ev) or True)
    monkeypatch.setattr(vi, "count_event_daily", lambda hass, ev: seen["d"].append(ev))
    return seen


def test_off_the_stairwell_takes_the_entry_upstairs_as_today():
    pos, room = _walk(_coord())
    assert pos["floor_id"] == "upper" and room == "Office", (pos, room)


def test_on_the_room_stays_on_its_floor_while_the_solve_keeps_its_own(_counted):
    off = _coord()
    p_off, _ = _walk(off)
    on = _coord({"positioning_room_floor": True})
    p_on, room = _walk(on)
    assert p_on["floor_id"] == "main" and room == "Entry", (p_on, room, on._spatial_debug)
    # The solve kept its floor and receivers: the same x/y as with the setting off.
    assert on._solve_floor["tag"] == "upper"
    assert p_on["x_m"] == pytest.approx(p_off["x_m"], abs=0.05) and p_on["y_m"] == pytest.approx(p_off["y_m"], abs=0.05)
    assert "room_floor=main" in on._spatial_debug["tag"]
    # Counted: a day it was on, and the room's floor coming apart from the solve's once.
    assert "robot_tighten:floor_on" in _counted["d"] and _counted["n"].count("robot_tighten:floor_apart") == 1
    assert "robot_tighten:floor_flip" not in _counted["n"]


def test_on_a_real_climb_upstairs_still_goes_up():
    c = _coord({"positioning_room_floor": True})
    up = {"m1": -84.0, "m2": -88.0, "m3": -86.0, "u1": -60.0, "u2": -64.0, "u3": -70.0}
    for rssi, n in ((LIVING, 12), (up, 16)):
        for _ in range(n):
            c._smooth_room("p", ADDR, {ADDR: dict(rssi)}, S2A, 2, 2, S2F, {"Entry", "Living", "Office", "Loft"})
    assert c._spatial_position["p"]["floor_id"] == "upper" and c._confirmed_room["p"] == "Office"


def test_off_the_setting_stores_nothing_new():
    c = _coord()
    _walk(c)
    assert c._room_floor_state == {} and c._solve_floor == {}


# ── the robot's room corrections ──────────────────────────────────────────────

def _living(c, key, n=14):
    for _ in range(n):
        c._smooth_room(key, ADDR, {ADDR: dict(LIVING)}, S2A, 2, 2, S2F, {"Entry", "Living", "Office", "Loft"})
    return c._spatial_position[key]


def test_a_correction_moves_the_guess_in_its_room_and_keeps_the_guess_it_moved(_counted):
    plain = _living(_coord(), "a")
    c = _coord()
    c.hass.data[DOMAIN][RT.DATA_ACTIVE] = {"v": 1, "shifts": {("main", "Living"): (-1.0, 0.0)}}
    moved = _living(c, "a")
    assert moved["x_m"] == pytest.approx(plain["x_m"] - 1.0, abs=0.02) and moved["y_m"] == pytest.approx(plain["y_m"], abs=0.02)
    assert moved["tighten_from"] == pytest.approx([plain["x_m"], plain["y_m"]], abs=0.02)
    assert "|tightened" in c._spatial_debug["a"]
    assert "robot_tighten:on" in _counted["d"] and "robot_tighten:applied" in _counted["d"]
    # The filter holds the guess, not the move: switched off, the next poll is the plain guess at once.
    c.hass.data[DOMAIN].pop(RT.DATA_ACTIVE)
    p = _living(c, "a", n=1)
    assert p["x_m"] == pytest.approx(plain["x_m"], abs=0.02) and "tighten_from" not in p


def test_no_correction_for_another_room_none_while_suspended_and_none_once_undone():
    plain = _living(_coord(), "a")
    c = _coord()
    c.hass.data[DOMAIN][RT.DATA_ACTIVE] = {"v": 1, "shifts": {("main", "Entry"): (3.0, 0.0)}}
    p = _living(c, "a")
    assert p["x_m"] == pytest.approx(plain["x_m"], abs=1e-6) and "tighten_from" not in p
    c = _coord()
    c.hass.data[DOMAIN][RT.DATA_ACTIVE] = {"v": 1, "shifts": {("main", "Living"): (-1.0, 0.0)}}
    c._suspend_permanent = True                              # Suspend databases: raw radio + spatial only
    p = _living(c, "a")
    assert "tighten_from" not in p
    c = _coord()
    c.hass.data[DOMAIN][RT.DATA_ACTIVE] = {"v": 1, "shifts": {("main", "Living"): (-1.0, 0.0)}}
    _living(c, "a")
    c.hass.data[DOMAIN].pop(RT.DATA_ACTIVE)                    # Undo
    p = _living(c, "a", n=1)
    assert "tighten_from" not in p and p["x_m"] == pytest.approx(plain["x_m"], abs=0.05)
