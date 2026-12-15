# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A robot cleaning through Home Assistant's own room cleaning (CLEAN_AREA), brief 2026-12-05 item 3.

  1. Its room buttons on the Atlas and the preset editor's choices are only the areas Home Assistant's area mapping
     ties one of its rooms to (robot_presets.area_rooms): a room it can't clean gets no button. A room of PadSpan's
     the robot has no room for gets no button and no word (the owner, 2026-12-06: no change for the pantry).
  2. Where its rooms in Home Assistant (its vacuum's async_get_segments, as vacuum/get_segments answers) aren't tied
     yet, the card is told the ties PadSpan proposes: by name, else by its linked map (robot_presets.area_ties). The
     card's reads ask Home Assistant for its rooms at most every robot_ha.SEGMENTS_EVERY_S; the write asks now.
  3. They're written into Home Assistant only on the owner's confirm (the owner, 2026-12-06), exactly as Home
     Assistant's own mapping dialog writes them: entity_registry.async_update_entity_options(entity, "vacuum", {its
     vacuum options kept, area_mapping, last_seen_segments}) (frontend dialog-vacuum-segment-mapping.ts _save). A
     last_seen_segments already there is kept, so Home Assistant's repair for rooms changed since stays.
  4. The refusal's advice says what can work.
  5. Dreame through Tasshack, Valetudo at its address and robots without CLEAN_AREA are never touched.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import pathlib
import re
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import vacuum_import as vi
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_robot_areas as wrr
from custom_components.padspan_ha import ws_robot_atlas as wra
from custom_components.padspan_ha import ws_vacuum as wsv
from tests.robot_fakes import CARD_BUTTONS, VacuumEntityFeature as VF
from tests.test_robot_atlas import _counted, _p10, _rest
from tests.test_robot_ha import _wsc
from tests.test_robot_parity import AREAS, ROBO, _clean, _read, _roborock

PANTRY = {"id": "pantry", "name": "Pantry"}
HOUSE_AREAS = [*AREAS, PANTRY]


@dataclasses.dataclass(slots=True)
class Segment:
    """core vacuum/entity.py Segment, as an integration's async_get_segments returns it."""
    id: str
    name: str
    group: str | None = None


# A Roborock's rooms as core roborock gives them: "<map flag>_<segment id>", grouped by the map's name. Its Kitchen
# holds the pantry (no Pantry room of its own); "Room 19" is named in no area.
SEGS = [Segment("1_16", "Kitchen", "Main"), Segment("1_17", "Hall", "Main"), Segment("1_18", "garage", "Main"),
        Segment("1_19", "Room 19", "Main")]
SEEN = [{"id": "1_16", "name": "Kitchen", "group": "Main"}, {"id": "1_17", "name": "Hall", "group": "Main"},
        {"id": "1_18", "name": "garage", "group": "Main"}, {"id": "1_19", "name": "Room 19", "group": "Main"}]


class _Vacuum:
    """The robot's entity in Home Assistant's vacuum component: its features and its rooms for room cleaning."""

    def __init__(self, segments, features=CARD_BUTTONS | VF.STATE | VF.CLEAN_AREA):
        self.segments, self.supported_features, self.asked = segments, VF(features), 0

    async def async_get_segments(self):
        self.asked += 1
        if isinstance(self.segments, Exception):
            raise self.segments
        return list(self.segments)


class _Component:
    """hass.data["vacuum"]: Home Assistant's EntityComponent of vacuums (core vacuum/const.py DATA_COMPONENT)."""

    def __init__(self, ents):
        self.ents = ents

    def get_entity(self, eid):
        return self.ents.get(eid)


class _Entry:
    def __init__(self, options):
        self.options = options


class _Ents:
    """Home Assistant's entity registry for the write: the robot's entry, its vacuum options the FakeRegistry's mapping
    plus whatever else Home Assistant keeps there; every async_update_entity_options call recorded."""

    def __init__(self, reg, extra=None):
        self.reg, self.extra, self.updates = reg, dict(extra or {}), []

    def async_get(self, eid):
        if eid not in self.reg.entries:
            return None
        vac = dict(self.extra)
        if self.reg.mappings.get(eid) not in (None, False):
            vac["area_mapping"] = self.reg.mappings[eid]
        return _Entry({"vacuum": vac, "conversation": {"should_expose": True}})

    def async_update_entity_options(self, eid, domain, options):
        self.updates.append((eid, domain, options))
        self.reg.mappings[eid] = options.get("area_mapping")
        self.extra = {k: v for k, v in options.items() if k != "area_mapping"}


def _robot(monkeypatch, *, segments=SEGS, mapping=None, areas=HOUSE_AREAS, presets=(), extra=None,
           features=CARD_BUTTONS | VF.STATE | VF.CLEAN_AREA):
    h, vs, reg, calls = _roborock(monkeypatch, mapping={"kitchen": ["1_16"]} if mapping is None else mapping,
                                  areas=areas, presets=presets, features=features)
    vac = _Vacuum(segments, features)
    h.data["vacuum"] = _Component({ROBO: vac})
    ents = _Ents(reg, extra)
    monkeypatch.setattr(wrr.er, "async_get", lambda hass: ents)
    return h, vs, reg, calls, vac, ents


def _status(h):
    return asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h, rooms=True)).result


def _tie(h, ties, **msg):
    return asyncio.run(_wsc(wrr.ws_robot_area_map, h, ties=[{"segment_id": s, "area_id": a} for s, a in ties], **msg))


def _rooms(answer):
    return [p["id"] for p in answer["presets"] if p.get("room")]


# ── 1. the buttons and the editor's choices ─────────────────────────────────

def test_the_buttons_are_the_areas_its_rooms_are_tied_to(monkeypatch):
    # Kitchen tied; Hall's list empty; Pantry an area and a room of PadSpan's the robot has no room for.
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, mapping={"kitchen": ["1_16"], "hall": []})
    assert _rooms(_read(h)) == ["room:a:Kitchen"]
    st = _status(h)
    assert st["zone_rooms"] == ["Kitchen"]
    # Pressed all the same (another screen's old answer): nothing sent.
    for room in ("room:a:Hall", "room:a:Pantry"):
        assert _clean(h, preset_id=room, ok_areas=True).error[0] == "room_gone" and calls == []
    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error is None
    assert calls == [{"cleaning_area_id": ["kitchen"], "entity_id": ROBO}]


def test_none_tied_no_buttons_and_a_mapping_not_known_leaves_it_to_home_assistant(monkeypatch):
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    reg.mappings[ROBO] = None                         # never set up in Home Assistant
    a = _read(h)
    assert _rooms(a) == [] and a["can"]["rooms"] is False and _status(h)["zone_rooms"] == []
    reg.mappings[ROBO] = False                        # a shape not known: every room that is an area, as before
    wra.forget(h)
    assert _rooms(_read(h)) == ["room:a:Hall", "room:a:Kitchen", "room:a:Pantry"]
    assert rp.area_rooms({"Kitchen": {}, "Hall": {}}, AREAS, False) == ["Hall", "Kitchen"]
    assert rp.area_rooms({"Kitchen": {}, "Hall": {}}, AREAS, None) == []
    assert rp.area_rooms({"Kitchen": {}, "Hall": {}}, AREAS, {"hall": ["1"], "kitchen": []}) == ["Hall"]


# ── 2. the ties PadSpan proposes ────────────────────────────────────────────

def test_area_ties_by_name_then_by_its_linked_map_and_never_for_a_room_with_none():
    segs = [dataclasses.asdict(s) for s in SEGS] + [{"id": "2_5", "name": "Kids-Room", "group": "Up"},
                                                     {"id": "2_6", "name": "den", "group": None}]
    areas = [*HOUSE_AREAS, {"id": "kids", "name": "Kids room"}, {"id": "den1", "name": "Den"},
             {"id": "den2", "name": "den_"}]
    got = rp.area_ties(segs, areas, {"kitchen": ["1_16"]}, matched={"1_19": "Pantry", "1_17": "Garage"})
    assert got == [
        # By name, as presence_rules.place_name compares names ("garage" is Garage, "Kids-Room" is Kids room).
        {"segment_id": "1_18", "segment": "garage", "group": "Main", "area_id": "garage", "area": "Garage", "by": "name"},
        {"segment_id": "1_17", "segment": "Hall", "group": "Main", "area_id": "hall", "area": "Hall", "by": "name"},
        {"segment_id": "2_5", "segment": "Kids-Room", "group": "Up", "area_id": "kids", "area": "Kids room", "by": "name"},
        # Named in no area: the room its linked map matched it to.
        {"segment_id": "1_19", "segment": "Room 19", "group": "Main", "area_id": "pantry", "area": "Pantry", "by": "map"},
    ]
    # Kitchen tied already; "den" folds to two areas (Den, den_), so nothing is guessed.
    assert not [t for t in got if t["segment_id"] in ("1_16", "2_6")]
    # An area named exactly as the room wins over one that only folds to it.
    exact = rp.area_ties([{"id": "9", "name": "Den"}], areas, {})
    assert [t["area_id"] for t in exact] == ["den1"]
    # Nothing tied yet; a shape not known; no rooms; no areas.
    assert [t["segment_id"] for t in rp.area_ties(segs[:2], AREAS, None)] == ["1_17", "1_16"]
    assert rp.area_ties(segs, AREAS, False) == [] and rp.area_ties(None, AREAS, {}) == []
    assert rp.area_ties(segs, [], {}) == []


def test_add_ties_keeps_every_tie_there_and_never_writes_over_a_shape_not_known():
    assert rp.add_ties(None, [("1_17", "hall")]) == {"hall": ["1_17"]}
    assert rp.add_ties({"kitchen": ("1_16",), "den": ["9"]}, [("1_17", "hall"), ("1_20", "kitchen"), ("1_16", "kitchen")]) \
        == {"kitchen": ["1_16", "1_20"], "den": ["9"], "hall": ["1_17"]}
    for bad, ties in ((["kitchen"], [("1", "hall")]), ({"hall": "1_17"}, [("1_18", "hall")])):
        with pytest.raises(ValueError):
            rp.add_ties(bad, ties)


def test_the_card_is_told_the_ties_and_nothing_of_a_room_the_robot_has_none_for(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    st = _status(h)
    assert st["area_map"] == {"ties": [
        {"segment_id": "1_18", "segment": "garage", "group": "Main", "area_id": "garage", "area": "Garage", "by": "name"},
        {"segment_id": "1_17", "segment": "Hall", "group": "Main", "area_id": "hall", "area": "Hall", "by": "name"}]}
    # No list of PadSpan's rooms the robot has no room for, and no split advice (the owner, 2026-12-06).
    assert "Pantry" not in repr(st["area_map"]) and not [k for k in st if "missing" in k or "split" in k]
    assert got.count("robot_drv:area_map_offered") == 1
    # Only on a read with the rooms; nothing written by reading.
    assert "area_map" not in asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h)).result
    assert ents.updates == [] and calls == []


def test_a_room_matched_on_its_linked_map_is_proposed_by_the_map(monkeypatch):
    # Valetudo over MQTT (core mqtt: its segments' ids are Valetudo's own), its map imported from its camera: its
    # unnamed "Room 3" lies in PadSpan's Pantry, as the import matched it.
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, segments=[Segment("3", "Room 3")], mapping={})
    vs.data["link"] = {"enabled": True, "map_id": "m1", "floor_id": "main", "format": "valetudo",
                       "to_m": [0.01, 0, 0, 0, 0.01, 0], "vacuum_entity": ROBO,
                       "room_match": [{"segment_id": "3", "room": "Pantry", "robot_name": "Room 3"}]}
    assert _status(h)["area_map"]["ties"] == [{"segment_id": "3", "segment": "Room 3", "group": None,
                                               "area_id": "pantry", "area": "Pantry", "by": "map"}]
    # Another robot's link: never used.
    vs.data["link"]["vacuum_entity"] = "vacuum.other"
    assert _status(h)["area_map"]["ties"] == []


# ── 3. written only on the owner's confirm, as Home Assistant writes it ─────

def test_ties_are_written_only_on_confirm_as_home_assistants_own_dialog_writes_them(monkeypatch):
    got = _counted(monkeypatch)
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    # No confirm: refused, nothing written.
    for msg in ({}, {"confirm": False}):
        conn = _tie(h, [("1_17", "hall")], **msg)
        assert conn.error[0] == "not_confirmed" and ents.updates == []
    conn = _tie(h, [("1_17", "hall")], confirm=True)
    assert conn.error is None
    # The robot's vacuum options: the tie added to those there, its rooms as Home Assistant has them now as
    # last_seen_segments, none being kept yet (every field of each Segment, as the frontend saves what
    # vacuum/get_segments sent it).
    assert ents.updates == [(ROBO, "vacuum", {"last_seen_segments": SEEN, "area_mapping": {"kitchen": ["1_16"],
                                                                                         "hall": ["1_17"]}})]
    assert "robot_drv:area_map_written" in got and calls == [] and h.services.calls == []
    # The answer is the card's read with the rooms: Hall is one of its rooms now, and only Garage is left to tie.
    st = conn.result
    assert st["zone_rooms"] == ["Hall", "Kitchen"] and [t["area_id"] for t in st["area_map"]["ties"]] == ["garage"]
    assert _rooms(_read(h)) == ["room:a:Hall", "room:a:Kitchen"]
    # The rest, all at once, the same tie twice taken once.
    assert _tie(h, [("1_18", "garage"), ("1_18", "garage")], confirm=True).error is None
    assert ents.updates[-1][2] == {"area_mapping": {"kitchen": ["1_16"], "hall": ["1_17"], "garage": ["1_18"]},
                                   "last_seen_segments": SEEN}
    assert _status(h)["area_map"] == {"ties": []}


def test_rooms_changed_since_they_were_tied_keep_home_assistants_repair(monkeypatch):
    # Kitchen and Hall were tied in Home Assistant. The robot's map was made again since, its rooms' ids reused the
    # other way round, and a Pantry added: core roborock raises segments_changed while its rooms' ids differ from
    # last_seen_segments, and core vacuum/entity.py drops it once last_seen_segments change. The Pantry tie confirmed
    # is added; last_seen_segments stay as Home Assistant has them, so its repair stays for its own dialog, which shows
    # every tie (review 2026-12-06).
    old = [{"id": "1_16", "name": "Kitchen", "group": "Main"}, {"id": "1_17", "name": "Hall", "group": "Main"}]
    h, vs, reg, calls, vac, ents = _robot(
        monkeypatch, segments=[Segment("1_16", "Hall", "Main"), Segment("1_17", "Kitchen", "Main"),
                               Segment("1_18", "Pantry", "Main")],
        mapping={"kitchen": ["1_16"], "hall": ["1_17"]}, extra={"last_seen_segments": old})
    assert [(t["segment_id"], t["area_id"]) for t in _status(h)["area_map"]["ties"]] == [("1_18", "pantry")]
    assert _tie(h, [("1_18", "pantry")], confirm=True).error is None
    assert ents.updates == [(ROBO, "vacuum", {"last_seen_segments": old, "area_mapping": {
        "kitchen": ["1_16"], "hall": ["1_17"], "pantry": ["1_18"]}})]


def test_a_mapping_never_set_up_is_made_with_the_ties_confirmed(monkeypatch):
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, segments=[{"id": "7", "name": "Hall"}])
    reg.mappings[ROBO] = None
    assert _tie(h, [("7", "hall")], confirm=True).error is None
    assert ents.updates == [(ROBO, "vacuum", {"area_mapping": {"hall": ["7"]},
                                             "last_seen_segments": [{"id": "7", "name": "Hall"}]})]


@pytest.mark.parametrize("ties, setup, code", [
    ([("1_16", "hall")], None, "rooms_changed"),                          # Kitchen's room, tied already
    ([("1_17", "garage")], None, "rooms_changed"),                        # not the area proposed for it
    ([("1_19", "pantry")], None, "rooms_changed"),                        # no tie proposed for it
    ([("1_17", "hall"), ("1_99", "hall")], None, "rooms_changed"),        # one gone from the robot: none written
    ([("1_17", "hall")], "no_rooms", "ha_refused"),                       # Home Assistant gives no rooms
    ([("1_17", "hall")], "unknown", "rooms_changed"),                     # a mapping of a shape not known
    ([("1_17", "hall")], "odd_list", "rooms_changed"),                    # an area's list of a shape not known
    ([("1_17", "hall")], "no_entry", "ha_refused"),                       # no registry entry to write
])
def test_a_tie_not_proposed_now_is_refused_and_nothing_is_written(monkeypatch, ties, setup, code):
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    if setup == "no_rooms":
        vac.segments = []
    elif setup == "unknown":
        reg.mappings[ROBO] = False
    elif setup == "odd_list":
        reg.mappings[ROBO] = {"kitchen": ["1_16"], "hall": "1_5"}
    elif setup == "no_entry":
        monkeypatch.setattr(ents, "async_get", lambda eid: None)
    conn = _tie(h, ties, confirm=True)
    assert conn.error[0] == code and ents.updates == []


def test_the_write_is_the_add_ons_and_its_schema_is_bounded(monkeypatch):
    import voluptuous as vol
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    monkeypatch.setattr(vi, "licensed", lambda hass: False)
    assert _tie(h, [("1_17", "hall")], confirm=True).error[0] == vi.ADDON_CODE and ents.updates == []
    schema = vol.Schema(wrr.ws_robot_area_map.ws_schema)
    msg = {"type": "padspan_ha/robot_area_map", "ties": [{"segment_id": "1", "area_id": "a"}]}
    assert schema(msg)["confirm"] is False
    for bad in ({**msg, "ties": []}, {**msg, "ties": [{"segment_id": "", "area_id": "a"}]},
                {**msg, "ties": [{"segment_id": "1", "area_id": "a"}] * (wrr.TIES_MAX + 1)}):
        with pytest.raises(vol.Invalid):
            schema(bad)


# ── 4. Home Assistant's own rooms, read ──────────────────────────────────────

def test_its_rooms_are_read_from_its_entity_only_with_clean_area(monkeypatch):
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    assert asyncio.run(rh.ha_segments(h, ROBO)) == SEEN and vac.asked == 1
    assert asyncio.run(rh.ha_segments(h, "vacuum.other")) is None
    vac.segments = RuntimeError("the robot's map isn't loaded")
    assert asyncio.run(rh.ha_segments(h, ROBO)) is None
    vac.segments = [{"id": "5", "name": "Den"}, {"id": "", "name": "x"}, "odd"]
    assert asyncio.run(rh.ha_segments(h, ROBO)) == [{"id": "5", "name": "Den"}]
    vac.supported_features = VF(CARD_BUTTONS | VF.STATE)
    assert asyncio.run(rh.ha_segments(h, ROBO)) is None
    h.data.pop("vacuum")
    assert asyncio.run(rh.ha_segments(h, ROBO)) is None


def test_the_cards_reads_ask_for_its_rooms_at_most_every_segments_every_s_and_the_write_asks_now(monkeypatch):
    # Its integration may ask the robot or its maker's cloud (Electrolux's cloud, a Roborock Q7's map), and the card
    # reads every few seconds.
    clock = [1000.0]
    monkeypatch.setattr(rh, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    for _ in range(5):
        assert [t["segment_id"] for t in _status(h)["area_map"]["ties"]] == ["1_18", "1_17"]
    assert vac.asked == 1
    clock[0] += rh.SEGMENTS_EVERY_S
    _status(h)
    assert vac.asked == 2
    # A failed read waits too: no ties until the next.
    vac.segments = RuntimeError("the maker's cloud didn't answer")
    clock[0] += rh.SEGMENTS_EVERY_S
    assert _status(h)["area_map"] == {"ties": []} and _status(h)["area_map"] == {"ties": []} and vac.asked == 3
    # The robot's garage gone since the card's last read: the card still shows its tie, and the write asks now,
    # refuses it and keeps what it read for the card's next read.
    vac.segments = [s for s in SEGS if s.id != "1_17"]
    clock[0] += rh.SEGMENTS_EVERY_S
    _status(h)
    vac.segments = [s for s in SEGS if s.id not in ("1_17", "1_18")]
    assert [t["segment_id"] for t in _status(h)["area_map"]["ties"]] == ["1_18"] and vac.asked == 4
    assert _tie(h, [("1_18", "garage")], confirm=True).error[0] == "rooms_changed" and ents.updates == []
    assert vac.asked == 5 and _status(h)["area_map"] == {"ties": []} and vac.asked == 5

    # A read in flight: another screen's read meanwhile is given the last answer, and asks nothing.
    async def two_screens():
        gate = asyncio.Event()

        async def slow():
            vac.asked += 1
            await gate.wait()
            return list(SEGS)
        vac.async_get_segments = slow
        drv = vr.driver_for(h, vs)
        clock[0] += rh.SEGMENTS_EVERY_S
        first = asyncio.ensure_future(drv.area_segments(kept=True))
        await asyncio.sleep(0)
        clock[0] += rh.SEGMENTS_EVERY_S                 # due again, but one is in flight
        assert await drv.area_segments(kept=True) is not None and vac.asked == 6
        gate.set()
        assert len(await first) == 4 and vac.asked == 6
    asyncio.run(two_screens())


def test_the_atlas_words_name_home_assistants_own_way_to_tie_them_as_the_refusal_does():
    # The card proposes ties only for rooms it can match, and never on the Dreame family, so Home Assistant's own dialog
    # is the way left there; the Atlas and the card show these words in place of the refusal's (review 2026-12-06).
    www = pathlib.Path(rh.__file__).parent / "www" / "padspan-ha"
    src = (www / "views" / "robovac_atlas.js").read_text(encoding="utf-8").splitlines()
    en = re.search(r't\("(.+)"\)', next(ln for ln in src if ln.strip().startswith("areas_not_mapped:"))).group(1)
    way = "on the robovac's card or in Home Assistant (open the robovac, then Clean areas)"
    assert way in en and way in rh.AREA_NOT_MAPPED
    de = json.loads((www / "i18n" / "de" / "robot.json").read_text(encoding="utf-8"))[en]
    assert "auf der Karte des Saugroboters oder in Home Assistant" in de and "Reinigung nach Bereichen" in de


# ── 5. the other robots: never touched ───────────────────────────────────────

def test_a_robot_without_clean_area_dreame_and_valetudo_at_its_address_are_never_touched(monkeypatch):
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, features=CARD_BUTTONS | VF.STATE)
    assert "area_map" not in _status(h)
    assert _tie(h, [("1_17", "hall")], confirm=True).error[0] == "not_supported" and ents.updates == []
    # The P10 through Tasshack cleans its own rooms and zones: no areas, even with CLEAN_AREA among its features.
    h2, vs2, rob2 = _p10(monkeypatch, features=VF.START | VF.PAUSE | VF.RETURN_HOME | VF.STATE | VF.CLEAN_AREA)
    ents2 = _Ents(SimpleNamespace(entries={}, mappings={}))
    monkeypatch.setattr(wrr.er, "async_get", lambda hass: ents2)
    assert "area_map" not in _status(h2)
    assert _tie(h2, [("1", "hall")], confirm=True).error[0] == "not_supported" and ents2.updates == []
    # A robot running Valetudo at its address.
    h3, vs3, rob3 = _rest(monkeypatch)
    assert "area_map" not in _status(h3)
    assert _tie(h3, [("1", "kitchen")], confirm=True).error[0] == "not_supported" and ents2.updates == []
    assert isinstance(vr.driver_for(h3, vs3), vr.ValetudoRestDriver)


def test_a_dreame_robot_taking_the_areas_way_is_never_offered_ties(monkeypatch):
    # Tasshack's dreame_vacuum has CLEAN_AREA (the owner's P10, read Dec 6). With no rooms of its own and no link yet
    # it takes the areas' way for its presets, but its rooms are named from its card's Set up: no ties offered or
    # written, and its buttons follow the mapping as any robot's that cleans areas.
    from tests.robot_fakes import FakeHaVacuum
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    FakeHaVacuum(h, reg, "vacuum.mova_p10", name="MOVA P10 Pro Ultra", platform="dreame_vacuum", device_id="5f0c1d2e",
                 manufacturer="Dreame", battery=96, features=VF.START | VF.PAUSE | VF.RETURN_HOME | VF.STATE | VF.CLEAN_AREA)
    h.data["vacuum"].ents["vacuum.mova_p10"] = _Vacuum(SEGS)
    vs.data["robot"]["entity"] = "vacuum.mova_p10"
    drv = vr.driver_for(h, vs)
    assert drv.kind == "dreame" and drv.can_areas() and not wrr.proposes(drv)
    assert "area_map" not in _status(h)
    assert _tie(h, [("1_17", "hall")], confirm=True).error[0] == "not_supported" and ents.updates == []


# ── 4. a clean Home Assistant would drop, and one that never starts (brief 2026-12-05 item 8) ──

def test_an_area_tied_to_a_room_the_robot_no_longer_has_is_refused_before_anything_is_sent(monkeypatch):
    """Core roborock leaves a tied room that is no longer on the robot's map out of clean_area without a word (ecovacs
    logs it): PadSpan would report a clean started with that room not cleaned. Its rooms are asked at the press."""
    # Mapped again: its rooms are "2_…" now, the Kitchen still tied to "1_16".
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, segments=[Segment("2_16", "Kitchen", "Main")])
    got = _counted(monkeypatch)
    asked = vac.asked
    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error[0] == "areas_stale" and calls == []
    assert vac.asked == asked + 1 and got.count("robot_drv:area_stale") == 1
    assert "areas_stale" in wra.ATLAS_CODES
    # Tied again in Home Assistant: sent.
    reg.mappings[ROBO] = {"kitchen": ["2_16"]}
    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error is None
    assert calls == [{"cleaning_area_id": ["kitchen"], "entity_id": ROBO}]
    # Its rooms not read (the read failed): sent as before, and Home Assistant decides.
    reg.mappings[ROBO] = {"kitchen": ["1_16"]}
    vac.segments = RuntimeError("cloud")
    calls.clear()
    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error is None and len(calls) == 1


def test_which_areas_would_be_left_out():
    segs = [{"id": "1_16"}, {"id": "1_17"}]
    assert rp.stale_areas(["kitchen", "hall"], {"kitchen": ["1_16"], "hall": ["1_17", "1_99"]}, segs) == ["hall"]
    assert rp.stale_areas(["kitchen"], {"kitchen": ["1_16"]}, segs) == []
    assert rp.stale_areas(["kitchen"], {"kitchen": []}, segs) == []                  # plan_areas' own rules say that
    assert rp.stale_areas(["kitchen"], {"kitchen": ["9"]}, None) == []                # its rooms not read
    assert rp.stale_areas(["kitchen"], False, segs) == []                             # the mapping not known


def test_rooms_sent_that_the_robot_never_starts_are_said_after_a_minute(monkeypatch):
    """Home Assistant took the call and the robot did nothing: from a minute after sending, the Atlas card says so, for
    ten minutes at most, and once it shows cleaning it never does. Counted once per clean."""
    from custom_components.padspan_ha import robot_progress as rprog
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(rprog, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    got = _counted(monkeypatch)

    def read():
        wra.forget(h)
        return _read(h)

    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error is None
    assert "unstarted" not in read()
    clock[0] += rprog.UNSTARTED_S + 1
    assert read()["unstarted"] is True and read()["unstarted"] is True
    assert got.count("robot_drv:area_unstarted") == 1
    clock[0] += rprog.UNSTARTED_KEEP_S
    assert "unstarted" not in read() and getattr(vs, "_robot_job", None) is None
    # It starts within the minute: never said, then or later.
    assert _clean(h, preset_id="room:a:Kitchen", ok_areas=True).error is None
    attrs = dict(h.states.get(ROBO).attributes)
    h.states.set(ROBO, "cleaning", attrs)
    read()
    h.states.set(ROBO, "docked", attrs)
    clock[0] += rprog.UNSTARTED_S + 1
    assert "unstarted" not in read()
    # A start of any other kind (Full house) is never said either.
    rprog.note_start(vs, "full")
    clock[0] += rprog.UNSTARTED_S + 1
    assert "unstarted" not in read()


# ── 5. What works: its rooms tied to your areas (brief 2026-12-05 item 9) ───

def test_what_works_says_how_many_of_its_rooms_are_tied_and_which_are_not(monkeypatch):
    """Its clean_area cleans only the rooms tied to an area, and leaves the rest out without a word: What works says how
    many of its rooms in Home Assistant are tied, names those not yet, and links its device page, where Home Assistant
    ties them. Read from what the card's own read kept: no request of its own."""
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, mapping={"kitchen": ["1_16"], "hall": ["1_17"]})
    d = _status(h)["driver"]
    rows = {r["feature"]: r for r in d["rows"]}
    assert rows["rooms"] == {"feature": "rooms", "state": "step", "why": "rooms_untied",
                             "link": "/config/devices/device/rr1", "note": None}
    assert d["rooms_tied"] == {"tied": 2, "of": 4, "untied": ["garage", "Room 19"]}
    asked = vac.asked
    _status(h)
    assert vac.asked == asked, "kept: asked again only after SEGMENTS_EVERY_S"
    # Every one tied: ✓.
    reg.mappings[ROBO] = {"kitchen": ["1_16"], "hall": ["1_17"], "garage": ["1_18", "1_19"]}
    d = rh.driver_for_entity(h, vs, ROBO).describe(None)
    assert {r["feature"]: r["state"] for r in d["rows"]}["rooms"] == "yes" and d["rooms_tied"]["untied"] == []
    # None tied in Home Assistant yet: every one named.
    reg.mappings[ROBO] = None
    assert rh.driver_for_entity(h, vs, ROBO).rooms_tied() == {"tied": 0, "of": 4,
                                                              "untied": ["Kitchen", "Hall", "garage", "Room 19"]}
    # Its ties can't be read, or its rooms never were: no row, as before.
    reg.mappings[ROBO] = False
    assert "rooms" not in {r["feature"] for r in rh.driver_for_entity(h, vs, ROBO).rows(None)}
    reg.mappings[ROBO] = {"kitchen": ["1_16"]}
    vs._ha_segments = None
    assert rh.driver_for_entity(h, vs, ROBO).rooms_tied() is None


def test_no_rooms_row_for_a_robot_that_cleans_no_areas_or_names_its_rooms_on_its_card(monkeypatch):
    h, vs, reg, calls, vac, ents = _robot(monkeypatch, features=CARD_BUTTONS | VF.STATE)
    assert "rooms" not in {r["feature"] for r in _status(h)["driver"]["rows"]} and vac.asked == 0
    h, vs, reg, calls, vac, ents = _robot(monkeypatch)
    _status(h)
    monkeypatch.setattr(rh.HaVacuumDriver, "kind", "dreame", raising=False)
    drv = rh.driver_for_entity(h, vs, ROBO)
    drv.kind = "dreame"
    assert drv.rooms_tied() is None
