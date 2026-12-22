# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A reading taken right at its own receiver is contact, not distance (calibration_store.contact, 2026-12-21).

The Radio verifier saves its check at the receiver's own spot: the phone held against it is heard at about -35 dB. Every
distance law clamps a distance that small, so the reading made the receiver look far louder than it is (simulated: the
map's reading 1 m from it went from -62.9 to -54.8 dB), and phones were pushed away from it on a floor with few readings.
One rule, used by every position and model consumer; the verifier keeps the contact result on its check."""

from __future__ import annotations

import importlib.util
import math
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import calibration_store as CS
from custom_components.padspan_ha import radio_check as rc
from custom_components.padspan_ha import radio_model as rm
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
    # Across within CONTACT_M, a height unknown: across alone decides (held up to it, perhaps).
    assert contact(near, "R", AT["R"]) and contact(near, "R", (1.25, 2.25, "upper", None))
    # Both heights known: up and down counts too.
    assert contact({**near, "device_height_m": 1.2}, "R", AT["R"])
    assert not contact({**near, "device_height_m": 1.5}, "R", AT["R"])
    assert contact({**near, "h": 0.8}, "R", AT["R"]) and not contact({**near, "h": 0.1}, "R", AT["R"])   # a visit's "h"
    # Farther across, another floor, no receiver: none.
    assert not contact({**near, "x_m": 1.7}, "R", AT["R"])
    assert not contact({**near, "floor_id": "main"}, "R", AT["R"]) and not contact(near, "R", None)
    # The verifier's own word holds wherever the receiver is now, and only for the receiver it names.
    held = {"x_m": 9.0, "y_m": 9.0, "floor_id": "main", "receiver_check": {"source": "R"}}
    assert contact(held, "R") and contact(held, "R", AT["R"]) and not contact(held, "B", AT["B"])
    assert not contact(None, "R", AT["R"]) and CS.CONTACT_M == 0.3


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
    # ...and a point pinned at the receiver (Pin & Listen, no height of its own) is contact by its place alone.
    raw.pop("device_height_m")
    assert abs(_map(SPOTS + [raw]).mu["R"][c] - plain.mu["R"][c]) < 1e-9


def test_a_tag_carried_past_a_receiver_at_its_own_height_is_left_out_of_the_map():
    cells = sm.cells_of([("Spare", 0, [(0, 0), (6, 0), (6, 4), (0, 4)])])
    rx = {"R": (1.25, 2.25, 0, 0.3)}                                       # a receiver in a socket
    ev = [(x, y, 0, 0.1, {"R": _law("R", x, y)}, 4.0, "bo_1") for x, y in [(2.75, 1.25), (3.75, 3.25), (4.75, 1.25), (5.25, 2.25)]]
    past = (1.3, 2.3, 0, 0.1, {"R": -30.0}, 4.0, "bo_1")
    a, b = sm.SignalMap(cells, rx, ev, [0.0], 0.6), sm.SignalMap(cells, rx, ev + [past], [0.0], 0.6)
    assert all(abs(x - y) < 1e-9 for x, y in zip(a.mu["R"], b.mu["R"])) and a.squares + 1 == b.squares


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
    raw.pop("device_height_m")                    # pinned at the receiver with no height: across alone decides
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
    assert "R" in pinned["rx"]                            # ...a pinned point's reading reaches row(), which says contact
    site = _site()
    assert rm.row(pinned, "R", site) is None and rm.row(pinned, "B", site) is not None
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
    assert rc._fp(plain) == {"R": -35.0, "B": -62.0} and rc._fp(plain, AT) == {"B": -62.0}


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
    from custom_components.padspan_ha import ws_calibration as W
    cal = MagicMock()
    cal.async_move_points = AsyncMock(return_value=1)
    monkeypatch.setattr(W, "_get_cal_store", AsyncMock(return_value=cal))
    conn = MagicMock()
    await _bare(W.ws_calibration_move_points)(MagicMock(), conn, {"id": 1, "moves": {"chk": [1.35, 2.25]}})
    cal.async_move_points.assert_awaited_once_with({"chk": (1.35, 2.25)})
    assert conn.send_result.call_args.args[1] == {"ok": True, "moved": 1}
    for bad in ({"chk": [float("nan"), 1]}, {"chk": "here"}, {"chk": [1]}):
        conn = MagicMock()
        cal.async_move_points.reset_mock()
        await _bare(W.ws_calibration_move_points)(MagicMock(), conn, {"id": 2, "moves": bad})
        conn.send_error.assert_called_once()
        cal.async_move_points.assert_not_awaited()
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
