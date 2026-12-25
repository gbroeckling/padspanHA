# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A reading taken right at its receiver (receiver_contact.contact) reaches no model and no score, whoever reads the points.

88b92a88e said "contact readings left out of every model", and it held only for the models that each called the rule.
The week's review (2026-12-22) found two that did not: a Radio verifier check counted as a held-out test spot with its
contact reading still in its query (the spatial solve placed it 0.03 m off, k-NN 1.17 m, so checking receivers could
tip "Pick the better method"), and the random forest trained on every check's -35 dB. Here: what a check's contact
reading says changes nothing anywhere, and every function that reads a point's readings is found by walking the code,
so a new reader either asks the rule or says why it reads them raw."""

from __future__ import annotations

import ast
from pathlib import Path

from custom_components.padspan_ha import heldout as HO
from custom_components.padspan_ha import presence_rules as PR
from custom_components.padspan_ha import receiver_contact as RC
from custom_components.padspan_ha import room_walk as RW
from custom_components.padspan_ha import vacuum_findings as vf
from tests.test_receiver_contact import AT, POS, SPOTS, _check, _every_consumer, _pt, _site, _store

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"


def _checked(db: float) -> dict:
    """The verifier's check of R, R heard at db (its contact reading), its other receivers as heard."""
    c = _check()
    c["scanner_readings"] = [{**r, "mean_rssi": db, "rssi_samples": [db] * 3} if r["source"] == "R" else r
                             for r in c["scanner_readings"]]
    return c


def test_a_check_is_a_held_out_test_spot_by_its_distance_readings():
    """The review's case: the check placed on its receiver by its contact reading, scored as if found by distance."""
    loud, faint = HO.evaluate(SPOTS + [_checked(-35.0)], site=_site()), HO.evaluate(SPOTS + [_checked(-80.0)], site=_site())
    assert loud == faint, "what the contact reading says moves no score"
    # The check is still tested, by what it heard from the other receivers.
    alone = HO.evaluate(SPOTS, site=_site())
    assert loud["knn"]["spots"] == alone["knn"]["spots"] + 1


async def test_what_a_contact_reading_says_changes_no_model_and_no_score():
    """Every consumer the rule's first test held (test_receiver_contact._every_consumer: the map, the fits, k-NN both
    ways, the leave-one-out score, the held-out terms and score, the radio model, the receiver check), and the readers
    that read points raw until 2026-12-24."""
    a, b = SPOTS + [_checked(-35.0)], SPOTS + [_checked(-80.0)]
    got_a, got_b = _every_consumer(a), _every_consumer(b)
    assert list(got_a.pop("mask").values()) == list(got_b.pop("mask").values()) == [frozenset({"R"})]
    assert got_a == got_b, "the leave-one-out score placed the check by its contact reading until 2026-12-24"
    # The random forest and its out-of-bag score, which picks the algorithm (calibration_store._async_train_rf).
    forests = []
    for pts in (a, b):
        s = _store(pts)

        async def run(fn, *args):
            return fn(*args)
        s.hass.async_add_executor_job = run
        s._rf_changes, s._rf_trained_at = 0, -1
        s.excluded_sources = lambda: frozenset()
        await s._async_train_rf()
        forests.append((s._rf.predict({"R": -55.0, "B": -66.0, "C": -70.0}), s._rf_oob_accuracy()))
    assert forests[0] == forests[1]
    # The coverage floor, the room walk's rooms, the Cleanup card's match: each reads what the rule hands it.
    assert PR.indoor_coverage_floor(RC.distance_points(a, AT), min_points=2) == \
        PR.indoor_coverage_floor(RC.distance_points(b, AT), min_points=2)
    assert RW.room_signatures([{**p, "room": "Hall"} if p["id"] == "chk" else p for p in RC.distance_points(a, AT)]) == \
        RW.room_signatures([{**p, "room": "Hall"} if p["id"] == "chk" else p for p in RC.distance_points(b, AT)])
    spots = [_pt(1.3, 2.3, f"s{i}", readings={"R": -50.0 - i, "B": -62.0, "C": -63.0, "D": -70.0}) for i in range(5)]
    far = [{**p, "id": f"r{i}", "label": "[robot] r", "x_m": 5.5, "y_m": 3.5} for i, p in enumerate(spots)]
    assert vf.cleanup_points(a, far, ats=AT) == vf.cleanup_points(b, far, ats=AT)


def test_a_house_without_checks_reads_the_very_same_points():
    pts = SPOTS + [_pt(1.4, 2.35, "n20", readings={"R": -38.0, "B": -60.0, "C": -61.0})]      # pinned at R, no height
    assert all(x is p for x, p in zip(RC.distance_points(pts, AT), pts, strict=True))
    got = RC.distance_point(_check(), AT)
    assert [r["source"] for r in got["scanner_readings"]] == ["B", "C"] and len(_check()["scanner_readings"]) == 3
    assert POS["R"]["z_m"] == 1.0


# ── the readers, found by walking the code ───────────────────────────────────

RULE = {"contact", "_contact_mask", "_contact_kept", "distance_point", "distance_points"}

# Every function that reads a point's readings and does not itself ask the rule, and why that is right. A new one is a
# failure here until it asks the rule, or is put here with its reason.
RAW = {
    "calibration_store.py:_clean_point": "a point being saved: cleans what is stored, keeps a check's own result",
    "calibration_store.py:async_set_aside": "storage: a receiver's readings set aside",
    "calibration_store.py:async_put_back": "storage: set-aside readings put back",
    "calibration_store.py:async_prune_one_scanner_auto_points": "storage: a pinned beacon's prune",
    "calibration_store.py:async_remove_scanner": "storage: a receiver's readings removed",
    "calibration_store.py:path_loss_lines": "which receivers are heard; each line is fit_path_loss's, which asks",
    "calibration_store.py:_readings_to_map": "a point's fingerprint: every caller masks it (knn_locate, _loo_inputs, "
                                              "heldout, floor_choice)",
    "calibration_store.py:_rf_oob_accuracy": "the forest's own training points: distance_points (_async_train_rf)",
    "calibration_store.py:compute_model": "the receivers' sample counts for the screen",
    "calibration_store.py:compute_beacon_profiles": "a beacon's reach and spread for the screen",
    "cleanup.py:_placed_right": "the queries are the robovac's readings; knn_locate masks the points",
    "fabric_refresh.py:points_hash": "a hash of what changed",
    "heldout.py:__init__": "keeps knn_locate's own fingerprint reader (_HeldIn), masked there",
    "lidar_walk.py:pair": "makes a walk's points to store",
    "lidar_walk.py:_answer": "counts receivers for the screen",
    "presence_coordinator.py:_smooth_room": "a debug line of the receivers heard",
    "presence_coordinator.py:_inject_beacon_calibration": "writes a pinned beacon's point",
    "presence_coordinator.py:inject_immediate_calibration": "writes a point",
    "presence_rules.py:indoor_coverage_floor": "handed distance_points by its caller (presence_coordinator)",
    "radio_check.py:check": "the receivers' names only",
    "radio_model.py:merged": "joins a pinned beacon's copies; visits and row, which read them, ask",
    "random_forest.py:train": "handed distance_points (calibration_store._async_train_rf)",
    "room_walk.py:room_signatures": "handed distance_points by summarize's caller (ws_calibration)",
    "snapshot_builder.py:ws_live_snapshot": "counts for the screen",
    "vacuum_findings.py:find_mistakes": "the robovac's own points (a verifier check is none)",
    "vacuum_findings.py:beacon_points": "the Beacon program's records, no calibration point",
    "vacuum_findings.py:_relative": "the robovac's own points (find_mistakes)",
    "vacuum_findings.py:operation": "the robovac's own points (find_mistakes)",
    "vacuum_findings.py:packets": "the robovac's own points (find_mistakes)",
    "vacuum_findings.py:_fingerprint": "a fingerprint: _pulls masks a point's contact on both sides (_match)",
    "vacuum_import.py:async_walk": "makes a run's points to store",
    "vacuum_use.py:stop_point": "makes a robovac stop's point to store",
    "vacuum_use.py:stops_as_points": "the robovac's room runs' stops, no calibration point",
    "ws_calibration.py:ws_calibration_health_check": "the health badge's staleness and receiver counts",
    "ws_calibration.py:ws_calibration_save_point": "storage",
    "ws_calibration.py:ws_calibration_room_walk_save": "storage",
    "ws_calibration.py:_holds": "whether any point holds a receiver at all",
    "ws_calibration.py:ws_calibration_swap_radio": "storage",
    "ws_calibration.py:ws_calibration_relearn_radio": "storage",
    "ws_vacuum.py:ws_vacuum_cal_pending_accept": "storage",
}


def _readers() -> dict[str, bool]:
    """{module:function: whether it asks the rule} for each function that reads a point's readings itself (a nested
    function is its own)."""
    out = {}
    for path in sorted(CC.glob("*.py")):
        for fn in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            reads = asks = False
            todo = list(ast.iter_child_nodes(fn))
            while todo:
                n = todo.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if isinstance(n, ast.Constant) and n.value == "scanner_readings" or \
                        isinstance(n, ast.Attribute) and n.attr == "_readings_to_map":
                    reads = True
                if isinstance(n, ast.Name) and n.id in RULE or isinstance(n, ast.Attribute) and n.attr in RULE:
                    asks = True
                todo.extend(ast.iter_child_nodes(n))
            if reads:                            # two of one name in a module: raw if either is
                key = f"{path.name}:{fn.name}"
                out[key] = asks and out.get(key, True)
    return out


def test_every_reader_of_a_points_readings_asks_the_rule_or_says_why_not():
    raw = {k for k, asks in _readers().items() if not asks}
    assert raw - set(RAW) == set(), "reads points past the contact rule: ask it (distance_point(s)), or say why here"
    assert set(RAW) - raw == set(), "no longer reads them raw: take it off the list"
    # The models and scores the review named ask it themselves.
    asks = {k for k, a in _readers().items() if a}
    assert {"calibration_store.py:fit_path_loss", "calibration_store.py:knn_locate", "calibration_store.py:_loo_inputs",
            "heldout.py:evaluate", "heldout.py:fit_terms", "radio_model.py:visits", "signal_evidence.py:from_points",
            "radio_check.py:_fp"} <= asks
