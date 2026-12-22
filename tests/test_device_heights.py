# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Room raises and how each device is kept, in the solver's heights (device_heights.py; positioning_heights).

A room's raise was drawing only, and one carry height stood for every device, a robovac's tag on the floor too. With
the choice on, a place in a raised room is that much higher, for devices and receivers, and a device's height comes
from its class: carried (the house's carry height), floor (every robovac's tag unless chosen), table, ceiling. Off,
the height is the floor's base and the point's own height or the carry height, as before. Nothing here is anybody's
house.
"""

from __future__ import annotations

from custom_components.padspan_ha import device_heights as dh
from custom_components.padspan_ha import radio_model as rm
from custom_components.padspan_ha.heldout import SpatialSite


def _rect(x0, y0, x1, y1, floor):
    return {"type": "poly", "floor_id": floor, "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


GEO = {"Study": _rect(0, 0, 4, 4, "upper"), "Den": _rect(4, 0, 8, 4, "main"), "Hall": _rect(0, 0, 4, 4, "main")}
META = {"Study": {"floor_raise_m": 0.75}, "Den": {"floor_raise_m": -0.5, "height_m": 3.0}}
TAG = "ibeacon:0a1b2c3d-0000-4000-8000-00000000cafe:1:2"


def test_each_device_has_a_class_and_a_robovacs_tag_is_on_the_floor():
    h = dh.Heights(GEO, META, 1.2, {"c0:ff:ee:00:00:01": "table"}, robots=[TAG.upper()])
    assert h.class_of("C0:FF:EE:00:00:01") == "table"          # the owner's choice, whatever the case
    assert h.class_of(TAG) == "floor" and h.class_of("robot") == "floor"   # a robovac's tag, and its readings
    assert h.class_of("anything else") == "carried" and h.class_of(None) == "carried"
    chose = dh.Heights(GEO, META, 1.2, {TAG: "carried"}, robots=[TAG])
    assert chose.class_of(TAG) == "carried"                      # the owner's word beats the default


def test_a_device_is_one_whatever_name_it_goes_by():
    """A robovac's walker tag is a bare address; live positions name the device by its object key and addresses."""
    h = dh.Heights(GEO, META, 1.0, {"ble:c0:ff:ee:00:00:09": "ceiling"}, robots=["AA:00:00:00:00:52"])
    assert h.class_of("ble:aa:00:00:00:00:52") == "floor" and h.class_of("aa:00:00:00:00:52") == "floor"
    assert h.class_of("ibeacon:0a1b:1:2", ["ibeacon:0a1b:1:2", "aa:00:00:00:00:52"]) == "floor"
    assert h.class_of("ibeacon:0a1b:1:2") == "carried"
    assert h.class_of("C0:FF:EE:00:00:09") == "ceiling"          # a point's bare device_id, the owner's choice by key


def test_a_rooms_raise_is_read_as_live_aboard_keeps_it():
    h = dh.Heights(GEO, {"Study": {"floor_raise_m": 9.0}, "Den": {"floor_raise_m": -4.0}}, 1.0)
    assert h.raise_at("upper", 1.0, 1.0) == 3.0 and h.raise_at("main", 5.0, 1.0) == -1.5


def test_a_class_is_a_height_and_the_ceiling_is_its_rooms():
    h = dh.Heights(GEO, META, 1.2, {}, (), floor_gaps={"main": 2.7})
    assert h.height("carried") == 1.2 and h.height("floor") == dh.FLOOR_M and h.height("table") == dh.TABLE_M
    assert h.height("ceiling", "main", 5.0, 2.0) == 3.0 - dh.CEILING_GAP_M        # the den's own height
    assert h.height("ceiling", "main", 2.0, 2.0) == 2.7 - dh.CEILING_GAP_M        # the hall's: its floor's gap
    assert h.height("ceiling", "upper", 9.0, 9.0) == dh.CEILING_M - dh.CEILING_GAP_M


def test_a_rooms_raise_lifts_the_devices_and_receivers_in_it():
    h = dh.Heights(GEO, META, 1.0, {}, ())
    assert h.raised and h.raise_at("upper", 2.0, 2.0) == 0.75 and h.raise_at("main", 6.0, 2.0) == -0.5
    assert h.raise_at("main", 2.0, 2.0) == 0.0 and h.raise_at("main", None, None) == 0.0
    assert h.device_z(3.0, "upper", 2.0, 2.0) == 3.0 + 0.75 + 1.0
    assert h.device_z(0.0, "main", 6.0, 2.0, own=0.1) == -0.5 + 0.1             # a point keeps the height it was taken at
    z = h.receivers_z({"a": 5.4, "b": 2.4}, {"a": (2.0, 2.0, "upper"), "b": (2.0, 2.0, "main")})
    assert z == {"a": 6.15, "b": 2.4}


def test_off_the_height_is_the_floors_base_and_the_points_own_or_the_carry_height():
    site = SpatialSite(positions={}, fit_sources=set(), ref=-59.0, n_exp=2.5, dev_h=1.3)
    assert dh.device_z(site, 3.0, "main", 6.0, 2.0, TAG, None) == 3.0 + 1.3
    assert dh.device_z(site, 3.0, "main", 6.0, 2.0, TAG, 0.1) == 3.0 + 0.1
    on = SpatialSite(positions={}, fit_sources=set(), ref=-59.0, n_exp=2.5, dev_h=1.3,
                     shape_heights=dh.Heights(GEO, META, 1.3, {}, robots=[TAG]))
    assert dh.device_z(on, 0.0, "main", 6.0, 2.0, TAG, None) == -0.5 + dh.FLOOR_M


def test_the_stored_choices_keep_only_known_classes():
    assert dh.clean({"a": "floor", "b": "pocket", "": "table", "c" * 201: "floor", "d": None}) == {"a": "floor"}
    assert dh.clean("floor") == {} and len(dh.clean({f"k{i}": "table" for i in range(900)})) == dh.MAX_ENTRIES


def test_the_radio_model_reads_the_rooms_raise_only_with_the_choice_on():
    v = {"sender": "t", "floor_id": "upper", "x_m": 2.0, "y_m": 2.0, "h": None, "rx": {"r": -70.0}}
    kw = dict(positions={"r": (2.0, 2.0, "upper")}, fit_sources={"r"}, ref=-59.0, n_exp=2.5, stack_idx={"main": 0, "upper": 1},
              abs_z={"r": 5.8}, floor_bases={"main": 0.0, "upper": 3.0}, dev_h=1.0)
    off = rm.row(v, "r", SpatialSite(**kw))
    assert off[0] == 0.5 * __import__("math").log10((5.8 - 4.0) ** 2)
    on = rm.row(v, "r", SpatialSite(**kw, shape_heights=dh.Heights(GEO, META, 1.0, {}, ())))
    assert on[0] == 0.5 * __import__("math").log10((5.8 - 4.75) ** 2)


def test_held_out_spots_keep_todays_height_with_the_choice_off():
    """fabric_judge now hands locate the spot's own height and sender: off, locate never reads them."""
    kw = dict(positions={"a": (0.0, 0.0, "main"), "b": (6.0, 0.0, "main"), "c": (3.0, 5.0, "main")}, fit_sources={"a", "b", "c"},
              ref=-59.0, n_exp=2.5, stack_idx={"main": 0}, abs_z={"a": 2.4, "b": 2.4, "c": 2.4}, floor_bases={"main": 0.0}, dev_h=1.0)
    s = SpatialSite(**kw)
    rd = {"a": -70.0, "b": -75.0, "c": -72.0}
    assert s.locate(rd, "main", {}) == s.locate(rd, "main", {}, 0.1, TAG)
    on = SpatialSite(**kw, shape_heights=dh.Heights({}, {}, 1.0, {}, robots=[TAG]))
    assert on.locate(rd, "main", {}, None, TAG) != s.locate(rd, "main", {})


def test_a_devices_height_is_the_homes_setup_under_enhanced_security():
    """Set in the device's own window through settings_set: an administrator's while Enhanced security is on. A caller
    it trims (ws_common.trim_if_enhanced_security) has the device's stand-in: sent back, the change is refused as the
    home's setup; a raw key that caller was never sent is refused before that (not_found), as any setting's is."""
    from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
    from tests.test_enhanced_security import C, WS, _conn, _house, _run, _set
    assert "device_heights" not in WS._EVERYONE_KEYS
    h = _house(True)
    hidden = next(iter(_run(C.trimmed_for(h, _conn(False), {TAG: "floor"}))))
    assert hidden != TAG
    conn = _conn(False)
    _run(WS.ws_settings_set(h, conn, {"id": 1, "device_heights": {hidden: "floor"}}))
    assert conn.send_error.call_args.args[1] == "admin_only" and not h.data[DOMAIN][DATA_SETTINGS].data.get("device_heights")
    data, conn = _set(True, False, device_heights={TAG: "floor"})
    assert conn.send_error.call_args.args[1] == "not_found" and not data.get("device_heights")
    data, conn = _set(False, False, device_heights={TAG: "floor", "x": "pocket"})
    conn.send_error.assert_not_called()
    assert data["device_heights"] == {TAG: "floor"}
