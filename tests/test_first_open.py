# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Faster first open (graphics review 2026-12-05, item 9): the first screen's files are asked for together.

Every PadSpan file is loaded by a dynamic import, so the page's ?b= stamp carries down the tree
(tests/test_import_stamps.py). Awaited one after another, they cost a round trip each: the 3D Atlas's
first frame waited for some 66 in a row. Three things fix it, and this file holds them:

- each page names the files its first screen loads (its _FIRST_OPEN list: panel.js the Overview's,
  lights_panel.js the flat Atlas's, views/live_aboard.js what 3D adds), and first_open.js adds a
  <link rel="modulepreload"> for each as the page starts. Each list must be exactly what its page loads
  as it starts, worked out here from the imports themselves: a file missing from it is fetched a level
  at a time again, and one too many is fetched for nothing (asking for every later view up front made
  the Overview slower, the reviewers measured). A new import fails this test until it is listed.
- panel.js, views/overview.js and views/live_aboard.js start their own imports together (one
  `await Promise.all([...])`): the pattern on the left and the list on the right go in the same order,
  and each pair is held to the module's exports here, so a swapped pair can't hand a view the wrong file.
- the panel's later views load after the first draw, not ahead of it.

"Loads as it starts" means an import( that runs when its module runs (tests/js_imports.py reads it).
"""

from __future__ import annotations

import re

import pytest

from tests.js_imports import COMMENTS as _COMMENTS
from tests.js_imports import HEAL
from tests.js_imports import WWW as _WWW
from tests.js_imports import exports, imports_at_load, loads_at_start, rel, split_top, together

_OWN = "new URL(import.meta.url).search"

# The lists, as each page must have them: what it loads as it starts, less the page itself and first_open.js
# (loaded already by the time it names anything).
_PAGES = {"overview": "panel.js", "atlas_flat": "lights_panel.js", "atlas_3d": "views/live_aboard.js"}


def expected() -> dict[str, list[str]]:
    skip = {"first_open.js"}
    flat_has = set(loads_at_start("views/lights_map.js"))     # loaded wherever Live Aboard is opened from
    return {
        "overview": [f for f in loads_at_start("panel.js") if f not in skip | {"panel.js"}],
        "atlas_flat": [f for f in loads_at_start("lights_panel.js") if f not in skip | {"lights_panel.js"}],
        "atlas_3d": [f for f in loads_at_start("views/live_aboard.js") if f not in skip | flat_has | {"views/live_aboard.js"}],
    }


def listed() -> dict[str, list[str]]:
    out = {}
    for entry, page in _PAGES.items():
        src = (_WWW / page).read_text(encoding="utf-8")
        if "\nconst _FIRST_OPEN = [\n" in src:
            at = src.index("\nconst _FIRST_OPEN = [\n")
            out[entry] = re.findall(r'"([^"]+)"', src[at:src.index("\n];", at)])
    return out


def _js_list(files: list[str]) -> str:
    """A list as the pages write it (for the failure message: paste it in)."""
    lines, line = [], "  "
    for f in files:
        item = f'"{f}", '
        if len(line) + len(item) > 118:
            lines.append(line.rstrip())
            line = "  "
        line += item
    return "\n".join(lines + [line.rstrip()])


# ── the lists ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("entry", ["overview", "atlas_flat", "atlas_3d"])
def test_each_list_is_what_its_first_screen_loads(entry: str) -> None:
    want, have = expected()[entry], listed().get(entry)
    assert have is not None, f"{_PAGES[entry]} has no _FIRST_OPEN list"
    assert len(have) == len(set(have)), f"{entry}: a file listed twice"
    assert set(have) == set(want), (
        f"{_PAGES[entry]}'s _FIRST_OPEN is not what it loads as it starts.\n"
        f"  missing (fetched a level at a time again): {sorted(set(want) - set(have))}\n"
        f"  not loaded at start (fetched for nothing): {sorted(set(have) - set(want))}\n"
        f"The list as it should be:\n{_js_list(want)}")


def test_the_lists_name_real_files_and_keep_to_the_first_screen() -> None:
    lists = listed()
    for entry, files in lists.items():
        for f in files:
            assert (_WWW / f).is_file(), f"{entry}: {f} is not a file"
    # The trap the reviewers measured: the panel's later views are not named up front (they load after the first
    # draw), and nor is the 3D view on a flat screen.
    later = {p.removeprefix("./") for p in re.findall(r'"(\./views/\w+\.js)"', (_WWW / "panel.js").read_text(encoding="utf-8"))}
    assert later & set(lists["overview"]) == {"views/overview.js", "views/follow.js"}
    assert "views/maps.js" not in lists["overview"] and "views/settings.js" not in lists["overview"]
    assert "views/live_aboard.js" not in lists["atlas_flat"] and "vendor/three/three.module.min.js" not in lists["atlas_flat"]
    assert "vendor/three/three.module.min.js" in lists["atlas_3d"] and "views/live_aboard_house.js" in lists["atlas_3d"]


def test_the_scanner_reads_what_runs_at_load() -> None:
    src = """
const A = await import(`./a.js${q}`);
const [B, { c }] = await Promise.all([
  import(`./b.js${q}`),                            // in a list
  import(`./c.js${q}`).catch(err => { console.warn("x", err); return null; }),
]);
import(`./d.js${q}`).then(m => { D = m; }).then(() => import(`./e.js${q}`)).catch(() => {});
const re = /[{(]import\\(/g, s = "import(`./no1.js`)", t = `${"}"} import(./no2.js)`;
// import(`./no3.js`)
function f() { return import(`./no4.js${q}`); }
const g = () => import(`./no5.js${q}`);
export const h = async (x) => (await import(`./no6.js${q}`)).run(x);
const o = { k: () => import(`./no7.js${q}`) };
const P = Promise.allSettled([import(`./f.js${q}`)]);
const G = await import(`./g.js${_shared}`).catch(() => import(`./no8.js${q}`));
"""
    assert [re.search(r"\./(\w+)\.js", a).group(1) for a in imports_at_load(src)] == ["a", "b", "c", "d", "e", "f", "g"]


def test_the_pages_name_their_files_before_they_await_anything() -> None:
    for page, call in [
        # 2026-12-22 (the report's client_load): each page keeps the module, and the two pages say when they began.
        ("panel.js", "import(`./first_open.js?b=${BUILD_ID}`).then(m => { FIRST_OPEN = m; m.preloadFiles(_FIRST_OPEN); "
                     "m.notePageStart(_OPENED_AT); }).catch(() => {});"),
        ("lights_panel.js", "import(`./first_open.js${STAMP}`).then(m => { FIRST_OPEN = m; m.preloadFiles(_FIRST_OPEN); "
                            "m.notePageStart(_OPENED_AT); }).catch(() => {});"),
        # The 3D view's: the panel's own copy (_shared: never a retry's second one, the review's B1).
        ("views/live_aboard.js", "import(`../first_open.js${_shared}`).then(m => { FIRST_OPEN = m; m.preloadFiles(_FIRST_OPEN); })"
                                 ".catch(() => {});"),
    ]:
        src = _COMMENTS.sub("", (_WWW / page).read_text(encoding="utf-8"))
        assert src.count(call) == 1, f"{page} doesn't name its first screen's files: {call}"
        assert src.index(call) < src.index("await "), f"{page}: the files are named only after the page has waited for something"


def test_a_preload_is_asked_for_at_the_importers_address() -> None:
    """A modulepreload at any other address than the import's is a second fetch: the same file, its stamp, from www/."""
    src = (_WWW / "first_open.js").read_text(encoding="utf-8")
    assert "const STAMP = new URL(import.meta.url).search;" in src
    assert 'const ROOT = new URL("./", import.meta.url);' in src
    assert "const href = new URL(path + STAMP, ROOT).href;" in src
    assert 'link.rel = "modulepreload";' in src and "link.href = href;" in src
    assert "import(" not in _COMMENTS.sub("", src), "first_open.js imports nothing: the pages load it first"


# ── the imports started together ───────────────────────────────────────────────

@pytest.mark.parametrize("page, least", [("panel.js", 4), ("views/overview.js", 15), ("views/live_aboard.js", 40)])
def test_a_pages_imports_start_together_and_each_name_is_its_files(page: str, least: int) -> None:
    pairs = together(page)
    assert len(pairs) >= least, f"{page}: only {len(pairs)} imports started together"
    src = _COMMENTS.sub("", (_WWW / page).read_text(encoding="utf-8"))
    for pat, imp, file in pairs:
        if "vendor" in file.parts:
            assert pat == "THREE"
            continue
        have = exports(file)
        if pat.startswith("{"):
            names = [re.split(r"\s*:\s*", p)[0].strip() for p in split_top(pat[1:-1])]
            missing = [n for n in names if n not in have]
            assert not missing, f"{page}: {pat} is paired with {rel(file)}, which doesn't export {missing}"
        else:
            assert re.fullmatch(r"[\w$]+", pat), pat
            used = set(re.findall(r"(?<![\w$.])" + re.escape(pat) + r"\??\.([\w$]+)", src))
            assert used or re.search(r"(?<![\w$.])" + re.escape(pat) + r"(?![\w$])", src[src.index("]);") :]), \
                f"{page}: {pat} ({rel(file)}) is never used"
            missing = sorted(used - have)
            assert not missing, f"{page}: {pat} is paired with {rel(file)}, which doesn't export {missing}"
    # Every import the two views make as they load is in the list (but first_open.js's, which nothing waits for);
    # none is still awaited on its own, one after another. panel.js starts its optional ones unawaited, as before.
    if page != "panel.js":
        alone = [a for a in imports_at_load((_WWW / page).read_text(encoding="utf-8"))
                 if not any(imp.startswith(f"import({a})") for _, imp, _ in pairs) and not a.startswith("`../first_open.js")]
        assert alone == [], f"{page}: imported as it loads, but not with the others: {alone}"


def test_optional_imports_stay_optional() -> None:
    """Each import that had a .catch (the page goes on without it) still has it, in the list. A heal (the import asked
    for again under the file's own address if the page's failed, js_imports.heals) is not one: the view needs it."""
    for page, optional in [
        ("views/overview.js", ["atlas_fit", "iphone_irk", "whos_where", "location_health"]),
        ("views/live_aboard.js", ["live_aboard_furniture", "atlas_weather", "live_aboard_weather", "live_aboard_showcase",
                                  "view_tone", "live_aboard_studio", "live_aboard_looks", "live_aboard_rooms", "dialog_keys",
                                  "live_aboard_devices", "live_aboard_tracked", "people_trails", "live_aboard_marks",
                                  "live_aboard_motion", "live_aboard_raised", "live_aboard_panel", "live_aboard_show",
                                  "live_aboard_edgecut", "scene_row", "live_aboard_director", "person_home", "live_aboard_fps",
                                  "live_aboard_walk", "live_aboard_storey", "outdoor_space", "live_aboard_where"]),
    ]:
        pairs = {t.stem: imp for _, imp, t in together(page)}
        for name in pairs:
            caught = ".catch(" in HEAL.sub("", pairs[name])
            assert caught == (name in optional), f"{page}: {name} {'lost its' if name in optional else 'gained a'} .catch"


# ── the later views ────────────────────────────────────────────────────────────

def test_the_later_views_load_after_the_first_draw() -> None:
    src = (_WWW / "panel.js").read_text(encoding="utf-8")
    code = _COMMENTS.sub("", src)
    # Started only from _afterFirstDraw, never as the critical modules come in.
    assert code.count("_startDeferredLoads") == 3, "defined, and called in _afterFirstDraw only (its two ways)"
    after = code[code.index("function _afterFirstDraw() {"):code.index("}", code.index("function _afterFirstDraw() {"))]
    assert "requestAnimationFrame(() => setTimeout(_startDeferredLoads, 0))" in after
    assert "_criticalPromise.then(() => {\n        _startDeferredLoads();" not in src
    # _afterFirstDraw: after the view's own draw has gone in, in _renderCurrentView.
    render = code[code.index("  _renderCurrentView(fromPoll){"):]
    first = render.index("_afterFirstDraw();")
    swap = render.rindex("this.$content.appendChild(frag);", 0, first)
    assert "this._renderFailCount = 0;" in render[swap:first] and len(render[swap:first]) < 400, \
        "_afterFirstDraw in the swap, right after the new content went in and the render was counted good"
    assert render.index("node = mod.render(this._ctx());") < swap
