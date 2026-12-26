# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The Atlas regrouped: the five homes (views/atlas_homes.js), behind the layout switch, off for every house.

tests/js/atlas_homes.mjs runs the sidebar's map card with the arrangement on, for real under the DOM shim: the switch
(?layout= kept per browser), the rail of four homes, Layers (sets, one kind, the lines under their keys), the map's
edge, This screen, Scenes, the counts, one home for every line. tests/js/atlas_homes_off.mjs dumps the card of every
layout with it off; run on this branch's files and on the release the branch started from, the dumps must be the
same, character for character. What needs a real layout (sizes, nothing covering the dial or the robovac) is measured
in a real browser by tests/test_atlas_touch_sizes.py.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from custom_components.padspan_ha import settings_store as SS
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha import ws_settings as WS

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_JS = Path(__file__).parent / "js"
_NODE = shutil.which("node")
_MAPPING = Path.home() / "PadspanResearch" / "reviews" / "ui-ergonomics-20261224" / "homes-mapping.md"


def _src(rel: str) -> str:
    return (_WWW / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def _node(script: str, www: Path, *args: str) -> dict:
    r = subprocess.run([_NODE, str(_JS / script), str(www), *args], capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    return _node("atlas_homes.mjs", _WWW)


@pytest.mark.parametrize("case", ["layout", "rail", "layers", "edge", "screen", "scenes", "press", "tip", "homes", "everything", "perm", "fit", "idle", "full", "own", "own_seq", "reach", "notes", "fold", "visitors"])
def test_the_atlas_regrouped(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1, ensure_ascii=False)[:4000]


def _load(case: str) -> dict:
    """tests/js/atlas_homes_load.mjs: the arrangement's own file as a page loads it, one fresh process per case."""
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_JS / "atlas_homes_load.mjs"), str(_WWW), case], capture_output=True, text=True,
                       encoding="utf-8", timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["cases"].get(case) is True, json.dumps(out["failures"], indent=1, ensure_ascii=False)[:4000]
    return out


def test_the_controls_come_with_the_file_not_with_the_next_poll():
    """The review's D-2: the kept card was built before atlas_homes.js arrived and its signature never changed, so every
    page load showed no controls for about five seconds (the next poll). Now the first render after the file arrives
    (homesReady) draws the arrangement's controls."""
    _load("ready")


def test_a_file_that_does_not_arrive_leaves_the_rail_layouts_controls_and_comes_back_by_itself():
    """The review's D-1: atlas_homes.js refused, the Atlas had no controls at all and never asked again (a kiosk wall
    stayed without floors, zoom or Layers until someone reloaded it). Now the rail layout's controls show at once, it
    is said once and counted once, and the file is asked for again by itself with the 3D code's own back-off
    (_laHealDue) under a new address, and the arrangement comes."""
    _load("fail")


def _git(*args: str) -> bytes | None:
    try:
        r = subprocess.run(["git", "-C", str(_ROOT), *args], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


@pytest.mark.parametrize("lang", ["en", "de", "nl", "fr"])
def test_off_draws_every_layout_exactly_as_the_release_did(tmp_path, lang):
    """With the arrangement off, the rail, classic, wall and builder cards (and every press on their rails) are the same,
    character for character, as the release this branch started from drew them, in English and in each shipped
    language (its words loaded from each copy's own files). Skipped where that release is not at hand (a shallow
    checkout) or is this very code (after the merge)."""
    if _NODE is None:
        pytest.skip("node is not installed")
    base = _git("merge-base", "HEAD", "origin/main")
    if not base:
        pytest.skip("no origin/main to compare with")
    tar = _git("archive", "--format=tar", base.decode().strip(), "custom_components/padspan_ha/www")
    assert tar, "git archive failed"
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        if all((_ROOT / m.name).is_file() and tf.extractfile(m).read().replace(b"\r\n", b"\n")
               == (_ROOT / m.name).read_bytes().replace(b"\r\n", b"\n") for m in tf.getmembers() if m.isfile()):
            pytest.skip("the release's panel files are these: nothing to compare")
        tf.extractall(tmp_path, filter="data")
    then = _node("atlas_homes_off.mjs", tmp_path / "custom_components" / "padspan_ha" / "www" / "padspan-ha", lang)["cases"]
    now = _node("atlas_homes_off.mjs", _WWW, lang)["cases"]
    assert set(then) == set(now)
    for name in then:
        assert now[name] == then[name], f"{name} ({lang}): the card with the arrangement off differs from the release's"


def test_off_changes_no_word_on_a_dutch_or_french_screen():
    """i18n.js merges the groups a page loads into one catalogue, so a Dutch or French word added for the arrangement
    is also every other control's that asks for the same English: the ⋯ list's heads, Live Aboard's bar titles, the ⛶
    labels and the visitors' card read Dutch or French with the arrangement off, where the release showed them in
    English (those groups are German first). So no Dutch or French word the branch adds is one the release's own panel
    files already asked for: off, a Dutch or French screen reads as the release's did. Skipped as the dump test is."""
    base = _git("merge-base", "HEAD", "origin/main")
    if not base:
        pytest.skip("no origin/main to compare with")
    tar = _git("archive", "--format=tar", base.decode().strip(), "custom_components/padspan_ha/www/padspan-ha")
    if not tar:
        pytest.skip("the release's files are not at hand")
    then: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        for m in tf.getmembers():
            if m.isfile() and (m.name.endswith(".js") or m.name.endswith(".json")):
                then[m.name.split("www/padspan-ha/", 1)[1]] = tf.extractfile(m).read().decode("utf-8", "replace")
    lit = re.compile(r"""(?<![\w.$])tn?\(\s*(?:[^,()]+,\s*)?("(?:[^"\\]|\\.)*")""")
    asked: set[str] = set()
    for rel, src in then.items():
        if rel.endswith(".js") and not rel.startswith(("vendor/", "lib/")):
            for m in lit.finditer(src):
                try:
                    asked.add(json.loads(m.group(1)))
                except ValueError:
                    pass
    assert len(asked) > 2000, len(asked)
    leaks = []
    for lang in ("nl", "fr"):
        before = {k for rel, src in then.items() if rel.startswith(f"i18n/{lang}/") and rel.endswith(".json") for k in json.loads(src)}
        for f in sorted((_WWW / "i18n" / lang).glob("*.json")):
            leaks += [f"{lang}/{f.name}: {k}" for k in sorted(set(json.loads(f.read_text(encoding="utf-8"))) - before) if k in asked]
    assert leaks == [], leaks


def test_the_switch_is_a_new_house_key_off_for_every_house():
    """atlas_layout_homes is off by default; atlas_layout_v2 is as it was (an older version still finds a layout it
    knows); the command takes the new key alone, as a yes or no."""
    assert SS.DEFAULT_SETTINGS["atlas_layout_homes"] is False
    assert SS.DEFAULT_SETTINGS["atlas_layout_v2"] is True
    assert "atlas_layout_homes" not in WS._EVERYONE_KEYS   # an administrator's under Enhanced security, as the layout's
    src = (_ROOT / "custom_components" / "padspan_ha" / "ws_settings.py").read_text(encoding="utf-8")
    assert 'vol.Optional("atlas_layout_homes"): bool,' in src
    assert 'payload["atlas_layout_homes"] = bool(msg["atlas_layout_homes"])' in src


def test_the_three_layouts_are_one_choice_wherever_it_is_offered():
    """The review's D-7, Choice 12 and Choice 17: Mapping's "▦ Classic layout" wrote atlas_layout_v2 alone and the house
    stayed regrouped (layoutOf asked atlas_layout_homes first). Now one rule for the two keys (editions.js
    atlasLayoutOf: homes only while the rail layout's switch is on, so 0.38.373 shows the rail layout; atlasLayoutSave:
    both keys, always), used by the page, Settings → Atlas and Mapping → Atlas builder; both offer the same three with
    the same names (one name for the rail layout: Icon rail), and Settings offers it on Pro only, as the rail layout."""
    ed = _src("views/editions.js")
    assert 'export function atlasLayoutOf(s) { return s && s.atlas_layout_v2 ? (s.atlas_layout_homes === true ? "homes" : "rail") : "classic"; }' in ed
    assert 'export function atlasLayoutSave(want) { return { atlas_layout_v2: want !== "classic", atlas_layout_homes: want === "homes" }; }' in ed
    assert 'export function atlasLayoutOffered(settings) { return currentTier(settings) === "pro"; }' in ed
    names = '[["classic", t("Classic")], ["rail", t("Icon rail")], ["homes", t("Regrouped (try it)")]]'
    st = _src("views/settings.js")
    assert names in st and 'ctx.actions.wsCall("padspan_ha/settings_set", atlasLayoutSave(want))' in st
    assert "if (atlasLayoutOffered(settings)) {" in st and 'let homesHere = atlasLayoutOf(settings) === "homes";' in st
    lm = _src("views/lights_map.js")
    assert names in lm and "host.onAtlasLayout(sel.value)" in lm and "return atlasLayoutOf(s);" in lm
    assert "▦ Regrouped (try it)" not in lm and "onLayoutHomes" not in lm
    mp = _src("views/maps.js")
    assert "settingsSet(_atlasLayoutSave(want))" in mp and re.search(r"onAtlasLayout:\s*proTier\s*\?", mp)
    assert "atlasLayout: proTier ? _atlasLayoutOf(ctx.state.settings) : null," in mp and "onLayoutHomes" not in mp


def test_the_page_decides_the_layout_in_one_place():
    """lights_panel.js: the layout a screen wants (its own ?layout=, else the house's) is folded into the two state values
    where the settings are read, so every layout check of the page reads as it did; the host gets layoutHomes only for
    the regrouped arrangement, never otherwise."""
    lp = _src("lights_panel.js")
    assert "const layoutNow = layoutOf(this._layoutAsked(), s);" in lp
    assert 'this.state._atlasLayoutV2 = layoutNow !== "classic";' in lp and 'this.state._atlasLayoutHomes = layoutNow === "homes";' in lp
    assert "!!s.atlas_layout_v2" not in lp
    assert '...(layoutNow === "homes" ? { layoutHomes: true, homesReady: ()=>this._render(), homesDoors: this._homesDoors(kiosk) } : {}),' in lp
    assert 'layoutV2: (String(this.state._tier||"").toLowerCase()==="pro" && !!this.state._atlasLayoutV2) || this.hasAttribute("data-wall"),' in lp


def test_the_3d_view_hands_its_controls_only_while_asked():
    """live_aboard.js: the bar's controls, ⋯ and Rooms ▾ step aside only for p.homes, and a zoom never hides the regrouped
    Atlas's controls; its scene row and compass stay."""
    la = _src("views/live_aboard.js")
    assert "homesOn = p.homes === true;" in la
    assert ".la3d.la3d-homes .la3d-bar > .la3d-side,.la3d.la3d-homes .la3d-more,.la3d.la3d-homes .la3d-rchips.la3d-rcompact{display:none}" in la
    assert "if (mapOnly && !homesOn && !wallScreen()" in la
    lm = _src("views/lights_map.js")
    assert "...(HOMES ? { homes: true } : {})," in lm


def test_the_counts_are_closed_words_the_backend_allows():
    """atlas_layout:<layout> once a page load, atlas_home:<home>, atlas_set:<set>: the words atlas_homes.js and
    lights_panel.js send are exactly the ones telemetry.py allows, and each has its line in the summary."""
    hm = _src("views/atlas_homes.js")
    homes = re.findall(r'^\s*\["(\w+)", \(\) => t\("', hm[hm.index("export const HOMES"):hm.index("export const HOME_NAMES")], re.M)
    sets = re.search(r'SET_NAMES = \[([^\]]+)\]', hm).group(1)
    assert tuple(homes) == T.ATLAS_HOMES
    assert tuple(re.findall(r'"(\w+)"', sets)) == T.ATLAS_SETS
    for w in T.ATLAS_LAYOUTS:
        assert T.event_allowed(f"atlas_layout:{w}")
    assert T.ATLAS_LAYOUTS == ("classic", "rail", "homes")
    assert all(T.event_allowed(f"atlas_home:{w}") for w in T.ATLAS_HOMES) and all(T.event_allowed(f"atlas_set:{w}") for w in T.ATLAS_SETS)
    assert not T.event_allowed("atlas_home:kitchen") and not T.event_allowed("atlas_set:anything")
    import importlib.util
    path = _ROOT / "server" / "telemetry_summary.py"
    if path.exists():
        spec = importlib.util.spec_from_file_location("telemetry_summary", path)
        ts = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ts)
        assert {k for k, _ in ts._ATLAS_HOMES} == T.ATLAS_HOMES_EVENTS
    assert "house3d_help:homes:wall" in T.HOUSE3D_EVENTS and "house3d_show:hide:visitors" in T.HOUSE3D_EVENTS


def test_the_arrangement_is_loaded_only_where_it_shows():
    """atlas_homes.js is asked for by lights_map.js alone, lazily, under the page's stamp; nothing loads it at start."""
    lm = _src("views/lights_map.js")
    assert "import(`./atlas_homes.js${_retryQ(_homesTry)}`)" in lm
    assert "if (hostIn.layoutHomes && hostIn.layoutV2 && hostIn.displayMode && !_HOMES) _homesAsk(hostIn);" in lm
    for f in _WWW.rglob("*.js"):
        if f.name in ("lights_map.js", "atlas_homes.js") or "vendor" in f.parts or "lib" in f.parts:
            continue
        assert not re.search(r"import\([^)]*atlas_homes\.js", f.read_text(encoding="utf-8")), f


def test_nothing_kept_on_the_view_holds_a_node():
    """The view outlives every card (a release was stopped by a kept node): atlas_homes.js keeps only plain words on it
    (which panel is open, the rail hidden)."""
    hm = _src("views/atlas_homes.js")
    for m in re.finditer(r"h\.view\.(\w+)\s*=\s*([^;]+);", hm):
        assert m.group(1) in ("homes", "railHidden"), m.group(0)
        assert not re.search(r"\b(panel|menu|card|rail|edge|foot|btn|el)\b", m.group(2)), m.group(0)


def test_the_mapping_file_names_every_line_of_the_list():
    """homes-mapping.md (the owner's research folder; not in a checkout elsewhere): every key of the per-screen list is in
    its table of lines, with the home atlas_homes.js gives it."""
    if not _MAPPING.exists():
        pytest.skip("the mapping file lives in the owner's research folder")
    text = _MAPPING.read_text(encoding="utf-8")
    start = text.index("### 1g-lines")
    table = text[start:text.index("### 1h.", start)]
    keys = set(re.findall(r"^\| [^|]+ \| (\w+) \|", table, re.M))
    show = _src("views/live_aboard_show.js")
    items = set(re.findall(r'\{ key: "(\w+)", group:', show))
    assert items <= keys, sorted(items - keys)
    hm = _src("views/atlas_homes.js")
    lines = dict(re.findall(r'(\w+): \["(layers|screen|edge)", "\w+"\]', hm))
    home_word = {"L": "layers", "T": "screen", "E": "edge"}
    for row in re.findall(r"^\| [^|]+ \| (\w+) \| ([LTE]) → ", table, re.M):
        assert lines.get(row[0]) == home_word[row[1]], row


def test_live_aboard_hands_every_bar_and_views_control_to_the_edge():
    """Every control of the 3D bar and Views ▾ has its place in the regrouped arrangement: Live Aboard's slot hands the
    edge its walls (with the roof as one row), angles, Go to (whole house, home, Find active, Walk, saved views, Save this
    view, rooms), its look list, Explode, How it works, Where your house is and full screen, the very functions its bar,
    Views ▾ and the ⋯ list call."""
    la = _src("views/live_aboard.js")
    api = la[la.index("    homes(){"):la.index("    /** The feature is off")]
    for part in ("rows: guard(() => showRows())", "toggle: guard((key) => toggleShow(key))", "applied: guard(() => applyShow())",
                 "walls: () => ({ label: wallWordOf(wallMode), items: guard(() => wallItemsOf(true)) })", "angle: guard((n) => angle(n))",
                 "goItems: guard((find) => homesGoItems(find))", "lookItems: LOOKPICK && !furnishOn ? guard(() => lookItems()) : null",
                 "toggle: guard(() => toggleExplode())", "howto: guard(() => showHint(true, \"homes\"))", "where: guard(() => openWhere(false))",
                 "full: guard(() => { if (fsOn) leaveFull(); else if (bare) setBare(false, true); else toggleFull(); })",
                 "fullOn: () => !!(fsOn || bare)"):
        assert part in api, part
    start = la.index("  function homesGoItems(find){")
    go = la[start:la.index("\n  }\n", start)]
    for part in ('t("Whole house")', 'it.text === t("Home view") || it.text === t("Set as home")', 't("◎ Find active")', "startWalk()",
                 'head: t("Saved views")', "goView(v)", "saveView()", "chipGroups()", "goRoom(c.fid, c.top, c.name)"):
        assert part in go, part
    # The narrow bar's Walls ▾ and the edge's are one list.
    assert "() => openMenu(wbtn, wallItemsOf())" in la


# Where each of Live Aboard's own controls went in the regrouped arrangement (homes-mapping.md L23-L61): the bar's
# buttons by their report word (live_aboard_house.js BAR_WORDS), Views ▾'s rows by their words. The controls themselves
# are read off the code below, never typed out: a button or a row added there without a home here fails.
_LA_HOMES = {
    "bar:cut": "walls", "bar:up": "walls", "bar:down": "walls", "bar:glass": "walls", "bar:roof": "walls",
    "bar:walls_menu": "walls", "bar:floor_up": "floors", "bar:floor_down": "floors", "bar:all": "floors",
    "bar:floor": "badge", "bar:explode": "line:explode", "bar:walk": "goto:startWalk()", "bar:iso": "camera",
    "bar:top": "camera", "bar:turn": "camera", "bar:fit": "zoom", "bar:views": "split", "bar:view_menu": "split",
    "bar:full": "full", "bar:plan_3d": "mapping", "bar:plan": "mapping",
    "views:Whole house": "goto:wholeHouse()", "views:How it works": "howto", "views:Save this view": "goto:saveView()",
    "views:Trails, last 30 min: On": "line:trails", "views:Trails, last 30 min: Off": "line:trails",
    "views:Look: {look} ›": "look", "views:Show on this screen ⋯": "lines", "views:All floors": "floors",
    "views:⇕ Explode": "line:explode", "views:Home view": "goto:Home view", "views:Set as home": "goto:Set as home",
    "views:atlas_3d_people": "settings", "views:atlas_3d_tags": "settings", "views:edgecut": "line:edgecut",
}


def _fn_body(src: str, head: str) -> str:
    start = src.index(head)
    return src[start:src.index("\n  }\n", start)]


def test_every_bar_button_and_views_row_of_live_aboard_has_a_home():
    """The review's B-1 (⇕ Explode built and never drawn), by its kind: every button of the 3D bar (its report words,
    BAR_WORDS) and every row of Views ▾ (viewItems, floorItems, edgeItems and the panel's menuItems, read here) has a
    control in the regrouped arrangement, and the slot or the panels really hand it there."""
    house = _src("views/live_aboard_house.js")
    words = re.findall(r'"(\w+)"', re.search(r"export const BAR_WORDS = \[([^\]]+)\]", house).group(1))
    la = _src("views/live_aboard.js")
    rows = set()
    for head in ("  function viewItems(){", "  function floorItems(){"):
        rows |= set(re.findall(r'text: (?:prefGet\(PREF_TRAILS\) === "1" \? )?t\("([^"]+)"\)', _fn_body(la, head)))
        rows |= set(re.findall(r'\? t\("(Trails, last 30 min: Off)"\)', _fn_body(la, head)))
    if 'SHOW.SHOW_ITEMS.find(x => x.key === "edgecut")' in _fn_body(la, "  function edgeItems(){"):
        rows.add("edgecut")
    panel = _fn_body(_src("views/live_aboard_panel.js"), "  function menuItems(){")
    rows |= set(re.findall(r'text: t\("([^"]+)"\)', panel)) | set(re.findall(r'\["(atlas_3d_\w+)", t\(', panel))
    assert {"Whole house", "How it works", "Save this view", "All floors", "⇕ Explode", "Home view", "edgecut"} <= rows, rows
    found = [f"bar:{w}" for w in words] + [f"views:{r}" for r in sorted(rows)]
    missing = [k for k in found if k not in _LA_HOMES]
    assert missing == [], f"no home in the regrouped Atlas for {missing}"
    api = la[la.index("    homes(){"):la.index("    /** The feature is off")]
    go = _fn_body(la, "  function homesGoItems(find){")
    hm = _src("views/atlas_homes.js")
    lines = dict(re.findall(r'(\w+): \["(layers|screen|edge)", "\w+"\]', hm))
    provider = {"walls": "walls: ()" in api and "data-homes-walls" in hm, "camera": "angle: guard" in api and "data-homes-camera" in hm,
                "floors": "data-homes-floors" in hm and "la3dFocus(idx)" in _src("views/lights_map.js"),
                "zoom": "data-homes-zoom" in hm, "full": "full: guard" in api, "howto": "howto: guard" in api,
                "look": "lookItems: LOOKPICK" in api, "lines": "rows: guard(() => showRows())" in api,
                "settings": "homesHere" in _src("views/settings.js"), "badge": True, "mapping": True, "split": True}
    for key in found:
        home = _LA_HOMES[key]
        if home.startswith("line:"):
            assert home[5:] in lines, (key, home)
            if home == "line:explode":
                assert "explode: floorSteps" in api
        elif home.startswith("goto:"):
            assert "goItems: guard" in api and home[5:] in go, (key, home)
        else:
            assert provider[home], (key, home)


def _between(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_no_second_copy_of_what_the_old_layouts_already_do():
    """The review's E-1 (the owner's rule: no duplicate code, extend what exists): the device-type chips, the floor list
    and the way a ⋯ line is drawn (already drifted once: no title, a wall's brief, the perm tick, D-6) are one function
    each, called by the old layouts and the regrouped arrangement alike."""
    lm = _src("views/lights_map.js")
    bar = _between(lm, "  const layerBar = () => {", "  let layer = null;")
    homes = _between(lm, "  if (HOMES && _HOMES) {", "  cornersMount();")
    assert "classChips()" in bar and "floorList()" in bar
    assert "kinds: classChips()" in homes and "floorList()" in homes
    assert "lightClasses()" not in homes and "floorAggregate(" not in homes and "floorNameAtLevel(" not in homes
    show = _src("views/live_aboard_show.js")
    menu = _between(show, "export function createShowMenu(v){", "\n}\n")
    assert "showRow(doc, r, {" in menu and 'd("button", "la3d-stick")' not in menu
    hm = _src("views/atlas_homes.js")
    assert "L.row(doc, r, {" in hm and '"lv-homes-tick"' in hm and 'd("button", "lv-homes-tick")' not in hm
    assert "row: _showList ? _showList.showRow : null" in homes
    # A menu's rows: one renderer (lights_map.js menuRows) for Live Aboard's menus and the regrouped Atlas's, and the
    # Look list drawn in This screen from Live Aboard's own items.
    la = _src("views/live_aboard.js")
    om = _between(la, "  function openMenu(anchor, items){", "\n  }\n")
    assert "menuRows(m, items, {" in om and '"la3d-mrow"' not in om and "for (const it of items)" not in om
    assert "HOLD_MS, menuRows }" in la
    hom = _between(hm, "  function openMenu(anchor, items, side, refold){", "\n  }\n")
    assert "h.menuRows(m, shown.items, {" in hom and "foldItems(items, F.open," in hom and "for (const it of items)" not in hom
    assert "HM.foldItems(h.lookItems(), F.open, F.toggle)" in homes and "menuRows(list, shown.items, {" in homes and 'role: "radio"' not in homes
    # This screen's doors out are the header's own presses and the ⋯ list's way to Settings → Atlas.
    lp = _src("lights_panel.js")
    doors = _between(lp, "  _homesDoors(kiosk){", "\n  }\n")
    assert "refresh: ()=>this._refresh()," in doors and "toggle: ()=>this._toggleHa()" in doors
    assert 'this._goPanel({ view:"settings", tab:"atlas" })' in doors and "toggleHaSidebar" not in doors and "_boot()" not in doors
    assert 'onclick:()=>this._toggleHa()}' in lp and 'onclick:()=>this._refresh()},t("\\u21bb Refresh")' in lp
    assert "goTo: this._basicMode() || kiosk ? null : (t)=>this._goPanel(t)," in lp
    # Scenes' Vacation Mode: the Whole house bar's own Turn on, the banner's own Turn off question.
    assert "wh.vacationOn(ask)" in homes and "_vacAskOff(host," in homes and "host.onVacationModeEnable()" not in homes
    assert "await vacationOn(whApplyAsk); return;" in lm and 'onclick: () => _vacAskOff(host, node) }, t("Disable"))' in lm


def test_live_aboard_going_home_by_itself_puts_the_panel_away():
    """The review's D-4, its second half: Live Aboard going back home by itself (nobody there) closes the regrouped
    Atlas's open panel and menu through the card's own way, the one a touch on the view takes (onTouch: the rail's
    drawers' la3dCloseDrawer); only for the regrouped Atlas (p.homes), so the rail layout is as it was."""
    la = _src("views/live_aboard.js")
    assert 'if (bars === "aside" && homesOn && typeof touchCb === "function") { try { touchCb(); }' in la
    lm = _src("views/lights_map.js")
    homes = _between(lm, "  if (HOMES && _HOMES) {", "  cornersMount();")
    assert "la3dCloseDrawer = () => { if (homes && homes.isOpen) homes.close(); };" in homes


def test_full_screen_is_one_rule_and_the_phone_edge_one_row():
    """The review's D-5 and Choice 7: the per-form full-screen CSS (which lost to the phone's row rules, so the rail sat
    at its old place and the edge under the drawing) is gone from atlas_homes.js and Live Aboard's cover; the arrangement
    lays itself over the box the full-screen view covers (fullPlace), and the 3D view ends above a phone's rows. A
    phone's edge is one row that never wraps, Walls ▾ and the angles their own row (as on a desk)."""
    hm = _src("views/atlas_homes.js")
    assert ".lv-mapcard.lv-alone > .lv-homes-" not in hm and "function fullPlace(box, k){" in hm
    assert "edge.replaceChildren(...parts);\n    foot.replaceChildren(...fparts);" in hm
    phone_edge = re.search(r"\.lv-mapcard\.lv-display\.lv-homes:not\(\.lv-wall\) > \.lv-homes-edge\{[^}]*\}", hm).group(0)
    assert "flex-wrap:nowrap" in phone_edge
    la = _src("views/live_aboard.js")
    cover = la[la.index("const homesCoverCss = "):la.index("const coverCss = ")]
    assert ".lv-homes-rail{" not in cover and ".lv-homes-edge{" not in cover and "@media" not in cover and "rowsH > 0" in cover


def test_each_home_word_has_one_translation_wherever_the_atlas_loads_it():
    """i18n.js merges the lights panel's groups as they come: a word in two groups with two translations reads as either.
    The rail's and the edge's words have one translation each."""
    groups = json.loads(re.search(r"const I18N_GROUPS = (\[.*?\]);", _src("lights_panel.js")).group(1))
    for lang in ("de", "nl", "fr"):
        cats = {g: json.loads((_WWW / "i18n" / lang / f"{g}.json").read_text(encoding="utf-8")) for g in groups
                if (_WWW / "i18n" / lang / f"{g}.json").exists()}
        for word in ("Layers", "Scenes", "Announce", "This screen", "Controls", "Show the controls", "Flat", "3D", "Fit", "Go to ▾",
                     "All floors", "Tilted", "Top", "Turn 90°", "Whole house", "Only this screen changes", "Back to house defaults"):
            seen = {g: c[word] for g, c in cats.items() if word in c}
            assert len(set(seen.values())) <= 1, (lang, word, seen)
    de = json.loads((_WWW / "i18n" / "de" / "atlasmap.json").read_text(encoding="utf-8"))
    for word in ("Layers", "Scenes", "This screen", "Everyday", "For cleaning", "Show only one kind", "Go to ▾"):
        assert word in de, word


def test_the_3d_house_keeps_clear_of_the_controls_boxes_not_of_strips():
    """The re-check's B (the 3D house on his wall 11 % smaller than in the rail layout): the foot row was counted as the
    whole foot of the view and never faded, and the column as a whole strip plus the wall's own clear. Now Live Aboard's
    frame keeps clear of exactly the boxes the arrangement's controls cover (homesBoxes: the edge column, the foot row,
    the rail or its "› Controls" where they lie over the view), with HOMES_CLEAR px round each, by the band fit
    (live_aboard_house.js fillBand's boxes; tests/js/live_aboard_house.mjs holds what it does). The coordinator's rule
    after: ONE steady frame, clear of every box unless it covers nothing a tap reaches at the frame that doesn't keep
    clear of it (steadyBoxes, Live Aboard's own picking), decided by the geometry and kept for it; a box counts whether
    its control shows or has faded, and nothing frames the house again on a fade or a wake (the first touch on a wall
    only wakes it). On a wall the foot row fades with the bar (lights_panel.js's one rule). tests/test_atlas_homes_wall.py
    holds it in a real browser."""
    la = _src("views/live_aboard.js")
    pad = _between(la, "  function uiPad(){", "  const WALL_CLEAR = ")
    assert "lv-homes" not in pad.replace("(The regrouped Atlas's rail, edge column and foot row are not strips", "")
    assert "homesSide" not in la and "beside(g, hs)" not in la
    assert "homesWatch" not in la and "homesIdle" not in la, "nothing frames the house again on a fade or a wake"
    frame = _between(la, "  function frameFor(theta, phi, pts, side = null){", "  function isoAngle(){")
    assert "const boxes = band ? homesBoxes() : []" in frame and "pts.outline()" in frame
    assert "HOUSE.steadyBoxes(" in frame and "steadyMemo.get(key)" in frame and "const f = fit(keep);" in frame
    key = frame[frame.index("const key = ["):frame.index('].join("|");')]
    assert "shellSig" in key and "pad.H" in key and "theta" in key and "wall-active" not in key
    assert "onWallPage(root) || homesBoxes().length > 0" in la
    boxes = _between(la, "  function homesBoxes(){", "  const HOMES_CLEAR = ")
    assert '".lv-homes-edge, .lv-homes-foot, .lv-homes-rail:not(.hidden), .lv-homes-rail.hidden > .lv-homes-show"' in boxes
    assert "wall-active" not in boxes and "opacity" not in boxes, "a faded control's box still counts"
    under = _between(la, "  function tappableUnder(", "  /** A frame's middle moved")
    assert "roomAtScreen(cx, cy)" in under and "pickAt(cx, cy)" in under, "Live Aboard's own picking says what a tap reaches"
    lp = _src("lights_panel.js")
    assert ".psc-atlas .psc-scroll, .lv-alone-anchor > button, .lv-homes-foot\"," in lp
    assert ":host([data-wall]:not([data-wall-active])) .lv-homes-foot{opacity:0;pointer-events:none}" in lp
