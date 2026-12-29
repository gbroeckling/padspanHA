# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Shared helpers for the websocket handlers: settings access, the Pro licence gate, the RPA heuristic, the snapshot cache keys, the log ring buffer, geometry helpers.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import logging
import math
import os
import re
import time
from collections import OrderedDict
from typing import Any, NamedTuple

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store
from .const import (
    DOMAIN,
    DATA_SETTINGS,
    DATA_MAPS,
    DATA_MODEL,
    DATA_FABRIC,
    DATA_OBJECTS,
    DATA_OBJECT_HISTORY,
    OBJECT_HISTORY_STORE_KEY,
    DATA_CALIBRATION,
    DATA_ADAPTIVE,
    DATA_ALERTS,
    DATA_MOVEMENT,
    SETTINGS_STORE_KEY,
    CALIBRATION_STORE_KEY,
    ADAPTIVE_STORE_KEY,
    OBJECT_STORE_KEY,
    MAPS_STORE_KEY,
    MODEL_STORE_KEY,
    FABRIC_STORE_KEY,
    ALERTS_STORE_KEY,
    MOVEMENT_STORE_KEY,
    DATA_TRACEBACK,
    TRACEBACK_STORE_KEY,
    DATA_FORENSICS,
    FORENSICS_STORE_KEY,
    DATA_DEVICE_REGISTRY,
    DATA_WLED_LOOKS,
    WLED_LOOKS_STORE_KEY,
    DATA_HOUSE3D,
    HOUSE3D_STORE_KEY,
    DATA_SUBZONES,
    SUBZONES_STORE_KEY,
    DATA_PLAN_AI,
    DATA_SCAN_HISTORY,
    PLAN_AI_STORE_KEY,
    SCAN_HISTORY_STORE_KEY,
    DATA_LOCATION_TRUTH,
    LOCATION_TRUTH_STORE_KEY,
    DATA_SHARED_BEACONS,
    SHARED_BEACONS_STORE_KEY,
    DATA_LOST_AND_FOUND,
    LOST_AND_FOUND_STORE_KEY,
    DATA_KEY_READER_PENDING,
    KEY_READER_PENDING_STORE_KEY,
    LIGHT_SHAPE_KINDS,
    NOT_LOADED_MESSAGE,
    LOAD_FAILED_MESSAGE,
)
from . import low_memory as _low_memory
from .device_registry import DEVICE_REGISTRY_STORE_KEY
from .merge_guard import KEYED_SETTINGS
from .tester import SETTINGS_KEY as _TESTER_KEY
from .util import ha_devices
from .quiet_errors import note as _quiet_error


# ── In-memory ring buffer for PadSpan logs ────────────────────────────────────
# Captures WARNING+ from all padspan_ha loggers so the UI can show them.
_LOG_BUFFER_SIZE = 500


# Max rotating-MAC addresses retained per tracked object.  Bounds the persisted
# cache and the live-snapshot payload (an unbounded list reached 42k addresses /
# ~900KB on a single phone, ballooning the snapshot past the websocket limit).
_ALL_ADDR_CAP = 96


# Max addresses copied onto a single advertisement's _xref.  The frontend keys
# off canonical_id; only a cosmetic detail row ever reads these, so a sample is
# enough.  Shipping the full list on 1000+ ads grew the snapshot to ~300MB.
_XREF_ADDR_SAMPLE = 8


# Retention windows offered for object history, in days.  Anything else the
# user or a hand-edited settings file supplies falls back to the default.
_OBJECT_HISTORY_DAY_CHOICES = (1, 2, 7, 14)


# Marker shapes a light can be pinned to: const.LIGHT_SHAPE_KINDS ("auto" is
# absent as an override by design: it means "no override", which is stored
# as the entity simply not being present).
_LIGHT_SHAPE_KINDS = LIGHT_SHAPE_KINDS


_OBJECT_HISTORY_DAYS_DEFAULT = 1


def _object_history_ttl_s(hass) -> int:
    """Seconds an unidentified object is kept, from the object_history_days setting.

    Identified/tagged objects never expire, so this only bounds anonymous
    rotating-MAC churn.  Longer windows are paid for on every live_snapshot
    poll, which is why this is a small fixed set of choices rather than free
    input — see the retention note in _build_live_snapshot.
    """
    days = _OBJECT_HISTORY_DAYS_DEFAULT
    try:
        st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
        if st:
            raw = st.get("object_history_days")
            if raw in _OBJECT_HISTORY_DAY_CHOICES:
                days = raw
    except Exception:
        _quiet_error("ws_common:object_history_ttl_s")
        pass
    if _low_memory.enabled(hass):
        days = min(days, _low_memory.LOW_MEM_HISTORY_DAYS)
    return days * 86400


def _capped_mac_history(addrs: list) -> list:
    """De-duplicate, MAC-filter, and cap a rotating-MAC address history.

    Order is preserved and callers pass the freshest addresses first, so the
    retained head is the most recent rotations.  Stale MACs are no longer
    broadcast, making the dropped tail unreachable anyway.

    The MAC-shape filter also scrubs historic cache entries poisoned with key
    strings ("ibeacon:...") appended by older merge code.
    """
    return [
        a for a in dict.fromkeys(addrs)
        if isinstance(a, str) and len(a) == 17 and a.count(":") == 5
    ][:_ALL_ADDR_CAP]


# The module word the log counts give PadSpan's own package logger (custom_components.padspan_ha, __init__.py's
# _LOGGER); every other logger of the package is counted by its module's name (report_schema declares both).
PACKAGE_LOGGER = "__init__"


class _RingLogHandler(logging.Handler):
    """Captures log records into a bounded list for UI display."""
    def __init__(self, maxlen: int = _LOG_BUFFER_SIZE) -> None:
        super().__init__(level=logging.DEBUG)
        self._maxlen = maxlen
        self.records: list[dict[str, Any]] = []
        # WARNING+ counts by "LEVEL:module" since last taken — the opt-in
        # usage report reads and resets these (telemetry.py). Module names
        # only, never a message: a message can carry an address or a name.
        self.counts: dict[str, int] = {}

    def emit(self, record: logging.LogRecord) -> None:
        mod = record.name[len("custom_components.padspan_ha"):].lstrip(".") \
            if record.name.startswith("custom_components.padspan_ha") else record.name
        if not mod:
            mod = PACKAGE_LOGGER
        entry = {
            "ts": record.created,
            "level": record.levelname,
            "logger": mod,
            "message": self.format(record),
        }
        self.records.append(entry)
        if len(self.records) > self._maxlen:
            self.records = self.records[-self._maxlen:]
        if record.levelno >= logging.WARNING:
            k = f"{record.levelname}:{mod.split('.')[0][:32]}"
            self.counts[k] = self.counts.get(k, 0) + 1

    def take_counts(self) -> dict[str, int]:
        out = dict(self.counts)
        self.counts = {}
        return out


_log_handler: _RingLogHandler | None = None


def _ensure_log_handler() -> _RingLogHandler:
    global _log_handler
    if _log_handler is None:
        _log_handler = _RingLogHandler()
        _log_handler.setFormatter(logging.Formatter("%(message)s"))
        # Attach to the padspan_ha root logger to capture all sub-modules
        root = logging.getLogger("custom_components.padspan_ha")
        root.addHandler(_log_handler)
    return _log_handler


@callback
def _get_settings(hass: HomeAssistant, connection=None) -> dict:
    """Read current settings for the frontend, with the licence key redacted.

    Settings go to ANY authenticated Home Assistant user — the panel has to
    work for non-admins, so this payload cannot be admin-gated without
    breaking them. The licence key therefore never travels in it: callers get
    `pro_active` (the gate's own answer, so the frontend never re-implements
    the rule) plus the expiry, and an admin who needs the key itself asks for
    it explicitly via padspan_ha/forensics_license_reveal.

    A command that sends the settings to its caller passes its `connection`.
    The phone keys in `irk_devices` stay in the reply only when that caller
    is a Home Assistant administrator; anyone else (and a call with no
    connection) gets each phone's name without its key.
    """
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        return {"data_mode": "sample"}
    out = dict(st.data)
    state = _pro_expiry_state(hass)
    from .licence import addons_allowed as _addons, edition as _edition, effective_tier as _eff, is_addon_key as _addon_key  # noqa: PLC0415
    from .licence import tier_at_least as _licence_tier_ok  # noqa: PLC0415
    from .build_info import TIER_FLOOR as _floor  # noqa: PLC0415
    out["forensics_license_key"] = ""          # never leaves the backend
    out["license_home_token"] = ""             # nor this home's token (licence_homes.py)
    out["license_install_id"] = ""             # nor its own licence id
    # A free licence holding the usage report on: its end, never the key's hash.
    from .settings_store import report_locked_until as _rlu, trial_had as _trial_had  # noqa: PLC0415
    out["report_locked"] = _rlu(st.data if st else {})
    # Whether PadSpan takes points by itself from pinned beacons, as the poll decides it (on / off / waiting for the
    # house's choice): Beacon Tune's switch shows this, never the bare switch (settings_store.auto_points_state).
    from .settings_store import auto_points_state as _auto_points_state  # noqa: PLC0415
    out["_auto_points"] = _auto_points_state(st.data)
    out.pop("report_locked_key", None)
    out.pop("license_refused_keys", None)       # hashes of keys: backend-only (ws_backup)
    # Whether a trial ran here: the trial is one per home, so the panel offers none again (views/trial_offer.js).
    out.pop("license_trial_had", None)
    out["trial_had"] = _trial_had(st.data)
    # Low-power refresh as it is in use: a stored number its card does not offer reads as the nearest it does.
    from .settings_store import low_power_refresh_s as _low_power  # noqa: PLC0415
    if "low_power_refresh_s" in out:
        out["low_power_refresh_s"] = _low_power(st.data)
    # The key's reference for the licence server's Buy link (licence.pay_ref), never the key: the panel's buy links
    # carry it (views/editions.js buyLink, buyUrl). None without a key.
    from .licence import addons_running as _running, pay_ref as _pay_ref  # noqa: PLC0415
    _ref = _pay_ref(st.data.get("forensics_license_key"))
    if _ref:
        out["license_pay_ref"] = _ref
    # The add-ons the key holds that have not ended (no grace): the pair price is offered only for these
    # (views/editions.js addonPriceFor), as the licence server charges it only while the other one runs.
    out["addons_running"] = _running(st.data)
    # Vacation Mode's learned patterns are backend-only and the biggest
    # thing in the store (hundreds of KiB): never sent on every settings
    # read and reply (round 6).
    out.pop("vacation_mode_pattern", None)
    out.pop("vacation_mode_pattern_prev", None)
    # A key saved from the iPhone key reader, waiting for its tracker to go to its person: 0.38.378 and before kept
    # these in settings, and they are here until the start moves them to their own store (ws_key_reader).
    out.pop("key_reader_person_trackers", None)
    # The moisture sensors that are no leak sensors marked in the latches the
    # panel reads (flood_latch.panel_latches, issue #112).
    from .flood_latch import panel_latches as _panel_latches  # noqa: PLC0415
    out["flood_latches"] = _panel_latches(hass, out.get("flood_latches"))
    # Settings sent to someone who is not an administrator carry no phone keys.
    _user = getattr(connection, "user", None)
    if not (_user is not None and getattr(_user, "is_admin", False) is True):
        out["irk_devices"] = [{k: v for k, v in d.items() if k != "irk_hex"}
                              for d in (out.get("irk_devices") or []) if isinstance(d, dict)]
    # "Become a tester" holds contact details a person typed (tester.py):
    # never for every user of this Home Assistant. Whether there is one is
    # all the panel needs here; an administrator reads the rest through
    # padspan_ha/tester_status.
    _signup = out.pop(_TESTER_KEY, None)
    out["tester_signed_up"] = bool(isinstance(_signup, dict) and _signup.get("signed_up_at"))
    # A Pro invite's token is what claims it: never for every user either.
    from .pro_invite import SETTINGS_KEY as _INVITE_KEY, public_state as _invite_state  # noqa: PLC0415
    out.update(_invite_state({_INVITE_KEY: out.pop(_INVITE_KEY, None)}))
    # The free-Pro offers' server switches (update_check._keep_offers): the
    # panel hides an offer that is off.
    from .update_check import offer_on as _offer_on  # noqa: PLC0415
    _switches = {"server_offers": out.pop("server_offers", None)}
    out["offer_tester"] = _offer_on(_switches, "tester")
    out["offer_invite"] = _offer_on(_switches, "invite")
    out["pro_has_key"] = state["has_key"]
    out["pro_active"] = state["active"]        # a valid key of any tier
    out["pro_days_left"] = state["days_left"]
    # The key's own date (pro_ends_at, UTC ISO) and the moment its features really stop: that date plus the grace every
    # key gets (PRO_GRACE_DAYS), a trial's too (pro_stops_at). Sent only when the expiry can be read; the trial's end
    # card (views/trial_end.js) goes by the first and says the second.
    if state.get("stops_at"):
        out["pro_ends_at"] = state["ends_at"]
        out["pro_stops_at"] = state["stops_at"]
    # The tier model (licence.py): the frontend reads these and never
    # re-implements the ladder.
    out["tier"] = _eff(st.data, bool(state["active"]))
    # Tell a person (tell.py): whether this licence has it, the backend's own answer (tell.LICENCE_TIER), so the
    # panel's button, its Settings card and its tip never name a rung themselves.
    from .tell import LICENCE_TIER as _tell_tier, ha_ok as _tell_ha_ok  # noqa: PLC0415
    out["tell_allowed"] = _licence_tier_ok(out["tier"], _tell_tier)
    if not _tell_ha_ok():                      # a Home Assistant before tell.MIN_HA: nobody has it, and the card says why
        out["tell_allowed"], out["tell_ha_old"] = False, True
    # The add-ons this install may use: all of them on Pro, else the ones an
    # active key carries (licence.addon_allowed); views/editions.js addonAllowed reads it.
    out["addons_licensed"] = _addons(st.data, bool(state["active"]))
    # pro_has_key stays "a licence key is on this install"; this says when that
    # key is an add-on key, not a Pro key (licence.is_addon_key).
    out["addon_key"] = _addon_key(st.data)
    # An add-on key kept aside for a trial: never its key, only that there is one.
    out["license_addons_kept"] = bool(out.get("license_addons_kept"))
    out["tier_floor"] = _floor
    out["edition"] = _edition()
    # Features moved down the ladder (licence.free_basics, from December 1): said
    # only while on, so before the moment this payload is what it always was.
    # Read on every settings read, so the panel switches with its next one.
    from . import licence as _licence  # noqa: PLC0415
    if _licence.free_basics():
        out["free_basics"] = True
    # The add-ons on sale now (licence.addons_on_sale): the panel's addonGate
    # reads it, so a feature moving into an add-on is gated on this clock.
    out["addons_on_sale"] = _licence.addons_on_sale()
    # The same Zigbee device in two integrations (zigbee_twins.py): which copy
    # the panel's lists leave out, for a caller only. Which pairs were told is
    # the backend's own.
    out.pop("zigbee_twins_told", None)
    if connection is not None:
        from .zigbee_twins import panel_twins as _twins  # noqa: PLC0415
        out["zigbee_twins"] = _twins(hass)
    # Ripple (ripple.py): in a house with it, the add-on it needs, for Settings' Ripple card, and whether it is read now
    # (the Atlas offers its link overlay only then).
    from .ripple import panel_state as _ripple_state  # noqa: PLC0415
    _rp = _ripple_state(hass)
    if _rp:
        out["ripple"] = _rp
    return out


# ── Enhanced security (Settings → Tracking → Privacy, updates and feedback) ─
# One switch, `enhanced_security`: off until an administrator turns it on, an existing home keeps
# what it had (settings_store.py). While it is on, a command
# that changes this home's shared setup or state answers a non-admin with
# ENHANCED_SECURITY_MESSAGE instead of doing it; household members can still
# view and use PadSpan. Every protection that belongs to the switch goes
# through require_admin_if_enhanced() (or @admin_if_enhanced_security, its
# decorator form), so later ones layer on the same setting and the Settings
# card's list stays true. With the switch off nothing here does anything:
# each command behaves exactly as it did before the switch existed.
ENHANCED_SECURITY_CODE = "admin_only"
ENHANCED_SECURITY_MESSAGE = "Only an admin can change this while Enhanced security is on"


# What the start knows of each store's load, in hass.data[DOMAIN]: the stores whose load at this start ended without
# them (__init__._ensure_stores marks each as its load raises, and __init__._start_loading_over each still missing when
# the start's loading ends; store_state reads it, and nothing else writes it), and whether the start's loading is over
# (mark_store_loading_over; calibration's training reads it). The second is no mark of any one store: a store taken out
# of hass.data after the start (a reload, a test) is not known to have failed, and only a store marked failed is read
# as failed.
STORES_NOT_LOADED = "stores_not_loaded"
STORE_LOADING_OVER = "store_loading_over"


def mark_store_loading_over(hass: HomeAssistant) -> None:
    """The one writer of STORE_LOADING_OVER: the start's loading is over. Called only by __init__._start_loading_over,
    which asks for calibration's training right after it, with nothing awaited between (tests/test_one_loader.py)."""
    hass.data.setdefault(DOMAIN, {})[STORE_LOADING_OVER] = True


def store_state(hass: HomeAssistant, key: str) -> str:
    """"loaded" (the store is in hass.data), "failed" (missing, and __init__._ensure_stores marked its load at this
    start as raised: this start will not have it, and the log says why) or "loading" (missing and not marked failed:
    not known yet. PadSpan has not got to it, is loading it, or it was taken out of hass.data since; whether the start's
    loading is over says nothing of one store). The one rule, for any store the start loads. "failed" is never
    guessed: an alarm goes to the Settings places only while the alerts are failed (alert_recipients.alerts_failed),
    and one sent there while the alerts were only not known yet would go to someone the Follow alerts do not name, and
    then again to their places once they are in."""
    dom = hass.data.get(DOMAIN, {})
    if dom.get(key) is not None:
        return "loaded"
    if key in dom.get(STORES_NOT_LOADED, ()):
        return "failed"
    return "loading"


def loaded_or_refuse(hass: HomeAssistant, connection, msg, key: str) -> Any:
    """The store a read or a change answers from, or None once it is refused in the server's own words by what the
    server knows of the store (store_state): not_ready while PadSpan is still loading it (NOT_LOADED_MESSAGE: the view
    reads again soon), not_loaded once its load ended without it (LOAD_FAILED_MESSAGE: restart Home Assistant; the
    view says it is failing, and no more than these words). An empty
    answer then would be drawn as nothing stored, and a form drawn from it would save over what is (2026-12-26;
    follow_alert_get found it first). The one rule for every such read and change; tests/test_stores_not_loaded.py
    holds that each read of a store that loads late uses it, or is one that only shows."""
    store = hass.data.get(DOMAIN, {}).get(key)
    if store is None:
        connection.send_error(msg["id"], *store_refusal(hass, key))
    return store


def store_refusal(hass: HomeAssistant, *keys: str) -> tuple[str, str]:
    """The code and the words of a refusal because a store is missing, by what the server knows of it (store_state):
    ("not_loaded", LOAD_FAILED_MESSAGE) when one of `keys` missing failed to load at this start (restart Home
    Assistant: the panel's ui_error.refusedRead draws it as failing), else ("not_ready", NOT_LOADED_MESSAGE) while
    PadSpan is still loading it. The one meaning of each code: every refusal for a missing store takes both from here
    (loaded_or_refuse, and the scan and stair cards' Refused, which have no connection)."""
    missing = [k for k in keys if store_state(hass, k) != "loaded"]
    if any(store_state(hass, k) == "failed" for k in missing):
        return "not_loaded", LOAD_FAILED_MESSAGE
    return "not_ready", NOT_LOADED_MESSAGE


def enhanced_security_on(hass: HomeAssistant) -> bool:
    """Whether the Enhanced security switch is on (True only, never a guess)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    data = getattr(st, "data", None)
    return isinstance(data, dict) and data.get("enhanced_security") is True


def entities_hidden(hass: HomeAssistant) -> bool:
    """Whether PadSpan's entities leave out their radio data and a distance sensor for one receiver is unavailable
    (entity_attributes.py): Enhanced security on, and this home's choice of it on record
    (settings_store.security_choice_recorded). On with nothing on record, the one question is due, and every entity
    is as with the switch off until it is answered."""
    from .settings_store import security_choice_recorded  # noqa: PLC0415
    return enhanced_security_on(hass) and security_choice_recorded(
        getattr(hass.data.get(DOMAIN, {}).get(DATA_SETTINGS), "data", None))


def require_admin_if_enhanced(hass: HomeAssistant, connection, msg) -> bool:
    """True when the command may go on. With Enhanced security on and a
    caller who is not a Home Assistant admin, answers the command with the
    polite refusal the panel shows, and returns False."""
    if not enhanced_security_on(hass):
        return True
    user = getattr(connection, "user", None)
    if user is not None and getattr(user, "is_admin", False) is True:
        return True
    connection.send_error(msg["id"], ENHANCED_SECURITY_CODE, ENHANCED_SECURITY_MESSAGE)
    return False


async def refuse_service_if_enhanced(hass: HomeAssistant, call) -> None:
    """require_admin_if_enhanced() for a Home Assistant service (padspan_ha.*): with the switch on, a call from a
    signed-in user who is not an administrator is refused with the same words. A call with no user (an
    automation, a script, Home Assistant itself) and every call with the switch off go on as before."""
    if not enhanced_security_on(hass):
        return
    user_id = getattr(getattr(call, "context", None), "user_id", None)
    if not user_id:
        return
    user = await hass.auth.async_get_user(user_id)
    if user is not None and getattr(user, "is_admin", False) is True:
        return
    from homeassistant.exceptions import HomeAssistantError  # noqa: PLC0415
    raise HomeAssistantError(ENHANCED_SECURITY_MESSAGE)


def admin_if_enhanced_security(func):
    """require_admin_if_enhanced() for a whole command. Goes directly above
    the handler's `async def`, under @websocket_api.async_response."""
    @functools.wraps(func)
    async def _gated(hass: HomeAssistant, connection, msg) -> None:
        if not require_admin_if_enhanced(hass, connection, msg):
            return
        await func(hass, connection, msg)
    _gated.enhanced_security_gated = True
    return _gated


# ── Enhanced security: what a non-admin is sent ──────────────────────────────
# With the switch on, a caller who is not an administrator gets where people
# and things are (room, floor, the position shown) but not the radio data
# behind it. What each command may send such a caller is declared once, in
# member_answers.py: every field not declared there is left out, so a field
# added later is hidden until someone decides it may go. The one place that
# applies it is the guard every command's answer leaves through (_KeyGuard,
# for every padspan_ha/* command: guard_every_command). Over what may go, a
# second net (_trim) turns every device address, IRK and iBeacon UUID (and a
# PadSpan ID worked out from one) it finds in text into a stand-in: it only
# ever hides more, and it is never what lets a field through. A stand-in
# is an HMAC with this install's own secret (ENHANCED_SECURITY_STORE_KEY:
# PadSpan's internal data, made once, never a setting), so it is the same in
# every answer and after a restart: the panel's lists, Follow's saved device
# and ?follow= links still match up. One sent back by that caller (Follow,
# "this is me", a Traceback key, Assign) is turned back into the real one
# before the command sees it (@trim_if_enhanced_security, unhidden_for).
# Answers to an administrator, and every answer with the switch off, go out
# untouched.
ENHANCED_SECURITY_STORE_KEY = "padspan_ha.enhanced_security"
STALE_STAND_IN_MESSAGE = "That device is no longer known here: reload the page"
# Values that spell an address without colons: an entity's unique_id (padspan_ha__ble_AA_BB_…__dist__…) and a
# followed object's tag id (padspan_aa_bb_…).
_TRIM_SPELLED = frozenset({"unique_id", "tag_id"})
# Values that can be a bare UUID: ingest rules' uuids, and a Companion App BLE Transmitter's state (UUID-major-minor).
_TRIM_BARE_UUID = frozenset({"uuids", "state"})
# Free text: a refusal's or an exception's words, where an address may stand alone in a sentence.
_TRIM_SENTENCE = "sentence"
_UUID = r"[0-9a-f]{8}[-_]?[0-9a-f]{4}[-_]?[0-9a-f]{4}[-_]?[0-9a-f]{4}[-_]?[0-9a-f]{12}"
# A MAC with colons or dashes (BlueZ's AA-BB-…), the same one throughout; and twelve hex digits with no separator
# (ESPresense's address and its unnamed device's name) as a whole value or a key's part: after a colon, a bracket or
# a quote, and up to the end, a space, punctuation or a quote (ble:D0C050D1E9C4, "No device ble:D0C050D1E9C4.",
# "(D0C050D1E9C4)"). Digits only too: in these places it is an address, not a phone number.
_TRIM_MAC_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])")
_TRIM_MAC_BARE_RE = re.compile(r"(?:^|(?<=[:'\"(\[{<]))[0-9A-Fa-f]{12}(?=$|[\s:.,;!?'\")\]}>])")
_TRIM_MAC_SPELLED_RE = re.compile(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}_){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])"
                                  r"|(?<![0-9A-Za-z])(?<![Hh][Ii][Dd][Dd][Ee][Nn]-)(?<![Pp][Ss]_)[0-9A-Fa-f]{12}(?![0-9A-Za-z])")
_TRIM_IBEACON_RE = re.compile(r"(?i)(?<=ibeacon[:_])" + _UUID + r"(?![0-9a-f])")
_TRIM_UUID_RE = re.compile(r"(?i)(?<![0-9a-f])" + _UUID + r"(?![0-9a-f])")
# Bermuda's iBeacon key: the UUID bare, then _major_minor (fda50693a4e2…_100_1).
_TRIM_UUID_MM_RE = re.compile(r"(?i)(?<![0-9a-f])" + _UUID + r"(?=_\d{1,5}_\d{1,5}(?![0-9]))")
# A PadSpan ID, in any case: Follow's lists upper-case what they are given (PS_…).
_TRIM_PS_RE = re.compile(r"(?i)ps_[0-9a-f]{12}")
_TRIM_PS_TEXT_RE = re.compile(r"(?i)(?<![0-9a-z])ps_[0-9a-f]{12}(?![0-9a-f])")
_TRIM_HIDDEN_RE = re.compile(r"(?i)hidden-[0-9a-f]{12}(?![0-9a-f])")
# Parts of an address in a default name: an iBeacon's first 8 UUID digits ("iBeacon fda50693"), a split beacon's
# last 3 address bytes ("(00:00:41)"); and an address alone in a sentence ("device D0C050D1E9C4 not found").
_TRIM_IB_FRAG_RE = re.compile(r"(?i)(?<=ibeacon )[0-9a-f]{8}(?![0-9a-f])")
_TRIM_MAC_TAIL_RE = re.compile(r"(?<=\()[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}\1[0-9A-Fa-f]{2}(?=\))")
# Twelve hex digits standing alone anywhere in text ("D0C050D1E9C4, from its company number."). Not after a dot, a
# dash or an underscore, nor inside a longer run: an entity id's tail, a stand-in's own digits, a ps_ ID, a map id.
# With a letter a-f among them: twelve digits alone in text are more often a phone or order number than an address
# (a digits-only address is still hidden as a whole value or after a colon, _TRIM_MAC_BARE_RE).
_TRIM_MAC_WORD_RE = re.compile(r"(?<![0-9A-Za-z_.-])(?=[0-9]{0,11}[A-Fa-f])[0-9A-Fa-f]{12}(?![0-9A-Za-z_-])")
# A run a phone's key could be (32 hex digits, 22 base64 characters): the quick look (_plain) leaves it to the key rule.
_KEY_RUN_RE = re.compile(r"[A-Za-z0-9+/]{22}")
_HIDDEN_MAX = 50000          # stand-ins kept for the way back and memoised; the least used go first
_DATA_HIDDEN = "_enhanced_security_hidden"
_DATA_HIDDEN_LOCK = "_enhanced_security_hidden_lock"
_LEARN_EVERY_S = 10.0        # the search for a stand-in not remembered: at most this often, and once per build


async def _hidden_ready(hass: HomeAssistant) -> dict:
    """This install's secret and its stand-ins, read from (or made once into) PadSpan's own store."""
    dom = hass.data.setdefault(DOMAIN, {})
    h = dom.get(_DATA_HIDDEN)
    if h is not None:
        return h
    import asyncio  # noqa: PLC0415
    lock = dom.setdefault(_DATA_HIDDEN_LOCK, asyncio.Lock())
    async with lock:
        h = dom.get(_DATA_HIDDEN)
        if h is None:
            h = dom[_DATA_HIDDEN] = {"salt": await _secret(hass), "fwd": OrderedDict(), "back": OrderedDict(),
                                     "text": OrderedDict(), "safe": frozenset(), "builds": {},
                                     "learned_at": None, "learned_build": None, "keys": frozenset()}
    return h


async def _secret(hass: HomeAssistant) -> bytes:
    store = None
    try:
        store = Store(hass, 1, ENHANCED_SECURITY_STORE_KEY)
        data = await store.async_load()
        if isinstance(data, dict) and isinstance(data.get("secret"), str) and len(data["secret"]) == 64:
            return bytes.fromhex(data["secret"])
    except Exception:  # noqa: BLE001 — unreadable: a new secret (the stand-ins change once)
        _quiet_error("ws_common:es_secret_load")
    salt = os.urandom(32)
    try:
        if store is not None:
            await store.async_save({"secret": salt.hex()})
    except Exception:  # noqa: BLE001 — kept for this run
        _quiet_error("ws_common:es_secret_save")
    return salt


def _lru_put(d: OrderedDict, k, v) -> None:
    d[k] = v
    d.move_to_end(k)
    while len(d) > _HIDDEN_MAX:
        d.popitem(last=False)


def _hide(h: dict, norm: str, kind: str, mint: bool = True) -> str:
    """The stand-in for a value in its usual spelling (a MAC upper case with colons, an IRK's hex and a UUID lower
    case, a PadSpan ID): upper case for a MAC, as screens compare addresses. `mint` False: worked out only, nothing
    remembered (checking what a caller sent: raw values in it never push real stand-ins out of memory)."""
    tok = h["fwd"].get((kind, norm))       # by its kind too: a key's bare hex has stand-ins of its own (_key_norm)
    if tok is None:
        digest = hmac.new(h["salt"], f"{kind}:{norm}".encode(), hashlib.sha256).hexdigest()[:12]
        tok = "HIDDEN-" + digest.upper() if kind == "mac" else "ps_" + digest if kind == "ps" else "hidden-" + digest
    if mint:
        _lru_put(h["fwd"], (kind, norm), tok)
        _lru_put(h["back"], tok.lower(), norm)
    return tok


def _mac(s: str) -> str:
    hexs = re.sub(r"[^0-9A-Fa-f]", "", s).upper()
    return ":".join(hexs[i:i + 2] for i in range(0, 12, 2))


def _mac_as_written(s: str) -> str:
    """A MAC upper case in its own spelling (colons, dashes or none): what a stand-in sent back turns into, so a
    key written AA-BB-… or D0C050D1E9C4 comes back as itself."""
    return s.upper()


def _uuid(s: str) -> str:
    x = re.sub(r"[^0-9a-f]", "", s.lower())
    return f"{x[:8]}-{x[8:12]}-{x[12:16]}-{x[16:20]}-{x[20:]}"


def _plain(s: str, ctx: str | None) -> bool:
    """Nothing in it can be an address, a key or a PadSpan ID: the quick look that spares most strings."""
    if ctx in _TRIM_BARE_UUID or ctx in _TRIM_SPELLED or ctx == _TRIM_SENTENCE:
        return False
    if len(s) < 10:
        return True
    if ":" in s or "_" in s or "-" in s or "ibeacon " in s.lower():
        return False
    return not (_TRIM_MAC_WORD_RE.search(s) or _TRIM_MAC_BARE_RE.search(s) or (len(s) >= _KEY_MIN and _KEY_RUN_RE.search(s)))


def _would_hide(h: dict, s: str, ctx: str | None = None) -> bool:
    """Whether _hide_text would change this string, worked out without making (or remembering) any stand-in."""
    if len(s) == 15 and _TRIM_PS_RE.fullmatch(s):
        return s.lower() not in h["safe"]
    if _plain(s, ctx):
        return False
    if any(m.group(0).lower() not in h["safe"] for m in _TRIM_PS_TEXT_RE.finditer(s)):
        return True
    return bool(_keys_in(h, s) or (_TRIM_UUID_RE if ctx in _TRIM_BARE_UUID else _TRIM_IBEACON_RE).search(s)
                or _TRIM_UUID_MM_RE.search(s)
                or _TRIM_MAC_RE.search(s) or _TRIM_MAC_BARE_RE.search(s)
                or _TRIM_IB_FRAG_RE.search(s) or _TRIM_MAC_TAIL_RE.search(s)
                or (ctx in _TRIM_SPELLED and _TRIM_MAC_SPELLED_RE.search(s))
                or _TRIM_MAC_WORD_RE.search(s))


def _hide_text(h: dict, s: str, ctx: str | None = None, mint: bool = True) -> str:
    if len(s) == 15 and _TRIM_PS_RE.fullmatch(s):
        low = s.lower()
        return s if low in h["safe"] else _hide(h, low, "ps", mint)
    spelled = ctx in _TRIM_SPELLED
    if _plain(s, ctx):
        return s
    memo = (s, ctx if spelled or ctx in _TRIM_BARE_UUID or ctx == _TRIM_SENTENCE else None)
    kept = h["text"].get(memo)
    if kept is not None and not mint:
        return kept[0]
    if kept is not None:
        # Remembered: its stand-ins are in use, so they stay remembered for the way back too.
        for norm, kind in kept[1]:
            _hide(h, norm, kind)
        _lru_put(h["text"], memo, kept)
        return kept[0]
    used: list[tuple[str, str]] = []

    def _one(norm: str, kind: str) -> str:
        used.append((norm, kind))
        return _hide(h, norm, kind, mint)
    # Keys first (an IRK, an iBeacon UUID), so an address-shaped run inside one is never taken for a MAC.
    # A PadSpan ID inside longer text (a refusal's words) too, as the whole-value one above.
    done = _TRIM_PS_TEXT_RE.sub(lambda m: m.group(0) if m.group(0).lower() in h["safe"]
                                else _one(m.group(0).lower(), "ps"), s)
    done = _hide_keys(h, done, mint, used)      # a phone's key: the one rule every answer to a non-admin goes by
    done = (_TRIM_UUID_RE if ctx in _TRIM_BARE_UUID else _TRIM_IBEACON_RE).sub(
        lambda m: _one(_uuid(m.group(0)), "hex"), done)
    # (Kept as written, lower case: Bermuda's key has no dashes, and sent back it must be that key again.)
    done = _TRIM_UUID_MM_RE.sub(lambda m: _one(m.group(0).lower(), "hex"), done)
    done = _TRIM_MAC_RE.sub(lambda m: _one(_mac_as_written(m.group(0)), "mac"), done)
    done = _TRIM_MAC_BARE_RE.sub(lambda m: _one(_mac_as_written(m.group(0)), "mac"), done)
    # A part of one: kind "part", its own stand-ins (never one of a whole address's).
    done = _TRIM_IB_FRAG_RE.sub(lambda m: _one(m.group(0).lower(), "part"), done)
    done = _TRIM_MAC_TAIL_RE.sub(lambda m: _one(m.group(0).upper(), "part"), done)
    if spelled:
        done = _TRIM_MAC_SPELLED_RE.sub(lambda m: _one(_mac(m.group(0)), "mac"), done)
    done = _TRIM_MAC_WORD_RE.sub(lambda m: _one(_mac_as_written(m.group(0)), "mac"), done)
    if mint and len(s) <= 200:          # names and keys repeat every poll; free text is not kept
        _lru_put(h["text"], memo, (done, tuple(used)))
    return done


# A followed key as a trimmed screen has it: an object key with its stand-in (ble:HIDDEN-…, irk:hidden-…,
# ibeacon:hidden-…:major:minor, a split beacon's …:HIDDEN-…), in any case. Follow re-spells what it holds into a tag
# id (padspan_ + the key with every other character an underscore, websocket.ws_tags_status), so a followed key with
# a stand-in in it must be exactly this shape: anything glued around it could spell an address there.
_FOLLOW_CTX = frozenset({"follow_add", "follow_remove", "followed_addrs", "locate_self_key"})
# ESPresense's keys carry their kind after ble: (ble:IRK:hidden-…, ble:TILE:HIDDEN-…, ble:IBEACON:hidden-…-100-1).
_FOLLOW_SHAPE = re.compile(r"(?i)(?:ble:)?(?:(?:irk|ibeacon|tile):)?hidden-[0-9a-f]{12}(?:([:_-])\d{1,5}\1\d{1,5})?"
                           r"(?::hidden-[0-9a-f]{12})?")


def _respellings(s: str, ctx: str | None) -> list[tuple[str, str | None]]:
    """A string as the settings may store or show it, each with the context it is hidden in: as sent, without the
    spaces around it, upper- and lower-cased (Follow upper-cases its keys; "ﬀ" upper-cases to "FF"), and for a
    followed key its tag id."""
    out = [(s, ctx), (s.strip(), ctx), (s.upper(), ctx), (s.lower(), ctx), (s.strip().upper(), ctx)]
    if ctx in _FOLLOW_CTX:
        from .tag_integration import _sanitize_tag_id  # noqa: PLC0415 — the tag id Follow's tags carry
        out += [(_sanitize_tag_id(s), "tag_id"), (_sanitize_tag_id(s.upper()), "tag_id")]
    return out


def _trim(h: dict, value: Any, ctx: str | None = None) -> Any:
    """The second net: `value` with every address, key, iBeacon UUID and worked-out PadSpan ID found in its text (and
    in its dicts' keys) as its stand-in. It hides; it never decides what a member may have (member_view does)."""
    if isinstance(value, dict):
        return {(_hide_text(h, k) if isinstance(k, str) else k): _trim(h, v, k if isinstance(k, str) else None)
                for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_trim(h, v, ctx) for v in value]
    if isinstance(value, str):
        return _hide_text(h, value, ctx)
    return value


def member_view(h: dict, decl: Any, value: Any) -> Any:
    """A command's answer as someone who is not an administrator may have it while Enhanced security is on, by its
    declaration in member_answers.py (a Shape: the fields it may carry, where): only the fields declared, in the
    place declared, each string through the second net (_trim). A map keyed by data (rooms, devices) keeps its keys,
    each through the net. A field declared empty goes as an empty one of its kind. Everything else is left out, a
    field declared as a value that holds an object too. A list's items go as the list does. Nothing (an answer that
    holds nothing a member may not see) goes through the net alone."""
    from .member_answers import Nothing  # noqa: PLC0415
    if isinstance(decl, Nothing):
        return _trim(h, value)
    out = _by_shape(h, decl.root, value, None)
    return None if out is _GONE else out


_GONE = object()        # a value member_view leaves out


def _by_shape(h: dict, node: Any, value: Any, ctx: str | None) -> Any:
    if isinstance(value, (list, tuple, set)):
        return [x for x in (_by_shape(h, node, v, ctx) for v in value) if x is not _GONE]
    if node.whole:
        return _trim(h, value, ctx)
    if not isinstance(value, dict):
        return _hide_text(h, value, ctx) if isinstance(value, str) else value
    if node.leaf:
        return _GONE                    # declared as a value; an object here is nothing it declared
    out: dict = {}
    if node.keyed is not None:
        for k, v in value.items():
            x = _by_shape(h, node.keyed, v, ctx)
            if x is not _GONE:
                out[_hide_text(h, k) if isinstance(k, str) else k] = x
        return out
    for k, v in value.items():
        child = node.fields.get(k) if isinstance(k, str) else None
        if child is not None:
            x = _by_shape(h, child, v, k)
            if x is not _GONE:
                out[k] = x
        elif isinstance(k, str) and k in node.empty:
            out[k] = type(v)() if isinstance(v, (list, dict)) else None
    return out


def _refresh_safe_ids(hass: HomeAssistant, h: dict) -> None:
    """The PadSpan IDs sent as they are: saved devices' random ones, and only those the registry made random
    (device_registry.RANDOM_ID). Every other ID gets a stand-in: an unsaved device's is worked out from its key
    (device_registry._ephemeral_padspan_id), a saved one may have been promoted from that, and a device saved before
    the registry marked random IDs cannot show which it is."""
    reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
    if reg is None or not hasattr(reg, "all_devices"):
        h["safe"] = frozenset()
        return
    from .device_registry import RANDOM_ID  # noqa: PLC0415
    try:
        h["safe"] = frozenset(pid for pid, dev in reg.all_devices().items()
                              if isinstance(dev, dict) and dev.get(RANDOM_ID) is True)
    except Exception:  # noqa: BLE001 — every ID a stand-in
        _quiet_error("ws_common:es_safe_ids")
        h["safe"] = frozenset()


def trims_for(hass: HomeAssistant, connection) -> bool:
    """Whether answers to this caller are trimmed: the switch on and a caller
    who is not a Home Assistant administrator."""
    if not enhanced_security_on(hass):
        return False
    user = getattr(connection, "user", None)
    return not (user is not None and getattr(user, "is_admin", False) is True)


async def trimmed_for(hass: HomeAssistant, connection, payload: Any) -> Any:
    """The payload through the second net for this caller: itself (the same object) for an administrator or with the
    switch off, else a copy with every address, key and worked-out PadSpan ID in it as its stand-in (_trim). Which
    fields an answer may carry is the guard's, by member_answers.py."""
    if not trims_for(hass, connection):
        return payload
    h = await _hidden_ready(hass)
    _refresh_safe_ids(hass, h)
    _refresh_keys(hass, h)
    return _trim(h, payload)


def _unhide(h: dict, value: Any, strict: bool = True, member: bool = False, ctx: str | None = None) -> tuple[Any, bool, bool]:
    """Stand-ins in what a caller sent, back to the real values. Returns (value, every stand-in was known,
    something was forged).

    A phone key's stand-in comes back as the key only as a whole value in key form ("irk:hidden-…", ESPresense's
    "ble:irk:hidden-…") in a place that names a device by its key (_KEY_PLACES, or anything inside one), and only
    when hiding the key again gives exactly what was sent (case aside). Anywhere else (a label, a name, a message)
    it stays the stand-in: plain text, never the key, so no text a caller writes can carry a key to where it is
    read unhidden. One out of its own shape (without its "irk:", a hex digit glued on) is forged for a trimmed
    caller, as any stand-in is. `member` (keys_guarded, for someone who is not an administrator): a key they typed
    themselves outside such a place counts as forged too. `ctx`: the field a lone value came from.

    `strict` (a trimmed caller): a PadSpan ID that is neither a remembered stand-in nor a saved device's random ID
    is one this caller cannot have been given otherwise, so it counts as unknown. And a string is turned back only
    if hiding the result again gives exactly what was sent (case aside): a stand-in moved out of the place it was
    given in (an IRK's without its "irk:", a MAC's with a hex digit glued on, a setting that never holds one) would
    otherwise read back as the real value. Such a string is forged: refused, never searched for."""
    known, forged = True, False
    back = h["back"]

    def _cased(real: str, v: str, at: int) -> str:
        # An IRK's or a UUID's hex comes back in the case its key had it: ESPresense writes ble:IRK:EC02…, ble:IBEACON:
        # FDA5…; the stand-in is the same either way (worked out from the lower case), the key itself is not.
        before = v[max(0, at - 9):at].rstrip(":_-")
        # (A key's hex only: base64 has a case of its own.)
        if real != real.upper() and before[-3:] == "IRK" and re.fullmatch(r"[0-9a-f]+", real) or before[-7:] == "IBEACON":
            return real.upper()
        return real

    def _walk(v, ctx=None, place=False):
        nonlocal known, forged
        place = place or ctx in _KEY_PLACES
        if isinstance(v, str):
            if len(v) == 15 and _TRIM_PS_RE.fullmatch(v):
                low = v.lower()
                if low in back:                # a PadSpan ID's stand-in, in any case
                    real = back[low]
                    if strict and _hide_text(h, real, ctx, mint=False).lower() != low:
                        forged = True
                        return v
                    return real
                if strict and low not in h["safe"]:
                    known = False
                return v
            if "idden-" not in v.lower():
                # No stand-in in it. From a trimmed caller, an address (or a key, or a worked-out PadSpan ID) in it,
                # or in what the settings turn it into, is one they typed, never one they were sent: echoed back
                # hidden, it would tell them which stand-in a guess has. Refused.
                if strict and any(_would_hide(h, t, c) for t, c in _respellings(v, ctx)):
                    forged = True
                elif member and not place and _keys_in(h, v):
                    forged = True
                return v
            missing, key = False, False

            def _one(m):
                nonlocal missing, key
                tok = m.group(0).lower()
                real = back.get(tok)
                if real is None:
                    missing = True
                    return m.group(0)
                key = key or _is_key_token(h, tok)
                return _cased(real, v, m.start())
            out = _TRIM_HIDDEN_RE.sub(_one, v)
            if missing:
                known = False
                return v
            if key:
                itself = _hide_keys(h, out, mint=False).lower() == v.lower()
                if place and itself and _KEY_WHOLE_RE.fullmatch(v):
                    return out
                if strict and not itself:
                    forged = True
                return v
            if strict and (any(_hide_text(h, t, c, mint=False).lower() != tv.lower()
                               for (t, c), (tv, _c) in zip(_respellings(out, ctx)[:5], _respellings(v, ctx)[:5]))
                           or (ctx in _FOLLOW_CTX and not _FOLLOW_SHAPE.fullmatch(v.strip()))):
                forged = True
                return v
            return out
        if isinstance(v, dict):
            return {_walk(k, None, place): _walk(x, k if isinstance(k, str) else None, place) for k, x in v.items()}
        if isinstance(v, list):
            return [_walk(x, ctx, place) for x in v]
        return v
    return _walk(value, ctx), known, forged


async def _resolved(hass: HomeAssistant, h: dict, value: Any, ctx: str | None = None) -> tuple[Any, bool]:
    """A trimmed caller's message with its stand-ins turned back, and whether it may go on: every stand-in known
    (after the search for ones not remembered) and nothing forged."""
    out, known, forged = _unhide(h, value, ctx=ctx)
    if forged:
        return value, False
    if not known:
        await _learn(hass, h)
        out, known, forged = _unhide(h, value, ctx=ctx)
    return out, known and not forged


async def _learn(hass: HomeAssistant, h: dict) -> None:
    """The stand-ins of everything this house knows, for one sent back that is not remembered (the page was
    open across a restart, or it went unused for long): its settings, its devices and the live snapshot. On the
    event loop and not cheap in a big crowd, so a NEW search starts at most every _LEARN_EVERY_S whoever asks, and
    once per snapshot build: a stand-in still not found stays unknown until the next build. One running already
    is shared: a request arriving meanwhile waits for it and looks again, so two screens after a restart both
    find their device."""
    import asyncio  # noqa: PLC0415
    running = h.get("learning")
    if running is not None and not running.done():
        await asyncio.shield(running)
        return
    now = time.monotonic()
    if h["learned_at"] is not None and now - h["learned_at"] < _LEARN_EVERY_S:
        return
    h["learned_at"] = now
    task = h["learning"] = asyncio.get_running_loop().create_task(_search(hass, h))
    await asyncio.shield(task)


async def _search(hass: HomeAssistant, h: dict) -> None:
    dom = hass.data.get(DOMAIN, {})
    try:
        from .snapshot_builder import _live_snapshot  # noqa: PLC0415
        build = await _live_snapshot(hass)
        if build is h["learned_build"]:
            return
        h["learned_build"] = build
        st = dom.get(DATA_SETTINGS)
        _trim(h, getattr(st, "data", None) or {})
        objs = dom.get(DATA_OBJECTS)
        if objs is not None and hasattr(objs, "all"):
            _trim(h, objs.all())
        reg = dom.get(DATA_DEVICE_REGISTRY)
        if reg is not None and hasattr(reg, "all_devices"):
            _trim(h, reg.all_devices())
        # The full copy of this build was made: its stand-ins are known already. (Not the slim copy: it leaves out
        # strangers a screen may still show.)
        full = h["builds"].get((False,))
        if full is None or full[0] is not build:
            _trim(h, build)
    except Exception:  # noqa: BLE001 — what was learned stays
        _quiet_error("ws_common:es_learn")


async def unhidden_for(hass: HomeAssistant, connection, value: Any, ctx: str | None = None) -> tuple[Any, bool]:
    """(value with this caller's stand-ins turned back, every one was known). As it came, and known, for an
    administrator or with the switch off. For a command that is not trimmed but takes what a trimmed screen
    shows (the radio Assign's receiver, Follow's Test link); the trimmed ones get it from their wrapper. `ctx`:
    the message field the value came from (a phone key's stand-in comes back as the key only in one for a key)."""
    if not trims_for(hass, connection):
        return _unhide_any(hass, value, ctx), True
    h = await _hidden_ready(hass)
    _refresh_safe_ids(hass, h)
    _refresh_keys(hass, h)
    return await _resolved(hass, h, value, ctx)


def _unhide_any(hass: HomeAssistant, value: Any, ctx: str | None = None) -> Any:
    """For a caller who is not trimmed: the stand-ins this house remembers turned back, the rest as sent. A page
    still showing stand-ins after the switch went off, or after its user was made an administrator, then never
    saves one (into followed_addrs, say). No real address or key has a `hidden-` stand-in's shape; a real
    PadSpan ID does share a `ps_` one, but only a remembered stand-in is turned back, so an administrator's real
    IDs go as sent."""
    h = hass.data.get(DOMAIN, {}).get(_DATA_HIDDEN)
    return value if h is None else _unhide(h, value, strict=False, ctx=ctx)[0]


async def hider_for(hass: HomeAssistant, connection):
    """For a trimmed caller, a function giving one string as they may see it (a link's device name: an address
    or a worked-out PadSpan ID as its stand-in); None for anyone else."""
    if not trims_for(hass, connection):
        return None
    h = await _hidden_ready(hass)
    _refresh_safe_ids(hass, h)
    _refresh_keys(hass, h)
    return lambda text: _hide_text(h, text)


def _hide_invalid(h: dict, err: vol.Invalid) -> None:
    """A schema error's own words (humanize_error reads msg, which is args[0], and error_message), each one of a
    MultipleInvalid's too. The value quoted after "Got" is the caller's own message."""
    if isinstance(err, vol.MultipleInvalid):
        for one in err.errors:
            _hide_invalid(h, one)
        return
    err.args = tuple(_hide_text(h, a, _TRIM_SENTENCE) if isinstance(a, str) else a for a in err.args)
    if isinstance(getattr(err, "_error_message", None), str):
        err._error_message = _hide_text(h, err._error_message, _TRIM_SENTENCE)


def _hidden_exception(h: dict, err: BaseException) -> BaseException:
    """The exception Home Assistant should answer with (async_response → async_handle_exception sends its text):
    its words hidden as a refusal's are. A HomeAssistantError keeps its text once it has been read (str() caches
    it), so it is replaced by a new one of its kind; a schema error is changed in place."""
    if isinstance(err, vol.Invalid):
        _hide_invalid(h, err)
        return err
    try:
        from homeassistant.exceptions import HomeAssistantError  # noqa: PLC0415
        # Home Assistant's own (and anything shaped like it: a translation key, a cached message), rebuilt as its
        # own kind. Any other exception Home Assistant answers as "Unknown error": it stays what it is.
        if isinstance(err, HomeAssistantError) or hasattr(err, "translation_key") or hasattr(err, "_message"):
            if type(err).__name__ == "Unauthorized":          # its words are Home Assistant's own, no device's
                return err
            text = _hide_text(h, str(err), _TRIM_SENTENCE)
            placeholders = getattr(err, "translation_placeholders", None)
            kw = {"translation_domain": getattr(err, "translation_domain", None),
                  "translation_key": getattr(err, "translation_key", None),
                  "translation_placeholders": _trim(h, placeholders) if isinstance(placeholders, dict) else None}
            makers = [lambda: type(err)(text, **kw), lambda: type(err)(text)]
            if isinstance(err, HomeAssistantError):
                makers.append(lambda: HomeAssistantError(text, **kw))
            for make in makers:
                try:
                    return make()
                except TypeError:
                    continue
        err.args = tuple(_hide_text(h, a, _TRIM_SENTENCE) if isinstance(a, str) else a for a in err.args)
    except Exception:  # noqa: BLE001 — an exception that will not be changed goes as it is
        _quiet_error("ws_common:es_hide_exception")
    return err


def trim_if_enhanced_security(func):
    """The way back for a command a trimmed caller sends stand-ins to: each stand-in in its message turned back into
    the real value before the handler sees it, and a message holding one this install never gave (or a raw value
    such a caller cannot have been sent) refused. What the answer may carry, and the words of a refusal or an
    exception, are the guard's (_KeyGuard, by member_answers.py), as for every command. Goes directly above the
    handler's `async def`, under @websocket_api.async_response."""
    @functools.wraps(func)
    async def _trimmed(hass: HomeAssistant, connection, msg) -> None:
        if not trims_for(hass, connection):
            await func(hass, connection, _unhide_any(hass, msg))
            return
        h = await _hidden_ready(hass)
        _refresh_safe_ids(hass, h)
        _refresh_keys(hass, h)
        msg, known = await _resolved(hass, h, msg)
        if not known:
            connection.send_error(msg["id"], "not_found", STALE_STAND_IN_MESSAGE)
            return
        await func(hass, connection, msg)
    _trimmed.enhanced_security_trimmed = True
    return _trimmed


# ── Phone keys: an administrator's alone ─────────────────────────────────────
# A phone's Bluetooth identity key (IRK) picks that phone out of every address it sends: whoever holds it can follow
# the phone wherever it goes. So no key goes to a Home Assistant user who is not an administrator: not in an answer,
# a refusal, an exception's words or a pushed update of any padspan_ha/* command, nor in an entity's attributes
# (entity_attributes.py) or a service's answer (keys_hidden_for_call), whatever Enhanced security says. Enhanced
# security hides more on top of it; an administrator's answers are exactly what they were. This is the one place that
# says what a key looks like (_key_spans, _key_norm):
#   (a) a key this house holds (its own saved ones, the resolver's from Home Assistant, the key reader's offers, and
#       every key its settings write as one: _refresh_keys), in any spelling the code uses: hex in either case, plain
#       or with ":", "-" or " " between its bytes, in either byte order or with its halves swapped, or base64
#       (standard or URL-safe, padded or not); anywhere in a string or a dict's key;
#   (b) anything written as a key: 32 hex digits (plain or with separators) or the base64 of 16 bytes right after
#       "irk:", "irk_" or "irk=" in any case (an object key, ESPresense's ble:IRK:, a tag id's padspan_irk_), held
#       here or not; and part of one there, 8 hex digits or more (a log line shortens a key to its first 30
#       characters, 26 of its 32 digits).
# A bare 32-hex string that is not one of this house's keys stays as it is: Home Assistant's device and entity ids
# look the same. Each key becomes the stand-in Enhanced security gives it (_hide, with this install's own secret):
# the same in every answer and after a restart, so a screen's lists still match up (the panel compares keys without
# case, and a key's stand-in is the same in either case), and one sent back is turned into the key again
# (keys_guarded), so a page that saves what it was given never loses a key.
# The search runs over the answer as Home Assistant has already made it JSON, at C speed: each byte read as its kind
# (bytes.translate), whole runs of hex digits or base64 characters found with bytes.find; only a run of a key's
# length is looked at more closely. (A regular expression over a big snapshot took about 15 times its JSON making.)
_KEY_MIN = 22                       # the shortest spelling of a key: base64 without its padding
_KEY_SHORTEST = 12                  # the shortest text the rule hides: "irk:" and 8 hex digits of one
# What every spelling the rule hides holds (32 hex digits, "irk:" and 8 of them, 22 base64 characters, or 16
# separated bytes): a string without any is passed over at once (an entity's attributes are looked at at every write).
_KEY_QUICK_RE = re.compile(r"[0-9A-Fa-f]{32}|(?i:irk)[:_=][0-9A-Fa-f]{8}|[A-Za-z0-9+/_-]{22}"
                           r"|(?:[0-9A-Fa-f]{2}[:\- ]){15}[0-9A-Fa-f]{2}")
_KEY_WRITTEN_AS = (b"irk:", b"irk_", b"irk=")


def _byte_kinds(groups: dict[bytes, bytes]) -> bytes:
    table = bytearray(b"." * 256)
    for chars, kind in groups.items():
        for c in chars:
            table[c] = kind[0]
    return bytes(table)


_HEX_KINDS = _byte_kinds({b"0123456789abcdefABCDEF": b"h", b":- ": b"s"})
_B64_KINDS = _byte_kinds({b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/-_": b"b", b"=": b"="})
_HEX_RUN, _HEX_SEPARATED, _B64_RUN = b"h" * 32, b"hhs" * 15 + b"hh", b"b" * 22
_NOT_HEX, _NOT_B64 = re.compile(rb"[^h]"), re.compile(rb"[^b]")
# A key written as one in a store (b): what _refresh_keys learns from them.
_KEY_WRITTEN_RE = re.compile(r"(?i)irk[:_=]([0-9a-f]{32})(?![0-9a-f])")
_KEYS_GUARD_TASK = "padspan_ha keys guard"
# Where a message names a device by its key: the fields a command takes a device's key in, the follow lists, and every
# setting keyed or listed by device (merge_guard.KEYED_SETTINGS, the one list of those), with all that is inside
# them. Only there does a key's stand-in come back as the key (_unhide).
_KEY_PLACES = frozenset({"key", "keys", "address", "addr", "device", "devices", "obj_key", "object_key",
                         "canonical_id", "ibeacon_key", "heights_set", "followed_addrs", "follow_add", "follow_remove",
                         "excluded_objects"}) | frozenset(KEYED_SETTINGS)
# A key's stand-in as a whole value: an object key with it ("irk:hidden-…", ESPresense's "ble:irk:hidden-…").
_KEY_WHOLE_RE = re.compile(r"(?i)(?:ble:)?irk:hidden-[0-9a-f]{12}")
KEY_TEXT_MESSAGE = "Only an administrator can send a phone's key"
_DATA_GUARDS = "_keys_guards"


def _key_norm(h: dict, raw: bytes | None, text: str, kind: str, written_as_key: bool) -> tuple[str, str] | None:
    """(what the stand-in is made from, its kind) when a spelling of 16 bytes (`raw`, as `text` writes them) is a
    phone's key, else None: one of this house's keys in any byte order (h["keys"]), or one written as a key. A key
    written as one: its hex as written in lower case, as Enhanced security always made an IRK's (the same stand-in
    in either case). Bare hex has stand-ins of its own, so one taken from "irk:" and sent back alone is never read as
    a key (_unhide's strict test); base64 is kept as written."""
    if raw is None or len(raw) != 16 or (raw not in (h.get("keys") or ()) and not written_as_key):
        return None
    if kind == "hex":
        return text.lower(), "hex" if written_as_key else "bare"
    return text, "b64"


def _key_spans(h: dict, b: bytes) -> list[tuple[int, int, str, str]]:
    """Where in `b` a phone's key is: [(start, end, what its stand-in is made from, its kind)], in order."""
    n = len(b)
    if n < _KEY_SHORTEST:
        return []
    out: list[tuple[int, int, str, str]] = []

    def take(i: int, j: int, raw: bytes | None, kind: str) -> None:
        found = _key_norm(h, raw, b[i:j].decode("ascii"), kind, b[max(0, i - 4):i].lower() in _KEY_WRITTEN_AS)
        if found is not None:
            out.append((i, j, *found))

    keys = h.get("keys") or frozenset()
    if h.get("keys_hex_of") is not keys:                # each key's hex, in every byte order, for the quick look
        h["keys_hex"], h["keys_hex_of"] = frozenset(raw.hex().encode() for raw in keys), keys
    keys_hex = h["keys_hex"]
    t = b.translate(_HEX_KINDS)
    at = 0
    while (i := t.find(_HEX_RUN, at)) >= 0:              # 32 hex digits and no more on either side
        m = _NOT_HEX.search(t, i + 32)
        j = m.start() if m else n
        if j == i + 32 and (b[i:j].lower() in keys_hex or b[max(0, i - 4):i].lower() in _KEY_WRITTEN_AS):
            take(i, j, bytes.fromhex(b[i:j].decode("ascii")), "hex")
        at = j
    at = 0
    while (i := t.find(_HEX_SEPARATED, at)) >= 0:        # bytes of hex with one separator between each
        # The whole row of two-digit groups in that spelling, then each 16 bytes of it: a key may follow a word
        # ending in two hex letters ("Saved aa bb ..."), or be part of a longer row.
        sep, start, end = b[i + 2:i + 3], i, i + 47
        if b[i + 2:end:3] != sep * 15:                     # separators of two kinds: look again from the next group
            at = i + 3
            continue
        while start >= 3 and b[start - 1:start] == sep and t[start - 3:start - 1] == b"hh" and (start == 3 or t[start - 4] != 0x68):
            start -= 3
        while b[end:end + 1] == sep and t[end + 1:end + 3] == b"hh" and (end + 3 >= n or t[end + 3] != 0x68):
            end += 3
        if (start == 0 or t[start - 1] != 0x68) and (end == n or t[end] != 0x68) and b[start + 2:end:3] == sep * ((end - start - 2) // 3):
            text = sep.decode("ascii")
            for w in range(start, end - 46, 3):
                take(w, w + 47, bytes.fromhex(b[w:w + 47].decode("ascii").replace(text, "")), "hex")
        at = end
    low = b.lower()
    for w in _KEY_WRITTEN_AS:                          # part of a key written as one ("irk:" and 8 to 31 hex digits)
        at = 0
        while (p := low.find(w, at)) >= 0:
            i = p + 4
            m = _NOT_HEX.search(t, i)
            j = m.start() if m else n
            if 8 <= j - i < 32:
                out.append((i, j, b[i:j].decode("ascii").lower(), "hex"))
            at = i
    if h.get("keys") or any(w in low for w in _KEY_WRITTEN_AS):
        k = b.translate(_B64_KINDS)
        at = 0
        while (i := k.find(_B64_RUN, at)) >= 0:            # 22 base64 characters, then its padding or nothing
            m = _NOT_B64.search(k, i + 22)
            j = m.start() if m else n
            at = j
            if j != i + 22 or b[j - 1:j] not in (b"A", b"Q", b"g", b"w"):
                continue
            pad = 2 if k[j:j + 2] == b"==" else 0
            if k[j + pad:j + pad + 1] in (b"=", b"b") or (b"+" in b[i:j] or b"/" in b[i:j]) and (b"-" in b[i:j] or b"_" in b[i:j]):
                continue
            try:
                raw = base64.b64decode(b[i:j] + b"==", altchars=b"-_" if b"-" in b[i:j] or b"_" in b[i:j] else None,
                                       validate=True)
            except ValueError:
                raw = None
            take(i, j + pad, raw, "b64")
    out.sort()
    return out


def _hide_keys_bytes(h: dict, b: bytes, mint: bool = True, used: list | None = None) -> bytes:
    """`b` with every phone key in it as its stand-in (a key is ASCII, and so is its stand-in); `b` itself when it
    holds none. A message Home Assistant has already made JSON goes through here as it is. `used` collects what each
    stand-in was made from (_hide_text's memory)."""
    spans = _key_spans(h, b)
    if not spans:
        return b
    parts, at = [], 0
    for i, j, norm, kind in spans:
        if i < at:
            continue
        if used is not None:
            used.append((norm, kind))
        tok = _hide(h, norm, kind, mint)
        if mint:
            _key_token(h, tok)                 # a key's stand-in: _unhide turns it back by place only
        parts += (b[at:i], tok.encode("ascii"))
        at = j
    parts.append(b[at:])
    return b"".join(parts)


_KEY_TOKENS_MAX = 5000         # stand-ins of keys this house does not hold (and of parts of keys) kept at most


def _key_token(h: dict, tok: str) -> None:
    """A stand-in made for a key that is not one of this house's own, kept as a key's (_is_key_token). At most
    _KEY_TOKENS_MAX, the least recently made going first, and with it its way back (h["back"]): a stand-in no longer
    known as a key's can then never come back as anything, so a caller sending parts of keys only pushes out their
    own. The house's own keys' stand-ins are kept apart, always (h["house_tokens"], _refresh_keys)."""
    low = tok.lower()
    if low in h.get("house_tokens", ()):
        return
    kept = h.get("key_tokens")
    if not isinstance(kept, OrderedDict):
        kept = h["key_tokens"] = OrderedDict((t, None) for t in (kept or ()))
    kept[low] = None
    kept.move_to_end(low)
    while len(kept) > _KEY_TOKENS_MAX:
        gone, _ = kept.popitem(last=False)
        h["back"].pop(gone, None)


def _is_key_token(h: dict, tok: str) -> bool:
    low = tok.lower()
    return low in h.get("house_tokens", ()) or low in (h.get("key_tokens") or ())


def _hide_keys(h: dict, s: str, mint: bool = True, used: list | None = None) -> str:
    """_hide_keys_bytes for a string."""
    if len(s) < _KEY_SHORTEST or not _KEY_QUICK_RE.search(s):
        return s
    b = s.encode("utf-8", "surrogatepass")
    out = _hide_keys_bytes(h, b, mint, used)
    return s if out is b else out.decode("utf-8", "surrogatepass")


def _keys_in(h: dict, s: str) -> bool:
    """Whether _hide_keys would change `s` (worked out without making or remembering a stand-in)."""
    return len(s) >= _KEY_SHORTEST and bool(_KEY_QUICK_RE.search(s)) and bool(_key_spans(h, s.encode("utf-8", "surrogatepass")))


def _keys_hidden(h: dict, value: Any) -> Any:
    """`value` with every phone key in it as its stand-in: in strings (a dict's keys too), and in bytes or text
    Home Assistant has already made JSON. The same object wherever there was none, so nothing else changes."""
    if isinstance(value, str):
        return _hide_keys(h, value) if len(value) >= _KEY_SHORTEST else value
    if isinstance(value, (bytes, bytearray)):
        return _hide_keys_bytes(h, bytes(value))
    if isinstance(value, dict):
        changed = None
        for i, (k, v) in enumerate(value.items()):
            nk = _hide_keys(h, k) if isinstance(k, str) else k
            nv = _keys_hidden(h, v)
            if changed is None:
                if nk is k and nv is v:
                    continue
                changed = list(value.items())[:i]
            changed.append((nk, nv))
        return value if changed is None else dict(changed)
    if isinstance(value, (list, tuple)):
        changed = None
        for i, v in enumerate(value):
            nv = _keys_hidden(h, v)
            if changed is None:
                if nv is v:
                    continue
                changed = list(value[:i])
            changed.append(nv)
        return value if changed is None else (changed if isinstance(value, list) else tuple(changed))
    if isinstance(value, (set, frozenset)):
        out = [_keys_hidden(h, v) for v in value]
        return value if all(a is b for a, b in zip(out, value)) else type(value)(out)
    return value


def _key_orders(raw: bytes) -> tuple[bytes, ...]:
    """A key in every byte order the resolver tries (private_ble_resolver._address_matches_irk)."""
    swap = raw[8:] + raw[:8]
    return raw, raw[::-1], swap, swap[::-1]


def _written_keys(value: Any, out: set[bytes]) -> None:
    """Every key a store's data writes as one (_KEY_WRITTEN_RE), in its strings and its dicts' keys."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            if len(v) >= 36:
                out.update(bytes.fromhex(m.group(1)) for m in _KEY_WRITTEN_RE.finditer(v))
        elif isinstance(v, dict):
            stack.extend(v.keys())
            stack.extend(v.values())
        elif isinstance(v, (list, tuple, set, frozenset)):
            stack.extend(v)


def _key_sources(hass: HomeAssistant) -> tuple[Any, Any, tuple]:
    """What _held_keys and _store_keys read, as it is now (the settings' dict, the resolver's list, the key
    reader's offers): each a new object, or new offers, once something in it changed. Asked at every entity's
    write, so it reads three things and no more."""
    dom = hass.data.get(DOMAIN, {}) if isinstance(getattr(hass, "data", None), dict) else {}
    if not dom:
        return None, None, ()
    if not _KEY_SOURCE_FNS:
        from .private_ble_resolver import resolver_held  # noqa: PLC0415
        from .ws_key_reader import DATA_KEY_READER  # noqa: PLC0415
        _KEY_SOURCE_FNS.extend((resolver_held, DATA_KEY_READER))
    resolver_held, data_key_reader = _KEY_SOURCE_FNS
    res = resolver_held(hass)
    kr = dom.get(data_key_reader)
    offers = kr.get("offers") if isinstance(kr, dict) else None
    return (getattr(dom.get(DATA_SETTINGS), "data", None), getattr(res, "_devices", None),
            tuple(offers) if isinstance(offers, dict) else ())


_KEY_SOURCE_FNS: list = []


def _held_keys(hass: HomeAssistant) -> set[bytes]:
    """The keys PadSpan holds as keys: its own saved ones (settings.irk_devices), the resolver's (every source it
    reads: Home Assistant's Private BLE Device, the system's bonds, the Companion App, PadSpan's own) and the key
    reader's offers."""
    from .private_ble_resolver import _parse_irk, resolver_held  # noqa: PLC0415
    from .ws_key_reader import DATA_KEY_READER  # noqa: PLC0415
    dom = hass.data.get(DOMAIN, {}) if isinstance(getattr(hass, "data", None), dict) else {}
    out: set[bytes] = set()
    data = getattr(dom.get(DATA_SETTINGS), "data", None)
    for d in (data.get("irk_devices") or []) if isinstance(data, dict) else ():
        raw = _parse_irk(d.get("irk_hex")) if isinstance(d, dict) else None
        if raw:
            out.add(raw)
    res = resolver_held(hass) if dom else None
    if res is not None:
        out.update(bytes(k) for k in res.key_bytes() if len(k) == 16)
    kr = dom.get(DATA_KEY_READER)
    for rec in ((kr.get("offers") or {}) if isinstance(kr, dict) else {}).values():
        raw = rec.get("irk") if isinstance(rec, dict) else None
        if isinstance(raw, (bytes, bytearray)) and len(raw) == 16:
            out.add(bytes(raw))
    return out


def _store_keys(hass: HomeAssistant) -> set[bytes]:
    """The keys the settings write as keys: followed, who carries what, every setting by device, a key waiting for
    its person. (Every other store writes a key only as an object key, "irk:<hex>", which (b) hides wherever it is.)"""
    dom = hass.data.get(DOMAIN, {}) if isinstance(getattr(hass, "data", None), dict) else {}
    data = getattr(dom.get(DATA_SETTINGS), "data", None)
    mine: set[bytes] = set()
    if isinstance(data, dict):
        _written_keys(data, mine)
    return mine


def _refresh_keys(hass: HomeAssistant, h: dict) -> None:
    """This house's phone keys into h["keys"], each in every byte order, for _key_norm: the ones it holds and the
    ones its settings write, read again only once one of their sources changed (_key_sources; every command and
    every entity's write ask). A key known once stays known until the restart: a log line or an open page may still
    hold it after it was removed. Each one's stand-in is made once, ready for the way back (keys_guarded)."""
    try:
        sources = _key_sources(hass)
        kept = h.get("keys_sources")
        if kept is not None and kept[0] is sources[0] and kept[1] is sources[1] and kept[2] == sources[2]:
            return
        found = _held_keys(hass) | _store_keys(hass)
        h["keys_sources"] = sources
    except Exception:  # noqa: BLE001 — the keys known so far still count, and (b) holds without any
        _quiet_error("ws_common:keys_refresh")
        return
    ever = h.setdefault("keys_ever", set())
    if found - ever:
        ever |= found
        h["keys"] = frozenset(o for raw in ever for o in _key_orders(raw))
        h["text"].clear()             # what was remembered as hidden was hidden without them
        h["house_tokens"] = frozenset(_hide(h, raw.hex(), "hex").lower() for raw in h["keys"])


def _is_admin(connection) -> bool:
    user = getattr(connection, "user", None)
    return user is not None and getattr(user, "is_admin", False) is True


def _member_message(h: dict, msg: dict, trimmed: bool) -> dict | str | None:
    """A message from someone who is not an administrator, as its command may have it: the key stand-ins in it
    turned back by place (_unhide); itself when Enhanced security trims this caller (its own way back does that,
    refusing what this caller cannot have been given). "key" when it holds a key they typed outside a place for one
    (refused). None while a stand-in in it is not one this install remembers (the search, then a refusal: kept as it
    is, a stand-in would be saved where the real value was)."""
    out, known, forged = _unhide(h, msg, strict=False, member=True)
    if forged:
        return "key"
    if not known:
        return None
    return msg if trimmed else out


def _guard_for(hass: HomeAssistant, connection, h: dict) -> "_KeyGuard":
    """The one guard of a caller's connection, the same for every command on it: a command that knows its caller by
    the connection (a screen's own entry, a subscription's key) finds it again. Let go when the connection closes
    (Home Assistant calls each of a connection's subscriptions then)."""
    guards = hass.data.setdefault(DOMAIN, {}).setdefault(_DATA_GUARDS, {})
    kept = guards.get(id(connection))
    if kept is not None and kept[0] is connection:
        kept[1]._h = h
        return kept[1]
    stats = _key_stats(hass)
    guard = _KeyGuard(connection, h, stats, hass)
    guards[id(connection)] = (connection, guard)
    user_id = getattr(getattr(connection, "user", None), "id", None)
    if user_id:                                    # once per connection: who opened PadSpan, as a hash only
        stats["members"].add(hashlib.sha256(f"padspan-member:{user_id}".encode()).hexdigest()[:16])
    subs = getattr(connection, "subscriptions", None)
    if isinstance(subs, dict):
        subs[(_DATA_GUARDS, id(connection))] = lambda: guards.pop(id(connection), None)
    return guard


# The phone-key rule's own counts since this start (phone_keys_stats): whole numbers, and a set of hashed user ids
# kept in memory only.
_DATA_KEY_STATS = "_phone_keys_stats"


def _key_stats(hass: HomeAssistant) -> dict:
    dom = hass.data.setdefault(DOMAIN, {}) if isinstance(getattr(hass, "data", None), dict) else {}
    return dom.setdefault(_DATA_KEY_STATS, {"phone_tags_removed": 0, "phone_tag_waiting": 0, "keys_hidden_member": 0,
                                            "keys_member_refused": 0, "members": set()})


def phone_keys_stats(hass: HomeAssistant) -> dict[str, int]:
    """What the phone-key rule did since this start, as whole numbers for the opt-in usage report (no id, no name, no
    room):
      phone_tags_removed   PadSpan's old padspan_irk_ / padspan_ble_irk_ tags taken out of Home Assistant's tag list
                           (tag_integration.remove_key_tags)
      phone_tag_waiting    automations and scripts naming an old phone tag id now (the Repairs notice shows while
                           more than 0; tag_integration.check_old_tag_ids)
      keys_hidden_member   answers and updates to someone who is not an administrator in which a key was hidden
      keys_member_refused  messages from someone who is not an administrator refused for a key they typed or a
                           stand-in this install never made
      panel_members        Home Assistant users who are not administrators whose screen sent PadSpan anything (each
                           counted once, by a hash of their user id kept in memory, never sent)"""
    st = _key_stats(hass)
    return {"phone_tags_removed": int(st["phone_tags_removed"]), "phone_tag_waiting": int(st["phone_tag_waiting"]),
            "keys_hidden_member": int(st["keys_hidden_member"]), "keys_member_refused": int(st["keys_member_refused"]),
            "panel_members": len(st["members"])}


class _GuardSender:
    """The self Home Assistant's send_result, send_event, send_error and async_handle_exception are run with for the
    guard (_KeyGuard._sent_through_me): only what those four use in every Home Assistant from 2024.8.0 to 2026.12.3
    (each one's connection.py read): send_message, which is the guard's, and the connection's logger and
    get_description (for the log line an exception writes). Any other name is an AttributeError, so a later Home
    Assistant whose method sent some other way (its own self._send_message, say) fails closed: that message is not
    sent at all, rather than sent without its keys hidden. A command's handler still gets the guard itself, which
    hands it everything of the connection (its user, subscriptions, context)."""

    __slots__ = ("send_message", "logger", "get_description")

    def __init__(self, guard: "_KeyGuard", connection) -> None:
        self.send_message = guard.send_message
        for name in ("logger", "get_description"):
            try:
                setattr(self, name, getattr(connection, name))
            except AttributeError:
                pass                                # left unset: reading it fails as any other name does


class _KeyGuard:
    """The caller's connection for one command, for someone who is not an administrator: every message that goes
    out through it (an answer, a refusal, an exception's words, a pushed update, now or later) goes with each phone
    key as its stand-in. Home Assistant's own methods make each message with a stand-in of the guard as their self
    (_GuardSender), so what they hand to self.send_message comes here; nothing of Home Assistant's connection is ever
    replaced.

    With Enhanced security on (trims_for), this is also the one place every answer and update leaves for such a
    caller: each goes as its command's declaration in member_answers.py lets it (member_view), the command known by
    the message it answers (`called`). A command with no declaration answers with Enhanced security's refusal, and
    an update with none is not sent. A refusal's and an exception's words go through the second net."""

    def __init__(self, connection, h: dict, stats: dict | None = None, hass: HomeAssistant | None = None) -> None:
        self._conn, self._h, self._hass = connection, h, hass
        self._stats = stats if stats is not None else {"keys_hidden_member": 0}
        # What the guard keeps of a call: its command ("padspan_ha/…") by message id until its answer goes, whatever
        # the switch (_done); a subscription's, under the same id, only while it is open (_subs), so its updates go by
        # its declaration if the switch is turned on meanwhile. Nothing else outlives an answer.
        self._calls: dict = {}
        self._subs: dict = {}
        self._build: tuple | None = None
        self._shaped = False            # a message made from an answer member_view already gave

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def called(self, msg: dict) -> None:
        """A command is run for this caller: its answers and updates, under this message's id, go by its declaration."""
        open_ = getattr(self._conn, "subscriptions", None) or {}
        for gone in [i for i in self._subs if i not in open_]:      # closed since (Home Assistant's unsubscribe)
            del self._subs[gone]
        self._calls[msg.get("id")] = msg.get("type")

    def _trimmed(self) -> bool:
        return self._hass is not None and trims_for(self._hass, self._conn)

    def _for_member(self, msg_id, payload) -> tuple[bool, Any]:
        """(it may go, as it may go) for a trimmed caller: by its command's declaration, or not at all."""
        from .member_answers import declaration  # noqa: PLC0415
        decl = declaration(self._calls.get(msg_id) or self._subs.get(msg_id))
        if decl is None:
            return False, None
        return True, member_view(self._h, decl, payload)

    def _done(self, msg_id) -> None:
        # An answer ends a command's call, switch on or off; a subscription's updates follow under the same id while
        # it is open.
        command = self._calls.pop(msg_id, None)
        if command is not None and msg_id in (getattr(self._conn, "subscriptions", None) or {}):
            self._subs[msg_id] = command

    def trim_same_build(self, build: Any, *variant: Any) -> None:
        """The answer about to be sent is made from this snapshot build: every trimmed screen polling the same build
        gets the one copy member_view made of it (ws_live_snapshot)."""
        self._build = (build, variant)

    def send_message(self, message) -> None:
        if not self._shaped and self._trimmed():
            message = self._shaped_message(message)
            if message is None:
                return
        hidden = _keys_hidden(self._h, message)
        if hidden is not message:                  # a key was hidden: _keys_hidden gives the same object otherwise
            self._stats["keys_hidden_member"] += 1
        self._conn.send_message(hidden)

    def _shaped_message(self, message) -> Any:
        """A message a command sent itself (a subscription's update, made with Home Assistant's event_message), as
        its declaration lets it go: None when it may not go at all. Home Assistant's messages are a dict, or that
        dict already as JSON."""
        parsed = message
        if isinstance(message, (bytes, bytearray, str)):
            import json  # noqa: PLC0415
            try:
                parsed = json.loads(message)
            except ValueError:
                return None
        if not isinstance(parsed, dict):
            return None
        kind = parsed.get("type")
        field = "event" if kind == "event" else "result" if kind == "result" else None
        if field is None:
            return message if kind == "pong" else None
        if field == "result" and not parsed.get("success", True):
            return {**parsed, "error": _trim(self._h, parsed.get("error"))}
        ok, out = self._for_member(parsed.get("id"), parsed.get(field))
        return {**parsed, field: out} if ok else None

    def _shaped_send(self, name: str, *args, **kwargs) -> None:
        self._shaped = True
        try:
            self._sent_through_me(name, *args, **kwargs)
        finally:
            self._shaped = False

    def _sent_through_me(self, name: str, *args, **kwargs) -> None:
        # Home Assistant's own method (its message, codes, words and logging), run with _GuardSender as its self:
        # what it hands to self.send_message comes to the guard's, which hides each key and sends it on through the
        # connection's own send_message. Nothing is assigned on the connection: in Home Assistant 2026.11 and later
        # ActiveConnection is slotted with send_message a method, read-only on the instance, and replacing it there
        # (as this did until 2026-12-25) failed every member's answer on the owner's 2026.12.2. Not the guard itself
        # as self: its __getattr__ would hand Home Assistant's method anything of the connection, its private
        # sender too, and a message sent through that would go out with its keys.
        getattr(type(self._conn), name)(_GuardSender(self, self._conn), *args, **kwargs)

    def send_result(self, msg_id, result=None) -> None:
        build, self._build = self._build, None
        if not self._trimmed():
            self._done(msg_id)
            self._sent_through_me("send_result", msg_id, result)
            return
        from .telemetry import bump  # noqa: PLC0415
        bump(self._hass, "nonadmin_trimmed")
        # One slot per kind of snapshot copy (slim and full), each the latest build's.
        kept = self._h["builds"].get(build[1]) if build is not None else None
        if kept is not None and kept[0] is build[0]:
            ok, out = True, kept[1]
            # How old the build is now (ws_live_snapshot's built_s_ago) is this answer's own, never the kept
            # copy's: a calibration capture ages its readings by it (#118). A number: it names nothing.
            if isinstance(result, dict) and "built_s_ago" in result and isinstance(out, dict):
                out = {**out, "built_s_ago": result["built_s_ago"]}
        else:
            ok, out = self._for_member(msg_id, result)
            if ok and build is not None:
                self._h["builds"][build[1]] = (build[0], out)
        self._done(msg_id)
        if not ok:
            self.send_error(msg_id, ENHANCED_SECURITY_CODE, ENHANCED_SECURITY_MESSAGE)
            return
        self._shaped_send("send_result", msg_id, out)

    def send_event(self, msg_id, event=None) -> None:
        if not self._trimmed():
            self._sent_through_me("send_event", msg_id, event)
            return
        ok, out = self._for_member(msg_id, event)
        if ok:
            self._shaped_send("send_event", msg_id, out)

    def send_error(self, msg_id, code, message, *args, **kwargs) -> None:
        """A refusal's words can name a device (an exception's text): for a trimmed caller, through the second net."""
        self._done(msg_id)
        if self._trimmed():
            if isinstance(kwargs.get("translation_placeholders"), dict):
                kwargs["translation_placeholders"] = _trim(self._h, kwargs["translation_placeholders"])
            if isinstance(message, str):
                message = _hide_text(self._h, message, _TRIM_SENTENCE)
            self._shaped_send("send_error", msg_id, code, message, *args, **kwargs)
            return
        self._sent_through_me("send_error", msg_id, code, message, *args, **kwargs)

    def async_handle_exception(self, msg, err) -> None:
        """Home Assistant answers an exception that escapes a handler with its text: for a trimmed caller, hidden
        first, as a refusal's words are."""
        if isinstance(msg, dict):
            self._done(msg.get("id"))
        if self._trimmed():
            self._shaped_send("async_handle_exception", msg, _hidden_exception(self._h, err))
            return
        self._sent_through_me("async_handle_exception", msg, err)


def _guarded_run(hass: HomeAssistant, handler, connection, msg: dict, h: dict) -> None:
    guard = _guard_for(hass, connection, h)
    guard.called(msg)
    if trims_for(hass, connection):
        _refresh_safe_ids(hass, h)
    try:
        handler(hass, guard, msg)
    except Exception as err:  # noqa: BLE001 — answered as Home Assistant answers it (async_handle), through the guard
        guard.async_handle_exception(msg, err)


def _guarded_go(hass: HomeAssistant, handler, connection, msg: dict, h: dict, verdict) -> None:
    if isinstance(verdict, dict):
        _guarded_run(hass, handler, connection, verdict, h)
        return
    _key_stats(hass)["keys_member_refused"] += 1
    if verdict == "key":
        connection.send_error(msg["id"], "unauthorized", KEY_TEXT_MESSAGE)
    else:
        connection.send_error(msg["id"], "not_found", STALE_STAND_IN_MESSAGE)


async def _guarded_later(hass: HomeAssistant, handler, connection, msg: dict) -> None:
    try:
        h = await _hidden_ready(hass)
        _refresh_keys(hass, h)
        trimmed = trims_for(hass, connection)
        verdict = _member_message(h, msg, trimmed)
        if verdict is None:
            await _learn(hass, h)                  # a stand-in not remembered: the search, once
            verdict = _member_message(h, msg, trimmed) or "stale"
    except Exception:  # noqa: BLE001 — never an answer that was not hidden; never no answer
        _quiet_error("ws_common:keys_guard")
        connection.async_handle_exception(msg, RuntimeError())      # Home Assistant's own "Unknown error"
        return
    _guarded_go(hass, handler, connection, msg, h, verdict)


def keys_guarded(handler):
    """A padspan_ha/* command's handler as Home Assistant runs it (guard_every_command): for an administrator, the
    handler itself with the caller's own connection and message. For anyone else it is given its connection's guard,
    which hides every phone key in what goes out (_KeyGuard), and a message with the key stand-ins in it turned back
    where a device is named by its key (_member_message), so a page that sends back what it was shown (Follow, a key
    in a saved list) saves the key, and no text they write (a label, a name, a message) can carry one: there a
    stand-in stays the stand-in, and a key they typed is refused. With Enhanced security on, the turning back is
    Enhanced security's own (trim_if_enhanced_security, unhidden_for), which refuses what a caller cannot have been
    given."""
    if getattr(handler, "keys_guarded", False):
        return handler

    @functools.wraps(handler)
    def guarded(hass: HomeAssistant, connection, msg) -> None:
        if _is_admin(connection):
            handler(hass, connection, msg)
            return
        h = hass.data.get(DOMAIN, {}).get(_DATA_HIDDEN)
        if h is not None:                          # decided at once unless a stand-in needs the search
            _refresh_keys(hass, h)
            verdict = _member_message(h, msg, trims_for(hass, connection))
            if verdict is not None:
                _guarded_go(hass, handler, connection, msg, h, verdict)
                return
        hass.async_create_background_task(_guarded_later(hass, handler, connection, msg), _KEYS_GUARD_TASK,
                                          eager_start=True)
    guarded.keys_guarded = True
    return callback(guarded)


@callback
def guard_every_command(hass: HomeAssistant) -> None:
    """Every padspan_ha/* command registered so far, registered again behind keys_guarded, with its own schema: the
    last step of websocket.async_register_websockets, so it holds for each command however it was registered."""
    handlers = hass.data.get(websocket_api.DOMAIN)
    for command, (handler, schema) in list((handlers or {}).items()):
        if isinstance(command, str) and command.startswith(f"{DOMAIN}/") and not getattr(handler, "keys_guarded", False):
            websocket_api.async_register_command(hass, command, keys_guarded(handler), schema)


def key_in(hass: HomeAssistant, text: str) -> bool:
    """Whether the phone-key rule finds a key in `text` (this house's, or one written as a key): nothing is made or
    remembered."""
    dom = hass.data.get(DOMAIN, {}) if isinstance(getattr(hass, "data", None), dict) else {}
    h = dom.get(_DATA_HIDDEN) or _EARLY_HIDDEN
    _refresh_keys(hass, h)
    return _keys_in(h, str(text))


def keys_hidden_everywhere(hass: HomeAssistant, value: Any) -> Any:
    """`value` with every phone key in it as its stand-in, for what everyone signed in can read whoever they are: an
    entity's attributes (entity_attributes.shown_to_everyone). Before this install's secret is read (it is read
    before anything is set up), with a secret of this run's own."""
    dom = hass.data.get(DOMAIN, {}) if isinstance(getattr(hass, "data", None), dict) else {}
    h = dom.get(_DATA_HIDDEN)
    if h is None:
        h = _EARLY_HIDDEN
    _refresh_keys(hass, h)
    return _keys_hidden(h, value)


_EARLY_HIDDEN: dict = {"salt": os.urandom(32), "fwd": OrderedDict(), "back": OrderedDict(), "text": OrderedDict(),
                       "safe": frozenset(), "builds": {}, "learned_at": None, "learned_build": None,
                       "keys": frozenset()}


async def keys_hidden_for_call(hass: HomeAssistant, call, value: Any) -> Any:
    """A Home Assistant service's answer (padspan_ha.*) as its caller may have it: as it is for an administrator and
    for a call with no user (an automation, a script, Home Assistant itself), else with every phone key in it as its
    stand-in."""
    user_id = getattr(getattr(call, "context", None), "user_id", None)
    if not user_id:
        return value
    user = await hass.auth.async_get_user(user_id)
    if user is not None and getattr(user, "is_admin", False) is True:
        return value
    h = await _hidden_ready(hass)
    _refresh_keys(hass, h)
    return _keys_hidden(h, value)


# Days a lapsed or unverifiable licence keeps working. Covers a house that is
# simply offline, a card that failed on renewal day, and the gap between a
# renewal and the next daily revalidation — none of which should cost someone
# access to a feature they paid for.
PRO_GRACE_DAYS = 14


def _pro_expiry_state(hass: HomeAssistant) -> dict[str, Any]:
    """Licence state without the secret: {has_key, active, expires, days_left, stops_at}.

    `active` is the single source of truth for every Pro gate, and it stays
    True through PRO_GRACE_DAYS past expiry. An unparseable or absent expiry
    is treated as NOT expiring: older activations pre-date the expiry field,
    and a date we cannot read is not evidence that someone stopped paying.
    `ends_at` is the expiry read as UTC ISO, and `stops_at` the moment the
    features stop, the expiry plus PRO_GRACE_DAYS ("" when there is no key or
    no readable expiry): `active` turns False there.
    """
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        return {"has_key": False, "active": False, "expires": "", "days_left": None, "ends_at": "", "stops_at": ""}
    from datetime import datetime as _dt, timezone as _tzinfo  # noqa: PLC0415

    has_key = bool(str(st.data.get("forensics_license_key") or "").strip())
    expires = str(st.data.get("forensics_license_expires") or "").strip()
    days_left: int | None = None
    ends_at = stops_at = ""
    active = has_key
    if has_key and expires:
        # Parsed with the stdlib, not dt_util: the expiry is an ISO string
        # produced by our own licence server, and this way the rule that
        # decides whether a customer keeps access has no dependency that can
        # be stubbed, patched or mocked into answering differently.
        try:
            exp = _dt.fromisoformat(expires.replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=_tzinfo.utc)
            from datetime import timedelta as _td  # noqa: PLC0415
            left = exp - _dt.now(_tzinfo.utc)
            days_left = left.days
            # .days rounds down, so comparing it cut the grace to 13 days.
            active = left > -_td(days=PRO_GRACE_DAYS)
            try:
                stops_at = (exp + _td(days=PRO_GRACE_DAYS)).astimezone(_tzinfo.utc).isoformat()
                ends_at = exp.astimezone(_tzinfo.utc).isoformat()
            except OverflowError:
                stops_at = ""     # a date at the end of the calendar: it never stops
        except Exception:
            _quiet_error("ws_common:pro_expiry_state")
            days_left = None      # unreadable date → treat as non-expiring
    return {"has_key": has_key, "active": active, "expires": expires, "days_left": days_left, "ends_at": ends_at,
            "stops_at": stops_at}


def _padspan_pro_active(hass: HomeAssistant) -> bool:
    """True when this install runs at the `pro` tier (key active, tier pro).

    Lighting features gate at `bright` — see _tier_at_least — because a
    Bright Pro key unlocks them and a Pro key is a superset. One ladder, one
    comparison. A feature an add-on also unlocks (Forensics recording, Locate,
    ...) asks licence.addon_allowed / hass_addon_allowed instead, which says
    yes to Pro too.

    Soft degrade by design: these gates govern paid EDITING and recording
    only. Data a user already created stays readable and exportable when a
    licence lapses — losing access to your own recorded history because a
    card expired is not something this product does.
    """
    return _tier_at_least(hass, "pro")


def _tier_at_least(hass: HomeAssistant, want: str) -> bool:
    """The one gate: does the effective tier reach `want`? (licence.py)"""
    from .licence import hass_tier_at_least  # noqa: PLC0415
    return hass_tier_at_least(hass, want)


def _is_rpa_addr(address: str) -> bool:
    """Return True if a BLE address is a Resolvable Private Address (rotating MAC).

    CAUTION: this MSB heuristic is only meaningful for addresses that are
    actually of the *random* type.  HA's snapshot does not expose the HCI
    address-type bit, so any PUBLIC IEEE-assigned MAC whose OUI starts with
    0x40-0x7F (~25% of vendor space, e.g. 48:87:2D = Shen Zhen Da Xia "DX"
    beacons) false-positives here.  Callers must not treat a True result as
    proof of rotation on its own — see the named-device exemption in the
    objects build and the same-OUI guard in the iBeacon split.
    """
    try:
        msb = int(address.upper().split(":")[0], 16)
        return (msb & 0xC0) == 0x40
    except Exception:
        _quiet_error("ws_common:is_rpa_addr")
        return False


# iBeacon UUIDs that ship as factory defaults on cheap beacon hardware.
# Beacons sold in multi-packs all broadcast the same uuid:major:minor out of
# the box, so these UUIDs must never be trusted as a unique device identity —
# the simultaneous-MAC split below always separates them per MAC.
_DEFAULT_IBEACON_UUIDS = frozenset({
    "e2c56db5-dffb-48d2-b060-d0f5a71096e0",  # AprilBrother / textbook demo UUID (DX CP27 and many clones)
    "fda50693-a4e2-4fb1-afcf-c6eb07647825",  # common Chinese default (HM-10 clones, iTag)
    "b9407f30-f5f8-466e-aff9-25556b57fe6d",  # Estimote factory default
    "f7826da6-4fa2-4e98-8024-bc5b71e0893e",  # Kontakt.io factory default
    "74278bda-b644-4520-8f0c-720eaf059935",  # Glimworm / generic example UUID
})


_SNAPSHOT_CACHE_TTL_S = 2.0


_DATA_SNAPSHOT_CACHE = "snapshot_cache"


# The build running now, a task every caller waits for (snapshot_builder._live_snapshot).
_DATA_SNAPSHOT_BUILD = "snapshot_build"
# The last build to finish, kept or not: (time.monotonic() then, its snapshot, how long it took in seconds), for the
# answer's built_s_ago and build_s (snapshot_builder.ws_live_snapshot).
_DATA_SNAPSHOT_BUILT = "snapshot_built"
# A new object each time the cache is dropped: a build that was running then
# read the house from before, and is not kept (snapshot_builder._live_snapshot).
_DATA_SNAPSHOT_CACHE_GEN = "snapshot_cache_gen"


def _invalidate_snapshot_cache(hass: HomeAssistant) -> None:
    """Drop the cached live snapshot so the next fetch rebuilds.

    Called by mutating handlers whose effect the panel re-reads immediately
    (labels, radio areas, settings) — without this, a rename could appear to
    do nothing until the cache TTL expires. A build running meanwhile is not
    kept either: it may have read the house before the change.
    """
    dom = hass.data.get(DOMAIN, {})
    dom.pop(_DATA_SNAPSHOT_CACHE, None)
    dom[_DATA_SNAPSHOT_CACHE_GEN] = object()


_ALL_STORE_KEYS = [
    SETTINGS_STORE_KEY,
    CALIBRATION_STORE_KEY,
    ADAPTIVE_STORE_KEY,
    OBJECT_STORE_KEY,
    MAPS_STORE_KEY,
    MODEL_STORE_KEY,
    FABRIC_STORE_KEY,
    ALERTS_STORE_KEY,
    MOVEMENT_STORE_KEY,
    TRACEBACK_STORE_KEY,
    OBJECT_HISTORY_STORE_KEY,
    WLED_LOOKS_STORE_KEY,
    HOUSE3D_STORE_KEY,
    LOST_AND_FOUND_STORE_KEY,
    SUBZONES_STORE_KEY,
    PLAN_AI_STORE_KEY,
    LOCATION_TRUTH_STORE_KEY,
    SCAN_HISTORY_STORE_KEY,
    SHARED_BEACONS_STORE_KEY,
    "padspan_ha.vacuum",          # vacuum_import.VACUUM_STORE_KEY: the robot link, walker and review pile
    KEY_READER_PENDING_STORE_KEY,
]


# Maps HA Storage file keys → in-memory hass.data[DOMAIN] keys.
# Used by both backup (read live data) and restore (hot-patch in-memory stores).
_DATA_KEY_MAP = {
    SETTINGS_STORE_KEY: DATA_SETTINGS,
    CALIBRATION_STORE_KEY: DATA_CALIBRATION,
    ADAPTIVE_STORE_KEY: DATA_ADAPTIVE,
    OBJECT_STORE_KEY: DATA_OBJECTS,
    MAPS_STORE_KEY: DATA_MAPS,
    MODEL_STORE_KEY: DATA_MODEL,
    FABRIC_STORE_KEY: DATA_FABRIC,
    ALERTS_STORE_KEY: DATA_ALERTS,
    MOVEMENT_STORE_KEY: DATA_MOVEMENT,
    TRACEBACK_STORE_KEY: DATA_TRACEBACK,
    OBJECT_HISTORY_STORE_KEY: DATA_OBJECT_HISTORY,
    # A Pro customer's forensics sessions are the data they paid to collect —
    # omitting them from "full backup" meant a restore silently lost the
    # paid-for feature's entire history. The device registry is the stable
    # identity map everything else references; without it a restore comes
    # back with correct data attached to unrecognisable devices.
    FORENSICS_STORE_KEY: DATA_FORENSICS,
    DEVICE_REGISTRY_STORE_KEY: DATA_DEVICE_REGISTRY,
    # Each WLED device's remembered look and the sync settings PadSpan
    # switched off (wled_exact.py) — what puts a strip back after a rebuild.
    WLED_LOOKS_STORE_KEY: DATA_WLED_LOOKS,
    # Live Aboard's own file (house3d_store.py): furniture, 3D-only light
    # heights and door swings. A file that was never written is left out of
    # backups (_BACKUP_ONLY_ONCE_WRITTEN below). A backup carrying
    # "padspan_ha.house3d": {} comes only from commit e8a10ada, which was
    # never installed anywhere.
    HOUSE3D_STORE_KEY: DATA_HOUSE3D,
    # Lost & Found (lost_and_found_store.py): each tracked object's last
    # confirmed room, kept so it "never resets to Unknown" — and a restore
    # reset all of it, because it was never in a backup. Its live data is
    # `records` (ws_backup handles the attribute).
    LOST_AND_FOUND_STORE_KEY: DATA_LOST_AND_FOUND,
    # Sub-zones (subzones.py): no file until one is added, like Live Aboard's.
    SUBZONES_STORE_KEY: DATA_SUBZONES,
    # The plan AI's suggestions, verdicts and remembered rejects (plan_ai.py): no file until a session runs.
    PLAN_AI_STORE_KEY: DATA_PLAN_AI,
    # The daily location checks (location_truth_store.py): no file until there is one to keep.
    LOCATION_TRUTH_STORE_KEY: DATA_LOCATION_TRUTH,
    # The room scans' records and each place's answers (scan_history.py): no file until a scan is added. Their own file,
    # not the maps store's: every automatic backup carries the maps store, and the records are the bulk.
    SCAN_HISTORY_STORE_KEY: DATA_SCAN_HISTORY,
    # The iBeacon ids several beacons send, and which beacon has the marks made on each (shared_beacons.py): no file
    # until one is told apart. A restore joins what is known here (SharedBeacons.data) and never makes a pack one again.
    SHARED_BEACONS_STORE_KEY: DATA_SHARED_BEACONS,
    # The robot vacuum's link, walker and review pile (vacuum_import.py): no file until an import.
    "padspan_ha.vacuum": "vacuum_import",
    # The key reader's asks: a Save's person waiting for the phone's tracker (ws_key_reader._Pending), no file until
    # one waits. A settings backup from 0.38.378 carries them in settings instead, moved at the next start.
    KEY_READER_PENDING_STORE_KEY: DATA_KEY_READER_PENDING,
}


# Stores a backup takes only once their file exists. Live Aboard is normally
# off: an install that never used it has no file, and its backups must carry
# no entry for it, or a later restore would create the file, or empty one that
# has furniture in it by then (house3d_store.py).
_BACKUP_ONLY_ONCE_WRITTEN = frozenset({HOUSE3D_STORE_KEY, SUBZONES_STORE_KEY, PLAN_AI_STORE_KEY, LOCATION_TRUTH_STORE_KEY, SCAN_HISTORY_STORE_KEY,
                                       SHARED_BEACONS_STORE_KEY, "padspan_ha.vacuum", KEY_READER_PENDING_STORE_KEY})

# "There was no file": what a safety backup taken right before an operation
# that may CREATE one of those stores records for it (the Bright import's;
# _auto_backup(mark_absent=True)), so that restoring it can take that file
# away again. Ordinary backups never record it: restoring an older backup
# must not wipe furniture placed since (house3d_store.async_restore_data).
ABSENT_MARKER = "__padspan_absent__"


def _is_absent_marker(data) -> bool:
    return isinstance(data, dict) and len(data) == 1 and data.get(ABSENT_MARKER) is True


async def _store_file_written(hass, store_key: str) -> bool:
    """Does Home Assistant hold this store's file (.storage/<key>)? If the
    check itself fails, the answer is yes: a backup that carries an empty
    entry is the old behaviour, one that silently drops a real file loses
    data."""
    import os  # noqa: PLC0415
    try:
        path = hass.config.path(".storage", store_key)
        return bool(await hass.async_add_executor_job(os.path.isfile, path))
    except Exception:  # noqa: BLE001
        _quiet_error("ws_common:store_file_written")
        return True


_MAX_BACKUPS = 3  # Oldest backup is dropped when a new one exceeds this limit
# Automatic backups (ws_backup._auto_backup, marked "auto") have their own cap
# and never push out a backup a person made, nor the other way round. One with
# a slot of its own (the plan AI's net) stands outside this cap.
_MAX_AUTO_BACKUPS = 3


def _room_from_bounds(room_bounds: dict, x: float, y: float) -> str:
    """Determine which room a point (x,y) falls in using room boundary shapes.

    Supports two shape types:
      - "circle": center (cx,cy) + radius r — simple distance check
      - "poly": list of [x,y] vertices — ray-casting point-in-polygon test
    Returns the room name or '' if the point is outside all boundaries.
    """
    for room_name, b in room_bounds.items():
        if not isinstance(b, dict):
            continue
        btype = b.get("type", "poly")
        if btype == "circle":
            cx = float(b.get("cx", 0.5))
            cy = float(b.get("cy", 0.5))
            r = float(b.get("r", 0.12))
            if (x - cx) ** 2 + (y - cy) ** 2 <= r ** 2:
                return str(room_name)
        elif btype == "poly":
            pts = b.get("points") or []
            if len(pts) < 3:
                continue
            # Ray-casting point-in-polygon test
            inside = False
            n = len(pts)
            j = n - 1
            for i in range(n):
                xi, yi = float(pts[i][0]), float(pts[i][1])
                xj, yj = float(pts[j][0]), float(pts[j][1])
                if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
                    inside = not inside
                j = i
            if inside:
                return str(room_name)
    return ""


def _point_in_polygon(x: float, y: float, polygon: list) -> bool:
    """Ray-casting point-in-polygon test for [x,y] coordinate lists."""
    n = len(polygon)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = float(polygon[i][0]), float(polygon[i][1])
        xj, yj = float(polygon[j][0]), float(polygon[j][1])
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


# ── Resolving a BLE radio to its HA device ──────────────────────────────────
#
# A radio arrives from HA's bluetooth manager carrying a `source` (an ESPHome
# node slug like "btproxy_livingroom", a bare adapter name like "hci0", or a
# MAC) and a display `name`. Neither is an HA device id, so the device has to
# be found before a scanner can be given an area.
#
# It used to be found with a two-way substring test against every device name,
# taking the first hit out of an unordered registry:
#
#     if key in src or src in key or key in rname or rname in key:
#
# A device called "btproxy" therefore answers to "btproxy_livingroom" and
# "btproxy_kitchen" as well, and which of the three won depended on dict order.
# Assigning an area to one scanner wrote it to another, and because the same
# rule also filled in every radio's displayed area, they appeared to move
# together (issue #65).
#
# Containment is not identity: a name that contains another name is a DIFFERENT
# device. Resolution here is exact, and a collision is refused rather than
# broken by arbitrary order. A scanner with no area is a visible gap someone
# can fix; a scanner holding another scanner's area is a wrong answer that
# looks right.

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
# Shorter than this is not a name, it is a coincidence. Same floor the entity
# slug lookup in snapshot_builder already uses.
_MIN_PARTIAL_LEN = 3


def finite_float(value: Any) -> float:
    """A websocket schema's number that is a real one. vol.Coerce(float)
    alone takes "nan" and "inf", which then poison every sum they reach and
    are written to storage as null."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise vol.Invalid("expected a number") from None
    if not math.isfinite(out):
        raise vol.Invalid("expected a finite number")
    return out


# ── Limits on what a message may hold ───────────────────────────────────────
# Far past anything a real home holds (measured on a furnished home: its
# longest label 81 characters, its ids 74, its furthest position 59 m, its
# largest room outline 13 points, its deepest record 5 levels), so a screen
# never meets them; they keep a script from storing 100,000 characters, a
# NUL, a position of 1e308 or a dict nested 200 deep, which every later save,
# snapshot and backup would carry.
NAME_MAX = 200          # a name, a label, a room, an id, an address, a key
NOTE_MAX = 2000         # a note
POSITION_MAX_M = 10_000.0   # metres from the house's origin
DEPTH_MAX = 10          # levels of a dict or list taken whole
ROOMS_MAX = 500         # rooms in one message
PINS_MAX = 1000         # pins (receivers, beacons, lights) on one plan
SETTINGS_LIST_MAX = 5000    # entries in a setting's list of ids, addresses or rules


def _text_up_to(limit: int, what: str) -> Any:
    def check(value: Any) -> str:
        if not isinstance(value, str):
            raise vol.Invalid(f"expected {what} as text")
        if "\x00" in value:
            raise vol.Invalid(f"{what} may not hold a NUL character")
        if len(value) > limit:
            raise vol.Invalid(f"{what} may be at most {limit:,} characters")
        return value
    check.padspan_expects = "text"    # what the real-HA hostile pass sends it (tests_ha/hostile_values.py)
    return check


name_text = _text_up_to(NAME_MAX, "a name")
id_text = _text_up_to(NAME_MAX, "an id")
note_text = _text_up_to(NOTE_MAX, "a note")


def metres(value: Any) -> float:
    """A position in metres: a real number within 10 km of the house's origin."""
    out = finite_float(value)
    if abs(out) > POSITION_MAX_M:
        raise vol.Invalid(f"a position must be within {POSITION_MAX_M:,.0f} m of the house's origin")
    return out


metres.padspan_expects = "number"


def depth_of(value: Any, limit: int = DEPTH_MAX + 1) -> int:
    """How many levels of dicts and lists `value` holds, counted up to `limit`."""
    level, layer = 0, [value]
    while level < limit:
        layer = [x for x in layer if isinstance(x, (dict, list))]
        if not layer:
            break
        level += 1
        layer = [v for x in layer for v in (x.values() if isinstance(x, dict) else x)]
    return level


def shallow(value: Any) -> Any:
    """A dict or list taken whole holds at most DEPTH_MAX levels."""
    if depth_of(value) > DEPTH_MAX:
        raise vol.Invalid(f"nested more than {DEPTH_MAX} levels deep")
    return value


def radio_slug(value: Any) -> str:
    """Lowercase, with every run of non-alphanumerics collapsed to one '_'."""
    return _SLUG_RE.sub("_", str(value or "").lower()).strip("_")


def _norm_mac(value: Any) -> str:
    mac = str(value or "").upper().replace("-", ":")
    return mac if _MAC_RE.match(mac) else ""


def _device_label(dev: Any) -> str:
    return str(getattr(dev, "name_by_user", None) or getattr(dev, "name", None)
               or getattr(dev, "id", "") or "")


def _is_shelly(dev: Any) -> bool:
    for ident in (getattr(dev, "identifiers", None) or set()):
        try:
            if ident[0] == "shelly":
                return True
        except (IndexError, TypeError):
            continue
    return False


def _shelly_bluetooth_mac(network_mac: str) -> str:
    """The MAC a Shelly's Bluetooth scanner goes by, from its network MAC.

    Home Assistant's Shelly integration registers the scanner under the
    device's Bluetooth MAC, its network MAC + 2 (aioshelly's
    bluetooth_mac_from_primary_mac), but its device lists the network MAC
    alone. So the scanner matched no device by MAC: its room was left to a
    name match, and "set this scanner's room", which looks up the source
    only, found no device at all. ESPHome lists its Bluetooth MAC among the
    device's connections itself, so only Shelly needs this.
    """
    n = int(network_mac.replace(":", ""), 16) + 2
    if n > 0xFFFFFFFFFFFF:
        return ""
    h = f"{n:012X}"
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


_NAME_MAC_TAIL_RE = re.compile(r"\s*\((?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\)\s*$")


NAME_FROM: tuple[str, ...] = ("ha_user", "ha", "scanner", "area", "source")


def radio_display(radio: dict, device: Any = None, parent: Any = None) -> tuple[str, str]:
    """The one name a receiver goes by everywhere in the panel, and where it
    came from (one of NAME_FROM, for the opt-in report).

    Home Assistant files a remote scanner as its own device, named "X (AA:BB:..)",
    via the ESPHome or Shelly device that provides it (`parent`). A name set on
    that device wins: the one the user gave it in Home Assistant, then the
    scanner device's, then the device's own name (what's set in ESPHome), then
    the scanner device's. No "(AA:BB:..)" tail on any of them. Then the scanner's
    name, then "<area> receiver", then the raw source.
    """
    src = str(radio.get("source") or "")
    for dev, attr, origin in ((parent, "name_by_user", "ha_user"), (device, "name_by_user", "ha_user"),
                              (parent, "name", "ha"), (device, "name", "ha")):
        v = _NAME_MAC_TAIL_RE.sub("", str(getattr(dev, attr, None) or "")).strip()
        if v:
            return v, origin
    raw = str(radio.get("name") or "").strip()
    if raw and raw != src:
        cleaned = _NAME_MAC_TAIL_RE.sub("", raw).strip()
        if cleaned and _norm_mac(cleaned) == "":
            return cleaned, "scanner"
    area = str(radio.get("area_name") or "").strip()
    if area:
        return f"{area} receiver", "area"
    return src, "source"


def radio_display_name(radio: dict, device: Any = None) -> str:
    return radio_display(radio, device)[0]


class RadioMatch(NamedTuple):
    """device is None unless exactly one device was identified.

    reason is one of: "mac", "name", "partial", "ambiguous", "none".
    candidates carries the colliding device labels when reason is "ambiguous",
    so a caller can tell the user which names to change. It is for the user's
    own screen — never put it in anything that leaves the install.
    """

    device: Any | None
    reason: str
    candidates: list


class RadioDeviceIndex:
    """Device-registry lookup for BLE radios.

    Built once per pass and queried per radio: the old code walked the whole
    registry for every radio, and resolving one at a time would do the same.
    """

    def __init__(self, hass: HomeAssistant | None = None, devices: list | None = None) -> None:
        """Over Home Assistant's device registry, or over `devices` (its
        entries, as the snapshot build took them on the loop: #118)."""
        self._by_slug: dict[str, list] = {}
        self._by_mac: dict[str, list] = {}
        self._by_shelly_bt: dict[str, list] = {}   # _shelly_bluetooth_mac
        # How often the two Shelly rules (0.38.175 and 0.38.176) decided a
        # radio, read by the snapshot for the opt-in report. Counts only.
        self.shelly_matched = 0
        self.area_from_via = 0
        self._by_id: dict[str, Any] = {}           # area_id_of's via device
        # Membership by id, beside each list: `dev not in bucket` compared
        # whole DeviceEntry objects, quadratic in devices sharing a name
        # (4,000 same-named devices took 1.5 s, on every snapshot build).
        seen_slug: dict[str, set[int]] = {}
        seen_mac: dict[str, set[int]] = {}
        seen_bt: dict[str, set[int]] = {}
        if devices is None:
            try:
                from homeassistant.helpers import device_registry  # noqa: PLC0415
                devices = ha_devices(device_registry.async_get(hass))
            except Exception:
                _quiet_error("ws_common:init")
                devices = []
        # Sorted by id so a run is reproducible. Ties are refused rather than
        # broken, but determinism means the same install answers the same way.
        for dev in sorted(devices, key=lambda d: str(getattr(d, "id", ""))):
            if getattr(dev, "id", None):
                self._by_id[str(dev.id)] = dev
            for cand in (getattr(dev, "name_by_user", None), getattr(dev, "name", None)):
                slug = radio_slug(cand)
                if slug and id(dev) not in seen_slug.setdefault(slug, set()):
                    seen_slug[slug].add(id(dev))
                    self._by_slug.setdefault(slug, []).append(dev)
            shelly = _is_shelly(dev)
            for conn in (getattr(dev, "connections", None) or set()):
                try:
                    mac = _norm_mac(conn[1])
                except (IndexError, TypeError):
                    continue
                if mac and id(dev) not in seen_mac.setdefault(mac, set()):
                    seen_mac[mac].add(id(dev))
                    self._by_mac.setdefault(mac, []).append(dev)
                if shelly and mac and conn[0] == "mac":
                    bt = _shelly_bluetooth_mac(mac)
                    if bt and id(dev) not in seen_bt.setdefault(bt, set()):
                        seen_bt[bt].add(id(dev))
                        self._by_shelly_bt.setdefault(bt, []).append(dev)

    def parent_of(self, dev: Any) -> Any:
        """The device a scanner device belongs to, its "via" device, or None.
        Only a scanner device (see area_id_of): any other device's via device
        is something else, a hub for one."""
        if not any(isinstance(c, (tuple, list)) and c and c[0] == "bluetooth" for c in (getattr(dev, "connections", None) or ())):
            return None
        return self._by_id.get(str(getattr(dev, "via_device_id", None) or ""))

    def area_id_of(self, dev: Any) -> str | None:
        """A radio device's area, else the area of the device it belongs to.

        Since 2025.2 Home Assistant files each remote Bluetooth scanner as its
        own device under the Bluetooth integration, via the device that
        provides it, and copies that device's area to it only when the
        scanner's device is set up and has none. A Shelly given its area after
        its scanner appeared therefore had a scanner with no area, and so no
        room, until Home Assistant's next start. A scanner device with no area
        takes its via device's, as that next start would; one with an area of
        its own keeps it.
        """
        area = getattr(dev, "area_id", None)
        if area:
            return area
        # Only a scanner device Home Assistant's Bluetooth integration made
        # (connections {("bluetooth", <its MAC>)}, via the proxy's device) takes
        # its via device's area, as HA itself does at setup; any other device
        # with no area stays without one (the stable review, 2026-10-29: the
        # rule reached every device with a via device).
        if not any(isinstance(c, (tuple, list)) and c and c[0] == "bluetooth" for c in (getattr(dev, "connections", None) or ())):
            return None
        via = self._by_id.get(str(getattr(dev, "via_device_id", None) or ""))
        area = (getattr(via, "area_id", None) or None) if via is not None else None
        if area:
            self.area_from_via += 1           # for the opt-in report (0.38.176's field signal)
        return area

    @property
    def devices_n(self) -> int:
        return len({id(d) for b in self._by_slug.values() for d in b})

    @property
    def same_name_max(self) -> int:
        """The most devices sharing one name (for the opt-in report)."""
        return max((len(b) for b in self._by_slug.values()), default=0)

    def _result(self, hits: list, reason: str) -> RadioMatch | None:
        if len(hits) == 1:
            return RadioMatch(hits[0], reason, [])
        if len(hits) > 1:
            return RadioMatch(None, "ambiguous", [_device_label(d) for d in hits])
        return None

    def resolve(self, source: Any, name: Any = "") -> RadioMatch:
        """Identify the HA device behind one radio."""
        # 1. A MAC is the only identifier here that is unique by construction.
        mac = _norm_mac(source)
        if mac:
            found = self._result(self._by_mac.get(mac) or [], "mac")
            if found:
                return found
            # A Shelly's scanner: its Bluetooth MAC, which its device doesn't
            # list (_shelly_bluetooth_mac). Still a MAC, so still before names.
            found = self._result(self._by_shelly_bt.get(mac) or [], "mac")
            if found:
                self.shelly_matched += 1      # for the opt-in report (0.38.175's field signal)
                return found

        keys = {k for k in (radio_slug(source), radio_slug(name)) if k}
        if not keys:
            return RadioMatch(None, "none", [])

        # 2. The whole name, not part of one. "btproxy_livingroom" matches the
        #    device of that name and does not match "btproxy".
        exact: list = []
        seen: set[int] = set()
        for key in sorted(keys):
            for dev in self._by_slug.get(key, []):
                if id(dev) not in seen:
                    seen.add(id(dev))
                    exact.append(dev)
        found = self._result(exact, "name")
        if found:
            return found

        # 3. Last resort: containment, accepted ONLY when it names exactly one
        #    device. This is what keeps an install working where the device
        #    name and the scanner source are related but not equal ("Living
        #    Room Hub BLE Proxy" against "living_room_hub"). Demanding
        #    uniqueness is what stops a shared prefix claiming three scanners.
        partial: list = []
        seen = set()
        for slug, devs in self._by_slug.items():
            if len(slug) < _MIN_PARTIAL_LEN:
                continue
            if any(slug in k or (len(k) >= _MIN_PARTIAL_LEN and k in slug) for k in keys):
                for dev in devs:
                    if id(dev) not in seen:
                        seen.add(id(dev))
                        partial.append(dev)
        found = self._result(partial, "partial")
        if found:
            return found

        return RadioMatch(None, "none", [])
