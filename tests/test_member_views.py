# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Enhanced security: a member's screens still draw who is where.

tests/js/member_views.mjs runs the panel's own readers of the live snapshot (Who's where, the Overview map, the
Atlas's people, tags, beacons and robovac) and draws the Overview and Follow, on an administrator's answers and on a
member's copy of the same answers (member_answers.py, as the guard makes it). Made here: a house from the golden
snapshot (made-up devices) with people placed, followed, carried and lent to a guest, its settings, and the member's
copies of both."""

from __future__ import annotations

import asyncio
import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from custom_components.padspan_ha import ws_common as C
from custom_components.padspan_ha.member_answers import declaration
from custom_components.padspan_ha.settings_store import DEFAULT_SETTINGS
from tests.test_enhanced_security import _house

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")


def _admins_answers() -> dict:
    snap = copy.deepcopy(json.loads((_ROOT / "tests" / "golden" / "snapshot" / "builds.json").read_text(
        encoding="utf-8"))["records"][-1]["snapshot"])
    rows = snap["objects"]["list"]
    rooms = ["Kitchen", "Lounge", "Office"]
    for i, o in enumerate(rows):
        o["room"] = rooms[i % 3]
        if i % 2 == 0:                       # placed on the plan, as the presence coordinator places them
            o.update({"x_m": 1.0 + i, "y_m": 2.0, "floor_id": "main", "knn_confidence": 0.8, "room_confidence": 0.9})
        o["sources"] = [{"source": "AA:BB:CC:00:11:22", "rssi": -60 - i, "age_s": 1.0}]
    for o in rows:
        o["identified"] = False
        o.pop("user_label", None)
    for i, o in enumerate(rows[:3]):          # known by the owner's name for it alone
        o["user_label"] = f"Tag {i}"
    rows[5]["identified"] = True              # known by what it is
    # rows[3] and rows[4]: known only as followed, by the followed list in the settings (a member's holds stand-ins)
    rows[0]["carried_by"] = ["person.alex"]
    rows[1]["guest"] = {"name": "Zoe", "session": "g1"}
    rows[2]["followed"] = True
    snap["vacuum"] = {"x_m": 3.0, "y_m": 1.5, "floor_id": "main", "map_id": "m1", "angle": 90, "entity_id": "vacuum.p10",
                      "ts": 1.0}
    settings = dict(DEFAULT_SETTINGS)
    settings["followed_addrs"] = [rows[3].get("address") or rows[3]["key"], rows[4]["key"]]
    return {"snapshot": snap, "settings": settings, "held": _held_crowd(),
            "model": {"floors": [{"id": "main", "name": "Main"}], "room_meta": {r: {"floor_id": "main"} for r in rooms}}}


def _held_crowd() -> dict:
    """A big crowd's live update (#91, snapshot_builder HOLD_STRANGERS_OVER): the strangers not heard for 15 minutes
    left out of its list, its summary saying how many and its held log what joined them (snapshot_builder._held_log);
    and objects_held's answer, the held strangers themselves (review B2, 2026-12-27)."""
    def row(mac: str, **kw) -> dict:
        return {"key": f"ble:{mac}", "address": mac, "kind": "ble", "name": mac, "room": "", "away": True,
                "sources": [{"source": "AA:BB:CC:00:11:22", "rssi": -88}], **kw}
    old = [row("C4:5A:00:00:00:0B", age_s=4000, held_ts=1.6e9), row("C4:5A:00:00:00:0A", age_s=7000, held_ts=1.5e9)]
    live = row("C4:00:00:00:00:01", age_s=60, away=False, room="Kitchen")
    update = {"list": [live], "summary": {"total": 2401, "identified": 0, "unidentified": 2401, "ble": 2401,
                                          "entities": 0, "held_old": 2400, "held_shown": 2, "held_since_ts": 1e9,
                                          "held_log": {"epoch": "e1", "seq": 5, "from": 4,
                                                       "events": [[o["key"], 1] for o in old]}}}
    return {"update": update, "answer": {"list": old, "log": {"epoch": "e1", "seq": 5}, "now": 1.7e9, "built_s_ago": 0}}


def _members_copy(admin: dict) -> tuple[dict, dict]:
    hass = _house(True)
    h = asyncio.run(C._hidden_ready(hass))
    C._refresh_safe_ids(hass, h)
    C._refresh_keys(hass, h)
    snap = C.member_view(h, declaration("live_snapshot"), {"snapshot": admin["snapshot"]})["snapshot"]
    settings = C.member_view(h, declaration("settings_get"), {"settings": admin["settings"]})["settings"]
    model = C.member_view(h, declaration("model_get"), admin["model"])
    held = {"update": C.member_view(h, declaration("live_snapshot"),
                                    {"snapshot": {"objects": admin["held"]["update"]}})["snapshot"]["objects"],
            "answer": C.member_view(h, declaration("objects_held"), admin["held"]["answer"])}
    return {"snapshot": snap, "settings": settings, "model": model, "held": held}, dict(h["back"])


@pytest.fixture(scope="module")
def harness(tmp_path_factory) -> dict:
    if _NODE is None:
        pytest.skip("node is not installed")
    admin = _admins_answers()
    member, tokens = _members_copy(admin)
    path = tmp_path_factory.mktemp("member_views") / "answers.json"
    path.write_text(json.dumps({"admin": admin, "member": member, "tokens": tokens}), encoding="utf-8")
    res = subprocess.run([_NODE, str(_ROOT / "tests" / "js" / "member_views.mjs"), str(_WWW), str(path)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    return json.loads(lines[-1])


def test_a_members_screens_draw_what_an_administrators_do(harness) -> None:
    assert not harness["failures"], json.dumps(harness["failures"][:4], indent=2, ensure_ascii=False)[:6000]
    assert len(harness["cases"]) >= 18, sorted(harness["cases"])


def test_the_members_copy_holds_no_reading_and_no_address() -> None:
    member, _tokens = _members_copy(_admins_answers())
    text = json.dumps(member["snapshot"])
    assert "AA:BB:CC:00:11:22" not in text and '"rssi"' not in text and '"tx_power"' not in text
    assert all(o.get("sources") in (None, []) for o in member["snapshot"]["objects"]["list"])
