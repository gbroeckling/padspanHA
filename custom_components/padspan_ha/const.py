# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""
PadSpan HA — Constants & Configuration Keys
=============================================
Central registry for domain name, config keys, default tuning parameters,
persistent-store keys, and hass.data slot names.

Organisation:
  1. Identity (DOMAIN, NAME, VERSION)
  2. Config-flow options (CONF_*)
  3. BLE signal-processing defaults (ref power, path-loss, Kalman)
  4. hass.data slot names (DATA_*)
  5. HA Storage file keys (*_STORE_KEY) — each maps to a file under .storage/
  6. Filesystem paths (MAPS_DIR)
"""

DOMAIN = "padspan_ha"
NAME = "PadSpan HA"
VERSION = "0.38.393"

# ── Config-flow option keys ───────────────────────────────────────────────────
CONF_ENABLE_CLOUD = "enable_cloud"
CONF_HUB_URL = "hub_url"
CONF_API_KEY = "api_key"
CONF_SCAN_INTERVAL = "scan_interval"

# ── BLE signal-processing defaults ────────────────────────────────────────────
DEFAULT_SCAN_INTERVAL = 30
DEFAULT_REF_POWER = -59.0        # dBm RSSI at 1 m (typical BLE beacon)
DEFAULT_PATH_LOSS_EXP = 2.5      # path-loss exponent n (free-space = 2.0, indoor = 2.5–4.0)

# Kalman filter parameters for per-scanner RSSI smoothing (replaces EMA).
# Q = process noise: how fast the true RSSI is expected to change between polls.
# R = measurement noise: how noisy each raw RSSI reading is.
DEFAULT_KALMAN_Q = 3.0
DEFAULT_KALMAN_R = 8.0

# Gaussian room-scoring σ in metres.  score = exp(−(d/σ)²)
# At d=σ the scanner's influence drops to ~37%; at d=2σ to ~2%.

# ── hass.data slot names (keys into hass.data[DOMAIN]) ───────────────────────
DATA_COORDINATOR = "coordinator"
DATA_PANEL_REGISTERED = "_panel_registered"    # flag to avoid re-registering the panel
DATA_SETTINGS = "settings"
DATA_MAPS = "maps"
DATA_MODEL = "model"
DATA_OBJECTS = "objects"
DATA_OBJECTS_CACHE = "objects_cache"            # in-memory enrichment cache (not persisted)
# Which MAC addresses each beacon identity showed on the PREVIOUS poll.
# Telling one rotating beacon from several identical ones needs one poll of
# memory — a pack keeps advertising the same addresses, a rotator abandons
# each address after using it. In-memory only: it is worth nothing after a
# restart, and the decision falls back to address heuristics until the second
# poll rebuilds it. See beacon_identity.decide_split().
DATA_BEACON_LAST_MACS = "beacon_last_macs"
DATA_SHARED_BEACONS = "shared_beacons"         # beacon_identity.SharedBeacons — the iBeacon ids several beacons send
DATA_CALIBRATION = "calibration"
DATA_ALERTS = "alerts"
DATA_MOVEMENT = "movement"
DATA_LOST_AND_FOUND = "lost_and_found"
DATA_ADAPTIVE = "adaptive"
DATA_OBJECT_HISTORY = "object_history"
DATA_TRACEBACK = "traceback"
DATA_TAG_INTEGRATION = "tag_integration"
DATA_FABRIC = "fabric"                       # FabricStore — room-geometry ground truth
DATA_DEVICE_REGISTRY = "device_registry"     # stable device identity registry
DATA_ESPRESENSE_MQTT = "espresense_mqtt"     # ESPresense MQTT ingestion module
DATA_FORENSICS = "forensics"                 # presence-session recorder (opt-in)
DATA_CAPTURE = "capture"                     # RSSI vector session recorder (opt-in)
DATA_WLED_LOOKS = "wled_looks"               # wled_exact.WledLooksStore — each WLED device's remembered look
DATA_HOUSE3D = "house3d"                     # house3d_store.House3dStore — Live Aboard (3D house); loaded on first use
DATA_SUBZONES = "subzones"                   # subzones.SubzoneStore — named areas inside rooms; loaded on first use
DATA_PLAN_AI = "plan_ai"                     # plan_ai.PlanAiStore — the plan AI's suggestions and verdicts (experimental); loaded on first use
DATA_LOCATION_TRUTH = "location_truth"       # location_truth_store.LocationTruthStore — how often PadSpan was right, day by day; loaded on first use
DATA_SCAN_HISTORY = "scan_history"           # scan_history.ScanHistoryStore — one record per room scan added, and each place's answers; loaded on first use
DATA_LABEL_LINKS = "label_links"             # label_follow.LabelLinks — the name links; loaded by the first snapshot build

# What a refusal says when one of the stores above isn't there (2026-11-21):
# the integration is still loading it, or it failed to load at start (the log
# says why). It said "ModelStore not loaded", "FabricStore not loaded" and so
# on, in the panel's toasts. Each refusal keeps its own code (no_model,
# no_fabric, ...); that is what code reads.
NOT_LOADED_MESSAGE = (
    "PadSpan hasn't finished loading. Try again in a minute; if this keeps "
    "happening, restart Home Assistant and look for PadSpan in its log."
)
# And once the start has ended without that store (ws_common.store_state "failed": its load raised; the log says
# why): trying again will not bring it this start, so these words say what will.
LOAD_FAILED_MESSAGE = (
    "PadSpan could not load this when Home Assistant started. Restart Home "
    "Assistant; if it happens again, look for PadSpan in its log."
)


def refusal(template: str, /, **values) -> dict:
    """A refusal with a value in it, as connection.send_error(msg_id, code, **refusal("{room} is not a room on the
    map.", room=...)) (2026-11-21): its English `message` is the template filled in, and beside it go Home
    Assistant's own fields for a translated error, `translation_key` the template and `translation_placeholders`
    the values, so the panel says it in its own language (views/ui_error.js errorText; scripts/i18n_coverage.py
    collects the templates into i18n/<lang>/server.json). The values are names and numbers, never translated."""
    return {"message": template.format(**values), "translation_key": template, "translation_domain": DOMAIN,
            "translation_placeholders": values}

# ── HA Storage file keys (.storage/<key>) ─────────────────────────────────────
SETTINGS_STORE_KEY = "padspan_ha.settings"
MAPS_STORE_KEY = "padspan_ha.maps"
MODEL_STORE_KEY = "padspan_ha.model"
FABRIC_STORE_KEY = "padspan_ha.fabric"
OBJECT_STORE_KEY = "padspan_ha.objects"
FINDMY_STORE_KEY = "padspan_ha.findmy_bridge"   # findmy.py — which address each known Find My tag uses now
SHARED_BEACONS_STORE_KEY = "padspan_ha.shared_beacons"   # shared_beacons.py — the iBeacon ids several beacons send, and which; no file until one is told apart
LABEL_LINKS_STORE_KEY = "padspan_ha.label_links"   # label_follow.py — which address a named device uses on screen; what it may be, never who it is
CALIBRATION_STORE_KEY = "padspan_ha.calibration"
ALERTS_STORE_KEY = "padspan_ha.follow_alerts"
MOVEMENT_STORE_KEY = "padspan_ha.movement_history"
LOST_AND_FOUND_STORE_KEY = "padspan_ha.lost_and_found"
ADAPTIVE_STORE_KEY = "padspan_ha.adaptive"
BACKUPS_STORE_KEY = "padspan_ha.backups"
OBJECT_HISTORY_STORE_KEY = "padspan_ha.object_history"
VENDOR_CACHE_STORE_KEY = "padspan_ha.vendor_cache"          # the retired online maker lookup's answers: removed at start and by a Factory Reset
PUBLIC_ADDRESSES_STORE_KEY = "padspan_ha.public_addresses"   # bluetooth_live.py — addresses a radio confirmed as public (the built-in maker list counts as fact for these only)
TRACEBACK_STORE_KEY = "padspan_ha.traceback"
FORENSICS_STORE_KEY = "padspan_ha.forensics"
# Manifest only — session frames live in .storage/padspan_ha.capture_sessions/
CAPTURE_STORE_KEY = "padspan_ha.capture"
WLED_LOOKS_STORE_KEY = "padspan_ha.wled_looks"   # wled_exact.py — keyed by the MAC HA verified
HOUSE3D_STORE_KEY = "padspan_ha.house3d"         # house3d_store.py — Live Aboard's own file; never written while atlas_3d_enabled is off
EMERGENCY_TEST_STORE_KEY = "padspan_ha.emergency_test"   # emergency_test.py — a running test and its kept-on tags
SUBZONES_STORE_KEY = "padspan_ha.subzones"       # subzones.py — sub-zones (bed, couch, desk); no file until one is added
PLAN_AI_STORE_KEY = "padspan_ha.plan_ai"         # plan_ai.py — what the plan AI suggested and what was said of it; no file until a session runs
LOCATION_TRUTH_STORE_KEY = "padspan_ha.location_truth"   # location_truth_store.py — the daily location checks; no file until there is a check to keep
SCAN_HISTORY_STORE_KEY = "padspan_ha.scan_history"   # scan_history.py — the room scans' records and their places' answers; no file until a scan is added
KEY_READER_PENDING_STORE_KEY = "padspan_ha.key_reader_pending"   # ws_key_reader.py — a key reader Save's person, waiting for the phone's tracker; no file until one waits
VISITOR_LOG_STORE_KEY = "padspan_ha.visitor_log"   # visitor_log.py — the last 24 hours' known people and rotating phone addresses, for People in building's day count; only while visitors_24h_enabled is on
DATA_KEY_READER_PENDING = "key_reader_pending"   # hass.data[DOMAIN]: ws_key_reader._Pending

# ── Filesystem / map defaults ─────────────────────────────────────────────────
DEFAULT_FLOOR_ID = "main"
OUTSIDE_FLOOR_ID = "__outside__"               # synthetic floor for outdoor / unassigned scanners
DEFAULT_ROOM_RADIUS = 0.12                     # normalised (0–1) fallback radius around a receiver
MAPS_DIR = "padspan_ha/maps"                   # relative to the HA config dir — NOT www/, which /local/ serves to anyone
MAP_IMAGE_URL = "/api/padspan_ha/maps/image"   # + /{map_id}: map_image_view.py, signed per user

# Upper bound for any single vertical measurement: scanner mounting height,
# floor-to-floor, ceiling height.  It exists to catch a typo (a metre value
# entered as centimetres), NOT to describe a building — high-bay warehouse and
# atrium levels genuinely exceed 20 m, and clamping one silently corrupts every
# derived base elevation stacked above it.  One place, so raising it later is a
# single edit rather than a hunt through both stores and the frontend.
MAX_HEIGHT_M = 100.0

# ── Phase 2: real-world coordinate defaults ──────────────────────────────
DEFAULT_VG_ADJACENT_M = 8.0                    # metres — velocity gate adjacency threshold
DEFAULT_ADJACENCY_SIGMOID_M = 8.0              # metres — adjacency prior sigmoid midpoint

# ── Calibration grading thresholds (metres of LOO mean error) ────────────────
# These were fractions of a floor plan image, which only meant a distance if
# you assumed the plan was 15 m wide. They are that same assumption resolved
# once: a 15 m house grades exactly as it did, every other building now grades
# on its actual error instead of on its image proportions.
GRADE_A_ERROR_M = 0.75
GRADE_B_ERROR_M = 1.2
GRADE_C_ERROR_M = 1.8
GRADE_NO_DATA_ERROR_M = 15.0                   # "no accuracy data" sentinel — fails every grade
CRITIC_CRITICAL_ERROR_M = 2.25
CRITIC_WARNING_ERROR_M = 1.2

# ── Light marker shapes ─────────────────────────────────────────────────────
# The one backend copy of LIGHT_SHAPES in www/padspan-ha/views/light_codes.js —
# the reflected-ceiling-plan symbols the renderer draws. Placement (fabric,
# model_store) and the per-entity override (settings.light_shapes) both
# validate against this; tests/test_lights_renderer.py holds it equal to the
# chooser. "auto" means "derive from the entity" and is a valid placement
# shape but not an override (an override that says auto is simply absent).
LIGHT_SHAPE_KINDS = frozenset({
    "hex", "circle", "bar", "line", "square", "triangle", "diamond",
    "fan", "sconce", "pendant", "chandelier", "perimeter", "motion",
    "tempreadout", "humidityreadout", "airquality", "lock", "door", "flood", "smokealarm", "wifiap",
})

# ── Light type overrides (Pro) ──────────────────────────────────────────────
# Forces how a light is CLASSED — WLED-class, ESPHome-partition-class, or
# plain — when detection gets it wrong (an addressable strip whose
# integration exposes no effect_list, say, or a light that reports effects
# it doesn't meaningfully have). The frontend copy is LIGHT_TYPE_OVERRIDES
# in www/padspan-ha/views/light_codes.js — a test holds the two equal, the
# same discipline as LIGHT_SHAPE_KINDS above ("auto" is the UI's word for
# "no override" and is expressed by omitting the entity, never stored).
LIGHT_TYPE_OVERRIDE_KINDS = frozenset({"wled", "partition", "plain", "fan"})

# ── Outdoors ────────────────────────────────────────────────────────────────
# What "the outdoor floor" is called: the fabric's sentinel and the names a
# registry floor is usually given. One list — the model store ranks these at
# ground level and the outside-attribution rule reads the same list.
OUTDOOR_FLOOR_NAMES = frozenset({
    OUTSIDE_FLOOR_ID, "outside", "outdoor", "outdoors", "exterior", "garden", "yard",
})


# The end of December 15, 2026 (BC): Pro for life and PadSpan Bright Pro are no
# longer sold, a year of Pro is $49, and a new tester gets one year instead of
# two (the owner, 2026-11-24). The panel's editions.js PRO_PASS_FROM and the
# licence server's PSPAN_LIFETIME_ENDS are the same moment
# (tests/test_pricing_dec16.py holds them equal). Pro for life is sold again,
# for good, from the panel's editions.js PRO_LIFETIME_FROM (the owner,
# 2026-12-31); nothing in the backend says its price.
PRO_PASS_FROM_TS = 1797408000  # 2026-12-16T08:00:00Z
# The start of December 1, 2026 (BC): the free basics (exact placement, the
# plain wall screen, the 3D house's basics) and the Advanced map creation and
# Robot vacuum add-ons go on sale (the owner, 2026-11-25). licence.free_basics
# and licence.addon_on_sale read it on every call, so an install running across
# the moment switches by itself; the panel's editions.js FREE_BASICS_FROM is the
# same moment (tests/test_free_basics_dec1.py holds them equal).
FREE_BASICS_FROM_TS = 1796112000  # 2026-12-01T08:00:00Z
