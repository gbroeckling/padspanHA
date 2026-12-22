# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Robots of the Dreame family through Home Assistant: Tasshack's dreame_vacuum (Dreame, MOVA, Mijia and Trouver
robots; robot_driver_plan §3.6, §13-§16; robot contracts §3, §18; WP5).

The owner's MOVA P10 Pro Ultra (mova.vacuum.r2491a, firmware 4.3.9_1753, the MOVAhome cloud) is the robot this was
checked against on 2026-11-27, read only; tests/fixtures/vacuum/dreame_p10_house.json keeps how it behaved, on an
invented floor. What the
integration hands Home Assistant, and what PadSpan makes of it:

    the vacuum            its `status` attribute is the robot's own word (dreame/const.py STATUS_*), PadSpan's status
                          through STATUS. Home Assistant's own state is never taken for "docked" or "home": the P10
                          read `docked` all through a fast mapping run across the house (plan §13). It is taken when
                          it says the robot is busy on its dock (the station washing the pads before a mop job reads
                          `charging`) or that a job is held (`paused`, while the status says `charging`).
    the live map camera   `camera.<name>_map` (unique id "<mac>_map_map"): vacuum_position and charger_position in
                          millimetres, y up, heading `a`; frame_id and updated_at, which change about every 2.6 s
                          while it moves (plan §14); calibration_points, which only follow the map once its picture is
                          drawn (plan §15), so a check that needs them asks for the picture first. A robot with no map
                          yet has all three calibration points on one picture point (vacuum_import.MapNotReady).
    the "Map data" camera `camera.<name>_map_data` ("<mac>_map_map_data", off until the owner turns it on): a
                          ValetudoMap with the real walls, for runs planned on them (a link of format "valetudo").
    its services          dreame_vacuum.vacuum_goto (x, y mm), vacuum_clean_zone (zone [[x1, y1, x2, y2]] mm),
                          vacuum_clean_segment (segments [int]), vacuum_rename_segment (segment_id, segment_name),
                          vacuum_split_segments (segment int, line [x1, y1, x2, y2] mm), vacuum_merge_segments
                          (segments [int, int]: two rooms, any more are dropped, vacuum.py:631-656 and
                          dreame/device.py:7093-7140), vacuum_backup_map (map_id) and vacuum_restore_map (map_id,
                          recovery_map_index 1-4: its saved map's camera's recovery_map_picture), and the button
                          "Start fast mapping" (plan §15). Home
                          Assistant's own vacuum.start, pause, stop and return_to_base. A split or a merge the robot
                          refuses raises nothing (device.py sends it and never reads the answer), and a rename on a
                          map it cannot name is dropped unsent (dreame/map.py:3839), so each is checked on its map.

Its map may not be saved: the owner's P10 makes a new one on every run (map_count 0, a new map_id each time, from
its dock with the same heading so far, plan §16). So whatever lands on the map by its frame (a room location run's
spots, a zone) is checked against the frame the link was made in first (frame_check): the dock, then the robot's own
rooms where it has a saved map, then the floor it reached against the floor it reached when linked (the link's
footprint), or, before that is known, against the floor's rooms.

Nothing here writes calibration or reaches a robot over the network; every command goes to the robot the owner
picked, through Home Assistant, as the one who asked (tests/test_robot_dreame.py holds both).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from typing import Any

from homeassistant.exceptions import HomeAssistantError

from .const import DATA_FABRIC, DOMAIN
from . import robot_ha as rh
from . import robot_names as rn
from .robot_presets import floor_rooms
from . import vacuum_import as vi
from . import vacuum_run as vr
from .quiet_errors import note as _quiet_error

DREAME = "dreame_vacuum"
POLL_S = 3.0                # read while it drives: its place arrives about every 2.6 s then (the owner's P10, plan §14)
GOTO_TIMEOUT_S = 180.0      # a spot not reached by then is skipped (ESPresense waits as long on the same robot)
STILL_M = 0.1
REFRESH_S = 3               # seconds between its position's updates through Home Assistant while it moves (2.6 measured)
AT_DOCK_M = 0.6             # at its dock: this near its charger (plan §17)
FRAME_KEEP = 0.85           # of the floor it reaches now, this much on the floor it reached when linked: the same frame
FRAME_ROOMS_MIN = 0.75      # with no floor kept yet: this much within FRAME_ROOM_GROW_M of the floor's rooms
FRAME_ROOM_GROW_M = 0.3
FRAME_SAMPLES = 2000        # reached-floor points a frame check compares at most
ROOM_REACHED = 0.1          # a room the robot reached less of than this is left out of its runs (a garage it never saw)
HALF_INT16, MAX_CM = 32768, 6554   # the "Map data" camera's centimetres (dreame/map.py:6851-6856)
STOP = 8                    # VacuumEntityFeature.STOP
NAME_MAX = 24               # a room name sent at most this long: PadSpan's own limit (Tasshack sets none, the robot's
                            # own is not known; the maker's app keeps names short)
EDIT_WAIT_S = 90.0          # a split or merge shows on its map within this, or is said not to have (the cloud's map
EDIT_POLL_S = 1.0           # comes every 10 to 30 s, plan §14), read this often
BACKUP_WAIT_S = 60.0        # a backup's new copy shows in its saved map's camera within this (the owner's P10, 2026-11-30:
BACKUP_POLL_S = 2.0         # about 20 s after the call), read this often; not by then, the record waits for it
DATA_NAMES = "robot_dreame_names"   # hass.data[DOMAIN]: the last rooms matched (name_plan), by what they were made of
NO_ERROR = ("", "no error", "no_error", "none")
ANCHOR_TURN_DEG = 5.0       # its dock turned more than this (or moved more than vacuum_run.DOCK_MOVED_M): a new frame
# What an anchored link keeps of the link it replaced (lk["before_anchor"]), so the line-up can be undone.
BEFORE_ANCHOR = ("to_m", "dock_pose", "footprint", "robot_rooms", "robot_map_id", "fit", "room_match", "backup")

# The robot's own status word (dreame/const.py:193-220, the vacuum's `status` attribute, device.py:11027-11045) as
# PadSpan's status (plan §3.6). A go-to reads cruising_point both ways it is done (plan §2.1), so raw zone_cleaning is
# always someone's own clean.
STATUS = {"cruising_point": "moving", "cruising_path": "moving",
          "idle": "idle", "standby": "idle", "sleeping": "idle",
          "charging": "docked", "returning": "returning", "paused": "paused", "remote_control": "manual_control",
          "error": "error",
          **{w: "cleaning" for w in ("cleaning", "room_cleaning", "zone_cleaning", "spot_cleaning",
                                     "follow_wall_cleaning", "fast_mapping", "summon_clean", "shortcut",
                                     "person_follow", "pet_guarding", "auto_arrangement", "smart_arrangement",
                                     "zoned_arrangement", "water_check")}}
SETTLED_RAW = ("idle", "standby", "sleeping", "charging")   # its heading counts standing only: it turns to scan (§14)
BUSY_HA = ("cleaning", "paused", "returning", "error")      # Home Assistant saying so, the status says it is on its dock


def to_cm(x: float, y: float) -> tuple[int, int]:
    """Its millimetres as the "Map data" camera's centimetres, y down (dreame/map.py:6851-6856)."""
    return round((x + HALF_INT16) / 10), MAX_CM - round((y + HALF_INT16) / 10)


def to_mm(x: float, y: float) -> tuple[int, int]:
    """to_cm turned round, to within 10 mm."""
    return round(x * 10 - HALF_INT16), round((MAX_CM - y) * 10 - HALF_INT16)


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


class DreameDriver(rh.HaVacuumDriver):
    """A robot of the Dreame family through Home Assistant: the universal tier plus room location runs, its map and
    place, zone and room cleaning and its setup without the maker's app (map a floor, check the map is saved, name its
    rooms from PadSpan's). PadSpan has not driven one itself yet (tested False: the owner's one OK first). It gets
    to a spot by its own position alone (a go-to ends idle or still cruising); a stop is kept standing or cruising."""

    kind = "dreame"
    tested = False
    beacon_pause = True  # pause in place resumes the same clean (contracts §21.4.3); F1 checks it per install
    can_run = True
    frames: tuple[str, ...] = ("attrs", "valetudo")
    moving_is_driving = False
    settled: tuple[str, ...] = ("idle", "moving")
    refresh_s = REFRESH_S

    @classmethod
    def kind_of(cls, prof: dict) -> str:
        return "dreame"

    @classmethod
    def tier_of(cls, prof: dict) -> str:
        return "runs"

    @property
    def poll_s(self) -> float:
        return POLL_S

    @property
    def goto_timeout_s(self) -> float:
        return GOTO_TIMEOUT_S

    @property
    def still_m(self) -> float:
        return STILL_M

    def units_per_m(self, lk: dict | None) -> float:
        """Millimetres on its live camera's link; the "Map data" camera's centimetres on one of format valetudo."""
        return 100.0 if (lk or {}).get("format") == "valetudo" else 1000.0

    def seen(self) -> None:
        self.count_daily("kind_dreame")

    # ── what Home Assistant holds of it, read in-process (no I/O) ──

    def _plain(self, eid: str | None) -> dict[str, Any]:
        st = self.hass.states.get(eid) if eid else None
        return vi.plain_attrs(st.attributes)[0] if st is not None else {}

    def _vac(self) -> dict[str, Any]:
        return self._plain(self.entity_id)

    def _cam_id(self) -> str | None:
        return self.prof["companions"].get("camera")

    def _cam(self) -> dict[str, Any]:
        return self._plain(self._cam_id())

    def _link(self) -> dict | None:
        lk = self.vs.data.get("link")
        return lk if isinstance(lk, dict) else None

    @staticmethod
    def _at_dock(cam: dict) -> bool:
        """Its place within AT_DOCK_M of its charger (of (0, 0), where its map starts, with no charger shown)."""
        p = vi._xy(cam.get("vacuum_position"))
        return p is not None and math.dist(p, vi._xy(cam.get("charger_position")) or (0.0, 0.0)) <= AT_DOCK_M * 1000

    def _battery(self, attrs: Any) -> int | None:
        """Its battery sensor's reading, else the vacuum's own `battery` attribute (dreame/device.py:11083)."""
        b = super()._battery(attrs)
        lv = _num(attrs.get("battery")) if b is None else None
        return max(0, min(100, int(lv))) if lv is not None else b

    def _derive(self) -> dict[str, Any]:
        """robot_state()'s keys from the vacuum's attributes (state() without the quiet-robot check)."""
        st = self._st()
        if st is None or st.state in rh.GONE:
            self.count_daily("state_unavailable")
            raise vr.RobotError("unavailable", "Home Assistant says the robovac is unavailable")
        a, cam, ha = self._vac(), self._cam(), str(st.state or "")
        raw = str(a.get("status") or "").strip().lower()[:40]
        status = STATUS.get(raw)
        if status is None:
            if raw:
                self.count_daily("status_unknown")       # the word itself is never sent
            status = ha if ha in ("cleaning", "idle", "paused", "returning", "error") else "idle"
        # Its status says it is on its dock: Home Assistant saying it is busy wins (the field: the station washing the
        # pads before a mop job read charging; a job held for a dry water tank read charging as Home Assistant said
        # paused). Off its dock, only a held job or an error ("Mop removed" read idle and standby, the state error).
        if status == "docked" and ha in BUSY_HA:
            status = ha
        elif status == "idle" and ha in ("paused", "error"):
            status = ha
        # A mapping run held (Tasshack's fast_mapping_paused, device.py:9320, shown as its `paused` and `mapping`
        # attributes): its status word can stay fast_mapping, or read idle, while Home Assistant says docked. Held, so
        # its own Start carries the mapping on (the Beacon program's readings while it maps, 2026-11-30).
        if status in ("cleaning", "idle") and a.get("paused") is True and a.get("mapping") is True \
                and a.get("docked") is not True:
            status = "paused"
        # Charged full on its dock it reads idle or sleeping (device.py:8211-8212): docked by its own `docked`
        # attribute and its place, never by Home Assistant's state.
        if status == "idle" and a.get("docked") is True and self._at_dock(cam):
            status = "docked"
        err = a.get("error")
        err = err.strip()[:200] if status == "error" and isinstance(err, str) and err.strip().lower() not in NO_ERROR \
            else None
        return {"status": status, "flag": None, "error": err, "error_kind": None, "error_subsystem": None,
                "battery": self._battery(a), "charging": a.get("charging") if isinstance(a.get("charging"), bool) else None,
                "raw": raw or None}

    def _status_now(self) -> str | None:
        """Its status by its own word (_derive's rules), for job_progress: never Home Assistant's state alone."""
        return self._derive()["status"]

    async def state(self) -> dict[str, Any]:
        """Its status from its own word (STATUS and _derive's rules), its battery, and whether it is still
        answering: one that should be on the move and sends no new map frame for ROBOT_SILENT_S raises
        robot_silent (vacuum_run.RobotDriver.answering)."""
        out = self._derive()
        cam = self._cam()
        self.answering((cam.get("frame_id"), cam.get("updated_at")), out["status"])
        return out

    def start_refusal(self, st: dict) -> str | None:
        """The field rule (contracts §18.1): from its dock only, on power, with RUN_MIN_BATTERY %. On power is its
        own `docked` attribute: charging or charged full there, never Home Assistant's state (plan §13)."""
        return self.leave_dock_refusal(st, self._vac().get("docked") is True)

    def has_wifi(self) -> bool:
        return False

    # ── where it is ──

    async def pose(self) -> dict | None:
        """Where it stands, in the link's units: its live camera's vacuum_position (millimetres), in the "Map data"
        camera's centimetres on a link of that format. `a` in Valetudo's convention, (90 − a) mod 360 (map.py:6858-6860,
        from the code, not checked on a robot), and only while it stands (SETTLED_RAW): it turns in place to scan,
        311° to 48° in a few millimetres on the owner's P10 (plan §14). `seq` is its frame (frame_id, updated_at)."""
        cam = self._cam()
        p = cam.get("vacuum_position")
        xy = vi._xy(p)
        if xy is None:
            if cam.get("calibration_points"):
                self.count_daily("dreame_not_located")     # no map, or not located: only the calibration shown
            return None
        a = _num(p.get("a")) if isinstance(p, dict) else None
        raw = str(self._vac().get("status") or "").strip().lower()
        x, y = xy
        if (self._link() or {}).get("format") == "valetudo":
            x, y = to_cm(x, y)
        return {"x": x, "y": y, "a": (90 - a) % 360 if a is not None and raw in SETTLED_RAW else None,
                "seq": (cam.get("frame_id"), cam.get("updated_at"))}

    def check_link(self, lk: dict) -> str | None:
        """The link must come from one of this robot's own cameras (map_other_robot), its live map or its "Map data"
        camera, never a saved map: those are in another frame (map_saved_frame; ESPresense's notes)."""
        c = self.prof["companions"]
        ref = lk.get("ref")
        if lk.get("read") not in ("camera_png", "camera_attrs") or not ref or ref not in c["entities"]:
            return "map_other_robot"
        if ref in c["saved_cameras"]:
            return "map_saved_frame"
        return None

    async def plan_map(self) -> Any:
        """The "Map data" camera's ValetudoMap on a link of that format (its real walls, for the one planner); None on
        its live camera's link, whose runs plan on PadSpan's rooms."""
        lk = self._link()
        if not lk or lk.get("format") != "valetudo":
            return None
        cam = self.prof["companions"].get("json_camera") or lk.get("ref")
        try:
            png = await vi.camera_image(self.hass, cam)
            vmap = await self.hass.async_add_executor_job(vi.extract_valetudo_json, png)
        except vi.VacuumImportError:
            raise
        except Exception as exc:  # noqa: BLE001 — a camera turned off again, or the cloud down: no map to plan on
            _quiet_error("robot_dreame:json_map")
            raise vi.VacuumImportError("The robovac's map data camera could not be read") from exc
        if not isinstance(vmap, dict):
            raise vi.VacuumImportError("The robovac's map data camera carries no map")
        return vmap

    async def map_changed(self, lk: dict, vmap: Any) -> str | None:
        """Its "Map data" camera's map: Valetudo's dock rule (vacuum_run.map_check). Its live camera: frame_check."""
        if lk.get("format") == "valetudo":
            self.count("map_dock")
            res = vr.map_check(lk, vmap)
            if res == "map_changed":
                self.count("map_changed")
            return res
        return await self.frame_check(lk)

    async def frame_check(self, lk: dict) -> str | None:
        """Is its live map still in the frame the link was made in (plan §16)? Its picture is asked for first, so the
        camera's calibration follows the map now (plan §15). Then, in order: no map yet (map_not_ready); its dock, at
        most vacuum_run.DOCK_MOVED_M from the link's, where the link has one, and turned at most ANCHOR_TURN_DEG from
        the link's dock pose, where it keeps one with a heading; its saved rooms' centres (rooms_check),
        where it has a saved map and the link kept them; the floor it reaches now, FRAME_KEEP of it on the floor it
        reached when linked (the link's footprint; a 10° turn about the dock leaves about 0.82 of the owner's P10
        floor on it, a metre's move about 0.85). A link with no footprint yet has it taken here, once FRAME_ROOMS_MIN
        of the floor reached lies on the floor's rooms (0.99 for the owner's P10 as lined up). "map_changed",
        "map_not_ready", "map_unknown" (nothing to compare), or None. Counted. It reads the map the robot's last job
        made: a dock moved or turned since then shows once a job has made the map again."""
        cam_id = self._cam_id()
        png = None
        if cam_id:
            try:
                png = await vi.camera_image(self.hass, cam_id)
            except Exception:  # noqa: BLE001 — its picture not to be had: the rest of the check still says what it can
                _quiet_error("robot_dreame:frame")
        cam = self._cam()
        if vi.calibration_empty(cam):
            return "map_not_ready"
        dock, was = vi._xy(cam.get("charger_position")), lk.get("dock")
        if dock is not None and isinstance(was, dict) and isinstance(was.get("x_m"), (int, float)):
            self.count("map_dock")
            if vr.dock_check(lk, {"x": dock[0], "y": dock[1]}) == "map_changed":
                self.count("map_changed")
                return "map_changed"
        # Its dock's heading, where the link keeps one (dock_pose): a map made again turned about an unchanged dock
        # shows there first (the owner's P10, 2026-11-30: from 0 to 271).
        now, was_pose = self.charger_pose(cam), lk.get("dock_pose")
        if now is not None and now["a"] is not None and isinstance(was_pose, dict) \
                and isinstance(was_pose.get("a"), (int, float)) \
                and abs((float(was_pose["a"]) - now["a"] + 180.0) % 360.0 - 180.0) > ANCHOR_TURN_DEG:
            self.count("map_dock")
            self.count("map_changed")
            return "map_changed"
        now_rooms = vi.room_centres(cam)
        if now_rooms and isinstance(lk.get("robot_rooms"), dict):
            self.count("map_rooms")
            res = rh.rooms_check(lk, now_rooms)
            if res == "map_changed":
                self.count("map_changed")
                return res
            if res is None:
                await self._keep_dock_pose(lk, cam)
                return None
        fab = self.hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        rooms = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
        try:
            verdict, base = await self.hass.async_add_executor_job(floor_verdict, lk, png, cam, rooms)
        except Exception:  # noqa: BLE001 — a picture that cannot be read says nothing of the frame
            _quiet_error("robot_dreame:floor")
            verdict, base = "unknown", None
        if verdict == "moved":
            self.count("frame_moved")
            self.count("map_changed")
            return "map_changed"
        if verdict != "same":
            self.count("map_unknown")
            return "map_unknown"
        self.count("frame_ok")
        # The floor it reached is kept only once it has stopped mapping: a map still growing would leave a footprint
        # the whole floor fails later (a link lined up from its dock while it maps has none, anchor_on_dock).
        if base is not None and not _mapping(self._vac()):
            lk["footprint"] = base                       # the frame it was linked in, kept for the next checks
            self.count("frame_baseline")
            await self.vs.async_save()
        await self._keep_dock_pose(lk, cam)
        return None

    async def _keep_dock_pose(self, lk: dict, cam: dict) -> None:
        """The same frame (frame_check): a link with no dock pose yet (made before PadSpan kept one, 2026-11-30), or one
        without its heading, takes its charger's as the camera shows it now, so a map made again later can be lined up
        from its dock (anchor_on_dock). Saved, counted."""
        was, now = lk.get("dock_pose"), self.charger_pose(cam)
        if now is None or lk.get("format") == "valetudo" or (isinstance(was, dict) and (was.get("a") is not None
                                                                                       or now["a"] is None)):
            return
        lk["dock_pose"] = now
        self.count("dock_pose_kept")
        await self.vs.async_save()

    def charger_pose(self, cam: dict | None = None) -> dict | None:
        """Its dock as its live camera shows it now: {x, y, a} in its millimetres, `a` the charger's heading in degrees
        (None where it gives none); None while the camera shows no charger (the first seconds of a fast mapping run).
        No I/O."""
        cam = self._cam() if cam is None else cam
        xy = vi._xy(cam.get("charger_position"))
        return {"x": xy[0], "y": xy[1], "a": vi.dock_heading(cam)} if xy else None

    def mapping_now(self) -> str | None:
        """Its mapping run as the vacuum store's tick reads it (no I/O): "mapping" while one goes (its status
        fast_mapping, or its own `mapping` attribute, held or not), "docked" on its dock with none going (its own
        `docked` attribute, never Home Assistant's state: plan §13), else None."""
        a = self._vac()
        if _mapping(a):
            return "mapping"
        return "docked" if a.get("docked") is True else None

    def anchor_on_dock(self, lk: dict) -> dict | None:
        """PadSpan's own mapping run (Map this floor; the owner, 2026-11-30, "Build it all"): a robot that maps again
        makes its map in a new frame (the owner's P10 on 2026-11-30: its dock from (-139, -18) heading 0 to (-3, 473)
        heading 271). Where its dock now differs from the link's dock pose, by more than vacuum_run.DOCK_MOVED_M or
        ANCHOR_TURN_DEG, the link lined up from the dock (anchor_link): a new link, never calibration, so its place on
        the maps, the walker and the Beacon program's readings stay in the house's frame while it maps. None when its
        dock is the same, not shown, or there is nothing to line up from. Only a link of its own live camera. No I/O."""
        cam = self._cam()
        if not isinstance(lk, dict) or lk.get("format") != "attrs" or self.check_link(lk) is not None \
                or not cam or vi.calibration_empty(cam):
            return None
        return anchor_link(lk, self.charger_pose(cam), _map_id(cam),
                           datetime.now(timezone.utc).isoformat(timespec="seconds"))

    def map_id_now(self) -> str | None:
        """The map its live camera shows now: its saved map's id, else its map's (as an import keeps it)."""
        return _map_id(self._cam())

    def saved_map_id(self) -> str | None:
        """The saved map it shows now (its own has_saved_map, its live camera's saved_map_id), or None while it has
        none (a map made again every run): the guided line-up (robot_lineup.py) links a saved map only. No I/O."""
        return self._saved_id() if self._vac().get("has_saved_map") is True else None

    def map_camera(self) -> str | None:
        """Its live map camera's entity, which an import and the guided line-up read."""
        return self._cam_id()

    def _plan_rooms(self, lk: dict, rooms_flat: dict) -> dict:
        """The floor's rooms the robot has reached (ROOM_REACHED of them, by the link's footprint), so a run sends it
        nowhere it never mapped (the owner's garage and deck); all of them while no footprint is kept."""
        fp, inv = lk.get("footprint"), vi.invert(lk.get("to_m"))
        if not isinstance(fp, dict) or inv is None:
            return rooms_flat
        out = {}
        for name, g in (rooms_flat or {}).items():
            try:
                poly = rh._room_poly(g) if isinstance(g, dict) else None
            except (KeyError, TypeError, ValueError):
                poly = None
            cover = vi.footprint_covers(fp, [vi._apply(inv, x, y) for x, y in poly]) if poly else None
            if cover is None or cover >= ROOM_REACHED:
                out[name] = g
        return out

    # ── a room location run's go-to ──

    async def goto(self, x: float, y: float) -> str:
        """dreame_vacuum.vacuum_goto in whole millimetres (vacuum.py:270-277). Its answer (plan §3.6): sent; there
        (already at it, an emulated go-to's refusal); unreachable (not inside its map); a low battery ends the run
        with nothing more sent (RobotLeft); anything else refused. The call blocks while a go-to runs on some
        robots (ESPresense): one not answered in time counts goto_slow and is taken as sent."""
        lk = self._link() or {}
        xm, ym = to_mm(x, y) if lk.get("format") == "valetudo" else (round(x), round(y))
        cam = self._cam()
        self.seq_at_goto = (cam.get("frame_id"), cam.get("updated_at"))
        try:
            await self._service(DREAME, "vacuum_goto", {"x": xm, "y": ym})
        except (asyncio.TimeoutError, TimeoutError):
            self.count("goto_slow")
            return "sent"
        except HomeAssistantError as exc:
            k = rh.goto_error_kind(exc)
            if k == "coordinate_outside_map":
                return "unreachable"
            if k == "already_at_coordinate":
                return "there"
            if k == "low_battery":
                raise vr.RobotLeft("low_battery") from exc
            self.count("goto_refused")
            raise vr.RobotError("refused", str(exc)[:200] or "The robovac refused") from exc
        return "sent"

    # ── cleaning: Full house, its rooms, PadSpan's rooms as zones (plan §14, §16; the Atlas card is WP11's) ──

    def _segments(self) -> list[dict] | None:
        """Its rooms on the map it uses now: the vacuum's `rooms` under its `selected_map` (device.py:11155-11172),
        [{id, name}], ids as text. None without a saved map (the owner's P10 today: no rooms at all)."""
        a = self._vac()
        sel, rooms = a.get("selected_map"), a.get("rooms")
        got = rooms.get(sel) if isinstance(rooms, dict) and isinstance(sel, str) else None
        if not isinstance(got, list):
            return None
        out = [{"id": str(r["id"])[:40], "name": str(r.get("name") or "")[:60]}
               for r in got if isinstance(r, dict) and isinstance(r.get("id"), int) and not isinstance(r.get("id"), bool)]
        return out or None

    async def segments(self, vmap: Any = None) -> list[dict] | None:
        return self._segments()

    def segments_map(self) -> str:
        """The map its rooms are of (its `selected_map`): each of its maps numbers its rooms from 1 again."""
        sel = self._vac().get("selected_map")
        return sel if isinstance(sel, str) else ""

    def links_map_now(self, lk: dict | None) -> bool:
        """The link was lined up on the saved map it shows now (the link's robot_map_id, its live camera's
        saved_map_id); either not known: taken as so. Another of its maps: the link's room matches are not its."""
        mid = lk.get("robot_map_id") if isinstance(lk, dict) else None
        now = self._saved_id()
        return not (mid and now and str(mid) != now)

    def can_rooms(self) -> bool:
        return bool(self._segments())

    def can_zones(self) -> bool:
        """Zones go by the link's frame: a link from its own camera that can be turned round. No I/O."""
        lk = self._link()
        return bool(lk and lk.get("format") in self.frames and vi.invert(lk.get("to_m")) is not None
                    and self.check_link(lk) is None)

    async def _held_job(self, context=None) -> None:
        """A job it holds (paused: Home Assistant's state, or its own `paused`) is stopped before a new one is sent:
        on the owner's P10 an Entry zone sent while a Kitchen zone was paused for a dry water tank went on with the
        Kitchen (plan §17)."""
        st = self._st()
        if not ((st is not None and st.state == "paused") or self._vac().get("paused") is True) or not self.features & STOP:
            return
        await self._command("vacuum", "stop", None, context)
        self.count("held_job_stopped")

    async def _command(self, domain: str, service: str, data: dict | None, context=None) -> None:
        try:
            await self._service(domain, service, data, context=context)
        except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
            self.count("control_failed")
            raise vr.RobotError("ha_refused", "Home Assistant could not pass that on to the robovac") from exc

    async def start(self, *, context=None) -> None:
        """Full house: a job held stopped first, then vacuum.start (which on a held job would go on with it)."""
        await self._held_job(context)
        await self.control("start", context=context)

    async def clean_rooms(self, segment_ids: list[str], *, context=None) -> None:
        """Its own rooms: dreame_vacuum.vacuum_clean_segment with their ids as whole numbers (vacuum.py:234-242), the
        owner's pick over Home Assistant's own area cleaning (contracts §3.2). A room no longer on its map:
        preset_stale, nothing sent. Its own rooms do not depend on the link's frame."""
        cur = self._segments()
        if cur is None:
            raise vr.RobotError("not_supported", "The robovac has no rooms of its own on its map")
        known = {s["id"] for s in cur}
        ids = [str(i) for i in segment_ids]
        if not ids or any(i not in known for i in ids):
            raise vr.RobotError("preset_stale", "Some of those rooms are no longer on the robovac's map")
        await self._held_job(context)
        await self._command(DREAME, "vacuum_clean_segment", {"segments": [int(i) for i in ids], "repeats": 1}, context)
        self.count("clean_segment_sent")

    async def clean_zones(self, rects: list[list[float]], *, context=None) -> None:
        """Rectangles of its map, each [x1, y1, x2, y2] in the link's units: dreame_vacuum.vacuum_clean_zone in
        millimetres, once each (services.yaml:34-60). Proven on the owner's P10, whose map has no rooms of its own:
        zones built from PadSpan's rooms (robot_presets.room_zones) reached the PowderRoom, the Entry and the Laundry
        (plan §16). The link's frame is checked first, because its map is made again on every run: a frame that has
        moved refuses (map_changed) with nothing sent."""
        lk = self._link()
        if not self.can_zones():
            raise vr.RunRefused("no_map", "Import the robovac's map from its map camera first")
        moved = await self.map_changed(lk, await self.plan_map())
        if moved:
            raise vr.RunRefused(moved, vr.MAP_REFUSED.get(moved, vr.MAP_AGAIN))
        zones = []
        for r in rects or []:
            try:
                (ax, ay), (bx, by) = ((to_mm(r[0], r[1]), to_mm(r[2], r[3])) if lk.get("format") == "valetudo"
                                      else ((round(r[0]), round(r[1])), (round(r[2]), round(r[3]))))
            except (TypeError, ValueError, IndexError, OverflowError) as exc:
                raise vr.RobotError("refused", "A zone is not four numbers") from exc
            z = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
            if z[0] == z[2] or z[1] == z[3] or any(abs(v) >= HALF_INT16 for v in z):
                raise vr.RobotError("refused", "A zone is off the robovac's map")
            zones.append(z)
        if not zones:
            raise vr.RobotError("refused", "No zone to clean")
        await self._held_job(context)
        await self._command(DREAME, "vacuum_clean_zone", {"zone": zones, "repeats": 1}, context)
        self.count("clean_zone_sent")

    # ── setup without the maker's app (plan §15) ──

    def map_state(self, lk: dict | None) -> dict[str, Any]:
        """The status's driver.setup (contracts note, WP5): its map, none (no map yet), unsaved (in its memory, a new
        one each run: the owner's P10, map_count 0) or saved (map_count and has_saved_map); a mapping run going, with
        the floor so far, its minutes and battery and whether it is at its dock; stopped_away, idle off its dock and
        not charging (where the P10 shut down after mapping); can_map, the code "Map this floor" would be refused
        with, or None; names, its saved rooms each matched to PadSpan's (name_plan's, as last worked out on a read
        with the rooms), for review, and names_from, where their floor came from ("map_data", "boxes", or None);
        working, an unsaved map its map camera shows whole (map_id, is_empty false: the owner's P10 after a first
        mapping run that ran flat on an unpowered dock: it cleans by that map, but a Dreame robot divides a map into
        rooms only once it is saved, so Map this floor is still the step); and has_rooms, whether it has rooms of its
        own now."""
        a, cam = self._vac(), self._cam()
        raw = str(a.get("status") or "").strip().lower()
        working = False
        if not self._cam_id() or not cam or vi.calibration_empty(cam) or not cam.get("calibration_points"):
            kind = "none"
        elif (_num(a.get("map_count")) or 0) > 0 and a.get("has_saved_map") is True:
            kind = "saved"
            self.count_daily("map_saved")
        else:
            kind = "unsaved"
            self.count_daily("map_unsaved")
            working = cam.get("is_empty") is False and cam.get("map_id") is not None
            if working:
                self.count_daily("map_working")
        mapping = raw == "fast_mapping" or a.get("mapping") is True
        try:
            st = self._derive()
            can_map = None if self.prof["companions"].get("fast_mapping") else "not_supported"
            can_map = can_map or self.leave_dock_refusal(st, a.get("docked") is True, counted=False)
        except vr.RobotError as exc:
            can_map = exc.code
        names, names_from = self._names_kept(lk) if kind == "saved" else ([], None)
        # Its saved map as the link knows it (the owner, 2026-11-30: one saved map per floor, backed up, restored
        # first): the map lined up, its backup and the copies the robot holds of it, a line-up made from its dock
        # while it mapped, and whether the robot shows another saved map now (ws_vacuum adds its map check's).
        mine = isinstance(lk, dict) and self.check_link(lk) is None
        linked_id = str(lk["robot_map_id"]) if mine and lk.get("robot_map_id") else None
        saved_id = self._saved_id() if kind == "saved" else None
        differs = bool(kind == "saved" and not mapping and linked_id and saved_id and saved_id != linked_id)
        lcam = self._saved_cam(linked_id or saved_id) if kind == "saved" else {}
        name = lcam.get("map_name") or (a.get("selected_map") if not differs else None)
        return {"map": kind, "map_count": int(_num(a.get("map_count")) or 0),
                "mapping": {"area_m2": _num(a.get("cleaned_area")), "minutes": _num(a.get("cleaning_time")),
                            "battery": self._battery(a), "at_dock": self._at_dock(cam)} if mapping else None,
                "stopped_away": bool(not mapping and raw in ("idle", "standby", "sleeping") and a.get("charging") is not True
                                     and a.get("docked") is not True and vi._xy(cam.get("vacuum_position"))
                                     and not self._at_dock(cam)),
                "can_map": can_map, "names": names, "names_from": names_from,
                "working": working, "has_rooms": bool(self._segments()),
                "linked_map": {"id": linked_id, "name": str(name)[:60] if name else None}
                if linked_id and kind == "saved" else None,
                "backup": backup_now(lk.get("backup"), recovery_copies(lcam)) if mine and isinstance(lk.get("backup"), dict)
                else None,
                "recovery": recovery_copies(lcam), "anchored": lk.get("anchored") if mine else None,
                "map_differs": differs}

    async def start_mapping(self, *, context=None) -> None:
        """Map this floor (plan §15 step 1): its "Start fast mapping" button, from its dock only, charging there, with
        RUN_MIN_BATTERY % or more (the field rule; the owner's P10 mapped from 33 % on a dock without power and
        shut down away from it). The run then shows in the status (map_state's mapping), its own status reading
        fast_mapping while Home Assistant says docked."""
        btn = self.prof["companions"].get("fast_mapping")
        if not btn:
            raise vr.RobotError("not_supported", "Its Home Assistant integration has no fast mapping button")
        code = self.start_refusal(await self.state())
        if code:
            raise vr.RunRefused(code, MAPPING_REFUSED.get(code, "The robovac cannot map now"))
        try:
            await self._press(btn, context=context)
        except (HomeAssistantError, asyncio.TimeoutError, TimeoutError) as exc:
            self.count("control_failed")
            raise vr.RobotError("ha_refused", str(exc)[:200] or "Home Assistant could not pass that on to the robovac") from exc
        self.count("mapping_started")

    async def _press(self, button: str, *, context=None) -> None:
        """One of the robot's own buttons, on its device (its "Start fast mapping"), pressed through Home Assistant as
        the one who asked; never another entity (tests/test_never_touches_others.py holds this guard)."""
        if button not in self.prof["companions"]["entities"]:
            raise vr.RobotError("not_supported", "That is not one of the robovac's own buttons")
        await asyncio.wait_for(self.hass.services.async_call("button", "press", {"entity_id": button}, blocking=True,
                                                             context=context), rh.SERVICE_TIMEOUT_S)

    # ── its saved map backed up on the robot, and restored from that copy (the owner, 2026-11-30) ──

    def _saved_id(self) -> str | None:
        """The id of the map it has saved now (its live camera's saved_map_id), as text."""
        mid = self._cam().get("saved_map_id")
        return str(mid)[:40] if isinstance(mid, (int, str)) and not isinstance(mid, bool) and str(mid) else None

    def _saved_cam(self, map_id: str | None) -> dict[str, Any]:
        """The saved map's own camera (Tasshack's camera.<name>_map_<n>, robot_ha's saved_cameras): the one whose
        map_id is map_id, with its map_name, recovery_map_list and recovery_map_picture; {} where none shows it."""
        if map_id is None:
            return {}
        for eid in self.prof["companions"].get("saved_cameras") or []:
            c = self._plain(eid)
            if c and str(c.get("map_id")) == str(map_id):
                return c
        return {}

    async def backup_map(self, context=None) -> dict:
        """Its saved map backed up on the robot (dreame_vacuum.vacuum_backup_map, map_id: the map it has saved), the
        one lined up with the floor only: a robot showing another map is refused (invalid), so a copy of the wrong map
        never pushes the right one's out. Then the copy kept in the link (lk["backup"]: when, which map, its recovery
        index and kind, from the saved map's camera; its date the newest copy's, else now) beside what PadSpan keeps
        of its own (the link's fingerprint, the plan picture). After its rooms are named (ws_robot_setup) and on an
        administrator's press. Counted: map_backed_up, backup_failed."""
        lk = self._link()
        mid = self._saved_id()
        if not lk or self.check_link(lk) is not None:
            raise vr.RunRefused("invalid", "Line the robovac's map up with your floor first")
        if mid is None or self._vac().get("has_saved_map") is not True:
            raise vr.RunRefused("invalid", "The robovac has no saved map to back up: let it finish a mapping run on its dock")
        if lk.get("robot_map_id") and str(lk["robot_map_id"]) != mid:
            raise vr.RunRefused("invalid", "The robovac shows another map than the one lined up with your floor: restore "
                                           "that one first")
        before = {(c.get("index"), c.get("date")) for c in recovery_copies(self._saved_cam(mid))}
        try:
            await self._command(DREAME, "vacuum_backup_map", {"map_id": _int(mid)}, context)
        except vr.RobotError:
            self.count("backup_failed")
            raise
        # The new copy shows in its saved map's camera a little after the call (the owner's P10: about 20 s), so its
        # copies are read until one not there before shows; the copy listed first before then is an older one (the
        # owner's backup of 2026-11-30 21:32 was recorded as his 18:07 edit). Not shown by BACKUP_WAIT_S: kept as
        # pending, and the status reports the copy once it shows (map_state, backup_now).
        new, waited = None, 0.0
        while True:
            fresh = [c for c in recovery_copies(self._saved_cam(mid)) if (c.get("index"), c.get("date")) not in before]
            if fresh or waited >= BACKUP_WAIT_S:
                new = fresh[0] if fresh else None
                break
            await asyncio.sleep(BACKUP_POLL_S)
            waited += BACKUP_POLL_S
        lk["backup"] = ({"at": new.get("date"), "map_id": mid, "index": new.get("index"), "type": new.get("type")} if new
                        else {"at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"), "map_id": mid, "index": None,
                              "type": None, "pending": True})
        await self.vs.async_save()
        self.count("map_backed_up")
        return lk["backup"]

    async def restore_map(self, index: int, context=None) -> None:
        """The map lined up with the floor put back from one of the copies the robot holds of it
        (dreame_vacuum.vacuum_restore_map, map_id the link's, recovery_map_index one the card offered: the copies its
        saved map's camera shows now). An administrator's press only, with the robot on its dock or idle
        (robot_busy). Never silent, never PadSpan's own choice: the first thing offered when the robot shows another
        map (map_differs), before lining a new one up again. Counted: map_restored, restore_failed."""
        lk = self._link()
        mid = str(lk["robot_map_id"]) if lk and self.check_link(lk) is None and lk.get("robot_map_id") else None
        if mid is None or _int(mid) is None:
            raise vr.RunRefused("invalid", "No saved map of the robovac is lined up with your floor, so there is none to "
                                           "restore")
        if self._derive()["status"] not in ("docked", "idle"):
            raise vr.RunRefused("robot_busy", "The robovac is busy: let it finish or dock it first")
        if int(index) not in {c["index"] for c in recovery_copies(self._saved_cam(mid))}:
            raise vr.RunRefused("invalid", "That copy of the map is no longer on the robovac: open its card again")
        try:
            await self._command(DREAME, "vacuum_restore_map", {"map_id": _int(mid), "recovery_map_index": int(index)},
                                context)
        except vr.RobotError:
            self.count("restore_failed")
            raise
        self.count("map_restored")

    # ── its rooms named from PadSpan's (plan §15 step 4; the owner, 2026-11-29) ──

    def _floor_rooms(self, lk: dict) -> dict[str, dict]:
        fab = self.hass.data.get(DOMAIN, {}).get(DATA_FABRIC)
        rooms = fab.rooms_flat() if fab is not None and hasattr(fab, "rooms_flat") else {}
        return floor_rooms(rooms, str(lk.get("floor_id") or ""))

    def _names_key(self, lk: dict | None) -> str | None:
        """What its rooms' match is made of: the link, its floor's rooms, the robot's rooms (ids, names and boxes) and
        positioning_innermost_room. None without a link from this robot or a saved map with rooms."""
        segs = self._segments()
        if not (segs and isinstance(lk, dict) and self.check_link(lk) is None and isinstance(lk.get("to_m"), list)):
            return None
        raw = self._cam().get("rooms")
        boxes = {str(k): [r.get(c) for c in ("x0", "y0", "x1", "y1")]
                 for k, r in (raw.items() if isinstance(raw, dict) else []) if isinstance(r, dict)}
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        blob = json.dumps({"link": [lk.get("to_m"), lk.get("floor_id"), lk.get("format")], "rooms": self._floor_rooms(lk),
                           "segments": segs, "boxes": boxes, "innermost": innermost_on(self.hass)}, sort_keys=True, default=str)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()

    def _names_kept(self, lk: dict | None) -> tuple[list[dict], str | None]:
        """The match name_plan last worked out, while what it was made of is unchanged (no I/O); else nothing yet."""
        got = self.hass.data.get(DOMAIN, {}).get(DATA_NAMES) or {}
        key = self._names_key(lk)
        return (got["names"], got["from"]) if key is not None and got.get("key") == key else ([], None)

    async def _room_points(self, lk: dict, segs: list[dict]) -> tuple[list[dict], float, str] | None:
        """Its saved rooms as points of its floor in the link's units, how much floor a point stands for (m²), and
        where they came from: "map_data", its "Map data" camera's room pixels (exact, where the owner turned that camera
        on), else "boxes", its live map's floor shared out by its rooms' boxes. None when neither can be read."""
        ids = {s["id"]: s["name"] for s in segs}
        cm = lk.get("format") == "valetudo"
        js = self.prof["companions"].get("json_camera")
        st = self.hass.states.get(js) if js else None
        if st is not None and st.state not in rh.GONE:
            try:
                vmap = await self.hass.async_add_executor_job(vi.extract_valetudo_json,
                                                              await vi.camera_image(self.hass, js))
                got = await self.hass.async_add_executor_job(json_rooms, vmap, ids, cm) if isinstance(vmap, dict) else None
                if got:
                    return got[0], got[1], "map_data"
            except Exception:  # noqa: BLE001 — that camera turned off again, or the cloud down: its live map next
                _quiet_error("robot_dreame:names_json")
        cam_id = self._cam_id()
        if not cam_id:
            return None
        try:
            png = await vi.camera_image(self.hass, cam_id)
            got = await self.hass.async_add_executor_job(box_rooms, png, self._cam(), ids, cm)
        except Exception:  # noqa: BLE001 — its picture not to be had: no match now, said as none
            _quiet_error("robot_dreame:names_live")
            return None
        return (got[0], got[1], "boxes") if got else None

    async def name_plan(self, lk: dict | None) -> tuple[list[dict], str | None]:
        """Its saved rooms matched to PadSpan's rooms by the floor they share (robot_names.plan: one, split, several,
        none), worked out on a read with the rooms and kept while the link, the floor's rooms and the robot's rooms
        stay as they are: (the rooms, where their floor came from). ([], None) without a saved map, a link from this
        robot, or a map to read. Counted once a day by where their floor came from."""
        key = self._names_key(lk)
        if key is None:
            return [], None
        kept = self.hass.data.setdefault(DOMAIN, {}).get(DATA_NAMES) or {}
        if kept.get("key") == key:
            return kept["names"], kept["from"]
        got = await self._room_points(lk, self._segments() or [])
        if got is None:
            return [], None
        pts, cell_m2, src = got
        from .fabric_refresh import innermost_on  # noqa: PLC0415
        names = await self.hass.async_add_executor_job(rn.plan, pts, lk["to_m"], self._floor_rooms(lk), cell_m2,
                                                       innermost_on(self.hass))
        if src == "map_data":
            self.count_daily("names_map_data")
        else:
            self.count_daily("names_boxes")
        self.hass.data[DOMAIN][DATA_NAMES] = {"key": key, "names": names, "from": src}
        return names, src

    def _split_line(self, lk: dict, a: str, b: str) -> list[int] | None:
        """PadSpan's wall between rooms a and b (robot_names.wall_between) as the robot's [x1, y1, x2, y2] in its
        millimetres, through the link turned round."""
        rooms, inv = self._floor_rooms(lk), vi.invert(lk.get("to_m"))
        wall = rn.wall_between(rooms[a], rooms[b]) if a in rooms and b in rooms and inv is not None else None
        if wall is None:
            return None
        pts = [vi._apply(inv, x, y) for x, y in wall]
        if lk.get("format") == "valetudo":
            pts = [to_mm(x, y) for x, y in pts]
        return [round(v) for p in pts for v in p]

    def _ids(self) -> set[str]:
        return {s["id"] for s in self._segments() or []}

    async def _edit(self, service: str, data: dict, context) -> set[str]:
        """One split or merge, then its map read until the change shows (its rooms, and its live camera's, other than
        before): the rooms it has then. A robot that refuses one says nothing (device.py:7093-7140), so a change not
        shown in EDIT_WAIT_S is map_edit_unseen, and nothing more is sent. Each is sent only to a robot on its dock or
        idle: a clean started while an earlier one was read back (a schedule, a preset) gets none (robot_busy)."""
        if self._derive()["status"] not in ("docked", "idle"):
            raise vr.RunRefused("robot_busy", "The robovac is busy: let it finish or dock it first")
        before = self._ids()
        await self._command(DREAME, service, data, context)
        waited = 0.0
        while True:
            now = self._ids()
            raw = self._cam().get("rooms")
            if now and now != before and isinstance(raw, dict) and {str(k) for k in raw} == now:
                return now
            if waited >= EDIT_WAIT_S:
                self.count("map_edit_unseen")
                raise vr.RunRefused("map_edit_unseen", "The robovac has not shown that change on its map: read its rooms "
                                                       "again in a minute, or make it in its app")
            await asyncio.sleep(EDIT_POLL_S)
            waited += EDIT_POLL_S

    async def rename_segments(self, names: list[dict], *, splits=(), merges=(), context=None) -> None:
        """Name its rooms from PadSpan's (plan §15 step 4), splitting and merging first where the owner chose to, all
        checked before anything is sent: a saved map (map_not_saved), the rooms still on it (segment_gone), and each
        split and merge still the match's (rooms_changed: read its rooms again), on a robot on its dock or idle
        (robot_busy). Each split goes along PadSpan's wall between the room's two largest parts
        (vacuum_split_segments), each merge two rooms at a time (vacuum_merge_segments), each read back on its map
        before the next (_edit: its rooms' ids change). Then its rooms are matched again and the new parts named after
        the PadSpan room each lies in, the rest as the owner chose (vacuum_rename_segment, one call a room,
        vacuum.py:660-666), each name NAME_MAX long at most. Counted: segment_split, segment_merged, segment_renamed."""
        cur = self._segments()
        if not cur or self._vac().get("has_temporary_map") is True:
            raise vr.RunRefused("map_not_saved", "The robovac has not saved its map yet, so its rooms cannot be named: "
                                                 "let it finish a mapping run on its dock")
        known = {s["id"] for s in cur}
        splits, merges = [str(i) for i in splits], [[str(i) for i in g] for g in merges]
        touched = set(splits) | {i for g in merges for i in g}
        asked = [str(n.get("segment_id")) for n in names] + sorted(touched)
        if not asked or any(i not in known for i in asked):
            raise vr.RunRefused("segment_gone", "That room is no longer on the robovac's map: read its rooms again")
        lk = self._link() or {}
        lines: dict[str, list[int] | None] = {}
        if touched:
            if self._derive()["status"] not in ("docked", "idle"):
                raise vr.RunRefused("robot_busy", "The robovac is busy: let it finish or dock it first")
            plan = {e["segment_id"]: e for e in (await self.name_plan(lk))[0]}
            lines = {i: self._split_line(lk, *plan[i]["rooms"][:2]) for i in splits
                     if i in plan and plan[i]["case"] == "split" and plan[i]["wall"]}
            ok = len(lines) == len(splits) and all(lines.values()) and all(
                len(g) >= 2 and all(i in plan and plan[i]["case"] == "several" and plan[i]["merge"] for i in g)
                and set(g) == set(plan[g[0]]["group"]) for g in merges)
            if not ok:
                raise vr.RunRefused("rooms_changed", "The robovac's rooms no longer match as shown: read its rooms again")
            merges = [plan[g[0]]["merge_order"] for g in merges]     # each merged with rooms it touches
        named = {str(n["segment_id"]): str(n["name"]) for n in names if str(n["segment_id"]) not in touched}
        fresh: set[str] = set()                      # its rooms a split or a merge made, named from the match after
        for i in splits:
            before = self._ids()
            now = await self._edit("vacuum_split_segments", {"segment": int(i), "line": lines[i]}, context)
            self.count("segment_split")
            fresh |= (now - before) | ({i} & now)
        for g in merges:
            keep = g[0]
            for other in g[1:]:
                before = self._ids()
                now = await self._edit("vacuum_merge_segments", {"segments": [int(keep), int(other)]}, context)
                self.count("segment_merged")
                left = (now - before) | ({keep, other} & now)
                if len(left) != 1:
                    raise vr.RunRefused("rooms_changed", "The robovac's rooms no longer match as shown: read its rooms "
                                                         "again")
                keep = next(iter(left))
            fresh.add(keep)
        if fresh:
            if isinstance(lk.get("robot_rooms"), dict) and vi.room_centres(self._cam()):
                lk["robot_rooms"] = vi.room_centres(self._cam())     # the same frame, its rooms now (rooms_check)
                await self.vs.async_save()
            again = {e["segment_id"]: e for e in (await self.name_plan(lk))[0]}
            for i in sorted(fresh, key=lambda k: (len(k), k)):
                e = again.get(i)
                if e and e["case"] in ("one", "several") and e["room"]:
                    n, name = 2, e["room"]
                    while name in named.values():
                        name, n = f"{e['room']} {n}", n + 1
                    named[i] = name
        now = self._ids()
        for sid, name in named.items():
            if sid not in now:
                continue
            await self._command(DREAME, "vacuum_rename_segment",
                                {"segment_id": int(sid), "segment_name": name.strip()[:NAME_MAX]}, context)
            self.count("segment_renamed")

    # ── the card ──

    def rows(self, lk: dict | None) -> list[dict[str, Any]]:
        """What works with it (contracts §6.2). Its map, place and runs once imported from its live camera (with the
        "Map data" camera's hint for runs on its real walls); before that a step: import its map, or, with no map in
        the camera yet, let it map the house (map_not_ready, to its device page). Find mistakes after its first run.
        No Wi-Fi: Home Assistant does not report the robot's."""
        def row(feature, state, why=None, link=None, note=None):
            return {"feature": feature, "state": state, "why": why, "link": link, "note": note}
        c = self.prof["companions"]
        dev = self.prof.get("device_id")
        dev_url = f"/config/devices/device/{dev}" if dev else None
        out = [row("controls", "yes" if any(self.buttons().values()) else "no")]
        mine = self._mine(lk) and self.check_link(lk) is None
        cam = self._cam()
        if mine:
            out.append(row("map", "yes", note="map_other" if self._map_other(lk) else None))
            out.append(row("live", "yes") if self.vs.link_on() else row("live", "step", "live_off", rh.IMPORT_LINK))
            out.append(row("runs", "yes", note="json_camera_hint" if lk.get("format") != "valetudo" and c.get("json_camera")
                           else None))
        elif c.get("camera") and (not cam or vi.calibration_empty(cam)):
            out += [row(f, "step", "map_not_ready", dev_url) for f in ("map", "live", "runs")]
        elif c.get("camera"):
            out += [row(f, "step", "import_map", rh.IMPORT_LINK) for f in ("map", "live", "runs")]
        else:
            out += [row("map", "no", "no_map_in_ha"), row("live", "no", "no_position_in_ha"),
                    row("runs", "no", "no_map_in_ha")]
        ran = any(r.get("via") == self.kind and r.get("stops") for r in self.vs.data.get("runs") or [])
        out.append(row("find", "yes") if ran else row("find", "step", "first_run"))
        out += [row("wifi_stop", "no", "no_wifi_in_ha"), row("wifi_moving", "no", "no_wifi_in_ha")]
        return out

    def _map_other(self, lk: dict) -> bool:
        """A saved map other than the one imported (advisory until the owner's robot shows its id stays put, plan
        §3.6): counted once a day. An unsaved map gets a new id every run, so it is never said."""
        a, cam = self._vac(), self._cam()
        if not (a.get("has_saved_map") is True and lk.get("robot_map_id")):
            return False
        mid = cam.get("saved_map_id") or cam.get("map_id")
        if mid is None or str(mid) == str(lk["robot_map_id"]):
            return False
        self.count_daily("dreame_map_other")
        return True

    def notes(self) -> list[dict[str, Any]]:
        """patrol: it goes to each spot of a run in its camera patrol, which may speak (the card warns before a run)."""
        return [{"code": "cloud", "s": self.refresh_s}, {"code": "schedules", "s": None},
                *([{"code": "patrol", "s": None}] if self.patrols() else [])]

    # ── a room location run's go-to in its camera patrol (the owner, 2026-12-15: his P10 spoke at volume 0) ──

    def patrols(self) -> bool:
        """It goes to a spot in its camera patrol: Tasshack's go-to cruises to it where the robot can cruise (the vacuum's
        capabilities list "cruising"; dreame/types.py), else it cleans a small square there. The patrol's own spoken
        message ignores the robot's volume. No I/O."""
        caps = self._vac().get("capabilities")
        return isinstance(caps, (list, tuple)) and "cruising" in caps

    def patrol_voice(self) -> bool | None:
        """Its camera's spoken message on (its switch, robot_ha._companions voice_prompt), off, or None: no such switch
        readable. Never changed here: the card offers to turn it off, and only a press does. No I/O."""
        eid = self.prof["companions"].get("voice_prompt")
        st = self.hass.states.get(eid) if eid else None
        return None if st is None or st.state not in ("on", "off") else st.state == "on"

    def describe(self, lk: dict | None) -> dict[str, Any]:
        return {**super().describe(lk), "setup": self.map_state(lk)}


# Mapping refused by the field rule: the same codes as a room location run (vacuum_run.START_REFUSED), said for mapping.
MAPPING_REFUSED = {
    "robot_busy": "The robovac is busy (cleaning, paused or on its way home): let it finish or dock it first",
    "not_charging": "Mapping needs the robovac charging on its dock, so it is never left flat away from it: check that "
                    "the dock has power and the robovac sits on it",
    "battery_low_run": f"Mapping needs the robovac at {vr.RUN_MIN_BATTERY} % or more: let it charge first",
}


def _mapping(a: dict) -> bool:
    """A mapping run going, by the vacuum's attributes: its status fast_mapping, or its own `mapping` attribute."""
    return str(a.get("status") or "").strip().lower() == "fast_mapping" or a.get("mapping") is True


def _map_id(cam: dict) -> str | None:
    """The map its live camera shows: its saved map's id, else its map's (vacuum_import.parse_calibrated_camera's)."""
    mid = cam.get("saved_map_id") or cam.get("map_id")
    return str(mid)[:40] if isinstance(mid, (int, str)) and not isinstance(mid, bool) and str(mid) else None


def _int(v: Any) -> int | None:
    s = str(v).strip()
    return int(s) if s.isdigit() else None


def anchor_link(lk: dict, now: dict | None, map_id: str | None, at: str) -> dict | None:
    """The link lined up from the robot's dock (anchor_on_dock), pure: a new map's frame turned and moved so its dock
    lands on the link's. With the link's dock pose (x_o, y_o, a_o) and the dock now (x_n, y_n, a_n), both in the
    robot's units, turn = a_o - a_n (degrees, counter-clockwise for positive) and A(p) = R(turn)(p - d_n) + d_o; the
    new to_m is the old one after A. The sign was checked on the owner's data (2026-11-30): with a_o - a_n = 89 deg all
    8 of the robot's room centres came within 0.29 m (median; 0.42 m at most) of a careful fit, the other sign 19.5 m
    off. None when the dock is the same (within vacuum_run.DOCK_MOVED_M through to_m and ANCHOR_TURN_DEG), or either
    pose has no heading. The new link keeps the link's world dock, floor, PadSpan map, read, vacuum, kept rooms and
    switch; its footprint and robot rooms are taken again (frame_check), its robot map the one shown now; what it
    replaced is kept (before_anchor) so it can be undone."""
    was, to_m = lk.get("dock_pose"), lk.get("to_m")
    if not (isinstance(now, dict) and isinstance(was, dict) and isinstance(to_m, list) and len(to_m) == 6):
        return None
    try:
        xo, yo, xn, yn = float(was["x"]), float(was["y"]), float(now["x"]), float(now["y"])
        ao, an = float(was["a"]), float(now["a"])
        a, b, c0, d, e, f = (float(v) for v in to_m)
    except (KeyError, TypeError, ValueError):
        return None
    turn = (ao - an + 180.0) % 360.0 - 180.0
    if math.dist((xo, yo), (xn, yn)) * math.sqrt(abs(a * e - b * d)) <= vr.DOCK_MOVED_M and abs(turn) <= ANCHOR_TURN_DEG:
        return None
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    tx, ty = xo - (c * xn - s * yn), yo - (s * xn + c * yn)
    out = {k: lk[k] for k in ("enabled", "map_id", "floor_id", "read", "ref", "format", "vacuum_entity", "kept_rooms",
                              "dock") if k in lk}
    out.update({"to_m": [a * c + b * s, b * c - a * s, a * tx + b * ty + c0, d * c + e * s, e * c - d * s, d * tx + e * ty + f],
                "dock_pose": {"x": xn, "y": yn, "a": an}, "footprint": None, "robot_rooms": None, "robot_map_id": map_id,
                "anchored": {"at": at, "turn_deg": round(turn, 1), "from_robot_map_id": lk.get("robot_map_id")},
                "before_anchor": {k: lk.get(k) for k in BEFORE_ANCHOR}})
    return out


_COPY = re.compile(r"^\s*(.+?):\s*Map\s*(\d+)\s*\((.*)\)\s*$")


def _copy_date(text: str) -> str | None:
    """A recovery copy's date as "YYYY-MM-DD HH:MM" (Tasshack's picture keys say "11/30/26 17:55:34")."""
    for fmt in ("%m/%d/%y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text.strip(), fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return text.strip()[:20] or None


def backup_now(rec: dict, copies: list[dict]) -> dict:
    """The backup as the card says it: the link's record, or the robot's newest copy made by a backup (its kind says
    Backup) where that is newer than the record or the record still waits for its copy (backup_map's pending). Dates
    are the copies' own "YYYY-MM-DD HH:MM", so they compare as text."""
    made = [c for c in copies or [] if "backup" in str(c.get("type") or "").lower() and c.get("date")]
    if not made:
        return rec
    top = max(made, key=lambda c: str(c["date"]))
    if rec.get("pending") or str(top["date"]) > str(rec.get("at") or ""):
        return {"at": top["date"], "map_id": rec.get("map_id"), "index": top.get("index"), "type": top.get("type")}
    return rec


def recovery_copies(attrs: Any) -> list[dict]:
    """The copies the robot holds of a saved map, from its camera's recovery_map_picture (Tasshack's camera.py:
    "<date>: Map<n> (<kind>)" to its proxy address, whose index=<n> is what vacuum_restore_map takes): [{index, date,
    type}], newest first. The index is the address's (else the key's n), never a place in recovery_map_list, which
    lists them newest first (the owner's: Map2, the edited map of 17:55, then Map1, the original of 17:44)."""
    pics = attrs.get("recovery_map_picture") if isinstance(attrs, dict) else None
    out = []
    for key, url in (pics.items() if isinstance(pics, dict) else []):
        m = _COPY.match(str(key))
        n = re.search(r"[?&]index=(\d+)", str(url or ""))
        idx = int(n.group(1)) if n else int(m.group(2)) if m else None
        if idx is None:
            continue
        out.append({"index": idx, "date": _copy_date(m.group(1)) if m else None,
                    "type": (m.group(3).strip()[:40] or None) if m else None})
    out.sort(key=lambda c: (c["date"] or "", c["index"]), reverse=True)
    return out


def floor_verdict(lk: dict, png: bytes | None, attrs: dict, rooms_flat: dict) -> tuple[str, dict | None]:
    """frame_check's floor part, pure, for the executor, on a link of its live camera (millimetres): ("same" |
    "moved" | "unknown", the footprint to keep or None). The floor reached now against the link's footprint; with
    none, against the floor's rooms through to_m, and then the footprint to keep."""
    got = vi.reached_floor(png, attrs) if png else None
    if not got:
        return "unknown", None
    pts, per_m = got
    sample = pts[::max(1, math.ceil(len(pts) / FRAME_SAMPLES))]
    fp = lk.get("footprint")
    if isinstance(fp, dict):
        share = vi.footprint_share(sample, fp)
        if share is None:
            return "unknown", None
        return ("same" if share >= FRAME_KEEP else "moved"), None
    from .subzones import depth_m  # noqa: PLC0415
    floor = str(lk.get("floor_id") or "")
    rooms = [g for g in (rooms_flat or {}).values()
             if isinstance(g, dict) and str(g.get("floor_id") or "") == floor and (g.get("points_m") or g.get("type") == "circle")]
    to_m = lk.get("to_m")
    if not rooms or not isinstance(to_m, list) or len(to_m) != 6:
        return "unknown", None
    near = 0
    for x, y in sample:
        wx, wy = vi._apply(to_m, x, y)
        for g in rooms:
            try:
                if depth_m(g, wx, wy) >= -FRAME_ROOM_GROW_M:
                    near += 1
                    break
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
    if near / len(sample) < FRAME_ROOMS_MIN:
        return "moved", None
    return "same", vi.footprint_of(pts, per_m)


def json_rooms(vmap: dict, ids: dict[str, str], cm: bool) -> tuple[list[dict], float] | None:
    """Its rooms' floor from its "Map data" camera's ValetudoMap (dreame/map.py:6834-7360): each segment layer's pixels
    (metaData.segmentId) as points in the link's units, centimetres on a link of that camera, else its millimetres;
    and the floor a pixel stands for, in m². Only the rooms in ids ({id: name}, its rooms now); None for none."""
    try:
        ps = float(vmap.get("pixelSize") or 5)
    except (TypeError, ValueError):
        return None
    out = {}
    for lay in vmap.get("layers") or []:
        sid = str((lay.get("metaData") or {}).get("segmentId")) if isinstance(lay, dict) else None
        if not sid or lay.get("type") != "segment" or sid not in ids:
            continue
        pts = [((x + 0.5) * ps, (y + 0.5) * ps) for x, y in vi._layer_pixels(lay)]
        out[sid] = pts if cm else [to_mm(x, y) for x, y in pts]
    if not out:
        return None
    return [{"id": k, "name": n, "points": out.get(k, [])} for k, n in ids.items()], (ps / 100) ** 2


def box_rooms(png: bytes, attrs: dict, ids: dict[str, str], cm: bool) -> tuple[list[dict], float] | None:
    """Its rooms' floor from its live map: the floor it drew (vacuum_import.reached_floor) shared out by its rooms'
    boxes (the camera's rooms: x0, y0, x1, y1, their only outline in its attributes, camera.py:1200-1257), a point in
    more than one box going to the room whose centre is nearest; in the link's units (as json_rooms), each point about
    FOOT_SAMPLE_M square of floor. None when the picture or its rooms say nothing. Pure, for the executor."""
    got = vi.reached_floor(png, attrs) if png else None
    raw = attrs.get("rooms") if isinstance(attrs, dict) else None
    if not got or not isinstance(raw, dict):
        return None
    centres = vi.room_centres(attrs) or {}
    boxes = []
    for k, r in raw.items():
        try:
            x0, y0, x1, y1 = (float(r[c]) for c in ("x0", "y0", "x1", "y1"))
        except (KeyError, TypeError, ValueError):
            continue
        if str(k) in ids and str(k) in centres:
            boxes.append((str(k), min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1), *centres[str(k)]))
    if not boxes:
        return None
    by: dict[str, list] = {b[0]: [] for b in boxes}
    for x, y in got[0]:
        inn = [b for b in boxes if b[1] <= x <= b[3] and b[2] <= y <= b[4]]
        if inn:
            b = inn[0] if len(inn) == 1 else min(inn, key=lambda b: (x - b[5]) ** 2 + (y - b[6]) ** 2)
            by[b[0]].append(to_cm(x, y) if cm else (x, y))
    return [{"id": k, "name": n, "points": by.get(k, [])} for k, n in ids.items()], vi.FOOT_SAMPLE_M ** 2
