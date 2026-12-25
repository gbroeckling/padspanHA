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
             for i, (dx, dy) in enumerate(((0, 0), (0, 0.6), (0, -0.6), (0, 1.2), (0, -1.2), (0, 1.8)))]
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
    assert raw > 0 and fair["points"] == [] and fair["by_radio"]["c"] >= 2        # the receiver's strikes, not theirs
    # And a point that is bad for itself stays listed whatever receiver is suspected.
    cal2, robot2 = _house()
    assert [p["id"] for p in vf.cleanup_points(cal2, robot2, suspects={"c"})["points"]] == ["owner_bad"]


# ── the owner's changes (cleanup.py) ─────────────────────────────────────────

def _store(points):
    cs = CalibrationStore.__new__(CalibrationStore)
    cs.hass = SimpleNamespace(data={DOMAIN: {}})
    cs.data = {"points": copy.deepcopy(points), "model": {}}
    cs.store = SimpleNamespace(async_save=AsyncMock())
    cs.rf_points_changed = lambda: setattr(cs, "_rf_changes", getattr(cs, "_rf_changes", 0) + 1)
    return cs


@pytest.fixture
def home(monkeypatch):
    cal_pts, robot = _house()
    # The robot's spots as the room runs' calibration points (labelled [robot]).
    cal = _store(cal_pts + robot)
    moves: list = []
    positions = _positions()

    async def _move(src, x, y, z, floor, map_id=None):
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
    named = {"source": "c", "name": "C", "kind": "changed", "agree": ["changed"], "placed": None,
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
    named = {"source": "e", "name": "E", "kind": "misplaced", "agree": ["fits"],
             "placed": {"x_m": 5.0, "y_m": 4.0, "floor_id": "main"}, "found": {"x_m": 6.0, "y_m": 2.0, "floor_id": "main"},
             "since": None, "tests": {}}
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [copy.deepcopy(named)], "spots": {}})
    done = await cu.async_radio_act(home.hass, "e", "move")
    assert home.moves[-1] == ("e", 6.0, 2.0, "main") and home.backups[-1][1] == ("padspan_ha.fabric",)
    await cu.async_undo(home.hass, done["undo"])
    assert home.moves[-1][:3] == ("e", RX["e"][0], RX["e"][1])
    # Placed right: off the list while the verdict stays the same; an answer is a change with its Undo like any other.
    said = await cu.async_radio_act(home.hass, "e", "right")
    assert said["done"] == "right" and (await cu.async_check(home.hass, force=True))["radios"] == []
    assert [(u["action"], u["source"], u["done"]) for u in (await cu.async_check(home.hass))["undo"]][0] == ("right", "e", False)
    await cu.async_undo(home.hass, said["undo"])
    assert [r["source"] for r in (await cu.async_check(home.hass))["radios"]] == ["e"]
    with pytest.raises(cu.CleanupRefused):
        await cu.async_undo(home.hass, said["undo"])                              # never twice


# ── a stay is one row, and one test says what a change does ──────────────────

def _stay(home, n=12, label="Carried tag"):
    """The bad point n times over: the owner stood there with one tag and took it n times (or, "[auto] ...", a pinned
    beacon's own copies, read while it was 8 m away)."""
    bad = next(p for p in home.cal.data["points"] if p["id"] == "owner_bad")
    home.cal.data["points"] = [p for p in home.cal.data["points"] if p["id"] != "owner_bad"] + [
        {**copy.deepcopy(bad), "id": f"auto{i}", "label": label, "device_id": "keys"} for i in range(n)]
    home.cal.rf_points_changed()
    return [p["id"] for p in home.cal.data["points"] if p["label"] == label]


async def test_a_beacons_stay_is_one_row_one_change_and_one_undo(home):
    ids = _stay(home)
    (row,) = (await cu.async_check(home.hass))["points"]
    assert sorted(row["ids"]) == sorted(ids) and row["id"].startswith("stay_") and row["sender"] == "owner"
    pv = await cu.async_preview(home.hass, row["id"], "delete")
    assert pv["n"] == len(ids) and pv["owner"] is True and pv["after"]["right"] >= pv["before"]["right"]
    before = copy.deepcopy(home.cal.data["points"])
    done = await cu.async_act(home.hass, row["id"], "delete")
    assert not {p["id"] for p in home.cal.data["points"]} & set(ids) and len(home.backups) == 1
    saves = home.cal.store.async_save.await_count
    await cu.async_undo(home.hass, done["undo"])
    assert sorted(home.cal.data["points"], key=lambda p: p["id"]) == sorted(before, key=lambda p: p["id"])
    assert home.cal.store.async_save.await_count == saves + 1                     # one save, not one per point
    # Kept: the row stays away though its copies come and go; and Keep it has its Undo too.
    kept = await cu.async_act(home.hass, row["id"], "keep")
    assert (await cu.async_check(home.hass))["points"] == []
    await cu.async_undo(home.hass, kept["undo"])
    assert [r["id"] for r in (await cu.async_check(home.hass))["points"]] == [row["id"]]
    await cu.async_act(home.hass, row["id"], "keep")
    home.cal.data["points"] = [p for p in home.cal.data["points"] if p["id"] != ids[0]]
    home.cal.rf_points_changed()
    assert (await cu.async_check(home.hass))["points"] == []


async def test_nobody_is_asked_about_a_pinned_beacons_own_points(home):
    """The owner, 2026-12-11: "What is with you and the non fixed beacons!!! Keys are keys, they move around!!!". PadSpan's
    own points of a pinned beacon are never a row to judge here; they go with its pin, and this card deletes none."""
    ids = _stay(home, label="[auto] Keys")
    assert (await cu.async_check(home.hass, force=True))["points"] == []
    assert set(ids) <= {p["id"] for p in home.cal.data["points"]}


async def test_a_moved_point_is_drawn_where_it_now_is(home):
    """Its place on a picture follows its metres. Move it had left the point drawn where it had been."""
    bad = next(p for p in home.cal.data["points"] if p["id"] == "owner_bad")
    bad.update(map_id="plan1", x_frac=0.1, y_frac=0.1)
    seen = []
    home.cal._model = SimpleNamespace(metres_to_map_frac=lambda x, y, mid: (seen.append(mid) or (x / 20.0, y / 20.0)))
    (row,) = (await cu.async_check(home.hass))["points"]
    done = await cu.async_act(home.hass, row["id"], "move")
    now = next(p for p in home.cal.data["points"] if p["id"] == "owner_bad")
    assert (now["x_frac"], now["y_frac"]) == (round(now["x_m"] / 20.0, 4), round(now["y_m"] / 20.0, 4)) and "plan1" in seen
    await cu.async_undo(home.hass, done["undo"])
    back = next(p for p in home.cal.data["points"] if p["id"] == "owner_bad")
    assert (back["x_frac"], back["y_frac"]) == (round(back["x_m"] / 20.0, 4), round(back["y_m"] / 20.0, 4))


def test_a_reading_that_became_a_calibration_point_is_one_spot_not_two():
    """The slider's new points are the Beacon program's own readings: the fabric's test and this card counted such a
    spot twice."""
    pts = [{"id": "cp1", "label": "[robot] bo_1 Kitchen (tag 0.1 m above the floor)", "x_m": 2.0, "y_m": 2.0, "floor_id": "main"},
           {"id": "cp2", "label": "by hand", "x_m": 5.0, "y_m": 5.0, "floor_id": "main"}]
    reads = [{"id": "beacon:a", "outing": "bo_1", "x_m": 2.1, "y_m": 2.0, "floor_id": "main"},      # that point
             {"id": "beacon:b", "outing": "bo_1", "x_m": 6.0, "y_m": 2.0, "floor_id": "main"},      # the same clean, elsewhere
             {"id": "beacon:c", "outing": "bo_2", "x_m": 2.0, "y_m": 2.0, "floor_id": "main"},      # another clean's reading
             {"id": "beacon:d", "outing": "", "x_m": 5.0, "y_m": 5.0, "floor_id": "main"}]
    assert [r["id"] for r in vf.readings_beside(pts, reads)] == ["beacon:b", "beacon:c", "beacon:d"]
    assert vf.readings_beside([], reads) == reads


def test_a_spot_with_no_point_near_it_blames_none():
    cal, robot = _house()
    near_bad = [p for p in cal if math.dist((p["x_m"], p["y_m"]), BAD_READS_FROM) > 2 * vf.BEATEN_M]
    assert vf.cleanup_points(near_bad, robot[:6])["points"] == []


async def test_the_preview_says_what_live_positions_would_do_by_the_one_test(home, monkeypatch):
    from custom_components.padspan_ha import fabric_judge as fj
    seen = []
    site = SimpleNamespace(positions={s: (*xy, "main") for s, xy in RX.items()}, abs_z={}, floor_bases={})
    home.hass.data[DOMAIN]["presence_coordinator"] = SimpleNamespace(spatial_site=lambda src, walls=None, shaped=False: site)

    def _judge(points, s, at, **kw):
        seen.append((len(points), s.positions["e"][:2], kw.get("leave")))
        right = 30 - len(seen)                       # every later one worse
        one = {"spots": 40, "median_m": 2.0, "room_spots": 40, "rooms_right": right, "loss": 1 - right / 40}
        return {"own": {k: dict(one) for k in kw["kinds"]}, "robot": {k: dict(one) for k in kw["kinds"]}}
    from custom_components.padspan_ha import radio_check as rc
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [], "spots": {}})
    monkeypatch.setattr(fj, "judge", _judge)
    pv = await cu.async_preview(home.hass, "owner_bad", "delete")
    assert seen[0][0] == seen[1][0] + 1 and seen[0][2] == seen[1][2] == {"owner_bad"}       # the same spots asked twice
    assert pv["live"]["before"] == 58 and pv["live"]["after"] == 56 and pv["worse"] is pv["live"]["worse"]
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [{
        "source": "e", "name": "E", "kind": "misplaced", "agree": ["fits"], "placed": {}, "since": None, "tests": {},
        "found": {"x_m": 6.0, "y_m": 2.0, "floor_id": "main"}}], "spots": {}})
    await cu.async_check(home.hass, force=True)
    mv = await cu.async_radio_preview(home.hass, "e")
    assert seen[3][1] == (6.0, 2.0) and mv["live"]["n"] == 80 and home.moves == [] and home.backups == []


async def test_every_card_names_the_same_receivers_and_points(home, monkeypatch):
    """One check, both cards (the owner's form, 2026-12-11): "What the robot found" and Find mistakes had named four
    other receivers than Cleanup did, two of them placed right."""
    from custom_components.padspan_ha import radio_check as rc
    fit = {"spots": 30, "rms_before": 7.0, "rms_after": 5.0}
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [
        {"source": "e", "name": "E", "kind": "misplaced", "agree": ["changed", "fits"], "placed": {"room": "Hall"},
         "found": {"x_m": 6.0, "y_m": 2.0, "floor_id": "main", "distance_m": 3.0}, "since": None, "tests": {"fits": fit}},
        {"source": "c", "name": "C", "kind": "changed", "agree": ["changed"], "placed": {}, "found": None,
         "since": {"after": "2026-11-05", "before": "2026-11-20"}, "tests": {"fits": None}}], "spots": {}})
    theirs = {"findings": [{"source": "d", "name": "D", "kind": "other_floor", "spots": 9}], "fine": [{"source": "e", "name": "E"}],
              "thin": [], "points": 30, "found": [
        {"id": "f_1", "kind": "other_floor", "group": "placement", "source": "d"},
        {"id": "f_2", "kind": "weak", "group": "operation", "source": "e"},
        {"id": "f_3", "kind": "opening", "group": "doors"}]}
    out = await cu.one_check(home.hass, home.vs, theirs)
    assert [(f["source"], f["kind"], f["rms_after"]) for f in out["findings"]] == [("e", "moved", 5.0)]
    assert [f["source"] for f in out["fine"]] == ["d"]                           # checked, and nothing to say of it
    assert [(f["id"], f["kind"]) for f in out["found"]] == [("cu_e", "moved"), ("cu_c", "changed"), ("f_3", "opening"),
                                                            ("cu_owner_bad", "cal_pull")]
    # Said to be right on either card: gone from both.
    await cu.async_radio_act(home.hass, "e", "right")
    assert "e" not in [f["source"] for f in (await cu.one_check(home.hass, home.vs, theirs))["findings"]]
    # The Beacon program off: Find mistakes alone, no list of everything.
    assert "found" not in await cu.one_check(home.hass, home.vs, {k: v for k, v in theirs.items() if k != "found"})


async def test_one_tests_doubt_is_shown_nowhere_and_only_spares_points(home, monkeypatch):
    """The owner, 2026-12-11: "speaking only when two agree or one is very strong". A receiver one test doubts is on
    no card; it is still no reason to blame a point, unless the owner said it is placed right."""
    from custom_components.padspan_ha import radio_check as rc
    asked = []
    real = vf.cleanup_points

    def _points(cal, robot, suspects, dismissed, **kw):
        asked.append(set(suspects))
        return real(cal, robot, suspects, dismissed, **kw)
    monkeypatch.setattr(vf, "cleanup_points", _points)
    monkeypatch.setattr(rc, "check", lambda *a, **k: {"radios": [], "doubted": ["c", "a"], "spots": {}})
    assert (await cu.async_check(home.hass, force=True))["radios"] == [] and asked[-1] == {"c", "a"}
    home.vs.data["cleanup"]["radios_ok"]["a"] = "misplaced"
    out = await cu.async_check(home.hass, force=True)
    assert out["radios"] == [] and asked[-1] == {"c"} and [p["id"] for p in out["points"]] == ["owner_bad"]
    found = await cu.one_check(home.hass, home.vs, {"findings": [{"source": "d", "name": "D", "kind": "moved", "spots": 9}], "fine": [], "found": []})
    assert found["findings"] == [] and [f["kind"] for f in found["found"]] == ["cal_pull"]


async def test_the_check_reads_every_reading_of_the_program_apart_from_calibration(home, monkeypatch):
    """A pause that became a calibration point is told to the check as the program's, so it is never counted twice."""
    from custom_components.padspan_ha import radio_check as rc
    from custom_components.padspan_ha import robot_beacon as rb
    seen = {}
    monkeypatch.setattr(rb, "clean_owners", lambda h: [{"id": "ou_1", "undone": False, "beacon": True}])
    monkeypatch.setattr(vf, "beacon_points", lambda records: [{"id": "beacon:1", "outing": "ou_1", "label": "[robot] beacon Hall",
                                                               "x_m": 1.0, "y_m": 1.0, "floor_id": "main", "scanner_readings": []}])
    monkeypatch.setattr(rc, "check", lambda *a, **k: seen.update(program=a[4], **k) or {"radios": [], "doubted": [], "spots": {}})
    await cu.async_check(home.hass, force=True)
    assert [p["id"] for p in seen["program"]] == ["beacon:1"] and seen["cleans"] == {"ou_1"}


def test_leaving_a_receiver_out_is_no_answer_to_a_doubt():
    assert cu.RADIO_ACTIONS == ("move", "aside", "right")
    from pathlib import Path
    card = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "cleanup_card.js").read_text(encoding="utf-8")
    assert "excluded_scanners" not in card and "settings_set" not in card
