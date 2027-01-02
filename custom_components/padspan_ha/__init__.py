# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
PadSpan HA — Integration Entry Point
======================================
Initialises persistent stores, registers the websocket API, and registers a
single HA sidebar panel (internal view navigation happens inside the panel JS).

Startup order:
  1. ``async_setup`` — called once per HA boot (before any config entry).
     Creates stores, registers WS commands, registers the sidebar panel,
     and starts the Bluetooth live feed.
  2. ``async_setup_entry`` — called per config entry (one per install).
     Creates the PadSpanCoordinator, starts PresenceCoordinator (BLE polling),
     and forwards sensor/binary_sensor/device_tracker platforms.
  3. ``async_unload_entry`` — teardown: stops coordinator, flushes stores.
"""

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .build_info import BUILD_ID, BUILD_VERSION
from .licence import edition
from .const import (
    DOMAIN,
    CONF_ENABLE_CLOUD,
    CONF_HUB_URL,
    CONF_API_KEY,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DATA_SETTINGS,
    DATA_MAPS,
    DATA_MODEL,
    DATA_FABRIC,
    DATA_OBJECTS,
    DATA_ALERTS,
    DATA_SUBZONES,
    DATA_MOVEMENT,
    DATA_LOST_AND_FOUND,
    DATA_ADAPTIVE,
    DATA_CALIBRATION,
    DATA_TRACEBACK,
    DATA_TAG_INTEGRATION,
    DATA_PANEL_REGISTERED,
    DATA_DEVICE_REGISTRY,
    DATA_FORENSICS,
    DATA_CAPTURE,
    DATA_WLED_LOOKS,
)
from .adaptive_store import AdaptiveStore
from .device_registry import DeviceRegistry
from .coordinator import PadSpanCoordinator
from .fabric_store import FabricStore
from .maps_store import MapsStore
from .model_store import ModelStore
from .alert_store import AlertStore
from .movement_store import MovementStore
from .lost_and_found_store import LostAndFoundStore
from .object_store import ObjectStore
from .panel import async_setup_panel
from .presence_coordinator import PresenceCoordinator
from .settings_store import SettingsStore
from .websocket import async_register_websockets
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

# The entity platforms — every one of them publishes where something IS. A
# Bright build (licence.edition() == "bright") is a lighting panel and
# exposes no entities: the list is empty there and the forward/unload calls
# below are skipped. One switch, read once, at import.
PLATFORMS: list[str] = (
    ["sensor", "binary_sensor", "device_tracker", "light"] if edition() == "full" else []
)

SERVICE_SET_MAP = "set_room_tag_map"
SERVICE_SCHEMA = vol.Schema({vol.Required("room_tag_map"): dict})


async def _ensure_stores(hass: HomeAssistant, *, critical_only: bool = False) -> None:
    """Create/load persistent stores exactly once per HA runtime.

    Two tiers:
      critical (settings, maps, model) — needed for entity setup; always blocking.
      deferred (objects, alerts, movement, adaptive, calibration, traceback, tag)
        — used by the panel/websocket API but not needed for entities to register.
        When critical_only=True these are skipped and should be loaded via
        _ensure_deferred_stores() in the background.
    """
    import asyncio

    hass.data.setdefault(DOMAIN, {})

    # ── Store factory helpers ────────────────────────────────────────────────
    # Each factory returns (DATA_KEY, store_instance, debug_msg).

    async def _init_settings():
        st = SettingsStore(hass)
        await st.async_load()
        return (DATA_SETTINGS, st, "SettingsStore ready")

    async def _init_maps():
        ms = MapsStore(hass)
        await ms.async_setup()
        return (DATA_MAPS, ms, f"MapsStore ready ({ms.maps_dir})")

    async def _init_model():
        mdl = ModelStore(hass)
        await mdl.async_setup()
        # FabricStore: room-geometry + spatial ground truth. On its very
        # first load it imports the legacy room_geometry_m verbatim; each
        # spatial key (scanners/beacons/barriers) likewise imports exactly
        # once.  ModelStore then reads all of it through the fabric (never
        # from its own legacy copies again).
        fab = FabricStore(hass)
        await fab.async_setup(
            legacy_geometry=mdl.data.get("room_geometry_m"),
            legacy_spatial={
                "scanner_positions_m": mdl.data.get("scanner_positions_m"),
                "beacon_positions_m": mdl.data.get("beacon_positions_m"),
                "rf_barriers_m": mdl.data.get("rf_barriers_m"),
            },
        )
        mdl.attach_fabric(fab)
        hass.data[DOMAIN][DATA_FABRIC] = fab
        # Phase 1: auto-sync fabric from HA registries on startup
        if mdl.sync_mode() == "auto":
            try:
                await mdl.async_sync_from_ha()
            except Exception as err:
                _quiet_error("setup:init_model")
                _LOGGER.debug("Fabric HA sync on startup skipped: %s", err)
        _sc = len(mdl.data.get("scanners", {}))
        _sp = len(mdl.scanner_positions_m())
        return (DATA_MODEL, mdl, f"ModelStore ready ({len(mdl.floors())} floors, {len(mdl.room_meta())} rooms, {_sc} scanners, {_sp} positions_m, {len(fab.rooms_flat())} fabric rooms)")

    async def _init_objects():
        obj_store = ObjectStore(hass)
        await obj_store.async_load()
        return (DATA_OBJECTS, obj_store, f"ObjectStore ready ({len(obj_store.all())} labels)")

    async def _init_alerts():
        alert_store = AlertStore(hass)
        await alert_store.async_load()
        return (DATA_ALERTS, alert_store, f"AlertStore ready ({len(alert_store.all())} configs)")

    async def _init_movement():
        mv_store = MovementStore(hass)
        await mv_store.async_load()
        return (DATA_MOVEMENT, mv_store, f"MovementStore ready ({len(mv_store.entries)} entries)")

    async def _init_lost_and_found():
        lf_store = LostAndFoundStore(hass)
        await lf_store.async_load()
        return (DATA_LOST_AND_FOUND, lf_store, f"LostAndFoundStore ready ({len(lf_store.records)} records)")

    async def _init_vacuum():
        # Robot-vacuum import (vacuum_import.py): reads a robot only while
        # the user has turned its link on — start() is a no-op otherwise.
        from .vacuum_import import DATA_VACUUM
        # Loaded once, whoever asks first (robot_fleet.first): a robovac call in these seconds gets this same store.
        # It is in hass.data from then on, which the robots added after it need (it keeps their list).
        from .robot_fleet import async_start_all, first
        vs = await first(hass)
        vs.start()
        # The robots added after it (robot_fleet.py), each its own store, loaded and reading too.
        await async_start_all(hass)
        return (DATA_VACUUM, vs, "VacuumStore ready")

    async def _init_forensics():
        from .forensics_store import ForensicsStore
        fs_store = ForensicsStore(hass)
        await fs_store.async_load()
        return (DATA_FORENSICS, fs_store, f"ForensicsStore ready ({len(fs_store.addrs)} addresses)")

    async def _init_capture():
        from .capture_store import CaptureStore
        cap_store = CaptureStore(hass)
        await cap_store.async_load()
        return (DATA_CAPTURE, cap_store,
                f"CaptureStore ready ({len(cap_store.data.get('sessions') or [])} sessions)")

    async def _init_adaptive():
        ad_store = AdaptiveStore(hass)
        await ad_store.async_load()
        obs = ad_store.data.get("stats", {}).get("total_observations", 0)
        return (DATA_ADAPTIVE, ad_store, f"AdaptiveStore ready ({obs} observations)")

    async def _init_calibration():
        # The one loader, whoever asks first (calibration_store.async_get_store): a Calibration call in these seconds
        # waits for this load, or this one for its, and both have the same instance. Whichever makes it runs the
        # once-steps ("Walk a room" on by default, the automatic-points choice) before it is in hass.data.
        from .calibration_store import async_get_store as _cal_store
        cal_store = await _cal_store(hass)
        _pt_count = len(cal_store.data.get("points", []))
        return (DATA_CALIBRATION, cal_store, f"CalibrationStore ready ({_pt_count} points)")

    async def _init_traceback():
        from .traceback_store import TracebackStore
        tb_store = TracebackStore(hass)
        await tb_store.async_load()
        return (DATA_TRACEBACK, tb_store, f"TracebackStore ready ({len(tb_store.frames)} frames)")

    async def _init_wled_looks():
        from .wled_exact import async_get_store
        looks = await async_get_store(hass)
        return (DATA_WLED_LOOKS, looks, f"WLED looks ready ({len(looks.records())} devices)")

    async def _init_device_registry():
        dev_reg = DeviceRegistry(hass)
        await dev_reg.async_load()
        # One-time migration from ObjectStore if device registry is empty
        # Backfill migration: import any ObjectStore labels not yet in DeviceRegistry
        # Runs every startup (idempotent — skips already-known keys)
        obj_store = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
        if obj_store and obj_store.all():
            stats = await dev_reg.async_migrate_from_object_store(obj_store)
            if stats["migrated"] or stats["merged"]:
                _LOGGER.info(
                    "DeviceRegistry migration: %d devices, %d merged, %d skipped",
                    stats["migrated"], stats["merged"], stats["skipped"],
                )
        # Entities an older version named after a key (a phone's IRK) go by the PadSpan ID, before the platforms can
        # see the list and make any: nothing is awaited from here until it is in hass.data (entity_identity).
        try:
            from .entity_identity import move_to_padspan_ids  # noqa: PLC0415
            moved = move_to_padspan_ids(hass, dev_reg)
            # Its numbers in the opt-in report, only while it is on (telemetry.ID_RENAME_EVENTS): once, as later
            # starts find nothing to move.
            from .telemetry import bump  # noqa: PLC0415
            for _word in ("renamed", "aside", "devices"):
                if isinstance(moved, dict) and isinstance(moved.get(_word), int) and moved[_word] > 0:
                    bump(hass, f"id_rename:{_word}", moved[_word])
        except Exception as err:  # noqa: BLE001 - the next start tries again; the entities keep their old ids
            _quiet_error("setup:padspan_ids")
            _LOGGER.warning("PadSpan's entities could not be moved to their PadSpan IDs: %s", err)
        return (DATA_DEVICE_REGISTRY, dev_reg, f"DeviceRegistry ready ({dev_reg.device_count()} devices)")

    async def _init_tag():
        from .tag_integration import TagIntegration
        tag_int = TagIntegration(hass)
        await tag_int.async_setup()
        return (DATA_TAG_INTEGRATION, tag_int, "TagIntegration ready")

    # Every store's load ends here, loaded or not: the store put in hass.data as soon as its load returns (nothing
    # awaited between), or its failure marked as it happens (ws_common.store_state, which a read of it goes by:
    # ws_common.loaded_or_refuse).
    from .ws_common import STORES_NOT_LOADED  # noqa: PLC0415
    not_loaded = hass.data[DOMAIN].setdefault(STORES_NOT_LOADED, set())

    async def _load(key, _init) -> None:
        try:
            data_key, store, msg = await _init()
        except Exception as err:  # noqa: BLE001 - one store that cannot be read must not cost the others theirs
            _LOGGER.error("PadSpan store failed to load: %s", err)
            not_loaded.add(key)
            return
        hass.data[DOMAIN][data_key] = store
        not_loaded.discard(key)
        _LOGGER.debug(msg)

    async def _load_all(loads) -> None:
        # Together; one failing stops none of the others (a plain gather raised the first failure and dropped every
        # result: each load catches its own).
        await asyncio.gather(*(_load(key, init) for key, init in loads))

    # ── Critical stores (block startup) ──────────────────────────────────────
    critical = []
    if DATA_SETTINGS not in hass.data[DOMAIN]:
        critical.append((DATA_SETTINGS, _init_settings))
    if DATA_MAPS not in hass.data[DOMAIN]:
        critical.append((DATA_MAPS, _init_maps))
    if DATA_MODEL not in hass.data[DOMAIN]:
        critical.append((DATA_MODEL, _init_model))

    if critical:
        await _load_all(critical)

    if critical_only:
        return

    # The objects store, then PadSpan's device list: the label entities wait for the list (entity_identity
    # .registry_ready), and its migration from the objects store reads that store. Neither waits for the stores below,
    # and one failing stops none of them (the start says so, _ensure_deferred_stores).
    # A failure is marked as it happens, not once the slower stores below are in: the label entities stop waiting for
    # the list then (entity_identity.registry_ready).
    for _key, _init in ((DATA_OBJECTS, _init_objects), (DATA_DEVICE_REGISTRY, _init_device_registry)):
        if _key not in hass.data[DOMAIN]:
            await _load(_key, _init)

    # ── Deferred stores (panel/API features) ─────────────────────────────────
    deferred = []
    if DATA_ALERTS not in hass.data[DOMAIN]:
        deferred.append((DATA_ALERTS, _init_alerts))
    if DATA_MOVEMENT not in hass.data[DOMAIN]:
        deferred.append((DATA_MOVEMENT, _init_movement))
    if DATA_LOST_AND_FOUND not in hass.data[DOMAIN]:
        deferred.append((DATA_LOST_AND_FOUND, _init_lost_and_found))
    if DATA_FORENSICS not in hass.data[DOMAIN]:
        deferred.append((DATA_FORENSICS, _init_forensics))
    if DATA_CAPTURE not in hass.data[DOMAIN]:
        deferred.append((DATA_CAPTURE, _init_capture))
    if DATA_ADAPTIVE not in hass.data[DOMAIN]:
        deferred.append((DATA_ADAPTIVE, _init_adaptive))
    if DATA_CALIBRATION not in hass.data[DOMAIN]:
        deferred.append((DATA_CALIBRATION, _init_calibration))
    if DATA_TRACEBACK not in hass.data[DOMAIN]:
        deferred.append((DATA_TRACEBACK, _init_traceback))
    if DATA_TAG_INTEGRATION not in hass.data[DOMAIN]:
        deferred.append((DATA_TAG_INTEGRATION, _init_tag))
    if DATA_WLED_LOOKS not in hass.data[DOMAIN]:
        deferred.append((DATA_WLED_LOOKS, _init_wled_looks))
    if "vacuum_import" not in hass.data[DOMAIN]:   # vacuum_import.DATA_VACUUM
        deferred.append(("vacuum_import", _init_vacuum))

    if deferred:
        await _load_all(deferred)


# Every store the start loads (_ensure_stores), by its key: tests/test_stores_not_loaded.py holds that each one it
# loads is here.
_START_STORES = (DATA_SETTINGS, DATA_MAPS, DATA_MODEL, DATA_OBJECTS, DATA_DEVICE_REGISTRY, DATA_ALERTS, DATA_MOVEMENT,
                 DATA_LOST_AND_FOUND, DATA_FORENSICS, DATA_CAPTURE, DATA_ADAPTIVE, DATA_CALIBRATION, DATA_TRACEBACK,
                 DATA_TAG_INTEGRATION, DATA_WLED_LOOKS, "vacuum_import")


def _start_loading_over(hass: HomeAssistant) -> None:
    """The start's loading is over: every store's load has ended. Each was marked failed as its load raised
    (_ensure_stores); one still missing now is marked failed too, as the start's loading ended without it (the start
    itself raised before its load ended). That is what ws_common.store_state reads: a store taken out of hass.data
    after this is never marked, so it reads as not known yet. And the calibration loaded by then is asked to train, in
    the background, only when the positioning setting uses the forest (calibration_store.rf_train_if_used).

    One plain function on purpose: nothing can be awaited between the mark and the ask. The calibration loader asks
    for its own training when it finds the mark set (calibration_store.async_get_store), so a load that ends before
    this is trained here and one that ends after is trained by the loader: exactly one of the two, never none."""
    from .ws_common import STORES_NOT_LOADED, mark_store_loading_over  # noqa: PLC0415
    dom = hass.data[DOMAIN]
    dom.setdefault(STORES_NOT_LOADED, set()).update(k for k in _START_STORES if dom.get(k) is None)
    mark_store_loading_over(hass)
    cal = hass.data[DOMAIN].get(DATA_CALIBRATION)
    if cal:
        cal.rf_train_if_used()


async def _ensure_deferred_stores(hass: HomeAssistant) -> None:
    """Load non-critical stores in background. Safe to call multiple times."""
    try:
        await _ensure_stores(hass, critical_only=False)
    except Exception as err:
        _LOGGER.warning("Deferred store init error: %s", err)
    # The label entities wait for PadSpan's device list, however late (entity_identity.registry_ready). It did not
    # load: they are made without it this start, rather than not at all.
    _start_loading_over(hass)
    dom = hass.data[DOMAIN]
    if DATA_DEVICE_REGISTRY not in dom:
        _LOGGER.warning("PadSpan's device list could not be loaded. Its entities are made without it until the next "
                        "start: a device already named after its PadSpan ID gets a second set of entities, which "
                        "the next start sets aside")


async def _async_start_live_feeds(hass: HomeAssistant) -> None:
    """Start the live BLE feeds (bluetooth_live, TagIntegration, ESPresense MQTT).

    Idempotent. Called from async_setup's _background_init on first boot and
    from async_setup_entry after a config-entry reload (async_unload_entry
    tears the feeds down; without this they would stay dead until HA restart).
    The lock guards against double-creation if both paths run concurrently.
    """
    import asyncio

    dom = hass.data.setdefault(DOMAIN, {})
    lock = dom.setdefault("_live_feeds_lock", asyncio.Lock())
    async with lock:
        try:
            from .bluetooth_live import async_setup_bluetooth_live, get_bluetooth_live
            if get_bluetooth_live(hass) is None:
                await async_setup_bluetooth_live(hass)
        except Exception as err:
            _quiet_error("setup:feeds_bluetooth")
            _LOGGER.debug("Bluetooth live setup skipped: %s", err)

        try:
            if DATA_TAG_INTEGRATION not in dom:
                from .tag_integration import TagIntegration
                tag_int = TagIntegration(hass)
                await tag_int.async_setup()
                dom[DATA_TAG_INTEGRATION] = tag_int
                _LOGGER.debug("TagIntegration ready")
        except Exception as err:
            _quiet_error("setup:feeds_tags")
            _LOGGER.debug("Tag integration setup skipped: %s", err)

        # ESPresense MQTT ingestion (off by default)
        try:
            from .const import DATA_ESPRESENSE_MQTT
            _st = dom.get(DATA_SETTINGS)
            if (
                _st
                and _st.data.get("espresense_mqtt_enabled")
                and DATA_ESPRESENSE_MQTT not in dom
            ):
                from .espresense_mqtt import async_setup_espresense_mqtt
                _prefix = _st.data.get("espresense_topic_prefix", "espresense")
                await async_setup_espresense_mqtt(hass, _prefix)
                _LOGGER.info("ESPresense MQTT ingestion started (prefix: %s)", _prefix)
        except Exception as err:
            _quiet_error("setup:feeds_espresense")
            _LOGGER.debug("ESPresense MQTT setup skipped: %s", err)

        # Tasmota BLE over MQTT (off by default)
        try:
            from .tasmota_ble import DATA_TASMOTA_BLE, async_setup_tasmota_ble
            _st = dom.get(DATA_SETTINGS)
            if _st and _st.data.get("tasmota_ble_enabled") and DATA_TASMOTA_BLE not in dom:
                await async_setup_tasmota_ble(hass)
                _LOGGER.info("Tasmota BLE ingestion started")
        except Exception as err:
            _quiet_error("setup:feeds_tasmota")
            _LOGGER.debug("Tasmota BLE setup skipped: %s", err)


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """One-time HA boot setup: stores → websockets → panel → BLE feed → services."""
    hass.data.setdefault(DOMAIN, {})
    # When THIS HA process came up. After a restart every restored motion
    # entity's last_changed is the boot moment, and the Lights map read that
    # as "just triggered" — every sensor flashing for 5 minutes, then walking
    # the 6-hour colour ring (2026-09-14: "after a restart of HA, all
    # motion sensors on the light map show active, better to have all show
    # inactive til motion is sensed"). model_get ships this as ha_started_at
    # and the renderer treats a last_changed at or before it as no event.
    # Stamped once per process (async_setup), not per entry reload.
    from homeassistant.util import dt as dt_util  # noqa: PLC0415
    hass.data[DOMAIN].setdefault("started_at", dt_util.utcnow().isoformat())
    # The same gate for a mid-run offline blip: a sensor back in the state it
    # had before keeps its last real change (motion_reconnects.py).
    from .motion_reconnects import async_setup_motion_reconnects  # noqa: PLC0415
    async_setup_motion_reconnects(hass)
    # Assist's "which room is Alice in" — answers only once the user adds the
    # custom sentences (docs/GETTING_STARTED.md); nothing calls it otherwise.
    try:
        from .intents import async_setup_intents  # noqa: PLC0415
        async_setup_intents(hass)
    except Exception as err:  # defensive: do not break HA startup
        _LOGGER.exception("Assist intent registration failed: %s", err)

    _LOGGER.info("PadSpan HA starting v%s (build %s)", BUILD_VERSION, BUILD_ID)

    # Critical stores only (settings, maps, model) — enough for entities
    try:
        await _ensure_stores(hass, critical_only=True)
    except Exception as err:  # defensive: do not break HA startup
        _LOGGER.exception("Store init failed: %s", err)

    # This install's secret for the phone keys' stand-ins (ws_common's phone-key rule), read before any command or
    # entity can answer anyone.
    try:
        from .ws_common import _hidden_ready  # noqa: PLC0415
        await _hidden_ready(hass)
    except Exception as err:  # defensive: a command reads it itself when it is missing
        _LOGGER.exception("Reading PadSpan's own secret failed: %s", err)

    # Home Assistant's stop puts a key reader board back (ws_key_reader.async_setup_key_reader): one shutdown job, added
    # before the key reader's commands can arm a board, a no-op while none is armed or being put back.
    try:
        from .ws_key_reader import async_setup_key_reader  # noqa: PLC0415
        async_setup_key_reader(hass)
    except Exception as err:  # defensive: do not break HA startup
        _LOGGER.warning("Key reader stop job not added (non-fatal): %s", err)

    # Websockets for the panel (must be registered even if entry isn't created yet)
    try:
        async_register_websockets(hass)
    except Exception as err:
        _LOGGER.exception("Websocket registration failed: %s", err)

    # Panel (single sidebar entry)
    try:
        await async_setup_panel(hass)
    except Exception as err:
        _LOGGER.exception("Panel registration failed: %s", err)

    # Deferred stores + Bluetooth live — loaded in background so async_setup
    # returns fast and HA can proceed to config entry setup immediately.
    async def _background_init():
        try:
            await _ensure_deferred_stores(hass)
        except Exception as err:
            _quiet_error("setup:background_stores")
            _LOGGER.debug("Deferred store init error: %s", err)
        # The alerts are in: the house looked at, and an alarm only shown while
        # they loaded said to its places now (alert_recipients.async_alerts_loaded).
        try:
            from .alert_recipients import async_alerts_loaded
            await async_alerts_loaded(hass)
        except Exception as err:
            _quiet_error("setup:background_alert_recipients")
            _LOGGER.debug("Alert recipients not worked out: %s", err)

        # Upgrade repair: existing installs carry coordinates that were
        # derived through photo placements, some of them wrong. Nothing
        # re-derives any more, so this repairs them once and marks itself
        # done. See migrations.async_run_photo_divorce.
        try:
            from .migrations import async_run_photo_divorce

            mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
            ms = hass.data.get(DOMAIN, {}).get(DATA_MAPS)
            fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
            cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
            if cal and mdl and not cal._model:
                cal.set_model_store(mdl)
            if mdl and fab:
                # The auto-backup, injected the way bright_import takes it —
                # step 13 deletes what it reads, so it does not run without a
                # snapshot. `migrations` stays importable with no ws layer.
                from .ws_backup import _auto_backup

                await async_run_photo_divorce(hass, mdl, ms, fab, cal, _auto_backup)
        except Exception as err:
            _LOGGER.warning("Photo divorce migration failed (non-fatal): %s", err)

        # The key reader's asks waiting for a tracker, in their own file: moved out of settings once, where
        # 0.38.378 and before kept them (ws_key_reader._moved_from_settings).
        try:
            from .ws_key_reader import async_load_pending

            await async_load_pending(hass)
        except Exception as err:
            _LOGGER.warning("Key reader asks move failed (non-fatal): %s", err)

        # Live Aboard's heights join the placement records (house3d_heights.py):
        # a no-op once done, and nothing at all while Live Aboard is off.
        try:
            from .house3d_heights import async_move_heights

            await async_move_heights(hass)
        except Exception as err:
            _LOGGER.warning("Live Aboard heights move failed (non-fatal): %s", err)

        # Room scans placed by an older version on fewer rooms than they cover (scan_history.async_replace_after_update):
        # once a place, after a backup confirmed written, each with Undo; a no-op once every place has been looked at.
        try:
            from .scan_history import async_replace_after_update

            await async_replace_after_update(hass)
        except Exception as err:
            _LOGGER.warning("Room scans' re-place after the update failed (non-fatal): %s", err)


        # Phase 4: backfill padspan_id on existing alert configs
        try:
            _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
            _alerts = hass.data.get(DOMAIN, {}).get(DATA_ALERTS)
            if _dev_reg and _alerts:
                _backfilled = 0
                for _addr, _cfg in list(_alerts.data.items()):
                    if isinstance(_cfg, dict) and not _cfg.get("padspan_id"):
                        _pid = _dev_reg.resolve(_addr)
                        # If can't resolve, create a persistent device entry
                        if not _pid:
                            _kind = "ibeacon" if _addr.startswith("ibeacon:") else "irk" if _addr.startswith("irk:") else "mac"
                            _pid = _dev_reg.resolve_or_create(_addr, kind=_kind, persist=True)
                        if _pid:
                            _cfg["padspan_id"] = _pid
                            _backfilled += 1
                if _backfilled:
                    await _alerts.store.async_save(_alerts.data)
                    await _dev_reg.async_flush_dirty()
                    _LOGGER.info("Phase 4: backfilled padspan_id on %d alert configs", _backfilled)
        except Exception as err:
            _quiet_error("setup:background_alerts")
            _LOGGER.debug("Phase 4 alert backfill skipped: %s", err)

        # Bluetooth live feed + TagIntegration + ESPresense MQTT (idempotent —
        # TagIntegration was already created by _ensure_deferred_stores above).
        await _async_start_live_feeds(hass)

    hass.async_create_task(_background_init())

    async def _set_map(call: ServiceCall) -> None:
        # The home's shared room map: an administrator's while Enhanced security is on (ws_common).
        from .ws_common import refuse_service_if_enhanced  # noqa: PLC0415
        await refuse_service_if_enhanced(hass, call)
        coord: PadSpanCoordinator | None = hass.data.get(DOMAIN, {}).get("coordinator")
        if not coord:
            coord = PadSpanCoordinator()
            hass.data[DOMAIN]["coordinator"] = coord
        coord.room_tag_map = call.data.get("room_tag_map") or {}
        coord.mark_success()
        # Persist so the map survives restarts/reloads (was in-memory only).
        try:
            _settings = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if _settings:
                await _settings.async_set(room_tag_map=coord.room_tag_map)
        except Exception as err:
            _LOGGER.exception("Failed to persist room_tag_map: %s", err)
        _LOGGER.info("room_tag_map replaced via service (%d rooms, persisted)", len(coord.room_tag_map))

    hass.services.async_register(DOMAIN, SERVICE_SET_MAP, _set_map, schema=SERVICE_SCHEMA)

    # padspan_ha.wled_on / wled_off — a WLED light's remembered look, no flash
    # (wled_exact.py); a light PadSpan doesn't run is switched by HA as usual.
    try:
        from .wled_exact import async_register_services as _wled_services
        _wled_services(hass)
    except Exception as err:
        _LOGGER.exception("WLED service registration failed: %s", err)

    async def _dump_devices(call: ServiceCall) -> dict | None:
        """Return all tracked BLE devices — equivalent to Bermuda's dump_devices."""
        # Every device's raw data (addresses, IRK keys, readings): an administrator's while Enhanced security is on.
        from .ws_common import refuse_service_if_enhanced  # noqa: PLC0415
        await refuse_service_if_enhanced(hass, call)
        presence_coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
        data: dict[str, Any] = dict((presence_coord.data or {}) if presence_coord else {})
        data = {k: v for k, v in data.items() if not str(k).startswith("__")}   # internal keys

        from homeassistant.util import dt as dt_util  # noqa: PLC0415

        result = {
            "devices": data,
            "count": len(data),
            "version": BUILD_VERSION,
            "timestamp": dt_util.utcnow().isoformat(),
        }

        # A phone's key never to a caller who is not an administrator (ws_common's phone-key rule).
        from .ws_common import keys_hidden_for_call  # noqa: PLC0415
        result = await keys_hidden_for_call(hass, call, result)

        # Also create a persistent notification for easy human inspection
        # (unless the call said notify: false - it was never read).
        try:
            if not call.data.get("notify", True):
                return result
            from homeassistant.components.persistent_notification import async_create  # noqa: PLC0415
            lines = []
            for key, obj in data.items():
                if obj.get("user_label") or obj.get("kind") == "entity":
                    name = obj.get("user_label") or obj.get("name") or key
                    room = obj.get("room") or "unknown"
                    kind = obj.get("kind") or "?"
                    age = obj.get("age_s")
                    age_str = f"{round(age)}s ago" if isinstance(age, (int, float)) else ""
                    lines.append(f"- **{name}** → {room} ({kind}) {age_str}".strip())
            # Everyone signed in sees a notification: no phone's key in it.
            from .ws_common import keys_hidden_everywhere  # noqa: PLC0415
            summary = keys_hidden_everywhere(hass, "\n".join(lines) or "No identified devices tracked yet.")
            async_create(
                hass,
                f"**PadSpan HA — {len(data)} device(s)** (v{BUILD_VERSION})\n\n{summary}",
                title="padspan_ha.dump_devices",
                notification_id="padspan_ha_dump_devices",
            )
        except Exception:
            _quiet_error("setup:dump_devices")
            pass

        return result

    # padspan_ha.reload_screens and padspan_ha.announce (screens.py, off by default).
    from .screens import register_services as _screens_services  # noqa: PLC0415
    _screens_services(hass)

    # Register dump_devices with response support (HA 2023.7+)
    try:
        from homeassistant.core import SupportsResponse  # noqa: PLC0415
        hass.services.async_register(
            DOMAIN, "dump_devices", _dump_devices,
            schema=vol.Schema({vol.Optional("notify", default=True): bool}),
            supports_response=SupportsResponse.OPTIONAL,
        )
    except ImportError:
        hass.services.async_register(
            DOMAIN, "dump_devices", _dump_devices,
            schema=vol.Schema({vol.Optional("notify", default=True): bool}),
        )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Per-config-entry setup: coordinator → presence polling → entity platforms."""
    hass.data.setdefault(DOMAIN, {})

    # Re-register panels with the current BUILD_ID so HACS reloads (without full
    # HA restart) always serve the latest module_url to the browser.
    try:
        await async_setup_panel(hass)
    except Exception as err:
        _LOGGER.warning("The PadSpan HA sidebar panel could not be refreshed: %s. Restart Home Assistant if the panel does not open", err)

    # Ensure critical stores are present (reload-safe); deferred stores
    # are loaded in background by async_setup's _background_init task.
    try:
        await _ensure_stores(hass, critical_only=True)
    except Exception as err:
        _LOGGER.exception("Store init failed during setup_entry: %s", err)

    # Re-create the live feeds torn down by async_unload_entry (config-entry
    # reload, e.g. after saving options).  On first HA boot the feeds are
    # created exactly once by async_setup's _background_init — the flag is
    # only set by async_unload_entry, so this never double-creates them.
    if hass.data[DOMAIN].pop("_live_feeds_stopped", False):
        hass.async_create_task(_async_start_live_feeds(hass))

    coord: PadSpanCoordinator | None = hass.data[DOMAIN].get("coordinator")
    if coord is None:
        coord = PadSpanCoordinator()
        hass.data[DOMAIN]["coordinator"] = coord

    coord.enable_cloud = bool(entry.data.get(CONF_ENABLE_CLOUD, False))
    coord.hub_url = str(entry.data.get(CONF_HUB_URL, ""))
    coord.api_key = str(entry.data.get(CONF_API_KEY, ""))
    coord.scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)))
    coord.ensure_defaults()

    # Restore the persisted room_tag_map.  It is saved into SettingsStore by the
    # set_room_tag_map service; without this load the coordinator starts empty on
    # every restart/reload, which blanks the Diagnostics check and the room→object
    # map the UI falls back to.  Only restore when the live coordinator has none,
    # so an in-session service update is never clobbered by a reload.
    try:
        _settings = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if _settings and not coord.room_tag_map:
            _saved_rtm = _settings.get("room_tag_map") or {}
            if isinstance(_saved_rtm, dict) and _saved_rtm:
                coord.room_tag_map = {
                    str(room): [str(k) for k in keys]
                    for room, keys in _saved_rtm.items()
                    if isinstance(keys, (list, tuple))
                }
                _LOGGER.info("Restored persisted room_tag_map (%d rooms)", len(coord.room_tag_map))
    except Exception as err:
        _LOGGER.exception("Failed to restore persisted room_tag_map: %s", err)

    # Ensure room metadata exists for all rooms
    try:
        mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
        if mdl:
            await mdl.async_ensure_rooms(list(coord.room_tag_map.keys()))
    except Exception as err:
        _LOGGER.exception("ModelStore room ensure failed: %s", err)

    coord.mark_success()

    # Create and start the presence coordinator (drives sensor + device_tracker entities)
    presence_coord: PresenceCoordinator = hass.data[DOMAIN].get("presence_coordinator")  # type: ignore[assignment]
    if presence_coord is None:
        presence_coord = PresenceCoordinator(hass)
        hass.data[DOMAIN]["presence_coordinator"] = presence_coord

    # Forward platforms first so entities register quickly, then attempt first
    # data refresh with a short timeout.  If BLE isn't ready yet, entities will
    # populate on the next poll cycle (10 s) — this avoids blocking integration
    # setup for a long time on slow hardware or fresh installs.
    if PLATFORMS:
        try:
            await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        except Exception as err:
            _LOGGER.exception("Forward entry setups failed: %s", err)
            return False

    # First refresh with 8 s timeout — long enough for a normal poll, short
    # enough not to stall integration setup on slow / fresh systems.
    import asyncio
    try:
        await asyncio.wait_for(
            presence_coord.async_config_entry_first_refresh(),
            timeout=8.0,
        )
    except asyncio.TimeoutError:
        _LOGGER.info("Presence coordinator first refresh timed out (8 s) — will retry on next poll")
    except Exception as err:
        _quiet_error("setup:entry_first_fetch")
        _LOGGER.info("Presence coordinator initial fetch deferred (BLE may not be ready yet): %s", err)

    # Bright has no entity platforms, so nothing listened to the presence
    # coordinator and Home Assistant scheduled no poll after the first:
    # with the presence tabs revealed, alerts, rules, Traceback and the
    # Overview's rooms stopped at startup.
    if not PLATFORMS:
        _st = hass.data[DOMAIN].get(DATA_SETTINGS)
        presence_keepalive(hass, bool(_st and _st.data.get("bright_reveal_presence")))
        entry.async_on_unload(lambda: presence_keepalive(hass, False))

    # The usage report's declaration, built whole once in the executor before anything asks it: its parts import
    # the modules their words live in, which reads files, and a first build would do that on the event loop.
    try:
        from .report_schema import build_all
        await hass.async_add_executor_job(build_all)
    except Exception:  # noqa: BLE001 — built when first asked instead, as before
        _quiet_error("setup:entry_report_declaration")

    # Daily update check (disclosed in README; update_check_enabled setting)
    try:
        from .update_check import async_setup_update_check
        async_setup_update_check(hass)
        from .telemetry import async_setup_telemetry
        async_setup_telemetry(hass)
    except Exception as err:
        _quiet_error("setup:entry_update_check")
        _LOGGER.debug("Update check setup failed: %s", err)

    # Forensics presence-session sampler (per-tick no-op unless the
    # forensics_enabled setting is on AND data_mode is live)
    try:
        from .forensics_store import async_setup_forensics
        async_setup_forensics(hass)
    except Exception as err:
        _quiet_error("setup:entry_forensics")
        _LOGGER.debug("Forensics setup failed: %s", err)

    # People in building's day count (visitor_log.py), only while counting is
    # on: its file, and an estimate a minute when nothing else asked for one.
    try:
        from .visitor_log import async_setup_visitor_log
        await async_setup_visitor_log(hass)
    except Exception as err:
        _quiet_error("setup:entry_visitor_log")
        _LOGGER.debug("Visitor log setup failed: %s", err)

    # A Home Assistant area renamed renames its PadSpan room (area_rename.py).
    try:
        from .area_rename import async_setup_area_rename
        async_setup_area_rename(hass)
    except Exception as err:
        _quiet_error("setup:entry_area_rename")
        _LOGGER.debug("Area rename listener setup failed: %s", err)

    # Who alerts and the house's notices tell (alert_recipients.py): alerts on
    # Auto-detect saved, once, to whom they went before the update, as soon as
    # Home Assistant has started. Before the alarm latch, so a notice said at
    # the start goes to them.
    try:
        from .alert_recipients import async_setup_alert_recipients
        async_setup_alert_recipients(hass)
    except Exception as err:
        _quiet_error("setup:entry_alert_recipients")
        _LOGGER.debug("Alert recipients setup failed: %s", err)

    # Flood/water-leak alarm latching — event-driven, not a poller (a real
    # leak can flap on/off well under a second; see flood_latch.py).
    try:
        from .flood_latch import async_setup_flood_latch
        async_setup_flood_latch(hass)
    except Exception as err:
        _quiet_error("setup:entry_flood_latch")
        _LOGGER.debug("Flood latch setup failed: %s", err)

    # When the Atlas's rain sensor really turned wet, kept across restarts, so
    # one stuck on wet can be ignored (rain_wet.py, views/atlas_weather.js).
    try:
        from .rain_wet import async_setup_rain_wet
        async_setup_rain_wet(hass)
    except Exception as err:
        _quiet_error("setup:entry_rain_wet")
        _LOGGER.debug("Rain sensor listener setup failed: %s", err)

    # Emergency lighting test: a member unreachable when a test ended is
    # switched off when it comes back (emergency_test.py pending_off).
    try:
        from .emergency_test import async_setup_emergency_test
        async_setup_emergency_test(hass)
    except Exception as err:
        _quiet_error("setup:entry_emergency_test")
        _LOGGER.debug("Emergency test listener setup failed: %s", err)

    # The same Zigbee device in ZHA and Zigbee2MQTT: noticed when a copy
    # appears, from the device registry's own events (zigbee_twins.py).
    try:
        from .zigbee_twins import async_setup_zigbee_twins
        async_setup_zigbee_twins(hass)
    except Exception as err:
        _quiet_error("setup:entry_zigbee_twins")
        _LOGGER.debug("Zigbee duplicates listener setup failed: %s", err)

    # Live Aboard: a person deleted in Home Assistant takes their figure
    # along (house3d_people.py) — nothing at all for a house with no Live
    # Aboard file.
    try:
        from .house3d_people import async_setup_house3d_people
        async_setup_house3d_people(hass)
    except Exception as err:
        _quiet_error("setup:entry_house3d_people")
        _LOGGER.debug("Live Aboard people listener setup failed: %s", err)

    # Vacation Mode's 5-minute check — a per-tick no-op unless
    # vacation_mode_enabled is on (see vacation_mode.py).
    try:
        from .vacation_mode import async_setup_vacation_mode
        async_setup_vacation_mode(hass)
    except Exception as err:
        _quiet_error("setup:entry_vacation")
        _LOGGER.debug("Vacation mode setup failed: %s", err)

    # Energy's sampler (energy.py): away standby, every 5 minutes; a no-op per tick while Energy is off.
    try:
        from .energy import async_setup_energy
        async_setup_energy(hass)
    except Exception as err:
        _quiet_error("setup:entry_energy")
        _LOGGER.debug("Energy setup failed: %s", err)

    # WLED exact looks: hold the look when something else turns a light on,
    # a PadSpan team follows, a power cut puts the last command back
    # (wled_exact.py) — a no-op until a device is switched to PadSpan.
    try:
        from .wled_exact import async_setup_wled_exact
        hass.async_create_task(async_setup_wled_exact(hass))
    except Exception as err:
        _quiet_error("setup:entry_wled_exact")
        _LOGGER.debug("WLED exact look setup failed: %s", err)

    # Home Assistant does not unload integrations when it stops, so the
    # flushes in async_unload_entry never ran on a restart: up to 5 minutes
    # of Forensics sessions and 30 s of Traceback were lost every time.
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP
    _stop = {"unsub": None}

    async def _flush_on_stop(_event: Any) -> None:
        _stop["unsub"] = None
        await _async_flush_history(hass)

    _stop["unsub"] = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _flush_on_stop)
    entry.async_on_unload(lambda: _stop["unsub"] and _stop["unsub"]())

    return True


def presence_keepalive(hass: HomeAssistant, on: bool) -> None:
    """Keep the presence coordinator polling with no entity listening
    (Bright, presence revealed). HA polls a coordinator only while
    something listens to it."""
    dom = hass.data.get(DOMAIN, {})
    unsub = dom.get("_presence_keepalive")
    coord = dom.get("presence_coordinator")
    if on and unsub is None and coord is not None:
        dom["_presence_keepalive"] = coord.async_add_listener(lambda: None)
    elif not on and unsub is not None:
        dom.pop("_presence_keepalive", None)
        unsub()


async def _async_flush_history(hass: HomeAssistant) -> None:
    """Write what Forensics, Traceback and the day's count (visitor_log.py)
    hold in memory to disk."""
    dom = hass.data.get(DOMAIN, {})
    try:
        _fs = dom.get(DATA_FORENSICS)
        if _fs is not None:
            await _fs.async_save_if_due(force=True)
    except Exception as err:
        _quiet_error("setup:flush_forensics")
        _LOGGER.debug("Forensics flush at stop failed: %s", err)
    try:
        _tb = dom.get(DATA_TRACEBACK)
        if _tb is not None:
            await _tb.async_flush()
    except Exception as err:
        _quiet_error("setup:flush_traceback")
        _LOGGER.debug("Traceback flush at stop failed: %s", err)
    try:
        from .visitor_log import get_visitor_log  # noqa: PLC0415
        _vl = get_visitor_log(hass)
        if _vl is not None:
            await _vl.async_save_now()
    except Exception as err:
        _quiet_error("setup:flush_visitor_log")
        _LOGGER.debug("Visitor log flush at stop failed: %s", err)


async def async_remove_config_entry_device(hass: HomeAssistant, entry: ConfigEntry, device: Any) -> bool:
    """Let a PadSpan device be deleted from HA's device page. A label
    removed or a factory reset left its entities "no longer provided"
    for good, with no way to clear them. One still in use is refused:
    its entities are not created again until a restart, so deleting it
    lost them (the occupancy sensor's device likewise)."""
    ids = {i[1] for i in (getattr(device, "identifiers", None) or set())
           if isinstance(i, tuple) and len(i) == 2 and i[0] == DOMAIN}
    if "padspan_occupancy" in ids:
        # Refused only while the sensor is on; switched off (the default),
        # its leftover device is exactly what this exists to clear.
        _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        return not bool(_st and (_st.data or {}).get("ha_entity_occupancy_enabled"))
    # A sub-zone's device (subzones.py) is in use while its sub-zone exists.
    _sz = hass.data.get(DOMAIN, {}).get(DATA_SUBZONES)
    if any(i.startswith("subzone_") and _sz is not None and i[len("subzone_"):] in _sz.zones() for i in ids):
        return False
    # A labelled device's: in use while one of PadSpan's running entities sits on it, whatever id the device or its
    # entities go by (a PadSpan ID, one worked out from a key, a key an older version named them after, the PadSpan ID
    # with a number after it); or while a labelled device of the poll goes by one of its ids, as its entities are
    # looked for (stable_uid_key, alternates_of) or as an older version named its device, entities disabled or not
    # running (the entry unloaded) too.
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from .entity_identity import alternates_of, running_entities, stable_uid_key  # noqa: PLC0415
    running = running_entities(hass)
    if any(e.entity_id in running for e in er.async_entries_for_device(er.async_get(hass), device.id)):
        return False
    coord = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    for key, obj in ((getattr(coord, "data", None) or {}) if coord else {}).items():
        if isinstance(obj, dict) and obj.get("user_label"):
            names = {stable_uid_key(hass, key, obj), *alternates_of(hass, key, obj), key}
            names |= {str(obj[k]) for k in ("padspan_id", "canonical_id", "address", "entity_id") if obj.get(k)}
            if names & ids:
                return False
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The integration is being deleted: give every WLED device PadSpan runs
    its own sync back while PadSpan still knows the original settings."""
    try:
        from .wled_exact import async_give_back_all
        await async_give_back_all(hass)
    except Exception as err:  # noqa: BLE001 - never block the removal
        _LOGGER.warning("WLED give-back on removal failed: %s", err)
    # With the usage report on, one last report says PadSpan was removed
    # (telemetry.async_send_removed: nothing else in it, and it never raises).
    from .telemetry import async_send_removed
    await async_send_removed(hass)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Tear down: unload platforms, stop BLE, flush stores to disk."""
    unload_ok = True
    if PLATFORMS:
        try:
            unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        except Exception as err:
            _LOGGER.warning("Platform unload error: %s", err)
            unload_ok = False

    # A robot room location run going (vacuum_run.py): over ("interrupted"), the robot
    # sent home, before the stores it saves into go (a reload would leave it running on
    # the old store, beyond the new one's Stop).
    try:
        from .vacuum_run import async_shutdown_run
        await async_shutdown_run(hass)
    except Exception:
        _quiet_error("setup:unload_robot_run")

    # The Beacon improvement program (robot_beacon.py): a reading going is resumed before the store goes.
    try:
        from .robot_beacon import async_shutdown as _beacon_shutdown
        await _beacon_shutdown(hass)
    except Exception:
        _quiet_error("setup:unload_robot_beacon")

    # The iPhone app's walks under way (lidar_walk.py): their sampling stopped, nothing saved.
    try:
        from .lidar_walk import async_stop_all as _walks_stop
        _walks_stop(hass)
    except Exception:
        _quiet_error("setup:unload_lidar_walks")

    # Power teams (power_team.py): their listeners and their minute tick.
    try:
        from .power_team import async_stop_power_teams
        async_stop_power_teams(hass)
    except Exception:
        _quiet_error("setup:unload_power_teams")
        pass

    # Clear panel registration flag so setup_entry re-registers with the
    # current BUILD_ID on next load (e.g. after a HACS update + reload).
    try:
        hass.data.get(DOMAIN, {}).pop(DATA_PANEL_REGISTERED, None)
    except Exception:
        _quiet_error("setup:unload_panel")
        pass

    # Stop the daily update check
    try:
        from .update_check import async_stop_update_check
        async_stop_update_check(hass)
        from .telemetry import async_stop_telemetry
        async_stop_telemetry(hass)
    except Exception:
        _quiet_error("setup:unload_update_check")
        pass

    # Stop the forensics sampler and flush unsaved sessions
    try:
        from .forensics_store import async_stop_forensics
        async_stop_forensics(hass)
        _fs = hass.data.get(DOMAIN, {}).get(DATA_FORENSICS)
        if _fs is not None:
            await _fs.async_save_if_due(force=True)
    except Exception as err:
        _quiet_error("setup:unload_forensics")
        _LOGGER.debug("Forensics teardown error: %s", err)

    try:
        from .visitor_log import async_stop_visitor_log
        await async_stop_visitor_log(hass)
    except Exception as err:
        _quiet_error("setup:unload_visitor_log")
        _LOGGER.debug("Visitor log teardown error: %s", err)

    try:
        from .area_rename import async_stop_area_rename
        async_stop_area_rename(hass)
    except Exception as err:
        _quiet_error("setup:unload_area_rename")
        _LOGGER.debug("Area rename listener teardown error: %s", err)

    # The iPhone key reader's wait for a phone ends with PadSpan (ws_key_reader: its timer, no event after)
    try:
        from .ws_key_reader import async_stop_key_reader
        async_stop_key_reader(hass)
    except Exception as err:
        _quiet_error("setup:unload_key_reader")
        _LOGGER.debug("Key reader teardown error: %s", err)

    # Stop looking at the house for alerts still to be saved (alert_recipients.py)
    try:
        from .alert_recipients import async_stop_alert_recipients
        async_stop_alert_recipients(hass)
    except Exception as err:
        _quiet_error("setup:unload_alert_recipients")
        _LOGGER.debug("Alert recipients teardown error: %s", err)

    # Stop the flood-latch event listener
    try:
        from .flood_latch import async_stop_flood_latch
        async_stop_flood_latch(hass)
    except Exception as err:
        _quiet_error("setup:unload_flood_latch")
        _LOGGER.debug("Flood latch teardown error: %s", err)
    try:
        from .rain_wet import async_stop_rain_wet
        async_stop_rain_wet(hass)
    except Exception as err:
        _quiet_error("setup:unload_rain_wet")
        _LOGGER.debug("Rain sensor listener teardown error: %s", err)
    try:
        from .emergency_test import async_stop_emergency_test
        async_stop_emergency_test(hass)
    except Exception as err:
        _quiet_error("setup:unload_emergency_test")
        _LOGGER.debug("Emergency test listener teardown error: %s", err)
    try:
        from .house3d_people import async_stop_house3d_people
        async_stop_house3d_people(hass)
    except Exception as err:
        _quiet_error("setup:unload_house3d_people")
        _LOGGER.debug("Live Aboard people listener teardown error: %s", err)
    try:
        from .zigbee_twins import async_stop_zigbee_twins
        async_stop_zigbee_twins(hass)
    except Exception as err:
        _quiet_error("setup:unload_zigbee_twins")
        _LOGGER.debug("Zigbee duplicates listener teardown error: %s", err)

    # Stop reading a linked robot vacuum
    try:
        from .vacuum_import import DATA_VACUUM
        from .robot_fleet import stop_all as _stop_fleet
        _stop_fleet(hass)                       # the robots added after robot 1 (robot_fleet.py)
        _vs = hass.data.get(DOMAIN, {}).pop(DATA_VACUUM, None)
        if _vs:
            _vs.stop()
    except Exception as err:
        _quiet_error("setup:unload_vacuum")
        _LOGGER.debug("Vacuum link teardown error: %s", err)

    # Stop Vacation Mode's check timer
    try:
        from .vacation_mode import async_stop_vacation_mode
        async_stop_vacation_mode(hass)
    except Exception as err:
        _quiet_error("setup:unload_vacation")
        _LOGGER.debug("Vacation mode teardown error: %s", err)

    # Stop Energy's sampler
    try:
        from .energy import async_stop_energy
        async_stop_energy(hass)
    except Exception as err:
        _quiet_error("setup:unload_energy")
        _LOGGER.debug("Energy teardown error: %s", err)

    # Stop the WLED exact-look listener and late checks
    try:
        from .wled_exact import async_stop_wled_exact
        async_stop_wled_exact(hass)
    except Exception as err:
        _quiet_error("setup:unload_wled_exact")
        _LOGGER.debug("WLED exact look teardown error: %s", err)

    # Stop presence coordinator (and its CPU-mode compute executor)
    try:
        _pc = hass.data.get(DOMAIN, {}).pop("presence_coordinator", None)
        if _pc is not None:
            _pc.shutdown_compute_executor()
    except Exception:
        _quiet_error("setup:unload_presence")
        pass

    # Stop tag integration listener
    try:
        tag_int = hass.data.get(DOMAIN, {}).pop(DATA_TAG_INTEGRATION, None)
        if tag_int:
            tag_int.unload()
    except Exception:
        _quiet_error("setup:unload_tags")
        pass

    # Stop the Tasmota BLE subscriber
    try:
        from .tasmota_ble import DATA_TASMOTA_BLE
        _tbl = hass.data.get(DOMAIN, {}).pop(DATA_TASMOTA_BLE, None)
        if _tbl:
            await _tbl.async_stop()
    except Exception:
        _quiet_error("setup:unload_tasmota")
        pass

    # Stop ESPresense MQTT subscriber
    try:
        from .const import DATA_ESPRESENSE_MQTT
        esp = hass.data.get(DOMAIN, {}).pop(DATA_ESPRESENSE_MQTT, None)
        if esp:
            await esp.async_stop()
    except Exception:
        _quiet_error("setup:unload_espresense")
        pass

    # Stop BLE callbacks/cache
    try:
        from .bluetooth_live import get_bluetooth_live, DATA_KEY
        bl = get_bluetooth_live(hass)
        if bl:
            bl.unload()
        hass.data.get(DOMAIN, {}).pop(DATA_KEY, None)
    except Exception as err:
        _quiet_error("setup:unload_bluetooth")
        _LOGGER.debug("BLE cleanup error: %s", err)

    # Mark the live feeds as stopped so async_setup_entry re-creates them on
    # reload — they are otherwise only created once per HA boot in async_setup.
    hass.data.setdefault(DOMAIN, {})["_live_feeds_stopped"] = True

    # Flush object history to disk before shutdown
    try:
        from .const import DATA_OBJECT_HISTORY, OBJECT_HISTORY_STORE_KEY
        _dom = hass.data.get(DOMAIN, {})
        _hist = _dom.get(DATA_OBJECT_HISTORY)
        _store = _dom.get("_obj_hist_store")
        if _hist is not None and _store is not None:
            await _store.async_save(dict(_hist))
            _LOGGER.debug("Object history flushed to disk (%d entries)", len(_hist))
    except Exception as err:
        _quiet_error("setup:unload_object_history")
        _LOGGER.debug("Object history flush error: %s", err)

    # Flush device registry to disk before shutdown
    try:
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg:
            await _dev_reg.async_flush_dirty()
    except Exception as err:
        _quiet_error("setup:unload_device_registry")
        _LOGGER.debug("DeviceRegistry flush error: %s", err)

    # Flush traceback store to disk before shutdown
    try:
        _dom = hass.data.get(DOMAIN, {})
        _tb = _dom.get(DATA_TRACEBACK)
        if _tb is not None:
            await _tb.async_flush()
            _LOGGER.debug("Traceback flushed to disk (%d frames)", len(_tb.frames))
    except Exception as err:
        _quiet_error("setup:unload_traceback")
        _LOGGER.debug("Traceback flush error: %s", err)

    # Close any running capture session — an unload it did not hear about
    # would leave the manifest row open and its last frames unflushed
    try:
        _cap = hass.data.get(DOMAIN, {}).get(DATA_CAPTURE)
        if _cap is not None and _cap.recording:
            await _cap.async_stop(reason="unload")
            _LOGGER.debug("Capture session closed on unload")
    except Exception as err:
        _quiet_error("setup:unload_capture")
        _LOGGER.debug("Capture teardown error: %s", err)

    return unload_ok
