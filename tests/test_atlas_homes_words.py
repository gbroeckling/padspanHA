# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The regrouped Atlas's words in German, French and Dutch (views/atlas_homes.js).

What the regrouped layout can show is written in three places, each marked "// i18n context: homes": atlas_homes.js
itself (the rail, the panels, the edge column and foot row, their notes and empty states), the host's part of
lights_map.js that builds its panels' lines, presses and doors, and Live Aboard's Go to ▾ list for it. Those strings are
its words (scripts/i18n_coverage.py context_keys). On the Atlas page (lights_panel.js I18N_GROUPS, merged as
views/i18n.js merges them) each has a word in every shipped language: its own entry "homes|<English>", else the
shared one.

Its own entries are asked for only while atlas_homes.js draws (views/i18n.js within): the 0.38.375 builder's Dutch and
French words were shared entries, which every old-layout control with the same English showed too, with the layout
off. So a word added for this layout is always its own entry, never a shared one.

    python tests/test_atlas_homes_words.py     # its words, and how many are still English per language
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
    """Every text the regrouped layout can show: English -> the file that asks for it."""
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
    assert len(words) >= 100, len(words)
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


def _english_in(lang: str, strings: list[str]) -> list[str]:
    """The strings that are one of its texts in English where the language's word differs (placeholders filled)."""
    cat = page_catalog(lang)
    pats = []
    for k in texts():
        w = word(lang, k, cat)
        if isinstance(w, dict):
            w = w.get("other")
        if w is None or w == k:
            continue
        # A placeholder is a number or a name: no sentence's punctuation in it.
        pats.append((k, re.compile("^" + _PH.sub(lambda m: "[^.,:;]+?", re.escape(k).replace(r"\{", "{").replace(r"\}", "}")) + "$")))
    return sorted({s for s in strings for k, p in pats if p.match(s)})


def test_the_regrouped_layout_draws_its_words_in_each_language(shown) -> None:
    """Drawn for real under the DOM shim (flat map): the rail, each panel, the edge, Go to ▾ and the floors, their words,
    titles and labels. In English they are the texts; in de, fr and nl none is left in English, also those the host
    builds (Full screen, Turn on, ◎ Find active, the heat map's chips)."""
    en = shown["en"]
    assert not en["failures"], en["failures"]
    assert {"Layers", "Scenes", "This screen", "Back to house defaults", "Full screen", "Whole house", "Fit"} <= set(en["strings"])
    for lang in _SHIPPED:
        out = shown[lang]
        assert not out["failures"], (lang, out["failures"])
        assert len(out["strings"]) >= 60, (lang, len(out["strings"]))
        assert _english_in(lang, out["strings"]) == [], lang


def main() -> int:
    words = texts()
    print(f"texts the regrouped layout can show: {len(words)}")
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
