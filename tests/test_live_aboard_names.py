# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The names of what Live Aboard tracks (views/live_aboard_raised.js layoutNames), by every map's rule.

"3d home still not showing peoples iphones, this needs to be tidied up so they all show when in the house" (the owner,
2026-12-24): the names stood up their own lines, at most 0.6 m up, aside only looking straight down, so five phones in
one room lay on each other. tests/js/live_aboard_names.mjs lays out 1,536 scenes (2 to 12 names in one room, four
sides, low to straight down, near to far, a wall and a phone, the rooms' words and the view's controls round them) and
finds a name on something only where none of its spots is clear (the flat maps' rule), a chip only for dots on one
spot, each name touching its dot or on a line, and few lines under another name; phones read 30 to 80 cm off beside
still tags, and five minutes of the owner's own wall recorded and laid out again, where no name whose dot stood still
changes side; dots on each other one chip naming the first and how many more, opened by a tap; a layout well under a
frame.

Held here: one placer for every map's names (marker_groups.js), the 3D view's own retired; one grouping rule, the flat maps' (a chip only for dots truly on one spot, 2026-12-22); the count of a layout that could
not keep every name apart is on the closed list.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def names() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "live_aboard_names.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=300)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["scenes:", "steady:", "carried:", "crowd:", "apart:", "wobble:", "chipout:", "replay:", "line:", "cost:"])
def test_the_names_harness_covers_each_part(names, prefix) -> None:
    got = {k: v for k, v in names["cases"].items() if k.startswith(prefix)}
    assert got, f"no {prefix} case ran: {sorted(names['cases'])}"
    bad = [f for f in names["failures"] if f["name"].startswith(prefix)]
    assert all(got.values()) and not bad, json.dumps(bad[:3], indent=2, ensure_ascii=False)[:3000]


def test_every_names_case_passes(names) -> None:
    assert not names["failures"], json.dumps(names["failures"][:3], indent=2, ensure_ascii=False)[:3000]
    st = names["stats"]
    assert st["scenes"]["scenes"] == 1536 and st["scenes"]["missed"] == 0 and st["scenes"]["far"] == 0
    assert st["steady"]["layouts"] == 2000 and st["steady"]["twice"] == 0 and st["steady"]["afterFirstReading"] == 0
    # The house's own noise: still names never change side, in a sweep and in the owner's own recorded wall.
    assert st["wobble"]["stillNameSideChanges"] == 0 and st["replay"]["sideChangesOfStillDots"] == 0
    assert st["scenes"]["notOneSpot"] == 0


def _code(p: Path) -> str:
    return "\n".join(ln for ln in p.read_text(encoding="utf-8").splitlines() if not ln.lstrip().startswith(("//", "*", "/*")))


def test_one_placer_for_every_maps_names() -> None:
    raised = _code(_VIEWS / "live_aboard_raised.js")
    # The 3D view's own placer for words is gone; the rooms' names and the tracked things' go by marker_groups.js.
    assert "spreadWords" not in raised and "MG.placeNames(" in raised and "MG.layoutMarks(" in raised
    # The tracked things' names no longer ride their lines: tracked.raised() is gone, the names' layout has them.
    tracked = _code(_VIEWS / "live_aboard_tracked.js")
    assert "raised()" not in tracked and "names(){" in tracked and "lay(L, at, toggle)" in tracked
    la = _code(_VIEWS / "live_aboard.js")
    assert "tracked.raised()" not in la and "names: () => (tracked ? tracked.names() : null)" in la
    # One grouping rule, the flat maps' (dots truly on one spot): no second one, used or not, in the shared placer
    # (the owner, 2026-12-22); Live Aboard's own options (a margin, a hold, clean lines) the flat maps never pass.
    mg = _code(_VIEWS / "marker_groups.js")
    calls = re.findall(r"MG\.layoutMarks\(([^;]*?)\);", raised, re.S)
    assert calls and not re.search(r"\bcrowd\b|CROWD_HOLD|joinGroups|joined", mg) and not any(re.search(r"\bcrowd\s*:", c) for c in calls)
    assert "still: true" in raised and "lines: true" in raised
    # A motion marker's thin line is drawn as a dot is (a name standing still is not pushed off it).
    assert "text: false, dot: true });" in raised
    for f in ("iso_lights.js", "overview.js", "plan_viewer.js", "atlas_aboard.js"):
        for call in re.findall(r"MG\.(?:layoutMarks|placeNames)\(([^;]*?)\);", _code(_VIEWS / f), re.S):
            assert not re.search(r"\b(crowd|still|keep|lines|slack|nearest)\s*:", call), (f, call[:200])


def test_the_crowded_count_is_on_the_closed_list() -> None:
    assert T.HOUSE3D_NAME_EVENTS == {f"house3d_names:{w}" for w in ("laid", "grouped", "opened", "crowded")}
    assert T.HOUSE3D_NAME_EVENTS <= T.HOUSE3D_EVENTS
    house = (_VIEWS / "live_aboard_house.js").read_text(encoding="utf-8")
    assert 'export const NAME_WORDS = ["laid", "grouped", "opened", "crowded"];' in house
    assert "...NAME_WORDS.map(w => `house3d_names:${w}`)" in house
    la = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    assert "count: (word) => HOUSE.countHouse3dOnce(`house3d_names:${word}`, send)" in la
    summary = (_ROOT / "server" / "telemetry_summary.py")
    if summary.exists():
        src = summary.read_text(encoding="utf-8")
        assert "def name_layout_section(" in src and "for line in name_layout_section(reports):" in src
