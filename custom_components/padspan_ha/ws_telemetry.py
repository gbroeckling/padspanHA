# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for the opt-in usage report (telemetry.py).

    telemetry_preview   the exact report that would be sent (counters kept)
    install_base        the developer's dashboard feed (admin, Pro, dev-listed key)
    telemetry_event     count one allow-listed event (the panel's tab opens), or a screen's gathered Atlas presses (counts)
    telemetry_send_now  send one report now (admin) — the "Send a test report" button
    telemetry_reset_id  mint a new anonymous install id (admin)

Registration stays in websocket.py.
"""

from __future__ import annotations

import logging
import uuid

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DATA_SETTINGS, DOMAIN
from .telemetry import (
    ATLAS_CTL_BATCH_MAX, ATLAS_CTL_EVENTS, ATLAS_CTL_N_MAX, STATS_URL, TELEMETRY_URL, build_payload, bump, enabled,
    ensure_hw, ensure_plan_ai, ensure_ripple, ensure_scan_places, ensure_snapshot, make_shareable, send_now, size_problem,
)

_LOGGER = logging.getLogger(__name__)


def count_batch(hass: HomeAssistant, counts: dict) -> bool:
    """A screen's gathered Atlas presses: each name on ATLAS_CTL_EVENTS with a whole count of 1 or more is added (at
    most ATLAS_CTL_N_MAX at once); anything else is dropped. Nothing at all while the report is off (bump's rule)."""
    counted = False
    for k, v in list(counts.items())[:ATLAS_CTL_BATCH_MAX]:
        if not isinstance(k, str) or k not in ATLAS_CTL_EVENTS or isinstance(v, bool) or not isinstance(v, int) or v < 1:
            continue
        counted = bump(hass, k, min(v, ATLAS_CTL_N_MAX)) or counted
    return counted


@websocket_api.websocket_command({"type": "padspan_ha/telemetry_preview"})
@websocket_api.async_response
async def ws_telemetry_preview(hass: HomeAssistant, connection, msg) -> None:
    """The report as it stands right now — same fields, same values as a send
    made this second would carry — shown before anyone opts in: what is not on
    the report's list already left out (make_shareable), and how many parts that
    is (`left_out`), never what they held."""
    await ensure_snapshot(hass)          # preview the real numbers, not zeros
    await ensure_hw(hass)
    await ensure_plan_ai(hass)
    await ensure_ripple(hass)
    await ensure_scan_places(hass)
    payload, left = make_shareable(build_payload(hass, consume=False))
    problem = size_problem(payload)
    if not payload.get("install_id"):
        payload["install_id"] = "(minted when you opt in)"
    connection.send_result(msg["id"], {"payload": payload, "url": TELEMETRY_URL, "enabled": enabled(hass),
                                       "problem": problem, "left_out": len(left)})


@websocket_api.websocket_command({
    "type": "padspan_ha/telemetry_event",
    vol.Optional("event", default=""): str,
    # client_screen_seen and client_screen:*: this browser's random screen id,
    # so each screen counts once per report window; never stored in the
    # report (telemetry.note_screen). With client_fps: its minutes for the
    # window (telemetry.note_screen_minute).
    vol.Optional("screen"): vol.All(str, vol.Length(max=32)),
    # A screen's Atlas presses gathered for up to a minute (lights_panel.js _ctlFlush): {atlas_ctl:<layout>:<control>:
    # presses}. Only names on telemetry.ATLAS_CTL_EVENTS count; any other is dropped here.
    vol.Optional("counts"): vol.All(dict, vol.Length(max=ATLAS_CTL_BATCH_MAX)),
})
@websocket_api.async_response
async def ws_telemetry_event(hass: HomeAssistant, connection, msg) -> None:
    if "counts" in msg:
        connection.send_result(msg["id"], {"counted": count_batch(hass, msg["counts"])})
        return
    event = str(msg.get("event") or "")
    if msg.get("screen"):
        # Its word in the report's list of the first five screens (env.screens).
        from .telemetry import enabled, note_screen_word  # noqa: PLC0415
        if enabled(hass):
            note_screen_word(hass, str(msg["screen"]), event)
    if event == "client_screen_seen" or (event.startswith(("client_screen:", "overview_shown:")) and msg.get("screen")):
        from .telemetry import enabled, note_screen  # noqa: PLC0415
        counted = bool(enabled(hass) and note_screen(hass, str(msg.get("screen") or ""), event) and bump(hass, event))
        connection.send_result(msg["id"], {"counted": counted})
        return
    counted = bump(hass, event)
    # A panel's once-a-minute frame-rate event is also its heartbeat: which
    # kind of view is on a screen, for Home Assistant's load by view.
    if counted and event.startswith("client_fps:"):
        from .perf_sampler import note_view  # noqa: PLC0415
        note_view(hass, event.split(":")[1])
        # And a minute of PadSpan on this screen (env.top_screen).
        if msg.get("screen"):
            from .telemetry import note_screen_minute  # noqa: PLC0415
            note_screen_minute(hass, str(msg["screen"]))
    connection.send_result(msg["id"], {"counted": counted})


@websocket_api.websocket_command({"type": "padspan_ha/telemetry_send_now"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_telemetry_send_now(hass: HomeAssistant, connection, msg) -> None:
    connection.send_result(msg["id"], await send_now(hass, force=True))


_INSTALL_BASE_CACHE = "_install_base_cache"
_INSTALL_BASE_TTL_S = 300


@websocket_api.websocket_command({
    "type": "padspan_ha/install_base",
    vol.Optional("fresh"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_install_base(hass: HomeAssistant, connection, msg) -> None:
    """The install-base dashboard: what every opted-in report adds up to,
    plus the update-check ping count for the installs that did not opt in.

    Three gates, and only the last one is real. Admin (this decorator); Pro
    tier (below — a free install has no key to present); and the server,
    which admits a key only if its hash is on the developer list. A Pro
    customer therefore gets a clean 403, not a view of other people's
    houses. Cached five minutes so an open dashboard costs one fetch.
    """
    from .licence import hass_tier_at_least  # noqa: PLC0415
    if not hass_tier_at_least(hass, "pro"):
        connection.send_error(msg["id"], "tier", "Install-base stats need PadSpan Pro")
        return
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    key = str(((st.data if st else {}) or {}).get("forensics_license_key") or "").strip()
    if not key:
        connection.send_error(msg["id"], "no_key", "No licence key to present")
        return
    dom = hass.data.setdefault(DOMAIN, {})
    cached = dom.get(_INSTALL_BASE_CACHE)
    import time as _time  # noqa: PLC0415
    if cached and not msg.get("fresh") and _time.monotonic() - cached[0] < _INSTALL_BASE_TTL_S:
        connection.send_result(msg["id"], {"cached": True, "stats": cached[1]})
        return
    try:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415
        session = async_get_clientsession(hass)
        url = STATS_URL + ("?fresh=1" if msg.get("fresh") else "")
        async with session.get(url, headers={"X-PadSpan-Key": key}, timeout=20) as resp:
            if resp.status == 403:
                connection.send_error(msg["id"], "forbidden", "This key is not on the developer list")
                return
            if resp.status != 200:
                connection.send_error(msg["id"], "http", f"Stats server answered {resp.status}")
                return
            stats = await resp.json(content_type=None)
    except Exception as err:
        connection.send_error(msg["id"], "network", f"Could not reach the stats server ({err})")
        return
    if not isinstance(stats, dict) or not stats.get("ok"):
        connection.send_error(msg["id"], "bad", "Stats server returned something unexpected")
        return
    dom[_INSTALL_BASE_CACHE] = (_time.monotonic(), stats)
    connection.send_result(msg["id"], {"cached": False, "stats": stats})


@websocket_api.websocket_command({"type": "padspan_ha/telemetry_reset_id"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_telemetry_reset_id(hass: HomeAssistant, connection, msg) -> None:
    st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not st:
        from .ws_common import store_refusal  # noqa: PLC0415
        connection.send_error(msg["id"], *store_refusal(hass, DATA_SETTINGS))
        return
    new = str(uuid.uuid4())
    await st.async_set(telemetry_install_id=new)
    connection.send_result(msg["id"], {"install_id": new})
