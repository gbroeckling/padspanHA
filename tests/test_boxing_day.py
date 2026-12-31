# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Boxing Day: PadSpan Pro for life for one day (the owner, 2026-12-03).

Pro for life comes back on December 26, 2026 in Pacific time (2026-12-26T08:00Z until 2026-12-27T08:00Z) at $99 CAD,
once, the same SKU as the lifetime sold until December 15; the two-year pass, the year and the add-on sale don't
change. The panel says so in three places:

  * the Overview card, the lifetime card's slot on that day (panel.js _launchPriceCard; editions.js boxingDayCardDue),
    once (boxing_day_card_done), to an administrator of a house without a running paid licence, never on a wall or in
    sample mode, gone by itself at the end of the day. tests/js/whats_new_card.mjs (section 12b) runs it;
  * the licence card (views/settings.js) and the trial's end card's price line (views/trial_end.js): from December 16
    until the day one more line says it is coming (boxingDayAhead); on the day the lifetime line says "today only";
  * the trial's price line (views/trial_offer.js trialLaunchLine).

tests/js/boxing_day.mjs runs the last two and editions.js's rules at each moment that matters; here are the words.

Pro for life on sale again, for good (the owner, 2026-12-31): $235 CAD once, from editions.js PRO_LIFETIME_FROM (the
start of the licence server's standing window, held here to tests/fixtures/catalogue.json) with no end, beside the year
and the two-year pass. The licence card gets a line of its own below the pass's (its own Buy link), the trial's price
line, the paywall's buy line and the trial's end card name all three, and no Overview card comes back for it. A house
with a running bought key (a lifetime one included) has no buy line at all, so it is never offered it.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from custom_components.padspan_ha import settings_store as ss
from custom_components.padspan_ha import websocket as ws
from custom_components.padspan_ha import ws_settings

_ROOT = Path(__file__).resolve().parents[1]
_CC = _ROOT / "custom_components" / "padspan_ha"
_WWW = _CC / "www" / "padspan-ha"
_ED = _WWW / "views" / "editions.js"
_NODE = shutil.which("node")
_PACIFIC = timezone(timedelta(hours=-8))   # PST: December has no daylight time

_TIMES = ("dec15_2359", "dec16_0000", "dec20", "dec25_2359", "dec26_0000", "dec26_2359", "dec27_0000",
          "life_from_minus", "life_from", "life_later")
_AHEAD = ("dec16_0000", "dec20", "dec25_2359")
_DAY = ("dec26_0000", "dec26_2359")
_STANDING = ("life_from", "life_later")     # from editions.js PRO_LIFETIME_FROM on
_LIFE_WORDS = {"en": "$235 CAD (about €152 / US$163)", "de": "$235 CAD (etwa 152 € / 163 US$)",
               "fr": "$235 CAD (environ 152 € / 163 $ US)", "nl": "$235 CAD (ongeveer € 152 / US$ 163)"}

_AHEAD_EN = "Pro for life comes back for one day: Boxing Day (December 26), $99 CAD (about €64 / US$69), once."
_AHEAD_DE = "Pro auf Lebenszeit gibt es noch einmal für einen Tag: am zweiten Weihnachtsfeiertag (26. Dezember), $99 CAD (etwa 64 € / 69 US$), einmalig."
# The year's price on the licence card's buy button, with about what it is in euros and US dollars (editions.js withAbout).
_YEAR = {"en": ("$45 CAD/year (about €29 / US$31)", "$49 CAD/year (about €32 / US$34)"),
         "de": ("$45 CAD/year (etwa 29 € / 31 US$)", "$49 CAD/year (etwa 32 € / 34 US$)"),
         "fr": ("$45 CAD/year (environ 29 € / 31 $ US)", "$49 CAD/year (environ 32 € / 34 $ US)"),
         "nl": ("$45 CAD/year (ongeveer € 29 / US$ 31)", "$49 CAD/year (ongeveer € 32 / US$ 34)")}


def _src(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def _method(src: str, name: str) -> str:
    i = src.index(f"\n  {name}(){{")
    return src[i:src.index("\n  }\n", i)]


@pytest.fixture(scope="module")
def run() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "boxing_day.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stdout[-2000:]}\n{res.stderr[-2000:]}"
    out = json.loads(lines[-1])
    out["_rc"] = res.returncode
    return out


def test_the_harness_passes(run) -> None:
    assert not run["failures"] and run["_rc"] == 0, json.dumps(run["failures"][:6], indent=2, ensure_ascii=False)
    assert len(run["checks"]) >= 8, run["checks"]


def test_one_window_one_price_in_editions_js() -> None:
    """The window is December 26 in Pacific time, said once, in editions.js; nothing else in the panel writes it."""
    ed = _src(_ED)
    start = re.search(r'export const BOXING_DAY_FROM = "([^"]+)";', ed).group(1)
    end = re.search(r'export const BOXING_DAY_UNTIL = "([^"]+)";', ed).group(1)
    s = datetime.fromisoformat(start.replace("Z", "+00:00"))
    e = datetime.fromisoformat(end.replace("Z", "+00:00"))
    assert s == datetime(2026, 12, 26, 8, 0, tzinfo=timezone.utc) and e - s == timedelta(days=1)
    assert s.astimezone(_PACIFIC) == datetime(2026, 12, 26, 0, 0, tzinfo=_PACIFIC)
    assert 'export const PRO_LIFETIME_BOXING_PRICE = "$99 CAD";' in ed
    for moment in ("2026-12-26", "2026-12-27"):
        assert ed.count(moment) == 1, moment
        others = [p.relative_to(_WWW) for p in _WWW.rglob("*.js") if p != _ED and moment in p.read_text(encoding="utf-8")]
        assert not others, (moment, others)
    # The price is the constant's everywhere: no view writes $99.
    writers = [p.relative_to(_WWW) for p in _WWW.rglob("*.js") if p != _ED and "$99" in p.read_text(encoding="utf-8")]
    assert not writers, writers


def test_editions_rules_at_each_moment(run) -> None:
    r = run["out"]["rules"]
    for t in _TIMES:
        assert r[t]["open"] == (t in _DAY), t
        assert r[t]["ahead"] == (t in _AHEAD), t
        assert r[t]["lifetime_open"] == (t in _DAY or t == "dec15_2359" or t in _STANDING), t
        assert r[t]["year"] == ("$45 CAD/year" if t == "dec15_2359" else "$49 CAD/year"), t
    assert r["dec15_2359"]["words"] == "$168 CAD (about €108 / US$117), once, until December 15"
    assert all(r[t]["words"] == "$99 CAD (about €64 / US$69), once, today only" for t in _DAY)
    assert all(r[t]["words"] == "" for t in _AHEAD + ("dec27_0000", "life_from_minus"))
    assert all(r[t]["words"] == "$235 CAD (about €152 / US$163), once" for t in _STANDING)


def test_pro_for_life_for_good_starts_where_the_licence_servers_window_does() -> None:
    """editions.js PRO_LIFETIME_FROM and PRO_LIFETIME_PRICE are the licence server's standing lifetime window: its
    start and its price in tests/fixtures/catalogue.json (the repo's copy of the server's list, which the site's deploy
    holds the live list to). A list pulled again with another start fails here until the constant follows it."""
    fixture = json.loads((_ROOT / "tests" / "fixtures" / "catalogue.json").read_text(encoding="utf-8"))
    life = fixture["catalogue"]["items"]["padspan-pro-lifetime"]
    [window] = [w for w in life["windows"] if w["until"] is None]
    ed = _src(_ED)
    start = re.search(r'export const PRO_LIFETIME_FROM = "([^"]+)";', ed).group(1)
    price = re.search(r'export const PRO_LIFETIME_PRICE = "([^"]+)";', ed).group(1)
    assert start == window["from"], (start, window)
    assert price == f"${window['cad']} CAD" == f"${life['list']} CAD", (price, window, life["list"])
    # After Boxing Day, so the two never overlap, and said once in the panel: no view writes the moment or the price.
    assert datetime.fromisoformat(start.replace("Z", "+00:00")) >= datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
    assert ed.count(start) == 1 and ed.count('"$235 CAD"') == 1
    writers = [p.relative_to(_WWW) for p in _WWW.rglob("*.js") if p != _ED
               and (start in p.read_text(encoding="utf-8") or "$235" in p.read_text(encoding="utf-8"))]
    assert not writers, writers


def test_who_the_cards_are_due_to_at_each_moment(run) -> None:
    """The Boxing Day card: no key, a trial or a lapsed key, on December 26 only, with its own flag. The December 15
    card: until its end only, never again on December 26."""
    due = run["out"]["due"]
    for t in _TIMES:
        for kind in ("nokey", "trial", "lapsed"):
            assert due[t][kind]["boxing"] == (t in _DAY), (t, kind)
        for kind in ("annual", "pass", "lifetime", "bright_year", "not_loaded", "refused_home"):
            assert due[t][kind]["boxing"] is False, (t, kind)
        assert due[t]["nokey_saw_dec15"]["boxing"] == (t in _DAY), t
        assert due[t]["nokey_done"]["boxing"] is False, t
        assert due[t]["nokey_older_backend"]["boxing"] is False, t
        for kind in ("nokey", "trial", "lapsed", "annual", "pass", "bright_year"):
            assert due[t][kind]["lifetime"] == (t == "dec15_2359"), (t, kind)


def test_the_licence_card_at_each_moment(run) -> None:
    lic = run["out"]["licence"]
    words = {
        "en": ("Or PadSpan Pro for life — $168 CAD (about €108 / US$117), once, until December 15.",
               "Or two years for $85 CAD (about €55 / US$59).",
               "Or PadSpan Pro for life — $99 CAD (about €64 / US$69), once, today only.", _AHEAD_EN),
        "de": ("Oder PadSpan Pro auf Lebenszeit — $168 CAD (etwa 108 € / 117 US$), einmalig, bis 15. Dezember.",
               "Oder zwei Jahre für $85 CAD (etwa 55 € / 59 US$).",
               "Oder PadSpan Pro auf Lebenszeit — $99 CAD (etwa 64 € / 69 US$), einmalig, nur heute.", _AHEAD_DE),
        "fr": ("Ou PadSpan Pro à vie — $168 CAD (environ 108 € / 117 $ US), une seule fois, jusqu’au 15 décembre.",
               "Ou deux ans pour $85 CAD (environ 55 € / 59 $ US).",
               "Ou PadSpan Pro à vie — $99 CAD (environ 64 € / 69 $ US), une seule fois, aujourd’hui seulement.",
               "Pro à vie revient pour un seul jour : le Boxing Day (26 décembre), $99 CAD (environ 64 € / 69 $ US), une seule fois."),
        "nl": ("Of PadSpan Pro voor het leven — $168 CAD (ongeveer € 108 / US$ 117), eenmalig, tot en met 15 december.",
               "Of twee jaar voor $85 CAD (ongeveer € 55 / US$ 59).",
               "Of PadSpan Pro voor het leven — $99 CAD (ongeveer € 64 / US$ 69), eenmalig, alleen vandaag.",
               "Pro voor het leven komt één dag terug: op Tweede Kerstdag (26 december), $99 CAD (ongeveer € 64 / US$ 69), eenmalig."),
    }
    standing = {"en": "Or PadSpan Pro for life — {p}, once.", "de": "Oder PadSpan Pro auf Lebenszeit — {p}, einmalig.",
                "fr": "Ou PadSpan Pro à vie — {p}, une seule fois.", "nl": "Of PadSpan Pro voor het leven — {p}, eenmalig."}
    for lang, (dec15, two_years, today, ahead) in words.items():
        for t in _TIMES:
            for kind in ("nokey", "trial", "lapsed", "addons"):
                got = lic[lang][t][kind]
                # From December 16 the pass's line stays, Boxing Day too: lifetime's line is added below it that day,
                # and for good from PRO_LIFETIME_FROM.
                assert got["life"] == (dec15 if t == "dec15_2359" else two_years), (lang, t, kind, got)
                assert got["today"] == (today if t in _DAY else None), (lang, t, kind, got)
                assert got["ahead"] == (ahead if t in _AHEAD else None), (lang, t, kind, got)
                assert got["standing"] == (standing[lang].format(p=_LIFE_WORDS[lang]) if t in _STANDING else None), (lang, t, kind, got)
                year = _YEAR[lang][0] if t == "dec15_2359" else _YEAR[lang][1]
                assert got["buy"] is not None and got["buy"].endswith(" — " + year), (lang, t, kind, got)
                if t in _STANDING:
                    want = "https://traks.ca/license/?action=buy&item=padspan-pro-lifetime" + ("&lang=de" if lang == "de" else "") + "&from=app"
                    assert (got["standing_href"], got["standing_target"]) == (want, "_blank"), (lang, t, kind, got)
            for kind in ("annual", "lifetime"):
                got = lic[lang][t][kind]
                assert (got["life"], got["href"], got["ahead"], got["today"], got["standing"]) == (None,) * 5, (lang, t, kind)
    # On the day, all three prices on the card: $49 a year, $85 for two years, $99 for life today only; from
    # PRO_LIFETIME_FROM the same three with $235 for life.
    for lang in ("en", "de"):
        for t, life, extra in [(t, "$99 CAD", "today") for t in _DAY] + [(t, "$235 CAD", "standing") for t in _STANDING]:
            got = lic[lang][t]["nokey"]
            said = " ".join([got["buy"], got["life"], got[extra]])
            assert all(p in said for p in ("$49 CAD", "$85 CAD", life)), (lang, t, said)


def test_the_paywall_buy_line_at_each_moment(run) -> None:
    """views/trial_offer.js: the pass while it is sold, lifetime while it is; on Boxing Day both, beside the year.
    English in every language (that card is not translated), so German reads the same."""
    pw = run["out"]["paywall"]
    lead = "Or buy PadSpan Pro — $49 CAD/year (about €32 / US$34), or $85 CAD (about €55 / US$59) for two years"
    want = {"dec15_2359": "Or buy PadSpan Pro — $45 CAD/year (about €29 / US$31), or for life $168 CAD (about €108 / US$117), once, "
                          "until December 15",
            "dec27_0000": lead}
    for t in _AHEAD:
        want[t] = lead
    for t in _DAY:
        want[t] = lead + ", or for life $99 CAD (about €64 / US$69), once, today only"
    want["life_from_minus"] = lead
    for t in _STANDING:
        want[t] = lead + ", or for life $235 CAD (about €152 / US$163), once"
    for lang in ("en", "de"):
        for t in _TIMES:
            assert pw[lang][t] == want[t], (lang, t, pw[lang][t])


def test_the_trial_end_cards_price_line_at_each_moment(run) -> None:
    """In English and German; French and Dutch: that card is not translated yet, so English in every word."""
    te = run["out"]["trial_end"]
    en_pass = "PadSpan Pro is $85 CAD (about €55 / US$59) for two years, or $49 CAD/year (about €32 / US$34)."
    de_pass = "PadSpan Pro kostet $85 CAD (etwa 55 € / 59 US$) für zwei Jahre oder $49 CAD im Jahr (etwa 32 € / 34 US$)."
    want = {
        "en": {"dec15_2359": "PadSpan Pro is $45 CAD/year (about €29 / US$31), or $168 CAD (about €108 / US$117) once for life "
                             "(sold until December 15).",
               "ahead": f"{en_pass} {_AHEAD_EN}",
               "day": f"{en_pass} Pro for life: $99 CAD (about €64 / US$69), once, today only.",
               "dec27_0000": en_pass, "life_from_minus": en_pass,
               "standing": "PadSpan Pro is $49 CAD/year (about €32 / US$34), $85 CAD (about €55 / US$59) for two years, or "
                           "$235 CAD (about €152 / US$163) once, for life."},
        "de": {"dec15_2359": "PadSpan Pro kostet $45 CAD im Jahr (etwa 29 € / 31 US$) oder einmalig $168 CAD (etwa 108 € / 117 US$) "
                             "für immer (erhältlich bis 15. Dezember).",
               "ahead": f"{de_pass} {_AHEAD_DE}",
               "day": f"{de_pass} Pro auf Lebenszeit: $99 CAD (etwa 64 € / 69 US$), einmalig, nur heute.",
               "dec27_0000": de_pass, "life_from_minus": de_pass,
               "standing": "PadSpan Pro kostet $49 CAD im Jahr (etwa 32 € / 34 US$), $85 CAD (etwa 55 € / 59 US$) für zwei Jahre "
                           "oder einmalig $235 CAD (etwa 152 € / 163 US$) auf Lebenszeit."},
    }
    for lang in ("en", "de"):
        for t in _TIMES:
            key = "ahead" if t in _AHEAD else "day" if t in _DAY else "standing" if t in _STANDING else t
            assert te[lang][t] == want[lang][key], (lang, t, te[lang][t])
    for lang in ("fr", "nl"):
        assert te[lang] == te["en"], lang


def test_the_trials_price_line_at_each_moment(run) -> None:
    line = run["out"]["trial_line"]
    tail = " Whenever you buy, everything you set up stays."
    assert line["dec15_2359"] == "PadSpan Pro for life is $168 until December 15; after that it's $85 for two years or $49 a year." + tail
    for t in _AHEAD + ("dec16_0000", "dec27_0000", "life_from_minus"):
        assert line[t] == "PadSpan Pro is $85 for two years or $49 a year." + tail, t
    for t in _STANDING:
        assert line[t] == ("PadSpan Pro is $49 CAD/year (about €32 / US$34), $85 CAD (about €55 / US$59) for two years, or "
                           "$235 CAD (about €152 / US$163) for life." + tail), t
    for t in _DAY:
        assert line[t] == ("PadSpan Pro for life is $99 CAD (about €64 / US$69), once, today only; after that it's $85 for two years "
                           "or $49 a year." + tail), t


def test_the_flag_is_kept_settable_and_survives_a_restore() -> None:
    assert ss.DEFAULT_SETTINGS["boxing_day_card_done"] is False
    keys = {str(getattr(k, "schema", k)) for k in ws.ws_settings_set.ws_schema}
    assert "boxing_day_card_done" in keys, "settings_set would refuse it"
    assert 'payload["boxing_day_card_done"] = bool(msg.get("boxing_day_card_done"))' in _src(_CC / "ws_settings.py")
    assert "boxing_day_card_done" in ws_settings._EVERYONE_KEYS, "written as the panel is used, Enhanced security or not"
    k = ss.trial_state_kept
    assert k({"boxing_day_card_done": True}, {"boxing_day_card_done": False})["boxing_day_card_done"] is True
    assert k({}, {"boxing_day_card_done": True})["boxing_day_card_done"] is True
    gold = _src(_ROOT / "tests" / "golden" / "settings" / "settings_set.jsonl")
    assert '{"key":"boxing_day_card_done","case":"on","as":"admin"' in gold, "tests/regen_goldens.py not run"


def test_the_card_is_the_lifetime_cards_slot_and_english_in_every_word() -> None:
    """The lifetime card's method, the chain's order unchanged (the trial's end card first), no date or price written
    into the card, no t(): English in every language, as the December 15 card is; nothing counted."""
    pj = _src(_WWW / "panel.js")
    assert "const _ms = this._trialEndCard() || this._launchPriceCard() || this._proInviteOverviewCard()" in pj
    card = _method(pj, "_launchPriceCard")
    for need in ("EDITIONS.boxingDayOpen()", "EDITIONS.boxingDayCardDue(st)", "boxing_day_card_done: true",
                 "EDITIONS.BOXING_DAY_CARD_TITLE", "EDITIONS.boxingDayCardText()", "EDITIONS.buyUrl(st)", "this.state.kioskMode",
                 "wallScreen(false)",
                 'this.state.dataMode !== "live"', "this._hass.user.is_admin"):
        assert need in card, need
    assert not re.search(r"20\d\d|Date\.parse|new Date|November|December|\$\d|Boxing", card), "a date, a price or a name in the card"
    assert not re.search(r"(?<![\w.$])tn?\(", card), "a translated word on an English card"
    assert "_telemetryEvent" not in card, "the card counts something"
    ed = _src(_ED)
    due = ed[ed.index("export function boxingDayCardDue"):]
    due = due[:due.index("\n}\n")]
    assert "boxingDayOpen(now)" in due and '"boxing_day_card_done" in s' in due and not re.search(r"20\d\d-|Date\.parse", due)
    life = ed[ed.index("export function lifetimeCardDue"):]
    life = life[:life.index("\n}\n")]
    # Its own window, until PRO_PASS_FROM: lifetime on sale again (Boxing Day, then for good) never brings it back.
    assert "proPassOpen(now)" in life and "proLifetimeOpen" not in life, "the December 15 card is not kept to its own window"


def test_the_card_is_run(run) -> None:
    """tests/js/whats_new_card.mjs section 12b runs the card itself (tests/test_whats_new_render.py runs that file)."""
    js = _src(_ROOT / "tests" / "js" / "whats_new_card.mjs")
    assert js.count('bt("Boxing Day card:') >= 11
    assert 'bt("Boxing Day card: never on a wall screen' in js and 'lt("lifetime card: never on a wall screen' in js


def test_both_cards_keep_the_trial_end_cards_wall_rule() -> None:
    """Never on a wall screen (the owner's rule): the shared method's first guard is the trial's end card's own,
    kiosk mode and wallScreen(false), so the December 15 card and the Boxing Day card follow one rule."""
    pj = _src(_WWW / "panel.js")
    guard = "this.state.kioskMode || wallScreen(false)) return null;"
    first = next(ln for ln in _method(pj, "_launchPriceCard").split("\n") if 'typeof EDITIONS.lifetimeCardDue !== "function"' in ln)
    assert guard in first, first
    te = pj[pj.index("\n  _trialEndCard(besideSetup){"):]
    assert guard in te[:te.index("\n  }\n")]
