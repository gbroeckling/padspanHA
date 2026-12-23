# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A reading taken right at its own receiver is contact, not distance (receiver_contact.contact, 2026-12-21).

The Radio verifier saves its check at the receiver's own spot: the phone held against it is heard at about -35 dB. Every
distance law clamps a distance that small, so the reading made the receiver look far louder than it is (simulated: the
map's reading 1 m from it went from -62.9 to -54.8 dB), and phones were pushed away from it on a floor with few readings.
One rule, narrow so a house with no verifier checks reads every reading as before: the check's own receiver, or the
point's and the receiver's heights both known and within 0.3 m in 3D. The verifier keeps the contact result on its check."""

from __future__ import annotations

import importlib.util
import math
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import calibration_store as CS
from custom_components.padspan_ha import heldout as HO
from custom_components.padspan_ha import radio_check as rc
from custom_components.padspan_ha import radio_model as rm
from custom_components.padspan_ha import receiver_contact as RC
from custom_components.padspan_ha import signal_evidence as se
from custom_components.padspan_ha import signal_map as sm
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.calibration_store import CalibrationStore, contact, receiver_at
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.heldout import SpatialSite
from custom_components.padspan_ha.random_forest import RandomForestLocator

_ROOT = Path(__file__).resolve().parents[1]
# One room, 6 x 4 m, upstairs; R on a shelf at 1 m, B and C on the walls.
POS = {"R": {"x_m": 1.25, "y_m": 2.25, "z_m": 1.0, "floor_id": "upper"},
       "B": {"x_m": 5.75, "y_m": 2.25, "z_m": 2.2, "floor_id": "upper"},
       "C": {"x_m": 3.25, "y_m": 0.25, "z_m": 2.2, "floor_id": "upper"}}
AT = {s: receiver_at(p) for s, p in POS.items()}
NOW = datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp()


def _law(src: str, x: float, y: float) -> float:
    p = POS[src]
    return round(-59.0 - 25.0 * math.log10(max(0.5, math.hypot(x - p["x_m"], y - p["y_m"]))), 1)


def _pt(x: float, y: float, pid: str, **kw) -> dict:
    rd = kw.pop("readings", None) or {s: _law(s, x, y) for s in POS}
    return {"id": pid, "x_m": x, "y_m": y, "floor_id": "upper", "room": "Spare", "label": "", "device_id": "phone",
            "collected_at": "2026-12-20T10:00:00+00:00", "weight": 1.0,
            "scanner_readings": [{"source": s, "mean_rssi": v, "rssi_samples": [v - 1, v, v + 1], "sample_count": 3}
                                 for s, v in rd.items()], **kw}


def _check(**kw) -> dict:
    """The verifier's check of R: at its own spot and height, R heard at contact strength."""
    return _pt(1.25, 2.25, "chk", readings={"R": -35.0, "B": -62.0, "C": -63.0}, device_height_m=1.0,
               receiver_check={"source": "R", "placed": None, "db": -35.0, "n": 15}, **kw)


SPOTS = [_pt(x, y, f"p{i}") for i, (x, y) in enumerate([(2.75, 1.25), (3.75, 3.25), (4.75, 1.25), (2.25, 3.25),
                                                        (5.25, 3.25), (3.25, 2.25), (0.75, 0.75)])]


# ── the rule ─────────────────────────────────────────────────────────────────

def test_the_rule():
    assert receiver_at(POS["R"]) == (1.25, 2.25, "upper", 1.0)
    assert receiver_at({"x_m": 1, "y_m": 2, "floor_id": "main"}) == (1.0, 2.0, "main", None)
    assert receiver_at({"x_m": None, "y_m": 2}) is None and receiver_at(None) is None
    near = {"x_m": 1.4, "y_m": 2.4, "floor_id": "upper"}
    # No height of its own (every Pin & Listen point): never contact by its place, however near.
    assert not contact(near, "R", AT["R"]) and not contact({**near, "x_m": 1.25, "y_m": 2.25}, "R", AT["R"])
    # Both heights known: within CONTACT_M in 3D (0.15, 0.15 across and 0.2 up: 0.29 m).
    assert contact({**near, "device_height_m": 1.2}, "R", AT["R"])
    assert not contact({**near, "device_height_m": 1.5}, "R", AT["R"])
    assert contact({**near, "h": 0.8}, "R", AT["R"]) and not contact({**near, "h": 0.1}, "R", AT["R"])   # a visit's "h"
    assert contact({**near, "x_m": 1.5, "y_m": 2.25, "h": 1.0}, "R", AT["R"])                           # 0.25 m across
    assert not contact({**near, "x_m": 1.6, "y_m": 2.25, "h": 1.0}, "R", AT["R"])                       # 0.35 m across
    # The receiver's height not known: no contact by place either.
    assert not contact({**near, "device_height_m": 1.0}, "R", (1.25, 2.25, "upper", None))
    # Farther, another floor, no receiver: none.
    assert not contact({**near, "x_m": 1.7, "h": 1.0}, "R", AT["R"])
    assert not contact({**near, "floor_id": "main", "h": 1.0}, "R", AT["R"]) and not contact({**near, "h": 1.0}, "R", None)
    # The verifier's own word holds wherever the receiver is now, and only for the receiver it names.
    held = {"x_m": 9.0, "y_m": 9.0, "floor_id": "main", "receiver_check": {"source": "R"}}
    assert contact(held, "R") and contact(held, "R", AT["R"]) and not contact(held, "B", AT["B"])
    assert not contact(None, "R", AT["R"]) and CS.CONTACT_M == RC.CONTACT_M == 0.3
    assert CS.contact is RC.contact and CS.receiver_at is RC.receiver_at and sm.contact is RC.contact


def test_the_rule_needs_no_home_assistant():
    src = (_ROOT / "custom_components" / "padspan_ha" / "receiver_contact.py").read_text(encoding="utf-8")
    assert "homeassistant" not in src and "from ." not in src
    assert "from .receiver_contact import contact" in (_ROOT / "custom_components" / "padspan_ha" / "signal_map.py").read_text(encoding="utf-8")


# ── the signal map ───────────────────────────────────────────────────────────

def _map(points: list[dict], positions: dict | None = POS) -> sm.SignalMap:
    cells = sm.cells_of([("Spare", 0, [(0, 0), (6, 0), (6, 4), (0, 4)])])
    rx = {s: (p["x_m"], p["y_m"], 0, p["z_m"]) for s, p in POS.items()}
    ev = se.from_points(points, {"upper": 0}, NOW, lambda _s: NOW, positions)
    return sm.SignalMap(cells, rx, ev, [0.0], 1.0)


def test_the_signal_map_a_metre_from_the_receiver_is_the_same_with_a_check_point_at_it():
    plain, checked = _map(SPOTS), _map(SPOTS + [_check()])
    c = plain.ix[(4, 4, 0)]                       # the cell at (2.25, 2.25): 1 m from R
    assert plain.cells[c][:2] == (2.25, 2.25)
    assert abs(checked.mu["R"][c] - plain.mu["R"][c]) < 1e-9
    # The check's other readings are evidence of that spot all the same.
    assert checked.mu["B"][c] != plain.mu["B"][c]
    # The test bites: the same reading, said to be half a metre above the receiver and with no word of a check, is
    # taken for distance, and the receiver reads louder a metre away.
    raw = _check()
    raw.pop("receiver_check")
    assert _map(SPOTS + [{**raw, "device_height_m": 1.5}]).mu["R"][c] - plain.mu["R"][c] > 2.0
    # ...and a point pinned at the receiver with no height of its own (Pin & Listen) is read as it always was: no rule
    # at all (no receiver places given) makes the same map.
    raw.pop("device_height_m")
    assert _map(SPOTS + [raw]).mu["R"] == _map(SPOTS + [raw], positions=None).mu["R"]


def test_a_tag_carried_past_a_receiver_at_its_own_height_is_left_out_of_the_map():
    cells = sm.cells_of([("Spare", 0, [(0, 0), (6, 0), (6, 4), (0, 4)])])
    rx = {"R": (1.25, 2.25, 0, 0.3)}                                       # a receiver in a socket
    ev = [(x, y, 0, 0.1, {"R": _law("R", x, y)}, 4.0, "bo_1") for x, y in [(2.75, 1.25), (3.75, 3.25), (4.75, 1.25), (5.25, 2.25)]]
    past = (1.3, 2.3, 0, 0.1, {"R": -30.0}, 4.0, "bo_1")                   # 0.21 m from it in 3D
    a, b = sm.SignalMap(cells, rx, ev, [0.0], 0.6), sm.SignalMap(cells, rx, ev + [past], [0.0], 0.6)
    assert all(abs(x - y) < 1e-9 for x, y in zip(a.mu["R"], b.mu["R"])) and a.squares + 1 == b.squares
    # Beside it but more than 0.3 m away in 3D (0.25 across, 0.2 down: 0.32 m): kept, as before.
    beside = (1.5, 2.25, 0, 0.1, {"R": -45.0}, 4.0, "bo_1")
    c = sm.SignalMap(cells, rx, ev + [beside], [0.0], 0.6)
    assert any(abs(x - y) > 1e-6 for x, y in zip(a.mu["R"], c.mu["R"]))
    # The owner's points were ruled on before the map (signal_evidence.from_points): a square of one is kept here.
    mine = (1.3, 2.3, 0, 0.1, {"R": -30.0}, 4.0, "own:p1")
    d = sm.SignalMap(cells, rx, ev + [mine], [0.0], 0.6)
    assert any(abs(x - y) > 1e-6 for x, y in zip(a.mu["R"], d.mu["R"]))


# ── the path-loss fits ───────────────────────────────────────────────────────

def _store(points: list[dict]) -> CalibrationStore:
    s = CalibrationStore.__new__(CalibrationStore)
    s.hass = MagicMock()
    s.hass.data = {}
    s.store = AsyncMock()
    s.data = {"points": points, "model": {}}
    s._rf = RandomForestLocator()
    s._model = MagicMock()
    s._model.scanner_positions_m.return_value = POS
    s._model.scanner_absolute_z_m.return_value = {k: v["z_m"] for k, v in POS.items()}
    s._model.floor_base_elevations_m.return_value = {"upper": 0.0}
    return s


def test_the_lines_fit_leaves_contact_out():
    raw = _check()
    raw.pop("receiver_check")
    raw.pop("device_height_m")                    # no height: at the carry height, on R: the fit's own clamp, as ever
    assert _store(SPOTS).fit_path_loss("R") == _store(SPOTS + [_check()]).fit_path_loss("R") \
        == _store(SPOTS + [raw]).fit_path_loss("R")


def _site() -> SpatialSite:
    return SpatialSite(positions={s: (p["x_m"], p["y_m"], "upper") for s, p in POS.items()}, fit_sources=set(POS), ref=-59.0,
                       n_exp=2.5, abs_z={s: p["z_m"] for s, p in POS.items()}, floor_bases={"upper": 0.0},
                       heights={s: p["z_m"] for s, p in POS.items()})


def test_the_held_out_fit_leaves_contact_out():
    pts = SPOTS + [_check()]
    terms = _site().fit_terms(pts, frozenset())
    assert len(pts) - 1 not in terms["R"][0] and len(pts) - 1 in terms["B"][0]
    assert _site().at("R") == (1.25, 2.25, "upper", 1.0)
    # Without heights given they are read back from abs_z.
    s = _site()
    s.heights = None
    assert s.at("R") == (1.25, 2.25, "upper", 1.0) and s.at("nope") is None


def test_the_radio_model_leaves_contact_out():
    vs = rm.visits([_check()])
    assert set(vs[0]["rx"]) == {"B", "C"}                 # the check's own word, at the visit
    pinned = rm.visits([{**_check(), "receiver_check": None, "device_height_m": None}])[0]
    assert "R" in pinned["rx"]                            # ...a pinned point's reading reaches row()
    site = _site()
    # No height: carried at the site's height, right on R: row()'s own clamp, as it always was.
    assert rm.row(pinned, "R", site) is None and rm.row(pinned, "B", site) is not None
    held = rm.visits([{**_check(), "receiver_check": None}])[0]           # its height known, 1.0 m: contact
    assert held["h"] == 1.0 and rm.row(held, "R", site) is None
    far = rm.visits([SPOTS[0]])[0]
    assert rm.row(far, "R", site) is not None


# ── the fingerprint match ────────────────────────────────────────────────────

def test_the_fingerprint_match_leaves_a_contact_reading_out_of_both_sides():
    s = _store([_check(), _pt(5.25, 1.25, "far", readings={"R": -75.0, "B": -60.0, "C": -60.0})])
    got = s.knn_locate({"R": -55.0, "B": -68.0, "C": -73.0}, k=1)
    assert (got["x_m"], got["y_m"], got["shared_scanners"]) == (1.25, 2.25, 2)
    # Another receiver's reading at the check is compared as ever.
    got = s.knn_locate({"B": -60.0, "C": -61.0}, k=1)
    assert got["shared_scanners"] == 2
    # Points given (the Cleanup card's before and after) are masked the same way.
    got = s.knn_locate({"R": -55.0, "B": -68.0, "C": -73.0}, k=1, points=s.match_points())
    assert got["shared_scanners"] == 2


def test_the_changed_test_reads_no_contact_step():
    near = {"x_m": 1.3, "y_m": 2.3, "floor_id": "upper", "receiver_check": {"source": "R"},
            "scanner_readings": [{"source": s, "mean_rssi": v} for s, v in (("R", -35.0), ("B", -62.0))]}
    assert rc._fp(near) == {"B": -62.0}
    plain = {**near, "receiver_check": None}
    # No height of its own: read as before. Its height known, beside R in 3D: contact.
    assert rc._fp(plain) == {"R": -35.0, "B": -62.0} and rc._fp(plain, AT) == {"R": -35.0, "B": -62.0}
    assert rc._fp({**plain, "device_height_m": 1.1}, AT) == {"B": -62.0}


# ── a house with no verifier checks: nothing changes ─────────────────────────

# Points with no height of their own (Pin & Listen) beside R: 0.45 m and 0.55 m across, and 0.2 m across with R heard
# loud, as pinned right at it.
BESIDE = [_pt(1.70, 2.25, "n45"), _pt(1.25, 1.70, "n55"),
          _pt(1.40, 2.35, "n20", readings={"R": -38.0, "B": _law("B", 1.40, 2.35), "C": _law("C", 1.40, 2.35)})]
QUERIES = [{"R": -45.0, "B": -70.0, "C": -68.0}, {"R": -60.0, "B": -62.0, "C": -61.0}, {"R": -52.0, "B": -66.0}]


def _every_consumer(points: list[dict]) -> dict:
    m = _map(points)
    s = _store(points)
    site = _site()
    vs = rm.visits(points)
    return {"map": (m.mu, m.var, m.noise, m.squares), "fits": {src: s.fit_path_loss(src) for src in POS},
            "knn": [s.knn_locate(q, k=3) for q in QUERIES],
            "knn_given": [s.knn_locate(q, k=3, points=s.match_points()) for q in QUERIES],
            "loo": s.loo_accuracy(), "terms": site.fit_terms(points, frozenset()), "visits": vs,
            "rows": [rm.row(v, src, site) for v in vs for src in POS], "check": [rc._fp(p, AT) for p in points],
            "held_out": HO.evaluate(points, site=site), "mask": CS._contact_mask(points, AT)}


def test_a_house_without_checks_reads_every_reading_as_in_0_38_364(monkeypatch):
    """A point with no height 0.3-0.6 m across from a dot, or under 0.3 m: every consumer answers exactly as with no
    contact rule at all (v0.38.364)."""
    pts = SPOTS + BESIDE
    now = _every_consumer(pts)
    assert now["mask"] == {}
    for mod in (CS, HO, rm, se, sm, rc):
        monkeypatch.setattr(mod, "contact", lambda *_a, **_k: False)
    assert _every_consumer(pts) == now


# ── Calibration Results: the same mask as the live match ─────────────────────

def test_the_calibration_score_masks_contact_as_the_live_match_does():
    near = [_pt(2.0, 2.25, "a"), _pt(1.25, 3.0, "b"), _pt(0.75, 1.5, "c")]
    s = _store(SPOTS + near + [_check()])
    rows, fps, keys, held = s._loo_inputs(None)[1:]
    assert held[-1] == frozenset({"R"}) and not any(held[:-1])
    # Point i left out: its nearest by _loo_knn's distance are knn_locate's own over the others.
    base = CS._loo_knn(rows, fps, keys, held)
    assert base == s.loo_accuracy()
    unmasked = CS._loo_knn(rows, fps, keys)
    assert base != unmasked                       # the check's contact reading moved the score
    # The kept answer knows the mask: the same points with the check's word gone are another key.
    k1 = s._loo_inputs(None)[0]
    plain = {**_check(), "receiver_check": None, "device_height_m": None}
    assert _store(SPOTS + near + [plain])._loo_inputs(None)[0] != k1


def test_the_held_out_pre_filter_masks_contact_as_the_match_does():
    pts = SPOTS + [_check()]
    fps = [CalibrationStore._readings_to_map(p, frozenset()) for p in pts]
    held = {len(pts) - 1: frozenset({"R"})}
    q = {"R": -55.0, "B": -68.0, "C": -73.0}
    got = HO._Fingerprints(fps, held).nearest(q, set(), 3)
    want = sorted(sorted(range(len(pts)), key=lambda j: (CalibrationStore.match_distance(
        {k: v for k, v in q.items() if k not in held.get(j, ())}, {k: v for k, v in fps[j].items() if k not in held.get(j, ())})
        or (math.inf,))[0])[:3])
    assert got == want and len(pts) - 1 in got


# ── the stored check ─────────────────────────────────────────────────────────

def test_the_check_keeps_the_held_receivers_result_though_its_reading_is_left_out():
    s = _store([])
    s._model = None
    p = {"map_id": "m", "x_m": 1.25, "y_m": 2.25, "floor_id": "upper", "room": "Spare",
         "receiver_check": {"source": "R", "placed": None},
         "scanner_readings": [{"source": "R", "rssi_samples": [-35.0, -36.0]}, {"source": "B", "rssi_samples": [-60.0, -61.0, -62.0]}]}
    c = s._clean_point(p)
    assert [r["source"] for r in c["scanner_readings"]] == ["B"]         # two readings: under the gate
    assert c["receiver_check"] == {"source": "R", "placed": None, "db": -35.5, "n": 2}
    # A receiver left out (disabled) keeps its result on the check too.
    s.hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={"disabled_radios": {"R": {}}})}}
    c = s._clean_point({**p, "scanner_readings": [{"source": "R", "rssi_samples": [-35.0, -36.0, -34.0]},
                                                  {"source": "B", "rssi_samples": [-60.0, -61.0, -62.0]}]})
    assert [r["source"] for r in c["scanner_readings"]] == ["B"] and c["receiver_check"]["db"] == -35.0
    # Never heard: no number.
    c = s._clean_point({**p, "receiver_check": {"source": "C"}})
    assert (c["receiver_check"]["db"], c["receiver_check"]["n"]) == (None, 0)


# ── the commands ─────────────────────────────────────────────────────────────

def _bare(fn):
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__
    return fn


async def test_checks_move_by_the_owners_press_and_back(monkeypatch):
    """Only the verifier's own checks of the receivers named move or go, after a calibration backup, through the store's
    one way (async_change_points); none, nothing changes; each Undo is kept on the server."""
    from custom_components.padspan_ha import ws_backup as WB
    from custom_components.padspan_ha import ws_calibration as W
    from custom_components.padspan_ha.const import CALIBRATION_STORE_KEY
    cal = _store([{"id": "chk", "map_id": "", "x_m": 1.25, "y_m": 2.25, "receiver_check": {"source": "R"}},
                  {"id": "chkB", "map_id": "", "x_m": 5.75, "y_m": 2.25, "receiver_check": {"source": "B"}},
                  {"id": "plain", "map_id": "", "x_m": 3.0, "y_m": 2.0}])
    monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=cal))
    backup = AsyncMock(return_value="bk1")
    monkeypatch.setattr(WB, "_auto_backup", backup)
    conn = MagicMock()
    await _bare(W.ws_calibration_move_points)(MagicMock(), conn, {"id": 1, "moves": {"chk": [1.35, 2.25]}, "sources": ["R"]})
    out = conn.send_result.call_args.args[1]
    assert out["ok"] and out["moved"] == 1 and out["change_id"] and cal.data["points"][0]["x_m"] == 1.35
    assert backup.await_args.args[2] == [CALIBRATION_STORE_KEY]
    was = [dict(p) for p in cal.data["points"]]
    for bad, src in (({"chk": [float("nan"), 1]}, ["R"]), ({"chk": "here"}, ["R"]), ({"chk": [1]}, ["R"]),
                     ({"plain": [1, 1]}, ["R"]), ({"chkB": [1, 1]}, ["R"]), ({"chk": [1, 1], "plain": [2, 2]}, ["R"]),
                     ({"chk": [1, 1]}, [])):
        conn = MagicMock()
        backup.reset_mock()
        await _bare(W.ws_calibration_move_points)(MagicMock(), conn, {"id": 2, "moves": bad, "sources": src})
        conn.send_error.assert_called_once()
        backup.assert_not_awaited()
        assert cal.data["points"] == was
    # Removed: the same rule; a plain point or another receiver's check refuses the whole removal.
    for ids, src in ((["chk", "plain"], ["R"]), (["chkB"], ["R"]), (["chk"], [])):
        conn = MagicMock()
        await _bare(W.ws_calibration_remove_checks)(MagicMock(), conn, {"id": 3, "point_ids": ids, "sources": src})
        assert conn.send_error.call_args.args[1:] == ("invalid", "Only the Radio verifier's own checks of these receivers are removed here.")
        assert cal.data["points"] == was
    conn = MagicMock()
    await _bare(W.ws_calibration_remove_checks)(MagicMock(), conn, {"id": 4, "point_ids": ["chk"], "sources": ["R"]})
    gone = conn.send_result.call_args.args[1]
    assert gone["removed"] == 1 and [p["id"] for p in cal.data["points"]] == ["chkB", "plain"]
    # Undo, from the server: the check back as it was, its id too; never twice.
    conn = MagicMock()
    await _bare(W.ws_calibration_change_undo)(MagicMock(), conn, {"id": 5, "change_id": gone["change_id"]})
    assert conn.send_result.call_args.args[1] == {"ok": True, "restored": 1, "moved": 0}
    assert sorted(p["id"] for p in cal.data["points"]) == ["chk", "chkB", "plain"]
    conn = MagicMock()
    await _bare(W.ws_calibration_change_undo)(MagicMock(), conn, {"id": 6, "change_id": gone["change_id"]})
    assert conn.send_error.call_args.args[1:] == ("undone", "That change was undone already.")
    # No backup: nothing moves, nothing goes, nothing is undone.
    backup.return_value = None
    was = [dict(p) for p in cal.data["points"]]
    for fn, m, code in ((W.ws_calibration_move_points, {"moves": {"chk": [1, 1]}, "sources": ["R"]}, "backup_failed"),
                        (W.ws_calibration_remove_checks, {"point_ids": ["chk"], "sources": ["R"]}, "backup_failed"),
                        (W.ws_calibration_change_undo, {"change_id": out["change_id"]}, "backup_failed")):
        conn = MagicMock()
        await _bare(fn)(MagicMock(), conn, {"id": 7, **m})
        assert conn.send_error.call_args.args[1] == code
        assert cal.data["points"] == was
    from custom_components.padspan_ha import websocket as WS
    assert "async_register_command(hass, ws_calibration_move_points)" in Path(WS.__file__).read_text(encoding="utf-8")


async def test_receivers_are_placed_in_one_write_after_a_backup(monkeypatch):
    """The verifier's every move (a nudge, two dots swapped, a dot moved or a receiver placed where the phone found it,
    and each Undo): one fabric write, after a backup; no backup, nothing moved."""
    from custom_components.padspan_ha import ws_fabric as F
    from custom_components.padspan_ha.const import DATA_MODEL, FABRIC_STORE_KEY
    fab = MagicMock()
    fab.async_spatial_update = AsyncMock()
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_MODEL: SimpleNamespace(fabric=fab)}}
    backup = AsyncMock(return_value="bk1")
    monkeypatch.setattr(F, "_auto_backup", backup)
    conn = MagicMock()
    places = {"A": {"x_m": 6, "y_m": 1, "z_m": 2.0, "floor_id": "upper"}, "B": {"x_m": 1, "y_m": 1, "z_m": 2.2, "floor_id": "upper"}}
    await _bare(F.ws_fabric_scanners_place)(hass, conn, {"id": 1, "places": places})
    assert backup.await_args.args[2] == [FABRIC_STORE_KEY] and backup.await_args.kwargs["slot"] == "radio_verifier"
    kw = fab.async_spatial_update.await_args.kwargs
    assert kw["set_scanners"]["A"] == {"x_m": 6.0, "y_m": 1.0, "z_m": 2.0, "map_id": None, "floor_id": "upper"}
    assert kw["set_scanners"]["B"]["x_m"] == 1.0 and kw["remove_scanners"] == []
    assert conn.send_result.call_args.args[1] == {"ok": True, "placed": 2, "removed": 0, "backup": "bk1"}
    # An Undo of placing a receiver that had no place takes it off the plan again.
    fab.async_spatial_update.reset_mock()
    await _bare(F.ws_fabric_scanners_place)(hass, MagicMock(), {"id": 2, "places": {}, "remove": ["B"]})
    assert fab.async_spatial_update.await_args.kwargs["remove_scanners"] == ["B"]
    # Not a number, nothing asked, or no backup: nothing is written.
    for msg, back in (({"places": {"A": {"x_m": "x", "y_m": 1}}}, "bk"), ({"places": {}}, "bk"), ({"places": places}, None)):
        fab.async_spatial_update.reset_mock()
        backup.return_value = back
        conn = MagicMock()
        await _bare(F.ws_fabric_scanners_place)(hass, conn, {"id": 3, **msg})
        conn.send_error.assert_called_once()
        fab.async_spatial_update.assert_not_awaited()
    from custom_components.padspan_ha import websocket as WS
    assert "async_register_command(hass, ws_fabric_scanners_place)" in Path(WS.__file__).read_text(encoding="utf-8")


async def test_a_swap_moves_the_check_to_the_new_receiver(monkeypatch):
    from custom_components.padspan_ha import ws_calibration as W
    s = _store([_check(), _pt(4.0, 2.0, "other")])
    monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=s))
    s.rf_points_changed = MagicMock()
    s.async_backup_first = AsyncMock(return_value="bk_test")       # its backup: tests/test_calibration_changes.py
    await _bare(W.ws_calibration_swap_radio)(MagicMock(), MagicMock(), {"id": 1, "old_source": "R", "new_source": "R2"})
    assert s.data["points"][0]["receiver_check"]["source"] == "R2"
    assert {r["source"] for r in s.data["points"][0]["scanner_readings"]} == {"R2", "B", "C"}


# ── the opt-in report ────────────────────────────────────────────────────────

def test_the_report_counts_the_verifiers_words_only():
    for k in T.RADIO_VERIFY_ACTIONS:
        assert T.event_allowed(f"radio_verify:{k}"), k
    assert not T.event_allowed("radio_verify:Kitchen") and not T.event_allowed("radio_verify:")
    spec = importlib.util.spec_from_file_location("telemetry_summary", _ROOT / "server" / "telemetry_summary.py")
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    assert set(ts._RADIO_VERIFY) == T.RADIO_VERIFY_EVENTS
    lines = ts.radio_verify_section([{"install_id": "a", "usage": {"radio_verify:double": 2, "radio_verify:deaf": 1}},
                                     {"install_id": "b", "usage": {"radio_verify:double": 1, "cal_results_opened": 4}}])
    assert lines[0].startswith("Radio verifier") and any("double" in x and " 3 " in x and "2 installs" in x for x in lines)
    assert not any("louder" in x for x in lines)
    assert ts.radio_verify_section([])[1] == "  none reported"
    assert "radio_verify_section(reports)" in (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("mod", ["signal_evidence", "radio_model", "heldout", "radio_check", "floor_choice", "signal_map"])
def test_every_consumer_reads_the_one_rule(mod):
    src = (_ROOT / "custom_components" / "padspan_ha" / f"{mod}.py").read_text(encoding="utf-8")
    assert "contact" in src and "d_sq < 0.09" not in src and "if d < 0.3" not in src
