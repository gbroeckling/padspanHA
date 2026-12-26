# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for calibration points and the models trained on them.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
import voluptuous as vol
from typing import Any
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from .ws_common import STORE_LOADING_OVER, admin_if_enhanced_security, trim_if_enhanced_security
from .telemetry import bump as _bump
from .const import (
    DOMAIN,
    DATA_SETTINGS,
    DATA_MAPS,
    DATA_MODEL,
    DEFAULT_FLOOR_ID,
    OUTSIDE_FLOOR_ID,
    DATA_CALIBRATION,
    NOT_LOADED_MESSAGE,
    MODEL_STORE_KEY,
    FABRIC_STORE_KEY,
)
from . import fabric_refresh
from .ble_enrichment import with_model_maker as _with_model_maker
from .calibration_store import CalibrationStore, PointsChangeRefused, async_get_store as async_get_calibration, distance_points, plan_quality
from .snapshot_builder import _live_snapshot
from .quiet_errors import note as _quiet_error
from .shared_beacons import async_shared_beacons

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command({"type": "padspan_ha/calibration_health_check"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_calibration_health_check(hass: HomeAssistant, connection, msg) -> None:
    """Analyse calibration data quality for the Health Reminder notification.

    Checks:
      - Staleness: how many days since the last calibration capture
      - Scanner anomalies: scanners whose mean RSSI deviates >12 dBm from fleet avg
      - Sparse coverage: grid cells below 0.8 coverage score per map (top 3 worst)

    Returns has_issues=True if any check fails, enabling the UI health badge.
    """
    from datetime import datetime, timezone as _tz  # noqa: PLC0415

    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    settings: dict[str, Any] = (st.data or {}) if st else {}
    enabled = bool(settings.get("health_reminder_enabled", False))

    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    points: list[dict[str, Any]] = (cal.data.get("points") or []) if cal else []

    now_ts = datetime.now(_tz.utc).timestamp()

    # ── Staleness ──────────────────────────────────────────────────────────────
    stale_days: float | None = None
    if points:
        isos = [p.get("collected_at") or "" for p in points]
        latest_iso = max((s for s in isos if s), default="")
        if latest_iso:
            try:
                latest_ts = datetime.fromisoformat(latest_iso).timestamp()
                stale_days = round((now_ts - latest_ts) / 86400)
            except Exception:
                _quiet_error("ws_calibration:health_latest_point")
                pass

    # ── Per-scanner mean-RSSI anomalies ───────────────────────────────────────
    scanner_sum: dict[str, float] = {}
    scanner_cnt: dict[str, int] = {}
    for p in points:
        for r in (p.get("scanner_readings") or []):
            src = r.get("source")
            mean_rssi = r.get("mean_rssi")
            if src and mean_rssi is not None:
                scanner_sum[src] = scanner_sum.get(src, 0.0) + float(mean_rssi)
                scanner_cnt[src] = scanner_cnt.get(src, 0) + 1

    scanner_anomalies: list[dict[str, Any]] = []
    if scanner_sum:
        means = {s: scanner_sum[s] / scanner_cnt[s] for s in scanner_sum}
        grand_mean = sum(means.values()) / len(means)
        for src, mean in means.items():
            if scanner_cnt[src] < 3:
                continue
            dev = mean - grand_mean
            if abs(dev) > 12:
                direction = "above" if dev > 0 else "below"
                scanner_anomalies.append({
                    "scanner": src,
                    "deviation_db": round(dev, 1),
                    "message": (
                        f"'{src}' reads {abs(dev):.0f} dBm {direction} the fleet average "
                        f"({scanner_cnt[src]} calibration point(s)). "
                        "Consider re-running the walk-around near this scanner."
                    ),
                    "severity": "warning",
                })

    # ── Sparse coverage spots — top 3 least-covered positions per map ─────────
    maps_store = hass.data.get(DOMAIN, {}).get("maps")
    all_maps: list[dict[str, Any]] = []
    map_ids: list[str] = []
    if maps_store:
        try:
            all_maps = maps_store.data.get("maps") or []
            map_ids = [m["id"] for m in all_maps]
        except Exception:
            _quiet_error("ws_calibration:health_maps")
            pass
    map_name_lookup: dict[str, str] = {m["id"]: m.get("name", "") for m in all_maps}

    recommended_spots: list[dict[str, Any]] = []
    if cal and map_ids:
        for mid in map_ids:
            cov = cal.compute_coverage(mid)
            if cov["point_count"] == 0:
                continue  # no calibration data for this map yet
            grid = cov["grid"]
            n = cov["grid_n"]
            # Collect cells below 0.8 coverage, sorted worst-first; return up to 3
            cells = sorted(
                ((grid[cy * n + cx], cx, cy) for cy in range(n) for cx in range(n)),
                key=lambda t: t[0],
            )
            count = 0
            for score, cx, cy in cells:
                if score >= 0.8 or count >= 3:
                    break
                recommended_spots.append({
                    "map_id": mid,
                    "map_name": map_name_lookup.get(mid, ""),
                    "x_frac": round((cx + 0.5) / n, 3),
                    "y_frac": round((cy + 0.5) / n, 3),
                    "coverage_score": round(score, 3),
                })
                count += 1

    has_issues = bool(scanner_anomalies) or bool(recommended_spots) or (
        stale_days is not None and stale_days > 60
    )

    # ── Per-scanner summary for the UI ────────────────────────────────────────
    # Includes name from live radios, point count, and mean RSSI.
    # From the live snapshot: the config holder ('coordinator') has no .data,
    # so every scanner was listed by the last 12 characters of its MAC.
    live_radios: list[dict[str, Any]] = []
    try:
        live_radios = ((await _live_snapshot(hass)).get("ble") or {}).get("radios") or []
    except Exception:
        _quiet_error("ws_calibration:health_live_radios")
        pass
    radio_name_map: dict[str, str] = {}
    for _r in live_radios:
        _src = _r.get("source") or ""
        _nm = _r.get("name") or _r.get("area_name") or _r.get("area") or ""
        if _src and _nm:
            radio_name_map[_src] = _nm

    scanner_summary: list[dict[str, Any]] = []
    for src in sorted(scanner_sum.keys(), key=lambda s: scanner_cnt.get(s, 0), reverse=True):
        cnt = scanner_cnt[src]
        mean = round(scanner_sum[src] / cnt, 1) if cnt else 0
        scanner_summary.append({
            "source": src,
            "name": radio_name_map.get(src, ""),
            "point_count": cnt,
            "mean_rssi": mean,
        })

    connection.send_result(msg["id"], {
        "enabled": enabled,
        "point_count": len(points),
        "stale_days": stale_days,
        "scanner_anomalies": scanner_anomalies,
        "scanner_summary": scanner_summary,
        "recommended_spots": recommended_spots,
        "has_issues": has_issues,
    })


async def _get_cal_store(hass: HomeAssistant) -> CalibrationStore:
    """The CalibrationStore: the one in hass.data, or loaded by the one loader (calibration_store.async_get_store),
    which a start's load under way shares: a call in its first seconds waits for it and gets the same instance. Loaded
    here once the start's loading is over (its load of calibration failed), it is trained here as the start would
    have (rf_train_if_used, only if the setting uses the forest); during a start, the start trains it."""
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    if cal is None:
        over = hass.data.get(DOMAIN, {}).get(STORE_LOADING_OVER)
        cal = await async_get_calibration(hass)
        if over:
            cal.rf_train_if_used()
    return cal


@websocket_api.websocket_command({"type": "padspan_ha/calibration_get"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_calibration_get(hass: HomeAssistant, connection, msg) -> None:
    """Return all calibration points and the cached model stats."""
    cal = await _get_cal_store(hass)
    await async_shared_beacons(hass)       # whose points are whose: unpinned_auto reads it
    ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    connection.send_result(msg["id"], {
        "points": cal.list_points(),
        "model": cal.data.get("model") or {},
        # Each plan's points checked against each other, the rows Health → Map Calibration Quality shows: Model shows
        # them under each floor (calibration_store.plan_quality, in metres).
        "plan_quality": plan_quality(cal.data.get("model"), ms.list_maps() if ms else []),
        # Beside the score above, never instead of it: the same estimators
        # tested on spots they have not seen (heldout.py). Read-only.
        "heldout": _heldout(hass),
        # The radio model positions use, and what the house's own test said (fabric_refresh.py).
        "radio": fabric_refresh.summary(hass),
        # Automatic points of beacons that are no longer pinned (CalibrationStore.unpinned_auto): the Model tab offers
        # to remove them.
        "unpinned_auto": _unpinned(cal, hass),
        # Every point PadSpan took by itself from a pinned beacon: Calibration tells their owner once what they are.
        "auto_points": _auto_points(cal),
        # The changes a press made with an Undo kept here (CalibrationStore.changes): the panel offers its own again
        # after the tab was closed.
        "changes": cal.changes(),
    })


def _auto_points(cal) -> dict[str, int]:
    got = cal.unpinned_auto(None)          # no pins named: every beacon's
    return {"beacons": len(got), "points": sum(got.values())}


def _pins(hass: HomeAssistant) -> dict[str, dict] | None:
    """The pinned beacons; None when they cannot be read. Then no automatic point is called a leftover: an empty
    answer here would offer every pinned beacon's points for removal."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    try:
        return dict(mdl.beacon_positions_m() or {}) if mdl is not None else None
    except Exception:
        _quiet_error("ws_calibration:pins")
        return None


def _unpinned(cal, hass: HomeAssistant) -> dict[str, int]:
    pins = _pins(hass)
    left = cal.unpinned_auto(pins) if pins is not None else {}
    return {"beacons": len(left), "points": sum(left.values())}


@websocket_api.websocket_command({"type": "padspan_ha/calibration_unpinned_auto_remove"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_unpinned_auto_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove the automatic points of every beacon that is no longer pinned, after a calibration backup (none: nothing
    is removed). Never a point collected by hand, never the robot's, never a pinned beacon's."""
    cal = await _get_cal_store(hass)
    await async_shared_beacons(hass)       # whose points are whose: unpinned_auto reads it
    pins = _pins(hass)
    if pins is None:
        connection.send_error(msg["id"], "no_model", NOT_LOADED_MESSAGE)
        return
    left = cal.unpinned_auto(pins)
    if not left:
        connection.send_result(msg["id"], {"ok": True, "removed": 0, "unpinned_auto": {"beacons": 0, "points": 0}})
        return
    try:
        await cal.async_backup_first("Before the automatic points of unpinned beacons were removed")
    except PointsChangeRefused:
        connection.send_error(msg["id"], "backup_failed", _CLEAR_BACKUP_FAILED)
        return
    removed = await cal.async_remove_auto(set(left))
    _bump(hass, "unpinned_auto_removed")
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    if coord is not None and hasattr(coord, "heldout_rerun"):
        coord.heldout_rerun()
    connection.send_result(msg["id"], {"ok": True, "removed": removed, "unpinned_auto": _unpinned(cal, hass)})


def _heldout(hass: HomeAssistant) -> dict[str, Any] | None:
    """The cached result; a stale one is recomputed in the background, so
    opening the tab never waits on the held-out run."""
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    if coord is None or not hasattr(coord, "heldout_cached"):
        return None
    try:
        return coord.heldout_cached()
    except Exception:
        _quiet_error("ws_calibration:heldout")
        return None


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_save_point",
        vol.Required("point"): dict,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_save_point(hass: HomeAssistant, connection, msg) -> None:
    """Save one calibration point (position + per-scanner RSSI readings)."""
    cal = await _get_cal_store(hass)
    try:
        saved = await cal.async_add_point(msg["point"])
        _total = len(cal.data.get("points", []))
        _scanners = len({r.get("source") for p in cal.data.get("points", [])
                         for r in (p.get("scanner_readings") or []) if r.get("source")})
        _LOGGER.info(
            "Calibration point saved: id=%s map=%s room=%s scanners=%d samples=%d (total: %d pts, %d scanners)",
            saved.get("id", "?"), saved.get("map_id", "?")[:20],
            saved.get("room") or "(none)", len(saved.get("scanner_readings") or []),
            sum(len(r.get("rssi_samples", [])) for r in (saved.get("scanner_readings") or [])),
            _total, _scanners,
        )
        _bump(hass, "calibration_point_added")
        connection.send_result(msg["id"], {
            "ok": True, "point": saved,
            "total_points": _total, "total_scanners": _scanners,
        })
    except Exception as e:
        # Why, as a word (0.38.177): the floor has no metre scale, or anything else.
        from .calibration_store import NoScaleError  # noqa: PLC0415
        if isinstance(e, NoScaleError):
            # A refusal, not a failure: the panel shows the user why and what
            # to do (measure the map), so the log only repeats it per click.
            _LOGGER.debug("Calibration point refused: %s", e)
            _bump(hass, "calibration_save_refused_no_scale")
        else:
            _LOGGER.warning("Calibration point could not be saved: %s", e)
            _bump(hass, "calibration_save_failed_other")
        connection.send_error(msg["id"], "save_failed", str(e))


def _room_walk_on(hass: HomeAssistant) -> bool:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    return (getattr(st, "data", None) or {}).get("calibration_room_walk") is True


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_room_walk_preview",
        vol.Required("room"): str,
        vol.Required("polls"): list,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_room_walk_preview(hass: HomeAssistant, connection, msg) -> None:
    """Walk a room: the summary shown before Save (room_walk.py). Read-only, but it answers from the stored
    readings about whatever receivers it is sent: with Enhanced security on, an administrator's (a trimmed screen
    has no readings to walk with, and saving the walk is an administrator's too)."""
    from . import room_walk as _rw  # noqa: PLC0415
    if not _room_walk_on(hass):
        connection.send_error(msg["id"], "off", "Walk a room is off in Settings")
        return
    cal = await _get_cal_store(hass)
    excluded = cal.excluded_sources()
    polls = _rw.clean_polls(msg["polls"], excluded)
    # The rooms' signatures by distance: a reading taken right at a receiver is contact (distance_points).
    connection.send_result(msg["id"], _rw.summarize(polls, str(msg["room"])[:120],
                                                    distance_points(cal.list_points(), cal.receivers_at()), excluded))


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_room_walk_save",
        vol.Required("room"): str,
        vol.Optional("map_id", default=""): str,
        vol.Optional("device_id", default=""): str,
        vol.Optional("duration_s", default=90): vol.Coerce(int),
        vol.Required("polls"): list,
        vol.Optional("replace", default=False): bool,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_room_walk_save(hass: HomeAssistant, connection, msg) -> None:
    """Save a walk the user confirmed, as room_walk points at the room's
    centre. replace=True swaps out only this room's earlier walk."""
    from . import room_walk as _rw  # noqa: PLC0415
    if not _room_walk_on(hass):
        connection.send_error(msg["id"], "off", "Walk a room is off in Settings")
        return
    cal = await _get_cal_store(hass)
    polls = _rw.clean_polls(msg["polls"], cal.excluded_sources())
    if len(polls) < _rw.MIN_POLLS:
        connection.send_error(msg["id"], "too_short", "The walk is too short to save; walk the room again.")
        return
    # The room's middle from the fabric, in metres (never the photo).
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    geo = ((mdl.room_geometry_m() if mdl else {}) or {}).get(msg["room"])
    centre = _rw.room_centre_m(geo)
    if centre is None:
        connection.send_error(msg["id"], "no_room", "This room has no shape in the floor plan yet.")
        return
    # The plan the walk is also kept on: of the room's floor's plans, one whose picture holds the room's middle, the
    # room's own plan first, then the picked one (room_walk.plan_frac, calibration.js _planFrac's rule); none: the
    # walk is kept in metres alone, never on a plan with its place pulled to the picture's edge.
    on_plan = None
    if mdl and hasattr(mdl, "metres_to_map_frac"):
        ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
        on_plan = _rw.plan_frac(ms.list_maps() if ms is not None and hasattr(ms, "list_maps") else [],
                                mdl.metres_to_map_frac, str(geo.get("floor_id") or DEFAULT_FLOOR_ID),
                                centre[0], centre[1], msg["room"], msg["map_id"])
    slices = _rw.slice_readings(polls)
    per_s = max(5, int(msg["duration_s"]) // max(1, len(slices)))
    pts = [{
        "map_id": on_plan[0] if on_plan else "", "x_frac": on_plan[1] if on_plan else 0.5,
        "y_frac": on_plan[2] if on_plan else 0.5, "x_m": centre[0], "y_m": centre[1],
        "floor_id": str(geo.get("floor_id") or ""), "device_id": msg["device_id"],
        "duration_s": per_s, "scanner_readings": readings,
    } for readings in slices]
    # The last score from before the walk, as it stands (never waited for);
    # the one after it is worked out in the background and read on the next look.
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    before = getattr(coord, "_heldout", None)
    try:
        res = await cal.async_add_room_walk(msg["room"], pts, replace=msg["replace"])
    except PointsChangeRefused:
        connection.send_error(msg["id"], "backup_failed", _CHANGE_BACKUP_FAILED)
        return
    except ValueError as e:
        code = "exists" if "already has a walk" in str(e) else "save_failed"
        connection.send_error(msg["id"], code, str(e))
        return
    # Kept for the report's up/same/down: the score from before, and (filled
    # in by the first held-out run with this walk in) the one after.
    _knn_pc = ((before or {}).get("knn") or {}).get("rooms_right_pc")
    cal.data["room_walk"] = {"before": {"knn": {"rooms_right_pc": _knn_pc}}, "walk_id": res["walk_id"]}
    await cal.store.async_save(cal.data)
    # The re-test with the walk in: now, or after a run already going (that
    # one read the points from before). Never waited for; the panel looks
    # for a result stamped with this seq or later.
    seq = None
    if coord is not None and hasattr(coord, "heldout_rerun"):
        seq = coord.heldout_rerun()
    _LOGGER.info("Room walk saved: room=%s points=%d replaced=%d",
                 msg["room"] or "(none)", res["added"], res["replaced"])
    connection.send_result(msg["id"], {"ok": True, **res, "heldout_before": before, "heldout_seq": seq})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_room_walk_remove",
        vol.Required("room"): str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_room_walk_remove(hass: HomeAssistant, connection, msg) -> None:
    """Remove one room's walk (its room_walk points only), after a calibration backup (none: nothing removed)."""
    cal = await _get_cal_store(hass)
    try:
        removed = await cal.async_remove_room_walk(msg["room"])
    except PointsChangeRefused:
        connection.send_error(msg["id"], "backup_failed", _CLEAR_BACKUP_FAILED)
        return
    connection.send_result(msg["id"], {"ok": True, "removed": removed})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_delete_point",
        "point_id": str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_delete_point(hass: HomeAssistant, connection, msg) -> None:
    """Delete a single calibration point by ID."""
    cal = await _get_cal_store(hass)
    point_id = (msg.get("point_id") or "").strip()
    if not point_id:
        connection.send_error(msg["id"], "invalid_id", "Pick a calibration point first.")
        return
    deleted = await cal.async_delete_point(point_id)
    connection.send_result(msg["id"], {"ok": deleted, "point_id": point_id})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_move_points",
        vol.Required("moves"): dict,
        vol.Required("sources"): [str],
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_move_points(hass: HomeAssistant, connection, msg) -> None:
    """Move these points ({point id: [x_m, y_m]}), by the owner's press: the Radio verifier's "move its checks with
    it" after a receiver was moved, and its Undo (views/radio_verifier.js). Only the verifier's own checks of the
    receivers named (sources: a point with a receiver_check of one of them) move here; any other point refuses the
    whole move. Made by CalibrationStore.async_change_points: a calibration backup first (without one nothing
    moves), only where they are changes, and its Undo is kept on the server (calibration_change_undo, change_id).
    {ok, moved, change_id}."""
    cal = await _get_cal_store(hass)
    try:
        out = await cal.async_change_points("Before the Radio verifier moved its checks", by=VERIFIER,
                                            moves={str(k)[:80]: v for k, v in (msg.get("moves") or {}).items()},
                                            allow=_checks_of(msg.get("sources")))
    except PointsChangeRefused as err:
        if err.code == "invalid":
            connection.send_error(msg["id"], "invalid", "Each move needs a place in metres.")
        elif err.code == "not_allowed":
            connection.send_error(msg["id"], "invalid", "Only the Radio verifier's own checks of the moved receivers move here.")
        else:
            connection.send_error(msg["id"], "backup_failed", "The safety backup couldn't be made, so no check was moved.")
        return
    connection.send_result(msg["id"], {"ok": True, "moved": out["moved"], "change_id": out["change_id"]})


VERIFIER = "radio_verifier"                  # who made a change (CalibrationStore.async_change_points' by)


def _checks_of(sources: Any):
    """The Radio verifier's own checks of these receivers: a point with a receiver_check of one of them."""
    names = {str(s) for s in sources or () if str(s)}

    def allow(p: dict) -> bool:
        rc = p.get("receiver_check")
        return isinstance(rc, dict) and str(rc.get("source") or "") in names
    return allow


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_remove_checks",
        vol.Required("point_ids"): [str],
        vol.Required("sources"): [str],
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_remove_checks(hass: HomeAssistant, connection, msg) -> None:
    """Remove these checks, by the owner's press: the Radio verifier's "Remove this check", and "Remove them" for the
    checks at a moved receiver's old spot (views/radio_verifier.js). Only the verifier's own checks of the receivers
    named; any other point refuses the whole removal. As the move: a calibration backup first (without one nothing
    goes), one write, and an Undo on the server that puts each back as it was stored (calibration_change_undo).
    {ok, removed, change_id}."""
    cal = await _get_cal_store(hass)
    try:
        out = await cal.async_change_points("Before the Radio verifier removed checks", by=VERIFIER,
                                            delete=[str(i)[:80] for i in msg.get("point_ids") or ()],
                                            allow=_checks_of(msg.get("sources")))
    except PointsChangeRefused as err:
        if err.code == "not_allowed":
            connection.send_error(msg["id"], "invalid", "Only the Radio verifier's own checks of these receivers are removed here.")
        else:
            connection.send_error(msg["id"], "backup_failed", _CLEAR_BACKUP_FAILED)
        return
    connection.send_result(msg["id"], {"ok": True, "removed": out["removed"], "change_id": out["change_id"]})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_change_undo",
        vol.Required("change_id"): str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_change_undo(hass: HomeAssistant, connection, msg) -> None:
    """Undo one change of points made by a press (calibration_move_points, calibration_remove_checks): each point
    removed back as it was stored (its id, every reading), each moved back where it was, after a backup. Never twice.
    {ok, restored, moved}."""
    cal = await _get_cal_store(hass)
    try:
        out = await cal.async_undo_change(str(msg["change_id"])[:80])
    except PointsChangeRefused as err:
        if err.code == "not_found":
            connection.send_error(msg["id"], "not_found", "That change is no longer kept, so it can't be undone.")
        elif err.code == "undone":
            connection.send_error(msg["id"], "undone", "That change was undone already.")
        else:
            connection.send_error(msg["id"], "backup_failed", "The safety backup couldn't be made, so nothing was undone.")
        return
    connection.send_result(msg["id"], {"ok": True, **out})


async def _note_points_seen(hass: HomeAssistant, cal: Any) -> None:
    """A clear on purpose: the report's marker follows it, so the next report
    does not read the cleared points as lost (telemetry calibration_points_vanished)."""
    try:
        from .const import DATA_SETTINGS  # noqa: PLC0415
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st is not None:
            await st.async_set(calibration_points_seen=len(cal.data.get("points") or []))
    except Exception as err:  # noqa: BLE001
        _quiet_error("ws_calibration:note_points_seen")
        _LOGGER.debug("calibration_points_seen not updated: %s", err)


def _holds(cal: Any, source: str) -> bool:
    """Does any stored point hold a reading of this receiver, or a Radio verifier check of it?"""
    for pt in cal.data.get("points") or ():
        rc = pt.get("receiver_check") if isinstance(pt, dict) else None
        if (isinstance(rc, dict) and rc.get("source") == source) or any(
                isinstance(sr, dict) and sr.get("source") == source for sr in (pt.get("scanner_readings") or ())):
            return True
    return False


_CLEAR_BACKUP_FAILED = "The safety backup couldn't be made, so no calibration point was removed."
_CHANGE_BACKUP_FAILED = "The safety backup couldn't be made, so no calibration point was changed."


@websocket_api.websocket_command({"type": "padspan_ha/calibration_clear"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_clear(hass: HomeAssistant, connection, msg) -> None:
    """Delete all calibration points and reset the model.

    The automatic safety backup is taken first; if it can't be made, nothing
    is removed. Nothing to clear: no backup (an empty one would only take a
    place among the automatic backups).
    """
    cal = await _get_cal_store(hass)
    try:
        if cal.data.get("points") or cal.data.get("model"):
            await cal.async_backup_first("Before clearing all calibration points")
    except PointsChangeRefused:
        connection.send_error(msg["id"], "backup_failed", _CLEAR_BACKUP_FAILED)
        return
    count = await cal.async_clear_all()
    _bump(hass, "calibration_cleared_all")
    await _note_points_seen(hass, cal)
    connection.send_result(msg["id"], {"ok": True, "deleted": count})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_clear_map",
        "map_id": str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_calibration_clear_map(hass: HomeAssistant, connection, msg) -> None:
    """Delete all calibration points collected on a specific map."""
    map_id = str(msg.get("map_id") or "").strip()
    if not map_id:
        connection.send_error(msg["id"], "invalid_map_id", "Pick a floor plan first.")
        return
    cal = await _get_cal_store(hass)
    # The automatic safety backup first, as ws_calibration_clear does; a map
    # with no points has nothing to back up.
    try:
        if any(p.get("map_id") == map_id for p in cal.data.get("points") or []):
            await cal.async_backup_first("Before clearing a map's calibration points")
    except PointsChangeRefused:
        connection.send_error(msg["id"], "backup_failed", _CLEAR_BACKUP_FAILED)
        return
    count = await cal.async_clear_map(map_id, delete=True)
    _bump(hass, "calibration_cleared_map")
    await _note_points_seen(hass, cal)
    connection.send_result(msg["id"], {"ok": True, "map_id": map_id, "deleted": count})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/object_evict",
        "key": str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_object_evict(hass: HomeAssistant, connection, msg) -> None:
    """Evict a single object from the coordinator's smoothed state cache.

    WHY: After physically moving a beacon, the Kalman filter / EMA smoother
    still remembers the old position.  Evicting forces immediate k-NN
    recalculation on the next poll instead of slowly drifting to the new spot.
    """
    key = str(msg.get("key") or "").strip()
    if not key:
        connection.send_error(msg["id"], "invalid_key", "Pick a device first.")
        return
    _coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")   # clear_object_state lives there
    if _coord:
        _coord.clear_object_state(key)
    connection.send_result(msg["id"], {"ok": True, "key": key})


@websocket_api.websocket_command({"type": "padspan_ha/calibration_compute_model"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_compute_model(hass: HomeAssistant, connection, msg) -> None:
    """Trigger full calibration model recomputation.

    Computes: coverage grids (heatmaps), per-scanner path-loss regression
    fits (if scanner positions are placed on maps), and Leave-One-Out (LOO)
    cross-validation accuracy.  Results are persisted and returned to the UI.
    """
    cal = await _get_cal_store(hass)
    maps_store = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
    maps_data = maps_store.list_maps() if maps_store else None
    try:
        # Asked for: with the Random Forest setting, its accuracy is reported
        # once the training under way has the latest points.
        await cal.async_rf_settled()
        await cal.async_prepare_model()      # its leave-one-out in the executor
        model = cal.compute_model(maps_data=maps_data)
        await cal.store.async_save(cal.data)
        connection.send_result(msg["id"], {"ok": True, "model": model})
    except Exception as e:
        _LOGGER.error("PadSpan HA calibration_compute_model failed: %s", e)
        connection.send_error(msg["id"], "compute_failed", str(e))


@websocket_api.websocket_command({"type": "padspan_ha/calibration_retrain_rf"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_retrain_rf(hass: HomeAssistant, connection, msg) -> None:
    """Force retrain the Random Forest model (picks up metre-space data)."""
    cal = await _get_cal_store(hass)
    try:
        await cal._async_train_rf()
        rf_trained = cal.rf_trained
        rf_metres = getattr(cal._rf, "_use_metres", False) if rf_trained else False
        connection.send_result(msg["id"], {
            "ok": True,
            "rf_trained": rf_trained,
            "use_metres": rf_metres,
            "point_count": len(cal.data.get("points", [])),
        })
    except Exception as e:
        connection.send_error(msg["id"], "retrain_failed", str(e))


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_swap_radio",
        vol.Required("old_source"): str,
        vol.Required("new_source"): str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_swap_radio(hass: HomeAssistant, connection, msg) -> None:
    """Replace every occurrence of old_source with new_source in calibration data.

    Useful when a physical scanner is replaced — all fingerprint readings recorded
    under the old source ID are re-attributed to the new source ID.
    """
    old_source = str(msg.get("old_source") or "").strip()
    new_source = str(msg.get("new_source") or "").strip()

    if not old_source or not new_source:
        connection.send_error(msg["id"], "invalid", "Pick the old receiver and the new one.")
        return
    if old_source == new_source:
        connection.send_error(msg["id"], "invalid", "The old receiver and the new one must be different.")
        return

    cal = await _get_cal_store(hass)
    # Every point's readings of the old receiver are rewritten: a calibration backup first (CalibrationStore's one),
    # when there is one to rewrite.
    if _holds(cal, old_source):
        try:
            await cal.async_backup_first(f"Before the readings of {old_source} were given to {new_source}")
        except PointsChangeRefused:
            connection.send_error(msg["id"], "backup_failed", _CHANGE_BACKUP_FAILED)
            return
    updated_readings = 0
    dropped = 0

    for pt in cal.data.get("points", []):
        readings = pt.get("scanner_readings", [])
        # A point the new scanner already heard keeps its own reading; the
        # old one's would be a second reading under the same id that nothing
        # could separate again.
        if any(sr.get("source") == new_source for sr in readings):
            kept = [sr for sr in readings if sr.get("source") != old_source]
            dropped += len(readings) - len(kept)
            pt["scanner_readings"] = kept
            continue
        for sr in readings:
            if sr.get("source") == old_source:
                sr["source"] = new_source
                updated_readings += 1
    # The Radio verifier's checks name the receiver held at: the new one now, as its readings are.
    for pt in cal.data.get("points", []):
        rc = pt.get("receiver_check")
        if isinstance(rc, dict) and rc.get("source") == old_source:
            rc["source"] = new_source

    # Re-key model sub-dicts that are keyed by source
    model = cal.data.get("model", {})
    for section in ("path_loss", "scanner_stats"):
        sec = model.get(section, {})
        if old_source in sec:
            sec[new_source] = sec.pop(old_source)
    rx = (cal.data.get("radio") or {}).get("rx")       # and the radio model's (made again from the points anyway)
    if isinstance(rx, dict) and old_source in rx:
        rx[new_source] = rx.pop(old_source)

    await cal.store.async_save(cal.data)
    # The forest's scanner columns are fixed at training time: out of date
    # now, and trained again in the background if the setting uses it.
    cal.rf_points_changed()
    connection.send_result(msg["id"], {
        "ok": True,
        "old_source": old_source,
        "new_source": new_source,
        "updated_readings": updated_readings,
        "dropped_readings": dropped,
    })


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/calibration_relearn_radio",
        vol.Required("source"): str,
        vol.Required("gain_db"): vol.Coerce(float),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_calibration_relearn_radio(hass: HomeAssistant, connection, msg) -> None:
    """Shift stored RSSI readings for a scanner after an antenna upgrade/downgrade.

    When hardware changes (e.g. new antenna), the RSSI values in calibration
    data become invalid.  Instead of recollecting every point, the user provides
    the dB gain difference and we adjust all stored samples:
      new_rssi = old_rssi + gain_db   (positive = upgrade, negative = downgrade)
    Then recompute mean/std per reading and rebuild the model.
    """
    source = str(msg.get("source") or "").strip()
    gain_db = float(msg.get("gain_db", 0.0))

    if not source:
        connection.send_error(msg["id"], "invalid_source", "Pick a receiver first.")
        return
    if gain_db == 0.0:
        connection.send_error(msg["id"], "invalid_gain", "Enter how much the antenna change gained or lost, in dB (not 0).")
        return
    if not -30.0 <= gain_db <= 30.0:
        connection.send_error(msg["id"], "invalid_gain", "The change must be between -30 and +30 dB.")
        return

    cal = await _get_cal_store(hass)
    # Every stored reading of this receiver is shifted: a calibration backup first, when there is one to shift.
    if _holds(cal, source):
        try:
            await cal.async_backup_first(f"Before the readings of {source} were shifted by {gain_db:+g} dB")
        except PointsChangeRefused:
            connection.send_error(msg["id"], "backup_failed", _CHANGE_BACKUP_FAILED)
            return
    updated_readings = 0
    updated_points = 0

    for pt in cal.data.get("points", []):
        point_touched = False
        for sr in pt.get("scanner_readings", []):
            if sr.get("source") != source:
                continue
            # Shift every raw RSSI sample
            samples = sr.get("rssi_samples", [])
            if samples:
                sr["rssi_samples"] = [round(s + gain_db, 1) for s in samples]
            # Recompute mean and std from shifted samples
            shifted = sr["rssi_samples"] if samples else []
            if shifted:
                sr["mean_rssi"] = round(sum(shifted) / len(shifted), 2)
                if len(shifted) >= 2:
                    m = sr["mean_rssi"]
                    sr["std_rssi"] = round(
                        (sum((v - m) ** 2 for v in shifted) / len(shifted)) ** 0.5, 2
                    )
            elif "mean_rssi" in sr:
                # No raw samples stored — shift the mean directly
                sr["mean_rssi"] = round(sr["mean_rssi"] + gain_db, 2)
            updated_readings += 1
            point_touched = True
        if point_touched:
            updated_points += 1

    if updated_readings == 0:
        connection.send_error(
            msg["id"], "no_data",
            f"No calibration readings found for scanner '{source}'"
        )
        return

    # Persist shifted data
    await cal.store.async_save(cal.data)
    # The forest learnt the old readings (trained again in the background if
    # the setting uses it); marked before the model below reports accuracy.
    cal.rf_points_changed()

    # Rebuild the model with the adjusted readings
    try:
        maps_data = None
        ms = hass.data.get(DOMAIN, {}).get("maps")
        if ms:
            maps_data = ms.data if hasattr(ms, "data") else ms
        await cal.async_prepare_model()      # its leave-one-out in the executor
        cal.compute_model(maps_data=maps_data)
        await cal.store.async_save(cal.data)
    except Exception as e:
        _LOGGER.warning("PadSpan HA relearn model recompute failed: %s", e)

    connection.send_result(msg["id"], {
        "ok": True,
        "source": source,
        "gain_db": gain_db,
        "updated_points": updated_points,
        "updated_readings": updated_readings,
    })


@websocket_api.websocket_command({"type": "padspan_ha/calibration_beacon_profiles"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_calibration_beacon_profiles(hass: HomeAssistant, connection, msg) -> None:
    """Compute per-beacon signal profiles grouped by model.

    Cross-references calibration points with the live snapshot to derive model
    keys (iBeacon UUID prefix, company+device_type, BLE name prefix, etc.).
    Returns per-beacon stats and model-level defaults.
    """
    cal = await _get_cal_store(hass)
    try:
        snap = await _live_snapshot(hass)
        obj_list = (snap.get("objects") or {}).get("list") or []
        profiles = cal.compute_beacon_profiles(snapshot_objects=[_with_model_maker(o) for o in obj_list])
        connection.send_result(msg["id"], profiles)
    except Exception as e:
        _LOGGER.error("PadSpan HA calibration_beacon_profiles failed: %s", e)
        connection.send_error(msg["id"], "compute_failed", str(e))
