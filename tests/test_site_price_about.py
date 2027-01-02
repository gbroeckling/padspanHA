# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The site's PadSpan Pro prices say about how much they are in euros and US dollars too (2026-12-14).

PayPal charges CAD, so each CAD amount stays the price and comes first; a bracket follows it with about what it is in
euros and US dollars, in whole units: "$99 CAD (about €64 / US$69)", in German "99 CAD (etwa 64 € / 69 US$)". The site
has no script for it: the numbers are written in the pages, worked out from the fixed rates in one comment in
site/index.html (the ECB's reference rates via Frankfurter, 2026-12-14; the panel's views/editions.js has the same).
Here: the rates, one price said in each language, and every Pro price a buyer reads on the home page, /pro/ and their
German carrying the bracket at those rates. Structured data, PayPal's fields and the page descriptions keep the bare
price; the release history (#whatsnew) quotes old lines as they were.
"""

from __future__ import annotations

import html as htmllib
import re
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SITE = _ROOT / "site"
_RATES = re.compile(r"<!-- About what each PadSpan Pro price is in euros and US dollars.*?-->", re.S)
_PRO = ("45", "49", "85", "99", "168", "235")  # the year (until and from December 16), two years, Boxing Day, Pro for life (until December 15, from December 31)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _rates() -> tuple[str, float, float]:
    note = _RATES.findall(_read(_SITE / "index.html"))
    assert len(note) == 1, "one note with the rates"
    m = re.search(r"(\d{4}-\d\d-\d\d): 1 CAD = (0\.\d+) EUR, 1 CAD = (0\.\d+) USD", note[0])
    assert m and "ECB" in note[0] and "Frankfurter" in note[0], note[0]
    return m.group(1), float(m.group(2)), float(m.group(3))


@pytest.fixture(scope="module")
def pages() -> dict:
    """Every page that sells Pro, as a buyer reads it: the home page and the German one built from it the way
    deploy_site.py builds it, and /pro/ in both languages; without scripts, comments, the release history and tags."""
    spec = spec_from_file_location("build_site_de", _ROOT / "scripts" / "build_site_de.py")
    b = module_from_spec(spec)
    spec.loader.exec_module(b)
    home = _read(_SITE / "index.html")
    raw = {("home", "en"): home, ("home", "de"): b.build(home)[0],
           ("pro", "en"): _read(_SITE / "pro" / "index.html"), ("pro", "de"): _read(_SITE / "pro" / "de" / "index.html")}
    out = {}
    for k, page in raw.items():
        page = re.sub(r"<script\b.*?</script>|<!--.*?-->", "", page, flags=re.S)
        page = re.sub(r'<section class="wrap" id="whatsnew".*?</section>', "", page, flags=re.S)
        out[k] = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", page)))
    return out


def test_the_rates_and_their_date_are_written_once() -> None:
    assert _rates() == ("2026-12-14", 0.64487, 0.69349)


def test_one_price_said_in_each_language(pages: dict) -> None:
    assert "Pro for life is on sale again, at $235 CAD (about €152 / US$163), once." in pages[("home", "en")]
    assert "PadSpan Pro auf Lebenszeit gibt es wieder, für 235 CAD (etwa 152 € / 163 US$), einmalig." in pages[("home", "de")]


def test_every_pro_price_carries_the_bracket_at_the_rates(pages: dict) -> None:
    _, eur, usd = _rates()
    about = {"en": re.compile(r"\$(\d+) CAD(?: / year| / yr)? \(about €(\d+) / US\$(\d+)\)"),
             "de": re.compile(r"(?<![\d,.$])(\d+) CAD(?: pro Jahr| im Jahr| / Jahr)? \(etwa (\d+) € / (\d+) US\$\)")}
    bare = {"en": re.compile(r"\$(" + "|".join(_PRO) + r") CAD(?! / year \(| / yr \(| \()"),
            "de": re.compile(r"(?<![\d,.$])(" + "|".join(_PRO) + r") CAD(?! pro Jahr \(| im Jahr \(| / Jahr \(| \()")}
    for (where, lang), text in pages.items():
        said = about[lang].findall(text)
        assert said, (where, lang)
        for cad, e, u in said:
            assert (int(e), int(u)) == (round(int(cad) * eur), round(int(cad) * usd)), (where, lang, cad, e, u)
        assert not bare[lang].findall(text), (where, lang, [text[max(0, m.start() - 60):m.end() + 30] for m in bare[lang].finditer(text)])
        # No other euro amount for a Pro price beside it (the German pages said "ca. 33 €" before).
        if lang == "de":
            assert not re.search(r"(?<![\d,.$])(?:" + "|".join(_PRO) + r") CAD[^(]{0,20}ca\. \d", text), where
