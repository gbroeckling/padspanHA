"""The room picked for a scan at its upload, read by its correction (scan_correct.py, "The room picked at upload";
feat/lidar-scan-first-run's "Which room is this?", 2026-12-20).

A one-room scan's record carries scan.room_pick (the room's key in the model's room_geometry_m, drawn on its floor) or
None. Held here: a picked room is the one the card opens on, found on the floor's plans in the house's own order (the
oldest first), and the fit uses it alone, its warnings never saying it may be another room; the turn rule still applies,
and where the upload found the turn unsure both ways are shown whatever the fit (or the other rooms) think; a picked
room this plan doesn't trace, or no plan does, is refused plainly (trace it, or line the scan up by hand); a pick of a room since
renamed or removed is said and the room found as before; no pick, no field, or a scan of several rooms: as before.
A made-up house only: no real house data.
"""
from __future__ import annotations

import json

import pytest

from custom_components.padspan_ha import scan_correct as S
from custom_components.padspan_ha.const import DATA_FABRIC, DOMAIN
from tests.test_house3d_edit import _DOOR, disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_scan_correct import _apply, _everything, _house, _preview
from tests.test_scan_correct_rooms import _RECT, _scan, _trace, _uneven


def _unnamed(ms, pick=..., placed=None, where="scan"):
    """The scan with nothing in its names to say which room it is, and the room picked at upload (left out: no field, as
    on a scan from before the pick); `placed`, the upload's placement kept on its record (`where`: on the scan's record,
    or on the map's)."""
    sm = ms.get_map("s1")
    sm["name"] = "Room scan"
    for r in sm["scan"]["rooms"]:
        r["name"] = None
    if pick is not ...:
        sm["scan"]["room_pick"] = pick
    if placed is not None:
        (sm["scan"] if where == "scan" else sm)["placed"] = placed


def _room(h, name: str, pts: list) -> None:
    """A room of the main floor in the house's own metres (room_geometry_m), as an import or a hand correction leaves it."""
    _run(h.data[DOMAIN][DATA_FABRIC].async_correct_room("main", name, {"type": "poly", "points_m": pts}, committed_by="external_import"))


def test_a_picked_room_is_the_one_the_card_opens_on(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _unnamed(ms)
    assert _preview(h, conn)["map_id"] is None, "no field: nothing in the scan says which room, so the card asks, as before"
    _unnamed(ms, None)
    p = _preview(h, conn)
    assert p["map_id"] is None and "pick" not in p, "picked None (Let PadSpan work it out): as before"
    _unnamed(ms, "Kitchen")
    p = _preview(h, conn)
    assert (p["map_id"], p["room"]) == ("n1", "Kitchen") and p["pick"] == {"room": "Kitchen", "state": "traced"}
    assert p["rooms"][0] == {"map_id": "n1", "plan": ms.get_map("n1")["name"], "room": "Kitchen", "score": None, "suggested": True, "picked": True}
    assert p["fit"]["factor"] == [0.85, 0.8] and "warning" not in p
    assert _apply(h, conn, outline="rectangle")["ok"] is True


def test_a_picked_room_is_looked_for_on_the_floors_plans_oldest_first(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _unnamed(ms, "Kitchen")
    g1, n1 = ms.get_map("g1"), ms.get_map("n1")
    g1["floor_id"] = "main"
    _trace(ms, "Kitchen", 0.1, 0.125, 0.5, 0.5, plan="g1")
    g1["created"], n1["created"] = "2026-02-01T00:00:00", "2026-01-01T00:00:00"
    assert _preview(h, conn)["map_id"] == "n1", "the plan the floor started with first"
    g1["created"] = "2025-12-01T00:00:00"
    assert _preview(h, conn)["map_id"] == "g1"
    g1["room_bounds"].pop("Kitchen")
    assert _preview(h, conn)["map_id"] == "n1", "only a plan that traces it"


def test_a_picked_room_is_never_said_to_be_maybe_another_room(monkeypatch, tmp_path, disk):  # noqa: F811
    """The kitchen's scan asked of the pantry (1 x 3 m) would stretch the plan. Unpicked, the warning says it may be
    another room; picked, it is that room, so the warning is about the plan and its tracing alone, still to accept."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _trace(ms, "Pantry", 0.6, 0.125, 0.7, 0.5)
    _room(h, "Pantry", [[6, 1], [7, 1], [7, 4], [6, 4]])
    w = _preview(h, conn, map_id="n1", room="Pantry")["warning"]
    assert w["code"] == "not_this_room" and "another room" in w["message"]
    _unnamed(ms, "Pantry")
    p = _preview(h, conn)
    assert (p["map_id"], p["room"]) == ("n1", "Pantry") and p["pick"]["state"] == "traced"
    w = p["warning"]
    assert w["code"] == "stretch" and "another room" not in w["message"] and "the room picked for this scan" in w["message"], w
    out = _apply(h, conn, room="Pantry", outline="drawn")
    assert out["code"] == "stretch" and out["needs"] == "accept_warning"


def test_the_turn_rule_still_holds_for_a_picked_room(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _uneven(monkeypatch, tmp_path, disk)
    _unnamed(ms, "Kitchen")
    p = _preview(h, conn)
    assert p["pick"]["state"] == "traced" and p["which_way"] is True and len(p["ways"]) == 2, "a near-square room picked: still asked"


@pytest.mark.parametrize("where", ["scan", "map"])
def test_a_turn_the_upload_found_unsure_is_asked_whatever_the_fit_thinks(monkeypatch, tmp_path, disk, where):  # noqa: F811
    """3.4 x 3.0 m on a plan 14 % too big across and 33 % down: the fit reads it one way only (the other would stretch
    the plan 28 %). The upload found its turn unsure, so both are shown and the owner picks; with another room that would
    settle it, still."""
    h, conn, mdl, ms, cal = _uneven(monkeypatch, tmp_path, disk, kitchen=(3.4, 3.0))
    _trace(ms, "Kitchen", 0.1, 0.125, 0.44, 0.5)
    _unnamed(ms, "Kitchen")
    assert "which_way" not in _preview(h, conn), "read one way only"
    _unnamed(ms, "Kitchen", placed={"fit": True, "room": "Kitchen", "picked": True, "turn_unsure": True}, where=where)
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert p["which_way"] is True and [w["turn"] for w in p["ways"]] == [False, True]
    assert p["ways"][0]["factor"] == pytest.approx([1 / 1.14, 1 / 1.33], abs=0.002)
    assert _apply(h, conn, outline="rectangle")["code"] == "which_way" and json.loads(_everything(h, mdl, ms, cal)) == before
    out = _apply(h, conn, outline="rectangle", turn=False)
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([10.0, 8.0], abs=0.02), out
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    _trace(ms, "Den", 0.5, 0.5625, 0.95, 0.8125)
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(4.5, 2.0))], pick="Den")
    p = _preview(h, conn)
    assert p["rooms_used"] and p["which_way"] is True and len(p["ways"]) == 2, "the den would settle it; the upload's doubt still asks"
    _unnamed(ms, "Kitchen", placed={"fit": True, "turn_unsure": False}, where=where)
    assert "which_way" not in _preview(h, conn)


def test_a_picked_room_no_plan_traces_is_refused_plainly_and_nothing_changes(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: the hall is in the house (an import put it there) but traced on no plan of its floor. Its
    outline from the house says nothing about the plan's picture: corrected from it, the plan never settled, and a second
    press shrank it again. Now the check is refused, plainly (trace it, or line the scan up by hand), and nothing changes."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(2.55, 4.8))     # the hall, 3 x 6 m on n1, truly
    _unnamed(ms, "Hall")
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert p["ok"] is False and p["code"] == "no_room", p
    assert "Hall" in p["message"] and "isn't traced on" in p["message"] and "by hand" in p["message"]
    out = _apply(h, conn, room="Hall", outline="drawn")
    assert out["ok"] is False and out["code"] == "no_room", out
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_a_refused_check_still_offers_the_last_corrections_undo(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: corrected (by hand, after a "not traced" refusal), the card opened on the picked room again,
    was refused again, and lost its Undo. A refused check still says the scan's last correction."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _unnamed(ms)                                                    # nothing in its names says which room it is
    t0 = dict(mdl.map_transform("n1"))
    assert _apply(h, conn, outline="scanned")["ok"] is True          # corrected from the kitchen, asked for by name
    ms.get_map("s1")["scan"]["room_pick"] = "Hall"                  # picked: a room no plan traces
    p = _preview(h, conn)
    assert p["ok"] is False and p["code"] == "no_room" and (p.get("undo") or {}).get("map_id") == "n1", p
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    assert mdl.map_transform("n1") == t0, "the plan's size and place back"


def test_a_picked_room_another_plan_traces_opens_there_and_is_refused_on_this_one(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(2.55, 4.8))
    _unnamed(ms, "Hall")
    g1 = ms.get_map("g1")
    g1["floor_id"], g1["created"], ms.get_map("n1")["created"] = "main", "2025-12-01T00:00:00", "2026-01-01T00:00:00"
    _trace(ms, "Hall", 0.6, 0.125, 0.9, 0.875, plan="g1")
    p = _preview(h, conn)
    assert p["map_id"] == "g1" and p["pick"] == {"room": "Hall", "state": "traced"}, "the plan that traces it"
    q = _preview(h, conn, map_id="n1", room="Hall")
    assert q["ok"] is False and q["code"] == "no_room", q


def test_a_pick_on_a_floor_set_up_from_the_robovac_never_resizes_its_map(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-20: on a floor set up from the robovac (its rooms in the house, its own map the only picture), a
    room picked for a scan made the robovac's map the plan to correct, and resized it. A measured map is never resized,
    however it is reached: not by a pick, not by matching, not asked for by id."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(2.55, 4.8))
    _unnamed(ms, "Hall")
    ms.get_map("n1").setdefault("image", {})["original_filename"] = S.ROBOVAC_PICTURE
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert p.get("map_id") != "n1" and all(c["map_id"] != "n1" for c in p.get("rooms") or []), p
    out = _apply(h, conn, map_id="n1", room="Kitchen", outline="drawn")
    assert out["ok"] is False and out["code"] == "measured", out
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_a_pick_of_a_room_since_renamed_or_removed_is_said_and_the_room_found_as_before(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("s1")["scan"]["room_pick"] = "Cooking"                 # the kitchen as it was called at upload
    p = _preview(h, conn)
    assert p["pick"] == {"room": "Cooking", "state": "gone"} and (p["map_id"], p["room"]) == ("n1", "Kitchen") and p["rooms"][0]["suggested"] is True
    _unnamed(ms, "Cooking")
    p = _preview(h, conn)
    assert p["map_id"] is None and p["pick"] == {"room": "Cooking", "state": "gone"}, "nothing else says which: asked, as before"


def test_a_scan_of_several_rooms_has_no_pick(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.data["maps"] = [m for m in ms.data["maps"] if m["id"] != "s1"]
    _scan(ms, mdl, "s1", "Kitchen scan", [("Kitchen", [[0, 0], [3.4, 0], [3.4, 2.4], [0, 2.4]]), (None, [[4, 0], [6, 0], [6, 2], [4, 2]])])
    ms.get_map("s1")["scan"]["room_pick"] = "Hall"
    p = _preview(h, conn)
    assert "pick" not in p and (p["map_id"], p["room"]) == ("n1", "Kitchen"), "found by its name, as before"


def test_another_scans_pick_says_which_room_it_is_of(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", 0.55, 0.6, 0.55 + 3.0 / 8.5, 0.6 + 2.0 / 6.4)
    _scan(ms, mdl, "s2", "Room scan", [(None, _RECT(3.0, 2.0))])
    assert "rooms_used" not in _preview(h, conn), "nothing says which room it is of"
    ms.get_map("s2")["scan"]["room_pick"] = "Den"
    p = _preview(h, conn)
    assert [(r["room"], r["scan_id"]) for r in p["rooms_used"]] == [("Kitchen", "s1"), ("Den", "s2")] and p["joint"]["agree"] is True
