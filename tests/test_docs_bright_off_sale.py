"""PadSpan Bright Pro and the $12 Bright -> Pro changeover went off sale on 2026-12-05 (the owner: there are no
Bright customers, remove it), and the docs still sold them: docs/PADSPAN_PRO.md, README.md, docs/ATLAS_GUIDE.md
and Bright's README (scripts/bright_README.md, which Bright's download publishes) said Bright Pro was sold until
December 15, 2026, and docs/PADSPAN_PRO.md's prices offered the changeover for $12 CAD.

The site's pages and docs/manual are held by tests/test_site_claims.py (test_no_page_says_bright_pro_is_still_sold);
these are in a file of their own so that test stays as the site branches have it.
"""
from __future__ import annotations

import pathlib
import re

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _docs() -> dict[str, str]:
    """Every doc under docs/ (docs/manual builds the manual's pages; the manual links docs/PADSPAN_PRO.md), README.md,
    and Bright's README."""
    paths = [*(_ROOT / "docs").rglob("*.md"), _ROOT / "README.md", _ROOT / "scripts" / "bright_README.md"]
    return {p.relative_to(_ROOT).as_posix(): p.read_text(encoding="utf-8") for p in paths}


def test_no_doc_says_bright_pro_is_still_sold() -> None:
    """No line of a doc (_docs) that names Bright Pro says it is sold until a date."""
    for name, text in _docs().items():
        for line in text.splitlines():
            if re.search(r"Bright[ -]Pro", line):
                assert not re.search(r"sold until|verkauft bis", line, re.I), (name, line[:300])


def test_no_doc_offers_the_bright_pro_changeover() -> None:
    """No paragraph or list item of a doc (_docs) that names Bright Pro offers the changeover, or Bright Pro's $35
    or the upgrade's $12."""
    for name, text in _docs().items():
        for block in re.split(r"\n\s*\n|\n(?=\s*[-*] )", text):
            if re.search(r"Bright[ -]Pro", block):
                assert not re.search(r"changed over|changeover|\$(?:12|35)(?![\d.])", block, re.I), (name, block[:300])
