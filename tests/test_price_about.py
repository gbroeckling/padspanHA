# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""PadSpan Pro's prices say about how much they are in euros and US dollars too (2026-12-14).

PayPal charges CAD, so the CAD amount stays the price and comes first; a bracket follows it with about what it is in
euros and US dollars, in whole units, at fixed rates written once: views/editions.js CAD_TO_EUR, CAD_TO_USD and
ABOUT_RATES_DATE (the ECB's reference rates via Frankfurter, 2026-12-14). editions.js withAbout says the bracket in the
panel's languages. Here: the rates, one price said in each language, and nothing else in the panel writing a rate.
tests/test_boxing_day.py and tests/test_trial_end.py hold the cards' sentences with it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_ED = _WWW / "views" / "editions.js"
_NODE = shutil.which("node")

# One price in each language, as the licence card, the trial's end card and the paywall say it.
_SAID = {
    "en": {"$99 CAD": "$99 CAD (about €64 / US$69)", "$85 CAD": "$85 CAD (about €55 / US$59)",
           "$49 CAD/year": "$49 CAD/year (about €32 / US$34)", "$168 CAD": "$168 CAD (about €108 / US$117)",
           "$235 CAD": "$235 CAD (about €152 / US$163)"},
    "de": {"$99 CAD": "$99 CAD (etwa 64 € / 69 US$)", "$49 CAD im Jahr": "$49 CAD im Jahr (etwa 32 € / 34 US$)",
           "$235 CAD": "$235 CAD (etwa 152 € / 163 US$)"},
    "fr": {"$99 CAD": "$99 CAD (environ 64 € / 69 $ US)", "$235 CAD": "$235 CAD (environ 152 € / 163 $ US)"},
    "nl": {"$99 CAD": "$99 CAD (ongeveer € 64 / US$ 69)", "$235 CAD": "$235 CAD (ongeveer € 152 / US$ 163)"},
}


def _src() -> str:
    return _ED.read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_rates_and_their_date_are_written_once() -> None:
    ed = _src()
    assert 'export const ABOUT_RATES_DATE = "2026-12-14";' in ed
    assert "export const CAD_TO_EUR = 0.64487;" in ed
    assert "export const CAD_TO_USD = 0.69349;" in ed
    block = ed[ed.index("export const ABOUT_RATES_DATE") - 600:ed.index("export const ABOUT_RATES_DATE")]
    assert "ECB" in block and "Frankfurter" in block and "2026-12-14" in block, "the comment names the source and the date"
    for rate in ("0.64487", "0.69349"):
        assert ed.count(rate) == 1, rate
        others = [p.relative_to(_WWW) for p in _WWW.rglob("*.js") if p != _ED and rate in p.read_text(encoding="utf-8")]
        assert not others, (rate, others)


@pytest.fixture(scope="module")
def said() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    script = ("const E = await import(process.argv[1]);"
              "const said = JSON.parse(process.argv[2]), out = {};"
              "for (const [lang, prices] of Object.entries(said)) {"
              "  out[lang] = {};"
              "  for (const p of Object.keys(prices)) out[lang][p] = E.withAbout(p, lang);"
              "}"
              "out.default = E.withAbout('$99 CAD'); out.es = E.withAbout('$99 CAD', 'es');"
              "out.not_cad = [E.withAbout('$6.45 USD'), E.withAbout(''), E.withAbout('free')];"
              "out.words = E.proLifetimeWords(Date.parse('2026-12-26T20:00:00Z'));"
              "out.card = E.boxingDayCardText();"
              "out.standing = E.proLifetimeWords(Date.parse(E.PRO_LIFETIME_FROM));"
              "process.stdout.write(JSON.stringify(out));")
    res = subprocess.run([_NODE, "--input-type=module", "-e", script, _ED.as_uri(), json.dumps(_SAID)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr[-2000:]
    return json.loads(res.stdout)


def test_one_price_said_in_each_language(said) -> None:
    for lang, prices in _SAID.items():
        assert said[lang] == prices, (lang, said[lang])
    assert said["default"] == said["es"] == _SAID["en"]["$99 CAD"], "English for any language the panel doesn't speak"
    assert said["not_cad"] == ["$6.45 USD", "", "free"], "only a CAD price gets the bracket"


def test_the_amounts_are_the_rates_rounded_to_whole_units() -> None:
    eur, usd = 0.64487, 0.69349
    for cad, (e, u) in {45: (29, 31), 49: (32, 34), 85: (55, 59), 99: (64, 69), 168: (108, 117), 235: (152, 163)}.items():
        assert (round(cad * eur), round(cad * usd)) == (e, u), cad


def test_boxing_days_words_carry_it(said) -> None:
    assert said["words"] == "$99 CAD (about €64 / US$69), once, today only"
    assert said["card"].startswith("Today only: PadSpan Pro for life, $99 CAD (about €64 / US$69), once. ")
    assert re.search(r"\$85 for two years or \$49 a year\.", said["card"]), "the card's later prices are as they were"


def test_pro_for_lifes_words_carry_it(said) -> None:
    """Pro for life for good (the owner, 2026-12-31): $235 CAD once, with its bracket, everywhere proLifetimeWords is said."""
    assert said["standing"] == "$235 CAD (about €152 / US$163), once"
