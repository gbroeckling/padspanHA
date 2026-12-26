# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The regrouped Atlas's words in German, French and Dutch (views/atlas_homes.js).

Its own words are entries "homes|<English>", asked for only while atlas_homes.js draws (views/i18n.js within): the
0.38.375 builder's Dutch and French words were shared entries, which every old-layout control with the same English
showed too, with the layout off. So a word added for this layout is always its own entry, never a shared one.

The lines that build what it shows are marked "// i18n context: homes" (scripts/i18n_coverage.py context_keys):
atlas_homes.js itself, the host's block in lights_map.js (and its class chips and menus' ✕), Live Aboard's Go to ▾
list, Look list and home view lines, the ⋯ list's lines (live_aboard_show.js) and the scene tiles (scene_row.js).
Each of their texts has a word in de, fr and nl on the Atlas page (lights_panel.js I18N_GROUPS).

That count only sees the marked lines. What the layout really draws is compared with the English run place by place,
under the DOM shim (flat) and on the demo in a real browser (flat and 3D): what is still English there is held under a
ceiling that may only go down (the old layouts' own parts the panels hold: the presets bar, Floor / Spacing / L-R,
Save view and Reset view; the whole Atlas's Dutch and French pass is theirs).

    python tests/test_atlas_homes_words.py     # the marked texts, and how many have no word per language
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

if __name__ == "__main__":   # run as a script: the repository's root for the import below
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.gfx_browser import gfx_browser, gfx_demo  # noqa: E402, F401  (the shared browser fixtures)

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")
_SHIPPED = ("de", "fr", "nl")
_PH = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def _cov():
    script = _ROOT / "scripts" / "i18n_coverage.py"
    if not script.is_file():
        pytest.skip("no scripts/i18n_coverage.py in this tree")
    spec = importlib.util.spec_from_file_location("i18n_coverage", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def texts() -> dict[str, Path]:
    """The texts of the marked lines: English -> the file that asks for it."""
    return _cov().context_keys("homes")


def page_groups() -> list[str]:
    src = (_WWW / "lights_panel.js").read_text(encoding="utf-8")
    return json.loads(re.search(r"const I18N_GROUPS = (\[.*?\]);", src).group(1))


def page_catalog(lang: str) -> dict:
    """The Atlas page's entries in one language, as i18n.js holds them (every group it loads, merged)."""
    cat: dict = {}
    for g in page_groups():
        f = _WWW / "i18n" / lang / f"{g}.json"
        if f.is_file():
            cat.update(json.loads(f.read_text(encoding="utf-8")))
    return cat


def word(lang: str, text: str, cat: dict | None = None):
    """What the regrouped layout shows for `text` in `lang`: its own entry, the shared one, or None (English)."""
    cat = page_catalog(lang) if cat is None else cat
    return cat.get(f"homes|{text}", cat.get(text))


def untranslated(lang: str) -> list[str]:
    cat = page_catalog(lang)
    return [k for k in texts() if word(lang, k, cat) is None]


def test_every_text_of_the_regrouped_layout_has_a_word_in_each_language() -> None:
    """A new English-only word in atlas_homes.js, or in the host's lines for it, fails here."""
    words = texts()
    assert len(words) >= 330, len(words)
    # The marked lines, file by file: a merge that moves code out of them drops its texts from here.
    assert {p.name for p in words.values()} == {"atlas_homes.js", "lights_map.js", "live_aboard.js", "live_aboard_show.js",
                                               "live_aboard_looks.js", "live_aboard_panel.js", "scene_row.js"}
    for need in ("Layers", "Scenes", "This screen", "Back to house defaults", "Full screen", "◎ Find active", "Saved views"):
        assert need in words, need
    for lang in _SHIPPED:
        assert untranslated(lang) == [], (lang, untranslated(lang)[:10])


def test_its_own_words_are_its_words_and_well_formed() -> None:
    """Every "homes|" entry is one of its texts, in atlasmap.json (CONTEXTS), with the English's placeholders only."""
    words = texts()
    for lang in _SHIPPED:
        for f in sorted((_WWW / "i18n" / lang).glob("*.json")):
            for k, v in json.loads(f.read_text(encoding="utf-8")).items():
                if not k.startswith("homes|"):
                    continue
                assert f.name == "atlasmap.json", (lang, f.name, k)
                en = k[len("homes|"):]
                assert en in words, (lang, k)
                for s in (v.values() if isinstance(v, dict) else [v]):
                    assert isinstance(s, str) and s.strip() and set(_PH.findall(s)) <= set(_PH.findall(en)), (lang, k)


def test_only_the_regrouped_layout_asks_for_its_words() -> None:
    """within() is called by atlas_homes.js alone, and only with "homes"; no file asks for a "homes|" entry by hand. So
    an old layout's control never shows one of its words: with the layout off atlas_homes.js is not even loaded
    (test_atlas_homes.py holds the old layouts to the release's, word for word, in en, de, nl and fr)."""
    callers = []
    for p in sorted(_WWW.rglob("*.js")):
        if "vendor" in p.parts or p.name == "i18n.js":
            continue
        src = p.read_text(encoding="utf-8")
        if re.search(r"""\.within\(|(?<![\w.$])within\(\s*["'`]""", src):   # i18n.js's (dialog_keys.js has a within of its own)
            callers.append(p.name)
        assert not re.search(r"""(?<![\w.$])tn?\(\s*(?:[^,()]+,\s*)?"homes\|""", src), p.name
    assert callers == ["atlas_homes.js"], callers
    src = (_WWW / "views" / "atlas_homes.js").read_text(encoding="utf-8")
    assert re.findall(r"\.within\(([^,]+),", src) == ['"homes"']
    assert "let h = ownHost(h0);" in src and "if (next) h = ownHost(next);" in src


def _node(script: str, *args: str) -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(Path(__file__).parent / "js" / script), str(_WWW), *args], capture_output=True,
                       text=True, encoding="utf-8", timeout=240)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def shown() -> dict:
    """tests/js/atlas_homes_words.mjs: the regrouped card drawn in each language, every panel and menu opened."""
    return {lang: _node("atlas_homes_words.mjs", lang) for lang in ("en", *_SHIPPED)}


@pytest.fixture(scope="module")
def keys() -> list[tuple[str, re.Pattern]]:
    """Every English text the panel's code asks for (t()/tn() literals in every file), as a pattern for what it draws."""
    out = {}
    for p in _WWW.rglob("*.js"):
        if "vendor" in p.parts:
            continue
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r'(?<![\w.$])tn?\(\s*(?:[^,()]+,\s*)?"((?:[^"\\]|\\.)*)"', src):
            try:
                k = json.loads('"' + m.group(1) + '"')
            except ValueError:
                continue
            # A placeholder is a number or a name: no sentence's punctuation in it.
            out[k] = re.compile("^" + _PH.sub(lambda _m: "[^.,:;]+?", re.escape(k).replace(r"\{", "{").replace(r"\}", "}")) + "$")
    return list(out.items())


def english_left(lang: str, en: list[str], drawn: list[str], keys, de: list[str]) -> list[str]:
    """What is drawn in `lang` exactly as the English run drew it in the same place, where it is a text of the code that
    has a different word in that language, or none. Not English left: what German draws the same there too (the
    house's names: Main, Kitchen; German is complete), and words a language keeps as they are ("3D", "Edgecut")."""
    assert len(drawn) == len(en) == len(de), (lang, len(drawn), len(en), len(de))
    cat = page_catalog(lang)
    exact = dict(keys)

    def english(k: str) -> bool:
        w = word(lang, k, cat)
        return (w.get("other") if isinstance(w, dict) else w) != k
    # A template only where it has words of its own ("{name} ({n})" would take any name for a text).
    worded = [(k, pat) for k, pat in keys if len(re.findall(r"[A-Za-z]", _PH.sub("", k))) >= 3 and _PH.search(k)]
    left = []
    for e, s, g in zip(en, drawn, de):
        if e == s != g and (english(s) if s in exact else any(pat.match(s) and english(k) for k, pat in worded)):
            left.append(s)
    return left


# What still reads English on the regrouped layout's panels, edge and menus, drawn under the DOM shim (flat map, every
# panel open in turn): the old layouts' own parts the panels hold (the whole-house presets' bar, the saved looks' bar,
# Floor / Spacing / L-R, Save view and Reset view), which only the whole Atlas's Dutch and French pass can change. A
# ceiling: it may only go down (lower it when it does). 0.38.375 drew 154 (nl) and 182 (fr) here.
FLAT_CEILING = {"fr": 13, "nl": 14}


def test_the_regrouped_layout_draws_its_words_in_each_language(shown, keys) -> None:
    """Drawn for real under the DOM shim (flat map): the rail, the edge, each panel, Go to ▾ and Scenes with nothing in
    it, every word, title and label in the order drawn, the old layouts' nodes inside the panels included. Compared
    place by place with the English run, whatever file drew it: a new English-only word anywhere on them fails here."""
    en = shown["en"]
    assert not en["failures"], en["failures"]
    assert {"Layers", "Scenes", "This screen", "Back to house defaults", "Full screen", "Whole house", "Fit"} <= set(en["drawn"])
    for lang in _SHIPPED:
        out = shown[lang]
        assert not out["failures"], (lang, out["failures"])
        if lang in FLAT_CEILING:
            left = english_left(lang, en["drawn"], out["drawn"], keys, shown["de"]["drawn"])
            assert len(left) <= FLAT_CEILING[lang], (lang, len(left), sorted(set(left)))


# The same on the public demo in a real browser (tests/gfx_browser.py; skipped without Playwright and Chrome, as in CI),
# at the wall's size, flat and in 3D: every panel, Go to ▾, the 3D foot row. Ceilings as above, for the demo's house.
DEMO_CEILING = {("flat", "fr"): 12, ("flat", "nl"): 13, ("3d", "fr"): 11, ("3d", "nl"): 12}
_DRAWN = r"""() => { const roots = [document]; const walk = (r) => { for (const n of r.querySelectorAll('*')) if (n.shadowRoot) { roots.push(n.shadowRoot); walk(n.shadowRoot); } }; walk(document);
  const parts = []; for (const r of roots) parts.push(...r.querySelectorAll('.lv-homes-rail, .lv-homes-edge, .lv-homes-foot, .lv-homes-panel, .lv-homes-menu'));
  const out = []; const tw = (n) => { if (n.nodeType === 3) { const s = n.textContent.trim(); if (/[A-Za-z]/.test(s)) out.push(s); return; }
    if (n.nodeType !== 1 || n.tagName === 'STYLE') return;
    for (const a of ['title', 'aria-label']) { const s = (n.getAttribute(a) || '').trim(); if (/[A-Za-z]/.test(s)) out.push(s); }
    for (const c of n.childNodes) tw(c); };
  for (const p of parts) tw(p);
  // A word that runs out of its button, and a ▾ that a line break leaves alone.
  const bad = [];
  for (const p of parts) for (const b of p.querySelectorAll('button')) { if (!b.offsetParent && getComputedStyle(b).position !== 'fixed') continue;
    if (b.scrollWidth > b.clientWidth + 1) bad.push(['over', b.textContent.trim().slice(0, 40), b.scrollWidth, b.clientWidth]);
    const t = [...b.childNodes].find(c => c.nodeType === 3 && c.textContent.includes('▾'));
    if (t) { const i = t.textContent.indexOf('▾'), j = t.textContent.slice(0, i).trimEnd().length - 1;
      if (j >= 0) { const r = document.createRange(); r.setStart(t, j); r.setEnd(t, j + 1); const a = r.getBoundingClientRect(); r.setStart(t, i); r.setEnd(t, i + 1); const z = r.getBoundingClientRect();
        if (Math.abs(a.top - z.top) > 2) bad.push(['wrap', t.textContent.trim()]); } } }
  return { out, bad }; }"""
_CLICK = r"""(sel) => { const roots = [document]; const walk = (r) => { for (const n of r.querySelectorAll('*')) if (n.shadowRoot) { roots.push(n.shadowRoot); walk(n.shadowRoot); } }; walk(document);
  for (const r of roots) { const b = r.querySelector(sel); if (b) { b.click(); return true; } } return false; }"""


def _demo_drawn(gfx_demo, page: str, lang: str) -> tuple[list[str], list]:
    ctx = gfx_demo.browser.new_context(viewport={"width": 1264, "height": 621}, locale="en-US", device_scale_factor=1)
    ctx.add_init_script(script=f"try {{ localStorage.setItem('padspan_lang', '{lang}'); }} catch (_) {{}}")
    pg = ctx.new_page()
    try:
        pg.goto(gfx_demo.base + f"index.html?page={page}&kiosk=1&layout=homes&hl=en")
        pg.wait_for_selector("html[data-demo-ready]", timeout=60000)
        pg.wait_for_timeout(5000)
        if page == "atlas3d" and not pg.evaluate(_CLICK.replace("b.click(); ", ""), "[data-homes-walls]"):
            pytest.skip("Live Aboard did not show on this machine")
        drawn, bad = [], []
        for step in (None, '[data-home="layers"]', '[data-home="scenes"]', '[data-home="screen"]', "[data-homes-goto]"):
            if step:
                pg.evaluate(_CLICK, step)
                pg.wait_for_timeout(900)
            got = pg.evaluate(_DRAWN)
            drawn += got["out"]
            bad += got["bad"]
            if step and step != "[data-homes-goto]":
                pg.evaluate(_CLICK, step)
                pg.wait_for_timeout(400)
        return drawn, bad
    finally:
        ctx.close()


@pytest.mark.parametrize("form", ["flat", "3d"])
def test_the_regrouped_layout_on_the_wall_in_dutch_and_french(gfx_demo, keys, form) -> None:
    """The demo's house at the wall's size: what still reads English after every panel, flat or in 3D, stays under its
    ceiling; no word runs out of its button and no ▾ is left alone on a line, in any language."""
    page = "atlas" if form == "flat" else "atlas3d"
    en, bad = _demo_drawn(gfx_demo, page, "en")
    assert {"Layers", "Scenes", "This screen"} <= set(en)
    de, b = _demo_drawn(gfx_demo, page, "de")
    bad += [("de", *x) for x in b]
    for lang in ("fr", "nl"):
        drawn, b = _demo_drawn(gfx_demo, page, lang)
        bad += [(lang, *x) for x in b]
        left = english_left(lang, en, drawn, keys, de)
        assert len(left) <= DEMO_CEILING[(form, lang)], (form, lang, len(left), sorted(set(left)))
    assert bad == [], bad


def main() -> int:
    words = texts()
    print(f"texts of the regrouped layout's marked lines: {len(words)}")
    for lang in _SHIPPED:
        left = untranslated(lang)
        own = sum(f"homes|{k}" in page_catalog(lang) for k in words)
        print(f"{lang}: {len(left)} still English, {own} with a word of its own")
        for k in left:
            print(f"    {k}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
