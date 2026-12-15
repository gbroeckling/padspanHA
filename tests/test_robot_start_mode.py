# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The robovac card's "New cleans start as" (robot_ha.START_MODES; views/robovac_mode.js startRow).

2026-12-14, the owner: "Maybe like a default mode slider on the robovac card so the user can pick how it starts new runs.
Vacuum, mop, both, last". Every way PadSpan starts a clean sets the robovac's own cleaning-mode select first: Full house,
a preset as zones, as its own rooms or as Home Assistant's areas, a room's button, rooms picked then Go, and the card's
Start where it begins a new clean. Last used (the default) sends what it always sent. The card itself is RUN by
tests/js/robovac_start_mode.mjs.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import robot_presets as rp
from custom_components.padspan_ha import vacuum_run as vr
from custom_components.padspan_ha import ws_vacuum as wsv
from tests.robot_fakes import ha_error
from tests.test_robot_area_map import _robot
from tests.test_robot_atlas import _clean, _ha_calls, _p10
from tests.test_robot_ha import CTX, _wsc
from tests.test_robot_parity import ROBO, _clean as _clean_areas

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_SCRIPT = Path(__file__).parent / "js" / "robovac_start_mode.mjs"
_NODE = shutil.which("node")
SEL = "select.mova_p10_cleaning_mode"
OPTIONS = ["sweeping", "mopping", "sweeping_and_mopping"]
OWN_ROOMS = {3: "Hall", 5: "Den", 7: "Den"}


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["choices", "marked", "place", "offered", "none", "save", "failed", "second", "who", "pick", "languages"])
def test_the_control_on_the_card(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def _select(h, device="5f0c1d2e", platform="dreame_vacuum", now="mopping", options=OPTIONS):
    """The robovac's own cleaning-mode select, left on mopping."""
    rh.registry(None).add(SEL, platform, f"{device}_cleaning_mode", device, translation_key="cleaning_mode")
    h.states.set(SEL, now, {"options": list(options)})
    h.services.handlers[("select", "select_option")] = lambda d: h.states.set(d["entity_id"], d["option"], {"options": list(options)})


def _p10_mode(monkeypatch, mode, **kw):
    h, vs, _rob = _p10(monkeypatch, **kw)
    _select(h)
    if mode:
        vs.data["robot"]["start_mode"] = mode
    return h, vs


def _start(h):
    return asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start"))


def _services(h):
    return [c["service"] for c in _ha_calls(h)]


WAYS = {
    "full house": (None, lambda h: _clean(h, action="preset", preset_id="full", confirm=True), "start"),
    "a preset as zones": (None, lambda h: _clean(h, action="preset", preset_id="p_000001", confirm=True), "vacuum_clean_zone"),
    "a preset as its own rooms": (OWN_ROOMS, lambda h: _clean(h, action="preset", preset_id="p_000001", confirm=True),
                                  "vacuum_clean_segment"),
    "a room's button": (None, lambda h: _clean(h, action="preset", preset_id="room:z:Den", confirm=True), "vacuum_clean_zone"),
    "rooms picked, then Go": (None, lambda h: _clean(h, action="preset", preset_id=rp.PICKED, confirm=True,
                                                     room_ids=["room:z:Den", "room:z:Hall"]), "vacuum_clean_zone"),
    "Start on the card": (None, _start, "start"),
}


@pytest.mark.parametrize("way", WAYS)
def test_every_clean_padspan_starts_sets_the_mode_first(monkeypatch, way):
    rooms, press, service = WAYS[way]
    h, _vs = _p10_mode(monkeypatch, "vacuum", rooms=rooms)
    assert press(h).error is None
    assert _services(h) == ["select_option", service]
    first = _ha_calls(h)[0]
    assert first["data"] == {"entity_id": SEL, "option": "sweeping"} and first["context"] is CTX


@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("mode", [None, "last"])
def test_last_used_sends_what_it_always_sent(monkeypatch, way, mode):
    rooms, press, service = WAYS[way]
    h, _vs = _p10_mode(monkeypatch, mode, rooms=rooms)
    assert press(h).error is None
    assert _services(h) == [service] and h.states.get(SEL).state == "mopping"


def test_a_preset_through_home_assistants_room_cleaning_sets_the_mode_first(monkeypatch):
    h, vs, reg, calls, _vac, _ents = _robot(monkeypatch)
    dev = reg.entries[ROBO]["device_id"]
    _select(h, dev, reg.entries[ROBO]["platform"])
    vs.data["robot"]["start_mode"] = "vacuum"
    assert _clean_areas(h, preset_id="room:a:Kitchen", ok_areas=True).error is None
    assert _services(h)[-2:] == ["select_option", "clean_area"] and h.states.get(SEL).state == "sweeping" and len(calls) == 1


@pytest.mark.parametrize("kw", [
    {"activity": "paused"},                                   # Start goes on with the clean it holds
    {"activity": "cleaning"},
    {"activity": "returning"},                                # it may go on with the clean it left
])
def test_start_on_a_clean_already_begun_leaves_its_mode_alone(monkeypatch, kw):
    h, _vs = _p10_mode(monkeypatch, "vacuum", **kw)
    assert _start(h).error is None
    assert _services(h) == ["start"] and h.states.get(SEL).state == "mopping"


def test_start_on_a_clean_held_on_its_dock_leaves_its_mode_alone(monkeypatch):
    # Dreame's own `paused` while Home Assistant says docked.
    h, _vs = _p10_mode(monkeypatch, "vacuum")
    st = h.states.get("vacuum.mova_p10")
    h.states.set("vacuum.mova_p10", "docked", {**st.attributes, "paused": True})
    assert _start(h).error is None and _services(h) == ["start"]


def test_pause_and_dock_never_set_a_mode(monkeypatch):
    for action in ("pause", "home"):
        h, _vs = _p10_mode(monkeypatch, "vacuum")
        assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action=action)).error is None
        assert "select_option" not in _services(h)


def test_a_mode_refused_starts_nothing(monkeypatch):
    def refuse(data):
        raise ha_error(HomeAssistantError)("no")
    for press in (_start, WAYS["full house"][1]):
        h, _vs = _p10_mode(monkeypatch, "vacuum")
        h.services.handlers[("select", "select_option")] = refuse
        err = press(h).error
        assert err[0] == "mode_not_set" and "was not started" in err[1] and _services(h) == ["select_option"]


@pytest.mark.parametrize("state,options", [("unavailable", OPTIONS), ("mopping", ["mopping"])])
def test_a_mode_that_cannot_be_set_starts_nothing_and_says_so(monkeypatch, state, options):
    # Home Assistant skips an unavailable entity without a word: the clean would go out in the mode it was left in.
    for press in (_start, WAYS["full house"][1]):
        h, _vs = _p10_mode(monkeypatch, "vacuum")
        h.states.set(SEL, state, {"options": list(options)})
        err = press(h).error
        assert err[0] == "mode_not_set" and "was not started" in err[1] and _services(h) == []


def test_a_chip_pressed_before_the_start_is_that_cleans_mode(monkeypatch):
    h, _vs = _p10_mode(monkeypatch, "vacuum")
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start", mode_picked="mop")).error is None
    assert _services(h) == ["start"] and h.states.get(SEL).state == "mopping"
    h, _vs = _p10_mode(monkeypatch, "vacuum")
    assert _clean(h, action="preset", preset_id="full", confirm=True, mode_picked="mop").error is None
    assert _services(h) == ["start"]
    # Something changed the mode since the press: the one pressed is set, never just left as found.
    h, _vs = _p10_mode(monkeypatch, "vacuum")
    assert asyncio.run(_wsc(wsv.ws_vacuum_robot_control, h, action="start", mode_picked="vacuum")).error is None
    assert _services(h) == ["select_option", "start"] and h.states.get(SEL).state == "sweeping"


def test_start_on_its_dock_with_an_error_shown_sets_the_mode_too(monkeypatch):
    h, _vs = _p10_mode(monkeypatch, "vacuum")
    st = h.states.get("vacuum.mova_p10")
    h.states.set("vacuum.mova_p10", "error", {**st.attributes, "docked": True})
    assert _start(h).error is None and _services(h) == ["select_option", "start"]
    # Off its dock an error may be a clean it goes on with: left alone.
    h, _vs = _p10_mode(monkeypatch, "vacuum")
    h.states.set("vacuum.mova_p10", "error", {**st.attributes, "docked": False})
    assert _start(h).error is None and _services(h) == ["start"]


@pytest.mark.parametrize("key,options,vacuum,both", [
    ("work_mode", ["vacuum_and_mop", "vacuum", "mop", "mop_after_vacuum"], "vacuum", "vacuum_and_mop"),     # Ecovacs
    ("operation_mode", ["vacuum", "mop", "vacuum_then_mop"], "vacuum", "vacuum_then_mop"),                  # Valetudo over MQTT
    ("cleaning_mode", ["vacuum", "vac_and_mop", "mop", "custom"], "vacuum", "vac_and_mop"),                 # Roborock
])
def test_another_makers_setting_is_found_by_what_it_offers(monkeypatch, key, options, vacuum, both):
    h, vs, _rob = _p10(monkeypatch)
    reg = rh.registry(None)
    reg.add("select.mova_p10_water", "x", "5f0c1d2e_water", "5f0c1d2e", translation_key="water")
    h.states.set("select.mova_p10_water", "low", {"options": ["low", "high"]})
    sel = f"select.mova_p10_{key}"
    reg.add(sel, "x", f"5f0c1d2e_{key}", "5f0c1d2e", translation_key=key)
    h.states.set(sel, "mop", {"options": options})
    h.services.handlers[("select", "select_option")] = lambda d: h.states.set(d["entity_id"], d["option"], {"options": options})
    vs.data["robot"]["start_mode"] = "vacuum"
    d = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h)).result["driver"]
    assert d["start_mode"] == "vacuum" and d["start_modes"] == ["vacuum", "mop", "both"]
    assert _start(h).error is None and _services(h) == ["select_option", "start"]
    assert _ha_calls(h)[0]["data"] == {"entity_id": sel, "option": vacuum}
    assert vr.driver_for(h, vs).start_modes()["both"] == both


def test_mop_on_a_roborock_mops_only(monkeypatch):
    """Its list has vac_and_mop before mop: read as "mop", Mop would vacuum as well."""
    assert [rh.mode_kind(o) for o in ("vacuum", "vac_and_mop", "mop", "vac_followed_by_mop", "custom")] == [
        "vacuum", "both", "mop", "then", None]
    h, _vs = _p10_mode(monkeypatch, "mop")
    _select(h, now="vacuum", options=["vacuum", "vac_and_mop", "mop", "custom"])
    assert _start(h).error is None and h.states.get(SEL).state == "mop"


def test_a_setting_gone_or_shorter_than_it_was_never_starts_in_the_old_mode(monkeypatch):
    h, vs, _rob = _p10(monkeypatch)                              # the choice saved, the setting gone (disabled in Home Assistant)
    vs.data["robot"]["start_mode"] = "vacuum"
    assert _start(h).error[0] == "mode_not_set" and _services(h) == []
    d = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h)).result["driver"]
    assert d["start_mode"] == "vacuum"                           # the card still shows it, with Last used to get out
    # Its mop off just now, the list shorter: still found, and set.
    h, vs, _rob = _p10(monkeypatch)
    sel, opts = "select.mova_p10_work_mode", ["vacuum", "vacuum_and_mop"]
    rh.registry(None).add(sel, "x", "5f0c1d2e_work_mode", "5f0c1d2e", translation_key="work_mode")
    h.states.set(sel, "vacuum_and_mop", {"options": opts})
    h.services.handlers[("select", "select_option")] = lambda d: h.states.set(d["entity_id"], d["option"], {"options": opts})
    vs.data["robot"]["start_mode"] = "vacuum"
    assert _start(h).error is None and h.states.get(sel).state == "vacuum"


def test_the_server_and_the_card_read_an_option_the_same_way():
    options = ["vac_and_mop", "vac_followed_by_mop", "mop_followed_by_vac", "custom", "sweeping", "mopping", "sweeping_and_mopping", "mopping_after_sweeping", "vacuum", "mop", "vacuum_and_mop",
               "vacuum_then_mop", "mop_after_vacuum", "mop_then_vacuum", "low", "", "Vacuuming", "customized_cleaning"]
    if _NODE is None:
        pytest.skip("node is not installed")
    js = ("const M = await import(process.argv[1]); console.log(JSON.stringify(JSON.parse(process.argv[2]).map(M.kindOf)));")
    r = subprocess.run([_NODE, "--input-type=module", "-e", js, (_WWW / "views" / "robovac_mode.js").as_uri(), json.dumps(options)],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [rh.mode_kind(o) for o in options]


def test_the_atlas_card_is_told_the_standing_choice_only_where_there_is_one(monkeypatch):
    from custom_components.padspan_ha import ws_robot_atlas as wra
    h, vs = _p10_mode(monkeypatch, None)
    assert "start_mode" not in asyncio.run(wra._read(h, None))
    vs.data["robot"]["start_mode"] = "vacuum"
    assert asyncio.run(wra._read(h, None))["start_mode"] == "vacuum"


def test_a_robovac_with_no_such_setting_starts_as_before(monkeypatch):
    h, vs, _rob = _p10(monkeypatch)
    assert "start_mode" not in vs.data["robot"]                  # never offered, so never saved
    assert _start(h).error is None and _services(h) == ["start"]


def test_the_status_gives_the_choice_and_what_the_robovac_offers(monkeypatch):
    h, _vs = _p10_mode(monkeypatch, None)
    d = asyncio.run(_wsc(wsv.ws_vacuum_robot_status, h)).result["driver"]
    assert d["start_mode"] == "last" and d["start_modes"] == ["vacuum", "mop", "both"]
    d = asyncio.run(_wsc(wsv.ws_vacuum_robot_start_mode_set, h, mode="mop")).result["driver"]
    assert d["start_mode"] == "mop" and _services(h) == []          # saved, the robovac sent nothing
