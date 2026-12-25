# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The robovac card (views/robovac_card.js), RUN (tests/js/robovac_card.mjs), and how it is opened.

2026-11-24, the owner: "Build that into the robovac card. Again press and hold
on a map to surface [it]": a hold on the robot, on the flat Atlas and in the
3D house, opens the card; a tap still shows its small card. The card loads
only then.

2026-11-27: a robot PadSpan reaches through Home Assistant (views/robovac_works.js,
its words group robot): the card's parts for it and the Mapping block's picker,
RUN from the contract's fixture statuses (tests/fixtures/robot/) by
tests/js/robovac_card.mjs and tests/js/robovac_works.mjs.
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
_SCRIPT = Path(__file__).parent / "js" / "robovac_card.mjs"
_WORKS_SCRIPT = Path(__file__).parent / "js" / "robovac_works.mjs"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["setup", "ready", "running", "undo", "auth", "choice", "wall", "not-admin", "findings", "wifi-moving",
                                  "beacon-off", "map-changed", "averaged", "held", "german",
                                  # a robot through Home Assistant (2026-11-27)
                                  "rest-unchanged", "reach", "ha-vacuum", "dreame-ready", "dreame-not-ready", "mqtt-suggest",
                                  "ha-map-unknown", "silent", "wall-new", "not-admin-new", "german-ha", "roborock-map",
                                  # a robovac that goes to each spot in its camera patrol, which may speak (2026-12-15)
                                  "patrol",
                                  # its cleaning presets, for the Atlas's robot card (WP11, 2026-11-27)
                                  "presets-edit", "presets-no-rooms", "presets-stale", "presets-zones", "presets-german",
                                  # its full card, in the order of use, walls included (2026-11-30)
                                  "full-order", "presets-start", "presets-areas", "wall-full",
                                  # the ties of its rooms to Home Assistant's areas, written on a confirm (2026-12-06)
                                  "presets-area-ties",
                                  # its map moved since it was linked: re-fit it (robovac_link.js, 2026-11-27)
                                  "refit",
                                  # the Beacon improvement program's hooks (2026-11-27; tests/test_robovac_beacon.py has the rest)
                                  "beacon-line", "beacon-stuck", "beacon-part", "beacon-wall"])
def test_robovac_card(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


@pytest.fixture(scope="module")
def run_works():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_WORKS_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["pick-mapping", "pick-address", "pick-refused", "pick-open-card", "pick-german",
                                  # set up on a real house (2026-11-29): the camera handed on, the pick kept
                                  "pick-camera", "pick-card-closed"])
def test_the_mapping_blocks_robot_picker(run_works, case):
    assert run_works["cases"].get(case) is True, json.dumps([f for f in run_works["failures"] if f["name"] == case], indent=1)[:4000]


def test_the_robot_parts_load_only_where_used_and_call_only_two_commands():
    """vacuum_import.js loads robovac_works.js only in its open block; robovac_works.js loads the card only on "Open
    its card"; the card loads it optionally (without it, the card is the one for a robot running Valetudo)."""
    vi = _src("vacuum_import.js")
    assert vi.count("import(`./robovac_works.js") == 1 and "import(`./robovac_works.js${new URL(import.meta.url).search}`)" in vi
    assert "await import(`./robovac_works.js" not in vi and "\nimport " not in vi
    works = _src("robovac_works.js")
    open_card = works[works.index("async function openCard(ctx, P) {"):works.index("export function pickPart(ctx, box) {")]
    assert len(re.findall(r"(?<!=> )import\(`\./robovac_card\.js", works)) == len(re.findall(r"(?<!=> )import\(`\./robovac_card\.js", open_card)) == 1
    assert "await import(`./robovac_card.js${_shared}`).catch(() => import(`./robovac_card.js${new URL(import.meta.url).search}`))" in open_card
    assert "fetch(" not in works and "XMLHttpRequest" not in works and "/api/v2" not in works
    called = set(__import__("re").findall(r'call\("([a-z_]+)"', works))
    # the run: the OK's resend; robot_area_map: the ties of its rooms to Home Assistant's areas, confirmed (2026-12-06)
    assert called == {"vacuum_robot_status", "vacuum_robot_set", "vacuum_run_start", "robot_area_map"}, called
    assert works.count("padspan_ha/") == 1 and "ctx.actions.wsCall(`padspan_ha/${type}`, data || {})" in works
    card = _src("robovac_card.js")
    assert "const W = await import(`./robovac_works.js${_shared}`)\n  .catch(() => import(`./robovac_works.js${new URL(import.meta.url).search}`)).catch(() => null);" in card


def test_the_robot_words_are_their_own_group():
    """Group robot (aboard2 is near its 60 KiB budget): robovac_works.js's words, loaded by both panels."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("i18n_coverage", _ROOT / "scripts" / "i18n_coverage.py")
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    assert cov.GROUPS["robot"][0] == "views/robovac_works.js"
    assert any(str(p).replace("\\", "/").endswith("views/robovac_works.js") for p in cov.group_files()["robot"])
    assert '"robot"' in (_WWW / "lights_panel.js").read_text(encoding="utf-8").split("const I18N_GROUPS = ", 1)[1].split("\n", 1)[0]
    assert '"tips", "robot", "robot2", "server"]' in (_WWW / "panel.js").read_text(encoding="utf-8")
    # The card's own words stay where they were: nothing new is asked for in aboard2 from robovac_card.js.
    keys = cov.keys_in([cov._part("views/robovac_card.js")])
    assert not [k for k in keys if "Home Assistant:" in k or "What works" in k]


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_a_hold_on_the_robot_in_3d_opens_its_card():
    use = _src("live_aboard_use.js")
    assert 'if (isVacuum(t.key)) holdable = true;' in use
    # Each robot its own (robot_fleet.py, 2026-12-01): robot 1's key "vacuum", another's "vacuum:<id>".
    assert 'const isVacuum = (key) => key === "vacuum" || String(key || "").startsWith("vacuum:");' in use
    act = use[use.index("function act(p, r){"):use.index("function arm(p, t){")]
    hold = act.index('if (isVacuum(tgt.key) && r === "open") {')
    assert hold < act.index('if (tgt.kind === "tag" || tgt.kind === "scanner" || tgt.kind === "person") { showCard(tgt); return; }')
    assert "import(`./robovac_card.js${_shared}`)" in act
    # live_aboard.js itself is not touched for it: the target it picks already carries the key "vacuum". (It names the
    # robovac only in How it works' line for it, 2026-12-24: tests/test_live_aboard_readable.py.)
    assert "robovac_card" not in _src("live_aboard.js") and "isVacuum" not in _src("live_aboard.js")


def test_a_hold_on_the_robot_on_the_flat_atlas_opens_its_card():
    ab = _src("atlas_aboard.js")
    make = ab[ab.index("  function make(w){"):ab.index("  function paint(){")]
    # Each robot its own (robot_fleet.py, 2026-12-01): "vacuum" robot 1, "vacuum:<id>" another, whose card it opens.
    assert 'if (TRACKED.isVacuumKey(w.key)) {' in make and "stamp(e) - t0 < HOLD_MS" in make
    assert "...(w.robot ? { robot: w.robot } : {})" in make
    # The click that ends a hold is not also a tap (registered before the tap's own listener).
    assert make.index("e.stopImmediatePropagation()") < make.index('n.addEventListener("click", tap);')
    assert "d.useApi()" in make and "import(`./robovac_card.js${new URL(import.meta.url).search}`)" in make
    lm = _src("lights_map.js")
    assert 'useApi: typeof host.house3d.useApi === "function" ? host.house3d.useApi : null,' in lm


def test_the_card_loads_only_on_a_hold():
    for name in ("live_aboard_use.js", "atlas_aboard.js"):
        src = _src(name)
        assert "await import(`./robovac_card.js" not in src and "import(`./robovac_card.js" in src
    panel = (_WWW / "panel.js").read_text(encoding="utf-8")
    assert "robovac_card" not in panel


def test_the_card_calls_only_the_backend_never_the_robot():
    src = _src("robovac_card.js")
    assert "fetch(" not in src and "XMLHttpRequest" not in src and "/api/v2" not in src
    calls = set(__import__("re").findall(r'call\("([a-z_]+)"', src))
    assert calls == {"vacuum_robot_status", "vacuum_robot_control", "vacuum_robot_set", "vacuum_link_set",
                     "vacuum_run_start", "vacuum_run_stop", "vacuum_run_undo",
                     "vacuum_robot_level_set", "vacuum_robot_use_apply",         # the slider (2026-12-11), Apply
                     "vacuum_run_confirm",                                       # Add them: stops an earlier version held
                     "vacuum_robot_start_mode_set",                              # "New cleans start as" (2026-12-14)
                     "robot_vacuum_atlas", "robot_vacuum_clean"}                 # its presets to start, as the Atlas card's (2026-11-30)


def test_the_robot_is_drawn_whenever_its_link_is_on():
    """The owner, 2026-11-24: the hold must always be possible. With Robot Vacuum Import on, the flat Atlas and
    the 3D house read the snapshot for the robot alone; people and tags keep their own switches."""
    lm = _src("lights_map.js")
    # Where this install has the Robot vacuum add-on (hostVacuum: everyone's until it is on sale; test_free_basics_dec1).
    assert '|| (abSet.vacuum_import_enabled === true && hostVacuum(host))));' in lm
    assert 'robot: h3.settings.vacuum_import_enabled === true && hostVacuum(host) && h3.people ? abReader(h3.people) : null,' in lm
    # People and tags keep exactly their old gate (Pro), the robot's own read or not (review, 2026-11-24).
    assert "people: abPro && abSet.atlas_3d_people === true, tags: abPro && abSet.atlas_3d_tags === true," in lm
    assert 'const abPro = tierAtLeast(host.tier, "pro");' in lm
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert "vacuum_import_enabled: s.vacuum_import_enabled," in lp
    la = _src("live_aboard.js")
    assert la.count("on(p.tags) ? p.tags : on(p.robot) ? p.robot : null;") == 2


def test_the_findings_card_reads_one_command_and_links_to_the_placement():
    src = _src("robovac_findings.js")
    assert '"padspan_ha/vacuum_findings"' in src and "fetch(" not in src and "/api/v2" not in src
    assert "/padspan-ha?view=maps&tab=edit&receiver=${encodeURIComponent(" in src
    panel = (_WWW / "panel.js").read_text(encoding="utf-8")
    assert 'if (reqView === "maps" && reqRx && reqRx.length <= 200) this.state.maps._openRadios = { source: reqRx };' in panel
    maps = _src("maps.js")
    assert "if (placedOn) ctx.state.activeMapId = placedOn.id;" in maps
    assert "(ctx.state.maps._draftReceivers.find(r=>r.source===_src||r.id===_src) || {}).id" in maps
    card = _src("robovac_card.js")
    assert "import(`./robovac_findings.js${_shared}`).catch(() => import(`./robovac_findings.js${new URL(import.meta.url).search}`))" in card


def test_a_wall_gets_the_robots_state_only():
    """?kiosk=1: nothing on it may navigate away (the other cards get the same flag)."""
    lp = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert "kiosk:this._kiosk()," in lp
    assert "kiosk: !!ctx.state.kioskMode," in _src("maps.js")
    card = _src("robovac_card.js")
    # Its size on a wall is the wall's own scale where the Atlas mounts it (dialog_keys.js showCard), no fixed 1.35.
    assert "const wall = !!(api && api.kiosk);" in card and card.count("if (wall)") >= 1 and '"1.35"' not in card
    assert "if (!(api && api.kiosk)) {" in _src("robovac_findings.js")


def test_a_hold_that_moves_on_is_no_hold():
    ab = _src("atlas_aboard.js")
    assert "const HOLD_SLOP_PX = 10;" in ab and "> HOLD_SLOP_PX) t0 = null;" in ab


def test_the_card_stops_reading_once_it_is_gone_or_hidden():
    card = _src("robovac_card.js")
    assert "if (overlay.isConnected === false) { closeRobovacCard(); return; }" in card
    assert "document.hidden" in card


def test_go_looks_like_the_one_button_that_sends_the_robot_off():
    """2026-12-12, the owner: "a go button that makes sense, different color, size, shape". Go is a tall amber pill
    with a play mark, on the robot's card and on the Atlas's: not the picked rooms' green chip. Its words are unchanged
    (the mark is its background)."""
    atlas = (_WWW / "views" / "robovac_atlas.js").read_text(encoding="utf-8")
    card = (_WWW / "views" / "robovac_card.js").read_text(encoding="utf-8")
    look = atlas[atlas.index("export const GO_LOOK ="):atlas.index("/** Go's words:")]
    assert "border-radius:999px" in look and "min-height:52px" in look and "font:800 16px" in look
    assert "linear-gradient(180deg,#fcd34d,#f59e0b)" in look and "color:#1b1405" in look and "${GO_MARK}" in look
    assert "#2d6a4f" not in look and "#52b788" not in look, "never the picked rooms' green"
    assert 'button(goText(picked.length), true, (r) => go(r), "go", list, `${GO_LOOK};width:100%;margin-top:4px`)' in atlas
    assert 'if (A.GO_LOOK) b.style.cssText = A.GO_LOOK + (b.disabled ? ";opacity:.45;cursor:default" : "");' in card
    assert 'tn(n, "Go · {n} room", "Go · {n} rooms")' in atlas
