# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The robot vacuum is a "robovac" in everything a person reads (the owner, 2026-12-14): the panel, what the backend
says, the German ("Saugroboter") and the manual. Code names, comments, docstrings and log lines keep "robot"."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_PKG = _ROOT / "custom_components" / "padspan_ha"
_WWW = _PKG / "www" / "padspan-ha"

# "robot" as a word: not in a path, an address, a code, an attribute or an anchor, nor the "[robot]" label prefix.
_ROBOT = re.compile(r"(?<![\w/{:&?=.#\[-])(?<!=\")[Rr]obots?(?![\w=}/-])")
_ROBOTER = re.compile(r"(?<![A-Za-zäöüß_/])Roboter")
# Never the vacuum said as "robot": the paid add-on's own name (the shop's, receipts' and keys'), and a mower.
_NAMES = re.compile(r"Robot vacuum\s+add-on|Robot mower")
# Where the add-on is named by its name alone, in the lists of add-ons.
_ADDON_LISTS = {"panel.js", "installbase.js", "settings.js", "trial_end.js",
                "01-what-padspan-is.md", "15-the-atlas.md", "25-padspan-pro.md", "A-glossary.md"}
# The shop's own table (name, price, what it unlocks): tests/test_site_claims.py holds it to the site word for word.
_SHOP = "editions.js"
# Strings in the backend no person reads: task names, the words an AI is asked with, and a match for other apps' files.
_NOT_READ = ("padspan_ha robot ", "PadSpan robot floor photo", "The photo shows part of a floor")
_NOT_READ_WHOLE = ("robot vacuum",)

_LOG = ("debug", "info", "warning", "error", "exception")


def _says(text: str, name: str = "") -> bool:
    text = _NAMES.sub("", text)
    if name in _ADDON_LISTS:
        text = re.sub(r"\bRobot vacuum\b", "", text)
    return bool(_ROBOT.search(text))


def _py_strings(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant):
            skip.add(id(n.value))                                                         # a docstring
        elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") in _LOG:
            skip.update(id(c) for c in ast.walk(n))                                       # a log line
        elif isinstance(n, ast.Call) and getattr(n.func, "id", "") == "shape":
            skip.update(id(c) for c in ast.walk(n))       # a member_answers declaration: an answer's field names
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip and " " in n.value:
            yield n.lineno, n.value


_JS = re.compile(r'//[^\n]*|/\*.*?\*/|"((?:[^"\\\n]|\\.)*)"', re.S)


def _js_strings(path: Path):
    """The double-quoted strings (the panel's words; t() takes no other), never a comment."""
    src = path.read_text(encoding="utf-8")
    for m in _JS.finditer(src):
        if m.group(1) and (" " in m.group(1) or m.group(1)[0] == "R"):
            yield src.count("\n", 0, m.start()) + 1, m.group(1)


def test_the_backend_says_robovac() -> None:
    bad = [f"{p.name}:{line}: {s}" for p in sorted(_PKG.glob("*.py")) for line, s in _py_strings(p)
           if _says(s) and not s.startswith(_NOT_READ) and s not in _NOT_READ_WHOLE]
    bad += [p.name for p in (_PKG / "strings.json", _PKG / "services.yaml", _PKG / "live_aboard_builders.json",
                             *sorted((_PKG / "translations").glob("*.json")))
            if p.is_file() and re.search(r"\bRobots?\b|robot vacuum", p.read_text(encoding="utf-8"))]
    assert not bad, "\n".join(bad)


def test_the_panel_says_robovac() -> None:
    bad = [f"{p.name}:{line}: {s}" for p in sorted(_WWW.rglob("*.js")) if p.name != _SHOP
           for line, s in _js_strings(p) if _says(s, p.name)]
    assert not bad, "\n".join(bad)


def test_the_german_says_saugroboter() -> None:
    bad = [f"{p.name}: {k}: {v}" for p in sorted((_WWW / "i18n" / "de").glob("*.json"))
           for k, v in json.loads(p.read_text(encoding="utf-8")).items() if _ROBOTER.search(json.dumps(v, ensure_ascii=False))]
    assert not bad, "\n".join(bad)


def test_the_manual_says_robovac() -> None:
    bad = []
    for p in sorted((_ROOT / "docs" / "manual").rglob("*.md")):
        text = re.sub(r"`[^`\n]*`|\]\([^)\s]*\)", "", p.read_text(encoding="utf-8"))      # code and link targets
        if _says(text, p.name) or (p.parent.name == "de" and _ROBOTER.search(text)):
            bad.append(str(p.relative_to(_ROOT)))
    assert not bad, "\n".join(bad)
