# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Followed and carried by the snapshot's own word, for a screen without the phones' keys.

tests/js/followed_by_id.mjs runs whos_where.followedOf, live_aboard_tracked's trackedOf, carriedOf and peopleOf for
real. Held here: every followed test the free views make goes through followedOf, and the snapshot sends the flags
(tests/test_phone_keys_admin_only.py holds what the server puts in them)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


@pytest.fixture(scope="module")
def harness() -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "followed_by_id.mjs"), str(_WWW)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


@pytest.mark.parametrize("prefix", ["followed:", "whos:", "carried:"])
def test_the_harness_covers_each_part(harness, prefix) -> None:
    assert [k for k in harness["cases"] if k.startswith(prefix)], f"no {prefix} case ran"


def test_every_case_passes(harness) -> None:
    assert harness["cases"] and not harness["failures"], json.dumps(harness["failures"][:6], indent=2, ensure_ascii=False)


def _src(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_overview_and_follow_ask_followed_of() -> None:
    """Each object's followed test on the Overview (the count, the map's followed devices, a room's row and its chips),
    Follow's list and Who's where goes through followedOf, so a screen given no list still shows who is followed."""
    ov, fo, ww = _src("overview.js"), _src("follow.js"), _src("whos_where.js")
    assert ov.count("followedOf(o, ctx.state.settings, () =>") == 4 and "{ whosWhereCard, followedOf }," in ov
    assert "followedOf(o, ctx.state.settings, () => ctx.actions.followedHas(id))" in fo
    assert "followed: (o) => followedOf(o, ctx.state.settings, () => followedObj(o, ctx.actions.followedHas))," in ww
