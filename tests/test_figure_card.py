# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A person's figure card (views/figure_card.js), RUN (tests/js/figure_card.mjs), and how it is opened.

2026-12-12, the owner: "why do the people in the sims style map not look like
these" and "add a card that shows on a long click that allows changes to that
sim character ... options for clothing, skin color, etc.": a figure can be
lifelike (a body with arms and legs that walks: live_aboard_furniture.js
drawPerson and poseFigure, live_aboard_tracked.js), and a hold on a person in
the 3D house opens their figure's card; a tap still shows their small card.
The card loads only then, saves that one figure to the 3D file, and is not
opened on a wall.

Held here beside the run: nobody's house changes by itself (a figure saved
before has no word for its body and stays simple), the card is wired the way
the robovac card is, and its words are counted without a name.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import house3d_builders as B
from custom_components.padspan_ha import telemetry as T

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_VIEWS = _WWW / "views"
_SCRIPT = Path(__file__).parent / "js" / "figure_card.mjs"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def run():
    if _NODE is None:
        pytest.skip("node is not installed")
    r = subprocess.run([_NODE, str(_SCRIPT), str(_WWW)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("case", ["machine", "card", "remove", "locked", "refused", "cancel", "unsaved", "german"])
def test_figure_card(run, case):
    assert run["cases"].get(case) is True, json.dumps([f for f in run["failures"] if f["name"] == case], indent=1)[:4000]


def test_no_house_changes_by_itself():
    """The body is a setting of each figure, simple unless it says otherwise: a figure saved by an earlier version reads
    as the simple one it was. Only a new figure starts lifelike (fresh), and only a figure's own Save writes it."""
    spec = {p["key"]: p for p in B.data()["figure"]["params"]}
    assert spec["style"]["choices"] == ["simple", "lifelike"] and spec["style"]["def"] == "simple" and spec["style"]["fresh"] == "lifelike"
    assert B.clamp_figure({})["style"] == "simple"
    # What only the lifelike body has is marked so, for the card and the editor to leave out on a simple one.
    assert {k for k, p in spec.items() if p.get("only") == "lifelike"} == {"beard", "top", "bottom"}
    assert B.data()["figure"]["colorOnly"] == {"shoes": "lifelike", "eyes": "lifelike"}


def test_a_hold_on_a_person_opens_it_and_a_wall_never_does():
    use = (_VIEWS / "live_aboard_use.js").read_text(encoding="utf-8")
    # A hold is a person's only where the view offers the card; a tap, and a hold the view declines, are the small card.
    assert 'if (t.kind === "person" && typeof o.person === "function") holdable = true;' in use
    assert 'if (tgt.kind === "person" && r === "open" && typeof o.person === "function" && o.person(tgt)) return;' in use
    assert use.index('o.person(tgt)) return;') < use.index('tgt.kind === "tag" || tgt.kind === "scanner" || tgt.kind === "person") { showCard(tgt); return; }')
    la = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    assert "person: (t) => openFigure(t)," in la
    body = la[la.index("function openFigure(tgt){"):la.index("const redraw = guard(")]
    # Not on a wall, not before the 3D file is read; loaded only then; the Save's answer is what the house draws from.
    assert "if (wallScreen() || " in body and "(!fileRaw && !fileErr)) return false;" in body
    assert "import(`./figure_card.js${new URL(import.meta.url).search}`)" in body
    assert "fileRaw = data; file = DRAFT.ownedOf(data);" in body and "redraw();" in body
    # Only the 3D view loads it: with Live Aboard off, nothing of the card (or of what it imports) is fetched.
    want = "import(`./figure_card.js${new URL(import.meta.url).search}`)"
    assert sorted(p.name for p in _WWW.rglob("*.js") if "vendor" not in p.parts and "import(`./figure_card.js" in p.read_text(encoding="utf-8")) == ["live_aboard.js"]
    assert la.count(want) == 1
    # The card writes one figure through the 3D file's own Save, and nothing else.
    card = (_VIEWS / "figure_card.js").read_text(encoding="utf-8")
    assert re.findall(r'type: "padspan_ha/([a-z0-9_]+)"', card) == ["house3d_edit"]
    assert "figures: { [o.key]: entry }" in card


def test_its_use_is_counted_without_a_name():
    for name in ("house3d_show:figure_card:open", "house3d_show:figure_card:saved"):
        assert name in T.HOUSE3D_SHOW_EVENTS and name in T.HOUSE3D_EVENTS
    la = (_VIEWS / "live_aboard.js").read_text(encoding="utf-8")
    assert 'showSend("house3d_show:figure_card:open")' in la and 'showSend("house3d_show:figure_card:saved")' in la
