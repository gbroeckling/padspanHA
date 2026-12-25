# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every reader of a device's per-receiver readings in the package, classified (positioning_held_readings).

A reading the smoothing holds for a receiver that did not hear the device this poll is no measurement. One count says
which is which: _smooth_room's _miss, polls since that receiver last heard the device (0: this poll; the object's
_source_rssi_age_s, the same in seconds). Whatever PLACES a device may use a held reading: holding on to it is the point.
Whatever LEARNS, RECORDS or SHOWS a reading as heard now must not. A new reader fails here until it is classified.
Calibration points and the robovac's points are made from raw adverts only, never from these (the list at the end)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "custom_components" / "padspan_ha"
# The containers a device's per-receiver readings live in, and the one count of their age.
NAMES = {"_ema_rssi", "_live_ema", "_source_rssi", "_source_rssi_age_s", "source_distances_m", "_held_for_map",
         "_held_next", "_silence_miss", "_reading_ages"}

PLACES, MUST_NOT, STATE = "places: may use a held reading", "must not use a held reading", "keeps or clears the state"
READERS: dict[tuple[str, str], tuple[str, str]] = {
    ("presence_coordinator.py", "PresenceCoordinator.__init__"): (STATE, "makes the containers"),
    ("presence_coordinator.py", "PresenceCoordinator._async_poll"): (STATE, "an excluded receiver's readings dropped"),
    ("presence_coordinator.py", "PresenceCoordinator._evict_object"): (STATE, "let go with the device"),
    ("presence_coordinator.py", "PresenceCoordinator._rekey_kalman_state"): (STATE, "moved to the device's new address"),
    ("presence_coordinator.py", "PresenceCoordinator.clear_scanner"): (STATE, "a removed receiver's readings dropped"),
    ("presence_coordinator.py", "PresenceCoordinator.clear_smoothing_state"): (STATE, "all of it dropped"),
    ("presence_coordinator.py", "PresenceCoordinator._rx_note"): (STATE, "hands the last poll's held readings on"),
    ("presence_coordinator.py", "PresenceCoordinator._smooth_room"):
        (PLACES, "room scoring, the solve, the floor hold the readings; its learners take _live_ema (checked below)"),
    ("presence_coordinator.py", "PresenceCoordinator._held_after"): (PLACES, "the readings that stand, for the map"),
    ("presence_coordinator.py", "PresenceCoordinator._signal_devices"): (PLACES, "the map takes the held readings"),
    ("presence_coordinator.py", "PresenceCoordinator._reading_ages"): (MUST_NOT, "the one count: each reading's age"),
    ("presence_coordinator.py", "PresenceCoordinator._async_poll._object_loop"):
        (PLACES, "the object's smoothed readings (_source_rssi) with each one's age beside them (_source_rssi_age_s)"),
    ("sensor.py", "PadSpanScannerDistanceSensor.native_value"): (PLACES, "the placing's distance to a receiver"),
    ("sensor.py", "PadSpanScannerDistanceSensor.extra_state_attributes"):
        (MUST_NOT, "shows the reading with its age (rssi_age_s): a held one never looks heard now"),
    ("sensor.py", "async_setup_entry._check_new"): (STATE, "which receivers get a distance sensor"),
    ("robot_beacon.py", "_estimate"): (PLACES, "the scoreboard keeps what the placing believed beside its answer"),
    ("snapshot_builder.py", "ws_live_snapshot"):
        (MUST_NOT, "the calibration match's diagnostic: with the switch on, readings heard this poll only"),
    ("ws_diagnostics.py", "ws_positioning_diag"): (PLACES, "the placing's own inputs, shown as its decision chain"),
    ("ws_common.py", "<module>"): (STATE, "a field Enhanced security empties"),
    ("capture_store.py", "CaptureStore._warm_state"): (STATE, "the smoothing state a capture replay starts from"),
    ("capture_replay.py", "seed_warm_state"): (STATE, "...and puts back"),
}
JS_READERS: dict[str, tuple[str, str]] = {
    "www/padspan-ha/panel.js": (PLACES, "the evidence rings: each receiver's distance the placing used"),
    "www/padspan-ha/views/calibration.js": (MUST_NOT, "an anchored beacon's row: readings heard this poll only"),
}


def _readers() -> dict[tuple[str, str], set[str]]:
    out: dict[tuple[str, str], set[str]] = {}

    def visit(node: ast.AST, scope: list[str], rel: str) -> None:
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(ch, [*scope, ch.name], rel)
                continue
            for n in ast.walk(ch):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                v = (n.attr if isinstance(n, ast.Attribute) else n.id if isinstance(n, ast.Name)
                     else n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None)
                if v in NAMES:
                    out.setdefault((rel, ".".join(scope) or "<module>"), set()).add(v)
    for p in sorted(PKG.rglob("*.py")):
        visit(ast.parse(p.read_text(encoding="utf-8")), [], p.relative_to(PKG).as_posix())
    return out


def test_every_reader_of_per_receiver_readings_is_classified() -> None:
    found = _readers()
    assert sorted(set(found) - set(READERS)) == [], "a new reader of per-receiver readings: classify it here"
    assert sorted(set(READERS) - set(found)) == [], "a classified reader is gone: take it out"


def test_every_panel_reader_of_per_receiver_readings_is_classified() -> None:
    found = {p.relative_to(PKG).as_posix() for p in PKG.rglob("*.js")
             if re.search(r"\b(_source_rssi|source_distances_m)\b", p.read_text(encoding="utf-8"))}
    assert found == set(JS_READERS)
    cal = (PKG / "www/padspan-ha/views/calibration.js").read_text(encoding="utf-8")
    assert "_source_rssi_age_s" in cal


def _calls(fn: ast.AST, names: set[str]) -> list[ast.Call]:
    return [n for n in ast.walk(fn) if isinstance(n, ast.Call)
            and (getattr(n.func, "attr", None) in names or getattr(n.func, "id", None) in names)]


def _src(n: ast.AST) -> str:
    return ast.unparse(n)


def test_the_learners_inside_the_smoothing_take_only_what_was_heard_this_poll() -> None:
    """Adaptive learning (its fingerprints, its moves, its novelty record, its tie-break) and the calibration points'
    match (k-NN, the random forest) are handed _live_ema: the readings whose receiver heard the device this poll."""
    tree = ast.parse((PKG / "presence_coordinator.py").read_text(encoding="utf-8"))
    smooth = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_smooth_room")
    learners = _calls(smooth, {"observe", "knn_locate", "rf_locate", "score_rooms", "_adaptive_obs_quality_ok"})
    assert len(learners) >= 5
    for call in learners:
        assert any("_live_ema" in _src(a) for a in call.args), _src(call)
    live = next(n for n in ast.walk(smooth) if isinstance(n, ast.Assign)
                and any(_src(t) == "_live_ema" for t in n.targets))
    assert _src(live.value) == "{s: v for s, v in ema.items() if _miss.get(s, 0) == 0}"
    vec = [n for n in ast.walk(smooth) if isinstance(n, ast.Assign) and "_adaptive_last_vec" in _src(n.targets[0])]
    assert vec and all("_live_ema" in _src(n.value) for n in vec)
    # The receivers' reliability judges a reading heard this poll, with the switch on.
    claim = next(n for n in ast.walk(smooth) if isinstance(n, ast.For) and "_claim" in _src(n))
    assert "_live_ema if self._held_on else ema" in _src(claim.iter)


def test_no_calibration_point_is_made_from_a_smoothed_reading() -> None:
    """Every writer of points (the owner's, the robovac's, a capture session's, the program's stands) takes raw adverts:
    none reads the smoothed or held readings."""
    writers = ("calibration_store.py", "robot_beacon.py", "vacuum_use.py", "vacuum_import.py", "vacuum_findings.py",
               "ws_calibration.py", "ws_vacuum.py", "lidar_walk.py", "radio_model.py", "capture_store.py")
    for f in writers:
        text = (PKG / f).read_text(encoding="utf-8")
        for m in re.finditer(r"scanner_readings", text):
            near = text[max(0, m.start() - 600):m.start() + 600]
            assert not re.search(r"_ema_rssi|_source_rssi|_live_ema|_held_for_map", near), (f, m.start())
    tree = ast.parse((PKG / "presence_coordinator.py").read_text(encoding="utf-8"))
    inject = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "_inject_beacon_calibration")
    assert not NAMES & {getattr(n, "attr", None) for n in ast.walk(inject)}
