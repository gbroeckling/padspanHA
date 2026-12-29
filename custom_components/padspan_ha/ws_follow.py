# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for follow/alert configuration and room-tag housekeeping.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry, entity_registry
from .const import (
    refusal,
    DOMAIN,
    DATA_SETTINGS,
    DATA_MODEL,
    DATA_ALERTS,
    DATA_DEVICE_REGISTRY,
)
from .snapshot_builder import _live_snapshot
from .ws_common import admin_if_enhanced_security, loaded_or_refuse, trim_if_enhanced_security, trims_for, _get_settings, _invalidate_snapshot_cache, id_text, shallow
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command({"type": "padspan_ha/room_tags"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_room_tags(hass: HomeAssistant, connection, msg) -> None:
    """
    Return the room→object map used by the UI.

    Important behavior:
      - Always prefer the saved/coordinator room_tag_map when it exists (this is the user's curated model).
      - In live mode, also return the best-effort *derived* map from HA Areas/entities for debugging,
        but do not let it collapse the UI to a single room if Areas aren't set up.
    """
    settings = _get_settings(hass)

    coord = hass.data.get(DOMAIN, {}).get("coordinator")
    saved_map = coord.room_tag_map if coord else {}

    if settings.get("data_mode") == "live":
        snap = await _live_snapshot(hass)
        live_map = snap.get("room_tag_map", {}) or {}
        # If the user has a saved map, keep UI stable by using it.
        effective = saved_map if saved_map else live_map
        connection.send_result(
            msg["id"],
            {
                "room_tag_map": effective,
                "room_tag_map_saved": saved_map,
                "room_tag_map_live": live_map,
                "live": True,
                "sources": snap.get("sources", {}) or {},
                "raw_counts": snap.get("raw_counts", {}) or {},
            },
        )
        return

    connection.send_result(msg["id"], {"room_tag_map": saved_map, "live": False})


@websocket_api.websocket_command({"type": "padspan_ha/follow_alert_get"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_follow_alert_get(hass: HomeAssistant, connection, msg) -> None:
    """Return all saved follow-alert configurations (persisted in AlertStore). One still on Auto-detect carries
    _places_state (alert_recipients): "waiting", it goes by v0.38.374's rule until it is saved with its places (the
    house not saved yet, or an alert from before the update restored since), with _places_now, whom that rule tells
    now and the save will keep (alert_recipients.places_now); "nobody", changed back to Auto-detect after it was saved:
    it goes to nobody until its places are picked. Never stored. While the alerts are not loaded it refuses, as the
    save, Delete and the Test do (ws_common.loaded_or_refuse: not_ready while loading, not_loaded once the load
    failed): an empty answer then would be drawn as no alert at all, and a Save from that form would write a blank
    alert over the stored one. Someone not shown where alerts go (Enhanced security on, not an administrator: the
    owner's choice of 2026-12-28) gets each alert with _places_n, how many places it goes to (_counted); what else
    reaches them is member_answers.py's (its events, rooms and state, never a place)."""
    alert_store = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)
    if alert_store is None:
        return
    configs = alert_store.all()
    configs = {k: _as_shown(hass, k, c) for k, c in configs.items()}
    if trims_for(hass, connection):
        configs = {k: _counted(hass, c) for k, c in configs.items()}
    connection.send_result(msg["id"], {"configs": configs})


def _counted(hass: HomeAssistant, c: Any) -> Any:
    """An alert as its form is drawn for someone who is not shown where it goes: with _places_n, how many places it is
    saved to send to (alert_recipients.alert_places: 0 for nobody, and for one still waiting, whose form says it
    waits)."""
    if not isinstance(c, dict):
        return c
    from .alert_recipients import alert_places  # noqa: PLC0415
    return {**c, "_places_n": len(alert_places(hass, c))}


def _as_shown(hass: HomeAssistant, key: str, c: Any) -> Any:
    """An alert as its form is drawn from (follow_alert_get, and the answer to its save): with _places_state for one
    still on Auto-detect; and, for one whose places the house's alarms do not read (past the fifth alert,
    alert_recipients.alarms_read), nothing the form would show as "Alarms go to ... through this alert". One the read
    cannot show costs only its own words, never the read: a stored value that is not an alert (a damaged or
    hand-edited file) is returned as it is, as every other reader of the store skips it, so Manage can still list and
    delete it; a word that cannot be worked out is left unsaid (places_now, alarms_read). An address the update found
    nothing to mail (address_not_used) carries, on an alert decided or set back to nobody, what its form's line is
    worked out from (not while it waits: it goes by the automatic pick its form shows, and the update's save writes
    its marks afresh, so an old mark says nothing true until then): _unused_one_address, the address as one mailbox (alert_recipients.told_as;
    "" when the text is not one email address: two with a comma, a word), for the true reason; _unused_mailboxes,
    the mailboxes its rows must reach (alert_recipients.unused_mailboxes), and _unused_reached_by, the targets that
    reach each by their own list (alert_recipients.reached_by), so the form hides the line by the one rule by which a
    Save drops the mark (alert_recipients.row_reaches); and, for one address, _unused_can_mail: whether something here
    can mail it now (alert_recipients.can_mail, the rule by which a save refuses it on a row of its own), so the form
    says that save is refused only while it is."""
    if not isinstance(c, dict):
        return c
    from .alert_recipients import (  # noqa: PLC0415
        alarms_read, can_mail, house_saved, places_now, reached_by, told_as, unseen, unused_mailboxes, waiting)
    typed = c.get("address_not_used")
    one = told_as(typed) if isinstance(typed, str) and typed.strip() else ""
    unused = ({"_unused_one_address": one, "_unused_mailboxes": unused_mailboxes(typed),
               "_unused_reached_by": reached_by(hass, typed), **({"_unused_can_mail": can_mail(hass, one)} if one else {})}
              if isinstance(typed, str) and typed.strip() else {})
    read = alarms_read(hass, key)
    if not waiting(c):
        return {**c, **({} if read or not c.get("notice_places") else {"_alarms_read": False}), **unused}
    if house_saved(hass) and not unseen(c):
        return {**c, "_places_state": "nobody", **unused}
    now = places_now(hass, c)
    if now is not None and not read:
        now = {**now, "alarms": []}
    return {**c, "_places_state": "waiting", **({"_places_now": now} if now is not None else {})}


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/follow_alert_save",
        vol.Optional("addr"): id_text,
        vol.Optional("config"): vol.All(dict, shallow),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_follow_alert_save(hass: HomeAssistant, connection, msg) -> None:
    """Save follow/alert configuration for a tracked object.

    Persists to AlertStore so configs survive HA restarts. Who it tells is its chosen recipients
    (alert_recipients): the form sends them as `recipients`, [[notify target, address]], saved with what an older
    PadSpan may read in notify_service and email (alert_recipients.with_recipients). No rows of an alert the page
    showed waiting, or still waiting, leave its places as stored (alert_recipients.left_as_stored); else no rows is
    nobody. An alert with something ticked and nobody to tell is refused
    in plain words, with what Auto-detect used as a suggestion. A place it was saved with is kept as it is, whatever it
    is; a new one is refused only when it cannot work (alert_recipients.problem). A page from before 0.38.375 sends
    notify_service and email alone, and is asked to reload: it would save Auto-detect again, or one target over a list
    of places. The answer carries the alert as stored, as follow_alert_get shows it, so the form is drawn again from
    it: a form left as it was drawn would send its old state with the next Save.
    """
    addr = str(msg.get("addr") or "").strip()
    config = msg.get("config") or {}
    if len(str(config)) > 50000:
        connection.send_error(msg["id"], "config_too_large", "These alert settings are too large to save.")
        return
    from .alert_recipients import (  # noqa: PLC0415
        OLD_PAGE, clean, left_as_stored, problem, recipients, send_problem, stored_tells, with_recipients)
    ticked = any(config.get(k) for k in ("on_room_change", "on_arrive", "on_depart"))
    alert_store = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)
    if alert_store is None:
        # Not loaded: the places it was saved with can't be read, and nothing must be judged as if it had none.
        return
    stored = alert_store.get_config(addr) if addr else None
    kept = recipients(stored)
    if "recipients" in config:
        pairs = clean(config.get("recipients"))
        if pairs is None:
            connection.send_error(msg["id"], "not_readable", "These alert settings could not be read.")
            return
        # Left as stored (left_as_stored, which with_recipients asks too): refused for nobody only if what is stored
        # tells nobody.
        keep = left_as_stored(hass, stored, pairs, config.get("_places_state"))
        why = problem(hass, pairs, needed=ticked and not (keep and stored_tells(hass, stored)), kept=kept)
        if why is not None:
            send_problem(connection, msg["id"], why)
            return
        config = with_recipients(dict(config), pairs, before=stored, hass=hass)
    else:
        # A page from before 0.38.375: it would save Auto-detect again, or put one target over a list of places.
        connection.send_error(msg["id"], "old_page", OLD_PAGE)
        return
    config.pop("_places_state", None)
    config.pop("_places_now", None)
    config.pop("_alarms_read", None)
    config.pop("_unused_one_address", None)
    config.pop("_unused_mailboxes", None)
    config.pop("_unused_can_mail", None)
    config.pop("_unused_reached_by", None)
    # Persist to AlertStore (disk-backed) — resolve padspan_id for stable identity
    from .const import DATA_DEVICE_REGISTRY
    _pid = None
    try:
        _dev_reg = hass.data.get(DOMAIN, {}).get(DATA_DEVICE_REGISTRY)
        if _dev_reg:
            _pid = _dev_reg.resolve(addr)
    except Exception:
        _quiet_error("ws_follow:alert_save")
        # padspan_id is an optional stable-identity hint, not the record key
        # (addr still is) — a resolve failure here must not block saving the
        # alert config the user actually asked to save.
        pass
    await alert_store.async_save_config(addr, config, padspan_id=_pid)
    _LOGGER.debug("PadSpan HA follow_alert_save: addr=%s keys=%s", addr, list(config.keys()) if isinstance(config, dict) else "?")
    connection.send_result(msg["id"], {"ok": True, "addr": addr, "config": _as_shown(hass, addr, config)})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/follow_alert_delete",
        vol.Required("addr"): str,
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_follow_alert_delete(hass: HomeAssistant, connection, msg) -> None:
    """Delete a follow-alert configuration for a tracked object. Refused while the alerts are not loaded, as the read is
    (ws_common.loaded_or_refuse): "nothing deleted" would not be true of the alert stored."""
    addr = str(msg.get("addr") or "").strip()
    if not addr:
        connection.send_error(msg["id"], "missing_addr", "Pick a device first.")
        return
    alert_store = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)
    if alert_store is None:
        return
    deleted = await alert_store.async_delete_config(addr)
    _LOGGER.debug("PadSpan HA follow_alert_delete: addr=%s deleted=%s", addr, deleted)
    connection.send_result(msg["id"], {"ok": True, "addr": addr, "deleted": deleted})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/follow_alert_alarms_remove",
        vol.Required("addr"): id_text,
        vol.Optional("stops"): vol.All(list, vol.Length(max=40)),
    }
)
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_follow_alert_alarms_remove(hass: HomeAssistant, connection, msg) -> None:
    """Stops the house's alarms going to the places one alert gives them beyond its own places, after a confirm.

    The Remove beside an alert's "Alarms go to ... through this alert": without `stops`, what the press would change,
    for its confirm (alert_recipients.alarm_share: who stops being told through this alert, who is no longer told of
    alarms at all, who is newly told, and where they go afterwards); with the `stops` the confirm named, their removal,
    and nothing else about the alert (alert_recipients.async_remove_alarm_share), answered with the alert as its form
    is drawn. The same permission as saving the alert; refused while the alerts are not loaded. Anyone but an
    administrator is not told the other places by name (another alert's address, a phone's name): only whether anyone
    is still told, and whether anyone is newly told."""
    alert_store = loaded_or_refuse(hass, connection, msg, DATA_ALERTS)
    if alert_store is None:
        return
    from .alert_recipients import alarm_share, async_remove_alarm_share  # noqa: PLC0415
    addr = str(msg.get("addr") or "").strip()
    admin = getattr(getattr(connection, "user", None), "is_admin", False) is True

    named = ("after", "gone", "still_kept", "still_other", "new_kept", "new_other")

    def shown(share: Any) -> Any:
        if share is None:
            return None
        out = {"stops": share["stops"], **{k: share[k] for k in named}}
        return out if admin else {**out, **{k: None for k in named}, "after_someone": bool(share["after"]),
                                  "adds_someone": bool(share["new_kept"] or share["new_other"])}
    if "stops" not in msg:
        connection.send_result(msg["id"], {"share": shown(alarm_share(hass, addr))})
        return
    out = await async_remove_alarm_share(hass, addr, msg.get("stops"))
    if out.get("failed"):
        connection.send_error(msg["id"], "not_saved", "PadSpan could not save the alert. Nothing changed. Try again.")
        return
    reply: dict[str, Any] = {"removed": out["removed"], "share": shown(out.get("share")), "changed": bool(out.get("changed"))}
    if out["removed"]:
        reply["config"] = _as_shown(hass, addr, alert_store.get_config(addr))
    connection.send_result(msg["id"], reply)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/alert_places_save_now",
        vol.Optional("seen"): vol.All(str, vol.Length(max=128)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_alert_places_save_now(hass: HomeAssistant, connection, msg) -> None:
    """Saves where the alerts and the alarms go now, for a house still waiting for the update's save, after showing it.

    Settings' Save now: without `seen`, what that save would write now, by name, and what is not loaded yet so would
    be left out (alert_recipients.save_now_preview); with the `seen` of that answer, the save itself, on the
    administrator's word, only if it is still what was shown, else the new list (alert_recipients.async_save_now).
    Administrators only, as the other changes in Settings' Where alarms go; refused while the settings or the alerts
    are not loaded (ws_common.loaded_or_refuse: nothing can be worked out from a non-answer), and while Home Assistant
    is still starting (alert_recipients.save_now_refusal)."""
    if (loaded_or_refuse(hass, connection, msg, DATA_SETTINGS) is None
            or loaded_or_refuse(hass, connection, msg, DATA_ALERTS) is None):
        return
    from .alert_recipients import async_save_now, notices_view  # noqa: PLC0415
    out = await async_save_now(hass, msg.get("seen"))
    if out.get("starting"):
        connection.send_error(msg["id"], "starting", "Home Assistant is still starting. Save now can be used once it has started.")
        return
    if out.get("failed"):
        connection.send_error(msg["id"], "not_saved", "PadSpan could not save the places. Nothing changed. Try again.")
        return
    if out["saved"]:
        out["notices"] = notices_view(hass)
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/area_delete",
        "area_id": str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_area_delete(hass: HomeAssistant, connection, msg) -> None:
    """Delete an HA area and clean up PadSpan room_meta."""
    area_id = (msg.get("area_id") or "").strip()
    if not area_id:
        connection.send_error(msg["id"], "invalid_area_id", "Pick an area first.")
        return
    ar = area_registry.async_get(hass)
    area = ar.async_get_area(area_id)
    if not area:
        connection.send_error(msg["id"], "not_found", "Area not found")
        return
    area_name = area.name
    ar.async_delete(area_id)
    # Clean up PadSpan room_meta for this area name
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if mdl:
        try:
            # Removed outright: async_update merges room_meta, so passing it
            # without this room left the room's colour and floor in place.
            await mdl.async_remove_room_meta(area_name)
        except Exception:
            _quiet_error("ws_follow:area_delete")
            # The HA area is already gone by this point (ar.async_delete
            # above succeeded) — a failure tidying up the PadSpan-side
            # room_meta leftover must not surface as a failed area delete.
            pass
    connection.send_result(msg["id"], {"deleted": area_id, "name": area_name})


@websocket_api.websocket_command(
    {
        "type": "padspan_ha/entity_delete",
        "entity_id": str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_entity_delete(hass: HomeAssistant, connection, msg) -> None:
    """Remove an entity from the HA entity registry."""
    entity_id = (msg.get("entity_id") or "").strip()
    if not entity_id:
        connection.send_error(msg["id"], "invalid_entity_id", "Pick a Home Assistant entity first.")
        return
    er = entity_registry.async_get(hass)
    entry = er.async_get(entity_id)
    if not entry:
        connection.send_error(msg["id"], "not_found", **refusal("{entity} isn't in Home Assistant any more.", entity=entity_id))
        return
    er.async_remove(entity_id)
    connection.send_result(msg["id"], {"deleted": entity_id})


@websocket_api.websocket_command({"type": "padspan_ha/room_tag_purge_missing"})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_room_tag_purge_missing(hass: HomeAssistant, connection, msg) -> None:
    """Remove entity_ids from room_tag_map that have no current HA state (phantom/sample entities)."""
    coord = hass.data.get(DOMAIN, {}).get("coordinator")
    if not coord:
        connection.send_result(msg["id"], {"removed": 0, "rooms": 0})
        return
    removed = 0
    new_map: dict = {}
    for room, ids in (coord.room_tag_map or {}).items():
        valid = [eid for eid in (ids or []) if hass.states.get(str(eid)) is not None]
        removed += len(ids or []) - len(valid)
        if valid:
            new_map[room] = valid
    coord.room_tag_map = new_map
    # Persist the purge so phantom entries don't reappear on restart.  The
    # set_room_tag_map service saves room_tag_map to SettingsStore and
    # async_setup_entry restores it; without saving here the restored map would
    # re-add the very entries we just removed.  Only write when something changed.
    if removed:
        try:
            _settings = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
            if _settings:
                await _settings.async_set(room_tag_map=new_map)
        except Exception as err:
            _LOGGER.exception("Failed to persist purged room_tag_map: %s", err)
    _invalidate_snapshot_cache(hass)
    connection.send_result(msg["id"], {"removed": removed, "rooms": len(new_map)})
