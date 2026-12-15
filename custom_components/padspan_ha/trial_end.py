# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The trial's end card: what this house used that stops when its PadSpan Pro trial does (the owner's plan, 2026-11-24).

The card itself is the panel's (views/trial_end.js): in the week before the trial key's date, and on that date or in
the grace days after it, it names at most four things this install has set up or used with Pro, most significant first, then the price. This module reads them
from the install's OWN saved data (the settings, the lights' placements, the 3D house's file), so
it works for a trial that started before it existed. Each is read where the panel saves it, and a default or a
leftover is never counted. Words and counts only (USED_WORDS): never a name, an entity id or an address.
padspan_ha/trial_end_used answers an administrator with {"used": {word: count}, "general": [word]}: a yes-or-no thing
counts 1; "general" is the card's list when nothing of the house's own is known (views/editions.js PRO_LAPSE_LIST,
GENERAL_WORDS here), with the same things left out.

Forensics is never in "used": a trial switches it on by itself (ws_forensics.ws_trial_start), and nothing kept says
whether anyone searched or exported (the search is only counted in the usage report, which starts over at each send).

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

from .const import DATA_MODEL, DATA_SETTINGS, DOMAIN
from .quiet_errors import note as _quiet_error

# Most significant first: what a house set up by hand and would miss most, then what it switched on, then what it
# opened. views/trial_end.js USED_WORDS is the same list in the same order (tests/test_trial_end.py).
USED_WORDS: tuple[str, ...] = (
    "furnish",          # furniture placed in the 3D house (Furnish): a count
    "fixture_shapes",   # lights given a fixture shape (settings.light_shapes), a size or an angle: a count
    "audio",            # Audio on the map (atlas_audio_enabled)
    "vacuum",           # the robot vacuum's map and card (vacuum_import_enabled)
    "people_3d",        # people in the 3D house (atlas_3d_people)
    "showcase",         # the Showcase look (lights_showcase)
    "lighting",         # power teams, the light glow, WLED's Advanced controls
    "wall_dim",         # the wall screen's night dimming (wall_night_dim)
    "climate",          # the Heatmap, or the rooms' thermostats switched on by hand
    "vacation",         # Vacation Mode or Whole house presets
    "alarm",            # door and gate openers in their card
    "locate",           # Locate used (tips_state.used)
    "busy_times",       # Busy Times used (tips_state.used)
    "wifi",             # the Wi-Fi coverage map opened (tips_state.used)
    "timetravel",       # the day replayed on the Atlas (tips_state.used)
    "maps",             # AI map building (ai_plans_enabled)
    "looks",            # a Looks pack theme
    "atlas_overview",   # the Atlas as the Overview (overview_atlas)
)
# views/editions.js PRO_LAPSE_LIST's ids, in its order (tests/test_trial_end.py holds them equal): the general list.
GENERAL_WORDS: tuple[str, ...] = ("fixture_shapes", "showcase", "editor_3d", "furnish", "people_3d", "wall_dim", "locate",
                                  "busy_times", "forensics")
# The add-ons that each give a word's feature (licence.ADDONS); a word not here is PadSpan Pro's alone. Showcase comes
# with the Looks pack or with Advanced smart lighting (views/lights_map.js lightsHostForTier: looks || design).
ADDON_OF: dict[str, tuple[str, ...]] = {
    "fixture_shapes": ("lighting",), "lighting": ("lighting",), "showcase": ("looks", "lighting"), "looks": ("looks",),
    "audio": ("audio",), "vacuum": ("vacuum",), "climate": ("climate",), "vacation": ("vacation",), "alarm": ("alarm",),
    "forensics": ("insights",), "locate": ("insights",), "busy_times": ("insights",), "wifi": ("wifi",),
    "timetravel": ("timetravel",), "maps": ("maps",),
}
# The feature tips' ids (tips.IDS) a feature writes down itself when it is used (editions.js tipUsed).
_TIP_USED: dict[str, str] = {"locate": "locate", "busy_times": "busy_times", "wifi_coverage": "wifi",
                             "day_replay": "timetravel", "wled_controls": "lighting"}
CAP = 999                     # a count says "999" past this
# A placement's size nobody chose: 1 cm, what a placement saved before 2026-10-12 (528ddd2d6) for "the default marker",
# and 15 cm, model_store.LIGHT_PIN_DEFAULT_SIZE_CM.
_SIZE_NOT_CHOSEN = (1.0, 15.0)


def _yes(v: Any) -> bool:
    return v is True


def _items(v: Any) -> list:
    return v if isinstance(v, list) else []


def _num(v: Any) -> float:
    if isinstance(v, bool):
        return 0.0
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def fixture_lights(shapes: Any, lights: Any, exists: Any = None) -> int:
    """Lights (light.*) given a fixture shape (settings.light_shapes, the one place the panel's Shape picker saves; "auto"
    is never stored), or whose placement has a size or an angle somebody chose (width_cm, height_cm, rotation: not the
    1 cm an older placement saved for the default marker, not the 15 cm default, not 0). `exists(entity_id)`: whether
    the light is in Home Assistant now; light_shapes keeps a deleted light's shape, and a re-paired light's on its old id."""
    eids = {k for k in (shapes if isinstance(shapes, dict) else {}) if isinstance(k, str) and k.startswith("light.")}
    for eid, r in (lights.items() if isinstance(lights, dict) else ()):
        if not (isinstance(eid, str) and eid.startswith("light.") and isinstance(r, dict)):
            continue
        sized = any(_num(r.get(k)) > 0 and _num(r.get(k)) not in _SIZE_NOT_CHOSEN for k in ("width_cm", "height_cm"))
        if sized or _num(r.get("rotation")) % 360 != 0:
            eids.add(eid)
    return len([e for e in eids if exists is None or exists(e)])


def furniture(pieces: Any, keep_maps: bool = False) -> int:
    """Pieces of furniture in the 3D house: stairs are the house, not furniture; a plan's suggestion not yet kept is
    nobody's yet. `keep_maps`: Advanced map creation stays (an add-on key kept aside for the trial holds it), and so do
    the pieces it made (ws_house3d.MAPS_ORIGINS: from a scan import or a photo read): not counted as stopping."""
    from .ws_house3d import MAPS_ORIGINS  # noqa: PLC0415
    n = 0
    for p in (pieces.values() if isinstance(pieces, dict) else ()):
        if not isinstance(p, dict) or "plan_ai_pending" in p or (keep_maps and p.get("origin") in MAPS_ORIGINS):
            continue
        recipe = p.get("recipe") if isinstance(p.get("recipe"), dict) else {}
        if recipe.get("kind") != "stairs":
            n += 1
    return n


def used_counts(settings: dict[str, Any], *, lights: Any = None, pieces: Any = None, stops_at: datetime | None = None,
                ends_at: datetime | None = None, exists: Any = None) -> dict[str, int]:
    """{word: count} of what this house has set up or used with Pro that stops with the trial, in USED_WORDS order.
    `lights`: the placements (model.light_positions_m); `pieces`: the 3D house's furniture; `stops_at`: when the trial's
    features stop; `ends_at`: the key's own date (an add-on key kept aside may come back then: _stops); `exists`:
    whether an entity is in Home Assistant now (None: every one)."""
    s = settings or {}
    tips_used = s.get("tips_state", {}).get("used") if isinstance(s.get("tips_state"), dict) else None
    tips_used = {_TIP_USED[i] for i in _items(tips_used) if i in _TIP_USED}
    got: dict[str, int] = {}

    def put(word: str, n: Any) -> None:
        if isinstance(n, bool):
            n = 1 if n else 0
        if isinstance(n, int) and n > 0:
            got[word] = min(got.get(word, 0) + n, CAP)

    put("furnish", furniture(pieces, keep_maps=_kept_holds(s, "maps", ends_at or stops_at)))
    put("fixture_shapes", fixture_lights(s.get("light_shapes"), lights, exists))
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
    # The thermostats' switch is set on by itself in a house that had Audio on (settings_store.room_parts_stamp): only
    # where Audio is off is it surely somebody's choice.
    put("climate", _yes(s.get("atlas_heatmap_enabled"))
        or (_yes(s.get("atlas_thermostats_enabled")) and not _yes(s.get("atlas_audio_enabled"))))
    put("vacation", _yes(s.get("vacation_mode_enabled")) or bool(_items(s.get("whole_house_presets"))))
    put("alarm", bool(_items(s.get("door_opener_ids"))))
    for w in ("locate", "busy_times", "wifi", "timetravel"):
        put(w, w in tips_used)
    put("maps", _yes(s.get("ai_plans_enabled")))
    put("looks", _yes(s.get("day_theme")) or s.get("theme_palette") in ("graphite", "ocean", "dusk"))
    put("atlas_overview", _yes(s.get("overview_atlas")))
    return {w: got[w] for w in USED_WORDS if w in got and _stops(s, w, stops_at, ends_at)}


def general_words(settings: dict[str, Any], *, stops_at: datetime | None = None,
                  ends_at: datetime | None = None) -> list[str]:
    """GENERAL_WORDS that stop with this trial (_stops): the card's list when nothing of the house's own is known."""
    return [w for w in GENERAL_WORDS if _stops(settings or {}, w, stops_at, ends_at)]


def _stops(settings: dict[str, Any], word: str, when: datetime | None, ends: datetime | None = None) -> bool:
    """Whether the word's feature stops with the trial: Pro's alone always; an add-on's unless one of the add-ons that
    give it is not on sale then (still everyone's) or is held by the add-on key kept aside for the trial (it comes
    back). The kept key is read at the key's own date (`ends`), the earliest it can come back: an add-on of it that
    ends before then is not counted on."""
    addons = ADDON_OF.get(word)
    if addons is None:
        return True
    from .licence import addon_on_sale  # noqa: PLC0415
    if not all(addon_on_sale(a, when.timestamp() if when else None) for a in addons):
        return False
    return not any(_kept_holds(settings, a, ends or when) for a in addons)


def _kept_holds(settings: dict[str, Any], addon: str, when: datetime | None) -> bool:
    """Whether the add-on key kept aside for the trial (license_addons_kept) holds `addon` at `when`."""
    kept = settings.get("license_addons_kept")
    if not (isinstance(kept, dict) and str(kept.get("forensics_license_key") or "").strip()):
        return False
    from .licence import addon_allowed  # noqa: PLC0415
    return addon_allowed(kept, True, addon, now=when)


async def async_used(hass: HomeAssistant) -> dict[str, Any]:
    """{"used": used_counts, "general": general_words} from a running Home Assistant. A part that can't be read is left
    out, never guessed."""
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
    stops_at = ends_at = None
    try:
        from .ws_common import _pro_expiry_state  # noqa: PLC0415
        state = _pro_expiry_state(hass)

        def _at(v: Any) -> datetime | None:
            d = datetime.fromisoformat(v) if v else None
            return d.replace(tzinfo=timezone.utc) if d is not None and d.tzinfo is None else d
        stops_at, ends_at = _at(state.get("stops_at")), _at(state.get("ends_at"))
    except Exception:
        _quiet_error("trial_end:stops_at")
    states = getattr(hass, "states", None)

    def exists(eid: str) -> bool:
        try:
            return states.get(eid) is not None
        except Exception:
            _quiet_error("trial_end:exists")
            return True                      # can't tell: counted, as it was before this check
    return {"used": used_counts(settings, lights=lights, pieces=pieces, stops_at=stops_at, ends_at=ends_at,
                                exists=exists if states is not None else None),
            "general": general_words(settings, stops_at=stops_at, ends_at=ends_at)}


@websocket_api.websocket_command({"type": "padspan_ha/trial_end_used"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_trial_end_used(hass: HomeAssistant, connection, msg) -> None:
    """What stops with this house's trial, for the trial's end card: {"used": {word: count}, "general": [word]}."""
    connection.send_result(msg["id"], await async_used(hass))
