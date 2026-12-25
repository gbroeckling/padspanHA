# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every panel module is asked for under ONE address: `file.js?b=<stamp>`.

The stamp (docs/06_UI_CACHE_BUSTING.md) is what makes a browser fetch a file
again after an update. Two things go wrong when an import is written another
way, and neither looks like a caching problem:

- An import with no stamp is kept by the browser, so an updated install goes on
  running the old file. A static `import … from "./x.js"` can never carry one.
- A module is one copy per ADDRESS, not per file. `x.js` and `x.js?b=1` are two
  modules, each with its own state. One file asked for both ways is downloaded
  twice and runs twice.

So there is one way to write an import, by where the file sits:

- panel.js and lights_panel.js are loaded by Home Assistant with more than the
  stamp in their address (`?v=…&b=…`). They pass on the `b` alone:
  `?b=${BUILD_ID}` in panel.js, `${STAMP}` in lights_panel.js.
- Every other module was itself loaded with `?b=<stamp>` and passes its own
  query on: `${new URL(import.meta.url).search}`, written out or held in one
  constant of the file.
- The 3D view's own files may carry `&retry=n` after it (a download asked for
  again, lights_map.js _laLoad): what they import of the panel's they ask for
  under the page's stamp, that query without the retry, held in
  `const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\\d+/, "");`.
  Asked for under the retry, each of those would run a second copy. One the
  page may not hold yet, and the 3D file needs, has one fallback: asked for
  again under the file's own address if the page's failed (tests/js_imports.py
  HEAL), the only copy then, so a retry heals it too. A module a heal can
  reach, and what it imports in turn, asks for the panel's modules the same
  way, so a healed copy never passes the retry on.

lib/ (Preact, as published) and vendor/ are third-party builds: what they
import among themselves is theirs. What imports THEM is held to the rule.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.js_imports import heals

_WWW = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_OWN = "new URL(import.meta.url).search"
_FILES = sorted(p for p in _WWW.rglob("*.js")
                if "vendor" not in p.relative_to(_WWW).parts and "lib" not in p.relative_to(_WWW).parts)
_IDS = [p.relative_to(_WWW).as_posix() for p in _FILES]

# A statement, not prose: `import "x"`, `import a, { b } from "x"`, `export { a } from "x"`, `export * from "x"`.
_STATIC = re.compile(r"""^[ \t]*(?:import\s*(?:[\w$*{},\s]+?\s*from\s*)?|export\s*(?:\*|\{[^}]*\})\s*from\s*)["'][^"'\n]+["']""", re.M)
_DYNAMIC = re.compile(r"(?<![\w.$])import\s*\(")


def _static_imports(src: str) -> list[str]:
    return [m.group(0).strip() for m in _STATIC.finditer(src)]


def _dynamic_imports(src: str) -> list[str]:
    """The argument of every `import(…)` in code (comment lines and trailing comments skipped)."""
    out = []
    for m in _DYNAMIC.finditer(src):
        before = src[src.rfind("\n", 0, m.start()) + 1:m.start()]
        if before.lstrip().startswith(("//", "*", "/*")) or re.search(r"(?<!:)//", before):
            continue
        i, depth = m.end(), 1
        while i < len(src) and depth:
            depth += (src[i] == "(") - (src[i] == ")")
            i += 1
        out.append(src[m.end():i - 1].strip())
    return out


def _badly_stamped(name: str, src: str) -> list[str]:
    """The dynamic imports in `src` that do not pass the stamp on the way `name` must."""
    if name == "panel.js":
        ok = lambda arg: "?b=${BUILD_ID}" in arg  # noqa: E731
    elif name == "lights_panel.js":
        ok = lambda arg: arg.endswith(".js${STAMP}`")  # noqa: E731
    else:
        held = set(re.findall(r"\bconst\s+([\w$]+)\s*=\s*" + re.escape(_OWN) + r"\s*;", src))
        held |= set(re.findall(r"\bconst\s+([\w$]+)\s*=\s*" + re.escape(_OWN + _NO_RETRY) + r"\s*;", src))
        ok = lambda arg: ("${" + _OWN + "}" in arg  # noqa: E731
                          or any(arg.endswith(".js${" + n + "}`") for n in held))
    return [arg for arg in _dynamic_imports(src) if not ok(arg)]


# The one import that takes its stamp from the module that loaded it: the
# Furnish tool's flows, handed live_aboard.js's own query as `base` (its own
# flows; the panel's under _shared).
_HANDED_DOWN = {"views/live_aboard_furnish.js": ["`./${file}${stamp}`"]}
# The 3D code asked again after its download failed (graphics review item 4, G4: lights_map.js _laLoad): a browser keeps
# a failed module per address, so the retry is asked under `?b=<stamp>&retry=n` on purpose (_laQ), as panel.js does for
# the sample house. Only on that failure path, and the Plans list asks for it at the same address. The regrouped Atlas's
# own file the same way (homesModule, review D-1: a wall whose arrangement did not arrive gets it back by itself).
_RETRIED = {"views/lights_map.js": ["`./atlas_homes.js${_retryQ(_homesTry)}`", "`./live_aboard.js${_laQ()}`", "`./live_aboard.js${_laQ()}`"]}
# The page's stamp from a 3D file's own query (see the header).
_NO_RETRY = '.replace(/[?&]retry=\\d+/, "")'



@pytest.mark.parametrize("path", _FILES, ids=_IDS)
def test_every_import_carries_the_stamp(path: Path) -> None:
    name = path.relative_to(_WWW).as_posix()
    src = path.read_text(encoding="utf-8")
    assert _static_imports(src) == [], (
        f"{name} has a static import, which cannot carry the ?b= stamp: write "
        "const { x } = await import(`./file.js${" + _OWN + "}`);")
    assert _badly_stamped(name, src) == _HANDED_DOWN.get(name, []) + _RETRIED.get(name, []), (
        f"{name} imports a module without passing the stamp on the one way this file must (see this test's header)")


def test_the_two_pages_pass_on_the_b_of_their_own_address_and_nothing_else() -> None:
    panel = (_WWW / "panel.js").read_text(encoding="utf-8")
    assert 'return new URL(import.meta.url).searchParams.get("b") || RELEASE_BUILD_ID;' in panel
    atlas = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    assert 'const STAMP = ((b) => (b ? `?b=${b}` : ""))(new URL(import.meta.url).searchParams.get("b"));' in atlas
    # Their own query has ?v= in it (panel.py): passed on whole, every file below would get a second address.
    assert "${" + _OWN + "}" not in panel and "${" + _OWN + "}" not in atlas
    # The Furnish flows' stamp is the 3D view's own query.
    assert "base: new URL(import.meta.url).search," in (_WWW / "views" / "live_aboard.js").read_text(encoding="utf-8")
    assert "const stamp = OWN_FLOWS.has(file) ? ctx.base || \"\" : _shared;" in (_WWW / "views" / "live_aboard_furnish.js").read_text(encoding="utf-8")


def test_the_walk_reads_real_imports() -> None:
    """The check is not passing because it finds nothing."""
    found = sum(len(_dynamic_imports(p.read_text(encoding="utf-8"))) for p in _FILES)
    assert found > 250, found


@pytest.mark.parametrize("name, line", [
    ("views/calibration.js", 'import { attachPanZoom } from "./pan_zoom.js";'),
    ("views/stack_transform.js", 'export { bestCircleWall,\n         roomEdgeForCircle } from "./wall_geom.js";'),
    ("views/purelive.js", 'import "../lib/preact-bundle.js";'),
])
def test_a_static_import_is_caught(name: str, line: str) -> None:
    assert _static_imports("const a = 1;\n" + line + "\n") != [], name


@pytest.mark.parametrize("name, line", [
    ("views/overview.js", 'import("./radio_map.js?b=" + (ctx.state.buildId || "")).then(use);'),   # another stamp
    ("views/overview.js", 'const M = await import("./radio_map.js");'),                              # no stamp
    ("views/overview.js", "const M = await import(`./radio_map.js${q}`);"),                          # q is not this file's query
    ("panel.js", "const M = await import(`./views/room_color.js${new URL(import.meta.url).search}`);"),
    ("lights_panel.js", "const M = await import(`./views/light_codes.js${new URL(import.meta.url).search}`);"),
])
def test_an_import_stamped_another_way_is_caught(name: str, line: str) -> None:
    assert _badly_stamped(name, "const q = somethingElse;\n" + line + "\n") != [], line


def test_the_accepted_spellings_pass() -> None:
    own = "const A = await import(`./a.js${new URL(import.meta.url).search}`);\n"
    held = "const _q = new URL(import.meta.url).search;\nconst B = await import(`./b.js${_q}`).catch(() => null);\n"
    assert _badly_stamped("views/x.js", own + held + "// import('./c.js') in a comment\n") == []
    assert _badly_stamped("panel.js", "import(`${path}?b=${BUILD_ID}`).then(use);\n") == []
    assert _badly_stamped("lights_panel.js", "import(`./views/ui_error.js${STAMP}`);\n") == []


# ── A retry asks again for the 3D view's own files only (the graphics review's B1) ────────────────────────────────────

def _imports_named(rel_path: str) -> list[tuple[str, str]]:
    """(the file it names, the import's argument) for each import of `rel_path` that names a file; the Furnish tool's
    flows, asked for by name (modOf), with the argument None."""
    from tests.js_imports import rel, target  # noqa: PLC0415
    p = (_WWW / rel_path).resolve()
    src = p.read_text(encoding="utf-8")
    out = [(rel(t), a) for a in _dynamic_imports(src) if (t := target(p, a)) and t.is_file()]
    if rel_path == "views/live_aboard_furnish.js":
        out += [(rel((p.parent / f).resolve()), None) for f in re.findall(r'"((?:live_aboard|robovac)_[a-z_]+\.js)"', src)
                if (p.parent / f).is_file()]
    return out


# An own file with nothing to share: pure maths, no imports and no state (tests/test_live_aboard_house.py holds it
# import-free). A second copy is the same functions, so importing it does not make a file the 3D view's own: the Plans
# list (live_aboard_plans.js, the page's one copy) says "1.4 m east" through it (the compass card's C9).
_NOTHING_TO_SHARE = {"views/fabric_compass.js"}


def _three_d_own() -> set[str]:
    """The 3D view's own files: what live_aboard.js loads as it starts that neither the panel nor the flat Atlas loads
    as they start (any of them may be the download that failed), and every file the view loads later that imports one
    of those (so it shares their copies; one with nothing to share, _NOTHING_TO_SHARE, aside)."""
    from tests.js_imports import loads_at_start  # noqa: PLC0415
    panel = set(loads_at_start("views/lights_map.js")) | set(loads_at_start("panel.js"))
    own = set(loads_at_start("views/live_aboard.js")) - panel
    reach, todo = set(own), list(own)
    while todo:
        f = todo.pop()
        if "vendor" not in f:
            for t, _ in _imports_named(f):
                if t not in panel and t not in reach:
                    reach.add(t)
                    todo.append(t)
    grew = True
    while grew:
        grew = False
        for f in sorted(reach - own):
            if "vendor" not in f and any(t in own - _NOTHING_TO_SHARE for t, _ in _imports_named(f)):
                own.add(f)
                grew = True
    return own


def test_a_retry_asks_again_only_for_the_3d_views_own_files() -> None:
    """After a failed download lights_map.js asks for live_aboard.js again under `&retry=n`, and each file passed its
    own query on to everything it imported: the retry ran second copies of lights_map.js, dialog_keys.js, i18n.js,
    atlas_screen.js, atlas_weather.js, scene_row.js, iso_lights.js, editions.js and ui_error.js, with their own
    listeners and timers, dialog keys the panel's prune never reached and a language of their own. Now a 3D file passes
    its query on to the 3D view's own files only, and asks for every other under the page's stamp (_shared)."""
    own = _three_d_own()
    assert {"views/live_aboard.js", "views/live_aboard_house.js", "vendor/three/three.module.min.js"} <= own
    assert not own & {"views/lights_map.js", "views/i18n.js", "views/dialog_keys.js", "views/iso_lights.js",
                      "views/atlas_screen.js", "views/robovac_card.js", "views/live_aboard_plans.js"}
    shared = "${_shared}`"
    wrong = []
    for f in sorted(own):
        if "vendor" in f:
            continue
        src = (_WWW / f).read_text(encoding="utf-8")
        fallbacks = {again for _, again in heals(src)}
        for t, arg in _imports_named(f):
            if arg is None or arg.startswith("`./${file}") or arg in fallbacks:
                continue
            if (t in own) == arg.endswith(shared):
                wrong.append(f"{f} -> {t}: {arg}")
        if shared[:-1] in src:
            assert "const _shared = " + _OWN + _NO_RETRY + ";" in src, f
    assert wrong == [], wrong
    # The Furnish tool's flows: its own at the view's address, the panel's under the page's stamp.
    furnish = (_WWW / "views" / "live_aboard_furnish.js").read_text(encoding="utf-8")
    flows = {t for t, a in _imports_named("views/live_aboard_furnish.js") if a is None}
    named = set(re.findall(r'"([a-z_]+\.js)"', re.search(r"const OWN_FLOWS = new Set\(\[([^\]]*)\]\);", furnish).group(1)))
    assert {f"views/{n}" for n in named} == flows & own and flows - own, (named, flows)
    assert "const stamp = OWN_FLOWS.has(file) ? ctx.base || \"\" : _shared;" in furnish
    # The Plans list uses the module the Atlas has, and never an address but the one a load asks for now.
    lm = (_WWW / "views" / "lights_map.js").read_text(encoding="utf-8")
    plans = lm[lm.index("export const la3dPlansList"):lm.index("export const la3dCarryOpenings")]
    assert "if (!_LA && _laLoading) await _laLoading;" in plans and "(_LA || await import(`./live_aboard.js${_laQ()}`))" in plans


def _required_at_start(entry: str) -> set[str]:
    """Every file `entry` surely holds once it has started: what it imports as it loads with no .catch (it fails
    without them), and what those import the same way."""
    from tests.js_imports import imports_at_load, rel, target  # noqa: PLC0415
    seen, todo = set(), [(_WWW / entry).resolve()]
    while todo:
        f = todo.pop()
        if f in seen or not f.is_file():
            continue
        seen.add(f)
        if "vendor" in f.parts:
            continue
        src = f.read_text(encoding="utf-8")
        todo += [t for a in imports_at_load(src) if (t := target(f, a)) and not _caught(src, a)]
    return {rel(f) for f in seen}


def _caught(src: str, arg: str) -> bool:
    """Is the import of `arg` caught (the module goes on without it, or asks again): a .catch right after it, or at
    the end of its .then on the same line (first_open.js, which nothing waits for)?"""
    m = re.search(r"import\(\s*" + re.escape(arg) + r"\s*\)(\s*\.catch\(|\.then\([^\n]*\.catch\()?", src)
    return bool(m and m.group(1))


def test_a_panel_module_a_3d_file_needs_is_healed_by_a_retry() -> None:
    """The graphics review's C2: since a retry asks for the panel's modules under the page's stamp, one of those that
    failed stayed failed (a browser keeps a failed module per address), so the 3D file that needs it, and the 3D view,
    could never come back: i18n.js and atlas_screen.js in live_aboard.js, iso_motion.js, door_types.js and
    outdoor_space.js in live_aboard_house.js, room_spot.js in live_aboard_tracked.js and the rest below. Each the
    page may not hold (one the Atlas card that loads the 3D view, lights_map.js, can be without: whichever page holds
    the card) is asked for again under the 3D file's own address if the page's failed: a heal (tests/js_imports.py
    HEAL)."""
    from tests.js_imports import imports_at_load, rel, target  # noqa: PLC0415
    sure = _required_at_start("views/lights_map.js")
    own = _three_d_own()
    healed, unhealed = set(), []
    for f in sorted(own):
        if "vendor" in f:
            continue
        p = _WWW / f
        src = p.read_text(encoding="utf-8")
        heal_of = {first for first, _ in heals(src)}
        for arg in imports_at_load(src):
            t = target(p, arg)
            if not t or not t.is_file() or rel(t) in own or not arg.endswith("${_shared}`"):
                continue
            if arg in heal_of:
                healed.add(f"{f} -> {rel(t)}")
            elif not _caught(src, arg) and rel(t) not in sure:
                unhealed.append(f"{f} -> {rel(t)}")
    assert unhealed == [], unhealed
    assert {"views/live_aboard.js -> views/i18n.js", "views/live_aboard.js -> views/atlas_screen.js",
            "views/live_aboard_house.js -> views/iso_motion.js", "views/live_aboard_tracked.js -> views/room_spot.js",
            "views/live_aboard_house.js -> views/door_types.js"} <= healed, healed
    # Only under the 3D file's own address, the one a retry changes: never another stamp or none.
    for f in sorted(own):
        if "vendor" not in f:
            src = (_WWW / f).read_text(encoding="utf-8")
            held = set(re.findall(r"\bconst\s+([\w$]+)\s*=\s*" + re.escape(_OWN) + r"\s*;", src))
            for _, again in heals(src):
                assert any(again.endswith("${" + n + "}`") for n in held | {_OWN}), (f, again)


def _reached_through_a_heal(own: set[str]) -> set[str]:
    """Every panel module a heal can run under a 3D file's address (&retry=n): each a heal asks for again there, in a
    3D file or in one of these, and everything those import, at load or later (any of it may be the copy that failed,
    and asked for again the same way)."""
    from tests.js_imports import rel, target  # noqa: PLC0415
    reached: set[str] = set()
    todo = [f for f in own if "vendor" not in f]
    seen = set(todo)
    while todo:
        f = todo.pop()
        p = _WWW / f
        src = p.read_text(encoding="utf-8")
        nxt = [rel(t) for _, again in heals(src) if (t := target(p, again)) and t.is_file()]
        if f not in own:
            nxt += [t for t, _ in _imports_named(f)]
        for t in nxt:
            if t not in own and t not in seen:
                seen.add(t)
                reached.add(t)
                todo.append(t)
    return reached


def test_a_module_a_heal_reaches_asks_for_the_panels_under_the_pages_stamp() -> None:
    """The re-review's B2: a panel module healed (asked for again under a 3D file's own address, &retry=n, once the
    page's copy failed) passed that address on to what it imported: atlas_screen.js healed asked for i18n.js under
    &retry=n too, a second copy that never got the panel's language ("Live Aboard" on a German page). Every module a
    heal can reach, and what those import in turn, asks for the panel's modules as a 3D file does: under the page's
    stamp, and again under its own address only if that failed."""
    own = _three_d_own()
    reached = _reached_through_a_heal(own)
    assert {"views/atlas_screen.js", "views/i18n.js", "views/live_aboard_photo.js", "views/ui_error.js",
            "views/robovac_card.js", "views/robovac_works.js", "views/cleanup_card.js", "views/atlas_weather.js",
            "views/door_types.js", "views/wall_materials.js"} <= reached, reached
    assert not reached & {"views/lights_map.js", "views/dialog_keys.js"}, reached
    wrong = []
    for f in sorted(reached):
        src = (_WWW / f).read_text(encoding="utf-8")
        pairs = heals(src)
        firsts, fallbacks = {a for a, _ in pairs}, {b for _, b in pairs}
        for t, arg in _imports_named(f):
            if arg in fallbacks:
                continue
            if t in own or arg not in firsts:
                wrong.append(f"{f} -> {t}: {arg}")
        if pairs:
            assert "const _shared = " + _OWN + _NO_RETRY + ";" in src, f
            held = set(re.findall(r"\bconst\s+([\w$]+)\s*=\s*" + re.escape(_OWN) + r"\s*;", src))
            for _, again in pairs:
                assert any(again.endswith("${" + n + "}`") for n in held | {_OWN}), (f, again)
    assert wrong == [], wrong

