# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The opt-in report says what the location work does in real houses (telemetry.LOCATION_EVENTS, 2026-12-15).

The owner: "Remember to think about what needs to be added to review all these changes in opt in". Each word is counted
somewhere by its own literal, is named on the report's page, and lets nothing of a house through.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import cleanup, vacuum_import as vi
from custom_components.padspan_ha import telemetry as T
from tests import floor_sim as fs

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
VIEWS = CC / "www" / "padspan-ha" / "views"


def test_every_word_is_counted_somewhere_and_named_on_the_report_page():
    py = "".join(p.read_text(encoding="utf-8") for p in CC.glob("*.py") if p.name != "telemetry.py")
    js = "".join(p.read_text(encoding="utf-8") for p in VIEWS.glob("*.js") if p.name != "installbase.js")
    page = (VIEWS / "installbase.js").read_text(encoding="utf-8")
    clean = {f"robot_dwell:{w}" for w in T.ROBOT_DWELL_WORDS if w.startswith("clean_")}
    for e in sorted(T.LOCATION_EVENTS | T.STAY_PUT_EVENTS | T.RADAR_DISTANCE_EVENTS | clean | {"robot_dwell:link_refused",
                                                                                         "robot_dwell:take_back_not_backed_up"}):
        assert f'"{e}"' in py + js, e
        assert re.search(rf'"{re.escape(e)}": "[^"]+"', page), e
    assert len(clean) == 9


def test_nothing_of_a_house_gets_through():
    for e in T.LOCATION_EVENTS | T.RADAR_DISTANCE_EVENTS:
        assert T.event_allowed(e) and re.fullmatch(r"[a-z_]+:[a-z_]+", e)
    for bad in ("adaptive:Kitchen", "radio_check:aa:bb:cc:dd:ee:ff", "location_line:", "switched_off:kitchen_receiver", "aged_points:111"):
        assert not T.event_allowed(bad), bad


def test_moves_learned_and_flickers_are_handed_over_after_each_poll(monkeypatch):
    got = []
    monkeypatch.setattr(T, "bump", lambda _h, name, n=1: got.append((name, n)))
    coord = fs.coordinator(fs.EVEN, {})
    learned = []
    coord.hass.data["padspan_ha"]["adaptive"] = SimpleNamespace(
        record_bounce=lambda a, b: learned.append("flicker"), record_transition=lambda a, b: learned.append("moved"),
        async_save_periodic=lambda: None)
    from custom_components.padspan_ha.const import DATA_ADAPTIVE
    coord.hass.data["padspan_ha"][DATA_ADAPTIVE] = coord.hass.data["padspan_ha"]["adaptive"]
    monkeypatch.setattr(coord, "_room_corroborated", lambda room: None)

    def at(t, room, since):
        coord._room_dwell_start["k"] = since
        coord._adaptive_move("k", room, t, 45.0)     # the flicker limit at the default delay and poll
    at(1000.0, "Den", 100.0)            # settled in the Den
    at(1010.0, "Loft", 1010.0)          # the Loft for a moment
    at(1020.0, "Den", 100.0)            # and back: a flicker
    at(1600.0, "Den", 100.0)
    at(1610.0, "Loft", 1610.0)
    at(1800.0, "Loft", 1610.0)          # gone to the Loft for good
    assert learned == ["flicker", "moved"]
    coord._count_stay_put()
    assert got == [("adaptive:moved", 1), ("adaptive:flicker", 1)]
    coord._count_stay_put()
    assert len(got) == 2, "each is handed over once"


@pytest.mark.parametrize("radios,one,want", [
    ([["fits", "pauses"]], 0, ["named_two"]), ([["fits"]], 0, ["named_strong"]), ([], 3, ["one_test"]),
    ([["fits", "changed"], ["changed"]], 1, ["named_two", "named_strong", "one_test"]), ([], 0, [])])
def test_the_receivers_check_says_how_sure_it_was(monkeypatch, radios, one, want):
    got = []
    monkeypatch.setattr(vi, "count_event_daily", lambda _h, e: got.append(e))
    cleanup._count(None, {"radios": [{"agree": a} for a in radios], "one_test": one})
    assert got == [f"radio_check:{w}" for w in want]


def test_what_placed_the_house_s_own_devices():
    data = {"a": {"x_m": 1.0, "y_m": 1.0, "placed_by": "points"},
            "b": {"x_m": 1.0, "y_m": 1.0, "placed_by": "receivers", "floor_split": True, "points_split": True},
            "c": {"room": "Den"}, "street": {"x_m": 1.0, "y_m": 1.0, "placed_by": "points"}}
    now = T._positioning_now(SimpleNamespace(data=data, is_identified_object=lambda k: k != "street"))
    assert now == {"positioned": 2, "outside": 0, "points": 1, "receivers": 1, "floor_split": 1}
    # Floor unsure where the signal map never measured (floor_or) is not the points and the receivers disagreeing:
    # floor_unsure:unmeasured counts it.
    data["d"] = {"x_m": 1.0, "y_m": 1.0, "placed_by": "receivers", "floor_split": True,
                 "floor_or": [{"floor_id": "upper", "room": "Office"}]}
    now = T._positioning_now(SimpleNamespace(data=data, is_identified_object=lambda k: k != "street"))
    assert now == {"positioned": 3, "outside": 0, "points": 1, "receivers": 2, "floor_split": 1}
    # Both at once (_placed's points_split): the points and the receivers disagreeing, counted.
    data["e"] = {**data["d"], "points_split": True}
    now = T._positioning_now(SimpleNamespace(data=data, is_identified_object=lambda k: k != "street"))
    assert now == {"positioned": 4, "outside": 0, "points": 1, "receivers": 3, "floor_split": 2}


def test_floor_unsure_where_the_map_never_measured_is_counted_against_every_placed_poll(monkeypatch):
    """presence_coordinator._note_steadiness, each poll while the signal map has a map and the databases are not
    suspended: the house's own devices with a spot, those of them shown "Floor unsure" under or over rooms it never
    measured (floor_or), and how often that came or went for them (_floor_unsure_hold's count, handed over each poll)."""
    from custom_components.padspan_ha import presence_coordinator as pc
    got = []
    monkeypatch.setattr(T, "bump", lambda _h, name, n=1: got.append((name, n)) or True)
    monkeypatch.setattr(pc, "_telemetry_on", lambda _h: True)
    coord = fs.coordinator(fs.EVEN, {})
    coord.is_identified_object = lambda k: k != "street"
    alt = [{"floor_id": "upper", "room": "Office"}]
    result = {"a": {"x_m": 1.0, "y_m": 1.0, "room": "Entry", "floor_or": alt}, "b": {"x_m": 2.0, "y_m": 1.0, "room": "Den"},
              "c": {"room": "Den"}, "street": {"x_m": 1.0, "y_m": 1.0, "room": "Entry", "floor_or": alt}}
    coord._floor_unsure_flips = 3
    coord._note_steadiness(result)
    assert got == [], "no map: nothing"
    coord.signal.map = object()
    coord._note_steadiness(result)
    assert got == [("floor_unsure:placed", 2), ("floor_unsure:unmeasured", 1), ("floor_unsure:changed", 3)]
    coord._floor_unsure_flips = 0
    coord._note_steadiness({k: v for k, v in result.items() if k != "a"})
    assert got[3:] == [("floor_unsure:placed", 1)]
    coord._suspend_permanent = True
    coord._note_steadiness(result)
    assert got[4:] == [], "suspended: it is not said, so not counted either"


def test_how_often_floor_unsure_came_or_went_is_handed_over_once():
    """The count is the poll's: after it is handed over (or the report is off), the next poll starts from none."""
    coord = fs.coordinator(fs.EVEN, {})
    coord._floor_unsure_flips = 4
    fs.walk(coord, fs.EVEN, [(10.0, (2.0, 2.0, "main"))])
    assert coord._floor_unsure_flips == 0


def test_the_report_page_and_the_summary_name_floor_unsure_s_three_counts():
    import importlib.util
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("telemetry_summary", root / "server" / "telemetry_summary.py")
    summ = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(summ)
    words = {e for e in T.LOCATION_EVENTS if e.startswith("floor_unsure:")}
    assert {k for k, _name in summ._FLOOR_UNSURE} == words == {"floor_unsure:placed", "floor_unsure:unmeasured",
                                                                "floor_unsure:changed"}
    lines = summ.floor_unsure_section([
        {"install_id": "a", "usage": {"floor_unsure:placed": 400, "floor_unsure:unmeasured": 6, "floor_unsure:changed": 2}},
        {"install_id": "b", "usage": {"floor_unsure:placed": 600}}])
    assert lines[0].startswith("Floor unsure") and any(ln.split()[-3:] == ["1000", "2", "installs"] for ln in lines)
    assert any("came or went" in ln and ln.split()[-3:] == ["2", "1", "installs"] for ln in lines)
    assert lines[-1] == "  shown so: 0.60 % of placed polls"
    assert summ.floor_unsure_section([]) == ["Floor unsure where the signal map never measured (events; installs)",
                                             "  none reported"]
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60",
                        "usage": {w: 1 for w in words}})


def test_devices_the_signal_map_placed_are_in_the_report(monkeypatch):
    """Counted and then left out of what goes out, until 2026-12-16."""
    from tests.test_telemetry import _hass
    data = {"a": {"x_m": 1.0, "y_m": 1.0, "placed_by": "map"}, "b": {"x_m": 1.0, "y_m": 1.0, "placed_by": "map"}}
    now = T._positioning_now(SimpleNamespace(data=data, is_identified_object=lambda _k: True))
    assert now["map"] == 2 and now["points"] == now["receivers"] == 0
    monkeypatch.setattr(T, "_positioning_now", lambda _c: now)
    assert T.build_payload(_hass())["health"]["placed_by"] == {"map": 2}
    monkeypatch.setattr(T, "_positioning_now", lambda _c: {**now, "map": 0, "points": 1})
    assert T.build_payload(_hass())["health"]["placed_by"] == {"points": 1}, "off: as it always was"


def test_closed_doors_are_walls_is_reported_on_only_with_its_two_words():
    """closed_doors_are_walls (room_graph.closed_doors): the setting on, a move a shut door turned far, and a day a door
    with a sensor had another way beside it. Counted in tests/test_closed_doors.py; never a door, a room or a device."""
    from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
    from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
    from tests.test_telemetry import _hass
    assert DEFAULT_SETTINGS["closed_doors_are_walls"] is False
    assert T._FEATURE_ON_ONLY["closed_doors_are_walls"] == "closed_doors"  # noqa: SLF001
    h = _hass()
    assert "closed_doors" not in T.build_payload(h)["features"]
    h.data[DOMAIN][DATA_SETTINGS].data["closed_doors_are_walls"] = True
    assert T.build_payload(h)["features"]["closed_doors"] is True
    page = (VIEWS / "installbase.js").read_text(encoding="utf-8")
    assert re.search(r'\n  closed_doors: "[^"]+"', page)
    assert {"closed_doors:held", "closed_doors:not_alone"} <= T.LOCATION_EVENTS
    for bad in ("closed_doors:", "closed_doors:rc_0123456789", "closed_doors:Kitchen", "closed_doors:held:dev",
                "closed_doors:binary_sensor.pantry_door"):
        assert not T.event_allowed(bad), bad
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60",
                        "usage": {"closed_doors:held": 3, "closed_doors:not_alone": 1}})


def test_a_radar_s_distance_is_counted_once_each_time_never_per_screen(monkeypatch):
    """subzones.SubzoneMonitor.note_radars: a radar that starts placing the one person in its room, and one passed over
    for two or more, once each time it starts, however many screens ask. Nothing else is counted there."""
    from custom_components.padspan_ha import subzones as SZ
    got = []
    monkeypatch.setattr(T, "bump", lambda _h, name, n=1: got.append((name, n)) or True)
    mon = SZ.SubzoneMonitor()
    mon.note_radars(None, {"rd_1": "placed", "rd_2": "crowd", "rd_3": "waiting", "rd_4": "robovac"})
    assert got == [("radar_distance:placed", 1), ("radar_distance:crowd", 1)]
    got.clear()
    for _screen in range(3):
        mon.note_radars(None, {"rd_1": "placed", "rd_2": "crowd", "rd_3": "waiting", "rd_4": "robovac"})
    assert got == [], "the same answer again counts nothing"
    mon.note_radars(None, {"rd_1": "waiting", "rd_2": "placed", "rd_3": "crowd"})
    mon.note_radars(None, {"rd_1": "placed", "rd_2": "placed", "rd_3": "crowd"})
    assert got == [("radar_distance:placed", 1), ("radar_distance:crowd", 1), ("radar_distance:placed", 1)]


def test_radars_linked_is_read_from_the_store_when_the_report_is_built():
    """env.radars_linked: how many radars have both sensors, sub-zones on (a room is not needed: its field decides who it
    may place, subzones.in_field); left out with none, so a house
    without one sends the report it always did. Not counted by any screen, and the same after a restart."""
    from custom_components.padspan_ha import subzones as SZ
    from custom_components.padspan_ha.const import DATA_SETTINGS, DATA_SUBZONES, DOMAIN
    from tests.test_telemetry import _hass
    hass = _hass()
    assert "radars_linked" not in T.build_payload(hass)["env"]
    store = SZ.SubzoneStore.__new__(SZ.SubzoneStore)
    full = {"floor_id": "main", "room": "Den", "x_m": 0, "y_m": 0, "presence": "binary_sensor.p", "distance": "sensor.d"}
    store._data = {"zones": {}, "radars": {"rd_1": full, "rd_2": {**full, "distance": None}, "rd_3": {**full, "room": ""},
                                           "rd_4": full}}
    hass.data[DOMAIN][DATA_SUBZONES] = store
    st = hass.data[DOMAIN][DATA_SETTINGS]
    st.data = {**(st.data or {}), "subzones_enabled": True}
    assert T.build_payload(hass)["env"]["radars_linked"] == 3
    st.data = {**st.data, "subzones_enabled": False}
    assert "radars_linked" not in T.build_payload(hass)["env"]
    page = (VIEWS / "installbase.js").read_text(encoding="utf-8")
    assert re.search(r'radars_linked: "[^"]+"', page)
    assert "radar_distance:linked" not in T.RADAR_DISTANCE_EVENTS
