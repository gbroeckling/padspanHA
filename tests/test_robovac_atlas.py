# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The robot vacuum's card on the Atlas (views/robovac_atlas.js), RUN (tests/js/robovac_atlas.mjs) against the
contract's fixture answers (tests/fixtures/robot/atlas_*.json); its host wiring through the panel itself in
tests/test_lights_panel_lifecycle.py (test_robot_card_through_the_panel).

The owner, 2026-11-27: "when padspan has a working robovac, the lower right side of the map should have a robovac
control card, with a preset clean list for either start full house clean, or quick section of house clean". His picks:
Full house plus named room groups an administrator sets up; anyone at the screen starts one, always with a confirm; the
lower right of the Atlas, flat and 3D, wall screens included, a per-screen ⋯ line, off unless ticked; shown only while
the robot can be read; behind the Robot vacuum add-on.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_SCRIPT = Path(__file__).parent / "js" / "robovac_atlas.mjs"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["hidden", "docked-presets", "confirm-start", "confirm-cancel", "cleaning-pause-dock",
                                  "location-run", "refused", "wall", "3d", "wall-foot", "same-node", "poll-stops",
                                  "addon-on-sale-unlicensed", "german", "mode",
                                  # the robot's own card from the Atlas card (2026-11-29)
                                  "open-card",
                                  # the fell-off alarm flashing on the round button and the card's line (2026-12-11)
                                  "tag-off",
                                  # how far the clean has got, on the status line (2026-11-29)
                                  "progress",
                                  # a group through Home Assistant's own room cleaning: the one OK (2026-12-01)
                                  "areas-ok-once",
                                  # every room the robot cleans from here, a button each (2026-12-03)
                                  "rooms",
                                  # rooms picked, then Go; Full house alone asks (2026-12-04)
                                  "pick-go",
                                  # review 2026-12-04: the row's scroll kept; the pick let go when idle or cleaning
                                  "pick-keep"])
def test_robot_card_on_the_atlas(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def _src(rel: str) -> str:
    return (_WWW / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def _code(rel: str) -> str:
    """The source without its comments, so a word in a comment never passes for code."""
    return "\n".join(ln for ln in _src(rel).split("\n") if not ln.lstrip().startswith("//"))


def test_the_card_asks_and_acts_only_through_its_host_and_imports_only_its_words():
    """No message type of its own, no fetch, no navigation (a wall stays where it is): it reads and acts through the
    host's read() and act(), and imports nothing but i18n.js, the Beacon program's line (contracts §21.9.4), which
    itself holds no type: string (tests/test_robovac_beacon.py), the robots' shared helper (robot_fleet.py), and the
    vacuum-or-mop chips (robovac_mode.js, 2026-12-08), whose one call is Home Assistant's select_option on a press."""
    src = _code("views/robovac_atlas.js")
    assert "type:" not in src and "fetch(" not in src and "callWS" not in src and "callService" not in src
    for bad in ("location.", "history.", "window.open", "href", "location-changed", "hass-more-info"):
        assert bad not in src, bad
    # ...and, since 2026-12-01, the robots' shared helper (robovac_fleet.js: tabs, which robot), with no request either.
    assert re.findall(r"(?<!=> )import\(`\./([a-z0-9_]+\.js)", src) == ["i18n.js", "robovac_beacon_line.js", "robovac_fleet.js", "robovac_mode.js"]
    mode = _code("views/robovac_mode.js")
    assert "type:" not in mode and "fetch(" not in mode and "callWS" not in mode and "location." not in mode
    assert re.findall(r"callService\(([^)]*)\)", mode) == ['"select", "select_option", { entity_id: mode.eid, option: mode.opts[kind] }']
    assert re.findall(r"(?<!=> )import\(`\./([a-z0-9_]+\.js)", mode) == ["i18n.js"]
    fleet = _code("views/robovac_fleet.js")
    assert "type:" not in fleet and "fetch(" not in fleet and "callWS" not in fleet and "location." not in fleet
    assert 'count("cancelled")' in src


def test_the_panel_hands_the_card_only_where_the_house_has_it():
    """lights_panel.js: exactly the two message types, the add-on's gate with what is on sale (editions.js
    vacuumAllowed, as lights_map.js hostVacuum), Robot Vacuum Import on, and the ⋯ line only then; its reads stop with
    the page."""
    lp = _src("lights_panel.js")
    assert re.findall(r'padspan_ha/robot_vacuum_[a-z]+', lp) == ["padspan_ha/robot_vacuum_atlas", "padspan_ha/robot_vacuum_clean"]
    assert "const { addonAllowed, tierAtLeast, freeBasics, placementTier, wallTier, vacuumAllowed } = await import(`./views/editions.js${STAMP}`);" in lp
    assert ("_robotCardHouse(){ return !!ROBOTCARD && this.state._vacuumOn === true\n"
            "    && vacuumAllowed({ tier: this.state._tier, addons_licensed: this.state._addons, addons_on_sale: this.state._addonsOnSale || [] }); }") in lp
    assert "if (s.vacuum_import_enabled !== undefined) this.state._vacuumOn = s.vacuum_import_enabled === true;" in lp
    assert '...(this._robotCardHouse() ? ["robot_vacuum"] : []),' in lp and "robotCard: this._robotCardNow()," in lp
    assert 'event:"robot_atlas:" + word' in lp and "if(!this.state._telemetryOn || !this._hass) return;" in lp
    assert "errorText: (e)=>this._errorText(e),\n      redraw: ()=>this._render()," in lp
    assert "if(this._rcard) this._rcard.stop();" in lp
    # The two lines the Energy and flat-show tests pin stay whole around the new one.
    i = lp.index('roomLines: [...(ROOMCTL ? ["room_shades", ...(this._addon("climate") ? ["room_climate"] : [])] : []),')
    j = lp.index('...(this._robotCardHouse() ? ["robot_vacuum"] : []),')
    k = lp.index('...(this._energyHouse() ? ["energy"] : [])],')
    assert i < j < k


def test_the_map_mounts_it_only_on_a_display_screen_and_keeps_it_mounted():
    lm = _src("views/lights_map.js")
    assert 'const robotOn = () => !!host.robotCard && DISPLAY && flatShow("robot_vacuum") === true;' in lm
    assert "ask: confirmAsk, foot: robotFoot, pin: robotPin }) : null;" in lm and "la3dPaints.push(cornersMount);" in lm
    # As the card is built and on a kept card's refresh (cornersMount, with the visitors list at the lower left), when
    # the regrouped Atlas's rows over the map's foot change (atlas_homes.js rows), and when its ⋯ line is ticked.
    assert "const cornersMount = () => { robotMount(); visitorsMount(); };" in lm and lm.count("cornersMount();") == 3
    assert lm.count("robotMount();") == 2
    assert 'if (key === "robot_vacuum" || key === "robot_button" || key === null) robotMount();' in lm
    # Its round button (the owner, 2026-11-30): every display screen, walls included, until its own ⋯ line is unticked.
    assert 'const robotButtonOn = () => !!host.robotCard && DISPLAY && flatShow("robot_button") !== false;' in lm
    assert "if (la3dOn()) return Math.max(64, rows);" in lm
    # On the map that shows: in 3D the 3D view's own element (it covers the panel when the bars are aside); on the flat
    # map the stage's foot, in the anchor ⛶ sits in, above ⛶, and with ⛶ at the panel's corner while the foot is below.
    assert "if (s && s.element) return s.element;\n    return scr && scr.anchor ? scr.anchor : mapCard;" in lm
    assert 'return Math.max(full ? (Number(full.offsetHeight) || 32) + 12 : 0, row, rows);' in lm and "const robotFoot = () => cornerFoot(true);" in lm
    assert 'f.classList.contains("lv-alone-pin")' in lm
    assert 'attributeFilter: ["class"]' in lm and "w.mount = cornersMount;" in lm
    # The 3D look's own ⋯ list offers it only where the host does (roomLines), on its own line.
    la = _src("views/live_aboard.js")
    assert ('for (const g of groups) g.rows = g.rows.filter(r => r.key !== "robot_vacuum" || !!(houseP && Array.isArray(houseP.roomLines)'
            ' && houseP.roomLines.includes(r.key)));') in la
    assert 'r.key !== "room_shades" && r.key !== "room_climate" && r.key !== "energy")' in la
    assert ('for (const g of groups) g.rows = g.rows.filter(r => r.key !== "robot_button" || !!(houseP && Array.isArray(houseP.roomLines)'
            ' && houseP.roomLines.includes(r.key)));') in la
    # The panel offers the button's line where the button can show: the robot's, for an administrator.
    assert '...(this._robotCardHouse() && this._isAdmin() ? ["robot_button"] : []),' in _src("lights_panel.js")


def test_the_line_is_the_house_s_off_until_ticked_and_counted():
    # The owner, 2026-11-30: "Too cluttery to have that full card showing all the time": off unless a screen ticks it;
    # its round button has a line of its own, on until unticked.
    show = _src("views/live_aboard_show.js")
    line = re.search(r'\{ key: "robot_vacuum", group: "house",[^\n]*\}', show).group(0)
    assert line.endswith("flat: true, dflt: false }") and 't("Robovac")' in line
    button = re.search(r'\{ key: "robot_button", group: "house",[^\n]*\}', show).group(0)
    assert button.endswith("flat: true }") and "dflt" not in button and 't("Robovac button")' in button
    lines = show.split("\n")
    i = next(n for n, ln in enumerate(lines) if ln.startswith('  { key: "room_controls",'))
    assert lines[i + 1].startswith("  // The robot vacuum's card") and lines[i + 5].startswith('  { key: "robot_vacuum",')


def test_the_room_gone_words_in_german_use_the_robot_words_for_buttons():
    """The refusal for a room the robot no longer has (2026-12-03): "Taste", as the robot's other German words say
    a button, and no "Karte" (card or map: ambiguous)."""
    de = json.loads((_WWW / "i18n" / "de" / "robot.json").read_text(encoding="utf-8"))
    words = de["That room is no longer one of the robovac's rooms: the card shows its rooms as they are now."]
    assert "Tasten" in words and "Karte" not in words and "Knöpfe" not in words
    assert any("Taste" in v for k, v in de.items() if "button" in k.lower())
