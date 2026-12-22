# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Door/window barrier project, step 4: live attenuation resolution.

docs/IDEA_DOOR_WINDOW_BARRIERS.md step 4 — a linked barrier's
attenuation_dbm is overridden server-side, once, in
`PresenceCoordinator._resolve_door_attenuation`: closed keeps the authored
value, open drops to ~0, debounced across 2 consecutive polls so a flapping
sensor can't jitter the solver right at a transition. Since 2026-12-21 that is
whatever the door is made of (the door picker offers every material, and a
low-E glass slider costs more than a steel door); before, only a metal one.
An unlinked door/window must be left exactly as authored, always.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from custom_components.padspan_ha.const import DOMAIN, DATA_SETTINGS
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator


def make_coordinator() -> PresenceCoordinator:
    hass = MagicMock()
    st = MagicMock()
    st.data = {}
    hass.data = {DOMAIN: {DATA_SETTINGS: st}}
    return PresenceCoordinator(hass)


def metal_barrier(entity_id: str = "binary_sensor.front_door") -> dict:
    return {
        "points": [(0.0, 0.0), (1.0, 0.0)],
        "attenuation_dbm": 12.0,
        "material": "metal",
        "floor_id": "main",
        "linked_entity_id": entity_id,
    }


def set_state(coord: PresenceCoordinator, entity_id: str, state: str | None, attributes: dict | None = None) -> None:
    if state is None:
        coord.hass.states.get.return_value = None
        return
    mock_state = MagicMock()
    mock_state.state = state
    if attributes is not None:
        mock_state.attributes = attributes
    coord.hass.states.get.return_value = mock_state


def poll(coord: PresenceCoordinator, bar: dict, state: str, attributes: dict | None = None) -> float:
    """One poll: the barrier rebuilt as drawn, the state read, the attenuation the solver gets."""
    coord._rf_barriers = [dict(bar)]
    set_state(coord, bar["linked_entity_id"], state, attributes)
    coord._resolve_door_attenuation()
    return coord._rf_barriers[0]["attenuation_dbm"]


# ── debounce: a single reading never applies ────────────────────────────────

def test_a_single_open_reading_does_not_flip_the_attenuation():
    coord = make_coordinator()
    coord._rf_barriers = [metal_barrier()]
    set_state(coord, "binary_sensor.front_door", "on")

    coord._resolve_door_attenuation()

    assert coord._rf_barriers[0]["attenuation_dbm"] == 12.0


def test_two_consecutive_open_readings_drop_attenuation_to_zero():
    coord = make_coordinator()
    coord._rf_barriers = [metal_barrier()]
    set_state(coord, "binary_sensor.front_door", "on")

    coord._resolve_door_attenuation()
    coord._rf_barriers = [metal_barrier()]  # rebuilt fresh each poll
    coord._resolve_door_attenuation()

    assert coord._rf_barriers[0]["attenuation_dbm"] == 0.0


def test_closing_again_needs_two_more_consecutive_readings():
    coord = make_coordinator()
    eid = "binary_sensor.front_door"

    # Two "on" polls confirm open.
    for _ in range(2):
        coord._rf_barriers = [metal_barrier(eid)]
        set_state(coord, eid, "on")
        coord._resolve_door_attenuation()
    assert coord._rf_barriers[0]["attenuation_dbm"] == 0.0

    # A single "off" reading must not restore it yet.
    coord._rf_barriers = [metal_barrier(eid)]
    set_state(coord, eid, "off")
    coord._resolve_door_attenuation()
    assert coord._rf_barriers[0]["attenuation_dbm"] == 0.0

    # A second consecutive "off" reading confirms closed.
    coord._rf_barriers = [metal_barrier(eid)]
    set_state(coord, eid, "off")
    coord._resolve_door_attenuation()
    assert coord._rf_barriers[0]["attenuation_dbm"] == 12.0


# ── scope: only a linked barrier is ever touched, of any material ────────────

def test_an_unlinked_barrier_is_left_exactly_as_authored():
    coord = make_coordinator()
    bar = metal_barrier()
    bar["linked_entity_id"] = None
    coord._rf_barriers = [bar]
    set_state(coord, "binary_sensor.front_door", "on")

    coord._resolve_door_attenuation()

    assert coord._rf_barriers[0]["attenuation_dbm"] == 12.0
    coord.hass.states.get.assert_not_called()


def test_a_linked_door_of_any_material_opens():
    for material, db in (("custom", 12.0), ("glass_low_e", 15.0), ("concrete", 8.0)):
        coord = make_coordinator()
        bar = {**metal_barrier(), "material": material, "attenuation_dbm": db}
        coord._rf_barriers = [bar]
        set_state(coord, "binary_sensor.front_door", "on")
        coord._resolve_door_attenuation()
        assert coord._rf_barriers[0]["attenuation_dbm"] == db, "one open reading is not enough"
        coord._rf_barriers = [{**bar}]
        coord._resolve_door_attenuation()
        assert coord._rf_barriers[0]["attenuation_dbm"] == 0.0, material


def test_a_missing_or_unknown_ha_state_leaves_attenuation_untouched():
    coord = make_coordinator()
    coord._rf_barriers = [metal_barrier()]
    set_state(coord, "binary_sensor.front_door", None)

    coord._resolve_door_attenuation()

    assert coord._rf_barriers[0]["attenuation_dbm"] == 12.0


# ── a sensor that reads backwards, and a cover (2026-12-21) ──────────────────

def test_an_inverted_linked_door_is_read_the_right_way_round():
    """The owner's two garage doors: metal, linked to contact sensors that read backwards (invert_state). The panel
    drew them right; positioning took them as open while shut and shut while open, since 2026-09-11."""
    coord = make_coordinator()
    bar = {**metal_barrier("binary_sensor.garage_contact"), "invert_state": True, "name": "Door - Wall (Garage)"}
    assert [poll(coord, bar, "on") for _ in range(2)] == [12.0, 12.0], "on, read backwards: shut"
    assert not coord._rules_did - {"door_inverted"}
    assert [poll(coord, bar, "off") for _ in range(2)] == [12.0, 0.0], "off, read backwards: open, after two polls"
    assert "door_inverted" in coord._rules_did and "door_open_nonmetal" not in coord._rules_did, "metal"
    assert [poll(coord, bar, "on") for _ in range(2)] == [0.0, 12.0]
    plain = {**bar, "invert_state": False}
    coord = make_coordinator()
    assert [poll(coord, plain, "on") for _ in range(2)] == [12.0, 0.0], "a sensor not marked reads as it always did"
    assert "door_inverted" not in coord._rules_did


def test_a_door_linked_to_a_cover_opens_while_open_or_moving():
    """A garage door linked to its opener (a cover): open while any part of it is or it moves, as the panel draws
    it; before, only "on"/"off" were read, so it never opened. A cover reports its own position: never flipped."""
    coord = make_coordinator()
    bar = {**metal_barrier("cover.garage_door"), "invert_state": True, "name": "Garage door"}
    assert [poll(coord, bar, "closed", {"current_position": 0}) for _ in range(2)] == [12.0, 12.0]
    assert [poll(coord, bar, "opening", {"current_position": 10}) for _ in range(2)] == [12.0, 0.0]
    assert poll(coord, bar, "open", {"current_position": 40}) == 0.0
    assert poll(coord, bar, "open", {}) == 0.0, "no position: its state"
    assert coord._rules_did >= {"door_cover_open"} and "door_inverted" not in coord._rules_did
    assert [poll(coord, bar, "closed", {}) for _ in range(2)] == [0.0, 12.0]
    assert [poll(coord, bar, "unavailable", {}) for _ in range(3)] == [12.0] * 3, "no reading: as drawn"


def poll_all(coord: PresenceCoordinator, bars: list[dict], state: str) -> list[float]:
    """One poll of several walls on one sensor."""
    coord._rf_barriers = [dict(b) for b in bars]
    set_state(coord, bars[0]["linked_entity_id"], state)
    coord._resolve_door_attenuation()
    return [b["attenuation_dbm"] for b in coord._rf_barriers]


def test_walls_on_one_sensor_change_together_every_poll():
    """The sensor is read once a poll and its two readings in a row decide for every wall on it: before, the
    debounce stepped once per wall, so with three walls a first "on" gave 12 / 0 / 0."""
    coord = make_coordinator()
    bars = [metal_barrier(), {**metal_barrier(), "points": [(1.0, 0.0), (2.0, 0.0)]},
            {**metal_barrier(), "points": [(2.0, 0.0), (3.0, 0.0)]}]
    assert poll_all(coord, bars, "on") == [12.0] * 3
    assert poll_all(coord, bars, "on") == [0.0] * 3
    assert poll_all(coord, bars, "off") == [0.0] * 3
    assert poll_all(coord, bars, "off") == [12.0] * 3


def test_a_flipped_wall_and_a_plain_one_on_one_sensor_both_confirm():
    """One sensor on two walls, one marked Invert: both change after two readings, each its own way (before, the
    two readings it was stepped with differed every poll and neither ever changed)."""
    coord = make_coordinator()
    bars = [metal_barrier(), {**metal_barrier(), "invert_state": True, "points": [(1.0, 0.0), (2.0, 0.0)]}]
    assert poll_all(coord, bars, "on") == [12.0, 12.0]
    assert poll_all(coord, bars, "on") == [0.0, 12.0], "on: the plain wall open, the flipped one shut"
    assert poll_all(coord, bars, "off") == [0.0, 12.0]
    assert poll_all(coord, bars, "off") == [12.0, 0.0], "off: the plain wall shut, the flipped one open"


def test_a_window_is_counted_apart_from_a_door_and_metal_apart_from_the_rest():
    coord = make_coordinator()
    win = {**metal_barrier("binary_sensor.deck_slider"), "material": "glass_low_e", "attenuation_dbm": 15.0,
           "name": "Deck slider"}
    assert [poll(coord, win, "on") for _ in range(2)] == [15.0, 0.0]
    assert coord._rules_did == {"window_open_nonmetal"}
    coord = make_coordinator()
    assert [poll(coord, metal_barrier(), "on") for _ in range(2)] == [12.0, 0.0]
    assert not coord._rules_did, "a metal door opened before this release too: no word"


def test_the_linked_door_words_are_closed_counted_once_a_day_and_named():
    from pathlib import Path

    from custom_components.padspan_ha import telemetry as T
    from custom_components.padspan_ha import vacuum_import as vi
    assert sorted(T.LINKED_DOOR_WORDS) == sorted(f"{k}_{w}" for k in ("door", "window")
                                                 for w in ("open_nonmetal", "inverted", "cover_open"))
    for name in T.LINKED_DOOR_EVENTS:
        assert T.event_allowed(name), name
    assert not T.event_allowed("linked_doors:Garage") and not T.event_allowed("linked_doors:")
    coord = make_coordinator()
    coord._rules_did = {"door_inverted", "window_cover_open", "not_a_word"}
    seen = []
    orig = vi.count_event_daily
    vi.count_event_daily = lambda h, e: seen.append(e)
    try:
        coord._count_room_rules()
    finally:
        vi.count_event_daily = orig
    assert sorted(seen) == ["linked_doors:door_inverted", "linked_doors:window_cover_open"]
    env = T._rooms_and_walls(None, [  # noqa: SLF001
        {"material": "metal", "linked_entity_id": "binary_sensor.a", "invert_state": True},
        {"material": "metal", "linked_entity_id": "binary_sensor.b", "invert_state": True},
        {"material": "glass", "linked_entity_id": "binary_sensor.c"}, {"material": "stud"}])
    assert env == {"wall_classes": {"metal": 2, "glass": 1, "interior": 1}, "linked_walls": {"metal": 2, "glass": 1},
                   "inverted_walls": 2}
    T.assert_shareable({"schema": 1, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60",
                        "usage": {n: 1 for n in T.LINKED_DOOR_EVENTS}, "env": env})
    root = Path(__file__).resolve().parents[1]
    ib = (root / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    assert all(f'"{n}":' in ib for n in T.LINKED_DOOR_EVENTS) and "linked_walls: " in ib and "inverted_walls: " in ib
    import importlib.util
    path = root / "server" / "telemetry_summary.py"
    if not path.is_file():
        return
    spec = importlib.util.spec_from_file_location("telemetry_summary", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    text = "\n".join(mod.linked_doors_section({"a": {"env": env}}, [{"install_id": "a", "usage": {"linked_doors:door_inverted": 3}}]))
    assert "metal 2 (1 installs)" in text and "sensor reads backwards: 2 in 1 installs" in text and "linked_doors:door_inverted" in text
    assert "linked_doors_section(latest, reports)" in path.read_text(encoding="utf-8")


def test_the_server_reads_a_linked_opening_as_the_panel_does():
    """materials.opening_open is light_codes.openingOpen: the same answer on both sides for every reading. A state
    that is no reading (unavailable, unknown) is None on the server, which keeps the wall as drawn."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    import pytest

    from custom_components.padspan_ha.materials import opening_open
    cases = [(e, s, p, inv) for e, states in (("binary_sensor.d", ("on", "off")), ("cover.g", ("open", "closed", "opening",
             "closing"))) for s in states for p in (None, 0, 30) for inv in (False, True)]
    for e in ("binary_sensor.d", "cover.g"):
        for s in ("unavailable", "unknown", "locked"):
            assert opening_open(e, s, None, True) is None and opening_open(e, s) is None, (e, s)
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    url = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
           / "light_codes.js").resolve().as_uri()
    script = (f"const {{ openingOpen }} = await import({json.dumps(url)});\n"
              f"const cases = {json.dumps(cases)};\n"
              "console.log(JSON.stringify(cases.map(([e, s, p, inv]) => openingOpen({entity_id: e, state: s, position: p}, inv))));")
    res = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    panel = json.loads(res.stdout.strip().splitlines()[-1])
    for (e, s, p, inv), want in zip(cases, panel):
        assert opening_open(e, s, p, inv) is want, (e, s, p, inv, want)
