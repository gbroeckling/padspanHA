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


def test_a_tag_lying_still_says_off_once_the_robot_is_far_six_times_in_a_row():
    lie = TRACK[0]
    lw = vu.LiveWatch()
    assert lw.step(_win(*lie)) is None                                      # the anchor
    assert lw.step(_win(lie[0] + 0.5, lie[1], tag=lie, jitter=0.4)) is None  # not far yet: nothing said
    # Far and frozen, window after window: "off" only on the LIVE_FROZEN-th (2026-12-14: two in a row, 40 s, told the
    # owner's phone his tag fell off when it never had).
    said = [lw.step(_win(lie[0] + 2.5 + 0.5 * k, lie[1] + (k % 2), tag=lie, jitter=0.4)) for k in range(vu.LIVE_FROZEN)]
    assert said == [None] * (vu.LIVE_FROZEN - 1) + ["off"]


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
        self.hass = None

    async def async_backup_first(self, note):
        """calibration_store's own: its slot, through ws_backup._auto_backup (each test's), refused without one."""
        from custom_components.padspan_ha.calibration_store import CalibrationStore
        return await CalibrationStore.async_backup_first(self, note)

    def _undo_backups(self):
        return set()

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
    from custom_components.padspan_ha import alert_recipients, presence_coordinator
    monkeypatch.setattr(presence_coordinator, "async_send_follow_notify", _send)
    monkeypatch.setattr(alert_recipients, "notice_places", lambda hass, kind="alarm": [("notify.phone", "")])
    monkeypatch.setattr(alert_recipients, "house_saved", lambda hass: True)     # a house saved since the update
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
    await _one_clean(rig)
    assert cal.points == [] and backups == []


async def test_a_pause_becomes_one_new_point_and_its_clean_undoes_exactly_it(house):
    rig, cal, backups, _told = house
    rig.vs.data["robot"]["level"] = "medium"
    out = await _one_clean(rig)
    (pause,) = [p for p in await rig.records("pause") if p.get("outing") == out["id"]]
    assert pause.get("stream") != "survey"
    assert len(cal.points) == 1 and backups == ["robot_beacon"]
    (p,) = cal.points
    assert p["weight"] == vu.MEDIUM_W and p["label"].startswith(f"[robot] {out['id']} ")
    assert (p["x_m"], p["y_m"]) == (pause["truth"]["x_m"], pause["truth"]["y_m"]) and p["device_height_m"] == 0.1
    assert "robot_dwell:point_added" in rig.counted
    # Decided once: asked again, it adds nothing.
    assert await rig.eng._add_points(out["id"]) == 0 and len(cal.points) == 1
    block = rb.status_block(rig.hass, rig.vs)["points"]
    assert block["level"] == "medium" and block["cleans"][0]["outing"] == out["id"] and block["cleans"][0]["n"] == 1
    done = await rig.eng.async_undo_points(out["id"])
    assert done["removed"] == 1 and cal.points == [] and cal.weights_set == []
    assert backups == ["robot_beacon", "calibration"]                       # the Undo: calibration's own backup first
    assert "robot_dwell:points_undone" in rig.counted
    with pytest.raises(rb.vr.RunRefused) as e:
        await rig.eng.async_undo_points(out["id"])
    assert e.value.code == "undone" and backups == ["robot_beacon", "calibration"]


async def test_a_cleans_undo_with_no_backup_takes_nothing_out_and_stays_offered(house, monkeypatch):
    """The owner's decision (2026-12-24): a robovac clean's Undo takes calibration's backup first; none could be made:
    refused in words, every point still in and the clean still undoable."""
    rig, cal, backups, _told = house
    rig.vs.data["robot"]["level"] = "medium"
    out = await _one_clean(rig)
    kept = [dict(p) for p in cal.points]
    real = ws_backup._auto_backup

    async def _fail(hass, note, keys, **kw):
        return None
    monkeypatch.setattr(ws_backup, "_auto_backup", _fail)
    with pytest.raises(rb.vr.RunRefused) as e:
        await rig.eng.async_undo_points(out["id"])
    assert e.value.code == "undo_no_backup" and str(e.value) == vu.UNDO_NO_BACKUP
    assert cal.points == kept and not rig.store.data["added"][out["id"]].get("undone")
    monkeypatch.setattr(ws_backup, "_auto_backup", real)
    assert (await rig.eng.async_undo_points(out["id"]))["removed"] == len(kept) > 0 and cal.points == []


async def test_no_backup_no_point(house, monkeypatch):
    rig, cal, _backups, _told = house
    rig.vs.data["robot"]["level"] = "heavy"

    async def _fail(hass, note, keys, **kw):
        return None
    monkeypatch.setattr(ws_backup, "_auto_backup", _fail)
    await _one_clean(rig)
    assert cal.points == [] and "robot_dwell:points_not_backed_up" in rig.counted


async def test_a_riding_tag_through_a_whole_clean_raises_no_alarm(house, monkeypatch):
    rig, _cal, _b, told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)                          # the rig's sampler: 2 packets a tick
    await _one_clean(rig, ticks=40)
    assert "tag_off" not in rig.cfg and told == [] and "robot_dwell:tag_off_live" not in rig.counted
    assert not {"robot_dwell:signal_cut_tag_off", "robot_dwell:dock_left_out", "robot_dwell:begun_under_alarm"} & set(rig.counted)


async def test_a_tag_lying_still_raises_the_alarm_once_stops_the_pauses_and_tells_the_phone(house, monkeypatch):
    rig, cal, _b, told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    rig.vs.data["robot"]["level"] = "heavy"
    rig.eng.start()
    rig.mark()
    rig.begin()
    rig.lying = TRACK[0]                                                     # it fell off at once
    for _ in range(400):
        await rig.tick()
        await rig.drain()
        if rig.cfg.get("tag_off"):
            break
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
    # What the one rule made of it, in the opt-in report (telemetry.ROBOT_RULE_WORDS): the signal map cut where it came off.
    assert "robot_dwell:signal_cut_tag_off" in rig.counted and "robot_dwell:begun_under_alarm" not in rig.counted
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
    await rig.dock()
    await rig.drain()
    assert "robot_dwell:begun_under_alarm" in rig.counted                  # counted from back on (the one rule)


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


async def _until(rig, cond, limit=600):
    for _ in range(limit):
        await rig.tick()
        await rig.drain()
        if cond():
            return True
    return False


async def test_a_fell_off_the_same_clean_proves_wrong_is_undone(house, monkeypatch):
    """2026-12-14, the owner: his tag "has never fallen off", yet a clean said so and every reading of it was thrown
    away. A tag never climbs back on by itself: once the same clean's readings clearly follow the robot again and
    nobody pressed "It's back on", the "fell off" was wrong; the clean's readings count and its pauses go on."""
    rig, _cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    monkeypatch.setattr(rb, "LIVE_UNDO_S", 600.0)                           # the rig's windows are twice as long
    rig.vs.data["robot"]["level"] = "heavy"
    rig.eng.start()
    rig.mark()
    rig.begin()
    rig.lying = TRACK[0]
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    o = rig.eng.o
    assert o["came_off_how"] == "live" and o["stopped"] == "tag_off"
    rig.lying = None                                                         # it was riding after all
    assert await _until(rig, lambda: not o["came_off"])
    assert o["stopped"] is None and "robot_dwell:tag_off_wrong" in rig.counted
    assert "tag_off" not in rig.cfg                                          # the alarm standing cleared too
    # It never came off, so nothing is left out for the minutes the alarm stood (2026-12-15).
    assert set(rig.eng._words(o).values()) <= {"proven"}


async def test_a_fell_off_proven_wrong_too_late_stands(house, monkeypatch):
    """Proven wrong only after LIVE_UNDO_S: someone may have put the tag back on by then. The alarm standing clears
    (the readings follow the robot), but that clean's readings stay out."""
    rig, _cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    rig.eng.start()
    rig.mark()
    rig.begin()
    rig.lying = TRACK[0]
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    o = rig.eng.o
    rig.lying = None
    await _until(rig, lambda: False, limit=200)
    assert o["came_off"] and "robot_dwell:tag_off_wrong" not in rig.counted and "tag_off" not in rig.cfg


async def test_a_fell_off_stands_once_the_owner_pressed_its_back_on(house, monkeypatch):
    rig, _cal, _b, _told = house
    monkeypatch.setattr(vu, "LIVE_WINDOW_S", 40.0)
    rig.eng.start()
    rig.mark()
    rig.begin()
    rig.lying = TRACK[0]
    assert await _until(rig, lambda: bool(rig.eng.o and rig.eng.o["came_off"]))
    o = rig.eng.o
    await rig.eng.async_act("beacon_tag_back")                              # put back on: the readings before were wrong
    rig.lying = None
    await _until(rig, lambda: False, limit=200)
    assert o["came_off"] and "robot_dwell:tag_off_wrong" not in rig.counted


async def _clean_with_stills(rig, stills=4):
    """A clean with a reading, then the robot standing still on its own a few times along its track."""
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.until_reading()
    await rig.drain()
    for _ in range(stills):
        for _ in range(4):
            await rig.tick()
            await rig.drain()
        for _ in range(3):                                                   # 30 s standing still, cleaning
            await rig.tick(move=False)
            await rig.drain()
    for _ in range(12):
        await rig.tick()
        await rig.drain()
    await rig.dock()
    await rig.drain()
    return (await rig.records("outing"))[-1]


@pytest.mark.parametrize("level, stills_in", [("heavy", True), ("medium", False)])
async def test_on_heavy_the_stills_the_clean_proved_become_points(house, level, stills_in):
    """2026-12-14: the owner's clean of 101 minutes stood still 54 times and added nothing. On Heavy a still taken
    with the tag on (TagWatch.riding) becomes a point by the slider's own rule; Medium adds its pauses only."""
    rig, cal, _b, _told = house
    rig.vs.data["robot"]["level"] = level
    from tests.robot_beacon_rig import RX, rssi_at
    # A still heard 10 times a receiver (the owner's stills: 3 to 25), so it can be compared at all.
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    out = await _clean_with_stills(rig)
    stills = await rig.records("still")
    assert stills and any(out["tag"].get(s["id"]) == "proven" for s in stills), out["tag"]
    short = [p for p in cal.points if p.get("duration_s", 90) < rb.PAUSE_S]
    assert bool(short) is stills_in, [(p.get("duration_s"), p.get("label")) for p in cal.points]


# ── earlier cleans judged again (async_earlier; the owner, 2026-12-15) ─────────────────────────────────────

async def _an_old_clean(rig, level="heavy"):
    """A clean with stills whose record says what 0.38.351 said of it: its tag fell off (it never did), nothing proven,
    no point. Recorded with the slider off, so the clean itself adds nothing either."""
    from tests.robot_beacon_rig import RX, rssi_at
    rig.vs.data["robot"]["level"] = "off"
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    out = await _clean_with_stills(rig)
    store = await rb.BS.store_for(rig.hass)
    old = {k: v for k, v in out.items() if k != "judged"}
    old.update(came_off=True, tag={k: "pending" for k in out["pauses"]}, versions={"padspan": "0.38.351"})
    assert await store.async_append(old)
    store.data["outings"][-1].pop("judged")
    store.data["added"].clear()
    rig.vs.data["robot"]["level"] = level
    return old, store


def _points(rig):
    return rb.status_block(rig.hass, rig.vs)["points"]


async def test_an_earlier_clean_is_listed_first_and_added_only_when_picked(house):
    rig, cal, backups, _told = house
    old, store = await _an_old_clean(rig)
    own = {"id": "cp_own", "x_m": 90.0, "y_m": 90.0, "floor_id": "main", "label": "mine", "weight": 1.0}
    cal.points.append(dict(own))
    assert await rig.eng._add_points(old["id"]) == 0, "what the clean was told: nothing"
    assert _points(rig)["again"] is True
    n_recs = len(await rig.records("outing"))
    look = await rig.eng.async_earlier()
    (c,) = look["cleans"]
    assert look["added"] is None and c["outing"] == old["id"] and c["fell_off"] is True and c["ended"] == old["ended"] and c["n"] > 0
    assert cal.points == [own] and not backups and len(await rig.records("outing")) == n_recs, "a look writes nothing"
    done = await rig.eng.async_earlier(old["id"])
    added = [p for p in cal.points if p["id"] != "cp_own"]
    assert done["added"] == len(added) == c["n"], "as many as the list said"
    assert done["cleans"] == [] and own in cal.points and backups == ["robot_beacon_earlier"], "one backup, the owner's point as it was"
    assert all(p["label"].startswith(f"[robot] {old['id']} ") for p in added)
    outs = [o for o in await rig.records("outing") if o["id"] == old["id"]]
    assert outs[-1]["judged"] == rb.JUDGE_V and outs[-1]["came_off"] is False and outs[-2] == old, "appended, not rewritten"
    assert "still_m" not in outs[-1]
    row = _points(rig)
    assert row["again"] is False and row["cleans"][0]["n"] == len(added) and row["cleans"][0]["ended"] == old["ended"]
    assert any(w.startswith("robot_dwell:earlier_points_") for w in rig.counted) and "robot_dwell:earlier_looked" in rig.counted
    # Once: it is no longer in the list, its Undo takes exactly its points out, and they never come back.
    for _ in range(2):
        with pytest.raises(rb.vr.RunRefused) as e:
            await rig.eng.async_earlier(old["id"])
        assert e.value.code == "not_found"
        if len(cal.points) > 1:
            assert (await rig.eng.async_undo_points(old["id"]))["removed"] == len(added)
    assert cal.points == [own] and (await rig.eng.async_earlier())["cleans"] == []


@pytest.mark.parametrize("why", ["no", "moved", "relinked", "off", "today"])
async def test_an_earlier_clean_that_must_not_count_is_not_listed(house, why):
    rig, cal, _b, _told = house
    old, store = await _an_old_clean(rig)
    if why == "no":                                                          # "is the tag still on the robot?": No
        await store.async_append({"v": 1, "kind": "answer", "id": "ba_1", "ts": old["ts"] + 60, "outing": old["id"], "on": False})
    elif why == "moved":                                                     # its map did not fit that day
        await store.async_append({**old, "frame": "moved"})
    elif why == "relinked":                                                  # lined up anew since: its places are not today's
        rig.vs.data["link"] = {**rig.vs.data["link"], "to_m": [v + 1 for v in rig.vs.data["link"]["to_m"]]}
    elif why == "off":
        rig.vs.data["robot"]["level"] = "off"
    elif why == "today":                                                     # told by today's rules already
        await store.async_append({**old, "judged": rb.JUDGE_V})
    assert (await rig.eng.async_earlier())["cleans"] == [] and cal.points == []


async def test_readings_recorded_through_a_link_moved_since_never_become_points_until_it_is_put_back(house):
    """Final check A1 (2026-12-22): the program records each pause and still with its place in the house's metres
    through the link of the moment, in its own store no floor's move carries, and turns them into points later (a save
    as it goes, the clean's end, an earlier clean added). One rule for every way in (_todo): a reading recorded through
    another link than the robovac's now stays out; the link put back exactly (the move undone), it goes in as recorded."""
    rig, cal, _b, _told = house
    rig.vs.data["robot"]["level"] = "off"                                    # recorded, nothing in yet
    rig.buffer = lambda: [{"source": s, "rssi_samples": [rssi_at(*rig.tag_xy(), s)] * 10} for s in RX]
    out = await _clean_with_stills(rig)
    rig.vs.data["robot"]["level"] = "heavy"
    lk = rig.vs.data["link"]
    rig.vs.data["link"] = {**lk, "to_m": [1.0, 0, 0.4, 0, 1.0, -0.2]}         # a floor's move since: turned and shifted
    assert "robot_dwell:link_refused" not in rig.counted, "a clean ending on the link it was recorded through"
    assert await rig.eng._add_points_safe(out["id"]) == 0 and cal.points == []
    assert rig.counted.count("robot_dwell:link_refused") == 1, "the field's word for it"
    store = await rb.BS.store_for(rig.hass)
    assert set(store.data["added"][out["id"]]["why"]) == {"checks"}, store.data["added"][out["id"]]["why"]
    assert (await rig.eng.async_earlier())["cleans"] == [], "nor offered as an earlier clean"
    rig.vs.data["link"] = lk                                                 # the move undone: the link exactly as it was
    assert await rig.eng._add_points_safe(out["id"]) > 0 and cal.points
    assert rig.counted.count("robot_dwell:link_refused") == 1


async def test_a_cleans_write_up_is_busy_for_a_floors_move_until_it_is_done(house, monkeypatch):
    """Final check B: the outing leaves memory as the clean ends, but its write-up (the dock reading, the record, the
    floor reached and survey cells, the points) runs on for a minute or so after; a floor's move then would have them
    written in the frame the floor left. Busy (floor_stack._running) from the close until the write-up is done,
    failed or not."""
    import asyncio

    from custom_components.padspan_ha import floor_stack as FS
    rig, cal, _b, _told = house
    gate = asyncio.Event()
    real = rb.BeaconEngine._write_outing

    async def slow(self, o, ended_by):
        await gate.wait()
        await real(self, o, ended_by)
    monkeypatch.setattr(rb.BeaconEngine, "_write_outing", slow)
    rig.eng.start()
    rig.mark()
    rig.begin()
    await rig.tick()
    await rig.drain()
    assert rig.eng.o is not None and FS._running(rig.hass, [rig.vs])
    await rig.dock()
    assert rig.eng.o is None and rig.eng.closing and FS._running(rig.hass, [rig.vs]), "written up still: busy"
    gate.set()
    await rig.drain()
    assert not rig.eng.closing and FS._running(rig.hass, [rig.vs]) == []

    async def fails(self, o, ended_by):
        raise OSError("disk full")
    monkeypatch.setattr(rb.BeaconEngine, "_write_outing", fails)
    rig.eng.closing.add("bo_x")
    await rig.eng._finish_outing({"id": "bo_x", "frame": "ok", "signal": None}, "docked")
    assert not rig.eng.closing, "a write-up that failed is busy no more"


async def test_a_place_worked_out_through_a_link_changed_since_is_never_observed(house):
    """Final check C1: the store's tick works the robovac's place out through its link and saves (its walker's point)
    before the program sees it; a floor moved meanwhile leaves the place in the frame the house left: no clean opened
    or counted on it. Through the link as it is, the clean opens."""
    rig, cal, _b, _told = house
    rig.eng.start()
    rig.mark()
    rig.begin()
    rig.vs.data["link"] = {**rig.lk, "to_m": [1.0, 0, 0.4, 0, 1.0, -0.2]}
    await rig.tick()
    await rig.drain()
    assert rig.eng.o is None
    rig.lk = rig.vs.data["link"]
    await rig.tick()
    await rig.drain()
    assert rig.eng.o is not None
    await rig.dock()
    await rig.drain()


async def test_an_earlier_clean_with_no_backup_is_left_for_the_next_press(house, monkeypatch):
    rig, cal, _b, _told = house
    old, _store = await _an_old_clean(rig)
    real = ws_backup._auto_backup

    async def _fail(hass, note, keys, **kw):
        return None
    monkeypatch.setattr(ws_backup, "_auto_backup", _fail)
    with pytest.raises(rb.vr.RunRefused) as e:
        await rig.eng.async_earlier(old["id"])
    assert e.value.code == "no_backup" and cal.points == [] and "robot_dwell:points_not_backed_up" in rig.counted
    monkeypatch.setattr(ws_backup, "_auto_backup", real)
    assert (await rig.eng.async_earlier(old["id"]))["added"] == len(cal.points) > 0


async def test_points_whose_entry_was_lost_get_their_undo_back_and_never_go_in_twice(house):
    """PadSpan stopped before the manifest was saved, or (until 2026-12-15) a restart dropped the entry: the points are in
    calibration, and the list knows nothing of them."""
    rig, cal, _b, _told = house
    old, store = await _an_old_clean(rig)
    await rig.eng.async_earlier(old["id"])
    first = [dict(p) for p in cal.points]
    store.data["added"].clear()
    cal.points = cal.points[:1]                                             # stopped after the first point
    await store.async_append(old)                                           # ...and before the clean was told anew
    store.data["judged"].clear()
    look = await rig.eng.async_earlier()
    assert [c["n"] for c in look["cleans"]] == [len(first) - 1], "the rest of it, and not the one already in"
    await rig.eng.async_earlier(old["id"])
    spots = sorted((p["x_m"], p["y_m"]) for p in cal.points)
    assert spots == sorted((p["x_m"], p["y_m"]) for p in first)
    assert _points(rig)["cleans"][0]["n"] == len(first)
    assert (await rig.eng.async_undo_points(old["id"]))["removed"] == len(first) and cal.points == []


async def test_a_look_brings_back_the_undo_a_restart_took_away(house):
    """All its points are in, so the list has nothing to offer of it: its row and its Undo are back all the same."""
    rig, cal, _b, _told = house
    old, store = await _an_old_clean(rig)
    n = (await rig.eng.async_earlier(old["id"]))["added"]
    store.data["added"].clear()
    assert (await rig.eng.async_earlier())["cleans"] == []
    (row,) = _points(rig)["cleans"]
    assert row["outing"] == old["id"] and row["n"] == n and not row["undone"]
    assert (await rig.eng.async_undo_points(old["id"]))["removed"] == n and cal.points == []


def test_a_clean_joins_a_spot_only_up_to_three_visits_a_room_run_always():
    stop = vu.stop_record(1.0, 1.0, "main", "Kitchen", "", "", [{"source": "a", "rssi_samples": [-60.0]}], map_id="m1")
    for visits, want in ((1, vu.HEAVY_W), (vu.SPOT_VISITS - 1, vu.HEAVY_W), (vu.SPOT_VISITS, None), (9, None)):
        pts = [{**vu.stop_point(f"bo_{i}", stop, 1.0, "", 0.1, 90.0), "robot_spot": "m1#1"} for i in range(visits)]
        runs = [{"id": f"bo_{i}", "undone": False, "beacon": True} for i in range(visits)]
        me = {"id": "bo_me", "undone": False, "beacon": True}
        assert vu.decide_stop("heavy", stop, pts, {}, [*runs, me], me) == want, visits
        run = {"id": "vr_me", "undone": False}
        assert vu.decide_stop("heavy", stop, pts, {}, [*runs, run], run) == vu.HEAVY_W


async def test_an_undo_waits_until_the_cleans_points_are_in(house, monkeypatch):
    import asyncio
    rig, cal, _b, _told = house
    old, _store = await _an_old_clean(rig)
    real, gate, started = cal.async_add_point, asyncio.Event(), asyncio.Event()

    async def _slow(point, auto_cap=None):
        started.set()
        await gate.wait()
        return await real(point, auto_cap)
    monkeypatch.setattr(cal, "async_add_point", _slow)
    adding = asyncio.ensure_future(rig.eng.async_earlier(old["id"]))
    await asyncio.wait_for(started.wait(), 5)
    undo = asyncio.ensure_future(rig.eng.async_undo_points(old["id"]))
    await asyncio.sleep(0)
    assert not undo.done()
    gate.set()
    n = (await adding)["added"]
    assert (await undo)["removed"] == n > 0 and cal.points == []
    assert _points(rig)["cleans"][0]["undone"] is True


@pytest.mark.parametrize("how", ["aside", "cleared"])
async def test_an_old_reading_goes_by_the_houses_rooms_and_receivers_of_today(house, monkeypatch, how):
    """Since the clean a room was renamed, and a receiver was set aside on the Cleanup card or cleared by Radio Reset:
    its readings from before then never come back from the records, another's from after its own date do."""
    rig, cal, _b, _told = house
    old, _store = await _an_old_clean(rig)
    from tests.robot_beacon_rig import RX
    rx = sorted(RX)
    later, before = rb._iso(old["ts"] + 3600), rb._iso(old["ts"] - 86400)
    from custom_components.padspan_ha import vacuum_import as vi
    monkeypatch.setattr(vi, "room_of", lambda hass, fl, x, y: "Den")
    rig.hass.data[DOMAIN][vi.DATA_VACUUM] = rig.vs
    rig.vs.data["cleanup"] = {"aside": {rx[0]: {"before": later if how == "aside" else before, "readings": {}}}}
    cal.data = {"cleared": {rx[0]: later} if how == "cleared" else {rx[1]: before}}
    assert (await rig.eng.async_earlier(old["id"]))["added"] > 0
    heard = {r["source"] for p in cal.points for r in p["scanner_readings"]}
    assert heard == set(rx[1:]), "only a reading from before the date is left out"
    assert {p["room"] for p in cal.points} == {"Den"}


def test_every_clean_with_points_in_calibration_keeps_its_undo():
    def e(i, n, undone=False):
        return {"n": n, "undone": undone, "at": f"2026-12-{i:03d}"}
    added = {**{f"live{i}": e(i, 2) for i in range(60)}, **{f"gone{i}": e(i, 2, True) for i in range(60)},
             **{f"zero{i}": e(i, 0) for i in range(60)}}
    kept = rb._kept(added)
    assert sum(k.startswith("live") for k in kept) == 60 and sum(k.startswith("gone") for k in kept) == rb.ADDED_KEPT
    assert sum(k.startswith("zero") for k in kept) == rb.ZERO_KEPT and "gone59" in kept and "zero59" in kept


async def test_the_card_gets_every_clean_whose_points_are_in(house):
    rig, _cal, _b, _told = house
    store = await rb.BS.store_for(rig.hass)
    store.data["added"] = {f"bo_{i:02d}": {"n": i % 2, "readings": 3, "at": f"2026-12-{i + 1:02d}T00:00:00+00:00"} for i in range(20)}
    rows = _points(rig)["cleans"]
    assert [r["outing"] for r in rows[:5]] == [f"bo_{i:02d}" for i in range(19, 14, -1)]
    assert {r["outing"] for r in rows} >= {f"bo_{i:02d}" for i in range(1, 20, 2)}


def test_a_robot_forgotten_takes_its_cleans_with_it():
    man = {"added": {"a": {"n": 1, "robot_id": "2"}, "b": {"n": 1}}, "judged": {"2": 1, "1": 1}}
    assert rb.forget_robot(man, "2") is True
    assert man == {"added": {"b": {"n": 1}}, "judged": {"1": 1}} and rb.forget_robot(man, "2") is False


def test_a_clean_told_anew_is_still_one_clean_for_the_findings():
    from custom_components.padspan_ha import vacuum_findings as vf
    o = {"kind": "outing", "id": "bo_1", "ts": 5.0, "floor_id": "main", "frame": "ok", "track": [[0, 0.0, 0.0], [1, 1.0, 0.0]]}
    assert len(vf.tracks([o, {**o, "judged": 1}])) == 1


def test_no_reading_from_after_a_tag_did_fall_off_counts_when_judged_again():
    """The recorded clean with the tag lying where it fell after the first third: its later stills all read the same, and
    back at the dock it is not there (the dock check, against its night reading)."""
    import json
    from pathlib import Path
    clean = json.loads((Path(__file__).parent / "fixtures" / "robot" / "recorded_clean.json").read_text(encoding="utf-8"))
    recs = sorted((r for r in clean["records"] if r["kind"] in ("pause", "still")), key=lambda r: r["ts"])
    tag, came = rb.judge(recs)
    assert came is False and set(tag.values()) == {"proven"}                   # 2026-12-15: the tag counts as on
    heard = max(recs, key=lambda r: len(r["readings"]["rx"]))["readings"]
    third = len(recs) // 3
    at = {"kind": "dock", "truth": {"x_m": 0.0, "y_m": 0.0}}
    rows = {f"r{i}": [[t, 2, -50.0, -51, -49] for t in range(60)] for i in range(4)}
    night = {**at, "id": "bd_n", "ts": recs[0]["ts"] - 9e3, "readings": {"rx": rows}}
    after = {**at, "id": "bd_a", "ts": recs[-1]["ts"] + 600,
             "readings": {"rx": {k: [[t, 2, -80.0, -81, -79] for t in range(60)] for k in rows}}}
    tag, came = rb.judge(recs[:third] + [{**r, "readings": heard} for r in recs[third:]] + [after], [night])
    assert came is True and "proven" in {tag[r["id"]] for r in recs[:third]}
    assert [r["id"] for r in recs[third:] if tag[r["id"]] == "proven"] == []


async def test_radio_reset_notes_when_for_the_records_kept_elsewhere():
    from custom_components.padspan_ha import calibration_store as cs
    from tests.conftest import MockStore
    st = cs.CalibrationStore.__new__(cs.CalibrationStore)
    st.store = MockStore()
    st.data = {"points": [{"id": "cp_1", "scanner_readings": [{"source": "a"}, {"source": "b"}]}], "model": {}}
    await st.async_remove_scanner("a")
    await st.async_clear_all()
    assert st.data["points"] == [] and set(st.data["cleared"]) == {"a"} and rb._iso_ts(st.data["cleared"]["a"]) is not None
