# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
from __future__ import annotations

"""
Room location runs: the robot vacuum as an optional room-location tool.

2026-11-24, the owner (by form): "Use the robot optionally as a room location
enhancement tool. Build that into the robovac card." Points it collects are
"Added, with undo": calibration is backed up before each run, a run's points
go into calibration as they are collected, and one tap removes exactly that
run's points again. Off until the owner starts a run; a run never starts by
itself, and one runs at a time.

PadSpan talks to the robot's own Valetudo REST API (Valetudo 2026.10.0,
backend/lib/webserver/capabilityRouters), never through Home Assistant's
vacuum entity, so nothing here needs MQTT:

  GET  /api/v2/robot/state/map            the ValetudoMap (vacuum_import parses it)
  GET  /api/v2/robot/state/attributes     StatusStateAttribute {value, flag, error?},
                                          BatteryStateAttribute {level, flag}
  PUT  /api/v2/robot/capabilities/GoToLocationCapability  {"action": "goto", "coordinates": {x, y}} (cm)
  PUT  /api/v2/robot/capabilities/BasicControlCapability  {"action": "start" | "stop" | "pause" | "home"}

The robot itself is never heard: the MOVA P10 Pro Ultra has no Bluetooth
radio PadSpan could use. What is heard is a fixed-address BLE beacon stuck on
top of it (the walker's tag setting), riding about TAG_Z_M off the floor.

A run:
  1. plan_spots: a grid RUN_SPACING_M apart inside each room (Valetudo
     segment), on known floor at least WALL_CLEAR_M from any wall, at least
     MIN_SPOTS_PER_ROOM in a room big enough for them, ordered room by room
     from the dock so the robot does not cross the house back and forth.
  2. calibration backed up (ws_backup._auto_backup, the one path every
     operation's safety net takes), else the run does not start.
  3. each spot: go-to; the map and status read every POLL_S until the robot
     stands within ARRIVE_M of it (or GOTO_TIMEOUT_S passes: the spot is
     skipped); then the tag is listened to for DWELL_S (once DWELL_MORE_S
     more when too few receivers heard it), by the walker's own rules; then
     one point is added through calibration_store's normal path, where the
     robot says it stands, labelled "[robot] <run id> <room>". The tag
     counts as on, as in a clean (2026-12-15): a stop waits, in memory only,
     until the tag's readings at two later stops clearly moved from its own
     or the run ends, and then goes in (vacuum_use.TagWatch); only when
     readings that stayed put while the robot moved 2 m or more show the tag
     lying somewhere does the run end ("beacon_off"), leaving out the stops
     after the last one known to be taken with it on. Nobody is asked
     whether the tag is on. A stop where another run stood goes in as this
     run's own point, the spot's weight split between the visits
     (vacuum_use.async_add_stop). The robot's heading is kept with each stop
     where its position carries one.
  4. having gone to every spot, the robot goes back to up to two spots it
     already stood on to look for a tag lost before the last stops
     (_confirm); those readings never go in.
  5. the end, Stop, an error or RUN_LIMIT_S: every stop still waiting goes
     in, and the robot is sent home.

Nothing survives a Home Assistant restart: a run going then is over (its
points stay, and stay undoable).

Research, 2026-11-24 (Valetudo 2026.10.0 source, Home Assistant's developer
docs): every advertisement during a stop (vacuum_sampler.py); the robot read
again when the stop ends, the stop dropped if it moved or is no longer idle;
a run ends sending nothing once someone or a Valetudo timer has the robot
(cleaning, driven by hand, paused, home on its own); a spot it reports it
cannot reach (a transient error) is skipped; a robot settled within ACCEPT_M
of its target, in the planned room, is at its stop; a run never starts on a
map the robot has made again since the import (its dock moved) or one with no
dock; the robot's no-go areas, virtual walls and obstacles are kept clear of;
a Valetudo timer firing within two hours is said on the card. How the stops'
readings are used is the owner's choice, made before the first run
(vacuum_use.py).

Wi-Fi at each spot (the owner said yes to the robot for the Wi-Fi coverage
heatmap, 2026-11-24). Once the robot stands at a spot it is asked
GET /api/v2/robot/capabilities/WifiConfigurationCapability, Valetudo's
ValetudoWifiStatus {state: "connected" | "not_connected" | "unknown",
details: {ssid, bssid, signal (dBm), frequency ("2.4ghz" | "5ghz"), ips,
upspeed, downspeed}}. Each answer is kept in the vacuum store (the last
WIFI_KEPT); one that fails is skipped and the run goes on. Other integrations
(UniFi Utopia, which finds the robot among UniFi's clients by its IP) read
them through one admin-only command, versioned:

  padspan_ha/robot_wifi_readings  ->  {
      "version": 1,
      "robot_ip": "192.168.1.50" | null,    # from details.ips, the last one known
      "readings": [{"run_id": "rr_1a2b3c", "ts": 1764000000.0,   # epoch seconds, the stop's middle
                    "ts_start": 1763999990.0, "ts_end": 1764000010.0,  # the stop (2026-11-24, research S8)
                    "x_m": 3.21, "y_m": 4.5, "floor_id": "main", "room": "Kitchen",
                    "signal": -61, "bssid": "aa:bb:cc:dd:ee:ff",       # the median of the stop's reads
                    "frequency": "5ghz", "state": "connected",
                    "kind": "stop", "weight": 1.0}, ...]                 # oldest first
  }

ts_start and ts_end are on readings from 2026-11-24 on (older ones have ts
alone): a joining integration takes only what was heard between them.

kind and weight (2026-11-25, additive; version stays 1): "stop" at
STOP_WEIGHT (1.0) for a run's stop, "moving" at MOVING_WEIGHT (0.1) for a
reading taken while the robot cleans or drives on its own (vacuum_moving.py,
the owner's switch on its card, off by default). A moving reading has no
run_id, ts_start or ts_end: ts is the moment its Wi-Fi was read, its place
where the robot's map put it within vacuum_moving.FRESH_S (3 s) of that. A reading without kind
or weight is a stop at 1.0. A joining integration takes UniFi's side for a
moving reading only from a sample taken within a few seconds of its ts.

Fields Valetudo does not give are null. The SSID is not kept; neither it nor
a BSSID goes into the opt-in report (a run that read Wi-Fi is counted, no more).
Another integration in the same Home Assistant can read the same answer
without the websocket: robot_wifi_snapshot(hass) below.
"""

import asyncio
import json
import logging
import math
import os
import statistics
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from .calibration_store import ROBOT_LABEL, PointsChangeRefused
from .const import CALIBRATION_STORE_KEY, DATA_CALIBRATION, DATA_FABRIC, DOMAIN
from . import vacuum_import as vi
from . import vacuum_use as vu
from .vacuum_sampler import StopSampler, samples_bucket
from .quiet_errors import note as _quiet_error
from .util import address_url, async_check_address

_LOGGER = logging.getLogger(__name__)

DATA_RUN = "vacuum_run"

RUN_SPACING_M = 1.5          # spots this far apart, a grid in each room
WALL_CLEAR_M = 0.4           # a spot this far from any wall, on floor the robot mapped
MIN_SPOTS_PER_ROOM = 2       # in a room big enough: a small room gets these, further than SMALL_APART_M apart
SMALL_APART_M = 1.0
ARRIVE_M = 0.3               # there: this close to the spot
STILL_M = 0.05               # and moved less than this since the last read
POLL_S = 2.0                 # the robot read this often while it drives
GOTO_TIMEOUT_S = 90.0        # a spot not reached by then is skipped
DWELL_S = 20.0               # the tag listened to this long (a ~200 ms beacon: ~100 adverts)
DWELL_MORE_S = 15.0          # once more, when too few receivers heard it
RUN_LIMIT_S = 2 * 3600.0     # a run ends after this, wherever it is
TAG_Z_M = 0.1                # the tag rides on the robot's top, about this off the floor
RUNS_KEPT = 20               # runs in the history; one whose points are still in calibration is never dropped
LOW_BATTERY = 20             # %: below this a run going ends (the robot needs its dock); a start is under the field rule
# The field rule (plan §13; RobotDriver.leave_dock_refusal), for every kind: a Valetudo robot at its address too since
# 2026-12-01 (the owner: "Same rule everywhere"; contracts R5's "no dock rule" for it is over).
RUN_MIN_BATTERY = 40         # %: a robot leaves its dock, for a run or to map, only charging there with this much
STATS_EVERY_S = 30.0         # a Valetudo robot's clean statistics read at most this often while it cleans (job_refresh)
ROBOT_SILENT_S = 180.0       # one that should be on the move and sends no new map frame this long is not answering
SILENT_WHILE = ("cleaning", "moving", "returning")
HELD_DAYS = 7                # held stops of a run from before 2026-12-16, not added this long, are left out
POLL_FAILS = 3               # robot reads in a row that may fail while it drives before the run gives up
LABEL_PREFIX = ROBOT_LABEL     # calibration_store.is_owner_point: a run's points are PadSpan's, not the owner's
HEARD_WINDOW_S = 60.0        # "heard now": within the last minute
ACCEPT_M = 1.0               # a robot settled this near its target, in the planned room, is at its stop (research S4)
DOCK_MOVED_M = 0.3           # the dock further than this from the import's: the map has changed (research B3)
FRAME_MOVED_M = 0.5          # RL: the robot's map fits best this far from where its link puts it: another frame
FRAME_BETTER = 0.05          # ...and better there by this much (a part of the house, mapped again, wanders less)
TIMER_AHEAD_S = 2 * 3600.0   # a Valetudo timer firing this soon is said on the card (research S10)
SAMPLE_EVERY_S = 1.0         # the scanners read this often during a stop, without the every-packet callback
WIFI_READS = 3               # Wi-Fi reads per stop; the median signal is kept (research S8)
TIMERS_PATH = "/api/v2/timers"
# A Valetudo status the run did not ask for: someone (a person, a timer) has the robot now (research B2).
TAKEN_OVER = ("cleaning", "manual_control", "paused")
MAP_PATH = "/api/v2/robot/state/map"
ATTRS_PATH = "/api/v2/robot/state/attributes"
GOTO_PATH = "/api/v2/robot/capabilities/GoToLocationCapability"
CONTROL_PATH = "/api/v2/robot/capabilities/BasicControlCapability"
CONTROL_ACTIONS = ("start", "pause", "home")
STATS_PATH = "/api/v2/robot/capabilities/CurrentStatisticsCapability"   # [ValetudoDataPoint]: the clean's area, time
WIFI_PATH = "/api/v2/robot/capabilities/WifiConfigurationCapability"
# Cleaning presets from an Atlas screen (ws_robot_atlas.py, WP11): a Valetudo robot's own rooms and zones, and the
# list of what its Valetudo can do (CapabilitiesRouter.js: the capability type names), read at most once an hour.
SEGMENT_PATH = "/api/v2/robot/capabilities/MapSegmentationCapability"
ZONE_PATH = "/api/v2/robot/capabilities/ZoneCleaningCapability"
CAPS_PATH = "/api/v2/robot/capabilities"
# Its rooms named from PadSpan's, split and joined first (robot_valetudo_names.py; brief 2026-12-05 item 2): each change
# only where its capability list has the capability (MapSegmentEditCapabilityRouter.js, MapSegmentRenameCapability…).
EDIT_CAP, RENAME_CAP = "MapSegmentEditCapability", "MapSegmentRenameCapability"
EDIT_PATH = f"/api/v2/robot/capabilities/{EDIT_CAP}"
RENAME_PATH = f"/api/v2/robot/capabilities/{RENAME_CAP}"
SAID_MAX_BYTES = 4096        # a refusal's body read at most this long
SAID_MAX = 300               # characters kept of the robot's own sentence
CAPS_TTL_S = 3600.0
CAPS_KEPT = "robot_caps"     # hass.data[DOMAIN][CAPS_KEPT]: {address: (monotonic, [type names])}
MAX_ZONES = 4                # rectangles one zone clean takes: Valetudo's maxZoneCount for the Dreame family, the P10's
WIFI_KEPT = 2000             # Wi-Fi readings kept, the oldest dropped first
WIFI_VERSION = 1             # padspan_ha/robot_wifi_readings' shape
# How much one reading counts on the coverage map (the owner, 2026-11-25: "a far lower weight than standing
# still"): a stop stood ~20 s with three reads and its median; one taken on the move is a single read, up to
# vacuum_moving.FRESH_S (3 s) from its position, somewhere along about a metre of the robot's path. This one place sets both;
# the answer carries each reading's weight, and the Wi-Fi screen weighs by what it is given.
STOP_WEIGHT = 1.0
MOVING_WEIGHT = 0.1
MOVING_KEPT = 5000           # readings taken on the move, kept apart from the stops' WIFI_KEPT, the oldest dropped first


class RobotError(Exception):
    """The robot could not be reached or refused; `code` says which, for the card's words. said: Valetudo's own
    sentence for what it refused (an HTTP 500's body, robot_call), or None."""

    def __init__(self, code: str, text: str, said: str | None = None) -> None:
        super().__init__(text)
        self.code = code
        self.said = said


class RobotLeft(Exception):
    """The robot is going home on its own, or its battery is low: the run ends and sends nothing more."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


class RunRefused(Exception):
    """A run (or an undo) that cannot start, with a code the card puts in words."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code


# ── talking to Valetudo ─────────────────────────────────────────────────────

def robot_base(vs: vi.VacuumStore) -> str:
    """The robot's address: the one given in its card, else the link's when
    the map was imported from the robot's address. "" when neither."""
    url = str(((vs.data.get("robot") or {}).get("url")) or "").strip()
    lk = vs.data.get("link")
    if not url and isinstance(lk, dict) and lk.get("read") == "url":
        url = str(lk.get("ref") or "")
    url = url.rstrip("/")
    if url.endswith(MAP_PATH):
        url = url[:-len(MAP_PATH)]
    return url


async def robot_call(hass, base: str, method: str, path: str, body: dict | None = None,
                     auth: tuple[str, str] | None = None) -> Any:
    """One request to the robot's Valetudo. GET answers its JSON, PUT None.

    The same rules as the map import (vacuum_import.fetch_url_json): never this
    machine nor a link-local address, no redirect followed. The user and
    password go in the request only, never in a log or the report."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession  # noqa: PLC0415
    import aiohttp  # noqa: PLC0415
    url = address_url(base, path)
    await async_check_address(hass, url, "the robovac")
    try:
        async with async_get_clientsession(hass).request(
                method, url, json=body, timeout=aiohttp.ClientTimeout(total=15), allow_redirects=False,
                auth=aiohttp.BasicAuth(*auth) if auth else None) as resp:
            if resp.status == 401:
                raise RobotError("auth", "The robovac asked for its Valetudo user name and password (HTTP 401)")
            if 300 <= resp.status < 400:
                raise RobotError("refused", f"The robovac's address sent PadSpan on to another address (HTTP {resp.status})")
            if resp.status >= 400:
                # Valetudo words what it refused in a 500's body (CapabilityRouter.sendErrorResponse: a JSON string),
                # kept on the error for the caller to put in a code (robot_valetudo_names.refused_as); never logged.
                said = said_of(await vi.read_capped(resp, cap=SAID_MAX_BYTES)) if resp.status == 500 else None
                raise RobotError("refused", f"The robovac answered HTTP {resp.status}", said)
            if method != "GET":
                return None
            raw = await vi.read_capped(resp)
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise RobotError("unreachable", f"The robovac did not answer ({type(exc).__name__})") from exc
    except vi.VacuumImportError as exc:
        raise RobotError("refused", "The robovac's answer is too large") from exc
    except ValueError as exc:      # a login aiohttp will not send (a ":" in the user name), or a bad address
        raise RobotError("bad_login", "The robovac's address or login cannot be used") from exc
    try:
        return await hass.async_add_executor_job(vi._json_answer, raw)
    except vi.VacuumImportError as exc:
        raise RobotError("refused", str(exc)) from exc


def said_of(raw: bytes) -> str | None:
    """Valetudo's own sentence in a refusal's body (a JSON string), at most SAID_MAX characters; None for anything
    else."""
    try:
        txt = json.loads(raw.decode("utf-8"))
    except ValueError:                   # not UTF-8 (UnicodeDecodeError), or not JSON
        return None
    if not isinstance(txt, str):
        return None
    return txt.strip()[:SAID_MAX] or None


def robot_state(attrs: Any) -> dict[str, Any]:
    """Status and battery from Valetudo's attributes list (StatusStateAttribute,
    BatteryStateAttribute); missing parts are None, unknown words kept as sent."""
    out: dict[str, Any] = {"status": None, "flag": None, "error": None, "error_kind": None, "error_subsystem": None,
                           "battery": None, "charging": None}
    for a in attrs if isinstance(attrs, list) else []:
        if not isinstance(a, dict):
            continue
        if a.get("__class") == "StatusStateAttribute":
            out["status"] = str(a.get("value") or "")[:40] or None
            out["flag"] = str(a.get("flag") or "")[:40] or None
            err = a.get("error")
            if isinstance(err, dict):
                out["error"] = str(err.get("message") or "")[:200] or None
                sev = err.get("severity") if isinstance(err.get("severity"), dict) else {}
                out["error_kind"] = str(sev.get("kind") or "")[:20] or None          # transient | permanent | unknown
                out["error_subsystem"] = str(err.get("subsystem") or "")[:20] or None
        elif a.get("__class") == "BatteryStateAttribute":
            lv = a.get("level")
            out["battery"] = round(float(lv)) if isinstance(lv, (int, float)) else None
            out["charging"] = a.get("flag") == "charging"
    return out


def job_of(attrs: Any) -> dict[str, Any]:
    """The job's signals from Valetudo's attributes (the Beacon improvement program, contracts §21.4.2): status,
    battery, error and on_power (charging) from robot_state; task "status/flag"; kind mapping, clean or other; the
    operation mode (vacuum, mop, both). A robot with no such preset mops whenever its mop is fitted (Valetudo's
    AttachmentStateAttribute mop attached: many Roborock and Dreame models, which have no operation mode), so both;
    else vacuum. active while cleaning, paused, returning, moving or resumable. area and time come with
    beacon_job(stats=True)."""
    st = robot_state(attrs)
    status, flag = st["status"], st["flag"]
    mode, chosen, mop_on = "vacuum", False, False
    for a in attrs if isinstance(attrs, list) else []:
        if not isinstance(a, dict):
            continue
        if a.get("__class") == "PresetSelectionStateAttribute" and a.get("type") == "operation_mode":
            v = str(a.get("value") or "")
            mode = {"vacuum": "vacuum", "mop": "mop", "vacuum_and_mop": "both", "vacuum_then_mop": "both"}.get(v)
            chosen = True
        elif a.get("__class") == "AttachmentStateAttribute" and a.get("type") == "mop" and a.get("attached") is True:
            mop_on = True
    if mop_on and not chosen:
        mode = "both"
    return {"status": status, "kind": "mapping" if flag == "mapping" else "clean" if status == "cleaning" else "other",
            "task": f"{status}/{flag}", "area": None, "time": None, "mode": mode,
            "active": status in ("cleaning", "paused", "returning", "moving") or flag == "resumable",
            "returning_paused": None, "scheduled": None, "battery": st["battery"], "on_power": st["charging"],
            "error": st["error"]}


def wifi_of(status: Any) -> dict[str, Any] | None:
    """A ValetudoWifiStatus as one reading's Wi-Fi part, or None (not one)."""
    if not isinstance(status, dict):
        return None
    d = status.get("details") if isinstance(status.get("details"), dict) else {}
    sig = d.get("signal")
    freq = d.get("frequency")
    return {"state": str(status.get("state") or "unknown")[:20],
            "signal": round(float(sig)) if isinstance(sig, (int, float)) and math.isfinite(sig) else None,
            "bssid": str(d.get("bssid"))[:40].lower() if d.get("bssid") else None,
            "frequency": freq if freq in ("2.4ghz", "5ghz") else None}


def robot_ip(status: Any) -> str | None:
    """The robot's own address from details.ips: an IPv4 one not link-local first."""
    import ipaddress  # noqa: PLC0415
    ips = ((status or {}).get("details") or {}).get("ips") if isinstance(status, dict) else None
    good = []
    for s in ips if isinstance(ips, list) else []:
        try:
            ip = ipaddress.ip_address(str(s).split("%")[0])
        except ValueError:
            continue
        if not (ip.is_link_local or ip.is_loopback):
            good.append(ip)
    good.sort(key=lambda ip: ip.version)
    return str(good[0]) if good else None


def map_check(lk: dict, vmap: Any) -> str | None:
    """Is the robot's map still the one imported (research B3)? "no_dock": it shows no dock; "map_changed":
    its dock is more than DOCK_MOVED_M from the import's, a map made again (some firmware wipes the robot's
    map), in another frame, where a stop's place would be wrong; None: the same map."""
    ents = vmap.get("entities") if isinstance(vmap, dict) and isinstance(vmap.get("entities"), list) else []
    return dock_check(lk, vi._point_entity(ents, "charger_location"))


def dock_check(lk: dict, dock: dict | None) -> str | None:
    """map_check's rule on the robot's dock as its map has it now ({x, y} in the link's units, or None), whatever
    the map came from: "no_dock", "map_changed" or None."""
    was = lk.get("dock") if isinstance(lk, dict) and isinstance(lk.get("dock"), dict) else None
    if not dock:
        return "no_dock"
    if not was or not isinstance(was.get("x_m"), (int, float)) or not isinstance(lk.get("to_m"), list) or \
            math.dist(vi._apply(lk["to_m"], dock["x"], dock["y"]), (was["x_m"], was["y_m"])) > DOCK_MOVED_M:
        return "map_changed"
    return None


def frame_check(lk: dict, cand: dict, house_rooms: dict) -> str | None:
    """RL (plan §16): is the robot still in the frame its link was fitted in? An unsaved map is made again on every
    run (the owner's P10: map_count 0, from its dock each time), so the frame is read before every clean. cand: its map
    now (vacuum_import.parse_valetudo or parse_calibrated_camera); house_rooms: the link floor's rooms
    (roomplan_import.floor_rooms_m). "map_changed": its dock is off the link's (dock_check), or its reached floor no
    longer fits where the link puts it (roomplan_import.reach_refit: not well anywhere near, or better FRAME_MOVED_M
    or more away); "map_unknown": its picture says too little; None: the same frame."""
    from . import roomplan_import as RP  # noqa: PLC0415
    inv = vi.invert(cand.get("to_m"))
    to_m = lk.get("to_m") if isinstance(lk, dict) else None
    if inv is None or not isinstance(to_m, list) or len(to_m) != 6:
        return "map_unknown"
    dock, was = cand.get("dock"), lk.get("dock")
    if dock and isinstance(was, dict) and isinstance(was.get("x_m"), (int, float)):
        x, y = vi._apply(inv, dock["x_m"], dock["y_m"])
        if dock_check(lk, {"x": x, "y": y}):
            return "map_changed"
    reached = vi.reached_of(cand["png"], cand["m_per_px"])
    if not reached:
        return "map_unknown"
    world = lambda pts: [vi._apply(to_m, *vi._apply(inv, x, y)) for x, y in pts]  # noqa: E731
    got = RP.reach_refit({"floor": world(reached["floor"]), "walls": world(reached["walls"])}, house_rooms)
    if got is None:
        return "map_unknown"
    if got["score"] < RP.REACH_MIN or (got["moved_m"] > FRAME_MOVED_M and got["score"] > got["here"] + FRAME_BETTER):
        return "map_changed"
    return None


async def frame_moved(hass, lk: dict, vmap: Any = None) -> str | None:
    """frame_check on the robot's map as it is now, for a link made onto a floor's kept rooms (RL; any other link:
    None, its dock rule is map_check's). vmap: the ValetudoMap already read (a run's start, the card); without one
    the link's camera is read in Home Assistant (its picture and attributes). Read before every clean, a run or a
    zone (plan §16): a map that cannot be read says "map_unknown", so nothing is sent on a frame not known."""
    if not (isinstance(lk, dict) and lk.get("kept_rooms")):
        return None
    from . import roomplan_import as RP  # noqa: PLC0415
    try:
        if isinstance(vmap, dict):
            cand = await hass.async_add_executor_job(vi.parse_valetudo, vmap)
        elif lk.get("read") in ("camera_attrs", "camera_png") and lk.get("ref"):
            cand = (await vi.read_link_map(hass, lk))[0]
        else:
            return "map_unknown"
        fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        rooms = RP.floor_rooms_m(fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {},
                                 str(lk.get("floor_id") or ""))
        return await hass.async_add_executor_job(frame_check, lk, cand, rooms)
    except vi.VacuumImportError:
        return "map_unknown"
    except Exception:  # noqa: BLE001 — a frame that cannot be read is not known: nothing is sent on it
        _quiet_error("vacuum_run:frame")
        _LOGGER.debug("PadSpan: the robot's map could not be checked against its link", exc_info=True)
        return "map_unknown"


def padspan_rooms(plan: dict, lk: dict, rooms_flat: dict, room: str | None, innermost: bool = False) -> dict:
    """A plan on a link made onto a floor's kept rooms (RL, contracts §8.5), in PadSpan's room names: each spot's room
    is the PadSpan room it lands in through the link, and a spot in none is dropped; rooms the names in spot order;
    small the PadSpan rooms with no spot that the plan found too small, by the robot's name for them (link.room_match)
    or by their own (a plan on PadSpan's rooms), never one the robot did not map. room, a PadSpan name: its spots
    only. innermost: rooms named by positioning_innermost_room (subzones.room_at)."""
    from .subzones import room_at  # noqa: PLC0415
    fid = str(lk.get("floor_id") or "")
    spots = []
    for s in plan.get("spots") or []:
        name = room_at(rooms_flat, fid, *vi._apply(lk["to_m"], s["x"], s["y"]), innermost)
        if name:
            spots.append({**s, "room": name})
    if room:
        spots = [s for s in spots if s["room"] == room]
    names = list(dict.fromkeys(s["room"] for s in spots))
    match = {m.get("robot_name"): m.get("room") for m in lk.get("room_match") or [] if isinstance(m, dict)}
    mine = {n for n, g in (rooms_flat or {}).items() if isinstance(g, dict) and str(g.get("floor_id") or "") == fid}
    small: list[str] = []
    for n in plan.get("small") or []:
        p = match.get(n) or (n if n in mine else "")
        if p and p not in names and p not in small and (not room or p == room):
            small.append(p)
    return {**plan, "spots": spots, "rooms": names, "small": small}


MAP_REFUSED = {
    "no_dock": "The robovac's map shows no dock",
    "map_changed": "The robovac's map has changed since it was imported (a robovac can lose its map and make a new one), "
                   "so its spots would land in the wrong places: import it again",
    # A robot through Home Assistant (robot_ha, robot_dreame; contracts §3.4): its link or its map now.
    "map_unknown": "PadSpan cannot tell whether the robovac's map is still the one imported: import its map again",
    "map_other_robot": "Its map was imported from another robovac's camera: import this robovac's map",
    "map_saved_frame": "That is one of its saved maps, which are in another frame: import its live map",
    "map_not_ready": "The robovac has no map yet: let it finish a mapping run, then read its camera again",
}
MAP_AGAIN = "Import the robovac's map again first"      # a link or map code a driver gives that MAP_REFUSED does not word


def segments_of(vmap: Any) -> list[dict]:
    """A ValetudoMap's rooms as the robot knows them: [{"id", "name", "area"}] of its segment layers, in layer order,
    the name as the import gives it (vi.segment_name), the area its floor in m² (segment_m2). A layer without a
    segment id is skipped. Reads nothing."""
    out = []
    ps = vmap.get("pixelSize") if isinstance(vmap, dict) else None
    for n, lay in enumerate(vmap.get("layers") or [] if isinstance(vmap, dict) else []):
        if not isinstance(lay, dict):
            continue
        md = lay.get("metaData") if isinstance(lay.get("metaData"), dict) else {}
        if lay.get("type") == "segment" and md.get("segmentId") not in (None, ""):
            out.append({"id": str(md["segmentId"])[:40], "name": vi.segment_name(lay, n), "area": segment_m2(lay, ps)})
    return out


def segment_m2(lay: dict, ps: Any) -> float | None:
    """A segment layer's floor in m², to 0.01: the metaData.area Valetudo gives every layer (ValetudoMap.addLayer: its
    pixels times pixelSize², in cm²), else its pixels counted; None with neither. A saved preset's rooms are held to it
    (robot_presets.room_changed: a split, a join or a new map that numbers its rooms the same)."""
    md = lay.get("metaData") if isinstance(lay.get("metaData"), dict) else {}
    cm2 = md.get("area")
    if isinstance(cm2, bool) or not isinstance(cm2, (int, float)) or not math.isfinite(cm2) or cm2 < 0:
        runs = _runs_of(lay)
        ok = isinstance(ps, (int, float)) and not isinstance(ps, bool) and math.isfinite(ps) and ps > 0
        cm2 = sum(runs[2::3]) * ps * ps if runs and ok else None
    return round(cm2 / 10000.0, 2) if cm2 is not None else None

MAP_DATA_WALLS, MAP_DATA_CARPET, MAP_DATA_FLOOR = "255", "512", "0"


def _runs_of(lay: dict) -> list[int]:
    """A layer's compressedPixels as they are ([x, y, count, ...], grid pixels), else its old plain pixels made into
    runs; [] when neither is whole."""
    cp = lay.get("compressedPixels")
    if isinstance(cp, list) and cp and len(cp) % 3 == 0 and all(isinstance(v, int) for v in cp):
        return cp
    p = lay.get("pixels")
    if not (isinstance(p, list) and p and len(p) % 2 == 0 and all(isinstance(v, int) for v in p)):
        return []
    out: list[int] = []
    for x, y in sorted(zip(p[::2], p[1::2]), key=lambda q: (q[1], q[0])):
        if out and out[-2] == y and out[-3] + out[-1] == x:
            out[-1] += 1
        else:
            out += [x, y, 1]
    return out


def _poly_runs(pts: list[tuple[float, float]]) -> list[int]:
    """The grid pixels whose centres are inside a polygon (grid units; even-odd, by scanline), as runs."""
    out: list[int] = []
    ys = [p[1] for p in pts]
    for j in range(math.floor(min(ys)), math.ceil(max(ys)) + 1):
        yc = j + 0.5
        xs = sorted(x1 + (yc - y1) * (x2 - x1) / (y2 - y1)
                    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]) if (y1 > yc) != (y2 > yc))
        for a, b in zip(xs[::2], xs[1::2]):
            i0, i1 = math.ceil(a - 0.5), math.floor(b - 0.5)
            if i1 >= i0:
                out += [i0, j, i1 - i0 + 1]
    return out


def map_data_of(vmap: Any) -> dict | None:
    """A ValetudoMap as the robot card draws a robot's map data (views/robovac_link.js parseMapData's shape; the owner,
    2026-12-01: a robot running Valetudo at its address gets the card a Dreame robot has): {left: 0, top: 0, grid: its
    pixelSize, w, h (grid pixels), layers: {"255": its walls, "<segment id>": each room's floor, "512": its carpets,
    where it has any; "0": its floor, only on a map with no rooms}, names: [{x, y, name}] each room's middle, dock and
    robot [x, y] or None, y_down: true}. Layers are compressedPixels runs [x, y, count, ...] in grid pixels, as Valetudo
    sends them (no work done on them); every place is in the map's centimetres, the link's units for format
    "valetudo" (vacuum_import.parse_valetudo). None when it is not a map with a floor. Reads nothing."""
    if not isinstance(vmap, dict) or not isinstance(vmap.get("layers"), list):
        return None
    ps = vmap.get("pixelSize")
    if not isinstance(ps, (int, float)) or isinstance(ps, bool) or not 0.5 <= ps <= 50:
        return None
    layers: dict[str, list[int]] = {}
    names, floor = [], []
    for n, lay in enumerate(vmap["layers"]):
        if not isinstance(lay, dict):
            continue
        runs = _runs_of(lay)
        md = lay.get("metaData") if isinstance(lay.get("metaData"), dict) else {}
        if not runs:
            continue
        if lay.get("type") == "wall":
            layers[MAP_DATA_WALLS] = layers.get(MAP_DATA_WALLS, []) + runs
        elif lay.get("type") == "floor":
            floor += runs
        elif lay.get("type") == "segment" and md.get("segmentId") not in (None, ""):
            sid = str(md["segmentId"])[:40]
            layers[sid] = layers.get(sid, []) + runs
            dim = lay.get("dimensions") if isinstance(lay.get("dimensions"), dict) else {}
            mx, my = (dim.get("x") or {}).get("mid"), (dim.get("y") or {}).get("mid")
            if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (mx, my)):
                names.append({"x": round((mx + 0.5) * ps), "y": round((my + 0.5) * ps), "name": vi.segment_name(lay, n)})
    if all(k == MAP_DATA_WALLS for k in layers):
        if not floor:
            return None
        layers[MAP_DATA_FLOOR] = floor                      # no rooms of its own: its floor, so the card has one
    carpet: list[int] = []
    ents = vmap.get("entities") if isinstance(vmap.get("entities"), list) else []
    for e in ents:
        p = e.get("points") if isinstance(e, dict) and e.get("type") == "carpet" else None
        if isinstance(p, list) and len(p) >= 6 and len(p) % 2 == 0 and all(isinstance(v, (int, float)) for v in p):
            carpet += _poly_runs([(p[i] / ps, p[i + 1] / ps) for i in range(0, len(p), 2)])
    if carpet:
        layers[MAP_DATA_CARPET] = carpet
    size = vmap.get("size") if isinstance(vmap.get("size"), dict) else {}
    w = math.ceil(size["x"] / ps) if isinstance(size.get("x"), (int, float)) else \
        max(v[i] + v[i + 2] for v in layers.values() for i in range(0, len(v), 3))
    h = math.ceil(size["y"] / ps) if isinstance(size.get("y"), (int, float)) else \
        max(v[i + 1] + 1 for v in layers.values() for i in range(0, len(v), 3))
    pt = lambda kind: (lambda q: [round(q["x"]), round(q["y"])] if q else None)(vi._point_entity(ents, kind))  # noqa: E731
    return {"left": 0, "top": 0, "grid": ps, "w": w, "h": h, "layers": layers, "names": names,
            "dock": pt("charger_location"), "robot": pt("robot_position"), "y_down": True}


# A start refused from the robot's state (RobotDriver.start_refusal; contracts §3.5): the code, and why in plain words.
START_REFUSED = {
    "robot_busy": "The robovac is busy (cleaning, paused or on its way home): let it finish or dock it first",
    "not_charging": "A room location run needs the robovac charging on its dock, so it is never left flat away from it: "
                    "check that the dock has power and the robovac sits on it",
    "battery_low_run": f"A room location run needs the robovac at {RUN_MIN_BATTERY} % or more: let it charge first",
}


def timer_soon(timers: Any, now: datetime | None = None, ahead_s: float = TIMER_AHEAD_S) -> str | None:
    """When the next enabled Valetudo timer fires within ahead_s (its time, UTC, ISO), or None.
    Timers are UTC, dow Sunday = 0 (Valetudo's ValetudoTimer)."""
    now = now or datetime.now(timezone.utc)
    best = None
    for t in (timers.values() if isinstance(timers, dict) else timers if isinstance(timers, list) else []):
        if not isinstance(t, dict) or not t.get("enabled"):
            continue
        try:
            hour, minute, dows = int(t.get("hour")), int(t.get("minute")), {int(d) for d in t.get("dow") or []}
        except (TypeError, ValueError):
            continue
        for day in (0, 1):
            at = (now + timedelta(days=day)).replace(hour=hour, minute=minute, second=0, microsecond=0)
            if (at.weekday() + 1) % 7 in dows and 0 <= (at - now).total_seconds() <= ahead_s:
                best = at if best is None or at < best else best
    return best.isoformat() if best else None


# ── planning the spots ──────────────────────────────────────────────────────

def plan_spots(vmap: Any, room: str | None = None) -> dict[str, Any]:
    """Where the robot goes, from its own map: {"spots": [{room, x, y}] in the
    robot's centimetres, in the order it goes; "rooms": every room's name;
    "small": rooms too small for a spot}. `room`: that one room only."""
    if not isinstance(vmap, dict) or not isinstance(vmap.get("layers"), list):
        raise vi.VacuumImportError("Not a Valetudo map (no layers)")
    ps = float(vmap.get("pixelSize") or 5)
    if not (0.5 <= ps <= 50):
        raise vi.VacuumImportError("The map's pixel size is missing or unusable")
    walls: set[tuple[int, int]] = set()
    free: set[tuple[int, int]] = set()
    segs: list[tuple[str, set[tuple[int, int]]]] = []
    budget = vi.MAX_MASK_PX
    for lay in vmap["layers"]:
        if not isinstance(lay, dict) or lay.get("type") not in ("floor", "wall", "segment"):
            continue
        px = vi._layer_pixels(lay, budget)
        budget -= len(px)
        if lay["type"] == "wall":
            walls.update(px)
            continue
        free.update(px)
        if lay["type"] == "segment" and px:
            segs.append((vi.segment_name(lay, len(segs)), set(px)))
    rooms = [n for n, _ in segs]
    c = max(1, math.ceil(WALL_CLEAR_M * 100 / ps))
    disc = [(dx, dy) for dx in range(-c, c + 1) for dy in range(-c, c + 1) if dx * dx + dy * dy <= c * c]

    # The owner's own restrictions on the robot's map (research S3): never a spot in a
    # no-go area, nor within WALL_CLEAR_M of a virtual wall or an obstacle the robot saw.
    ents = vmap.get("entities") if isinstance(vmap.get("entities"), list) else []
    nogo, lines, dots = [], [], []
    for e in ents:
        p = e.get("points") if isinstance(e, dict) else None
        if not isinstance(p, list) or len(p) < 2 or not all(isinstance(v, (int, float)) for v in p):
            continue
        xy = [(float(p[i]) / ps, float(p[i + 1]) / ps) for i in range(0, len(p) - 1, 2)]
        if e.get("type") == "no_go_area" and len(xy) >= 3:
            nogo.append(xy)
        elif e.get("type") == "virtual_wall" and len(xy) >= 2:
            lines.append((xy[0], xy[1]))
        elif e.get("type") == "obstacle":
            dots.append(xy[0])

    def _inside(x: float, y: float, poly: list) -> bool:
        hit = False
        for i in range(len(poly)):
            (x1, y1), (x2, y2) = poly[i - 1], poly[i]
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                hit = not hit
        return hit

    def _to_line(x: float, y: float, a: tuple, b: tuple) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)

    def allowed(x: int, y: int) -> bool:
        cx, cy = x + 0.5, y + 0.5
        return (not any(_inside(cx, cy, g) for g in nogo)
                and all(_to_line(cx, cy, a, b) > c for a, b in lines)
                and all(math.hypot(cx - ox, cy - oy) > c for ox, oy in dots))

    def clear(x: int, y: int) -> bool:
        return allowed(x, y) and all((x + dx, y + dy) in free and (x + dx, y + dy) not in walls for dx, dy in disc)

    step = max(1, round(RUN_SPACING_M * 100 / ps))
    sub = max(1, round(0.25 * 100 / ps))
    apart = SMALL_APART_M * 100 / ps
    per_room: list[tuple[str, list[tuple[int, int]]]] = []
    small: list[str] = []
    for name, mask in segs:
        if room and name != room:
            continue
        xs, ys = [p[0] for p in mask], [p[1] for p in mask]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        # The grid centred in the room's box, so the margins on both sides match.
        gx, gy = x0 + ((x1 - x0) % step) // 2, y0 + ((y1 - y0) % step) // 2
        pts = [(x, y) for x in range(gx, x1 + 1, step) for y in range(gy, y1 + 1, step)
               if (x, y) in mask and clear(x, y)]
        if len(pts) < MIN_SPOTS_PER_ROOM:
            # A small room: the clear spots on a finer grid, the one nearest the
            # middle first, then the furthest from those already taken.
            cand = [(x, y) for x in range(x0, x1 + 1, sub) for y in range(y0, y1 + 1, sub)
                    if (x, y) in mask and clear(x, y)]
            if cand and not pts:
                mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                pts.append(min(cand, key=lambda p: (p[0] - mx) ** 2 + (p[1] - my) ** 2))
            while cand and len(pts) < MIN_SPOTS_PER_ROOM:
                far = max(cand, key=lambda p: min(math.dist(p, q) for q in pts))
                if min(math.dist(far, q) for q in pts) < apart:
                    break
                pts.append(far)
        if pts:
            per_room.append((name, pts))
        else:
            small.append(name)
    # Room by room from the dock (else where the robot is): the room with the
    # nearest spot next, and in it the nearest spot each time.
    start = vi._point_entity(ents, "charger_location") or vi._point_entity(ents, "robot_position")
    at = (start["x"] / ps, start["y"] / ps) if start else (per_room[0][1][0] if per_room else (0, 0))
    order: list[dict[str, Any]] = []
    left = list(per_room)
    while left:
        i = min(range(len(left)), key=lambda k: min(math.dist(at, p) for p in left[k][1]))
        name, pts = left.pop(i)
        pts = list(pts)
        while pts:
            j = min(range(len(pts)), key=lambda k: math.dist(at, pts[k]))
            at = pts.pop(j)
            # The middle of the pixel, in whole centimetres: the robot's own map unit.
            order.append({"room": name, "x": round((at[0] + 0.5) * ps), "y": round((at[1] + 0.5) * ps)})
    return {"spots": order, "rooms": rooms, "small": small}


# ── the tag on the robot ────────────────────────────────────────────────────

def good_readings(readings: list[dict]) -> list[dict]:
    """The walker's rule: receivers with enough samples, and enough of them, else []."""
    from .calibration_store import MIN_SCANNER_SAMPLES  # noqa: PLC0415
    ok = [r for r in readings if len(r["rssi_samples"]) >= MIN_SCANNER_SAMPLES]
    return ok if len(ok) >= vi.WALK_MIN_SOURCES else []


def tag_heard(hass, tag: str) -> dict[str, Any]:
    """Whether the tag on the robot is heard now: by how many receivers in the
    last minute, and how long ago it was last heard (None: heard by none).

    Each receiver's last time is the later of its newest sample and its newest
    record of the tag (bluetooth_live's per-receiver records, which the scanner
    reseed brings up to date every poll): Home Assistant passes an advert that
    says what the last one said to no callback, so a tag that sends the same
    packet every time is in the sample buffer once, at its first."""
    from .bluetooth_live import DATA_KEY, _now  # noqa: PLC0415
    tag = str(tag or "").strip().upper()
    out: dict[str, Any] = {"receivers": 0, "age_s": None}
    if not tag:
        return out
    bl = hass.data.get(DOMAIN, {}).get(DATA_KEY)
    now = _now()
    heard = {r["source"] for r in vi.tag_samples(hass, tag, HEARD_WINDOW_S)}
    last: dict[str, datetime] = {}
    for name, read in (("_rssi_samples", lambda v: v[-1][0] if v else None),
                       ("_seen_by_source", lambda v: getattr(v, "seen", None))):
        held = getattr(bl, name, None)
        per = next((v for k, v in held.items() if str(k).upper() == tag), None) if isinstance(held, dict) else None
        for src, v in (per or {}).items():
            t = read(v)
            if src != "_unknown" and isinstance(t, datetime) and (src not in last or t > last[src]):
                last[src] = t
    heard |= {s for s, t in last.items() if (now - t).total_seconds() <= HEARD_WINDOW_S}
    out["receivers"] = len(heard)
    if last:
        out["age_s"] = max(0, round((now - max(last.values())).total_seconds()))
    return out


# ── the driver: how the run engine reaches the robot ────────────────────────

class RobotDriver:
    """How the run engine reaches one robot (robot_driver_plan §3.2): plain dicts, in the link's units. The
    engine talks to a robot through these alone. The defaults are those of the first kind, a robot running
    Valetudo (ValetudoRestDriver): the link in its centimetres, its "moving" meaning on its way, a stop kept
    while it is idle, one OK never needed. Each method that reaches the robot is the kind's own."""

    kind = ""                                    # a closed word, the run's "via": valetudo_rest
    tested = True                                # PadSpan has driven this kind on a real robot; False: the owner's OK first
    can_run = True                               # it can be sent to a spot at all (else no_runs)
    frames: tuple[str, ...] = ("valetudo",)      # the link formats its runs may use
    moving_is_driving = True                     # its "moving" means still on its way; False: arrival by position alone
    settled: tuple[str, ...] = ("idle",)         # the statuses a stop is kept in
    seq_at_goto: Any = None                      # the position sample current as the last go-to went: never an arrival

    def __init__(self, hass, vs: vi.VacuumStore) -> None:
        self.hass, self.vs = hass, vs

    @property
    def poll_s(self) -> float:                   # each read at the time it is asked (tests set vr.POLL_S)
        return POLL_S

    @property
    def goto_timeout_s(self) -> float:
        return GOTO_TIMEOUT_S

    @property
    def still_m(self) -> float:
        return STILL_M

    def units_per_m(self, lk: dict | None) -> float:   # the link's units in a metre
        return 100.0

    def count(self, word: str) -> None:          # robot_drv:<word>, each word a literal at its call (telemetry)
        vi.robot_count(self.hass, word)

    def count_daily(self, word: str) -> None:
        vi.robot_count_daily(self.hass, word)

    def check_link(self, lk: dict) -> str | None:   # no I/O: a code when this link cannot carry this robot's runs
        return None

    def start_refusal(self, st: dict) -> str | None:   # no I/O: the code a start is refused with (START_REFUSED)
        return None

    def has_wifi(self) -> bool:                  # it reports its own Wi-Fi at a stop
        return True

    def patrols(self) -> bool:                   # no I/O: it goes to a spot in its camera patrol, which may speak
        return False

    def patrol_voice(self) -> bool | None:       # no I/O: its patrol's spoken message on (its switch); None: none known
        return None

    def ready(self) -> None:                     # no I/O: RunRefused when the robot cannot be reached at all
        raise NotImplementedError

    async def state(self) -> dict[str, Any]:     # robot_state()'s keys
        raise NotImplementedError

    async def pose(self) -> dict | None:         # {x, y, a} where it stands, and "seq" (the sample's own id) where the
        raise NotImplementedError                # kind repeats a sample until the next comes; or None

    async def plan_map(self) -> Any:             # the map a start checks and plans on
        raise NotImplementedError

    async def map_changed(self, lk: dict, vmap: Any) -> str | None:   # a MAP_REFUSED code, or None
        raise NotImplementedError

    async def plan(self, lk: dict, vmap: Any, room: str | None) -> dict[str, Any]:   # plan_spots' answer
        raise NotImplementedError

    async def timer_soon(self) -> str | None:    # its own timer firing soon, or None; never raises
        raise NotImplementedError

    async def goto(self, x: float, y: float) -> str:   # "sent" (on its way), "there" (at it already), "unreachable"
        raise NotImplementedError

    async def wifi(self) -> Any:                 # one read of its Wi-Fi
        raise NotImplementedError

    async def control(self, action: str, *, context=None) -> None:   # one of CONTROL_ACTIONS; context: HA's, who asked
        raise NotImplementedError

    # ── cleaning presets, for anyone at an Atlas screen (ws_robot_atlas.py, robot_presets.py; WP11) ──
    # A kind that cleans its own rooms or zones from PadSpan says so (can_rooms, can_zones) and sends them; the defaults
    # are a robot that only starts its own whole clean (Full house).
    max_zones = MAX_ZONES                        # rectangles one zone clean takes

    def buttons(self) -> dict[str, bool]:        # Start, Pause and Dock: a robot running Valetudo has all three
        return {"start": True, "pause": True, "home": True}

    def can_start(self) -> bool:                 # no I/O: Full house is offered
        return self.buttons()["start"]

    def can_rooms(self) -> bool:                 # no I/O: it cleans its own rooms (segments) when PadSpan names them
        return False

    def can_zones(self) -> bool:                 # no I/O: it cleans rectangles in its map's frame (the link's units)
        return False

    def can_areas(self) -> bool:                 # no I/O: it cleans PadSpan's rooms as Home Assistant's areas (robot_ha)
        return False

    def on_power(self, st: dict) -> bool | None:   # no I/O: sitting on a dock that charges it (true on a full battery)
        return st.get("status") == "docked"

    def clean_refusal(self, st: dict) -> str | None:
        """May a cleaning preset start now? The field rule a run keeps (plan §13; leave_dock_refusal): from its dock,
        charging there, RUN_MIN_BATTERY % or more, for every kind. The code that says why not, or None; reads
        nothing."""
        return self.leave_dock_refusal(st, self.on_power(st))

    async def capabilities(self) -> None:        # what can_rooms and can_zones answer from, where the kind must ask
        return None

    async def segments(self, vmap: Any = None) -> list[dict] | None:   # [{"id", "name"}] in its order; None: none known
        return None

    def segment_key(self, segment_id: str) -> str:   # the id a map import's rooms (link.room_match) give this segment
        return str(segment_id)

    def segments_map(self) -> str:               # no I/O: which of its maps segments() are of, where ids are per map
        return ""

    def links_map_now(self, lk: dict | None) -> bool:   # no I/O: the link was made on the map it shows now
        return True

    async def start(self, *, context=None) -> None:  # Full house: its own whole clean
        await self.control("start", context=context)

    async def clean_rooms(self, segment_ids: list[str], *, context=None) -> None:
        raise RobotError("not_supported", "This robovac can't clean single rooms from here")

    async def clean_zones(self, rects: list[list[int]], *, context=None) -> None:   # [x1, y1, x2, y2] in link units
        raise RobotError("not_supported", "This robovac can't clean single rooms from here")

    async def clean_areas(self, area_ids: list[str], *, context=None) -> None:   # Home Assistant's area ids
        raise RobotError("not_supported", "This robovac can't clean single rooms from here")

    # ── the field rule (plan §13: the owner's P10, 2026-11-27), for the kinds whose runs go through Home Assistant ──

    def leave_dock_refusal(self, st: dict, on_power: bool | None, *, counted: bool = True) -> str | None:
        """May the robot leave its dock now, for a room location run, a mapping run or a setup step? Only from its
        dock, charging there, with RUN_MIN_BATTERY % or more. The owner's P10 sat on a dock that gave it no power,
        mapped from 33 %, ended away from any charger at 15 % and shut down. on_power: the kind's own reading of
        "on a dock that charges it" (true on a full battery too). The code that says why not, or None; reads
        nothing. A Valetudo robot at its address is asked too (2026-12-01: on power is its status docked; contracts R5
        said it kept LOW_BATTERY alone until then). counted False: only asked, for a card saying beforehand whether a button would be refused."""
        if st.get("status") not in ("docked", "idle"):
            return "robot_busy"
        if on_power is not True:
            if counted:
                self.count("start_not_charging")
            return "not_charging"
        bat = st.get("battery")
        if isinstance(bat, (int, float)) and bat < RUN_MIN_BATTERY:
            if counted:
                self.count("start_battery_low")
            return "battery_low_run"
        return None

    def answering(self, key: Any, status: str | None) -> None:
        """A robot that has stopped answering (plan §13: once the owner's P10 shut down, Home Assistant went on
        showing its last state). key: the kind's newest map frame (Dreame: its frame id with updated_at). While
        the robot should be on the move (SILENT_WHILE) and that frame has not changed for ROBOT_SILENT_S:
        RobotError "robot_silent", so a start refuses and a run going ends after POLL_FAILS reads. A docked or
        idle robot sends no frames, so it is never judged (no alarm overnight). The memo is the store's, in
        memory only: a driver is made for each use."""
        now = time.monotonic()
        moving = status in SILENT_WHILE
        memo = getattr(self.vs, "_robot_frame", None)
        if not isinstance(memo, dict) or memo.get("key") != key or (moving and not memo.get("moving")):
            self.vs._robot_frame = {"key": key, "since": now, "moving": moving}
            return
        memo["moving"] = moving
        if moving and now - memo["since"] > ROBOT_SILENT_S:
            self.count_daily("robot_silent")
            raise RobotError("robot_silent", f"The robovac has sent nothing new for {round(ROBOT_SILENT_S / 60)} "
                                             "minutes while Home Assistant says it is moving")

    # ── the Beacon improvement program (robot_beacon.py): pause in place, resume the same clean ──
    beacon_pause = False                     # this kind pauses and resumes the same clean from PadSpan (checked per kind)

    def can_pause_resume(self) -> bool:      # no I/O: beacon_pause, and what the kind needs is there now
        return False

    async def pause_job(self, *, context=None) -> None:     # the robot's own Pause, where it is; never a go-to
        raise RobotError("not_supported", "This robovac can't be paused from here")

    async def resume_job(self, *, context=None) -> None:    # the robot's own Start, which resumes a paused clean
        raise RobotError("not_supported", "This robovac can't be resumed from here")

    async def job_refresh(self, st: dict) -> None:
        """What job_progress needs that costs a request, read where the kind must (the Atlas's read, with the state it
        just read). Nothing for a kind that reads it for free."""
        return None

    def job_progress(self) -> dict | None:
        """No I/O: how far the clean going has got (robot_progress.py, the Atlas's percentage): {status, pct (the
        robot's own, 0-100, or None), area_m2 (cleaned so far, or None), from: {pct, area} where each came from} while
        it cleans or holds a clean paused, else None. A robot running Valetudo answers from its statistics as
        job_refresh last read them (CurrentStatisticsCapability, at most every STATS_EVERY_S)."""
        return None

    def seen(self) -> None:                      # once a day while its card reads it: kind_<its kind>
        return None

    async def beacon_job(self, *, stats: bool = False) -> dict:
        """The job's signals (contracts §21.4.5's shape). stats: also the clean's area and time so far (Valetudo: one
        more request; Home Assistant: free)."""
        return {"status": None, "kind": None, "task": None, "area": None, "time": None, "mode": None,
                "active": None, "returning_paused": None, "scheduled": None, "battery": None, "on_power": None,
                "error": None}


class ValetudoRestDriver(RobotDriver):
    """A robot running Valetudo, through its REST API (robot_call). Each method holds the lines the engine had
    before the drivers, as they were: the same requests in the same order, the login read as each is sent."""

    kind = "valetudo_rest"

    def __init__(self, hass, vs: vi.VacuumStore, base: str) -> None:
        super().__init__(hass, vs)
        self.base = base

    def count(self, word: str) -> None:
        """A Valetudo robot's house reports no run words per go-to (plan §8); only the field rule's refusals (the owner,
        2026-12-01: "Same rule everywhere"), so the report shows how often it keeps a robot on its dock, and its rooms
        split, joined and named from PadSpan's as the Dreame family's are (robot_valetudo_names.py). Its once-a-day
        words (count_daily: kind_valetudo_rest) count as every kind's do."""
        if word in ("start_not_charging", "start_battery_low", "segment_split", "segment_merged", "segment_renamed",
                    "map_edit_unseen"):
            super().count(word)

    def seen(self) -> None:
        """Once a day while its card reads it: which kinds the houses have (robot_ha's seen)."""
        self.count_daily("kind_valetudo_rest")

    def ready(self) -> None:
        if not self.base:
            raise RunRefused("no_address", "Give the robovac's address first")

    def start_refusal(self, st: dict) -> str | None:
        """The field rule (plan §13; the owner, 2026-12-01: "Same rule everywhere"): a room location run leaves only
        from its dock, charging there, with RUN_MIN_BATTERY % or more, as every other kind's does. On power is its
        status docked (on_power), never its battery's charging flag: Valetudo reports "charged" on a full battery."""
        return self.leave_dock_refusal(st, self.on_power(st))

    # ── how far its clean has got (robot_progress.py): its area costs a request, so it is read at most every
    # STATS_EVERY_S while it cleans, from the Atlas's read (job_refresh), and job_progress answers from that ──

    async def job_refresh(self, st: dict) -> None:
        memo = getattr(self.vs, "_valetudo_job", None)
        memo = memo if isinstance(memo, dict) else {"at": None, "area_m2": None}
        status = st.get("status")
        memo["status"], memo["seen"] = status, time.monotonic()
        # Kept before the read (review 2026-12-01): a read that fails still waits STATS_EVERY_S for the next one.
        self.vs._valetudo_job = memo
        if status not in ("cleaning", "paused"):
            memo.update(at=None, area_m2=None)
        elif memo["at"] is None or time.monotonic() - memo["at"] >= STATS_EVERY_S:
            memo["at"] = time.monotonic()
            try:
                pts = await robot_call(self.hass, self.base, "GET", STATS_PATH, auth=self.vs.basic_auth())
            except (RobotError, ValueError):    # no CurrentStatisticsCapability, not answered, or its address refused
                pts = None
            area = (next((p["value"] for p in pts if isinstance(p, dict) and p.get("type") == "area"
                          and isinstance(p.get("value"), (int, float)) and not isinstance(p.get("value"), bool)), None)
                    if isinstance(pts, list) else None)
            memo["area_m2"] = round(area / 10000.0, 2) if area is not None and math.isfinite(area) and area >= 0 else None

    def job_progress(self) -> dict | None:
        memo = getattr(self.vs, "_valetudo_job", None)
        if not isinstance(memo, dict) or memo.get("status") not in ("cleaning", "paused"):
            return None
        # Only the Atlas's read refreshes it: a status older than two of its reads says nothing about now (review
        # 2026-12-01: a docked robot kept its last percentage while no screen showed its card).
        if not isinstance(memo.get("seen"), (int, float)) or time.monotonic() - memo["seen"] > 2 * STATS_EVERY_S:
            return None
        return {"status": memo["status"], "pct": None, "area_m2": memo.get("area_m2"),
                "from": {"pct": None, "area": "stats" if memo.get("area_m2") is not None else None}}

    async def state(self) -> dict[str, Any]:
        return robot_state(await robot_call(self.hass, self.base, "GET", ATTRS_PATH, auth=self.vs.basic_auth()))

    async def pose(self) -> dict | None:
        return vi.robot_spot("valetudo", await robot_call(self.hass, self.base, "GET", MAP_PATH, auth=self.vs.basic_auth()))

    async def plan_map(self) -> Any:
        return await robot_call(self.hass, self.base, "GET", MAP_PATH, auth=self.vs.basic_auth())

    async def map_changed(self, lk: dict, vmap: Any) -> str | None:
        return map_check(lk, vmap)

    async def plan(self, lk: dict, vmap: Any, room: str | None) -> dict[str, Any]:
        return await self.hass.async_add_executor_job(plan_spots, vmap, room or None)

    async def timer_soon(self) -> str | None:
        try:
            return timer_soon(await robot_call(self.hass, self.base, "GET", TIMERS_PATH, auth=self.vs.basic_auth()))
        except Exception:  # noqa: BLE001 — no timers read: nothing to say
            _quiet_error("vacuum_run:timers")
            return None

    async def goto(self, x: float, y: float) -> str:
        await robot_call(self.hass, self.base, "PUT", GOTO_PATH,
                         {"action": "goto", "coordinates": {"x": x, "y": y}}, auth=self.vs.basic_auth())
        return "sent"

    async def wifi(self) -> Any:
        return await robot_call(self.hass, self.base, "GET", WIFI_PATH, auth=self.vs.basic_auth())

    async def control(self, action: str, *, context=None) -> None:     # context: Home Assistant's, unused here
        await robot_call(self.hass, self.base, "PUT", CONTROL_PATH, {"action": action}, auth=self.vs.basic_auth())

    # ── cleaning presets (WP11): only an Atlas card or a preset start reads these; a run or the card never does ──

    def _caps(self) -> list[str] | None:
        """Its Valetudo's capability names as last read (CAPS_TTL_S), or None when not known."""
        kept = (self.hass.data.get(DOMAIN, {}).get(CAPS_KEPT) or {}).get(self.base)
        return kept[1] if kept and time.monotonic() - kept[0] < CAPS_TTL_S else None

    def can_rooms(self) -> bool:                 # not known yet counts as yes: a preset's start reads them first
        caps = self._caps()
        return caps is None or "MapSegmentationCapability" in caps

    def can_zones(self) -> bool:
        caps = self._caps()
        return caps is None or "ZoneCleaningCapability" in caps

    async def capabilities(self) -> None:
        if self.base and self._caps() is None:
            got = await robot_call(self.hass, self.base, "GET", CAPS_PATH, auth=self.vs.basic_auth())
            names = [str(c)[:80] for c in got[:200]] if isinstance(got, list) else []
            self.hass.data.setdefault(DOMAIN, {}).setdefault(CAPS_KEPT, {})[self.base] = (time.monotonic(), names)

    async def segments(self, vmap: Any = None) -> list[dict] | None:
        """Its rooms: from a map already read (no request; each with its floor, segments_of), else
        MapSegmentationCapability's list (MapSegmentationCapabilityRouter.js: ValetudoMapSegment {id, name?}, no
        floor); a room without a name gets ""."""
        if vmap is not None:
            return segments_of(vmap)
        got = await robot_call(self.hass, self.base, "GET", SEGMENT_PATH, auth=self.vs.basic_auth())
        return [{"id": str(s["id"])[:40], "name": str(s.get("name") or "")[:60]}
                for s in (got if isinstance(got, list) else []) if isinstance(s, dict) and s.get("id") not in (None, "")]

    async def clean_rooms(self, segment_ids: list[str], *, context=None) -> None:
        await robot_call(self.hass, self.base, "PUT", SEGMENT_PATH,
                         {"action": "start_segment_action", "segment_ids": [str(i) for i in segment_ids],
                          "iterations": 1, "customOrder": True}, auth=self.vs.basic_auth())

    async def clean_zones(self, rects: list[list[int]], *, context=None) -> None:
        """ZoneCleaningCapabilityRouter.js: each zone its four corners (ValetudoZone pA-pD), in the map's cm."""
        zones = [{"points": {"pA": {"x": x1, "y": y1}, "pB": {"x": x2, "y": y1},
                             "pC": {"x": x2, "y": y2}, "pD": {"x": x1, "y": y2}}} for x1, y1, x2, y2 in rects]
        await robot_call(self.hass, self.base, "PUT", ZONE_PATH, {"action": "clean", "zones": zones, "iterations": 1},
                         auth=self.vs.basic_auth())

    # ── its rooms named from PadSpan's, split and joined first (robot_valetudo_names.py; brief 2026-12-05 item 2) ──

    async def edit_map(self, path: str, body: dict) -> None:
        """One change to its rooms: a split or a join (EDIT_PATH) or a name (RENAME_PATH), never another request."""
        if path not in (EDIT_PATH, RENAME_PATH):
            raise RobotError("not_supported", "That is not a change to the robovac's rooms")
        await robot_call(self.hass, self.base, "PUT", path, body, auth=self.vs.basic_auth())

    async def name_plan(self, lk: dict | None, vmap: Any) -> list[dict]:
        """Its rooms on the map just read, matched to PadSpan's (robot_valetudo_names.name_plan)."""
        from . import robot_valetudo_names as rvn  # noqa: PLC0415 — it builds on this module
        return await rvn.name_plan(self, lk, vmap)

    async def rename_segments(self, names: list[dict], *, splits=(), merges=(), context=None) -> None:
        """Its rooms named from PadSpan's, split and joined first where the owner chose (robot_valetudo_names
        .rename_segments; ws_robot_setup "names"). context: Home Assistant's, unused here."""
        from . import robot_valetudo_names as rvn  # noqa: PLC0415 — it builds on this module
        await rvn.rename_segments(self, names, splits=splits, merges=merges)

    # ── the Beacon improvement program (robot_beacon.py; contracts §21.4.2): only ever asked while it is on ──
    beacon_pause = True

    def can_pause_resume(self) -> bool:
        return bool(self.base)

    async def pause_job(self, *, context=None) -> None:
        await robot_call(self.hass, self.base, "PUT", CONTROL_PATH, {"action": "pause"}, auth=self.vs.basic_auth())

    async def resume_job(self, *, context=None) -> None:
        await robot_call(self.hass, self.base, "PUT", CONTROL_PATH, {"action": "start"}, auth=self.vs.basic_auth())

    async def beacon_job(self, *, stats: bool = False) -> dict:
        job = job_of(await robot_call(self.hass, self.base, "GET", ATTRS_PATH, auth=self.vs.basic_auth()))
        if stats:
            try:
                pts = await robot_call(self.hass, self.base, "GET", STATS_PATH, auth=self.vs.basic_auth())
            except RobotError:                      # no CurrentStatisticsCapability (4xx): unknown, not an error
                pts = None
            for p in pts if isinstance(pts, list) else []:
                if isinstance(p, dict) and isinstance(p.get("value"), (int, float)):
                    if p.get("type") == "area":
                        job["area"] = round(p["value"] / 10000.0, 2)        # cm² → m² (ValetudoDataPoint.TYPES)
                    elif p.get("type") == "time":
                        job["time"] = float(p["value"])                     # seconds
        return job


def driver_for(hass, vs: vi.VacuumStore) -> RobotDriver:
    """The driver for the robot (robot_driver_plan §0.3, §3.3). Its address always wins: Valetudo REST at it,
    whatever else is saved. Without one, the vacuum entity the owner picked in Home Assistant (robot.entity,
    robot_ha). With neither, Valetudo REST, whose ready() refuses no_address where the engine did before the
    drivers. A house with an address never reads Home Assistant's registries here."""
    base = robot_base(vs)
    ent = str((vs.data.get("robot") or {}).get("entity") or "")
    if base or not ent.startswith("vacuum."):
        return ValetudoRestDriver(hass, vs, base)
    from .robot_ha import driver_for_entity  # noqa: PLC0415 — robot_ha builds on this module
    return driver_for_entity(hass, vs, ent)


# ── the run ─────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def calibration_points(hass) -> list[dict]:
    """Calibration's points, read only (a copy of the list), for a module that must never name calibration itself
    (robot_tighten.py: when calibration last changed in each room). Nothing is written."""
    cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
    return list(cal.list_points()) if cal is not None and hasattr(cal, "list_points") else []


def run_for_client(r: dict, runs: list[dict] | None = None, points: list[dict] | None = None) -> dict:
    """A run as the card shows it: no point ids, no stops' readings; with every run given, how many of its stops
    are averaged with another run's visit to the same spot. points_kept: its points in calibration, by their
    label (calibration's points given; third review, 2026-11-27: labels are the truth, the ids a cache)."""
    out = {k: v for k, v in r.items() if k not in ("points", "stops")}
    out["points_kept"] = len(vu.labelled(points, str(r.get("id")))) if points is not None else len(r.get("points") or [])
    out["stops_kept"] = sum(1 for s in r.get("stops") or [] if not s.get("held"))
    out["held"] = sum(1 for s in r.get("stops") or [] if s.get("held"))
    if runs is not None:
        out["averaged"] = vu.averaged(runs, r)
    return out


def runs_for_card(runs: list[dict], points: list[dict] | None = None) -> list[dict]:
    """Newest first: the last run, and every older one whose points can still be undone: with calibration's
    points given, every one that has a point labelled as its own, whatever its record says, or stops waiting for
    the owner's answer."""
    if not runs:
        return []
    if points is not None:
        owners = {vu.owner_of(p) for p in points}
        return [runs[-1]] + [r for r in reversed(runs[:-1])
                             if str(r.get("id")) in owners or any(s.get("held") for s in r.get("stops") or [])]
    return [runs[-1]] + [r for r in reversed(runs[:-1]) if r.get("points") and not r.get("undone")]


def trim_runs(runs: list[dict], in_calibration: set[str], labels: Any = None) -> None:
    """The oldest runs over RUNS_KEPT go, but never one going, nor one with a point in calibration: by its label
    (calibration's labels given; undone or not, since a restore can bring an undone run's points back and only
    its Undo takes them out, vacuum_use.async_take_out), else by the ids its record lists."""
    extra = len(runs) - RUNS_KEPT
    owners = None if labels is None else {vu.owner_of({"label": x}) for x in labels}
    keep = []
    for r in runs:
        held = (str(r.get("id")) in owners) if owners is not None else \
            (not r.get("undone") and bool(set(r.get("points") or []) & in_calibration))
        # Nor one whose stops an earlier version held (fourth review): they end on time, counted, by expire_held.
        held = held or any(s.get("held") for s in r.get("stops") or [])
        if extra > 0 and r.get("state") != "running" and not held:
            extra -= 1
            continue
        keep.append(r)
    runs[:] = keep


def _points_bucket(n: int) -> str:
    return "points_0" if n <= 0 else "points_1_5" if n <= 5 else "points_6_20" if n <= 20 else "points_21_plus"


class RunEngine:
    """The one run going (or none), and the history kept in the vacuum store."""

    def __init__(self, hass, vs: vi.VacuumStore) -> None:
        self.hass, self.vs = hass, vs
        self.current: dict | None = None
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._starting = False                 # a start between its checks and its task: a second one waits
        self._interrupt = False                # stopped by PadSpan itself going (unload, restore, reset)
        self._left_dock = False                # "docked" ends a run only once the robot has left it
        self._rooms: dict = {}                 # the house's rooms, read at the run's start (a stop's room)
        self._sampled = "buffer"               # how the last stop heard the tag (vacuum_sampler)
        # A stop going in and an older run's Undo never interleave: both may remake a point two runs share.
        self._writing = asyncio.Lock()
        # A run the store says was going is from before a restart: it is over.
        changed = False
        for r in vs.data.get("runs") or []:
            if r.get("state") == "running":
                r["state"], r["ended"] = "interrupted", r.get("ended") or _now_iso()
                changed = True
        self._dirty = changed

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _bump(self, word: str) -> None:
        from .telemetry import bump as _b  # noqa: PLC0415
        _b(self.hass, f"robot_run:{word}")

    async def async_settle(self) -> None:
        if self._dirty:
            self._dirty = False
            await self.vs.async_save()

    async def async_start(self, room: str | None = None, ok_untested: bool = False) -> dict:
        """Check, plan, back up, then start the run in the background. ok_untested: the owner's one OK for a
        kind of robot PadSpan has not driven itself yet (RobotDriver.tested), kept for that kind."""
        if self.running or self._starting:
            raise RunRefused("busy", "A run is going already")
        self._starting = True
        try:
            return await self._async_start(room, ok_untested)
        finally:
            self._starting = False

    async def _async_start(self, room: str | None, ok_untested: bool = False) -> dict:
        vs, hass = self.vs, self.hass
        # Every check up to the robot's state reads nothing from the robot.
        drv = driver_for(hass, vs)
        if not drv.can_run:
            raise RunRefused("no_runs", "This robovac cannot be sent to a spot, so it cannot do room location runs")
        lk = vs.data.get("link")
        if not (isinstance(lk, dict) and lk.get("map_id") and lk.get("format") in drv.frames
                and isinstance(lk.get("to_m"), list) and len(lk["to_m"]) == 6):
            raise RunRefused("no_map", "Import the robovac's map from Valetudo first")
        bad = drv.check_link(lk)
        if bad:
            raise RunRefused(bad, MAP_REFUSED.get(bad, MAP_AGAIN))
        drv.ready()
        tag = str((vs.data.get("walker") or {}).get("tag") or "").strip().upper()
        if not tag:
            raise RunRefused("no_tag", "Name the tag on the robovac first")
        cal = hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if not cal:
            raise RunRefused("not_ready", "PadSpan is still loading")
        level = vu.level_of(vs)
        if level is None:
            raise RunRefused("no_use", "Set how much the robovac adds to calibration first")
        if not drv.tested:
            robot = vs.data.setdefault("robot", {"url": ""})
            kinds = robot.get("ok_kinds")
            ok = [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else []
            if drv.kind not in ok:
                if not ok_untested:
                    raise RunRefused("untested", "PadSpan has not driven a robovac of this kind yet")
                robot["ok_kinds"] = ok + [drv.kind]
                drv.count("untested_ok")
        st = await drv.state()
        # The kind's own rule first (contracts §3.5: busy, then not charging, then under RUN_MIN_BATTERY): a robot
        # flat on a dock that gives it no power is told to check the dock, not to let it charge (plan §13, WP3
        # review). LOW_BATTERY is the floor after it, for a kind with no rule of its own (every kind has one since
        # 2026-12-01, Valetudo at its address too).
        busy = drv.start_refusal(st)
        if busy:
            if busy == "robot_busy":
                drv.count("start_busy")
            raise RunRefused(busy, START_REFUSED.get(busy, "The robovac cannot start a run now"))
        if isinstance(st["battery"], (int, float)) and st["battery"] < LOW_BATTERY:
            raise RunRefused("low_battery", "The robovac's battery is low: let it charge first")
        vmap = await drv.plan_map()
        # Data safety (research B3): a map the robot has made again since the import is in
        # another frame; its points would land in the wrong places. Its dock tells.
        moved = await drv.map_changed(lk, vmap)
        if not moved and lk.get("kept_rooms"):
            # RL (plan §16): a link made onto a floor's kept rooms holds only while the robot's map is in the frame it
            # was fitted in, and an unsaved map is made again on every run.
            moved = await frame_moved(hass, lk, vmap)
            if moved == "map_changed":
                vi.count_event(hass, "robot_link:frame_moved")
        if moved:
            raise RunRefused(moved, MAP_REFUSED.get(moved, MAP_AGAIN))
        kept = bool(lk.get("kept_rooms"))
        plan = await drv.plan(lk, vmap, None if kept else room)
        if kept:                                  # the robot's room names are not PadSpan's (contracts §8.5)
            fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
            from .fabric_refresh import innermost_on  # noqa: PLC0415
            plan = padspan_rooms(plan, lk, fab.rooms_flat() if fab and hasattr(fab, "rooms_flat") else {}, room or None,
                                 innermost_on(hass))
        if not plan["spots"]:
            raise RunRefused("no_spots", "No room on the robovac's map has a spot clear of its walls")
        # A Valetudo timer about to fire (research S10): said on the card, never a reason not to run.
        soon = await drv.timer_soon()
        rid = f"rr_{os.urandom(3).hex()}"
        before = await self._accuracy()
        from .ws_backup import _auto_backup  # noqa: PLC0415
        # The engine's lock (second review, 2026-11-27): a start waits for a choice being applied, so its
        # backup is never of a half-applied calibration and its trim never drops a run Apply is putting back.
        async with self._writing:
            backup_id = await _auto_backup(hass, f"Before the robovac's room location run {rid}", [CALIBRATION_STORE_KEY],
                                           slot="robot_run", slot_keep=3)
            if not backup_id:
                raise RunRefused("backup_failed", "Calibration could not be backed up, so the run did not start")
            run = {"id": rid, "started": _now_iso(), "ended": None, "state": "running", "room": room or "",
                   "rooms": sorted({s["room"] for s in plan["spots"]}), "small": plan["small"],
                   "spots": len(plan["spots"]), "spot": 0, "at_room": "", "added": 0, "skipped": 0,
                   "points": [], "undone": False, "error": "", "backup_id": backup_id, "wifi": 0,
                   "level": level, "tag": tag, "stops": [], "kept": 0, "timer_soon": soon,
                   "accuracy": {"before": before, "after": None}}
            if drv.kind != "valetudo_rest":
                run["via"] = drv.kind                 # which kind's units and heading its stops carry
            runs = vs.data.setdefault("runs", [])
            vu.sync_undone(runs, cal.list_points())
            runs.append(run)
            trim_runs(runs, {str(p.get("id")) for p in cal.list_points()}, [p.get("label") for p in cal.list_points()])
            await vs.async_save()
        self.current = run
        self._stop.clear()
        self._interrupt = self._left_dock = False
        fab = hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        self._rooms = fab.rooms_flat() if fab and hasattr(fab, "rooms_flat") else {}
        coro = self._async_run(run, plan["spots"], drv, dict(lk), tag, cal)
        # The config entry's own background task where there is one (research N1): Home
        # Assistant then ends it with PadSpan; async_shutdown_run has sent the robot home first.
        entry = next(iter(getattr(getattr(hass, "config_entries", None), "async_entries", lambda d: [])(DOMAIN)), None)
        if entry is not None and hasattr(entry, "async_create_background_task"):
            self._task = entry.async_create_background_task(hass, coro, "padspan_ha robot room location run")
        else:
            self._task = hass.async_create_background_task(coro, "padspan_ha robot room location run")
        self._bump("started")
        # A robot that goes to each spot in its camera patrol (the owner's P10 spoke at volume 0, 2026-12-15): counted,
        # and whether its spoken message was still on at the start, after the card's warning.
        if drv.patrols():
            self._bump("patrol")
            if drv.patrol_voice():
                self._bump("patrol_voice_on")
        return run

    def stop(self) -> bool:
        if not self.running:
            return False
        self._stop.set()
        return True

    async def async_shutdown(self) -> None:
        """PadSpan itself is going (unloaded, a backup restored, a factory reset): the run
        going ends "interrupted", the robot is sent home, and its last save lands first."""
        if not self.running:
            return
        self._interrupt = True
        self._stop.set()
        try:
            await asyncio.wait_for(asyncio.shield(self._task), 30)
        except Exception:  # noqa: BLE001 — too slow or failed: it ends here regardless
            _quiet_error("vacuum_run:shutdown")
            self._task.cancel()

    def _stopped(self) -> str:
        return "interrupted" if self._interrupt else "stopped"

    async def _accuracy(self) -> dict | None:
        """The held-out score on the owner's own test spots (robot points are never test
        spots, heldout.py), worked out now: {knn, spatial} each {rooms_right_pc,
        median_error_m, spots}, or None (too few spots, or PadSpan still loading)."""
        pc = self.hass.data.get(DOMAIN, {}).get("presence_coordinator")
        if pc is None or not hasattr(pc, "async_heldout"):
            return None
        try:
            res = await pc.async_heldout(0.0)
        except Exception:  # noqa: BLE001 — no score: the card says nothing about it
            _quiet_error("vacuum_run:accuracy")
            return None
        if not isinstance(res, dict):
            return None
        keep = ("rooms_right_pc", "median_error_m", "spots")
        return {m: {k: (res.get(m) or {}).get(k) for k in keep} for m in ("knn", "spatial") if isinstance(res.get(m), dict)} or None

    async def _wait(self, s: float) -> bool:
        """Sleep s seconds; True when Stop was pressed meanwhile."""
        try:
            await asyncio.wait_for(self._stop.wait(), s)
            return True
        except asyncio.TimeoutError:
            return False

    async def _go(self, spot: dict, drv: RobotDriver, lk: dict) -> dict | None:
        """Send the robot to the spot: where it then stands, or None (a spot it says it cannot reach, one not
        reached in time, or stopped). Each go-to's answer counted."""
        res = await drv.goto(spot["x"], spot["y"])
        if res == "unreachable":
            drv.count("goto_unreachable")
            return None
        if res == "there":                            # at it already: where it stands is the stop
            drv.count("goto_there")
            return await drv.pose()
        drv.count("goto_sent")
        return await self._arrive(spot, drv, lk)

    async def _arrive(self, spot: dict, drv: RobotDriver, lk: dict | None = None) -> dict | None:
        """Read the robot until it stands at the spot: where it stands, or None
        (timed out, a spot it cannot reach, or stopped). Where its place comes as samples that repeat until the
        next arrives (pose's "seq"), only a sample newer than the last one, and than the one current as the
        go-to went, counts; how many a go-to saw is counted."""
        end = time.monotonic() + drv.goto_timeout_s
        last, last_seq, fails, fresh_n = None, None, 0, 0
        try:
            while time.monotonic() < end:
                if await self._wait(drv.poll_s):
                    return None
                try:
                    st = await drv.state()
                    pos = await drv.pose()
                except RobotError as exc:
                    # A read lost on Wi-Fi now and then is no reason to end the run; a few in a row are.
                    fails += 1
                    if exc.code == "auth" or fails >= POLL_FAILS:
                        raise
                    continue
                fails = 0
                if st["status"] == "error":
                    # "Cannot reach target" is transient (Valetudo's Dreame robots: severity transient,
                    # subsystem navigation): that spot is skipped and the run goes on (research S2).
                    if st.get("error_kind") == "transient":
                        return None
                    raise RobotError("robot_error", st["error"] or "The robovac reports an error")
                # Going home on its own (to charge, or someone pressed Dock), or a low battery: the run ends.
                if st["status"] == "returning" or (st["status"] == "docked" and self._left_dock):
                    raise RobotLeft("robot_home")
                # Cleaning, driven by hand or paused: a person or a Valetudo timer has it now (research B2).
                if st["status"] in TAKEN_OVER:
                    raise RobotLeft("taken_over")
                if isinstance(st["battery"], (int, float)) and st["battery"] < LOW_BATTERY:
                    raise RobotLeft("low_battery")
                if st["status"] not in (None, "docked"):
                    self._left_dock = True
                seq = pos.get("seq") if pos else None
                fresh = pos is not None and (seq is None or (seq != last_seq and seq != drv.seq_at_goto))
                fresh_n += fresh
                per_m = drv.units_per_m(lk)
                still = bool(fresh and last and (not drv.moving_is_driving or st["status"] != "moving")
                             and math.hypot(pos["x"] - last["x"], pos["y"] - last["y"]) / per_m < drv.still_m)
                off = math.hypot(pos["x"] - spot["x"], pos["y"] - spot["y"]) / per_m if pos else None
                if still and off <= ARRIVE_M:
                    self._arrived(drv, st)
                    return pos
                # Settled near it, in the room it was planned in: that is the stop (research S4);
                # where it stands is what is stored anyway.
                if still and off <= ACCEPT_M and lk and self._in_room(pos, spot["room"], lk):
                    self._arrived(drv, st)
                    return pos
                if pos is None:
                    last = None                       # a read with no place: the next pair starts again
                elif fresh:
                    last, last_seq = pos, seq
            return None
        finally:
            if fresh_n >= 10:
                drv.count("fresh_10_plus")
            elif fresh_n >= 3:
                drv.count("fresh_3_9")
            elif fresh_n >= 1:
                drv.count("fresh_1_2")

    @staticmethod
    def _arrived(drv: RobotDriver, st: dict) -> None:
        """The status it stood in on getting there (a cruise ends idle or still "moving"; plan §8)."""
        if st["status"] == "idle":
            drv.count("arrived_idle")
        elif st["status"] == "moving":
            drv.count("arrived_moving")
        else:
            drv.count("arrived_other")

    def _in_room(self, pos: dict, room: str, lk: dict) -> bool:
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        from .subzones import room_at  # noqa: PLC0415
        x, y = vi._apply(lk["to_m"], pos["x"], pos["y"])
        return bool(self._rooms) and room_at(self._rooms, str(lk.get("floor_id") or ""), x, y, innermost_on(self.hass)) == room

    async def _listen(self, sampler: StopSampler, seconds: float, drv: RobotDriver | None, wifi: list,
                      wifi_at: list) -> bool:
        """seconds of the stop, read a second at a time (the scanners, and Wi-Fi at its
        moments); True when Stop was pressed."""
        t0 = time.monotonic()
        while True:
            left = seconds - (time.monotonic() - t0)
            if wifi_at and time.monotonic() - t0 >= wifi_at[0]:
                wifi_at.pop(0)
                try:
                    wifi.append(await drv.wifi())
                except Exception:  # noqa: BLE001 — no Wi-Fi reading this time, the run goes on
                    _quiet_error("vacuum_run:wifi")
            if left <= 0:
                return False
            if await self._wait(min(SAMPLE_EVERY_S, left)):
                return True
            sampler.poll()

    async def _dwell(self, tag: str, drv: RobotDriver | None = None, wifi: list | None = None) -> list[dict] | None:
        """The tag's readings over the stop ([] too few heard; None stopped). Every
        packet each receiver hears (vacuum_sampler.py), with the buffer's samples as
        the fallback; the robot's Wi-Fi read WIFI_READS times along the way."""
        sampler = StopSampler(self.hass, tag)
        sampler.start()
        wifi = wifi if wifi is not None else []
        wifi_at = [DWELL_S * i / max(1, WIFI_READS - 1) for i in range(WIFI_READS)] if drv and drv.has_wifi() else []
        try:
            if await self._listen(sampler, DWELL_S, drv, wifi, wifi_at):
                return None
            got = good_readings(sampler.merged(vi.tag_samples(self.hass, tag, DWELL_S + 1)))
            if not got:
                if await self._listen(sampler, DWELL_MORE_S, drv, wifi, []):
                    return None
                got = good_readings(sampler.merged(vi.tag_samples(self.hass, tag, DWELL_S + DWELL_MORE_S + 1)))
        finally:
            sampler.stop()
        self._sampled = sampler.mode
        for r in got or []:
            self._bump(samples_bucket(len(r["rssi_samples"])))
        return got

    async def _still_there(self, pos: dict, drv: RobotDriver, lk: dict | None = None) -> bool:
        """After the stop: the robot where it was and settled (idle), or the stop is not kept (research B2). A
        sample no newer than the one it arrived on still keeps it, settled and unmoved: a robot whose place comes
        through its maker's cloud may send none while it stands (plan §2.14). Counted either way."""
        st = await drv.state()
        if st["status"] in TAKEN_OVER or st["status"] == "returning" or st["status"] == "docked":
            raise RobotLeft("taken_over" if st["status"] in TAKEN_OVER else "robot_home")
        now = await drv.pose()
        kept = bool(now and st["status"] in drv.settled
                    and math.hypot(now["x"] - pos["x"], now["y"] - pos["y"]) / drv.units_per_m(lk) <= drv.still_m)
        if not kept:
            drv.count("stop_moved")
        elif now.get("seq") is not None and now["seq"] == pos.get("seq"):
            drv.count("stop_same_frame")
        return kept

    async def _use(self, run: dict, stops: list[dict], cal) -> None:
        """Stops the tag watch let through (vacuum_use.TagWatch): into the run's record, and by the slider
        (vacuum_use.decide_stop) into calibration at its weight (split with other visits to the same spot on Heavy
        and Medium), or kept in the record only. A stop reaches the record nowhere else, so a run cut short by a crash or a
        restart never leaves an undecided stop in it."""
        for stop in stops:
            run["stops"].append(stop)
            async with self._writing:
                await self._commit(run, stop, cal, vu.run_level(run))

    def _owners(self) -> list[dict]:
        """The room runs and the Beacon program's cleans that own points: one spot's visits are one group whichever
        made them (robot_beacon.clean_owners)."""
        from .robot_beacon import clean_owners  # noqa: PLC0415 — robot_beacon imports this module
        return list(self.vs.data.get("runs") or []) + clean_owners(self.hass)

    async def _commit(self, run: dict, stop: dict, cal, level: str | None) -> None:
        """One stop already in the run's record, by the slider's level (vacuum_use.decide_stop): into calibration at
        its weight, or kept in the record only. The caller holds the engine's lock."""
        owners = self._owners()
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        w = vu.decide_stop(level, stop, cal.list_points(), self._rooms, owners, run, innermost=innermost_on(self.hass))
        if w is None:
            run["kept"] += 1
            return
        if await vu.async_add_stop(cal, owners, run, stop, w, TAG_Z_M, DWELL_S):
            self._bump("repeat_averaged")
        run["added"] += 1

    async def _async_run(self, run: dict, spots: list[dict], drv: RobotDriver, lk: dict, tag: str, cal) -> None:
        deadline = time.monotonic() + RUN_LIMIT_S
        why = "finished"
        watch = vu.TagWatch()
        visited: list[tuple[dict, dict]] = []        # every stop made, and where the robot stood: confirmation spots
        try:
            for i, sp in enumerate(spots):
                if self._stop.is_set():
                    why = self._stopped()
                    break
                if time.monotonic() > deadline:
                    why = "time_limit"
                    break
                run["spot"], run["at_room"] = i + 1, sp["room"]
                pos = await self._go(sp, drv, lk)
                if self._stop.is_set():
                    why = self._stopped()
                    break
                if pos is None:
                    run["skipped"] += 1
                    continue
                t_start, wifi = _now_iso(), []
                readings = await self._dwell(tag, drv, wifi)
                t_end = _now_iso()
                self._wifi(run, sp, pos, lk, wifi, t_start, t_end)
                if readings is None:
                    why = self._stopped()
                    break
                if not readings or not await self._still_there(pos, drv, lk):
                    run["skipped"] += 1                   # too little heard, or it moved during the stop
                    continue
                x_m, y_m = vi._apply(lk["to_m"], pos["x"], pos["y"])
                stop = vu.stop_record(x_m, y_m, lk.get("floor_id") or "", sp["room"], t_start, t_end, readings,
                                      heading=pos.get("a"), map_id=str(lk.get("map_id") or ""))
                if stop["heading"] is not None:
                    self._bump("heading_kept")
                self._few(stop)
                visited.append((stop, {"room": sp["room"], "x": pos["x"], "y": pos["y"]}))
                # In memory until later stops show the tag still rides the robot, or the run ends (vacuum_use.TagWatch).
                good, out, came_off = watch.add(stop)
                self._leave_out(run, out)
                await self._use(run, good, cal)
                if came_off:
                    why = "beacon_off"
                    break
                await self.vs.async_save()
            if why == "finished":
                why = await self._confirm(run, watch, visited, drv, lk, tag, cal, deadline)
        except RobotLeft as exc:
            why = exc.why
        except RobotError as exc:
            why, run["error"] = "failed", exc.code
        except asyncio.CancelledError:
            why = self._stopped()
            raise
        except Exception:  # noqa: BLE001 — the run ends, its points stay
            _quiet_error("vacuum_run:run")
            _LOGGER.debug("Robot room location run failed", exc_info=True)
            why, run["error"] = "failed", "other"
        finally:
            # However it ended: every stop still waiting goes in, the tag counting as on (2026-12-15, vacuum_use's
            # docstring). After a fall nothing is waiting.
            try:
                await self._use(run, watch.rest(), cal)
            except Exception:  # noqa: BLE001 — the run ends regardless; its record keeps the stops it has
                _quiet_error("vacuum_run:use")
            await self._finish(run, why, drv)

    async def _confirm(self, run: dict, watch, visited: list[tuple[dict, dict]], drv: RobotDriver, lk: dict,
                       tag: str, cal, deadline: float) -> str:
        """A run that went to every spot, with stops still waiting (the last ones always are): the robot goes back
        to up to CONFIRM spots it already stood on, at least MOVED_M from each, the ones heard by the most
        receivers (vacuum_use.confirm_spots), and stands there as at any stop. Those readings only look for a
        tag lost before the last stops: they never go in, nor into the record. How the run ends: "finished", or
        "beacon_off" when they show the tag lying where it fell, or how a stop or a takeover ended it."""
        for _prev, at in vu.confirm_spots(watch.waiting(), visited):
            if self._stop.is_set():
                return self._stopped()
            if time.monotonic() > deadline:
                return "time_limit"
            self._bump("confirm_drive")
            run["at_room"] = at["room"]
            pos = await self._go(at, drv, lk)
            if self._stop.is_set():
                return self._stopped()
            if pos is None:
                continue
            t_start = _now_iso()
            readings = await self._dwell(tag)
            if readings is None:
                return self._stopped()
            if not readings or not await self._still_there(pos, drv, lk):
                continue
            x_m, y_m = vi._apply(lk["to_m"], pos["x"], pos["y"])
            probe = vu.stop_record(x_m, y_m, lk.get("floor_id") or "", at["room"], t_start, _now_iso(), readings)
            self._few(probe)
            good, out, came_off = watch.probe(probe)
            self._leave_out(run, out)
            await self._use(run, good, cal)
            if came_off:
                return "beacon_off"
            await self.vs.async_save()
            if not watch.waiting():
                break
        return "finished"

    def expire_held(self) -> bool:
        """Held stops (a run from before 2026-12-16; none are held any more) not added for HELD_DAYS are left out, for
        good (counted). Whether any were."""
        now = datetime.now(timezone.utc)
        changed = False
        for r in self.vs.data.get("runs") or []:
            held = [s for s in r.get("stops") or [] if s.get("held")]
            if not held or r is self.current and self.running:
                continue
            try:
                since = datetime.fromisoformat(str(r.get("held_at") or ""))
            except ValueError:
                since = now
            if now - since < timedelta(days=HELD_DAYS):
                continue
            r["stops"] = [s for s in r["stops"] if not s.get("held")]
            r["left_out"] = r.get("left_out", 0) + len(held)
            r["answered"] = "expired"
            r.pop("held_at", None)
            for _s in held:
                self._bump("tag_unanswered")
            changed = True
        return changed

    async def async_confirm(self, run_id: str, on: bool) -> dict:
        """A run from before 2026-12-16 with stops held for the owner's answer to "Is the tag still on the robot?" (none
        is asked any more: the tag counts as on). on (the card's "Add them"): each goes into calibration under the run's
        label, by the run's own level (the one it was made with, or Apply gave it), as any stop of a run does now, after a
        backup of its own (the run's may have rotated out of its slot; review, 2026-12-17), and its Undo takes them out
        with the rest. Not on: they are left out for good. Never of a run going or undone."""
        run = next((r for r in self.vs.data.get("runs") or [] if r.get("id") == run_id), None)
        if not run:
            raise RunRefused("not_found", "That run is no longer in the list")
        cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if not cal:
            raise RunRefused("not_ready", "PadSpan is still loading")
        added = 0
        async with self._writing:
            # Looked up again with the lock held (fourth review): a start waited on may have trimmed it; and nothing
            # is answered while a run goes or starts, as no choice is applied then.
            run = next((r for r in self.vs.data.get("runs") or [] if r.get("id") == run_id), None)
            if not run:
                raise RunRefused("not_found", "That run is no longer in the list")
            if self.running or self._starting:
                raise RunRefused("busy", "Stop the run first")
            held = [s for s in run.get("stops") or [] if s.get("held")]
            if run.get("undone") or not held:
                raise RunRefused("nothing_held", "Nothing from that run waits to be added")
            if on:
                from .ws_backup import _auto_backup  # noqa: PLC0415
                if not await _auto_backup(self.hass, f"Before the held spots of the robovac's room location run {run_id} were added",
                                          [CALIBRATION_STORE_KEY], slot="robot_run_held", slot_keep=3):
                    raise RunRefused("no_backup", "Calibration could not be backed up, so nothing was added")
                fab = self.hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
                self._rooms = fab.rooms_flat() if fab and hasattr(fab, "rooms_flat") else {}
                level = vu.run_level(run)               # its own, or the one Apply gave it (fourth review)
                for s in held:
                    s.pop("held", None)
                    before = run["added"]
                    await self._commit(run, s, cal, level)
                    added += run["added"] - before
                    self._bump("tag_confirmed_yes")
            else:
                run["stops"] = [s for s in run["stops"] if not s.get("held")]
                run["left_out"] = run.get("left_out", 0) + len(held)
                for _s in held:
                    self._bump("tag_confirmed_no")
            run["answered"] = "yes" if on else "no"
            run.pop("held_at", None)
        await self.vs.async_save()
        return {"held": len(held), "added": added}

    def _few(self, stop: dict) -> None:
        """Each receiver that sits out a stop's comparisons for too few samples (vacuum_use.N_MIN), counted."""
        for _i in range(vu.few_samples(stop)):
            self._bump("few_samples")

    def _leave_out(self, run: dict, stops: list[dict]) -> None:
        """Stops read after the tag came off (vacuum_use.TagWatch._fell): never in the run's record nor calibration, so
        no choice applied later, nor Find mistakes, ever reads them; counted on the run (the card says it) and in the
        report."""
        if not stops:
            return
        run["left_out"] = run.get("left_out", 0) + len(stops)
        for _s in stops:
            self._bump("left_out")

    def _wifi(self, run: dict, sp: dict, pos: dict, lk: dict, statuses: list, t_start: str, t_end: str) -> None:
        """The robot's Wi-Fi where it stood, kept for the coverage map: the median
        signal of the stop's reads (research S8), with the stop's start and end so
        another integration joins only what was heard inside it. No read: none kept."""
        ws = [w for w in (wifi_of(s) for s in statuses) if w]
        if not ws:
            return
        sig = [w["signal"] for w in ws if w["signal"] is not None]
        last = ws[-1]
        w = {**last, "signal": round(statistics.median(sig)) if sig else None}
        x_m, y_m = vi._apply(lk["to_m"], pos["x"], pos["y"])
        wifi = self.vs.data.setdefault("wifi", {"readings": [], "robot_ip": ""})
        ip = next((i for i in (robot_ip(s) for s in reversed(statuses)) if i), None)
        if ip:
            wifi["robot_ip"] = ip
        t0, t1 = datetime.fromisoformat(t_start).timestamp(), datetime.fromisoformat(t_end).timestamp()
        rd = wifi.setdefault("readings", [])
        rd.append({"run_id": run["id"], "ts": round((t0 + t1) / 2, 1), "ts_start": round(t0, 1), "ts_end": round(t1, 1),
                   "x_m": round(x_m, 3), "y_m": round(y_m, 3), "floor_id": lk.get("floor_id") or "", "room": sp["room"], **w})
        del rd[:max(0, len(rd) - WIFI_KEPT)]
        run["wifi"] = run.get("wifi", 0) + 1

    async def _finish(self, run: dict, why: str, drv: RobotDriver) -> None:
        # Going home already, low on battery, or someone else has it now: nothing more is sent.
        if why not in ("robot_home", "low_battery", "taken_over"):
            try:
                await drv.control("home")
            except Exception:  # noqa: BLE001 — sent home when it can be; the run is over either way
                _quiet_error("vacuum_run:home")
                run["home_failed"] = True
        run["state"], run["ended"], run["at_room"] = why, _now_iso(), ""
        # The measured effect, beside the run's Undo: the owner's own test spots, now.
        if run.get("added") and isinstance(run.get("accuracy"), dict) and not self._interrupt:
            run["accuracy"]["after"] = await self._accuracy()
        try:
            await self.vs.async_save()
        except Exception:  # noqa: BLE001
            _quiet_error("vacuum_run:save")
        self._bump(why)
        self._bump(_points_bucket(run["added"]))
        if run.get("wifi"):
            self._bump("wifi_read")
        if getattr(self, "_sampled", None) in ("every", "poll"):
            self._bump(f"sampled_{self._sampled}")
        if run.get("level") in vu.LEVELS:
            self._bump(f"level_{run['level']}")
        _LOGGER.info("Robot room location run %s %s: %d points added, %d spots skipped",
                     run["id"], why, run["added"], run["skipped"])
        # The Cleanup card's check worked out again with this run's spots, in the background (cleanup.py).
        from .cleanup import schedule as _cleanup_soon  # noqa: PLC0415
        _cleanup_soon(self.hass)

    async def async_undo(self, run_id: str) -> int:
        """Remove exactly that run's points: every point labelled as its own
        (vacuum_use.async_take_out), then the other runs' visits at those spots
        weigh again. Nothing else is touched. The owner's press: calibration's
        own backup first (async_backup_first) when the run has a point to take
        out; none could be made: refused, and the run is still undoable."""
        run = next((r for r in self.vs.data.get("runs") or [] if r.get("id") == run_id), None)
        if not run:
            raise RunRefused("not_found", "That run is no longer in the list")
        cal = self.hass.data.get(DOMAIN, {}).get(DATA_CALIBRATION)
        if not cal:
            raise RunRefused("not_ready", "PadSpan is still loading")
        # Checked with the lock held: an undo waiting on a stop going in, or on a choice applied
        # (ws_vacuum.ws_vacuum_robot_use_apply), sees the run as it is then.
        async with self._writing:
            run = next((r for r in self.vs.data.get("runs") or [] if r.get("id") == run_id), None)
            if not run:
                raise RunRefused("not_found", "That run is no longer in the list")
            if self.current is run and self.running:
                raise RunRefused("busy", "Stop the run first")
            # Undone, and no point labelled as its own left (a restore can have brought them back: then it is a
            # run again, and undoable).
            vu.sync_undone(self.vs.data.get("runs") or [], cal.list_points())
            if run.get("undone"):
                raise RunRefused("undone", "That run was undone already")
            try:
                removed = await vu.async_take_out(cal, self._owners(), run, backup=lambda: (
                    cal.async_backup_first("Before a robovac run's calibration points were taken out by its Undo")))
            except PointsChangeRefused:
                vi.count_event(self.hass, "cal_backup:undo_refused")
                raise RunRefused("undo_no_backup", vu.UNDO_NO_BACKUP) from None
            run["undone"], run["undone_at"], run["removed"] = True, _now_iso(), removed
            run["stops"] = [s for s in run.get("stops") or [] if not s.get("held")]    # no answer for a run undone
            run.pop("held_at", None)
        await self.vs.async_save()
        self._bump("undone")
        return removed


def robot_wifi_snapshot(hass, vs: vi.VacuumStore | None = None) -> dict[str, Any] | None:
    """The robot's Wi-Fi readings, the same version-1 shape as
    padspan_ha/robot_wifi_readings (the module docstring), for another
    integration in the same Home Assistant to call directly: UniFi Utopia's
    Wi-Fi survey reads it (as custom_components.padspan_ha.vacuum_run, once
    PadSpan is loaded) and joins each reading with what its access point hears
    from the robot. None while the vacuum store is not loaded yet. Reads only,
    never waits, never loads the store; the readings are copies. The stops
    (each run's, "kind" "stop") and those taken while the robot cleans
    ("kind" "moving", vacuum_moving.py) together, oldest first, each with its
    "weight". vs: an added robot's store (robot_fleet.py); none given, robot 1's, as every caller had."""
    if not vi.licensed(hass):            # the Robot vacuum add-on's (vacuum_import.licensed): none without it
        return None
    vs = vs if vs is not None else hass.data.get(DOMAIN, {}).get(vi.DATA_VACUUM)
    data = getattr(vs, "data", None)
    if not isinstance(data, dict):
        return None
    wifi = data.get("wifi") or {}
    stops = [{**r, "kind": "stop", "weight": STOP_WEIGHT} for r in wifi.get("readings") or [] if isinstance(r, dict)]
    moving = [dict(r) for r in wifi.get("moving") or [] if isinstance(r, dict)]
    readings = stops + moving
    if moving:
        readings.sort(key=lambda r: r.get("ts") or 0)       # oldest first, both kinds together
    return {"version": WIFI_VERSION, "robot_ip": wifi.get("robot_ip") or None, "readings": readings}


def _run_key(vs: vi.VacuumStore) -> str:
    """Where a robot's engine is kept: robot 1's where it always was (DATA_RUN), an added robot's beside it
    (robot_fleet.py), so two robots each run their own room location run."""
    rid = getattr(vs, "robot_id", "1")
    return DATA_RUN if rid == "1" else f"{DATA_RUN}:{rid}"


def engine(hass, vs: vi.VacuumStore) -> RunEngine:
    """The robot's one engine: a run going is never left behind by a second one (it stays
    stoppable); a new store gets a new engine only once none is going."""
    dom = hass.data.setdefault(DOMAIN, {})
    key = _run_key(vs)
    eng = dom.get(key)
    if eng is None or (eng.vs is not vs and not (eng.running or eng._starting)):
        eng = RunEngine(hass, vs)
        dom[key] = eng
    return eng


def engine_now(hass, vs: vi.VacuumStore) -> RunEngine | None:
    """The robot's engine if one was made, never making one (whether a run goes)."""
    return hass.data.get(DOMAIN, {}).get(_run_key(vs))


async def async_shutdown_run(hass, vs: vi.VacuumStore | None = None) -> None:
    """End the run going, if any, and forget the engine (unload, restore, factory reset: every robot's; a robot
    removed, robot_fleet.async_remove: that robot's)."""
    dom = hass.data.get(DOMAIN, {})
    keys = [_run_key(vs)] if vs is not None else [
        k for k in list(dom) if k == DATA_RUN or (isinstance(k, str) and k.startswith(DATA_RUN + ":"))]
    for key in keys:
        eng = dom.pop(key, None)
        if eng is not None:
            await eng.async_shutdown()
