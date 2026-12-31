"""The German page, padspan.traks.ca/de/, must say what the English one says.

scripts/build_site_de.py builds it from site/index.html at deploy time, swapping
each text block for its German in site/i18n/de.json. Nothing about it is kept by
hand, so these tests build it the way scripts/deploy_site.py does and pin what a
German visitor depends on: the page is German and says so, the two pages point
at each other, it sells exactly what the English page sells, its links work
from /de/, it doesn't repeat a claim that is untrue for a German reader, and a
deploy never puts the redirect live before the page it redirects to.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
from importlib.util import module_from_spec, spec_from_file_location
from types import SimpleNamespace

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_SITE = _ROOT / "site" / "index.html"
_CATALOG = _ROOT / "site" / "i18n" / "de.json"
_HTACCESS = _ROOT / "site" / ".htaccess"

pytestmark = pytest.mark.skipif(not (_SITE.exists() and _CATALOG.exists()),
                                reason="site/index.html or its German catalog is not in this tree")


def _load(name: str):
    spec = spec_from_file_location(name, _ROOT / "scripts" / f"{name}.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def b():
    return _load("build_site_de")


@pytest.fixture(scope="module")
def pages(b) -> tuple[str, str, dict]:
    en = _SITE.read_text(encoding="utf-8")
    de, report = b.build(en)
    return en, de, report


def _cat(**extra) -> dict:
    cat = {"drop": [], "units": [], "attrs": {}, "raw": {}, "whatsnew": "<h2>Neu</h2>"}
    cat.update(extra)
    cat["_units"] = {u["en"]: u["de"] for u in cat["units"]}
    return cat


# ------------------------------------------------------------- the real page


def test_the_german_page_is_ready_to_go_live(b, pages) -> None:
    """Everything deploy_site.py checks before it uploads anything: coverage, the
    drop/raw entries still matching, the way back to English, lang and canonical,
    hreflang, the English page's Buy links with lang=de and no PayPal form, identical
    scripts, no relative links, the version claims and the release history left out."""
    en, de, rep = pages
    assert b.check(en, de, rep) == []


def test_it_is_marked_german_and_points_at_itself(pages) -> None:
    _, de, _ = pages
    assert '<html lang="de"' in de
    assert '<link rel="canonical" href="https://padspan.traks.ca/de/">' in de
    assert '<meta property="og:url" content="https://padspan.traks.ca/de/">' in de


def test_both_pages_name_each_other(b, pages) -> None:
    en, de, _ = pages
    for page in (en, de):
        assert '<link rel="alternate" hreflang="en" href="https://padspan.traks.ca/">' in page
        assert '<link rel="alternate" hreflang="de" href="https://padspan.traks.ca/de/">' in page
    # ?lang= makes site/.htaccess remember the choice for a year.
    assert b.LINK_TO_DE in en and b.LINK_TO_EN not in en
    assert b.LINK_TO_EN in de and b.LINK_TO_DE not in de


def test_it_sells_exactly_what_the_english_page_sells(b, pages) -> None:
    """The English page's Buy links, each with lang=de and nothing else changed, so the licence server's pages are
    German and PayPal returns the buyer to /de/; no PayPal form on either page. Only the link's text is German.
    Pro for life's Buy link is its own box's (#pro-life) since 2026-12-31, as on Boxing Day before."""
    en, de, _ = pages
    assert len(b.buy_links(en)) >= 4 and all("lang=" not in link for link in b.buy_links(en))
    assert b.buy_links(de) == [link + "&amp;lang=de" for link in b.buy_links(en)]
    assert b.buy_links(en)[0] == "https://traks.ca/license/?action=buy&amp;item=padspan-pro-annual&amp;from=site"
    assert b.paypal_forms(en) == [] and b.paypal_forms(de) == []
    assert 'id="pro-lifetime"' not in de and "data-launch-until" not in de
    for text in ("PadSpan Pro mit PayPal kaufen", "PadSpan Pro auf Lebenszeit mit PayPal kaufen",
                 "Zwei Jahre PadSpan Pro mit PayPal kaufen", "Kaufen"):
        assert re.search(r'<a class="btn (?:primary|ghost)" href="https://traks\.ca/license/\?action=buy&amp;[^"]*" [^>]*>'
                         + text + "</a>", de), text
    assert not re.search(r">Buy[^<]*</a>", de), "a Buy link's text left in English"


def test_the_german_page_says_pro_for_life_the_lidar_room_build_and_the_iphone_app(pages) -> None:
    """The owner's 2026-12-31 units in German (site/i18n/de.json), none left in English."""
    en, de, _ = pages
    for text in ("PadSpan Pro auf Lebenszeit gibt es wieder, für 235 CAD (etwa 152 € / 163 US$), einmalig.",
                 "PadSpan Pro für immer, einmal bezahlt.",
                 "<b>Räume aus einem LiDAR-Scan bauen.</b>", "<b>PadSpan für iPhone erscheint im Januar.</b>",
                 "85 CAD (etwa 55 € / 59 US$) für zwei Jahre oder 235 CAD (etwa 152 € / 163 US$) auf Lebenszeit"):
        assert text in de, text
    for text in ("Pro for life is on sale again", "PadSpan Pro for good, paid once.", "Build rooms from a LiDAR scan.",
                 "PadSpan for iPhone comes out in January."):
        assert text in en and text not in de, text


def test_the_buy_links_must_be_right_before_the_german_page_goes_live(b, pages) -> None:
    """check() stops a deploy when the English page has no Buy link, when the German page's are not the English
    ones with lang=de (one missing, another item, another parameter), or when either page has a PayPal form.
    A Donate form would be let through."""
    en, de, rep = pages
    link = '&amp;item=padspan-addon-audio&amp;from=site'
    form = '<form action="https://www.paypal.com/cgi-bin/webscr" method="post"><input name="amount" value="45.00"></form>'
    donate = '<form action="https://www.paypal.com/donate" method="post"><input name="hosted_button_id" value="X"></form>'

    def problems(en_page: str, de_page: str) -> list[str]:
        return [p for p in b.check(en_page, de_page, rep) if "Buy link" in p or "PayPal form" in p]

    assert problems(en, de) == []
    assert problems(en, de.replace(link + "&amp;lang=de", link)) == ["the German page's Buy links are not the English page's with lang=de"]
    assert problems(en, de.replace(link, link.replace("audio", "alarm"))) == ["the German page's Buy links are not the English page's with lang=de"]
    assert problems(en, de.replace(link + "&amp;lang=de", link + "&amp;lang=de&amp;r=0")) != []
    none = re.sub(r'<a class="btn[^>]*action=buy[^>]*>[^<]*</a>', "", en)
    assert problems(none, b.build(none)[0]) == ["the English page has no Buy link"]
    for with_form in ((en + form, de), (en, de + form)):
        assert problems(*with_form) == ["a page has a PayPal form: every buy button is a Buy link (only Donate may be a form)"]
    assert problems(en + donate, de + donate) == []


def test_no_language_claim_that_is_untrue_in_german(pages) -> None:
    """The panel is English only, so "11 languages" is the wrong promise to a German reader."""
    _, de, _ = pages
    text = re.sub(r"<[^>]+>", " ", de)
    for claim in ("11 Languages", "11 languages", "Multi-language", "11 Sprachen"):
        assert claim not in text


def test_the_release_history_stays_english_and_links_there_without_switching(pages) -> None:
    _, de, _ = pages
    assert 'id="whatsnew"' in de and 'class="relitem"' not in de
    # ?hl=en shows the English page once; ?lang=en would switch the visitor for a year.
    assert 'href="/?hl=en#whatsnew"' in de


# ------------------------------------------------------------- the builder


def test_a_stray_end_tag_does_not_hide_text(b) -> None:
    page = "<html lang=\"en\"><body><p>Hello world</span></p><p>Second line</p></body></html>"
    _, rep = b.build(page, _cat())
    assert rep["units"] == 2


def test_omitted_end_tags_close_the_way_a_browser_closes_them(b) -> None:
    page = ("<html><body><ul><li>One item<li>Two items</ul><p>Para text<div>Block text</div>"
            "<p>Click <button>Go now</button> here</p></body></html>")
    spans, _, loose = b.units(page)
    texts = [b.norm(page[s:e]) for s, e in spans]
    assert "One item" in texts and "Two items" in texts
    assert "Para text" in texts and "Block text" in texts
    assert "Go now" in texts and "Click" in loose      # a <button> doesn't end the <p>


def test_an_unclosed_release_history_stops_the_build(b) -> None:
    """Otherwise the stub would swallow every section after it."""
    page = '<html><body><section id="whatsnew"><p>Notes here</p><section id="pro"><p>Buy it</p></section></body></html>'
    with pytest.raises(ValueError, match="whatsnew"):
        b.build(page, _cat())


def test_the_way_back_to_english_survives_an_untranslated_nav(b) -> None:
    """A new nav link makes the nav a block with no German yet; the English link must still appear."""
    page = (f'<html lang="en"><body><nav><div class="inner"><a href="#x">New thing</a> {b.LINK_TO_DE}'
            "</div></nav></body></html>")
    de, rep = b.build(page, _cat())
    assert b.LINK_TO_EN in de and b.LINK_TO_DE not in de
    assert rep["missing"]


def test_links_become_absolute_in_every_form(b) -> None:
    page = ("<html><body><p><a href='docs/x.md'>Docs here</a> <img src=\"images/a.png\" "
            "srcset=\"images/a.png 1x, images/b.png 2x\" onerror=\"this.src='images/c.png'\"></p></body></html>")
    de, _ = b.build(page, _cat())
    assert "href='/docs/x.md'" in de and 'src="/images/a.png"' in de
    assert 'srcset="/images/a.png 1x, /images/b.png 2x"' in de and "this.src='/images/c.png'" in de


def test_the_version_text_is_not_part_of_a_key(b) -> None:
    assert b.norm("Stable is <span data-latest-version>v0.37.0</span>.") == \
        b.norm("Stable  is <span data-latest-version>v0.38.157</span>.")


def test_every_drop_target_is_still_on_the_page() -> None:
    """A 'drop' entry that no longer matches means the English page now says
    something else there. Read what it says before the German page repeats it."""
    cat = json.loads(_CATALOG.read_text(encoding="utf-8"))
    en = _SITE.read_text(encoding="utf-8")
    assert [d for d in cat["drop"] if d not in en] == []


# ------------------------------------------------------------- .htaccess


def test_htaccess_language_rules_in_the_order_they_need() -> None:
    ht = _HTACCESS.read_text(encoding="utf-8")
    cookie_en = ht.index("CO=padspan_lang:en:")
    cookie_de = ht.index("CO=padspan_lang:de:")
    picked_de = ht.index("RewriteCond %{HTTP_COOKIE} (^|;\\s*)padspan_lang=de(;|$)")
    country = ht.index("RewriteCond %{HTTP:CF-IPCountry} ^(DE|AT|CH|LI)$")
    guessed = ht.index("RewriteRule ^(pricing|plans|buy|purchase)")
    https = ht.index("RewriteCond %{HTTP:X-Forwarded-Proto} =http")
    # http goes to https first, so the choice is recorded over https; the choice is recorded before any language
    # redirect, and the language comes before the guessed URLs.
    assert ht.index("RewriteEngine On") < https < cookie_en
    assert cookie_en < picked_de and cookie_de < picked_de < country < guessed
    block = ht[cookie_de:guessed]
    # ?lang= (either value) and ?hl=en are never sent on; the Deutsch link goes straight to /de/.
    assert block.count("RewriteCond %{QUERY_STRING} !(^|&)lang=\n") == 2
    assert block.count("RewriteCond %{QUERY_STRING} !(^|&)hl=en(&|$)") == 2
    assert "RewriteCond %{QUERY_STRING} (^|&)lang=de(&|$)\n  RewriteRule ^(index\\.html)?$" in block
    assert "RewriteCond %{HTTP:Accept-Language} !^(fr|it)\\b [NC]" in block
    assert block.count("RewriteRule ^(index\\.html)?$ https://padspan.traks.ca/de/ [R=302,L]") == 3



def test_htaccess_sends_http_to_https_but_never_the_api_or_a_request_that_doesnt_say_its_scheme() -> None:
    """http pages answered 200 and were indexed that way (the owner, 2026-11-26). Behind Cloudflare the origin may
    see plain http for everyone, so the visitor's scheme is Cloudflare's X-Forwarded-Proto: one 301 to the same
    path and ?query on https. A request without the header (deploy_site.py's checks on the server) is left alone,
    and so is /api/, which installs call."""
    ht = _HTACCESS.read_text(encoding="utf-8")
    rule = ("  RewriteCond %{HTTP:X-Forwarded-Proto} =http\n"
            "  RewriteCond %{REQUEST_URI} !^/api/\n"
            "  RewriteRule ^ https://padspan.traks.ca%{REQUEST_URI} [R=301,L]\n")
    assert ht.count(rule) == 1
    # The only rule that looks at the scheme, and it keeps the query string (no QSD, no ? of its own).
    assert ht.count("%{HTTP:X-Forwarded-Proto}") == 1
    assert "QSD" not in ht and "%{REQUEST_URI}?" not in ht
    # Every origin check deploy_site.py makes sends no X-Forwarded-Proto, so this rule never answers one.
    import inspect
    assert "X-Forwarded-Proto" not in inspect.getsource(_load("deploy_site").origin)


def test_the_live_checks_ask_for_the_https_redirect_and_fail_only_on_a_loop_or_a_redirected_api() -> None:
    from contextlib import nullcontext
    import urllib.error

    mod = _load("deploy_site")
    assert [(u, w) for u, w, _ in mod.SCHEME_CASES] == [
        ("http://padspan.traks.ca/pro/", "https://padspan.traks.ca/pro/"),
        ("http://padspan.traks.ca/?lang=de", "https://padspan.traks.ca/?lang=de"),
        ("http://padspan.traks.ca/api/version.php", None),
        ("https://padspan.traks.ca/?hl=en", None)]

    def site(answers: dict):
        def open_(req, timeout=None):
            code, where = answers[req.full_url]
            if 300 <= code < 400:
                raise urllib.error.HTTPError(req.full_url, code, "Moved", {"Location": where}, None)
            return nullcontext(SimpleNamespace(status=code))
        return open_

    after = {"http://padspan.traks.ca/pro/": (301, "https://padspan.traks.ca/pro/"),
             "http://padspan.traks.ca/?lang=de": (301, "https://padspan.traks.ca/?lang=de"),
             "http://padspan.traks.ca/api/version.php": (200, ""), "https://padspan.traks.ca/?hl=en": (200, "")}
    assert mod.check_schemes(site(after)) is True
    # Before the redirect is live (or if Cloudflare sent no scheme): http still works, so only a warning.
    before = {**after, "http://padspan.traks.ca/pro/": (200, ""),
              "http://padspan.traks.ca/?lang=de": (302, "https://padspan.traks.ca/de/?lang=de")}
    assert mod.check_schemes(site(before)) is True
    # https sent on (a loop), or the API sent on: broken, so the deploy fails its checks.
    assert mod.check_schemes(site({**after, "https://padspan.traks.ca/?hl=en": (301, "https://padspan.traks.ca/?hl=en")})) is False
    assert mod.check_schemes(site({**after, "http://padspan.traks.ca/api/version.php": (301, "https://padspan.traks.ca/api/version.php")})) is False


# ------------------------------------------------------------- deploy order


@pytest.fixture()
def deploy(monkeypatch, b):
    mod = _load("deploy_site")
    calls: list[str] = []

    def fake_run(cmd, shell=True, input=None, capture_output=False, check=False, text=False):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="" if text else b"", stderr="" if text else b"")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod, "buy_gates", lambda server=True: [])        # no network (tests/test_catalogue.py has them)
    monkeypatch.setattr(mod, "preflight_htaccess", lambda: [])
    monkeypatch.setattr(mod, "verify_live", lambda version: True)
    monkeypatch.setattr(mod, "tell_indexnow", lambda urls, what: calls.append(f"indexnow {len(urls)}"))   # no network
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--version", "9.9.9"])
    return mod, calls


def test_the_german_page_goes_up_before_the_redirect_to_it(deploy) -> None:
    mod, calls = deploy
    mod.main()
    tees = [c for c in calls if "tee " in c]
    de = next(i for i, c in enumerate(tees) if f"tee {mod.REMOTE_DE}" in c)
    en = next(i for i, c in enumerate(tees) if f"tee {mod.REMOTE} " in c)
    ht = next(i for i, c in enumerate(tees) if f"tee {mod.REMOTE_DIR}/.htaccess" in c)
    assert de < en < ht


def test_nothing_is_uploaded_when_the_german_page_is_not_ready(deploy, monkeypatch) -> None:
    mod, calls = deploy
    real = mod._build_site_de()
    monkeypatch.setattr(real, "check", lambda *a, **k: ["no way back to English"])
    with pytest.raises(SystemExit, match="nothing was uploaded"):
        mod.main()
    assert not [c for c in calls if "tee " in c]


def _answers(mod):
    """What a correct origin answers for each language case, keyed the way origin() is called."""
    return {(path, country, cookie, lang): want for path, country, cookie, lang, want in mod.LANGUAGE_CASES}


def test_the_htaccess_is_tried_before_anything_is_uploaded(monkeypatch, b) -> None:
    mod = _load("deploy_site")
    calls: list[str] = []
    answers = _answers(mod)

    def fake_run(cmd, shell=True, input=None, capture_output=False, check=False, text=False):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="" if text else b"", stderr="" if text else b"")

    def fake_origin(path, country, cookie="", accept_language=""):
        key = (re.sub(r"^/_deploy_check_[0-9a-f]+", "", path) or "/", country, cookie, accept_language)
        return "404" if key[0] == "/missing.html" else answers[key]

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod, "buy_gates", lambda server=True: [])        # no network
    monkeypatch.setattr(mod, "origin", fake_origin)
    monkeypatch.setattr(mod, "verify_live", lambda version: True)
    monkeypatch.setattr(mod, "tell_indexnow", lambda urls, what: None)   # no network
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--version", "9.9.9"])
    mod.main()
    scratch = next(i for i, c in enumerate(calls) if "mkdir -p" in c and "_deploy_check_" in c)
    cleanup = next(i for i, c in enumerate(calls) if "rm -rf" in c and "_deploy_check_" in c)
    first_upload = next(i for i, c in enumerate(calls) if f"tee {mod.REMOTE_DE}" in c)
    assert scratch < cleanup < first_upload


def test_a_failed_htaccess_check_cleans_up_and_uploads_nothing(monkeypatch) -> None:
    mod = _load("deploy_site")
    calls: list[str] = []

    def fake_run(cmd, shell=True, input=None, capture_output=False, check=False, text=False):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="" if text else b"", stderr="" if text else b"")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod, "buy_gates", lambda server=True: [])        # no network
    monkeypatch.setattr(mod, "origin", lambda *a, **k: "500")
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--version", "9.9.9"])
    with pytest.raises(SystemExit, match="nothing was uploaded"):
        mod.main()
    assert any("rm -rf" in c and "_deploy_check_" in c for c in calls)
    assert not [c for c in calls if f"tee {mod.REMOTE_DE}" in c or f"tee {mod.REMOTE} " in c]


def test_gaps_are_reported_but_never_hold_a_deploy(b, pages) -> None:
    """English showing through on /de/ is worth fixing, not worth blocking a release for."""
    en, _, _ = pages
    cat = b.load_catalog()
    cat["raw"] = dict(cat["raw"], **{"text that is not on the page": "Text, der nicht auf der Seite steht"})
    de, rep = b.build(en, cat)
    assert b.check(en, de, rep, cat) == []
    assert any("raw" in g for g in b.gaps(rep))


def test_relative_links_are_found_however_they_are_written(b) -> None:
    assert b.relative_links('<a HREF=docs/x>a</a><img src=images/a.png><div style="background:url(images/x.png)">') == \
        ["docs/x", "images/a.png", "images/x.png"]
    assert b.relative_links('<a href="#pro">a</a><svg><use xlink:href="#icon"/></svg><p style="fill:url(#g)">') == []


def test_scripts_are_left_exactly_as_the_english_page_has_them(b) -> None:
    page = ('<html lang="en"><body><p>Some words</p>'
            '<script>var tpl = \'<img src="images/a.png">\';</script></body></html>')
    de, _ = b.build(page, _cat())
    assert '<img src="images/a.png">' in de


def test_a_rule_ends_a_paragraph_however_it_is_written(b) -> None:
    for hr in ("<hr>", "<hr/>", "<hr />"):
        page = f"<html><body><div><p>aa{hr}bb</div></body></html>"
        spans, _, loose = b.units(page)
        assert [b.norm(page[s:e]) for s, e in spans] == ["aa"]
        assert loose == ["bb"]


def test_list_items_labels_and_cells_close_the_way_a_browser_closes_them(b) -> None:
    def texts(page: str) -> list[str]:
        spans, _, _ = b.units(page)
        return sorted(b.norm(page[s:e]) for s, e in spans)

    assert texts("<html><body><ul><li><div>AA<li>BB</ul></body></html>") == ["AA", "BB"]
    assert texts("<html><body><p><label>xx<div>yy</div></label></body></html>") == ["xx", "yy"]
    assert texts("<html><body><table><tr><td><div>aa<td>bb</table></body></html>") == ["aa", "bb"]
    assert texts("<html><body><p>tt <svg><title>ss</title></svg> uu</p></body></html>") == \
        [b.norm("tt <svg><title>ss</title></svg> uu")]


def test_a_stale_drop_entry_stops_the_deploy(b, pages) -> None:
    """A drop entry guards a claim that misleads German readers; if the English page
    rewords it, someone has to read the new wording before /de/ repeats it."""
    en, _, _ = pages
    cat = b.load_catalog()
    cat["drop"] = cat["drop"] + ["<li>a claim that is no longer on the page</li>"]
    de, rep = b.build(en, cat)
    assert any("drop" in p for p in b.check(en, de, rep, cat))


def test_changed_or_new_attribute_text_is_reported(b, pages) -> None:
    en, _, _ = pages
    changed = en.replace('content="An eminently intuitive control panel', 'content="Now an eminently intuitive control panel', 1)
    _, rep = b.build(changed)
    assert any("search/share" in g for g in b.gaps(rep))
    assert b.untranslated_attrs(en, b.load_catalog()) == []


def test_the_panels_release_notes_link_skips_the_german_page() -> None:
    """The notes are English only. The panel's link and the update notification's
    (release.py's notes_url) carry ?hl=en so a visitor from Germany, Austria or
    Switzerland reaches them instead of the German page's short note about them."""
    url = "https://padspan.traks.ca/?hl=en#whatsnew"
    www = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
    assert f'export const WHATSNEW_URL = "{url}";' in (www / "views" / "editions.js").read_text(encoding="utf-8")
    assert f'|| "{url}";' in (www / "panel.js").read_text(encoding="utf-8")
    assert f'manifest["notes_url"] = "{url}"' in (_ROOT / "scripts" / "release.py").read_text(encoding="utf-8")
    assert "RewriteCond %{QUERY_STRING} !(^|&)hl=en(&|$)" in _HTACCESS.read_text(encoding="utf-8")


def test_the_english_page_makes_no_language_claim_either() -> None:
    """The panel and its setup screens are English only (the translation files are
    English copies), so neither the site nor the README may claim other languages."""
    for path in (_SITE, _ROOT / "README.md"):
        text = path.read_text(encoding="utf-8")
        for claim in ("11 Languages", "11 languages", "Multi-language", "100% Local"):
            assert claim not in text, f"{path.name} says {claim!r}"
