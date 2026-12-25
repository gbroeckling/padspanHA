# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Live Aboard readable and reachable on touch: the interface review's first step (2026-12-24), nothing moved.

tests/js/live_aboard_readable.mjs runs the real 3D view under the DOM shim: finger sizes where the screen is touched
and always on a wall, in one place, the bar's narrow form where the wide one doesn't fit in one row at those sizes, steady
(decided on a size, at the house's worst, never on a floor stepped; a mouse's bar as it always was); How it works saying
what a press does on this screen, no link off a wall, closing with the wall's idle fade and going home; Explode, the
Roof's state, Full screen, the narrow floor's name and ☰'s word; one How it works card of every gesture by thing, the
screen's own lines, from Views ▾ and the ⋯ list's foot (a wall's too), closing like every panel and under every panel
opened after it; on a wall the ⋯ list's one-line notes and the "Comes back with" rule for lines that wait; the Motion
chip's colour key closing with Escape and a tap elsewhere, a sensor's reading in the view's own note over the bar; a
first visit with the flat Atlas's tip waiting and the 3D card going at a tap elsewhere; each bar button counted.
Held here too: the report's words on both sides, the install base page and the summary; every line of the card through
t() and in the three languages.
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
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "live_aboard_readable.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix,least", [("finger:", 1), ("steady:", 4), ("words:", 2), ("help:", 4), ("wall:", 2), ("close:", 3), ("first:", 1),
                                          ("screen:", 3), ("bar:", 1)])
def test_the_readable_harness_covers_each_part(harness, prefix, least) -> None:
    got = {k: v for k, v in harness["cases"].items() if k.startswith(prefix)}
    assert len(got) >= least, (prefix, sorted(harness["cases"]))
    bad = [f for f in harness["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)


def test_every_readable_case_passes(harness) -> None:
    assert not harness["failures"], json.dumps(harness["failures"][:4], indent=2, ensure_ascii=False)


# ── How it works: every line through t(), in the three languages ─────────────

def _body(src: str, start: str, end: str) -> str:
    return src[src.index(start):src.index(end, src.index(start))]


def test_every_line_of_how_it_works_goes_through_t() -> None:
    la = _js(_VIEWS / "live_aboard.js")
    body = _body(la, "function howtoLines(k){", "/** The card away;")
    words = re.findall(r'"((?:[^"\\]|\\.)+)"', body)
    loose = [w for w in words if w not in ("robot_vacuum", "robot_button") and f't("{w}")' not in body]
    assert len(words) > 20 and not loose, loose
    card = _body(la, "function showHint(again = false, from = null){", "function start(setting){")
    for w in ("How it works", "Got it", "Close", "How Live Aboard works", "The full guide: everything Live Aboard does, and building in Edit"):
        assert f't("{w}")' in card, w


def _keys(src: str, start: str, end: str) -> set[str]:
    return set(json.loads('"' + m + '"') for m in re.findall(r'\bt\("((?:[^"\\]|\\.)+)"', _body(src, start, end)))


def test_the_new_words_are_in_german_dutch_and_french() -> None:
    la, show = _js(_VIEWS / "live_aboard.js"), _js(_VIEWS / "live_aboard_show.js")
    groups = {
        "aboard": _keys(la, "function howtoLines(k){", "/** The card away;") | {"Controls", "Comes back with Tap a light to switch it", "How it works"},
        "aboard2": {json.loads('"' + m + '"') for m in re.findall(r'get brief\(\) \{ return t\("((?:[^"\\]|\\.)+)"\)', show)}
                   | {"How it works", "Every tap, hold and drag in Live Aboard, by thing"},
    }
    assert len(groups["aboard"]) > 25 and len(groups["aboard2"]) >= 7
    for lang in ("de", "nl", "fr"):
        for group, keys in groups.items():
            data = json.loads((_WWW / "i18n" / lang / f"{group}.json").read_text(encoding="utf-8"))
            missing = sorted(k for k in keys if not isinstance(data.get(k), str))
            assert not missing, (lang, group, missing[:5])


def test_help_names_both_menus_where_a_phone_has_view() -> None:
    for f in ("live_aboard_show.js", "live_aboard_people.js"):
        src = _js(_VIEWS / f)
        assert "Views ▾ → Show" not in src, f
        assert "Views ▾, or View ▾ on a phone → Show" in src, f


# ── one place for finger sizes; the tag card's ✕ takes it ───────────────────

def test_the_tag_cards_close_takes_the_sheets_finger_size() -> None:
    use = _js(_VIEWS / "live_aboard_use.js")
    card = _body(use, "function showCard(tgt){", "// An \"Under\" pick")
    assert 'x.className = "la3d-cardx";' in card and 'x.setAttribute("aria-label", t("Close"));' in card
    assert "all:unset" not in card.split("const head =")[1].split("head.append")[0], "an inline all:unset would undo the finger size"
    la = _js(_VIEWS / "live_aboard.js")
    assert ".la3d-tagcard .la3d-cardx{all:unset;" in la
    assert la.count("const FINGER_RULES = [") == 1 and "style.textContent = CSS + FINGER_CSS +" in la


# ── the usage report ─────────────────────────────────────────────────────────

def test_the_report_words_are_the_frontends(harness) -> None:
    assert tuple(harness["lists"]["bar"]) == T.HOUSE3D_BAR_WORDS
    assert tuple(harness["lists"]["helpFrom"]) == T.HOUSE3D_HELP_FROM
    assert tuple(harness["lists"]["helpScreens"]) == T.HOUSE3D_HELP_SCREENS
    assert T.HOUSE3D_BAR_EVENTS <= T.HOUSE3D_EVENTS
    house = _js(_VIEWS / "live_aboard_house.js")
    assert "...BAR_WORDS.map(w => `house3d_bar:${w}`), ...HELP_FROM.flatMap(f => HELP_SCREENS.map(k => `house3d_help:${f}:${k}`))" in house


def test_each_word_counts_and_never_a_name() -> None:
    h = _hass()
    for name in T.HOUSE3D_BAR_EVENTS:
        assert T.bump(h, name), name
        assert re.fullmatch(r"house3d_(bar:[a-z0-9_]+|help:(views|show|homes):(wall|touch|mouse))", name), name
    for bad in ("house3d_bar:", "house3d_bar:Main", "house3d_help:views", "house3d_help:menu:wall", "house3d_bar:floor:Basement"):
        assert not T.bump(h, bad), bad
    T.assert_shareable(T.build_payload(h))


def test_the_install_base_and_the_summary_name_them() -> None:
    ib = _js(_VIEWS / "installbase.js")
    for name in T.HOUSE3D_BAR_EVENTS:
        assert f'"{name}":' in ib, name
    path = _ROOT / "server" / "telemetry_summary.py"
    if not path.exists():
        pytest.skip("no server/ in this tree")
    spec = importlib.util.spec_from_file_location("telemetry_summary", path)
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    assert set(ts._BAR_BUTTONS) | set(ts._HOW_IT_WORKS) == T.HOUSE3D_BAR_EVENTS
    lines = ts.la3d_bar_section([{"install_id": "a", "usage": {"house3d_bar:cut": 3, "house3d_help:show:wall": 1}},
                                 {"install_id": "b", "usage": {"house3d_bar:cut": 1, "house3d_opened": 4}}])
    assert lines[0].startswith("Live Aboard's bottom bar") and any("cut" in x and " 4 " in x and "2 installs" in x for x in lines)
    assert any("show:wall" in x for x in lines) and not any("iso" in x for x in lines)
