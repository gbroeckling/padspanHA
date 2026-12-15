# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The home page never shows release notes newer than the stable it names (deploy_site.notes_up_to, 2026-12-15).

A beta adds its notes to site/index.html when it is made. The page could then only go up with a stable, or its visitors
read of things their PadSpan doesn't have; a price or an offer between two stables had to wait.
"""

from __future__ import annotations

import re

import pytest

from tests.test_deploy_indexnow import _SITE, _deploy_site

pytestmark = pytest.mark.skipif(not (_SITE / "index.html").is_file(), reason="no site/ in this tree")


def _versions(html: str) -> list[tuple[int, ...]]:
    return [tuple(map(int, v)) for v in re.findall(r'class="relver"[^>]*>v(\d+)\.(\d+)\.(\d+)<', html)]


@pytest.fixture(scope="module")
def mod():
    return _deploy_site()


def test_notes_newer_than_the_stable_are_left_out_and_nothing_else(mod):
    html = (_SITE / "index.html").read_text(encoding="utf-8")
    all_ = _versions(html)
    newest = max(all_)
    older = sorted(set(all_))[-6]
    out, left = mod.notes_up_to(html, ".".join(map(str, older)))
    assert left == sum(v > older for v in all_) > 0
    assert _versions(out) == [v for v in all_ if v <= older]
    for tag in ("div", "ul", "li", "section", "span"):
        assert out.count(f"<{tag}") - out.count(f"</{tag}>") == html.count(f"<{tag}") - html.count(f"</{tag}>"), tag
    cut = html.index('<div class="rel" style="margin-top:26px">')
    assert out[:cut] == html[:cut] and out.endswith(html[html.index("</section>", cut):])
    assert mod.notes_up_to(html, ".".join(map(str, newest))) == (html, 0), "the stable's own deploy changes nothing"


def test_a_note_that_cannot_be_cut_out_stops_the_deploy(mod):
    html = '<div class="rel"><p class="x"><span class="relver">v9.9.9</span></p></div>'
    with pytest.raises(SystemExit, match="could not be left out of the page: 9.9.9"):
        mod.notes_up_to(html, "0.38.332")
