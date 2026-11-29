# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Setup checks (setup_checks.py, 0.38.193): the Overview's accuracy tips and
the report's new counts.

2026-10-28: "Do 2 and 3, and opt in upgrades". The report showed most
multi-floor homes skip floor heights, receiver heights and a real-world
scale, so the Overview says so to an administrator; and the report now
counts rooms drawn over each other, the stairs in the 3D file (and how many
the AI read and were kept), how long the AI takes over a plan, and the house
size beside each time the 3D view gives up.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from custom_components.padspan_ha import setup_checks as C
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_FABRIC, DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DATA_SETTINGS, DOMAIN
from tests.test_house3d_store import _run
from tests.test_telemetry import _hass as _report_hass


def _rect(fid, x0, y0, x1, y1):
    return {"type": "poly", "floor_id": fid, "points_m": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


# ── rooms drawn over each other ─────────────────────────────────────────────
def test_rooms_drawn_over_each_other_are_counted_by_pairs():
    side_by_side = {"A": _rect("main", 0, 0, 4, 3), "B": _rect("main", 4, 0, 8, 3)}
    assert C.rooms_overlapping(side_by_side) == 0, "a shared wall is not an overlap"
    near = {"A": _rect("main", 0, 0, 4, 3), "B": _rect("main", 3.95, 0, 8, 3)}
    assert C.rooms_overlapping(near) == 0, "outlines a few centimetres apart are not counted"
    # A real home's Garage and Laundry: 17 cm over each other.
    garage = {"Garage": _rect("main", 3.3, -16.48, 11.15, -9.03), "Laundry": _rect("main", 7.89, -9.20, 9.80, -6.08)}
    assert C.rooms_overlapping(garage) == 1
    other_floor = {"A": _rect("main", 0, 0, 4, 3), "B": _rect("up", 1, 1, 3, 2)}
    assert C.rooms_overlapping(other_floor) == 0
    inside = {"Big": _rect("main", 0, 0, 10, 10), "Small": _rect("main", 2, 2, 4, 4), "Odd": {"type": "circle"}}
    assert C.rooms_overlapping(inside) == 1, "a room drawn wholly inside another"


def test_mapping_is_told_which_rooms_overlap_by_the_reports_own_rule():
    """2026-11-18: the report counted rooms drawn over each other and nobody was told which. Mapping's Edit and Layout
    now name them (padspan_ha/rooms_overlap): the same check, the pairs by name, the report still a count."""
    garage = {"Laundry": _rect("main", 7.89, -9.20, 9.80, -6.08), "Garage": _rect("main", 3.3, -16.48, 11.15, -9.03),
              "Hall": _rect("main", 0, 0, 4, 3), "Den": _rect("main", 4, 0, 8, 3), "Nook": _rect("main", 1, 1, 2, 2),
              "Up": _rect("up", 1, 1, 3, 2)}
    assert C.overlapping_pairs(garage) == [("Garage", "Laundry"), ("Hall", "Nook")], "each pair once, its names in order"
    assert C.rooms_overlapping(garage) == 2 == len(C.overlapping_pairs(garage))
    assert C.overlapping_pairs({}) == [] and C.overlapping_pairs(None) == []
    # The command: the outlines sent (drafts included), one floor's, in metres; nothing read or written.
    conn = MagicMock()
    rooms = {"Kitchen": [[0, 0], [4, 0], [4, 3], [0, 3]], "Pantry": [[3.5, 1], [5, 1], [5, 2], [3.5, 2]],
             "Porch": [[4, 3], [6, 3], [6, 5], [4, 5]], "Bad": [[0, 0], ["x", 1]]}
    _run(C.ws_rooms_overlap(MagicMock(), conn, {"id": 7, "type": "padspan_ha/rooms_overlap", "rooms": rooms}))
    assert conn.send_result.call_args[0] == (7, {"pairs": [["Kitchen", "Pantry"]]})
    assert C.WS_COMMANDS == (C.ws_setup_tips, C.ws_rooms_overlap, C.ws_setup_phones)


def test_the_count_stays_cheap_on_a_house_of_hundreds_of_rooms(monkeypatch):
    # It runs inside the report, on Home Assistant's event loop (the stable
    # review, 2026-10-29: every pair compared point by point could block it
    # for tens of seconds). 600 rooms on one floor, 40 corners each, a grid
    # of 3 m rooms with 25 of them drawn 20 cm into the room to their left.
    # What is held is the point-by-point work itself, counted, not the time
    # it took: a busy CI runner once took 1.15 s over a 1 s bound.
    geo = {}
    for i in range(30):
        for j in range(20):
            k = i * 20 + j
            x0, y0 = i * 3.0 - (0.2 if (i % 5 == 0 and i and j % 4 == 0) else 0.0), j * 3.0
            pts = []
            for t in range(40):   # a 3 x 3 m square traced with 40 corners
                a = t / 40 * 4
                side, f = int(a), a - int(a)
                pts.append([[x0 + 3 * f, y0], [x0 + 3, y0 + 3 * f], [x0 + 3 - 3 * f, y0 + 3], [x0, y0 + 3 - 3 * f]][side])
            geo[f"R{k}"] = {"type": "poly", "floor_id": "main", "points_m": pts}
    # Only rooms whose boxes are over each other are compared point by point,
    # each pair at most both ways round: 25 pairs here, of 179,700.
    real, compared = C._reaches_into, []

    def reaches_into(A, B):
        compared.append(1)
        assert len(compared) <= 2 * 25, "rooms whose boxes are apart were compared point by point"
        return real(A, B)

    monkeypatch.setattr(C, "_reaches_into", reaches_into)
    n = C.rooms_overlapping(geo)
    assert n == 25, n           # columns 5, 10, 15, 20, 25 x rows 0, 4, 8, 12, 16
    assert 25 <= len(compared) <= 50, len(compared)


# ── the stairs in the 3D file ───────────────────────────────────────────────
def test_the_stairs_in_the_3d_file():
    st = lambda label, fid, to: {"recipe": {"kind": "stairs", "params": {"to_floor": to}}, "label": label, "floor_id": fid}
    pieces = {"a": st("Stairs (AI first guess)", "main", "upper"), "b": st("Stairs (from the plan, check which way is up)", "main", "upper"),
              "c": st("Entrance stairs", "main", "upper"), "d": st("Garage steps", "main", "main"),
              "e": st("Old", "main", "main~-0.55"), "sofa": {"recipe": {"kind": "sofa"}, "label": "Stairs (AI first guess)"}}
    assert C.stairs_summary(pieces) == {"total": 5, "ai_kept": 2, "within": 2, "imported": 0, "room_guess": 0}
    # How they got there, and their shapes and styles (0.38.194), each only where some have it.
    more = {"g": {"recipe": {"kind": "stairs", "params": {"shape": "l2", "style": "open"}}, "label": "Stairs (Hall)", "floor_id": "main"},
            "i": {"recipe": {"kind": "stairs", "params": {"shape": "straight"}}, "label": "Stairs", "origin": "import", "floor_id": "main"}}
    sm = C.stairs_summary(more)
    assert sm == {"total": 2, "ai_kept": 0, "within": 0, "imported": 1, "room_guess": 1, "shape_l2": 1, "shape_straight": 1, "style_open": 1}, sm
    assert C.stairs_summary({}) is None and C.stairs_summary(None) is None


# ── the tips ────────────────────────────────────────────────────────────────
def _home(floors, scanners, maps=True, gauge=None, hidden=None):
    h = MagicMock()
    h.data = {DOMAIN: {
        DATA_MODEL: SimpleNamespace(data={"floors": floors}),
        DATA_FABRIC: SimpleNamespace(data={"scanner_positions_m": scanners}),
        DATA_MAPS: SimpleNamespace(data={"maps": [{"id": "m1"}] if maps else []}),
        DATA_SETTINGS: SimpleNamespace(data={"accuracy_tips_hidden": hidden or []}),
    }}
    return h


def test_the_tips_follow_the_reports_own_rules(monkeypatch):
    from custom_components.padspan_ha import fabric_truth
    monkeypatch.setattr(fabric_truth, "metre_gauge", lambda store: None)
    two = [{"id": "main"}, {"id": "up"}]
    same = {"a": {"z_m": 2.4}, "b": {"z_m": 2.4}}
    assert C.setup_tips(_home(two, same)) == ["floor_heights", "receiver_heights", "scale"]
    # Each one fixed, each one gone.
    assert "floor_heights" not in C.setup_tips(_home([{"id": "main", "floor_to_floor_m": 2.8}, {"id": "up"}], same))
    assert "receiver_heights" not in C.setup_tips(_home(two, {"a": {"z_m": 2.4}, "b": {"z_m": 0.4}}))
    monkeypatch.setattr(fabric_truth, "metre_gauge", lambda store: {"m_per_unit": 0.01})
    assert C.setup_tips(_home(two, same)) == ["floor_heights", "receiver_heights"]
    # A bungalow is asked about neither height; no plan, no scale to ask for.
    monkeypatch.setattr(fabric_truth, "metre_gauge", lambda store: None)
    assert C.setup_tips(_home([{"id": "main"}], same)) == ["scale"]
    assert C.setup_tips(_home(two, {"a": {}}, maps=False)) == ["floor_heights"]
    assert C.setup_tips(_home(two, {"a": {}, "b": {}}, maps=False)) == ["floor_heights", "receiver_heights"], "none given counts as one height"
    # Review 2026-11-11: one indoor floor and Outside is a bungalow, as Setup says ("One floor: nothing to set here");
    # by id or by name, as setup_status.indoorFloors reads it.
    for out in ({"id": "__outside__"}, {"id": "yard_floor", "name": "Garden"}):
        assert C.setup_tips(_home([{"id": "main"}, out], same, maps=False)) == []
    assert C.setup_tips(_home([{"id": "main"}, {"id": "up"}, {"id": "__outside__", "floor_to_floor_m": 3.0}], same, maps=False)) == [
        "floor_heights", "receiver_heights"], "an outdoor height is no storey's height"


def _plan(mid, w, h, sx, sy, measured=False, drawn=True, name=None):
    return ({"id": mid, "name": name or mid, "image": {"width": w, "height": h}, "receivers": [{"id": "r"}] if drawn else [], "room_bounds": {}},
            {"scale_x_m": sx, "scale_y_m": sy, **({"reference_measurements": [{}]} if measured else {})})


def test_a_plan_placed_out_of_shape_is_named_a_measured_or_empty_one_never(monkeypatch):
    """2026-11-16: a nearly square picture placed 4.0 x 5.7 m stood for months with nothing said."""
    plans = [_plan("study", 975, 945, 4.0146, 5.6793, name="Study"), _plan("true", 1131, 1600, 10.0364, 14.1983),
             _plan("near", 489, 1087, 10.5234, 22.6217), _plan("measured", 975, 945, 4.0, 5.7, measured=True),
             _plan("empty", 700, 4530, 10.0, 22.7, drawn=False), _plan("wide", 800, 800, 9.2, 8.0), _plan("bad", 0, 0, 1, 1)]
    maps, tf = [p[0] for p in plans], {p[0]["id"]: p[1] for p in plans}
    assert C.plans_out_of_shape(maps, tf) == [{"id": "study", "name": "Study", "off": -31}, {"id": "wide", "name": "wide", "off": 15}]
    assert C.plans_out_of_shape(maps, {}) == [] and C.plans_out_of_shape(None, None) == [] and C.plans_out_of_shape([None, {"id": "x"}], {"x": 3}) == []
    # The tip, last in TIPS, with the plans for its words; hidden like any other.
    from custom_components.padspan_ha import fabric_truth
    monkeypatch.setattr(fabric_truth, "metre_gauge", lambda store: {"m_per_unit": 0.01})
    h = _home([{"id": "main"}], {})
    h.data[DOMAIN][DATA_MAPS].data["maps"] = maps
    h.data[DOMAIN][DATA_MODEL].data["map_transforms"] = tf
    assert C.setup_tips(h) == ["plan_shape"] and C.TIPS[-1] == "plan_shape"
    assert _ws(h) == {"tips": ["plan_shape"], "plan_shape": C.plans_out_of_shape(maps, tf)}
    h.data[DOMAIN][DATA_SETTINGS].data["accuracy_tips_hidden"] = ["plan_shape"]
    assert _ws(h) == {"tips": []}
    for e in ("tip_shown:plan_shape", "tip_opened:plan_shape", "tip_hidden:plan_shape"):
        assert T.event_allowed(e), e


def _ws(h, admin=True):
    conn = MagicMock()
    conn.user = SimpleNamespace(is_admin=admin)
    _run(C.ws_setup_tips(h, conn, {"id": 4, "type": "padspan_ha/setup_tips"}))
    return conn.send_result.call_args[0][1]


def test_the_command_answers_administrators_and_keeps_out_what_was_hidden(monkeypatch):
    from custom_components.padspan_ha import fabric_truth
    monkeypatch.setattr(fabric_truth, "metre_gauge", lambda store: None)
    two, same = [{"id": "main"}, {"id": "up"}], {"a": {"z_m": 2.4}, "b": {"z_m": 2.4}}
    assert _ws(_home(two, same)) == {"tips": ["floor_heights", "receiver_heights", "scale"]}
    assert _ws(_home(two, same), admin=False) == {"tips": []}
    assert _ws(_home(two, same, hidden=["scale"])) == {"tips": ["floor_heights", "receiver_heights"]}
    assert _ws(_home(two, same, hidden=["all"])) == {"tips": []}
    assert C.ws_setup_tips in C.WS_COMMANDS


def test_the_hidden_tips_setting_keeps_only_known_ids():
    import inspect
    from custom_components.padspan_ha import ws_settings
    src = inspect.getsource(ws_settings)
    assert 'vol.Optional("accuracy_tips_hidden"): _LIST' in src   # a list, of a size a home has
    assert 'str(x) in _TIPS or str(x) == "all"' in src
    assert C.TIPS == T.TIP_IDS, "the tips and the report's names for them are one list"


# ── the report ──────────────────────────────────────────────────────────────
def test_the_report_counts_overlaps_and_stairs_only_where_they_apply():
    h = _report_hass()
    dom = h.data[DOMAIN]
    p = T.build_payload(h)
    assert "stairs" not in p["env"], "no 3D file loaded: nothing said"
    geo = {"Garage": _rect("main", 3.3, -16.48, 11.15, -9.03), "Laundry": _rect("main", 7.89, -9.20, 9.80, -6.08)}
    dom[DATA_MODEL].room_geometry_m = lambda: geo
    dom[DATA_HOUSE3D] = SimpleNamespace(data={"pieces": {
        "a": {"recipe": {"kind": "stairs", "params": {"to_floor": "main"}}, "label": "Stairs (AI first guess)", "floor_id": "main"}}})
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["health"]["rooms_overlap"] == 1
    assert p["env"]["stairs"] == {"total": 1, "ai_kept": 1, "within": 1, "imported": 0, "room_guess": 0}
    assert "Garage" not in json.dumps(p) and "Laundry" not in json.dumps(p), "counts, never rooms"


def test_the_new_events_are_allowed_and_nothing_else():
    for e in ("tip_shown:scale", "tip_opened:floor_heights", "tip_hidden:receiver_heights", "tip_hidden:all",
              "stair_secs:lt5", "stair_secs:gt45", "house3d_fallback_size:lt20", "house3d_fallback_size:gt150",
              "stairs_drawn", "stairs_outcome:all_ok", "stairs_outcome:some_landing", "stairs_reach:within", "stairs_shape:l2", "stairs_style:treads"):
        assert T.event_allowed(e), e
    for e in ("tip_shown:other", "tip_hidden:everything", "stair_secs:5", "house3d_fallback_size:huge", "stairs_shape:spiral", "stairs_outcome:bad"):
        assert not T.event_allowed(e), e


# ── recent fixes at work (0.38.175/176/191, the stable's field signals) ─────
def test_the_report_says_where_recent_fixes_acted(monkeypatch):
    from custom_components.padspan_ha import forensics_store
    h = _report_hass()
    dom = h.data[DOMAIN]
    p = T.build_payload(h)
    assert not {"radios_shelly_mac", "radios_area_via", "forensics_paused_licence"} & set(p["health"]), "nothing where nothing acted"
    snap = dom["snapshot_cache"][1]
    snap["ble"]["shelly_rules"] = {"mac": 2, "area_via": 0}
    dom[DATA_SETTINGS].data["forensics_enabled"] = True
    monkeypatch.setattr(forensics_store, "_recording_enabled", lambda hass: False)
    p = T.build_payload(h)
    T.assert_shareable(p)
    assert p["health"]["radios_shelly_mac"] == 2 and "radios_area_via" not in p["health"]
    assert p["health"]["forensics_paused_licence"] is True
    monkeypatch.setattr(forensics_store, "_recording_enabled", lambda hass: True)
    assert T.build_payload(h)["health"]["forensics_paused_licence"] is False
    dom[DATA_SETTINGS].data["data_mode"] = "sample"
    assert "forensics_paused_licence" not in T.build_payload(h)["health"], "only a live house can record"
    assert T.event_allowed("stale_receivers_listed")
