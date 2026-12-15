"""The robot vacuum's card on the Atlas: its two open commands (ws_robot_atlas.py; robot_driver_plan §14, §16; robot
contracts §4.9, §4.10, §7, §12.2, §20 and §24).

What matters most: a preset starts only with the screen's confirm, only from the robot's dock, charging, with 40 % or
more, and a group cleaned as zones only on the map frame the link was made in; anyone may press, nothing here is an
administrator's, and every refusal is one of the codes the card words.

Two robots: the fake Valetudo of test_vacuum_run, answering also what the card reads and sends (ValetudoAtlas), and a
robot through Home Assistant that cleans its own rooms and zones as the Dreame family's driver does (ZoneDriver, a fake
of the interface: the Dreame driver itself is its own package), linked through the owner's P10 fit.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import quiet_errors as Q
from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_atlas as wra
from custom_components.padspan_ha import ws_vacuum as wsv
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from custom_components.padspan_ha.util import AddressRefused
from tests.robot_fakes import FakeHaVacuum, VacuumEntityFeature as VF
from tests.test_robot_ha import CTX, _ha, _wsc
from tests.test_robot_presets import P10, ROOMS, _inside
from tests.test_vacuum_run import _Valetudo, _house_with, _rect

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
FIX = Path(__file__).resolve().parent / "fixtures" / "robot"
CAPS_ALL = ["BasicControlCapability", "GoToLocationCapability", "MapSegmentationCapability", "ZoneCleaningCapability"]
# The Valetudo house (test_vacuum_run._house) as PadSpan's rooms: its link is the map's cm, so world m = cm / 100.
REST_ROOMS = {"Kitchen": {"type": "poly", "points_m": [[0, 0], [4, 0], [4, 4.05], [0, 4.05]], "floor_id": "main"},
              "Hall": {"type": "poly", "points_m": [[4, 0], [8, 0], [8, 4.05], [4, 4.05]], "floor_id": "main"},
              "Pantry": {"type": "poly", "points_m": [[1, 4.1], [2.2, 4.1], [2.2, 5.1], [1, 5.1]], "floor_id": "main"}}
KH = {"id": "p_1a2b3c", "name": "Kitchen + hall", "rooms": ["Kitchen", "Hall"]}
# The Valetudo house's own rooms as the card's room buttons (2026-12-03), sorted by name: its map's segments.
REST_ROOM_BUTTONS = [{"id": f"room:s::{i}:{n}:{n}", "name": n, "rooms": 1, "room": True}
                     for i, n in (("3", "Closet"), ("2", "Hall"), ("1", "Kitchen"), ("4", "Pantry"))]


class ValetudoAtlas(_Valetudo):
    """test_vacuum_run's fake Valetudo, also answering what the Atlas card reads and sends (Valetudo 2026.10.0): the
    capability list (CapabilitiesRouter.js: type names), MapSegmentationCapability's list (ValetudoMapSegment) and its
    PUT, ZoneCleaningCapability's PUT. status and flag: its StatusStateAttribute and BatteryStateAttribute (on its dock,
    charging, by default)."""

    def __init__(self, *a, caps=CAPS_ALL, status="docked", flag="charging", **kw):
        super().__init__(*a, **kw)
        self.caps, self.status, self.flag = list(caps), status, flag

    async def call(self, hass, base, method, path, body=None, auth=None):
        if path == vr.CAPS_PATH:
            self.log.append((method, path, body))
            return list(self.caps)
        if path in (vr.SEGMENT_PATH, vr.ZONE_PATH):
            self.log.append((method, path, body))
            return vr.segments_of(self.vmap) if method == "GET" else None
        if path == vr.ATTRS_PATH and self.status is not None:
            self.log.append((method, path, body))
            bat = self.battery(self) if callable(self.battery) else self.battery
            return [{"__class": "StatusStateAttribute", "value": self.status, "flag": "none"},
                    {"__class": "BatteryStateAttribute", "level": bat, "flag": self.flag}]
        return await super().call(hass, base, method, path, body, auth)


class ZoneDriver(rh.HaVacuumDriver):
    """A robot through Home Assistant that cleans its own rooms and zones, as the Dreame family's driver does (contracts
    §3.2, §18.8): dreame_vacuum.vacuum_clean_segment {segments: [int]} and dreame_vacuum.vacuum_clean_zone {zone:
    [[x1, y1, x2, y2]], repeats: 1} (Tasshack's services.yaml:34-60, vacuum.py:234-242), its rooms the vacuum's `rooms`
    attribute (none on a map not saved, the owner's P10 today), its dock now the `charger` attribute (mm)."""

    frames = ("attrs",)

    @classmethod
    def kind_of(cls, prof):
        return "dreame"

    @classmethod
    def tier_of(cls, prof):
        return "runs"

    def can_rooms(self):
        return True

    def can_zones(self):
        return True

    def _attrs(self):
        return getattr(self._st(), "attributes", None) or {}

    async def segments(self, vmap=None):
        rooms = self._attrs().get("rooms")
        return [{"id": str(k), "name": str(v)} for k, v in rooms.items()] if isinstance(rooms, dict) else None

    async def clean_rooms(self, segment_ids, *, context=None):
        await self._service("dreame_vacuum", "vacuum_clean_segment", {"segments": [int(i) for i in segment_ids]},
                            context=context)

    async def clean_zones(self, rects, *, context=None):
        await self._service("dreame_vacuum", "vacuum_clean_zone", {"zone": rects, "repeats": 1}, context=context)

    async def map_changed(self, lk, vmap):
        return vr.dock_check(lk, self._attrs().get("charger"))


def _counted(monkeypatch) -> list:
    got: list = []
    monkeypatch.setattr(T, "bump", lambda hass, ev, n=1: got.append(ev) or True)
    return got


def _rest(monkeypatch, *, presets=(KH,), **robot):
    rob = ValetudoAtlas(**robot)
    h, vs, _cal, _ = _house_with(monkeypatch, rob)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: REST_ROOMS)
    vs.data["robot"]["presets"] = [dict(p) for p in presets]
    return h, vs, rob


def _p10(monkeypatch, *, rooms=None, docked=True, battery=96, activity="docked", charger=(0, 0),
         features=VF.START | VF.PAUSE | VF.RETURN_HOME | VF.STATE, presets=None):
    """The owner's P10 through Home Assistant, linked through its proven fit onto a floor of PadSpan's rooms; its map not
    saved (no rooms of its own) unless `rooms`; its dock at its own map's origin."""
    h, vs, reg, rob = _ha(monkeypatch)
    monkeypatch.setattr(rh, "driver_class", lambda platform: ZoneDriver if platform == "dreame_vacuum" else rh.HaVacuumDriver)
    attrs = {"docked": docked, "charger": {"x": charger[0], "y": charger[1]} if charger else None,
             **({"rooms": rooms} if rooms else {})}
    FakeHaVacuum(h, reg, "vacuum.mova_p10", name="MOVA P10 Pro Ultra", platform="dreame_vacuum",
                 device_id="5f0c1d2e", manufacturer="Dreame", battery=battery, activity=activity, features=features,
                 attributes=attrs)
    for svc in ("vacuum_clean_segment", "vacuum_clean_zone"):
        h.services.handlers[("dreame_vacuum", svc)] = lambda data: None
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: ROOMS)
    vs.data["robot"]["entity"] = "vacuum.mova_p10"
    vs.data["link"] = {"enabled": True, "map_id": "m_p10", "floor_id": "main", "read": "camera_attrs",
                       "ref": "camera.mova_p10_map", "format": "attrs", "to_m": list(P10),
                       "dock": {"x_m": 7.12, "y_m": -6.27}}
    vs.data["robot"]["presets"] = presets if presets is not None else [
        {"id": "p_000001", "name": "Hall + den", "rooms": ["Hall", "Den"]},
        {"id": "p_000002", "name": "Hall", "rooms": ["Hall"]}]
    return h, vs, rob


def _read(h):
    return asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h)).result


def _clean(h, **msg):
    return asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, **msg))


def _sent(rob, path=None):
    return [(m, p, b) for m, p, b in rob.log if m != "GET" and (path is None or p == path)]


def _ha_calls(h, domain=None):
    return [c for c in h.services.calls if domain is None or c["domain"] == domain]


# ── open to anyone, behind the add-on ───────────────────────────────────────

def _body(src: str, fn) -> str:
    i = src.index(f"async def {fn.__name__}(")
    j = src.find("\n@websocket_api.websocket_command", i)
    return src[i:j if j > 0 else len(src)]


def test_the_gate_comes_first_and_no_command_here_is_an_administrators():
    src = (CC / "ws_robot_atlas.py").read_text(encoding="utf-8")
    for fn in (wra.ws_robot_vacuum_atlas, wra.ws_robot_vacuum_clean):
        b = re.sub(r'""".*?"""\n', "", _body(src, fn), count=1, flags=re.S)
        assert b.split("\n")[1].strip() == "if _refused(hass, connection, msg):", fn.__name__
    assert "require_admin" not in src and "robot_call(" not in src and "async_add_point" not in src
    assert wra.WS_COMMANDS == (wra.ws_robot_vacuum_atlas, wra.ws_robot_vacuum_clean)
    assert "from .ws_robot_atlas import WS_COMMANDS" in (CC / "websocket.py").read_text(encoding="utf-8")


def test_without_the_add_on_both_say_what_brings_it_back(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    monkeypatch.setattr(vi, "licensed", lambda hass: False)
    for fn, msg in ((wra.ws_robot_vacuum_atlas, {}), (wra.ws_robot_vacuum_clean, {"action": "preset",
                                                                                   "preset_id": "full", "confirm": True})):
        conn = asyncio.run(_wsc(fn, h, **msg))
        assert conn.error == (vi.ADDON_CODE, vi.ADDON_MESSAGE)
    assert rob.log == []


def test_no_robot_hides_the_card_and_presses_nothing(monkeypatch):
    h, vs, reg, rob = _ha(monkeypatch)
    assert _read(h) == {"shown": False, "why": "no_robot"}
    assert _clean(h, action="preset", preset_id="full", confirm=True).error[0] == "no_robot" and rob.log == []


# ── what the card shows ─────────────────────────────────────────────────────

def test_a_docked_robot_offers_full_house_then_each_preset(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    r = _read(h)
    assert r["shown"] and r["kind"] == "valetudo_rest" and r["poll_s"] == 5 and r["run"] is None
    assert r["state"] == {"status": "docked", "battery": 87, "charging": True}
    assert r["presets"] == [{"id": "full"}, *REST_ROOM_BUTTONS, {"id": "p_1a2b3c", "name": "Kitchen + hall", "rooms": 2}]
    assert r["can"] == {"start": True, "rooms": True, "pause": False, "home": False}
    assert _sent(rob) == []                                     # reading sends nothing


@pytest.mark.parametrize("status, can", [
    ("cleaning", {"start": False, "rooms": False, "pause": True, "home": True}),
    ("moving", {"start": False, "rooms": False, "pause": True, "home": True}),
    ("paused", {"start": False, "rooms": False, "pause": False, "home": True}),
    ("returning", {"start": False, "rooms": False, "pause": False, "home": False}),
    ("idle", {"start": True, "rooms": True, "pause": False, "home": False}),
])
def test_what_may_be_pressed_follows_the_robots_status(monkeypatch, status, can):
    h, vs, rob = _rest(monkeypatch, status=status, flag="discharging")
    assert _read(h)["can"] == can


def test_a_robot_with_no_room_presets_offers_full_house_and_its_rooms(monkeypatch):
    # No preset saved: Full house and its rooms; no linked floor: no group (a group is PadSpan's rooms on the robot's
    # floor), its own rooms still.
    h, vs, rob = _rest(monkeypatch, presets=())
    assert _read(h)["presets"] == [{"id": "full"}, *REST_ROOM_BUTTONS] and _read(h)["can"]["rooms"] is True
    h, vs, rob = _rest(monkeypatch)
    vs.data["link"] = None
    vs.data["robot"]["url"] = "http://192.168.1.50"
    assert _read(h)["presets"] == [{"id": "full"}, *REST_ROOM_BUTTONS]
    # Neither its own rooms nor a link: Full house alone, and no room may be pressed.
    h, vs, rob = _rest(monkeypatch, caps=["BasicControlCapability", "ZoneCleaningCapability"])
    vs.data["link"] = None
    vs.data["robot"]["url"] = "http://192.168.1.50"
    assert _read(h)["presets"] == [{"id": "full"}] and _read(h)["can"]["rooms"] is False
    # A robot through Home Assistant with no room cleaning of its own (the card tier): Full house alone.
    h, vs, reg, _ = _ha(monkeypatch)
    FakeHaVacuum(h, reg)
    vs.data["robot"].update(entity="vacuum.roomba", presets=[KH])
    r = _read(h)
    assert r["kind"] == "ha_vacuum" and r["presets"] == [{"id": "full"}] and r["can"]["start"] is True


def test_the_read_is_kept_two_seconds_so_screens_cost_one_robot_read(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    clock = [100.0]
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    reads = lambda: sum(1 for _m, p, _b in rob.log if p == vr.ATTRS_PATH)
    _read(h)
    _read(h)
    assert reads() == 1
    clock[0] += wra.STATE_TTL_S
    _read(h)
    assert reads() == 2
    # A press drops it: the answer after a press is the robot as it is now.
    _clean(h, action="pause")
    assert reads() > 2


def test_the_capabilities_are_read_once_an_hour(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(vr, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    caps = lambda: sum(1 for _m, p, _b in rob.log if p == vr.CAPS_PATH)
    for _ in range(3):
        clock[0] += wra.STATE_TTL_S
        _read(h)
    assert caps() == 1
    clock[0] += vr.CAPS_TTL_S
    _read(h)
    assert caps() == 2


def test_a_robot_that_cannot_be_read_hides_the_card(monkeypatch):
    h, vs, rob = _rest(monkeypatch)

    async def gone(*a, **kw):
        raise AddressRefused("PadSpan does not fetch from that address")
    monkeypatch.setattr(vr, "robot_call", gone)
    assert _read(h) == {"shown": False, "why": "unreadable"}
    # Home Assistant says the robot is unavailable: not ready; one gone quiet while it should be moving: unreadable.
    h, vs, rob = _p10(monkeypatch)
    h.states.set("vacuum.mova_p10", "unavailable", {})
    assert _read(h) == {"shown": False, "why": "not_ready"}
    h, vs, rob = _p10(monkeypatch)

    async def silent(self):
        raise vr.RobotError("robot_silent", "The robovac has sent nothing new for 3 minutes")
    monkeypatch.setattr(ZoneDriver, "state", silent)
    assert _read(h) == {"shown": False, "why": "unreadable"}
    assert _clean(h, action="preset", preset_id="full", confirm=True).error[0] == "robot_silent"


def test_anything_else_that_breaks_hides_the_card_and_is_counted(monkeypatch):
    h, vs, rob = _rest(monkeypatch)

    async def broken(*a, **kw):
        raise KeyError("x")
    monkeypatch.setattr(vr, "robot_call", broken)
    before = Q.COUNTS["ws_robot_atlas:read"]
    assert _read(h) == {"shown": False, "why": "unreadable"} and Q.COUNTS["ws_robot_atlas:read"] == before + 1
    before = Q.COUNTS["ws_robot_atlas:act"]
    conn = _clean(h, action="preset", preset_id="full", confirm=True)
    assert conn.error[0] == "refused" and Q.COUNTS["ws_robot_atlas:act"] == before + 1


# ── starting a preset ───────────────────────────────────────────────────────

def test_a_start_needs_the_screens_confirm(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    got = _counted(monkeypatch)
    for msg in ({}, {"confirm": False}):
        conn = _clean(h, action="preset", preset_id="full", **msg)
        assert conn.error[0] == "not_confirmed"
    assert _sent(rob) == [] and got.count("robot_atlas:refused") == 2 and "robot_atlas:started_full" not in got


def test_full_house_is_the_robots_own_start(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    got = _counted(monkeypatch)
    conn = _clean(h, action="preset", preset_id="full", confirm=True)
    assert conn.error is None and conn.result["ok"] is True and conn.result["shown"] is True
    assert _sent(rob) == [("PUT", vr.CONTROL_PATH, {"action": "start"})]
    assert got.count("robot_atlas:started_full") == 1 and "robot_atlas:refused" not in got


@pytest.mark.parametrize("robot, code", [
    ({"battery": 39}, "battery_low_run"),
    ({"status": "idle", "flag": "discharging"}, "not_charging"),       # stopped away from its dock
    ({"status": "cleaning", "flag": "discharging"}, "robot_busy"),
    ({"status": "paused", "flag": "discharging"}, "robot_busy"),
])
def test_a_start_is_refused_off_a_powered_dock_or_under_40_percent(monkeypatch, robot, code):
    # The field rule (plan §13): the owner's P10 mapped from an unpowered dock at 33 % and died away from any charger.
    for pid in ("full", "p_1a2b3c"):
        h, vs, rob = _rest(monkeypatch, **robot)
        conn = _clean(h, action="preset", preset_id=pid, confirm=True)
        assert conn.error[0] == code and _sent(rob) == [], (pid, code)
    h, vs, rob = _rest(monkeypatch, battery=40)
    assert _clean(h, action="preset", preset_id="full", confirm=True).error is None


def test_a_preset_gone_or_unknown_is_said(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    for pid in ("p_ffffff", "", "kitchen"):
        assert _clean(h, action="preset", preset_id=pid, confirm=True).error[0] == "no_preset"
    vs.data["robot"]["presets"] = [{**KH, "rooms": ["Kitchen", "Larder"]}]          # a room renamed since
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error[0] == "preset_stale"
    assert _sent(rob) == []


def test_a_valetudo_robot_cleans_its_own_rooms_when_padspans_have_them(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    got = _counted(monkeypatch)
    conn = _clean(h, action="preset", preset_id=KH["id"], confirm=True)
    assert conn.error is None
    assert _sent(rob) == [("PUT", vr.SEGMENT_PATH, {"action": "start_segment_action", "segment_ids": ["1", "2"],
                                                    "iterations": 1, "customOrder": True})]
    assert got.count("robot_atlas:started_group") == 1 and "robot_atlas:started_zones" not in got
    # Its own rooms are frame-free: the map is not read for them.
    assert not [p for m, p, b in rob.log if p == vr.MAP_PATH]


def test_a_preset_of_the_robots_own_rooms_is_sent_as_it_is(monkeypatch):
    own = {"id": "p_00aa01", "name": "Kitchen + pantry", "segments": [{"id": "1", "name": "Kitchen"},
                                                                     {"id": "4", "name": "Pantry"}]}
    h, vs, rob = _rest(monkeypatch, presets=(own,))
    assert _read(h)["presets"][-1] == {"id": "p_00aa01", "name": "Kitchen + pantry", "rooms": 2}
    assert _clean(h, action="preset", preset_id=own["id"], confirm=True).error is None
    assert _sent(rob) == [("PUT", vr.SEGMENT_PATH, {"action": "start_segment_action", "segment_ids": ["1", "4"],
                                                    "iterations": 1, "customOrder": True})]
    # A room the robot no longer has (its map made again): nothing is sent.
    vs.data["robot"]["presets"] = [{**own, "segments": [{"id": "1", "name": "Kitchen"}, {"id": "9", "name": "Den"}]}]
    assert _clean(h, action="preset", preset_id=own["id"], confirm=True).error[0] == "preset_stale"
    # A robot that cleans none of its own rooms: the preset is not offered, and refused if pressed (its rooms are
    # PadSpan's on its floor, as zones).
    h, vs, rob = _rest(monkeypatch, presets=(own,), caps=["BasicControlCapability", "ZoneCleaningCapability"])
    assert _clean(h, action="preset", preset_id=own["id"], confirm=True).error[0] == "not_supported"
    assert [p["id"] for p in _read(h)["presets"]] == ["full", "room:z:Hall", "room:z:Kitchen", "room:z:Pantry"]
    assert _sent(rob) == []


def _rooms_now(rob, *segs):
    """The fake robot's rooms made these (id, name, (x0, y0, x1, y1) in its pixels); its walls, floor and dock stay."""
    rob.vmap["layers"] = [lay for lay in rob.vmap["layers"] if lay["type"] != "segment"] + [
        {"type": "segment", "metaData": {"segmentId": sid, "name": name}, "compressedPixels": _rect(*r)}
        for sid, name, r in segs]


KITCHEN_R, HALL_R, PANTRY_R = (1, 1, 79, 80), (81, 1, 160, 80), (20, 82, 43, 101)


def _saved_from_card(h, name, ids):
    """A group of the robot's own rooms saved as the card's editor saves it now (views/robovac_works.js presetsPart):
    each room's id, name and floor from the status it read (brief 2026-12-05 item 7)."""
    seg = {s["id"]: s for s in asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h, rooms=True)).result["segments"]}
    sent = [{"name": name, "segments": [{"id": i, "name": seg[i]["name"], "area": seg[i]["area"]} for i in ids]}]
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_set, h, presets=sent)).error is None
    return h.data[DOMAIN][vi.DATA_VACUUM].data["robot"]["presets"][0]


@pytest.mark.parametrize("now", [
    # An unnamed room split (Valetudo keeps its id on one part): the same "Room 1", half its floor.
    (("1", "", (1, 1, 39, 80)), ("5", "", (40, 1, 79, 80)), ("2", "Hall", HALL_R), ("4", "Pantry", PANTRY_R)),
    # Joined with the Hall: the same "Room 1", twice its floor.
    (("1", "", (1, 1, 160, 80)), ("4", "Pantry", PANTRY_R)),
    # A new map numbering its rooms the same: room 1 is the Pantry now, unnamed as before.
    (("1", "", PANTRY_R), ("2", "Hall", HALL_R), ("4", "", KITCHEN_R)),
    # The named Pantry split: Valetudo drops its name, its floor shrinks.
    (("1", "", KITCHEN_R), ("2", "Hall", HALL_R), ("4", "", (20, 82, 31, 101)), ("6", "", (32, 82, 43, 101))),
])
def test_a_saved_group_of_its_rooms_is_refused_once_one_is_another_room(monkeypatch, now):
    """Brief 2026-12-05 item 7: an id alone never said a saved room is still that room (Valetudo drops a room's name on a
    split or join; a new map numbers its rooms the same). A group saved from the card holds each room's name and floor;
    its start reads the robot's map and refuses preset_stale, sending nothing, once one is another."""
    h, vs, rob = _rest(monkeypatch, presets=())
    _rooms_now(rob, ("1", "", KITCHEN_R), ("2", "Hall", HALL_R), ("4", "Pantry", PANTRY_R))
    p = _saved_from_card(h, "Kitchen + pantry", ["1", "4"])
    assert p["segments"] == [{"id": "1", "name": "Room 1", "area": 15.8}, {"id": "4", "name": "Pantry", "area": 1.2}]
    # As saved: it cleans, its rooms read from the robot's map (which has their floors).
    rob.log.clear()
    assert _clean(h, action="preset", preset_id=p["id"], confirm=True).error is None
    assert _sent(rob) == [("PUT", vr.SEGMENT_PATH, {"action": "start_segment_action", "segment_ids": ["1", "4"],
                                                    "iterations": 1, "customOrder": True})]
    before = [(m, pa) for m, pa, _b in rob.log][:[m for m, _p, _b in rob.log].index("PUT")]
    assert ("GET", vr.MAP_PATH) in before and ("GET", vr.SEGMENT_PATH) not in before
    _rooms_now(rob, *now)
    rob.log.clear()
    assert _clean(h, action="preset", preset_id=p["id"], confirm=True).error[0] == "preset_stale"
    assert _sent(rob) == []


def test_its_rooms_drifting_a_little_and_a_group_saved_before_clean_as_they_did(monkeypatch):
    """A room's floor changes a little from one clean to the next (furniture, a door): within ROOM_AREA_SHARE it is the
    same room, and so is one renamed on the same floor. A group saved before 2026-12-06 (no floor kept) is held to its ids alone, as it always was, and its start
    reads no map."""
    h, vs, rob = _rest(monkeypatch, presets=())
    _rooms_now(rob, ("1", "", KITCHEN_R), ("2", "Hall", HALL_R), ("4", "Pantry", PANTRY_R))
    p = _saved_from_card(h, "Kitchen", ["1"])
    _rooms_now(rob, ("1", "", (1, 1, 79, 70)), ("2", "Hall", HALL_R), ("4", "Pantry", PANTRY_R))   # 12 % less
    assert _clean(h, action="preset", preset_id=p["id"], confirm=True).error is None
    assert _sent(rob)[-1][2]["segment_ids"] == ["1"]
    # Renamed, its floor the same (the robot's app, Valetudo, or PadSpan's own Name the rooms): still that room.
    q = _saved_from_card(h, "Pantry", ["4"])
    _rooms_now(rob, ("1", "", KITCHEN_R), ("2", "Hall", HALL_R), ("4", "Larder", PANTRY_R))
    assert _clean(h, action="preset", preset_id=q["id"], confirm=True).error is None
    assert _sent(rob)[-1][2]["segment_ids"] == ["4"]
    # Saved before: only an id gone refuses it; a room split under its id still cleans, and no map is read.
    old = {"id": "p_00ab01", "name": "Kitchen", "segments": [{"id": "1", "name": "Room 1"}]}
    vs.data["robot"]["presets"] = [old]
    _rooms_now(rob, ("1", "Den", (1, 1, 39, 80)), ("5", "", (40, 1, 79, 80)))
    rob.log.clear()
    assert _clean(h, action="preset", preset_id=old["id"], confirm=True).error is None
    assert _sent(rob)[-1][2]["segment_ids"] == ["1"] and not [pa for _m, pa, _b in rob.log if pa == vr.MAP_PATH]
    _rooms_now(rob, ("5", "", KITCHEN_R))
    assert _clean(h, action="preset", preset_id=old["id"], confirm=True).error[0] == "preset_stale"


def test_else_zones_from_padspans_rooms_on_the_frame_the_link_was_made_in(monkeypatch):
    h, vs, rob = _rest(monkeypatch, caps=["BasicControlCapability", "ZoneCleaningCapability"])
    got = _counted(monkeypatch)
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error is None
    ((_m, _p, body),) = _sent(rob, vr.ZONE_PATH)
    assert body["action"] == "clean" and body["iterations"] == 1 and len(body["zones"]) == 2
    kitchen = body["zones"][0]["points"]
    assert kitchen["pA"]["x"] == kitchen["pD"]["x"] < kitchen["pB"]["x"] == kitchen["pC"]["x"] <= 400 - 15
    assert kitchen["pA"]["y"] == kitchen["pB"]["y"] < kitchen["pC"]["y"] == kitchen["pD"]["y"]
    # The map was read (its dock where the link has it) before the zones went, and nothing else was sent.
    order = [p for _m, p, _b in rob.log]
    assert vr.MAP_PATH in order and order.index(vr.MAP_PATH) < order.index(vr.ZONE_PATH)
    assert got.count("robot_atlas:started_zones") == 1 and got.count("robot_atlas:started_group") == 1


def test_a_robot_map_made_again_since_the_link_refuses_zones(monkeypatch):
    h, vs, rob = _rest(monkeypatch, caps=["ZoneCleaningCapability"])
    vs.data["link"]["dock"] = {"x_m": 6.5, "y_m": 3.5}                  # 1 m from where its map has the dock now
    got = _counted(monkeypatch)
    conn = _clean(h, action="preset", preset_id=KH["id"], confirm=True)
    assert conn.error[0] == "map_changed" and _sent(rob) == []
    assert got.count("robot_atlas:frame_moved") == 1 and got.count("robot_atlas:refused") == 1
    # A map with no dock at all says the same, in the one word the card has for it.
    vs.data["link"]["dock"] = {"x_m": 7.5, "y_m": 3.5}
    rob.vmap = {**rob.vmap, "entities": []}
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error[0] == "map_changed"


def test_a_link_onto_kept_rooms_has_its_whole_frame_checked_before_zones(monkeypatch):
    # RL's vacuum_run.frame_moved (contracts §23.6), where that package is in: asked after the dock rule passed, with
    # the map the start read; its answer refuses as the dock rule's does.
    h, vs, rob = _rest(monkeypatch, caps=["ZoneCleaningCapability"])
    asked: list = []

    async def frame_moved(hass, lk, vmap=None):
        asked.append((lk["map_id"], isinstance(vmap, dict)))
        return "map_changed" if len(asked) > 1 else None
    monkeypatch.setattr(vr, "frame_moved", frame_moved)
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error is None
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error[0] == "map_changed"
    assert asked == [("m1", True), ("m1", True)] and len(_sent(rob, vr.ZONE_PATH)) == 1
    # Its own rooms need no frame: not asked.
    h, vs, rob = _rest(monkeypatch)
    asked.clear()
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error is None and asked == []


def test_a_valetudo_robot_with_neither_cleans_full_house_only(monkeypatch):
    h, vs, rob = _rest(monkeypatch, caps=["BasicControlCapability"])
    clock = [1.0]
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    _read(h)                                                             # the capabilities read, kept
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error[0] == "not_supported"
    clock[0] += wra.STATE_TTL_S
    assert _read(h)["presets"] == [{"id": "full"}] and _sent(rob) == []


# ── the owner's P10 through Home Assistant ──────────────────────────────────

def test_the_p10_with_an_unsaved_map_cleans_a_group_as_zones_through_its_fit(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    got = _counted(monkeypatch)
    r = _read(h)
    assert r["kind"] == "dreame" and r["can"] == {"start": True, "rooms": True, "pause": False, "home": False}
    # Its rooms, PadSpan's on its floor (2026-12-03), then the groups: "Hall" alone is the Hall button already.
    assert [p for p in r["presets"] if not p.get("room")][1:] == [{"id": "p_000001", "name": "Hall + den", "rooms": 2}]
    conn = _clean(h, action="preset", preset_id="p_000001", confirm=True)
    assert conn.error is None
    (call,) = _ha_calls(h, "dreame_vacuum")
    assert call["service"] == "vacuum_clean_zone" and call["context"] is CTX and call["blocking"] is True
    assert call["data"]["entity_id"] == "vacuum.mova_p10" and call["data"]["repeats"] == 1
    zones = call["data"]["zone"]
    assert len(zones) == 3 and all(isinstance(v, int) for z in zones for v in z)
    assert _inside(zones[0], "Hall") and all(_inside(z, "Den") for z in zones[1:])
    assert got.count("robot_atlas:started_zones") == 1 and rob.log == []


def test_the_p10s_own_rooms_once_named_after_padspans(monkeypatch):
    h, vs, rob = _p10(monkeypatch, rooms={3: "Hall", 5: "Den", 7: "Den"})
    assert _clean(h, action="preset", preset_id="p_000001", confirm=True).error is None
    (call,) = _ha_calls(h, "dreame_vacuum")
    assert call["service"] == "vacuum_clean_segment" and call["data"]["segments"] == [3, 5, 7]


def test_the_p10s_map_remade_in_another_frame_refuses_its_zones(monkeypatch):
    # Plan §16: its map is not saved and is made again each run; so far from the dock, the same way round.
    h, vs, rob = _p10(monkeypatch, charger=(1000, 0))
    conn = _clean(h, action="preset", preset_id="p_000002", confirm=True)
    assert conn.error[0] == "map_changed" and _ha_calls(h, "dreame_vacuum") == []
    h, vs, rob = _p10(monkeypatch, charger=None)
    assert _clean(h, action="preset", preset_id="p_000002", confirm=True).error[0] == "map_changed"


@pytest.mark.parametrize("kw, code", [
    ({"docked": False}, "not_charging"),                     # on a dock that gives it no power: the morning of 11-27
    ({"battery": 39}, "battery_low_run"),
    ({"activity": "cleaning"}, "robot_busy"),
])
def test_the_p10_starts_only_charging_on_its_dock(monkeypatch, kw, code):
    h, vs, rob = _p10(monkeypatch, **kw)
    for pid in ("full", "p_000002"):
        assert _clean(h, action="preset", preset_id=pid, confirm=True).error[0] == code
    assert _ha_calls(h) == []


def test_a_full_battery_on_its_dock_reads_idle_and_starts(monkeypatch):
    # Tasshack's status reads idle once the battery is full on the dock; its `docked` attribute still says so.
    h, vs, rob = _p10(monkeypatch, activity="idle", battery=100)
    assert _clean(h, action="preset", preset_id="full", confirm=True).error is None
    (call,) = _ha_calls(h)
    assert (call["domain"], call["service"], call["context"]) == ("vacuum", "start", CTX)


def test_full_house_needs_its_start_button(monkeypatch):
    h, vs, rob = _p10(monkeypatch, features=VF.PAUSE | VF.RETURN_HOME)
    assert _read(h)["presets"][0] != {"id": "full"}
    assert _clean(h, action="preset", preset_id="full", confirm=True).error[0] == "not_supported"
    assert _ha_calls(h) == []


def test_pause_and_dock_ask_nothing_and_follow_the_status(monkeypatch):
    h, vs, rob = _p10(monkeypatch, activity="cleaning")
    assert _clean(h, action="pause").error is None
    h, vs, rob = _p10(monkeypatch, activity="paused")
    assert _clean(h, action="pause").error[0] == "robot_busy"
    assert _clean(h, action="home").error is None
    assert [(c["service"], c["context"]) for c in _ha_calls(h)] == [("return_to_base", CTX)]
    h, vs, rob = _p10(monkeypatch, activity="docked")
    assert _clean(h, action="home").error[0] == "robot_busy" and _ha_calls(h) == []
    h, vs, rob = _p10(monkeypatch, activity="cleaning", features=VF.START | VF.RETURN_HOME)
    assert _read(h)["can"]["pause"] is False and _clean(h, action="pause").error[0] == "not_supported"


# ── a room location run going ───────────────────────────────────────────────

def _running(h, vs):
    eng = vr.engine(h, vs)
    eng.current = {"spot": 3, "spots": 9, "at_room": "Kitchen"}
    return eng


def test_during_a_run_only_dock_which_ends_it(monkeypatch):
    h, vs, rob = _rest(monkeypatch, status="moving", flag="discharging", battery=74)
    got = _counted(monkeypatch)

    async def go():
        eng = _running(h, vs)
        eng._task = asyncio.get_running_loop().create_future()
        out = {"read": (await _wsc(wra.ws_robot_vacuum_atlas, h)).result}
        for a in ("preset", "pause"):
            out[a] = (await _wsc(wra.ws_robot_vacuum_clean, h, action=a, preset_id="full", confirm=True)).error
        out["home"] = await _wsc(wra.ws_robot_vacuum_clean, h, action="home")
        out["stopped"] = eng._stop.is_set()
        eng._task = None
        return out
    out = asyncio.run(go())
    assert out["read"]["run"] == {"spot": 3, "spots": 9, "at_room": "Kitchen"}
    assert out["read"]["can"] == {"start": False, "rooms": False, "pause": False, "home": True}
    assert out["preset"][0] == "busy" and out["pause"][0] == "busy"
    # Dock ends the run through the engine's own stop; its end sends the robot home, not this command.
    assert out["home"].error is None and out["stopped"] is True and _sent(rob) == []
    assert got.count("robot_atlas:run_stopped") == 1


# ── every room a button (the owner, 2026-12-03: "Card lists every room itself") ──

def _segments_without(rob, sid):
    """The fake Valetudo's map made again without its segment `sid`."""
    rob.vmap = {**rob.vmap, "layers": [lay for lay in rob.vmap["layers"]
                                       if str((lay.get("metaData") or {}).get("segmentId")) != sid]}


def _segments_renumbered(rob, ids):
    """The fake Valetudo's map made again with its segments renumbered ({old id: new id}): its names stay."""
    lays = []
    for lay in rob.vmap["layers"]:
        md = lay.get("metaData") or {}
        sid = str(md.get("segmentId"))
        lays.append({**lay, "metaData": {**md, "segmentId": ids[sid]}} if sid in ids else lay)
    rob.vmap = {**rob.vmap, "layers": lays}


KITCHEN, HALL = "room:s::1:Kitchen:Kitchen", "room:s::2:Hall:Hall"            # the Valetudo house's room buttons' ids


def test_a_room_starts_as_a_saved_group_of_that_room_does(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    got = _counted(monkeypatch)
    # The screen's confirm first, always; nothing is sent without it.
    for msg in ({}, {"confirm": False}):
        assert _clean(h, action="preset", preset_id=KITCHEN, **msg).error[0] == "not_confirmed"
    assert _sent(rob) == []
    conn = _clean(h, action="preset", preset_id=KITCHEN, confirm=True)
    assert conn.error is None and conn.result["ok"] is True and conn.result["shown"] is True
    assert _sent(rob) == [("PUT", vr.SEGMENT_PATH, {"action": "start_segment_action", "segment_ids": ["1"],
                                                    "iterations": 1, "customOrder": True})]
    assert got.count("robot_atlas:started_room") == 1 and "robot_atlas:started_group" not in got
    # Its name for the clean's progress ("Cleaning Kitchen · 42 %"), in memory only: nothing stored.
    assert rp.find(vs, KITCHEN)["name"] == "Kitchen" and rp.find(vs, HALL) is None
    assert vs.data["robot"]["presets"] == [KH]


@pytest.mark.parametrize("robot, code", [({"battery": 39}, "battery_low_run"),
                                         ({"status": "idle", "flag": "discharging"}, "not_charging"),
                                         ({"status": "cleaning", "flag": "discharging"}, "robot_busy")])
def test_a_room_keeps_the_field_rule(monkeypatch, robot, code):
    h, vs, rob = _rest(monkeypatch, **robot)
    assert _clean(h, action="preset", preset_id=HALL, confirm=True).error[0] == code and _sent(rob) == []


def test_a_room_no_longer_the_robots_is_refused_never_another(monkeypatch):
    gone = ("room_gone", "That room is no longer one of the robovac's rooms")
    h, vs, rob = _rest(monkeypatch)
    got = _counted(monkeypatch)
    assert KITCHEN in [p["id"] for p in _read(h)["presets"]]
    _segments_without(rob, "1")                                   # its map made again since the card was drawn
    for pid in (KITCHEN, "room:s::9:Kitchen", "room:", "room:z:Kitchen", "room:1"):
        assert _clean(h, action="preset", preset_id=pid, confirm=True).error == gone, pid
    assert _sent(rob) == [] and "robot_atlas:started_room" not in got
    # The card now shows its rooms as they are.
    assert KITCHEN not in [p["id"] for p in _read(h)["presets"]]
    # Its rooms renumbered (a map made again, rooms split or merged): the Kitchen button's id is now the Hall's room,
    # and pressing it cleans nothing; the Hall, now 1, is a button of its own.
    h, vs, rob = _rest(monkeypatch)
    assert KITCHEN in [p["id"] for p in _read(h)["presets"]]
    _segments_renumbered(rob, {"1": "18", "2": "1"})
    assert _clean(h, action="preset", preset_id=KITCHEN, confirm=True).error == gone and _sent(rob) == []
    assert _clean(h, action="preset", preset_id=HALL, confirm=True).error == gone and _sent(rob) == []
    assert "room:s::1:Hall:Hall" in [p["id"] for p in _read(h)["presets"]]
    # A PadSpan room named as a robot room's id is never that robot room: the kinds have their own ids.
    h, vs, rob = _rest(monkeypatch, caps=["BasicControlCapability", "ZoneCleaningCapability"])
    assert _clean(h, action="preset", preset_id="room:s::1:Kitchen", confirm=True).error == gone
    assert _sent(rob) == []


def test_a_room_as_zones_on_the_frame_the_link_was_made_in(monkeypatch):
    # A Valetudo robot cleaning zones only: its rooms are PadSpan's on its floor, each sent as the zones of that room.
    h, vs, rob = _rest(monkeypatch, caps=["BasicControlCapability", "ZoneCleaningCapability"])
    got = _counted(monkeypatch)
    assert _clean(h, action="preset", preset_id="room:z:Kitchen", confirm=True).error is None
    ((_m, _p, body),) = _sent(rob, vr.ZONE_PATH)
    assert len(body["zones"]) == 1 and body["zones"][0]["points"]["pB"]["x"] <= 400 - 15
    assert got.count("robot_atlas:started_zones") == 1 and got.count("robot_atlas:started_room") == 1
    # The map moved since the link: refused as a group is.
    vs.data["link"]["dock"] = {"x_m": 6.5, "y_m": 3.5}
    assert _clean(h, action="preset", preset_id="room:z:Hall", confirm=True).error[0] == "map_changed"
    assert len(_sent(rob, vr.ZONE_PATH)) == 1


def test_the_p10s_rooms_are_its_floors_rooms_until_its_map_has_its_own(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    r = _read(h)
    assert [(p["id"], p["name"]) for p in r["presets"] if p.get("room")] == [
        ("room:z:Closet", "Closet"), ("room:z:Den", "Den"), ("room:z:Hall", "Hall"), ("room:z:Kitchen", "Kitchen"),
        ("room:z:Nook", "Nook")]
    assert _clean(h, action="preset", preset_id="room:z:Den", confirm=True).error is None
    (call,) = _ha_calls(h, "dreame_vacuum")
    assert call["service"] == "vacuum_clean_zone" and all(_inside(z, "Den") for z in call["data"]["zone"])
    # Its map saved with rooms of its own: each by the PadSpan room it is (the import's match, else the same name), as
    # the card's preset editor names it, else its own name; one with neither is left out.
    h, vs, rob = _p10(monkeypatch, rooms={3: "Hall", 5: "Room 5", 9: "", 7: "Utility"}, presets=[])
    vs.data["link"]["room_match"] = [{"segment_id": "5", "robot_name": "Room 5", "room": "Den"}]
    r = _read(h)
    assert [(p["id"], p.get("name")) for p in r["presets"]] == [
        ("full", None), ("room:s::5:Room%205:Den", "Den"), ("room:s::3:Hall:Hall", "Hall"),
        ("room:s::7:Utility:Utility", "Utility")]
    assert _clean(h, action="preset", preset_id="room:s::5:Room%205:Den", confirm=True).error is None
    (call,) = _ha_calls(h, "dreame_vacuum")
    assert call["service"] == "vacuum_clean_segment" and call["data"]["segments"] == [5]


def test_a_saved_group_of_one_room_is_listed_once_when_it_is_that_room_by_that_name(monkeypatch):
    one_seg = {"id": "p_00aa02", "name": "kitchen ", "segments": [{"id": "1", "name": "Kitchen"}]}
    one_room = {"id": "p_00aa03", "name": "Hall", "rooms": ["Hall"]}
    renamed = {"id": "p_00aa04", "name": "Kids room", "segments": [{"id": "3", "name": "Closet"}]}
    h, vs, rob = _rest(monkeypatch, presets=(KH, one_seg, one_room, renamed))
    r = _read(h)
    # The two of the same name as their room's button are not listed again; "Kids room" for the Closet still is.
    assert r["presets"] == [{"id": "full"}, *REST_ROOM_BUTTONS, {"id": KH["id"], "name": KH["name"], "rooms": 2},
                            {"id": "p_00aa04", "name": "Kids room", "rooms": 1}]
    # Nothing deleted or written: the editor still has all four, and each still starts.
    assert vs.data["robot"]["presets"] == [KH, one_seg, one_room, renamed]
    st = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert [p["id"] for p in st["presets"]["list"]] == [KH["id"], "p_00aa02", "p_00aa03", "p_00aa04"]
    assert _clean(h, action="preset", preset_id=one_room["id"], confirm=True).error is None


def _owners_p10(monkeypatch, selected="Map 1", match=None):
    """The owner's P10 on its real driver (robot_dreame.DreameDriver), its vacuum's `rooms` as his Home Assistant
    shows them (2026-12-03), lined up with a floor of PadSpan's rooms of the same names, and his two presets."""
    from tests.test_robot_dreame import _p10 as dreame_p10
    names = {1: "Laundry", 2: "PowderRoom", 3: "Entry", 4: "Bedroom Bath", 7: "Living Room", 8: "Bedroom",
             9: "Kitchen", 10: "Bedroom Closet"}
    h, vs, dre, _rob = dreame_p10(monkeypatch)
    house = {n: {"type": "poly", "points_m": [[k * 3.0, 0], [k * 3.0 + 3, 0], [k * 3.0 + 3, 3], [k * 3.0, 3]],
                 "floor_id": "main"} for k, n in enumerate(names.values())}
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: house)
    st = h.states.get(dre.eid)
    h.states.set(dre.eid, st.state, {**st.attributes, "selected_map": selected, "rooms": {
        "Map 1": [{"id": k, "name": n, "icon": "mdi:home-outline", "type": 0, "index": 0} for k, n in names.items()]}})
    sent: list = []
    h.services.handlers[("dreame_vacuum", "vacuum_clean_segment")] = lambda data: sent.append(data)
    vs.data["robot"]["presets"] = [{"id": "p_02ef03", "name": "Kitchen", "rooms": ["Kitchen"]},
                                   {"id": "p_e3cf88", "name": "PowderRoom", "rooms": ["PowderRoom"]}]
    if match is not None:
        # The link's import matched each of its rooms (vacuum_import.fit_matches: segment_id, robot_name, room): by
        # the names it has now, or as "Room <n>" from before its rooms were named.
        vs.data["link"]["room_match"] = [{"segment_id": str(k), "robot_name": n if match == "named" else f"Room {k}",
                                          "room": n} for k, n in names.items()]
    return h, vs, dre, sent


def test_the_owners_p10_offers_full_house_and_its_eight_rooms_and_kitchen_sends_segment_9(monkeypatch):
    from custom_components.padspan_ha import robot_dreame as rd
    h, vs, dre, sent = _owners_p10(monkeypatch)
    assert type(vr.driver_for(h, vs)) is rd.DreameDriver
    r = _read(h)
    assert [p.get("name", "Full house") for p in r["presets"]] == [
        "Full house", "Bedroom", "Bedroom Bath", "Bedroom Closet", "Entry", "Kitchen", "Laundry", "Living Room",
        "PowderRoom"]
    assert r["can"]["start"] is True and r["can"]["rooms"] is True
    kitchen = next(p["id"] for p in r["presets"] if p.get("name") == "Kitchen")
    assert kitchen == "room:s:Map%201:9:Kitchen:Kitchen"
    assert _clean(h, action="preset", preset_id=kitchen, confirm=True).error is None
    assert [d["segments"] for d in sent] == [[9]] and vs.data["robot"]["presets"][0]["id"] == "p_02ef03"
    # Another of its maps picked since (its rooms numbered from 1 again): the button cleans nothing.
    h, vs, dre, sent = _owners_p10(monkeypatch, selected="Map 2")
    st = h.states.get(dre.eid)
    h.states.set(dre.eid, st.state, {**st.attributes, "rooms": {"Map 2": st.attributes["rooms"]["Map 1"]}})
    assert _clean(h, action="preset", preset_id=kitchen, confirm=True).error[0] == "room_gone" and sent == []


@pytest.mark.parametrize("match", ["named", "unnamed"])
def test_the_owners_p10_with_its_imports_room_matches_is_the_same(monkeypatch, match):
    h, vs, dre, sent = _owners_p10(monkeypatch, match=match)
    r = _read(h)
    assert [p.get("name", "Full house") for p in r["presets"]] == [
        "Full house", "Bedroom", "Bedroom Bath", "Bedroom Closet", "Entry", "Kitchen", "Laundry", "Living Room",
        "PowderRoom"]
    kitchen = next(p["id"] for p in r["presets"] if p.get("name") == "Kitchen")
    assert _clean(h, action="preset", preset_id=kitchen, confirm=True).error is None and sent[-1]["segments"] == [9]
    assert _clean(h, action="preset", preset_id="p_02ef03", confirm=True).error is None and sent[-1]["segments"] == [9]


def _swap_rest(monkeypatch, presets=(KH,)):
    """The Valetudo house linked with its import's room matches (1 "Kitchen" the Kitchen, 2 "Hall" the Hall); then its
    rooms renumbered, 1 and 2 swapped, names kept with the rooms (review 2026-12-03, scenario A)."""
    h, vs, rob = _rest(monkeypatch, presets=presets)
    vs.data["link"]["room_match"] = [{"segment_id": "1", "robot_name": "Kitchen", "room": "Kitchen"},
                                     {"segment_id": "2", "robot_name": "Hall", "room": "Hall"}]
    before = _read(h)
    _segments_renumbered(rob, {"1": "2", "2": "1"})
    return h, vs, rob, before


def test_rooms_renumbered_under_the_links_matches_never_clean_another_room(monkeypatch):
    h, vs, rob, before = _swap_rest(monkeypatch)
    assert KITCHEN in [p["id"] for p in before["presets"]]
    # The Kitchen's button drawn before: refused, nothing sent.
    assert _clean(h, action="preset", preset_id=KITCHEN, confirm=True).error[0] == "room_gone" and _sent(rob) == []
    # Read again: robot room 1 is the Hall now, by its name, not the Kitchen of the link's match for 1.
    labels = {p["id"]: p["name"] for p in _read(h)["presets"] if p.get("room")}
    assert labels["room:s::1:Hall:Hall"] == "Hall" and labels["room:s::2:Kitchen:Kitchen"] == "Kitchen"
    assert _clean(h, action="preset", preset_id="room:s::2:Kitchen:Kitchen", confirm=True).error is None
    assert [b["segment_ids"] for _m, _p, b in _sent(rob, vr.SEGMENT_PATH)] == [["2"]]


def test_a_saved_preset_of_padspans_rooms_follows_the_rooms_names_not_a_stale_match(monkeypatch):
    kitchen = {"id": "p_0000k1", "name": "Kitchen only", "rooms": ["Kitchen"]}
    h, vs, rob, _before = _swap_rest(monkeypatch, presets=(KH, kitchen))
    assert _clean(h, action="preset", preset_id=kitchen["id"], confirm=True).error is None
    assert _clean(h, action="preset", preset_id=KH["id"], confirm=True).error is None
    assert [b["segment_ids"] for _m, _p, b in _sent(rob, vr.SEGMENT_PATH)] == [["2"], ["2", "1"]]


def test_another_of_the_p10s_maps_takes_none_of_the_links_matches(monkeypatch):
    # Scenario B: the link was lined up on saved map 10 ("Map 1"), its rooms' matches made there; the robot shows
    # "Map 2" (saved map 11) now, its rooms numbered from 1 again and unnamed.
    h, vs, dre, sent = _owners_p10(monkeypatch, match="unnamed")
    vs.data["link"]["robot_map_id"] = "10"
    cam = h.states.get(dre.cam)
    h.states.set(dre.cam, cam.state, {**cam.attributes, "saved_map_id": 10})
    assert "Laundry" in [p.get("name") for p in _read(h)["presets"]]
    wra.forget(h)
    st = h.states.get(dre.eid)
    h.states.set(dre.eid, st.state, {**st.attributes, "selected_map": "Map 2", "rooms": {"Map 2": [
        {"id": 1, "name": "", "icon": "mdi:home-outline", "type": 0, "index": 0},
        {"id": 2, "name": "Study", "icon": "mdi:home-outline", "type": 0, "index": 0}]}})
    h.states.set(dre.cam, cam.state, {**cam.attributes, "saved_map_id": 11})
    r = _read(h)
    assert [(p["id"], p["name"]) for p in r["presets"] if p.get("room")] == [("room:s:Map%202:2:Study:Study", "Study")]
    assert _clean(h, action="preset", preset_id="room:s:Map%201:1:Laundry:Laundry", confirm=True).error[0] == "room_gone"
    assert sent == []
    # Its Study, labelled by its own name (no PadSpan room of that name): no room from Map 1's matches either for the
    # Beacon program or the clean's progress.
    from custom_components.padspan_ha import robot_beacon as rb
    from custom_components.padspan_ha import robot_progress as rpg
    assert _clean(h, action="preset", preset_id="room:s:Map%202:2:Study:Study", confirm=True).error is None
    assert sent[-1]["segments"] == [2]
    assert rb.beacon_for(vs)._preset_rooms("room:s:Map%202:2:Study:Study") == []
    assert rpg.target_m2(h, vs, vr.driver_for(h, vs), "room:s:Map%202:2:Study:Study") is None


def test_a_rooms_beacon_rooms_and_progress_are_the_room_its_button_named(monkeypatch):
    # The link's import matched robot room 5 ("Room 5" then) to the Closet; the robot has named it "Den" since
    # (review round 3). The button says Den and cleans 5; the Beacon program's rooms and the clean's progress are the
    # Den's too, never the Closet's of the stale match.
    from custom_components.padspan_ha import robot_beacon as rb
    from custom_components.padspan_ha import robot_progress as rpg
    h, vs, rob = _p10(monkeypatch, rooms={5: "Den", 3: "Hall"}, presets=[])
    vs.data["link"]["room_match"] = [{"segment_id": "5", "robot_name": "Room 5", "room": "Closet"}]
    den = next(p["id"] for p in _read(h)["presets"] if p.get("name") == "Den")
    assert _clean(h, action="preset", preset_id=den, confirm=True).error is None
    assert _ha_calls(h, "dreame_vacuum")[-1]["data"]["segments"] == [5]
    assert rb.beacon_for(vs)._preset_rooms(den) == ["Den"]
    assert rpg.target_m2(h, vs, vr.driver_for(h, vs), den) == pytest.approx(18.0)       # the Den's L, not the Closet
    # A saved preset of that robot room keeps reading its own stored rooms, as before.
    vs.data["robot"]["presets"] = [{"id": "p_00000c", "name": "Five", "segments": [{"id": "5", "name": "Room 5"}]}]
    assert rb.beacon_for(vs)._preset_rooms("p_00000c") == ["Closet"]


def test_a_room_with_a_saved_preset_of_it_is_noted_as_that_preset(monkeypatch):
    # The Beacon program's history and the clean's progress go on under the hidden preset's id; without one, the
    # button's, which robot_presets.find still names.
    noted: list = []
    from custom_components.padspan_ha import robot_beacon as rb
    from custom_components.padspan_ha import robot_progress as rpg
    monkeypatch.setattr(rb, "note_sent", lambda hass, vs, action, how=None, preset_id=None: noted.append((how, preset_id)))
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = {p.get("name"): p["id"] for p in _read(h)["presets"]}
    assert _clean(h, action="preset", preset_id=ids["Kitchen"], confirm=True).error is None
    assert noted[-1] == ("rooms", "p_02ef03") and vs._robot_job["preset"] == "p_02ef03"
    assert _clean(h, action="preset", preset_id=ids["Entry"], confirm=True).error is None
    assert noted[-1] == ("rooms", ids["Entry"]) and rp.find(vs, vs._robot_job["preset"])["name"] == "Entry"
    assert rpg.target_m2(h, vs, vr.driver_for(h, vs), ids["Entry"]) == pytest.approx(9.0)


def test_the_beacon_program_gets_the_rooms_of_every_kind_of_start(monkeypatch):
    from custom_components.padspan_ha import robot_beacon as rb
    # A room of the robot's own, and a saved preset of the robot's own rooms (its rooms by the link's floor).
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = {p.get("name"): p["id"] for p in _read(h)["presets"]}
    assert _clean(h, action="preset", preset_id=ids["Entry"], confirm=True).error is None
    bk = rb.beacon_for(vs)
    assert bk._preset_rooms(ids["Entry"]) == ["Entry"]
    vs.data["robot"]["presets"].append({"id": "p_0000aa", "name": "Bed + bath", "segments": [
        {"id": "8", "name": "Bedroom"}, {"id": "4", "name": "Bedroom Bath"}]})
    assert bk._preset_rooms("p_0000aa") == ["Bedroom", "Bedroom Bath"]
    assert bk._preset_rooms("p_02ef03") == ["Kitchen"] and bk._preset_rooms("p_ffffff") == []
    # A zone room.
    h, vs, rob = _p10(monkeypatch)
    assert _clean(h, action="preset", preset_id="room:z:Den", confirm=True).error is None
    assert rb.beacon_for(vs)._preset_rooms("room:z:Den") == ["Den"]


def test_a_valetudo_robots_rooms_are_read_at_most_every_thirty_seconds(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    segs = lambda: sum(1 for m, p, _b in rob.log if p == vr.SEGMENT_PATH and m == "GET")  # noqa: E731
    for _ in range(5):
        _read(h)
        clock[0] += wra.STATE_TTL_S
    assert segs() == 1 and wra.ROOMS_EVERY_S == 30.0
    clock[0] += wra.ROOMS_EVERY_S
    _read(h)
    assert segs() == 2
    # A start reads them now: never a room from an old list.
    assert _clean(h, action="preset", preset_id=HALL, confirm=True).error is None and segs() > 2


def test_a_valetudo_robots_rooms_are_not_asked_while_it_cannot_start(monkeypatch):
    # Cleaning, or a room location run going: no request for its rooms; the ones kept are shown (nothing to press).
    h, vs, rob = _rest(monkeypatch, status="cleaning", flag="discharging")
    r = _read(h)
    assert not [p for p in r["presets"] if p.get("room")] and not [1 for _m, p, _b in rob.log if p == vr.SEGMENT_PATH]
    h, vs, rob = _rest(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    assert [p["id"] for p in _read(h)["presets"] if p.get("room")] == [b["id"] for b in REST_ROOM_BUTTONS]
    rob.status, rob.flag = "cleaning", "discharging"
    clock[0] += 10 * wra.ROOMS_EVERY_S
    r = _read(h)
    assert [p["id"] for p in r["presets"] if p.get("room")] == [b["id"] for b in REST_ROOM_BUTTONS]
    assert r["can"]["rooms"] is False and sum(1 for _m, p, _b in rob.log if p == vr.SEGMENT_PATH) == 1


def test_a_second_read_while_the_rooms_are_asked_keeps_the_last_ones(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    plain = ValetudoAtlas.call
    gate: dict = {}

    async def slow(self, hass, base, method, path, body=None, auth=None):
        if path == vr.SEGMENT_PATH and method == "GET" and "ev" in gate:
            gate["waiting"] = True
            await gate["ev"].wait()
        return await plain(self, hass, base, method, path, body, auth)
    monkeypatch.setattr(ValetudoAtlas, "call", slow)

    async def go():
        first = await wra.atlas_read(h)
        clock[0] += wra.ROOMS_EVERY_S
        gate["ev"] = asyncio.Event()
        slow_read = asyncio.ensure_future(wra.atlas_read(h))
        while not gate.get("waiting"):
            await asyncio.sleep(0)
        wra.forget(h)
        other = await wra.atlas_read(h)                 # another screen, while the rooms are being asked
        gate["ev"].set()
        return first, other, await slow_read
    first, other, late = asyncio.run(go())
    rooms = lambda a: [p["id"] for p in a["presets"] if p.get("room")]  # noqa: E731
    assert rooms(first) == rooms(other) == rooms(late) == [b["id"] for b in REST_ROOM_BUTTONS]
    assert sum(1 for m, p, _b in rob.log if p == vr.SEGMENT_PATH and m == "GET") == 2


def test_a_failed_room_read_shows_the_card_without_room_buttons(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(wra, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    plain = ValetudoAtlas.call

    async def no_rooms(self, hass, base, method, path, body=None, auth=None):
        if path == vr.SEGMENT_PATH and method == "GET":
            self.log.append((method, path, body))
            raise vr.RobotError("unreachable", "The robovac did not answer")
        return await plain(self, hass, base, method, path, body, auth)
    monkeypatch.setattr(ValetudoAtlas, "call", no_rooms)
    r = _read(h)
    assert r["shown"] is True and r["presets"] == [{"id": "full"}, {"id": KH["id"], "name": KH["name"], "rooms": 2}]
    assert r["can"]["start"] is True and r["can"]["rooms"] is True
    # Not asked again before ROOMS_EVERY_S; a start asks, and says why it could not.
    clock[0] += wra.STATE_TTL_S
    _read(h)
    assert sum(1 for m, p, _b in rob.log if p == vr.SEGMENT_PATH) == 1
    assert _clean(h, action="preset", preset_id=KITCHEN, confirm=True).error[0] == "unreachable"
    # Anything else that breaks it: the card still shows, the error counted.
    h, vs, rob = _rest(monkeypatch)

    async def broken(self, vmap=None):
        raise KeyError("x")
    monkeypatch.setattr(vr.ValetudoRestDriver, "segments", broken)
    before = Q.COUNTS["ws_robot_atlas:rooms"]
    assert _read(h)["presets"][0] == {"id": "full"} and Q.COUNTS["ws_robot_atlas:rooms"] == before + 1


# ── the closed sets ─────────────────────────────────────────────────────────

def test_every_code_it_can_send_is_one_the_card_words():
    codes = json.loads((FIX / "atlas_errors.json").read_text(encoding="utf-8"))["codes"]
    assert sorted(wra.ATLAS_CODES) == sorted(codes) and len(set(codes)) == len(codes)
    worded = json.loads((FIX / "errors.json").read_text(encoding="utf-8"))
    assert set(codes) <= set(worded["worded"]) | set(worded["server_text"])
    # Every refusal written in the module and in the presets' planner, and every one the drivers give a start.
    src = "\n".join((CC / f).read_text(encoding="utf-8") for f in ("ws_robot_atlas.py", "robot_presets.py"))
    raised = set(re.findall(r'(?:RunRefused|RobotError)\(\s*"([a-z_]+)"', src))
    assert raised and raised <= set(codes) | set(wra.FRAME_CODES) | set(wra.NO_MAP_CODES)
    assert set(wra.CLEAN_REFUSED) <= set(codes) and "map_changed" in codes


def test_a_code_outside_the_set_goes_as_refused():
    conn = SimpleNamespace(sent=None, send_error=lambda i, c, t: setattr(conn, "sent", (c, t)))
    hass = SimpleNamespace(data={})
    wra._refuse(hass, conn, {"id": 1}, "something_new", "text")
    assert conn.sent == ("refused", "text")
    wra._refuse(hass, conn, {"id": 1}, "map_saved_frame", "That is one of its saved maps")
    assert conn.sent[0] == "map_changed"
    wra._refuse(hass, conn, {"id": 1}, "map_not_ready", "The robovac has no map yet")
    assert conn.sent[0] == "no_map"


def test_every_atlas_word_has_a_literal_site_and_nothing_else_is_counted():
    site = re.compile(r'count_event(?:_daily)?\([^,()]*,\s*"(robot_atlas):([a-z0-9_]+)"')
    found: set = set()
    for p in sorted(CC.glob("*.py")):
        src = p.read_text(encoding="utf-8")
        found |= {w for _f, w in site.findall(src)}
        assert not re.search(r'count_event(?:_daily)?\([^,()]*,\s*f"', src), p.name      # never an f-string
    assert found == set(T.ROBOT_ATLAS_WORDS) - set(T.ROBOT_ATLAS_JS_WORDS)
    assert set(T.ROBOT_ATLAS_JS_WORDS) <= set(T.ROBOT_ATLAS_WORDS)
    for w in T.ROBOT_ATLAS_WORDS:
        assert T.event_allowed(f"robot_atlas:{w}"), w
    for bad in ("robot_atlas:Kitchen", "robot_atlas:p_1a2b3c", "robot_atlas:vacuum.mova_p10", "robot_atlas:"):
        assert not T.event_allowed(bad), bad


def test_a_started_preset_counts_as_using_the_add_on():
    from custom_components.padspan_ha import addon_report as A
    for word in ("robot_atlas:started_full", "robot_atlas:started_group"):
        assert A.used_words({}, {word: 1}, False) == ["vacuum"], word
    assert A.used_words({}, {"robot_atlas:refused": 3, "robot_atlas:cancelled": 1}, False) == []


def test_the_status_the_robots_card_reads_has_the_presets_block(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    r = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert r["presets"] == {"can_start": True, "can_rooms": True, "can_zones": True, "can_areas": False, "list": [KH]}
    assert r["zone_rooms"] == ["Kitchen", "Hall", "Pantry"]
    # Each with its floor in m² (79 x 80 and 80 x 80 pixels of 5 cm), which a saved preset keeps (item 7).
    assert r["segments"][:2] == [{"id": "1", "name": "Kitchen", "room": "Kitchen", "area": 15.8},
                                 {"id": "2", "name": "Hall", "room": "Hall", "area": 16.0}]
    # The card's later reads ask for no rooms: no zone rooms, no segments, and no request more.
    r = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h)).result
    assert "zone_rooms" not in r and "segments" not in r and r["presets"]["can_zones"] is True
    # The P10: its own rooms (none, its map unsaved) and zones offered.
    h, vs, rob = _p10(monkeypatch)
    r = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    assert r["presets"]["can_zones"] is True and r["presets"]["can_rooms"] is True
    assert r["zone_rooms"] == ["Hall", "Kitchen", "Den", "Closet", "Nook"]
    assert "segments" not in r and rob.log == []
