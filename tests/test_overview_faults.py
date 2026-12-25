# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Overview's and the panel shell's faults from the interface review (2026-12-24; the owner: "Fix all of them").

Each fault, run on the shipped code by tests/js/overview_faults.mjs:

  pill     the phone's red alarm pill did nothing when tapped: it now opens the menu drawer at the alarm list, its
           Reset in reach, and every button in the phone's top bar has an action
  place    the Flat map drew every device on a made-up spiral round the mean of its room's corners (outside an L): now
           the one rule every map goes by (room_spot.js placeDevices): the server's position, else a spot in its room
  zoom     the Flat map could not be pinched and held every touch: now pan_zoom.js (wheel, drag, pinch, double-tap,
           keys) with minus, Reset zoom and plus buttons; one finger scrolls the page until the map is zoomed in
  hit      a tap where a device's name lay over a receiver opened the receiver: one hit rule for both maps
           (marker_groups.js hitOf), and a name is a box that takes a tap between its letters
  tracker  with "Show the Atlas as Overview" on, Live Tracker's map was empty: it now comes from overview.js renderMap
  wall     on an Overview wall the Flat map button changed every other screen and not the wall: it is wall-hidden
  reset    the Overview's Reset saved defaults for every screen at once: it asks first, in the panel's own sheet

The opt-in report counts each (telemetry.OVERVIEW_UI_EVENTS): the alarm pill opened, the Flat map zoomed by wheel,
pinch, keys or a button, a Flat-map device placed by its position or by its room.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "overview_faults.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=180)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["pill:", "place:", "zoom:", "hit:", "tracker:", "wall:", "reset:"])
def test_each_fault_is_fixed(run, prefix):
    names = [n for n in run["cases"] if n.startswith(prefix)]
    assert names, f"no case named {prefix!r}: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(run["cases"][n] for n in names) and not bad, json.dumps(bad, indent=1, ensure_ascii=False)[:3000]


def test_every_case_passes(run):
    assert not run["failures"], json.dumps(run["failures"][:6], indent=1, ensure_ascii=False)
    assert len(run["cases"]) >= 14


def test_the_report_words_are_a_closed_list_each_sent_by_the_panel():
    want = {f"overview_ui:{w}" for w in ("alarm_pill", "flat_zoom_wheel", "flat_zoom_pinch", "flat_zoom_keys",
                                         "flat_zoom_button", "flat_place_position", "flat_place_room")}
    assert T.OVERVIEW_UI_EVENTS == want and all(T.event_allowed(e) for e in want)
    for bad in ("overview_ui:", "overview_ui:flat_zoom_", "overview_ui:flat_place_Kitchen", "overview_ui:alarm_pill:2"):
        assert not T.event_allowed(bad), bad
    panel = (_WWW / "panel.js").read_text(encoding="utf-8")
    pv = (_WWW / "views" / "plan_viewer.js").read_text(encoding="utf-8")
    pz = (_WWW / "views" / "pan_zoom.js").read_text(encoding="utf-8")
    assert 'this._telemetryEvent("overview_ui:alarm_pill");' in panel
    # The Flat map sends "overview_ui:flat_zoom_" + the way pan_zoom.js tells, and "overview_ui:flat_place_" + by.
    assert 'telemetryOnce("overview_ui:flat_zoom_" + way)' in pv and 'telemetryOnce("overview_ui:flat_zoom_button")' in pv
    assert 'telemetryOnce("overview_ui:flat_place_" + by)' in pv
    ways = set(re.findall(r'told\("([a-z]+)"\)', pz)) | set(re.findall(r'opts\.onZoom\(\s*"([a-z]+)"', pz))
    assert ways == {"wheel", "pinch", "keys", "button"}, ways
    assert {f"overview_ui:flat_zoom_{w}" for w in ways} <= T.OVERVIEW_UI_EVENTS
    assert set(re.findall(r'by: "([a-z]+)"', (_WWW / "views" / "room_spot.js").read_text(encoding="utf-8"))) == {"position", "room"}


def test_the_report_summary_names_each_word():
    import importlib.util
    spec = importlib.util.spec_from_file_location("ts_overview_ui", _ROOT / "server" / "telemetry_summary.py")
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    assert set(ts._OVERVIEW_UI) == T.OVERVIEW_UI_EVENTS
    lines = ts.overview_ui_section([{"install_id": "a", "usage": {"overview_ui:alarm_pill": 2, "overview_ui:flat_zoom_pinch": 1}},
                                    {"install_id": "b", "usage": {"overview_ui:alarm_pill": 1}}])
    text = "\n".join(lines)
    assert lines[0].startswith("Overview: phone alarm pill opened")
    assert re.search(r"alarm_pill\s+3\s+2 installs", text) and re.search(r"flat_zoom_pinch\s+1\s+1 installs", text)
    assert ts.overview_ui_section([])[-1].strip() == "none reported"
    assert "overview_ui_section(reports)" in (_ROOT / "server" / "telemetry_summary.py").read_text(encoding="utf-8")
