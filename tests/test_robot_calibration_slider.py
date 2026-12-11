"""The robot calibration slider and the fell-off alarm (the owner, 2026-12-11).

"Add a weight slider on card to have it, 1 major, 2 med, 3 minimal. This will determine how much the calibration is
tuned on each run. Have an emergency sensing routing to detect if the beacon has fallen off, and a flashing beacon fell
off on last run", then "don't change calibration points, add new ones where needed!", "heavy, med, light", "First
option for lite setting", and by form: a spot visited again by slider position (Heavy and Medium share the level's
weight, Light and Off add nothing there), room runs and cleaning pauses alike; the phone and the Atlas's robot button
told when the tag falls off; Apply to earlier runs kept.

vacuum_use.place_weight / decide_stop / LiveWatch (pure), and the Beacon program's points, Undo and alarm on the rig.
"""

from __future__ import annotations

import math

import pytest

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import vacuum_use as vu
from custom_components.padspan_ha import ws_backup
from custom_components.padspan_ha.const import DATA_CALIBRATION, DOMAIN
from tests.robot_beacon_rig import DOCK, FLOOR, RX, TRACK, Rig, rssi_at


def _stop(x, y, room="Kitchen", floor="main", map_id="m1"):
    return {"x_m": x, "y_m": y, "room": room, "floor_id": floor, "map_id": map_id}


def _pt(pid, x, y, label="By the sink", room="Kitchen", floor="main", **kw):
    return {"id": pid, "label": label, "room": room, "floor_id": floor, "x_m": x, "y_m": y, **kw}


# ── the levels (vacuum_use.place_weight) ─────────────────────────────────────

def test_off_or_no_level_adds_nothing_anywhere():
    for level in (None, "off", "bogus"):
        assert vu.place_weight(level, _stop(5, 5), []) is None
        assert vu.decide_stop(level, _stop(5, 5), [], {}, [], {"id": "rr_a"}) is None


def test_light_only_a_gap_in_a_thin_room_or_where_padspan_is_off():
    thin = [_pt("a", 9, 9), _pt("b", 9, 8)]                                 # two points in the Kitchen
    full = thin + [_pt("c", 8, 9)]                                          # three: not thin
    assert vu.place_weight("light", _stop(2, 2), thin) == vu.LIGHT_W        # a gap in a thin room
    assert vu.place_weight("light", _stop(2, 2), full) is None              # a gap, but the room has 3
    assert vu.place_weight("light", _stop(2, 2), full, off_m=1.5) == vu.LIGHT_W   # ...unless PadSpan is off there
    assert vu.place_weight("light", _stop(9.5, 9), thin) is None            # covered: a point within 1 m
    assert vu.place_weight("light", _stop(9.5, 9), thin, off_m=3.0) is None   # covered stays covered on Light


def test_medium_any_gap_or_a_fresh_point_where_padspan_is_off():
    pts = [_pt("a", 1, 1), _pt("b", 9, 9), _pt("c", 8, 9), _pt("d", 9, 8)]
    assert vu.place_weight("medium", _stop(5, 5), pts) == vu.MEDIUM_W       # a gap, whatever the room holds
    assert vu.place_weight("medium", _stop(1.5, 1), pts) is None            # covered and PadSpan right
    assert vu.place_weight("medium", _stop(1.5, 1), pts, off_m=1.2) == vu.MEDIUM_W   # covered, PadSpan off
    assert vu.place_weight("medium", _stop(1.5, 1), pts, off_m=math.inf) == vu.MEDIUM_W   # another floor
    assert vu.place_weight("medium", _stop(1.5, 1), pts, off_m=0.9) is None


def test_heavy_wherever_no_robot_point_is_near_and_where_padspan_is_off():
    own = [_pt("a", 1, 1)]
    robot = [_pt("r", 1, 1, label="[robot] rr_a Kitchen (tag 0.1 m above the floor)")]
    assert vu.place_weight("heavy", _stop(1.3, 1), own) == vu.HEAVY_W       # beside the owner's point: still adds
    assert vu.place_weight("heavy", _stop(1.3, 1), robot) is None           # a robot point within 0.5 m
    assert vu.place_weight("heavy", _stop(1.6, 1), robot) == vu.HEAVY_W     # 0.6 m: a new spot
    assert vu.place_weight("heavy", _stop(1.3, 1), robot, off_m=2.0) == vu.HEAVY_W


def test_a_point_on_another_floor_never_covers_a_spot_and_one_with_no_floor_always_does():
    upstairs = [_pt("u", 5, 5, floor="upper")]
    nowhere = [_pt("n", 5, 5, floor="")]
    assert vu.place_weight("medium", _stop(5, 5), upstairs) == vu.MEDIUM_W
    assert vu.place_weight("medium", _stop(5, 5), nowhere) is None          # fewer added, never more


def test_the_levels_before_the_slider_read_as_its_steps_and_only_the_slider_turns_the_program_on():
    class VS:
        def __init__(self, robot):
            self.data = {"robot": robot}
    assert [vu.level_of(VS({"use": u})) for u in ("full", "fill", "none")] == ["heavy", "medium", "off"]
    assert vu.level_of(VS({})) is None and vu.level_picked(VS({"use": "full"})) is None
    assert vu.level_of(VS({"use": "full", "level": "light"})) == "light" == vu.level_picked(VS({"level": "light"}))
    assert vu.run_level({"use": "fill"}) == "medium" and vu.run_level({"level": "heavy", "use": "none"}) == "heavy"


# ── a spot visited again (vacuum_use.decide_stop) ───────────────────────────

def test_a_revisit_shares_the_spot_on_heavy_and_medium_and_adds_nothing_on_light():
    runs = [{"id": "rr_one", "undone": False}, {"id": "bo_clean", "undone": False, "beacon": True}]
    for owner in ("rr_one", "bo_clean"):                                    # a room run's or a clean's visit alike
        pts = [_pt("p1", 2.0, 2.0, label=f"[robot] {owner} Kitchen (tag 0.1 m above the floor)",
                   robot_spot="m1#aaaa", robot_weight=1.0, weight=1.0)]
        me = {"id": "rr_two"}
        assert vu.decide_stop("heavy", _stop(2.2, 2.0), pts, {}, runs, me) == vu.HEAVY_W
        assert vu.decide_stop("medium", _stop(2.2, 2.0), pts, {}, runs, me) == vu.MEDIUM_W
        assert vu.decide_stop("light", _stop(2.2, 2.0), pts, {}, runs, me) is None
        assert vu.decide_stop("off", _stop(2.2, 2.0), pts, {}, runs, me) is None
        # Another room, another map, its own earlier visit, or an undone owner: no group, the level's rule alone.
        assert vu.decide_stop("medium", _stop(2.2, 2.0, room="Hall"), pts, {}, runs, me) is None   # covered
        assert vu.decide_stop("heavy", _stop(2.2, 2.0, map_id="m2"), pts, {}, runs, me) is None    # robot near
    gone = [{"id": "rr_one", "undone": True}]
    pts = [_pt("p1", 2.0, 2.0, label="[robot] rr_one Kitchen (tag 0.1 m above the floor)", robot_spot="m1#aaaa")]
    assert vu.decide_stop("medium", _stop(2.2, 2.0), pts, {}, gone, {"id": "rr_two"}) is None


# ── the live fell-off check (vacuum_use.LiveWatch) ──────────────────────────

def _win(x, y, tag=None, room="Kitchen", jitter=0.0, n=12):
    """A 20 s window where the robot was, each receiver's samples of a tag at `tag` (the robot itself: riding)."""
    tx, ty = tag or (x, y)
    reads = [{"source": s, "rssi_samples": [rssi_at(tx, ty, s) + jitter * ((i % 3) - 1) for i in range(n)]} for s in RX]
    return vu.stop_record(x, y, FLOOR, room, "", "", reads)


def test_a_riding_tag_never_says_off_and_proves_itself_on():
    lw, said = vu.LiveWatch(), []
    for x, y in TRACK[:: 4]:
        said.append(lw.step(_win(x, y, jitter=0.6)))
    assert "off" not in said and "on" in said


def test_a_tag_lying_still_says_off_once_the_robot_is_far_twice_in_a_row():
    lie = TRACK[0]
    lw = vu.LiveWatch()
    assert lw.step(_win(*lie)) is None                                      # the anchor
    assert lw.step(_win(lie[0] + 0.5, lie[1], tag=lie, jitter=0.4)) is None  # not far yet: nothing said
    assert lw.step(_win(lie[0] + 2.5, lie[1], tag=lie, jitter=0.4)) is None  # far, frozen: one
    assert lw.step(_win(lie[0] + 4.0, lie[1] + 1.0, tag=lie, jitter=0.4)) == "off"   # two in a row


def test_too_few_samples_or_a_doubtful_window_says_nothing_and_starts_again():
    lw = vu.LiveWatch()
    assert lw.step(_win(1, 1, n=3)) is None and lw.anchor is None           # under N_MIN: not even an anchor
    lw.step(_win(1, 1))
    lw.step(_win(4, 1, tag=(1, 1)))                                         # frozen once
    assert lw.frozen == 1
    lw.step(_win(7, 1))                                                      # it moved after all
    assert lw.frozen == 0


# ── the Beacon program's points, Undo and the alarm (the rig) ────────────────

class _Cal:
    def __init__(self):
        self.points, self.made, self.weights_set = [], 0, []

    def list_points(self):
        return list(self.points)

    async def async_add_point(self, point, auto_cap=None):
        self.made += 1
        p = {**point, "id": f"cp_{self.made}"}
        self.points.append(p)
        return p

    async def async_delete_points(self, ids):
        before = len(self.points)
        self.points = [p for p in self.points if p["id"] not in ids]
        return before - len(self.points)

    async def async_set_weights(self, weights):
        self.weights_set.append(dict(weights))
        for p in self.points:
            if p["id"] in weights:
                p["weight"] = max(1e-3 if p.get("robot_spot") else 0.1, min(10.0, float(weights[p["id"]])))
        return len(weights)


@pytest.fixture
def house(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path)

    def paused():
        for dt in (20, 45, 70):                                             # the store's ticks go on while it listens:
            rig.at(dt, lambda: rig.tick(move=False))                        # fresh positions (the "fresh" gate)
    rig.robot.on_pause = paused
    cal = _Cal()
    rig.hass.data[DOMAIN][DATA_CALIBRATION] = cal
    backups: list = []

    async def _backup(hass, note, keys, **kw):
        backups.append(kw.get("slot"))
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)
    told: list = []

    async def _send(hass, preferred, email, title, message, *a, **k):
        told.append((title, message))
        return "notify.phone"
    from custom_components.padspan_ha import alert_store, presence_coordinator
    monkeypatch.setattr(presence_coordinator, "async_send_follow_notify", _send)
    monkeypatch.setattr(alert_store, "follow_alert_targets", lambda hass: [("notify.phone", "")])
    return rig, cal, backups, told


async def _one_clean(rig, ticks=0):
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()
    for _ in range(ticks):
        await rig.tick()
        await rig.drain()
    await rig.dock()
    await rig.drain()
    outs = await rig.records("outing")
    return outs[-1]


async def test_with_the_slider_never_set_nothing_goes_into_calibration(house):
    rig, cal, backups, _told = house
    rig.vs.data["robot"]["use"] = "full"                                    # a room runs' choice: not the slider
    out = await _one_clean(rig)
    await rig.eng.async_answer(out["id"], True)
    await rig.drain()
    assert cal.points == [] and backups == []


async def test_a_pause_answered_yes_becomes_one_new_point_and_its_clean_undoes_exactly_it(house):
    rig, cal, backups, _told = house
    rig.vs.data["robot"]["level"] = "medium"
    out = await _one_clean(rig)
    (pause,) = [p for p in await rig.records("pause") if p.get("outing") == out["id"]]
    assert pause.get("stream") != "survey"
    if out["tag"].get(pause["id"]) == "held":
        assert cal.points == []                                             # held: nothing until the answer
        await rig.eng.async_answer(out["id"], True)
        await rig.drain()
    assert len(cal.points) == 1 and backups == ["robot_beacon"]
    (p,) = cal.points
    assert p["weight"] == vu.MEDIUM_W and p["label"].startswith(f"[robot] {out['id']} ")
    assert (p["x_m"], p["y_m"]) == (pause["truth"]["x_m"], pause["truth"]["y_m"]) and p["device_height_m"] == 0.1
    assert "robot_dwell:point_added" in rig.counted
    # Decided once: asked again (another answer, a restart), it adds nothing.
    assert await rig.eng._add_points(out["id"]) == 0 and len(cal.points) == 1
    block = rb.status_block(rig.hass, rig.vs)["points"]
    assert block["level"] == "medium" and block["cleans"][0]["outing"] == out["id"] and block["cleans"][0]["n"] == 1
    done = await rig.eng.async_undo_points(out["id"])
    assert done["removed"] == 1 and cal.points == [] and cal.weights_set == []
    assert "robot_dwell:points_undone" in rig.counted
    with pytest.raises(rb.vr.RunRefused) as e:
        await rig.eng.async_undo_points(out["id"])
    assert e.value.code == "undone"


async def test_no_backup_no_point(house, monkeypatch):
    rig, cal, _backups, _told = house
    rig.vs.data["robot"]["level"] = "heavy"

    async def _fail(hass, note, keys, **kw):
        return None
    monkeypatch.setattr(ws_backup, "_auto_backup", _fail)
    out = await _one_clean(rig)
    await rig.eng.async_answer(out["id"], True)
    await rig.drain()
    assert cal.points == [] and "robot_dwell:points_not_backed_up" in rig.counted


async def test_a_riding_tag_through_a_whole_clean_raises_no_alarm(house, monkeypatch):
    rig, _cal, _b, told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)                          # the rig's sampler: 2 packets a tick
    await _one_clean(rig, ticks=40)
    assert "tag_off" not in rig.cfg and told == [] and "robot_dwell:tag_off_live" not in rig.counted


async def test_a_tag_lying_still_raises_the_alarm_once_stops_the_pauses_and_tells_the_phone(house, monkeypatch):
    rig, cal, _b, told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    rig.vs.data["robot"]["level"] = "heavy"
    rig.eng.start()
    rig.mark()
    rig.begin()
    rig.lying = TRACK[0]                                                     # it fell off at once
    for _ in range(40):
        await rig.tick()
        await rig.drain()
    off = rig.cfg.get("tag_off")
    assert isinstance(off, dict) and off["how"] in ("live", "watch") and "robot_dwell:tag_off_live" in rig.counted
    n = len(rig.sent("pause"))
    for _ in range(20):
        await rig.tick()
        await rig.drain()
    assert len(rig.sent("pause")) == n                                      # no pause while it stands
    assert len(told) == 1 and "fell off" in told[0][0]                      # once a clean
    st = rb.status_block(rig.hass, rig.vs)
    assert st["tag_off"]["how"] == off["how"] and rb.atlas_block(rig.hass, rig.vs)["tag_off"] is True
    await rig.dock()
    await rig.drain()
    assert cal.points == []                                                 # nothing from that clean
    assert (await rig.eng.async_act("beacon_tag_back"))["done"] == "tag_back"
    assert "tag_off" not in rig.cfg and "robot_dwell:tag_back_owner" in rig.counted
    assert (await rig.eng.async_act("beacon_tag_back"))["done"] == "nothing"


async def test_a_clean_that_proves_the_tag_rides_clears_the_alarm(house, monkeypatch):
    rig, _cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    rig.cfg["tag_off"] = {"since": "2026-12-11T10:00:00+00:00", "how": "live", "outing": "bo_old", "room": "",
                            "told": "bo_old"}
    rig.eng.start()
    rig.mark()
    rig.begin()
    for _ in range(40):
        await rig.tick()
        await rig.drain()
    assert "tag_off" not in rig.cfg and "robot_dwell:tag_back_on" in rig.counted


async def test_the_dock_check_finds_a_tag_that_is_not_at_the_dock_after_a_clean(house, monkeypatch):
    rig, _cal, _b, told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 1e9)                           # the dock check alone
    night = {"v": 1, "kind": "dock", "id": "bd_night", "ts": rig.t - 3600.0, "when": "night", "outing": None,
             "truth": {"x_m": DOCK[0], "y_m": DOCK[1], "floor_id": FLOOR},
             "readings": {"t0": 0, "sampler": "every",
                          "rx": {s: [[t, 2, round(rssi_at(*DOCK, s) + 0.3 * ((t % 3) - 1), 1)] for t in range(5, 100)]
                                 for s in RX}}}
    await rig.store.async_append(night)
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()
    rig.lying = TRACK[len(TRACK) // 2]                                      # fell off late, far from the dock
    await rig.dock()
    await rig.drain()
    assert rig.cfg.get("tag_off", {}).get("how") == "dock" and "robot_dwell:tag_off_dock" in rig.counted
    assert len(told) == 1


async def test_a_night_reading_taken_while_the_alarm_stood_is_never_the_fingerprint(house, monkeypatch):
    rig, _cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 1e9)
    lie = TRACK[len(TRACK) // 2]
    night = {"v": 1, "kind": "dock", "id": "bd_night", "ts": rig.t - 3600.0, "when": "night", "outing": None,
             "tag_off": True, "truth": {"x_m": DOCK[0], "y_m": DOCK[1], "floor_id": FLOOR},
             "readings": {"t0": 0, "sampler": "every",
                          "rx": {s: [[t, 2, rssi_at(*lie, s)] for t in range(5, 100)] for s in RX}}}
    await rig.store.async_append(night)
    await _one_clean(rig)
    assert "tag_off" not in rig.cfg


# ── Tighten never corrects twice (robot_beacon_tighten.cal_since) ────────────

def test_a_rooms_correction_is_learnt_only_from_readings_after_its_newest_point():
    from custom_components.padspan_ha import robot_beacon_tighten as T
    pts = [{"room": "Kitchen", "floor_id": "main", "collected_at": "2026-12-11T10:00:00+00:00"},
           {"room": "Kitchen", "floor_id": "main", "collected_at": "2026-12-11T12:00:00+00:00"},
           {"room": "Hall", "floor_id": "main", "collected_at": 1_000.0},
           {"room": "", "floor_id": "main", "collected_at": "2026-12-11T13:00:00+00:00", "x_m": 99, "y_m": 99}]
    since = T.cal_since(pts, {})
    assert set(since) == {("main", "Kitchen"), ("main", "Hall")}
    from datetime import datetime
    assert since[("main", "Kitchen")] == datetime.fromisoformat("2026-12-11T12:00:00+00:00").timestamp()
    rows = [{"id": "a", "ts": since[("main", "Kitchen")] - 1, "room": "Kitchen", "truth_room": "Kitchen"},
            {"id": "b", "ts": since[("main", "Kitchen")] + 1, "room": "Kitchen", "truth_room": "Kitchen"},
            {"id": "c", "ts": since[("main", "Kitchen")] + 1, "room": "Hall", "truth_room": "Kitchen"},
            {"id": "d", "ts": 500.0, "room": "Hall", "truth_room": "Hall"}]
    import custom_components.padspan_ha.robot_beacon_tighten as mod
    full = [{**r, "outing": "o", "floor_id": "main", "cell": r["id"], "tx": 0, "ty": 0, "gx": 1, "gy": 1,
             "same_floor": True} for r in rows]
    orig = mod._rows
    try:
        mod._rows = lambda *a, **k: full
        used = mod.build([], {}, {}, {}, since)["used"]
        assert used == 2                                                    # b and c: newer than both rooms' points
        assert mod.build([], {}, {}, {}, None)["used"] == 4
    finally:
        mod._rows = orig
