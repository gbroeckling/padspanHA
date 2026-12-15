# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""The Beacon improvement program's commands (robot_beacon.py; contracts §21.7), administrators only.

    padspan_ha/robot_beacon_set      {on?, outside?, mop?}   the switches; turning things off is never refused
    padspan_ha/robot_beacon_results  {floor_id?}             the scoreboard and the results map, kept per manifest rev
    padspan_ha/robot_beacon_export   {month?, offset, limit} the readings, a month a page at a time (never refused
                                                             for the add-on: the owner's own data)
    padspan_ha/robot_beacon_answer   {outing, on}            "Is the tag still on the robot?" for a clean's held
                                                             readings; No is never refused. Yes adds the clean's
                                                             points by the slider (robot_beacon._add_points).
    padspan_ha/robot_beacon_undo     {outing}                one clean's calibration points taken out (never refused
                                                             for the add-on: taking the owner's points out)
    padspan_ha/robot_beacon_earlier  {outing?}               earlier cleans judged again by today's rules: the ones
                                                             with points to give, or that one's points added

Every refusal is a closed code (tests/fixtures/robot/beacon/beacon_codes.json). Skip and Bypass are not here: they are
closed actions of robot_vacuum_clean, open to anyone at an Atlas screen.
"""

from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .const import DATA_FABRIC, DOMAIN
from . import robot_beacon as rb
from . import robot_beacon_score as S
from . import robot_beacon_store as BS
from . import vacuum_import as vi
from . import vacuum_run as vr
from .quiet_errors import note as _quiet_error
from .robot_fleet import ROBOT, robot_known
from .ws_common import id_text

RESULTS_CACHE = "robot_beacon_results"
NOT_READY = "PadSpan is still loading"


def _gate(hass: HomeAssistant) -> None:
    if not vi.licensed(hass):
        raise vr.RunRefused("addon_required", vi.ADDON_MESSAGE)


def _ready(hass: HomeAssistant) -> None:
    if hass.data.get(DOMAIN, {}).get(DATA_FABRIC) is None:
        raise vr.RunRefused("not_ready", NOT_READY)


async def _vs(hass: HomeAssistant, msg: dict | None = None) -> vi.VacuumStore:
    from .ws_vacuum import _store  # noqa: PLC0415 — ws_vacuum imports this module's neighbours
    return await _store(hass, msg)


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_beacon_set",
    **ROBOT,
    vol.Optional("on"): bool,
    vol.Optional("outside"): bool,
    vol.Optional("mop"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_beacon_set(hass: HomeAssistant, connection, msg) -> None:
    """The program's switches. The add-on gate first, unless every key sent is false (turning off is never refused)."""
    try:
        changes = {k: msg[k] for k in ("on", "outside", "mop") if k in msg}
        if any(changes.values()):
            _gate(hass)
        vs = await _vs(hass, msg)
        await rb.beacon_for(vs).async_set(changes)
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], rb.status_block(hass, vs))


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_beacon_results",
    **ROBOT,
    vol.Optional("floor_id"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_beacon_results(hass: HomeAssistant, connection, msg) -> None:
    """The scoreboard "The robot's tag at rest" and the results map (robot_beacon_score.results)."""
    try:
        _gate(hass)
        _ready(hass)
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    vs = await _vs(hass, msg)
    lk = vs.data.get("link") if isinstance(vs.data.get("link"), dict) else {}
    floor_id = str(msg.get("floor_id") or lk.get("floor_id") or "")
    store = await BS.store_for(hass)
    man = store.data
    floors = sorted({floor_id, *((man.get("survey") or {}).keys()), *((man.get("reached") or {}).keys())} - {""}) \
        or [floor_id]
    dom = hass.data.setdefault(DOMAIN, {})
    key = (int(man.get("rev") or 0), floor_id, getattr(vs, "robot_id", "1"))     # its dock is the robot's
    kept = dom.get(RESULTS_CACHE)
    if isinstance(kept, dict) and kept.get("key") == key:
        connection.send_result(msg["id"], kept["answer"])
        return
    out = S.empty(floor_id, floors)                  # beacon_results_empty.json: no record yet, or scoring failed
    try:
        records = await store.async_records()
        if records:
            data, outings, answers = S.split(records)
            fab = dom.get(DATA_FABRIC)
            rooms_flat = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
            out = S.results(data, outings, answers, (man.get("survey") or {}).get(floor_id) or [], floor_id,
                            rooms_flat, rb._dock_xy(lk), man)
            out["floor_id"], out["floors"] = floor_id, floors
    except Exception:  # noqa: BLE001 — the card shows the empty scoreboard, never a failure
        _quiet_error("ws_robot_beacon:results")
        out = S.empty(floor_id, floors)
    dom[RESULTS_CACHE] = {"key": key, "answer": out}
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_beacon_export",
    **ROBOT,
    vol.Optional("month"): vol.Match(r"^\d{4}-\d{2}$"),
    vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
    vol.Optional("limit", default=500): vol.All(int, vol.Range(min=1, max=2000)),
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_beacon_export(hass: HomeAssistant, connection, msg) -> None:
    """The readings, a month at a time, within capture_store's page cap. Local only; never add-on gated."""
    try:
        _ready(hass)
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    store = await BS.store_for(hass)
    months = store.months()
    month = msg.get("month") or (months[0] if months else "")
    page = await store.async_read_month(month, msg.get("offset", 0), msg.get("limit", 500)) if month else \
        {"lines": [], "offset": 0, "total": 0, "eof": True}
    first = bool(months) and month == months[0] and int(msg.get("offset", 0)) == 0
    connection.send_result(msg["id"], {"months": months, "month": month or None, "lines": page["lines"],
                                       "offset": page["offset"], "total": page["total"], "eof": page["eof"],
                                       "manifest": dict(store.data) if first else None})


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_beacon_answer",
    **ROBOT,
    vol.Required("outing"): id_text,
    vol.Required("on"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_beacon_answer(hass: HomeAssistant, connection, msg) -> None:
    """"Is the tag still on the robot?" answered for a clean's held readings: Yes lets them count in the scores, No
    leaves them out. No is never refused. Nothing goes into calibration either way."""
    try:
        if msg["on"]:
            _gate(hass)
        _ready(hass)
        vs = await _vs(hass, msg)
        done = await rb.beacon_for(vs).async_answer(msg["outing"], msg["on"])
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    hass.data.get(DOMAIN, {}).pop(RESULTS_CACHE, None)
    connection.send_result(msg["id"], done)


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_beacon_undo",
    **ROBOT,
    vol.Required("outing"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_beacon_undo(hass: HomeAssistant, connection, msg) -> None:
    """One clean's calibration points taken out: exactly those labelled as its own (robot_beacon.async_undo_points).
    Never refused for the add-on."""
    try:
        _ready(hass)
        vs = await _vs(hass, msg)
        done = await rb.beacon_for(vs).async_undo_points(msg["outing"])
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    connection.send_result(msg["id"], {**done, "beacon": rb.status_block(hass, vs)})


@websocket_api.websocket_command({
    "type": "padspan_ha/robot_beacon_earlier",
    **ROBOT,
    vol.Optional("outing"): id_text,
})
@websocket_api.require_admin
@websocket_api.async_response
@robot_known
async def ws_robot_beacon_earlier(hass: HomeAssistant, connection, msg) -> None:
    """Earlier cleans judged again by today's rules: the ones with calibration points to give, or one's points added
    (robot_beacon.async_earlier)."""
    try:
        _gate(hass)
        _ready(hass)
        vs = await _vs(hass, msg)
        done = await rb.beacon_for(vs).async_earlier(msg.get("outing"))
    except vr.RunRefused as exc:
        connection.send_error(msg["id"], exc.code, str(exc))
        return
    if done["added"] is not None:
        hass.data.get(DOMAIN, {}).pop(RESULTS_CACHE, None)
    connection.send_result(msg["id"], {**done, "beacon": rb.status_block(hass, vs)})


WS_COMMANDS = (ws_robot_beacon_set, ws_robot_beacon_results, ws_robot_beacon_export, ws_robot_beacon_answer,
               ws_robot_beacon_undo, ws_robot_beacon_earlier)
