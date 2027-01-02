"""The site's buy buttons and prices, held to the licence server's price list.

Every buy button on padspan.traks.ca is a Buy link: https://traks.ca/license/?action=buy&item=<item>&from=site (and
lang=de on a German page). The licence server sends the buyer on to PayPal at that moment's price, or says the item
isn't on sale now, so a page left open, a wrong clock or no JavaScript can no longer pay a retired price. The prices
live in one place, the server's price list; tests/fixtures/catalogue.json is the repo's copy of PadSpan's part of it
(scripts/pull_catalogue.py says how it is made and when to pull it again).

Held here, on /, /de/ (as scripts/build_site_de.py builds it), /pro/ and /pro/de/:

* each Buy link is one the server takes, for an item in the list; Pro for life's is its own box's (#pro-life), for good
  from the list's standing window (the owner, 2026-12-31);
* at each of the list's dates and each of the pages' own, a page shows a Buy link only for an item on sale then,
  beside the price the server charges then; the home page sells everything the list sells then; and every amount a
  page shows is a price the list still has;
* nothing under site/ posts to PayPal or links to it, the Donate link aside;
* a page opened with a key's reference (?r=) hands it to its Buy links, and to nothing else;
* scripts/deploy_site.py puts a page up only beside the list it was tested against (the last part of this file).
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.error
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from importlib.util import module_from_spec, spec_from_file_location
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.test_pricing_dec16 import _VOID, _without

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_SITE = _ROOT / "site"
_FIXTURE = _ROOT / "tests" / "fixtures" / "catalogue.json"
_SERVER = "https://traks.ca/license/"
_DONATE = "paypal.com/donate/"

pytestmark = pytest.mark.skipif(not (_SITE / "index.html").is_file(), reason="no site/ in this tree")

_CAT = json.loads(_FIXTURE.read_text(encoding="utf-8"))["catalogue"]["items"]
_GERMAN = ("/de/", "/pro/de/")
_HOME = ("/", "/de/")
# The pages hold from this moment on: the last date written into them for every reader. Since 2026-12-31 that is the
# start of Pro for life's standing window, the one with no end (its box is in the page for every reader, with no
# script): read from the list, so a pull that moves it moves this too. Move it with each tidy that writes a later date's
# words into the pages.
_PAGES_FROM = next(w["from"] for w in _CAT["padspan-pro-lifetime"]["windows"] if w["from"] and w["until"] is None)


def _load(name: str):
    spec = spec_from_file_location(name, _ROOT / "scripts" / f"{name}.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def pages() -> dict[str, str]:
    """The four pages that sell, the German home page built the way scripts/deploy_site.py builds it."""
    en = (_SITE / "index.html").read_text(encoding="utf-8")
    return {"/": en, "/de/": _load("build_site_de").build(en)[0],
            "/pro/": (_SITE / "pro" / "index.html").read_text(encoding="utf-8"),
            "/pro/de/": (_SITE / "pro" / "de" / "index.html").read_text(encoding="utf-8")}


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _price(item: str, t: float) -> float | None:
    """What the licence server charges for a click on `item`'s Buy link at moment t, or None: not on sale then (its
    "isn't on sale now" page). The lowest window holding t, each [from, until); a pair's window is only for a key the
    server is told (r), which a page's own link never is."""
    return min((w["cad"] for w in _CAT[item]["windows"]
                if w["tag"] != "pair" and (w["from"] is None or _ts(w["from"]) <= t)
                and (w["until"] is None or t < _ts(w["until"]))), default=None)


def _still_priced(t: float) -> set[float]:
    """Every price of a window that has not ended at moment t: what a page may still quote then."""
    return {float(w["cad"]) for it in _CAT.values() for w in it["windows"] if w["until"] is None or t < _ts(w["until"])}


# What switches a page by the visitor's clock: the December 16 switch's moment, the add-on sale's two, and the
# specialty box's on-sale date (empty: not on sale, the box stays hidden). Boxing Day's box and its line went with F28
# (2026-12-31), and their switch with them.
_PASS_SWITCH = re.compile(r'<script>\(function\(\)\{if\(Date\.now\(\)<Date\.parse\("([^"]+)"\)\)return;')
_HALF = re.compile(r'data-half-from="([^"]+)" data-half-until="([^"]+)"')
_SPECIALTY = re.compile(r'<div class="ed" id="specialty" data-on-sale-from="([^"]*)"')


def _shown(page: str, t: float) -> str:
    """The page as its own scripts leave it at moment t, scripts and comments out: the December 16 switch takes the
    data-until-pass blocks away and shows the data-from-pass ones; the #addons box shows each half price during the
    sale and each normal price outside it; the #specialty box shows from its date."""
    switch, half, specialty = _PASS_SWITCH.search(page), _HALF.search(page), _SPECIALTY.search(page)
    assert "pro-life-day" not in page and "pro-life-ahead" not in page, "a Boxing Day block is back: say when it shows"
    out = _without(page, "data-until-pass" if switch and t >= _ts(switch.group(1)) else "data-from-pass")
    if half:
        on = _ts(half.group(1)) <= t < _ts(half.group(2))
        out = _without(out, 'data-addon-price="normal' if on else 'data-addon-price="half')
    if specialty and not (specialty.group(1) and t >= _ts(specialty.group(1))):
        out = _without(out, 'id="specialty')
    return out


def _moments(pages: dict[str, str]) -> list[float]:
    """Each date of the list and of the pages from _PAGES_FROM on, a second before it and at it, and a day long after."""
    edges = {w[k] for it in _CAT.values() for w in it["windows"] for k in ("from", "until") if w[k]}
    for page in pages.values():
        edges |= {m for found in (_PASS_SWITCH.findall(page), *_HALF.findall(page), _SPECIALTY.findall(page)) for m in found if m}
    start = _ts(_PAGES_FROM)
    times = {start, max(map(_ts, edges)) + 60 * 86400}
    for e in edges:
        times |= {t for t in (_ts(e) - 1, _ts(e)) if t >= start}
    return sorted(times)


class _Links(HTMLParser):
    """Every link to the licence server on a page, each with the text of every element open around it up to the
    link, innermost first: its price is read there (_shown_price)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.open: list[tuple[str, list[str]]] = []
        self.found: list[dict] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and (a.get("href") or "").startswith(_SERVER):
            self.found.append({"href": a["href"], "rel": (a.get("rel") or "").split(), "class": (a.get("class") or "").split(),
                               "style": a.get("style") or "", "around": ["".join(text) for _, text in reversed(self.open)]})
        if tag not in _VOID:
            self.open.append((tag, []))

    def handle_endtag(self, tag):
        if any(name == tag for name, _ in self.open):
            while self.open.pop()[0] != tag:
                pass

    def handle_data(self, data):
        for _, text in self.open:
            text.append(data)


def _links(page: str) -> list[dict]:
    p = _Links()
    p.feed(page)
    p.close()
    for link in p.found:
        link["query"] = parse_qs(urlsplit(link["href"]).query, keep_blank_values=True)
        link["item"] = (link["query"].get("item") or [""])[0]
    return p.found


# An amount as a page writes it: "$6.45" in English, "6,45 CAD" in German. The euros and US dollars beside a price are
# rounded guesses, "(about €64 / US$69)" (tests/test_site_price_about.py), never an amount charged. PadSpan for
# iPhone's own price is the App Store's, not the licence server's: each page marks it (data-app-store) and it is left
# out of what is held to the list (tests/test_site_claims.py pins it).
_AMOUNT = {False: re.compile(r"(?<!US)\$(\d+(?:\.\d\d)?)"), True: re.compile(r"(\d+(?:,\d\d)?)\s?CAD")}


def _amounts(text: str, german: bool) -> list[float]:
    return [float(a.replace(",", ".")) for a in _AMOUNT[german].findall(text)]


def _box(link: dict, german: bool) -> list[float]:
    """The amounts of a Buy link's own box, in reading order up to the link: those of the nearest element around it
    that names one. The first is the price it is sold at."""
    return next((found for found in (_amounts(text, german) for text in link["around"]) if found), [])


# --------------------------------------------------------------------- the list


def test_the_list_is_padspans_part_of_the_public_one() -> None:
    """The shape ?action=catalogue answers in ({"v":1,"items":{item:{product,name,list,windows:[{from,until,cad,tag}]}}}),
    PadSpan's items only, each window with its four public fields, and a start before its end."""
    data = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    assert data["catalogue"]["v"] == 1 and "Pull it again" in " ".join(data["about"]) and data["source"]
    assert {"padspan-pro-annual", "padspan-pro-2year", "padspan-pro-lifetime"} <= set(_CAT)
    for name, item in _CAT.items():
        assert set(item) == {"product", "name", "list", "windows"}, name
        assert item["product"] == "padspan" and name.startswith("padspan-") and item["name"] and item["list"] > 0, name
        for w in item["windows"]:
            # public_from: only on one the live list doesn't show yet (pull_catalogue.shown).
            assert set(w) - {"public_from"} == {"from", "until", "cad", "tag"} and w["cad"] > 0, (name, w)
            assert not (w["from"] and w["until"]) or _ts(w["from"]) < _ts(w["until"]), (name, w)


def test_a_dump_of_every_window_is_cut_to_what_the_public_list_shows_then() -> None:
    """scripts/pull_catalogue.py --dump: a window is hidden until its public_from, each window keeps its four public
    fields, and the server's other products are left out."""
    cat = _load("pull_catalogue")
    window = {"from": "2026-12-26T08:00:00Z", "until": "2026-12-27T08:00:00Z", "cad": 99, "tag": "boxing",
              "notice_until": "2027-01-03T08:00:00Z", "public_from": "2026-12-16T08:00:00Z"}
    plain = {"from": None, "until": None, "cad": 35, "tag": None}
    dump = {"v": 1, "items": {"padspan-x": {"product": "padspan", "name": "X", "list": 168, "windows": [dict(plain, early_s=0), window]},
                              "other-y": {"product": "other", "name": "Y", "list": 35, "windows": [plain]}}}
    public = {k: window[k] for k in ("from", "until", "cad", "tag")}
    before = cat.padspan(cat.public(dump, _ts("2026-12-16T07:59:59Z")))
    assert before == {"v": 1, "items": {"padspan-x": {"product": "padspan", "name": "X", "list": 168, "windows": [plain]}}}
    assert cat.padspan(cat.public(dump, _ts("2026-12-16T08:00:00Z")))["items"]["padspan-x"]["windows"] == [plain, public]
    assert cat.fixture() == json.loads(_FIXTURE.read_text(encoding="utf-8"))["catalogue"] and cat.FIXTURE == _FIXTURE


# --------------------------------------------------------------------- the Buy links


@pytest.mark.parametrize("where", ["/", "/de/", "/pro/", "/pro/de/"])
def test_every_buy_link_is_one_the_licence_server_takes(pages: dict, where: str) -> None:
    """Its address and nothing but action, item and from (and lang on a German page), each once; an item in the list
    (anything else is the server's "we don't sell this here" page); one link per item on a page, so a price has one
    place (Pro for life's is its own box, #pro-life); written the way the German build and the deploy's checks read it; and never followed by a crawler, whose
    visits the server would count as clicks from the site."""
    page, german = pages[where], where in _GERMAN
    links = _links(page)
    for link in links:
        u = urlsplit(link["href"])
        assert f"{u.scheme}://{u.netloc}{u.path}" == _SERVER and not u.fragment, link["href"]
        assert set(link["query"]) == {"action", "item", "from"} | ({"lang"} if german else set()), link["href"]
        assert all(len(v) == 1 for v in link["query"].values()), link["href"]
        assert link["query"]["action"] == ["buy"] and link["query"]["from"] == ["site"], link["href"]
        assert link["query"].get("lang", ["de"]) == ["de"], link["href"]
        assert link["item"] in _CAT, f"{where}: {link['item']} is not in the licence server's list"
        assert "nofollow" in link["rel"], link["href"]
    items = [link["item"] for link in links]
    assert len(items) == len(set(items)) and "padspan-pro-lifetime" in items, items
    assert "padspan-pro-lifetime" not in [link["item"] for link in _links(_without(page, 'id="pro-life'))], items
    assert len(_load("build_site_de").buy_links(page)) == len(links) == page.count(_SERVER + "?action=buy&amp;"), where
    if where in _HOME:
        assert {name for name, it in _CAT.items() if it["windows"]} <= set(items), "the list sells an item the page has no button for"
    else:
        assert items and set(items) < {link["item"] for link in _links(pages["/"])}, items
        assert all(item.startswith("padspan-pro-") for item in items), items


def test_the_german_pages_buy_links_are_the_english_ones_with_lang_de(pages: dict) -> None:
    assert [link["href"] for link in _links(pages["/de/"])] == [link["href"] + "&lang=de" for link in _links(pages["/"])]
    assert [link["href"] for link in _links(pages["/pro/de/"])] == [link["href"] + "&lang=de" for link in _links(pages["/pro/"])]


def test_a_buy_link_keeps_the_buttons_look(pages: dict) -> None:
    """Each was a <button class="btn ..."> in a PayPal form. A link takes the page's line height and its box's text
    alignment where a button took neither, so each carries the button's own (measured in a browser, 2026-12-06: the
    same box, to the pixel, at desktop and phone widths), and an add-on's keeps its place at the foot of its card."""
    for where, page in pages.items():
        for link in _links(page):
            assert "btn" in link["class"] and ("primary" in link["class"]) != ("ghost" in link["class"]), (where, link["href"])
            look = link["style"].split(";")
            assert "line-height:normal" in look and "text-align:center" in look, (where, link["href"])
            assert ("margin-top:auto" in look) == link["item"].startswith("padspan-addon-"), (where, link["href"])


# --------------------------------------------------------------------- the prices, by date


def test_at_each_date_a_page_sells_what_the_list_sells_at_the_price_it_charges(pages: dict) -> None:
    """At each date of the list and of the pages from _PAGES_FROM on (the pages' own words since Pro for life's standing
    window opened), a second before it and at it: every Buy link a page shows is for an
    item on sale then (never the server's "isn't on sale now" page), the first price in its box is what the server
    charges for that click, and the home page, English and German, shows a Buy link for every item the list sells
    then (an item put on sale in the list alone, or on the page alone, fails here). An add-on with a price for who
    holds its pair says that price in its box. And every amount a page shows then, the release history aside, is the
    price of a window that has not ended: a price that is over is never quoted."""
    moments = _moments(pages)
    assert {_ts(_PAGES_FROM), _ts("2027-01-02T07:59:59Z"), _ts("2027-01-02T08:00:00Z")} <= set(moments)
    assert all(t >= _ts(_PAGES_FROM) for t in moments) and _price("padspan-pro-lifetime", _ts(_PAGES_FROM)) == 235
    for t in moments:
        listed = {item: float(_price(item, t)) for item in _CAT if _price(item, t) is not None}
        for where, page in pages.items():
            german, shown = where in _GERMAN, _shown(page, t)
            links = _links(shown)
            got = {link["item"]: (_box(link, german) or [None])[0] for link in links}
            assert len(got) == len(links), (_iso(t), where, "an item shown at two places")
            if where in _HOME:
                assert got == listed, (_iso(t), where)
            else:
                assert got and got.items() <= listed.items(), (_iso(t), where, got)
            for link in links:
                pair = [w["cad"] for w in _CAT[link["item"]]["windows"] if w["tag"] == "pair"]
                assert set(pair) <= set(_box(link, german)), (_iso(t), where, link["item"], pair)
            words = re.sub(r"<[^>]+>", "", _without(_without(shown[shown.index("<body"):], 'id="whatsnew'), "data-app-store"))
            said = set(_amounts(words, german))
            assert said and said <= _still_priced(t), (_iso(t), where, sorted(said - _still_priced(t)))
            # No amount written the other language's way, which the line above would not have read.
            other = re.search(r"\$\s?\d", words) if german else re.search(r"\d\s?CAD", _AMOUNT[False].sub("", words))
            assert not other, (where, other)


@pytest.mark.parametrize("lang", ["en", "de"])
def test_pros_search_offer_is_a_price_of_the_list_for_its_days(lang: str) -> None:
    """/pro/'s structured data quotes each price with its first day (a Pacific day, as the site says dates): the list's
    price for a year, for two years and for life from the moment in that day its window opens, at every later date the
    list has, and another one (the year) or none (the two years, life) a second before it. Pro for life's window may open
    during its day (the licence server's moment), so the moment is the list's, the day the page's."""
    page = (_SITE / "pro" / ("de" if lang == "de" else "") / "index.html").read_text(encoding="utf-8")
    [data] = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
    ends = [_ts(w[k]) for item in _CAT.values() for w in item["windows"] for k in ("from", "until") if w[k]]
    items = ("padspan-pro-annual", "padspan-pro-2year", "padspan-pro-lifetime")
    for item, offer in zip(items, data["offers"], strict=True):
        day = datetime.fromisoformat(offer["validFrom"]).replace(tzinfo=timezone(timedelta(hours=-8))).timestamp()
        price = float(offer["price"])
        first = min(_ts(w["from"]) for w in _CAT[item]["windows"] if w["from"] and w["until"] is None and w["cad"] == price)
        assert day <= first < day + 86400, (item, offer["validFrom"])
        assert _price(item, first - 1) != price and "priceValidUntil" not in offer and offer["priceCurrency"] == "CAD", item
        assert {_price(item, t) for t in [first, *(t for t in ends if t > first)]} == {price}, item
        if item != "padspan-pro-annual":
            assert _price(item, first - 1) is None, item


def test_the_creators_kits_price_row_is_what_the_list_charges() -> None:
    """/creators/'s Pro price row, for creators to quote (the owner, 2026-12-31): the year, two years and life, in that
    order, at what the list charges for each from _PAGES_FROM on, and no other amount. It has no Buy link, so nothing
    else holds it to the list."""
    page = (_SITE / "creators" / "index.html").read_text(encoding="utf-8")
    [row] = re.findall(r'<tr id="facts-price">(.*?)</tr>', page, re.S)
    later = [t for t in {_ts(w[k]) for it in _CAT.values() for w in it["windows"] for k in ("from", "until") if w[k]}
             if t > _ts(_PAGES_FROM)]
    for t in [_ts(_PAGES_FROM), *later]:
        want = [_price(item, t) for item in ("padspan-pro-annual", "padspan-pro-2year", "padspan-pro-lifetime")]
        assert _amounts(re.sub(r"<[^>]+>", "", row), False) == want, (_iso(t), row)
    assert "CAD" in row


# --------------------------------------------------------------------- nothing pays PayPal from the page


def test_nothing_under_site_posts_or_links_to_paypal_but_donate(pages: dict) -> None:
    """A PayPal form or link carries its own price, whatever the list says that day. The Donate link is the one
    address at PayPal on the site."""
    texts = {p.relative_to(_ROOT).as_posix(): p.read_bytes().decode("utf-8", "replace") for p in _SITE.rglob("*") if p.is_file()}
    texts["/de/ (built from site/index.html)"] = pages["/de/"]
    donate = 0
    for name, text in texts.items():
        for form in re.findall(r"<form\b[^>]*>", text, re.I):
            assert "paypal" not in form.lower(), (name, form)
        for m in re.finditer(r"paypal\.(?:com|me)[^\s\"'<>)]*", text, re.I):
            assert m.group(0).lower().startswith(_DONATE), (name, text[max(0, m.start() - 80):m.end() + 40])
            donate += 1
        assert "cgi-bin/webscr" not in text and "_xclick" not in text, name
    assert donate == 2, "the Donate link, on the home page and its German twin: else this test passes on nothing"


# --------------------------------------------------------------------- the key reference, ?r=

_R_SCRIPT = re.compile(r'<script>\(function\(\)\{var r=new URLSearchParams\(location\.search\)\.get\("r"\);.*?</script>', re.S)
_REF = "305c5398d6e66295a784"
# Each page address's query, and whether its r is a key reference: 20 lowercase hex characters, the first r given.
_SEARCHES = {f"?r={_REF}": True, f"?x=1&r={_REF}&bought=1": True, "": False, "?bought=1": False, "?r=": False,
             f"?r={_REF.upper()}": False, f"?r={_REF[:19]}": False, f"?r={_REF}0": False, f"?r={_REF[:19]}g": False,
             f"?r={_REF}%0A": False, f"?r=%20{_REF}": False, f"?rr={_REF}": False, f"?r=bad&r={_REF}": False,
             f"?r={_REF}%26item%3Dpadspan-pro-lifetime": False}
_RUN_R = """
let text = "";
process.stdin.on("data", (d) => { text += d; }).on("end", () => {
  const { script, hrefs, searches } = JSON.parse(text), out = {};
  for (const search of searches) {
    const links = hrefs.map((href) => ({ href }));
    const document = { querySelectorAll(sel) {
      const m = /^a\\[href\\^="([^"]+)"\\]$/.exec(sel);
      if (!m) throw new Error("a selector this stand-in doesn't know: " + sel);
      return links.filter((a) => a.href.startsWith(m[1]));
    } };
    new Function("document", "location", script)(document, { search });
    out[search] = links.map((a) => a.href);
  }
  process.stdout.write(JSON.stringify(out), () => process.exit(0));
});
"""


def test_a_page_opened_with_a_keys_reference_hands_it_to_its_buy_links_and_to_nothing_else(pages: dict) -> None:
    """PadSpan's links to the site, and a key mail's renew link, carry ?r=<the key's reference>, and the licence
    server prices a Buy link's click for that key (the pair's price, "already yours"). One script, the same on each
    page and after every Buy link on it, adds &r= to each Buy link when r is 20 lowercase hex characters, and
    otherwise changes nothing; no other link ever gets it. Without JavaScript the links work as they are."""
    scripts = {where: _R_SCRIPT.findall(page) for where, page in pages.items()}
    assert all(len(found) == 1 for found in scripts.values()), {w: len(f) for w, f in scripts.items()}
    script = scripts["/"][0]
    for where, page in pages.items():
        assert scripts[where] == [script], where
        assert page.index(script) > page.rindex(_SERVER + "?action=buy&amp;"), where
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    hrefs = [link["href"] for link in _links(pages["/de/"])] + ["https://padspan.traks.ca/#pro", "/pro/", "#addons",
                                                               "https://www.paypal.com/donate/?hosted_button_id=x",
                                                               "https://traks.ca/license/?action=validate&key=x"]
    code = re.fullmatch(r"<script>(.*)</script>", script, re.S).group(1)
    res = subprocess.run([node, "-e", _RUN_R], input=json.dumps({"script": code, "hrefs": hrefs, "searches": list(_SEARCHES)}),
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr
    got = json.loads(res.stdout)
    for search, is_ref in _SEARCHES.items():
        want = [h + f"&r={_REF}" if is_ref and h.startswith(_SERVER + "?action=buy&") else h for h in hrefs]
        assert got[search] == want, search
    assert sum(h.endswith(f"&lang=de&r={_REF}") for h in got[f"?r={_REF}"]) == len(hrefs) - 5


# --------------------------------------------------------------------- the deploy's gates

def _deploy(monkeypatch, live=None, health=None, on_main=0, fetch=0, dirty=""):
    """scripts/deploy_site.py with a stand-in licence server (`live`: its ?action=catalogue answer, the list this
    repo was tested against plus another product's item unless given; `health`: its ?action=health answer, or an
    exception to raise for both) and a stand-in git (`fetch` and `on_main`: the exit codes of the fetch and of
    merge-base --is-ancestor; `dirty`: what git status --porcelain says of the pages, the list and the deploy's
    scripts). Nothing reaches the network, the server or git. Returns the module, the addresses asked and the commands
    run."""
    mod = _load("deploy_site")
    cat = mod._pull_catalogue()
    asked: list[str] = []
    calls: list[str] = []
    if live is None:
        live = {"v": 1, "items": {**cat.shown()["items"],
                                  "other-annual": {"product": "other", "name": "Other", "list": 35, "windows": []}}}
    if health is None:
        health = {"ok": True, "buy": "full", "catalogue": "0123456789ab"}

    def get(url: str) -> dict:
        asked.append(url)
        if isinstance(health, Exception):
            raise health
        return live if url == cat.URL else health

    def run(cmd, shell=True, input=None, capture_output=False, check=False, text=False):
        calls.append(cmd)
        code = fetch if " fetch " in cmd else on_main if "merge-base --is-ancestor HEAD origin/main" in cmd else 0
        out = dirty if " status --porcelain " in cmd else ""
        return SimpleNamespace(returncode=code, stdout=out if text else out.encode(), stderr="no route" if text else b"no route")

    monkeypatch.setattr(cat, "get", get)
    monkeypatch.setattr(mod.subprocess, "run", run)
    monkeypatch.setattr(mod, "preflight_htaccess", lambda: [])
    monkeypatch.setattr(mod, "verify_live", lambda version: True)
    monkeypatch.setattr(mod, "verify_guides", lambda: True)
    monkeypatch.setattr(mod, "tell_indexnow", lambda urls, what: None)
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--version", "9.9.9"])
    return mod, asked, calls


def _dearer() -> dict:
    live = {"v": 1, "items": json.loads(json.dumps(_CAT))}
    live["items"]["padspan-pro-annual"]["windows"][0]["cad"] += 1
    return live


def test_the_gates_are_met_beside_the_tested_list_a_full_buy_link_and_a_commit_on_main(monkeypatch, capsys) -> None:
    """The live list's PadSpan items are the fixture's (what else the server sells is not this site's), its health
    says buy "full", HEAD is an ancestor of origin/main, fetched just before it is asked, and what the deploy reads
    from the working tree is as committed."""
    mod, asked, calls = _deploy(monkeypatch)
    assert mod.buy_gates() == []
    assert asked == [mod._pull_catalogue().URL, mod.HEALTH_URL] == ["https://traks.ca/license/?action=catalogue",
                                                                  "https://traks.ca/license/?action=health"]
    assert len(calls) == 3 and "fetch --quiet origin main" in calls[0] and "merge-base --is-ancestor HEAD origin/main" in calls[1]
    assert f"status --porcelain --untracked-files=no -- {mod.COMMITTED}" in calls[2]
    assert all(c.startswith(f'git -C "{mod.ROOT}" ') for c in calls)
    assert capsys.readouterr().out.count("    OK   ") == 4


def test_a_window_the_live_list_hides_yet_is_no_difference_until_its_day(monkeypatch) -> None:
    """The Boxing Day price is in the repo's copy before the public list shows it (its public_from, the server's own):
    until then the live list must be without it, and from then with it. Anything else about it stops the deploy."""
    cat = _load("pull_catalogue")
    life = cat.fixture()["items"]["padspan-pro-lifetime"]["windows"]
    boxing = next(w for w in life if w["tag"] == "boxing")
    assert (boxing["cad"], boxing["public_from"]) == (99, "2026-12-16T08:00:00Z")
    tags = lambda at: [w["tag"] for w in cat.shown(_ts(at))["items"]["padspan-pro-lifetime"]["windows"]]  # noqa: E731
    assert "boxing" not in tags("2026-12-16T07:59:59Z") and "boxing" in tags("2026-12-16T08:00:00Z")
    assert all(set(w) == {"from", "until", "cad", "tag"} for it in cat.shown(_ts("2026-12-20T00:00:00Z"))["items"].values() for w in it["windows"])
    for at, live_at, ok in (("2026-12-15T17:00:00Z",) * 2 + (True,), ("2026-12-16T09:00:00Z",) * 2 + (True,),
                            ("2026-12-16T09:00:00Z", "2026-12-15T17:00:00Z", False), ("2026-12-15T17:00:00Z", "2026-12-16T09:00:00Z", False)):
        mod, _, _ = _deploy(monkeypatch, live=cat.shown(_ts(live_at)))
        there, real = mod._pull_catalogue(), cat.shown
        monkeypatch.setattr(there, "shown", lambda at=at: real(_ts(at)))
        assert (mod.buy_gates() == []) is ok, (at, live_at)


@pytest.mark.parametrize("trouble, said", [
    (dict(live=_dearer()), ["the live price list is tests/fixtures/catalogue.json's: they differ"]),
    (dict(live={"error": "unknown action"}), ["the live price list is tests/fixtures/catalogue.json's: the live list could not be read"]),
    (dict(health={"ok": True, "buy": "stub"}), ['the licence server answers the full Buy link (health: buy "full"): its health says buy: "stub"']),
    (dict(health={"ok": True}), ['the licence server answers the full Buy link (health: buy "full"): its health says buy: null']),
    (dict(health=urllib.error.URLError("no route to host")), ["the live price list is tests/fixtures/catalogue.json's: the live list could not be read",
                                                              'the licence server answers the full Buy link (health: buy "full"): its health could not be read']),
    (dict(on_main=1), ["HEAD is on origin/main, fetched now: merge this commit into main and push it first"]),
    (dict(fetch=128), ["HEAD is on origin/main, fetched now: origin/main could not be fetched (no route)"]),
    # A list pulled a moment ago and never tested, or a page edited and not committed: what goes up is what main has.
    (dict(dirty=" M tests/fixtures/catalogue.json\n M site/index.html\n"),
     ["the pages, the price list and the deploy's scripts are as committed: uncommitted changes "
      "(tests/fixtures/catalogue.json, site/index.html)"]),
])
def test_each_gate_stops_a_deploy_and_nothing_is_uploaded(monkeypatch, trouble: dict, said: list) -> None:
    mod, _, calls = _deploy(monkeypatch, **trouble)
    unmet = mod.buy_gates()
    assert len(unmet) == len(said) and all(u.startswith(s) for u, s in zip(unmet, said)), unmet
    calls.clear()
    for argv in (["deploy_site.py", "--version", "9.9.9"], ["deploy_site.py", "--guides-only"]):
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit, match="nothing was uploaded") as stop:
            mod.main()
        assert said[0] in str(stop.value)
    assert not [c for c in calls if "ssh" in c or "tee " in c], "the server was reached"


def test_an_emergency_rollback_leaves_the_licence_server_unasked_but_still_needs_main(monkeypatch, capsys) -> None:
    """--no-catalogue-check: the pages going up are main's from before the Buy links, or the licence server is the
    one being rolled back, so its list and health are not asked. The commit must still be on origin/main."""
    mod, asked, calls = _deploy(monkeypatch, health=urllib.error.URLError("down"))
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--version", "9.9.9", "--no-catalogue-check"])
    mod.main()
    assert asked == [] and any(f"tee {mod.REMOTE} " in c for c in calls)
    assert "SKIP the licence server's price list and Buy link" in capsys.readouterr().out
    mod, asked, calls = _deploy(monkeypatch, on_main=1)
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--guides-only", "--no-catalogue-check"])
    with pytest.raises(SystemExit, match="HEAD is on origin/main"):
        mod.main()
    assert asked == [] and not [c for c in calls if "ssh" in c]


def test_a_dry_run_says_which_gates_are_unmet_and_writes_the_pages_where_it_is_told(monkeypatch, capsys, tmp_path) -> None:
    """--dry-run --out DIR: the pages a deploy would put up, as the bytes that would go up, in DIR; the gates are
    asked and said, and never stop it. Nothing is uploaded."""
    mod, _, calls = _deploy(monkeypatch, health={"ok": True}, on_main=1)
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--dry-run", "--version", "9.9.9", "--out", str(tmp_path / "out")])
    mod.main()
    out = capsys.readouterr().out
    assert "a deploy would refuse: 2 of the Buy links' needs not met" in out and "dry run: nothing uploaded." in out
    assert not [c for c in calls if "ssh" in c or "tee " in c]
    html = mod.SRC.read_text(encoding="utf-8")
    want = {"index.html": mod.stamp(html, "9.9.9")[0].encode("utf-8"), "de/index.html": mod.build_german(html, "9.9.9")[0].encode("utf-8"),
            **{g: (mod.SRC.parent / g).read_bytes() for g in mod.GUIDES}}
    got = {p.relative_to(tmp_path / "out").as_posix(): p.read_bytes() for p in (tmp_path / "out").rglob("*") if p.is_file()}
    assert got == want and {"pro/index.html", "pro/de/index.html"} <= set(got)
    assert f"wrote {len(want)} page(s) to" in out


@pytest.mark.parametrize("argv", [["--out", "x"], ["--dry-run", "--out"], ["--out", "--dry-run"], ["--guides-only", "--out", "x"]])
def test_out_without_a_dry_run_or_a_folder_stops_before_anything(monkeypatch, tmp_path, argv: list) -> None:
    mod, asked, calls = _deploy(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--version", "9.9.9", *argv])
    with pytest.raises(SystemExit, match="--out DIR goes with --dry-run"):
        mod.main()
    assert asked == [] and calls == [] and not list(tmp_path.iterdir())


@pytest.mark.parametrize("argv", [["--guides-only", "--dry-run"], ["--dry-run", "--guides-only", "--out", "x"]])
def test_guides_only_has_no_dry_run(monkeypatch, tmp_path, argv: list) -> None:
    """--guides-only uploads whatever else is said (it puts /pro/ and /pro/de/ up, two Buy links each): with
    --dry-run it stops before anything, never a "dry run" that went live."""
    mod, asked, calls = _deploy(monkeypatch)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", *argv])
    with pytest.raises(SystemExit, match="--guides-only has no dry run"):
        mod.main()
    assert asked == [] and calls == [] and not list(tmp_path.iterdir())


def test_the_committed_check_asks_git_about_what_a_deploy_reads() -> None:
    """The fourth gate's question to git: tracked changes only, under the pages, the list and the three scripts."""
    src = (_ROOT / "scripts" / "deploy_site.py").read_text(encoding="utf-8")
    m = re.search(r'status --porcelain --untracked-files=no -- \{(\w+)\}', src)
    assert m and re.search(m.group(1) + r' = "site tests/fixtures/catalogue\.json scripts/deploy_site\.py scripts/build_site_de\.py '
                           r'scripts/pull_catalogue\.py"', src), "the committed check's paths"
    # The release stages what the deploy imports, so a stable never deploys with a script main lacks.
    assert '"scripts/pull_catalogue.py"' in (_ROOT / "scripts" / "release.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("argv", [["--help"], ["--dunp", "x.json"], ["--dump"], ["--at", "2026-12-16T08:00:00Z"],
                                  ["--dump", "x.json", "--at", "2026-12-16T08:00:00"], ["--dump", "x.json", "more"]])
def test_the_pull_writes_nothing_on_a_word_it_does_not_know(monkeypatch, tmp_path, argv: list) -> None:
    """scripts/pull_catalogue.py rewrites the list the deploy is held to: a typo, --help, --dump without its file, --at
    without --dump or without its Z never reach the server or the file."""
    cat = _load("pull_catalogue")
    asked: list[str] = []
    monkeypatch.setattr(cat, "get", lambda url: asked.append(url) or {"v": 1, "items": {}})
    monkeypatch.setattr(cat, "FIXTURE", tmp_path / "catalogue.json")
    monkeypatch.setattr(sys, "argv", ["pull_catalogue.py", *argv])
    with pytest.raises(SystemExit, match="usage: "):
        cat.main()
    assert asked == [] and not list(tmp_path.iterdir())


def test_the_deploys_own_look_at_the_live_page_asks_for_the_buy_link(pages: dict) -> None:
    """verify_live's "buy link intact" lines look for the year's Buy link as each page writes it."""
    mod = _load("deploy_site")
    assert mod.BUY_LINK.format(item="padspan-pro-annual", lang="") in pages["/"]
    assert mod.BUY_LINK.format(item="padspan-pro-annual", lang="&amp;lang=de") in pages["/de/"]
    import inspect
    live = inspect.getsource(mod.verify_live)
    assert live.count('BUY_LINK.format(item="padspan-pro-annual"') == 2 and live.count('"paypal.com/cgi-bin/webscr" not in') == 2
    assert 'name="amount"' not in live and "item_number" not in live
