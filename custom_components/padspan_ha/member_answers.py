# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""What someone who is not a Home Assistant administrator may receive from each command while Enhanced security is on.

One declaration per command a member can call, and nothing else decides it: the guard every answer leaves through
(ws_common._KeyGuard) sends a member only what the command's declaration names, and drops the rest, so a field added
to an answer later is hidden from members until someone declares it here. Over what may go, a second net turns any
address, phone key or iBeacon UUID found in text into its stand-in (ws_common._trim); it only ever hides more.

Every padspan_ha/* command is decided in one of three ways (tests/test_member_answers.py walks them all):
  - refused to a member: `@websocket_api.require_admin` (Home Assistant refuses it, switch on or off) or
    `@admin_if_enhanced_security` (refused while the switch is on). Those are not listed here; a command that is
    neither and not listed here answers a member with Enhanced security's refusal;
  - a Shape: the fields a member may receive, where they are;
  - Nothing(reason): an answer that by its making holds nothing a member may not see; it goes through the net alone.

A Shape is written as lines of paths. `a.b.{x y z}` lets fields x, y and z of the object at a.b through; `a.b` lets
the value b through; `*` stands for the keys of a map keyed by data (rooms, floors, devices: each key goes through the
net), so `rooms.*.{name floor_id}` is a map of rooms whose values carry name and floor_id, and `heights.*` a map of
values. `a.**` lets the whole value at a through: only for what the owner draws or sets (plans, rooms, furniture,
lights' and teams' settings, the product's own constants), never for anything heard by radio, and each with its
reason. One exception, as before this list: wled_get, a WLED light's own JSON, which carries its own Wi-Fi signal and
network address (its MAC and BSSID go as stand-ins). A list goes as its items do, so a path never names one. `~f` inside braces sends field f empty (an empty
list or map), for a screen that walks it. A field declared as a value that holds an object is left out: an object
goes only as far as its fields are declared.

What a member never receives, whatever a command holds: a signal reading or distance to a receiver (under any name),
a device's address, a phone's key, an iBeacon UUID, a device's raw advertisement, and where an alert or the house's
alarms go (an e-mail address, a notify or Companion target, its name): an alert reaches a member as its events, its
rooms and how many places it goes to. Devices are named for a member by their stand-in,
which the member's screen sends back and the server turns into the real one (ws_common.trim_if_enhanced_security).
"""

from __future__ import annotations

from typing import Any, NamedTuple


class _Node:
    """One object in an answer: the fields it may carry (each a _Node), or a map keyed by data, or a value."""

    __slots__ = ("fields", "keyed", "empty", "leaf", "whole")

    def __init__(self, leaf: bool = False) -> None:
        self.fields: dict[str, _Node] = {}
        self.keyed: _Node | None = None
        self.empty: set[str] = set()
        self.leaf = leaf
        self.whole = False

    def child(self, seg: str) -> "_Node":
        if seg == "*":
            if self.fields:
                raise ValueError("an object is either a map keyed by data or has fields, not both")
            if self.keyed is None or self.keyed.leaf:
                self.keyed = _Node()
            return self.keyed
        node = self.fields.get(seg)
        if node is None or node.leaf:
            node = self.fields[seg] = _Node()
        return node

    def value(self, seg: str) -> None:
        if seg == "**":
            self.whole = True
        elif seg.startswith("~"):
            self.empty.add(seg[1:])
        elif seg == "*":
            if self.keyed is None:
                self.keyed = _Node(leaf=True)
        elif seg not in self.fields:
            self.fields[seg] = _Node(leaf=True)
        if self.keyed is not None and self.fields:
            raise ValueError("an object is either a map keyed by data or has fields, not both")


class Shape(NamedTuple):
    """What a member may receive of one command's answer (module docstring)."""

    root: _Node
    text: str


class Nothing(NamedTuple):
    """An answer that holds nothing a member may not see, and why."""

    reason: str


def _lines(text: str) -> list[str]:
    """The paths in a block, one each: comments left out, and a field list that runs over lines joined into one."""
    out: list[str] = []
    for raw in text.strip().splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if out and out[-1].count("{") > out[-1].count("}"):
            out[-1] += " " + line
        else:
            out.append(line)
    return out


def shape(text: str) -> Shape:
    """A Shape from its lines of paths (module docstring)."""
    root = _Node()
    for line in _lines(text):
        values: list[str] = []
        if line.endswith("}"):
            at = line.index("{")
            values, line = line[at + 1:-1].split(), line[:at].rstrip(".")
        segs = [s for s in line.split(".") if s]
        if not values:
            if not segs:
                raise ValueError(f"an empty path: {line!r}")
            values = [segs.pop()]
        node = root
        for seg in segs:
            node = node.child(seg)
        for v in values:
            node.value(v)
    return Shape(root, text)


def _at(prefix: str, block: str) -> str:
    """A block of paths written once, under `prefix`: one device's fields, used by two commands."""
    return "\n".join(f"{prefix}.{line}" for line in _lines(block))


# ── The declarations, one per command a member can call ─────────────────────

# One device as a screen lists it (live_snapshot's objects, objects_held): what it is and where it is. Its key, address
# and every address it used go as stand-ins (the second net); its signal, the receivers that heard it, its raw
# advertisement and its iBeacon or Eddystone identity do not go at all.
_DEVICE = """
{key canonical_id address current_address all_addresses address_type address_kind kind padspan_id entity_id
 user_label name best_name broadcast_name ble_name private_ble_name name_source company_name maker maker_source
 maker_guess service_owner device_type auto_class what_it_is service_names service_uuids findmy identified ibeacon_key
 merged_protocols connectable state linked_entities prefix_count bridge_match missing first_seen last_seen age_s
 room last_room floor_id x_m y_m room_confidence knn_confidence rssi_margin_confidence outside room_unsure
 placed_by floor_split floor_or parked_outside _pinned anchor_true_x_m anchor_true_y_m anchor_true_floor_id
 anchor_drift_m anchor_drift_severity away room_held _stale _smoothed followed carried_by irk_hint held_ts
 ~sources ~source_distances_m ~manufacturer_data ~service_data ~knn_diag}
device.{device_id name manufacturer model}
service_uuid_map.*
guest.{name session}
label_link.{address by since}
label_ask.{key address why label}
label_asking.{address why}
radar_spot.{x_m y_m}
"""



# The robovac's card on the Atlas (robot_vacuum_atlas, robot_vacuum_clean): as Home Assistant's own vacuum card shows
# anyone.
_ROBOT = shape("""
{shown why kind poll_s robot entity start_mode unstarted ok}
state.{status battery charging}
run.{spot spots at_room}
presets.{id name rooms room}
can.{start rooms pause home}
beacon.{on can_bypass outing tag_off}
beacon.reading.{n of left_s room stream since}
beacon.stuck.{why since room}
beacon.bypass.{on next}
progress.{pct source name rooms}
trouble.{at room error what}
robots.{id name shown status}
""")

# The settings a member's screens read: every setting but where alarms go, the receivers' own signal offsets and
# thresholds, and what only the backend keeps (licence secrets, the usage report's lock, a tester's contact details,
# Vacation Mode's learned patterns). A setting that holds a list or a map is the owner's own choice and goes whole,
# each address in it as its stand-in; a phone's key never goes (irk_devices: its name).
SETTINGS_WITHHELD = frozenset({
    "scanner_offsets", "scanner_min_rssi",            # each receiver's own signal offset and threshold: radio data
    "notice_targets", "notice_fallback",              # where alarms go: targets and addresses (an administrator's)
    "forensics_license_key", "license_home_token", "license_install_id", "report_locked_key",   # backend only
    "tester_signup", "pro_invite", "server_offers", "zigbee_twins_told",                       # backend only
    "vacation_mode_pattern", "vacation_mode_pattern_prev",                                     # backend only
})
_SETTINGS_WHOLE = """
    addon_report_seen addons_licensed addons_on_sale addons_running advanced_extra_tabs ai_map_wizard
    atlas_3d_carries atlas_3d_director atlas_3d_director_people beacon_group_overrides beacon_tune_disabled
    device_heights door_composites door_opener_ids emergency_entities energy_always_on enhanced_security_presses
    espresense_room_map excluded_objects excluded_scanners excluded_since flood_latches followed_addrs
    hidden_map_ids ingest_rules leak_count_anyway leak_not_sensors license_homes_warning light_shapes
    light_type_overrides lights_follow_people lights_follow_rooms lights_showcase_presets onboarding parked_things
    power_teams power_teams_colour power_teams_slept power_teams_woke purpose ripple room_audio_limits
    room_audio_matches room_audio_sources room_tag_map server_tips_rank tips_state vacation_mode_anchors
    vacation_mode_last_off vacation_mode_pattern_attempt vacation_mode_periods whole_house_presets wled_teams
    yesterday_home_lines zigbee_twins
"""
_SETTINGS = (
    """
settings.{_auto_points adaptive_floor_detection adaptive_learning_enabled addon_key addon_sale_card_done}
settings.{aggressive_ble_reseed ai_credit_month_usd ai_credit_warn_pct ai_photos_enabled ai_plan_build_enabled}
settings.{ai_plans_enabled ai_stairs_enabled assumed_device_height_m atlas_3d_ai_task_backup_entity}
settings.{atlas_3d_ai_task_entity atlas_3d_contrast atlas_3d_enabled atlas_3d_home_idle_s atlas_3d_library atlas_3d_look}
settings.{atlas_3d_people atlas_3d_quality atlas_3d_showcase atlas_3d_tags atlas_3d_weather atlas_alert_pulse}
settings.{atlas_audio_enabled atlas_default_v1_applied atlas_emergency_button atlas_energy_enabled atlas_heatmap_enabled}
settings.{atlas_layout_homes atlas_layout_v2 atlas_live_colours atlas_reading_fresh_h atlas_ripple_enabled}
settings.{atlas_shades_enabled atlas_thermostats_enabled atlas_weather_condition_entity atlas_weather_enabled}
settings.{atlas_weather_rain_entity atlas_weather_rain_wet_since atlas_weather_strength atlas_weather_warning_entity}
settings.{beacon_auto_by beacon_auto_calibrate beacon_auto_told beacon_profiling_enabled bermuda_ignore}
settings.{ble_reseed_interval_s boxing_day_card_done c4local_offer_done calibration_points_seen calibration_room_walk}
settings.{closed_doors_are_walls cpu_mode data_mode day_theme distortion_map_enabled edition emergency_notify}
settings.{energy_empty_after_min energy_enabled energy_spikes_enabled enhanced_security enhanced_security_ask}
settings.{espresense_companion_url espresense_mqtt_enabled espresense_topic_prefix fabric_bearing_deg fabric_origin_lat}
settings.{fabric_origin_lon first_seen_ts forensics_enabled forensics_license_expires forensics_retention_days}
settings.{free_basics guest_retention_days guest_tags_enabled ha_entity_area_enabled ha_entity_distance_enabled}
settings.{ha_entity_occupancy_enabled ha_entity_scanner_distance_enabled ha_entity_tracker_enabled}
settings.{health_reminder_enabled health_reminder_last_ts hold_last_room_s house3d_free_card_done iphone_irk_guide}
settings.{kalman_q kalman_r launch_card_done license_addons_kept license_home_label license_home_status}
settings.{license_homes_padspan license_homes_used license_is_trial license_pay_ref lifetime_card_done light_theme}
settings.{lights_automorph_enabled lights_automorph_hardness lights_automorph_room_pct lights_automorph_style}
settings.{lights_automorph_subtlety lights_fit_rooms lights_follow_enabled lights_hide_device_codes}
settings.{lights_hide_untouched lights_isolux lights_panel_enabled lights_show_beacons lights_showcase}
settings.{lights_showcase_seen lights_showcase_theme locate_self_key low_memory_mode low_power_refresh_s}
settings.{maps_iso_floor_gap maps_iso_focus maps_iso_horiz_gap maps_seen mqtt_publish_enabled object_history_days}
settings.{offer_invite offer_tester optimize_for_scale overview_2d_mode overview_atlas overview_iso_floor_gap}
settings.{overview_iso_focus overview_iso_horiz_gap overview_iso_zoom overview_persistent_pins overview_show_outdoor}
settings.{overview_show_trails overview_show_walls panels_admin_only path_loss_exp positioning_algorithm}
settings.{positioning_floor_choice positioning_floor_loss positioning_heights positioning_held_readings}
settings.{positioning_innermost_room positioning_outdoor_rooms positioning_parked_outside positioning_pick_better}
settings.{positioning_room_connections positioning_room_floor positioning_sensor_fusion positioning_signal_map}
settings.{positioning_stairs positioning_stay_put positioning_unsure positioning_wall_materials presence_poll_interval_s}
settings.{pro_active pro_days_left pro_ends_at pro_has_key pro_invite_open pro_invite_until pro_stops_at purpose_ask}
settings.{quiet_mode radio_map_enabled ref_power report_locked ripple_enabled robot_build_furniture robot_build_rugs}
settings.{room_audio_ha_speakers room_audio_matched room_audio_speakers room_reason_attribute room_speed_v1_applied}
settings.{room_walk_default_v1_applied roomplan_import_enabled rssi_capture_enabled rssi_capture_retention_days}
settings.{screens_remote_enabled server_checked_at subzones_enabled tags_nfc_identify_enabled}
settings.{tags_phone_autolink_enabled tags_room_events_enabled tasmota_ble_enabled telemetry_asked telemetry_enabled}
settings.{telemetry_heard telemetry_heard_ask telemetry_install_id telemetry_last_day tell_allowed tell_enabled}
settings.{tell_ha_old tell_quiet tell_tts_entity tester_nudge_done tester_signed_up theme_follow_sun theme_palette}
settings.{thing_away_timeout_h tier tier_floor tips_enabled traceback_house_focus trial_end_day_done trial_end_no_thanks}
settings.{trial_end_week_done trial_had trial_nudge_done ui_skin units_feet update_check_enabled vacation_mode_bedtime}
settings.{vacation_mode_dark_offset_min vacation_mode_dark_only vacation_mode_enabled vacation_mode_enabled_at}
settings.{vacation_mode_end_at vacation_mode_intensity vacation_mode_max_lights vacation_mode_max_on_min}
settings.{vacation_mode_pattern_built_at vacation_mode_pattern_end vacation_mode_pattern_for}
settings.{vacation_mode_pattern_prev_source vacation_mode_pattern_source vacation_mode_pattern_until}
settings.{vacation_mode_pause_home vacation_mode_source vacation_mode_tracked_since vacation_mode_trip_source}
settings.{vacuum_import_enabled visitors_24h_enabled}
settings.{walk_to_identify_enabled wall_distance_m wall_floor_cycle_s wall_fully wall_night_dim}
settings.{wall_night_low_fps wall_pixel_shift wall_screen_in wall_text_arcmin whatsnew_seen_version}
settings.{yesterday_home_enabled yesterday_home_sent_day yesterday_home_target yesterday_home_time}
settings.irk_devices.{name via}
"""
    + "\n".join(f"settings.{name}.**" for name in _SETTINGS_WHOLE.split())
)

# The emergency lights' card (emergency_status and its three buttons): which lights, and what each did.
_EMERGENCY = """
{available source groups pending_off emergency_ran}
members.{entity_id name state}
test.{active started_at kept_on manual}
results.{entity_id ok skipped error}
"""

MEMBER_ANSWERS: dict[str, Shape | Nothing] = {
    # ── Where people and things are ──
    "live_snapshot": shape(_at("snapshot.objects.list", _DEVICE) + """
{built_s_ago build_s}
snapshot.{source generated_at rooms_discovered positioning_failed suspended suspend_remaining_s}
snapshot.room_tag_map.*
snapshot.room_tag_map_live.*
snapshot.room_tag_map_missing.*
snapshot.room_tag_map_saved.*
snapshot.slim.{objects_kept objects_total}
snapshot.building.{total_estimate}
snapshot.building.visitors_24h.{at_least up_to since full_day most most_at scale scale_low scale_high scale_by scale_count}
snapshot.building.visitors_24h.{scale_at total total_at}
snapshot.building.timeline.{step start building known peak peak_at since full_day}
snapshot.building.timeline.counts.{at n}
snapshot.raw_counts.*
snapshot.rooms.{name}
snapshot.tags.{entity_id name room state}
snapshot.scanner_health.*.{agree_pct polls reliability room}
snapshot.receivers.{id name manufacturer model sw_version}
snapshot.bermuda_devices.{id name manufacturer model sw_version}
snapshot.radios.{source name display_name name_from area_name adapter connectable device_id device_match
 receiver_type scan_mode requested_scan_mode scanning lost lost_since last_heard_s}
snapshot.ble.radios.{source name display_name name_from area_name adapter connectable device_id device_match
 receiver_type scan_mode requested_scan_mode scanning lost lost_since last_heard_s}
snapshot.ble.{~advertisements}
snapshot.ble.diag.{adv_cache_size callback_active ok errors reseed_interval_s seeded synthetic_radios unique_addresses
 unique_after_cap unique_cached}
snapshot.ble.shelly_rules.*
snapshot.objects.summary.{ble cached_objects dedup_absorbed entities ibeacon identified private_ble total unidentified}
# A big crowd (#91): how many strangers the update leaves out, how many objects_held holds, the oldest one's time, and
# which joined and left them lately by key (as stand-ins), so a member's lists ask for them (views/held_objects.js).
snapshot.objects.summary.{held_old held_shown held_since_ts}
snapshot.objects.summary.held_log.{epoch seq from events}
snapshot.objects.summary.ingest.{masked_total rules}
snapshot.objects.summary.ingest.masked_by_reason.*
snapshot.objects.summary.resolver.{crypto_ok ibeacon_groups irk_devices resolved rpa_count errors}
snapshot.calibration_status.{total_points auto_points manual_points empty_points maps scanners knn_min_required
 knn_active knn_positioned_objects spatial_positioned_objects store_initialized rf_trained rf_state
 positioning_algorithm source_overlap ~knn_diag}
snapshot.vacuum.{x_m y_m floor_id map_id angle entity_id ts robot name tag_key}
snapshot.vacuum.progress.{pct source name rooms}
snapshot.vacuums.{x_m y_m floor_id map_id angle entity_id ts robot name tag_key}
snapshot.vacuums.progress.{pct source name rooms}
"""),
    "objects_held": shape(_at("list", _DEVICE) + """
{now built_s_ago}
log.{epoch seq}
"""),
    "adverts_held": shape("""
{~advertisements now}
log.{epoch seq}
"""),
    "room_tags": shape("""
{live ~sources}
room_tag_map.*
room_tag_map_saved.*
room_tag_map_live.*
raw_counts.*
"""),
    "occupancy_estimate": shape("""
{total_estimate total_low total_high confidence known unknown hybrid_enabled cluster_threshold training_count}
people.{name kind room via aliases assumed}
rooms.{room people phones occupancy motion agreement}
evidence.{persons_home persons_unlocated phone_clusters phone_addresses occupancy_rooms motion_rooms
 unaccounted_rooms stuck_sensors}
evidence.things_seen.{label kind room}
visitors_24h.{building building_low building_high background noise beyond at_least up_to most most_at}
visitors_24h.{counted counted_at scale scale_low scale_high scale_by scale_count scale_at total total_at since full_day}
visitors_24h.{known phones household}
accuracy.overall.**
accuracy.recent.**
"""),
    "movement_history_get": shape("entries.{device label from to ts padspan_id}"),
    "lost_and_found_get": shape("records.*.{room ts identified label padspan_id}"),
    "traceback_get": shape("""
{matched}
range.{start end count}
frames.{ts}
frames.o.{k r pid x_m y_m f c n t}
"""),
    "traceback_objects": shape("""
objects.{key name kind}
range.{start end count}
"""),
    "insights_get": shape("""
{days}
objects.*
dwell.*.*.*
entries.*.*.*
occupancy.*.*.*
"""),
    "guests_here": shape("""
{enabled}
here.{name room}
"""),
    "parked_things": shape("things.{key padspan_id name chosen suggested outside}"),
    "setup_phones": shape("phones.{name how}"),
    "status": shape("entries.{status scan_interval cloud_enabled cloud_reachable last_success test_presence}"),
    "version": shape("{version build_version build_id}"),

    # ── The drawn house ──
    # Its updates: the house's revision (house_rev.py: this start's id and the saves since), never what was saved.
    "house_rev": shape("{rev}"),
    "model_get": shape("""
{fabric_sync_mode ha_started_at light_heights_gone}
floors.**                   # the house's floors, from Home Assistant and the owner's heights
areas.{id name floor_id}
room_meta.*.**              # each room's colour, floor and height: the owner's
scanners.*.{room floor_id source_type}
room_adjacency.**           # which drawn rooms touch
scanner_positions_m.*.**    # where the owner placed each receiver
light_positions_m.*.**      # where the owner placed each light
beacon_positions_m.*.**     # where the owner pinned each beacon
room_geometry_m.*.**        # the rooms as drawn
rf_barriers_m.**            # the walls as drawn, with their material
map_transforms.*.**         # how each plan lines up with the house
fabric_floors.*.{committed committed_at rooms}
floor_elevations.*
world_gauge.{m_per_unit source_map_id}
"""),
    "maps_list": shape("""
maps.**                     # the floor plans as the owner put them in, and what is placed on them
image_urls.*
"""),
    "maps_image_urls": shape("image_urls.*"),
    "house3d_get": shape("""
{enabled writable}
counts.*
data.**                     # the 3D house the owner builds: its rooms, pieces and figures
scan_pieces.**
robot_pieces.**
robot_map.**
"""),
    "house3d_import_preview": Nothing("a preview of the 3D file the caller sent, read here: nothing of this house's radios"),
    "house3d_library_search": Nothing("the shared furniture library's own entries, from its server"),
    "house3d_library_get": Nothing("one entry of the shared furniture library, from its server"),
    "subzones_list": shape("""
{enabled}
zones.**                    # the sub-zones the owner drew, with the people in each
radars.**                   # the radars the owner placed, with their status word
"""),
    "rooms_overlap": shape("{pairs}"),
    "room_connections_get": shape("""
{version changed enabled kinds outside in_use}
links.**                    # which rooms open into which, as drawn or set by the owner
rooms.{name floor_id known}
test.{use why by moves before after changes_before changes_after}
"""),
    "fabric_truth_candidates": Nothing("the drawn rooms of one floor and how its plans are placed: nothing heard by radio"),
    "fabric_health": Nothing("the positioning fabric's checks of what is drawn and placed, in counts and words"),

    # ── Settings ──
    "settings_get": shape(_SETTINGS + "\n{cpu_pinning_supported}"),
    "settings_set": shape(_SETTINGS),
    "tags_status": shape("""
{tag_available room_events_enabled nfc_identify_enabled phone_autolink_enabled error}
followed_tag_mappings.{object_key tag_id label id_known}
"""),
    # The alert forms, read only for a member (the owner's choice, 2026-12-28): each alert's events, rooms, state and
    # how many places it goes to (ws_follow._counted), never a place: no address, no notify target, no target's name.
    "follow_alert_get": shape("configs.*.{on_room_change on_arrive on_depart watch_rooms _label _places_state _places_n}"),
    # What a house not saved yet waits for, by its word alone (ws_notify gives anyone else no names), and no target.
    # (Its Test, notify_test, is an administrator's while the switch is on, as the save: ws_notify.)
    "notify_services_list": shape("{has_send_message waiting}"),
    "telemetry_preview": shape("""
{url enabled problem left_out}   # left_out: how many parts the report left out, a count (ws_telemetry), never which
payload.**                  # the usage report itself, already kept to what its list declares (telemetry.make_shareable)
"""),
    "telemetry_event": shape("{counted}"),
    "forensics_stats": shape("{addr_count session_count oldest_ts newest_ts}"),
    "bright_import_status": shape("""
{available files done_at}
target_has.**
source.**
"""),

    # ── Devices and receivers ──
    "device_registry_list": shape("""
{count labeled}
devices.*.{padspan_id label device_type created_at labeled_at merged_from random_id}
devices.*.identities.{kind value}
"""),
    "object_label_list": shape("""
labels.*.{label tagged_at}
registry_labels.*.{label padspan_id identities source}
"""),
    "device_how_known": shape("{how_known}"),
    "companion_discover": shape("""
{mobile_app_loaded mobile_app_entries error ~debug}
phones.{entity_id device_name name manufacturer model ibeacon_key is_transmitting is_visible is_followed is_disabled
 existing_label state device_id has_irk irk_canonical found_via mobile_app type person person_name model_name key_via
 ~attributes}
"""),
    "my_apple_devices": shape("devices.{name model model_name lidar}"),
    "private_ble_status": shape("""
{irk_count has_private_ble_integration mobile_apps crypto_available rpa_count total_ble_addresses error}
devices.{name canonical_id source entry_id}
source_info.{source entry_id name}
"""),
    "radio_audit": shape("""
{total_radios total_mismatches}
radios.{source radio_name connectable scanning scan_mode requested_scan_mode last_heard_s mismatches ok}
radios.device.{id name name_by_user manufacturer model sw_version hw_version is_esphome esphome_names ha_area ha_floor}
radios.fabric.{room floor_id source_type}
radios.position_m.{x_m y_m z_m floor_id}
"""),
    "radio_area_set": shape("{ok device_id area_id area_name}"),
    "ha_entities_audit": shape("""
{total total_used_in_automations}
entities.{entity_id type device_label state last_changed last_updated disabled_by health health_detail automations
 scripts used_count suggestion room_confidence home}
by_health.*
by_type.*
"""),

    # ── How well positioning works ──
    "calibration_get": shape("""
points.{id map_id x_frac y_frac x_m y_m floor_id room label true_room pred_room collected_at device_id quality
 sample_count undersampled high_std ~scanner_readings}
model.{point_count scanner_count map_count loo_accuracy last_computed}
model.coverage_by_map.*.**
model.scanner_stats.*.{name point_count}
plan_quality.**
heldout.**
radio.**                    # the radio model positions use and the house's own test of it: dB per wall, scores
unpinned_auto.{beacons points}
auto_points.{beacons points}
changes.{id at by done removed moved}
"""),
    "calibration_beacon_profiles": shape("""
beacons.{device_id label kind cal_points scanners_total grid_cells_hit multi_radio_pct ~per_scanner}
scanner_names.*
"""),
    "calibration_health_check": shape("""
{enabled point_count stale_days has_issues}
scanner_anomalies.{scanner severity}
scanner_summary.{source name point_count}
recommended_spots.{map_id map_name x_frac y_frac coverage_score}
"""),
    "adaptive_status_get": shape("""
adaptive.{total_observations learning_since days_active maturity_pct rooms_learned scanners_learned
 transitions_total floor_pairs_learned held_rooms}
"""),
    "adaptive_fingerprints_get": shape("{total_observations ~fingerprints ~scanner_best}"),
    "positioning_diag": shape("""
{scanner_positions}
devices.{label kind confirmed candidate cand_source spatial_room spatial_xy ema_count ema_with_pos}
devices.scanners.{room floor}
stats.*
ble_seed.{method scanner_count device_readings error}
all_room_geometry.**
"""),
    "propagation_health": shape("""
{grade coverage_pct}
accuracy.{mean_error_m}
heldout.**
fingerprint_stability.{rooms_stable rooms_unstable}
floor_separation.{pairs sufficient}
per_room.{room scanners observations status}
per_scanner_pl.{source name n quality}
recommendations.{text priority}
settings.{ref_power path_loss_exp kalman_q kalman_r adaptive_enabled adaptive_maturity}
"""),
    "system_critics": shape("""
{metres_only_points}
summary.*
critics.{title severity message action detail category type title_key message_key action_key detail_key}
critics.args.*              # the names and numbers each sentence is said with, in the panel's language
critics.go.{to map_id floor_id source}
confusion_matrix.{room_a room_b count rate}
per_map_quality.{map_id map_name point_count mean_error_m max_error_m}
scanner_critics.{source name reliability agree_pct polls}
"""),
    "auto_diagnostics": shape("""
{version recommendations}
summary.{total passed failed ok}
checks.{name ok detail}
"""),
    "setup_tips": shape("""
{tips}
plan_shape.{id name off}
"""),
    "motion_reconnects": shape("*.{at last_changed}"),
    "sensor_reports": shape("*                  # the window in seconds, and when each sensor's reading counts as given"),

    # ── Lights, the robovac, energy, messages: what Home Assistant's own cards show anyone ──
    "lights_follow_get": shape("""
{enabled room_names}
rooms.*.**                  # each room's lights setup: the owner's
now.*.{people held lights_on}
area_lights.*
area_sensors.*
people.{name guest counts}
ripple.*
"""),
    "vacation_preview": shape("""
{from until routine source}
lights.{entity_id name anchor on}
"""),
    "vacation_lights": shape("{lights}"),
    "vacation_log_get": shape("{actions periods}"),
    "flood_reset": shape("{reset}"),
    "emergency_status": shape(_EMERGENCY),
    "emergency_test": shape(_EMERGENCY),
    "emergency_force_off": shape(_EMERGENCY),
    "emergency_member": shape(_EMERGENCY),
    "power_teams_get": shape("""
{lighting resume_max colour_only_max wake_minutes bedtime_minutes}
teams.**                    # the power teams the owner set up
live.*.{phase missing manual sleep waking next_wake}
defaults.**                 # the product's own constants
limits.**
wake_default.**
bedtime_default.**
night_default.**
"""),
    "power_team_sleep": shape("{ran}"),
    "energy_get": Nothing("power use from Home Assistant's energy sensors, by room and device: nothing heard by radio"),
    "robot_vacuum_atlas": _ROBOT,
    "robot_vacuum_clean": _ROBOT,
    "robot_fleet": shape("""
{max}
robots.{id name}
"""),
    "ripple_links": shape("""
links.{entities floor_id rooms drawn why}
links.a.{name how x_m y_m floor_id room}
links.b.{name how x_m y_m floor_id room}
counts.*
"""),
    "tell_status": shape("""
{enabled rooms}
people.{id name home room speak phone}
waiting.{id to at until why}
last.*.{state at}
"""),
    "tell_send": shape("{state room until message_id}"),
    "tell_room": shape("{state room}"),
    "tell_cancel": shape("{cancelled}"),
    "screens_join": shape("{cmd name message title seconds chime speak}"),     # its updates: what an admin sent the screen
    "screens_update": shape("{updated}"),
    "wled_devices": shape("devices.{device_id name host model sw_version lights available}"),
    "wled_get": shape("""
{device hash}
data.**                     # the light's own JSON at a path the panel may read (its settings: redact_cfg for a member)
"""),
    "wled_state": shape("data.**      # the light's state as it answers a change"),
    "wled_live": shape("{w h rgb error}"),          # its updates: the light's colours now, or why the view ended
    "wled_identify": shape("{seconds}"),
    "wled_backups": shape("""
{backup restored from safety_backup verified rebooting}
backups.{id files}
"""),
    "wled_teams_get": shape("""
{hash}
teams.**                    # the WLED teams the owner set up
"""),
    "wled_exact_list": shape("""
devices.{device_id mac name main team_id hold look_bri}
devices.lights.*
"""),
    "wled_look_get": shape("**      # PadSpan's record of the light's look, as _public gives it to someone not an administrator"),
    "wled_power": shape("""
{handled}
results.{device_id name ok waiting tries diffs message on bri retry_in}
"""),
}

def declaration(command: Any) -> Shape | Nothing | None:
    """The declaration of a command ("padspan_ha/…" or its bare name), or None: a member is refused it."""
    if not isinstance(command, str):
        return None
    return MEMBER_ANSWERS.get(command.split("/", 1)[1] if command.startswith("padspan_ha/") else command)
