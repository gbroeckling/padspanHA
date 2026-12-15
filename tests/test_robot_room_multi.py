"""Rooms picked on the robot's card, then Go (the owner, 2026-12-04: "So i can choose multiple rooms and then hit go to
clean the selected rooms"): robot_vacuum_clean with preset_id "rooms" and the picked room buttons' ids (ws_robot_atlas.py
_rooms_now, robot_presets.picked).

What matters most: never a room other than the ones the buttons named (every id held to the room button's rule, one gone
refuses all and nothing is cleaned); one clean, in the order picked, through the group path as it is (confirm, the field
rule, areas, zones and their frame); the Beacon program's rooms and the progress the union of the picked rooms; counted
started_rooms beside started_room; each robot its own rooms.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
import voluptuous as vol

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import robot_progress as rpg
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_atlas as wra
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.test_robot_atlas import KH, REST_ROOMS, ZoneDriver, _counted, _ha_calls, _owners_p10, _p10, _read, _rest, _sent
from tests.test_robot_fleet import S5, _add, _two, files  # noqa: F401 — files is the fleet's store fixture
from tests.test_robot_ha import _wsc
from tests.test_robot_parity import ROBO, _roborock
from tests.test_robot_presets import _inside


def _go(h, ids, **msg):
    """Go: the rooms picked, in the order picked, with the screen's confirm (its press)."""
    return asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, **{"action": "preset", "preset_id": "rooms",
                                                             "room_ids": list(ids), "confirm": True, **msg}))


def _ids(h):
    return {p.get("name"): p["id"] for p in _read(h)["presets"] if p.get("room")}


# ── the owner's P10 (Dreame, its own rooms under selected_map "Map 1") ─────────

def test_the_owners_p10_cleans_kitchen_laundry_and_entry_in_that_order(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = _ids(h)
    pick = [ids["Kitchen"], ids["Laundry"], ids["Entry"]]
    conn = _go(h, pick)
    assert conn.error is None and conn.result["ok"] is True and conn.result["shown"] is True
    # One clean: dreame_vacuum.vacuum_clean_segment with the segments in the order picked.
    assert [d["segments"] for d in sent] == [[9, 1, 3]]
    assert got.count("robot_atlas:started_rooms") == 1
    assert "robot_atlas:started_room" not in got and "robot_atlas:started_group" not in got
    # Nothing stored: the owner's two presets as they were.
    assert [p["id"] for p in vs.data["robot"]["presets"]] == ["p_02ef03", "p_e3cf88"]
    # Noted under the picked clean's own id, which robot_presets.find names while it is the clean started last.
    noted = vs._robot_job["preset"]
    assert noted.startswith("room:m:#") and len(noted) == len("room:m:#") + 32
    p = rp.find(vs, noted)
    assert p["picked"] == 3 and p["name"] == "Kitchen, Laundry, Entry"
    assert p["segments"] == [{"id": "9", "name": "Kitchen"}, {"id": "1", "name": "Laundry"}, {"id": "3", "name": "Entry"}]
    # The Beacon program's rooms and the progress area: the three rooms together (each 3 m × 3 m here).
    assert rb.beacon_for(vs)._preset_rooms(noted) == ["Kitchen", "Laundry", "Entry"]
    assert rpg.target_m2(h, vs, vr.driver_for(h, vs), noted) == pytest.approx(27.0)
    # Another order is another clean, in its own order.
    assert _go(h, [ids["Entry"], ids["Kitchen"]]).error is None and sent[-1]["segments"] == [3, 9]
    assert vs._robot_job["preset"] != noted


def test_the_progress_names_two_rooms_and_counts_more(monkeypatch):
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = _ids(h)
    job = SimpleNamespace(job_progress=lambda: {"pct": 42})
    assert _go(h, [ids["Kitchen"], ids["Laundry"]]).error is None
    assert rpg.progress(h, vs, job) == {"pct": 42, "source": "robot", "name": "Kitchen, Laundry", "rooms": 2}
    assert _go(h, [ids["Kitchen"], ids["Laundry"], ids["Entry"]]).error is None
    assert rpg.progress(h, vs, job) == {"pct": 42, "source": "robot", "name": None, "rooms": 3}
    # Two whose names are longer than 40 together: counted, not named.
    vs._room_started = {**rp.find(vs, vs._robot_job["preset"]), "name": "x" * 41, "picked": 2}
    assert rpg.progress(h, vs, job) == {"pct": 42, "source": "robot", "name": None, "rooms": 2}
    # One picked: that room's button, as before (no count).
    assert _go(h, [ids["Bedroom Closet"]]).error is None
    assert rpg.progress(h, vs, job) == {"pct": 42, "source": "robot", "name": "Bedroom Closet"}


def test_no_estimate_unless_every_picked_room_is_one_of_padspans(monkeypatch):
    # Review 2026-12-04: the Den is PadSpan's, the robot's "Utility" is none of PadSpan's rooms. Their clean's area is
    # not known, so no estimate ("never a made-up number"); the Beacon program still has the Den.
    h, vs, rob = _p10(monkeypatch, rooms={5: "Den", 7: "Utility"}, presets=[])
    ids = _ids(h)
    assert set(ids) == {"Den", "Utility"}
    est = SimpleNamespace(job_progress=lambda: {"area_m2": 3.0})
    assert _go(h, [ids["Den"], ids["Utility"]]).error is None
    noted = vs._robot_job["preset"]
    assert rp.find(vs, noted)["partial"] is True and rp.find(vs, noted)["padspan_rooms"] == ["Den"]
    assert rpg.target_m2(h, vs, vr.driver_for(h, vs), noted) is None
    assert rpg.progress(h, vs, est) is None
    assert rb.beacon_for(vs)._preset_rooms(noted) == ["Den"]
    # The robot's own number still shows: it is the robot's.
    assert rpg.progress(h, vs, SimpleNamespace(job_progress=lambda: {"pct": 42}))["pct"] == 42
    # Every room PadSpan's: an estimate, as before.
    h, vs, rob = _p10(monkeypatch, rooms={5: "Den", 3: "Hall"}, presets=[])
    ids = _ids(h)
    assert _go(h, [ids["Den"], ids["Hall"]]).error is None
    assert "partial" not in rp.find(vs, vs._robot_job["preset"])
    assert rpg.progress(h, vs, est)["source"] == "estimate"


def test_one_room_picked_is_that_rooms_button(monkeypatch):
    # Counted started_room, noted as that room's button (or the owner's saved preset of it), as a single press was.
    got = _counted(monkeypatch)
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = _ids(h)
    assert _go(h, [ids["Entry"]]).error is None and sent[-1]["segments"] == [3]
    assert vs._robot_job["preset"] == ids["Entry"]
    assert _go(h, [ids["Kitchen"], ids["Kitchen"]]).error is None and sent[-1]["segments"] == [9]
    assert vs._robot_job["preset"] == "p_02ef03"                     # the owner's saved preset of the Kitchen
    assert got.count("robot_atlas:started_room") == 2 and "robot_atlas:started_rooms" not in got


def test_one_room_gone_refuses_them_all_and_cleans_nothing(monkeypatch):
    got = _counted(monkeypatch)
    gone = ("room_gone", "That room is no longer one of the robovac's rooms")
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = _ids(h)
    for bad in ("room:s:Map%201:99:Garage:Garage",            # no such room
                "room:s:Map%201:9:Kitchen:Pantry",            # renamed label
                "room:s:Map%202:1:Laundry:Laundry",           # another of its maps
                "room:z:Kitchen",                             # another kind
                "room:m:#" + "0" * 32,                        # a picked clean's id is never a room
                "p_02ef03", "full"):                          # a preset, Full house: never through Go
        assert _go(h, [ids["Kitchen"], bad, ids["Entry"]]).error == gone, bad
        assert _go(h, [bad]).error == gone, bad
    assert sent == [] and not [w for w in got if w.startswith("robot_atlas:started")]
    # Another of its maps picked since the card was drawn: the whole pick refused.
    st = h.states.get(dre.eid)
    h.states.set(dre.eid, st.state, {**st.attributes, "selected_map": "Map 2",
                                     "rooms": {"Map 2": st.attributes["rooms"]["Map 1"]}})
    assert _go(h, [ids["Kitchen"], ids["Laundry"]]).error == gone and sent == []


def test_go_needs_the_screens_confirm_and_the_field_rule(monkeypatch):
    h, vs, dre, sent = _owners_p10(monkeypatch)
    ids = _ids(h)
    pick = [ids["Kitchen"], ids["Laundry"]]
    for c in ({"confirm": False}, {"confirm": None}):
        msg = {"action": "preset", "preset_id": "rooms", "room_ids": pick, **({} if c["confirm"] is None else c)}
        assert asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, **msg)).error[0] == "not_confirmed"
    # "rooms" without room ids, or room ids with another preset: no such preset; nothing sent.
    assert _go(h, []).error[0] == "no_preset"
    assert asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, action="preset", preset_id="rooms", confirm=True)).error[0] \
        == "no_preset"
    assert asyncio.run(_wsc(wra.ws_robot_vacuum_clean, h, action="preset", preset_id="full", room_ids=pick,
                            confirm=True)).error[0] == "no_preset"
    assert sent == []
    # The robot off its dock: refused as every start is.
    h, vs, dre, sent = _owners_p10(monkeypatch)
    st = h.states.get(dre.eid)
    h.states.set(dre.eid, "cleaning", st.attributes)
    wra.forget(h)
    assert _go(h, pick).error[0] in ("robot_busy", "not_charging") and sent == []


def test_the_schema_takes_one_to_forty_ids():
    schema = vol.Schema(wra.ws_robot_vacuum_clean.ws_schema)
    base = {"type": "padspan_ha/robot_vacuum_clean", "action": "preset", "preset_id": "rooms", "confirm": True}
    assert rp.PRESET_ROOMS_MAX == 40
    assert schema({**base, "room_ids": [f"room:z:R{i}" for i in range(40)]})["room_ids"][-1] == "room:z:R39"
    for bad in ([], [f"room:z:R{i}" for i in range(41)], ["x" * 201], "room:z:R1", [3]):
        with pytest.raises(vol.Invalid):
            schema({**base, "room_ids": bad})


# ── a Valetudo robot: its own rooms; zones ───────────────────────────────────

def test_a_valetudo_robot_sends_its_segments_in_the_order_picked(monkeypatch):
    h, vs, rob = _rest(monkeypatch)
    ids = _ids(h)
    assert _go(h, [ids["Hall"], ids["Pantry"], ids["Kitchen"]]).error is None
    assert _sent(rob) == [("PUT", vr.SEGMENT_PATH, {"action": "start_segment_action", "segment_ids": ["2", "4", "1"],
                                                    "iterations": 1, "customOrder": True})]
    assert vs.data["robot"]["presets"] == [KH]


def test_a_zones_robot_cleans_each_picked_room_as_its_zones_in_that_order(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, rob = _rest(monkeypatch, caps=["BasicControlCapability", "ZoneCleaningCapability"])
    ids = _ids(h)
    assert ids == {"Hall": "room:z:Hall", "Kitchen": "room:z:Kitchen", "Pantry": "room:z:Pantry"}
    assert _go(h, ["room:z:Hall", "room:z:Kitchen"]).error is None
    ((_m, _p, body),) = _sent(rob, vr.ZONE_PATH)
    xs = [(z["points"]["pA"]["x"], z["points"]["pB"]["x"]) for z in body["zones"]]
    assert len(xs) == 2 and xs[0][0] >= 400 and xs[1][1] <= 400              # the Hall first, then the Kitchen
    assert got.count("robot_atlas:started_zones") == 1 and got.count("robot_atlas:started_rooms") == 1
    noted = vs._robot_job["preset"]
    assert rb.beacon_for(vs)._preset_rooms(noted) == ["Hall", "Kitchen"]
    area = lambda n: abs((REST_ROOMS[n]["points_m"][1][0] - REST_ROOMS[n]["points_m"][0][0])  # noqa: E731
                         * (REST_ROOMS[n]["points_m"][2][1] - REST_ROOMS[n]["points_m"][1][1]))
    assert rpg.target_m2(h, vs, vr.driver_for(h, vs), noted) == pytest.approx(area("Hall") + area("Kitchen"))
    # The map moved since the link: refused as a group is; nothing more sent.
    vs.data["link"]["dock"] = {"x_m": 6.5, "y_m": 3.5}
    assert _go(h, ["room:z:Kitchen", "room:z:Hall"]).error[0] == "map_changed" and len(_sent(rob, vr.ZONE_PATH)) == 1


def test_the_p10_as_zones_and_more_rooms_than_one_zone_clean_takes(monkeypatch):
    h, vs, rob = _p10(monkeypatch)
    assert _go(h, ["room:z:Den", "room:z:Kitchen"]).error is None
    (call,) = _ha_calls(h, "dreame_vacuum")
    assert call["service"] == "vacuum_clean_zone" and _inside(call["data"]["zone"][0], "Den") \
        and _inside(call["data"]["zone"][-1], "Kitchen")
    # More rooms than one zone clean takes rectangles (Valetudo's maxZoneCount for the Dreame family is 4; one here):
    # refused, nothing sent.
    monkeypatch.setattr(ZoneDriver, "max_zones", 1)
    assert _go(h, ["room:z:Den", "room:z:Kitchen"]).error[0] == "too_many_zones" and len(_ha_calls(h, "dreame_vacuum")) == 1


# ── a robot through Home Assistant's areas ───────────────────────────────────

def test_an_areas_robot_asks_its_one_ok_then_cleans_the_areas_in_that_order(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, reg, calls = _roborock(monkeypatch, presets=())
    pick = ["room:a:Kitchen", "room:a:Hall"]
    assert _go(h, pick).error[0] == "areas_untested" and calls == []
    assert _go(h, pick, ok_areas=True).error is None
    assert calls == [{"cleaning_area_id": ["kitchen", "hall"], "entity_id": ROBO}]
    assert _go(h, pick[::-1]).error is None and calls[-1]["cleaning_area_id"] == ["hall", "kitchen"]
    assert got.count("robot_atlas:started_rooms") == 2
    # Pantry is no area: no button, and a pick with it refused whole.
    assert _go(h, ["room:a:Kitchen", "room:a:Pantry"]).error[0] == "room_gone" and len(calls) == 2


# ── two robots ───────────────────────────────────────────────────────────────

def test_each_robots_pick_acts_on_that_robot_only(monkeypatch, files):  # noqa: F811
    got = _counted(monkeypatch)
    h, vs1, dre, reg, calls = _two(monkeypatch, files)
    h.data[DOMAIN][DATA_FABRIC] = SimpleNamespace(rooms_flat=lambda: REST_ROOMS)
    _add(h, entity_id=S5)
    rooms = lambda a: [p["id"] for p in a["presets"] if p.get("room")]  # noqa: E731
    a1 = asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h)).result
    a2 = asyncio.run(_wsc(wra.ws_robot_vacuum_atlas, h, robot="2")).result
    assert rooms(a2) == ["room:a:Hall", "room:a:Kitchen"]
    before = len(h.services.calls)
    conn = _go(h, ["room:a:Hall", "room:a:Kitchen"], robot="2", ok_areas=True)
    assert conn.error is None and conn.result["robot"] == "2"
    assert calls == [{"cleaning_area_id": ["hall", "kitchen"], "entity_id": S5}]
    assert {c["data"].get("entity_id") for c in h.services.calls[before:]} == {S5}      # nothing to the P10
    assert got.count("robot_atlas:started_rooms") == 1
    # A pick holding a room of robot 1 only: refused on robot 2, whole; nothing sent.
    only1 = [r for r in rooms(a1) if r not in rooms(a2)]
    assert only1, rooms(a1)
    assert _go(h, ["room:a:Hall", only1[0]], robot="2").error[0] == "room_gone" and len(calls) == 1
    assert len(h.services.calls) == before + 1


def test_the_counted_words():
    from custom_components.padspan_ha import addon_report as A
    from custom_components.padspan_ha import telemetry as T
    assert "started_rooms" in T.ROBOT_ATLAS_WORDS and T.event_allowed("robot_atlas:started_rooms")
    assert A.used_words({}, {"robot_atlas:started_rooms": 1}, False) == ["vacuum"]
