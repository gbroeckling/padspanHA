# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""How far the robot's clean has got, on the Atlas (robot_progress.py; the owner, 2026-11-29: "The moving robovac icon
on Atlas, can it also have a percentage current jobs done indicator?").

The rules held here: the robot's own number first (Tasshack dreame_vacuum's cleaning_progress), else PadSpan's estimate
(cleaned_area over what a clean PadSpan started covers), never a number otherwise; 0-99 while the clean goes on; only
while it cleans or holds a clean paused, never while it maps, docks or goes home; nothing asked of a robot for it, so
a robot running Valetudo at its address shows none and its requests stay as they were. The badge itself:
tests/js/vacuum_marker.mjs (3D, the card), tests/js/atlas_gets_la.mjs (the flat Atlas), tests/js/robovac_atlas.mjs
(the card's status line).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_progress as rp
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_atlas as wra
from custom_components.padspan_ha.const import DOMAIN
from tests.test_robot_atlas import _clean, _p10, _read, _rest
from tests.test_robot_dreame import _drv, _p10 as _dreame

EID = "vacuum.mova_p10"


def _set(h, activity: str, **attrs) -> None:
    """The P10's vacuum entity now: its activity and its attributes on top of what it had."""
    st = h.states.get(EID)
    h.states.set(EID, activity, {**st.attributes, **attrs})
    h.data[DOMAIN].pop(wra.DATA_ATLAS, None)             # the card's kept read: read afresh


def _prog(h, vs):
    return rp.progress(h, vs, vr.driver_for(h, vs))


# ── the driver's read ───────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, want", [(42, 42.0), (0, 0.0), (100, 100.0), ("37", 37.0), ("12.5 %", 12.5),
                                       (-1, None), (101, None), (True, None), (float("nan"), None), (None, None),
                                       ("soon", None)])
def test_the_robots_own_progress_is_a_number_from_0_to_100(raw, want):
    assert rh.job_pct(raw) == want


def test_the_ha_driver_reads_the_job_while_it_cleans_or_holds_it_paused(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    drv = vr.driver_for(h, vs)
    _set(h, "docked", cleaning_progress=0, cleaned_area=0)
    assert drv.job_progress() is None                                       # docked: 0s, no job
    _set(h, "cleaning", cleaning_progress=42, cleaned_area=12.5)
    assert drv.job_progress() == {"status": "cleaning", "pct": 42.0, "area_m2": 12.5,
                                  "from": {"pct": "attr", "area": "attr"}}
    _set(h, "paused")
    assert drv.job_progress()["status"] == "paused"
    for activity in ("returning", "idle", "error"):
        _set(h, activity)
        assert drv.job_progress() is None, activity
    _set(h, "cleaning", status="Fast mapping")                              # mapping is no clean
    assert drv.job_progress() is None
    _set(h, "unavailable")
    assert drv.job_progress() is None
    # A robot running Valetudo at its address: none, and nothing asked of it.
    h2, vs2, rob2 = _rest(monkeypatch, status="cleaning", flag="discharging")
    assert vr.driver_for(h2, vs2).job_progress() is None and rob2.log == []


def test_the_job_read_carries_the_robots_progress_only_when_it_gives_one(monkeypatch):
    h, vs, rob = _p10(monkeypatch, activity="cleaning")
    drv = vr.driver_for(h, vs)
    assert "progress" not in asyncio.run(drv.beacon_job())
    _set(h, "cleaning", cleaning_progress=64)
    assert asyncio.run(drv.beacon_job())["progress"] == 64.0


def test_the_dreame_driver_goes_by_its_own_status_word(monkeypatch):
    h, vs, dre, rob = _dreame(monkeypatch)
    drv = _drv(h, vs)
    assert drv.job_progress() is None                                       # charging on its dock
    dre.status, dre.ha = "zone_cleaning", "docked"                           # Home Assistant lags: its word wins
    dre.publish()
    st = h.states.get(dre.eid)
    h.states.set(dre.eid, st.state, {**st.attributes, "cleaning_progress": 30, "cleaned_area": 4})
    assert drv.job_progress() == {"status": "cleaning", "pct": 30.0, "area_m2": 4.0,
                                  "from": {"pct": "attr", "area": "attr"}}
    dre.status = "fast_mapping"                                             # a mapping run: no percentage
    dre.publish()
    assert drv.job_progress() is None


# ── the number: the robot's own, else PadSpan's estimate, else none ─────────

def test_the_robots_own_number_wins_and_is_held_under_100(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    _set(h, "cleaning", cleaning_progress=42.4, cleaned_area=3)
    assert _prog(h, vs) == {"pct": 42, "source": "robot", "name": None}
    _set(h, "cleaning", cleaning_progress=100)                               # not done until the clean ends
    assert _prog(h, vs)["pct"] == 99


def test_no_number_without_the_robots_own_or_a_clean_padspan_started(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    _set(h, "cleaning", cleaned_area=6)                                     # started in its app: what it covers is not known
    assert _prog(h, vs) is None
    _set(h, "cleaning", cleaning_progress=None, cleaned_area=None)
    rp.note_start(vs, "p_000002")
    assert _prog(h, vs) is None                                             # no area either


def test_the_estimate_is_the_area_cleaned_over_the_presets_rooms(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    assert _clean(h, action="preset", preset_id="p_000002", confirm=True).error is None     # Hall: 4 m × 3 m
    _set(h, "cleaning", cleaned_area=6)
    assert _prog(h, vs) == {"pct": 50, "source": "estimate", "name": "Hall"}
    _set(h, "cleaning", cleaned_area=40)
    assert _prog(h, vs)["pct"] == 99                                         # more than the rooms: still not 100
    # Hall + den: 12 m² + the L-shaped den's 18 m².
    rp.note_start(vs, "p_000001")
    _set(h, "cleaning", cleaned_area=15)
    assert _prog(h, vs) == {"pct": 50, "source": "estimate", "name": "Hall + den"}
    # A room PadSpan has no outline of (renamed since): no estimate.
    vs.data["robot"]["presets"][1]["rooms"] = ["Hall", "Larder"]
    rp.note_start(vs, "p_000002")
    assert _prog(h, vs) is None


def test_full_house_goes_by_the_floor_the_robot_has_reached_else_the_floors_rooms(monkeypatch):
    from custom_components.padspan_ha.robot_beacon_plan import RASTER_M
    from custom_components.padspan_ha.robot_beacon_store import DATA_STORE
    h, vs, rob = _p10(monkeypatch)
    assert _clean(h, action="preset", preset_id="full", confirm=True).error is None
    _set(h, "cleaning", cleaned_area=11)
    rooms_m2 = rp.target_m2(h, vs, vr.driver_for(h, vs), "full")
    assert 44 < rooms_m2 < 47                                               # the floor's rooms: 12 + 12 + 18 + a closet + a nook
    assert _prog(h, vs)["pct"] == round(100 * 11 / rooms_m2)
    cells = [[i, j] for i in range(16) for j in range(11)]                  # 4 m × 2.75 m reached
    h.data[DOMAIN][DATA_STORE] = SimpleNamespace(data={"reached": {"main": cells}})
    assert rp.target_m2(h, vs, vr.driver_for(h, vs), "full") == pytest.approx(len(cells) * RASTER_M ** 2)
    assert _prog(h, vs) == {"pct": 99, "source": "estimate", "name": None}  # 11 m² of 11 m² reached
    vs.data["link"]["floor_id"] = None                                      # no linked floor: nothing to go by
    assert _prog(h, vs) is None


def test_the_clean_noted_is_forgotten_once_it_ends(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    assert _clean(h, action="preset", preset_id="p_000002", confirm=True).error is None
    _set(h, "docked")                                                       # not cleaning yet: kept a while
    assert _prog(h, vs) is None and vs._robot_job is not None
    _set(h, "cleaning", cleaned_area=3)
    assert _prog(h, vs)["source"] == "estimate"
    _set(h, "returning")                                                    # done: on its way home
    assert _prog(h, vs) is None and vs._robot_job is None
    _set(h, "cleaning", cleaned_area=3)                                     # the next clean, started elsewhere
    assert _prog(h, vs) is None


def test_a_clean_noted_that_never_showed_is_forgotten(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    rp.note_start(vs, "full")
    vs._robot_job["at"] -= rp.START_GRACE_S + 1
    assert _prog(h, vs) is None and vs._robot_job is None


# ── where it shows: the Atlas's card and the icon's snapshot ────────────────

def test_the_atlas_answer_says_it_only_while_it_cleans(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    assert "progress" not in _read(h)                                       # docked
    _set(h, "cleaning", cleaning_progress=42)
    assert _read(h)["progress"] == {"pct": 42, "source": "robot", "name": None}
    _set(h, "paused")
    assert _read(h)["progress"]["pct"] == 42
    _set(h, "returning")
    assert "progress" not in _read(h)
    # A robot running Valetudo: its clean statistics read once (at most every vr.STATS_EVERY_S, 2026-12-01), and no
    # such key for a clean PadSpan did not start (no estimate's target). Its rooms for the card's buttons, once too.
    h2, vs2, rob2 = _rest(monkeypatch, status="cleaning", flag="discharging")
    assert "progress" not in _read(h2)
    assert [p for _m, p, _b in rob2.log] == [vr.ATTRS_PATH, vr.CAPS_PATH, vr.SEGMENT_PATH, vr.STATS_PATH]


def test_the_icon_gets_the_number_through_the_live_snapshot(monkeypatch):
    h, vs, rob = _p10(monkeypatch, activity="cleaning")
    monkeypatch.setattr(vi, "licensed", lambda hass: True)
    vs.data["link"]["vacuum_entity"] = EID

    async def read(self, link):
        return {"vacuum_position": {"x": 0, "y": 0}}
    monkeypatch.setattr(vi.VacuumStore, "async_read_payload", read)
    monkeypatch.setattr(vi, "robot_spot", lambda fmt, payload: {"x": 0.0, "y": 0.0, "a": None})

    async def walk(self, x, y, lk):
        return None
    monkeypatch.setattr(vi.VacuumStore, "async_walk", walk)
    import custom_components.padspan_ha.vacuum_moving as vm
    import custom_components.padspan_ha.robot_beacon as rb
    monkeypatch.setattr(vm, "moving_for", lambda vs: SimpleNamespace(after_tick=lambda *a: None))

    async def after(*a):
        return None
    monkeypatch.setattr(rb, "beacon_for", lambda vs: SimpleNamespace(async_after_tick=after))
    h.data[DOMAIN][vi.DATA_VACUUM] = vs
    asyncio.run(vs.async_tick())
    assert vs.live and "progress" not in vs.live                             # cleaning, no number to stand by
    _set(h, "cleaning", cleaning_progress=55)
    asyncio.run(vs.async_tick())
    assert vs.live["progress"] == {"pct": 55, "source": "robot"}
    assert vi.live_position(h)["progress"] == {"pct": 55, "source": "robot"}
    _set(h, "docked")
    asyncio.run(vs.async_tick())
    assert "progress" not in vs.live
