"""The Beacon improvement program's opt-in counters (telemetry.ROBOT_DWELL_WORDS; contracts §21.10.2, R6, R13).

Counts only, family robot_dwell:<word>: every word has one literal call site at vi.count_event or
vi.count_event_daily, every literal is a word of the tuple, no f-string ever builds one, and the report's allow-list
takes the words and nothing a house could put in their place (a room, an address).
"""

from __future__ import annotations

import re
from pathlib import Path

from custom_components.padspan_ha import telemetry as T

CC = Path(__file__).resolve().parents[1] / "custom_components" / "padspan_ha"
SITE = re.compile(r'count_event(?:_daily)?\([^,()]*,\s*"robot_dwell:([a-z0-9_]+)"')


def _sites() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for p in sorted(CC.glob("*.py")):
        for w in SITE.findall(p.read_text(encoding="utf-8")):
            out.setdefault(w, []).append(p.name)
    return out


def test_every_word_has_a_literal_site_and_every_site_a_word():
    sites = _sites()
    assert set(sites) == set(T.ROBOT_DWELL_WORDS), (set(T.ROBOT_DWELL_WORDS) ^ set(sites))
    assert {f for files in sites.values() for f in files} == {"robot_beacon.py"}
    assert len(T.ROBOT_DWELL_WORDS) == len(set(T.ROBOT_DWELL_WORDS))


def test_link_refused_is_the_one_rules_word_counted_at_a_cleans_end():
    """Final check (2026-12-22): the field's word for _todo's link rule, counted in _add_points at the clean's end only
    (told None: never a save as it goes, never an earlier clean added), by the identity _todo has (the link's _h8 of
    to_m, never rounded)."""
    assert "link_refused" in T.ROBOT_DWELL_WORDS
    src = (CC / "robot_beacon.py").read_text(encoding="utf-8")
    body = src[src.index("    async def _add_points(self"):src.index("    def _todo(self")]
    assert 'link = _h8((self.vs.data.get("link") or {}).get("to_m"))' in body
    assert 'if told is None and any((r.get("truth") or {}).get("link") != link for r in mine' in body
    assert '"robot_dwell:link_refused"' in body


def test_on_alone_is_counted_once_a_day():
    src = (CC / "robot_beacon.py").read_text(encoding="utf-8")
    assert re.findall(r'count_event_daily\([^,()]*,\s*"robot_dwell:([a-z0-9_]+)"', src) == ["on"]
    assert not re.search(r'count_event\([^,()]*,\s*"robot_dwell:on"', src)


def test_no_word_is_ever_built():
    allowed = 'ROBOT_DWELL_EVENTS: frozenset[str] = frozenset(f"robot_dwell:{w}" for w in ROBOT_DWELL_WORDS)'
    for p in sorted(CC.glob("*.py")):
        src = p.read_text(encoding="utf-8").replace(allowed, "")
        assert not re.search(r'f"robot_dwell:\{', src), p.name
        assert not re.search(r"count_event(?:_daily)?\([^,()]*,\s*f[\"']", src), p.name
        assert not re.search(r'"robot_dwell:"\s*\+', src), p.name


def test_the_report_takes_the_words_and_nothing_a_house_could_put_there():
    for w in T.ROBOT_DWELL_WORDS:
        assert T.event_allowed(f"robot_dwell:{w}"), w
    assert T.ROBOT_DWELL_EVENTS == frozenset(f"robot_dwell:{w}" for w in T.ROBOT_DWELL_WORDS)
    for bad in ("robot_dwell:Kitchen", "robot_dwell:kitchen", "robot_dwell:aa:bb:cc:dd:ee:ff", "robot_dwell:main:12:7",
                "robot_dwell:vacuum.mova_p10", "robot_dwell:", "robot_dwell:pause_made:Kitchen"):
        assert not T.event_allowed(bad), bad


def test_the_words_and_their_docs_say_counts_only_and_name_no_network():
    src = (CC / "telemetry.py").read_text(encoding="utf-8")
    block = src[src.index("# The Beacon improvement program (robot_beacon.py"):src.index("ROBOT_DWELL_EVENTS: frozenset")]
    assert "Counts only, never a room, a place, a cell, a heading, an entity, a network name or address" in block
    doc = src[src.index("the robot vacuum's Beacon improvement program (off by default)"):]
    doc = doc[:doc.index("network name or address") + len("network name or address")]
    assert "(ROBOT_DWELL_EVENTS); counts only" in " ".join(doc.split())
    low = src.lower().replace("never an ssid or bssid", "")
    assert "bssid" not in low and "robot_ip" not in low
    assert "\n            or name in ROBOT_DWELL_EVENTS\n" in src
