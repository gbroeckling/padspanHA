# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Easing out the calibration points PadSpan takes by itself from pinned beacons (the owner, 2026-12-12: "see if you can
ease your way out of this, and fix it in the future", "Don't screw up peoples houses!").

A new house never starts taking them. A house that has them keeps every one, keeps taking them as before, and its owner
is told once, with a button to stop. Off means off, whatever else is on. A switch nobody pressed is never reported as
somebody's choice.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.padspan_ha import settings_store as ss
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_CALIBRATION, DATA_MODEL, DATA_SETTINGS, DOMAIN
from custom_components.padspan_ha.presence_coordinator import PresenceCoordinator

_CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
AUTO = {"id": "a1", "label": "[auto] Bag", "device_id": "bag"}
MINE = {"id": "m1", "label": "By the sofa", "device_id": "bag"}
ROBOVAC = {"id": "r1", "label": "[robot] rr_1 Kitchen (tag 0.1 m above the floor)", "device_id": "rt"}


async def _start(loaded, points, first_run=False):
    """The settings as Home Assistant has them after a start: loaded, then calibration's points seen."""
    store = ss.SettingsStore.__new__(ss.SettingsStore)
    store.hass, saved = None, []
    store.store = SimpleNamespace(async_load=AsyncMock(return_value=copy.deepcopy(loaded)),
                                  async_save=AsyncMock(side_effect=lambda d: saved.append(copy.deepcopy(d))))

    async def _first():
        return first_run
    store._first_run = _first
    await store.async_load()
    await store.async_auto_points_once(points)
    return store, saved


# ── who takes them ───────────────────────────────────────────────────────────

async def test_a_new_house_never_starts_taking_them():
    store, saved = await _start(None, [], first_run=True)
    assert store.data["beacon_auto_calibrate"] is False and store.data["beacon_auto_by"] == "start"
    assert saved[-1]["beacon_auto_calibrate"] is False
    assert ss.DEFAULT_SETTINGS["beacon_auto_calibrate"] is False          # and a factory reset is a new house


OLD = {"beacon_auto_calibrate": True, "quiet_mode": True}                 # settings from before: on, as everybody's was


async def test_a_house_that_never_took_one_stops_before_it_starts():
    for points in ([], [MINE, ROBOVAC]):
        store, _ = await _start(OLD, points)
        assert store.data["beacon_auto_calibrate"] is False and store.data["beacon_auto_by"] == "start"


async def test_a_house_with_only_automatic_points_stays_exactly_as_it_was():
    points = [dict(AUTO, id=f"a{i}") for i in range(350)]
    was = copy.deepcopy(points)
    for old in (OLD, {"quiet_mode": True}):                               # a file without the key: on by default then too
        store, _ = await _start(old, points)
        assert store.data["beacon_auto_calibrate"] is True and store.data["beacon_auto_by"] == "kept"
        assert store.data["beacon_auto_told"] is False and points == was


async def test_an_off_somebody_pressed_stays_off_and_is_theirs():
    store, _ = await _start({"beacon_auto_calibrate": False}, [AUTO])
    assert store.data["beacon_auto_calibrate"] is False and store.data["beacon_auto_by"] == "chosen"


async def test_it_is_looked_at_once():
    store, saved = await _start(OLD, [AUTO])
    n = len(saved)
    await store.async_auto_points_once([])                                # the points gone later: nobody's switch moves
    assert len(saved) == n and store.data["beacon_auto_calibrate"] is True
    again, _ = await _start(saved[-1], [])
    assert again.data["beacon_auto_calibrate"] is True and again.data["beacon_auto_by"] == "kept"
    # A new house where somebody turned it on keeps it on.
    chosen, _ = await _start({"beacon_auto_calibrate": True, "beacon_auto_by": "chosen"}, [])
    assert chosen.data["beacon_auto_calibrate"] is True and chosen.data["beacon_auto_by"] == "chosen"


async def test_settings_lost_with_the_points_still_there_keep_taking_them():
    store, _ = await _start(None, [AUTO], first_run=False)
    assert store.data["beacon_auto_calibrate"] is True and store.data["beacon_auto_by"] == "kept"


async def test_calibration_that_could_not_be_read_decides_nothing(tmp_path):
    """Its file was moved aside, so "none here" is not known: the house stays as it was until its points are seen."""
    (tmp_path / ".storage").mkdir()

    async def _exec(fn, *a):
        return fn(*a)
    hass = SimpleNamespace(config=SimpleNamespace(path=lambda *p: str(tmp_path.joinpath(*p))), async_add_executor_job=_exec)
    store = ss.SettingsStore.__new__(ss.SettingsStore)
    store.hass, store.store = hass, SimpleNamespace(async_save=AsyncMock())
    store.data = {"beacon_auto_calibrate": True, "beacon_auto_by": ""}
    aside = tmp_path / ".storage" / "padspan_ha.calibration.unreadable.2026-12-14"
    aside.write_text("[]", encoding="utf-8")
    await store.async_auto_points_once([])
    assert store.data == {"beacon_auto_calibrate": True, "beacon_auto_by": ""} and not store.store.async_save.await_count
    await store.async_auto_points_once([AUTO])                            # put back: seen
    assert store.data == {"beacon_auto_calibrate": True, "beacon_auto_by": "kept"}
    aside.unlink()
    store.data = {"beacon_auto_calibrate": True, "beacon_auto_by": ""}
    await store.async_auto_points_once([])
    assert store.data == {"beacon_auto_calibrate": False, "beacon_auto_by": "start"}
    init = (_CC / "__init__.py").read_text(encoding="utf-8")
    # The start's load goes through calibration's one loader (calibration_store.async_get_store); whichever load makes
    # the store asks it with the points as read, before the store is in hass.data (its own mark makes it once).
    at = init.index("async def _init_calibration")
    assert "await _cal_store(hass)" in init[at:init.index("return (DATA_CALIBRATION", at)]
    cal_src = (_CC / "calibration_store.py").read_text(encoding="utf-8")
    steps = cal_src[cal_src.index("async def _async_once_steps"):cal_src.index("async def async_get_store")]
    assert "async_auto_points_once(cal_store.data" in steps
    getter = cal_src[cal_src.index("async def async_get_store"):]
    assert "await cal_store.async_setup_fast()\n        await _async_once_steps(hass, cal_store)" in getter


# ── a restore, a Bright import ───────────────────────────────────────────────

def test_a_restore_keeps_a_press_made_here_and_never_tells_twice():
    live = {"beacon_auto_calibrate": False, "beacon_auto_by": "chosen", "beacon_auto_told": True}
    old_backup = {"beacon_auto_calibrate": True}
    got = ss.auto_points_restored(live, dict(old_backup))
    assert got["beacon_auto_calibrate"] is False and got["beacon_auto_by"] == "chosen" and got["beacon_auto_told"] is True


def test_an_older_houses_backup_on_a_new_house_is_that_house_again():
    live = {"beacon_auto_calibrate": False, "beacon_auto_by": "start", "beacon_auto_told": False}
    got = ss.auto_points_restored(live, {"beacon_auto_calibrate": True})
    assert got["beacon_auto_by"] == ""                                    # looked at again, with the points restored
    assert ss.auto_points_stamp(got, [AUTO]) and got["beacon_auto_calibrate"] is True and got["beacon_auto_by"] == "kept"
    none = ss.auto_points_restored(live, {"beacon_auto_calibrate": True})
    assert ss.auto_points_stamp(none, [MINE]) and none["beacon_auto_calibrate"] is False
    # A backup that says who chose it is taken at its word.
    said = {"beacon_auto_calibrate": True, "beacon_auto_by": "chosen", "beacon_auto_told": False}
    assert ss.auto_points_restored(live, dict(said)) == said


def test_a_restore_looks_again_once_everything_is_back():
    src = (_CC / "ws_backup.py").read_text(encoding="utf-8")
    assert src.index("auto_points_restored(store_obj.data or {}, data)") < src.index("async_auto_points_once(")


def _restored(monkeypatch, live, stores, points):
    """A real restore (ws_backup) of these stores over a house with these settings and points."""
    import homeassistant.helpers.storage as _hs
    from custom_components.padspan_ha import ws_backup
    from tests.test_conversion import _FakeStore, _run
    from tests.test_telemetry import _hass as _thass
    _FakeStore.saved = {}
    monkeypatch.setattr(_hs, "Store", _FakeStore)

    async def _backups(_h):
        return {"backups": [{"id": "bk1", "created_at": "2026-11-01T00:00:00+00:00", "version": "0.38.200", "note": "", "map_images": {}, "stores": stores}]}
    monkeypatch.setattr(ws_backup, "_load_backups", _backups)
    h = _thass()
    store = ss.SettingsStore.__new__(ss.SettingsStore)
    store.hass, store.data = None, {**ss.DEFAULT_SETTINGS, **live}
    store.store = SimpleNamespace(async_save=AsyncMock())
    h.data[DOMAIN][DATA_SETTINGS] = store
    h.data[DOMAIN][DATA_CALIBRATION] = SimpleNamespace(data={"points": list(points), "model": {}}, rf_points_changed=lambda: None)
    _run(ws_backup.ws_store_backup_restore(h, MagicMock(), {"id": 1, "backup_id": "bk1", "store_keys": list(stores)}))
    data = h.data[DOMAIN][DATA_SETTINGS].data
    return data["beacon_auto_calibrate"], data["beacon_auto_by"], len(h.data[DOMAIN][DATA_CALIBRATION].data["points"])


def test_a_real_restore_of_an_older_backup(monkeypatch):
    from custom_components.padspan_ha.const import CALIBRATION_STORE_KEY, SETTINGS_STORE_KEY
    old = {SETTINGS_STORE_KEY: {"quiet_mode": True, "beacon_auto_calibrate": True}}
    with_points = {**old, CALIBRATION_STORE_KEY: {"points": [MINE, AUTO], "model": {}}}
    # On a new house: the older house again, its points and all.
    assert _restored(monkeypatch, {}, with_points, []) == (True, "kept", 2)
    # Its settings alone, with none of those points here: still never starts.
    assert _restored(monkeypatch, {}, old, [MINE]) == (False, "start", 1)
    # Switched off here since: off it stays.
    assert _restored(monkeypatch, {"beacon_auto_by": "chosen"}, with_points, [AUTO]) == (False, "chosen", 2)


# ── off means off ────────────────────────────────────────────────────────────

def _coord(**settings):
    hass, cal, model = MagicMock(), MagicMock(), MagicMock()
    cal.async_add_point = AsyncMock()
    model.beacon_positions_m.return_value = {"ble:B1": {"x_m": 2.0, "y_m": 3.0, "room": "Kitchen"}}
    hass.data = {DOMAIN: {DATA_CALIBRATION: cal, DATA_MODEL: model, DATA_SETTINGS: SimpleNamespace(data=settings)}}
    return PresenceCoordinator(hass), cal


BUF = {"s1": [-60.0] * 3, "s2": [-70.0] * 3}


@pytest.mark.parametrize("settings, taken", [
    ({"beacon_auto_calibrate": True, "beacon_auto_by": "kept"}, 1),
    ({"beacon_auto_calibrate": True, "beacon_auto_by": "chosen", "adaptive_learning_enabled": True}, 1),
    # The house's choice not made yet (settings from before 0.38.353, points not looked at): none, switch on or not.
    ({"beacon_auto_calibrate": True, "beacon_auto_by": ""}, 0),
    ({"beacon_auto_calibrate": True}, 0),
    ({"beacon_auto_calibrate": False}, 0),
    ({"beacon_auto_calibrate": False, "adaptive_learning_enabled": True}, 0),
    ({"adaptive_learning_enabled": True}, 0),
    ({}, 0),
])
async def test_off_takes_none_with_adaptive_learning_on_or_off(settings, taken):
    pin = {"room": "Kitchen", "x_m": 1.0, "y_m": 2.0, "floor_id": "f1"}
    coord, cal = _coord(**settings)
    coord._beacon_autocal_buf = {"ble:B1": copy.deepcopy(BUF)}
    await coord._inject_beacon_calibration(time.monotonic() + 1e6, {"ble:B1": pin}, {"ble:B1": {"room": "Kitchen", "address": "B1"}}, {}, {})
    assert cal.async_add_point.await_count == taken
    # A map save (a restore, a revert) takes none either, from what was gathered before the press.
    coord, cal = _coord(**settings)
    coord._beacon_autocal_buf = {"ble:B1": copy.deepcopy(BUF)}
    assert await coord.inject_immediate_calibration([{"key": "ble:B1"}], "m1", "f1", {}) == taken
    assert cal.async_add_point.await_count == taken


async def test_readings_gathered_before_the_press_are_dropped():
    coord, _cal = _coord(beacon_auto_calibrate=False)
    coord._beacon_autocal_buf = {"ble:B1": copy.deepcopy(BUF)}
    await coord._inject_beacon_calibration(time.monotonic() + 1e6, {}, {}, {}, {})
    assert coord._beacon_autocal_buf == {}


def test_only_the_two_paths_in_the_coordinator_make_such_a_point():
    makers = {p.name for p in _CC.glob("*.py") if re.search(r'"label": f"\[auto\]', p.read_text(encoding="utf-8"))}
    assert makers == {"presence_coordinator.py"}
    src = (_CC / "presence_coordinator.py").read_text(encoding="utf-8")
    assert src.count('"label": f"[auto]') == 2 and src.count("if not self._auto_points_on():") == 2


# ── chosen, or never looked at ───────────────────────────────────────────────

def test_a_press_is_remembered_as_a_choice():
    from tests.test_enhanced_security import _set
    for on in (True, False):
        data, _conn = _set(False, True, beacon_auto_calibrate=on)
        assert data["beacon_auto_calibrate"] is on and data["beacon_auto_by"] == "chosen"
    for other in ({"quiet_mode": True}, {"beacon_auto_told": True}):
        assert _set(False, True, **other)[0].get("beacon_auto_by") in (None, "start")


@pytest.mark.parametrize("settings, word", [
    ({"beacon_auto_calibrate": False, "beacon_auto_by": "start"}, None),          # a new house: nothing to say
    ({"beacon_auto_calibrate": True, "beacon_auto_by": "kept"}, "kept"),          # on, and nobody's choice
    ({"beacon_auto_calibrate": True, "beacon_auto_by": "chosen"}, "on"),
    ({"beacon_auto_calibrate": False, "beacon_auto_by": "chosen"}, "off"),
    ({"beacon_auto_calibrate": True, "beacon_auto_by": ""}, "waiting"),           # on, the choice not made: none taken
    ({"beacon_auto_calibrate": False, "beacon_auto_by": ""}, None),
    ({}, None),
])
def test_the_report_says_whether_anybody_chose_it(settings, word):
    assert T.auto_points_word(settings) == word
    assert "beacon_auto_calibrate" not in T._FEATURE_FLAGS                        # on for nobody's reason is no feature in use


def test_the_report_s_words_are_one_closed_list_everywhere():
    """Every word auto_points_word can send is in AUTO_POINTS_WORDS, the server's stats count exactly those, and the
    Install Base names each."""
    root = Path(__file__).resolve().parents[1]
    sent = {T.auto_points_word({"beacon_auto_calibrate": on, "beacon_auto_by": by})
            for on in (True, False, None) for by in ("", "start", "kept", "chosen", None)} - {None}
    assert sent == set(T.AUTO_POINTS_WORDS), sent
    php = (root / "server" / "stats.php").read_text(encoding="utf-8")
    listed = re.search(r"\$k === 'auto_points'\) \{ if \(in_array\(\$v, array\(([^)]*)\)", php).group(1)
    assert set(re.findall(r"'(\w+)'", listed)) == set(T.AUTO_POINTS_WORDS)
    ib = (_CC / "www" / "padspan-ha" / "views" / "installbase.js").read_text(encoding="utf-8")
    assert all(f'"auto_points:{w}":' in ib for w in T.AUTO_POINTS_WORDS)


# The kinds of house the re-check used -> (settings, the one rule's answer, points taken by the poll, the switch's
# label, what a press sends). "undecided": from before 0.38.353, Auto-Cal never turned off, a calibration file set
# aside, so the choice stays open: none taken, and the switch never reads ON.
KINDS = {
    "decided on": ({"beacon_auto_calibrate": True, "beacon_auto_by": "chosen"}, "on", 1, "ON", False),
    "decided off": ({"beacon_auto_calibrate": False, "beacon_auto_by": "chosen"}, "off", 0, "OFF", True),
    "kept": ({"beacon_auto_calibrate": True, "beacon_auto_by": "kept"}, "on", 1, "ON", False),
    "new house": ({"beacon_auto_calibrate": False, "beacon_auto_by": "start"}, "off", 0, "OFF", True),
    "undecided": ({"beacon_auto_calibrate": True, "beacon_auto_by": ""}, "waiting", 0, "OFF", True),
}


@pytest.mark.parametrize("kind", sorted(KINDS))
async def test_the_switch_shows_what_the_poll_does_in_every_kind_of_house(kind):
    """One rule (settings_store.auto_points_state) for the poll and the switch: the switch reads ON exactly when the
    poll takes points; the settings the panel gets carry it; nothing about the points changes."""
    from custom_components.padspan_ha.ws_common import _get_settings
    settings, state, taken, _label, _press = KINDS[kind]
    assert ss.auto_points_state(settings) == state
    coord, cal = _coord(**settings)
    assert coord._auto_points_on() is (taken == 1)
    coord._beacon_autocal_buf = {"ble:B1": copy.deepcopy(BUF)}
    pin = {"room": "Kitchen", "x_m": 1.0, "y_m": 2.0, "floor_id": "f1"}
    await coord._inject_beacon_calibration(time.monotonic() + 1e6, {"ble:B1": pin}, {"ble:B1": {"room": "Kitchen", "address": "B1"}}, {}, {})
    assert cal.async_add_point.await_count == taken
    hass = MagicMock()
    hass.data = {DOMAIN: {DATA_SETTINGS: SimpleNamespace(data={**ss.DEFAULT_SETTINGS, **settings})}}
    sent = _get_settings(hass)
    assert sent["_auto_points"] == state and (sent["_auto_points"] == "on") is (taken == 1)


def test_one_press_on_the_undecided_switch_turns_it_on_as_a_choice():
    """The press sends the opposite of what the switch reads: in the undecided house it reads OFF, so one press turns it
    on, as somebody's choice, and the poll takes points from then on. A decided house's press is unchanged."""
    from tests.test_enhanced_security import _set
    for kind, (settings, _state, _taken, _label, press) in KINDS.items():
        data, _conn = _set(False, True, beacon_auto_calibrate=press)
        assert data["beacon_auto_by"] == "chosen" and data["beacon_auto_calibrate"] is press, kind
        assert ss.auto_points_state(data) == ("on" if press else "off"), kind


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_beacon_tune_s_switch_reads_the_server_s_answer_and_says_when_it_waits():
    r = subprocess.run([shutil.which("node"), str(Path(__file__).parent / "js" / "auto_cal_switch.mjs"), str(_CC / "www" / "padspan-ha"),
                        json.dumps({k: {**v[0], "_auto_points": v[1]} for k, v in KINDS.items()})],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    for kind, (_s, state, _taken, label, press) in KINDS.items():
        assert got[kind]["label"] == label and got[kind]["press"] == {"beacon_auto_calibrate": press}, (kind, got[kind])
        waits = "Waiting for your choice: PadSpan takes no points by itself until you turn Auto-Cal on."
        assert (got[kind]["note"] == waits) is (state == "waiting"), (kind, got[kind])
    # An answer from before _auto_points: the switch alone, as before.
    assert got["_old"]["label"] == "ON" and got["_old"]["press"] == {"beacon_auto_calibrate": False}


def test_the_summaries_never_count_the_old_default_as_a_choice():
    src = (Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py").read_text(encoding="utf-8")
    assert 'k == "beacon_auto_calibrate"' in src
    php = (Path(__file__).resolve().parents[1] / "server" / "stats.php").read_text(encoding="utf-8")
    assert "beacon_auto_calibrate" in php


# ── told once ────────────────────────────────────────────────────────────────

async def test_calibration_says_how_many_there_are(monkeypatch):
    from custom_components.padspan_ha import ws_calibration as wc
    from custom_components.padspan_ha.calibration_store import CalibrationStore
    cal = CalibrationStore.__new__(CalibrationStore)
    cal.data = {"points": [MINE, ROBOVAC, AUTO, dict(AUTO, id="a2"), dict(AUTO, id="a3", device_id="tag")]}
    assert wc._auto_points(cal) == {"beacons": 2, "points": 3}
    cal.data = {"points": [MINE]}
    assert wc._auto_points(cal) == {"beacons": 0, "points": 0}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_card_tells_its_owner_once_and_changes_nothing_by_itself():
    r = subprocess.run([shutil.which("node"), str(Path(__file__).parent / "js" / "auto_points_card.mjs"), str(_CC / "www" / "padspan-ha")],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["failures"] == [] and set(out["cases"]) == {"told", "stop", "keep", "off", "nobody_else", "leftovers"}
