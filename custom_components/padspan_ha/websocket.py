# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""PadSpan HA websocket API — registration and the handlers with no subject of their own.

The API is split by subject; each module registers nothing and websocket.py
registers everything (async_register_websockets), so the panel sees one API.

    ws_common          shared helpers: settings, the Pro gate, RPA heuristic, snapshot cache keys
    snapshot_builder   the live snapshot (the largest single piece; its own file for that reason)
    ws_fabric          writes to the metric fabric: scanners, beacons, lights, rooms, walls, floors
    ws_calibration     calibration points and the models trained on them
    ws_capture         RSSI vector capture sessions
    ws_maps            the floor-plan photographs
    ws_objects         object labels and history
    ws_forensics       Forensics (Pro) and the licence
    ws_backup          store backup and restore
    ws_irk             Private BLE (IRK)
    ws_key_reader      the iPhone key reader's offered keys
    ws_companion       Companion App phone discovery and follow
    ws_occupancy       occupancy estimation
    ws_devices         the device registry
    ws_radios          scanner (radio) management
    ws_follow          follow/alert configuration, room-tag housekeeping
    ws_notify          notification services
    ws_adaptive        the adaptive learning store
    ws_diagnostics     system critics, location health, propagation health, positioning diagnostics, HA entity audit
    ws_factory_reset   the factory reset
    ws_bright_import   the PadSpan Bright → PadSpan HA import
    ws_telemetry       the opt-in usage report
    ws_tester          "Become a tester" — separate from the report (tester.py)
    ws_settings        settings get/set

Every moved name is imported back here, so `from .websocket import ws_x`
still works for tests and callers.
"""


import logging
import math

import voluptuous as vol
from typing import Any
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry

from .ws_common import admin_if_enhanced_security, guard_every_command, trim_if_enhanced_security, trims_for, shallow, ROOMS_MAX
from .const import (
    refusal,
    NOT_LOADED_MESSAGE,
    DOMAIN,
    VERSION,
    DATA_SETTINGS,
    DATA_MODEL,
    DATA_FABRIC,
    DATA_OBJECTS,
    DATA_MOVEMENT,
    DATA_TRACEBACK,
)
from .build_info import BUILD_ID, BUILD_VERSION
from .model_store import ROOM_SURFACES
from .presence_rules import ROOM_SPACES, outdoor_kind

_LOGGER = logging.getLogger(__name__)

from .ws_common import (  # noqa: F401  (re-exported: registration, tests, callers)
    PRO_GRACE_DAYS,
    _ALL_ADDR_CAP,
    _ALL_STORE_KEYS,
    _DATA_KEY_MAP,
    _DATA_SNAPSHOT_BUILD,
    _DATA_SNAPSHOT_CACHE,
    _DEFAULT_IBEACON_UUIDS,
    _LIGHT_SHAPE_KINDS,
    _LOG_BUFFER_SIZE,
    _MAX_BACKUPS,
    _OBJECT_HISTORY_DAYS_DEFAULT,
    _OBJECT_HISTORY_DAY_CHOICES,
    _RingLogHandler,
    _SNAPSHOT_CACHE_TTL_S,
    _XREF_ADDR_SAMPLE,
    _capped_mac_history,
    _ensure_log_handler,
    _get_settings,
    _invalidate_snapshot_cache,
    _is_rpa_addr,
    _log_handler,
    _object_history_ttl_s,
    _padspan_pro_active,
    _tier_at_least,
    _point_in_polygon,
    _pro_expiry_state,
    _room_from_bounds,
)
from .ws_follow import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_alert_places_save_now,
    ws_area_delete,
    ws_entity_delete,
    ws_follow_alert_alarms_remove,
    ws_follow_alert_delete,
    ws_follow_alert_get,
    ws_follow_alert_save,
    ws_room_tag_purge_missing,
    ws_room_tags,
)
from .ws_diagnostics import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_auto_diagnostics,
    ws_ha_entities_audit,
    ws_location_health,
    ws_positioning_diag,
    ws_propagation_health,
    ws_quiet_errors,
    ws_system_critics,
)
from .snapshot_builder import (  # noqa: F401  (re-exported: registration, tests, callers)
    _build_live_snapshot,
    _live_snapshot,
    ws_adverts_held,
    ws_live_snapshot,
    ws_objects_held,
)
from .ws_settings import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_atlas_carries_add,
    ws_settings_get,
    ws_settings_set,
    ws_preset_save,
    ws_preset_delete,
)
from .ws_calibration import (  # noqa: F401  (re-exported: registration, tests, callers)
    _get_cal_store,
    ws_calibration_beacon_profiles,
    ws_calibration_clear,
    ws_calibration_clear_map,
    ws_calibration_compute_model,
    ws_calibration_delete_point,
    ws_calibration_get,
    ws_calibration_unpinned_auto_remove,
    ws_calibration_health_check,
    ws_calibration_relearn_radio,
    ws_calibration_retrain_rf,
    ws_calibration_room_walk_preview,
    ws_calibration_room_walk_remove,
    ws_calibration_room_walk_save,
    ws_calibration_save_point,
    ws_calibration_swap_radio,
    ws_calibration_move_points,
    ws_calibration_remove_checks,
    ws_calibration_change_undo,
    ws_object_evict,
)
from .ws_radios import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_radio_area_set,
    ws_radio_audit,
    ws_radio_disabled_set,
    ws_radio_lost_set,
    ws_radio_reset,
    ws_scanner_offset_set,
)
from .ws_maps import (  # noqa: F401  (re-exported: registration, tests, callers)
    _last_receiver_prune,
    ws_maps_delete,
    ws_maps_delete_migrate,
    ws_maps_image_urls,
    ws_maps_list,
    ws_maps_replace_image,
    ws_maps_revert_extend,
    ws_maps_scale_measure,
    ws_maps_scale_nudge_end,
    ws_maps_blank_create,
    ws_maps_starter_house,
    ws_maps_scan_create,
    ws_maps_fit_suggest,
    ws_maps_update,
    ws_maps_upload,
)
from .ws_floorplan_import import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_floorplan_import_roomplan,
    ws_floorplan_import_sh3d,
)
from .ws_vacuum import HANDLERS as _VACUUM_HANDLERS
from .ws_objects import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_device_how_known,
    ws_findmy_unlink,
    ws_label_link_answer,
    ws_label_link_undo,
    ws_label_link_hint_off,
    ws_object_label_delete,
    ws_object_label_list,
    ws_object_label_set,
    ws_objects_clear_history,
)
from .ws_forensics import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_forensics_clear,
    ws_forensics_license_activate,
    ws_forensics_license_reveal,
    ws_licence_homes,
    ws_forensics_query,
    ws_forensics_stats,
    ws_trial_start,
)
from .pro_invite import ws_pro_invite_claim, ws_pro_invite_decline  # noqa: F401
from .trial_end import ws_trial_end_used  # noqa: F401
from .ws_capture import (  # noqa: F401  (re-exported: registration, tests, callers)
    _capture_store,
    ws_capture_delete,
    ws_capture_get,
    ws_capture_list,
    ws_capture_mark,
    ws_capture_replay,
    ws_capture_start,
    ws_capture_status,
    ws_capture_stop,
)
from .ws_notify import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_notify_services_list,
    ws_notify_test,
)
from .ws_adaptive import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_adaptive_fingerprints_get,
    ws_adaptive_reset,
    ws_adaptive_status_get,
)
from .ws_backup import (  # noqa: F401  (re-exported: registration, tests, callers)
    _auto_backup,
    _load_backups,
    _save_backups,
    ws_store_backup_create,
    ws_store_backup_delete,
    ws_store_backup_list,
    ws_store_backup_restore,
)
from .ws_irk import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_irk_add,
    ws_irk_auto_detect,
    ws_irk_remove,
    ws_irk_validate,
    ws_private_ble_add_irk,
    ws_private_ble_delete_irk,
    ws_private_ble_status,
)
from .ws_companion import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_companion_discover,
    ws_companion_follow,
    ws_companion_unfollow,
    ws_my_apple_devices,
)
from .ws_factory_reset import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_factory_reset,
)
from .ws_bright_import import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_bright_import,
    ws_bright_import_status,
)
from .ws_telemetry import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_telemetry_event,
    ws_telemetry_preview,
    ws_telemetry_reset_id,
    ws_install_base,
    ws_telemetry_send_now,
)
from .ws_tester import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_tester_preview,
    ws_tester_signup,
    ws_tester_status,
    ws_tester_withdraw,
    ws_tester_leave_preview,
)
from .ws_fabric import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_fabric_beacon_height_set,
    ws_fabric_beacon_position_set,
    ws_fabric_beacon_remove,
    ws_fabric_correct_room,
    ws_fabric_rooms_merge,
    ws_fabric_floor_elevations_set,
    ws_fabric_floor_finalize,
    ws_fabric_health,
    ws_fabric_light_height_set,
    ws_fabric_light_position_set,
    ws_fabric_light_remove,
    ws_fabric_map_reanchor,
    ws_fabric_map_transform_set,
    ws_fabric_reset_spatial,
    ws_fabric_resync,
    ws_fabric_open_edges_apply,
    ws_fabric_rf_barrier_rails_stamp,
    ws_fabric_rf_barrier_remove,
    ws_fabric_rf_barrier_set,
    ws_fabric_room_add,
    ws_fabric_room_remove,
    ws_fabric_rooms_reconcile,
    ws_fabric_scanner_position_set,
    ws_fabric_scanners_place,
    ws_receivers_to_rooms,
    ws_fabric_scanner_remove,
    ws_fabric_scanner_z_set,
    ws_fabric_sync_mode_set,
    ws_fabric_truth_candidates,
)
from .ws_occupancy import (  # noqa: F401  (re-exported: registration, tests, callers)
    compute_occupancy_estimate,
    ws_occupancy_estimate,
    ws_occupancy_scale_clear,
    ws_occupancy_train,
)
from .ws_devices import (  # noqa: F401  (re-exported: registration, tests, callers)
    ws_device_registry_add_identity,
    ws_device_registry_delete,
    ws_parked_things,
    ws_device_registry_label_set,
    ws_device_registry_list,
    ws_device_registry_merge,
    ws_device_registry_migrate,
    ws_espresense_companion_import,
)
from .quiet_errors import note as _quiet_error


# ── WebSocket Command Registration ─────────────────────────────────────────────

@callback
def async_register_websockets(hass: HomeAssistant) -> None:
    """Register every PadSpan WS command with Home Assistant.

    Called once during integration setup.  Also attaches the in-memory log
    handler so the UI Debug tab can display WARNING+ log entries.
    """
    websocket_api.async_register_command(hass, ws_status)
    websocket_api.async_register_command(hass, ws_room_tags)
    websocket_api.async_register_command(hass, ws_auto_diagnostics)
    websocket_api.async_register_command(hass, ws_version)
    websocket_api.async_register_command(hass, ws_settings_get)
    websocket_api.async_register_command(hass, ws_settings_set)
    websocket_api.async_register_command(hass, ws_preset_save)
    websocket_api.async_register_command(hass, ws_preset_delete)
    websocket_api.async_register_command(hass, ws_atlas_carries_add)
    websocket_api.async_register_command(hass, ws_scanner_offset_set)
    websocket_api.async_register_command(hass, ws_live_snapshot)
    websocket_api.async_register_command(hass, ws_objects_held)
    websocket_api.async_register_command(hass, ws_adverts_held)
    websocket_api.async_register_command(hass, ws_maps_list)
    websocket_api.async_register_command(hass, ws_maps_image_urls)
    websocket_api.async_register_command(hass, ws_maps_upload)
    websocket_api.async_register_command(hass, ws_maps_update)
    websocket_api.async_register_command(hass, ws_maps_replace_image)
    websocket_api.async_register_command(hass, ws_maps_delete)
    websocket_api.async_register_command(hass, ws_maps_delete_migrate)
    websocket_api.async_register_command(hass, ws_maps_revert_extend)
    websocket_api.async_register_command(hass, ws_maps_scale_measure)
    websocket_api.async_register_command(hass, ws_maps_scale_nudge_end)
    websocket_api.async_register_command(hass, ws_maps_blank_create)
    websocket_api.async_register_command(hass, ws_maps_starter_house)
    websocket_api.async_register_command(hass, ws_maps_scan_create)
    websocket_api.async_register_command(hass, ws_maps_fit_suggest)
    websocket_api.async_register_command(hass, ws_floorplan_import_sh3d)
    websocket_api.async_register_command(hass, ws_floorplan_import_roomplan)
    for _h in _VACUUM_HANDLERS:   # robot-vacuum import (ws_vacuum.py)
        websocket_api.async_register_command(hass, _h)
    # The robot vacuum's card on the Atlas (ws_robot_atlas.py, behind the Robot vacuum add-on): its state and the
    # cleaning presets, for any logged-in user, as Home Assistant's own vacuum controls are; a start needs the confirm.
    from .ws_robot_atlas import WS_COMMANDS as _robot_atlas_commands
    for _cmd in _robot_atlas_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The house's robot vacuums, up to five (ws_robot_fleet.py, robot_fleet.py): the list for anyone, adding (behind
    # the Robot vacuum add-on) and removing for administrators.
    from .ws_robot_fleet import WS_COMMANDS as _robot_fleet_commands
    for _cmd in _robot_fleet_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Lofts a room scan shows (scan_lofts.py): the card's facts, Keep, Not a loft and Undo, for administrators.
    from .scan_lofts import WS_COMMANDS as _scan_lofts_commands
    for _cmd in _scan_lofts_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Stairs a room scan shows (scan_stairs.py), a scan's history and a new scan's comparison (scan_history.py), and the
    # floor-stacking check (floor_stack.py), for administrators.
    from .floor_stack import WS_COMMANDS as _floor_stack_commands
    from .scan_history import WS_COMMANDS as _scan_history_commands
    from .scan_stairs import WS_COMMANDS as _scan_stairs_commands
    for _cmd in (*_scan_stairs_commands, *_scan_history_commands, *_floor_stack_commands):
        websocket_api.async_register_command(hass, _cmd)
    websocket_api.async_register_command(hass, ws_model_get)
    websocket_api.async_register_command(hass, ws_model_update)
    websocket_api.async_register_command(hass, ws_room_height_set)
    websocket_api.async_register_command(hass, ws_object_label_set)
    websocket_api.async_register_command(hass, ws_object_label_delete)
    websocket_api.async_register_command(hass, ws_object_label_list)
    websocket_api.async_register_command(hass, ws_radio_area_set)
    websocket_api.async_register_command(hass, ws_radio_lost_set)
    websocket_api.async_register_command(hass, ws_radio_disabled_set)
    websocket_api.async_register_command(hass, ws_radio_reset)
    websocket_api.async_register_command(hass, ws_follow_alert_get)
    websocket_api.async_register_command(hass, ws_follow_alert_save)
    websocket_api.async_register_command(hass, ws_follow_alert_delete)
    websocket_api.async_register_command(hass, ws_alert_places_save_now)
    websocket_api.async_register_command(hass, ws_follow_alert_alarms_remove)
    websocket_api.async_register_command(hass, ws_area_delete)
    websocket_api.async_register_command(hass, ws_entity_delete)
    websocket_api.async_register_command(hass, ws_room_tag_purge_missing)
    websocket_api.async_register_command(hass, ws_integration_reload)
    websocket_api.async_register_command(hass, ws_calibration_get)
    websocket_api.async_register_command(hass, ws_calibration_unpinned_auto_remove)
    websocket_api.async_register_command(hass, ws_calibration_room_walk_preview)
    websocket_api.async_register_command(hass, ws_calibration_room_walk_save)
    websocket_api.async_register_command(hass, ws_calibration_room_walk_remove)
    websocket_api.async_register_command(hass, ws_calibration_save_point)
    websocket_api.async_register_command(hass, ws_calibration_delete_point)
    websocket_api.async_register_command(hass, ws_calibration_clear)
    websocket_api.async_register_command(hass, ws_calibration_clear_map)
    websocket_api.async_register_command(hass, ws_object_evict)
    websocket_api.async_register_command(hass, ws_calibration_compute_model)
    websocket_api.async_register_command(hass, ws_calibration_retrain_rf)
    websocket_api.async_register_command(hass, ws_calibration_swap_radio)
    websocket_api.async_register_command(hass, ws_calibration_move_points)
    websocket_api.async_register_command(hass, ws_calibration_remove_checks)
    websocket_api.async_register_command(hass, ws_calibration_change_undo)
    websocket_api.async_register_command(hass, ws_calibration_relearn_radio)
    websocket_api.async_register_command(hass, ws_calibration_beacon_profiles)
    websocket_api.async_register_command(hass, ws_calibration_health_check)
    websocket_api.async_register_command(hass, ws_movement_history_get)
    websocket_api.async_register_command(hass, ws_lost_and_found_get)
    websocket_api.async_register_command(hass, ws_lost_and_found_forget)
    websocket_api.async_register_command(hass, ws_traceback_get)
    websocket_api.async_register_command(hass, ws_traceback_objects)
    websocket_api.async_register_command(hass, ws_insights_get)
    websocket_api.async_register_command(hass, ws_vacation_log_get)
    websocket_api.async_register_command(hass, ws_vacation_preview)
    websocket_api.async_register_command(hass, ws_vacation_lights)
    # The Atlas WLED card's Advanced tab — a safe proxy to the device (ws_wled.py).
    from .ws_wled import async_register as _wled_register
    _wled_register(hass)
    # Power teams: a wall dimmer and the smart bulbs it feeds, as one light (power_team.py).
    from .power_team import async_register as _power_team_register
    _power_team_register(hass)
    # The Atlas "Test emergency lighting" button (emergency_test.py).
    from .emergency_test import WS_COMMANDS as _emergency_commands
    for _cmd in _emergency_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Guest tags (ws_guests.py) — off until chosen in Settings; get works, the rest refuse while off.
    from .ws_guests import WS_COMMANDS as _guest_commands
    for _cmd in _guest_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Lights follow people (lights_follow.py) — off by default; reading it works either way.
    from .lights_follow import ws_lights_follow_get
    websocket_api.async_register_command(hass, ws_lights_follow_get)
    # Tell a person (tell.py) — off by default; status says so, send and cancel refuse while off.
    from .tell import WS_COMMANDS as _tell_commands
    for _cmd in _tell_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Ripple's link overlay (ripple.py, #108): anyone, as the Atlas; reads only, and nothing while Ripple isn't read.
    from .ripple import WS_COMMANDS as _ripple_commands
    for _cmd in _ripple_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The rooms' connections (room_connections.py): get works for anyone and writes nothing; set is the owner's edit.
    from .room_connections import WS_COMMANDS as _room_connection_commands
    for _cmd in _room_connection_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Sub-zones (ws_subzones.py) — normally off; list works, the rest refuse while off.
    from .ws_subzones import WS_COMMANDS as _subzone_commands
    for _cmd in _subzone_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Live Aboard, the 3D house (ws_house3d.py) — normally off; get works, the rest refuse while off.
    from .ws_house3d import WS_COMMANDS as _house3d_commands
    for _cmd in _house3d_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Live Aboard's import preview (ws_house3d_import.py): a .sh3d's doors, windows and furniture; writes nothing.
    from .ws_house3d_import import WS_COMMANDS as _house3d_import_commands
    for _cmd in _house3d_import_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Its shared furniture library (ws_house3d_library.py) — no library call unless its own switch is on too.
    from .ws_house3d_library import WS_COMMANDS as _house3d_library_commands
    for _cmd in _house3d_library_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Its photo step (ws_house3d_photo.py): the customer's own AI Task reads a photo; stores nothing.
    from .ws_house3d_photo import WS_COMMANDS as _house3d_photo_commands
    for _cmd in _house3d_photo_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Floors from the robot vacuum (robot_floors.py): its floor types, and its photos read by the same AI Task; stores nothing.
    from .robot_floors import WS_COMMANDS as _robot_floors_commands
    for _cmd in _robot_floors_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Stairs read off a floor plan by the same AI Task (ws_house3d_stairs.py, Settings → AI); stores nothing.
    from .ws_house3d_stairs import WS_COMMANDS as _house3d_stairs_commands
    for _cmd in _house3d_stairs_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Add data via plans (ws_plan_ai.py, experimental, off by default): the plan AI's sessions and verdicts; never the house.
    from .ws_plan_ai import WS_COMMANDS as _plan_ai_commands
    for _cmd in _plan_ai_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Let Claude draw your rooms (ai_wizard.py): the rule's answer for this screen; admins only, nothing asks yet.
    from .ai_wizard import WS_COMMANDS as _ai_wizard_commands
    for _cmd in _ai_wizard_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The AI credit tracker (ai_usage.py, experimental): this month's AI reads for Settings → AI; admins only.
    from .ai_usage import WS_COMMANDS as _ai_usage_commands
    for _cmd in _ai_usage_commands:
        websocket_api.async_register_command(hass, _cmd)
    # OS 2 Local for Control4, the specialty add-on (c4local_install.py): its status, update check, install and undo;
    # admins only, nothing runs unless one presses.
    from .c4local_install import WS_COMMANDS as _c4local_commands
    for _cmd in _c4local_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Energy, the add-on (energy.py, off by default): the rooms' and devices' power from Home Assistant's Energy setup
    # (any logged-in user), and who was home at spikes (an administrator's).
    from .energy import WS_COMMANDS as _energy_commands
    for _cmd in _energy_commands:
        websocket_api.async_register_command(hass, _cmd)
    # A robot vacuum's setup without its maker's app (ws_robot_setup.py, the Robot vacuum add-on, an administrator's):
    # map this floor, name its rooms.
    from .ws_robot_setup import WS_COMMANDS as _robot_setup_commands
    for _cmd in _robot_setup_commands:
        websocket_api.async_register_command(hass, _cmd)
    # A robot cleaning Home Assistant's areas: the ties of its rooms to them PadSpan proposes, written into Home
    # Assistant on the owner's confirm only (ws_robot_areas.py, the Robot vacuum add-on, an administrator's).
    from .ws_robot_areas import WS_COMMANDS as _robot_area_commands
    for _cmd in _robot_area_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The robot vacuum's Beacon improvement program (ws_robot_beacon.py, off by default): its settings, results, the
    # download of its readings and the held answer; administrators only.
    from .ws_robot_beacon import WS_COMMANDS as _robot_beacon_commands
    for _cmd in _robot_beacon_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The Cleanup card (ws_cleanup.py, 2026-12-11): suspected bad points and receivers, the owner's careful changes and
    # their Undo; administrators only, a change with the Robot vacuum add-on.
    from .ws_cleanup import WS_COMMANDS as _cleanup_commands
    for _cmd in _cleanup_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The iPhone app's Walk for true positions (lidar_walk.py, 2026-12-23): a walk's readings sampled live and saved as
    # calibration points after a backup; administrators only.
    from .lidar_walk import WS_COMMANDS as _lidar_walk_commands
    for _cmd in _lidar_walk_commands:
        websocket_api.async_register_command(hass, _cmd)
    # Its tightening (ws_robot_tighten.py, both switches off by default): the room's floor on its own and the robot's
    # room corrections, their Undo and roll back; administrators only.
    from .ws_robot_tighten import WS_COMMANDS as _robot_tighten_commands
    for _cmd in _robot_tighten_commands:
        websocket_api.async_register_command(hass, _cmd)
    websocket_api.async_register_command(hass, ws_flood_reset)
    # "Use the Zigbee2MQTT one": the kept copy of a Zigbee device in two integrations takes its duplicate's place (zigbee_twins.py).
    from .zigbee_twins import WS_COMMANDS as _twin_commands
    for _cmd in _twin_commands:
        websocket_api.async_register_command(hass, _cmd)
    # The Overview's accuracy tips (setup_checks.py): the setup steps the report finds skipped most; and which rooms
    # overlap, for Mapping's Edit and Layout.
    from .setup_checks import WS_COMMANDS as _setup_tip_commands
    # Carry-along (plan_carry.py): what was placed on a plan, moved with it when asked.
    from .plan_carry import WS_COMMANDS as _plan_carry_commands
    for _c in _plan_carry_commands:
        websocket_api.async_register_command(hass, _c)
    from .plan_carry import attach as _plan_carry_attach
    _plan_carry_attach(hass)
    # A room scan corrects its room and its plan's scale (scan_correct.py): previewed, done and undone only when asked.
    from .scan_correct import WS_COMMANDS as _scan_correct_commands
    for _c in _scan_correct_commands:
        websocket_api.async_register_command(hass, _c)
    for _cmd in _setup_tip_commands:
        websocket_api.async_register_command(hass, _cmd)
    # A motion sensor's last real change across an offline blip (motion_reconnects.py).
    from .motion_reconnects import ws_motion_reconnects
    websocket_api.async_register_command(hass, ws_motion_reconnects)
    # When each temperature and humidity sensor last reported, for a reading that holds steady (sensor_reports.py).
    from .sensor_reports import ws_sensor_reports
    websocket_api.async_register_command(hass, ws_sensor_reports)
    # The house's revision, moved by every save of what the screens draw the house from (house_rev.py).
    from .house_rev import ws_house_rev
    websocket_api.async_register_command(hass, ws_house_rev)
    # Open screens: listed, reloaded and spoken to (screens.py, off by default).
    from .screens import register_ws as _screens_ws
    _screens_ws(hass)
    websocket_api.async_register_command(hass, ws_notify_services_list)
    websocket_api.async_register_command(hass, ws_notify_test)
    websocket_api.async_register_command(hass, ws_adaptive_status_get)
    websocket_api.async_register_command(hass, ws_adaptive_fingerprints_get)
    websocket_api.async_register_command(hass, ws_adaptive_reset)
    websocket_api.async_register_command(hass, ws_suspend_databases)
    websocket_api.async_register_command(hass, ws_unsuspend_databases)
    websocket_api.async_register_command(hass, ws_positioning_diag)
    websocket_api.async_register_command(hass, ws_propagation_health)
    websocket_api.async_register_command(hass, ws_system_critics)
    websocket_api.async_register_command(hass, ws_location_health)
    websocket_api.async_register_command(hass, ws_store_backup_create)
    websocket_api.async_register_command(hass, ws_store_backup_list)
    websocket_api.async_register_command(hass, ws_store_backup_restore)
    websocket_api.async_register_command(hass, ws_store_backup_delete)
    websocket_api.async_register_command(hass, ws_ha_entities_audit)
    websocket_api.async_register_command(hass, ws_quiet_errors)
    websocket_api.async_register_command(hass, ws_logs_get)
    websocket_api.async_register_command(hass, ws_private_ble_status)
    websocket_api.async_register_command(hass, ws_irk_add)
    websocket_api.async_register_command(hass, ws_irk_validate)
    websocket_api.async_register_command(hass, ws_irk_auto_detect)
    websocket_api.async_register_command(hass, ws_irk_remove)
    websocket_api.async_register_command(hass, ws_private_ble_add_irk)
    websocket_api.async_register_command(hass, ws_private_ble_delete_irk)
    # The iPhone key reader (ws_key_reader.py): a reader's hello, waiting for a phone, and the keys it offers, saved
    # as the key reader's steps save one; administrators only.
    from .ws_key_reader import WS_COMMANDS as _key_reader_commands
    for _cmd in _key_reader_commands:
        websocket_api.async_register_command(hass, _cmd)
    websocket_api.async_register_command(hass, ws_objects_clear_history)
    websocket_api.async_register_command(hass, ws_device_how_known)
    websocket_api.async_register_command(hass, ws_findmy_unlink)
    websocket_api.async_register_command(hass, ws_label_link_answer)
    websocket_api.async_register_command(hass, ws_label_link_undo)
    websocket_api.async_register_command(hass, ws_label_link_hint_off)
    websocket_api.async_register_command(hass, ws_companion_discover)
    websocket_api.async_register_command(hass, ws_companion_follow)
    websocket_api.async_register_command(hass, ws_companion_unfollow)
    websocket_api.async_register_command(hass, ws_my_apple_devices)
    websocket_api.async_register_command(hass, ws_tags_status)
    websocket_api.async_register_command(hass, ws_factory_reset)
    websocket_api.async_register_command(hass, ws_bright_import_status)
    websocket_api.async_register_command(hass, ws_bright_import)
    websocket_api.async_register_command(hass, ws_telemetry_preview)
    websocket_api.async_register_command(hass, ws_telemetry_event)
    websocket_api.async_register_command(hass, ws_telemetry_send_now)
    websocket_api.async_register_command(hass, ws_telemetry_reset_id)
    websocket_api.async_register_command(hass, ws_install_base)
    # "Become a tester": its own commands, apart from the report's (tester.py)
    websocket_api.async_register_command(hass, ws_tester_status)
    websocket_api.async_register_command(hass, ws_tester_preview)
    websocket_api.async_register_command(hass, ws_tester_signup)
    websocket_api.async_register_command(hass, ws_tester_withdraw)
    websocket_api.async_register_command(hass, ws_tester_leave_preview)
    # Phase 1: positioning fabric commands
    websocket_api.async_register_command(hass, ws_fabric_scanner_remove)
    websocket_api.async_register_command(hass, ws_fabric_beacon_remove)
    websocket_api.async_register_command(hass, ws_fabric_beacon_position_set)
    websocket_api.async_register_command(hass, ws_fabric_light_position_set)
    websocket_api.async_register_command(hass, ws_fabric_light_height_set)
    websocket_api.async_register_command(hass, ws_fabric_beacon_height_set)
    websocket_api.async_register_command(hass, ws_fabric_light_remove)
    websocket_api.async_register_command(hass, ws_fabric_room_add)
    websocket_api.async_register_command(hass, ws_fabric_room_remove)
    websocket_api.async_register_command(hass, ws_fabric_sync_mode_set)
    # Phase 2: real-world spatial model commands
    websocket_api.async_register_command(hass, ws_fabric_scanner_position_set)
    websocket_api.async_register_command(hass, ws_fabric_scanners_place)
    websocket_api.async_register_command(hass, ws_receivers_to_rooms)
    websocket_api.async_register_command(hass, ws_fabric_floor_elevations_set)
    websocket_api.async_register_command(hass, ws_fabric_scanner_z_set)
    websocket_api.async_register_command(hass, ws_fabric_correct_room)
    websocket_api.async_register_command(hass, ws_fabric_rooms_merge)
    websocket_api.async_register_command(hass, ws_fabric_rooms_reconcile)
    websocket_api.async_register_command(hass, ws_fabric_floor_finalize)
    websocket_api.async_register_command(hass, ws_fabric_truth_candidates)
    websocket_api.async_register_command(hass, ws_fabric_rf_barrier_set)
    websocket_api.async_register_command(hass, ws_fabric_rf_barrier_remove)
    websocket_api.async_register_command(hass, ws_fabric_rf_barrier_rails_stamp)
    websocket_api.async_register_command(hass, ws_fabric_open_edges_apply)
    websocket_api.async_register_command(hass, ws_fabric_map_transform_set)
    websocket_api.async_register_command(hass, ws_fabric_map_reanchor)
    websocket_api.async_register_command(hass, ws_occupancy_estimate)
    websocket_api.async_register_command(hass, ws_occupancy_train)
    websocket_api.async_register_command(hass, ws_occupancy_scale_clear)
    websocket_api.async_register_command(hass, ws_fabric_health)
    websocket_api.async_register_command(hass, ws_fabric_resync)
    websocket_api.async_register_command(hass, ws_radio_audit)
    websocket_api.async_register_command(hass, ws_fabric_reset_spatial)
    websocket_api.async_register_command(hass, ws_device_registry_list)
    websocket_api.async_register_command(hass, ws_device_registry_migrate)
    websocket_api.async_register_command(hass, ws_device_registry_merge)
    websocket_api.async_register_command(hass, ws_device_registry_label_set)
    websocket_api.async_register_command(hass, ws_device_registry_add_identity)
    websocket_api.async_register_command(hass, ws_device_registry_delete)
    websocket_api.async_register_command(hass, ws_parked_things)
    websocket_api.async_register_command(hass, ws_espresense_companion_import)
    # Forensics (opt-in time-window presence queries; Pro licence gated)
    websocket_api.async_register_command(hass, ws_forensics_query)
    websocket_api.async_register_command(hass, ws_forensics_stats)
    websocket_api.async_register_command(hass, ws_forensics_clear)
    websocket_api.async_register_command(hass, ws_forensics_license_activate)
    websocket_api.async_register_command(hass, ws_forensics_license_reveal)
    websocket_api.async_register_command(hass, ws_licence_homes)
    websocket_api.async_register_command(hass, ws_trial_start)
    websocket_api.async_register_command(hass, ws_trial_end_used)
    websocket_api.async_register_command(hass, ws_pro_invite_claim)
    websocket_api.async_register_command(hass, ws_pro_invite_decline)
    # RSSI vector capture (opt-in session recorder; replay fixtures)
    websocket_api.async_register_command(hass, ws_capture_start)
    websocket_api.async_register_command(hass, ws_capture_stop)
    websocket_api.async_register_command(hass, ws_capture_status)
    websocket_api.async_register_command(hass, ws_capture_mark)
    websocket_api.async_register_command(hass, ws_capture_list)
    websocket_api.async_register_command(hass, ws_capture_get)
    websocket_api.async_register_command(hass, ws_capture_delete)
    websocket_api.async_register_command(hass, ws_capture_replay)
    # Last: every command above, however it was registered, behind the phone-key guard (ws_common.keys_guarded).
    guard_every_command(hass)
    _ensure_log_handler()
    _LOGGER.debug("PadSpan HA websocket commands registered")

# ── Status / Diagnostics / Version ─────────────────────────────────────────────

@websocket_api.websocket_command({"type": "padspan_ha/status"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_status(hass: HomeAssistant, connection, msg) -> None:
    """Return the coordinator's current state dict for the Manage → Health tab."""
    coord = hass.data.get(DOMAIN, {}).get("coordinator")
    entries = []
    if coord:
        entries.append(coord.as_dict())
    connection.send_result(msg["id"], {"entries": entries})


@websocket_api.websocket_command({"type": "padspan_ha/version"})
@websocket_api.async_response
async def ws_version(hass: HomeAssistant, connection, msg) -> None:
    """Return version info.  BUILD_ID is a YYYYMMDDTHHMMSSZ cache-buster for JS imports."""
    connection.send_result(msg["id"], {"version": VERSION, "build_version": BUILD_VERSION, "build_id": BUILD_ID})


@websocket_api.websocket_command({"type": "padspan_ha/model_get"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_model_get(hass: HomeAssistant, connection, msg) -> None:
    """Return floors from HA floor registry, areas from HA area registry, and per-room metadata."""
    # --- Floors: prefer HA floor registry (HA 2024.4+), fall back to ModelStore (the starter house reads the same) ---
    from .starter_house import house_floors  # noqa: PLC0415
    floors: list[dict[str, Any]] = house_floors(hass)

    # Overlay stored elevation data (ModelStore) onto the registry floors —
    # the registry knows names and levels, the ModelStore knows heights.
    _mdl_el = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if _mdl_el:
        _stored = {str(f.get("id")): f for f in _mdl_el.floors() if isinstance(f, dict)}
        for _fl in floors:
            _sf = _stored.get(str(_fl.get("id")))
            if _sf:
                # "level" too: it is the key _ordered_floors stacks by, so a
                # frontend that sorts without it shows the floors in a
                # different order than the elevations were derived in.
                for _k in ("level", "floor_to_floor_m", "base_elevation_m"):
                    if _k in _sf:
                        _fl[_k] = _sf[_k]

    # --- Areas: from HA area registry ---
    areas: list[dict[str, Any]] = []
    try:
        ar_r = area_registry.async_get(hass)
        # An area with no floor in Home Assistant says so (None): it is offered on every floor (Mapping → Edit's room
        # list); renaming its floor "main" here hid it from every other floor's plan (review 2026-11-11).
        areas = [
            {"id": a.id, "name": a.name, "floor_id": getattr(a, "floor_id", None) or None}
            for a in sorted(ar_r.async_list_areas(), key=lambda x: x.name)
        ]
    except Exception:
        _quiet_error("websocket:model_get_areas")
        pass

    # --- Room meta: from ModelStore ---
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    room_meta = mdl.room_meta() if mdl else {}

    # ── Fabric data (Phase 1 + Phase 2 decoupling) ─────────────────────────
    scanners = mdl.data.get("scanners", {}) if mdl else {}
    room_adjacency = mdl.data.get("room_adjacency", {}) if mdl else {}
    fabric_sync_mode = mdl.data.get("fabric_sync_mode", "auto") if mdl else "auto"
    scanner_positions_m = mdl.scanner_positions_m() if mdl else {}
    room_geometry_m = mdl.room_geometry_m() if mdl else {}
    rf_barriers_m = mdl.rf_barriers_m() if mdl else []
    map_transforms = mdl.data.get("map_transforms", {}) if mdl else {}
    beacon_positions_m = mdl.beacon_positions_m() if mdl else {}
    _fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
    fabric_floors = _fab.floors_status() if _fab else {}

    connection.send_result(msg["id"], {
        "floors": floors, "areas": areas, "room_meta": room_meta,
        "scanners": scanners, "room_adjacency": room_adjacency,
        "fabric_sync_mode": fabric_sync_mode,
        "scanner_positions_m": scanner_positions_m,
        "light_positions_m": mdl.light_positions_m() if mdl else {},
        # The devices whose height in Live Aboard's file no view reads any
        # more (a record's decided height removed since: fabric_store).
        "light_heights_gone": mdl.light_heights_gone() if mdl else [],
        "room_geometry_m": room_geometry_m,
        "rf_barriers_m": rf_barriers_m,
        "map_transforms": map_transforms,
        "beacon_positions_m": beacon_positions_m,
        "fabric_floors": fabric_floors,
        "floor_elevations": _mdl_el.floor_base_elevations_m() if _mdl_el else {},
        # When this HA process came up (stamped in async_setup) — the Lights
        # map's "a last_changed at or before boot is not a motion event" gate.
        "ha_started_at": hass.data.get(DOMAIN, {}).get("started_at"),
        # The house's metre scale, stored. The panel used to work it out for
        # itself, in `stack_transform.js`'s metreAnchor, from the maps and
        # their transforms — a second implementation of the same measurement,
        # which is how the reader and the writer came to be able to pick
        # different maps. There is one number and this is where it comes from.
        "world_gauge": mdl.world_gauge() if mdl else {"m_per_unit": None, "source_map_id": None},
    })


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/model_update",
        vol.Optional("floors"): list,  # accepted for schema compat; ignored — floors come from HA
        vol.Optional("room_meta"): vol.All(dict, shallow, vol.Length(max=ROOMS_MAX)),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_model_update(hass: HomeAssistant, connection, msg) -> None:
    """Update room_meta (color, floor assignment). Floors are read-only from HA floor registry."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model_store", NOT_LOADED_MESSAGE)
        return
    updated = await mdl.async_update(room_meta=msg.get("room_meta"))
    connection.send_result(msg["id"], updated)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/room_height_set",
        vol.Required("room"): vol.All(str, vol.Length(min=1, max=120)),
        # Metres from the room's floor to the top of its space; null = its floor's.
        vol.Optional("height_m"): vol.Any(None, vol.Coerce(float)),
        # Split level (0.38.190): how far its floor sits above its floor's; null = level.
        vol.Optional("floor_raise_m"): vol.Any(None, vol.Coerce(float)),
        # An outdoor space's surface (model_store.ROOM_SURFACES); null = standard.
        vol.Optional("surface"): vol.Any(None, vol.In(ROOM_SURFACES)),
        # What kind of space (presence_rules.ROOM_SPACES); null = worked out.
        vol.Optional("space"): vol.Any(None, vol.In(ROOM_SPACES)),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_room_height_set(hass: HomeAssistant, connection, msg) -> None:
    """Set one room's own height (room_meta[room].height_m) for Live Aboard:
    a double-height living room, a hall under a mezzanine, on a floor that
    keeps its normal height. Kept 1.5 m to 30 m (ROOM_HEIGHT_MAX_M); null clears it.
    Drawing only: positioning reads the floors' heights, never this."""
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if not mdl:
        connection.send_error(msg["id"], "no_model_store", NOT_LOADED_MESSAGE)
        return
    if not any(k in msg for k in ("height_m", "floor_raise_m", "surface", "space")):
        connection.send_error(msg["id"], "invalid", "Nothing to change: give a height, a floor raise, a surface or a space.")
        return
    if msg.get("space") is not None:
        # A room on an Outside floor is outside ground: no kind to choose.
        geo = (mdl.room_geometry_m() or {}).get(msg["room"]) or {}
        floor = geo.get("floor_id") or (mdl.room_meta().get(msg["room"]) or {}).get("floor_id")
        if outdoor_kind(msg["room"], floor) == "ground":
            connection.send_error(msg["id"], "invalid", **refusal("{room} is on an outdoor floor: it is outside ground.", room=msg["room"]))
            return
    out: dict[str, Any] = {"ok": True, "room": msg["room"]}
    for key in ("height_m", "floor_raise_m"):
        v = msg.get(key)
        if v is not None and not math.isfinite(v):
            connection.send_error(msg["id"], "invalid", ("The height must be a number of metres, or empty." if key == "height_m"
                                  else "The floor raise must be a number of metres, or empty."))
            return
    if "height_m" in msg:
        ok, out["height_m"] = await mdl.async_set_room_height(msg["room"], msg["height_m"])
        if not ok:
            connection.send_error(msg["id"], "not_found", **refusal("{room} is not a room on the map.", room=msg["room"]))
            return
    if "floor_raise_m" in msg:
        ok, out["floor_raise_m"] = await mdl.async_set_room_raise(msg["room"], msg["floor_raise_m"])
        if not ok:
            connection.send_error(msg["id"], "not_found", **refusal("{room} is not a room on the map.", room=msg["room"]))
            return
    if "surface" in msg:
        ok, out["surface"] = await mdl.async_set_room_surface(msg["room"], msg["surface"])
        if not ok:
            connection.send_error(msg["id"], "not_found", **refusal("{room} is not a room on the map.", room=msg["room"]))
            return
    if "space" in msg:
        ok, out["space"] = await mdl.async_set_room_space(msg["room"], msg["space"])
        if not ok:
            connection.send_error(msg["id"], "not_found", **refusal("{room} is not a room on the map.", room=msg["room"]))
            return
    connection.send_result(msg["id"], out)


# ── Settings Helpers ───────────────────────────────────────────────────────────


# ── Live Snapshot ──────────────────────────────────────────────────────────────
# This is the MAIN data pipeline: assembles everything the UI needs from HA state,
# BLE advertisements, device/entity registries, calibration, and object history.
# Called every 5s by the panel's poll loop and on demand by other handlers.


# ── Maps CRUD ──────────────────────────────────────────────────────────────────



# ── Object Labelling ───────────────────────────────────────────────────────────


# ── Forensics (opt-in time-window presence queries — issue #55) ───────────────
# Data comes from ForensicsStore (real recorded sessions) with a lower-
# confidence fallback over the object-history cache's first/last-seen span.
# NOTHING here ships in live_snapshot; these are on-demand queries only.


# ── RSSI Vector Capture ────────────────────────────────────────────────────────
# Session recorder for offline replay.  Off by default; a session only exists
# because an operator started one, and it stops itself at 60 min or 25 MB.
# Export runs over this websocket rather than an HTTP view — the integration
# registers none, and .storage is not reachable from the two static dirs
# panel.py mounts.


# ── Radio / Scanner Management ─────────────────────────────────────────────────


# ── Follow / Alert Configuration ───────────────────────────────────────────────


@websocket_api.websocket_command({"type": "padspan_ha/integration_reload"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_integration_reload(hass: HomeAssistant, connection, msg) -> None:
    """Reload the PadSpan HA config entry."""
    reloaded = 0
    for entry in hass.config_entries.async_entries(DOMAIN):
        try:
            await hass.config_entries.async_reload(entry.entry_id)
            reloaded += 1
        except Exception as e:
            _LOGGER.warning("PadSpan HA reload failed for %s: %s", entry.entry_id, e)
    connection.send_result(msg["id"], {"ok": True, "reloaded": reloaded})


# ── Calibration WebSocket Handlers ────────────────────────────────────────────
# Calibration data is SACRED (see feedback_calibration_data.md).  Beacon captures
# are cumulative — old positions must never be deleted, only new ones added.
# The CalibrationStore holds per-position RSSI fingerprints that power the k-NN
# and Random Forest positioning algorithms.


# ═══════════════════════════════════════════════════════════════════════════════
# Movement history
# ═══════════════════════════════════════════════════════════════════════════════

@websocket_api.websocket_command({
    "type": "padspan_ha/movement_history_get",
    vol.Optional("device"): str,
    # At most 200 entries a request (the History tab's own page); more, or
    # less than one, is brought to the nearest end.
    vol.Optional("limit", default=100): vol.All(int, vol.Clamp(min=1, max=200)),
})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_movement_history_get(hass: HomeAssistant, connection, msg) -> None:
    """Return recent movement history entries."""
    from .const import DATA_MOVEMENT
    mv = hass.data.get(DOMAIN, {}).get(DATA_MOVEMENT)
    if not mv:
        connection.send_result(msg["id"], {"entries": []})
        return
    device = msg.get("device")
    limit = msg.get("limit", 100)
    entries = mv.get_history(device=device, limit=limit)
    connection.send_result(msg["id"], {"entries": entries})


# ═══════════════════════════════════════════════════════════════════════════════
# Lost and found (gap #10, best-in-class roadmap)
# ═══════════════════════════════════════════════════════════════════════════════

@websocket_api.websocket_command({"type": "padspan_ha/lost_and_found_get"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_lost_and_found_get(hass: HomeAssistant, connection, msg) -> None:
    """Return every object's last-confirmed room + when — persisted, never
    reset to Unknown (see lost_and_found_store.py's own header)."""
    from .const import DATA_LOST_AND_FOUND
    lf = hass.data.get(DOMAIN, {}).get(DATA_LOST_AND_FOUND)
    connection.send_result(msg["id"], {"records": lf.get_all() if lf else {}})


@websocket_api.websocket_command({
    "type": "padspan_ha/lost_and_found_forget",
    vol.Required("key"): str,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_lost_and_found_forget(hass: HomeAssistant, connection, msg) -> None:
    """Explicitly clear one object's lost-and-found record."""
    from .const import DATA_LOST_AND_FOUND
    lf = hass.data.get(DOMAIN, {}).get(DATA_LOST_AND_FOUND)
    if lf:
        await lf.forget(msg["key"])
    connection.send_result(msg["id"], {"ok": True})


# Traceback playback
# ═══════════════════════════════════════════════════════════════════════════════

@websocket_api.websocket_command({
    "type": "padspan_ha/traceback_get",
    vol.Optional("start_ts"): vol.Coerce(float),
    vol.Optional("end_ts"): vol.Coerce(float),
    vol.Optional("obj_key"): str,
    # At most 4,000 frames a request (what Traceback asks for); a longer
    # window is thinned to that many, never cut short.
    vol.Optional("max_frames", default=4000): vol.All(int, vol.Clamp(min=1, max=4000)),
})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_traceback_get(hass: HomeAssistant, connection, msg) -> None:
    """Return traceback position frames for playback."""
    from .const import DATA_TRACEBACK
    tb = hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
    if not tb:
        connection.send_result(msg["id"], {"frames": [], "range": {"start": 0, "end": 0, "count": 0}})
        return
    frames, matched = await tb.async_get_frames(
        start_ts=msg.get("start_ts"),
        end_ts=msg.get("end_ts"),
        obj_key=msg.get("obj_key"),
        max_frames=msg.get("max_frames", 4000),
        with_count=True,
    )
    connection.send_result(msg["id"], {
        "frames": frames,
        # Frames the window held before evenly thinning to max_frames.
        "matched": matched,
        "range": await tb.async_get_time_range(),
    })


@websocket_api.websocket_command({"type": "padspan_ha/traceback_objects"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_traceback_objects(hass: HomeAssistant, connection, msg) -> None:
    """Return all object keys seen in traceback history."""
    from .const import DATA_TRACEBACK
    tb = hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
    if not tb:
        connection.send_result(msg["id"], {"objects": [], "range": {"start": 0, "end": 0, "count": 0}})
        return
    connection.send_result(msg["id"], {
        "objects": await tb.async_get_object_keys(),
        "range": await tb.async_get_time_range(),
    })


# Room-dwell analytics — Insights tab (gap #4, best-in-class roadmap)
# ═══════════════════════════════════════════════════════════════════════════════

@websocket_api.websocket_command({
    "type": "padspan_ha/insights_get",
    vol.Optional("days", default=7): vol.All(int, vol.Range(min=1, max=7)),
})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_insights_get(hass: HomeAssistant, connection, msg) -> None:
    """Aggregate TracebackStore frames into time-in-room / entries / occupancy.

    Days is capped at 7 — TracebackStore itself only retains 7 days
    (traceback_store.py's MAX_AGE_S), so asking for more would silently
    return the same data, not a longer history.
    """
    import time as _time
    from .const import DATA_TRACEBACK
    tb = hass.data.get(DOMAIN, {}).get(DATA_TRACEBACK)
    if not tb:
        connection.send_result(msg["id"], {"objects": {}, "days": [], "dwell": {}, "entries": {}, "occupancy": {}})
        return
    days = msg.get("days", 7)
    end_ts = _time.time()
    start_ts = end_ts - days * 86400
    # Every frame, unthinned (thinning would corrupt per-day time-in-room),
    # streamed from Traceback's files in the executor.
    tz_name = getattr(hass.config, "time_zone", None) or "UTC"
    stats = await tb.async_dwell(start_ts, end_ts, tz_name)
    connection.send_result(msg["id"], stats)


# Vacation Mode's own switching — Traceback's Full house activity marks it
# ═══════════════════════════════════════════════════════════════════════════════

@websocket_api.websocket_command({
    "type": "padspan_ha/vacation_log_get",
    vol.Required("start_ts"): vol.Coerce(float),
    vol.Required("end_ts"): vol.Coerce(float),
})
@websocket_api.async_response
async def ws_vacation_log_get(hass: HomeAssistant, connection, msg) -> None:
    """What Vacation Mode switched in [start_ts, end_ts], and the spans it was
    on — so the house history can tell its switching from a person's
    (vacation_mode.py's VacationLog; the recorder itself cannot)."""
    from .const import DATA_SETTINGS
    from .vacation_mode import _VM_LOG
    dom = hass.data.get(DOMAIN, {})
    log = dom.get(_VM_LOG)
    actions = await log.async_between(msg["start_ts"], msg["end_ts"]) if log else []
    st = dom.get(DATA_SETTINGS)
    data = st.data if st else {}
    periods = [list(p) for p in (data.get("vacation_mode_periods") or [])]
    if data.get("vacation_mode_enabled") and data.get("vacation_mode_enabled_at"):
        periods.append([data["vacation_mode_enabled_at"], None])
    connection.send_result(msg["id"], {"actions": actions, "periods": periods})


@websocket_api.websocket_command({
    "type": "padspan_ha/vacation_preview",
})
@websocket_api.async_response
async def ws_vacation_preview(hass: HomeAssistant, connection, msg) -> None:
    """What Vacation Mode would switch over the next 24 hours — a read; it
    switches nothing and stores nothing (vacation_mode.async_preview)."""
    from .vacation_mode import async_preview
    from .telemetry import bump
    out = await async_preview(hass)
    if out["lights"]:
        bump(hass, "vacation_preview")
    else:
        bump(hass, "vacation_preview_empty")
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({
    "type": "padspan_ha/vacation_lights",
})
@websocket_api.async_response
async def ws_vacation_lights(hass: HomeAssistant, connection, msg) -> None:
    """The lights an evening (anchor) light can be — the ones Vacation Mode
    switches, by name (vacation_mode.eligible_lights)."""
    from .vacation_mode import eligible_lights
    connection.send_result(msg["id"], {"lights": eligible_lights(hass)})


# Flood/water-leak alarm latching (flood_latch.py) — the Atlas Reset button.
# ═══════════════════════════════════════════════════════════════════════════════

@websocket_api.websocket_command({
    "type": "padspan_ha/flood_reset",
    vol.Required("entity_id"): str,
})
@websocket_api.async_response
async def ws_flood_reset(hass: HomeAssistant, connection, msg) -> None:
    from .flood_latch import async_reset_latch
    existed = await async_reset_latch(hass, msg["entity_id"])
    connection.send_result(msg["id"], {"reset": existed})


# ═══════════════════════════════════════════════════════════════════════════════
# Notify services list
# ═══════════════════════════════════════════════════════════════════════════════

# ── Notification Service Discovery ─────────────────────────────────────────────


# ═══════════════════════════════════════════════════════════════════════════════
# Adaptive learning
# ═══════════════════════════════════════════════════════════════════════════════


@websocket_api.websocket_command({
    "type": "padspan_ha/suspend_databases",
    vol.Optional("minutes", default=60): vol.All(int, vol.Range(min=1, max=480)),
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_suspend_databases(hass: HomeAssistant, connection, msg) -> None:
    """Suspend all learned databases — raw radio + spatial centroid only."""
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    minutes = msg.get("minutes", 60)
    if coord:
        coord.suspend_databases(minutes)
        connection.send_result(msg["id"], {"ok": True, "minutes": minutes, "suspended": True})
    else:
        connection.send_result(msg["id"], {"ok": False, "error": "Coordinator not ready"})


@websocket_api.websocket_command({"type": "padspan_ha/unsuspend_databases"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_unsuspend_databases(hass: HomeAssistant, connection, msg) -> None:
    """End database suspension early — resume full pipeline."""
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    if coord:
        coord.unsuspend_databases()
        connection.send_result(msg["id"], {"ok": True, "suspended": False})
    else:
        connection.send_result(msg["id"], {"ok": False, "error": "Coordinator not ready"})


# ═══════════════════════════════════════════════════════════════════════════════
# Propagation health analysis
# ═══════════════════════════════════════════════════════════════════════════════


# ═══════════════════════════════════════════════════════════════════════════════
# Phase 4: System Self-Diagnosis ("Critics")
# ═══════════════════════════════════════════════════════════════════════════════
#
# Aggregates data from the calibration store, adaptive store, presence
# coordinator (scanner reliability), and maps store into a unified list of
# actionable diagnostic messages.  Each "critic" describes a specific issue,
# its severity, and a concrete next step.
#
# Categories:
#   room_confusion  — room pairs with high bidirectional transition counts
#   map_quality     — per-map LOO position error
#   scanner         — scanners that persistently disagree with consensus
#   calibration     — staleness, sparse coverage, scanner RSSI anomalies
#   propagation     — adaptive-store fingerprint issues


# ═══════════════════════════════════════════════════════════════════════════════
# Store Backup / Restore
# ═══════════════════════════════════════════════════════════════════════════════
#
# Backs up ALL PadSpan persistent stores + map image files into a single JSON
# blob stored via HA's built-in Storage helper.  Up to 3 backups are retained.
#
# Key design decisions:
#   - Map images are base64-encoded and included in the backup so restoring on
#     a new HA instance doesn't lose floor plan images.
#   - Restore supports selective store_keys filtering — the user can restore
#     only calibration data without overwriting their settings.
#   - In-memory store objects are hot-patched after restore so no restart is
#     needed (though HA restart is recommended for full consistency).
#   - Each store class uses different attribute names (.data, ._data, .entries,
#     .frames) so both backup and restore probe for the correct attribute.


@websocket_api.websocket_command({
    "type": "padspan_ha/logs_get",
    vol.Optional("level", default="DEBUG"): str,
    vol.Optional("limit", default=200): int,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_logs_get(hass: HomeAssistant, connection, msg) -> None:
    """Return recent PadSpan log entries from the in-memory ring buffer."""
    handler = _ensure_log_handler()
    min_level = getattr(logging, str(msg.get("level", "DEBUG")).upper(), logging.DEBUG)
    limit = min(500, max(1, int(msg.get("limit", 200))))
    filtered = [e for e in handler.records if getattr(logging, e["level"], 0) >= min_level]
    # Most recent first
    entries = list(reversed(filtered[-limit:]))
    connection.send_result(msg["id"], {"entries": entries, "total": len(handler.records)})


# ── Geometry Helpers ───────────────────────────────────────────────────────────


# ── Private BLE / IRK Management ───────────────────────────────────────────────
# IRKs (Identity Resolving Keys) let PadSpan identify phones/watches whose BLE
# MAC address rotates every ~15 minutes.  IRKs can come from HA's private_ble_device
# integration or be managed directly via PadSpan settings (irk_add/irk_remove).


# ── Auto-discover Companion App phones via BLE Transmitter ───────────────────
# The Companion App (Android + iOS) can broadcast as an iBeacon via its
# BLE Transmitter sensor.  This section discovers phones using 5 strategies:
#   1. Entity registry: sensor.*_ble_transmitter from mobile_app platform
#   2. Device registry: mobile_app devices without BLE transmitter entities
#   3. Notify services: notify.mobile_app_* always exists when app is registered
#   4. Device tracker: device_tracker.* from mobile_app (always present)
#   5. Webhook registrations: hass.data["mobile_app"] (lowest level, always exists)
# Each strategy catches progressively less-configured phones so the UI can
# guide the user through enabling BLE Transmitter step by step.


# ── HA Tags integration status ──────────────────────────────────────────────

@websocket_api.websocket_command({"type": "padspan_ha/tags_status"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_tags_status(hass: HomeAssistant, connection, msg) -> None:
    """Return HA Tags integration status and followed object tag mappings."""
    try:
        settings = _get_settings(hass)
        room_events = settings.get("tags_room_events_enabled", False)
        nfc_identify = settings.get("tags_nfc_identify_enabled", False)
        phone_autolink = settings.get("tags_phone_autolink_enabled", False)

        # Build tag_id mappings for followed objects
        from .const import DATA_DEVICE_REGISTRY  # noqa: PLC0415
        from .tag_integration import followed_tag_ids  # noqa: PLC0415
        followed = settings.get("followed_addrs") or []
        # The ids PadSpan really sends each one's room changes under: from the object it follows, as heard now.
        _coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        _objects = getattr(_coord, "data", None) if _coord is not None else None
        _objects = _objects if isinstance(_objects, dict) else {}
        obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
        # Enhanced security on, for someone who is not an administrator: a tag id only for a device this house
        # knows (labelled, or in the device registry). A tag id re-spells the key, so any other string in the list
        # could come back as a device's stand-in.
        _only_known = trims_for(hass, connection)
        _reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        mappings: list[dict] = []
        for addr in followed:
            label = addr
            if obj_store:
                entry = obj_store.get(addr)
                if entry:
                    label = entry.get("label", addr)
            known = not _only_known or bool((obj_store and obj_store.get(addr))
                                            or (_reg is not None and hasattr(_reg, "resolve") and _reg.resolve(addr)))
            # One line for each id it is sent under (a follow two devices answer to has two); none yet for one not
            # heard, by an address that may be a BLE device's or a phone's: "id_known" false, the card says so.
            tag_ids = followed_tag_ids(hass, addr, _objects)
            for tag_id in tag_ids or [""]:
                mappings.append({
                    "object_key": addr,
                    "tag_id": tag_id if known else "",
                    "label": label,
                    "id_known": bool(tag_ids),
                })

        # Check if HA tag component is loaded
        tag_available = "tag" in hass.config.components

        connection.send_result(msg["id"], {
            "tag_available": tag_available,
            "room_events_enabled": room_events,
            "nfc_identify_enabled": nfc_identify,
            "phone_autolink_enabled": phone_autolink,
            "followed_tag_mappings": mappings,
        })
    except Exception as err:
        _LOGGER.warning("tags_status failed: %s", err)
        connection.send_result(msg["id"], {
            "tag_available": False,
            "room_events_enabled": False,
            "nfc_identify_enabled": False,
            "phone_autolink_enabled": False,
            "followed_tag_mappings": [],
            "error": str(err),
        })


# ═══════════════════════════════════════════════════════════════════════════════
# Factory Reset — wipe ALL persistent data
# ═══════════════════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════════════
# Phase 1 — Positioning Fabric WS handlers
# ══════════════════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════════════
# Phase 2 — Real-world spatial model WS handlers
# ══════════════════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════════════
# Fabric Authority — batch spatial save
# ══════════════════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════════════
# Occupancy Estimation (experimental)
# ══════════════════════════════════════════════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════════════
# Fabric Health — diagnostic checks for Phase 1-3 decoupling
# ══════════════════════════════════════════════════════════════════════════════


# ── Device Registry WS Handlers ──────────────────────────────────────────────


# ══════════════════════════════════════════════════════════════════════════════
# ESPresense Companion Import
# ══════════════════════════════════════════════════════════════════════════════


