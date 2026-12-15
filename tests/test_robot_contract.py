"""The answers the UI lane codes against (robot contracts §5, §13.1-§13.2), built by the real handlers over the fakes.

Each fixture in tests/fixtures/robot/ is copied verbatim from the contracts, and the UI lane's card and its harness
read the same files. Here the real vacuum_robot_status answer for each case is held to its fixture's key tree: the
same keys, recursively, and the same JSON types wherever both sides have a value (a list by its first element). The
blocks a later package adds are left out until it lands (LATER), and the parts this package writes are compared value
for value. A drift on the Python side fails here, in the Python lane's own suite.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from custom_components.padspan_ha import ws_vacuum as wsv
from tests.robot_fakes import FakeHaVacuum, valetudo_mqtt_robot
from tests.test_robot_ha import _ha
from tests.test_vacuum_run import _ws

FIX = Path(__file__).resolve().parent / "fixtures" / "robot"
# Added by later packages (contracts §5.7-§5.8): the robot's Wi-Fi scan (WP12), the right-room score (WP13) and the
# Beacon improvement program's block (§21.7.1). Each package takes its key out of here (RL took link.kept_rooms; WP11
# the presets and the robot's segments).
LATER = {"wifi_scan", "room_score", "beacon", "furnish"}   # furnish: Build furniture from its map (2026-12-13)
LATER_LINK: set = set()


def _fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _without_later(d: dict) -> dict:
    out = {k: v for k, v in d.items() if k not in LATER}
    if isinstance(out.get("link"), dict):
        out["link"] = {k: v for k, v in out["link"].items() if k not in LATER_LINK}
    return out


def _same_tree(got, want, where="answer"):
    """Keys equal at every level; JSON types equal where neither side is null; lists by their first element."""
    if isinstance(want, dict):
        assert isinstance(got, dict), where
        assert set(got) == set(want), (where, sorted(set(got) ^ set(want)))
        for k in want:
            _same_tree(got[k], want[k], f"{where}.{k}")
    elif isinstance(want, list):
        assert isinstance(got, list), where
        if want and got:
            _same_tree(got[0], want[0], f"{where}[0]")
    elif want is not None and got is not None:
        num = (int, float)
        assert (isinstance(got, num) and isinstance(want, num) and not isinstance(got, bool)) \
            or type(got) is type(want), (where, got, want)


def _house(monkeypatch, case: str):
    h, vs, reg, rob = _ha(monkeypatch, use=None, tag="")
    FakeHaVacuum(h, reg)
    valetudo_mqtt_robot(h, reg)
    FakeHaVacuum(h, reg, "vacuum.mova_p10", name="MOVA P10 Pro Ultra", platform="dreame_vacuum", device_id="5f0c1d2e",
                 manufacturer="Dreame", battery=96)
    FakeHaVacuum(h, reg, "vacuum.roborock_s8", name="Roborock S8", platform="roborock", device_id="7e8f9a0b",
                 manufacturer="Roborock", battery=100)
    pick = {"status_unset.json": "", "status_ha_vacuum.json": "vacuum.roomba",
            "status_mqtt_suggest.json": "vacuum.valetudo_robot"}[case]
    if pick:
        vs.data["robot"]["entity"] = pick
    return h, rob


@pytest.mark.parametrize("case", ["status_unset.json", "status_ha_vacuum.json", "status_mqtt_suggest.json"])
def test_the_status_has_the_shape_the_card_reads(monkeypatch, case):
    h, rob = _house(monkeypatch, case)
    got = asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result
    want = _without_later(_fixture(case))
    _same_tree(_without_later(json.loads(json.dumps(got))), want)
    # What this package writes, value for value: the robot through Home Assistant, its state, and the picker.
    for k in ("driver", "state", "robot", "run", "use_change", "runs", "live", "presets"):
        assert got.get(k) == want.get(k), (case, k)
    if "robots" in want:
        mine = {r["entity_id"]: r for r in got["robots"]}
        for r in want["robots"]:
            if r["kind"] in ("valetudo_mqtt", "ha_vacuum", "dreame"):     # Roborock's kind is not in this beta
                assert mine[r["entity_id"]] == r
    assert rob.log == []


def test_the_fixtures_are_the_ui_lanes():
    """The eight files the UI lane copied from the contracts (feat/robot-ui), the Atlas's four (contracts §13.1) and
    the P10's zone presets (§20.2), as the UI lane has them (feat/robot-atlascard): a fixture is changed only by a
    contract change, in both lanes at once (WP11's: the contracts' §24)."""
    names = sorted(p.name for p in FIX.glob("*.json"))
    # RL's five (contracts §13.1 and §22): tests/test_robot_link.py holds the real answers to them; WP11's Atlas
    # answers and the P10's zones status: tests/test_robot_atlas.py and this file; WP14UI's two setup statuses
    # (§25.1): tests/test_robot_dreame.py. recorded_clean.json is no answer: a clean played back (test_robot_recorded_clean.py).
    assert names == ["atlas_cleaning.json", "atlas_docked.json", "atlas_errors.json", "atlas_hidden.json",
                     "atlas_location_run.json", "commit_relinked.json", "errors.json", "preview_fit.json",
                     "preview_fit_floor.json", "preview_no_fit.json", "recorded_clean.json", "status_dreame.json",
                     "status_dreame_mapping.json", "status_dreame_setup.json",
                     "status_dreame_zones.json", "status_ha_vacuum.json", "status_mqtt_suggest.json",
                     "status_rest.json", "status_roborock_no_rcm.json", "status_unset.json",
                     "vacuum_status_linked.json"]
    errors = _fixture("errors.json")
    for code in ("no_runs", "no_entity", "unavailable", "robot_busy", "not_vacuum", "ha_refused", "not_supported",
                 "map_unknown"):
        assert code in errors["worded"], code                               # every WP4 code has the card's words
    for code in ("not_confirmed", "too_many_zones", "no_zones", "no_preset", "preset_stale", "no_robot"):
        assert code in errors["worded"], code                               # and every WP11 code


# ── the Atlas's robot card (WP11, contracts §4.9, §13.1) ────────────────────

@pytest.mark.parametrize("case, robot", [
    ("atlas_docked.json", {"battery": 100}),
    ("atlas_cleaning.json", {"status": "cleaning", "flag": "discharging", "battery": 81}),
    ("atlas_location_run.json", {"status": "moving", "flag": "discharging", "battery": 74}),
    ("atlas_hidden.json", None),
])
def test_the_atlas_answers_are_the_fixtures(monkeypatch, case, robot):
    from custom_components.padspan_ha import vacuum_run as vr
    from custom_components.padspan_ha import ws_robot_atlas as wra
    from custom_components.padspan_ha.util import AddressRefused
    from tests.test_robot_atlas import _rest, _running
    h, vs, rob = _rest(monkeypatch, **(robot or {}))
    if robot is None:
        async def gone(*a, **kw):
            raise AddressRefused("PadSpan does not fetch from that address")
        monkeypatch.setattr(vr, "robot_call", gone)

    async def go():
        if case == "atlas_location_run.json":
            _running(h, vs)._task = asyncio.get_running_loop().create_future()
        try:
            return (await _ws(wra.ws_robot_vacuum_atlas, h)).result
        finally:
            vr.engine(h, vs)._task = None
    got, want = json.loads(json.dumps(asyncio.run(go()))), _fixture(case)
    assert got.pop("beacon", None) is None          # the Beacon program's block (§21.7.2): null with the program off
    _same_tree(got, want)
    assert got == want


def _blocks(answer: dict, keys=("presets", "zone_rooms", "segments")) -> dict:
    return {k: answer[k] for k in keys if k in answer}


def test_the_presets_blocks_have_the_shape_the_card_reads(monkeypatch):
    """The blocks WP11 writes into the status (contracts §5.7, §20.2), held to the fixtures' key trees: a robot running
    Valetudo with its own rooms (status_rest) and the owner's P10 with an unsaved map, cleaning zones of PadSpan's
    rooms (status_dreame_zones; the Dreame driver itself is its own package, so a fake of its interface here)."""
    from tests.test_robot_atlas import _p10, _rest
    rest = _fixture("status_rest.json")
    h, vs, rob = _rest(monkeypatch, presets=rest["presets"]["list"])
    got = json.loads(json.dumps(asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result))
    _same_tree(_blocks(got), _blocks(rest))
    zones = _fixture("status_dreame_zones.json")
    h, vs, rob = _p10(monkeypatch, presets=zones["presets"]["list"])
    got = json.loads(json.dumps(asyncio.run(_ws(wsv.ws_vacuum_robot_status, h, rooms=True)).result))
    _same_tree(_blocks(got), _blocks(zones))
    assert got["presets"] == zones["presets"]                                   # its preset kept as the editor sent it
