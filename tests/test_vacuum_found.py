# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""What the robot found (vacuum_findings.found, ws_vacuum.ws_vacuum_found_act; 2026-11-29).

An invented house: Kitchen and Hall side by side, a Den beside the Kitchen a wall apart, a strip of floor no room
covers. The Beacon program's records are shaped like the real ones (robot_beacon.py _write_pause / _write_outing):
each reading's truth and per-second bins, each clean's track. Receivers, rooms and points are invented.
"""

from __future__ import annotations

import asyncio
import math
import re
from pathlib import Path
from types import SimpleNamespace

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_findings as vf
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_FABRIC, DATA_MODEL, DOMAIN

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"

ROOMS = {
    "Kitchen": {"type": "poly", "floor_id": "main", "points_m": [[0, 0], [5, 0], [5, 4], [0, 4]]},
    "Hall": {"type": "poly", "floor_id": "main", "points_m": [[5, 0], [9, 0], [9, 4], [5, 4]]},
    "Den": {"type": "poly", "floor_id": "main", "points_m": [[0, 4.3], [5, 4.3], [5, 8], [0, 8]]},
}
RX = {"AA:00:00:00:00:01": (1.0, 1.0), "AA:00:00:00:00:02": (4.5, 3.5), "AA:00:00:00:00:03": (7.5, 1.0),
      "AA:00:00:00:00:04": (8.5, 3.5), "AA:00:00:00:00:05": (2.5, 6.0)}
PLACED = {k: {"x_m": v[0], "y_m": v[1], "z_m": 2.2, "floor_id": "main"} for k, v in RX.items()}
SPOTS = [(x + 0.5, y + 0.5) for x in range(0, 9, 2) for y in range(0, 4, 1)]       # 20 spots over Kitchen and Hall


def _rssi(src, x, y, off=0.0):
    rx, ry = RX[src]
    d = math.sqrt((x - rx) ** 2 + (y - ry) ** 2 + 2.1 ** 2)
    return round(-59.0 - 25.0 * math.log10(d) + off, 1)


def _pause(i, x, y, offsets=None, packets=None, outing="bo_1", sampler="every", skip=()):
    rx = {}
    for src in RX:
        if src in skip:
            continue
        v = _rssi(src, x, y, (offsets or {}).get(src, 0.0) if not callable(offsets) else offsets(src, x, y))
        n = (packets or {}).get(src, 60)
        rx[src] = [[0, n // 2, v, round(v) - 2, round(v) + 2], [59, n - n // 2, v, round(v) - 2, round(v) + 2]]
    return {"v": 1, "kind": "pause", "id": f"bp_{i}", "ts": 1800000000.0 + i, "outing": outing,
            "truth": {"x_m": x, "y_m": y, "floor_id": "main", "room": ""}, "readings": {"sampler": sampler, "rx": rx}}


def _outing(oid="bo_1", track=(), proven=(), came_off=False, frame="ok"):
    return {"v": 1, "kind": "outing", "id": oid, "ts": 1800000500.0, "floor_id": "main", "frame": frame,
            "came_off": came_off, "tag": {p: "proven" for p in proven},
            "track": [[i * 2.0, x, y, 0.0] for i, (x, y) in enumerate(track)]}


def _records(offsets=None, packets=None, skip=(), spots=SPOTS):
    ps = [_pause(i, x, y, offsets, packets, skip=skip) for i, (x, y) in enumerate(spots)]
    return ps + [_outing(proven=[p["id"] for p in ps])]


def _line(a, b, step=0.25):
    n = max(1, int(math.dist(a, b) / step))
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


def _kinds(out):
    return [(f["kind"], f.get("source") or tuple(f.get("rooms") or ())) for f in out["found"]]


# ── the readings ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_beacon_points_take_proven_readings_and_leave_out_the_rest():
    recs = [_pause(1, 1.5, 1.5), _pause(2, 2.5, 1.5), _pause(3, 3.5, 1.5, outing="bo_2"),
            {**_pause(4, 4.5, 1.5), "kind": "still", "readings": {"sampler": "buffer", "rx": {}}},
            {**_pause(5, 6.5, 1.5), "kind": "dock"},
            _outing("bo_1", proven=["bp_1"]), _outing("bo_2", proven=["bp_3"], came_off=True)]
    recs[5]["tag"]["bp_2"] = "left_out"
    pts = vf.beacon_points(recs)
    assert [p["id"] for p in pts] == ["beacon:bp_1", "beacon:bp_5"]       # 2 left out, 3's clean came off, 4 heard none
    p = pts[0]
    assert p["label"].startswith("[robot]") and p["span_s"] == 60.0 and len(p["scanner_readings"]) == len(RX)
    r = next(x for x in p["scanner_readings"] if x["source"] == "AA:00:00:00:00:01")
    assert r["packets"] == 60 and r["mean_rssi"] == _rssi("AA:00:00:00:00:01", 1.5, 1.5)
    assert pts[1]["span_s"] == 60.0


def test_a_clean_whose_frame_moved_gives_no_track():
    recs = [_outing("a", track=[(1, 1), (2, 1)]), _outing("b", track=[(1, 1), (2, 1)], frame="moved")]
    assert [t[0] for t in vf.tracks(recs)] == ["a"]


# ── operation ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_receiver_far_weaker_everywhere_is_said_once_and_the_others_are_not():
    out = vf.found([], PLACED, ROOMS, _records(offsets={"AA:00:00:00:00:03": -18.0}), [], [])
    weak = [f for f in out["found"] if f["kind"] == "weak"]
    assert [f["source"] for f in weak] == ["AA:00:00:00:00:03"]
    assert weak[0]["group"] == "operation" and weak[0]["confidence"] == "high" and weak[0]["evidence"]["weaker_db"] >= 12


def test_weak_on_one_side_names_the_rooms_there():
    def off(src, x, y):
        return -16.0 if src == "AA:00:00:00:00:02" and x > 5 else 0.0
    out = vf.found([], PLACED, ROOMS, _records(offsets=off), [], [])
    side = [f for f in out["found"] if f["kind"] == "weak_side"]
    assert [f["source"] for f in side] == ["AA:00:00:00:00:02"] and side[0]["evidence"]["rooms"] == ["Hall"]


def test_a_receiver_never_heard_near_its_spot_is_silent():
    placed = {**PLACED, "AA:00:00:00:00:09": {"x_m": 2.0, "y_m": 2.0, "z_m": 2.2, "floor_id": "main"}}
    out = vf.found([], placed, ROOMS, _records(), [], [])
    assert ("silent", "AA:00:00:00:00:09") in _kinds(out)


def test_one_catching_few_packets_is_said_where_it_hears_well():
    out = vf.found([], PLACED, ROOMS, _records(packets={"AA:00:00:00:00:01": 4}), [], [])
    few = [f for f in out["found"] if f["kind"] == "few_packets"]
    assert [f["source"] for f in few] == ["AA:00:00:00:00:01"] and few[0]["evidence"]["per_min"] == 4.0


def test_a_few_readings_say_nothing():
    recs = _records(offsets={"AA:00:00:00:00:03": -18.0}, packets={"AA:00:00:00:00:01": 4}, spots=SPOTS[:2])
    out = vf.found([], PLACED, ROOMS, recs, [], [])
    assert [f for f in out["found"] if f["group"] == "operation"] == []


def test_a_correct_house_finds_nothing():
    out = vf.found([], PLACED, ROOMS, _records(), [], [])
    assert out["found"] == [] and out["spots"] == len(SPOTS)


# ── mapping ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_floor_no_room_covers_is_found_after_two_cleans_and_a_strip_is_one_rooms_edge():
    gap = _line((9.6, 0.5), (11.5, 0.5)) + _line((11.5, 1.5), (9.6, 1.5)) + _line((9.6, 2.5), (11.5, 2.5))
    strip = _line((0.5, -0.4), (3.5, -0.4))
    recs = [_outing("a", track=gap + strip), _outing("b", track=gap + strip)]
    out = vf.found([], PLACED, ROOMS, recs, [], [])
    m = {f["kind"]: f for f in out["found"] if f["group"] == "mapping"}
    assert set(m) == {"no_room", "edge_out"}
    assert m["edge_out"]["rooms"] == ["Kitchen"] and m["edge_out"]["evidence"]["past_m"] <= 1.0
    assert m["no_room"]["rooms"] == ["Hall"] and m["no_room"]["evidence"]["area_m2"] >= 1.0
    one = vf.found([], PLACED, ROOMS, [_outing("a", track=gap)], [], [])
    assert [f for f in one["found"] if f["group"] == "mapping"] == []                  # one short clean: nothing yet


# ── doors and openings ────────────────────────────────────────────────────────────────────────────────────────────

def _cross(times, y=2.0, a=(4.0,), b=(6.0,)):
    out = []
    for i in range(times):
        out += _line((a[0], y), (b[0], y)) if i % 2 == 0 else _line((b[0], y), (a[0], y))
    return out


def test_three_crossings_ask_about_a_door_and_two_do_not():
    out = vf.found([], PLACED, ROOMS, [_outing("a", track=_cross(3))], [], [])
    door = [f for f in out["found"] if f["group"] == "doors"]
    assert [(f["kind"], f["rooms"]) for f in door] == [("opening", ["Hall", "Kitchen"])]
    f = door[0]
    assert abs(f["at"]["x_m"] - 5.0) < 0.2 and vf.DOOR_W[0] <= f["width_m"] <= vf.DOOR_W[1]
    assert abs(f["seg"][0][0] - 5.0) < 0.2 and abs(f["seg"][1][0] - 5.0) < 0.2           # along the boundary
    two = vf.found([], PLACED, ROOMS, [_outing("a", track=_cross(2))], [], [])
    assert [f for f in two["found"] if f["group"] == "doors"] == []


def test_crossing_freely_along_a_long_boundary_is_an_open_space():
    track = []
    for y in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5):
        track += _cross(1, y=y)
    out = vf.found([], PLACED, ROOMS, [_outing("a", track=track)], [], [])
    door = [f for f in out["found"] if f["group"] == "doors"]
    assert [f["kind"] for f in door] == ["open_space"] and door[0]["evidence"]["span_m"] >= vf.OPEN_SPACE_M


def test_crossing_a_wall_padspan_has_asks_about_a_missing_door():
    wall = {"id": "bar_x", "name": "Wall K-H", "material": "custom", "attenuation_dbm": 6, "floor_id": "main",
            "points_m": [[5.0, 0.0], [5.0, 4.0]]}
    out = vf.found([], PLACED, ROOMS, [_outing("a", track=_cross(4))], [wall], [])
    door = [f for f in out["found"] if f["group"] == "doors"]
    assert [f["kind"] for f in door] == ["door_missing"] and door[0]["barrier"]["id"] == "bar_x"


def test_a_door_never_used_between_two_rooms_cleaned_often_is_asked_about():
    door = {"id": "bar_d", "name": "Door K-D", "material": "custom", "attenuation_dbm": 6, "floor_id": "main",
            "points_m": [[2.0, 4.15], [3.0, 4.15]], "linked_entity_id": "binary_sensor.k_d"}
    trk = _line((1, 1), (4, 3)) + _line((4, 5), (1, 7))                                    # both rooms, never through
    recs = [_outing(f"o{i}", track=trk) for i in range(3)]
    out = vf.found([], PLACED, ROOMS, recs, [door], [])
    asked = [f for f in out["found"] if f["kind"] == "door_unused"]
    assert len(asked) == 1 and asked[0]["rooms"] == ["Den", "Kitchen"] and asked[0]["barrier"]["id"] == "bar_d"
    two = vf.found([], PLACED, ROOMS, recs[:2], [door], [])
    assert not [f for f in two["found"] if f["kind"] == "door_unused"]


# ── calibration (listed, never changed) ───────────────────────────────────────────────────────────────────────────

def _cal(pid, x, y, room, fp, floor="main"):
    return {"id": pid, "x_m": x, "y_m": y, "floor_id": floor, "room": room, "label": "Phone",
            "scanner_readings": [{"source": s, "mean_rssi": v} for s, v in fp.items()]}


def test_a_point_named_for_another_room_is_listed_and_bad_points_are_the_cleanup_cards():
    recs = _records()
    here = {s: _rssi(s, 1.5, 1.5) for s in RX}
    cal = [_cal("cp_label1", 1.4, 1.6, "Den", {s: v - 9 for s, v in here.items()}),
           _cal("cp_far1", 2.5, 7.5, "Den", here), _cal("cp_far2", 2.5, 7.5, "Den", here)]
    # Stale points where the robot stood: their shape no longer matches what the receivers hear there.
    for i, (x, y) in enumerate(SPOTS):
        cal.append(_cal(f"cp_old{i}", x, y, "", {s: _rssi(s, x, y) + (12 if k % 2 else -12) for k, s in enumerate(RX)}))
    out = vf.found(cal, PLACED, ROOMS, recs, [], cal)
    by = {f["kind"]: f for f in out["found"] if f["group"] == "calibration"}
    assert by["cal_label"]["points"] == ["cp_label1"] and by["cal_label"]["drawn_room"] == "Kitchen"
    assert set(by) == {"cal_label"}                          # the two far ones: Cleanup's list, one check for every card
    assert {i for p in vf.cleanup_points(cal, vf.beacon_points(recs))["points"] for i in p["ids"]} == {"cp_far1", "cp_far2"}


# ── ranking, ids, and nothing changed ─────────────────────────────────────────────────────────────────────────────

def test_findings_are_ranked_by_how_sure_then_group_and_their_ids_stay():
    recs = _records(offsets={"AA:00:00:00:00:03": -18.0}) + [_outing("c", track=_cross(3))]
    a = vf.found([], PLACED, ROOMS, recs, [], [])
    b = vf.found([], PLACED, ROOMS, list(reversed(recs)), [], [])
    assert [f["id"] for f in a["found"]] == [f["id"] for f in b["found"]]
    order = [(vf.SURE[f["confidence"]], vf.GROUPS.index(f["group"])) for f in a["found"]]
    assert order == sorted(order) and len({f["id"] for f in a["found"]}) == len(a["found"])


def test_found_is_pure():
    src = (CC / "vacuum_findings.py").read_text(encoding="utf-8")
    for bad in ("async_", "hass", ".data[", "set_scanner", "await ", "add_point", "delete_point"):
        assert bad not in src, bad


# ── answers ───────────────────────────────────────────────────────────────────────────────────────────────────────

WALL = {"id": "bar_w", "name": "Wall", "material": "custom", "attenuation_dbm": 6, "floor_id": "main",
        "points_m": [[5.0, 0.0], [5.0, 4.0]]}
DOOR_Q = {"kind": "opening", "group": "doors", "floor_id": "main", "rooms": ["Hall", "Kitchen"],
          "seg": [[5.0, 1.5], [5.0, 2.5]]}


def test_door_open_cuts_the_opening_out_of_the_wall_and_keeps_its_id():
    plan = vf.plan_answer(DOOR_Q, "door_open", [WALL], ROOMS)
    assert plan["remove"] == [] and plan["before"] == [WALL]
    first, second = plan["set"]
    assert first["id"] == "bar_w" and first["points_m"] == [[5.0, 0.0], [5.0, 1.5]]
    assert "id" not in second and second["points_m"] == [[5.0, 2.5], [5.0, 4.0]] and second["material"] == "custom"
    whole = vf.plan_answer({**DOOR_Q, "seg": [[5.0, 0.0], [5.0, 4.0]]}, "door_open", [WALL], ROOMS)
    assert whole["remove"] == ["bar_w"] and whole["set"] == []


def test_door_closed_adds_a_door_only_where_there_is_no_wall():
    plan = vf.plan_answer(DOOR_Q, "door_closed", [], ROOMS)
    assert plan["remove"] == [] and plan["before"] == [] and len(plan["set"]) == 1
    d = plan["set"][0]
    assert "id" not in d and d["points_m"] == [[5.0, 1.5], [5.0, 2.5]] and d["attenuation_dbm"] > 0
    assert vf.plan_answer(DOOR_Q, "door_closed", [WALL], ROOMS)["set"] == []


def test_open_space_opens_the_walls_between_the_two_rooms_only():
    other = {**WALL, "id": "bar_o", "points_m": [[0.0, 0.0], [0.0, 4.0]]}
    plan = vf.plan_answer({**DOOR_Q, "kind": "open_space"}, "open_space", [WALL, other], ROOMS)
    assert [b["id"] for b in plan["set"]] == ["bar_w"] and plan["set"][0]["material"] == "open"
    assert plan["set"][0]["attenuation_dbm"] == 0.0 and plan["before"] == [WALL]


def test_wall_merge_and_later_change_nothing():
    for ans in ("wall", "merge", "later"):
        assert vf.plan_answer(DOOR_Q, ans, [WALL], ROOMS) == {"set": [], "remove": [], "before": []}


# ── the commands ──────────────────────────────────────────────────────────────────────────────────────────────────

class _Conn:
    def __init__(self):
        self.result = self.error = None

    def send_result(self, _id, r):
        self.result = r

    def send_error(self, _id, code, text):
        self.error = (code, text)


async def _ws(handler, h, **msg):
    conn = _Conn()
    await handler(h, conn, {"id": 1, **msg})
    return conn


class _Model:
    def __init__(self, placed, barriers):
        self.placed, self.barriers, self.n = {k: dict(v) for k, v in placed.items()}, [dict(b) for b in barriers], 0

    def scanner_positions_m(self):
        return {k: dict(v) for k, v in self.placed.items()}

    def beacon_positions_m(self):
        return {}

    def rf_barriers_m(self):
        return [dict(b) for b in self.barriers]

    async def async_set_scanner_position_m(self, src, x, y, z, floor_id, map_id=None):
        self.placed[src] = {"x_m": x, "y_m": y, "z_m": z, "floor_id": floor_id}

    async def async_set_rf_barrier_m(self, b):
        b = dict(b)
        if not b.get("id"):
            self.n += 1
            b["id"] = f"bar_new{self.n}"
        self.barriers = [x for x in self.barriers if x["id"] != b["id"]] + [b]
        return b

    async def async_remove_rf_barrier_m(self, bid):
        self.barriers = [x for x in self.barriers if x["id"] != bid]


def _house(monkeypatch, records, placed=PLACED, barriers=(), beacon_on=True, cal_points=()):
    from custom_components.padspan_ha import robot_beacon_store as BS
    from custom_components.padspan_ha import ws_backup
    counted, backups = [], []
    monkeypatch.setattr(vi, "licensed", lambda hass: True)
    monkeypatch.setattr(vi, "count_event", lambda hass, e: counted.append(e) or True)
    monkeypatch.setattr(vi, "count_event_daily", lambda hass, e: counted.append(e))

    async def _backup(hass, note, keys, **kw):
        backups.append(keys)
        return "bk_1"
    monkeypatch.setattr(ws_backup, "_auto_backup", _backup)

    async def _store_for(hass):
        async def recs(kinds=None):
            return list(records)
        return SimpleNamespace(async_records=recs)
    monkeypatch.setattr(BS, "store_for", _store_for)
    vs = vi.VacuumStore.__new__(vi.VacuumStore)
    vs.data = vi._default_data()
    vs.data["robot"]["beacon"] = {"on": beacon_on}
    saved = []

    async def _save():
        saved.append(1)
    vs.async_save = _save
    cal = SimpleNamespace(list_points=lambda: list(cal_points), true_points=lambda: list(cal_points))
    mdl = _Model(placed, barriers)
    fab = SimpleNamespace(rooms_flat=lambda: ROOMS)
    h = SimpleNamespace(data={DOMAIN: {DATA_CALIBRATION: cal, DATA_MODEL: mdl, DATA_FABRIC: fab, vi.DATA_VACUUM: vs}})

    async def _exec(fn, *a):
        return fn(*a)
    h.async_add_executor_job = _exec
    return h, vs, mdl, counted, backups, saved


def test_nothing_is_worked_out_while_the_program_is_off_even_with_the_robot_linked(monkeypatch):
    h, vs, *_ = _house(monkeypatch, _records(offsets={"AA:00:00:00:00:03": -18.0}), beacon_on=False)
    vs.data["link"] = {"enabled": True, "map_id": "m1"}
    r = asyncio.run(_ws(wsv.ws_vacuum_findings, h, card=True)).result
    assert r["found_on"] is False and r["found"] == [] and "findings" in r


def test_the_card_sees_the_findings_and_counts_each_group_shown(monkeypatch):
    h, _vs, _m, counted, _b, _s = _house(monkeypatch, _records(offsets={"AA:00:00:00:00:03": -18.0}))
    r = asyncio.run(_ws(wsv.ws_vacuum_findings, h, card=True)).result
    assert r["found_on"] is True and [f["kind"] for f in r["found"]] == ["weak"]
    assert counted == ["robot_found:operation_shown"]
    asyncio.run(_ws(wsv.ws_vacuum_findings, h))                                     # not the card: not counted
    assert counted == ["robot_found:operation_shown"]


def test_ignore_hides_a_finding_for_good(monkeypatch):
    h, vs, _m, counted, _b, saved = _house(monkeypatch, _records(offsets={"AA:00:00:00:00:03": -18.0}))
    fid = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"][0]["id"]
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=fid, action="ignore")).result
    assert r["found"] == [] and fid in vs.data["robot"]["found"]["ignored"] and saved
    assert "robot_found:operation_ignored" in counted
    again = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=fid, action="ignore"))
    assert again.error[0] == "not_found"


def _named(monkeypatch):
    from custom_components.padspan_ha import radio_check as rc
    r = {"source": "AA:00:00:00:00:01", "name": "Hall", "kind": "misplaced", "agree": ["fits"], "placed": {"room": "Den"},
         "found": {"x_m": 3.0, "y_m": 2.0, "floor_id": "main", "room": "Kitchen", "distance_m": 2.2}, "since": None, "tests": {}}
    # Named only while it stands where it was placed.
    monkeypatch.setattr(rc, "check", lambda pts, pos, *a, **k: {"radios": [dict(r)] if pos[r["source"]]["x_m"] != 3.0 else [], "spots": {}})


def test_a_receiver_named_here_is_the_cleanup_cards_with_its_backup_and_its_undo(monkeypatch):
    from custom_components.padspan_ha import cleanup as cu
    _named(monkeypatch)
    h, vs, mdl, counted, backups, _s = _house(monkeypatch, [])
    (f,) = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"]
    assert f["id"] == "cu_AA:00:00:00:00:01" and f["kind"] == "moved" and f["group"] == "placement"
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="apply")).result
    assert mdl.placed["AA:00:00:00:00:01"] == {"x_m": 3.0, "y_m": 2.0, "z_m": 2.2, "floor_id": "main"}
    assert backups == [["padspan_ha.fabric"]] and r["found"] == [] and r["done"] == []
    assert "robot_found:placement_applied" in counted
    (u,) = asyncio.run(cu.async_check(h))["undo"]                      # one list of changes, one Undo
    asyncio.run(cu.async_undo(h, u["id"]))
    assert mdl.placed["AA:00:00:00:00:01"] == PLACED["AA:00:00:00:00:01"]


def test_ignoring_a_receiver_here_is_its_placed_right_on_every_card(monkeypatch):
    from custom_components.padspan_ha import cleanup as cu
    _named(monkeypatch)
    h, vs, mdl, counted, _b, _s = _house(monkeypatch, [])
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id="cu_AA:00:00:00:00:01", action="ignore")).result
    assert r["found"] == [] and "robot_found:placement_ignored" in counted and mdl.placed == PLACED
    assert asyncio.run(cu.async_check(h))["radios"] == []


def test_a_move_made_before_the_cards_were_one_is_still_undone_here(monkeypatch):
    h, vs, mdl, counted, _b, _s = _house(monkeypatch, [])
    was = dict(mdl.placed["AA:00:00:00:00:01"])
    vs.data["robot"].setdefault("found", {})["done"] = {"f_x": {"kind": "moved", "group": "placement", "action": "apply", "ts": 1.0,
        "label": "AA:00:00:00:00:01", "undo": {"scanner": {"source": "AA:00:00:00:00:01", "from": was}}}}
    mdl.placed["AA:00:00:00:00:01"] = {**was, "x_m": 3.0}
    asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id="f_x", action="undo"))
    assert mdl.placed["AA:00:00:00:00:01"] == was and "robot_found:placement_undone" in counted


def test_a_door_answer_changes_the_walls_and_undo_puts_them_back(monkeypatch):
    h, vs, mdl, counted, backups, _s = _house(monkeypatch, [_outing("a", track=_cross(3))], barriers=[WALL])
    f = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"][0]
    assert f["kind"] == "door_missing"                                    # it crosses the wall PadSpan has
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="answer", answer="door_open"))
    assert r.error is None and len(mdl.barriers) == 2 and backups
    assert {"robot_found:doors_applied", "robot_found:answer_door_open"} <= set(counted)
    asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="undo"))
    assert mdl.barriers == [WALL] and "robot_found:doors_undone" in counted


def test_two_doorways_in_one_wall_are_undone_latest_first_and_leave_the_wall_as_it_was(monkeypatch):
    """Each answer cuts what the one before left: undoing the first while the second stands would put the whole wall
    back over the second's cut, overlapping it. It is refused until the second is undone."""
    h, vs, mdl, counted, _b, _s = _house(monkeypatch, [_outing("a", track=_cross(3, y=1.0) + _cross(3, y=2.6))],
                                          barriers=[WALL])
    first, second = sorted(asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"], key=lambda f: f["at"]["y_m"])
    assert first["kind"] == second["kind"] == "door_missing"
    for f in (first, second):
        assert asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="answer", answer="door_open")).error is None
    cut = [dict(b) for b in mdl.barriers]
    assert len(cut) == 3
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=first["id"], action="undo"))
    assert r.error[0] == "undo_later_first" and mdl.barriers == cut
    asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=second["id"], action="undo"))
    assert asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=first["id"], action="undo")).error is None
    assert mdl.barriers == [WALL] and vs.data["robot"]["found"]["done"] == {}


def test_a_cut_doorway_is_not_asked_again_as_an_opening(monkeypatch):
    h, vs, mdl, *_ = _house(monkeypatch, [_outing("a", track=_cross(3))], barriers=[WALL])
    (f,) = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"]
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="answer", answer="door_open")).result
    assert len(mdl.barriers) == 2 and [x for x in r["found"] if x["group"] == "doors"] == []
    # Undone, the wall is back and the doorway is asked about again.
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="undo")).result
    assert [(x["id"], x["kind"]) for x in r["found"]] == [(f["id"], "door_missing")]


def test_usually_closed_turns_an_opening_padspan_has_into_a_door_and_undo_opens_it_again(monkeypatch):
    door = {"id": "bar_d", "name": "Door K-D", "material": "open", "attenuation_dbm": 0, "floor_id": "main",
            "points_m": [[2.0, 4.15], [3.0, 4.15]]}
    trk = _line((1, 1), (4, 3)) + _line((4, 5), (1, 7))
    h, vs, mdl, counted, backups, _s = _house(monkeypatch, [_outing(f"o{i}", track=trk) for i in range(3)], barriers=[door])
    (f,) = [x for x in asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"] if x["kind"] == "door_unused"]
    r = asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="answer", answer="door_closed")).result
    (b,) = mdl.barriers
    assert b["id"] == "bar_d" and b["material"] == "custom" and b["attenuation_dbm"] == 6.0 and backups
    assert r["done"][0]["undo"] is True
    asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=f["id"], action="undo"))
    assert mdl.barriers == [door]
    # A door Home Assistant opens and closes (linked to its sensor) is left to it.
    linked = {**door, "linked_entity_id": "binary_sensor.k_d"}
    assert vf.plan_answer({**f, "barrier": {"id": "bar_d"}}, "door_closed", [linked], ROOMS)["set"] == []


def test_wall_is_an_answer_that_changes_nothing_and_later_asks_again_after_a_week(monkeypatch):
    h, vs, mdl, counted, backups, _s = _house(monkeypatch, [_outing("a", track=_cross(3))], barriers=[WALL])
    fid = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"][0]["id"]
    asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=fid, action="answer", answer="wall"))
    assert mdl.barriers == [WALL] and backups == [] and "robot_found:answer_wall" in counted
    vs.data["robot"]["found"]["done"].clear()
    asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=fid, action="answer", answer="later"))
    assert asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"] == []
    vs.data["robot"]["found"]["later"][fid] -= wsv._LATER_S + 1
    assert [f["id"] for f in asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"]] == [fid]


def test_only_door_questions_take_answers_and_only_a_receivers_place_applies(monkeypatch):
    h, *_ = _house(monkeypatch, _records(offsets={"AA:00:00:00:00:03": -18.0}))
    fid = asyncio.run(_ws(wsv.ws_vacuum_findings, h)).result["found"][0]["id"]
    assert asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=fid, action="answer", answer="door_open")).error[0] == "no_answer"
    assert asyncio.run(_ws(wsv.ws_vacuum_found_act, h, finding_id=fid, action="apply")).error[0] == "no_apply"


def test_acting_never_reaches_calibration():
    src = (CC / "ws_vacuum.py").read_text(encoding="utf-8")
    body = src[src.index("async def ws_vacuum_found_act"):src.index("@websocket_api.websocket_command({\"type\": \"padspan_ha/robot_wifi_readings\"")]
    assert "CALIBRATION_STORE_KEY" not in body and "add_point" not in body and "delete_point" not in body
    assert "cal." not in body and body.count("_auto_backup(") == 2


def test_no_command_takes_a_field_called_id():
    # Home Assistant's own message number is "id" (an int, set by the frontend's socket): a command that declared its
    # own "id" was refused on every real message (vacuum_found_act before 2026-11-29 took the finding's id there).
    import ast
    bad = []
    for f in sorted(CC.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or "websocket_command" not in ast.unparse(node.func) or not node.args:
                continue
            if isinstance(node.args[0], ast.Dict):
                for k in node.args[0].keys:
                    if k is not None and ast.unparse(k) in ("'id'", "vol.Required('id')", "vol.Optional('id')"):
                        bad.append(f.name)
    assert bad == []
    src = (CC / "www" / "padspan-ha" / "views" / "robovac_found.js").read_text(encoding="utf-8")
    assert "act({ id:" not in src and src.count("act({ finding_id:") == 3


# ── counters: counts only, one literal each ───────────────────────────────────────────────────────────────────────

SITE = re.compile(r'count_event(?:_daily)?\([^,()]*,\s*"robot_found:([a-z0-9_]+)"')


def test_every_word_has_one_literal_site_and_nothing_else_reaches_the_report():
    sites = {}
    for p in sorted(CC.glob("*.py")):
        for w in SITE.findall(p.read_text(encoding="utf-8")):
            sites.setdefault(w, []).append(p.name)
    assert set(sites) == set(T.ROBOT_FOUND_WORDS), set(sites) ^ set(T.ROBOT_FOUND_WORDS)
    assert all(v == ["ws_vacuum.py"] for v in sites.values())
    for w in T.ROBOT_FOUND_WORDS:
        assert T.event_allowed(f"robot_found:{w}")
    for bad in ("robot_found:Kitchen", "robot_found:AA:00:00:00:00:01", "robot_found:", "robot_found:weak"):
        assert not T.event_allowed(bad)
    allowed = 'ROBOT_FOUND_EVENTS: frozenset[str] = frozenset(f"robot_found:{w}" for w in ROBOT_FOUND_WORDS)'
    for p in sorted(CC.glob("*.py")):
        s = p.read_text(encoding="utf-8").replace(allowed, "")
        assert not re.search(r'f"robot_found:\{', s), p.name


# ── the Beacon program records PadSpan's answer for an iBeacon tag (found on a real house, 2026-11-29) ───────────

def test_the_programs_estimate_finds_an_ibeacon_by_its_mac_among_all_addresses():
    from custom_components.padspan_ha import robot_beacon as rb
    key = "ibeacon:00000000-0000-0000-0000-000000000001:1:2:C3:00:00:00:00:01"
    obj = {"address": key, "all_addresses": ["C3:00:00:00:00:01"], "x_m": 1.5, "y_m": 2.5, "floor_id": "main",
           "room": "Kitchen", "room_confidence": 0.75, "age_s": 0.4, "_source_rssi": {"AA:00:00:00:00:01": -71.2}}
    pc = SimpleNamespace(data={key: obj, "ble:11:22:33:44:55:66": {"address": "11:22:33:44:55:66"}})
    est = rb._estimate(pc, "C3:00:00:00:00:01")
    assert est and est["room"] == "Kitchen" and est["x_m"] == 1.5 and est["smoothed"] == {"AA:00:00:00:00:01": -71.2}
    assert rb._estimate(pc, "C3:00:00:00:00:02") is None
