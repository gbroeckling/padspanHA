# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Live Aboard P6, the live layer: tags, scanners and people in the house.

tests/js/live_aboard_tracked.mjs finds each person through the phone or tag
they carry, then runs the real 3D view under the DOM shim: with both layers
off the snapshot is never read and no tag and no one is drawn (a scanner with
a look still stands); Show people draws each person as their figure (or a
soft marker), walking to where they are now on the capped clock and still at
rest; Show tags & scanners draws every tag the flat Atlas shows with no look
needed (named, a ring as wide as its spot is unsure, its look when it has
one) and every scanner at its own height, and a tapped tag says its room,
when it was seen and which scanners hear it; the snapshot is read through
the host no more often than it says, once for both layers; and while the view
shows, it reads by itself at that interval (Mapping has no poll), stopping
when hidden, switched off or its card is gone.

The rest is held here: both layers are off by default, each its own switch
in the Live Aboard box, saved as a bool; the shared card hands the snapshot
over only while one is on; Mapping hands over the snapshot it already polls,
the sidebar a read of Overview's; the flat Atlas's beacons wear a look only
inside Show beacons.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_settings as WS
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def tr() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "live_aboard_tracked.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=240)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def _case(h: dict, prefix: str) -> None:
    got = {k: v for k, v in h["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(h['cases'])}"
    bad = [f for f in h["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:4], indent=2, ensure_ascii=False)


def _js(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _code(p: Path) -> str:
    return "\n".join(ln for ln in _js(p).splitlines() if not ln.lstrip().startswith(("//", "*")))


@pytest.mark.parametrize("prefix", ["people:", "off:", "on:", "walk:", "reads:", "tags:", "both:", "names:", "live:"])
def test_the_tracked_harness_covers_each_part(tr, prefix) -> None:
    _case(tr, prefix)


def test_every_tracked_case_passes(tr) -> None:
    assert not tr["failures"], json.dumps(tr["failures"][:6], indent=2, ensure_ascii=False)


def test_the_people_layer_is_off_by_default_with_its_row() -> None:
    assert DEFAULT_SETTINGS["atlas_3d_people"] is False
    sec = _js(_VIEWS / "settings.js")
    sec = sec[sec.index("function _atlas3dSection("):]
    assert 'tick("atlas_3d_people", t("Show people"), settings.atlas_3d_people === true,' in sec
    # It says exactly what shows: people, not the tags (their own switch).
    row = sec[sec.index('tick("atlas_3d_people"'):]
    row = row[:row.index(");")]
    assert "figure" in row and "tags and phones PadSpan tracks" not in row


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_the_tags_layer_is_its_own_switch_off_by_default() -> None:
    """Show tags & scanners (atlas_3d_tags): off by default, in the schema,
    stored as a bool, with its row saying exactly what shows."""
    assert DEFAULT_SETTINGS["atlas_3d_tags"] is False
    keys = {str(getattr(k, "schema", k)) for k in WS.ws_settings_set.ws_schema}
    assert "atlas_3d_tags" in keys
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    loop = src[src.index('for key in ("ha_entity_tracker_enabled"'):]
    loop = loop[:loop.index("):")]
    assert '"atlas_3d_tags"' in loop, "stored as a bool"
    sec = _js(_VIEWS / "settings.js")
    sec = sec[sec.index("function _atlas3dSection("):]
    assert 'tick("atlas_3d_tags", t("Show tags & scanners"), settings.atlas_3d_tags === true,' in sec
    row = sec[sec.index('tick("atlas_3d_tags"'):]
    row = row[:row.index(");")]
    for words in ("Every tag", "its name", "every scanner at its height", "Tap a tag"):
        assert words in row, words


def test_the_tags_setting_round_trips_on_its_own() -> None:
    from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
    from tests.test_telemetry import _hass as _house_hass
    h, conn = _house_hass(), MagicMock()
    conn.user = MagicMock(is_admin=True)           # an administrator's (tests/test_live_aboard_panel.py: anyone else is refused)
    _run(WS.ws_settings_set(h, conn, {"id": 1, "atlas_3d_tags": 1}))
    assert not conn.send_error.called
    data = h.data[DOMAIN][DATA_SETTINGS].data
    assert data["atlas_3d_tags"] is True and not data.get("atlas_3d_people"), "each switches on its own"
    assert conn.send_result.call_args[0][1]["settings"]["atlas_3d_tags"] is True
    get = MagicMock()
    _run(WS.ws_settings_get(h, get, {"id": 2}))
    assert get.send_result.call_args[0][1]["settings"]["atlas_3d_tags"] is True
    _run(WS.ws_settings_set(h, conn, {"id": 3, "atlas_3d_tags": False}))
    assert data["atlas_3d_tags"] is False


def test_the_snapshot_is_handed_over_only_while_show_people_is_on() -> None:
    lm = _js(_VIEWS / "lights_map.js")
    mount = lm[lm.index("const la3dData = () => {"):lm.index("const pick3d = (on) => {")]
    assert "people: h3.settings.atlas_3d_people === true && h3.people ? abReader(h3.people) : null," in mount
    # Show tags & scanners: the same reader, only while it is on.
    assert "tags: h3.settings.atlas_3d_tags === true && h3.people ? abReader(h3.people) : null," in mount
    maps = _js(_VIEWS / "maps.js")
    mblock = maps[maps.index("house3d: ctx.state.settings && ctx.state.settings.atlas_3d_enabled !== undefined ?"):]
    mblock = mblock[:mblock.index("} : null,")]
    # Mapping does not poll (panel.js _pollTick skips it): with live data the
    # view reads the live snapshot itself, as the sidebar does; sample data
    # stays the page's own.
    assert "if(this.state.view === \"maps\"){ await this._mappingAlarmTick(); return; }" in _js(_WWW / "panel.js")
    assert 'people: ctx.state.dataMode === "live"' in mblock
    assert '? { read: () => ctx.actions.wsCall("padspan_ha/live_snapshot").then((r) => (r && r.snapshot) || null),' in mblock
    assert "everyMs: 1000 * (Number(ctx.state.settings.presence_poll_interval_s) || 5) }" in mblock
    assert ": { snapshot: () => ctx.state.live?.snapshot || null }," in mblock
    lp = _js(_WWW / "lights_panel.js")
    block = lp[lp.index("house3d: this.state._house3d ?"):]
    block = block[:block.index("} : null,")]
    # (0.38.178: with Optimize for scale on, the slim copy, and the last one again while hidden.)
    assert 'people: { read: ()=>{' in block
    assert 'const msg = this.state._optimizeScale ? { type:"padspan_ha/live_snapshot", slim:true } : { type:"padspan_ha/live_snapshot" };' in block
    assert "atlas_3d_people: s.atlas_3d_people, presence_poll_interval_s: s.presence_poll_interval_s" in lp
    assert "atlas_3d_tags: s.atlas_3d_tags" in lp
    # The view reads it through the host, never under 5 s apart: on each card,
    # and by its own clock while it shows (so people move in Mapping too).
    la = _code(_VIEWS / "live_aboard.js")
    assert "const PEOPLE_MS = 5000;" in la and "Math.max(PEOPLE_MS, Number(pp.everyMs) || 0)" in la
    # One reader for both layers: either one on reads it, neither reads nothing (but a linked robot
    # vacuum's own reader, 2026-11-24: the robot alone, while Robot Vacuum Import is on).
    assert "const pp = on(p.people) ? p.people : on(p.tags) ? p.tags : on(p.robot) ? p.robot : null;" in la


def test_the_layer_calls_nothing_and_keeps_no_timer() -> None:
    code = _code(_VIEWS / "live_aboard_tracked.js")
    for bad in ("callWS", "callService", "callApi", "fetch(", "setTimeout", "setInterval", "requestAnimationFrame", "telemetry"):
        assert bad not in code, bad
    importers = sorted(p.name for p in _VIEWS.glob("*.js") if "live_aboard_tracked.js" in _js(p) and p.name != "live_aboard_tracked.js")
    # The flat Atlas's people and tags (atlas_aboard.js, 2026-10-05) share its rules and cards;
    # People & devices its Carries rules (who keeps a thing picked for two).
    assert importers == ["atlas_aboard.js", "live_aboard.js", "live_aboard_people.js"], importers
    want = "import(`./live_aboard_tracked.js${new URL(import.meta.url).search}`)"
    la = _js(_VIEWS / "live_aboard.js")
    assert la[la.index(want) + len(want):].lstrip().startswith(".catch("), "optional, like the other layers"
    assert "live_aboard_tracked" in T.UI_ERROR_HELPERS and T.event_allowed("ui_error:live_aboard_tracked")


def test_flat_beacons_wear_a_look_only_inside_show_beacons() -> None:
    """The looks are read (once) only while Show beacons is on and Live Aboard
    is on at Pro; a beacon without a look draws exactly as before."""
    maps = _js(_VIEWS / "maps.js")
    assert ('const beaconLooks = showBeacons && ctx.state.settings?.atlas_3d_enabled === true && _tierAtLeast(tier, "pro")\n'
            "    ? _beaconLooks(ctx, mapState) : null;") in maps.replace("\r\n", "\n")
    iso = _js(_VIEWS / "iso_lights.js")
    # Drawn round its own spot at its size on the screen (iso_lights.js beaconLayerSVG): the look, else the dot.
    assert ('g = b.look ? `<g transform="scale(1.2)">${beaconLookSVG(0, 0, b.look)}</g>`\n'
            '                 : `<circle r="${BEACON_PX.r}" fill="#5eead4" stroke="#0a1a12" stroke-width="1.5" opacity="0.9"/>`;') in iso.replace("\r\n", "\n")


def test_a_tag_name_is_drawn_over_room_names_and_chips_as_presses_take_it() -> None:
    """pickAt gives a press on a tag's name to the tag before chips and room
    names, so the name must be drawn over them too (what you press is what
    you see on top)."""
    import re
    tracked = (_VIEWS / "live_aboard_tracked.js").read_text(encoding="utf-8")
    view = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    tag = re.search(r"sp\.renderOrder = (\d+); sp\.frustumCulled = false;", tracked)
    others = [int(n) for n in re.findall(r"sp\.renderOrder = (\d+);", view)]
    assert tag and others, (tag, others)
    assert int(tag.group(1)) > max(others), (int(tag.group(1)), others)


def test_the_view_reads_by_its_own_clock_only_while_it_shows() -> None:
    """Mapping rebuilds no card every 5 s, so the view keeps its own clock for
    the live read: one timer, only for a host's read() with Show people or
    Show tags & scanners on, while the view shows; it stops by itself (hidden,
    off, the card gone) and goes with the view."""
    la = _code(_VIEWS / "live_aboard.js")
    assert la.count("setTimeout(") == 1 and la.count("clearTimeout(") == 2
    clock = la[la.index("  function peopleClock(){"):la.index("  function clearSensors(){")]
    assert "setTimeout(" in clock
    assert "if (!pp || !stage || !tracked || failed || !shouldDraw()) return;" in clock
    assert "const pp = liveReader();" in clock and "Math.max(PEOPLE_MS, Number(pp.everyMs) || 0)" in clock
    reader = la[la.index("  function liveReader(){"):la.index("  function peopleClock(){")]
    assert 'typeof pp.snapshot !== "function" && typeof pp.read === "function"' in reader
    td = la[la.index("  function teardown(){"):la.index("  function fail(kind){")]
    assert "clearTimeout(peopleTimer); peopleTimer = null;" in td
    det = la[la.index("    detach(){"):]
    assert "peopleClock();" in det[:det.index(chr(10))], "Map picked: the clock stops"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_mapping_keeps_only_its_alarm_state_going() -> None:
    """Mapping's poll stays off, but for the alarms: tests/js/mapping_alarm_tick.mjs."""
    r = subprocess.run([shutil.which("node"), str(Path(__file__).parent / "js" / "mapping_alarm_tick.mjs"), str(_WWW)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr + r.stdout
    assert json.loads(r.stdout.strip().splitlines()[-1])["cases"] >= 10
