# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The guided Setup (views/setup.js): one ordered sequence over the existing
setup tools — plan, scale, floors and heights, rooms, receivers and their
heights, calibration.

tests/js/guided_setup.mjs runs the view under the DOM shim: the current step
for a house at every stage, resume, skip, each step opening its own tool, the
bar back and the report's counters. Here: the step list is the server's, the
stored progress is cleaned, the counters are allowed, and the entry points
(Overview's Getting started, Mapping, Who's where) lead to it while the old
wizards stay where they were.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import setup_checks, telemetry
from custom_components.padspan_ha import ws_settings as WS

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _read(rel: str) -> str:
    return (_WWW / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "guided_setup.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix,least", [("derive:", 13), ("resume:", 3), ("skip:", 4), ("view:", 7),
                                          ("open:", 7), ("bar:", 3), ("done:", 3), ("phone:", 9), ("walk:", 6), ("signals:", 7)])
def test_the_setup(run: dict, prefix: str, least: int) -> None:
    got = {k: v for k, v in run["cases"].items() if k.startswith(prefix)}
    assert len(got) >= least, f"{prefix} ran {len(got)} of {least}: {sorted(run['cases'])}"
    bad = [f for f in run["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def test_the_steps_are_the_servers() -> None:
    # 2026-11-13: the order lives in setup_status.js (Setup, Getting started and the Setup Wizard read it there).
    m = re.search(r"export const SETUP_STEPS = \[([^\]]*)\]", _read("views/setup_status.js"))
    assert "export const SETUP_STEPS = STATUS.SETUP_STEPS;" in _read("views/setup.js")
    assert m and tuple(re.findall(r'"([a-z_]+)"', m.group(1))) == setup_checks.SETUP_STEPS


def test_the_phone_step_counts_phones_and_watches_only() -> None:
    """2026-11-21, "Track your phone or watch": done with one phone or watch PadSpan follows as someone's, as the
    engine counts them (obj_is_identified): a device with an IRK, or a Companion-app phone tracked (its iBeacon key
    labelled or followed, and sent by a BLE Transmitter sensor). A labelled iBeacon tag is not a phone."""
    pt = setup_checks.phones_tracked
    uuid = "6a1b2c3d-0000-4000-8000-123456789abc"
    sensor = [f"{uuid}-100-40004 friendly_name: Pixel BLE Transmitter"]
    assert pt([], {}, [], []) == []
    assert pt([{"name": "Kim's watch", "canonical_id": "irk:1"}], {}, [], []) == [{"name": "Kim's watch", "how": "key"}]
    key = f"IBEACON:{uuid.upper()}:100:40004"
    assert pt([], {key: {"label": "Sam's Pixel"}}, [], sensor) == [{"name": "Sam's Pixel", "how": "app"}]
    assert pt([], {}, [key], sensor) == [{"name": key, "how": "app"}]                 # followed, never named
    tag = "IBEACON:FDA50693-A4E2-4FB1-AFCF-C6EB07647825:1:2"
    assert pt([], {tag: {"label": "Keys"}}, [tag], sensor) == []                       # a beacon tag, no phone sends it
    assert pt([], {"AA:BB:CC:DD:EE:FF": {"label": "Keys"}}, [], sensor) == []          # a labelled tag by its address
    both = pt([{"name": "Sam's Pixel", "canonical_id": "irk:2"}], {key: {"label": "sam's pixel"}}, [key], sensor)
    assert both == [{"name": "Sam's Pixel", "how": "key"}]                             # one phone, once
    assert pt("x", None, "y", None) == []


def test_the_phone_step_is_asked_of_the_server_and_read_in_sample_mode() -> None:
    assert setup_checks.ws_setup_phones in setup_checks.WS_COMMANDS
    panel = _read("panel.js")
    assert 'this._callWS({ type: "padspan_ha/setup_phones" })' in panel and "this._getSetupPhones()," in panel
    assert " setup_phones " in panel[panel.index("const READS = new Set("):panel.index("const READS = new Set(") + 2000]
    assert 'ctx.actions.callWS({ type: "padspan_ha/setup_phones" })' in _read("views/setup.js")


def test_the_calibration_threshold_is_the_stores() -> None:
    assert "export const CAL_POINTS_NEEDED = 5;" in _read("views/setup.js")
    src = (_ROOT / "custom_components" / "padspan_ha" / "calibration_store.py").read_text(encoding="utf-8")
    assert "if points < 5:" in src


def test_stored_progress_is_cleaned() -> None:
    c = setup_checks.clean_setup_progress
    assert c({"at": "rooms", "skipped": ["calibration", "scale", "x", 3], "done": True}) == \
        {"at": "rooms", "skipped": ["scale", "calibration"], "done": True}
    assert c({"at": "<script>", "skipped": "scale", "done": 1}) == {"at": None, "skipped": [], "done": False}
    assert c("nonsense") == {"at": None, "skipped": [], "done": False}
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("setup_progress"): _MAP' in src      # a dict, of a size a home has
    assert 'payload["setup_progress"] = clean_setup_progress(msg["setup_progress"])' in src
    # Like onboarding_completed: the panel writes it as anyone goes through setup.
    assert "setup_progress" in WS._EVERYONE_KEYS


def test_the_report_counts_steps_skips_and_finishing() -> None:
    for s in setup_checks.SETUP_STEPS:
        assert telemetry.event_allowed(f"setup_step:{s}") and telemetry.event_allowed(f"setup_skip:{s}")
    assert telemetry.event_allowed("setup_done")
    for e in ("setup_step:other", "setup_skip:", "setup_done:x", "setup_step:plan:1"):
        assert not telemetry.event_allowed(e), e
    assert "setup" in telemetry.VIEWS          # tab:setup and ui_error:setup


def test_the_next_buttons_are_counted_summed_and_labelled() -> None:
    """2026-11-13: the "Next: …" buttons from one step to the next (maps.js _goStep), which was pressed."""
    import importlib.util
    for s in telemetry.SETUP_NEXT:
        assert telemetry.event_allowed(f"setup_next:{s}")
    assert not telemetry.event_allowed("setup_next:other")
    summary = Path(__file__).resolve().parents[1] / "server" / "telemetry_summary.py"
    if not summary.is_file():
        pytest.skip("no server/ in this tree (the Bright derivation carries none)")
    spec = importlib.util.spec_from_file_location("telemetry_summary", summary)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    assert S._SETUP_NEXT == tuple(f"setup_next:{s}" for s in telemetry.SETUP_NEXT)
    assert 'ctx.actions.telemetryEvent("setup_next:" + step)' in _read("views/maps.js")
    assert 'a === "setup_next"' in _read("views/installbase.js")


def test_entry_points() -> None:
    panel = _read("panel.js")
    assert 'setup:        "./views/setup.js",' in panel
    assert '"devices", "setup"]);' in panel                    # reached by link when out of the menu
    # Owner's D4 (2026-11-13): a menu tab at the top of the build group until every step is done (menu_more_tools.mjs runs it).
    assert '["setup","Setup",' in panel[panel.index("const MENU = ["):panel.index("];", panel.index("const MENU = ["))]
    assert 'if (!this._setupInMenu()) out.delete("setup");' in panel
    assert "showView: (id, opts) => {" in panel
    # The Overview's Getting started: Open Setup, and each step's bar back to it.
    assert '{"data-getting-started":"setup"' in panel and 'this.state.view = "setup";' in panel
    # 2026-11-13: each Getting started step opens as Setup's own Start does (setup.js openStep), with its door counted.
    assert 'if (s.step) { this._ctx().actions.openSetupStep(s.step, null, "getting_started"); return; }' in panel
    assert "VIEWS.setup.returnBar(this._ctx())" in panel
    assert "this.state._setupReturn = null;   // a menu pick" in panel
    # Mapping: a Setup button beside Refresh, the tab bar as it was.
    maps = _read("views/maps.js")
    assert '"data-setup-link":"maps"' in maps and 'onclick:()=>ctx.actions.showView("setup")}, t("Setup"))' in maps
    # 2026-11-13, D7: Mapping's Atlas tab reads "Atlas builder" (its id stays "lights").
    assert '[["library",t("Library")],["upload",t("Upload")],["edit",t("Edit")],["stack",t("Line up floors")],["rooms",t("Layout")],["lights",t("Atlas builder")],["export",t("Export")],["help",t("Help")]]' in maps
    # A new install's Who's where: Make it a map lands in Setup.
    assert 'mapBtn.addEventListener("click", () => ctx.actions.showView("setup"));' in _read("views/whos_where.js")
    # No floor plans yet: one way in, not two. The empty state's Start Setup
    # Wizard is Setup's first step (the wizard at step 1, with the bar), and
    # the header's Setup is left out over it; a build without Setup (Bright)
    # opens the wizard as before.
    assert 'const _noPlansYet = activeTab === "library" && !maps.length && ctx.state.dataMode === "live";' in maps
    assert "...(_setupShown && !_noPlansYet" in maps
    start = maps.split('startBtn.setAttribute("data-maps-start", "setup");')[1].split("empty.appendChild(startBtn);")[0]
    assert 'ctx.actions.openSetupStep("plan");' in start and "ctx.state._mapsWizard = { step: 1, mapId: null };" in start
    # mapId: the rooms helper's saved plan; door (2026-11-13): Getting started's, counted at a first scale's Save.
    assert 'openSetupStep: (id, mapId=null, door=null)=>{' in panel and "m.openStep(this._ctx(), id, mapId, door)" in panel
    # The old wizards stay reachable directly.
    assert '"Start Setup Wizard"' in maps and '"+ Add a floor"' in maps
    assert "🧭 Guided calibration" in _read("views/calibration.js")


def test_classified_for_bright() -> None:
    assert 'setup:       "presence",' in _read("views/editions.js")
