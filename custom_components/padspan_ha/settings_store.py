# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
PadSpan HA — Settings Store
=============================
Persistent UI settings — toggling sample/live mode, tuning BLE parameters
(ref power, path-loss exponent, Kalman Q/R), controlling which
entity types are published, and storing per-scanner RSSI offsets.

All settings live in a single flat dict persisted to
``.storage/padspan_ha.settings``.  Unknown keys from future versions are
preserved on load (merged onto DEFAULT_SETTINGS).
"""


import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .build_info import EDITION
from .const import SETTINGS_STORE_KEY
from .quiet_errors import note as _quiet_error
from .safe_store import async_load_readable

_LOGGER = logging.getLogger(__name__)

# Settings that no longer do anything, dropped from the file at its next save.
# vendor_lookup_enabled: the online maker lookup's switch. Makers now come from
# built-in lists, and nothing is sent, so there is nothing to switch.
RETIRED_SETTINGS: tuple[str, ...] = ("vendor_lookup_enabled",)

DEFAULT_SETTINGS: dict[str, Any] = {
    "data_mode": "sample",  # "sample" | "live"
    "cpu_mode": "shared",  # "shared" | "single" | "dedicated" — see PresenceCoordinator
    "low_memory_mode": False,  # caps for a 2 GB machine — see low_memory.py
    "report_locked_key": "",       # sha256 of a FREE licence key granted from 0.38.181 (trial, tester, free year): the usage report stays on while that key is here and unexpired (report_locked_until)
    "guest_tags_enabled": False,   # guest tags (guest_tags.py): off until chosen in Settings; nothing runs while off
    "guest_retention_days": 30,    # a finished guest stay's report is kept this long: 0, 7, 30 or 90
    # Yesterday at home (presence_coordinator.async_send_yesterday_home): one
    # morning message through Home Assistant notify about the day before, from
    # Traceback's frames. Off by default (approved 2026-11-23, free).
    "yesterday_home_enabled": False,
    "yesterday_home_time": "08:00",        # "HH:MM", Home Assistant's time
    "yesterday_home_target": "",           # a notify target (the Follow picker's); "" = a Home Assistant notification
    "yesterday_home_lines": ["comings", "guests", "empty_rooms", "lights", "energy"],   # YESTERDAY_LINES, in that order (energy: only while Energy is on)
    "yesterday_home_sent_day": "",         # backend-only: the day ("YYYY-MM-DD") last told, so a restart never tells it twice
    # Lights follow people (lights_follow.py): off until chosen in Settings; nothing runs while off.
    "lights_follow_enabled": False,
    "lights_follow_rooms": {},     # {room: {lights, off_delay_s, dark, lux_entity, lux_below, quiet, sensors}} — lights_follow.clean_rooms
    "lights_follow_people": {},    # {name (lower case): counts} — a name not here counts, unless a guest tag
    # Room controls on the Atlas (views/room_controls.js): which media players are in which room, in each room's
    # order ({area id: [media_player entity id, ...]}, ws_settings.clean_room_audio_matches), and whether Home
    # Assistant's own speakers are offered beside the whole-house systems. An administrator's; nothing runs from them.
    "room_audio_matches": {},
    "room_audio_ha_speakers": False,
    "room_audio_matched": False,   # the matching card kept its picks once: no more guesses (rooms cleared on purpose stay so)
    "room_audio_speakers": False,  # the matching card was saved since the common speakers are offered without the tick: a house set up before offers what it did until then
    # The owner's tidy-up in the same card: each player's sources renamed, hidden and ordered ({player: {names, hidden,
    # order}}, ws_settings.clean_room_audio_sources) and its volume limit ({player: 0.1..1}, clean_room_audio_limits).
    "room_audio_sources": {},
    "room_audio_limits": {},
    # Tell a person (tell.py): off until chosen in Settings; nothing runs while off. An administrator's.
    "tell_enabled": False,
    "tell_tts_entity": "",         # the text-to-speech entity that speaks; "" = the first tts.* entity Home Assistant has
    "tell_quiet": "",              # "HH:MM-HH:MM": nothing is spoken then, the phone instead; "" = no quiet hours
    "optimize_for_scale": False,  # several wall screens: a slim snapshot for Overview and the 3D people, a longer shared cache, no polls while a page is hidden — snapshot_builder.slim_snapshot
    # Enhanced security (ws_common.require_admin_if_enhanced): off = every
    # command as before; on = only an admin changes the home's shared setup.
    # Only an admin turns it on or off.
    # PadSpan HA and the Atlas in the sidebar for administrators only (#114): panel.py hands it to Home Assistant, which
    # then neither lists them for anyone else nor opens them at their address. An administrator's choice, always.
    "panels_admin_only": False,
    "enhanced_security": False,    # off, a new install too (owner, 2026-12-22); an existing home keeps what it has
    # Each change of the switch since PadSpan records them (2026-12-23), the last SECURITY_PRESSES_KEPT (security_pressed):
    # [{"at": epoch s, "on": bool, "by": one of SECURITY_PRESS_BY}]. Nothing recorded who turned it on before.
    "enhanced_security_presses": [],
    # The one question to a home that has the switch on with no choice on record (security_ask_stamp): "" not asked, "due",
    # then the administrator's answer, "kept" or "off". Never asked again once answered.
    "enhanced_security_ask": "",
    "update_check_enabled": True,  # daily version ping to padspan.traks.ca (see README)
    # Opt-in usage report (telemetry.py). OFF until a person turns it on;
    # the id is minted on first enable and can be replaced from Settings.
    "telemetry_enabled": False,
    "telemetry_asked": False,      # the panel asked once, and got an answer either way
    "telemetry_heard": "",         # where they heard about PadSpan (telemetry.HEARD_WORDS), their own answer; "" = not said
    "telemetry_heard_ask": "",     # that question, once per install: "" never due, "due", "done" (telemetry.heard_ask_due)
    # The first-run question, "What do you want PadSpan for?" (onboarding.PURPOSE_KEYS): the keys ticked, first ticked
    # first; and whether it is asked: "" never (an install from before), "due" (a new install, async_load), then
    # "done" (answered) or "skipped".
    "purpose": [],
    "purpose_ask": "",
    # The version the what's-new card last reported. Seeded silently the first
    # time the panel sees it, so a FRESH install is never told it "updated".
    "whatsnew_seen_version": "",
    # When this install first ran PadSpan (epoch seconds), stamped once by
    # async_load. The Overview's one-time trial milestone card waits 7 days
    # from it. An install from before the key existed is stamped on its first
    # load of this version, so its 7 days count from the update, not from
    # when it was really installed — nobody is told on update day.
    "first_seen_ts": 0,
    "calibration_points_seen": 0,  # backend-only: calibration points in the last report sent, or after the last clear (telemetry health.calibration_points_vanished)
    "maps_seen": 0,                # backend-only: floor plans in the last report sent, or after the last delete (telemetry health.maps_vanished)
    # backend-only (addon_report.py): {"licence": the licence word in the last report sent, "moved": the features
    # that moved from free into an add-on which this house used, noted once} — the report's addons.was and .moved
    "addon_report_seen": {},
    # The Overview's one-time trial milestone card was answered: "No thanks",
    # its ✕, or a trial started from it. Per install; it never shows again.
    "trial_nudge_done": False,
    "tester_nudge_done": False,     # the Overview "test it, get Pro free" card was shown; never again (views/pro_invite.js)
    "launch_card_done": False,      # the Overview "launch price ends November 30" card was shown (the card is gone; kept so old backups still read)
    "lifetime_card_done": False,    # the Overview "Pro for life ends Dec 15" card was shown; never again (panel.js _launchPriceCard)
    "addon_sale_card_done": False,  # the Overview "Half off every add-on through January 1" card was shown; never again (panel.js _addonSaleCard)
    "boxing_day_card_done": False,  # the Overview's one-day Pro offer card was shown on its day; never again (panel.js _launchPriceCard)
    "house3d_free_card_done": False,  # the Overview "The 3D house is now free" card was shown; never again (panel.js _freeHouseCard)
    "c4local_offer_done": False,      # No thanks on the Overview's OS 2 Local for Control4 card: this install's (views/c4local.js)
    # The trial's end card (views/trial_end.js): shown in the week before the trial key's date, shown on that date (or in
    # the grace days after it), and No thanks (which keeps the second away too). Each saved the moment it is so; never again.
    "trial_end_week_done": False,
    "trial_end_day_done": False,
    "trial_end_no_thanks": False,
    # Feature tips (views/tips.js, tips.py): on unless "No more tips" or Settings → Appearance → Tips turns them off;
    # what was shown, dismissed or is in use (tips.clean_state); the update check's ranking (update_check._keep_tips).
    "tips_enabled": True,
    "tips_state": {},
    "server_tips_rank": [],
    "telemetry_install_id": "",
    "telemetry_last_day": "",       # UTC day of the last accepted report (one per day)
    # "Become a tester" (tester.py) — NOT part of the usage report. What the
    # person typed, so they can update it; backend-only (padspan_ha/tester_*),
    # never in settings_get (ws_common._get_settings takes it out). {} = none.
    "tester_signup": {},
    # A free year of Pro the developer invited this install to (pro_invite.py):
    # the token and its last day, or what was answered. Backend-only, like
    # tester_signup; the panel sees pro_invite_open / pro_invite_until.
    "pro_invite": {},
    # The free-Pro offers' on/off switches from the update check's answer
    # (update_check._keep_offers): {"tester": bool, "invite": bool}; {} = all on.
    "server_offers": {},
    "ref_power":      -59.0,   # dBm RSSI at 1 m (distance formula)
    "path_loss_exp":   2.5,    # path-loss exponent n (distance formula)
    "hidden_map_ids":  [],     # map IDs hidden from 3D stack view
    "locate_self_key": "",     # which tracked object's position is "you", for the Locate tab's wayfinding
    "flood_latches": {},       # {binary_sensor entity_id: {triggered_at, expires_at[, notified, end_said, held, still_said]}} — flood_latch.py owns writes
    # Moisture sensors an admin said are not leak sensors (the Atlas's "Not a
    # leak sensor"; Settings lists them with "Count it again"): flood_latch.py
    # never makes a leak alarm of them (issue #112).
    "leak_not_sensors": [],
    # Moisture sensors an admin counts as leak sensors whatever the automatic
    # rules say (Settings: "Count it as a leak sensor"; flood_latch.py).
    "leak_count_anyway": [],
    # A leak, smoke, gas or CO alarm that latches sends one notification, and
    # one when it clears, where the house's notices go (notice_targets below;
    # flood_latch.py). On by default (2026-11-22, owner). Settings → Atlas →
    # Atlas — Mapped Light Control.
    "emergency_notify": True,
    # The house's notices (alarms, the robovac's beacon, Vacation Mode turned off) go to the Follow alerts' places
    # (alert_recipients.notice_places) and to these, [[notify target, address]], an administrator's, beside
    # emergency_notify in Settings. notice_fallback: an alarm's stand-in in a house whose Follow alerts have no place,
    # saved once at the update from the old pick ([] nobody, a new install's); None: a house from before, not saved yet.
    "notice_targets": [],
    "notice_fallback": [],
    "zigbee_twins_told": [],   # backend-only: the Zigbee devices in two integrations the admin was told about, once each (zigbee_twins.py)
    "scanner_offsets": {},     # {source_name: offset_dBm} — manual per-scanner RSSI trim
    # Sources masked out of positioning (issue #59). A MASK, never a delete:
    # stored calibration samples, positions and registry entries are untouched,
    # so removing a source from this list restores its influence exactly.
    "scanner_min_rssi": {},    # {source: dBm} — opt-in per-receiver minimum signal (presence_rules.scanner_floors)
    "excluded_scanners": [],   # [source_name, ...] — ignored by every matcher
    # When each of them was switched off (excluded_since_kept below), for the reminder that one still works
    # (views/switched_off.js): {source: {"since": epoch s, "at_least": True (off already when this was first noted),
    # "keep_off": True ("Keep it off": no reminder)}}. Written only beside excluded_scanners.
    "excluded_since": {},
    # Devices masked at INGEST — they never become objects, so they cost no CPU,
    # no cache, no history. A MASK, never a delete: clear the list and the
    # device is back on the next poll with its history intact.
    #
    # excluded_objects is the simple form: stable identity keys, e.g.
    # "ibeacon:<uuid>:<major>:<minor>" — never a MAC, because the devices worth
    # masking are the ones whose MAC changes every second.
    "excluded_objects": [],
    # ingest_rules is the general form, for sites that cannot enumerate devices
    # by hand: [{action: mask|allow, reason: str,
    #            match: {keys: [], uuids: [], ouis: [], addrs: [], names: []}}]
    # First match wins, so an allow rule carves an exception out of a broad mask.
    "ingest_rules": [],
    "positioning_algorithm": "knn",    # "knn" | "rf" (Random Forest)
    # Kalman process noise (RSSI responsiveness), per 10 s of time; the poll
    # scales it. 0.125 until November 2026: ESPresense's figure, which its nodes
    # apply to every advert, many a second; at one step per 5 s poll it made a
    # room change take a minute. 3 follows about a third of a change per poll.
    "kalman_q": 3.0,
    "kalman_r": 8.0,               # Kalman measurement noise (smoothing strength)
    # Both OFF by default. hold_last_room_s: the snapshot keeps showing the
    # room a device had through a signal gap this short (display only; the
    # room vote is unchanged). room_reason_attribute: a "why this room"
    # attribute on each area sensor.
    "hold_last_room_s": 0.0,       # 0 = off, else 1-600
    "room_reason_attribute": False,
    # An option, off by default. Set to 0.5-48, a labelled device no Home
    # Assistant person carries (keys, a tag) keeps its last room this many
    # hours before its entities read not_home; carried devices use
    # away_timeout_m. 0 = off: every device uses away_timeout_m
    # (presence_rules.thing_away_timeout_s).
    "thing_away_timeout_h": 0.0,
    # Honest accuracy (0.38.165), all OFF by default; off, rooms and positions
    # are exactly what they were. pick_better: prefer whichever of k-NN and
    # the spatial solve wins the held-out test (heldout.py). unsure: hold and
    # flag a room heard by under 3 scanners or matching no fingerprint well.
    # sensor_fusion: motion/occupancy sensors and usual room-to-room moves
    # break near-ties between rooms the radios already hear.
    "positioning_pick_better": False,
    "positioning_unsure": False,
    "positioning_sensor_fusion": False,
    # The room's floor decided on its own (robot_beacon_tighten.room_floor_step, 2026-11-29): the solve keeps its
    # floor and receivers; the room, and so the floor shown, is named on each floor's loudest receiver, a floor
    # taken only on a clear lead held for two polls. Fixes a stairwell's floor above taking the room below.
    "positioning_room_floor": False,
    # 2026-12-21, each off by default (each can move a device in some house): innermost_room, where room outlines overlap
    # the smallest holding a point is its room (a closet drawn inside a bedroom); outdoor_rooms, a deck, patio or
    # balcony of the house counts as outdoors for the radio, as an Outside floor's rooms do (presence_rules.outdoor_rooms);
    # wall_materials, a correction per class of wall learnt from this house's readings, used only where its own held-out
    # test finds it clearly better (materials.py).
    "positioning_innermost_room": False,
    "positioning_outdoor_rooms": False,
    "positioning_wall_materials": False,
    # 2026-12-14, two choices of their own. stay_put: while a device's signal has not changed beyond each receiver's own
    # noise, one swing does not move it, and its floor is judged on everything heard since (still_watch.py).
    # floor_choice: a floor is weighed by the calibration and the distances too, only where this house's own held-out
    # test finds that clearly better (floor_choice.py).
    "positioning_stay_put": False,
    "positioning_floor_choice": False,
    # 2026-12-16, off by default: devices followed on a map of what each receiver hears where, where enough was measured
    # (signal_locator.py); elsewhere, and off, everything is what it was.
    "positioning_signal_map": False,
    # 2026-12-25, off by default: the signal map takes the readings the rest of positioning holds, a receiver gone quiet
    # about every device holds its own longer, to one bound, and a hold ends once the device is clearly heard elsewhere
    # (presence_coordinator._held_longer, _held_after).
    "positioning_held_readings": False,
    # 2026-12-21 (House mapping hard cases), three choices of their own, each used only where this house's own test
    # finds it better (house_shape.py). floor_loss: a floor is charged only where the path crosses one, not through a
    # stairwell or the space over a room that rises, at this house's own value (floor_loss.py). heights: rooms' raises
    # and each device's height class in the solver's heights (device_heights.py). stairs: away from the stairs a
    # device changes floor only on strong evidence, held (stairs_gate.py).
    "positioning_floor_loss": False,
    "positioning_heights": False,
    "positioning_stairs": False,
    # {object key: "floor" | "table" | "ceiling" | "carried"}: how each device is kept (the device's window; read only
    # with positioning_heights, and by the stairs gate). None listed: carried, a robovac's tag on the floor.
    "device_heights": {},
    # 2026-12-21, off by default: the room vote reads the house's room-connection graph (room_graph.py: doors, passages,
    # stairs, loft edges, open-plan dividers) instead of its 8 m rule, only where the house's own test finds it better.
    "positioning_room_connections": False,
    # 2026-12-22, off by default and only with positioning_room_connections on: a door whose sensor has read shut for
    # closed_doors_delay_s (10-600, 60 unset) is a wall for the room vote (room_graph.closed_doors).
    "closed_doors_are_walls": False,
    # 2026-12-21, off by default: a thing the owner chose as a parked thing (parked_things below; a car's tag), outside
    # by the coverage rule with no outdoor receiver to hear it, is in the house's Outside area, or in no room, instead
    # of the nearest room inside (presence_rules.outside_area). Anything not chosen is as it was; nothing chosen,
    # nothing changes.
    "positioning_parked_outside": False,
    # {object key: its PadSpan ID or ""}: the things the owner chose as parked things (parked_things.py; set in
    # Settings → Tracking → Positioning Choices, under the switch). None by default.
    "parked_things": {},
    # What "Build furniture from its map" (the robot card) and Furnish's "Place all plain ones" lay out from a robot's
    # map: its rugs, its furniture (beds, sofas, tables, counters). Both on: as it always was. The owner, 2026-12-14:
    # "Add a switch to import rugs in the robovac card and furniture page".
    "robot_build_rugs": True,
    "robot_build_furniture": True,
    # Walk a room (0.38.167): a "Walk a room" tab on Calibration
    # (room_walk.py), and Setup's calibration step offers the walk first.
    # On by default from 2026-11-22 (owner). Off, Calibration is exactly what
    # it was before the walk.
    "calibration_room_walk": True,
    # One-time (2026-11-22): the settings file stores every key, so an install
    # from before has calibration_room_walk False whether anyone chose it or
    # not. room_walk_default_stamp turns it on once, unless a walk is saved
    # (it was on here and someone turned it off), records that here, and
    # never touches it again. A press of the switch records it too
    # (ws_settings): the once never runs over the owner's choice.
    "room_walk_default_v1_applied": False,
    "assumed_device_height_m": 1.0,  # carry height above the floor for 3D distance (pocketed phone)
    # GPS bridge (gap #5, best-in-class roadmap): the fabric's own metre
    # plane has no inherent relationship to true north or a real-world
    # location — these three anchor it, so a tracked object's x_m/y_m can
    # become a real latitude/longitude for HA's map. None until a person
    # sets them; a device_tracker with no origin configured reports no GPS
    # rather than fabricating one at (0, 0).
    "fabric_origin_lat": None,   # latitude of the fabric's (x_m=0, y_m=0) point
    "fabric_origin_lon": None,   # longitude of the fabric's (x_m=0, y_m=0) point
    "fabric_bearing_deg": 0.0,   # compass bearing (clockwise from true north) the fabric's +Y axis points toward
    "light_theme": False,   # invert the panel colours (accessibility — dark theme unusable for some)
    "day_theme": False,     # the designed light palette (www/padspan-ha/day_theme.js); wins over light_theme
    "theme_palette": "",    # "" (Night) | "graphite" | "ocean" | "dusk" | "contrast" — day_theme and light_theme win over it
    "theme_follow_sun": False,   # Day (Light without Pro) while sun.sun is up, the Theme picked after sunset
    # Panel chrome skin. "2025" loads the styles-2025.css overlay and the
    # grouped icon nav; "classic" is v0.35.0 chrome byte-for-byte, kept as a
    # first-class option rather than dead code. Anyone who has already chosen a
    # skin keeps it — settings load as {**DEFAULT_SETTINGS, **saved} — so this
    # default only reaches installs that never touched the setting.
    # Reverting is this key (Settings → Appearance), not a redeploy.
    "ui_skin": "2025",   # "2025" | "classic"
    "light_shapes": {},     # entity_id -> marker shape; overrides the shape derived from the entity
    "light_type_overrides": {},  # entity_id -> forced class (wled/partition/plain); Pro-only control, tier-blind storage
    "door_opener_ids": [],  # cover./switch./button. entity_ids marked "this is a door/window opener" (Devices -> Door Openers); Bright+ control, tier-blind storage
    "door_composites": [],  # receipt for Devices -> Door Openers' "build from relays" wizard: [{id, kind, name, entity_id, relays, generated:{scripts,automations,helper_id,template_entry_id}}] — every HA object the wizard created for one composite, so Remove can delete exactly those and nothing else; Bright+ control, tier-blind storage
    "lights_showcase": False,  # Mapping -> Lights: presentation rendering of the same map
    "lights_showcase_seen": False,  # Showcase has been on here: a forested home's first look (ws_settings._forested_home) is only ever the first
    "lights_fit_rooms": False,  # Mapping -> Lights Showcase: never draw a fixture larger than its room
    "lights_isolux": False,  # Mapping -> Lights Showcase: relative-illuminance contours on the metre grid
    "lights_hide_untouched": False,  # Mapping -> Lights: draw only fixtures that have been sized/rotated/coloured/shaped
    "lights_hide_device_codes": False,  # Mapping -> Lights: hide every marker's A01/M08-style code label, everywhere the map renders
    "lights_show_beacons": False,  # Mapping -> Lights: overlay working, identified beacons (read-only, no placement); off by default
    "lights_automorph_enabled": False,  # Mapping -> Lights: room-alignment aura, off = today's rendering exactly
    "lights_automorph_room_pct": 0,     # 0-100: how far each fixture's aura has grown toward its room's own shape
    "lights_automorph_hardness": 0,     # -100..100, centered: negative sharpens/spikes the aura's edges, positive smooths them into a closed spline; 0 = today's straight edge
    "lights_automorph_style": "glow",   # which visual treatment/shape the fixture's aura takes — see AUTOMORPH_STYLE_LABELS in iso_lights.js for the full, single-source-of-truth list
    "lights_automorph_subtlety": 0,     # 0-100: 0 = full opacity/line-weight (today's look), 100 = thinned lines + faded near-invisible
    "lights_showcase_theme": "classic",  # which palette Showcase paints with — "classic" reproduces today's look byte-for-byte; see SHOWCASE_THEMES in iso_lights.js for the full list
    "lights_showcase_presets": [],  # named snapshots of the whole Showcase "look" bundle (theme + automorph + fit/isolux/beacons/codes, plus the optional overview_iso_* layout trio); see the Presets picker in Mapping -> Lights and its sanitizer in ws_settings.py
    "whole_house_presets": [],  # named snapshots of real light/fan DEVICE state, stored in scene.apply shape; see _sanitize_whole_house_presets in ws_settings.py
    "atlas_layout_v2": True,  # 2026-09-21: shipped as the default Atlas layout after the trial (still a toggle — "▦ Classic layout" reverts it) — see layoutTierFor in views/lights_map.js
    "atlas_layout_homes": False,  # 2026-12-25: the Atlas's regrouped arrangement ("five homes", views/atlas_homes.js), off for every house until the owner says; on, atlas_layout_v2 stays true so an older version shows the rail layout
    "vacation_mode_enabled": False,       # 2026-09-21: acts like an average day from real light history until disabled — see vacation_mode.py
    "vacation_mode_intensity": 100,       # 5-100 — scales every light's on-probability, doubling as an energy-saving mode at low settings
    "vacation_mode_pattern": {},          # backend-only: {entity_id: {"weekday:HHMM": on_probability}} built from HA's own recorder history
    "vacation_mode_pattern_built_at": 0,  # backend-only: epoch-s of the last pattern rebuild
    "vacation_mode_pattern_until": 0,     # backend-only: epoch-s the pattern's history window ends at (the vacation's start)
    "vacation_mode_enabled_at": 0,        # backend-only: epoch-s this vacation began; 0 while off — the pattern never learns past it
    "vacation_mode_periods": [],          # backend-only: [[start, end], ...] earlier vacations, left out of every pattern build
    "traceback_house_focus": 0,          # Traceback's Full house activity: the Atlas floor index it opens on (its own key — overview_iso_focus indexes photo floors)
    "wled_teams": [],                     # backend-only (padspan_ha/wled_teams_set): WLED devices that act as one light — see ws_wled.py
    "power_teams": [],                    # backend-only (padspan_ha/power_teams_set): a wall dimmer or switch and the smart bulbs it feeds, as one light — see power_team.py
    "power_teams_colour": {},             # backend-only: {team id, or "team id/light": {"day", "hs" or "kelvin"}} a colour set by hand and kept for its day, so a restart keeps it too
    "power_teams_slept": {},              # backend-only: {team id: "YYYY-MM-DD"} each team's last bedtime, so a restart never runs it twice
    "power_teams_woke": {},               # backend-only: {team id: "YYYY-MM-DD"} each team's last wake-up, so a restart never wakes it twice
    "overview_atlas": False,              # Pro: Overview shows the Atlas; Pure Live gets a switch to the classic Overview (Settings → Atlas → Overview — the Atlas as your main map)
    "atlas_live_colours": False,          # the working Atlas draws a lit light in the colour it reports (Settings → Atlas → Atlas — Mapped Light Control); off: amber, as ever
    "atlas_emergency_button": True,       # show the Atlas "Test emergency lighting" button (Settings → Atlas → Atlas — Mapped Light Control)
    "atlas_reading_fresh_h": 1,           # a temperature or humidity shows this many hours after it was last given, 1, 2, 4 or 6 (sensor_reports.py, the one window; Settings → Atlas → Atlas — Mapped Light Control)
    "atlas_heatmap_enabled": False,       # Atlas: offer the ♨ Heatmap chip (temperature / humidity / CO2); off: no chip, the Atlas as ever (Settings → Atlas → Atlas — Mapped Light Control)
    "atlas_audio_enabled": False,         # Atlas, the classic layout: Audio (views/room_controls.js) house-wide, as the ⋯ list's Audio line does per screen on Pro's display layout: a speaker beside a playing room's name, the room sheet's Audio; off: none (Settings → Atlas → Atlas — Mapped Light Control)
    "atlas_shades_enabled": False,        # Atlas, the classic layout: Shades in a room's card (room_controls.js), as the ⋯ list's Shades line does
    "atlas_thermostats_enabled": False,   # Atlas, the classic layout: Thermostats in a room's card (the Climate map add-on's), as its ⋯ line does
    # Energy, the add-on (energy.py; PadSpan Pro or an "energy" key), off by default: off, nothing reads Home
    # Assistant's Energy setup, nothing is sampled, and no Energy view, line, chip or card shows anywhere.
    "energy_enabled": False,              # Settings → Atlas → Energy: Energy on for this house (the Energy view, the ⋯ line's offer, away standby)
    "atlas_energy_enabled": False,        # Atlas, the classic layout: Energy on the map (a room's ⚡ watts, a device's watts) and in a room's card, as the ⋯ list's Energy line does per screen
    "energy_empty_after_min": 15,         # a room nobody has been in this long counts as empty (1-240)
    "energy_always_on": [],               # an administrator's: metered devices expected always on (a fridge, network gear), left out of the empty rooms' watts
    "energy_spikes_enabled": False,       # an administrator's: who was home at spikes (energy data shows routines)
    "atlas_alert_pulse": False,           # Atlas: ring a room's flagged opening (a door, window, gate or cover left open over 6 h, a window or cover open in the rain or snow); a wall names the worst alert (Settings → Atlas → Atlas — Mapped Light Control)
    # Atlas outdoor weather (docs/IDEA_ATLAS_WEATHER.md, views/atlas_weather.js) — rain or snow outside the floor
    # plates while it is actually raining or snowing. On by default in both editions (Pro animates, free is still).
    "atlas_weather_enabled": True,        # master on/off; off = nothing drawn at all
    "atlas_weather_rain_entity": "",      # optional binary_sensor (on = wet) or numeric sensor (> 0 = wet); "" = none
    "atlas_weather_condition_entity": "", # weather.* for the fallback trigger and rain vs snow; "" = the first weather.*
    "atlas_weather_warning_entity": "",   # a weather-warning sensor; "" = detect (env_canada, meteoalarm, dwd, nina, meteo_france, weatheralerts, nws_alerts)
    "atlas_weather_strength": 1.0,        # 0.5-1.5 x opacity
    "atlas_weather_rain_wet_since": 0,    # backend-only: epoch s the rain sensor turned wet, 0 = dry or not known (rain_wet.py); a stuck one is ignored
    # Wall screens (the sidebar Atlas on ?kiosk=1, lights_panel.js _wallOn): how
    # big to draw for the room. wall_screen_in 0 = size from the screen's
    # resolution; otherwise its diagonal (inches) and how far people stand
    # (m) set the size, text at wall_text_arcmin of visual angle (control-room
    # practice: 16 minimum, 20-22 preferred). A screen's own link can override
    # all three (?wall_in=&wall_m=&wall_text=).
    "wall_screen_in": 0.0,                # 0 or 10-120
    "wall_distance_m": 2.5,               # 0.3-10
    "wall_text_arcmin": 20.0,             # 14-36
    "wall_night_dim": 0.0,                # 0-0.7: how much darker after sunset
    "wall_pixel_shift": False,            # move the picture a few px every few minutes (OLED burn-in)
    "wall_floor_cycle_s": 0,              # 0 or 10-600: show the next floor every N s while nobody touches the wall
    "wall_fully": False,                  # inside Fully Kiosk: night dim by its screen brightness, motion turns the screen on
    "wall_night_low_fps": False,          # while the night dim is on, what moves by itself in 3D draws about 10 times a second
    # Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md on the live-aboard branch). NORMALLY OFF:
    # off = no 3D switch, no Furnish tab, no store writes, no AI or library calls, no telemetry.
    "atlas_3d_enabled": False,            # the master switch
    "atlas_3d_quality": "auto",           # auto | low | high
    "atlas_3d_people": False,             # the people layer
    "atlas_3d_tags": False,               # tags and scanners: every placed tag with its name, every scanner at its height
    "atlas_3d_ai_task_entity": "",        # ai_task.* that reads photos; "" = none (the photo button explains)
    "atlas_3d_ai_task_backup_entity": "", # ai_task.* used when the main one can't be reached (ws_house3d_photo.ask_ai); "" = no backup
    "ai_plans_enabled": False,            # Settings → AI: AI map-building research (experimental, 2026-11): hides the stair finder and the Plans tool while off; a home that used the stair finder comes up on (ai_plans_stamp)
    "ai_stairs_enabled": False,           # Settings → AI: stairs read off the floor plans by the AI Task (0.38.188), off until chosen
    "ai_plan_build_enabled": False,       # Settings → AI: Build from plans, advanced plan alignment (Claude, experimental, 2026-11): off for every home, needs ai_plans_enabled and Claude Opus 5.5+
    "ai_map_wizard": {},                  # Let Claude draw your rooms (ai_wizard.py): {dismissed, undone, snooze_until, snoozes, started: {at, ...}, finished_day}; {} = never used; administrators only
    "ai_credit_month_usd": 0,             # Settings → AI: the monthly AI credit typed in (US$, ai_usage.py), 0 = none: the line then says no "of your credit"
    "ai_credit_warn_pct": 0,              # Settings → AI: 0 = off (the default), or 50 / 75 / 90: one notice a month past that share of the credit
    "ai_photos_enabled": True,            # Settings → AI: furniture (tags, receivers, people's figures) from a photo; on as it always was
    "atlas_3d_library": False,            # the shared furniture library
    "atlas_3d_weather": True,             # rain and snow in Live Aboard: follows Outdoor weather (atlas_weather_*), which must be on too
    "atlas_3d_showcase": False,           # older switch (old backups, Bright): kept valid, decides nothing once atlas_3d_look is there
    "atlas_3d_look": "atlas",             # Live Aboard's look: "atlas" = the same as the Atlas (its Showcase theme, or the plain Atlas) | "own" | "studio" (its own colours, soft light and sky)
    "atlas_3d_contrast": False,           # stronger contrast in the 3D house's plain colours (views/view_tone.js CLASSIC_ROLLOFF); off = as it always was
    "atlas_3d_home_idle_s": 60,           # the sidebar's Live Aboard goes back to its home view after this long untouched: 0 (never) | 30 | 60 | 300
    "atlas_3d_director": [],              # the sidebar's Live Aboard flies to these when they go off: [{"entity": event.*|binary_sensor.*|alarm_control_panel.*, "camera": camera.* or ""}]; [] = off
    "atlas_3d_director_people": [],       # ...and to these people and tags when they go into a room: [{"key": person.x | "beacon:<tracked key>", "rooms": [room names; [] = any room, or a person arriving home]}]; [] = off; personal, kept here only, never sent
    "atlas_3d_carries": {},               # who carries what: {"person.x": [tracked keys]}; personal, kept here only, never sent
    "emergency_entities": [],             # the Atlas emergency lighting test's lights, when set; [] = HA's "emergency" groups, else the default rule — see emergency_test.py
    "vacation_mode_tracked_since": 0,     # backend-only: epoch-s from which every vacation span is in vacation_mode_periods (stamped once on upgrade if Vacation Mode ran before spans were recorded; 0 = always) — vacation_mode.py learned_pattern
    "vacation_mode_pattern_prev": {},     # backend-only: the last pattern learned before a vacation — stands in while a new vacation's build finds nothing (vacation_mode.py learned_pattern)
    "vacation_mode_pattern_attempt": [0, 0],  # backend-only: [enabled_at, epoch-s] of the last build that found nothing usable — retried hourly, not every tick
    "vacation_mode_pattern_for": 0,       # backend-only: the enabled_at a carried-over pattern serves — turned back on within 3 weeks of a trip, it resumes that trip's routine (vacation_mode.resumable)
    "vacation_mode_last_off": {},         # backend-only: {ts, by, via, how} — who last turned Vacation Mode off, for the panel and the turned-off notice
    # Trip options (0.38.172), each off until set — vacation_mode.OPTION_DEFAULTS
    "vacation_mode_dark_only": False,     # lights go on only after sunset (+ offset) and before sunrise
    "vacation_mode_dark_offset_min": 0,   # -60..120 minutes after sunset
    "vacation_mode_end_at": 0,            # epoch-s the trip ends (it turns itself off then); 0 = no end
    "vacation_mode_pause_home": False,    # anyone's person.* at home: nothing is switched until they leave
    "vacation_mode_bedtime": "",          # "HH:MM" (17:00-03:00): lights off from then (±20 min) until 05:00
    "vacation_mode_max_on_min": 0,        # 0 = no limit, else 15-720: a light it turned on goes off after this, and rests as long
    "vacation_mode_max_lights": 0,        # 0 = no limit, else 1-50: at most this many of the pattern's lights on at once
    "vacation_mode_anchors": [],          # up to 10 light entity ids held on over the evening they were really on (last week, or on average); bedtime still ends them
    # 2026-10-31: where each weekday's routine comes from — vacation_mode.build_routine
    "vacation_mode_source": "last_week",  # "last_week": the same day last week | "month": each weekday's average over the last month; fixed for a trip when it is turned on
    "vacation_mode_trip_source": "",      # backend-only: the source the running (or last) trip was turned on with; "" = before the choice existed (the monthly average)
    "vacation_mode_pattern_source": "",   # backend-only: the source vacation_mode_pattern was built from ("" = month)
    "vacation_mode_pattern_prev_source": "",  # backend-only: the same for vacation_mode_pattern_prev
    "vacation_mode_pattern_end": 0,       # backend-only: a resumed trip whose source was changed is learned again from history ending here; 0 = nothing to redo
    "overview_show_walls": False,   # Overview: draw RF barrier walls over the map
    "overview_show_outdoor": False, # Overview: draw outdoor areas (sheds, driveways) as an overlay
    "overview_show_trails": False,  # Overview/Pure Live: fading movement trail behind each tracked object
    "health_reminder_enabled": False,  # monthly calibration accuracy reminder (off by default)
    "health_reminder_last_ts":  None,  # epoch seconds when reminder was last shown
    "adaptive_learning_enabled": False,  # experimental: passive room fingerprint learning
    "adaptive_floor_detection": False,   # experimental: cross-floor attenuation learning
    # Calibration points PadSpan takes by itself from pinned beacons ("[auto]", every ten minutes; Beacon Tune's
    # Auto-Cal). Off: PadSpan is moving away from them (the owner, 2026-12-12: "ease your way out of this"), so a new
    # house never starts. It was on for every house until then, and a house that has such points keeps it as it was
    # (auto_points_stamp): some have almost no others.
    "beacon_auto_calibrate": False,
    # Who said so: "start" nobody, a house with none of them | "kept" nobody, on as it always was, and it has them |
    # "chosen" somebody pressed the switch | "" settings from before this, not looked at yet.
    "beacon_auto_by": "start",
    "beacon_auto_told": False,           # Calibration's one card about those points was answered: it never comes back
    "overview_persistent_pins": False,   # show away beacons at last known position on overview map
    # 3D isometric view layout (Maps tab)
    "maps_iso_floor_gap":    200,   # px spacing between floors
    "maps_iso_horiz_gap":    0,     # px L/R horizontal offset
    "maps_iso_focus":        None,  # z_level to highlight, or null = all
    # 3D isometric view layout (Overview tab) — also the Atlas builder's own
    # camera (Mapping -> Atlas builder seeds host.view from these same keys).
    "overview_iso_floor_gap": 150,
    "overview_iso_horiz_gap": 0,
    "overview_iso_focus":     None,
    # Atlas's own zoom (2026-09-22: "stabilize the zoom in, so when
    # that is locked well, it can stay that way for months if needed" — the
    # sidebar Atlas panel is set up once and left running unattended; an
    # in-memory-only zoom reset to 1.0 on every reboot/reload, which is
    # exactly the kind of drift that made "the map keeps getting smaller"
    # look like a recurring bug rather than a one-time setting never saved).
    "overview_iso_zoom":      1.0,
    # Advanced-mode extra tabs (user picks from Settings → UI Structure)
    "advanced_extra_tabs": [],
    # HA entity publishing controls
    "ha_entity_tracker_enabled":          True,
    "ha_entity_area_enabled":             True,
    "ha_entity_distance_enabled":         True,
    "ha_entity_scanner_distance_enabled": True,
    # MQTT (experimental, off by default)
    "mqtt_publish_enabled": False,
    # ESPresense MQTT ingestion (off by default — requires HA MQTT integration)
    "espresense_mqtt_enabled": False,
    "espresense_topic_prefix": "espresense",
    "tasmota_ble_enabled": False,
    "espresense_room_map": {},              # {"espresense_room": "HA Area Name"}
    # ESPresense Companion import (standalone .NET app / HA add-on)
    "espresense_companion_url": "",         # e.g. "http://espresense:8267" — empty = disabled
    # Aggressive BLE reseed for Shelly/passive proxies (off by default)
    # When enabled, reseeds from HA discovered-service-info every 5s instead of 30s.
    # Helps with HA 2026.4+ where habluetooth dedup suppresses repeat callbacks.
    "aggressive_ble_reseed": False,
    # Presence poll interval (seconds).  How often the smoothing pipeline runs.
    # Lower = faster room transitions but higher CPU.  Default 5 s (installs
    # from before 0.21 may still hold the old 10 s).
    "presence_poll_interval_s": 5,
    # Low-power refresh (seconds, #118): 0 = off, as before. 10-60: the live
    # snapshot is built at most this often, every screen and the presence
    # poll sharing it, and the presence poll runs no more often either.
    "low_power_refresh_s": 0,
    # BLE reseed interval (seconds).  How often bluetooth_live re-reads every
    # scanner's list (HA's callbacks carry only one scanner's view of a
    # device).  5 s = every poll, so no scanner's reading is older than one
    # poll; adverts already read are skipped, which keeps it cheap. Was 30 s.
    "ble_reseed_interval_s": 5,
    # One-time (November 2026): an install still on the old kalman_q 0.125 or
    # ble_reseed_interval_s 30 — never changed, as almost nobody had — is
    # moved to the new defaults once; a value someone set stays.
    "room_speed_v1_applied": False,
    # How long an object that was never identified is kept in object history.
    # Tagged/identified objects never expire regardless of this.  The whole
    # cache ships in every live_snapshot (polled every 5s), so longer windows
    # cost payload size and poll time: 7 days measured 16.4k objects / 19.5MB
    # / 2-7s per poll, 1 day 2.8k / 3.8MB / sub-second.  Allowed: 1, 2, 7, 14.
    "object_history_days": 1,
    # The Atlas sidebar panel (panel.py registers it at setup, so a change
    # takes a Home Assistant restart). On by default (2026-09-28): off, it
    # was the one place the lighting product lives and almost nobody found it.
    "lights_panel_enabled": True,
    # One-time: installs from before that default had it off only because it
    # WAS the default — nobody chose it. async_load turns it on once for them,
    # records that here, and never touches it again (off stays off after).
    "atlas_default_v1_applied": False,
    "ha_entity_occupancy_enabled": False,  # expose occupancy estimate sensors to HA
    "visitors_24h_enabled": False,         # People in building counts different people over the day (visitor_log.py): off, nothing kept (the Occupancy screen, beside Hybrid counting)
    "subzones_enabled": False,             # sub-zones (subzones.py): bed/couch/desk areas with their own sensors
    "screens_remote_enabled": False,       # open screens listed, reloaded and spoken to from HA (screens.py)
    "bermuda_ignore": False,  # experimental: ignore all Bermuda integration data
    "ripple_enabled": False,  # Ripple's Zigbee motion read as Ripple (ripple.py): its add-on (ripple.RIPPLE_ADDON) and on
    "atlas_ripple_enabled": False,  # Atlas, the classic layout: Ripple's radio links on the map (ripple.links), as the ⋯ list's line does per screen
    # HA Tags integration
    "tags_room_events_enabled": False,     # emit tag_scanned on room changes
    "tags_nfc_identify_enabled": False,    # NFC tap-to-identify BLE objects
    "tags_phone_autolink_enabled": False,  # auto-track phone on NFC scan
    # Quiet mode — hide unidentified objects everywhere
    "quiet_mode": False,
    # Show lengths in feet and inches (Mapping's measuring and the rooms helper; stored in metres either way)
    "units_feet": False,
    # Experimental: 2D flat map mode (replaces 3D isometric view)
    "overview_2d_mode": False,
    # Followed BLE addresses (uppercase MAC/key strings)
    "followed_addrs": [],
    # Beacon profiling / characteristics
    "beacon_profiling_enabled": True,     # master toggle for beacon profiling feature
    "beacon_tune_disabled": [],           # device_ids excluded from calibration tuning
    "beacon_group_overrides": {},         # device_id → model_key override (ungroup/regroup)
    # Private BLE IRK devices (managed in PadSpan — no separate integration needed)
    "irk_devices": [],                    # [{name: str, irk_hex: str, via?: "irk_capture" | "key_reader"}]
    # Curated room → object map (room name → list of object keys).  Set via the
    # padspan_ha.set_room_tag_map service / Manage UI.  Persisted here so it
    # survives restarts and integration reloads — previously the coordinator's
    # room_tag_map was in-memory only and reset to {} on every restart.
    "room_tag_map": {},                   # {room_name: [object_key, ...]}
    # ── Forensics (off by default — records presence sessions of ALL nearby
    # BLE devices, including neighbours/passers-by, for time-window queries.
    # Privacy-sensitive: user must opt in via Settings → Features.) ──────────
    "forensics_enabled": False,
    "forensics_retention_days": 14,       # allowed: 7, 14, 30, 60, 90
    # PadSpan Pro licence (validated against traks.ca/license, product=padspan).
    # Set only via the padspan_ha/forensics_license_activate command.
    "forensics_license_key": "",
    "forensics_license_expires": "",
    # True only for a key minted by padspan_ha/trial_start (the one-time 3-month
    # PadSpan Pro trial; Bright Pro before 2026-10-27). Display-only — licence.py's tier ladder does not read
    # it, a trial key gates identically to a purchased one.
    "license_is_trial": False,
    # This home among the key's homes (licence_homes.py): the token the
    # licence server rotates at each check, and the name the owner gave it.
    "license_home_token": "",
    "license_home_label": "",
    "license_home_status": "",   # the server's last word on this home, when it refused it
    "license_homes_used": 0,     # how many homes the key is on, as the server last said
    # How many of them are PadSpan's (not a home only OS 2 Local for Control4 uses): the reports rule's count, as the
    # server last said (homes_padspan, licence server step 11); None while a server never said (use homes_used).
    "license_homes_padspan": None,
    "license_homes_warning": {},  # past two homes with a report off somewhere: licence_homes.homes_warning
    # This install's own id for the licence server, made once, only where Home
    # Assistant's instance id can't be read (licence_homes.machine_id).
    "license_install_id": "",
    # When the update check and the licence recheck last ran (epoch seconds):
    # one within 20 hours makes the next wait, so a restart does not ask again.
    "server_checked_at": 0,
    # ── Enterprise preview features (off by default) ─────────────────────────
    "walk_to_identify_enabled": False,      # spatial correlation device discovery ("who just walked in?")
    "radio_map_enabled": False,             # RSSI heatmap overlay on floor plan maps
    "distortion_map_enabled": False,        # calibration disagreement visualization
    "roomplan_import_enabled": False,       # Rooms tab: also import Apple RoomPlan .json scans
    "vacuum_import_enabled": False,         # Rooms tab: "Import from a robot vacuum" (vacuum_import.py)
    "iphone_irk_guide": False,              # phone setup: iPhones get the IRK steps, not BLE Transmitter (#69)
    # A NEW install's first steps (onboarding.py): when its settings were
    # first made, then how long it took to the first room and the first
    # calibration point, as buckets. {} on every install from before 0.38.165,
    # which is never measured. A brand-new install also starts with
    # iphone_irk_guide on (SettingsStore.async_load).
    "onboarding": {},
    # ── RSSI vector capture (off by default) ─────────────────────────────────
    # Records the full per-scanner RSSI vector for tracked objects, plus the
    # room the pipeline chose, so a trace can be replayed offline against
    # changed code.  Session-scoped: nothing is written until an operator
    # starts a recording, and a session is capped at 60 minutes and 25 MB.
    "rssi_capture_enabled": False,
    "rssi_capture_retention_days": 14,      # allowed: 1, 3, 7, 14, 30
}


# ── Enhanced security: who turned it on, and the one question ─────────────────────────────────────────────────────
# PadSpan 0.38.270 to 0.38.367 turned the switch on at a new install's first run (2026-11-19 to 2026-12-22, and every
# stable install until a stable after 0.38.360), and nothing recorded it; before 0.38.371 the switch also did less
# (it hid nothing in the entities). So a home with it on and no change of it recorded since PadSpan records them has
# made no choice PadSpan knows of, whenever it was set up: it is asked once, and its entities hide nothing until it
# answers (security_choice_recorded).
# How a change came: the Settings card's switch ("settings"), the one question ("card"), a restored backup's settings
# ("restore"), a factory reset ("reset"). No first run sets it any more, and no service does.
SECURITY_PRESS_BY = ("settings", "card", "restore", "reset")
SECURITY_PRESSES_KEPT = 20
SECURITY_ASK_WORDS = ("due", "kept", "off")


def security_choice_recorded(data: dict[str, Any] | None) -> bool:
    """Whether this home's own choice about Enhanced security is on record: a change of the switch recorded since
    PadSpan records them (security_pressed; the one question's answer is one), or the answer "kept". With the switch
    on, PadSpan's entities hide their radio data only then (ws_common.entities_hidden); with it on and nothing on
    record the one question is due (security_ask_stamp)."""
    return isinstance(data, dict) and (bool(data.get("enhanced_security_presses"))
                                       or data.get("enhanced_security_ask") == "kept")


def security_ask_stamp(data: dict[str, Any]) -> bool:
    """Makes the one question due (enhanced_security_ask "due") in a home that has the switch on with no choice on
    record (security_choice_recorded) and was never asked, whenever it was set up. Any other home is never asked.
    True when it changed `data`."""
    if (data.get("enhanced_security_ask") or data.get("enhanced_security") is not True
            or security_choice_recorded(data)):
        return False
    data["enhanced_security_ask"] = "due"
    return True


def security_pressed(data: dict[str, Any], on: bool, by: str, now_ts: float, answer: str = "") -> dict[str, Any]:
    """The fields that go with setting Enhanced security to `on` by `by` (SECURITY_PRESS_BY) in a home whose
    settings are `data`: the change, recorded with its time and way, and the one question answered ("kept" or
    "off": the card's `answer`, else what the switch now is, so it is never asked after a change made elsewhere).
    Nothing when it does not change, unless it is the card's answer."""
    if (data.get("enhanced_security") is True) == on and not answer:
        return {}
    presses = [p for p in (data.get("enhanced_security_presses") or []) if isinstance(p, dict)]
    out: dict[str, Any] = {"enhanced_security_presses": [*presses, {"at": round(now_ts), "on": on, "by": by}][
        -SECURITY_PRESSES_KEPT:]}
    if answer or data.get("enhanced_security_ask") == "due":
        out["enhanced_security_ask"] = answer or ("kept" if on else "off")
    return out


def security_record_kept(live: dict[str, Any] | None, other: dict[str, Any], by: str, now_ts: float) -> dict[str, Any]:
    """Through a restore or a factory reset (`other` the settings coming in): this install's own record and answer
    stay, never the backup's, and a change of the switch they bring is recorded as `by`'s. A restore puts a choice on
    record only when the backup has one of its own (security_choice_recorded)."""
    live = live or {}
    out = {"enhanced_security_presses": list(live.get("enhanced_security_presses") or []),
           "enhanced_security_ask": str(live.get("enhanced_security_ask") or "")}
    mine, on = {**live, **out}, other.get("enhanced_security") is True
    if by == "restore" and on and not security_choice_recorded(other):
        # The backup's "on" is nobody's choice (a first run of 0.38.270 to 0.38.367 turned it on): it records none.
        # Off stays off where this home's own last recorded change turned it off; else it is on with nothing hidden
        # until the one question, now due, is answered.
        last = (out["enhanced_security_presses"] or [{}])[-1]
        if isinstance(last, dict) and last.get("on") is False:
            return {**out, "enhanced_security": False}
        if not security_choice_recorded(mine) and not out["enhanced_security_ask"]:
            out["enhanced_security_ask"] = "due"
        return {**out, "enhanced_security": True}
    if (by == "restore" and not on and not security_choice_recorded(other)
            and live.get("enhanced_security") is True and security_choice_recorded(mine)):
        return {**out, "enhanced_security": True}   # this home chose it, on record; the backup's "off" was nobody's
    # A backup's own recorded choice to keep it on comes back with it: on record here too, so never asked.
    answer = "kept" if by == "restore" and on and not security_choice_recorded(mine) else ""
    pressed = security_pressed(mine, on, by, now_ts, answer)
    if by == "restore" and not security_choice_recorded(other):
        pressed.pop("enhanced_security_ask", None)   # the switch went off, but nobody answered the one question
    return {**out, **pressed}


def purpose_ask_kept(live: dict[str, Any] | None, other: dict[str, Any] | None) -> str:
    """settings["purpose_ask"] through a settings restore (`other` is the settings coming in): this install's own,
    never the backup's, so a backup from a new install's first day never asks an older one. A new install still
    asking ("due", or "skipped") whose restored settings already hold an answer is done: it was answered there."""
    from .onboarding import purpose_keys  # noqa: PLC0415
    mine = str((live or {}).get("purpose_ask") or "")
    return "done" if mine in ("due", "skipped") and purpose_keys((other or {}).get("purpose")) else mine


def live_first_kept(live: dict[str, Any] | None, other: dict[str, Any] | None,
                    from_bright: bool = False) -> dict[str, Any]:
    """onboarding["live_first"] through a settings restore or a Bright import
    (`other` is the settings coming in). This install's own answer
    ("switched", "chosen") always stays. Otherwise:

    - a restore never leaves "pending": restoring is choosing settings, the
      mode among them, so a new install's switch to Live must not run over it;
    - a Bright import keeps this install's "pending" unless Bright itself was
      Live or had answered: PadSpan Bright never asked (it is never marked),
      so its default "sample" is no one's choice, and a move from Bright
      would otherwise end on the demo house for good.

    Returns {"onboarding": ...} to apply, or {} when there is nothing to change."""
    a, b = live or {}, other or {}
    mine = a.get("onboarding").get("live_first") if isinstance(a.get("onboarding"), dict) else None
    ob = dict(b["onboarding"]) if isinstance(b.get("onboarding"), dict) else None
    if mine in ("switched", "chosen"):
        return {"onboarding": {**(ob or {}), "live_first": mine}}
    if from_bright and mine == "pending" and (ob or {}).get("live_first") not in ("switched", "chosen") \
            and b.get("data_mode") != "live":
        return {"onboarding": {**(ob or {}), "live_first": "pending"}}
    if ob is None:
        return {}
    if ob.get("live_first") == "pending":
        del ob["live_first"]
    return {"onboarding": ob}


def free_basics_3d_due(data: dict[str, Any]) -> bool:
    """Whether free_basics_3d_once has its once still to run: the free basics are on and it never ran here."""
    from . import licence as _licence  # noqa: PLC0415
    return _licence.free_basics() and not data.get("atlas_3d_default_v1_applied")


def free_basics_3d_once(data: dict[str, Any], house3d_written: bool = False) -> bool:
    """Live Aboard on by default, once, while the 3D house's basics are on the
    bottom rung (licence.free_basics, from December 1; before it, this does
    nothing and the file is what it always was). A new install starts with it
    on. It turns on only where "off" was never a choice: no licence key (a key
    had the 3D house to choose), no choice ever stored (a settings_set of
    atlas_3d_enabled, or a settings restore, spends this once:
    ws_settings, ws_backup), and the 3D house's file never written
    (`house3d_written`: an install that had Live Aboard on and turned it off
    has one). Anything else keeps what it has. A screen still opens on the flat
    map until someone picks 3D there, and a screen too slow for it stays flat
    (lights_map.js). Whether it changed anything (atlas_3d_default_v1_applied,
    its once)."""
    if not free_basics_3d_due(data):
        return False
    if not str(data.get("forensics_license_key") or "").strip() and not house3d_written:
        data["atlas_3d_enabled"] = True
    data["atlas_3d_default_v1_applied"] = True
    return True


def trial_state_kept(live: dict[str, Any] | None, other: dict[str, Any] | None = None) -> dict[str, Any]:
    """The trial milestone's two per-install facts, kept through a settings
    restore, a factory reset and a Bright import (`other` is the settings
    coming in; none for a reset). Like the licence, neither is house
    configuration: an answer given anywhere stays given (trial_nudge_done),
    and the install is as old as its earliest real sighting (first_seen_ts,
    the smaller positive value) — so an older backup can neither bring the
    card back nor restart its week."""
    a, b = live or {}, other or {}
    out: dict[str, Any] = {"trial_nudge_done": bool(a.get("trial_nudge_done") or b.get("trial_nudge_done")),
                           "tester_nudge_done": bool(a.get("tester_nudge_done") or b.get("tester_nudge_done")),
                           "launch_card_done": bool(a.get("launch_card_done") or b.get("launch_card_done")),
                           "lifetime_card_done": bool(a.get("lifetime_card_done") or b.get("lifetime_card_done")),
                           "addon_sale_card_done": bool(a.get("addon_sale_card_done") or b.get("addon_sale_card_done")),
                           "boxing_day_card_done": bool(a.get("boxing_day_card_done") or b.get("boxing_day_card_done")),
                           "house3d_free_card_done": bool(a.get("house3d_free_card_done") or b.get("house3d_free_card_done")),
                           "c4local_offer_done": bool(a.get("c4local_offer_done") or b.get("c4local_offer_done")),
                           "trial_end_week_done": bool(a.get("trial_end_week_done") or b.get("trial_end_week_done")),
                           "trial_end_day_done": bool(a.get("trial_end_day_done") or b.get("trial_end_day_done")),
                           "trial_end_no_thanks": bool(a.get("trial_end_no_thanks") or b.get("trial_end_no_thanks"))}
    # A trial that ran here, and the keys the licence server refused: this install's history, so neither a second trial
    # nor a refused key comes back with a restore or a reset. Said only when either side has one.
    if trial_had(a) or trial_had(b):
        out["license_trial_had"] = True
    _refused = refused_keys_merged(a.get("license_refused_keys"), b.get("license_refused_keys"))
    if _refused:
        out["license_refused_keys"] = _refused
    # Feature tips (tips.py): what was shown, dismissed or used is this install's history, merged from both sides
    # (merge_state), so a restore or a reset never brings a seen tip back; and "No more tips" stays: the live switch
    # (this install's choice now) wins, the other side's only where the live settings never had one.
    if a.get("tips_state") or b.get("tips_state"):
        from .tips import merge_state as _merge_tips  # noqa: PLC0415
        out["tips_state"] = _merge_tips(a.get("tips_state"), b.get("tips_state"))
    _tips_on = a.get("tips_enabled") if isinstance(a.get("tips_enabled"), bool) else b.get("tips_enabled")
    if isinstance(_tips_on, bool):
        out["tips_enabled"] = _tips_on
    # The usage report's add-on facts (addon_report.py) are this install's, like its first sighting: kept.
    _ars = next((v for v in (a.get("addon_report_seen"), b.get("addon_report_seen")) if isinstance(v, dict) and v), None)
    if _ars is not None:
        out["addon_report_seen"] = dict(_ars)
    seen = [v for v in (a.get("first_seen_ts"), b.get("first_seen_ts"))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
    if seen:
        out["first_seen_ts"] = min(seen)
    # The code running here did not change with a restore, so there is no new
    # update to announce: the later "what's new" version stands, or the update
    # banner (and its one-time trial line) would show again.
    def _ver(v: Any) -> tuple[int, ...] | None:
        try:
            parts = tuple(int(p) for p in str(v).split("."))
        except (TypeError, ValueError):
            return None
        return parts if len(parts) == 3 else None
    versions = [v for v in (a.get("whatsnew_seen_version"), b.get("whatsnew_seen_version")) if _ver(v)]
    if versions:
        out["whatsnew_seen_version"] = max(versions, key=_ver)
    return out


def room_walk_default_stamp(data: dict, points: Any) -> bool:
    """Walk a room on by default, once (see room_walk_default_v1_applied).
    `points` are the calibration store's points: a saved walk among them
    means the walk was on here and someone turned it off, so that off stays.
    Changes `data`; True when it did."""
    if data.get("room_walk_default_v1_applied"):
        return False
    if data.get("calibration_room_walk") is not True:
        from .room_walk import SOURCE  # noqa: PLC0415
        if not any(isinstance(p, dict) and p.get("source") == SOURCE for p in (points or [])):
            data["calibration_room_walk"] = True
    data["room_walk_default_v1_applied"] = True
    return True


def excluded_since_kept(since: Any, excluded: Any, now: float, *, at_least: bool = False) -> dict[str, dict[str, Any]]:
    """excluded_since for the receivers switched off now: one that was off keeps its entry, a new one is off since
    `now` (at_least: it was off before anyone noted when), and one that is back on loses its entry, so switching it
    off again starts afresh, with the reminder."""
    had = since if isinstance(since, dict) else {}
    out: dict[str, dict[str, Any]] = {}
    for src in excluded if isinstance(excluded, list) else []:
        if not isinstance(src, str):
            continue
        e = had.get(src)
        if isinstance(e, dict) and isinstance(e.get("since"), (int, float)):
            out[src] = e
        else:
            out[src] = {"since": int(now), **({"at_least": True} if at_least else {})}
    return out


def excluded_since_stamp(data: dict) -> bool:
    """Receivers switched off before excluded_since was kept: since at least today. Called from async_load and from a
    restore (ws_backup). Returns whether it changed anything."""
    kept = excluded_since_kept(data.get("excluded_since"), data.get("excluded_scanners"), time.time(), at_least=True)
    if kept == (data.get("excluded_since") or {}):
        return False
    data["excluded_since"] = kept
    return True


def room_parts_stamp(data: dict, loaded: Any) -> bool:
    """Shades and Thermostats were Audio's parts of a room's card until 2026-11-26; now each has its own switch, off by
    default. A house that had Audio on keeps them (the owner's rule: don't take from current users): set only while the
    loaded settings have no such key. Called from async_load and from a restore (ws_backup). Returns whether it set
    anything."""
    if not isinstance(loaded, dict) or loaded.get("atlas_audio_enabled") is not True:
        return False
    keys = [k for k in ("atlas_shades_enabled", "atlas_thermostats_enabled") if k not in loaded]
    for k in keys:
        data[k] = True
    return bool(keys)


def auto_points_before(data: dict, loaded: Any) -> None:
    """Settings from before beacon_auto_by (`loaded`, or none that could be read): the switch for points from pinned
    beacons stands as that version had it, on unless somebody turned it off, and is not looked at yet
    (auto_points_stamp does, once the points are there to see). Changes `data`."""
    was = loaded if isinstance(loaded, dict) else {}
    if "beacon_auto_by" not in was:
        data["beacon_auto_calibrate"] = was.get("beacon_auto_calibrate") is not False
        data["beacon_auto_by"] = ""


def auto_points_stamp(data: dict, points: Any) -> bool:
    """Whose the switch for points from pinned beacons is, once (beacon_auto_by). `points` are the calibration store's.
    Off: somebody's press, as every house had it on. On with such points here: kept, so the house goes on exactly as
    it was. On with none: nobody ever had anything from it, so it goes off and the house never starts. No point is
    ever touched. Changes `data`; True when it did."""
    if data.get("beacon_auto_by"):
        return False
    from .calibration_store import is_beacon_auto_point  # noqa: PLC0415
    if data.get("beacon_auto_calibrate") is not True:
        data["beacon_auto_by"] = "chosen"
    elif any(isinstance(p, dict) and is_beacon_auto_point(p.get("label")) for p in points or ()):
        data["beacon_auto_by"] = "kept"
    else:
        data["beacon_auto_by"], data["beacon_auto_calibrate"] = "start", False
    return True


def auto_points_state(data: Any) -> str:
    """The one rule for whether PadSpan takes points by itself from pinned beacons, as the switch shows it and the
    poll obeys it: "on", the switch on and the house's choice made (beacon_auto_by set); "waiting", the switch on but
    the choice not made yet (settings from before 0.38.353 whose points could not be looked at, a calibration file
    set aside, or the first seconds of a start before calibration loads): no point is taken, as one taken would make
    the choice "kept" for good, so the switch must not read ON; "off" otherwise, and for settings that can't be read.
    presence_coordinator._auto_points_on, the settings sent to the panel (ws_common._get_settings: _auto_points) and
    the usage report (telemetry.auto_points_word) all ask this."""
    if not isinstance(data, dict) or data.get("beacon_auto_calibrate") is not True:
        return "off"
    return "on" if data.get("beacon_auto_by") else "waiting"


def auto_points_restored(live: dict, data: dict) -> dict:
    """Settings being restored (`data`) over this install's (`live`): a press of the switch made here stays, so an
    older backup never starts those points again, and neither does the card about them come back once answered. A
    backup from before the switch said whose it was is looked at again with the points restored. Changes and returns
    `data`."""
    if live.get("beacon_auto_by") == "chosen":
        data["beacon_auto_calibrate"], data["beacon_auto_by"] = live.get("beacon_auto_calibrate") is True, "chosen"
    else:
        auto_points_before(data, dict(data))
    data["beacon_auto_told"] = live.get("beacon_auto_told") is True or data.get("beacon_auto_told") is True
    return data


def ai_plans_stamp(data: dict, loaded: Any) -> bool:
    """The AI map-building switch (ai_plans_enabled, 2026-11) on an upgrade:
    a home that had turned the stair finder on comes up with the master
    switch on too, so nobody loses the stair finder (2026-11-02:
    "Anyone using the stair find has the switch on by default"); every
    other home, and a fresh install, gets False. Decided once: only while
    the loaded settings have no ai_plans_enabled at all. Called from
    async_load and from a restore (ws_backup), which hot-patches the data
    without a load. Returns whether it set anything."""
    if not isinstance(loaded, dict) or "ai_plans_enabled" in loaded:
        return False
    data["ai_plans_enabled"] = loaded.get("ai_stairs_enabled") is True
    return True


@dataclass
class SettingsStore:
    # The three field annotations below do NOT get their usual @dataclass
    # treatment: this class defines its own __init__ immediately after them,
    # and @dataclass never generates/overrides __init__ when the class
    # already has one. They still document the instance's shape (and drive
    # __repr__/__eq__, which the dataclass machinery does still generate),
    # but SettingsStore(hass=..., store=..., data=...) — the signature these
    # annotations imply — is not how this class is actually constructed;
    # only SettingsStore(hass) is.
    hass: HomeAssistant
    store: Store
    data: dict[str, Any]

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._raw_store = Store(hass, 1, SETTINGS_STORE_KEY)
        from .safe_store import wrap_store
        self.store = wrap_store(self._raw_store, hass, "settings")
        self.data = dict(DEFAULT_SETTINGS)

    async def async_load(self) -> dict[str, Any]:
        """Load and merge persisted settings onto defaults.

        Merging ensures new keys added in future versions get their defaults
        while preserving the user's existing overrides.
        """
        # Looked at BEFORE the load: the other stores load beside this one
        # and a brand-new install's would be written by the time it returned.
        first_run = await self._first_run()
        loaded = await async_load_readable(self.store, lambda d: isinstance(d, dict))
        if isinstance(loaded, dict):
            self.data = {**DEFAULT_SETTINGS, **loaded}
            # A stored False stays: it does nothing here, and an older version
            # read back with no key would turn the online lookup on again.
            for key in RETIRED_SETTINGS:
                if self.data.get(key) is not False:
                    self.data.pop(key, None)
        else:
            self.data = dict(DEFAULT_SETTINGS)
        # A brand-new install — no settings file and no other PadSpan file in
        # .storage — starts with the iPhone setup steps on and its first steps
        # measured, and opens on its own house as soon as Home Assistant
        # reports a Bluetooth scanner (onboarding.py, "live_first"). Every
        # install from before keeps what it has (the guide off unless someone
        # turned it on, and the mode it is in). Decided once: the file saved
        # below makes every later load an existing install, and a factory
        # reset or a restore writes one too.
        if loaded is None and first_run:
            self.data["iphone_irk_guide"] = True
            # Enhanced security starts off, a new install too (owner, 2026-12-22; it
            # started on from 2026-11-19): an administrator turns it on in Settings.
            self.data["onboarding"] = {"setup_ts": time.time()}
            # PadSpan Bright is the Atlas alone: it has no presence screens to
            # open on, so its mode is left as it always was.
            if EDITION != "bright":
                self.data["onboarding"]["live_first"] = "pending"
                # The first-run question (onboarding.PURPOSE_KEYS), once, here only: an install from before is
                # never asked out of the blue. Bright has no presence or plan to offer, so it is not asked.
                self.data["purpose_ask"] = "due"
        # Normalize followed_addrs: uppercase + dedup (order preserved).
        # Every comparison in the system (frontend followedHas, backend
        # settings_set, tag_integration) is uppercase; historic entries were
        # saved in mixed formats and silently failed to match.
        _normalized = False
        try:
            _fa = self.data.get("followed_addrs") or []
            _seen: set[str] = set()
            _norm: list[str] = []
            for _x in _fa:
                if not isinstance(_x, str):
                    continue
                _u = _x.strip().upper()
                if _u and _u not in _seen:
                    _seen.add(_u)
                    _norm.append(_u)
            if _norm != _fa:
                self.data["followed_addrs"] = _norm
                _normalized = True
        except Exception:
            _quiet_error("settings_store:load")
            pass
        room_parts_stamp(self.data, loaded)
        if excluded_since_stamp(self.data):
            _normalized = True
        # Points from pinned beacons: a house from before keeps its switch until its points are seen; a new one is off.
        if not (loaded is None and first_run):
            auto_points_before(self.data, loaded)
            # Where the house's notices go: a house from before has them worked out once Home Assistant has started.
            from .alert_recipients import notices_before  # noqa: PLC0415
            notices_before(self.data, loaded)
        # Vacation Mode spans are recorded from this code on. An install
        # that ran Vacation Mode before has unrecorded ones in the recorder
        # until now (vacation_mode.py learned_pattern, round 6).
        if isinstance(loaded, dict) and "vacation_mode_tracked_since" not in loaded:
            # Recorded spans count too: a 0.38.74-75 reset cleared the other
            # three but kept them (round 7).
            ran = bool(loaded.get("vacation_mode_enabled") or loaded.get("vacation_mode_pattern")
                       or loaded.get("vacation_mode_pattern_built_at") or loaded.get("vacation_mode_periods"))
            self.data["vacation_mode_tracked_since"] = time.time() if ran else 0
        # The AI map-building switch, once: on where the stair finder was.
        if ai_plans_stamp(self.data, loaded):
            _normalized = True
        # Enhanced security on with no choice on record (a first run of 0.38.270 to 0.38.367 turned it on, or a press
        # before presses were recorded): its administrator is asked once.
        if security_ask_stamp(self.data):
            _normalized = True
        # First sight of this install, once (see first_seen_ts above).
        _fs = self.data.get("first_seen_ts")
        if isinstance(_fs, bool) or not isinstance(_fs, (int, float)) or _fs <= 0:
            self.data["first_seen_ts"] = time.time()
            _normalized = True
        # Atlas on by default, once. Runs before panel.py reads the
        # setting — settings are a critical store, loaded before the panel is
        # registered — so the sidebar entry appears on the restart the update
        # itself needs. A fresh install lands here too and just records it.
        if not self.data.get("atlas_default_v1_applied"):
            self.data["lights_panel_enabled"] = True
            self.data["atlas_default_v1_applied"] = True
            _normalized = True
        # Live Aboard on by default, once, from the free basics (free_basics_3d_once).
        if free_basics_3d_due(self.data) and free_basics_3d_once(self.data, await self._house3d_written()):
            _normalized = True
        # Faster room changes, once (see room_speed_v1_applied above).
        if not self.data.get("room_speed_v1_applied"):
            if self.data.get("kalman_q") == 0.125:
                self.data["kalman_q"] = DEFAULT_SETTINGS["kalman_q"]
            if self.data.get("ble_reseed_interval_s") == 30:
                self.data["ble_reseed_interval_s"] = DEFAULT_SETTINGS["ble_reseed_interval_s"]
            self.data["room_speed_v1_applied"] = True
            _normalized = True
        # Only re-save if new defaults were added (loaded was missing keys)
        if _normalized or not isinstance(loaded, dict) or set(self.data.keys()) != set(loaded.keys()):
            await self.store.async_save(self.data)
        return self.data

    async def _first_run(self) -> bool:
        """No PadSpan file at all in .storage (not even a corrupt settings
        file Home Assistant moved aside). Anything unsure is not a first run."""
        hass = getattr(self, "hass", None)
        if hass is None:
            return False
        prefix = SETTINGS_STORE_KEY.split(".")[0] + "."

        def _scan() -> bool:
            d = Path(hass.config.path(".storage"))
            if not d.exists():
                return True
            return not any(p.name.startswith(prefix) for p in d.iterdir())
        try:
            return (await hass.async_add_executor_job(_scan)) is True
        except Exception:  # noqa: BLE001 - unsure: an existing install
            _quiet_error("settings_store:first_run")
            return False

    async def _house3d_written(self) -> bool:
        """Whether the 3D house's file (padspan_ha.house3d) was ever written here: only Live Aboard on writes it, so
        an install that has one had it on (house3d_store.async_file_exists; an unanswerable check counts as yes).
        Without a Home Assistant to ask there is no file."""
        hass = getattr(self, "hass", None)
        if hass is None:
            return False
        from .const import HOUSE3D_STORE_KEY  # noqa: PLC0415
        from .ws_common import _store_file_written  # noqa: PLC0415
        return await _store_file_written(hass, HOUSE3D_STORE_KEY)

    async def async_free_basics_3d_once(self) -> None:
        """free_basics_3d_once on a running install (ws_settings_get, every settings read): an install running across
        the moment turns Live Aboard on with the panel's next read, no restart. Saved only when it changed; the 3D
        file is looked for only while the once is still due."""
        if free_basics_3d_due(self.data) and free_basics_3d_once(self.data, await self._house3d_written()):
            await self.store.async_save(self.data)

    async def async_room_walk_default_once(self, points: Any) -> None:
        """Run room_walk_default_stamp once the calibration store has loaded
        (it loads after this one), and save when it changed anything."""
        if room_walk_default_stamp(self.data, points):
            await self.store.async_save(self.data)

    async def async_auto_points_once(self, points: Any) -> None:
        """Run auto_points_stamp once the calibration store has loaded, or a restore is done, and save when it changed
        anything. "None of them here" is believed only where no calibration file was moved aside as unreadable: its
        points would be missing, and the house could be one that has them."""
        if self.data.get("beacon_auto_by"):
            return
        before = self.data.get("beacon_auto_calibrate")
        trial = {"beacon_auto_by": "", "beacon_auto_calibrate": before}
        auto_points_stamp(trial, points)
        if trial["beacon_auto_by"] == "start" and await self._calibration_set_aside():
            return
        self.data.update(trial)
        await self.store.async_save(self.data)

    async def _calibration_set_aside(self) -> bool:
        """Whether a calibration file that could not be read was moved aside here (Home Assistant's ".corrupt.",
        safe_store's ".unreadable."). A check that fails counts as yes."""
        hass = getattr(self, "hass", None)
        if hass is None:
            return False
        from .const import CALIBRATION_STORE_KEY  # noqa: PLC0415

        def _scan() -> bool:
            d = Path(hass.config.path(".storage"))
            return d.exists() and any(p.name.startswith((f"{CALIBRATION_STORE_KEY}.corrupt", f"{CALIBRATION_STORE_KEY}.unreadable"))
                                      for p in d.iterdir())
        try:
            return (await hass.async_add_executor_job(_scan)) is not False
        except Exception:  # noqa: BLE001 - unsure: the house stays as it was
            _quiet_error("settings_store:calibration_set_aside")
            return True

    async def async_set(self, **kwargs: Any) -> dict[str, Any]:
        self.data = {**self.data, **kwargs}
        await self.store.async_save(self.data)
        return self.data

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


# Settings → Low-power refresh's choices, in seconds (0: off), as its card offers them (views/settings.js).
LOW_POWER_REFRESH_CHOICES = (0, 10, 15, 30, 60)


def low_power_refresh_s(data: Any) -> int:
    """Settings → Low-power refresh (#118): 0 when off, else how many seconds
    (one of LOW_POWER_REFRESH_CHOICES) the live snapshot is shared for and the
    presence poll waits at least. Any other stored number (the command keeps
    10 to 60; an older build, or a hand edit) reads as the nearest choice, one
    above 0 as the nearest that is on (a tie: the longer), so the card shows
    what is in use. `data`: the settings dict, or None."""
    try:
        v = int((data or {}).get("low_power_refresh_s") or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    if v <= 0:
        return 0
    return min(LOW_POWER_REFRESH_CHOICES[1:], key=lambda c: (abs(c - v), -c))




def licence_key_hash(key: str) -> str:
    import hashlib  # noqa: PLC0415
    return hashlib.sha256(str(key or "").strip().upper().encode()).hexdigest() if str(key or "").strip() else ""


def trial_had(data: dict | None) -> bool:
    """Whether a PadSpan Pro trial ran on this install: noted when one starts or a trial key is seen
    (license_trial_had, True once, backend-only and with no default, as license_plan), or a trial key is here now, or
    the trial's end card was shown or answered No thanks (views/trial_end.js shows it only to a trial key: the record
    of a trial that ended before license_trial_had was noted). The trial is one per home, so none is offered or started
    again (ws_forensics.ws_trial_start; the settings payload's trial_had, views/trial_offer.js trialOfferable). Kept
    through a reset and a restore (trial_state_kept)."""
    d = data or {}
    return (d.get("license_trial_had") is True or d.get("license_is_trial") is True
            or str(d.get("license_plan") or "") == "trial"
            or any(d.get(k) is True for k in ("trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks")))


_REFUSED_KEYS_MAX = 8


def refused_keys_merged(*lists: Any) -> list[str]:
    """license_refused_keys from each side, in order, each hash once, the newest _REFUSED_KEYS_MAX. The list (backend-only,
    no default, as license_plan) holds the licence_key_hash of each key the licence server refused as a key
    (licence.KEY_REFUSALS: ended or unknown), so a restore never brings one back (ws_backup)."""
    out: list[str] = []
    for lst in lists:
        for h in lst if isinstance(lst, list) else []:
            if isinstance(h, str) and len(h) == 64 and h not in out:
                out.append(h)
    return out[-_REFUSED_KEYS_MAX:]


def report_locked_until(data: dict) -> str:
    """The free licence's end ("" when nothing holds the usage report on).
    Every new free licence (the 90-day trial, a tester's two years, a free
    year of Pro) needs the report on, and it stays on until that licence ends
    (2026-10-27). The lock is the key it was given with
    (report_locked_key, a hash): a bought key in its place, or the licence's
    end, lets it go; a free licence from before the rule never had one. The
    same key bought in place (a trial or a free year turned into a paid one)
    lets it go only when the licence server says the key's term is paid for
    (validate's report_free: true; update_check._keep_answer)."""
    from datetime import datetime, timezone  # noqa: PLC0415
    locked = str(data.get("report_locked_key") or "")
    if not locked or locked != licence_key_hash(data.get("forensics_license_key") or ""):
        return ""
    end = str(data.get("forensics_license_expires") or "").strip()
    try:
        exp = datetime.fromisoformat(end.replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
    except ValueError:
        return end or "the end of the free licence"
    return end if exp > datetime.now(timezone.utc) else ""
