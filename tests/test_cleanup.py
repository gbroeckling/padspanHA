"""The Cleanup card (cleanup.py, vacuum_findings.cleanup_points; the owner, 2026-12-11: "If one calibration the existed
before comes up very bad 4 times add it to a list called cleanup, and add a button that allows a review of suspected bad
points in old fabric", "This needs to be done on a seperate card and very carefully. Put safeguards in place").

A made-up house: five receivers, the owner's points across it, the robot's spots. One point was saved with the readings
of a spot 6 m away: the robot's spots there keep matching it. It is listed after four strikes, with where the robot's
readings say it belongs; a receiver re-powered since the points were taken is named instead of the points it spoils
(radio first). Every change: a backup first, an Undo that puts it back exactly; no backup, no change.
"""

from __future__ import annotations

import copy
import math
import random
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.padspan_ha import cleanup as cu
from custom_components.padspan_ha import vacuum_findings as vf
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha.calibration_store import CalibrationStore
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DATA_MODEL, DOMAIN
from tests.test_radio_check import RX, _point, _positions

BAD_AT, BAD_READS_FROM = (1.5, 1.5), (8.0, 6.0)


def _house(seed=4, weaker=None):
    """The owner's points on a grid (day 2), one saved at BAD_AT with BAD_READS_FROM's readings; the robot's spots
    (day 40) round BAD_READS_FROM and across the house."""
    rng = random.Random(seed)
    mine = []
    for i, (x, y) in enumerate((x, y) for x in (1.0, 3.0, 5.0, 7.0, 9.0) for y in (1.0, 3.5, 6.0)):
        mine.append(_point(i, x, y, "owner", 2, rng=rng))
    bad = _point(99, *BAD_READS_FROM, "owner", 2, rng=rng)
    bad.update(id="owner_bad", x_m=BAD_AT[0], y_m=BAD_AT[1], label="By the door")
    robot = [_point(200 + i, BAD_READS_FROM[0] + dx, BAD_READS_FROM[1] + dy, "robot", 40, extra=weaker, rng=rng)
             for i, (dx, dy) in enumerate(((0, 0), (0.7, 0), (-0.7, 0), (0, 0.7), (0, -0.7), (0.7, 0.7)))]
    robot += [_point(300 + i, x + 0.3, y, "robot", 40, extra=weaker, rng=rng) for i, (x, y) in
              enumerate((x, y) for x in (1.0, 3.0, 5.0, 7.0, 9.0) for y in (1.0, 3.5, 6.0))]
    for p in mine + [bad]:
        p["weight"] = 1.0
    return mine + [bad], robot


def test_a_point_saved_with_another_spots_readings_is_listed_after_four_strikes_with_where_it_belongs():
    cal, robot = _house()
    out = vf.cleanup_points(cal, robot)
    ids = [p["id"] for p in out["points"]]
    assert ids == ["owner_bad"], ids
    (p,) = out["points"]
    assert p["strikes"] >= vf.CLEANUP_STRIKES and p["sender"] == "owner" and p["away_m"] > vf.PULL_M
    assert math.dist((p["to"]["x_m"], p["to"]["y_m"]), BAD_READS_FROM) < 1.0
    # Kept by the owner at its strikes: off the list until CLEANUP_STRIKES more.
    assert vf.cleanup_points(cal, robot, dismissed={"owner_bad": p["strikes"]})["points"] == []
    assert vf.cleanup_points(cal, robot, dismissed={"owner_bad": p["strikes"] - vf.CLEANUP_STRIKES})["points"]


def test_a_robot_spot_twice_at_one_place_is_one_strike():
    cal, robot = _house()
    twice = robot + [dict(s, id=s["id"] + "b") for s in robot]
    assert vf.cleanup_points(cal, twice)["points"][0]["strikes"] == vf.cleanup_points(cal, robot)["points"][0]["strikes"]


def test_radio_first_points_spoiled_by_a_re_powered_receiver_are_not_blamed():
    # "c" reads 25 dB weaker in every robot reading since: old points near it no longer match. Named as a suspect,
    # the strikes are the receiver's, not the points'.
    cal, robot = _house(seed=8, weaker={"c": -25.0})
    cal = [p for p in cal if p["id"] != "owner_bad"]
    raw = sum(len(v) for v in vf._pulls([p for p in cal], robot).values())
    fair = vf.cleanup_points(cal, robot, suspects={"c"})
    assert raw > 0 and fair["points"] == [] and fair["by_radio"]["c"] >= 3        # the receiver's strikes, not theirs
    # And a point that is bad for itself stays listed whatever receiver is suspected.
    cal2, robot2 = _house(seed=8)
    assert [p["id"] for p in vf.cleanup_points(cal2, robot2, suspects={"c"})["points"]] == ["owner_bad"]


# ── the owner's changes (cleanup.py) ─────────────────────────────────────────

def _store(points):
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.hass = SimpleNamespace(data={DOMAIN: {}})
    cs.data = {"points": copy.deepcopy(points), "model": {}}
    cs.store = SimpleNamespace(async_save=AsyncMock())
    cs.rf_points_changed = lambda: None
    return cs


@pytest.fixture
def home(monkeypatch):
    cal_pts, robot = _house()
    # The robot's spots as the room runs' calibration points (labelled [robot]).
    cal = _store(cal_pts + robot)
    moves: list = []
    positions = _positions()

    async def _move(src, x, y, z, floor):
        moves.append((src, x, y, floor))
        positions[src] = {"x_m": x, "y_m": y, "z_m": z, "floor_id": floor}
    mdl = SimpleNamespace(scanner_positions_m=lambda: copy.deepcopy(positions), rf_barriers_m=lambda: [],
                          async_set_scanner_position_m=_move)
    vs = SimpleNamespace(data={"runs": []}, async_save=AsyncMock())
    hass = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal, DATA_MODEL: mdl,
                                          DATA_FABRIC: SimpleNamespace(rooms_flat=lambda: {}), vi.DATA_VACUUM: vs}})

    async def _exec(fn, *a):
        return fn(*a)
    hass.async_add_executor_job = _exec
    backups: list = []

    async def _backup(h, note, keys, **kw):
        backups.append((note, tuple(keys), kw.get("slot")))
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    counted: list = []
    monkeypatch.setattr(vi, "count_event", lambda h, w: counted.append(w))
    return SimpleNamespace(hass=hass, cal=cal, vs=vs, backups=backups, counted=counted, moves=moves, positions=positions)


async def test_the_list_says_which_point_and_why(home):
    out = await cu.async_check(home.hass)
    assert [p["id"] for p in out["points"]] == ["owner_bad"] and out["undo"] == []
    again = await cu.async_check(home.hass)
    assert again["ts"] == out["ts"]                                         # kept until an input changes


async def test_a_preview_says_what_a_delete_does_before_anything_is_written(home):
    before = copy.deepcopy(home.cal.data["points"])
    pv = await cu.async_preview(home.hass, "owner_bad", "delete")
    assert home.cal.data["points"] == before and home.backups == []
    assert pv["owner"] is True and pv["checked"] > 0 and pv["after"]["right"] >= pv["before"]["right"] and not pv["worse"]
    mv = await cu.async_preview(home.hass, "owner_bad", "move")
    assert math.dist((mv["to"]["x_m"], mv["to"]["y_m"]), BAD_READS_FROM) < 1.0
    ls = await cu.async_preview(home.hass, "owner_bad", "less")
    assert ls["weight_to"] == 0.5


@pytest.mark.parametrize("action", ["less", "move", "delete"])
async def test_each_change_is_backed_up_first_and_undone_exactly(home, action):
    was = copy.deepcopy(next(p for p in home.cal.data["points"] if p["id"] == "owner_bad"))
    done = await cu.async_act(home.hass, "owner_bad", action)
    assert home.backups and home.backups[0][1] == ("padspan_ha.calibration",) and home.backups[0][2] == "cleanup"
    now = next((p for p in home.cal.data["points"] if p["id"] == "owner_bad"), None)
    if action == "delete":
        assert now is None
    elif action == "less":
        assert now["weight"] == 0.5
    else:
        assert math.dist((now["x_m"], now["y_m"]), BAD_READS_FROM) < 1.0
    assert f"robot_cleanup:point_{ {'less': 'less', 'move': 'moved', 'delete': 'deleted'}[action] }".replace(" ", "") in home.counted
    await cu.async_undo(home.hass, done["undo"])
    back = next(p for p in home.cal.data["points"] if p["id"] == "owner_bad")
    if action == "move":
        assert (back["x_m"], back["y_m"]) == (was["x_m"], was["y_m"])
    else:
        assert back == was
    with pytest.raises(cu.CleanupRefused) as e:
        await cu.async_undo(home.hass, done["undo"])
    assert e.value.code == "undone"


async def test_no_backup_no_change(home, monkeypatch):
    async def _fail(h, note, keys, **kw):
        return None
    monkeypatch.setattr(ws_backup, "_auto_backup", _fail)
    before = copy.deepcopy(home.cal.data["points"])
    with pytest.raises(cu.CleanupRefused) as e:
        await cu.async_act(home.hass, "owner_bad", "delete")
    assert e.value.code == "backup_failed" and home.cal.data["points"] == before


async def test_kept_it_leaves_the_list_and_nothing_in_calibration_changes(home):
    before = copy.deepcopy(home.cal.data["points"])
    assert (await cu.async_act(home.hass, "owner_bad", "keep"))["done"] == "keep"
    assert home.cal.data["points"] == before and home.backups == []
    assert (await cu.async_check(home.hass))["points"] == []
    with pytest.raises(cu.CleanupRefused) as e:
        await cu.async_act(home.hass, "owner_bad", "delete")
    assert e.value.code == "not_listed"


async def test_a_receivers_older_readings_set_aside_and_put_back_exactly(home, monkeypatch):
    from custom_components.padspan_ha import radio_check as rc
    named = {"source": "c", "name": "C", "kind": "changed", "strong": True, "agree": ["changed"], "placed": None,
             "found": None, "since": {"after": "2026-11-05T00:00:00+00:00", "before": "2026-11-20T00:00:00+00:00"},
             "tests": {}}
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [copy.deepcopy(named)], "spots": {}})
    before = copy.deepcopy(home.cal.data["points"])
    done = await cu.async_radio_act(home.hass, "c", "aside")
    old = [p for p in home.cal.data["points"] if p["collected_at"] < "2026-11-20"]
    assert old and all(all(r["source"] != "c" for r in p["scanner_readings"]) for p in old)
    newer = [p for p in home.cal.data["points"] if p["collected_at"] >= "2026-11-20"]
    assert newer and all(any(r["source"] == "c" for r in p["scanner_readings"]) for p in newer)
    assert home.vs.data["cleanup"]["aside"]["c"]["readings"] and "robot_cleanup:radio_aside" in home.counted
    await cu.async_undo(home.hass, done["undo"])
    norm = lambda pts: [{**p, "scanner_readings": sorted(p["scanner_readings"], key=lambda r: r["source"])} for p in pts]  # noqa: E731
    assert norm(home.cal.data["points"]) == norm(before) and "c" not in home.vs.data["cleanup"]["aside"]


async def test_a_receiver_moved_where_it_fits_and_back(home, monkeypatch):
    from custom_components.padspan_ha import radio_check as rc
    named = {"source": "e", "name": "E", "kind": "misplaced", "strong": True, "agree": ["fits", "pauses"],
             "placed": {"x_m": 5.0, "y_m": 4.0, "floor_id": "main"}, "found": {"x_m": 6.0, "y_m": 2.0, "floor_id": "main"},
             "since": None, "tests": {}}
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [copy.deepcopy(named)], "spots": {}})
    done = await cu.async_radio_act(home.hass, "e", "move")
    assert home.moves[-1] == ("e", 6.0, 2.0, "main") and home.backups[-1][1] == ("padspan_ha.fabric",)
    await cu.async_undo(home.hass, done["undo"])
    assert home.moves[-1][:3] == ("e", RX["e"][0], RX["e"][1])
    # Placed right: off the list while the verdict stays the same.
    assert (await cu.async_radio_act(home.hass, "e", "right"))["done"] == "right"
    assert (await cu.async_check(home.hass, force=True))["radios"] == []
