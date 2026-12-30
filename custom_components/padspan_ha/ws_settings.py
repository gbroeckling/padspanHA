# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for settings get/set.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import inspect
import math
import re
import time

import logging
import voluptuous as vol
from typing import Any
from urllib.parse import urlsplit
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry
from .const import (
    refusal,
    DOMAIN,
    DATA_SETTINGS,
    DATA_OBJECTS,
    DATA_CALIBRATION,
    DATA_ESPRESENSE_MQTT,
    LIGHT_TYPE_OVERRIDE_KINDS,
)
from .bluetooth_live import get_bluetooth_live
from .ws_common import require_admin_if_enhanced, _LIGHT_SHAPE_KINDS, _OBJECT_HISTORY_DAYS_DEFAULT, _OBJECT_HISTORY_DAY_CHOICES, _get_settings, _invalidate_snapshot_cache
from .quiet_errors import note as _quiet_error
from .util import address_refusal
from .ws_common import id_text, name_text, shallow, trim_if_enhanced_security, trims_for, SETTINGS_LIST_MAX
from .ws_common import admin_if_enhanced_security, entities_hidden, store_refusal

# A setting's list or map of ids, addresses or rules: far longer than a home's
# (its longest holds 14), never nested past ws_common.DEPTH_MAX.
_LIST = vol.All(list, shallow, vol.Length(max=SETTINGS_LIST_MAX))
_MAP = vol.All(dict, shallow, vol.Length(max=SETTINGS_LIST_MAX))

_LOGGER = logging.getLogger(__name__)

_MEDIA_PLAYER_RE = re.compile(r"^media_player\.[a-z0-9_]{1,200}$")


def clean_room_audio_matches(raw: Any) -> dict[str, list[str]]:
    """Room controls' matches as kept: {area id: [media_player entity id, ...]} in the room's order, each player in one
    room only, rooms with none left out. Anything else is dropped."""
    out: dict[str, list[str]] = {}
    seen: set[str] = set()
    if not isinstance(raw, dict):
        return out
    for aid, players in raw.items():
        if not isinstance(aid, str) or not aid.strip() or len(aid) > 100 or not isinstance(players, list):
            continue
        keep = []
        for eid in players[:20]:
            if isinstance(eid, str) and _MEDIA_PLAYER_RE.match(eid) and eid not in seen:
                seen.add(eid)
                keep.append(eid)
        if keep:
            out[aid] = keep
    return out


def _source_names(raw: Any) -> list[str]:
    """A list of source names as kept: strings, each once, at most 100 of them, none longer than 100."""
    out: list[str] = []
    for s in raw[:100] if isinstance(raw, list) else []:
        if isinstance(s, str) and s and len(s) <= 100 and s not in out:
            out.append(s)
    return out


def clean_room_audio_sources(raw: Any) -> dict[str, dict[str, Any]]:
    """The owner's tidy-up of each player's sources (views/room_controls.js cleanSources): {media_player entity id:
    {names: {source: label}, hidden: [source], order: [source]}}; a label is trimmed and at most 60 long, one equal to
    its source is dropped; a player with nothing left is left out. Anything else is dropped."""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return out
    for eid, conf in list(raw.items())[:200]:
        if not isinstance(eid, str) or not _MEDIA_PLAYER_RE.match(eid) or not isinstance(conf, dict):
            continue
        names: dict[str, str] = {}
        if isinstance(conf.get("names"), dict):
            for src, label in list(conf["names"].items())[:100]:
                if isinstance(src, str) and src and len(src) <= 100 and isinstance(label, str) and label.strip() \
                        and label.strip() != src:
                    names[src] = label.strip()[:60]
        hidden, order = _source_names(conf.get("hidden")), _source_names(conf.get("order"))
        if names or hidden or order:
            out[eid] = {"names": names, "hidden": hidden, "order": order}
    return out


def clean_room_audio_limits(raw: Any) -> dict[str, float]:
    """Each player's volume limit (views/room_controls.js cleanLimits): {media_player entity id: 0.1..1}, to two
    places. Anything else is dropped (no limit)."""
    out: dict[str, float] = {}
    if not isinstance(raw, dict):
        return out
    for eid, v in list(raw.items())[:200]:
        if isinstance(eid, str) and _MEDIA_PLAYER_RE.match(eid) and isinstance(v, (int, float)) \
                and not isinstance(v, bool) and 0.1 <= v <= 1:
            out[eid] = round(float(v), 2)
    return out

# Shared whitelists — referenced both by the individual lights_automorph_style
# / lights_showcase_theme setters below AND by the Showcase preset sanitizer
# (a preset's saved "values" blob must never let a removed/renamed style or
# theme key persist forever in someone's saved presets), so a new style or
# theme only ever needs adding in ONE Python-side place.
_AUTOMORPH_STYLES = (
    # 2026-09-17: circuit, contour, facet, sumie, stainedglass,
    # constellation, pulse, orbitring, puzzle and shatter removed as
    # near-duplicates of each other and of glow — see AUTOMORPH_STYLE_LABELS
    # in iso_lights.js for why. A saved preset or live setting still naming
    # one falls back to "glow" through _normalize_automorph_style below,
    # exactly as the sanitizer was built for.
    "glow", "blueprint", "nebula", "halo", "spikecrown", "scallop",
    "bloomflower", "geode", "honeycomb", "extrude",
    "shardburst", "origami", "inkbleed", "rosette", "lensflare", "mycelium",
)
# The values these settings may hold (the setters below keep them to these; the usage report sends them by value,
# report_schema). theme_palette: day_theme.js PALETTES, "" for Night.
DATA_MODES: tuple[str, ...] = ("sample", "live")
CPU_MODES: tuple[str, ...] = ("shared", "single", "dedicated")
THEME_PALETTES: tuple[str, ...] = ("graphite", "ocean", "dusk", "contrast")
_SHOWCASE_THEMES = (
    # 2026-09-16: editorial_minimalist, elevated_blueprint and nightscape
    # were removed as near-duplicates (a similarity pass over all 22 put
    # each within 0.5 of a theme it added nothing to). A saved preset or a
    # live setting still naming one falls back to "classic" through
    # _normalize_showcase_theme, exactly as the sanitizer was built for.
    # tests/test_showcase_registry_parity.py holds this tuple equal to the
    # frontend's SHOWCASE_THEMES so the two can never drift silently again.
    "classic", "cinematic_glass", "neo_hud",
    "ambient_premium", "dataviz_precision", "organic_bioluminescent",
    "material_you", "neon_precision", "luxury_realestate",
    "wabi_sabi", "hygge", "aurora", "automotive_hud", "art_deco",
    "swiss_style", "bauhaus", "holographic", "retro_futurism",
    "obsidian_noir", "west_coast_forest",
)


def _normalize_automorph_style(value: Any) -> str:
    """Lowercase/whitelist an Automorph style key, defaulting to "glow" for
    anything unrecognized (a stale key from a removed style, a hand-edited
    settings file, or garbage input). Shared by the live setter AND the
    Showcase preset sanitizer below, so both fall back the same way — this
    exact bug class (a whitelist check skipped in one of the two places)
    already shipped once, for a sibling setting, before this was extracted."""
    v = str(value or "").strip().lower()
    return v if v in _AUTOMORPH_STYLES else "glow"


def _sanitize_light_shapes(raw: Any) -> dict[str, str]:
    """entity_id -> shape kind. Only known kinds are stored; an unknown
    value would just fall back to the default marker in the frontend, but
    there is no reason to persist junk. "auto" is expressed by omitting the
    entity, so it is never stored.

    CORRECTED 2026-09-19 (Phase 2a registry audit): this used to keep only
    "light."-prefixed keys, unlike light_type_overrides (which is correctly
    light.*-only — a type override only ever makes sense for a light). But
    the Atlas inspector offers this same Shape chooser for EVERY placed
    class, and resolveLightShape (light_codes.js) already applies an
    override generically regardless of class — so picking a shape for a
    fan, a door, or any other non-light entity silently saved nothing
    server-side, with no error shown. No domain check at all now, matching
    what the frontend already does with the value; a fixed-glyph class
    (motion/flood/temp/humidity/air/lock) has nothing to gain from an
    override, but that's a UI decision (the inspector hides the control for
    those — hasFixedGlyph), not something this schema needs to police.
    """
    if not isinstance(raw, dict):
        return {}
    return {
        str(k): str(v) for k, v in raw.items()
        if str(v) in _LIGHT_SHAPE_KINDS and str(k)
    }


# West Coast Forest as the first look where a home stands among forests (the owner,
# 2026-11-03): only the first time Showcase goes on, never over a look someone has.
_FOREST_COUNTRIES = frozenset({"DE", "AT", "CH", "SE", "FI", "NO", "EE", "LV", "SI"})


def _forested_home(cfg: Any) -> bool:
    """Germany and other heavily forested countries, or the Pacific Northwest's coast
    (coastal BC, Washington, Oregon, far northern California). Read from Home
    Assistant's own config: nothing leaves the house."""
    country = getattr(cfg, "country", None)
    if isinstance(country, str) and country.strip().upper() in _FOREST_COUNTRIES:
        return True
    try:
        lat, lon = float(cfg.latitude), float(cfg.longitude)
    except (AttributeError, TypeError, ValueError):
        return False
    return 40.0 <= lat <= 60.0 and -135.0 <= lon <= -120.5


def _normalize_showcase_theme(value: Any) -> str:
    """The Showcase-theme equivalent of _normalize_automorph_style above —
    same reasoning, same shared use by the live setter and the preset
    sanitizer, defaulting to "classic"."""
    v = str(value or "").strip().lower()
    return v if v in _SHOWCASE_THEMES else "classic"


# Atlas outdoor weather (views/atlas_weather.js): which domains each entity
# setting can hold. "" means none (the rain sensor) or automatic (the first
# weather.*, the detected warning sensors).
_WEATHER_ENTITY_DOMAINS: dict[str, tuple[str, ...]] = {
    "atlas_weather_rain_entity": ("binary_sensor.", "sensor."),
    "atlas_weather_condition_entity": ("weather.",),
    "atlas_weather_warning_entity": ("binary_sensor.", "sensor."),
}
_WEATHER_ENTITY_ID = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")


def _weather_entity(value: Any, domains: tuple[str, ...]) -> str:
    v = str(value or "").strip()
    return v if _WEATHER_ENTITY_ID.match(v) and v.startswith(domains) else ""


# Live Aboard (house3d_store.py): the photo step's AI Task and the quality profile.
_ATLAS_3D_QUALITY = ("auto", "low", "high")


def _atlas_3d_quality(value: Any) -> str:
    v = str(value or "").strip().lower()
    return v if v in _ATLAS_3D_QUALITY else "auto"


# Live Aboard's look: the same as the Atlas (the default), its own, or Studio
# (its own colours under soft light, a sky and a stage).
_ATLAS_3D_LOOK = ("atlas", "own", "studio")


def _atlas_3d_look(value: Any) -> str:
    v = str(value or "").strip().lower()
    return v if v in _ATLAS_3D_LOOK else "atlas"


def _atlas_3d_ai_task(value: Any) -> str:
    """An ai_task.* entity id, or "" (none chosen)."""
    return _weather_entity(value, ("ai_task.",))


def _atlas_3d_ai_task_backup(value: Any, main: Any) -> str:
    """The backup AI Task: an ai_task.* entity id that is not the main one, or "" (no backup)."""
    v = _atlas_3d_ai_task(value)
    return "" if v and v == _atlas_3d_ai_task(main) else v


# The sidebar's Live Aboard goes back to its home view after this long
# untouched (views/live_aboard_panel.js): never, 30 s, 1 min or 5 min.
ATLAS_3D_IDLE_CHOICES = (0, 30, 60, 300)


def _atlas_3d_idle(value: Any) -> int:
    """One of the choices; anything else is the default, 1 min."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 60
    # Infinite or not a number ("inf", "1e400", "nan") is no time: int() of it
    # raised, and the whole save failed with it.
    if not math.isfinite(v):
        return 60
    return int(v) if int(v) == v and int(v) in ATLAS_3D_IDLE_CHOICES else 60


# Who carries what (People & devices, views/live_aboard_people.js): for each
# Home Assistant person, the phones and tags PadSpan tracks that are theirs,
# by the key the live snapshot gives them. Personal: it is kept in this
# install's settings and its backups only, and nothing sends it anywhere.
CARRIES_MAX_PEOPLE, CARRIES_MAX_EACH = 50, 8
_CARRIES_PERSON = re.compile(r"^person\.(?!_)[a-z0-9_]{1,250}(?<!_)$")
_CARRIES_KEY = re.compile(r"^[^\s\x00-\x1f\x7f]{1,160}$")


def _atlas_3d_carries(raw: Any) -> dict[str, list[str]]:
    """{person id: [tracked keys]}: people by their entity id, at most
    CARRIES_MAX_PEOPLE of them and CARRIES_MAX_EACH things each, every key
    plain text with no spaces, in the order picked, once. Anything else is
    dropped; a person with nothing left is left out."""
    out: dict[str, list[str]] = {}
    if not isinstance(raw, dict):
        return out
    for eid, keys in raw.items():
        if len(out) >= CARRIES_MAX_PEOPLE:
            break
        if not isinstance(eid, str) or not _CARRIES_PERSON.match(eid) or not isinstance(keys, list):
            continue
        clean: list[str] = []
        for k in keys:
            if isinstance(k, str) and _CARRIES_KEY.match(k) and k not in clean:
                clean.append(k)
            if len(clean) >= CARRIES_MAX_EACH:
                break
        if clean:
            out[eid] = clean
    return out


async def add_carried(hass: HomeAssistant, person: str, key: str) -> dict[str, list[str]] | None:
    """One thing more that a person carries: the list as it is now, this key
    added once, kept to _atlas_3d_carries's rules. The one way a saved key goes
    to its person: the panel's linkKey (views/iphone_irk.js, through
    atlas_carries_add) and the key reader's save (ws_key_reader.py). Who
    carries what afterwards, or None when settings are not loaded; the person
    may not carry it even so (CARRIES_MAX_EACH)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        return None
    cur = dict(st.data.get("atlas_3d_carries") or {})
    mine = [k for k in (cur.get(person) or []) if isinstance(k, str)]
    nxt = _atlas_3d_carries({**cur, person: mine if key in mine else [*mine, key]})
    if nxt != cur:
        await st.async_set(atlas_3d_carries=nxt)
        _invalidate_snapshot_cache(hass)
    return nxt


def carries_key(hass: HomeAssistant, person: str, key: str) -> bool:
    """Whether the person carries this key now, in who carries what as it is
    (add_carried's list, People & devices' picks; it moves with a renamed
    person and goes with a deleted one, house3d_people.async_carries_follow).
    The iPhone key reader's later tracker goes only so
    (ws_key_reader.tracker_made)."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    carries = ((st.data if st else None) or {}).get("atlas_3d_carries")
    mine = carries.get(person) if isinstance(carries, dict) else None
    return isinstance(mine, list) and str(key).lower() in {str(k).lower() for k in mine}


@websocket_api.websocket_command({
    "type": "padspan_ha/atlas_carries_add",
    vol.Required("person"): id_text,
    vol.Required("key"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_atlas_carries_add(hass: HomeAssistant, connection, msg) -> None:
    """A saved key added to what a person carries (add_carried), every other
    carry as the server has it: the panel's linkKey sends this, never its own
    copy of the whole list, so a page left open elsewhere drops nothing. An
    administrator's, as settings_set's atlas_3d_carries is. Answers
    {carried: whether the person now carries it, atlas_3d_carries}."""
    if not _CARRIES_PERSON.match(msg["person"]):
        connection.send_error(msg["id"], "person_not_found",
                              **refusal("{person} is not a person in Home Assistant.", person=msg["person"]))
        return
    nxt = await add_carried(hass, msg["person"], msg["key"])
    if nxt is None:
        connection.send_error(msg["id"], *store_refusal(hass, DATA_SETTINGS))
        return
    connection.send_result(msg["id"], {"carried": msg["key"] in (nxt.get(msg["person"]) or []),
                                       "atlas_3d_carries": nxt})


# The director (views/live_aboard_director.js): the doorbells, doors, alarms
# and sensors the sidebar's Live Aboard flies to when they go off, each with
# the camera whose snapshot its card shows ("" for none).
DIRECTOR_MAX = 12
DIRECTOR_DOMAINS = ("event", "binary_sensor", "alarm_control_panel")
_DIRECTOR_EID = re.compile(r"^([a-z_]+)\.(?!_)[a-z0-9_]{1,250}(?<!_)$")


def _atlas_3d_director(raw: Any) -> list[dict[str, str]]:
    """[{entity, camera}]: each trigger once, of the three kinds, at most
    DIRECTOR_MAX; a camera that is not camera.* is none. Anything else is
    dropped."""
    out: list[dict[str, str]] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if len(out) >= DIRECTOR_MAX:
            break
        if not isinstance(item, dict):
            continue
        eid, cam = item.get("entity"), item.get("camera")
        m = _DIRECTOR_EID.match(eid) if isinstance(eid, str) else None
        if not m or m.group(1) not in DIRECTOR_DOMAINS or any(o["entity"] == eid for o in out):
            continue
        c = cam if isinstance(cam, str) and (cm := _DIRECTOR_EID.match(cam)) and cm.group(1) == "camera" else ""
        out.append({"entity": eid, "camera": c})
    return out


# The director's people (the same Settings row): the people and tags it flies
# to when they go into a room, by the key Live Aboard draws them with (a
# person's entity id, or "beacon:" and the tag's tracked key), each with the
# rooms that count ([] = any room, or a person arriving home). Personal, like
# carries: kept in this install's settings and its backups only.
DIRECTOR_PEOPLE_MAX, DIRECTOR_ROOMS_MAX = 12, 12
_DIRECTOR_ROOM = re.compile(r"^[^\x00-\x1f\x7f]{1,120}$")


def _atlas_3d_director_people(raw: Any) -> list[dict[str, Any]]:
    """[{key, rooms}]: each person or tag once, at most DIRECTOR_PEOPLE_MAX,
    each with at most DIRECTOR_ROOMS_MAX room names, once each. Anything else
    is dropped."""
    out: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if len(out) >= DIRECTOR_PEOPLE_MAX:
            break
        if not isinstance(item, dict):
            continue
        key, rooms = item.get("key"), item.get("rooms")
        ok = isinstance(key, str) and (bool(_CARRIES_PERSON.match(key)) or (
            key.startswith("beacon:") and bool(_CARRIES_KEY.match(key[len("beacon:"):]))))
        if not ok or any(o["key"] == key for o in out):
            continue
        clean: list[str] = []
        for r in rooms if isinstance(rooms, list) else []:
            if isinstance(r, str) and _DIRECTOR_ROOM.match(r) and r.strip() and r not in clean:
                clean.append(r)
            if len(clean) >= DIRECTOR_ROOMS_MAX:
                break
        out.append({"key": key, "rooms": clean})
    return out


def _clamped(value: Any, lo: float, hi: float, default: float, *, zero_ok: bool = False) -> float:
    """A number kept lo..hi (0 kept too when zero_ok); unreadable is the default."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:
        return default
    if zero_ok and v <= 0:
        return 0.0
    return round(max(lo, min(hi, v)), 2)


def _weather_strength(value: Any) -> float:
    """0.5x-1.5x opacity; anything unreadable is the default 1x."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 1.0
    return round(max(0.5, min(1.5, v)), 2) if v == v else 1.0


def _sanitize_showcase_presets(presets_in: Any) -> list[dict[str, Any]]:
    """Named snapshots of the whole Showcase "look" bundle — the owner: "we now
    have thousands of combinations in the mapping, lights setup, we need to
    build a preset system." Each entry's `values` uses the SAME real
    setting keys the live setters above already validate individually, so
    applying a preset is one plain settingsSet(values) call on the frontend
    with no translation layer — and so this is the one place a saved preset
    is defended against a stale/removed style or theme key, a future
    settings-schema change, or hand-edited storage. A standalone function
    (not inlined in the websocket handler) so it can be unit-tested
    directly, without constructing a fake connection/message just to
    exercise a few lines of validation.
    """
    presets_out: list[dict[str, Any]] = []
    if not isinstance(presets_in, list):
        return presets_out
    # The frontend always appends a newly-saved preset LAST — cap from the
    # END (keep the 50 most recent), not the front, or the 51st save
    # silently vanishes while the UI still reports "Saved" (found in
    # review: the old `[:50]` kept exactly the 50 OLD entries and dropped
    # the just-added one every time).
    for p in presets_in[-50:]:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()[:60]
        vals = p.get("values")
        if not name or not isinstance(vals, dict):
            continue
        try:
            values: dict[str, Any] = {
                "lights_showcase": bool(vals.get("lights_showcase")),
                "lights_showcase_theme": _normalize_showcase_theme(vals.get("lights_showcase_theme")),
                "lights_fit_rooms": bool(vals.get("lights_fit_rooms")),
                "lights_isolux": bool(vals.get("lights_isolux")),
                "lights_show_beacons": bool(vals.get("lights_show_beacons")),
                "lights_hide_device_codes": bool(vals.get("lights_hide_device_codes")),
                "lights_hide_untouched": bool(vals.get("lights_hide_untouched")),
                "lights_automorph_enabled": bool(vals.get("lights_automorph_enabled")),
                "lights_automorph_room_pct": max(0, min(100, int(vals.get("lights_automorph_room_pct") or 0))),
                "lights_automorph_hardness": max(-100, min(100, int(vals.get("lights_automorph_hardness") or 0))),
                "lights_automorph_style": _normalize_automorph_style(vals.get("lights_automorph_style")),
                "lights_automorph_subtlety": max(0, min(100, int(vals.get("lights_automorph_subtlety") or 0))),
            }
            # Layout & view — Floor focus / Spacing / L-R (2026-09-12:
            # "include more elements into this feature"). OPTIONAL, kept only
            # when the preset carries them: a look saved before these existed
            # must keep applying as a pure look, never snap the camera to a
            # default it never asked for. Same clamps as the live setters.
            if vals.get("overview_iso_floor_gap") is not None:
                values["overview_iso_floor_gap"] = max(60, min(420, int(vals["overview_iso_floor_gap"])))
            if vals.get("overview_iso_horiz_gap") is not None:
                values["overview_iso_horiz_gap"] = max(-520, min(520, int(vals["overview_iso_horiz_gap"])))
            if "overview_iso_focus" in vals:
                f = vals["overview_iso_focus"]
                values["overview_iso_focus"] = int(f) if f is not None else None
            if vals.get("overview_iso_zoom") is not None:
                if _not_finite(vals["overview_iso_zoom"]):
                    raise ValueError("a zoom that is not a finite number")
                values["overview_iso_zoom"] = max(0.4, min(2.5, float(vals["overview_iso_zoom"])))
            presets_out.append({"name": name, "values": values})
        except (TypeError, ValueError, OverflowError):
            continue  # one malformed preset must not reject the whole save
    return presets_out

# ── Whole House Presets ──────────────────────────────────────────────────────
# 2026-09-21: "a pull down like presets, but call whole house presets.
# There will be a set, and a name on it. It will remember every setting in
# the house when set is hit, and bring all settings back when selected."
#
# A named snapshot of real DEVICE state (not PadSpan's own view settings —
# that is lights_showcase_presets above). Each preset's `entities` is stored
# in exactly the shape HA's own scene.apply service takes
# ({entity_id: {"state": "on", "brightness": 120, ...}}), so applying one is
# a single native service call from the frontend, under the calling user's
# own HA permissions — no server-side service-calling code, so nothing new
# for the Phase 2i allowlist to police. light.* and fan.* ONLY: a saved
# preset that could unlock a door (or arm/disarm anything) is exactly the
# hole that security pass closed, so locks, covers, alarm panels and every
# other domain are refused here regardless of what a client sends.
_WHP_DOMAINS = ("light.", "fan.")
_WHP_MAX_PRESETS = 20
_WHP_MAX_ENTITIES = 300
_WHP_ENTITY_ID = re.compile(r"^(?:light|fan)\.[a-z0-9_]+$")
_WHP_COLOR_ATTRS = {"hs_color": 2, "xy_color": 2, "rgb_color": 3, "rgbw_color": 4, "rgbww_color": 5}
_WHP_COLOR_MODES = frozenset({"onoff", "brightness", "color_temp", "hs", "xy", "rgb", "rgbw", "rgbww", "white"})


def _whp_number(v: Any) -> float | None:
    """A real finite number, or None. bool is an int subclass — refused."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _sanitize_whole_house_entity(eid: Any, raw: Any) -> dict[str, Any] | None:
    """One entity's saved state in scene.apply shape, or None to drop it.
    Only "on"/"off" are storable — an unavailable/unknown device at capture
    time has no state worth restoring."""
    if not isinstance(eid, str) or not _WHP_ENTITY_ID.match(eid) or not isinstance(raw, dict):
        return None
    state = raw.get("state")
    if state not in ("on", "off"):
        return None
    if state == "off":
        return {"state": "off"}
    out: dict[str, Any] = {"state": "on"}
    if eid.startswith("light."):
        b = _whp_number(raw.get("brightness"))
        if b is not None:
            out["brightness"] = max(1, min(255, int(round(b))))
        mode = raw.get("color_mode")
        if isinstance(mode, str) and mode in _WHP_COLOR_MODES:
            out["color_mode"] = mode
        k = _whp_number(raw.get("color_temp_kelvin"))
        if k is not None:
            out["color_temp_kelvin"] = max(1000, min(12000, int(round(k))))
        for attr, n in _WHP_COLOR_ATTRS.items():
            v = raw.get(attr)
            if isinstance(v, (list, tuple)) and len(v) == n:
                nums = [_whp_number(x) for x in v]
                if all(x is not None for x in nums):
                    out[attr] = [round(x, 4) for x in nums]
        eff = raw.get("effect")
        if isinstance(eff, str) and eff.strip():
            out["effect"] = eff.strip()[:100]
    else:  # fan.
        pct = _whp_number(raw.get("percentage"))
        if pct is not None:
            out["percentage"] = max(0, min(100, int(round(pct))))
        pm = raw.get("preset_mode")
        if isinstance(pm, str) and pm.strip():
            out["preset_mode"] = pm.strip()[:60]
        if isinstance(raw.get("oscillating"), bool):
            out["oscillating"] = raw["oscillating"]
        if raw.get("direction") in ("forward", "reverse"):
            out["direction"] = raw["direction"]
    return out


def _sanitize_whole_house_presets(presets_in: Any) -> list[dict[str, Any]]:
    """Same discipline as _sanitize_showcase_presets: malformed entries are
    dropped without rejecting the rest, names are capped at 60, and the cap
    keeps the NEWEST (the frontend appends a new preset last). A preset left
    with no storable entity at all is dropped — it could restore nothing."""
    out: list[dict[str, Any]] = []
    if not isinstance(presets_in, list):
        return out
    for p in presets_in[-_WHP_MAX_PRESETS:]:
        if not isinstance(p, dict):
            continue
        name = str(p.get("name") or "").strip()[:60]
        ents_in = p.get("entities")
        if not name or not isinstance(ents_in, dict):
            continue
        entities: dict[str, Any] = {}
        for eid, raw in ents_in.items():
            if len(entities) >= _WHP_MAX_ENTITIES:
                break
            clean = _sanitize_whole_house_entity(eid, raw)
            if clean is not None:
                entities[eid] = clean
        if not entities:
            continue
        created = _whp_number(p.get("created_at"))
        out.append({"name": name, "created_at": created if created and created > 0 else 0, "entities": entities})
    return out


# ── One preset at a time (2026-12-24) ────────────────────────────────────────
# The preset bars (views/lights_map.js) change ONE preset in the list as it is stored NOW: a Whole house preset or a
# look saved or replaced by name, or one deleted by name. They used to send their screen's whole copy of the list, which
# settings_set stores as sent, so a screen whose copy was old deleted what another screen had saved. Each list keeps
# its own cap, and a new name on a full list is refused rather than the oldest dropped; a name already saved is
# replaced only when the caller says so (the bar's second tap). settings_set still takes the whole lists, as old cached
# panels and backups send them. Who may call these: who may set those keys through settings_set (anyone, an
# administrator only while Enhanced security is on).
_SHOWCASE_MAX_PRESETS = 50     # _sanitize_showcase_presets keeps the newest 50
_PRESET_KINDS: dict[str, tuple[str, int, Any]] = {
    "whole_house": ("whole_house_presets", _WHP_MAX_PRESETS, _sanitize_whole_house_presets),
    "look": ("lights_showcase_presets", _SHOWCASE_MAX_PRESETS, _sanitize_showcase_presets),
}
# Whole house's fixed Vacation Mode entry has this value in the bar's list (lights_map.js VACATION_VALUE): never a name.
_PRESET_RESERVED = "__vacation__"


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/preset_save",
        vol.Required("kind"): vol.In(tuple(_PRESET_KINDS)),
        vol.Required("name"): vol.All(str, vol.Length(max=200)),
        # A Whole house preset: any size here; the sanitizer keeps the first _WHP_MAX_ENTITIES, as for settings_set.
        vol.Optional("entities"): _MAP,
        vol.Optional("values"): _MAP,                                                          # a look
        vol.Optional("replace", default=False): bool,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_preset_save(hass: HomeAssistant, connection, msg) -> None:
    """Saves one Whole house preset or one look by name into the list as it is stored now."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if st is None:
        connection.send_error(msg["id"], *store_refusal(hass, DATA_SETTINGS))
        return
    key, cap, clean = _PRESET_KINDS[msg["kind"]]
    name = str(msg["name"]).strip()[:60]
    if name == _PRESET_RESERVED:
        connection.send_error(msg["id"], "invalid", "That name is kept for Vacation Mode; choose another")
        return
    raw = {"name": name, "created_at": time.time(), "entities": msg.get("entities")} if msg["kind"] == "whole_house" \
        else {"name": name, "values": msg.get("values")}
    one = clean([raw])
    if not one:
        connection.send_error(msg["id"], "invalid", "There is nothing in this preset that can be saved")
        return
    held = [p for p in (st.data.get(key) or []) if isinstance(p, dict)]
    there = any(p.get("name") == name for p in held)
    if there and msg.get("replace") is not True:
        connection.send_error(msg["id"], "preset_exists", "A preset with this name is saved already")
        return
    if not there and len(held) >= cap:
        connection.send_error(msg["id"], "presets_full", **refusal("{n} presets are saved; delete one first", n=cap))
        return
    await st.async_set(**{key: [p for p in held if p.get("name") != name] + one})
    _invalidate_snapshot_cache(hass)
    answer: dict[str, Any] = {"settings": _get_settings(hass, connection)}
    # More lights and fans than a preset keeps: the answer says how many were kept of how many, for the bar to say.
    sent_n = len(msg.get("entities") or {})
    if msg["kind"] == "whole_house" and sent_n > _WHP_MAX_ENTITIES:
        answer["trimmed"] = {"kept": len(one[0]["entities"]), "of": sent_n}
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/preset_delete",
        vol.Required("kind"): vol.In(tuple(_PRESET_KINDS)),
        vol.Required("name"): vol.All(str, vol.Length(max=200)),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_preset_delete(hass: HomeAssistant, connection, msg) -> None:
    """Deletes one Whole house preset or one look by name from the list as it is stored now."""
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if st is None:
        connection.send_error(msg["id"], *store_refusal(hass, DATA_SETTINGS))
        return
    key = _PRESET_KINDS[msg["kind"]][0]
    name = str(msg["name"]).strip()[:60]
    held = [p for p in (st.data.get(key) or []) if isinstance(p, dict)]
    kept = [p for p in held if p.get("name") != name]
    if len(kept) != len(held):
        await st.async_set(**{key: kept})
        _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"settings": _get_settings(hass, connection)})



# Every key the command reads as a number. A value that reads as a number but
# is not a finite one (the text "nan" or "inf") is refused for all of them
# alike: clamped, it was stored as the key's upper bound.
# fabric_bearing_deg and vacation_mode_end_at are not here: North has its own
# check with its own words, and the end time arrives as a number already, so
# the check on every value (_unstorable_number) refuses it.
_NUMBER_KEYS = (
    "room_change_delay_s", "away_timeout_m", "thing_away_timeout_h",
    "ref_power", "path_loss_exp", "kalman_q", "kalman_r",
    "hold_last_room_s", "closed_doors_delay_s", "assumed_device_height_m", "fabric_origin_lat", "fabric_origin_lon",
    "health_reminder_last_ts", "maps_iso_floor_gap", "maps_iso_horiz_gap", "maps_iso_focus",
    "overview_iso_floor_gap", "overview_iso_horiz_gap", "overview_iso_focus", "overview_iso_zoom",
    "atlas_weather_strength", "atlas_reading_fresh_h", "wall_screen_in", "wall_distance_m", "wall_text_arcmin", "wall_night_dim",
    "wall_floor_cycle_s", "ai_credit_month_usd", "ai_credit_warn_pct", "atlas_3d_home_idle_s",
    "lights_automorph_room_pct", "lights_automorph_hardness", "lights_automorph_subtlety",
    "traceback_house_focus", "vacation_mode_intensity", "vacation_mode_dark_offset_min",
    "vacation_mode_max_on_min", "vacation_mode_max_lights",
    "presence_poll_interval_s", "low_power_refresh_s", "ble_reseed_interval_s", "object_history_days",
    "guest_retention_days",
    "forensics_retention_days", "rssi_capture_retention_days", "ble_max_age_s", "occupancy_cluster_threshold",
    "occupancy_multiplier", "occupancy_dwell_min", "energy_empty_after_min",
    "heatmap_gain", "heatmap_contrast", "distortion_intensity", "heatmap_source",
)


def _not_finite(value: Any) -> bool:
    """Whether value reads as a number that is not a finite one ("nan", "inf").
    Nothing (None) and text that is no number at all are not: what a key does
    with those is its own."""
    if value is None:
        return False
    try:
        return not math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _unstorable_number(value: Any, depth: int = 0) -> bool:
    """Whether value holds, at any depth, a number no setting can keep: a
    float that is not finite, or a whole number past 64 bits. Nested deeper
    than any setting goes counts as one too (the walk would not end well)."""
    if depth > 40:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, int):
        return not -(2 ** 63) <= value < 2 ** 64
    if isinstance(value, dict):
        return any(_unstorable_number(k) or _unstorable_number(v, depth + 1) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_unstorable_number(v, depth + 1) for v in value)
    return False


def _texts(raw: Any) -> list[str]:
    """The pieces of text in a list, each without the spaces around it, in the
    order given. Anything that is not text, or is empty, is left out."""
    if not isinstance(raw, list):
        return []
    return [x.strip() for x in raw if isinstance(x, str) and x.strip()]


def _text_map(raw: Any) -> dict[str, str]:
    """{text: text} out of a dict, each without the spaces around it. An entry
    whose value is not text, or is empty, is left out."""
    if not isinstance(raw, dict):
        return {}
    return {k.strip(): v.strip() for k, v in raw.items()
            if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()}


def _addon_after(hass: HomeAssistant, st: Any, msg: dict[str, Any], name: str) -> bool:
    """Add-on `name` (Pro, or an active key that carries it: licence.addon_allowed)
    at the tier this message leaves: a key only that add-on may turn on, sent
    beside a tier override, is judged by that override, not by the one stored
    before it, so the same message gives the same result every time it is sent."""
    from .licence import addon_allowed, hass_addon_allowed  # noqa: PLC0415
    if "license_tier_override" not in msg:
        return hass_addon_allowed(hass, name)
    from .ws_common import _pro_expiry_state  # noqa: PLC0415
    after = {**((getattr(st, "data", None) or {})),
             "license_tier_override": str(msg["license_tier_override"] or "").strip().lower()}
    return addon_allowed(after, bool(_pro_expiry_state(hass)["active"]), name)


def _companion_url(value: Any) -> str | None:
    """The ESPresense Companion's address as stored: "" (none), or an http or
    https URL without its last slash. None for anything else."""
    v = str(value).strip().rstrip("/")
    if not v:
        return ""
    try:
        parts = urlsplit(v)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not host or any(c.isspace() or ord(c) < 32 for c in v):
        return None
    return v


# How each person's own screen looks and what it has already been shown:
# open to everyone even with Enhanced security on (ws_common), because the
# panel writes these as anyone uses it. Every other key changes what PadSpan
# does for the whole home.
_EVERYONE_KEYS = frozenset({
    "whatsnew_seen_version", "telemetry_asked", "trial_nudge_done", "tester_nudge_done", "launch_card_done", "lifetime_card_done",
    "addon_sale_card_done", "boxing_day_card_done", "house3d_free_card_done", "c4local_offer_done", "tips_state",
    "trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks",
    "onboarding_completed", "setup_progress", "health_reminder_last_ts", "locate_self_key", "followed_addrs",
    "follow_add", "follow_remove",
    "hidden_map_ids", "lights_hidden", "maps_iso_floor_gap", "maps_iso_horiz_gap", "maps_iso_focus",
    "overview_iso_floor_gap", "overview_iso_horiz_gap", "overview_iso_focus", "overview_iso_zoom",
    "traceback_house_focus", "overview_show_walls", "overview_show_outdoor", "overview_show_trails",
    "overview_persistent_pins", "overview_2d_mode", "advanced_extra_tabs",
    "light_theme", "day_theme", "theme_palette", "theme_follow_sun", "ui_skin",
})


@websocket_api.websocket_command({"type": "padspan_ha/settings_get"})

@websocket_api.async_response
@trim_if_enhanced_security
async def ws_settings_get(hass: HomeAssistant, connection, msg) -> None:
    from .presence_coordinator import PresenceCoordinator  # noqa: PLC0415
    # From the free basics' moment, Live Aboard comes on once with the next read (settings_store.free_basics_3d_once).
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if st is not None and isinstance(getattr(st, "data", None), dict) and hasattr(st, "async_free_basics_3d_once"):
        try:
            await st.async_free_basics_3d_once()
        except Exception:  # noqa: BLE001 - a failed save never blocks the settings read
            _quiet_error("ws_settings:free_basics_3d_once")
    reply = {
        "settings": _get_settings(hass, connection),
        "cpu_pinning_supported": PresenceCoordinator.cpu_pinning_supported(),
    }
    # Where alarms go (Settings' box, alert_recipients.notices_view), read with the settings so the box asks nothing
    # when it is drawn: for an administrator only (it names targets and addresses); anyone else is told who sets it.
    if getattr(getattr(connection, "user", None), "is_admin", False) is True:
        try:
            from .alert_recipients import notices_view  # noqa: PLC0415
            reply["settings"]["_notices"] = notices_view(hass)
        except Exception:  # noqa: BLE001 — the box says it is reading them
            _quiet_error("ws_settings:notices_view")
    connection.send_result(msg["id"], reply)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/settings_set",
        vol.Optional("data_mode"): str,
        vol.Optional("cpu_mode"): str,                        # "shared"|"single"|"dedicated"
        vol.Optional("update_check_enabled"): bool,           # daily version ping (README)
        vol.Optional("telemetry_enabled"): bool,              # opt-in usage report (telemetry.py)
        vol.Optional("telemetry_asked"): bool,                # the ask card was answered; never shown again
        vol.Optional("telemetry_heard"): str,                 # where they heard about PadSpan: a telemetry.HEARD_WORDS word, or "" to clear
        vol.Optional("telemetry_heard_ask"): str,             # "done": that question was skipped; never asked again
        vol.Optional("purpose"): _LIST,                       # the first-run question's answer: onboarding.PURPOSE_KEYS ticked
        vol.Optional("purpose_ask"): str,                     # "skipped" (or "done"): that question was skipped; never asked again
        vol.Optional("trial_nudge_done"): bool,               # the Overview trial milestone card was answered; never again
        vol.Optional("tester_nudge_done"): bool,              # the Overview tester card was shown; never again
        vol.Optional("launch_card_done"): bool,               # the Overview launch-price card was shown; never again
        vol.Optional("lifetime_card_done"): bool,             # the Overview "Pro for life ends Dec 15" card was shown; never again
        vol.Optional("addon_sale_card_done"): bool,           # the Overview "Half off every add-on" card was shown; never again
        vol.Optional("boxing_day_card_done"): bool,           # the Overview's one-day Pro offer card was shown; never again
        vol.Optional("house3d_free_card_done"): bool,         # the Overview "The 3D house is now free" card was shown; never again
        vol.Optional("c4local_offer_done"): bool,             # No thanks on the Overview's OS 2 Local for Control4 card
        vol.Optional("trial_end_week_done"): bool,            # the trial's end card was shown in the week before its date; never again
        vol.Optional("trial_end_day_done"): bool,             # the trial's end card was shown on its date or after; never again
        vol.Optional("trial_end_no_thanks"): bool,            # No thanks on the trial's end card: no second card
        vol.Optional("tips_enabled"): bool,                   # admin only; feature tips (views/tips.js) for the whole house
        vol.Optional("tips_state"): _MAP,                     # feature tips shown, dismissed, in use (tips.clean_state)
        vol.Optional("whatsnew_seen_version"): str,           # version the what's-new card last reported
        vol.Optional("room_change_delay_s"): vol.Coerce(float),
        vol.Optional("away_timeout_m"): vol.Coerce(float),
        vol.Optional("thing_away_timeout_h"): vol.Coerce(float),  # things nobody carries keep their room; 0 = off (as away_timeout_m)
        vol.Optional("ref_power"): vol.Coerce(float),
        vol.Optional("path_loss_exp"): vol.Coerce(float),
        vol.Optional("kalman_q"): vol.Coerce(float),
        vol.Optional("kalman_r"): vol.Coerce(float),
        vol.Optional("hold_last_room_s"): vol.Coerce(float),   # display-only room hold through a short gap; 0 = off
        vol.Optional("room_reason_attribute"): bool,          # "why this room" attribute on area sensors
        vol.Optional("positioning_pick_better"): bool,        # prefer the method that wins the held-out test
        vol.Optional("positioning_unsure"): bool,             # hold + flag a room on thin evidence
        vol.Optional("positioning_sensor_fusion"): bool,      # motion sensors + usual moves as a tie-breaker
        vol.Optional("positioning_room_floor"): bool,         # the room's floor decided on its own
        vol.Optional("positioning_innermost_room"): bool,     # where outlines overlap, the smallest wins
        vol.Optional("positioning_outdoor_rooms"): bool,      # a deck or patio of the house is outdoors for the radio
        vol.Optional("positioning_wall_materials"): bool,     # a correction per class of wall, if proven here
        vol.Optional("positioning_stay_put"): bool,           # no move while the signal has not changed
        vol.Optional("positioning_floor_choice"): bool,       # the floor by more than the loudest receivers, if proven here
        vol.Optional("positioning_signal_map"): bool,         # devices followed on the house's signal map
        vol.Optional("positioning_held_readings"): bool,      # held readings count in all of positioning
        vol.Optional("positioning_floor_loss"): bool,         # a floor charged only where the path crosses one, if proven here
        vol.Optional("positioning_heights"): bool,            # rooms' raises and devices' heights, if proven here
        vol.Optional("positioning_stairs"): bool,             # the stairs as the way between floors, if proven here
        vol.Optional("device_heights"): vol.All(dict, vol.Length(max=500)),   # {object key: height class}
        vol.Optional("positioning_room_connections"): bool,   # the room vote by the rooms' connections, if proven here
        vol.Optional("closed_doors_are_walls"): bool,         # ...with a door read shut a wall
        vol.Optional("closed_doors_delay_s"): vol.Coerce(float),  # ...once shut this long
        vol.Optional("positioning_parked_outside"): bool,     # the things chosen below, outside: Outside, not the nearest room
        vol.Optional("parked_things"): vol.All(dict, vol.Length(max=100)),    # {object key: PadSpan ID or ""}
        vol.Optional("robot_build_rugs"): bool,               # Build from the robot's map: its rugs
        vol.Optional("robot_build_furniture"): bool,          # ...and its furniture
        vol.Optional("calibration_room_walk"): bool,          # Calibration's "Walk a room" tab
        vol.Optional("assumed_device_height_m"): vol.Coerce(float),
        vol.Optional("fabric_origin_lat"): vol.Any(vol.Coerce(float), None),
        vol.Optional("fabric_origin_lon"): vol.Any(vol.Coerce(float), None),
        vol.Optional("fabric_bearing_deg"): vol.Coerce(float),
        vol.Optional("hidden_map_ids"): _LIST,
        vol.Optional("locate_self_key"): id_text,
        vol.Optional("followed_addrs"): _LIST,
        # One Follow or Unfollow: these keys join or leave the list the server holds, so a screen
        # opened before another one followed something can't drop it by sending its own whole list.
        vol.Optional("follow_add"): _LIST,
        vol.Optional("follow_remove"): _LIST,
        vol.Optional("health_reminder_enabled"): bool,
        # A time in seconds since 1970 (the panel sends Date.now()/1000), before the year 2286.
        vol.Optional("health_reminder_last_ts"): vol.All(vol.Any(float, int, None), vol.Any(None, vol.Range(min=0, max=1e10))),
        vol.Optional("maps_iso_floor_gap"): vol.Coerce(int),
        vol.Optional("maps_iso_horiz_gap"): vol.Coerce(int),
        vol.Optional("maps_iso_focus"): vol.Any(int, None),
        vol.Optional("overview_iso_floor_gap"): vol.Coerce(int),
        vol.Optional("overview_iso_horiz_gap"): vol.Coerce(int),
        vol.Optional("overview_iso_focus"): vol.Any(int, None),
        vol.Optional("overview_iso_zoom"): vol.Coerce(float),
        vol.Optional("lights_hidden"): _LIST,
        vol.Optional("atlas_emergency_button"): bool,
        vol.Optional("atlas_live_colours"): bool,
        vol.Optional("overview_atlas"): bool,
        vol.Optional("emergency_entities"): _LIST,             # emergency_test.py — [] = find them
        vol.Optional("atlas_alert_pulse"): bool,
        vol.Optional("emergency_notify"): bool,                # flood_latch.py — a notification when an alarm latches
        vol.Optional("notice_targets"): vol.All(list, vol.Length(max=20)),   # alert_recipients.py — places added for alarms
        vol.Optional("notice_fallback"): vol.All(list, vol.Length(max=20)),  # ...the one saved at the update: removed only
        vol.Optional("leak_sensor_choice"): _MAP,              # admin only; flood_latch.py — {entity_id, choice}: one sensor's leak choice
        vol.Optional("atlas_reading_fresh_h"): vol.Any(int, float, None),  # sensor_reports.WINDOW_HOURS, whole hours only
        vol.Optional("atlas_heatmap_enabled"): bool,
        vol.Optional("atlas_audio_enabled"): bool,
        vol.Optional("atlas_shades_enabled"): bool,
        vol.Optional("atlas_thermostats_enabled"): bool,
        # Energy, the add-on (energy.py), off by default; the always-on list and the spikes are an administrator's.
        vol.Optional("energy_enabled"): bool,
        vol.Optional("atlas_energy_enabled"): bool,
        vol.Optional("energy_empty_after_min"): vol.Coerce(int),
        vol.Optional("energy_always_on"): _LIST,               # cleaned by energy.clean_always_on
        vol.Optional("energy_spikes_enabled"): bool,
        vol.Optional("atlas_weather_enabled"): bool,
        vol.Optional("atlas_weather_rain_entity"): vol.Any(str, None),
        vol.Optional("atlas_weather_condition_entity"): vol.Any(str, None),
        vol.Optional("atlas_weather_warning_entity"): vol.Any(str, None),
        vol.Optional("atlas_weather_strength"): vol.Coerce(float),
        vol.Optional("wall_screen_in"): vol.Coerce(float),
        vol.Optional("wall_distance_m"): vol.Coerce(float),
        vol.Optional("wall_text_arcmin"): vol.Coerce(float),
        vol.Optional("wall_night_dim"): vol.Coerce(float),
        vol.Optional("wall_pixel_shift"): bool,
        vol.Optional("wall_floor_cycle_s"): vol.Coerce(float),
        vol.Optional("wall_fully"): bool,
        vol.Optional("wall_night_low_fps"): bool,
        vol.Optional("atlas_3d_enabled"): bool,
        vol.Optional("atlas_3d_quality"): vol.Any(str, None),
        vol.Optional("atlas_3d_people"): bool,
        vol.Optional("atlas_3d_tags"): bool,
        vol.Optional("atlas_3d_contrast"): bool,
        vol.Optional("atlas_3d_ai_task_entity"): vol.Any(str, None),
        vol.Optional("atlas_3d_ai_task_backup_entity"): vol.Any(str, None),
        vol.Optional("ai_photos_enabled"): bool,
        vol.Optional("ai_credit_month_usd"): vol.Any(int, float, str, None),
        vol.Optional("ai_credit_warn_pct"): vol.Any(int, float, str, None),
        vol.Optional("ai_stairs_enabled"): bool,
        vol.Optional("ai_plans_enabled"): bool,
        vol.Optional("ai_plan_build_enabled"): bool,
        vol.Optional("ai_map_wizard"): vol.Any(dict, None),
        vol.Optional("atlas_3d_library"): bool,
        vol.Optional("atlas_3d_weather"): bool,
        vol.Optional("atlas_3d_showcase"): bool,
        vol.Optional("atlas_3d_look"): vol.Any(str, None),
        vol.Optional("atlas_3d_home_idle_s"): vol.Any(int, float, str, None),
        vol.Optional("atlas_3d_carries"): vol.Any(_MAP, None),
        vol.Optional("atlas_3d_director"): vol.Any(_LIST, None),
        vol.Optional("atlas_3d_director_people"): vol.Any(_LIST, None),
        vol.Optional("lights_showcase"): bool,
        vol.Optional("lights_hide_untouched"): bool,
        vol.Optional("lights_hide_device_codes"): bool,
        vol.Optional("lights_show_beacons"): bool,
        vol.Optional("lights_fit_rooms"): bool,
        vol.Optional("lights_isolux"): bool,
        vol.Optional("lights_automorph_enabled"): bool,
        vol.Optional("lights_automorph_room_pct"): vol.Coerce(int),
        vol.Optional("lights_automorph_hardness"): vol.Coerce(int),
        vol.Optional("lights_automorph_style"): str,
        vol.Optional("lights_automorph_subtlety"): vol.Coerce(int),
        vol.Optional("lights_showcase_theme"): str,
        vol.Optional("lights_showcase_presets"): list,
        vol.Optional("whole_house_presets"): _LIST,
        vol.Optional("atlas_layout_v2"): bool,
        vol.Optional("atlas_layout_homes"): bool,
        vol.Optional("traceback_house_focus"): vol.Coerce(int),
        vol.Optional("vacation_mode_enabled"): bool,
        vol.Optional("vacation_mode_intensity"): vol.Coerce(int),
        vol.Optional("vacation_mode_dark_only"): bool,
        vol.Optional("vacation_mode_dark_offset_min"): vol.Coerce(int),
        vol.Optional("vacation_mode_end_at"): vol.Coerce(float),
        vol.Optional("vacation_mode_pause_home"): bool,
        vol.Optional("vacation_mode_bedtime"): str,
        vol.Optional("vacation_mode_max_on_min"): vol.Coerce(int),
        vol.Optional("vacation_mode_max_lights"): vol.Coerce(int),
        vol.Optional("vacation_mode_anchors"): _LIST,
        vol.Optional("vacation_mode_source"): str,
        vol.Optional("adaptive_learning_enabled"): bool,
        vol.Optional("adaptive_floor_detection"): bool,
        vol.Optional("advanced_extra_tabs"): _LIST,
        vol.Optional("ha_entity_tracker_enabled"): bool,
        vol.Optional("ha_entity_area_enabled"): bool,
        vol.Optional("ha_entity_distance_enabled"): bool,
        vol.Optional("ha_entity_scanner_distance_enabled"): bool,
        vol.Optional("ha_entity_occupancy_enabled"): bool,
        vol.Optional("subzones_enabled"): bool,
        vol.Optional("screens_remote_enabled"): bool,
        vol.Optional("mqtt_publish_enabled"): bool,
        vol.Optional("espresense_mqtt_enabled"): bool,
        vol.Optional("espresense_topic_prefix"): name_text,
        vol.Optional("tasmota_ble_enabled"): bool,
        vol.Optional("espresense_room_map"): _MAP,
        vol.Optional("espresense_companion_url"): str,
        vol.Optional("aggressive_ble_reseed"): bool,
        vol.Optional("presence_poll_interval_s"): vol.Coerce(int),
        vol.Optional("low_power_refresh_s"): vol.Coerce(int),   # 0 = off, else 10-60 s (#118)
        vol.Optional("ble_reseed_interval_s"): vol.Coerce(int),
        vol.Optional("lights_panel_enabled"): bool,
        vol.Optional("panels_admin_only"): bool,              # #114, an administrator's choice
        vol.Optional("bermuda_ignore"): bool,
        vol.Optional("ripple_enabled"): bool,                 # ripple.py, off by default; read only with its add-on
        vol.Optional("atlas_ripple_enabled"): bool,           # ripple.py's link overlay, the classic layout; off by default
        vol.Optional("tags_room_events_enabled"): bool,
        vol.Optional("tags_nfc_identify_enabled"): bool,
        vol.Optional("tags_phone_autolink_enabled"): bool,
        vol.Optional("quiet_mode"): bool,
        vol.Optional("units_feet"): bool,
        vol.Optional("light_theme"): bool,
        vol.Optional("day_theme"): bool,
        vol.Optional("theme_palette"): vol.Any(str, None),
        vol.Optional("theme_follow_sun"): bool,
        vol.Optional("ui_skin"): str,
        vol.Optional("light_shapes"): _MAP,
        vol.Optional("light_type_overrides"): _MAP,
        vol.Optional("door_opener_ids"): _LIST,
        vol.Optional("door_composites"): _LIST,
        vol.Optional("beacon_auto_calibrate"): bool,
        vol.Optional("beacon_auto_told"): bool,
        vol.Optional("overview_persistent_pins"): bool,
        vol.Optional("overview_show_walls"): bool,
        vol.Optional("overview_show_outdoor"): bool,
        vol.Optional("overview_show_trails"): bool,
        vol.Optional("object_history_days"): vol.Coerce(int),
        vol.Optional("scanner_offsets"): _MAP,
        vol.Optional("excluded_scanners"): _LIST,
        vol.Optional("excluded_keep_off"): id_text,   # a switched-off receiver's reminder: Keep it off
        vol.Optional("scanner_min_rssi"): vol.Any(dict, None),
        vol.Optional("excluded_objects"): _LIST,
        vol.Optional("ingest_rules"): _LIST,
        vol.Optional("overview_2d_mode"): bool,
        vol.Optional("positioning_algorithm"): str,
        vol.Optional("beacon_profiling_enabled"): bool,
        vol.Optional("beacon_tune_disabled"): _LIST,
        vol.Optional("beacon_group_overrides"): _MAP,
        vol.Optional("walk_to_identify_enabled"): bool,
        vol.Optional("radio_map_enabled"): bool,
        vol.Optional("distortion_map_enabled"): bool,
        vol.Optional("roomplan_import_enabled"): bool,
        vol.Optional("vacuum_import_enabled"): bool,
        vol.Optional("phone_wizard_enabled"): bool,
        vol.Optional("iphone_irk_guide"): bool,
        vol.Optional("mac_rotation_bridging"): bool,
        vol.Optional("apple_auto_classify"): bool,
        vol.Optional("low_memory_mode"): bool,
        vol.Optional("optimize_for_scale"): bool,
        vol.Optional("guest_tags_enabled"): bool,
        vol.Optional("guest_retention_days"): vol.Coerce(int),
        vol.Optional("yesterday_home_enabled"): bool,         # presence_coordinator.async_send_yesterday_home; admin only
        vol.Optional("yesterday_home_time"): str,             # "HH:MM"
        vol.Optional("yesterday_home_target"): str,           # a notify target, or "" for a Home Assistant notification
        vol.Optional("yesterday_home_lines"): _LIST,          # words from presence_coordinator.YESTERDAY_LINES
        vol.Optional("lights_follow_enabled"): bool,          # lights_follow.py, off by default
        vol.Optional("lights_follow_rooms"): _MAP,             # cleaned by lights_follow.clean_rooms
        vol.Optional("lights_follow_people"): _MAP,            # cleaned by lights_follow.clean_people
        vol.Optional("room_audio_matches"): _MAP,             # admin only; cleaned by clean_room_audio_matches
        vol.Optional("room_audio_ha_speakers"): bool,         # admin only
        vol.Optional("room_audio_matched"): bool,             # admin only; the matching card kept its picks once
        vol.Optional("room_audio_speakers"): bool,            # admin only; the card was saved since speakers need no tick
        vol.Optional("room_audio_sources"): _MAP,             # admin only; cleaned by clean_room_audio_sources
        vol.Optional("room_audio_limits"): _MAP,              # admin only; cleaned by clean_room_audio_limits
        vol.Optional("tell_enabled"): bool,                   # admin only; tell.py, off by default
        vol.Optional("tell_tts_entity"): str,                 # admin only; a tts.* entity, or "" for the first one
        vol.Optional("tell_quiet"): str,                      # admin only; "HH:MM-HH:MM", or "" for none
        vol.Optional("enhanced_security"): bool,              # admin only; ws_common.require_admin_if_enhanced
        # The one question's answer (settings_store.security_ask_stamp), admin only: "off" turns the switch off.
        vol.Optional("enhanced_security_ask"): vol.All(str, vol.In(("kept", "off"))),
        vol.Optional("forensics_enabled"): bool,
        vol.Optional("license_tier_override"): str,
        vol.Optional("bright_reveal_presence"): bool,
        vol.Optional("forensics_retention_days"): vol.Coerce(int),
        vol.Optional("rssi_capture_enabled"): bool,
        vol.Optional("rssi_capture_retention_days"): vol.Coerce(int),
        vol.Optional("ble_max_age_s"): vol.Coerce(int),
        vol.Optional("occupancy_hybrid_enabled"): bool,
        vol.Optional("visitors_24h_enabled"): bool,           # visitor_log.py, off by default
        vol.Optional("occupancy_cluster_threshold"): vol.Coerce(float),
        vol.Optional("occupancy_multiplier"): vol.Coerce(float),   # 0.5-10 (clamped below)
        vol.Optional("occupancy_dwell_min"): vol.Coerce(float),    # 0-60 min (clamped below)
        vol.Optional("distance_stationary_devices"): _LIST,
        vol.Optional("onboarding_completed"): bool,
        # The Overview's accuracy tips hidden (setup_checks.TIPS), or "all": the card off.
        vol.Optional("accuracy_tips_hidden"): _LIST,
        # The guided Setup's place (setup_checks.clean_setup_progress).
        vol.Optional("setup_progress"): _MAP,
        # Radio map visualization parameters (clamped in handler below)
        vol.Optional("heatmap_gain"): vol.Coerce(int),        # -20 to +20 dB
        vol.Optional("heatmap_contrast"): vol.Coerce(int),    # -15 to +15
        vol.Optional("distortion_intensity"): vol.Coerce(int),  # 0-100 %
        vol.Optional("heatmap_source"): vol.Coerce(int),      # 0-100 % (calibration vs adaptive blend)
        vol.Optional("padspan_automations"): _LIST,              # [{trigger, device_key, device_label, action, entity_id, enabled}]
    }
)
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_settings_set(hass: HomeAssistant, connection, msg) -> None:
    """Persist one or more settings changes.

    Each field is individually validated and clamped to safe ranges before
    being written to the SettingsStore.  After saving, entity toggles in the
    HA registry are updated to reflect enabled/disabled preferences.
    """
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if st:
        if "enhanced_security" in msg or "enhanced_security_ask" in msg:
            # The switch itself is always an administrator's, on or off, and so is the one question about it.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Enhanced security")
                return
        if "panels_admin_only" in msg:
            # Who sees PadSpan in the sidebar is an administrator's, always (#114).
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can choose who sees PadSpan in the sidebar")
                return
        if "leak_sensor_choice" in msg:
            # Which sensors are leak sensors silences or raises alarms: an administrator's, always (issue #112).
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can choose which sensors count as leak sensors")
                return
        if (set(msg) - {"id", "type"} - _EVERYONE_KEYS) and not require_admin_if_enhanced(hass, connection, msg):
            return
        # North: the 3D compass writes it, the GPS Bridge and the 3D sun read
        # it, and % 360 keeps NaN as NaN (an infinity becomes NaN). Refused
        # before anything else in the message is acted on.
        if "fabric_bearing_deg" in msg and not math.isfinite(msg["fabric_bearing_deg"]):
            connection.send_error(msg["id"], "invalid", "North must be a finite number of degrees")
            return
        for _nk in _NUMBER_KEYS:
            if _nk in msg and _not_finite(msg[_nk]):
                connection.send_error(msg["id"], "invalid", f"{_nk} must be a finite number")
                return
        # The same inside any value (a list of rules, a saved look).
        for _vk, _vv in msg.items():
            if _vk != "id" and _unstorable_number(_vv):
                connection.send_error(msg["id"], "invalid", f"{_vk} holds a number that cannot be stored")
                return
        payload: dict[str, Any] = {}
        # A refused message changes nothing. So until every key has been
        # accepted, a key's branch below only checks and adds to payload; what
        # it has to DO (count, label, start the report) it sets aside here, and
        # those steps run in this order just before the save.
        once_accepted: list[Any] = []
        # Only touch data_mode when the message actually carries it.  Callers
        # that omit it (e.g. the lights panel hiding a light) must not flip
        # the integration back to "sample" mode as a side effect.
        if "data_mode" in msg:
            # Only the two modes: an unknown word used to switch the house to
            # the sample house without a word.
            mode = str(msg.get("data_mode") or "").strip().lower()
            if mode not in DATA_MODES:
                connection.send_error(msg["id"], "invalid_format",
                                      'The data mode is "live" (your own house) or "sample" (the sample house)')
                return
            payload["data_mode"] = mode
            # Someone chose: a new install's own switch to Live
            # (onboarding.py, live_first) never overrides that.
            _ob = st.data.get("onboarding") if st is not None else None
            if isinstance(_ob, dict) and _ob.get("live_first") == "pending":
                payload["onboarding"] = {**_ob, "live_first": "chosen"}
        if "cpu_mode" in msg:
            cm = (msg.get("cpu_mode") or "shared").strip().lower()
            if cm not in CPU_MODES:
                cm = "shared"
            payload["cpu_mode"] = cm
        if "update_check_enabled" in msg:
            payload["update_check_enabled"] = bool(msg.get("update_check_enabled"))
        if "telemetry_heard" in msg:
            # Part of the report, so an admin's call like the switch itself.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change the usage report")
                return
            from .telemetry import heard_word  # noqa: PLC0415
            payload["telemetry_heard"] = heard_word(str(msg.get("telemetry_heard") or "").strip().lower()) or ""
            if payload["telemetry_heard"]:
                payload["telemetry_heard_ask"] = "done"       # answered, here or in Settings: the card is finished
        if msg.get("telemetry_heard_ask") == "done":
            # Skip on the card. Only ever forward to "done"; the backend alone makes it due.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change the usage report")
                return
            payload["telemetry_heard_ask"] = "done"
        if "purpose" in msg or msg.get("purpose_ask") in ("skipped", "done"):
            # The first-run question (onboarding.PURPOSE_KEYS), on its card or in Settings: an administrator's answer.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change what PadSpan is for")
                return
            from .onboarding import purpose_keys  # noqa: PLC0415
            if "purpose" in msg:
                payload["purpose"] = purpose_keys(msg.get("purpose"))
            # Never asked again once answered ("done") or skipped ("skipped"; a later answer in Settings makes it
            # "done"). Only ever forward, and only for an install that was asked: one never asked stays "".
            _ask = st.data.get("purpose_ask") if st is not None else ""
            if _ask in ("due", "skipped"):
                if payload.get("purpose"):
                    payload["purpose_ask"] = "done"
                elif _ask == "due":
                    payload["purpose_ask"] = "skipped"
        if "telemetry_enabled" in msg:
            # Opting a whole install into sending reports is an admin's call,
            # like the send-now and reset-id commands beside it.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change the usage report")
                return
            payload["telemetry_enabled"] = bool(msg.get("telemetry_enabled"))
            from .settings_store import report_locked_until  # noqa: PLC0415
            _locked = report_locked_until(st.data) if st is not None else ""
            if not payload["telemetry_enabled"] and _locked:
                connection.send_error(msg["id"], "report_locked", **refusal(
                    "The usage report stays on while you use a free licence (until {date}). "
                    "It can be turned off once it ends, or with a bought key.", date=_locked[:10]))
                return
            if payload["telemetry_enabled"] and st is not None and not st.data.get("telemetry_enabled"):
                # Turned on just now, by any route: the one optional question is due.
                from .telemetry import heard_ask_due  # noqa: PLC0415
                for _k, _v in heard_ask_due({**st.data, **payload}).items():
                    payload.setdefault(_k, _v)
            if payload["telemetry_enabled"]:
                # Mint the anonymous id at opt-in, so the Preview shows the
                # real report from that moment on — and start the usage and
                # error windows here, so nothing from before the yes goes.
                async def _report_switched_on() -> None:
                    from .telemetry import ensure_install_id, reset_windows  # noqa: PLC0415
                    await ensure_install_id(hass)
                    reset_windows(hass)
                    from .perf_sampler import async_runs_opted_in  # noqa: PLC0415
                    await async_runs_opted_in(hass)
                once_accepted.append(_report_switched_on)
            else:
                # Off: the run log on disk (starts, crashes, worst minutes) goes too.
                async def _report_switched_off() -> None:
                    from .perf_sampler import async_runs_opted_out  # noqa: PLC0415
                    await async_runs_opted_out(hass)
                once_accepted.append(_report_switched_off)
        if ("atlas_3d_library" in msg or "atlas_3d_ai_task_entity" in msg or "ai_photos_enabled" in msg
                or "ai_stairs_enabled" in msg or "ai_plans_enabled" in msg or "atlas_3d_ai_task_backup_entity" in msg
                or "ai_credit_month_usd" in msg or "ai_credit_warn_pct" in msg or "ai_plan_build_enabled" in msg or "ai_map_wizard" in msg):
            # Live Aboard's shared library and a cloud AI Task reading photos
            # both let data leave the house: an administrator's call, like the
            # usage report above.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized",
                                      "Only an administrator can change Live Aboard's library or photo settings")
                return
        if "atlas_3d_people" in msg or "atlas_3d_tags" in msg or "atlas_3d_carries" in msg or "atlas_3d_director" in msg or "atlas_3d_director_people" in msg:
            # Who shows in the house, and what each person carries (personal):
            # an administrator's, as Live Aboard's Views menu and Settings say.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized",
                                      "Only an administrator can change who shows in Live Aboard, what each person carries and what it flies to")
                return
        if "enhanced_security" in msg or "enhanced_security_ask" in msg:
            # Each change is recorded, with its time and way, and answers the one question (settings_store).
            from .settings_store import security_pressed  # noqa: PLC0415
            # An answer counts while the question is due: from a page left open after it was answered, nothing.
            _answer = (msg.get("enhanced_security_ask") or "") if st.data.get("enhanced_security_ask") == "due" else ""
            _on = (_answer != "off" and bool(msg.get("enhanced_security", st.data.get("enhanced_security") is True)))
            payload["enhanced_security"] = _on
            payload.update(security_pressed(st.data, _on, "card" if _answer else "settings", time.time(), _answer))
        if "telemetry_asked" in msg:
            payload["telemetry_asked"] = bool(msg.get("telemetry_asked"))
        if "trial_nudge_done" in msg:
            payload["trial_nudge_done"] = bool(msg.get("trial_nudge_done"))
        if "tester_nudge_done" in msg:
            payload["tester_nudge_done"] = bool(msg.get("tester_nudge_done"))
        if "launch_card_done" in msg:
            payload["launch_card_done"] = bool(msg.get("launch_card_done"))
        if "lifetime_card_done" in msg:
            payload["lifetime_card_done"] = bool(msg.get("lifetime_card_done"))
        if "addon_sale_card_done" in msg:
            payload["addon_sale_card_done"] = bool(msg.get("addon_sale_card_done"))
        if "boxing_day_card_done" in msg:
            payload["boxing_day_card_done"] = bool(msg.get("boxing_day_card_done"))
        if "house3d_free_card_done" in msg:
            payload["house3d_free_card_done"] = bool(msg.get("house3d_free_card_done"))
        if "c4local_offer_done" in msg:
            payload["c4local_offer_done"] = bool(msg.get("c4local_offer_done"))
        for _k in ("trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks"):
            if _k in msg:
                payload[_k] = bool(msg.get(_k))
        if "whatsnew_seen_version" in msg:
            # A version string and nothing else. It is written by the panel from
            # its own build constant, so anything that is not shaped like one is
            # a bug or a probe; store an empty string rather than the input.
            _wn = str(msg.get("whatsnew_seen_version") or "").strip()
            payload["whatsnew_seen_version"] = _wn if re.fullmatch(r"\d+\.\d+\.\d+", _wn) else ""
        if "room_change_delay_s" in msg:
            payload["room_change_delay_s"] = max(0.0, min(300.0, float(msg["room_change_delay_s"])))
        if "away_timeout_m" in msg:
            payload["away_timeout_m"] = max(1.0, min(1440.0, float(msg["away_timeout_m"])))
        if "thing_away_timeout_h" in msg:
            payload["thing_away_timeout_h"] = _clamped(msg["thing_away_timeout_h"], 0.5, 48, 0.0, zero_ok=True)
        if "ref_power" in msg:
            payload["ref_power"] = max(-100.0, min(0.0, float(msg["ref_power"])))
        if "path_loss_exp" in msg:
            payload["path_loss_exp"] = max(1.0, min(4.0, float(msg["path_loss_exp"])))
        if "kalman_q" in msg:
            payload["kalman_q"] = max(0.01, min(10.0, float(msg["kalman_q"])))
        if "kalman_r" in msg:
            payload["kalman_r"] = max(0.5, min(50.0, float(msg["kalman_r"])))
        if "hold_last_room_s" in msg:
            payload["hold_last_room_s"] = _clamped(msg["hold_last_room_s"], 1, 600, 0.0, zero_ok=True)
        if "room_reason_attribute" in msg:
            payload["room_reason_attribute"] = bool(msg.get("room_reason_attribute"))
        for _hk in ("positioning_pick_better", "positioning_unsure", "positioning_sensor_fusion"):
            if _hk in msg:
                payload[_hk] = bool(msg.get(_hk))
        if "positioning_room_floor" in msg:
            payload["positioning_room_floor"] = bool(msg.get("positioning_room_floor"))
        for _pk in ("positioning_stay_put", "positioning_floor_choice", "positioning_signal_map", "positioning_held_readings",
                    "positioning_floor_loss", "positioning_heights", "positioning_stairs", "positioning_room_connections",
                    "closed_doors_are_walls", "positioning_parked_outside"):
            if _pk in msg:
                payload[_pk] = bool(msg.get(_pk))
        if "closed_doors_delay_s" in msg:
            payload["closed_doors_delay_s"] = _clamped(msg["closed_doors_delay_s"], 10, 600, 60.0)
        if "device_heights" in msg:
            from .device_heights import clean as _clean_heights  # noqa: PLC0415
            payload["device_heights"] = _clean_heights(msg["device_heights"])
        if "parked_things" in msg:
            from .parked_things import clean as _clean_parked  # noqa: PLC0415
            payload["parked_things"] = _clean_parked(msg["parked_things"])
        # Where the house's notices go (alert_recipients.py): an administrator's, as Yesterday at home's target is.
        # Places added: a place kept from before is never refused; an empty list is allowed (the Follow alerts' places
        # stay). The stand-in saved at the update can only be removed, never replaced: the owner adds his own instead.
        if "notice_targets" in msg or "notice_fallback" in msg:
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can choose where alarms go")
                return
            from .alert_recipients import clean as _clean_pairs, problem as _pairs_problem, send_problem as _send_problem  # noqa: PLC0415
            if "notice_targets" in msg:
                _np = _clean_pairs(msg["notice_targets"])
                if _np is None:
                    connection.send_error(msg["id"], "not_readable", "These alert settings could not be read.")
                    return
                _why = _pairs_problem(hass, _np, needed=False, kept=_clean_pairs(st.data.get("notice_targets")) or [])
                if _why is not None:
                    _send_problem(connection, msg["id"], _why)
                    return
                payload["notice_targets"] = [list(_p) for _p in _np]
            if "notice_fallback" in msg:
                _nf, _was = _clean_pairs(msg["notice_fallback"]), _clean_pairs(st.data.get("notice_fallback")) or []
                # Not saved yet (None): nothing to remove, and an empty list would mark the house saved to nobody.
                if _nf is None or st.data.get("notice_fallback") is None or any(_p not in _was for _p in _nf):
                    connection.send_error(msg["id"], "remove_only", "The place PadSpan saved at the update can only be removed.")
                    return
                payload["notice_fallback"] = [list(_p) for _p in _nf]
        for _rk in ("positioning_innermost_room", "positioning_outdoor_rooms", "positioning_wall_materials"):
            if _rk in msg:
                payload[_rk] = bool(msg.get(_rk))
        for _rk in ("robot_build_rugs", "robot_build_furniture"):
            if _rk in msg:
                payload[_rk] = bool(msg.get(_rk))
        if "calibration_room_walk" in msg:
            payload["calibration_room_walk"] = bool(msg.get("calibration_room_walk"))
            # Pressed, on or off: the owner's choice, so the one-time default never runs over it
            # (settings_store.room_walk_default_stamp runs only when calibration loads, which can come later).
            payload["room_walk_default_v1_applied"] = True
        if "assumed_device_height_m" in msg:
            payload["assumed_device_height_m"] = max(0.0, min(3.0, float(msg["assumed_device_height_m"])))
        if "fabric_origin_lat" in msg:
            _lat = msg["fabric_origin_lat"]
            payload["fabric_origin_lat"] = None if _lat is None else max(-90.0, min(90.0, float(_lat)))
        if "fabric_origin_lon" in msg:
            _lon = msg["fabric_origin_lon"]
            payload["fabric_origin_lon"] = None if _lon is None else max(-180.0, min(180.0, float(_lon)))
        if "fabric_bearing_deg" in msg:
            payload["fabric_bearing_deg"] = float(msg["fabric_bearing_deg"]) % 360.0
        if "hidden_map_ids" in msg:
            payload["hidden_map_ids"] = _texts(msg["hidden_map_ids"])
        if "locate_self_key" in msg:
            # Locate is PadSpan Pro's and the Presence insights add-on's; the
            # same kind of gate as forensics_enabled below — refusing the write
            # here (not just hiding the tab) means a free install can't get
            # room-graph wayfinding by editing the frontend, only by not
            # persisting who "you" are.
            _lsk = str(msg.get("locate_self_key") or "")
            payload["locate_self_key"] = _lsk if _addon_after(hass, st, msg, "insights") else ""
        _follow_merge = None
        if "followed_addrs" in msg or "follow_add" in msg or "follow_remove" in msg:
            _follow_add = [x.upper() for x in _texts(msg.get("follow_add"))]
            _follow_drop = {x.upper() for x in _texts(msg.get("follow_remove"))}

            def _merged_follows(held: Any) -> list[str]:
                """The list to save: the one sent, else the one held, with the added keys after it and the
                removed ones out; uppercase, each once, in order; never past SETTINGS_LIST_MAX, the most a whole
                list sent may hold (a full list keeps every key it has, and one added past it is not)."""
                base = msg["followed_addrs"] if "followed_addrs" in msg else held
                out: list[str] = []
                for _k in [str(x).strip().upper() for x in (base or []) if isinstance(x, str)] + _follow_add:
                    if _k and _k not in _follow_drop and _k not in out and len(out) < SETTINGS_LIST_MAX:
                        out.append(_k)
                return out

            _follow_merge = _merged_follows
            _new_followed = _follow_merge(st.data.get("followed_addrs") or [])
            payload["followed_addrs"] = _new_followed
            try:
                _old_followed = set(str(x).upper() for x in (st.data.get("followed_addrs") or []))
            except Exception:
                _quiet_error("ws_settings:set_followed_old")
                _old_followed = set()

            async def _follows_changed() -> None:
                # Clear coordinator state for unfollowed objects so they don't
                # linger on the overview 3D map as stale ghosts.
                try:
                    _removed_f = _old_followed - set(x.upper() for x in _new_followed)
                    if _removed_f:
                        _coord_f = hass.data.get(DOMAIN, {}).get("presence_coordinator")
                        if _coord_f:
                            for _rf in _removed_f:
                                _coord_f.clear_object_state(_rf)
                except Exception:
                    _quiet_error("ws_settings:set_followed_removed")
                    pass
                # Auto-label newly-followed objects that have no label yet.
                # Entity creation (device_tracker/sensor) requires user_label, so
                # following alone used to produce no entities and the device never
                # surfaced outside the panel.  Label = advertised BLE name when we
                # can see one, else a readable fallback derived from the key.
                # Not from a caller Enhanced security trims: a label makes the device's Home Assistant entities, whose
                # ids and attributes carry its address, and labelling is an administrator's while the switch is on.
                # Their Follow works without one (the list, the Follow screen, Lost & Found go by the key).
                try:
                    _added_f = set(_new_followed) - _old_followed
                    _obj_store_f = hass.data.get(DOMAIN, {}).get(DATA_OBJECTS)
                    if _added_f and _obj_store_f and not trims_for(hass, connection):
                        _name_by_mac: dict[str, str] = {}
                        try:
                            _bl_f = get_bluetooth_live(hass)
                            if _bl_f is not None:
                                for _adf in (_bl_f.get_snapshot(max_ads=5000, max_age_s=14400).get("advertisements") or []):
                                    _a_addr = str(_adf.get("address") or "").upper()
                                    _a_name = str(_adf.get("name") or "").strip()
                                    if _a_addr and _a_name and _a_addr not in _name_by_mac:
                                        _name_by_mac[_a_addr] = _a_name
                        except Exception:
                            _quiet_error("ws_settings:set_followed_ble")
                            pass
                        for _af in _added_f:
                            if _obj_store_f.get(_af):
                                continue  # already labelled by the user
                            _parts_f = _af.split(":")
                            _mac_f = None
                            if len(_parts_f) >= 6 and all(len(p) == 2 for p in _parts_f[-6:]):
                                _mac_f = ":".join(_parts_f[-6:])
                            _lbl_f = _name_by_mac.get(_mac_f or _af, "")
                            if not _lbl_f:
                                if _af.startswith("IBEACON:") and len(_parts_f) >= 4:
                                    _lbl_f = f"iBeacon {_parts_f[1][:8].lower()}"
                                    if _mac_f:
                                        _lbl_f += f" ({_mac_f[-8:]})"
                                elif _mac_f:
                                    _lbl_f = _mac_f
                                else:
                                    continue  # entity_id or unknown form — already tracked via HA
                            await _obj_store_f.async_set(_af, _lbl_f)
                            _LOGGER.info("Auto-labelled followed object %s as %r", _af, _lbl_f)
                except Exception as _fl_err:
                    _quiet_error("ws_settings:set_follow_auto_label")
                    _LOGGER.debug("Follow auto-label failed: %s", _fl_err)
            once_accepted.append(_follows_changed)
        if "health_reminder_enabled" in msg:
            payload["health_reminder_enabled"] = bool(msg["health_reminder_enabled"])
        if "health_reminder_last_ts" in msg:
            ts = msg["health_reminder_last_ts"]
            payload["health_reminder_last_ts"] = float(ts) if ts is not None else None
        if "maps_iso_floor_gap" in msg:
            payload["maps_iso_floor_gap"] = max(60, min(340, int(msg["maps_iso_floor_gap"])))
        if "maps_iso_horiz_gap" in msg:
            payload["maps_iso_horiz_gap"] = max(-120, min(120, int(msg["maps_iso_horiz_gap"])))
        if "maps_iso_focus" in msg:
            v = msg["maps_iso_focus"]
            payload["maps_iso_focus"] = int(v) if v is not None else None
        if "overview_iso_floor_gap" in msg:
            # The Overview's, Calibration's, the Atlas's, Pure Live's and Traceback's sliders, widened 2026-12-13 to the
            # Atlas's fit (atlas_fit.js SPACING 60-420, SIDEWAYS ±520): Fit to screen's answer is kept by Save.
            payload["overview_iso_floor_gap"] = max(60, min(420, int(msg["overview_iso_floor_gap"])))
        if "overview_iso_horiz_gap" in msg:
            payload["overview_iso_horiz_gap"] = max(-520, min(520, int(msg["overview_iso_horiz_gap"])))
        if "overview_iso_focus" in msg:
            v = msg["overview_iso_focus"]
            payload["overview_iso_focus"] = int(v) if v is not None else None
        if "overview_iso_zoom" in msg:
            payload["overview_iso_zoom"] = max(0.4, min(2.5, float(msg["overview_iso_zoom"])))
        if "lights_hidden" in msg:
            payload["lights_hidden"] = _texts(msg["lights_hidden"])
        if "emergency_entities" in msg:
            ids = msg["emergency_entities"]
            payload["emergency_entities"] = list(dict.fromkeys(
                x.strip() for x in ids if isinstance(x, str)
                and x.strip().startswith(("light.", "switch.")))) if isinstance(ids, list) else []
        # One sensor's leak choice (flood_latch.py LEAK_CHOICES, issue #112):
        # "not_leak", "count" (whatever the automatic rules say) or "auto".
        # One change made to the lists as stored now, never a whole list from
        # a panel's older copy. A moisture sensor only; any listed sensor can
        # go back to "auto". Anything else changes nothing.
        _leak_choice = None
        if "leak_sensor_choice" in msg:
            from .flood_latch import LEAK_CHOICES, LEAK_CLASS, choice_lists, choice_of, not_counted  # noqa: PLC0415
            _ch = msg["leak_sensor_choice"]
            _eid = str(_ch.get("entity_id") or "").strip()
            _want = _ch.get("choice")
            _dc = (getattr(hass.states.get(_eid), "attributes", None) or {}).get("device_class") if _eid else None
            if _eid.startswith("binary_sensor.") and _want in LEAK_CHOICES and (_want == "auto" or _dc == LEAK_CLASS):
                payload["leak_not_sensors"], payload["leak_count_anyway"] = choice_lists(st, _eid, _want)
                _leak_choice = (_eid, not_counted(hass, _eid, _dc) is None, choice_of(st, _eid), _want)
        # Atlas outdoor weather: each entity setting holds an id of the one
        # domain(s) it can use, or "" (none / automatic). Anything else is
        # stored as "" — a bad value turns into the fallback, never an error.
        for _wkey, _wdoms in _WEATHER_ENTITY_DOMAINS.items():
            if _wkey in msg:
                payload[_wkey] = _weather_entity(msg[_wkey], _wdoms)
        # Another rain sensor chosen: its wet time starts again, from now if it
        # reads wet (rain_wet.py: one wet for hours under a dry forecast is
        # stuck, and the old sensor's time says nothing about this one).
        _old_rain = None
        if ("atlas_weather_rain_entity" in payload
                and payload["atlas_weather_rain_entity"] != st.data.get("atlas_weather_rain_entity")):
            from .rain_wet import KEY as _RAIN_WET, wet_since_for  # noqa: PLC0415
            payload[_RAIN_WET] = wet_since_for(hass, payload["atlas_weather_rain_entity"])
            # The old one is a leak sensor again (unless an admin chose for it already, when it was counted or not anyway).
            from .flood_latch import choice_of as _choice_of  # noqa: PLC0415
            _old_rain = st.data.get("atlas_weather_rain_entity") or None
            if _old_rain and _choice_of(st, _old_rain) != "auto":
                _old_rain = None
        if "atlas_weather_strength" in msg:
            payload["atlas_weather_strength"] = _weather_strength(msg["atlas_weather_strength"])
        # How long a temperature or humidity shows after it was last given (sensor_reports.py, the one window).
        if "atlas_reading_fresh_h" in msg:
            from .sensor_reports import WINDOW_HOURS as _WH  # noqa: PLC0415
            _rh = msg["atlas_reading_fresh_h"]
            # A whole number of hours only: 2.5 or true is no choice (never stored as 2 or 1).
            if isinstance(_rh, bool) or _rh not in _WH or int(_rh) != _rh:
                connection.send_error(msg["id"], "invalid_format", "Show a reading for 1, 2, 4 or 6 hours")
                return
            payload["atlas_reading_fresh_h"] = int(_rh)
        # Wall screens (settings_store: wall_*): kept to what a real wall can be.
        if "wall_screen_in" in msg:
            payload["wall_screen_in"] = _clamped(msg["wall_screen_in"], 10, 120, 0.0, zero_ok=True)
        if "wall_distance_m" in msg:
            payload["wall_distance_m"] = _clamped(msg["wall_distance_m"], 0.3, 10, 2.5)
        if "wall_text_arcmin" in msg:
            payload["wall_text_arcmin"] = _clamped(msg["wall_text_arcmin"], 14, 36, 20.0)
        if "wall_night_dim" in msg:
            payload["wall_night_dim"] = _clamped(msg["wall_night_dim"], 0, 0.7, 0.0)
        if "wall_floor_cycle_s" in msg:
            payload["wall_floor_cycle_s"] = int(_clamped(msg["wall_floor_cycle_s"], 10, 600, 0, zero_ok=True))
        if "atlas_3d_quality" in msg:
            payload["atlas_3d_quality"] = _atlas_3d_quality(msg["atlas_3d_quality"])
        if "atlas_3d_look" in msg:
            payload["atlas_3d_look"] = _atlas_3d_look(msg["atlas_3d_look"])
        if "atlas_3d_ai_task_entity" in msg:
            payload["atlas_3d_ai_task_entity"] = _atlas_3d_ai_task(msg["atlas_3d_ai_task_entity"])
        if "atlas_3d_ai_task_entity" in msg or "atlas_3d_ai_task_backup_entity" in msg:
            # The backup AI Task: an ai_task.* that is not the main one. A main
            # changed to the backup's own entity leaves no backup.
            _have = (st.data if st is not None else {}) or {}
            _main = payload.get("atlas_3d_ai_task_entity", _have.get("atlas_3d_ai_task_entity"))
            _bk = _atlas_3d_ai_task_backup(
                msg.get("atlas_3d_ai_task_backup_entity", _have.get("atlas_3d_ai_task_backup_entity")), _main)
            if "atlas_3d_ai_task_backup_entity" in msg or _bk != (_have.get("atlas_3d_ai_task_backup_entity") or ""):
                payload["atlas_3d_ai_task_backup_entity"] = _bk
        if "atlas_3d_home_idle_s" in msg:
            payload["atlas_3d_home_idle_s"] = _atlas_3d_idle(msg["atlas_3d_home_idle_s"])
        # The AI credit tracker (ai_usage.py): the monthly credit typed in (empty = 0, none) and the
        # warning's share, off unless 50 / 75 / 90. The report learns the share chosen, never the amount.
        if "ai_credit_month_usd" in msg:
            from .ai_usage import CREDIT_MAX_USD  # noqa: PLC0415
            payload["ai_credit_month_usd"] = _clamped(msg["ai_credit_month_usd"], 0.01, CREDIT_MAX_USD, 0, zero_ok=True)
        if "ai_plan_build_enabled" in msg and bool(msg["ai_plan_build_enabled"]) != (((st.data if st is not None else {}) or {}).get("ai_plan_build_enabled") is True):
            # Build from plans (experimental): the switch changed (design 10).
            from .telemetry import bump as _t_bump  # noqa: PLC0415
            _plan_event = f"plan_build_setting:{'on' if msg['ai_plan_build_enabled'] else 'off'}"
            once_accepted.append(lambda: _t_bump(hass, _plan_event))
        if "ai_credit_warn_pct" in msg:
            from .ai_usage import WARN_PCTS  # noqa: PLC0415
            _pct = int(_clamped(msg["ai_credit_warn_pct"], 0, 100, 0))
            payload["ai_credit_warn_pct"] = _pct if _pct in WARN_PCTS else 0
            if payload["ai_credit_warn_pct"] != ((st.data if st is not None else {}) or {}).get("ai_credit_warn_pct", 0):
                from .telemetry import bump as _t_bump  # noqa: PLC0415
                _warn_event = f"ai_credit_warn:set_{_pct}" if payload["ai_credit_warn_pct"] else "ai_credit_warn:off"
                once_accepted.append(lambda: _t_bump(hass, _warn_event))
        if "ai_map_wizard" in msg and isinstance(msg["ai_map_wizard"], dict):
            # Let Claude draw your rooms: only the keys the helper keeps (ai_wizard.clean_wizard).
            from .ai_wizard import clean_wizard  # noqa: PLC0415
            payload["ai_map_wizard"] = clean_wizard(msg["ai_map_wizard"])
        if "atlas_3d_carries" in msg and isinstance(msg["atlas_3d_carries"], dict):
            # A non-dict is ignored, never stored as empty (light_shapes' rule).
            payload["atlas_3d_carries"] = _atlas_3d_carries(msg["atlas_3d_carries"])
        if "atlas_3d_director" in msg and isinstance(msg["atlas_3d_director"], list):
            # A non-list is ignored, never stored as empty (carries' rule).
            payload["atlas_3d_director"] = _atlas_3d_director(msg["atlas_3d_director"])
        if "atlas_3d_director_people" in msg and isinstance(msg["atlas_3d_director_people"], list):
            payload["atlas_3d_director_people"] = _atlas_3d_director_people(msg["atlas_3d_director_people"])
        if "ble_max_age_s" in msg:
            payload["ble_max_age_s"] = max(30, min(14400, int(msg["ble_max_age_s"])))
        # ── Radio map / heatmap visualization controls (v0.15.x) ──────────
        if "heatmap_gain" in msg:
            payload["heatmap_gain"] = max(-20, min(20, int(msg["heatmap_gain"])))
        if "heatmap_contrast" in msg:
            payload["heatmap_contrast"] = max(-15, min(15, int(msg["heatmap_contrast"])))
        if "distortion_intensity" in msg:
            payload["distortion_intensity"] = max(0, min(100, int(msg["distortion_intensity"])))
        if "heatmap_source" in msg:
            payload["heatmap_source"] = max(0, min(100, int(msg["heatmap_source"])))
        if "scanner_offsets" in msg:
            raw = msg["scanner_offsets"]
            if isinstance(raw, dict):
                try:
                    _offsets = {str(k): float(v) for k, v in raw.items()}
                except (TypeError, ValueError, OverflowError):
                    _offsets = None
                if _offsets is None or not all(math.isfinite(v) for v in _offsets.values()):
                    connection.send_error(msg["id"], "invalid",
                                          "Each receiver's signal adjustment must be a number of dB.")
                    return
                payload["scanner_offsets"] = _offsets
        if "excluded_objects" in msg:
            # Stable identity keys only. Sorted and de-duplicated so the stored
            # list stays readable — this is a setting people hand-edit and paste
            # between installs.
            raw = msg["excluded_objects"]
            payload["excluded_objects"] = (
                sorted({str(x).strip() for x in raw if isinstance(x, str) and x.strip()})
                if isinstance(raw, list) else []
            )
        if "ingest_rules" in msg:
            # Kept as given apart from the shape check — IngestPolicy is the one
            # thing that interprets a rule, and validating the meaning in two
            # places is how the two come to disagree. A rule that matches
            # nothing is dropped there, not silently stored as a live rule here.
            raw = msg["ingest_rules"]
            payload["ingest_rules"] = (
                [r for r in raw if isinstance(r, dict) and isinstance(r.get("match"), dict)]
                if isinstance(raw, list) else []
            )
        if "scanner_min_rssi" in msg:
            # Opt-in per-receiver minimum signal; anything not a source with a
            # whole dBm in range is dropped (an empty dict turns every floor off).
            from .presence_rules import clean_floors  # noqa: PLC0415
            payload["scanner_min_rssi"] = clean_floors(msg["scanner_min_rssi"])
        if "excluded_scanners" in msg:
            raw = msg["excluded_scanners"]
            payload["excluded_scanners"] = (
                sorted({str(x) for x in raw if isinstance(x, str) and x.strip()})
                if isinstance(raw, list) else []
            )
            from .settings_store import excluded_since_kept  # noqa: PLC0415
            payload["excluded_since"] = excluded_since_kept(
                st.data.get("excluded_since"), payload["excluded_scanners"], time.time())
        if "excluded_keep_off" in msg:
            # "Keep it off" on the reminder: that receiver's is silent until it is switched off again. One that is not
            # switched off has nothing to keep.
            _since = payload.get("excluded_since", st.data.get("excluded_since")) or {}
            _src = msg["excluded_keep_off"]
            if _src in _since:
                payload["excluded_since"] = {**_since, _src: {**_since[_src], "keep_off": True}}
        if "lights_showcase" in msg:
            payload["lights_showcase"] = bool(msg["lights_showcase"])
            was_on = bool(st.data.get("lights_showcase"))
            if payload["lights_showcase"] and not was_on:
                from .telemetry import bump as _bump  # noqa: PLC0415
                once_accepted.append(lambda: _bump(hass, "showcase_on"))
                if (not st.data.get("lights_showcase_seen") and "lights_showcase_theme" not in msg
                        and st.data.get("lights_showcase_theme", "classic") == "classic" and _forested_home(hass.config)):
                    payload["lights_showcase_theme"] = "west_coast_forest"
                    once_accepted.append(lambda: _bump(hass, "showcase_forest_default"))
            if payload["lights_showcase"] or was_on:   # it has been used: from now on the look is theirs
                payload["lights_showcase_seen"] = True
        if "lights_hide_untouched" in msg:
            payload["lights_hide_untouched"] = bool(msg["lights_hide_untouched"])
        if "lights_hide_device_codes" in msg:
            payload["lights_hide_device_codes"] = bool(msg["lights_hide_device_codes"])
        if "lights_show_beacons" in msg:
            payload["lights_show_beacons"] = bool(msg["lights_show_beacons"])
        if "lights_fit_rooms" in msg:
            payload["lights_fit_rooms"] = bool(msg["lights_fit_rooms"])
        if "atlas_layout_v2" in msg:
            payload["atlas_layout_v2"] = bool(msg["atlas_layout_v2"])
        if "atlas_layout_homes" in msg:
            payload["atlas_layout_homes"] = bool(msg["atlas_layout_homes"])
        if "traceback_house_focus" in msg:
            payload["traceback_house_focus"] = max(0, min(64, int(msg["traceback_house_focus"])))
        _vac_event, _vac_who, _vac_now = "", {}, 0.0
        # Where each weekday's routine comes from (2026-10-31): read
        # when Vacation Mode is turned on, never mid-trip. Admin-only like
        # the other options; checked here so a turn-on in the same message
        # uses it.
        if "vacation_mode_source" in msg:
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Vacation Mode")
                return
            from .vacation_mode import SOURCES as _VSRC  # noqa: PLC0415
            if msg["vacation_mode_source"] not in _VSRC:
                connection.send_error(msg["id"], "invalid_format", "Choose the last week or the last month.")
                return
            payload["vacation_mode_source"] = msg["vacation_mode_source"]
            # Someone chose. A routine from before the choice existed gets its
            # name (the monthly average), so a different choice is learned at
            # the next turn-on (vacation_mode.resume_relearns).
            if st.data.get("vacation_mode_pattern") and st.data.get("vacation_mode_pattern_source") not in _VSRC:
                payload["vacation_mode_pattern_source"] = "month"
        if "vacation_mode_enabled" in msg:
            # Admin-only: unlike a saved Whole House Preset (a one-shot,
            # user-initiated apply), this autonomously operates real lights
            # on a schedule while nobody may be home to notice something
            # wrong with it — a materially bigger lever than the rest of
            # this feature, same reasoning as telemetry_enabled/
            # espresense_companion_url above.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Vacation Mode")
                return
            payload["vacation_mode_enabled"] = bool(msg["vacation_mode_enabled"])
            # The vacation's own span: the pattern learns only from before
            # it began, and it is left out of every later build once closed
            # (vacation_mode.py, NEVER LEARN FROM ITSELF).
            import time as _time
            from .vacation_mode import resumable, switch_fields, who_from_connection
            _vac_now = _time.time()
            _vac_was = bool(st.data.get("vacation_mode_enabled"))
            if payload["vacation_mode_enabled"] and not _vac_was:
                _vac_event = "resumed" if resumable(st.data, _vac_now) else "on"
                _old_end = st.data.get("vacation_mode_end_at") or 0
                if _old_end and _old_end <= _vac_now and "vacation_mode_end_at" not in msg:
                    payload["vacation_mode_end_at"] = 0
            elif _vac_was and not payload["vacation_mode_enabled"]:
                _vac_event = "off"
                _vac_who = who_from_connection(hass, connection)
            payload.update(switch_fields({**st.data, **{k: v for k, v in payload.items()
                                                         if k in ("vacation_mode_source", "vacation_mode_pattern_source")}},
                                         payload["vacation_mode_enabled"], _vac_now,
                                         _vac_who if _vac_event == "off" else None))
        if "vacation_mode_intensity" in msg:
            payload["vacation_mode_intensity"] = max(5, min(100, int(msg["vacation_mode_intensity"])))
        # Guest tags (guest_tags.py): admin only — they track a person.
        if "guest_tags_enabled" in msg or "guest_retention_days" in msg:
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change guest tags")
                return
            if "guest_tags_enabled" in msg:
                payload["guest_tags_enabled"] = bool(msg["guest_tags_enabled"])
            if "guest_retention_days" in msg:
                from .guest_tags import RETENTION_CHOICES as _GRC  # noqa: PLC0415
                _days = int(msg["guest_retention_days"])
                if _days not in _GRC:
                    connection.send_error(msg["id"], "invalid_format", "Keep finished stays for 0, 7, 30 or 90 days")
                    return
                payload["guest_retention_days"] = _days
        # Yesterday at home (presence_coordinator.async_send_yesterday_home):
        # admin only, as guest tags are — it sends who came and went.
        _yh_keys = ("yesterday_home_enabled", "yesterday_home_time", "yesterday_home_target", "yesterday_home_lines")
        if any(k in msg for k in _yh_keys):
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Yesterday at home")
                return
            from .presence_coordinator import (  # noqa: PLC0415
                YESTERDAY_LINES, follow_target_allowed, yesterday_clock, yesterday_stamp_on,
            )
            if "yesterday_home_time" in msg:
                _yt = str(msg["yesterday_home_time"] or "").strip()
                if yesterday_clock(_yt) is None:
                    connection.send_error(msg["id"], "invalid_format", "The time must be HH:MM")
                    return
                payload["yesterday_home_time"] = _yt
            if "yesterday_home_target" in msg:
                _ytg = str(msg["yesterday_home_target"] or "").strip()
                if len(_ytg) > 120 or not follow_target_allowed(_ytg):
                    connection.send_error(msg["id"], "invalid_format", "That is not a notification target")
                    return
                payload["yesterday_home_target"] = _ytg
            if "yesterday_home_lines" in msg:
                _yl = [w for w in YESTERDAY_LINES if w in msg["yesterday_home_lines"]]
                payload["yesterday_home_lines"] = _yl
            if "yesterday_home_enabled" in msg:
                payload["yesterday_home_enabled"] = bool(msg["yesterday_home_enabled"])
                # Turned on after today's time: the first message comes at
                # the time tomorrow, not at once.
                if payload["yesterday_home_enabled"] and not st.data.get("yesterday_home_enabled"):
                    _ystamp = yesterday_stamp_on(hass, {**st.data, **payload})
                    if _ystamp is not None:
                        payload["yesterday_home_sent_day"] = _ystamp
        # Tell a person (tell.py): admin only, as guest tags are — it says and
        # holds what people in the house write to each other.
        if "tell_enabled" in msg or "tell_tts_entity" in msg or "tell_quiet" in msg:
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Tell a person")
                return
            if "tell_tts_entity" in msg:
                _tts = str(msg["tell_tts_entity"] or "").strip()
                if _tts and not re.fullmatch(r"tts\.[a-z0-9_]{1,200}", _tts):
                    connection.send_error(msg["id"], "invalid_format", "That is not a text-to-speech entity")
                    return
                payload["tell_tts_entity"] = _tts
            if "tell_quiet" in msg:
                from .guest_tags import valid_quiet as _valid_quiet  # noqa: PLC0415
                _tq = str(msg["tell_quiet"] or "").strip()
                if not _valid_quiet(_tq):
                    connection.send_error(msg["id"], "invalid_format", "Quiet hours are HH:MM-HH:MM.")
                    return
                payload["tell_quiet"] = _tq
            if "tell_enabled" in msg:
                payload["tell_enabled"] = bool(msg["tell_enabled"])
        # Lights follow people (lights_follow.py; its switch is with the others
        # below): what is kept of the rooms and people. Anything that is not a
        # light, a sensor, a time or a known choice is dropped.
        if "lights_follow_rooms" in msg or "lights_follow_people" in msg:
            from .lights_follow import clean_people as _lf_people, clean_rooms as _lf_rooms  # noqa: PLC0415
            if "lights_follow_rooms" in msg:
                payload["lights_follow_rooms"] = _lf_rooms(msg["lights_follow_rooms"])
            if "lights_follow_people" in msg:
                payload["lights_follow_people"] = _lf_people(msg["lights_follow_people"])
        # Room controls' matches (views/room_controls.js): an administrator's, as the frontend's Save is.
        if "room_audio_matches" in msg or "room_audio_ha_speakers" in msg or "room_audio_matched" in msg \
                or "room_audio_speakers" in msg or "room_audio_sources" in msg or "room_audio_limits" in msg:
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can match players to rooms")
                return
            # The owner's tidy-up in the same card: each player's sources and its volume limit.
            if "room_audio_sources" in msg:
                payload["room_audio_sources"] = clean_room_audio_sources(msg["room_audio_sources"])
            if "room_audio_limits" in msg:
                payload["room_audio_limits"] = clean_room_audio_limits(msg["room_audio_limits"])
            if "room_audio_matches" in msg:
                payload["room_audio_matches"] = clean_room_audio_matches(msg["room_audio_matches"])
            if "room_audio_ha_speakers" in msg:
                payload["room_audio_ha_speakers"] = bool(msg["room_audio_ha_speakers"])
            if "room_audio_matched" in msg:
                payload["room_audio_matched"] = bool(msg["room_audio_matched"])
            if "room_audio_speakers" in msg:
                payload["room_audio_speakers"] = bool(msg["room_audio_speakers"])
        # Energy (energy.py): an administrator's, every setting of it: its own switch (it starts the samples' store and
        # the report's section for the whole house), the classic layout's map switch, how long a room stays empty
        # before it counts (clamped to 1-240 minutes), the always-on list and who was home at spikes.
        if any(k in msg for k in ("energy_enabled", "atlas_energy_enabled", "energy_empty_after_min")):
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Energy's settings")
                return
            if "energy_enabled" in msg:
                payload["energy_enabled"] = bool(msg["energy_enabled"])
            if "atlas_energy_enabled" in msg:
                payload["atlas_energy_enabled"] = bool(msg["atlas_energy_enabled"])
            if "energy_empty_after_min" in msg:
                from .energy import EMPTY_MIN_MAX as _en_max  # noqa: PLC0415
                payload["energy_empty_after_min"] = max(1, min(_en_max, int(msg["energy_empty_after_min"])))
        if "energy_always_on" in msg or "energy_spikes_enabled" in msg:
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Energy's always-on list and spike timeline")
                return
            if "energy_always_on" in msg:
                from .energy import clean_always_on as _en_always  # noqa: PLC0415
                payload["energy_always_on"] = _en_always(msg["energy_always_on"])
            if "energy_spikes_enabled" in msg:
                payload["energy_spikes_enabled"] = bool(msg["energy_spikes_enabled"])
        # The trip options (vacation_mode.OPTION_DEFAULTS): admin-only like
        # Vacation Mode itself — an end date or a pause can stop it.
        _vac_opts = ("vacation_mode_dark_only", "vacation_mode_dark_offset_min", "vacation_mode_end_at",
                     "vacation_mode_pause_home", "vacation_mode_bedtime", "vacation_mode_max_on_min",
                     "vacation_mode_max_lights", "vacation_mode_anchors")
        if any(k in msg for k in _vac_opts):
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change Vacation Mode")
                return
            import time as _time
            from .vacation_mode import DARK_OFFSET_RANGE, END_AT_MAX_S, MAX_ON_RANGE, bedtime_minutes
            if "vacation_mode_dark_only" in msg:
                payload["vacation_mode_dark_only"] = bool(msg["vacation_mode_dark_only"])
            if "vacation_mode_dark_offset_min" in msg:
                payload["vacation_mode_dark_offset_min"] = max(DARK_OFFSET_RANGE[0],
                                                               min(DARK_OFFSET_RANGE[1], int(msg["vacation_mode_dark_offset_min"])))
            if "vacation_mode_end_at" in msg:
                _end = float(msg["vacation_mode_end_at"] or 0)
                if _end and not (_time.time() < _end <= _time.time() + END_AT_MAX_S):
                    connection.send_error(msg["id"], "invalid_format", "The end date must be in the next year")
                    return
                payload["vacation_mode_end_at"] = _end if _end else 0
            if "vacation_mode_pause_home" in msg:
                payload["vacation_mode_pause_home"] = bool(msg["vacation_mode_pause_home"])
            if "vacation_mode_bedtime" in msg:
                _bed = str(msg["vacation_mode_bedtime"] or "").strip()
                if _bed and bedtime_minutes(_bed) is None:
                    connection.send_error(msg["id"], "invalid_format", "Bedtime must be HH:MM between 17:00 and 03:00")
                    return
                payload["vacation_mode_bedtime"] = _bed
            if "vacation_mode_max_on_min" in msg:
                _mx = int(msg["vacation_mode_max_on_min"] or 0)
                payload["vacation_mode_max_on_min"] = 0 if _mx <= 0 else max(MAX_ON_RANGE[0], min(MAX_ON_RANGE[1], _mx))
            if "vacation_mode_max_lights" in msg:
                from .vacation_mode import MAX_LIGHTS_RANGE  # noqa: PLC0415
                _ml = int(msg["vacation_mode_max_lights"] or 0)
                payload["vacation_mode_max_lights"] = (0 if _ml <= 0
                                                       else max(MAX_LIGHTS_RANGE[0], min(MAX_LIGHTS_RANGE[1], _ml)))
            if "vacation_mode_anchors" in msg:
                # Lights only, never a lock or a cover (anchor_ids holds it
                # again at every tick); at most ANCHORS_MAX.
                from .vacation_mode import anchor_ids  # noqa: PLC0415
                payload["vacation_mode_anchors"] = anchor_ids({"vacation_mode_anchors": msg["vacation_mode_anchors"]})
        if "lights_isolux" in msg:
            payload["lights_isolux"] = bool(msg["lights_isolux"])
        if "lights_automorph_enabled" in msg:
            payload["lights_automorph_enabled"] = bool(msg["lights_automorph_enabled"])
        if "lights_automorph_room_pct" in msg:
            payload["lights_automorph_room_pct"] = max(0, min(100, int(msg["lights_automorph_room_pct"])))
        if "lights_automorph_hardness" in msg:
            payload["lights_automorph_hardness"] = max(-100, min(100, int(msg["lights_automorph_hardness"])))
        if "lights_automorph_style" in msg:
            payload["lights_automorph_style"] = _normalize_automorph_style(msg["lights_automorph_style"])
        if "lights_automorph_subtlety" in msg:
            payload["lights_automorph_subtlety"] = max(0, min(100, int(msg["lights_automorph_subtlety"])))
        if "lights_showcase_theme" in msg:
            payload["lights_showcase_theme"] = _normalize_showcase_theme(msg["lights_showcase_theme"])
        if "lights_showcase_presets" in msg:
            payload["lights_showcase_presets"] = _sanitize_showcase_presets(msg["lights_showcase_presets"])
        if "whole_house_presets" in msg:
            payload["whole_house_presets"] = _sanitize_whole_house_presets(msg["whole_house_presets"])
        if "light_shapes" in msg and isinstance(msg["light_shapes"], dict):
            # A non-dict is ignored, not stored as empty — same discipline
            # as every other dict-shaped setting here: a malformed payload
            # must never wipe out what's already saved.
            payload["light_shapes"] = _sanitize_light_shapes(msg["light_shapes"])
        if "light_type_overrides" in msg:
            # entity_id -> forced class (wled/partition/plain), same discipline
            # as light_shapes above: closed vocabulary, light.* keys only,
            # "auto" is expressed by omitting the entity. A Pro feature — the
            # frontend only offers the control at pro and ignores the stored
            # map below pro, but the storage itself is tier-blind like every
            # other setting (data survives a lapsed licence).
            raw = msg["light_type_overrides"]
            if isinstance(raw, dict):
                payload["light_type_overrides"] = {
                    str(k): str(v) for k, v in raw.items()
                    if str(v) in LIGHT_TYPE_OVERRIDE_KINDS and str(k).startswith("light.")
                }
        if "door_opener_ids" in msg:
            # A flat allowlist, not a classifier: cover./switch./button./
            # script. cover nearly every domain in the house (raw device
            # relays especially give no reliable hint they open a door
            # rather than run a pump), so — unlike light_type_overrides'
            # closed vocabulary of forced CLASSES — this is a closed
            # vocabulary of DOMAINS only, and membership itself is the
            # entire signal: 2026-09-22, confirming two real
            # garage-door relays as the motivating case ("Upper Garage Car
            # Door"/"Upper Garage Truck Door", switch.* with no
            # device_class of their own to test against). script. joined
            # the same day — his own script.garage_door_car/_truck, likely
            # the CORRECT thing to trigger rather than the raw relay
            # underneath it, whatever sequencing those scripts do.
            raw = msg["door_opener_ids"]
            if isinstance(raw, list):
                payload["door_opener_ids"] = sorted({
                    str(eid) for eid in raw
                    if isinstance(eid, str) and eid.startswith(("cover.", "switch.", "button.", "script."))
                })
        if "door_composites" in msg:
            # The receipt for Devices -> Door Openers' "build from relays"
            # wizard — every HA object (script/automation/template entity/
            # helper) the frontend created for one composite, so a later
            # Remove can delete exactly those objects via the same REST/WS
            # calls that created them. The frontend owns the shape entirely
            # (it both writes and reads this list); the backend only keeps
            # entries that are at minimum a dict with a string "id", so a
            # malformed message can't wedge garbage into storage.
            raw = msg["door_composites"]
            if isinstance(raw, list):
                payload["door_composites"] = [
                    c for c in raw if isinstance(c, dict) and isinstance(c.get("id"), str)
                ]
        if "object_history_days" in msg:
            _days = int(msg["object_history_days"])
            payload["object_history_days"] = (
                _days if _days in _OBJECT_HISTORY_DAY_CHOICES else _OBJECT_HISTORY_DAYS_DEFAULT
            )
        if "adaptive_learning_enabled" in msg:
            payload["adaptive_learning_enabled"] = bool(msg["adaptive_learning_enabled"])
        if "adaptive_floor_detection" in msg:
            payload["adaptive_floor_detection"] = bool(msg["adaptive_floor_detection"])
        if "advanced_extra_tabs" in msg:
            valid = {"devices","bluetooth","presence","monitor","qa","sandbox"}
            if not all(isinstance(t, str) for t in msg["advanced_extra_tabs"]):
                connection.send_error(msg["id"], "invalid_format", "The tabs to add must be a list of tab names.")
                return
            payload["advanced_extra_tabs"] = [t for t in msg["advanced_extra_tabs"] if t in valid]
        if "ui_skin" in msg:
            # Anything unrecognised falls back to classic, so a bad value can
            # never leave someone stranded on a skin that failed to load.
            _skin = str(msg["ui_skin"] or "").strip().lower()
            payload["ui_skin"] = _skin if _skin in ("classic", "2025") else "classic"
        if "theme_palette" in msg:
            # day_theme.js PALETTES; anything else is Night.
            _pal = str(msg["theme_palette"] or "").strip().lower()
            payload["theme_palette"] = _pal if _pal in THEME_PALETTES else ""
        for key in ("ha_entity_tracker_enabled", "ha_entity_area_enabled",
                    "ha_entity_distance_enabled", "ha_entity_scanner_distance_enabled",
                    "mqtt_publish_enabled", "espresense_mqtt_enabled", "tasmota_ble_enabled", "aggressive_ble_reseed",
                    "ha_entity_occupancy_enabled", "subzones_enabled", "screens_remote_enabled",
                    "overview_atlas", "lights_panel_enabled", "panels_admin_only", "atlas_emergency_button", "atlas_live_colours", "bermuda_ignore", "bright_reveal_presence",
                    "atlas_weather_enabled", "atlas_alert_pulse", "emergency_notify", "atlas_heatmap_enabled", "atlas_audio_enabled", "atlas_shades_enabled", "atlas_thermostats_enabled",
                    "atlas_3d_enabled", "atlas_3d_people", "atlas_3d_tags", "atlas_3d_library",
                    "atlas_3d_weather", "atlas_3d_showcase", "atlas_3d_contrast", "ai_photos_enabled", "ai_stairs_enabled", "ai_plans_enabled", "ai_plan_build_enabled",
                    "tags_room_events_enabled", "tags_nfc_identify_enabled",
                    "tags_phone_autolink_enabled", "quiet_mode", "units_feet", "light_theme", "day_theme", "theme_follow_sun", "wall_pixel_shift", "wall_fully", "wall_night_low_fps",
                    "beacon_auto_calibrate", "beacon_auto_told", "overview_persistent_pins", "overview_show_walls",
                    "overview_show_outdoor", "overview_show_trails",
                    "overview_2d_mode", "beacon_profiling_enabled",
                    "walk_to_identify_enabled",
                    "radio_map_enabled", "distortion_map_enabled",
                    "roomplan_import_enabled", "vacuum_import_enabled",
                    "rssi_capture_enabled",
                    "phone_wizard_enabled", "iphone_irk_guide", "mac_rotation_bridging",
                    "apple_auto_classify", "low_memory_mode", "optimize_for_scale", "ripple_enabled", "atlas_ripple_enabled",
                    "lights_follow_enabled"):
            if key in msg:
                payload[key] = bool(msg[key])
        if "beacon_auto_calibrate" in payload:
            # Pressed, on or off: somebody's choice from here on (settings_store.auto_points_stamp, the usage report).
            payload["beacon_auto_by"] = "chosen"
        if "atlas_3d_enabled" in payload:
            # Live Aboard switched, on or off: a choice, so the free basics' once never runs over it
            # (settings_store.free_basics_3d_once).
            payload["atlas_3d_default_v1_applied"] = True
        if "license_tier_override" in msg:
            # A supported way to LOOK at a lower tier from a Pro install — the
            # free experience is the one path a Pro developer can never notice
            # is broken otherwise. It can only lower the effective tier
            # (licence.effective_tier), so it is not a way past the licence.
            from .licence import TIERS  # noqa: PLC0415
            _ov = str(msg["license_tier_override"] or "").strip().lower()
            if _ov and _ov not in TIERS:
                connection.send_error(msg["id"], "invalid_format",
                                      'The tier to look at is "free", "bright" or "pro", or empty for no override')
                return
            payload["license_tier_override"] = _ov
        if "forensics_enabled" in msg:
            # Enabling requires an activated key with PadSpan Pro or the
            # Forensics add-on (set via padspan_ha/forensics_license_activate).
            # Disabling is always allowed.
            _want = bool(msg["forensics_enabled"])
            if _want and not _addon_after(hass, st, msg, "forensics"):
                _want = False      # same gate as everywhere else: expiry included
            payload["forensics_enabled"] = _want
        if "forensics_retention_days" in msg:
            from .forensics_store import RETENTION_CHOICES, DEFAULT_RETENTION_DAYS
            _fd = int(msg["forensics_retention_days"])
            payload["forensics_retention_days"] = _fd if _fd in RETENTION_CHOICES else DEFAULT_RETENTION_DAYS
        if "rssi_capture_retention_days" in msg:
            from .capture_store import RETENTION_CHOICES as _CAP_RC, DEFAULT_RETENTION_DAYS as _CAP_RD
            _cd = int(msg["rssi_capture_retention_days"])
            payload["rssi_capture_retention_days"] = _cd if _cd in _CAP_RC else _CAP_RD
        if "presence_poll_interval_s" in msg:
            payload["presence_poll_interval_s"] = max(1, min(60, int(msg["presence_poll_interval_s"])))
        if "low_power_refresh_s" in msg:
            payload["low_power_refresh_s"] = int(_clamped(msg["low_power_refresh_s"], 10, 60, 0, zero_ok=True))
        if "ble_reseed_interval_s" in msg:
            payload["ble_reseed_interval_s"] = max(1, min(60, int(msg["ble_reseed_interval_s"])))
        if "positioning_algorithm" in msg:
            algo = str(msg["positioning_algorithm"]).strip().lower()
            if algo not in ("knn", "rf"):
                connection.send_error(msg["id"], "invalid_format",
                                      'The positioning method is "knn" (matched to calibration points) '
                                      'or "rf" (the learned model)')
                return
            payload["positioning_algorithm"] = algo
        if "beacon_tune_disabled" in msg:
            payload["beacon_tune_disabled"] = _texts(msg["beacon_tune_disabled"])
        if "beacon_group_overrides" in msg:
            payload["beacon_group_overrides"] = _text_map(msg["beacon_group_overrides"])
        if "distance_stationary_devices" in msg:
            payload["distance_stationary_devices"] = _texts(msg["distance_stationary_devices"])
        if "onboarding_completed" in msg:
            payload["onboarding_completed"] = bool(msg["onboarding_completed"])
        if "accuracy_tips_hidden" in msg:
            from .setup_checks import TIPS as _TIPS  # noqa: PLC0415
            raw = msg["accuracy_tips_hidden"]
            payload["accuracy_tips_hidden"] = sorted({str(x) for x in raw if str(x) in _TIPS or str(x) == "all"}) if isinstance(raw, list) else []
        if "setup_progress" in msg:
            from .setup_checks import clean_setup_progress  # noqa: PLC0415
            payload["setup_progress"] = clean_setup_progress(msg["setup_progress"])
        if "tips_enabled" in msg:
            # The whole house's tips: an administrator's call. Anyone else's "No more tips" is their own browser's
            # (views/tips.js localOff); their dismissals still go in tips_state, which only grows.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can turn tips on or off for the whole house")
                return
            payload["tips_enabled"] = bool(msg["tips_enabled"])
        if "tips_state" in msg:
            # Added to what is kept, never in place of it (tips.merge_state): a browser's stale copy, another
            # device's or an empty {} can't bring a seen tip back.
            from .tips import merge_state as _merge_tips  # noqa: PLC0415
            payload["tips_state"] = _merge_tips(st.data.get("tips_state"), msg["tips_state"])
        if "espresense_companion_url" in msg:
            # Admin-only (Phase 2i security audit, 2026-09-19): this URL is
            # later fetched server-side, verbatim, by the admin-only
            # espresense_companion_import command — a non-admin account
            # staging an arbitrary host here (internal, a cloud metadata
            # address) and waiting for an admin to click Import was the
            # actual attack shape found. Same gate as telemetry_enabled above.
            _user = getattr(connection, "user", None)
            if _user is not None and getattr(_user, "is_admin", True) is False:
                connection.send_error(msg["id"], "unauthorized", "Only an administrator can change the ESPresense Companion URL")
                return
            _url = _companion_url(msg["espresense_companion_url"])
            if _url is None:
                connection.send_error(msg["id"], "invalid_format",
                                      "The ESPresense Companion URL must start with http:// or https://")
                return
            # This machine itself or a link-local address, said now; the
            # import judges again on what the name resolves to.
            _why = address_refusal(urlsplit(_url).hostname or "") if _url else None
            if _why:
                connection.send_error(msg["id"], "address_refused",
                                      f"PadSpan does not fetch from that address: it is {_why}. Give ESPresense "
                                      "Companion's own address on your home network, for example http://192.168.1.50:8267.")
                return
            payload["espresense_companion_url"] = _url
        if "espresense_topic_prefix" in msg:
            _raw_prefix = str(msg["espresense_topic_prefix"]).strip().strip("/").replace("#", "").replace("+", "")
            if _raw_prefix:
                payload["espresense_topic_prefix"] = _raw_prefix
        if "espresense_room_map" in msg:
            payload["espresense_room_map"] = _text_map(msg["espresense_room_map"])
        # ── Occupancy estimation controls ──────────────────────────────────
        # occupancy_multiplier/occupancy_dwell_min: in the schema since
        # 2026-11-22 (they were handled here but refused by it). The panel
        # sends neither; Health's fabric check shows occupancy_multiplier
        # (ws_fabric.py) and nothing reads occupancy_dwell_min yet.
        if "occupancy_multiplier" in msg:
            payload["occupancy_multiplier"] = max(0.5, min(10.0, float(msg["occupancy_multiplier"])))
        if "occupancy_dwell_min" in msg:
            payload["occupancy_dwell_min"] = max(0.0, min(60.0, float(msg["occupancy_dwell_min"])))
        if "occupancy_cluster_threshold" in msg:
            payload["occupancy_cluster_threshold"] = max(2.0, min(30.0, float(msg["occupancy_cluster_threshold"])))
        if "occupancy_hybrid_enabled" in msg:
            payload["occupancy_hybrid_enabled"] = bool(msg["occupancy_hybrid_enabled"])
        if "visitors_24h_enabled" in msg:
            payload["visitors_24h_enabled"] = bool(msg["visitors_24h_enabled"])
        if "padspan_automations" in msg:
            # Validate and sanitize each rule. Security-relevant, not just
            # tidy input: presence_coordinator.py executes these unattended
            # on a BLE arrive/depart trigger via
            # hass.services.async_call(domain-from-entity_id, action, ...)
            # with no allowlist of its own — found in the Phase 2i security
            # audit, 2026-09-19. Before this, ANY domain/service pair a
            # client stored would fire (lock.unlock, alarm_control_panel.
            # alarm_disarm, ...), and this command has no require_admin, so
            # any signed-in non-admin HA account (the padspan-ha panel is
            # itself require_admin=False) could wire a lock or an alarm
            # panel to a BLE presence trigger with zero human confirmation.
            # The UI (settings.js) has only ever offered turn_on/turn_off
            # against light./switch./scene./script. entities — this is the
            # SAME allowlist, enforced server-side rather than trusted from
            # the client that's supposed to be the only one using it.
            _clean_rules = []
            for r in (msg["padspan_automations"] or []):
                if not isinstance(r, dict):
                    continue
                _action = str(r.get("action", ""))[:20]
                _eid = str(r.get("entity_id", ""))[:120]
                _domain = _eid.split(".", 1)[0] if "." in _eid else ""
                if _action not in ("turn_on", "turn_off") or _domain not in (
                    "light", "switch", "scene", "script"
                ):
                    continue
                if _domain == "scene" and _action == "turn_off":
                    continue  # HA has no scene.turn_off: the rule could never run
                _clean_rules.append({
                    "id": str(r.get("id", "")),
                    "trigger": str(r.get("trigger", ""))[:10],
                    "device_key": str(r.get("device_key", "")),
                    "device_label": str(r.get("device_label", ""))[:80],
                    "action": _action,
                    "entity_id": _eid,
                    "enabled": bool(r.get("enabled", True)),
                })
            payload["padspan_automations"] = _clean_rules
        # Every key is accepted. The steps set aside run now, in the order
        # their keys were read, and before the save as they always have: each
        # reads the settings as they were before this message.
        for _step in once_accepted:
            _stepped = _step()
            if inspect.isawaitable(_stepped):
                await _stepped
        # A Follow or Unfollow is merged into the list as it is NOW, after the steps above waited: one
        # from another screen in between is kept.
        if _follow_merge is not None and "followed_addrs" not in msg:
            payload["followed_addrs"] = _follow_merge(st.data.get("followed_addrs") or [])
        _tel_before = bool(st.data.get("telemetry_enabled"))
        _admins_before = bool(st.data.get("panels_admin_only"))
        _secure_before = entities_hidden(hass)
        await st.async_set(**payload)

        # ── Live Aboard turned on → its heights join the placement records
        # (house3d_heights.py: a no-op when there is nothing left to move).
        if msg.get("atlas_3d_enabled") is True:
            from .house3d_heights import async_move_heights  # noqa: PLC0415
            hass.async_create_task(async_move_heights(hass))

        # ── PadSpan for administrators only, switched → both panels are handed to Home Assistant again with it, so
        # every open sidebar follows now, without a restart (#114).
        if bool(st.data.get("panels_admin_only")) != _admins_before:
            from .panel import async_setup_panel  # noqa: PLC0415
            try:
                await async_setup_panel(hass)
            except Exception as err:
                _LOGGER.warning("The sidebar could not be changed: %s. Restart Home Assistant for the new choice to take effect", err)

        # ── Enhanced security switched, or the one question answered "Keep it on" → every PadSpan entity shows its
        # attributes as they now are, at once (entity_attributes.py): while hidden, none of their radio data.
        from . import entity_attributes  # noqa: PLC0415
        entity_attributes.rewrite_if_switched(hass, _secure_before)

        # ── A leak choice saved: "Not a leak sensor" ends its alarm at once,
        # quietly; a sensor now counted while wet latches (flood_latch.py). The
        # same for the Atlas's old rain sensor, a leak sensor again.
        if _leak_choice is not None:
            from .flood_latch import async_choice_saved  # noqa: PLC0415
            await async_choice_saved(hass, *_leak_choice)
        if _old_rain:
            from .flood_latch import async_counted_now  # noqa: PLC0415
            await async_counted_now(hass, _old_rain, False)

        # ── Vacation Mode switched → counted; switched off → the house is
        # told who did it (vacation_mode.async_notify_turned_off).
        if _vac_event:
            from .telemetry import bump  # noqa: PLC0415
            from .vacation_mode import announce  # noqa: PLC0415
            announce(hass, _vac_event != "off", {"on": "panel", "resumed": "resumed", "off": "panel"}[_vac_event])
            if _vac_event == "on":
                bump(hass, "vacation_on")
            elif _vac_event == "resumed":
                bump(hass, "vacation_resumed")
            else:
                bump(hass, "vacation_off_panel")
                from .vacation_mode import async_notify_turned_off  # noqa: PLC0415

                async def _vac_notice() -> None:
                    if await async_notify_turned_off(hass, _vac_who, _vac_now):
                        bump(hass, "vacation_off_notified")
                    else:
                        bump(hass, "vacation_off_not_pushed")
                hass.async_create_task(_vac_notice())
        elif any(k in payload for k in ("vacation_mode_end_at", "vacation_mode_pause_home", "vacation_mode_dark_only",
                                         "vacation_mode_bedtime", "vacation_mode_max_on_min",
                                         "vacation_mode_max_lights", "vacation_mode_anchors", "vacation_mode_source")):
            from .vacation_mode import refresh_status  # noqa: PLC0415
            refresh_status(hass)

        # ── Guest tags turned on or off: the guest-home entity and the panel follow.
        if "guest_tags_enabled" in payload:
            from .guest_tags import refresh as _guest_refresh  # noqa: PLC0415
            _guest_refresh(hass)

        # ── Different people over the day switched: on starts an empty log from
        # now; off stops it and removes it, from memory and disk (visitor_log.py).
        if "visitors_24h_enabled" in payload:
            from .visitor_log import async_apply_setting as _visitors_apply  # noqa: PLC0415
            await _visitors_apply(hass)

        # ── Tell a person switched off: what waited goes, its text with it (tell.py).
        if payload.get("tell_enabled") is False:
            from .tell import async_clear as _tell_clear  # noqa: PLC0415
            await _tell_clear(hass)

        # ── Bright: presence revealed or hidden → it polls, or stops
        if "bright_reveal_presence" in payload:
            from . import PLATFORMS, presence_keepalive  # noqa: PLC0415
            if not PLATFORMS:
                presence_keepalive(hass, payload["bright_reveal_presence"])

        # ── Usage report turned on or off with a licence key → the licence
        # server hears now, not at tomorrow's check: a key on more than two
        # homes needs every home's report on (update_check._revalidate_license,
        # the daily check itself; it never clears the key).
        if ("telemetry_enabled" in payload and payload["telemetry_enabled"] != _tel_before
                and str(st.data.get("forensics_license_key") or "").strip()):
            from .update_check import _revalidate_license  # noqa: PLC0415
            hass.async_create_task(_revalidate_license(hass))

        # ── Excluded scanners changed → retrain the forest (issue #59) ───────
        # k-NN masks per query, but the Random Forest bakes its feature columns
        # in at training time: without a retrain the masked scanner would keep
        # its column (and its influence on every split) until the next
        # calibration edit. Retraining reads the new exclusion set and rebuilds
        # from the untouched stored samples, so this is reversible either way.
        # It trains (in the background) only when the setting uses the forest;
        # otherwise it is marked out of date.
        if "excluded_scanners" in msg:
            try:
                _cal_ex = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
                if _cal_ex:
                    _cal_ex.rf_points_changed()
            except Exception as _ex_err:
                _quiet_error("ws_settings:set_excluded_scanners")
                _LOGGER.debug("Excluded-scanner retrain: %s", _ex_err)

        # ── Positioning switched to the Random Forest → it trains now, in the
        # background, after the save so it reads the new setting; positioning
        # matches calibration points (k-NN) until it is trained.
        if payload.get("positioning_algorithm") == "rf":
            try:
                _cal_rf = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
                if _cal_rf:
                    _cal_rf.rf_train_if_used()
            except Exception as _rf_err:
                _quiet_error("ws_settings:set_positioning_algorithm")
                _LOGGER.debug("Random Forest training on switch: %s", _rf_err)

        # ── Tasmota BLE toggle (tasmota_ble.py) ───────────────────────────────
        if "tasmota_ble_enabled" in msg:
            try:
                from .tasmota_ble import DATA_TASMOTA_BLE, async_setup_tasmota_ble  # noqa: PLC0415
                if bool(msg["tasmota_ble_enabled"]):
                    if DATA_TASMOTA_BLE not in hass.data.get(DOMAIN, {}):
                        hass.async_create_task(async_setup_tasmota_ble(hass))
                else:
                    _tb = hass.data.get(DOMAIN, {}).pop(DATA_TASMOTA_BLE, None)
                    if _tb:
                        hass.async_create_task(_tb.async_stop())
            except Exception:
                _quiet_error("ws_settings:set_tasmota")
                pass

        # ── Dynamic ESPresense MQTT toggle ───────────────────────────────────
        if "espresense_mqtt_enabled" in msg:
            try:
                if bool(msg["espresense_mqtt_enabled"]):
                    _prefix = st.data.get("espresense_topic_prefix", "espresense")
                    from .espresense_mqtt import async_setup_espresense_mqtt
                    hass.async_create_task(async_setup_espresense_mqtt(hass, _prefix))
                else:
                    _esp = hass.data.get(DOMAIN, {}).pop(DATA_ESPRESENSE_MQTT, None)
                    if _esp:
                        hass.async_create_task(_esp.async_stop())
            except Exception:
                _quiet_error("ws_settings:set_espresense")
                pass

        # ── Toggle existing PadSpan entities in HA registry ──────────────────
        _entity_keys = {
            "ha_entity_tracker_enabled": "__tracker",
            "ha_entity_area_enabled": "__area",
            "ha_entity_distance_enabled": "__distance",
            "ha_entity_scanner_distance_enabled": "__dist__",
        }
        _toggled_any = False
        for _skey, _suffix in _entity_keys.items():
            if _skey not in msg:
                continue
            _enabled = bool(msg[_skey])
            try:
                _er = entity_registry.async_get(hass)
                _disabler = entity_registry.RegistryEntryDisabler.INTEGRATION
                for _entry in list(_er.entities.values()):
                    if _entry.platform != DOMAIN:
                        continue
                    _uid = _entry.unique_id or ""
                    # __dist__ matches scanner-distance; __distance matches global distance
                    # Make sure __distance doesn't match __dist__ entries
                    if _suffix == "__distance" and "__dist__" in _uid:
                        continue
                    if _suffix not in _uid:
                        continue
                    if _enabled and _entry.disabled_by == _disabler:
                        _er.async_update_entity(_entry.entity_id, disabled_by=None)
                        _toggled_any = True
                    elif not _enabled and _entry.disabled_by is None:
                        _er.async_update_entity(_entry.entity_id, disabled_by=_disabler)
                        _toggled_any = True
            except Exception:
                _quiet_error("ws_settings:set_toggle_entities")
                _LOGGER.debug("Failed to toggle entities for %s", _skey, exc_info=True)
    _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"settings": _get_settings(hass, connection)})
