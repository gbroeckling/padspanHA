"""The landing page must not out-live its own claims.

`site/index.html` is padspan.traks.ca. It is in the repo precisely because the
hand-maintained copy on the colo drifted: on 2026-08-23, hours after v0.37.0
shipped, it still advertised v0.21.4 and still told buyers to enable "Show beta
versions" in HACS "until 0.22.x reaches stable" — on the page that takes their
money. It also listed three features (trackability rating, compass ring
calibration, replay timeline) that were settings keys with no implementation
anywhere in the integration.

These tests pin the parts of that failure that a machine can check: the version
claims stay stampable, the stated requirements agree with what HACS enforces,
and the three retired features do not come back. (The buy buttons are the
licence server's Buy links; tests/test_catalogue.py holds each one, and every
price the page shows, to the server's price list.) What no test can check is
whether new prose is true — that is still a human reading it before deploying.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_SITE = _ROOT / "site" / "index.html"
_HACS = _ROOT / "hacs.json"
_MANIFEST = _ROOT / "custom_components" / "padspan_ha" / "manifest.json"

pytestmark = pytest.mark.skipif(not _SITE.exists(), reason="site/index.html is not in this tree")


@pytest.fixture(scope="module")
def html() -> str:
    return _SITE.read_text(encoding="utf-8")


def test_every_version_claim_is_stampable(html: str) -> None:
    """scripts/deploy_site.py rewrites these; if the markup drifts it silently
    stops rewriting anything and the page freezes on an old version."""
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("deploy_site", _ROOT / "scripts" / "deploy_site.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)

    version = json.loads(_MANIFEST.read_text(encoding="utf-8"))["version"]
    stamped, n = mod.stamp(html, version)
    assert n >= 2, f"only {n} version claim(s) are stampable — deploy_site would leave the rest stale"
    assert mod._VER_TAG_CLAIM.findall(stamped) == [version] * n


def test_no_release_history_entry_is_stampable(html: str) -> None:
    """A dated entry in "What's new" is a statement about a PAST release. It is
    a fact, not a claim about the current version, and stamping it rewrites
    history.

    This happened. The v0.37.0 entry carried `data-latest-version` because it
    was the newest entry the day it was written; adding a v0.38.0 entry above
    it left the marker sitting on history. Every deploy then relabelled it, and
    on 2026-08-25 the live page carried "v0.38.5 · Stable · 23 August 2026"
    over the text describing v0.37.0's changes.

    `data-latest-version` belongs only on claims that mean "the current stable
    release is X" — the hero badge and the licence section's requirement line.
    """
    import re

    for block in re.findall(r'<div class="relitem">.*?</div>\s*</div>', html, re.S):
        assert "data-latest-version" not in block, (
            "a release-history entry is marked stampable, so deploy_site will rewrite its "
            "version number to whatever ships next:\n"
            f"{block[:300]}\n"
            "Release history is immutable — remove data-latest-version and write the "
            "literal version. Add a NEW entry for the new release instead.")


def test_stated_ha_requirement_matches_hacs(html: str) -> None:
    """The page promises a minimum Home Assistant version. HACS enforces one.
    If they disagree, somebody is told the wrong thing."""
    required = json.loads(_HACS.read_text(encoding="utf-8"))["homeassistant"]
    major_minor = ".".join(required.split(".")[:2])
    assert f"HA {major_minor}+" in html or f"Home Assistant {major_minor}+" in html, (
        f"hacs.json requires {required}; the page does not state {major_minor}+")


def test_bright_is_not_claimed_unreleased(html: str) -> None:
    """gbroeckling/padspanBright went public and live 2026-09-09 (BRIGHT_PUBLISH
    = True in scripts/release.py) — the page said "Not yet released" /
    "not released yet" for days after that, telling paying customers the
    standalone download did not exist when it did. Pinned so a future revert
    of BRIGHT_PUBLISH (or a copy-paste of old prose) cannot silently bring the
    stale claim back without this test catching it."""
    lowered = html.lower()
    assert "not yet released" not in lowered, "Bright is live — this claim is stale"
    assert "not released yet" not in lowered, "Bright is live — this claim is stale"
    assert "github.com/gbroeckling/padspanbright" in lowered, (
        "the live Bright repo should be linked now that it exists")


_ED = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "editions.js"
# editions.js ADDONS, one entry each: (name, words, price, on_sale_from or "", desc).
_ADDON_ROW = re.compile(r'\{ name: "(\w+)", words: "([^"]+)", price: "\$(\d+\.\d\d) CAD",(?: on_sale_from: (\w+),)?\s+'
                        r'desc: "([^"]+)" \}')


def _addon_box(html: str) -> str:
    box = html[html.index('<div class="ed" id="addons"'):]
    return box[:box.index('<div class="ed">')]


def _addon_row(box: str, name: str) -> str | None:
    """An add-on's card in the #addons box, through its own Buy link (the licence server's, for that add-on's item);
    None when it has no card there."""
    row = re.search(r'<div[^>]*data-addon="' + name + r'".*?action=buy&amp;item=padspan-addon-' + name
                    + r'&amp;from=site"[^>]*>[^<]*</a>', box, re.S)
    return row.group(0) if row else None


def test_the_add_ons_are_sold_as_the_panel_says(html: str) -> None:
    """editions.js's ADDONS (name, words, price, what it unlocks), its term and
    link, and the site's #addons box with one Buy link per add-on, say the
    same thing; Audio, Advanced map creation and Robot vacuum are at their own
    anchors; the two that went on sale on December 1 (on_sale_from) show for
    every reader since the Dec 1 tidy; and the add-ons are said to be in Pro."""
    ed = _ED.read_text(encoding="utf-8")
    table = _ADDON_ROW.findall(ed)
    # Forensics is part of Presence insights since 2026-11-26 (editions.js part_of): never sold, no row of its own.
    assert [n for n, *_ in table] == ["audio", "alarm", "wifi", "climate", "timetravel", "vacation", "looks",
                                      "insights", "maps", "lighting", "vacuum"]
    # One moment an add-on went on sale: December 1's, now past (test_the_free_basics_need_no_script).
    assert {f for _, _, _, f, _ in table} == {"", "FREE_BASICS_FROM"}
    term = re.search(r'ADDON_TERM = "(\d+) years"', ed).group(1)
    assert re.search(r'ADDONS_URL = "https://padspan\.traks\.ca/#addons"', ed)
    box = _addon_box(html)
    assert "-basics" not in box
    assert html.index('id="editions"') < html.index('id="addons"') < html.index('</section>', html.index('id="editions"'))
    assert f"covers {term} years" in box and "PadSpan Pro includes them all" in box
    for name, words, price, on_sale_from, desc in table:
        row = _addon_row(box, name)
        assert row, name
        assert "-basics" not in row, name
        # Every add-on at its own anchor (the review, 2026-11-26): its name, Full house activity's "activity".
        assert f' id="{"activity" if name == "timetravel" else name}"' in row, name
        assert f'{words.replace("&", "&amp;")} <span' in row and f"${price} CAD</span>" in row, name
        assert desc.replace("&", "&amp;") in row, name


# December 1, 2026, 00:00 Pacific (the owner, 2026-11-25): the free basics. The page switched itself at that moment
# until the Dec 1 tidy (the owner, 2026-12-01: "Site says free, no post"), which wrote the December words into the page
# for every reader, JavaScript or not, and took the switch out.
_SITE_PAGES = [_ROOT / "site" / rel for rel in ("index.html", "pro/index.html", "pro/de/index.html",
                                                "add-ons/index.html", "add-ons/de/index.html")]


def _seen(page: str) -> str:
    """A page's words as a visitor reads them: no scripts, no tags, whitespace collapsed."""
    import html as htmllib
    page = re.sub(r"<script\b.*?</script>|<!--.*?-->", "", page, flags=re.S)
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", page)))


def _periods(html: str) -> dict:
    """What a visitor sees, by period: one since the December 16 tidy (the page switched itself until then)."""
    return {"after": html}


def test_the_free_basics_need_no_script() -> None:
    """FREE_BASICS_FROM (editions.js; the backend's const.FREE_BASICS_FROM_TS, tests/test_free_basics_dec1.py) has
    passed, so every page that switched at it says the December words without JavaScript: no switch, no block
    hidden until it, no block that goes at it."""
    ed = _ED.read_text(encoding="utf-8")
    assert re.search(r'export const FREE_BASICS_FROM = "([^"]+)"', ed).group(1) == "2026-12-01T08:00:00Z"
    for path in _SITE_PAGES:
        page = path.read_text(encoding="utf-8")
        assert "-basics" not in page, path
        assert 'var from="2026-12-01T08:00:00Z"' not in page, path
    catalog = (_ROOT / "site" / "i18n" / "de.json").read_text(encoding="utf-8")
    assert "-basics" not in catalog


# Words that were true only before December 1 (light placement, the 3D house and the wall screen paid), and the
# words that replaced them.
_PAID_BASICS = ("Wall mode fits the whole house to a wall screen and dims it at night", "3D is Pro",
                "like looking into a house in The Sims, and Furnish fills the rooms.",
                "Each light sits exactly where it hangs, in its real shape and size",
                "Place each light exactly where it hangs, in metres", "Fans, locks and sensors placed the same way",
                "Placement comes with PadSpan Pro at $45 a year", "PadSpan Pro for exact placement, the 3D house and wall mode",
                "Wall mode on the Atlas page is PadSpan Pro.", "The 3D house (Pro)", "PadSpan Pro's 3D house.",
                "Live Aboard, the house in 3D, and Furnish", "Light placement, shapes, WLED, Showcase",
                "Wall mode and the Atlas as your Overview", "a PDF, a LiDAR scan or a blank floor",
                "Light placement — that is Bright Pro", "Light placement, fixture shapes and sizes",
                "It's free to run, and placement takes a key.")
_FREE_BASICS = ("It dims at night and shifts against burn-in",
                "A LiDAR scan's plan takes Pro or the Advanced map creation add-on",
                "Its real shape and size, WLED effects and Automorph, and a power team",
                "Each light and device placed exactly where it is, in metres",
                "Wall mode: the Atlas on a wall screen, sized for the room",
                "Live Aboard: the house in 3D, built from the map you already drew",
                "PadSpan Pro for Furnish, fixture shapes and the wall screen's extras",
                "Wall mode on the Atlas page is free; its night dimming and burn-in shift are PadSpan Pro.",
                "and a RoomPlan app that shares USDZ, and PadSpan Pro or the Advanced map creation add-on",
                "The sample house in Live Aboard, furnished with PadSpan Pro.",
                ", and so do Advanced map creation and Robot vacuum",
                "Furnish, people and the editor in the 3D house", "Fixture shapes, WLED, Showcase",
                "The wall screen's extras and the Atlas as your Overview",
                "Exact light and device placement, the wall screen and the 3D house", "Exact light and device placement",
                "It's free to run, placement included, and fixture shapes, WLED and Automorph take a key.",
                "30% off ($6.05 CAD) if you already own Robot vacuum",
                "30% off ($4.51 CAD) if you already own Advanced map creation")


def test_the_free_basics_read_right(html: str) -> None:
    """From December 1 the page says the free basics and sells the two new add-ons, and none of the words from
    before; Bright Pro is not sold in either."""
    pages = _periods(html)
    seen = {when: _seen(page) for when, page in pages.items()}
    for words in _PAID_BASICS:
        assert words not in seen["after"], words
    for words in _FREE_BASICS:
        assert words in seen["after"], words
    # Bright Pro and the $12 upgrade are off sale (the owner, 2026-12-05): a Pro key does what Bright Pro did, before
    # December 16 and after.
    for when, page in pages.items():
        assert "Fixture shapes, WLED and Showcase — that takes a Pro key" in seen[when], when
        assert "A PadSpan Pro key works there too, for fixture shapes and the other lighting features." in seen[when], when
        sales = _seen(page[page.index('id="lights"'):page.index('id="donate"')])
        assert "Bright Pro" not in sales and "$12" not in sales and "$35" not in sales, when
    # The lights' price line: placement free, the rest at Pro's price.
    assert "Placing each light is free. Shapes, WLED and Automorph come with a PadSpan Pro key, $49 a year" in seen["after"]
    # The two new add-ons, sold.
    for name in ("maps", "vacuum"):
        assert f'action=buy&amp;item=padspan-addon-{name}&amp;from=site"' in pages["after"], name


# What stays Pro after December 1: all the #pro box sells, after its one sentence on the free basics.
_PRO_KEEPS = ("PadSpan Pro adds Furnish, the wall screen's extras and every add-on",
              "Tags on the Atlas and in the 3D house, where PadSpan places them.",
              "The 3D editor, to draw doors, windows and doorways in the 3D house", "Furnish fills a room in one tap",
              "The view flies to what happens.",
              "The wall screen's extras: night dimming, the burn-in shift, floors in turn and Fully Kiosk motion wake.",
              "The new Atlas layout away from a wall screen", "The Atlas as your Overview, the first thing PadSpan opens.")
# The owner, 2026-12-01 ("Site says free, no post"): the site says what is free; Nov 27's "no free news" is over.
_PRO_FREE_LINE = "Placing each light, the plain wall screen and the 3D house are free for everyone."


def test_the_pro_box_says_the_free_basics_once_then_sells_only_what_stays_pro(html: str) -> None:
    """The #pro heading, its lede and its Only with Pro list: the
    lede opens with what is free, once, and everything else is what stays Pro, with no other "free" (the trial and
    the free ways into Pro are in the boxes after it)."""
    for when, page in _periods(html).items():
        box = page[page.index('<section class="wrap" id="pro">'):]
        words = _seen(box[:box.index("<h3>Also in every Pro key</h3>")])
        lede = _seen(re.search(r'<p class="lede">.*?</p>', box, re.S).group(0)).strip()
        assert lede.startswith(_PRO_FREE_LINE + " Pro is a key you enter in the same integration."), when
        assert words.count(_PRO_FREE_LINE) == 1, when
        for said in _PRO_KEEPS:
            assert said in words, (when, said)
        rest = words.replace(_PRO_FREE_LINE, "")
        assert not re.search(r"\bfree\b", rest, re.I), (when, re.search(r".{60}\bfree\b.{60}", rest, re.I | re.S))


def test_the_cross_discount_is_said_in_both_boxes_and_the_box_charges_the_public_price(html: str) -> None:
    """editions.js ADDON_CROSS: who holds one of maps and vacuum pays ADDON_CROSS_PERCENT off the other, rounded down
    to the cent ($8.65 -> $6.05, $6.45 -> $4.51), the better of that and a sale, never both. The site can't know who
    holds what, so each box says the rule and where to buy at that price (the licence card), and its own Buy link
    names no key and no price: the licence server charges it the public price (half in the sale)."""
    ed = _ED.read_text(encoding="utf-8")
    cross = dict(re.findall(r'(\w+): "(\w+)"', re.search(r"ADDON_CROSS = Object\.freeze\(\{([^}]*)\}\)", ed).group(1)))
    assert cross == {"maps": "vacuum", "vacuum": "maps"}
    pct = int(re.search(r"export const ADDON_CROSS_PERCENT = (\d+);", ed).group(1))
    assert pct == 30
    table = {name: (words, price) for name, words, price, _, _ in _ADDON_ROW.findall(ed)}
    box, got = _addon_box(html), {}
    for name, other in cross.items():
        words, price = table[name]
        got[name] = f"{round(float(price) * 100) * (100 - pct) // 100 / 100:.2f}"
        row = _addon_row(box, name)
        assert (f"{pct}% off (${got[name]} CAD) if you already own {table[other][0]}: buy it from PadSpan's licence card "
                "(Settings → Features → PadSpan licence), with the email your key was sent to. "
                "The better of this and any sale applies, never both.") in row, name
        link = row[row.rindex("<a "):]
        assert f'href="https://traks.ca/license/?action=buy&amp;item=padspan-addon-{name}&amp;from=site"' in link, name
        assert not re.search(r"\d\.\d\d|[?&;]r=", link), name
    assert got == {"maps": "6.05", "vacuum": "4.51"}


def test_the_december_lifetime_box_is_gone(html: str) -> None:
    """Pro for life ended with December 15 (editions.js PRO_PASS_FROM), and the December 16 tidy took its box, its $168
    and the year's old $45 out of the page and its German. What sells it since 2026-12-31 is its own box (#pro-life)."""
    catalog = (_ROOT / "site" / "i18n" / "de.json").read_text(encoding="utf-8")
    page = _no_history(html)
    for text in (page, catalog):
        assert "pl-price" not in text and "pl-kick" not in text and "pl-later" not in text
        assert not re.search(r"\$168|\b168 CAD|\$45\b|(?<![\d.,])45 CAD|until December 15|bis (?:zum )?15\. Dezember", text)
    assert page.count("padspan-pro-lifetime") == 1


def test_the_black_friday_bar_is_gone() -> None:
    """The owner's Black Friday bar (2026-11-27) said the launch price's last days; it went by itself at
    PRO_LIFETIME_LAUNCH_UNTIL, and the Dec 1 tidy took it out of the page, its German and the README for good.
    The add-ons' sale (until January 1) is said in their own box, not in a bar."""
    page = (_ROOT / "site" / "index.html").read_text(encoding="utf-8")
    catalog = (_ROOT / "site" / "i18n" / "de.json").read_text(encoding="utf-8")
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    for text in (page, catalog, readme):
        assert "bf-top" not in text and "bfbar" not in text and "Cyber Monday" not in text



_BRIGHT_OFF_SALE = ("padspan-bright-annual", "padspan-bright-to-pro-upgrade")


def _site_pages() -> dict[str, str]:
    """Every page under site/, and the German page built from site/index.html at deploy time."""
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("build_site_de", _ROOT / "scripts" / "build_site_de.py")
    build_site_de = module_from_spec(spec)
    spec.loader.exec_module(build_site_de)
    pages = {p.relative_to(_ROOT).as_posix(): p.read_text(encoding="utf-8") for p in (_ROOT / "site").rglob("*.html")}
    pages["/de/ (built from site/index.html)"] = build_site_de.build(pages["site/index.html"])[0]
    return pages


def test_no_site_page_sells_bright_pro_or_the_upgrade() -> None:
    """PadSpan Bright Pro (padspan-bright-annual) and the $12 Bright -> Pro upgrade (padspan-bright-to-pro-upgrade)
    are off sale (the owner, 2026-12-05: there are no Bright customers, remove it). No page under site/, nor the
    German page built from the English one at deploy time, has a Buy link or a PayPal link for any padspan-bright-*
    item, and neither item's name is anywhere in site/ or that German page, so no other buy path can carry it either."""
    pages = _site_pages()
    links = 0
    for name, page in pages.items():
        for url in re.findall(r"""https://traks\.ca/license/\?action=buy[^"'\s<>]*""", page):
            links += "item=" in url
            assert "padspan-bright" not in url.lower(), (name, url)
        for url in re.findall(r"""https?://(?:www\.)?paypal\.com/[^"'\s<>]*""", page, re.I):
            assert "padspan-bright" not in url.lower(), (name, url)
        for item in _BRIGHT_OFF_SALE:
            assert item not in page, (name, item)
    assert links >= 30, "the pages' Buy links were not found: this test would pass on nothing"
    for path in (_ROOT / "site").rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            for item in _BRIGHT_OFF_SALE:
                assert item.encode() not in data, (path.relative_to(_ROOT).as_posix(), item)


def test_no_page_says_bright_pro_is_still_sold() -> None:
    """The manual's editions table said PadSpan Bright Pro was "Sold until December 15, 2026" ("Verkauft bis zum
    15. Dezember 2026") after it went off sale on 2026-12-05. No line of a site page, the German landing page or
    docs/manual (which the manual's pages are built from) that names Bright Pro says it is sold until a date."""
    texts = _site_pages()
    texts.update({p.relative_to(_ROOT).as_posix(): p.read_text(encoding="utf-8")
                  for p in (_ROOT / "docs" / "manual").rglob("*.md")})
    for name, text in texts.items():
        for line in text.splitlines():
            if re.search(r"Bright[ -]Pro", line):
                assert not re.search(r"sold until|verkauft bis", line, re.I), (name, line[:300])


def test_bright_pro_is_named_only_where_a_key_holder_reads_it() -> None:
    """Bright Pro is off sale (2026-12-05), so a page that offers a feature names only what can be bought:
    showcase-themes.html said Showcase came "with PadSpan Pro or Bright Pro". The manual and the add-ons pages
    still say what a Bright Pro key keeps, for whoever holds one, and the landing page's release notes stay."""
    for name, page in _site_pages().items():
        if name.startswith(("site/manual/", "site/add-ons/")):
            continue
        cut = page.find('<section class="wrap" id="whatsnew">')
        assert not re.search(r"Bright[ -]Pro", page if cut < 0 else page[:cut]), name


def test_retired_features_do_not_come_back(html: str) -> None:
    """These three were advertised for months and never existed: settings keys
    read by nothing outside the settings screen itself. tests/test_telemetry.py
    keeps them out of the usage report; this keeps them off the storefront."""
    for claim in ("trackability rating", "compass ring", "replay timeline"):
        assert claim not in html.lower(), (
            f"the page advertises {claim!r}, which has no implementation. "
            "If it has since been built, delete this assertion in the same commit.")


def test_the_release_history_covers_the_newest_release(html: str) -> None:
    """The page carries a "What's new" history. A release that ships without an
    entry there leaves the storefront describing older software than the one
    people are being offered — the same drift that left v0.21.4 on the page for
    weeks, just in a section a version stamp cannot fix.

    CHANGELOG.md is the source: its top entry is the newest release, and
    release.py stages both files, so they move together or this fails.
    """
    import re

    changelog = (_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(r"^## (\d+\.\d+)\.\d+", changelog, re.M)
    assert m, "could not read the newest version from CHANGELOG.md"
    newest_minor = m.group(1)          # e.g. "0.38"

    listed = re.findall(r'class="relver"[^>]*>v?(\d+\.\d+)', html)
    assert newest_minor in listed, (
        f"CHANGELOG's newest release is {newest_minor}.x but the site's release history "
        f"only lists {sorted(set(listed), reverse=True)}. Add an entry to the What's new "
        "section, or the page describes older software than people are offered.")


def _bracket_extract(src: str, needle: str) -> str:
    """The full text of the array literal `needle` opens (e.g. "const X = ["),
    from its `[` to the matching `]` — string-aware, so a `[`/`]` inside a
    prose field (a title, a help sentence) never miscounts the depth."""
    start = src.index(needle)
    i = src.index("[", start)
    depth = 0
    in_str = None
    esc = False
    for j in range(i, len(src)):
        c = src[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == in_str:
                in_str = None
            continue
        if c in ('"', "'", "`"):
            in_str = c
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError(f"unbalanced brackets reading {needle!r}")


def _real_menu_count() -> int:
    """panel.js's own MENU array — the actual sidebar tab list — not a
    number carried by hand in prose. Week-review finding, 2026-09-19: the
    README/site count was bumped by +1 per new tab (24 -> 25 -> 26) without
    ever being checked against MENU, which only ever had 22 entries — the
    increments were applied to a baseline that was already wrong."""
    panel = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "panel.js").read_text(encoding="utf-8")
    block = _bracket_extract(panel, "const MENU = [")
    import re
    # Setup (2026-11-13, owner's D4) is listed only until the house is set up, and was a view before it was listed:
    # it is not one more dedicated view. Energy (2026-11-26) is an add-on's view, listed only while a house has it on and
    # not yet sold: not one more for everyone either.
    return len([i for i in re.findall(r'^\s*\["([a-z0-9_]+)",', block, re.M) if i not in ("setup", "energy")])


def _real_walkthrough_count() -> int:
    """training.js's own WALKTHROUGHS array."""
    training = (_ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views" / "training.js").read_text(encoding="utf-8")
    block = _bracket_extract(training, "const WALKTHROUGHS = [")
    import re
    return len(re.findall(r'^\s{4}id:\s*"', block, re.M))


def test_the_view_count_agrees_with_the_readme_and_with_panels_real_menu(html: str) -> None:
    """The site, the README and the repo description all quote a number of
    "dedicated views". They said 22 while panel.js listed 24, and nobody could
    say where 22 came from — then drifted again (24 -> 25 -> 26, one +1 per
    new tab, never checked against MENU) while MENU stayed at 22 the whole
    time. Every occurrence — the hero line, the bullet, the og:description's
    bare "N views" phrasing, and the comparison table's number cell — must
    now agree with MENU itself, not just with each other."""
    import re

    real = _real_menu_count()
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    readme_nums = {int(n) for n in re.findall(r"\*\*(\d+) dedicated views\*\*", readme)}
    readme_nums |= {int(n) for n in re.findall(r"\|\s*Dedicated UI views\s*\|\s*(\d+)\s*\|", readme)}
    assert readme_nums, "the README no longer states a view count"
    assert readme_nums == {real}, f"README states {sorted(readme_nums)} dedicated views; panel.js's MENU has {real}"

    site_nums = {int(n) for n in re.findall(r"(\d+)\s+(?:dedicated\s+)?views\b", html)}
    site_nums |= {int(n) for n in re.findall(r'Dedicated UI views</td><td class="num">(\d+)</td>', html)}
    assert site_nums, "the site no longer states a view count"
    assert site_nums == {real}, f"site/index.html states {sorted(site_nums)} views; panel.js's MENU has {real}"


def test_the_walkthrough_count_agrees_across_readme_and_site_and_trainings_real_array(html: str) -> None:
    """Same failure shape as the view count, found in the same review:
    commit 06787ce4 fixed README's marketing bullet and one comparison-table
    reference from 14 to 16, but missed a THIRD README instance and never
    touched site/index.html at all — every one of its 4 occurrences still
    said 14. training.js's WALKTHROUGHS array is the one source of truth."""
    import re

    real = _real_walkthrough_count()
    readme = (_ROOT / "README.md").read_text(encoding="utf-8")
    readme_nums = {int(n) for n in re.findall(r"(\d+)\s+(?:animated\s+)?walkthroughs\b", readme)}
    assert readme_nums, "the README no longer states a walkthrough count"
    assert readme_nums == {real}, f"README states {sorted(readme_nums)} walkthroughs; training.js's WALKTHROUGHS has {real}"

    site_nums = {int(n) for n in re.findall(r"(\d+)\s+(?:animated\s+)?walkthroughs\b", html)}
    assert site_nums, "the site no longer states a walkthrough count"
    assert site_nums == {real}, f"site/index.html states {sorted(site_nums)} walkthroughs; training.js's WALKTHROUGHS has {real}"


def test_the_paid_and_lighting_products_are_explained(html: str) -> None:
    """The software tells users that light placement 'needs PadSpan Bright Pro or
    PadSpan Pro'. Before 2026-08-23 there was nowhere to find out what that
    meant. The page must keep answering it."""
    for anchor in ('id="pro"', 'id="lights"', 'id="editions"', 'id="whatsnew"'):
        assert anchor in html, f"{anchor} section is missing"
    assert "Bright" in html, "the editions section no longer mentions PadSpan Bright"
    low = html.lower()
    assert "light placement" in low, "the page no longer says what unlocks light placement"


def test_a_button_styled_as_a_link_keeps_the_links_look(html: str) -> None:
    """Design pass 2026-09-28: `.btn` was written for links. On a <button> the browser's own grey fill and font showed
    through. The page's buy buttons are links now (tests/test_catalogue.py holds their look), so today the loop below
    finds none: the two style rules stay, and it guards any <button class="btn"> a later change adds."""
    css = html[:html.index("</style>")]
    assert re.search(r"\.btn\{[^}]*font-family:inherit", css), "a <button class=btn> keeps the browser font"
    assert re.search(r"\.btn\.ghost\{[^}]*background:transparent", css), "a <button class='btn ghost'> is filled grey"
    for b in re.findall(r"<button\b[^>]*>", html):
        if "btn" not in b:
            continue
        cls = re.search(r'class="([^"]*)"', b).group(1).split()
        assert "primary" in cls or "ghost" in cls, f"a .btn button with no look of its own: {b}"
        if "ghost" in cls:
            assert "border:0" not in b, f"a ghost button with its border taken off: {b}"


def test_the_pro_list_has_one_marker_per_line(html: str) -> None:
    """The numbered circles (.steps) and a disc bullet on every line of
    "What Pro unlocks today"."""
    pro = html[html.index('id="pro"'):]
    pro = pro[:pro.index("</section>")]
    assert not re.search(r'class="steps"[^>]*list-style', pro)


def test_hero_images_reserve_their_height(html: str) -> None:
    """A lazy hero image with no size grew ~800 px while the smooth jump to
    #pro passed it, so every Buy link from the app landed a screen below its
    target. Width and height reserve the box before the image loads."""
    for img in re.findall(r'<img class="heroimg"[^>]*>', html):
        assert re.search(r'width="\d+" height="\d+"', img), img
    assert re.search(r"\.heroimg\{[^}]*height:auto", html)


def test_nothing_makes_the_page_wider_than_a_phone(html: str) -> None:
    """Design pass leftover, 2026-09-28: on a 390px phone the page was 438px
    wide — `script.garage_door_truck` in the release notes could not break —
    so it scrolled sideways, and a jump to #pro landed 104px off. A code name
    breaks anywhere; every table scrolls inside its own box."""
    css = html[:html.index("</style>")]
    assert re.search(r"(?:^|\n)code\{[^}]*overflow-wrap:anywhere", css), "a long code name widens the page"
    assert re.search(r"\.tablewrap\{[^}]*overflow-x:auto", css)
    body = html[html.index("<body"):]
    assert body.count("<table") == body.count('<div class="tablewrap">\n  <table>'), \
        "a table outside a .tablewrap box widens the page on a phone"


def test_anchors_land_below_the_sticky_nav(html: str) -> None:
    """Every Buy link in the app lands on #pro. The nav is sticky — one row,
    two on a phone — and sat over the section's first lines."""
    css = html[:html.index("</style>")]
    assert re.search(r"(?:^|\n)section\[id\]\{scroll-margin-top:\d+px\}", css), "desktop"
    phone = re.search(r"@media\(max-width:640px\)\{[^\n]*section\[id\]\{scroll-margin-top:(\d+)px\}", css)
    assert phone and int(phone.group(1)) >= 80, "a phone's two-row nav covers the section heading"


def test_the_black_friday_half_price_is_the_panels_before_during_and_after(html: str) -> None:
    """Every add-on on sale is HALF price, rounded down to the cent, from ADDON_HALF_FROM until ADDON_HALF_UNTIL
    (editions.js; the owner, 2026-11-25). The site's #addons box switches its shown price at the same two moments by
    itself (the visitor's clock; each Buy link is charged by the licence server's own), and says
    "Black Friday prices on every add-on until January 1" while it runs (the owner, 2026-11-27: a later price, never
    a "normally"). The panel's addonPrice is run before, during and after the sale and the page's normal and half
    prices must be its answers. An add-on that goes on sale during it (on_sale_from, December 1)
    is half off from that moment, which is when its box shows (the free-basics switch)."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    views = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www" / "padspan-ha" / "views"
    ed = (views / "editions.js").read_text(encoding="utf-8")
    start = re.search(r'ADDON_HALF_FROM = "([^"]+)"', ed).group(1)
    until = re.search(r'ADDON_HALF_UNTIL = "([^"]+)"', ed).group(1)
    assert (start, until) == ("2026-11-27T08:00:00Z", "2027-01-02T08:00:00Z")
    box = html[html.index('<div class="ed" id="addons"'):]
    box = box[:box.index('<div class="ed">')]
    assert f'data-half-from="{start}" data-half-until="{until}"' in box, "the site switches at other moments than the panel"
    assert "Black Friday prices on every add-on until January 1." in box
    assert "data-half-amount" not in html, "no form amount is left to switch: a Buy link carries no price"
    assert 'n<Date.parse(b.getAttribute("data-half-from"))||n>=Date.parse(b.getAttribute("data-half-until"))' in box
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    run = ("const E = await import(" + json.dumps((views / "editions.js").as_uri()) + ");"
           "const at = {before: Date.parse('2026-11-27T07:59:59Z'), first: Date.parse('2026-11-27T08:00:00Z'),"
           " unsold: Date.parse(E.FREE_BASICS_FROM) - 1000, sold: Date.parse(E.FREE_BASICS_FROM),"
           " last: Date.parse('2027-01-02T07:59:59Z'), after: Date.parse('2027-01-02T08:00:00Z')};"
           "const out = {}; for (const [k, t] of Object.entries(at)) out[k] = Object.fromEntries(E.ADDONS.map(a => [a.name, E.addonPrice(a.name, t)]));"
           "out.from = Object.fromEntries(E.ADDONS.map(a => [a.name, a.on_sale_from || ''])); out.basics = E.FREE_BASICS_FROM;"
           "console.log(JSON.stringify(out));")
    r = subprocess.run([node, "--input-type=module", "-e", run], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert start < got["basics"] < until, "maps and vacuum go on sale during the sale"
    assert got["before"] == got["after"] and got["sold"] == got["last"]
    for name, price in got["before"].items():
        row = _addon_row(box, name)
        if name == "c4local":
            # A specialty, in its own box (#specialty), never half off.
            assert row is None and got["first"][name] == got["last"][name] == price, "no box among the add-ons, and never half off"
            continue
        if name == "forensics":
            # Part of Presence insights since 2026-11-26 (editions.js part_of): no box, never sold on its own.
            assert row is None, "Forensics has no box of its own"
            continue
        if name == "energy":
            # Energy (2026-11-26): not on sale until the owner publishes it (editions.js on_sale: false): no box, and
            # never half off while it isn't sold.
            assert row is None and got["first"][name] == got["last"][name] == price, "Energy has no box yet"
            continue
        assert row, name
        # Half off from the sale's start; one not sold yet is never half off until it is (its box shows then).
        assert got["from"][name] in ("", got["basics"]), name
        assert got["first"][name] == got["unsold"][name] == (got["last"][name] if not got["from"][name] else price), name
        normal, sale = price[1:-4], got["last"][name][1:-4]
        assert float(sale) == int(round(float(normal) * 100) // 2) / 100, (name, normal, sale)
        assert f'data-addon-price="normal" style="color:var(--mut);font-weight:600">${normal} CAD</span>' in row, name
        assert f'data-addon-price="half" style="display:none;color:var(--acc2);font-weight:800">${sale} CAD</span>' in row, name
        assert f"Black Friday price until January 1 (then ${normal})" in row, name


def test_the_add_ons_version_note_holds_on_stable_day_and_after(html: str) -> None:
    """The #addons box says what add-ons need in words true on the stable's day and after it: no beta channel, no
    version to go stale, never "Show beta versions" (scripts/deploy_site.py stops a deploy on it); the German page
    says the same (site/i18n/de.json)."""
    box = _addon_box(html)
    assert "Add-ons need the latest PadSpan." in box
    assert not re.search(r"\bbeta\b|Show beta versions|0\.38\.\d+", box, re.I), "a beta or a version in the add-ons box"
    units = json.loads((_ROOT / "site" / "i18n" / "de.json").read_text(encoding="utf-8"))["units"]
    de = [u["de"] for u in units if u.get("en") == "Add-ons need the latest PadSpan."]
    assert de == ["Add-ons brauchen das neueste PadSpan."], de
    assert not any("0.38.300 oder neuer" in str(u.get("de")) for u in units)


def test_the_specialty_is_sold_as_the_panel_says_and_shown_only_while_on_sale(html: str) -> None:
    """OS 2 Local for Control4 (editions.js ADDONS c4local, the owner, 2026-11-25): its own Specialty box in #editions,
    apart from the add-ons; $26 CAD once, for life, PadSpan Pro includes it, never in the Black Friday sale; who it is
    for, said as facts; the trademark line; a Buy link like the add-ons'. The whole box is hidden exactly while
    editions.js says it is not on sale (on_sale: false), and its on_sale_from date is the box's, so the page shows it at
    the same moment as the panel offers it."""
    from pathlib import Path
    ed = (Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha" / "www"
          / "padspan-ha" / "views" / "editions.js").read_text(encoding="utf-8")
    m = re.search(r'\{ name: "c4local", words: "OS 2 Local for Control4", price: "\$(\d+) CAD", on_sale: (true|false), '
                  r'on_sale_from: "([^"]*)", category: "specialty",\s+lifetime: true, url: "https://padspan\.traks\.ca/#c4local"', ed)
    assert m, "editions.js's c4local entry"
    price, on_sale, sale_from = m.group(1), m.group(2) == "true", m.group(3)
    assert price == "26"
    start = html.index('<div class="ed" id="specialty"')
    box = html[start:html.index('<div class="ed">', start)]
    ed_start = html.index('id="editions"')
    assert ed_start < html.index('id="addons"') < start < html.index("</section>", ed_start), "in #editions, after the add-ons"
    assert max(m.start() for m in re.finditer(r'data-addon="', html)) < start, "apart from the add-ons' own boxes"
    head = box[:box.index(">")]
    assert f'data-on-sale-from="{sale_from}"' in head
    assert ("display:none" in head) == (not on_sale), "hidden exactly while it is not on sale"
    assert "<h3>Specialty</h3>" in box and ' id="c4local"' in box
    assert f'OS 2 Local for Control4 <span style="color:var(--mut);font-weight:600">${price} CAD</span>' in box
    assert "Once. PadSpan Pro includes it." in box
    # The owner, 2026-12-05: lifetime is named only in a lifetime sale, so this one-payment add-on never says "for life".
    assert not re.search(r"for life|lebenslang", box, re.I)
    assert "Cloud services for Control4 OS 2 ended on November 1, 2026" in box
    assert "Home Assistant's built-in Control4 integration logs in through that cloud" in box
    assert "Control4 is a trademark of its owner; not affiliated with Control4, Snap One or Resideo." in box
    assert box.count('href="https://traks.ca/license/?action=buy&amp;item=padspan-addon-c4local&amp;from=site"') == 1
    # Never halved: no sale price, and the sale's script only touches the #addons box.
    assert "data-half" not in box and "data-addon-price" not in box
    assert 'var b=document.getElementById("addons")' in html
    # The date, when there is one, shows it by itself (the visitor's clock, as the sale does).
    assert 'var f=b.getAttribute("data-on-sale-from");' in box and 'if(f&&Date.now()>=Date.parse(f))b.style.display="";' in box


_SALES_PAGES = [_ROOT / "site" / f / lang / "index.html" for f in ("add-ons", "pro") for lang in ("", "de")]


def test_each_add_on_has_one_buy_place_and_the_pages_about_them_link_to_it(html: str) -> None:
    """The home page sells each add-on through exactly one Buy link (#addons, the specialty in #specialty); no other
    page on the site carries one, so a price is shown in one place (pinned above, before, during and after the sale and
    before and after December 1). /add-ons/ and /pro/, in English and German, describe the add-ons and send every
    "Price and buy" to an anchor that is on the home page (the German page is built from it, ids and all)."""
    names = [row[0] for row in _ADDON_ROW.findall(_ED.read_text(encoding="utf-8"))] + ["c4local"]
    assert len(names) == len(set(names)) == 12, names
    for name in names:
        assert html.count(f'action=buy&amp;item=padspan-addon-{name}&amp;from=site"') == 1, name
    ids = set(re.findall(r'\sid="([^"]+)"', html))
    for page in sorted((_ROOT / "site").rglob("*.html")):
        if page == _SITE or "demo" in page.relative_to(_ROOT / "site").parts:
            continue
        assert "padspan-addon-" not in page.read_text(encoding="utf-8"), page
    for page in _SALES_PAGES:
        text = page.read_text(encoding="utf-8")
        for anchor in re.findall(r'href="(?:https://padspan\.traks\.ca)?/(?:de/)?#([\w-]+)"', text):
            assert anchor in ids, (page.relative_to(_ROOT), anchor)
    # The add-ons' own anchors: Audio and Full house activity (the timetravel add-on, the owner's name for it),
    # and the two that go on sale on December 1.
    for anchor, name in [(("activity" if n == "timetravel" else n), n) for n in names if n != "c4local"]:
        assert re.search(rf'<div id="{anchor}" data-addon="{name}"', html), anchor


def test_every_link_padspan_makes_to_the_site_lands_on_an_anchor(html: str) -> None:
    """The panel's and the backend's links to padspan.traks.ca/#x (editions.js ADDONS_URL, BUY_URL and the specialty's
    url, the refusals in the backend, the release's notes) and the docs' links to /add-ons/#x each land on an id that
    is there: a dead anchor drops the reader at the top of a long page."""
    ids = set(re.findall(r'\sid="([^"]+)"', html))
    found: dict[str, set[str]] = {}
    sources = [*(_ROOT / "custom_components" / "padspan_ha").rglob("*.js"),
               *(_ROOT / "custom_components" / "padspan_ha").rglob("*.py"), _ROOT / "scripts" / "release.py"]
    for src in sources:
        for anchor in re.findall(r'padspan\.traks\.ca/?(?:\?[^#"\'`\s]*)?#([\w-]+)', src.read_text(encoding="utf-8")):
            found.setdefault(anchor, set()).add(src.name)
    assert {"addons", "c4local", "pro"} <= set(found), found
    for anchor, where in found.items():
        assert anchor in ids, (anchor, sorted(where))
    addon_ids = set(re.findall(r'\sid="([^"]+)"', (_ROOT / "site" / "add-ons" / "index.html").read_text(encoding="utf-8")))
    addon_ids_de = set(re.findall(r'\sid="([^"]+)"',
                                  (_ROOT / "site" / "add-ons" / "de" / "index.html").read_text(encoding="utf-8")))
    assert addon_ids == addon_ids_de, addon_ids ^ addon_ids_de
    for doc in [_ROOT / "README.md", *(_ROOT / "docs").rglob("*.md")]:
        for anchor in re.findall(r'padspan\.traks\.ca/add-ons/(?:de/)?#([\w-]+)', doc.read_text(encoding="utf-8")):
            assert anchor in addon_ids, (doc.relative_to(_ROOT), anchor)


# --------------------------------------------------------------------- Pro for life, for good (2026-12-31)
# The owner, 2026-12-31: "Ok, do the $235 lifetime, show it everywhere". PadSpan Pro for life at $235 CAD, once, with no
# end date, as a third box (#pro-life) after the year and the two-year pass (#pro-pass), on the home page and /pro/ (and
# their German), in the page for every reader with no script; a news line (#pro-life-news) above the boxes says it is
# on sale again. Its Buy link is the one item padspan-pro-lifetime, which the licence server sells at the price of its
# standing window (tests/test_catalogue.py holds the box's price to the list at every date). F28 took Boxing Day's box
# (#pro-life-day), the line telling it ahead (#pro-life-ahead), their switch and the two-year box's no-lifetime sentence
# out of every page. The add-ons' Boxing Week, from December 26 until their sale ends, is the add-ons' own and stays.
_WEEK_FROM = "2026-12-26T08:00:00Z"
# Each price with about what it is in euros and US dollars after it (tests/test_site_price_about.py holds the rates).
_LIFE_BOX = {"en": ("PadSpan Pro for life", "$235 CAD (about €152 / US$163), once",
                    "PadSpan Pro for good, paid once. Every add-on and the iPhone app (out in January) are included, and "
                    "every new PadSpan feature as it comes. Already have a PadSpan key? Pay with the same email and that key "
                    "becomes lifetime.", "Buy PadSpan Pro for life with PayPal"),
             "de": ("PadSpan Pro auf Lebenszeit", "235 CAD (etwa 152 € / 163 US$), einmalig",
                    "PadSpan Pro für immer, einmal bezahlt. Jedes Add-on und die iPhone-App (ab Januar) sind enthalten, dazu "
                    "jede neue PadSpan-Funktion, sobald sie kommt. Du hast schon einen PadSpan-Schlüssel? Bezahl mit "
                    "derselben E-Mail-Adresse, dann gilt dieser Schlüssel lebenslang.",
                    "PadSpan Pro auf Lebenszeit mit PayPal kaufen")}
_LIFE_NEWS = {"en": "Pro for life is on sale again, at $235 CAD (about €152 / US$163), once.",
              "de": "PadSpan Pro auf Lebenszeit gibt es wieder, für 235 CAD (etwa 152 € / 163 US$), einmalig."}
# What Boxing Day's box and lines said: on no page any more.
_BOXING_GONE = {"en": ("Pro for life, one day only", "Boxing Day only", "Lifetime keys are no longer sold"),
                "de": ("nur an einem Tag", "nur am 26. Dezember", "Lebenszeit-Schlüssel werden nicht mehr verkauft")}
# PadSpan for iPhone's own price, the App Store's (the owner, 2026-12-31: "Iphone app, $18, or in pro"), marked on
# each page that says it so the licence server's list isn't held to it (tests/test_catalogue.py).
_APP_PRICE = {"en": "$18 CAD", "de": "18 CAD"}
_WEEK = {"en": "Boxing Week: every add-on is half off until January 1.",
         "de": "Zwischen den Jahren: jedes Add-on zum halben Preis bis 1. Januar."}
_BLACK_FRIDAY = {"en": "Black Friday prices on every add-on until January 1.",
                 "de": "Black-Friday-Preise für jedes Add-on bis 1. Januar."}


def _week_row(lang: str, normal: str, sale: str = "week") -> str:
    """An add-on's line under its sale price: "Boxing Week price until January 1 (then $6.45)"."""
    if lang == "en":
        return f"{'Boxing Week' if sale == 'week' else 'Black Friday'} price until January 1 (then ${normal})"
    return (f"{'Zwischen-den-Jahren' if sale == 'week' else 'Black-Friday'}-Preis bis 1. Januar "
            f"(danach {normal.replace('.', ',')} CAD)")


def _element(page: str, start: str) -> str:
    """The element whose start tag begins with `start`, through its own end tag."""
    at = page.index(start)
    name = re.match(r"<([a-zA-Z][a-zA-Z0-9]*)", start).group(1)
    depth = 0
    for m in re.finditer(rf"<(/?){name}\b[^>]*>", page[at:]):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return page[at:at + m.end()]
    raise AssertionError(f"{start} never ends")


def _no_history(page: str) -> str:
    """The page without its release history (#whatsnew), which quotes old sale lines as they were."""
    start = '<section class="wrap" id="whatsnew"'
    return page.replace(_element(page, start), "") if start in page else page


def _life_box(page: str) -> str:
    return _element(page, '<div id="pro-life"')


@pytest.fixture(scope="module")
def life_pages(html: str) -> dict:
    """Every page that sells Pro: the home page, the German one built from it the way deploy_site.py builds it, and
    /pro/ in both languages."""
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("build_site_de", _ROOT / "scripts" / "build_site_de.py")
    b = module_from_spec(spec)
    spec.loader.exec_module(b)
    pro = {lang: (_ROOT / "site" / "pro" / sub / "index.html").read_text(encoding="utf-8") for lang, sub in (("en", ""), ("de", "de"))}
    pages = {("home", "en"): html, ("home", "de"): b.build(html)[0], ("pro", "en"): pro["en"], ("pro", "de"): pro["de"]}
    assert all('id="pro-lifetime"' not in v for v in pages.values())
    return pages


def _addon_pages(life_pages: dict) -> dict:
    """Every page that says the add-on sale: the home page (and its German), and /add-ons/ in both languages."""
    out = {k: v for k, v in life_pages.items() if k[0] == "home"}
    for lang, sub in (("en", ""), ("de", "de")):
        out[("add-ons", lang)] = (_ROOT / "site" / "add-ons" / sub / "index.html").read_text(encoding="utf-8")
    return out


def _flat(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def test_pro_for_life_is_the_third_box_at_its_price_on_every_page_that_sells_pro(life_pages: dict) -> None:
    """$235 CAD once, in the box's words, after the two-year box, with the one lifetime Buy link (lang=de on a German
    page); in the page for every reader, the same box on the home page and /pro/, and its price the licence server's
    standing window's (the list's window with no end)."""
    import json
    cat = json.loads((_ROOT / "tests" / "fixtures" / "catalogue.json").read_text(encoding="utf-8"))["catalogue"]["items"]
    [standing] = [w for w in cat["padspan-pro-lifetime"]["windows"] if w["from"] and w["until"] is None]
    boxes = {}
    for (where, lang), page in life_pages.items():
        assert page.count('id="pro-life"') == 1, (where, lang)
        box = _life_box(page)
        boxes[(where, lang)] = box
        assert "display:none" not in box[:box.index(">")] and "data-life" not in box, (where, lang)
        inner = box[box.index(">") + 1:box.rindex("</div>")]
        said = [_flat(_seen(m[1])) for m in re.findall(r"<(div|p|a)\b[^>]*>(.*?)</\1>", inner, re.S)]
        assert said == list(_LIFE_BOX[lang]), (where, lang, said)
        assert said[1].startswith(f"${standing['cad']} CAD" if lang == "en" else f"{standing['cad']} CAD"), (where, lang)
        assert re.findall(r'<a class="btn primary" href="([^"]+)" rel="nofollow"', box) == [
            "https://traks.ca/license/?action=buy&amp;item=padspan-pro-lifetime&amp;from=site" + ("&amp;lang=de" if lang == "de" else "")]
        assert "<form" not in box and "<input" not in box, (where, lang)
        # The third choice: after the year's Buy link and the two-year box.
        assert page.index("item=padspan-pro-annual") < page.index('id="pro-pass"') < page.index('id="pro-life"'), (where, lang)
    for lang in ("en", "de"):
        assert _flat(boxes[("pro", lang)]) == _flat(boxes[("home", lang)]), lang


def test_the_news_line_says_it_once_above_the_boxes(life_pages: dict) -> None:
    for (where, lang), page in life_pages.items():
        line = _element(page, '<p id="pro-life-news"')
        assert page.count('id="pro-life-news"') == 1 and "display:none" not in line, (where, lang)
        assert _flat(_seen(line)) == _LIFE_NEWS[lang], (where, lang)
        assert page.index(line) < page.index("item=padspan-pro-annual") < page.index('id="pro-life"'), (where, lang)


def test_the_editions_card_names_all_three_prices(life_pages: dict) -> None:
    """The home page's Editions card, where /add-ons/ sends readers to see the prices side by side, names the year,
    the two-year pass and Pro for life, in both languages; and the free-year offers that ended with December 31 are
    gone from the page itself, for readers with no script too."""
    words = {"en": ("$49", "$85 CAD", "for two years", "$235 CAD", "for life"),
             "de": ("49 <small", "85 CAD", "für zwei Jahre", "235 CAD", "auf Lebenszeit")}
    for lang, want in words.items():
        page = life_pages[("home", lang)]
        i = page.index('id="editions"')
        card = page[i:page.index("</ul>", i)]
        for w in want:
            assert w in card, (lang, w)
        assert "data-offer-until" not in page, lang


def test_no_page_keeps_an_offer_that_ended():
    """/creators/ kept the two free-year offers that ended with December 31, hidden only by a script, so a reader
    with no script still saw them (as the home page did until 90ddb0239). No page keeps an offer with an end date."""
    pages = sorted(pathlib.Path(__file__).resolve().parents[1].joinpath("site").rglob("*.html"))
    assert len(pages) > 20
    for page in pages:
        assert "data-offer-until" not in page.read_text(encoding="utf-8"), page


def test_boxing_day_is_gone_from_every_page_that_sold_it(life_pages: dict) -> None:
    """F28: its box, the line telling it ahead, its switch, the two-year box's no-lifetime sentence and its $99."""
    for (where, lang), page in life_pages.items():
        for gone in ("pro-life-day", "pro-life-ahead", "data-life-from", "data-life-until", "data-ahead-from", "data-life-hide",
                     'getElementById("pro-life-day")'):
            assert gone not in page, (where, lang, gone)
        words = _seen(_no_history(page))
        for gone in _BOXING_GONE[lang]:
            assert gone not in words, (where, lang, gone)
        assert not re.search(r"(?<![\d.,])\$?99(?:[.,]00)? CAD", words), (where, lang)
        # No structured data for a day that is over.
        for ld in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S):
            assert '"99' not in ld and "2026-12-26" not in ld, (where, lang)


def test_the_iphone_apps_price_is_marked_as_the_app_stores(life_pages: dict) -> None:
    """PadSpan for iPhone, included with Pro or $18 CAD on its own (the owner, 2026-12-31): each page that says the
    price marks it data-app-store, in the page's own way of writing an amount, and says nothing else in it; /creators/
    too."""
    creators = (_ROOT / "site" / "creators" / "index.html").read_text(encoding="utf-8")
    for (where, lang), page in [*life_pages.items(), (("creators", "en"), creators)]:
        marked = re.findall(r"<span data-app-store>(.*?)</span>", page)
        assert marked == [_APP_PRICE[lang]], (where, lang, marked)


@pytest.mark.parametrize("lang", ["en", "de"])
def test_pro_has_the_lidar_room_build_and_the_iphone_app(lang: str) -> None:
    """The owner, 2026-12-31: the LiDAR room build and PadSpan for iPhone, out in January, on /pro/, the scan between the
    3D house and Furnish, the app the last section before the add-ons; and the hero says the scan."""
    page = (_ROOT / "site" / "pro" / ("de" if lang == "de" else "") / "index.html").read_text(encoding="utf-8")
    heads = {"en": ("Scan a room with an iPhone Pro, and PadSpan builds it", "PadSpan for iPhone comes out in January",
                    "builds your rooms from an iPhone or iPad Pro LiDAR scan"),
             "de": ("Scanne einen Raum mit einem iPhone Pro, und PadSpan baut ihn", "PadSpan für iPhone erscheint im Januar",
                    "baut deine Räume aus dem LiDAR-Scan eines iPhone oder iPad Pro")}[lang]
    assert f'<h3 id="lidar">{heads[0]}</h3>' in page and f'<h3 id="iphone">{heads[1]}</h3>' in page
    assert page.index('id="live-aboard"') < page.index('id="lidar"') < page.index('id="furnish"')
    assert page.index('id="people"') < page.index('id="iphone"') < page.index('<h2 id="addons"')
    assert heads[2] in _element(page, '<p class="lead"')
    assert "puts your people in it" not in page and "stellt deine Leute hinein" not in page


def test_boxing_week_is_the_add_on_sale_from_december_26_on_every_page_that_says_it(life_pages: dict) -> None:
    """From December 26 until the sale ends (data-half-until), every "Black Friday" line of the add-on sale has its
    Boxing Week twin (the owner's words of 2026-11-26), hidden in the page; the #addons switch shows one or the other
    by data-week-from. The same prices and the same last day."""
    ed = _ED.read_text(encoding="utf-8")
    until = re.search(r'ADDON_HALF_UNTIL = "([^"]+)"', ed).group(1)
    prices = {name: price for name, _, price, _, _ in _ADDON_ROW.findall(ed)}
    for (where, lang), page in _addon_pages(life_pages).items():
        page = _no_history(page)
        box = re.search(r'<(?:div class="ed"|main) id="addons" [^>]*>', page).group(0)
        assert f'data-half-until="{until}" data-week-from="{_WEEK_FROM}"' in box, (where, lang)
        assert _WEEK_FROM < until
        body = page[page.index("<body"):]
        assert body.count(_WEEK[lang]) == body.count(_BLACK_FRIDAY[lang]) == 1, (where, lang)
        for normal in set(prices.values()):
            bf, week = _week_row(lang, normal, "bf"), _week_row(lang, normal)
            assert page.count(bf) == page.count(week) > 0, (where, lang, normal)
        # Each Black Friday line is followed by its twin, the same element with data-sale="week".
        for m in re.finditer(r'<(\w+)([^>]*) data-sale="bf"([^>]*)>(.*?)</\1>\n *', page):
            twin = page[m.end():page.index("\n", m.end())]
            words = m.group(4)
            words = (words.replace("Black Friday price", "Boxing Week price").replace("Black-Friday-Preis", "Zwischen-den-Jahren-Preis")
                     if "price until" in words or "Preis bis" in words else None)
            if words is None:
                continue
            assert twin == f'<{m.group(1)}{m.group(2)} data-sale="week"{m.group(3)}>{words}</{m.group(1)}>', (where, lang, twin)
        # No Boxing Week in the page's title, description or structured data: they are what crawlers keep.
        head = page[:page.index("</head>")] if "</head>" in page else ""
        assert "Boxing" not in head and "Zwischen den Jahren" not in head, (where, lang)
    # The switch, the same on all three pages.
    switch = re.compile(r'<script>\(function\(\)\{var b=document\.getElementById\("addons"\);.*?</script>', re.S)
    bodies = {_flat(switch.search(page).group(0)) for page in _addon_pages(life_pages).values()}
    assert len(bodies) == 1
    assert 'var w=n>=Date.parse(b.getAttribute("data-week-from"));' in next(iter(bodies))


def test_without_javascript_every_page_that_sells_pro_shows_pro_for_life_and_none_shows_boxing_week(life_pages: dict) -> None:
    """What a reader without JavaScript sees: the news line and the Pro for life box with its Buy link, and never
    Boxing Week."""
    from tests.test_pricing_dec16 import _without
    for (where, lang), page in (_addon_pages(life_pages) | life_pages).items():
        static = _seen(_without(page, 'style="display:none'))
        sells = where != "add-ons"
        assert (_LIFE_NEWS[lang] in static) == sells and (_LIFE_BOX[lang][2] in static) == sells, (where, lang)
        assert ("padspan-pro-lifetime" in _without(page, 'style="display:none')) == sells, (where, lang)
        assert "Boxing" not in static and "Zwischen den Jahren" not in static and "Zwischen-den-Jahren" not in static


# A small DOM, enough for the site's switch scripts: getElementById, querySelectorAll with one [attr] or [attr="v"]
# (optionally after a tag name), getAttribute, remove(), style.display and an input's value.
_FAKE_DOM = r"""
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = {};
for (const [label, now] of Object.entries(input.times)) {
  const els = input.nodes.map(n => ({attrs: n.attrs, parent: n.parent, tag: n.tag, removed: false,
    style: {display: /(^|;)\s*display\s*:\s*none/.test(n.attrs.style || "") ? "none" : ""}, value: n.attrs.value}));
  const up = e => e.parent >= 0 ? els[e.parent] : null;
  const gone = e => { for (let x = e; x; x = up(x)) if (x.removed) return true; return false; };
  const under = (e, root) => { for (let x = up(e); x; x = up(x)) if (x === root) return true; return false; };
  const match = (e, sel) => {
    const m = /^([a-z]*)\[([\w-]+)(?:="([^"]*)")?\]$/.exec(sel);
    if (!m) throw new Error("selector " + sel);
    return (!m[1] || e.tag === m[1]) && m[2] in e.attrs && (m[3] === undefined || e.attrs[m[2]] === m[3]);
  };
  const all = (root, sel) => els.filter(e => !gone(e) && (!root || under(e, root)) && match(e, sel));
  for (const e of els) Object.assign(e, {getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    remove() { this.removed = true; }, querySelectorAll(sel) { return all(this, sel); }});
  globalThis.document = {getElementById: id => els.find(e => !gone(e) && e.attrs.id === id) || null,
                         querySelectorAll: sel => all(null, sel)};
  Date.now = () => now;
  for (const s of input.scripts) (0, eval)(s);
  out[label] = els.map(e => { for (let x = e; x; x = up(x)) if (x.removed || x.style.display === "none") return false; return true; });
}
console.log(JSON.stringify(out));
"""


def _shown_at(page: str, times: dict) -> dict:
    """The page's words as a visitor with JavaScript reads them at each moment: its own date switch (#addons') runs
    in a small DOM with Date.now at that moment."""
    import json
    import shutil
    import subprocess
    from html.parser import HTMLParser
    from tests.test_pricing_dec16 import _VOID

    class _Tree(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.nodes, self.stack, self.text = [], [], []

        def handle_starttag(self, tag, attrs):
            self.nodes.append({"tag": tag, "attrs": {k: v or "" for k, v in attrs},
                               "parent": self.stack[-1] if self.stack else -1})
            if tag not in _VOID:
                self.stack.append(len(self.nodes) - 1)

        def handle_endtag(self, tag):
            for k in range(len(self.stack) - 1, -1, -1):
                if self.nodes[self.stack[k]]["tag"] == tag:
                    del self.stack[k:]
                    return

        def handle_data(self, data):
            at = self.stack[-1] if self.stack else -1
            if at < 0 or self.nodes[at]["tag"] not in ("script", "style", "title"):
                self.text.append((at, data))

    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    tree = _Tree()
    tree.feed(_no_history(page))
    scripts = [s for s in re.findall(r"<script>(.*?)</script>", page, re.S)
               if s.startswith('(function(){var b=document.getElementById("addons")')]
    # The #addons switch where the add-ons are; Pro for life has none (it is for good).
    assert len(scripts) == ("data-half-from" in page), scripts
    payload = json.dumps({"nodes": tree.nodes, "scripts": scripts, "times": times})
    r = subprocess.run([node, "-e", _FAKE_DOM], input=payload, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    shown = json.loads(r.stdout)
    return {label: _flat("".join(t for at, t in tree.text if at < 0 or flags[at])) for label, flags in shown.items()}


# Pacific is UTC-8 all through December and January 1.
_MOMENTS = {"dec15 23:59": "2026-12-16T07:59:00Z", "dec16 00:00": "2026-12-16T08:00:00Z",
            "dec25 23:59": "2026-12-26T07:59:00Z", "dec26 00:00": "2026-12-26T08:00:00Z",
            "dec26 23:59": "2026-12-27T07:59:00Z", "dec27 00:00": "2026-12-27T08:00:00Z",
            "jan2 00:00": "2027-01-02T08:00:00Z"}


def test_the_pages_switch_at_each_moment_pacific(life_pages: dict) -> None:
    """Run each page's own switches at a minute before and at each moment (Pacific): Pro for life's box and news line
    at every one, with no $99 at any; Boxing Week from December 26 until the add-on sale ends with January 1."""
    from datetime import datetime
    times = {k: int(datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp() * 1000) for k, v in _MOMENTS.items()}
    week = {"dec26 00:00", "dec26 23:59", "dec27 00:00"}
    black_friday = {"dec15 23:59", "dec16 00:00", "dec25 23:59"}
    pages = {**life_pages, **_addon_pages(life_pages)}
    for (where, lang), page in pages.items():
        seen = _shown_at(page, times)
        for label, words in seen.items():
            at = (where, lang, label)
            assert not re.findall(r"(?<![\d.,])\$?99(?:[.,]00)? CAD", words), at
            if where != "add-ons":
                assert _LIFE_NEWS[lang] in words and _LIFE_BOX[lang][2] in words, at
                assert not any(gone in words for gone in _BOXING_GONE[lang]), at
            if where != "pro":
                assert (_WEEK[lang] in words) == (label in week), at
                assert (_week_row(lang, "6.45") in words) == (label in week), at
                assert (_BLACK_FRIDAY[lang] in words) == (label in black_friday or (where == "add-ons" and label == "jan2 00:00")), at
                assert (_week_row(lang, "6.45", "bf") in words) == (label in black_friday), at
