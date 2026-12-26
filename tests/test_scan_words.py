# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""What the plan correction from a room scan says, in the page's language (scan_correct.WORDS, views/scan_words.js).

The server sent its refusals and warnings as English sentences that the card showed as they came: German, French and
Dutch pages read them in English, and the translation tests never saw them. Now every sentence has a fixed id in
scan_correct.WORDS; an answer carries the id and the values it names beside the English, and the panel words the id
through t(), so its translations are in i18n/<lang>/lineup2.json, checked complete by tests/test_panel_i18n.py.

Held here: the panel's table is the server's, id for id and word for word (a sentence only one side has, or worded
differently, fails); nothing in scan_correct.py sends the owner English past WORDS (a new English-only sentence in
this path fails); the English is today's; and, RUN (tests/js/scan_words.mjs), a German page shows the German, an
English page the server's own English, and an answer from an older server (no id) or a newer one (an id this page
doesn't know) the English it came with.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import tests.conftest  # noqa: F401  (HA stubs)
from custom_components.padspan_ha import scan_correct as S

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "padspan_ha"
_WWW = _PKG / "www" / "padspan-ha"
_JS = _WWW / "views" / "scan_words.js"
_SCRIPT = Path(__file__).parent / "js" / "scan_words.mjs"
_NODE = shutil.which("node")
_SPEC = re.compile(r"\{(\w+):[^}]*\}")       # Python's "{gap_m:.1f}" is the panel's "{gap_m}"


def _js_table(name: str) -> dict[str, str]:
    """{id: English} of one of scan_words.js's tables (`const NAME = ... ({` up to the `})` that closes it)."""
    src = _JS.read_text(encoding="utf-8")
    start = src.index(f"const {name} = ")
    body = src[start:src.index("})", start)]
    return {k: json.loads('"' + v + '"') for k, v in re.findall(r'(\w+): t\("((?:[^"\\]|\\.)*)"', body)}


def test_the_panel_words_every_sentence_the_server_has_and_no_other():
    js = _js_table("WORDS")
    assert js == {k: _SPEC.sub(r"{\1}", v) for k, v in S.WORDS.items()}
    # Under keys of their own (other screens ask for "a plan"): the English with an empty {nameless} after it.
    assert _js_table("NAMELESS") == {k: v + "{nameless}" for k, v in S.NAMELESS.items()}
    assert len(S.WORDS) >= 50


def _refusals(tree: ast.AST) -> list[ast.Call]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "Refused"]


def test_nothing_in_the_correction_says_english_past_words():
    """Every Refused names its sentence by an id in WORDS (a literal, a choice of two, or what _no_outline_words or the
    preview's warning gives); no f-string or English in its arguments; and no answer's "message" is English written
    where it is sent."""
    tree = ast.parse((_PKG / "scan_correct.py").read_text(encoding="utf-8"))
    bad, used = [], set()
    for n in _refusals(tree):
        if any(isinstance(x, ast.JoinedStr) for a in n.args for x in ast.walk(a)):
            bad.append(f"{n.lineno}: an f-string")
        why = n.args[1] if len(n.args) > 1 else None
        consts = [x.value for x in ast.walk(why) if isinstance(x, ast.Constant) and isinstance(x.value, str)] if why else []
        if isinstance(why, ast.Starred) and getattr(why.value.func, "id", "") == "_no_outline_words":
            continue
        if isinstance(why, ast.Subscript) and ast.unparse(why) == "p['warning']['why']":
            continue
        if not consts or any(c not in S.WORDS for c in consts) or not isinstance(why, (ast.Constant, ast.IfExp)):
            bad.append(f"{n.lineno}: {ast.unparse(why) if why else None!r} is not an id in WORDS")
        used.update(consts)
    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if isinstance(k, ast.Constant) and k.value == "message" and (
                        isinstance(v, ast.JoinedStr) or (isinstance(v, ast.Constant) and isinstance(v.value, str))):
                    bad.append(f"{n.lineno}: a message written in English where it is sent")
                if isinstance(k, ast.Constant) and k.value == "why" and isinstance(v, ast.Constant):
                    used.add(v.value)
    assert not bad, bad
    outlines = {S._no_outline_words({"scan": sc})[0] for sc in (  # noqa: SLF001
        {"outline": {"why": "gap", "gap_m": 2.0, "corner": True}}, {"outline": {"why": "gap", "gap_m": 2.0}},
        {"outline": {"why": "stray"}}, {"source": "dxf"}, {})}
    assert outlines <= set(S.WORDS)
    assert set(S.WORDS) - used - outlines == set(), "a sentence nothing says"


def test_the_english_is_as_it_was():
    """Spot checks against the sentences as the server wrote them before they got ids (the rest are pinned by the
    correction's own tests, which compare whole messages)."""
    assert S.say("outline_gap", {"gap_m": 2.04, "passage_m": 1.5}) == (
        "PadSpan couldn't close this scan's outline: its walls leave a gap 2.0 m wide, wider than a doorway (1.5 m at most), so "
        "where the room ends isn't known. Line it up by hand instead: lay it over the plan, or tap the same points on both.")
    assert S.say("outline_old_dxf", {"passage_m": 1.5}).endswith(
        "import the file again and it may be read. Or line it up by hand instead: lay it over the plan, or tap the same points on both.")
    r = S.Refused("stretch", "stretch_rooms", {"name": "Kitchen + Pantry", "plan": S._name("", "a_plan"), "lopsided": 18})  # noqa: SLF001
    assert str(r).startswith("Fitted to Kitchen + Pantry, the rooms picked for this scan, it would stretch a plan: a metre would "
                             "take 18% more of its picture one way than the other.")
    assert r.answer() == {"ok": False, "code": "stretch", "message": str(r), "why": "stretch_rooms",
                          "args": {"name": "Kitchen + Pantry", "plan": {"word": "a_plan"}, "lopsided": 18}}
    assert S.say("size") == "Type each length of the room, such as 4.04 m or 13' 3\"."
    w = S._doubt({"doubt": "match", "match": 0.59}, "Kitchen")  # noqa: SLF001
    assert str(w).startswith("This scan and Kitchen as traced share only 59% of their area once fitted (85% is usual for the same room)")


def test_the_cards_show_the_server_s_words_only_through_the_table():
    """scan_correct.js and scan_lineup.js read no answer's .message themselves (only a thrown error's), so each
    sentence goes through scan_words.said."""
    for name in ("scan_correct.js", "scan_lineup.js"):
        src = (_WWW / "views" / name).read_text(encoding="utf-8")
        reads = [m.group(0) for m in re.finditer(r"[\w.]*\.message\b", src) if m.group(0) != "e.message"]
        assert not reads, (name, reads)
        assert "SAID.said(" in src, name


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["english", "german", "german_values", "german_nameless", "older_server", "newer_server",
                                  "nothing_said", "french", "dutch"])
def test_the_page_words_it(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]
