"""The Beacon improvement program joined to the Atlas's robot card and the Dreame driver (contracts §21.11.4, the
integrator's hooks §21.12 points 1-4 and 6).

- robot_vacuum_clean's three closed actions go to robot_beacon.async_act: a reading going is resumed with the caller's
  context, and the answer carries the program's block; each command the Atlas sends is noted;
- robot_vacuum_atlas's answer, from the real handler over the scripted robot, has the hand-off fixtures' key tree for a
  reading, a reading the robot did not resume from, and docked;
- the Atlas card draws them (tests/js/robovac_atlas_beacon.mjs, through createRobotCard), from the same files;
- with the DreameDriver in, a Dreame robot can pause in place and the universal tier cannot.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import robot_beacon as rb
from custom_components.padspan_ha import robot_ha as rh
from custom_components.padspan_ha import ws_robot_atlas as wra
from tests.robot_beacon_rig import Rig
from tests.robot_beacon_world import fixture, key_tree
from tests.robot_fakes import FakeBeaconHa, FakeHaVacuum
from tests.test_robot_beacon_engine import _reading
from tests.test_robot_ha import _ha
from tests.test_vacuum_run import _Conn

ROOT = Path(__file__).resolve().parents[1]
CC = ROOT / "custom_components" / "padspan_ha"
WWW = CC / "www" / "padspan-ha"
ATLAS_SRC = (CC / "ws_robot_atlas.py").read_text(encoding="utf-8")
CALLER = SimpleNamespace(id="ctx_the_screen", user_id=None)      # whoever pressed Skip at the screen
ACTS = ("beacon_skip", "beacon_bypass", "beacon_unbypass")


class _Screen(_Conn):
    def context(self, msg):
        return CALLER


async def _clean(h, **msg):
    conn = _Screen()
    h.data.get("padspan_ha", {}).pop(wra.DATA_ATLAS, None)          # never the kept answer of a moment ago
    await wra.ws_robot_vacuum_clean(h, conn, {"id": 1, **msg})
    return conn


async def _atlas(h) -> dict:
    conn = _Screen()
    h.data.get("padspan_ha", {}).pop(wra.DATA_ATLAS, None)
    await wra.ws_robot_vacuum_atlas(h, conn, {"id": 1})
    assert conn.error is None, conn.error
    return json.loads(json.dumps(conn.result))


@pytest.fixture
def rig(monkeypatch, tmp_path):
    return Rig(monkeypatch, tmp_path)


def _shape(got, want, path="answer") -> None:
    """The same keys and JSON types at every level (null where the fixture has null); lists by their first item."""
    if isinstance(want, dict):
        assert isinstance(got, dict) and set(got) == set(want), (path, sorted(got or {}), sorted(want))
        for k in want:
            _shape(got[k], want[k], f"{path}.{k}")
    elif isinstance(want, list):
        assert isinstance(got, list), path
        if got and want:
            _shape(got[0], want[0], path + "[0]")
    else:
        assert key_tree(got) == key_tree(want), (path, got, want)


# ── 1. robot_vacuum_clean's three actions ──────────────────────────────────

@pytest.mark.parametrize("action", ACTS)
async def test_each_beacon_action_goes_to_async_act_and_answers_the_atlas(rig, monkeypatch, action):
    seen = []
    real = rb.async_act

    async def spy(hass, vs, act, *, context=None):
        seen.append((act, context))
        return await real(hass, vs, act, context=context)
    monkeypatch.setattr(rb, "async_act", spy)
    rig.eng.start()
    conn = await _clean(rig.hass, action=action)
    assert conn.error is None, conn.error
    assert seen == [(action, CALLER)]
    assert conn.result["ok"] is True and "beacon" in conn.result and conn.result["shown"] is True
    assert not [c for c in rig.robot.calls if c[0] == "FORBIDDEN"]


async def test_skip_from_the_atlas_resumes_a_reading_with_the_callers_context(rig):
    got = []

    def skip_now():
        async def go():
            got.append(await _clean(rig.hass, action="beacon_skip"))
        rig.spawn(go())
    rig.robot.on_pause = lambda: rig.at(30, skip_now)
    await _reading(rig)
    assert got and got[0].error is None, got and got[0].error
    resumes = [c for c in rig.robot.calls if c[0] == "resume"]
    assert resumes and resumes[0][1] is CALLER
    assert rig.counted.count("robot_dwell:skip_pressed") == 1
    assert not [c for c in rig.robot.calls if c[0] == "FORBIDDEN"]


def test_the_schema_takes_the_three_words_and_every_send_is_noted():
    assert '"preset", "pause", "home", "beacon_skip", "beacon_bypass", "beacon_unbypass"' in ATLAS_SRC
    body = ATLAS_SRC[ATLAS_SRC.index("async def _clean("):ATLAS_SRC.index("def _refuse(")]
    assert body.index('if action.startswith("beacon_"):') < body.index('if eng.running and action == "home":')
    assert "await _beacon_act(hass, vs, action, context=context)" in body
    for send, note in (("await drv.start(context=context)", '_beacon_note(hass, vs, "preset", how="full")'),
                       ('await drv.clean_rooms(plan["ids"], context=context)',
                        '_beacon_note(hass, vs, "preset", how="rooms", preset_id=note)'),
                       ('await drv.clean_zones(plan["rects"], context=context)',
                        '_beacon_note(hass, vs, "preset", how="zones", preset_id=note)'),
                       ("await drv.control(action, context=context)", "_beacon_note(hass, vs, action)")):
        i = body.index(send)
        assert body[i + len(send):].lstrip().startswith(note), send
    read = ATLAS_SRC[ATLAS_SRC.index("async def _read("):ATLAS_SRC.index("async def atlas_read(")]
    assert '"poll_s": POLL_S,\n            "beacon": _beacon_block(hass, vs)}' in read.replace("\r\n", "\n")


async def test_the_atlas_notes_its_own_commands(rig, monkeypatch):
    noted = []
    monkeypatch.setattr(rb, "note_sent", lambda hass, vs, action, how=None, preset_id=None: noted.append((action, how)))
    rig.robot.status = "cleaning"

    async def control(action, *, context=None):
        rig.robot.calls.append(("control", action))
    monkeypatch.setattr(rig.drv, "control", control)
    monkeypatch.setattr(rig.drv, "buttons", lambda: {"pause": True, "home": True})
    conn = await _clean(rig.hass, action="pause")
    assert conn.error is None, conn.error
    assert noted == [("pause", None)]


# ── 2. robot_vacuum_atlas's answer, from the real handler ──────────────────

async def test_the_atlas_answer_while_a_reading_runs_is_the_fixture(rig):
    got = []

    def read_now():
        async def go():
            got.append(await _atlas(rig.hass))
        rig.spawn(go())
    rig.robot.on_pause = lambda: rig.at(45, read_now)
    await _reading(rig)
    want = fixture("atlas_beacon_reading.json")
    assert got, "no read during the reading"
    _shape(got[0]["beacon"], want["beacon"])
    assert got[0]["beacon"]["reading"]["n"] == 1 and got[0]["beacon"]["outing"] is True
    assert set(got[0]) == set(want)


async def test_the_atlas_answer_stuck_and_docked_are_the_fixtures(rig):
    await rig.eng.async_set({"on": True})
    rig.cfg["f1"] = "passed"
    rig.robot.resume_effect = "ignore"
    await _reading(rig)
    a = await _atlas(rig.hass)
    want = fixture("atlas_beacon_stuck.json")
    assert set(a) == set(want)
    _shape(a["beacon"], want["beacon"])
    assert a["beacon"]["stuck"]["why"] == "no_resume"


async def test_the_atlas_answer_docked_offers_bypass(rig):
    rig.eng.start()
    rig.robot.status = "docked"
    a = await _atlas(rig.hass)
    want = fixture("atlas_beacon_docked.json")
    assert set(a) == set(want)
    _shape(a["beacon"], want["beacon"])
    assert a["beacon"]["can_bypass"] is True and a["beacon"]["outing"] is False


async def test_with_the_program_off_the_atlas_answer_carries_null(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path, on=False)
    rig.robot.status = "docked"
    assert (await _atlas(rig.hass))["beacon"] is None


# ── 3. the Atlas card draws them (node) ────────────────────────────────────

def test_the_atlas_card_draws_the_reading_stuck_and_bypass():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    r = subprocess.run([node, str(ROOT / "tests" / "js" / "robovac_atlas_beacon.mjs"), str(WWW)], capture_output=True,
                       text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["cases"] == {"reading": True, "stuck": True, "docked-bypass": True}, out["failures"]


# ── 4. one set of fixtures ─────────────────────────────────────────────────

def test_the_python_and_js_sides_read_the_same_fixture_files():
    py = (ROOT / "tests" / "robot_beacon_world.py").read_text(encoding="utf-8")
    assert 'fixtures" / "robot" / "beacon"' in py or "fixtures/robot/beacon" in py
    for js in ("robovac_atlas_beacon.mjs", "robovac_beacon.mjs", "robovac_card.mjs"):
        src = (ROOT / "tests" / "js" / js).read_text(encoding="utf-8")
        assert re.search(r"fixtures/robot/\$\{name\}|fixtures/robot/beacon/|`beacon/\$\{name\}`", src), js
    assert not list((ROOT / "tests" / "js").glob("**/beacon_*.json"))


# ── 5. the DreameDriver pauses in place; the universal tier does not ───────

def test_a_dreame_robot_can_pause_in_place_and_the_universal_tier_cannot(monkeypatch):
    h, vs, reg, _rob = _ha(monkeypatch)
    vac = FakeBeaconHa(h, reg)
    dreame = rh.driver_for_entity(h, vs, vac.entity_id)
    assert dreame.kind == "dreame" and dreame.can_pause_resume() is True
    roomba = FakeHaVacuum(h, reg)
    plain = rh.driver_for_entity(h, vs, roomba.entity_id)
    assert plain.kind != "dreame" and plain.can_pause_resume() is False
