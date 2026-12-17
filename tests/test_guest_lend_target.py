# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A new guest stay starts with the "Send notices to" target the last stay used (views/guests.js _lendModal).

Every new stay started on "A Home Assistant notification", so the phone had to be picked again for each guest. The
dialog now starts on the newest stay's target, running or ended, while the list still offers it. RUN by
tests/js/guest_lend.mjs.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import ws_guests as W
from tests.test_guest_tags import T0, _hass, _store

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")
PIXEL, OTHER = "notify.mobile_app_pixel", "notify.mobile_app_other"
START = "padspan_ha/guest_session_start"


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "guest_lend.mjs"), str(_WWW)], capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["running", "ended", "later"])
def test_the_last_stays_target_is_already_chosen(run, case):
    assert run[case]["target"] == PIXEL and run[case]["saves"] == [{"type": START, "session": None, "target": PIXEL}]


@pytest.mark.parametrize("case", ["gone", "none", "lastWasHa"])
def test_otherwise_it_starts_on_a_home_assistant_notification(run, case):
    assert run[case]["target"] == "" and run[case]["saves"] == [{"type": START, "session": None, "target": ""}]
    assert PIXEL not in run["gone"]["offered"], "a target that is gone is not put back in the list"


def test_any_target_can_still_be_picked(run):
    assert run["picked"]["target"] == PIXEL and run["picked"]["saves"] == [{"type": START, "session": None, "target": OTHER}]


def test_the_stays_there_already_are_untouched(run):
    """Opening the dialog sends nothing and changes nothing; saving it sends the new stay alone. A running stay's own
    dialog keeps its own target, though a newer stay used another."""
    for case, got in run.items():
        assert got["untouched"] and got["stays"], case
    assert run["change"]["target"] == OTHER
    assert run["change"]["saves"] == [{"type": "padspan_ha/guest_session_update", "session": "a", "target": OTHER}]


@pytest.mark.parametrize("case,target", [("changeGone", OTHER), ("changeGoneLater", OTHER), ("changeNoList", OTHER),
                                         ("changePicked", PIXEL), ("changeToHa", ""), ("changeHa", "")])
def test_changing_a_running_stay_keeps_its_target_unless_another_is_picked(run, case, target):
    """Its phone missing from the list, or the list not there yet, saved the stay as a Home Assistant notification."""
    got = run[case]
    assert got["saves"] == [{"type": "padspan_ha/guest_session_update", "session": "a", "target": target}]
    assert len(got["offered"]) == len(set(got["offered"])), "its own target is listed once"


async def test_the_panel_gets_every_stays_target_running_and_ended(monkeypatch):
    """What the dialog reads: guests_get sends each kept stay with its own options."""
    h = _hass()
    gs = _store(h)
    for pid, target, at in (("ps_1", OTHER, T0), ("ps_2", PIXEL, T0 + 60)):
        gs.mark(pid, pid, [f"ble:{pid}"], "ibeacon", T0)
        gs.start(pid, "Sam", at, None, {"notify_target": target})
    gs.end(next(s["id"] for s in gs.active() if s["pid"] == "ps_2"), T0 + 120)

    async def _none(_h):
        return []
    monkeypatch.setattr(W, "_objects", _none)
    conn = MagicMock()
    await W.ws_guests_get(h, conn, {"id": 1, "type": "padspan_ha/guests_get"})
    sessions = conn.send_result.call_args.args[1]["sessions"]
    assert [(s["pid"], bool(s["ended"]), s["opts"]["notify_target"]) for s in sessions] == [("ps_2", True, PIXEL), ("ps_1", False, OTHER)]
