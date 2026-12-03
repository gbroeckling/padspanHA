# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The trial's end card: what this house used that stops when its PadSpan Pro trial does (the owner's plan, 2026-11-24).

The card itself is the panel's (views/trial_end.js): in the trial's last week, and on its last day, it names at most
four things this install has set up or used with Pro, most significant first, then the price. This module reads them
from the install's OWN saved data (the settings, the lights' records, the 3D house's file, Forensics' recordings), so
it works for a trial that started before it existed. Words and counts only (USED_WORDS): never a name, an entity id or
an address. padspan_ha/trial_end_used answers an administrator with {"used": {word: count}}; a yes-or-no thing counts 1.

Left out, so the card never names them as stopping:
  - what is free (licence.free_basics, from December 1): placing lights and devices, the plain wall screen and the 3D
    house's basics (no word here is one of them);
  - what an add-on key kept aside for the trial still covers when it stops (license_addons_kept: it comes back then);
  - an add-on not on sale at that moment (its features stay everyone's: views/editions.js addonGate).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DATA_FORENSICS, DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

# Most significant first: what a house set up by hand and would miss most, then what it switched on, then what it
# opened. views/trial_end.js USED_WORDS is the same list in the same order (tests/test_trial_end.py).
USED_WORDS: tuple[str, ...] = (
    "furnish",          # furniture placed in the 3D house (Furnish): a count
    "fixture_shapes",   # lights with a fixture shape, size or angle: a count
    "audio",            # Audio on the map (atlas_audio_enabled)
    "vacuum",           # the robot vacuum's map and card (vacuum_import_enabled)
    "people_3d",        # people in the 3D house (atlas_3d_people)
    "showcase",         # the Showcase look (lights_showcase)
    "lighting",         # power teams, the light glow, WLED's Advanced controls
    "wall_dim",         # the wall screen's night dimming (wall_night_dim)
    "climate",          # the Heatmap or the rooms' thermostats
    "vacation",         # Vacation Mode or Whole house presets
    "alarm",            # door and gate openers in their card
    "forensics",        # Forensics has recorded here
    "locate",           # Locate used (tips_state.used)
    "busy_times",       # Busy Times used (tips_state.used)
    "wifi",             # the Wi-Fi coverage map opened (tips_state.used)
    "timetravel",       # the day replayed on the Atlas (tips_state.used)
    "maps",             # AI map building (ai_plans_enabled)
    "looks",            # a Looks pack theme
    "atlas_overview",   # the Atlas as the Overview (overview_atlas)
)
# The add-on that holds each word's feature (licence.ADDONS); a word not here is PadSpan Pro's alone.
ADDON_OF: dict[str, str] = {
    "fixture_shapes": "lighting", "lighting": "lighting", "showcase": "looks", "looks": "looks", "audio": "audio",
    "vacuum": "vacuum", "climate": "climate", "vacation": "vacation", "alarm": "alarm", "forensics": "insights",
    "locate": "insights", "busy_times": "insights", "wifi": "wifi", "timetravel": "timetravel", "maps": "maps",
}
# The feature tips' ids (tips.IDS) a feature writes down itself when it is used (editions.js tipUsed).
_TIP_USED: dict[str, str] = {"locate": "locate", "busy_times": "busy_times", "wifi_coverage": "wifi",
                             "day_replay": "timetravel", "wled_controls": "lighting"}
CAP = 999                     # a count says "999" past this
_DEFAULT_SHAPE = "hex"        # model_store.LIGHT_PIN_DEFAULT_SHAPE: a light nobody gave a fixture shape


def _yes(v: Any) -> bool:
    return v is True


def _items(v: Any) -> list:
    return v if isinstance(v, list) else []


def fixture_lights(lights: Any) -> int:
    """Lights (light.*) whose record has a fixture shape other than the default, a size or an angle."""
    n = 0
    for eid, r in (lights.items() if isinstance(lights, dict) else ()):
        if not (isinstance(eid, str) and eid.startswith("light.") and isinstance(r, dict)):
            continue
        shape = str(r.get("shape") or _DEFAULT_SHAPE).strip().lower()
        if shape != _DEFAULT_SHAPE or r.get("width_cm") or r.get("height_cm") or r.get("rotation"):
            n += 1
    return n


def furniture(pieces: Any) -> int:
    """Pieces of furniture in the 3D house: stairs are the house, not furniture; a plan's suggestion not yet kept is
    nobody's yet."""
    n = 0
    for p in (pieces.values() if isinstance(pieces, dict) else ()):
        if not isinstance(p, dict) or "plan_ai_pending" in p:
            continue
        recipe = p.get("recipe") if isinstance(p.get("recipe"), dict) else {}
        if recipe.get("kind") != "stairs":
            n += 1
    return n


def used_counts(settings: dict[str, Any], *, lights: Any = None, pieces: Any = None, forensics_sessions: int = 0,
                stops_at: datetime | None = None) -> dict[str, int]:
    """{word: count} of what this house has set up or used with Pro that stops with the trial, in USED_WORDS order.
    `lights`: the lights' records (model.light_positions_m); `pieces`: the 3D house's furniture; `forensics_sessions`:
    what Forensics has recorded; `stops_at`: when the trial's features stop (for the add-on key kept aside)."""
    s = settings or {}
    tips_used = s.get("tips_state", {}).get("used") if isinstance(s.get("tips_state"), dict) else None
    tips_used = {_TIP_USED[i] for i in _items(tips_used) if i in _TIP_USED}
    got: dict[str, int] = {}

    def put(word: str, n: Any) -> None:
        if isinstance(n, bool):
            n = 1 if n else 0
        if isinstance(n, int) and n > 0:
            got[word] = min(got.get(word, 0) + n, CAP)

    put("furnish", furniture(pieces))
    put("fixture_shapes", fixture_lights(lights))
    put("audio", _yes(s.get("atlas_audio_enabled")))
    put("vacuum", _yes(s.get("vacuum_import_enabled")))
    put("people_3d", _yes(s.get("atlas_3d_people")))
    put("showcase", _yes(s.get("lights_showcase")))
    put("lighting", bool([t for t in _items(s.get("power_teams")) if isinstance(t, dict)])
        or _yes(s.get("lights_automorph_enabled")) or "lighting" in tips_used)
    try:
        dim = float(s.get("wall_night_dim") or 0)
    except (TypeError, ValueError):
        dim = 0.0
    put("wall_dim", dim > 0)
    put("climate", _yes(s.get("atlas_heatmap_enabled")) or _yes(s.get("atlas_thermostats_enabled")))
    put("vacation", _yes(s.get("vacation_mode_enabled")) or bool(_items(s.get("whole_house_presets"))))
    put("alarm", bool(_items(s.get("door_opener_ids"))))
    put("forensics", _yes(s.get("forensics_enabled")) and isinstance(forensics_sessions, int) and forensics_sessions > 0)
    for w in ("locate", "busy_times", "wifi", "timetravel"):
        put(w, w in tips_used)
    put("maps", _yes(s.get("ai_plans_enabled")))
    put("looks", _yes(s.get("day_theme")) or s.get("theme_palette") in ("graphite", "ocean", "dusk"))
    put("atlas_overview", _yes(s.get("overview_atlas")))
    return {w: got[w] for w in USED_WORDS if w in got and _stops(s, w, stops_at)}


def _stops(settings: dict[str, Any], word: str, when: datetime | None) -> bool:
    """Whether the word's feature stops with the trial: Pro's alone always; an add-on's unless it is not on sale then
    (still everyone's) or the add-on key kept aside for the trial holds it then (it comes back)."""
    addon = ADDON_OF.get(word)
    if addon is None:
        return True
    from .licence import addon_allowed, addon_on_sale  # noqa: PLC0415
    if not addon_on_sale(addon, when.timestamp() if when else None):
        return False
    kept = settings.get("license_addons_kept")
    if isinstance(kept, dict) and str(kept.get("forensics_license_key") or "").strip():
        return not addon_allowed(kept, True, addon, now=when)
    return True


async def async_used(hass: HomeAssistant) -> dict[str, int]:
    """used_counts from a running Home Assistant. A part that can't be read is left out, never guessed."""
    dom = hass.data.get(DOMAIN, {})
    st = dom.get(DATA_SETTINGS)
    settings = (getattr(st, "data", None) or {}) if st else {}
    lights = None
    try:
        mdl = dom.get(DATA_MODEL)
        lights = mdl.light_positions_m() if mdl is not None else None
    except Exception:
        _quiet_error("trial_end:lights")
    pieces = None
    try:
        from .house3d_store import async_get_store  # noqa: PLC0415
        pieces = (await async_get_store(hass)).data.get("pieces")
    except Exception:
        _quiet_error("trial_end:house3d")
    sessions = 0
    try:
        fs = dom.get(DATA_FORENSICS)
        sessions = int((fs.stats() if fs is not None else {}).get("session_count") or 0)
    except Exception:
        _quiet_error("trial_end:forensics")
    stops_at = None
    try:
        from .ws_common import _pro_expiry_state  # noqa: PLC0415
        when = _pro_expiry_state(hass).get("stops_at")
        stops_at = datetime.fromisoformat(when) if when else None
        if stops_at is not None and stops_at.tzinfo is None:
            stops_at = stops_at.replace(tzinfo=timezone.utc)
    except Exception:
        _quiet_error("trial_end:stops_at")
    return used_counts(settings, lights=lights, pieces=pieces, forensics_sessions=sessions, stops_at=stops_at)


@websocket_api.websocket_command({"type": "padspan_ha/trial_end_used"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_trial_end_used(hass: HomeAssistant, connection, msg) -> None:
    """What this house used that stops with its trial, for the trial's end card: {"used": {word: count}}."""
    connection.send_result(msg["id"], {"used": await async_used(hass)})
