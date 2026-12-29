# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
BLE Fingerprint Calibration Store

Persists calibration points (phone-at-known-location + per-scanner RSSI readings)
and computes:
  - Coverage grids (Gaussian falloff, 10x10 per map)
  - Path-loss models per scanner (RSSI = RSSI_1m - 10*n*log10(d), OLS fit)
  - k-NN fingerprint matching for runtime location estimation
  - Leave-one-out cross-validation accuracy estimate

Data layout in .storage/padspan_ha.calibration:
  {
    "points": [ CalibrationPoint, ... ],
    "model":  { ... computed stats ... }
    "undo":   [ the last changes made by a press, each with the points as they were (async_change_points) ]
  }
"""

import asyncio
import copy
import hashlib
import logging
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import CALIBRATION_STORE_KEY, DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .safe_store import async_load_once, async_load_readable, wrap_store
from .random_forest import MISSING_RSSI, RandomForestLocator
from .quiet_errors import note as _quiet_error
from .receiver_contact import CONTACT_M, contact, distance_point, distance_points, receiver_at  # noqa: F401

_LOGGER = logging.getLogger(__name__)

GRID_N = 10           # 10×10 coverage grid per floor map
SIGMA_CELLS = 1.8     # Gaussian sigma in grid-cell units (~20% of map width)
KNN_K = 3             # k for k-NN fingerprint matching
MIN_SCANNER_SAMPLES = 3   # scanner readings below this are dropped from a stored point
HIGH_STD_DBM = 8.0        # per-scanner std above this is flagged (not rejected)
BEACON_TUNE_SOURCE = "beacon_tune"  # source on points Beacon Tune saved (hard relocation replaces only these)
# Absolute squared-dB discrepancy assigned per scanner that hears the query
# but is absent from a candidate fingerprint. Must stay absolute (not
# mean-centered): a scanner hearing the query but not the point is still
# evidence against the point, and a multiplicative penalty would vanish
# whenever the centered distance is 0 (e.g. every 1-shared-scanner point).
MISSING_SCANNER_PENALTY_DB = 12.0
_LOO_CACHE_MAX = 8        # leave-one-out answers kept (the house's, each plan's)

# Who made a point, from its label (the owner, 2026-11-24: robot points are
# automatic, not hand-placed). A pinned beacon's automatic points read
# "[auto] …" (presence_coordinator); a robot vacuum run's "[robot] <run> …"
# (vacuum_run.py). Both are PadSpan's, not the owner's own. Only the beacon's
# are housekeeping's to cap, prune or replace: a run's points leave through
# that run's Undo and nothing else.
AUTO_LABEL = "[auto]"
ROBOT_LABEL = "[robot]"
ROBOT_SHARE_MIN = 1e-3      # the least a robot visit in a spot group weighs (vacuum_use.SHARE_MIN)


def is_owner_point(label: Any) -> bool:
    """A point the owner collected: neither a pinned beacon's [auto] nor a robot run's [robot]."""
    s = str(label or "")
    return not (s.startswith(AUTO_LABEL) or s.startswith(ROBOT_LABEL))


def is_robot_point(label: Any) -> bool:
    """A robot vacuum run's point: an exact spot, the robot's own (vacuum_findings.py reads only these)."""
    return str(label or "").startswith(ROBOT_LABEL)


def is_beacon_auto_point(label: Any) -> bool:
    """A pinned beacon's own automatic point: the only kind its caps and prunes may remove."""
    return str(label or "").startswith(AUTO_LABEL)


# A LiDAR walk's points (the iPhone app's Walk for true positions, lidar_walk.py; the owner, 2026-12-23): the owner's
# own, carried by the owner, each where the phone's AR session put it and on its scan's floor. Marked by their source,
# so the Cleanup card lists and removes them as a walk; every test reads them as any other point the owner took.
LIDAR_WALK_SOURCE = "lidar_walk"
LIDAR_LABEL = "[lidar]"


def is_lidar_walk_point(p: Any) -> bool:
    return isinstance(p, dict) and p.get("source") == LIDAR_WALK_SOURCE


# A reading taken right at its own receiver (2026-12-21, the Radio verifier) is near-field contact, not distance: the
# one rule is receiver_contact.contact (a check's own receiver, or both heights known and within CONTACT_M in 3D; a point
# with no height of its own never is). Every model and score reads points through it: distance_point(s) (the point
# without them) for the random forest and its out-of-bag score, the held-out test spots' own readings (heldout), the
# coverage floor and the room walk's summary; contact() reading by reading in the signal map (signal_evidence.from_points,
# and signal_map for the robovac's squares), the receivers' distance fits (fit_path_loss, heldout.SpatialSite.fit_terms),
# the radio model (radio_model.visits and row) and the receiver placement check (radio_check); and the fingerprint match
# on both sides (_contact_mask: knn_locate, Calibration Results' leave-one-out and held-out scores, the floor choice).
# tests/test_contact_every_reader.py walks the code for every reader of a point's readings, so a new one either asks
# the rule or says why it reads them raw (storage, the screens, the verifier's own verdict). CONTACT_M, contact,
# receiver_at and distance_point(s) are imported above, from there.


def _contact_mask(points: list[dict[str, Any]], ats: dict[str, tuple]) -> dict[int, frozenset[str]]:
    """{id(point): the sources its readings of were taken right at (contact())}, only the points that have any."""
    out: dict[int, frozenset[str]] = {}
    for p in points or ():
        if not isinstance(p, dict):
            continue
        h = frozenset(str(r["source"]) for r in p.get("scanner_readings") or () if isinstance(r, dict) and r.get("source")
                      and contact(p, r["source"], ats.get(str(r["source"]))))
        if h:
            out[id(p)] = h
    return out


def _loo_cache_key(pts: list[dict[str, Any]], fps: list[dict[str, float]],
                   held: list[frozenset[str]] | None = None) -> bytes:
    """Everything the k-NN leave-one-out reads of its points, in their order:
    where each is, its room and weight, its fingerprint as compared (the
    masked scanners already out) and its contact readings (held), written out
    exactly (repr) and digested, so a kept answer costs 16 bytes of key, not a
    copy of every point."""
    held = held or [frozenset()] * len(pts)
    text = repr([(p.get("x_m"), p.get("y_m"), p.get("room"), p.get("weight"), list(fp.items()), sorted(h))
                 for p, fp, h in zip(pts, fps, held)])
    return hashlib.blake2b(text.encode("utf-8", "backslashreplace"), digest_size=16).digest()


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _collected_at(value: Any) -> str:
    """Keep the date a point was collected when it comes back from an
    exported file: Import's duplicate check compares it, and staleness reads
    it. Anything unparseable or in the future is "now"."""
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return _now_iso()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if dt <= datetime.now(timezone.utc):
            return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    return _now_iso()


def _gaussian(dist: float, sigma: float) -> float:
    return math.exp(-(dist ** 2) / (2 * sigma ** 2))


def _mean(vals: list[float]) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def _median(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    mid = len(s) // 2
    if len(s) % 2:
        return s[mid]
    return (s[mid - 1] + s[mid]) / 2.0


def _std(vals: list[float]) -> float:
    if len(vals) < 2:
        return 0.0
    m = _mean(vals)
    # Sample std (N-1) — population std (N) understates variance by 15-20%
    # for small calibration sets (5-15 readings), overstating k-NN confidence.
    return math.sqrt(sum((v - m) ** 2 for v in vals) / (len(vals) - 1))


def _summarize_room_confusion(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Aggregate (true_room, predicted_room) LOO pairs into a per-room
    accuracy scoreboard and a confusion-pair list (gap #12, best-in-class
    roadmap: "per-room accuracy scoreboard + confusion pairs").

    Shared by the k-NN LOO loop and the RF out-of-bag loop — both already
    walk every held-out point and know its true room and (from the same
    weighted/leaf vote used for position) its predicted room; this just
    turns that stream of pairs into a scoreboard instead of discarding it
    once the position error is recorded.
    """
    rooms: dict[str, dict[str, int]] = {}
    confusion: dict[tuple[str, str], int] = {}
    for true_room, pred_room in pairs:
        r = rooms.setdefault(true_room, {"point_count": 0, "correct": 0})
        r["point_count"] += 1
        if pred_room == true_room:
            r["correct"] += 1
        else:
            key = (true_room, pred_room)
            confusion[key] = confusion.get(key, 0) + 1

    rooms_out = {
        name: {
            "point_count": r["point_count"],
            "correct": r["correct"],
            "accuracy": round(r["correct"] / r["point_count"], 3) if r["point_count"] else 0.0,
        }
        for name, r in rooms.items()
    }
    pairs_out = sorted(
        (
            {"true_room": t, "pred_room": p, "count": c}
            for (t, p), c in confusion.items()
        ),
        key=lambda d: (-d["count"], d["true_room"], d["pred_room"]),
    )
    total = sum(r["point_count"] for r in rooms.values())
    total_correct = sum(r["correct"] for r in rooms.values())
    return {
        "rooms": rooms_out,
        "confusion_pairs": pairs_out,
        "overall_accuracy": round(total_correct / total, 3) if total else 0.0,
    }


def plan_quality(model: dict[str, Any] | None, maps_data: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Each plan's calibration points checked against each other (compute_model's coverage_by_map: its leave-one-out,
    in metres; no plan's picture), one row a plan: {map_id, map_name, point_count, mean_error_m, max_error_m}, the
    errors None until there is an answer. Health → Map Calibration Quality and Calibration → Model show these rows.
    The model is read as saved, whatever its age: one made before v0.32.0 has its errors in fractions of the plan's
    picture, no metres, so its rows have no figure yet (the next Compute gives them); a part of another shape is left
    out, never a failure of the page that asked."""
    names = {m.get("id", ""): m.get("name", m.get("id", "")) for m in maps_data or []}
    coverage = model.get("coverage_by_map") if isinstance(model, dict) else None
    rows: list[dict[str, Any]] = []
    for mid, cov in (coverage.items() if isinstance(coverage, dict) else ()):
        if not isinstance(cov, dict):
            continue
        loo = cov.get("loo_accuracy")
        loo = loo if isinstance(loo, dict) else {}
        rows.append({
            "map_id": mid,
            "map_name": names.get(mid, mid),
            "point_count": cov.get("point_count", 0),
            "mean_error_m": _metres(loo.get("mean_error_m")),
            "max_error_m": _metres(loo.get("max_error_m")),
        })
    return rows


def _metres(v: Any) -> float | None:
    """A saved error in metres, or None when what is saved is not a number."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class NoScaleError(ValueError):
    """A calibration point on a floor with no metre scale: it has no position."""


class PointsChangeRefused(Exception):
    """A change of points refused, nothing changed (CalibrationStore.async_change_points). code: "invalid",
    "not_allowed", "backup_failed", "not_found" or "undone"; the websocket handler says it in words."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# Calibration's own backups (async_backup_first) live in this slot of the backup list, never in the pool every
# operation shares, so a run of presses here never pushes out a floor move's or a room scan's backup, nor they ours.
# Kept: every backup an Undo not yet used names, so each Undo offered still has the backup from before its change;
# besides those, the newest as many as the shared pool keeps for any operation (ws_common._MAX_AUTO_BACKUPS): a press
# with no Undo of its own keeps as many ways back as it had in the pool.
BACKUP_SLOT = "calibration"
# Changes kept for Undo (async_change_points). Each one kept holds its backup, a whole copy of calibration (a few MB in
# a big house), so no more are kept than the slot keeps of the others: ws_common._MAX_AUTO_BACKUPS, held equal by
# tests/test_calibration_changes.py. The panel offers the newest change's Undo only.
UNDO_KEPT = 3

# ── Every place outside this file that changes stored calibration points, and how each is kept safe ─────────────────
# Keyed "file.py:function:what" (what: the store's writer it calls, "direct" for a function that writes the store's
# data or saves it itself, or "module.function" for a caller of a CALLER line). tests/test_calibration_changes.py walks
# the code: a new place in neither direction fails.
ONE_WAY = "one way"                 # async_change_points / async_undo_change: backup, change and Undo in the store
BACKUP = "backup first"             # takes a backup before it changes points, by the route its line names
CALLER = "by its caller"            # takes none itself: every caller of it is walked and has a line of its own
SINGLE = "single delete"            # the owner's delete of one point on the Calibration page, as it always was
WHOLE = "no backup: all of it"      # the owner replaces all of calibration (a restore) or erases it (factory reset)
NONE = "none needed"                # changes no point a person took, or puts back exactly what a press changed
CHANGERS: dict[str, tuple[str, str]] = {
    # The Radio verifier: the one way.
    "ws_calibration.py:ws_calibration_move_points:async_change_points": (ONE_WAY, "the verifier moves its checks"),
    "ws_calibration.py:ws_calibration_remove_checks:async_change_points": (ONE_WAY, "the verifier removes its checks"),
    "ws_calibration.py:ws_calibration_change_undo:async_undo_change": (ONE_WAY, "that change's Undo"),
    # What stands in a room or on a plan, moved with it (plan_carry.write_moves: carry-along, a room adjusted in
    # Mapping, a room scan's correction, a floor moved): the one way, before anything else is written.
    "plan_carry.py:write_moves:async_change_points": (ONE_WAY, "points moved with their room or plan, by the press "
                                                      "that moved it"),
    # Calibration's own backup (async_backup_first, BACKUP_SLOT), taken at the press.
    "ws_calibration.py:ws_calibration_swap_radio:direct": (BACKUP, "async_backup_first: a receiver's readings given to another"),
    "ws_calibration.py:ws_calibration_relearn_radio:direct": (BACKUP, "async_backup_first: a receiver's readings shifted"),
    "ws_radios.py:ws_radio_reset:async_remove_scanner": (BACKUP, "async_backup_first: a receiver reset (calibration's "
                                                         "readings; the adaptive store's method of the same name beside it)"),
    "ws_calibration.py:ws_calibration_clear:async_clear_all": (BACKUP, "async_backup_first: Clear all"),
    "ws_calibration.py:ws_calibration_clear_map:async_clear_map": (BACKUP, "async_backup_first: a map's Clear"),
    "ws_calibration.py:ws_calibration_unpinned_auto_remove:async_remove_auto": (BACKUP, "async_backup_first: unpinned "
                                                                                "beacons' automatic points"),
    "ws_fabric.py:ws_fabric_beacon_remove:async_remove_auto": (BACKUP, "async_backup_first: an unpinned beacon's "
                                                               "automatic points"),
    "ws_calibration.py:ws_calibration_room_walk_save:async_add_room_walk": (BACKUP, "async_backup_first, in the store's "
                                                                            "async_add_room_walk, before a walk is replaced"),
    "ws_calibration.py:ws_calibration_room_walk_remove:async_remove_room_walk": (BACKUP, "async_backup_first, in the "
                                                                                 "store's async_remove_room_walk"),
    "lidar_walk.py:ws_walk_stop:async_add_lidar_walk": (BACKUP, "async_backup_first, in the store's async_add_lidar_walk, "
                                                        "before a LiDAR walk's points are added"),
    # Deleting a map with calibration points on it, and a robovac's Undo (the owner's decision, 2026-12-24).
    "ws_maps.py:ws_maps_delete:async_clear_map": (BACKUP, "async_backup_first (_refused_for) when the map has "
                                                  "calibration points, refused without one: the map stays"),
    "ws_maps.py:ws_maps_delete_migrate:direct": (BACKUP, "async_backup_first (_refused_for) before the map's points "
                                                 "are taken to the plan that stays, refused without one"),
    "robot_beacon.py:BeaconEngine._undo_points:vacuum_use.async_take_out": (BACKUP, "async_backup_first, given to "
                                                                            "async_take_out: a robovac clean's Undo, "
                                                                            "refused without one"),
    "vacuum_run.py:RunEngine.async_undo:vacuum_use.async_take_out": (BACKUP, "async_backup_first, given to "
                                                                     "async_take_out: a robovac run's Undo, refused "
                                                                     "without one"),
    # Other routes, each a backup of its own before the change.
    "cleanup.py:async_act:async_set_weights": (BACKUP, "Cleanup's slot (cleanup._backup), its Undo in Cleanup's list"),
    "cleanup.py:async_act:async_move_points": (BACKUP, "Cleanup's slot (cleanup._backup), its Undo in Cleanup's list"),
    "cleanup.py:async_act:async_delete_points": (BACKUP, "Cleanup's slot (cleanup._backup), its Undo in Cleanup's list"),
    "cleanup.py:async_radio_act:async_set_aside": (BACKUP, "Cleanup's slot (cleanup._backup), its Undo in Cleanup's list"),
    "floor_stack.py:move_floor:direct": (BACKUP, "the floor move's backup (_auto_backup, the shared pool)"),
    "floor_stack.py:move_floor:async_remap_from_metres": (BACKUP, "the floor move's backup (_auto_backup)"),
    "scan_correct.py:_apply_place:direct": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:_apply_place:async_remap_from_metres": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:_apply_floor:direct": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:_apply_floor:async_remap_from_metres": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:apply:direct": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:apply:async_remap_from_metres": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:_save:direct": (CALLER, "the stores a room scan's correction or its Undo changed, after their "
                                     "_auto_backup"),
    "scan_correct.py:undo:direct": (BACKUP, "a room scan correction's Undo: _auto_backup before it"),
    "area_rename.py:async_rename_room:direct": (BACKUP, "the rename's slot (_auto_backup, area_rename): a room's name "
                                                "in the points"),
    "vacuum_use.py:async_add_stop:async_add_point": (CALLER, "a robovac clean's own slot (robot_beacon, vacuum_run: "
                                                     "_auto_backup slot robot_*)"),
    "vacuum_use.py:async_apply:async_delete_points": (CALLER, "ws_vacuum's _auto_backup, slot robot_run"),
    "vacuum_use.py:async_apply:vacuum_use.async_add_stop": (CALLER, "ws_vacuum's _auto_backup, slot robot_run"),
    "scan_correct.py:_put_back:scan_correct._save": (CALLER, "a room scan correction's put-back, or a floor move's, "
                                                    "after their _auto_backup"),
    "floor_stack.py:_put_back:scan_correct._put_back": (CALLER, "a floor move's put-back, or its Undo's, after their "
                                                        "_auto_backup"),
    "vacuum_use.py:async_take_out:async_delete_points": (CALLER, "takes a clean's own points out after the backup its "
                                                         "caller gives (backup=), made there only when it has a point "
                                                         "to take out: the robovac's Undo, and a clean's points found "
                                                         "bad (robot_beacon _take_back)"),
    # The callers of the lines above that take the backup.
    "scan_correct.py:_apply_floor:scan_correct._put_back": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:_apply_place:scan_correct._put_back": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:apply:scan_correct._put_back": (BACKUP, "a room scan's correction: _auto_backup before it"),
    "scan_correct.py:undo:scan_correct._put_back": (BACKUP, "a room scan correction's Undo: _auto_backup before it"),
    "floor_stack.py:move_floor:floor_stack._put_back": (BACKUP, "the floor move's backup (_auto_backup)"),
    "floor_stack.py:undo:floor_stack._put_back": (BACKUP, "the floor move Undo's backup (_auto_backup)"),
    "robot_beacon.py:BeaconEngine._points_in:vacuum_use.async_add_stop": (BACKUP, "_auto_backup slot robot_beacon "
                                                                           "before a clean's first point"),
    "vacuum_run.py:RunEngine._commit:vacuum_use.async_add_stop": (BACKUP, "the run's _auto_backup at its start (slot "
                                                                  "robot_run), or before its held spots "
                                                                  "(robot_run_held)"),
    "ws_vacuum.py:ws_vacuum_robot_use_apply:vacuum_use.async_apply": (BACKUP, "_auto_backup slot robot_run, refused "
                                                                      "without one"),
    # PadSpan's own act, not a press: the backup from before the clean's first point holds none of the points going out.
    "robot_beacon.py:BeaconEngine._take_back:vacuum_use.async_take_out": (BACKUP, "_auto_backup slot robot_beacon_take_"
                                                                          "back (_take_back_backup), given to "
                                                                          "async_take_out, before a clean's points "
                                                                          "found not good come out; none could be made: "
                                                                          "they come out all the same, counted "
                                                                          "(take_back_not_backed_up), so known-wrong "
                                                                          "readings never steer positions"),
    # The owner's single delete.
    "ws_calibration.py:ws_calibration_delete_point:async_delete_point": (SINGLE, "one point, on the Calibration page"),
    # No backup: the owner replaces or erases all of calibration.
    "ws_backup.py:ws_store_backup_restore:direct": (WHOLE, "a backup restored puts back the points it holds over the "
                                                    "points there are now, with no backup of those"),
    "ws_factory_reset.py:ws_factory_reset:direct": (WHOLE, "a factory reset (typed FACTORY RESET) erases every point, "
                                                    "and every backup with them"),
    # No backup needed.
    "vacuum_use.py:async_plan_change:vacuum_use.async_apply": (NONE, "a dry run on copies (_Sim): no stored point "
                                                               "changes"),
    "cleanup.py:async_undo:async_restore_points": (NONE, "Cleanup's Undo puts back exactly what its press changed"),
    "cleanup.py:async_undo:async_set_weights": (NONE, "Cleanup's Undo puts back exactly what its press changed"),
    "cleanup.py:async_undo:async_move_points": (NONE, "Cleanup's Undo puts back exactly what its press changed"),
    "cleanup.py:async_undo:async_put_back": (NONE, "Cleanup's Undo puts back exactly what its press changed"),
    "ws_calibration.py:ws_calibration_save_point:async_add_point": (NONE, "adds the point the owner took"),
    "ws_vacuum.py:ws_vacuum_cal_pending_accept:async_add_point": (NONE, "adds a point the owner accepted"),
    "presence_coordinator.py:PresenceCoordinator._inject_beacon_calibration:async_add_point": (
        NONE, "adds a pinned beacon's automatic point; the cap drops only that beacon's oldest automatic ones"),
    "presence_coordinator.py:PresenceCoordinator.inject_immediate_calibration:async_add_point": (
        NONE, "adds a pinned beacon's automatic point; the cap drops only that beacon's oldest automatic ones"),
    "vacuum_use.py:_reweigh:async_set_weights": (NONE, "the robovac's own points at one spot share their weight "
                                                 "again after a visit there was added or taken out"),
    "migrations.py:async_run_photo_divorce:async_backfill_metres": (NONE, "the upgrade fills metres a point lacks from "
                                                                    "where it was drawn"),
    "migrations.py:async_run_photo_divorce:async_backfill_floors": (NONE, "the upgrade fills the floor a point lacks "
                                                                    "from its plan"),
    "migrations.py:async_run_photo_divorce:async_prune_one_scanner_auto_points": (
        NONE, "the upgrade removes automatic points of one reading PadSpan made itself, never one a person took"),
    "migrations.py:async_run_photo_divorce:direct": (NONE, "saves the fabric; calibration only through the lines above"),
    "model_store.py:ModelStore.async_reanchor_map:async_remap_from_metres": (NONE, "drawing only: where a point is "
                                                                             "drawn on the picture, from its metres"),
    "scan_history.py:_put_placements:async_remap_from_metres": (NONE, "drawing only: where a point is drawn on a room "
                                                                "scan's plan placed again, from its metres"),
    "scan_history.py:_put_placements:direct": (NONE, "saves the calibration store; points only drawn again (the line "
                                               "above)"),
    "model_store.py:ModelStore.async_reanchor_map:direct": (NONE, "a re-anchor that failed puts the points back as they "
                                                            "were"),
    "plan_ai_write.py:_rederive:async_remap_from_metres": (NONE, "drawing only: where a point is drawn, from its metres"),
    "plan_ai_write.py:_rederive:direct": (NONE, "saves the maps store; calibration only through the line above"),
    "plan_ai_write.py:_write_place:direct": (NONE, "saves the maps store; calibration only drawn again (model_store)"),
    "ws_fabric.py:async_write_measured_transform:async_remap_from_metres": (NONE, "drawing only: where a point is "
                                                                            "drawn, from its metres"),
    "ws_fabric.py:ws_fabric_map_reanchor:direct": (NONE, "saves the maps store; calibration only drawn again "
                                                   "(model_store)"),
    "ws_maps.py:ws_maps_update:async_remap_from_metres": (NONE, "drawing only: where a point is drawn, from its metres"),
    "ws_maps.py:ws_maps_replace_image:async_remap_from_metres": (NONE, "drawing only: where a point is drawn, from its "
                                                                 "metres"),
    "ws_maps.py:ws_maps_replace_image:direct": (NONE, "saves the maps store; calibration only drawn again"),
    "ws_maps.py:ws_maps_scan_create:direct": (NONE, "saves the maps store; calibration only read"),
    "ws_fabric.py:ws_fabric_scanner_remove:async_remove_scanner": (NONE, "the model store's method of that name: a "
                                                                   "receiver's place, no calibration point"),
    "fabric_refresh.py:async_make:direct": (NONE, "the radio model made from the points, not the points"),
    "ws_calibration.py:ws_calibration_compute_model:direct": (NONE, "the model made from the points, not the points"),
    "ws_calibration.py:ws_calibration_room_walk_save:direct": (NONE, "the walk's score record; its points through "
                                                               "async_add_room_walk"),
    "presence_coordinator.py:PresenceCoordinator.async_heldout:direct": (NONE, "the last walk's score after it, not "
                                                                         "the points"),
    "__init__.py:async_setup._background_init:direct": (NONE, "saves the alerts store; calibration only through the "
                                                        "upgrade (migrations)"),
}


def _finite(value: Any, what: str) -> float:
    """One of a point's numbers: finite, or a refusal that names it. Python's
    own words ("could not convert string to float") went to the panel, and a
    NaN position was stored."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"The point's {what} is not a number") from None
    if not math.isfinite(out):
        raise ValueError(f"The point's {what} is not a finite number")
    return out


@dataclass
class CalibrationStore:
    # @dataclass only supplies __init__ when the class doesn't define its
    # own — this class does (below), so these field declarations exist
    # purely to document the shape of the instance attributes for readers
    # and type checkers. The default_factory here is never actually called;
    # __init__ always sets self.data itself, then async_setup()/
    # async_setup_fast() immediately replace it again from the store.
    hass: HomeAssistant
    store: Store
    data: dict[str, Any] = field(default_factory=lambda: {"points": [], "model": {}})

    # The Random Forest's state. Only the "rf" positioning setting uses the
    # forest, and training it is pure Python (about 25 s on a desktop), so it
    # is never awaited by whoever changed the points: a change counts itself
    # in _rf_changes, the forest remembers which count it was trained at, and
    # it trains in the background (_rf_task) only while the setting is "rf".
    # Class defaults, not dataclass fields: stores made with __new__ have them.
    _rf_changes = 0
    _rf_trained_at = -1     # never trained: out of date until it is
    _rf_task = None         # asyncio.Task | None

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._raw_store = Store(hass, 1, CALIBRATION_STORE_KEY)
        self.store = wrap_store(self._raw_store, hass, "calibration")
        self.data = {"points": [], "model": {}}
        self._rf: RandomForestLocator = RandomForestLocator()
        self._model: Any = None  # ModelStore reference (Phase 3, set via set_model_store)

    def set_model_store(self, model: Any) -> None:
        """Wire in ModelStore for metre-space conversions (Phase 3)."""
        self._model = model

    async def async_setup(self) -> None:
        loaded = await async_load_readable(self.store, lambda d: isinstance(d, dict) and "points" in d)
        if isinstance(loaded, dict) and "points" in loaded:
            self.data = loaded
        else:
            self.data = {"points": [], "model": {}}
        # Train the Random Forest on startup, in the background, if it is used
        self.rf_train_if_used()

    async def async_setup_fast(self) -> None:
        """Load persisted data but skip RF training (deferred to background)."""
        loaded = await async_load_readable(self.store, lambda d: isinstance(d, dict) and "points" in d)
        if isinstance(loaded, dict) and "points" in loaded:
            self.data = loaded
        else:
            self.data = {"points": [], "model": {}}

    def list_points(self) -> list[dict[str, Any]]:
        return list(self.data.get("points", []))

    def get_point(self, point_id: str) -> dict[str, Any] | None:
        for p in self.data.get("points", []):
            if p.get("id") == point_id:
                return p
        return None

    def _room_floor(self, room: Any) -> str:
        """The floor the fabric puts a room on; "" when it cannot say."""
        if not room or not self._model:
            return ""
        try:
            geo = (self._model.room_geometry_m() or {}).get(str(room)) or {}
            fid = str(geo.get("floor_id") or "").strip()
            if fid:
                return fid[:40]
            meta = (self._model.room_meta() or {}).get(str(room)) or {}
            return str(meta.get("floor_id") or "").strip()[:40]
        except Exception:
            _quiet_error("calibration_store:room_floor")
            return ""

    def _resolve_floor_id(self, raw: Any, room: Any = None) -> str:
        """Normalise a point's floor, filling a blank one in only when certain.

        Certain means: the caller said so; or the point is in a room and the
        fabric knows that room's floor; or the building has one floor. A
        blank floor is not the ground floor — on a multi-storey install it
        later reads as elevation 0, a phantom storey of vertical offset in
        that scanner's path-loss fit, and the point counts for no storey's
        overlays at all. Otherwise it stays blank and honest, and the fit
        drops to 2D for that point.
        """
        fid = str(raw or "").strip()[:40]
        if fid:
            return fid
        fid = self._room_floor(room)
        if fid:
            return fid
        try:
            floors = self._model.floor_base_elevations_m() if self._model else {}
        except Exception:
            _quiet_error("calibration_store:resolve_floor_id")
            return ""
        return next(iter(floors)) if len(floors) == 1 else ""

    async def async_add_point(self, point: dict[str, Any], auto_cap: int | None = None) -> dict[str, Any]:
        """Validate, clean, and persist a calibration point.

        auto_cap: an automatic point (a pinned beacon's, presence_coordinator):
        the [auto] points over that many per beacon go in the same save
        (async_prune_auto_points' rule, the same points kept). Added and then
        trimmed, each automatic point wrote the whole file twice: about 1,400
        writes a day of a 4.5 MB file in one house."""
        clean = self._clean_point(point)
        self.data.setdefault("points", []).append(clean)
        if auto_cap is not None:
            self._trim_auto_points(auto_cap)
        await self.store.async_save(self.data)
        # Never waited for: the presence poll adds points (pinned beacons).
        self.rf_points_changed()
        return clean

    def _clean_point(self, point: dict[str, Any]) -> dict[str, Any]:
        """A calibration point as it is stored; raises ValueError when it
        has no position. Writes nothing."""
        point_id = f"cp_{os.urandom(6).hex()}"

        raw_readings = point.get("scanner_readings") or []
        if not isinstance(raw_readings, list):
            raw_readings = []
        # Fallback: accept "readings" dict {source: {samples, name}} from older
        # callers and convert to the expected list-of-dicts format.
        if not raw_readings and isinstance(point.get("readings"), dict):
            raw_readings = [
                {"source": src, "name": (rd.get("name") or src), "rssi_samples": (rd.get("samples") or [])}
                for src, rd in point["readings"].items()
                if isinstance(rd, dict)
            ]
        # Masked scanners never enter a NEW calibration point (issue #59 —
        # capture otherwise records every receiver HA knows about, mapped or
        # not). Points captured BEFORE a scanner was excluded keep their
        # readings untouched; the matchers mask those at query time, so
        # un-excluding restores them without a recapture.
        _excluded_new = self.excluded_sources()
        clean_readings: list[dict[str, Any]] = []
        for r in raw_readings:
            if not isinstance(r, dict):
                continue
            if str(r.get("source") or "") in _excluded_new:
                continue
            raw_samples = r.get("rssi_samples")
            samples = [
                float(x) for x in (raw_samples if isinstance(raw_samples, list) else [])
                if isinstance(x, (int, float)) and not math.isnan(float(x))
            ]
            if not samples:
                continue
            # Median, not mean — BLE noise is heavy-tailed (multipath fades
            # drop 15-20 dB). Key kept as mean_rssi for downstream compat.
            m = _median(samples)
            s = _std(samples)
            reading: dict[str, Any] = {
                "source": str(r.get("source") or "")[:200],
                "name": str(r.get("name") or r.get("source") or "")[:120],
                "rssi_samples": samples[:200],
                "mean_rssi": round(m, 2),
                "std_rssi": round(s, 2),
                "sample_count": len(samples),
            }
            if s > HIGH_STD_DBM:
                reading["quality"] = "high_std"
            clean_readings.append(reading)

        # Quality gate: require MIN_SCANNER_SAMPLES per scanner. Never reject a
        # point the user explicitly saved — if no scanner qualifies, keep the
        # best-sampled one and flag the point as undersampled.
        point_quality = ""
        qualified = [
            r for r in clean_readings if r["sample_count"] >= MIN_SCANNER_SAMPLES
        ]
        if qualified:
            clean_readings = qualified
        elif clean_readings:
            best = max(clean_readings, key=lambda r: r["sample_count"])
            clean_readings = [best]
            point_quality = "undersampled"

        clean: dict[str, Any] = {
            "id": point_id,
            "map_id": str(point.get("map_id") or "")[:80],
            "x_frac": max(0.0, min(1.0, _finite(point.get("x_frac", 0.5), "x_frac"))),
            "y_frac": max(0.0, min(1.0, _finite(point.get("y_frac", 0.5), "y_frac"))),
            "floor_id": self._resolve_floor_id(point.get("floor_id"), point.get("room")),
            "room": str(point.get("room") or "")[:120],
            "label": str(point.get("label") or "")[:200],
            "device_id": str(point.get("device_id") or "")[:80],
            "collected_at": _collected_at(point.get("collected_at")),
            "duration_s": max(5, min(120, int(_finite(point.get("duration_s") or 15, "duration_s")))),
            # A robot visit's share of its spot may weigh far less (vacuum_use.SHARE_MIN, 2026-11-27), so a spot
            # several runs stood on always adds up to its run's weight; 0.1 for every other point, as before.
            "weight": max(ROBOT_SHARE_MIN if point.get("robot_spot") else 0.1,
                          min(10.0, _finite(point.get("weight") or 1.0, "weight"))),
            "scanner_readings": clean_readings,
        }
        if point_quality:
            clean["quality"] = point_quality
        # Where the tag was, above its floor, when that is not where a person carries
        # one: a robot's tag rides at ~0.1 m (vacuum_run.py). The path-loss fits use it.
        if isinstance(point.get("device_height_m"), (int, float)) and math.isfinite(point["device_height_m"]):
            clean["device_height_m"] = round(max(0.0, min(3.0, float(point["device_height_m"]))), 2)
        # A robot run's spot (vacuum_use.py, 2026-11-27): visits of several runs to one spot share a group id,
        # each weighing its run's weight over the visits there; the run's own weight is kept beside it.
        if point.get("robot_spot"):
            clean["robot_spot"] = str(point["robot_spot"])[:120]
            clean["robot_weight"] = max(0.1, min(10.0, _finite(point.get("robot_weight") or clean["weight"], "robot_weight")))
        # The Radio verifier's check (views/radio_verifier.js, 2026-12-21): which receiver the phone was held at, where
        # PadSpan placed the phone's beacon at the end of it (None: not placed), and what that receiver heard of it (its
        # median and how many readings, from the readings as sent: kept even where the gate above or a masked receiver
        # leaves the reading itself out). The reading is contact, never distance (contact()): the verifier's own.
        rc = point.get("receiver_check")
        if isinstance(rc, dict) and str(rc.get("source") or ""):
            pl = rc.get("placed") if isinstance(rc.get("placed"), dict) else None
            ok = pl is not None and all(isinstance(pl.get(k), (int, float)) and math.isfinite(pl[k]) for k in ("x_m", "y_m"))
            held = [float(x) for r in raw_readings if isinstance(r, dict) and str(r.get("source") or "") == str(rc["source"])
                    for x in (r.get("rssi_samples") if isinstance(r.get("rssi_samples"), list) else [])
                    if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))]
            clean["receiver_check"] = {
                "source": str(rc["source"])[:200],
                "placed": {"x_m": round(float(pl["x_m"]), 3), "y_m": round(float(pl["y_m"]), 3),
                           "floor_id": str(pl.get("floor_id") or "")[:80], "room": str(pl.get("room") or "")[:120],
                           "by": str(pl.get("by") or "")[:40]} if ok else None,
                "db": round(_median(held), 2) if held else None,
                "n": len(held),
            }
        # Beacon Tune marks its own points, so a hard relocation can replace
        # them without touching points collected by carrying the same device.
        if point.get("source") == BEACON_TUNE_SOURCE:
            clean["source"] = BEACON_TUNE_SOURCE
        # Phase 3: compute real-world metre coordinates
        if point.get("x_m") is not None and point.get("y_m") is not None:
            # Caller provided explicit metres (standalone/mapless calibration)
            clean["x_m"] = round(_finite(point["x_m"], "x_m"), 3)
            clean["y_m"] = round(_finite(point["y_m"], "y_m"), 3)
        elif self._model and clean["map_id"]:
            coords = self._model.map_frac_to_metres(clean["x_frac"], clean["y_frac"], clean["map_id"])
            if coords:
                clean["x_m"] = round(coords[0], 3)
                clean["y_m"] = round(coords[1], 3)

        # A calibration point IS a position with readings attached. When the
        # map it was placed on has never been measured, map_frac_to_metres has
        # nothing to convert with and returns None — and this used to store
        # the point anyway, with no x_m/y_m. It then counted toward the total,
        # showed up in every "N points" figure, and was ignored by every
        # learner that needs a location (k-NN, RF, LOO accuracy, the spatial
        # solve). The user saw a saved point; positioning saw nothing. Refusing
        # at save time is the only moment they can still act on it — measure
        # the map, then place the point.
        if clean.get("x_m") is None or clean.get("y_m") is None:
            raise NoScaleError(
                "This map has no metre scale yet, so the point has no position. "
                "Set a reference measurement on the map (Mapping → Measure) "
                "before placing calibration points on it."
            )
        return clean

    async def async_add_room_walk(
        self, room: str, points: list[dict[str, Any]], replace: bool = False,
    ) -> dict[str, Any]:
        """Add one confirmed room walk (room_walk.py) as calibration points
        marked source="room_walk". With replace, that room's earlier
        room_walk points go first; no other point is touched. Without it,
        a room that already has a walk is refused (the panel asks first)."""
        from .room_walk import LABEL_PREFIX, SOURCE, is_walk_point  # noqa: PLC0415
        room = str(room or "")[:120]
        existing = self.data.get("points", [])
        old = [p for p in existing if is_walk_point(p, room)]
        if old and not replace:
            raise ValueError("This room already has a walk; confirm to replace it.")
        walk_id = f"rw_{os.urandom(4).hex()}"
        clean_pts = []
        for pt in points:
            c = self._clean_point({**pt, "room": room, "label": f"{LABEL_PREFIX} {room}"})
            c["source"] = SOURCE
            c["walk_id"] = walk_id
            clean_pts.append(c)
        if not clean_pts:
            raise ValueError("The walk caught no readings to save.")
        if old:     # the earlier walk goes: a backup first (PointsChangeRefused without one, nothing changed)
            await self.async_backup_first(f"Before the walk of {room} was replaced")
            existing = self.data.get("points", [])
            old = [p for p in existing if is_walk_point(p, room)]
        old_ids = {p.get("id") for p in old}
        self.data["points"] = [p for p in existing if p.get("id") not in old_ids] + clean_pts
        await self.store.async_save(self.data)
        self.rf_points_changed()
        return {"walk_id": walk_id, "added": len(clean_pts), "replaced": len(old_ids)}

    async def async_remove_room_walk(self, room: str) -> int:
        """Remove one room's room_walk points, and only those, after a backup (PointsChangeRefused without one,
        nothing removed)."""
        from .room_walk import is_walk_point  # noqa: PLC0415
        room = str(room or "")[:120]     # as async_add_room_walk stores it
        if not any(is_walk_point(p, room) for p in self.data.get("points", [])):
            return 0
        await self.async_backup_first(f"Before the walk of {room} was removed")
        pts = self.data.get("points", [])
        keep = [p for p in pts if not is_walk_point(p, room)]
        removed = len(pts) - len(keep)
        if removed:
            self.data["points"] = keep
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return removed

    async def async_add_lidar_walk(self, points: list[dict[str, Any]], walk_id: str) -> dict[str, Any]:
        """Add one LiDAR walk (lidar_walk.py) as calibration points marked source=LIDAR_WALK_SOURCE and its walk_id,
        each where its readings were heard (x_m, y_m, floor_id, device_height_m: the caller's). The owner started it,
        so it is added after a calibration backup like any other change of points (PointsChangeRefused without one,
        nothing added), all of it in one save: never half a walk. No other point is touched. ValueError: a point
        that can't be stored (no position), nothing added. {walk_id, added, backup_id}."""
        clean_pts = []
        for pt in points:
            room = str(pt.get("room") or "")[:120]
            c = self._clean_point({**pt, "room": room, "label": f"{LIDAR_LABEL} {room}".strip()})
            c["source"] = LIDAR_WALK_SOURCE
            c["walk_id"] = str(walk_id)[:40]
            clean_pts.append(c)
        if not clean_pts:
            return {"walk_id": walk_id, "added": 0, "backup_id": None}
        backup_id = await self.async_backup_first("Before a LiDAR walk's points were added")
        self.data.setdefault("points", []).extend(clean_pts)
        await self.store.async_save(self.data)
        self.rf_points_changed()
        return {"walk_id": walk_id, "added": len(clean_pts), "backup_id": backup_id}

    async def async_delete_point(self, point_id: str) -> bool:
        before = len(self.data.get("points", []))
        self.data["points"] = [
            p for p in self.data.get("points", []) if p.get("id") != point_id
        ]
        changed = len(self.data["points"]) < before
        if changed:
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return changed

    async def async_delete_points(self, point_ids: set[str]) -> int:
        """Remove exactly the points with these ids, in one save (a robot
        run's undo, vacuum_run.py: a run is many points, and one save each
        would write the whole file that many times). How many went."""
        ids = {str(i) for i in point_ids if i}
        pts = self.data.get("points", [])
        keep = [p for p in pts if p.get("id") not in ids]
        removed = len(pts) - len(keep)
        if removed:
            self.data["points"] = keep
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return removed

    async def async_restore_points(self, points: list[dict[str, Any]]) -> int:
        """Put back exactly the points the owner deleted on the Cleanup card (its Undo), in one save: the stored dicts
        as they were, their ids and readings untouched (never cleaned again). One whose id is already there stays as
        it is. How many went back."""
        pts = self.data.setdefault("points", [])
        there = {p.get("id") for p in pts}
        back = [dict(p) for p in points if isinstance(p, dict) and p.get("id") and p["id"] not in there]
        if back:
            pts.extend(back)
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return len(back)

    async def async_set_aside(self, source: str, before: str) -> dict[str, dict[str, Any]]:
        """One receiver's readings set aside from every point collected before `before` (an ISO time): the Cleanup
        card's "it was moved: ignore its readings from before then", by the owner's press. Exactly as when a receiver
        is added to a house, those points then simply have none of it, and matching is as it always is for that.
        {point id: the reading set aside} (kept by the card, put back by async_put_back). One save."""
        out: dict[str, dict[str, Any]] = {}
        try:
            cut = datetime.fromisoformat(str(before).replace("Z", "+00:00"))
        except ValueError:
            return out
        if cut.tzinfo is None:
            cut = cut.replace(tzinfo=timezone.utc)
        for p in self.data.get("points", []) or []:
            try:
                at = datetime.fromisoformat(str(p.get("collected_at") or "").replace("Z", "+00:00"))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if at >= cut:
                continue
            rs = p.get("scanner_readings") or []
            hit = [r for r in rs if isinstance(r, dict) and r.get("source") == source]
            if hit:
                out[str(p.get("id"))] = dict(hit[0])
                p["scanner_readings"] = [r for r in rs if not (isinstance(r, dict) and r.get("source") == source)]
        if out:
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return out

    async def async_put_back(self, readings: dict[str, dict[str, Any]]) -> int:
        """Readings set aside (async_set_aside) back into their points, where the point is still there and has no
        reading of that receiver now. How many went back. One save."""
        n = 0
        by_id = {str(p.get("id")): p for p in self.data.get("points", []) or []}
        for pid, r in (readings or {}).items():
            p = by_id.get(str(pid))
            if p is None or not isinstance(r, dict):
                continue
            rs = p.setdefault("scanner_readings", [])
            if any(isinstance(x, dict) and x.get("source") == r.get("source") for x in rs):
                continue
            rs.append(dict(r))
            n += 1
        if n:
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return n

    async def async_clear_all(self) -> int:
        count = len(self.data.get("points", []))
        cleared = self.data.get("cleared")               # Radio Reset's dates: still true of the robovac's records
        self.data = {"points": [], "model": {}, **({"cleared": cleared} if cleared else {})}
        await self.store.async_save(self.data)
        self._rf = RandomForestLocator()  # reset
        # Nothing left to learn from: the empty forest is up to date, and a
        # training still running on the old points is not kept.
        self._rf_changes += 1
        self._rf_trained_at = self._rf_changes
        return count

    async def async_clear_map(self, map_id: str, delete: bool = False) -> int:
        """Remove calibration points for a map. Points with metre coordinates
        are preserved (detached from map) — they survive map deletion.
        Points without metres are deleted (map-only, unusable without the map).
        ``delete=True`` (Settings' per-map Clear) deletes the metre points too:
        the user asked for them gone, and a detached point still steers k-NN
        while no longer showing on the map to be found.
        """
        points = self.data.get("points", [])
        before = len(points)
        surviving: list[dict[str, Any]] = []
        detached = 0
        for p in points:
            if p.get("map_id") != map_id:
                surviving.append(p)
            elif p.get("x_m") is not None and not delete:
                # Phase 3: detach from map but keep (spatially anchored)
                p["map_id"] = ""
                detached += 1
                surviving.append(p)
            # else: map-only point without metres → deleted
        self.data["points"] = surviving
        removed = before - len(surviving)
        if removed or detached:
            # Invalidate coverage cache for this map
            cov = (self.data.get("model") or {}).get("coverage_by_map")
            if isinstance(cov, dict):
                cov.pop(map_id, None)
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return removed

    def unpinned_auto(self, pins: dict | None) -> dict[str, int]:
        """{beacon's device id: its automatic points} for every beacon with automatic points and no pin now. An
        automatic point is PadSpan's own reading of the spot a beacon was pinned at; with the pin gone nothing says the
        beacon was ever there (the owner's house, 2026-12-11: 513 of 690 points were such leftovers, of keys, a phone
        and two cars, unpinned weeks before)."""
        from .shared_beacons import pinned_keys  # noqa: PLC0415
        out: dict[str, int] = {}
        pinned = pinned_keys(getattr(self, "hass", None), pins)
        for p in self.data.get("points") or []:
            if isinstance(p, dict) and is_beacon_auto_point(p.get("label")):
                key = str(p.get("device_id") or "")
                if key not in pinned:
                    out[key] = out.get(key, 0) + 1
        return out

    async def async_remove_auto(self, device_ids: set[str]) -> int:
        """Remove these beacons' automatic points ("[auto]", PadSpan's own; never a point the owner took, never the
        robot's), in one save. The caller backs calibration up first. How many went."""
        ids = {str(i) for i in device_ids}
        points = self.data.get("points") or []
        keep = [p for p in points if not (isinstance(p, dict) and is_beacon_auto_point(p.get("label"))
                                          and str(p.get("device_id") or "") in ids)]
        removed = len(points) - len(keep)
        if removed:
            self.data["points"] = keep
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return removed

    async def async_prune_auto_points(self, max_per_beacon: int = 50) -> int:
        """Remove oldest [auto] calibration points when a beacon exceeds the cap."""
        removed = self._trim_auto_points(max_per_beacon)
        if removed:
            await self.store.async_save(self.data)
        return removed

    def _trim_auto_points(self, max_per_beacon: int) -> int:
        """The oldest [auto] points of each beacon over max_per_beacon, out of
        self.data (not saved here); how many went."""
        from .shared_beacons import moved_keys  # noqa: PLC0415
        points = self.data.get("points", [])
        # Group auto-points by device_id, one beacon's under both its keys (moved_keys) together
        moved = moved_keys(getattr(self, "hass", None))
        by_dev: dict[str, list[dict]] = {}
        for p in points:
            if is_beacon_auto_point(p.get("label")):
                did = p.get("device_id", "")
                by_dev.setdefault(moved.get(did, did), []).append(p)
        remove_ids: set[str] = set()
        for did, auto_pts in by_dev.items():
            if len(auto_pts) > max_per_beacon:
                # Sort by collected_at ascending (oldest first), remove extras
                auto_pts.sort(key=lambda p: p.get("collected_at", ""))
                for p in auto_pts[: len(auto_pts) - max_per_beacon]:
                    remove_ids.add(p.get("id", ""))
        if remove_ids:
            self.data["points"] = [p for p in points if p.get("id") not in remove_ids]
            # Before the save (the callers save): the poll trims as it adds, and the
            # training the add asked for then reads both changes at once.
            self.rf_points_changed()
        return len(remove_ids)

    async def async_prune_one_scanner_auto_points(self) -> int:
        """Drop auto-calibration points that are one scanner's single reading.

        The auto-injector used to write one Kalman value per scanner, so every
        auto point failed the sample gate and was stored as its single
        strongest reading, flagged undersampled. Such a point is not a
        fingerprint: k-NN matched it on any one faint reading — fifty of them
        said "-95 dBm from one scanner = Bedroom Closet" and dragged a parked
        vehicle into that closet. They were made by us and carry no location
        information, so they go. Points a person recorded are never touched.
        """
        points = self.data.get("points", [])
        keep: list[dict[str, Any]] = []
        removed = 0
        for p in points:
            auto = is_beacon_auto_point(p.get("label"))
            one = len(p.get("scanner_readings") or []) < 2
            if auto and one and p.get("quality") == "undersampled":
                removed += 1
                continue
            keep.append(p)
        if removed:
            self.data["points"] = keep
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return removed

    async def async_remove_scanner(self, source: str) -> dict[str, int]:
        """Remove all data for a specific scanner source.

        - Removes scanner_readings entries matching source from all points
        - Deletes points that have zero remaining readings
        - Clears model scanner_stats[source] and path_loss[source]

        Returns counts: {readings_removed, points_pruned, model_keys_removed}.
        """
        readings_removed = 0
        points_pruned = 0
        model_keys_removed = 0

        surviving: list[dict[str, Any]] = []
        for pt in self.data.get("points", []):
            readings = pt.get("scanner_readings", [])
            before = len(readings)
            pt["scanner_readings"] = [
                r for r in readings if r.get("source") != source
            ]
            readings_removed += before - len(pt["scanner_readings"])
            if pt["scanner_readings"]:
                surviving.append(pt)
            else:
                points_pruned += 1
        self.data["points"] = surviving

        model = self.data.get("model", {})
        for section in ("scanner_stats", "path_loss"):
            sec = model.get(section)
            if isinstance(sec, dict) and source in sec:
                del sec[source]
                model_keys_removed += 1

        # When: a robovac's stored reading from before now never brings this receiver's readings back (robot_beacon._gone).
        self.data.setdefault("cleared", {})[source] = _now_iso()
        await self.store.async_save(self.data)
        return {
            "readings_removed": readings_removed,
            "points_pruned": points_pruned,
            "model_keys_removed": model_keys_removed,
        }

    # ── Phase 3: metre-space migration + remapping ──────────────────────────

    async def async_backfill_metres(self) -> int:
        """Backfill x_m/y_m for existing points that have map_id but no metres."""
        if not self._model:
            return 0
        count = 0
        for p in self.data.get("points", []):
            if p.get("x_m") is not None:
                continue  # already has metres
            mid = p.get("map_id", "")
            if not mid:
                continue  # no map to derive from
            coords = self._model.map_frac_to_metres(
                float(p.get("x_frac", 0.5)), float(p.get("y_frac", 0.5)), mid
            )
            if coords:
                p["x_m"] = round(coords[0], 3)
                p["y_m"] = round(coords[1], 3)
                count += 1
        if count:
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return count

    async def async_backfill_floors(self, map_floor: dict[str, str]) -> int:
        """Give a floor to every stored point that has none.

        The room's floor from the fabric first; failing that, the floor of the
        map the point was placed on — a picture depicts one floor, and that
        link is the one legitimate thing a photo says about the building.
        Points saved before floors were resolved at save time (127 on the
        reference house) counted for no storey: the basement had four points
        on its plan and drew no warp grid, because none of them was ON the
        basement as far as the overlay could tell.
        """
        count = 0
        for p in self.data.get("points", []):
            if str(p.get("floor_id") or "").strip():
                continue
            fid = self._room_floor(p.get("room")) or str(map_floor.get(str(p.get("map_id") or ""), "") or "")
            if fid:
                p["floor_id"] = fid[:40]
                count += 1
        if count:
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return count

    async def async_set_weights(self, weights: dict[str, float]) -> int:
        """Set these points' weights ({point id: weight}, within the bounds _clean_point keeps), in one save:
        a robot run's visits to one spot weigh again when a run there is added or undone (vacuum_use.py).
        Nothing else of a point changes. Returns how many changed."""
        n = 0
        for p in self.data.get("points") or []:
            w = weights.get(str(p.get("id"))) if isinstance(p, dict) else None
            if not isinstance(w, (int, float)) or not math.isfinite(w):
                continue
            p["weight"] = max(ROBOT_SHARE_MIN if p.get("robot_spot") else 0.1, min(10.0, float(w)))
            n += 1
        if n:
            await self.store.async_save(self.data)
            self.rf_points_changed()
        return n

    async def async_move_points(self, moves: dict[str, tuple[float, float]], map_id: str | None = None) -> int:
        """Set where these points are, in metres ({point id: (x_m, y_m)}): the Cleanup card's Move and its Undo, only
        ever at the person's asking and after a backup. Nothing else of a point changes: its readings, its room, its
        label. Their places on their pictures (and `map_id`'s) are worked out again afterwards. Returns how many moved."""
        n, maps = self._set_places(moves)
        if n:
            await self.store.async_save(self.data)
            await self._redrawn(maps | {str(map_id or "")})
        return n

    def _set_places(self, moves: dict[str, tuple[float, float]]) -> tuple[int, set[str]]:
        """These points' metres set ({point id: (x_m, y_m)}), not saved: how many, and the maps they are on."""
        n = 0
        maps: set[str] = set()
        for p in self.data.get("points") or []:
            to = moves.get(str(p.get("id"))) if isinstance(p, dict) else None
            if to is None:
                continue
            x, y = float(to[0]), float(to[1])
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            p["x_m"], p["y_m"] = round(x, 3), round(y, 3)
            maps.add(str(p.get("map_id") or ""))
            n += 1
        return n, maps

    async def _redrawn(self, maps: set[str]) -> None:
        """After points changed (saved): a point has one place (its metres), and where it is drawn on a picture follows
        it, on every picture one is on (left to the caller, the Cleanup card's Move it drew the point where it had
        been); the forest learns again."""
        for mid in sorted(set(maps) - {""}):
            await self.async_remap_from_metres(mid)
        self.rf_points_changed()

    # ── Points changed by the owner's press, with a backup first and an Undo kept here ─────────────────────────────
    # async_change_points: a backup of calibration first, nothing changed without one; the change in one save; and
    # beside the points, in that same save, the change's Undo: each point as it was stored. Its Undo puts exactly that
    # back (the same ids, every reading, the weight), from the server, so it survives the tab that asked being closed.
    # The Radio verifier's moves and removals go this way (the review of 2026-12-22: two of its buttons had no backup),
    # and so do points moved with their room or plan (plan_carry.write_moves, 2026-12-27). Every other place that
    # changes points is in CHANGERS with how it is kept safe: most take a backup by a route of their own
    # (async_backup_first at the press, Cleanup's slot, a floor move's or a room scan's backup).
    # Deleting a map with calibration points on it and a robovac's Undo take async_backup_first too, and are refused
    # without one (the owner's decision, 2026-12-24); they keep their own write, as a map's delete also rewrites map ids
    # and the robovac's Undo has its own records. The owner's single delete of one point on the Calibration page stays
    # as it was.

    async def async_backup_first(self, note: str) -> str:
        """The calibration backup a change of points is made after: its id. Always in calibration's own slot, kept as
        BACKUP_SLOT says; no caller chooses. None could be made (a full disk, a file that cannot be written):
        PointsChangeRefused("backup_failed"), and the caller changes nothing."""
        from .ws_backup import _auto_backup  # noqa: PLC0415 — ws_backup reads this store
        from .ws_common import _MAX_AUTO_BACKUPS  # noqa: PLC0415
        backup_id = await _auto_backup(self.hass, note, [CALIBRATION_STORE_KEY], slot=BACKUP_SLOT,
                                       slot_keep=_MAX_AUTO_BACKUPS, slot_pinned=self._undo_backups)
        if not backup_id:
            from .telemetry import bump  # noqa: PLC0415 — the opt-in report's count (CAL_BACKUP_EVENTS), only while on
            bump(self.hass, "cal_backup:refused")
            raise PointsChangeRefused("backup_failed")
        return backup_id

    def _undo_backups(self) -> set[str]:
        """The backups an Undo not yet used names: kept in the slot whatever else is taken."""
        return {str(c["backup_id"]) for c in self.data.get("undo") or []
                if isinstance(c, dict) and not c.get("done") and c.get("backup_id")}

    async def async_change_points(self, note: str, *, by: str, delete: Any = (), moves: dict | None = None,
                                  allow: Any = None) -> dict[str, Any]:
        """Remove these points (delete: ids) and move these ({id: (x_m, y_m)}), by the owner's press. allow(point):
        every named point there must pass, else PointsChangeRefused("not_allowed") and nothing changes; a place that
        is not two numbers, or a point both removed and moved: "invalid". Then the backup (async_backup_first), the
        change and its Undo record in one save. by: who asked (the panel finds its own Undo by it). {change_id,
        removed, moved, backup_id}; nothing named is there: nothing done, no backup, change_id None."""
        dels = {str(i) for i in delete or () if i}
        mv: dict[str, tuple[float, float]] = {}
        for pid, to in (moves or {}).items():
            try:
                x, y = float(to[0]), float(to[1])
            except (TypeError, ValueError, IndexError, KeyError):
                raise PointsChangeRefused("invalid") from None
            if not (math.isfinite(x) and math.isfinite(y)):
                raise PointsChangeRefused("invalid")
            mv[str(pid)] = (x, y)
        if dels & set(mv):
            raise PointsChangeRefused("invalid")
        named = dels | set(mv)
        hit = [p for p in self.data.get("points") or [] if isinstance(p, dict) and str(p.get("id")) in named]
        if allow is not None and not all(allow(p) for p in hit):
            raise PointsChangeRefused("not_allowed")
        if not hit:
            return {"change_id": None, "removed": 0, "moved": 0, "backup_id": None}
        backup_id = await self.async_backup_first(note)
        # Read again after the backup's wait: the points as they are stored at the write, copied for the Undo.
        pts = self.data.get("points") or []
        gone = [copy.deepcopy(p) for p in pts if isinstance(p, dict) and str(p.get("id")) in dels]
        was = {str(p["id"]): [p.get("x_m"), p.get("y_m")] for p in pts if isinstance(p, dict) and str(p.get("id")) in mv}
        if not gone and not was:
            # Changed meanwhile by another press (two tabs at once): nothing left to change, so no Undo is kept that
            # would put nothing back, nor stand before the real change's Undo as the newest.
            return {"change_id": None, "removed": 0, "moved": 0, "backup_id": backup_id}
        if gone:
            self.data["points"] = [p for p in pts if not (isinstance(p, dict) and str(p.get("id")) in dels)]
        moved, maps = self._set_places(mv)
        change = {"id": f"pc_{os.urandom(6).hex()}", "at": _now_iso(), "by": str(by)[:40], "note": str(note)[:200],
                  "backup_id": backup_id, "removed": gone, "moved": was,
                  "done": False}
        kept = self.data.setdefault("undo", [])
        kept.append(change)
        del kept[:-UNDO_KEPT]
        await self.store.async_save(self.data)
        await self._redrawn(maps | {str(p.get("map_id") or "") for p in gone})
        return {"change_id": change["id"], "removed": len(gone), "moved": moved, "backup_id": backup_id}

    async def async_undo_change(self, change_id: str) -> dict[str, Any]:
        """One change made by async_change_points put back exactly, after a backup like the change's own: each point
        it removed back as it was stored (a point whose id is there again stays as it is), each it moved back to where
        it was. Never twice: PointsChangeRefused("undone"); one no longer kept: "not_found". {restored, moved}."""
        change = next((c for c in self.data.get("undo") or [] if isinstance(c, dict) and c.get("id") == str(change_id)), None)
        if change is None:
            raise PointsChangeRefused("not_found")
        if change.get("done"):
            raise PointsChangeRefused("undone")
        await self.async_backup_first("Before a change of calibration points was undone: " + str(change.get("note") or ""))
        pts = self.data.setdefault("points", [])
        there = {str(p.get("id")) for p in pts if isinstance(p, dict)}
        back = [copy.deepcopy(p) for p in change.get("removed") or [] if isinstance(p, dict) and str(p.get("id")) not in there]
        pts.extend(back)
        moves = {pid: (xy[0], xy[1]) for pid, xy in (change.get("moved") or {}).items()
                 if pid in there and isinstance(xy, list) and len(xy) == 2
                 and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in xy)}
        moved, maps = self._set_places(moves)
        # Done: what it held is back, so the copies go (the record stays, to say it was undone).
        change.update({"done": True, "undone_at": _now_iso(), "removed": [], "moved": {}})
        await self.store.async_save(self.data)
        await self._redrawn(maps | {str(p.get("map_id") or "") for p in back})
        return {"restored": len(back), "moved": moved}

    def changes(self) -> list[dict[str, Any]]:
        """The changes kept for Undo, oldest first, without the points they hold: {id, at, by, removed: [ids],
        moved: [ids], done}."""
        return [{"id": c.get("id"), "at": c.get("at"), "by": c.get("by"), "done": bool(c.get("done")),
                 "removed": [str(p.get("id")) for p in c.get("removed") or [] if isinstance(p, dict)],
                 "moved": list(c.get("moved") or {})}
                for c in self.data.get("undo") or [] if isinstance(c, dict)]

    async def async_remap_from_metres(self, map_id: str) -> int:
        """Re-derive x_frac/y_frac from metre coords for points on this map.

        Drawing only: metres are where the person stood, fracs are where that
        lands on a picture. A point is never re-parented to a different photo
        — "which map owns this point" was photo-linked thinking.

        Safety (issue #56): a re-derived frac outside the map means the map
        transform disagrees with the stored metres.  These used to be CLAMPED
        to the nearest edge — which silently piled a whole floor's points
        into the (0,0) corner when the transform origin drifted.  Now
        out-of-range points keep their existing fracs, and if most of the
        map's own points re-derive out of range the whole remap is aborted.
        """
        if not self._model:
            return 0
        # Pass 1: derive everything, measure sanity before writing anything
        derived: list[tuple[dict, float, float, bool]] = []
        owned = 0
        owned_bad = 0
        for p in self.data.get("points", []):
            if p.get("x_m") is None:
                continue
            if p.get("map_id", "") != map_id:
                continue
            fracs = self._model.metres_to_map_frac(float(p["x_m"]), float(p["y_m"]), map_id)
            if not fracs:
                continue
            fx, fy = fracs
            owned += 1
            if not (-0.05 <= fx <= 1.05 and -0.05 <= fy <= 1.05):
                owned_bad += 1
                continue  # keep the existing fracs — do not clamp
            derived.append((p, fx, fy, False))
        if owned and owned_bad * 2 > owned:
            _LOGGER.warning(
                "Calibration remap for map %s aborted: %d/%d points re-derive "
                "outside the map — transform disagrees with stored metres; "
                "keeping existing fracs", map_id, owned_bad, owned)
            return 0
        count = 0
        for p, fx, fy, is_orphan in derived:
            p["x_frac"] = round(max(0.0, min(1.0, fx)), 4)
            p["y_frac"] = round(max(0.0, min(1.0, fy)), 4)
            if is_orphan:
                p["map_id"] = map_id  # re-adopt orphan
            count += 1
        if count:
            await self.store.async_save(self.data)
        return count

    # ── Coverage grid ──────────────────────────────────────────────────────────

    def compute_coverage(self, map_id: str) -> dict[str, Any]:
        """
        Gaussian-weighted coverage grid for one floor map.
        Returns flattened GRID_N×GRID_N scores (row-major), next_target, and stats.
        """
        pts = [p for p in self.data.get("points", []) if p.get("map_id") == map_id]
        grid = [0.0] * (GRID_N * GRID_N)

        # Grid cells are square in x_frac/y_frac units but not in real metres
        # on a non-square map (see loo_accuracy's docstring for the same bug,
        # already fixed there). Scale the y axis by the map's real aspect
        # ratio so the Gaussian's reach is isotropic in metres, not frac-units.
        y_aspect = 1.0
        transform = self._model.map_transform(map_id) if self._model else None
        if transform:
            sx = float(transform.get("scale_x_m") or 0)
            sy = float(transform.get("scale_y_m") or 0)
            if sx > 0 and sy > 0:
                y_aspect = sy / sx

        for pt in pts:
            px = pt["x_frac"] * GRID_N
            py = pt["y_frac"] * GRID_N
            for cy in range(GRID_N):
                for cx in range(GRID_N):
                    dist = math.sqrt(
                        (cx + 0.5 - px) ** 2 + ((cy + 0.5 - py) * y_aspect) ** 2
                    )
                    contrib = _gaussian(dist, SIGMA_CELLS)
                    idx = cy * GRID_N + cx
                    grid[idx] = min(1.0, grid[idx] + contrib)

        covered = sum(1 for v in grid if v >= 0.5)
        total = GRID_N * GRID_N

        # Greedy next-target: cell with lowest score, tie-break by interior preference
        min_score = 2.0
        nx, ny = GRID_N // 2, GRID_N // 2
        for cy in range(GRID_N):
            for cx in range(GRID_N):
                v = grid[cy * GRID_N + cx]
                # Weight interior cells slightly higher priority than edge cells
                edge_penalty = 0.05 if (cx == 0 or cx == GRID_N - 1 or cy == 0 or cy == GRID_N - 1) else 0.0
                effective = v + edge_penalty
                if effective < min_score:
                    min_score = effective
                    nx, ny = cx, cy

        return {
            "map_id": map_id,
            "point_count": len(pts),
            "covered_cells": covered,
            "total_cells": total,
            "coverage_pct": round(covered / total, 3),
            "grid": [round(v, 3) for v in grid],
            "grid_n": GRID_N,
            "next_target": {
                "x_frac": round((nx + 0.5) / GRID_N, 3),
                "y_frac": round((ny + 0.5) / GRID_N, 3),
                "score": round(grid[ny * GRID_N + nx], 3),
            },
        }

    # ── Path-loss model ────────────────────────────────────────────────────────

    def fit_path_loss(
        self,
        scanner_source: str,
    ) -> dict[str, Any] | None:
        """
        OLS fit of RSSI = RSSI_1m - 10*n*log10(d) for one scanner.

        The scanner's position comes from the fabric, in metres, so rssi_1m
        is a physical dBm@1m reference. There is no fraction-space fallback:
        a distance measured in fractions of a photo is not a distance.
        Requires ≥3 data points.
        """
        data: list[tuple[float, float, float]] = []      # (log10 d, rssi, the point's weight)
        pts = self.data.get("points", [])
        units = "m"

        # A room walk's points sit at the room's middle, not where its readings
        # were taken, so they would bend the distance fit; k-NN keeps them.
        from .room_walk import is_walk_point  # noqa: PLC0415
        metre_pts = [p for p in pts if p.get("x_m") is not None and p.get("y_m") is not None
                     and not is_walk_point(p)]
        scanner_m = None
        _at = None
        if metre_pts and self._model is not None:
            _sp = self._model.scanner_positions_m().get(scanner_source)
            if isinstance(_sp, dict) and _sp.get("x_m") is not None:
                scanner_m = (float(_sp["x_m"]), float(_sp["y_m"]))
                _at = receiver_at(_sp)
        if scanner_m:
            sx_m, sy_m = scanner_m
            # 3D fit (issue #54): RSSI measures the slant range, so fit
            # against it.  Scanner height from the fabric (absolute);
            # calibration points were walked at carry height on their floor.
            _sz_abs = None
            _floor_bases: dict[str, float] = {}
            _dev_h = 1.0
            try:
                _sz_abs = self._model.scanner_absolute_z_m().get(scanner_source)
                _floor_bases = self._model.floor_base_elevations_m()
                _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
                if _st:
                    _dev_h = max(0.0, min(3.0, float(_st.data.get("assumed_device_height_m", 1.0))))
            except Exception:
                _quiet_error("calibration_store:fit_path_loss")
                pass
            # Metres are map-independent — use all metre points, cross-map.
            for pt in metre_pts:
                for reading in pt.get("scanner_readings", []):
                    if reading.get("source") != scanner_source or contact(pt, scanner_source, _at):
                        continue    # held right at the receiver: contact, not distance
                    d_sq = (float(pt["x_m"]) - sx_m) ** 2 + (float(pt["y_m"]) - sy_m) ** 2
                    # No resolvable floor means no known elevation, so this
                    # point stays 2D rather than being assumed to sit on the
                    # datum — guessing ground for an upstairs point injects
                    # metres of false vertical range into the fit.
                    _pt_base = _floor_bases.get(str(pt.get("floor_id") or ""))
                    # A point's own tag height where it has one (a robot's, 0.1 m), else the carry height.
                    _h = pt.get("device_height_m")
                    _h = float(_h) if isinstance(_h, (int, float)) else _dev_h
                    if _sz_abs is not None and _pt_base is not None:
                        d_sq += (_sz_abs - (_pt_base + _h)) ** 2
                    d = math.sqrt(d_sq)
                    if d < CONTACT_M:   # no distance the law can read (another floor, no elevation known)
                        continue
                    # Only a robot's point weighs what it says (the owner's choice, vacuum_use.py); every other point
                    # counts 1, as the fit always did: owner points carry k-NN weights of 1.5-5 that never fed it.
                    data.append((math.log10(d), reading["mean_rssi"],
                                 float(pt.get("weight") or 1.0) if is_robot_point(pt.get("label")) else 1.0))
        if len(data) < 3:
            return None

        # Weighted OLS: RSSI = a + b*log10(d)  where b = -10*n, a = RSSI_1m. A robot's row
        # weighs what its point does (the owner may count them less, vacuum_use.py); every
        # other row weighs 1, so without robot points it is the plain least squares it was.
        n_pts = len(data)
        sw = sum(d[2] for d in data)
        sum_x = sum(d[2] * d[0] for d in data)
        sum_y = sum(d[2] * d[1] for d in data)
        sum_xx = sum(d[2] * d[0] ** 2 for d in data)
        sum_xy = sum(d[2] * d[0] * d[1] for d in data)

        denom = sw * sum_xx - sum_x ** 2
        if abs(denom) < 1e-10:
            return None

        b = (sw * sum_xy - sum_x * sum_y) / denom
        a = (sum_y - b * sum_x) / sw
        n_exp = max(0.5, min(8.0, -b / 10.0))

        # R²
        y_mean = sum_y / sw
        ss_tot = sum(d[2] * (d[1] - y_mean) ** 2 for d in data)
        ss_res = sum(d[2] * (d[1] - (a + b * d[0])) ** 2 for d in data)
        r_sq = 1.0 - (ss_res / ss_tot) if ss_tot > 1e-10 else 0.0

        return {
            "n": round(n_exp, 3),
            "rssi_1m": round(a, 1),
            "r_squared": round(max(0.0, r_sq), 3),
            "point_count": n_pts,
            "units": units,
        }

    def path_loss_lines(self) -> dict[str, dict]:
        """One line per receiver (fit_path_loss), straight from the fabric — a scanner has a position
        because someone placed it, not because it appears on a photo."""
        positions = self._model.scanner_positions_m() if self._model else {}
        heard = dict.fromkeys(r.get("source", "") for p in self.data.get("points", []) for r in p.get("scanner_readings", []))
        out: dict[str, dict] = {}
        for src in heard:
            fit = self.fit_path_loss(src) if src in positions else None
            if fit:
                out[src] = {**fit, "scanner_name": src}
        return out

    def _radio_fits(self, shaped: bool = False) -> dict[str, dict] | None:
        """The radio model's numbers per receiver where the house's test chose it (fabric_refresh.py), {} where the test
        chose none, or None: the lines are in use. shaped: positions solve with the house's shape (house_shape.py),
        so the model made with it where there is one ("shaped"); else the one made without it."""
        radio = self.data.get("radio")
        if not isinstance(radio, dict) or radio.get("why") == "too_few" and not radio.get("rx"):
            return None
        if radio.get("kind") == "default":
            return {}
        from .house_shape import made_with  # noqa: PLC0415
        made = made_with(radio, shaped)
        rx, house = made.get("rx"), made.get("house")
        if radio.get("kind") not in ("visits", "visits_robot") or not isinstance(rx, dict) or not isinstance(house, (int, float)):
            return None
        return {src: {"rssi_1m": round(house + v[0], 1), "n": float(v[1]), "points": int(v[2]), "r_squared": float(v[3])}
                for src, v in rx.items() if isinstance(v, (list, tuple)) and len(v) >= 4}

    def path_loss_shown(self, lines: dict[str, dict]) -> dict[str, dict]:
        """The model's path_loss as the panel reads it: what positions use, for the receivers that are placed (the
        model made with the house's shape while that is in use: house_shape.site_chosen)."""
        from .house_shape import site_chosen, wanted  # noqa: PLC0415
        radio = self.data.get("radio")
        fits = self._radio_fits(isinstance(radio, dict) and "shaped" in radio and site_chosen(radio, wanted(
            getattr(self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None) or {})))
        if not fits:
            return lines
        positions = self._model.scanner_positions_m() if self._model else {}
        return {src: {"n": f["n"], "rssi_1m": f["rssi_1m"], "r_squared": f["r_squared"], "point_count": f["points"],
                      "units": "m", "scanner_name": src} for src, f in fits.items() if src in positions}

    def path_loss_by_source(self, shaped: bool = False) -> dict[str, dict]:
        """Physical per-scanner path-loss parameters from metre-space fits.

        Reads the fits stored per source by compute_model() and returns
        {source: {"rssi_1m": float, "n": float, "points": int}} for
        metre-unit fits with >= 5 points and sane values
        (rssi_1m in [-90, -30] dBm, n in [1.5, 4.5]).
        Consumed by the presence coordinator for distance conversion.
        Where the house's own test chose the radio model (or none), that. shaped: positions solve with the house's
        shape (house_shape.py, the coordinator's), so the model made with it (_radio_fits).
        """
        fits = self._radio_fits(shaped)
        if fits is not None:
            out = {src: {"rssi_1m": f["rssi_1m"], "n": f["n"], "points": f["points"]} for src, f in fits.items()}
            # A placed receiver the model has no reading of yet is read at the house's usual strength too, as the
            # model's test reads it (radio_model.fits): beside the others at the settings' own number it sat a house's
            # whole difference nearer or farther.
            from .house_shape import made_with  # noqa: PLC0415
            house = made_with(self.data.get("radio"), shaped).get("house")
            if out and isinstance(house, (int, float)):
                n0 = self._default_n()
                for src in (self._model.scanner_positions_m() if self._model else {}):
                    if src not in out and src not in self.excluded_sources():
                        out[src] = {"rssi_1m": round(float(house), 1), "n": n0, "points": 0}
            return out
        out: dict[str, dict] = {}
        path_loss = (self.data.get("model") or {}).get("path_loss") or {}
        for src, fit in path_loss.items():
            if not isinstance(fit, dict) or fit.get("units") != "m":
                continue
            try:
                rssi_1m = float(fit["rssi_1m"])
                n = float(fit["n"])
                points = int(fit.get("point_count", 0))
            except (KeyError, TypeError, ValueError):
                continue
            if points < 5:
                continue
            if not (-90.0 <= rssi_1m <= -30.0):
                continue
            if not (1.5 <= n <= 4.5):
                continue
            out[src] = {"rssi_1m": rssi_1m, "n": n, "points": points}
        return out

    def _default_n(self) -> float:
        """The settings' own path-loss exponent (the solver's for a receiver with no fit)."""
        from .const import DEFAULT_PATH_LOSS_EXP  # noqa: PLC0415
        try:
            st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            return float(((st.data if st else {}) or {}).get("path_loss_exp", DEFAULT_PATH_LOSS_EXP))
        except Exception:
            _quiet_error("calibration_store:default_n")
            return float(DEFAULT_PATH_LOSS_EXP)

    # ── Excluded scanners (issue #59) ─────────────────────────────────────────

    def excluded_sources(self) -> frozenset[str]:
        """Sources masked out of matching, read live from settings.

        The union of the three ways a source can be masked: explicitly
        excluded (issue #59), marked Lost, or Disabled. Those last two were
        already filtered at ingestion but never from the stored side of
        matching, so they leaked back in through the k-NN penalty and the
        forest's feature columns — folding them in here gives all three the
        same complete treatment.

        Read here rather than passed in by callers so no call site can forget
        it and silently keep a masked scanner in the maths.
        """
        try:
            _st = self.hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            d = (_st.data if _st else {}) or {}
            from .presence_rules import excluded_sources  # noqa: PLC0415

            out = set(excluded_sources(d))
            return frozenset(out)
        except Exception:
            _quiet_error("calibration_store:excluded_sources")
            return frozenset()

    @staticmethod
    def _readings_to_map(pt: dict[str, Any], excluded: frozenset[str]) -> dict[str, float]:
        """A stored point's fingerprint with masked sources removed.

        The mask MUST be applied to the stored side as well as the live query.
        The distance metric charges a penalty per scanner present on one side
        and missing from the other, so dropping a source from the live vector
        alone would penalise exactly those fingerprints that recorded it —
        i.e. every point near the excluded scanner — and bias matching away
        from that area. Stored data is never modified: this filters a copy.
        """
        return {
            r["source"]: r["mean_rssi"]
            for r in pt.get("scanner_readings", [])
            if r["source"] not in excluded
        }

    # ── k-NN fingerprint matching ──────────────────────────────────────────────

    def point_floors(self) -> frozenset[str]:
        """The floors calibration points are on. Kept until the points change."""
        pts = self.data.get("points") or []
        key = (getattr(self, "_rf_changes", 0), id(pts), len(pts))
        kept = getattr(self, "_floors_kept", None)
        if kept is None or kept[0] != key:
            kept = self._floors_kept = (key, frozenset(str(p["floor_id"]) for p in pts if p.get("floor_id")))
        return kept[1]

    def match_points(self) -> list[dict[str, Any]]:
        """What a fingerprint is matched against: the points, a pinned beacon's copies of one spot as one
        (radio_model.merged): fifty of them filled every one of the k places by themselves. Kept until the points
        change."""
        pts = self.data.get("points") or []
        key = (getattr(self, "_rf_changes", 0), id(pts), len(pts))
        kept = getattr(self, "_match_kept", None)
        if kept is None or kept[0] != key:
            kept = self._match_kept = (key, self.match_view(pts))
        return kept[1]

    def receivers_at(self) -> dict[str, tuple]:
        """Each placed receiver as contact() reads it (receiver_at)."""
        positions = self._model.scanner_positions_m() if getattr(self, "_model", None) is not None else {}
        return {s: a for s, p in positions.items() if (a := receiver_at(p)) is not None}

    def _contact_kept(self, pts: list[dict[str, Any]]) -> dict[int, frozenset[str]]:
        """_contact_mask over the match view, kept until the view or the receivers' places change. Kept by the list
        itself (held here, so its id is never another list's), its length and the places."""
        ats = self.receivers_at()
        key = (len(pts), repr(sorted(ats.items())))
        kept = getattr(self, "_contact_was", None)
        if kept is None or kept[0] is not pts or kept[1] != key:
            kept = self._contact_was = (pts, key, _contact_mask(pts, ats))
        return kept[2]

    @staticmethod
    def match_view(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Points as the fingerprint match takes them: a pinned beacon's automatic copies of one spot as one, every
        other point a vote of its own (radio_model.merged). The one way to it: the live match and anything that tries
        a change in memory (the Cleanup card's before and after) match against the same view."""
        from .radio_model import merged  # noqa: PLC0415
        return merged(points, copies_only=True)

    @staticmethod
    def match_distance(query_rssi: dict[str, float], fp: dict[str, float]) -> tuple[float, int] | None:
        """(how far a point's fingerprint is from the query, the scanners they share), or None sharing none."""
        shared = set(query_rssi.keys()) & set(fp.keys())
        if not shared:
            return None
        # TX-invariance: mean-centre both vectors over THIS point's shared
        # scanner set before comparing. A tag whose TX power differs from
        # the calibration device is offset by a near-constant on every
        # scanner; centering removes that offset and compares RSSI *shape*.
        # Centering must be per-point over its own shared set — a global
        # mean would be corrupted by scanners missing from the point.
        q_mean = sum(query_rssi[s] for s in shared) / len(shared)
        p_mean = sum(fp[s] for s in shared) / len(shared)
        sq_sum = sum(
            ((query_rssi[s] - q_mean) - (fp[s] - p_mean)) ** 2 for s in shared
        )
        # Missing-scanner penalty stays ABSOLUTE (see constant docstring);
        # normalising over the scanner UNION keeps this a per-scanner mean
        # squared error.  The penalty is SYMMETRIC: scanners the query has
        # that the point lacks AND scanners the point has that the query
        # lacks both count — otherwise a sparse 2-scanner query matches
        # rich fingerprints cheaply with inflated confidence.
        missing = max(0, len(query_rssi) - len(shared)) + max(0, len(fp) - len(shared))
        return (sq_sum + missing * MISSING_SCANNER_PENALTY_DB ** 2) / (len(shared) + missing), len(shared)

    def knn_locate(
        self,
        query_rssi: dict[str, float],
        map_id: str | None = None,
        k: int = KNN_K,
        points: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """
        Estimate position using k-NN fingerprint matching.

        query_rssi: {source: mean_rssi} for the device being located.
        Returns weighted centroid of top-k nearest calibration points.
        Distance is a mean-centered (TX-invariant) per-scanner MSE over the
        shared scanner set, plus an absolute penalty per missing scanner.

        Phase 3: when enough points have x_m/y_m, operates in metre space
        (no map_id filtering needed — metres are map-independent).
        points: matched against these instead of the stored ones (the Cleanup
        card's before/after check: a change tried in memory, nothing written).
        """
        pts = points if points is not None else self.match_points()

        # Metres only, and therefore map-independent: every point lives in
        # one coordinate space, so there is nothing to filter by photo.
        work_pts = [p for p in pts if p.get("x_m") is not None]

        if not work_pts or not query_rssi:
            return None

        # Symmetric mask: excluded sources leave BOTH the live vector and the
        # stored fingerprints before any distance is computed (issue #59).
        _excluded = self.excluded_sources()
        if _excluded:
            query_rssi = {s: v for s, v in query_rssi.items() if s not in _excluded}
            if not query_rssi:
                return None

        # A point's reading taken right at its receiver (contact()) leaves that point's comparison on BOTH sides, as a
        # masked receiver does: left in, a phone near the receiver matched the point worse; left out of the point
        # alone, the missing-receiver penalty pushed it away from the receiver all the same.
        held = _contact_mask(pts, self.receivers_at()) if points is not None else self._contact_kept(pts)
        scored: list[tuple[float, int, dict[str, Any]]] = []
        for pt in work_pts:
            fp = self._readings_to_map(pt, _excluded)
            h = held.get(id(pt))
            if h:
                near = CalibrationStore.match_distance({s: v for s, v in query_rssi.items() if s not in h},
                                                       {s: v for s, v in fp.items() if s not in h})
            else:
                near = CalibrationStore.match_distance(query_rssi, fp)
            if near is not None:
                scored.append((near[0], near[1], pt))

        if not scored:
            return None

        scored.sort(key=lambda t: t[0])
        top_k = scored[: k]

        if True:
            # ── Metre-space centroid ──────────────────────────────────────
            # All points share one coordinate space; group by floor_id.
            floor_weights: dict[str, float] = {}
            for dist_sq, _n_shared, pt in top_k:
                pw = float(pt.get("weight") or 1.0)
                w = pw / (math.sqrt(dist_sq) + 1e-3)
                fl = pt.get("floor_id", "")
                if fl:
                    floor_weights[fl] = floor_weights.get(fl, 0.0) + w
            best_floor = max(floor_weights, key=lambda f: floor_weights[f]) if floor_weights else ""

            total_w = 0.0
            wx_m, wy_m = 0.0, 0.0
            for dist_sq, _n_shared, pt in top_k:
                if best_floor and pt.get("floor_id", "") != best_floor:
                    continue
                pw = float(pt.get("weight") or 1.0)
                w = pw / (math.sqrt(dist_sq) + 1e-3)
                wx_m += w * float(pt["x_m"])
                wy_m += w * float(pt["y_m"])
                total_w += w

            if total_w < 1e-10:
                return None

            rx_m = wx_m / total_w
            ry_m = wy_m / total_w

        # Confidence — computed from RSSI space.
        # scored[0][0] is already the per-scanner mean squared error; coverage
        # counts the best point's OWN shared scanners, not the top-k union.
        _mean_sq = scored[0][0]
        _shared_total = max(scored[0][1], 1)
        # Reference variance for the RSSI-space confidence curve: confidence
        # drops to 50% once mean_sq (per-scanner mean squared error, in dB²)
        # reaches 25, i.e. roughly 5 dB RMS deviation per scanner.
        _REF_VARIANCE = 25.0
        _conf_rssi = 1.0 / (1.0 + _mean_sq / _REF_VARIANCE)
        _conf_coverage = min(_shared_total, 4) / 4.0
        confidence = round(_conf_rssi * _conf_coverage, 3)

        # Room: weighted vote over the top-k (restricted to the winning floor
        # in metre mode, matching the position centroid).  The single nearest
        # sample's label is high-variance — one noisy point must not decide
        # the room while five decide the position.
        room_w: dict[str, float] = {}
        for dist_sq, _n_shared, pt in top_k:
            if best_floor and pt.get("floor_id", "") != best_floor:
                continue
            _rm = str(pt.get("room") or "")
            if not _rm:
                continue
            pw = float(pt.get("weight") or 1.0)
            # 1 dB noise floor on the vote weight — RSSI noise makes chance
            # near-exact matches common, and with the position epsilon (1e-3)
            # a single dist≈0 point would outvote k-1 agreeing neighbours,
            # degenerating the vote back to 1-NN.
            room_w[_rm] = room_w.get(_rm, 0.0) + pw / (math.sqrt(dist_sq) + 1.0)
        nearest_room = (
            max(room_w, key=lambda r: room_w[r]) if room_w
            else str(scored[0][2].get("room", ""))
        )
        # Normalise the vote to fractions — the "why this room" breakdown
        # (gap #2, best-in-class roadmap). room_w already IS the evidence
        # behind nearest_room; this just makes the runner-up rooms visible
        # instead of discarding them the moment argmax picks a winner.
        _room_w_total = sum(room_w.values())
        room_scores = (
            {r: round(w / _room_w_total, 3) for r, w in room_w.items()}
            if _room_w_total > 0 else {}
        )

        if rx_m is None:
            return None
        return {
            "x_m": round(rx_m, 3),
            "y_m": round(ry_m, 3),
            "floor_id": best_floor,
            "confidence": confidence,
            "nearest_room": nearest_room,
            "room_scores": room_scores,
            "k_used": len(top_k),
            "shared_scanners": _shared_total,
        }

    # ── Random Forest positioning ─────────────────────────────────────────────

    def rf_locate(
        self,
        query_rssi: dict[str, float],
        map_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Random Forest positioning — same return shape as knn_locate()."""
        if not self._rf.is_trained:
            return None
        result = self._rf.predict(query_rssi, map_id=map_id)
        # Phase 3: if RF trained in metres, derive map fracs for UI
        if result and self._rf._use_metres and self._model and result.get("x_m") is not None:
            best_map = result.get("map_id", "")
            if best_map:
                fracs = self._model.metres_to_map_frac(float(result["x_m"]), float(result["y_m"]), best_map)
                if fracs:
                    result["x_frac"] = round(fracs[0], 4)
                    result["y_frac"] = round(fracs[1], 4)
        return result

    async def _async_train_rf(self) -> None:
        """Retrain RF from current calibration points (runs in executor).

        Awaited only where a training was asked for (calibration_retrain_rf)
        and by the background training; everything else calls
        rf_points_changed()."""
        seen = self._rf_changes
        rf = RandomForestLocator()
        pts = list(self.data.get("points", []))
        # Metres only — a point with no real-world position is a fingerprint,
        # not something to regress a position from.
        metre_pts = [p for p in pts if p.get("x_m") is not None] if len(pts) >= 4 else []
        if len(metre_pts) >= 4:
            await self.hass.async_add_executor_job(
                rf.train, distance_points(metre_pts, self.receivers_at()), self.excluded_sources()
            )
        # Two trainings can overlap (the retrain button during a background
        # one): an older one finishing last does not replace a newer one.
        if seen >= self._rf_trained_at:
            self._rf, self._rf_trained_at = rf, seen

    @property
    def rf_trained(self) -> bool:
        return self._rf.is_trained

    @property
    def rf_stale(self) -> bool:
        """The points or the scanners left out changed since the forest was
        trained (or it never was)."""
        return self._rf_trained_at != self._rf_changes

    @property
    def rf_training(self) -> bool:
        return self._rf_task is not None and not self._rf_task.done()

    @property
    def rf_state(self) -> str:
        """For the panel: "not_used" (the setting is k-NN), "training",
        "ready", or "not_trained" (too few points with a position)."""
        if self._active_algorithm() != "rf":
            return "not_used"
        if self.rf_training:
            return "training"
        return "ready" if self.rf_trained else "not_trained"

    def rf_points_changed(self) -> None:
        """What the forest learns from changed: the points, or the scanners
        left out. It is out of date now; it trains again (in the background)
        only when the setting uses it."""
        self._rf_changes += 1
        if self._active_algorithm() == "rf":
            self._rf_train_soon()

    def rf_train_if_used(self) -> None:
        """At start-up, and when the setting is switched to "rf": train in the
        background if the setting uses the forest and it is out of date. The
        coordinator matches calibration points (k-NN) until it is trained."""
        if self._active_algorithm() == "rf" and self.rf_stale:
            self._rf_train_soon()

    def _rf_train_soon(self) -> None:
        # One training at a time: one already running sees the change when it
        # finishes and trains once more (_async_rf_background's loop), so
        # however many points arrive meanwhile there is at most one queued.
        if not self.rf_training:
            self._rf_task = self.hass.async_create_background_task(
                self._async_rf_background(), "padspan_ha forest training")

    async def _async_rf_background(self) -> None:
        try:
            # Let the change that asked finish first: the presence poll trims
            # the auto points right after it adds one.
            await asyncio.sleep(0)
            while self.rf_stale and self._active_algorithm() == "rf":
                await self._async_train_rf()
        except Exception as err:  # noqa: BLE001 - logged; positioning keeps k-NN
            _quiet_error("calibration_store:rf_background")
            _LOGGER.debug("Random Forest training failed: %s", err)

    async def async_rf_settled(self) -> None:
        """With the "rf" setting: wait for the background training, and the
        one queued after it. Shielded: whoever waits being cancelled does not
        stop the training."""
        if self.rf_training and self._active_algorithm() == "rf":
            await asyncio.shield(self._rf_task)

    # ── Leave-one-out accuracy estimate ───────────────────────────────────────

    def loo_accuracy(
        self, map_id: str | None = None, algorithm: str = "knn"
    ) -> dict[str, Any] | None:
        """
        Leave-one-out cross-validation accuracy for the given algorithm.

        algorithm="knn" (default): true LOO against the k-NN metric.
        algorithm="rf": out-of-bag validation against the trained forest
        (see _rf_oob_accuracy) — retraining per held-out point would be
        O(n) full forest trains.

        Reported in metres, always. Accuracy used to be measured in fractions
        of a floor plan image, which is anisotropic on any non-square plan (a
        0.05 error across is not the same distance as 0.05 down) and cannot be
        compared between maps of different scale. A point without metre
        coordinates has no measurable error, so it is skipped, and when too
        few remain the metric is absent rather than estimated.
        """
        if algorithm == "rf":
            return self._rf_oob_accuracy(map_id)
        prep = self._loo_inputs(map_id)
        if prep is None:
            return None
        cache_key, rows, fps, keysets, held = prep
        cache = self._loo_cache_dict()
        if cache_key in cache:
            return copy.deepcopy(cache[cache_key])
        return self._loo_keep(cache_key, _loo_knn(rows, fps, keysets, held))

    async def async_loo_accuracy(
        self, map_id: str | None = None, algorithm: str = "knn"
    ) -> dict[str, Any] | None:
        """loo_accuracy, with the k-NN comparison of every point with every
        other done in the executor, not on Home Assistant's event loop (1-8 s
        at 500-1,000 points). What it compares is copied here first, so the
        job reads nothing the event loop can change under it; the answer is
        kept here too, where loo_accuracy finds it."""
        if algorithm == "rf":
            return self._rf_oob_accuracy(map_id)
        prep = self._loo_inputs(map_id)
        if prep is None:
            return None
        cache_key, rows, fps, keysets, held = prep
        cache = self._loo_cache_dict()
        if cache_key in cache:
            return copy.deepcopy(cache[cache_key])
        result = await self.hass.async_add_executor_job(_loo_knn, rows, fps, keysets, held)
        return self._loo_keep(cache_key, result)

    async def async_prepare_model(self) -> None:
        """Work out, in the executor, the leave-one-out answers compute_model
        asks for (each plan's and the whole house's), so that compute_model,
        run on the event loop next, finds them kept."""
        if self._active_algorithm() != "knn":
            return
        pts = self.data.get("points", [])
        for mid in list({p["map_id"] for p in pts if p.get("map_id")}) + [None]:
            await self.async_loo_accuracy(mid)

    def _loo_cache_dict(self) -> dict[bytes, Any]:
        # The answers already worked out: the same points give the same answer.
        return self.__dict__.setdefault("_loo_cache", {})

    def _loo_keep(self, cache_key: bytes, result: dict[str, Any] | None) -> dict[str, Any] | None:
        cache = self._loo_cache_dict()
        # A few answers at most: the whole house's and each plan's.
        while len(cache) >= _LOO_CACHE_MAX:
            cache.pop(next(iter(cache)))
        cache[cache_key] = copy.deepcopy(result)
        return result

    def _loo_inputs(self, map_id: str | None) -> tuple | None:
        """What the k-NN leave-one-out compares, copied: each placed point's
        position, room and weight as stored, its fingerprint and scanner set
        (masked scanners out: this estimate is only meaningful if it measures
        the estimator actually deployed), and the key its answer is kept by.
        None when there are too few points for an answer."""
        pts = self.data.get("points", [])
        if map_id:
            pts = [p for p in pts if p.get("map_id") == map_id]
        # Only points the fabric can place have a distance error at all.
        pts = [p for p in pts if p.get("x_m") is not None and p.get("y_m") is not None]
        if len(pts) < KNN_K + 1:
            return None
        _loo_excluded = self.excluded_sources()
        # Each point's fingerprint and scanner set, made once: every point is
        # compared with every other, and making them again for each pair was
        # most of the work (P² dicts and sets for P points).
        fps = [self._readings_to_map(p, _loo_excluded) for p in pts]
        keysets = [set(fp.keys()) for fp in fps]
        rows = [(p["x_m"], p["y_m"], p.get("room"), p.get("weight")) for p in pts]
        # Each point's contact readings (contact()), left out of its comparison on both sides as knn_locate does.
        mask = _contact_mask(pts, self.receivers_at())
        held = [mask.get(id(p), frozenset()) for p in pts]
        return _loo_cache_key(pts, fps, held), rows, fps, keysets, held
    def _rf_oob_accuracy(self, map_id: str | None = None) -> dict[str, Any] | None:
        """Out-of-bag validation accuracy for the trained Random Forest.

        True LOO would retrain the whole forest once per held-out point —
        O(n) full trains, far too slow for large calibration sets. Instead
        each training point is predicted using only the trees whose bootstrap
        sample (tree.sample_idx) excluded it: the standard OOB error estimate,
        statistically close to LOO, at the cost of plain predictions only
        (~45% of trees are out-of-bag per point at sample_frac=0.8).
        Returns the same shape as the knn path (algorithm="rf",
        validation="oob").
        """
        rf = self._rf
        if not rf.is_trained or not rf._points:
            return None
        src_idx = {s: i for i, s in enumerate(rf._sources)}
        n_feat = len(rf._sources)
        if n_feat == 0:
            return None
        x_inbag = [set(t.sample_idx) for t in rf._x_trees]
        y_inbag = [set(t.sample_idx) for t in rf._y_trees]

        errors: list[float] = []
        errors_m: list[float] = []
        room_pairs: list[tuple[str, str]] = []
        for i, pt in enumerate(rf._points):
            if map_id and pt.get("map_id") != map_id:
                continue
            row = [MISSING_RSSI] * n_feat
            heard = False
            for r in pt.get("scanner_readings", []):
                s = r.get("source", "")
                if s in src_idx:
                    row[src_idx[s]] = float(r.get("mean_rssi", MISSING_RSSI))
                    heard = True
            if not heard:
                continue
            x_oob = [(t, bag) for t, bag in zip(rf._x_trees, x_inbag) if i not in bag]
            y_oob = [(t, bag) for t, bag in zip(rf._y_trees, y_inbag) if i not in bag]
            if len(x_oob) < 3 or len(y_oob) < 3:
                continue  # in-bag for nearly every tree — no honest estimate
            pred_x = sum(t.predict(row) for t, _ in x_oob) / len(x_oob)
            pred_y = sum(t.predict(row) for t, _ in y_oob) / len(y_oob)
            err_m = math.sqrt(
                (pred_x - float(pt["x_m"])) ** 2 + (pred_y - float(pt["y_m"])) ** 2
            )
            errors_m.append(err_m)

            # Room confusion (gap #12): same leaf-majority vote as
            # RandomForestLocator.predict's room_scores, restricted to the
            # trees that are honestly out-of-bag for this point — an in-bag
            # tree has already memorised this point's own room label.
            true_room = str(pt.get("room") or "")
            if true_room:
                room_votes: dict[str, int] = {}
                for t, _bag in x_oob + y_oob:
                    leaf = t.predict_leaf(row)
                    if not leaf:
                        continue
                    for idx in leaf.indices:
                        orig = t.sample_idx[idx]
                        if orig < len(rf._points):
                            rm = str(rf._points[orig].get("room") or "")
                            if rm:
                                room_votes[rm] = room_votes.get(rm, 0) + 1
                if room_votes:
                    pred_room = max(room_votes, key=lambda r: room_votes[r])
                    room_pairs.append((true_room, pred_room))

        if not errors_m:
            return None
        errors_m.sort()
        result: dict[str, Any] = {
            "algorithm": "rf",
            "validation": "oob",
            "mean_error_m": round(_mean(errors_m), 3),
            "median_error_m": round(errors_m[len(errors_m) // 2], 3),
            "max_error_m": round(errors_m[-1], 3),
            "point_count": len(errors_m),
        }
        if room_pairs:
            result["room_confusion"] = _summarize_room_confusion(room_pairs)
        return result

    def _active_algorithm(self) -> str:
        """Active positioning algorithm from settings ('knn' | 'rf')."""
        try:
            settings = (self.hass.data.get(DOMAIN) or {}).get(DATA_SETTINGS)
            algo = str(
                (getattr(settings, "data", None) or {}).get("positioning_algorithm")
                or "knn"
            )
        except Exception:
            _quiet_error("calibration_store:active_algorithm")
            return "knn"
        return algo if algo in ("knn", "rf") else "knn"

    # ── Full model computation ────────────────────────────────────────────────

    def compute_model(
        self,
        maps_data: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Compute and cache full model statistics.

        maps_data: optional list of map dicts (from MapsStore) so scanner positions
                   can be resolved from map.receivers for path-loss fitting.
        """
        pts = self.data.get("points", [])
        map_ids = list({p["map_id"] for p in pts if p.get("map_id")})
        # Validate the algorithm actually in use (P0-12.4) — the UI reads
        # loo_accuracy from this model, so it must not report k-NN accuracy
        # while positioning_algorithm='rf'.
        algo = self._active_algorithm()
        # A forest trained before the points last changed (still training, or
        # never trained since) would report the old points' accuracy as
        # today's: none is reported until it is up to date.
        rf_out_of_date = algo == "rf" and self.rf_stale

        # Per-map coverage
        coverage_by_map: dict[str, Any] = {}
        for mid in map_ids:
            cov = self.compute_coverage(mid)
            loo = None if rf_out_of_date else self.loo_accuracy(mid, algorithm=algo)
            coverage_by_map[mid] = {**cov, "loo_accuracy": loo}

        # Aggregate scanner stats
        scanner_stats: dict[str, dict[str, Any]] = {}
        for pt in pts:
            for r in pt.get("scanner_readings", []):
                src = r.get("source", "")
                if src not in scanner_stats:
                    scanner_stats[src] = {
                        "name": r.get("name", src),
                        "rssi_samples": [],
                        "point_count": 0,
                    }
                scanner_stats[src]["rssi_samples"].extend(r.get("rssi_samples", []))
                scanner_stats[src]["point_count"] += 1

        for src, st in scanner_stats.items():
            samples = st.pop("rssi_samples")
            st["mean_rssi"] = round(_mean(samples), 1) if samples else None
            st["std_rssi"] = round(_std(samples), 2) if samples else None

        # What positions use: these lines, or the radio model where the house's
        # own test chose it (fabric_refresh.py).
        path_loss = self.path_loss_shown(self.path_loss_lines())

        # Global LOO accuracy (for the active algorithm)
        global_loo = None if rf_out_of_date else self.loo_accuracy(algorithm=algo)

        model = {
            "point_count": len(pts),
            "scanner_count": len(scanner_stats),
            "map_count": len(map_ids),
            "coverage_by_map": coverage_by_map,
            "scanner_stats": scanner_stats,
            "path_loss": path_loss,
            "loo_accuracy": global_loo,
            "last_computed": _now_iso(),
        }
        self.data["model"] = model
        return model

    # ── Beacon profiling (grouped by model) ────────────────────────────────

    def compute_beacon_profiles(
        self,
        snapshot_objects: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Compute per-beacon signal profiles from calibration data, then group
        by model so new beacons of the same type inherit sensible defaults.

        snapshot_objects: list of beacon dicts from live snapshot, used to
        derive model_key for each device_id.  Each object should have:
          - address / canonical_id / ibeacon key  (matched to device_id)
          - company_name, device_type, ibeacon_uuid, tx_power, ble_name, kind

        Returns {beacons: [...], models: {...}, scanner_names: {...}}.
        """
        pts = self.data.get("points", [])
        if not pts:
            return {"beacons": [], "models": {}, "scanner_names": {}}

        # ── Build device_id → snapshot object lookup ──
        obj_by_did: dict[str, dict[str, Any]] = {}
        if snapshot_objects:
            for obj in snapshot_objects:
                for key_field in ("address", "canonical_id", "entity_id"):
                    val = obj.get(key_field)
                    if val:
                        obj_by_did[val] = obj
                # iBeacon compound key
                uuid = obj.get("ibeacon_uuid")
                if uuid:
                    major = obj.get("ibeacon_major", 0)
                    minor = obj.get("ibeacon_minor", 0)
                    ib_key = f"ibeacon:{uuid}:{major}:{minor}"
                    obj_by_did[ib_key] = obj

        # ── Derive model_key from snapshot object ──
        def _model_key(obj: dict[str, Any] | None) -> str:
            if not obj:
                return "unknown"
            kind = obj.get("kind", "")
            uuid = obj.get("ibeacon_uuid", "")
            company = obj.get("company_name", "")
            dtype = obj.get("device_type", "")
            ble_name = obj.get("ble_name") or obj.get("name") or ""
            # iBeacon: group by UUID prefix (first 8 chars = product line)
            if uuid:
                prefix = uuid[:8].lower()
                return f"ibeacon:{prefix}"
            # Apple continuity subtypes
            if company and dtype:
                return f"{company}:{dtype}".lower()
            # Service-based (Eddystone, Tile, etc.)
            svc = obj.get("service_names") or []
            if svc:
                return f"{company or 'ble'}:{svc[0]}".lower()
            # BLE name prefix (e.g. "iTAG", "NUT", "FSC-BP103")
            if ble_name:
                # Use first word of BLE name as model group
                prefix = ble_name.split()[0].split("-")[0][:16]
                if company:
                    return f"{company}:{prefix}".lower()
                return f"ble:{prefix}".lower()
            if company:
                return company.lower()
            return "unknown"

        # ── Group calibration points by device_id ──
        by_dev: dict[str, list[dict]] = {}
        for p in pts:
            did = p.get("device_id", "")
            if did:
                by_dev.setdefault(did, []).append(p)

        # ── Collect all scanner names ──
        scanner_names: dict[str, str] = {}
        for p in pts:
            for r in p.get("scanner_readings", []):
                src = r.get("source", "")
                if src and src not in scanner_names:
                    scanner_names[src] = r.get("name", src)

        # ── Per-beacon profile ──
        beacons: list[dict[str, Any]] = []
        for did, dev_pts in by_dev.items():
            obj = obj_by_did.get(did)
            all_rssi: list[float] = []
            all_std: list[float] = []
            scanner_reach: list[int] = []   # scanners reached per point
            scanner_rssi: dict[str, list[float]] = {}  # per-scanner RSSI

            for p in dev_pts:
                readings = p.get("scanner_readings", [])
                scanner_reach.append(len(readings))
                for r in readings:
                    src = r.get("source", "")
                    mean = r.get("mean_rssi")
                    std = r.get("std_rssi", 0.0)
                    if mean is not None:
                        all_rssi.append(mean)
                        all_std.append(std)
                        scanner_rssi.setdefault(src, []).append(mean)

            # Coverage: unique map cells touched (10×10 grid)
            cells_hit: set[tuple[str, int, int]] = set()
            for p in dev_pts:
                mid = p.get("map_id", "")
                cx = int(p.get("x_frac", 0.5) * GRID_N)
                cy = int(p.get("y_frac", 0.5) * GRID_N)
                cells_hit.add((mid, min(cx, GRID_N - 1), min(cy, GRID_N - 1)))

            # Multi-radio points (>= 2 scanners)
            multi_radio_pts = sum(1 for n in scanner_reach if n >= 2)

            tx = None
            if obj and obj.get("tx_power") is not None:
                try:
                    tx = int(obj["tx_power"])
                except (ValueError, TypeError):
                    pass

            label = ""
            if obj:
                label = obj.get("label") or obj.get("name") or obj.get("ble_name") or ""

            profile = {
                "device_id": did,
                "label": label,
                "model_key": _model_key(obj),
                "kind": (obj or {}).get("kind", ""),
                "cal_points": len(dev_pts),
                "scanners_total": len(scanner_rssi),
                "avg_scanner_reach": round(_mean(scanner_reach), 1),
                "multi_radio_pct": round(multi_radio_pts / len(dev_pts), 2) if dev_pts else 0,
                "avg_rssi": round(_mean(all_rssi), 1) if all_rssi else None,
                "avg_std": round(_mean(all_std), 2) if all_std else None,
                "grid_cells_hit": len(cells_hit),
                "tx_power": tx,
                "per_scanner": {
                    src: {
                        "mean_rssi": round(_mean(vals), 1),
                        "std_rssi": round(_std(vals), 2),
                        "point_count": len(vals),
                    }
                    for src, vals in scanner_rssi.items()
                },
            }
            beacons.append(profile)

        # ── Aggregate by model ──
        model_groups: dict[str, list[dict]] = {}
        for b in beacons:
            mk = b["model_key"]
            model_groups.setdefault(mk, []).append(b)

        models: dict[str, dict[str, Any]] = {}
        for mk, group in model_groups.items():
            rssi_vals = [b["avg_rssi"] for b in group if b["avg_rssi"] is not None]
            std_vals = [b["avg_std"] for b in group if b["avg_std"] is not None]
            reach_vals = [b["avg_scanner_reach"] for b in group]
            multi_vals = [b["multi_radio_pct"] for b in group]
            tx_vals = [b["tx_power"] for b in group if b["tx_power"] is not None]
            models[mk] = {
                "beacon_count": len(group),
                "total_cal_points": sum(b["cal_points"] for b in group),
                "default_avg_rssi": round(_mean(rssi_vals), 1) if rssi_vals else None,
                "default_avg_std": round(_mean(std_vals), 2) if std_vals else None,
                "default_scanner_reach": round(_mean(reach_vals), 1) if reach_vals else None,
                "default_multi_radio_pct": round(_mean(multi_vals), 2) if multi_vals else None,
                "default_tx_power": round(_mean(tx_vals)) if tx_vals else None,
                "device_ids": [b["device_id"] for b in group],
            }

        return {
            "beacons": sorted(beacons, key=lambda b: b["cal_points"], reverse=True),
            "models": models,
            "scanner_names": scanner_names,
        }


def _loo_knn(rows: list[tuple], fps: list[dict[str, float]], keysets: list[set[str]],
             held: list[frozenset[str]] | None = None) -> dict[str, Any] | None:
    """The k-NN leave-one-out over what CalibrationStore._loo_inputs copied:
    rows[i] = (x_m, y_m, room, weight) as stored, fps[i] its fingerprint,
    keysets[i] its scanners, held[i] its contact readings (left out of a
    comparison with it on both sides, as knn_locate does, and of its own query
    when it is the point left out). Reads nothing else,
    so it can run in the executor."""
    errors_m: list[float] = []
    room_pairs: list[tuple[str, str]] = []
    for i, pt in enumerate(rows):
        query: dict[str, float] = fps[i]
        qkeys = keysets[i]
        if held and held[i]:
            # The point left out is placed by distance, as a phone is: its own contact readings leave its query too
            # (heldout's test spots the same; the week's review, 2026-12-22).
            query = {s: v for s, v in query.items() if s not in held[i]}
            qkeys = qkeys - held[i]
        if not query:
            continue

        scored: list[tuple[float, int]] = []
        for j in range(len(rows)):
            if j == i:
                continue
            fp = fps[j]
            shared = qkeys & keysets[j]
            hj = held[j] if held else None
            if hj:
                shared = shared - hj
            if not shared:
                continue
            # Same metric as knn_locate: per-point mean-centered
            # (TX-invariant) MSE + absolute missing-scanner penalty,
            # so validation measures the deployed estimator. (Lists, not
            # generators, inside sum(): the same additions in the same
            # order, so the same numbers, faster.)
            q_mean = sum([query[s] for s in shared]) / len(shared)
            p_mean = sum([fp[s] for s in shared]) / len(shared)
            sq_sum = sum([
                ((query[s] - q_mean) - (fp[s] - p_mean)) ** 2 for s in shared
            ])
            missing = max(0, (len(qkeys - hj) if hj else len(query)) - len(shared))
            dist_sq = (sq_sum + missing * MISSING_SCANNER_PENALTY_DB ** 2) / (
                len(shared) + missing
            )
            scored.append((dist_sq, j))

        if not scored:
            continue
        scored.sort(key=lambda t: t[0])
        top_k = scored[: KNN_K]
        total_w_m, wx_m, wy_m = 0.0, 0.0, 0.0
        for dist_sq, j in top_k:
            w = 1.0 / (math.sqrt(dist_sq) + 1e-3)
            wx_m += w * float(rows[j][0])
            wy_m += w * float(rows[j][1])
            total_w_m += w

        if total_w_m < 1e-10:
            continue
        pred_xm = wx_m / total_w_m
        pred_ym = wy_m / total_w_m
        errors_m.append(math.sqrt(
            (pred_xm - float(pt[0])) ** 2 + (pred_ym - float(pt[1])) ** 2
        ))

        # Room confusion (gap #12): same weighted vote as knn_locate's
        # room_scores, reusing the SAME top_k neighbours already scored
        # for position — an unlabeled held-out point has no ground truth
        # to score against, so it is skipped here without affecting the
        # position-error metric above.
        true_room = str(pt[2] or "")
        if true_room:
            room_w: dict[str, float] = {}
            for dist_sq, j in top_k:
                rm = str(rows[j][2] or "")
                if not rm:
                    continue
                pw = float(rows[j][3] or 1.0)
                room_w[rm] = room_w.get(rm, 0.0) + pw / (math.sqrt(dist_sq) + 1.0)
            if room_w:
                pred_room = max(room_w, key=lambda r: room_w[r])
                room_pairs.append((true_room, pred_room))

    if not errors_m:
        return None
    errors_m.sort()
    result: dict[str, Any] = {
        "algorithm": "knn",
        "mean_error_m": round(_mean(errors_m), 3),
        "median_error_m": round(errors_m[len(errors_m) // 2], 3),
        "max_error_m": round(errors_m[-1], 3),
        "point_count": len(errors_m),
    }
    if room_pairs:
        result["room_confusion"] = _summarize_room_confusion(room_pairs)
    return result


async def _async_once_steps(hass: HomeAssistant, cal_store: CalibrationStore) -> None:
    """The once-steps of the house's calibration, with the points as read: "Walk a room" on by default, once, now that the saved walks
    can be seen (settings_store.room_walk_default_stamp); and whether this house has points from pinned beacons
    (settings_store.auto_points_stamp): one that never did never starts taking them, one that does goes on as it
    was. Each settings save that fails runs again next start, and never keeps calibration from loading."""
    _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if _st is None:
        return
    try:
        await _st.async_room_walk_default_once(cal_store.data.get("points", []))
    except Exception:  # noqa: BLE001
        _quiet_error("setup:room_walk_default")
    try:
        await _st.async_auto_points_once(cal_store.data.get("points", []))
    except Exception:  # noqa: BLE001
        _quiet_error("setup:auto_points")


async def async_get_store(hass: HomeAssistant) -> CalibrationStore:
    """The house's calibration, loaded once by whoever asks first (safe_store.async_load_once): the start's deferred
    load (__init__._ensure_stores) or a Calibration call in its first seconds (ws_calibration._get_cal_store). Every
    other asker waits for that load and gets the same instance, so a point saved into it is in what every later save
    writes. The load reads the points without training (async_setup_fast: the start trains in the background once
    its stores are in; a load after the start's loading is over is trained here). No point is changed here.

    Whichever load makes the store runs its once-steps (_async_once_steps: "Walk a room" on by default, the house's
    automatic-points choice) before it is in hass.data, so nothing can use calibration before they have decided, in
    any order: the start's load, a Calibration call's in its first seconds, or a call's after the start's load
    failed. Their own marks in settings make each happen once per house, whoever runs them. And the presence poll
    takes no automatic point while that choice is not made (presence_coordinator._auto_points_on)."""
    async def make() -> CalibrationStore:
        cal_store = CalibrationStore(hass)
        # Phase 3: wire ModelStore for metre conversions
        _mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
        if _mdl:
            cal_store.set_model_store(_mdl)
        # Load data but defer RF training to background
        await cal_store.async_setup_fast()
        await _async_once_steps(hass, cal_store)
        # Trained once after this load, whoever asked for it: a load that ends while the start is still loading is
        # trained by the start once its loading is over (__init__._start_loading_over, which finds it in hass.data
        # then); one that ends after (the start's own load of calibration failed) is trained here, as nobody else
        # will. The last step: nothing is awaited from here until it is in hass.data (safe_store.async_load_once),
        # and the start's mark and its ask are one plain function, so exactly one of the two sees it.
        from .ws_common import STORE_LOADING_OVER  # noqa: PLC0415
        if hass.data.get(DOMAIN, {}).get(STORE_LOADING_OVER):
            cal_store.rf_train_if_used()
        return cal_store
    return await async_load_once(hass, DATA_CALIBRATION, make)
