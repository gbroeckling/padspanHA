# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Live Aboard's compass and "Where your house is" (views/live_aboard_where.js).

The owner, 2026-12-22: "why does pressing and holding on the compass symbol
not bring up a card to set the orientation of the house, and also show the gps
coordinates? And other related location info".

tests/js/live_aboard_compass.mjs runs the real 3D view under the DOM shim: a
tap is still north up, a press held still for the Atlas's hold (HOLD_MS) and
let go opens the card without turning the view, a drag round is still a spin;
the card reads where the top of the plan faces, with the North setting's
number (any step), Home Assistant's home, elevation, time zone, the GPS Bridge
and the sun, each drawn again only when it changed; its stepper only
previews, its Save is the compass's own (the host's saveNorth, then Undo),
and a step made while it saves stays tried; it closes like the pill,
and as the view goes home by itself; no host Save means no stepper; north is
anyone's to save while Enhanced security is off (as in Settings, and the
server's rule), and under it an administrator's, nobody else offered a Save on
the card or the needle's pill; a fall back to the flat Atlas leaves nothing behind;
a wall
gets no links and no coordinates (only that the location is set, and its
time zone), saves nothing on a stray touch and saves by the card's own Save;
the links are an administrator's; what Home Assistant lacks is said so. Held here too: the report's words on both sides and on the install
base page and the summary, one save path, the GPS Bridge link's way in.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import telemetry as T
from tests.test_telemetry import _hass

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_NODE = shutil.which("node")


def _js(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def harness() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "live_aboard_compass.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["gesture:", "card:", "save:", "rules:", "missing:", "words:", "report:"])
def test_the_compass_harness_covers_each_part(harness, prefix) -> None:
    got = {k: v for k, v in harness["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(harness['cases'])}"
    bad = [f for f in harness["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)


def test_every_compass_case_passes(harness) -> None:
    assert not harness["failures"], json.dumps(harness["failures"][:4], indent=2, ensure_ascii=False)


def test_one_save_path_and_no_calls_of_its_own() -> None:
    """The card's Save is the compass's saveNorth (the host's saveNorth, then
    Undo): the card module never writes, never calls Home Assistant, and the
    view hands it saveNorth itself. A tap elsewhere that closes it presses
    nothing on the house, as the pill's does."""
    where = _js(_VIEWS / "live_aboard_where.js")
    for bad in ("callWS", "wsCall", "settings_set", "saveNorthCb", "fabric_bearing_deg:"):
        assert bad not in where, bad
    la = _js(_VIEWS / "live_aboard.js")
    assert 'save: () => saveNorth().then((ok) => { if (ok) showSend("house3d_compass:north_saved"); return ok; }),' in la
    assert la.count("whereCard = WHERE.createWhereCard(") == 1
    assert ("if (!path.includes(pill) && !path.includes(compassEl) && !(whereCard && path.includes(whereCard.el)))"
            " { northDismissed = e; cancelNorth(); }") in la
    # A Save only where it can work, for the card and the pill: the host's, and anyone's unless Enhanced security is on
    # (then an administrator's), as the server holds it (ws_common.require_admin_if_enhanced) and as in Settings.
    assert ("const northSavable = () => typeof saveNorthCb === \"function\" && !!houseP\n"
            "    && (houseP.admin === true || !(houseP.settings3d && houseP.settings3d.enhanced_security === true));") in la
    assert "canSave: northSavable() }" in la and "if (!northSavable()) { cancelNorth();" in la
    assert "pillBtns[0].hidden = !northSavable();" in la and ".la3d .la3d-north button[hidden]{display:none}" in la
    # The sidebar hands the view the switch (Mapping hands it every setting).
    assert "enhanced_security: s.enhanced_security," in _js(_WWW / "lights_panel.js")
    # The hold is the Atlas's own, timed by the browser's stamps (no timer of the view's). The 3D view's imports start
    # together (tests/test_first_open.py pairs each name with the file that exports it): HOLD_MS with lights_map.js's.
    assert "  { withoutGone, isTapLight, roomAggregate, openRoomSheet, HOLD_MS, menuRows },\n" in la
    assert "  import(`./lights_map.js${_shared}`),\n" in la
    assert "held = !moved && stampOf(ev) - spin.t0 >= HOLD_MS;" in la
    assert "else if (held && WHERE) openWhere(false);" in la


def test_north_up_and_compass_words_are_written_once() -> None:
    """A tap and Enter on the compass are one north up (northUp); the plans
    tool's "1.4 m east" turns the bearing into a direction through
    fabric_compass.js, as the card's words do, never with its own arithmetic."""
    la = _js(_VIEWS / "live_aboard.js")
    assert la.count("function northUp(){") == 1 and la.count("northUp();") == 2
    assert la.count("HOUSE.northUpTheta(bearingNow())") == 2, "both inside northUp"
    nu = la[la.index("function northUp(){"):]
    assert nu.index("ownCam();") < nu.index("\n  }")
    plans = _js(_VIEWS / "live_aboard_plans.js")
    mw = plans[plans.index("export function moveWords("):]
    mw = mw[:mw.index("\n}\n")]
    assert "COMPASS.compassPoint(COMPASS.azimuthOf([dx, dy], bearing))" in mw and "atan2" not in mw
    assert "bearing: () => bearingNow()," in la and "compass: () => HOUSE.fabricCompass" not in la
    where = _js(_VIEWS / "live_aboard_where.js")
    assert "COMPASS.compassPoint(COMPASS.azimuthOf([0, -1], b))" in where


def test_the_links_go_where_they_say() -> None:
    """The GPS Bridge link opens Settings → Tracking on its card (a ?part=
    link opens the folded section it is in); the sidebar hands the view the
    GPS Bridge's origin, as Mapping does with every setting."""
    show = _js(_VIEWS / "live_aboard_show.js")
    assert 'gps_bridge: { view: "settings", tab: "presence", part: "gps_bridge" },' in show
    settings = _js(_VIEWS / "settings.js")
    assert 'put("integrations", el("div",{class:"card","data-focus-part":"gps_bridge"}, [' in settings
    assert "if (reveal === key || (part && cards.some(c => FOCUS.pickPart(c, part)))) _foldSave(key, true);" in settings
    lp = _js(_WWW / "lights_panel.js")
    assert "fabric_origin_lat: s.fabric_origin_lat, fabric_origin_lon: s.fabric_origin_lon," in lp
    where = _js(_VIEWS / "live_aboard_where.js")
    assert "openHaPage" not in where and '"/config/general"' not in where, "the view owns the way out"
    la = _js(_VIEWS / "live_aboard.js")
    assert 'SCENES.openHaPage("/config/general")' in la and 'showGo("gps_bridge")' in la


# ═══ the usage report ═════════════════════════════════════════════════════════

def test_the_report_words_are_the_frontends(harness) -> None:
    assert tuple(harness["lists"]["words"]) == T.HOUSE3D_COMPASS_WORDS
    assert T.HOUSE3D_COMPASS_EVENTS <= T.HOUSE3D_EVENTS
    house = _js(_VIEWS / "live_aboard_house.js")
    assert "...COMPASS_WORDS.map(w => `house3d_compass:${w}`)" in house


def test_each_word_counts_and_never_a_place() -> None:
    h = _hass()
    for name in T.HOUSE3D_COMPASS_EVENTS:
        assert T.bump(h, name), name
        assert re.fullmatch(r"house3d_compass:[a-z_]+", name), name
    for bad in ("house3d_compass:", "house3d_compass:180", "house3d_compass:51.5,-0.12", "house3d_compass:Europe/London"):
        assert not T.bump(h, bad), bad
    T.assert_shareable(T.build_payload(h))


def test_the_install_base_and_the_summary_name_them() -> None:
    ib = _js(_VIEWS / "installbase.js")
    for name in T.HOUSE3D_COMPASS_EVENTS:
        assert f'"{name}":' in ib, name
    spec = importlib.util.spec_from_file_location("telemetry_summary", _ROOT / "server" / "telemetry_summary.py")
    if spec is None or not (_ROOT / "server" / "telemetry_summary.py").exists():
        pytest.skip("no server/ in this tree")
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    assert set(ts._COMPASS_CARD) == T.HOUSE3D_COMPASS_EVENTS
    lines = ts.compass_card_section([{"install_id": "a", "usage": {"house3d_compass:opened": 3, "house3d_compass:north_saved": 1}},
                                     {"install_id": "b", "usage": {"house3d_compass:opened": 1, "house3d_opened": 4}}])
    assert lines[0].startswith("Where your house is") and any("opened" in x and " 4 " in x and "2 installs" in x for x in lines)
    assert not any("copied" in x for x in lines)
    assert ts.compass_card_section([])[-1].strip() == "none reported"
