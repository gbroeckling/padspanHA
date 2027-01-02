"""The guides under site/guides/ are pages people land on from a search.

scripts/deploy_site.py uploads each one into its own folder. A guide it doesn't
know about, that the sitemap doesn't list, or whose canonical link names another
address is a page nobody finds, or one a search engine files under the wrong
URL. Prices stay on the main page: they change (the launch price ends on
November 30), and a guide that quoted one would go stale without anyone noticing.
The Pro page (/pro/) and the add-ons page (/add-ons/) sell, so they link to the
main page's prices for the same reason, and each has a German twin. The
exceptions, each held to the panel or the licence server's list elsewhere: on
/pro/ (the owner, 2026-11-26) the home page's own year, two-year and Pro for
life boxes and the news line above them (tests/test_site_seo.py,
tests/test_site_claims.py), and the description that quotes them; each add-on's
price in its heading on /add-ons/, which switches to half in the sale the way
the home page's #addons box does; and (the owner, 2026-12-31) the creators
kit's price row (#facts-price, tests/test_catalogue.py) and PadSpan for
iPhone's own App Store price wherever it is said (data-app-store,
tests/test_site_claims.py). /pro/'s structured data quotes prices too, pinned by
tests/test_site_seo.py and tests/test_catalogue.py; no other page's may.
"""
from __future__ import annotations

import pathlib
import re
import sys
from types import SimpleNamespace

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_SITE = _ROOT / "site"
# The creators kit at /creators/, the manual at /manual/, the Pro page at /pro/ and the
# add-ons page at /add-ons/ are deployed and checked like a guide.
_FOLDERS = ("guides", "creators", "manual", "pro", "add-ons")
_GUIDES = sorted(p for folder in _FOLDERS for p in (_SITE / folder).rglob("index.html"))
# The pages that sell: each must be there in English and German, and in the sitemap.
_SALES_PAGES = ("pro", "add-ons")

pytestmark = pytest.mark.skipif(not _GUIDES, reason="no guides in this tree")


def _deploy_site():
    from importlib.util import module_from_spec, spec_from_file_location

    spec = spec_from_file_location("deploy_site", _ROOT / "scripts" / "deploy_site.py")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _url(page: pathlib.Path) -> str:
    return f"https://padspan.traks.ca/{page.parent.relative_to(_SITE).as_posix()}/"


def test_every_guide_is_deployed() -> None:
    assert set(_deploy_site().GUIDES) == {p.relative_to(_SITE).as_posix() for p in _GUIDES}


def test_every_guide_is_in_the_sitemap() -> None:
    sitemap = (_SITE / "sitemap.xml").read_text(encoding="utf-8")
    for page in _GUIDES:
        assert f"<loc>{_url(page)}</loc>" in sitemap, page


def test_every_guide_names_its_own_address() -> None:
    for page in _GUIDES:
        html = page.read_text(encoding="utf-8")
        assert f'<link rel="canonical" href="{_url(page)}">' in html, page
        assert f'<meta property="og:url" content="{_url(page)}">' in html, page
        assert re.search(r"<title>[^<]{20,}</title>", html), page
        assert re.search(r'<meta name="description" content="[^"]{50,}">', html), page


@pytest.mark.parametrize("folder", _SALES_PAGES)
def test_each_sales_page_is_there_in_english_and_german(folder: str) -> None:
    """The home page links to /pro/ and /add-ons/, and the two link to each other in
    both languages. A missing page or German twin is a dead link from all of them."""
    sitemap = (_SITE / "sitemap.xml").read_text(encoding="utf-8")
    for page in (_SITE / folder / "index.html", _SITE / folder / "de" / "index.html"):
        assert page.is_file(), page
        assert f"<loc>{_url(page)}</loc>" in sitemap, page


def _without_pinned_prices(page: pathlib.Path) -> str:
    """The page with what may quote a price because another test pins it left out: on /pro/ (EN, DE) the one-year,
    two-year and Pro for life boxes and the news line (#pro-life-news), the description, and the scripts (its structured
    data among them); on /add-ons/ (EN, DE) each add-on's price in its heading and its sale line (data-addon-price); on
    /creators/ its price row (#facts-price); and anywhere, PadSpan for iPhone's App Store price (data-app-store).
    Nothing anywhere else."""
    from tests.test_pricing_dec16 import _without

    html = page.read_text(encoding="utf-8")
    section = page.parent.relative_to(_SITE).parts[0]
    if section == "pro":
        html = _without(_without(_without(html, 'id="pro-year'), 'id="pro-pass'), 'id="pro-life')
        html = re.sub(r'<meta name="description" content="[^"]*">', "", html)
    elif section == "add-ons":
        html = _without(html, "data-addon-price")
    elif section == "creators":
        html = _without(html, 'id="facts-price')
    return _without(html, "data-app-store")


# A price in words or figures, or in structured data ("price": "3.22", "priceCurrency": "CAD").
_PRICE = re.compile(r'\$\s?\d|\d\s?(CAD|USD|EUR|€)|"(?:price|lowPrice|highPrice|priceCurrency)"\s*:')


def test_no_guide_quotes_a_price() -> None:
    for page in _GUIDES:
        assert not _PRICE.search(_without_pinned_prices(page)), page


def test_links_into_the_site_are_absolute() -> None:
    """A guide sits two folders down: a relative "images/icon.png" would ask for
    /guides/<name>/images/icon.png and get a 404."""
    for page in _GUIDES:
        for url in re.findall(r'(?:href|src)="([^"]*)"', page.read_text(encoding="utf-8")):
            assert re.match(r"(/|#|https?:|mailto:)", url), (page, url)


def test_every_demo_picture_a_page_shows_is_in_the_demo() -> None:
    """Pictures under /demo/media/ go live with the demo (tools/demo/build.py copies
    tools/demo/media/). A page that links one the demo doesn't have shows a broken image."""
    media = _ROOT / "tools" / "demo" / "media"
    for page in _GUIDES:
        for name in re.findall(r'"/demo/media/([^"]+)"', page.read_text(encoding="utf-8")):
            assert (media / name).is_file(), (page, name)


def test_guides_only_leaves_the_home_page_alone(monkeypatch) -> None:
    """The home page carries the betas' release notes and goes live only with a
    stable release; --guides-only must not bring it, the German page or the
    redirects along."""
    mod = _deploy_site()
    calls: list[str] = []

    def fake_run(cmd, shell=True, input=None, capture_output=False, check=False, text=False):
        calls.append(cmd)
        return SimpleNamespace(returncode=0, stdout="" if text else b"", stderr="" if text else b"")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    monkeypatch.setattr(mod, "buy_gates", lambda server=True: [])        # no network (tests/test_catalogue.py has them)
    monkeypatch.setattr(mod, "verify_guides", lambda: True)
    monkeypatch.setattr(sys, "argv", ["deploy_site.py", "--guides-only"])
    sys.path.insert(0, str(_ROOT / "scripts"))
    import indexnow

    sent: list[list[str]] = []
    monkeypatch.setattr(indexnow, "submit", lambda urls: (sent.append(urls), (202, "Accepted"))[1])
    mod.main()
    targets = [re.search(r"tee (\S+)", c).group(1) for c in calls if "tee " in c]
    beside = {f"{mod.REMOTE_DIR}/{n}" for n in ("sitemap.xml",) + mod.INDEXNOW_KEYS}
    assert beside <= set(targets)
    assert {f"{mod.REMOTE_DIR}/{g}" for g in mod.GUIDES} <= set(targets)
    pages = tuple(f"{mod.REMOTE_DIR}/{folder}/" for folder in _FOLDERS)
    assert all(t.startswith(pages) or t in beside for t in targets), targets
    # One submission with every guide; the order is the deploy's own (sorted as text).
    assert len(sent) == 1 and sorted(sent[0]) == sorted(_url(p) for p in _GUIDES)


def test_the_sitemap_dates_each_guide_from_git(monkeypatch) -> None:
    """Google only trusts lastmod while it stays accurate, so nobody types it: a
    committed page gets its last commit's day, a changed page today, and a page
    git can't date gets nothing rather than a guess."""
    mod = _deploy_site()
    committed, changed, undated = mod.GUIDES[0], mod.GUIDES[1], mod.GUIDES[2]

    def fake_run(cmd, shell=True, input=None, capture_output=False, check=False, text=False):
        out = ""
        if "status --porcelain" in cmd:
            out = f" M site/{changed}\n"
        elif f"-- site/{committed}" in cmd:
            out = "2026-10-31\n"
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    xml = mod.sitemap_with_dates().decode("utf-8")

    def loc(name: str) -> str:
        return f"<loc>{mod.URL}{name.rsplit('/', 1)[0]}/</loc>"

    today = mod.datetime.date.today().isoformat()
    assert f"{loc(committed)}<lastmod>2026-10-31</lastmod><changefreq>" in xml
    assert f"{loc(changed)}<lastmod>{today}</lastmod><changefreq>" in xml
    assert f"{loc(undated)}<changefreq>" in xml
    assert "<loc>https://padspan.traks.ca/</loc><changefreq>" in xml, "the home page isn't a guide"


def test_a_sitemap_date_never_stops_a_deploy(monkeypatch) -> None:
    mod = _deploy_site()

    def broken(*a, **k):
        raise OSError("no git here")

    monkeypatch.setattr(mod.subprocess, "run", broken)
    assert mod.sitemap_with_dates() == (_SITE / "sitemap.xml").read_bytes()


def test_the_indexnow_key_file_holds_its_own_name() -> None:
    """IndexNow fetches /<key>.txt and compares what it reads with the key."""
    keys = list(_deploy_site().INDEXNOW_KEYS)
    assert len(keys) == 1
    assert (_SITE / keys[0]).read_text(encoding="utf-8").strip() == keys[0][:-4]


def test_a_guide_and_its_translation_point_at_each_other() -> None:
    """hreflang: a search engine shows German searchers the German page only if
    both pages name both addresses."""
    for de in [p for p in _GUIDES if p.parent.name == "de"]:
        en = de.parent.parent / "index.html"
        assert en.exists(), de
        pair = (f'<link rel="alternate" hreflang="en" href="{_url(en)}">',
                f'<link rel="alternate" hreflang="de" href="{_url(de)}">')
        for page in (en, de):
            html = page.read_text(encoding="utf-8")
            assert all(link in html for link in pair), page
        assert '<html lang="de">' in de.read_text(encoding="utf-8")


def test_the_robot_vacuum_guide_hedges_a_barely_reached_room_and_names_what_full_house_lacks() -> None:
    """Dev brief 2026-12-05 item 11, review 2026-12-06. Name the rooms: robot_names.plan counts a PadSpan room's part
    by the robot room's share as well as its own (PART_SHARE, ROOM_SHARE), so the same reach into a pantry splits off
    in a small kitchen room and not in a big one. The guide says a barely reached room "may" just be the kitchen, never
    that it is, or that how much of the pantry is covered decides. Full house only: the card says so only for a robot
    without Home Assistant's own room cleaning (robovac_works.js presetsPart); one whose rooms aren't tied to areas yet
    is told to tie them, so the sentence names the room cleaning, not an "it" a reader can take for the tie."""
    page = _SITE / "guides" / "robot-vacuum"
    en = (page / "index.html").read_text(encoding="utf-8")
    de = (page / "de" / "index.html").read_text(encoding="utf-8")
    assert "one that barely gets into the pantry may just be named Kitchen." in en
    assert "einer, der kaum in die Speisekammer kommt, heißt vielleicht einfach Küche." in de
    assert not re.search(r"much of your pantry|is just named Kitchen", en)
    assert not re.search(r"großen Teil der Speisekammer|heißt einfach Küche", de)
    assert "Without any of these, the robot cleans <b>Full house</b> only" in en
    assert "A Shark robot cleans its own rooms from the Shark app, by name." in en       # item 10 (robot_zones.py)
    assert "Ohne all das reinigt der Roboter nur <b>Ganzes Haus</b>" in de


def test_the_manual_says_what_the_robot_vacuum_guide_says() -> None:
    """Dev brief 2026-12-05 item 11, the manual's twin (chapter 9, English and German), as the guide says it: a room
    that barely gets into the pantry "may" just be named Kitchen (robot_names.plan); Valetudo keeps the picked order
    only at its own address and for its own rooms (customOrder: ValetudoRestDriver.clean_rooms; Valetudo's
    customOrderSupport is false on Viomi, Midea and the Roborock M1S); presets room by room by how PadSpan reaches the
    robot (robot_presets.room_presets: its own rooms or zones at Valetudo's address and through the Dreame integration,
    else Home Assistant's areas once tied there, else Full house only, views/robovac_works.js presetsPart); the room
    buttons lose "need no setting up"; only the robot's own rooms are read again before a press refuses a gone one
    (ws_robot_atlas._room_now: an area's tie to the robot's rooms is Home Assistant's); Valetudo at its address is drawn
    from its map (ws_vacuum map_data) and gets PadSpan's estimate from its clean statistics (robot_progress)."""
    man = _ROOT / "docs" / "manual"
    if not man.is_dir():
        pytest.skip("no docs/manual in this tree")
    en = " ".join((man / "09-setup-the-map.md").read_text(encoding="utf-8").split())
    de = " ".join((man / "de" / "09-setup-the-map.md").read_text(encoding="utf-8").split())
    assert "one that barely gets into the pantry may just be named Kitchen;" in en
    assert "einer, der kaum in die Speisekammer kommt, heißt vielleicht einfach Küche;" in de
    assert "follows it for its own rooms (a Viomi, a Midea or a Roborock M1S doesn't)" in en
    assert "hält sich bei seinen eigenen Räumen daran (ein Viomi, ein Midea oder ein Roborock M1S nicht)" in de
    assert "Without any of these, the robovac cleans **Full house** only" in en
    assert "Ohne all das reinigt der Saugroboter nur **Ganzes Haus**" in de
    for gone in ("a robovac running Valetudo follows it", "need no setting up", "sends no map picture",
                 "at its own address shows none", "A room the robovac no longer has"):
        assert gone not in en, gone
    for gone in ("ein Saugroboter mit Valetudo hält sich daran", "braucht niemand einzurichten", "schickt kein Kartenbild",
                 "Adresse zeigt keine", "Einen Raum, den der Saugroboter nicht mehr hat"):
        assert gone not in de, gone


def test_the_manual_scopes_the_robot_room_buttons_refusals_and_strike_throughs() -> None:
    """Review of the manual's twin (chapter 9, English and German): no "eight rooms on its map, eight buttons" (a robot
    through Home Assistant's own room cleaning gets a button for each of your rooms that is an area, any floor:
    robot_presets.room_presets, area_rooms); a gone robot room is refused only as it was "by that number and name"
    (ws_robot_atlas._room_now holds the button's id: its map, id, own name and label; Valetudo at its own address keeps
    the base segments_map "" and links_map_now True, so an unnamed room "Room 3" on a map made again is still room 3);
    only one of the robot's own rooms is struck through as gone from its map, by its number (views/robovac_works.js
    presetsPart: a segments preset by id; a rooms preset's room is struck through as no longer an area or on the floor)."""
    man = _ROOT / "docs" / "manual"
    if not man.is_dir():
        pytest.skip("no docs/manual in this tree")
    en = " ".join((man / "09-setup-the-map.md").read_text(encoding="utf-8").split())
    de = " ".join((man / "de" / "09-setup-the-map.md").read_text(encoding="utf-8").split())
    assert "by the same names; with many rooms, their buttons scroll within the card." in en
    assert "unter denselben Namen; bei vielen Räumen lassen sich ihre Knöpfe in der Karte blättern." in de
    assert "One of the robovac's own rooms that it no longer has by that number and name is refused" in en
    assert "den der Saugroboter unter dieser Nummer und diesem Namen nicht mehr hat, lehnt PadSpan ab" in de
    assert "One of the robovac's own rooms that its map no longer has by that number is struck through" in en
    assert ("Einer der eigenen Räume des Saugroboters, den seine Karte unter dieser Nummer nicht mehr hat, wird "
            "durchgestrichen") in de
    for gone in ("eight room buttons", "(its map made again since)", "A room the robovac's map no longer has"):
        assert gone not in en, gone
    for gone in ("acht Raum-Knöpfe", "(seine Karte ist seitdem neu entstanden)", "Ein Raum, den die Karte des Saugroboters"):
        assert gone not in de, gone
