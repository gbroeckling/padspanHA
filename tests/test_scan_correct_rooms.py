"""A plan's stretch learnt from several scanned rooms (scan_correct.py, "Several rooms"; the owner's pick by form,
2026-12-20: "Learn the stretch from several rooms").

One rectangle can't check its own stretch: two scales lay any rectangle on any rectangle at either quarter turn with no
error left. Where more than one scanned room bears on a plan, the plan's two scales come from them together. Held here:
two rooms that agree confirm the stretch; two that disagree are named, each with its own say, and one is left out only
by the owner's tick; the rooms of one scan lie one way round together, their layout saying which; a near-square room
takes the way an elongated one says, while two near-square rooms still ask; a later scan checks a correction already
made, the rooms together offered as a new one, through the same backup, carry-along, ledger and Undo; across and down
within 3 % together are one scale; a room alone is corrected as it always was.
A made-up house only: no real house data.
"""
from __future__ import annotations

import json
import math

import pytest

from custom_components.padspan_ha import fabric_truth as FT
from custom_components.padspan_ha import scan_correct as S
from tests.test_house3d_edit import _DOOR, disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_scan_correct import _apply, _everything, _house, _preview

_RECT = lambda a, b: [[0, 0], [a, 0], [a, b], [0, b]]  # noqa: E731


def _scan(ms, mdl, sid: str, name: str, rooms: list, created: str = "2026-12-19", pick: str | None = None) -> None:
    """A room scan as ws_maps_scan_create stores it, of one room or several in one frame: rooms [(name, outline in
    metres)], its picture its rooms' extent, not placed in the house; `pick`, the room picked for it at its upload (what
    ties a scan to a room on another scan's correction: never its name, review 2026-12-22 B6)."""
    across = max(p[0] for _, P in rooms for p in P)
    down = max(p[1] for _, P in rooms for p in P)
    fr = lambda P: [[round(x / across, 6), round(y / down, 6)] for x, y in P]  # noqa: E731
    ms.data["maps"].append({"id": sid, "name": name, "kind": "scan", "floor_id": "main", "created": created,
                            "image": {"filename": sid + ".png", "width": 400, "height": 300}, "room_bounds": {}, "receivers": [], "beacons": [],
                            "lights": [], "scan": {"rooms": [{"name": n, "points": fr(P)} for n, P in rooms],
                                                   "corners": fr([p for _, P in rooms for p in P]), "room_checked": True,
                                                   **({"room_pick": pick} if pick else {})}})
    mdl.data["map_transforms"][sid] = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": across, "scale_y_m": down, "rotation_rad": 0.0,
                                       "floor_id": "main", "origin_anchored": True}


def _trace(ms, room: str, x0: float, y0: float, x1: float, y1: float, plan: str = "n1") -> None:
    ms.get_map(plan)["room_bounds"][room] = {"type": "poly", "points": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


# n1 (1000 x 800 px) is given 10 x 8 m but truly is 8.5 x 6.4 (the kitchen, 3.4 x 2.4 m, is traced 4 x 3): its den,
# 3.0 x 2.0 m truly, traced from [0.55, 0.6].
_DEN = (0.55, 0.6, 0.55 + 3.0 / 8.5, 0.6 + 2.0 / 6.4)


def _two_rooms(monkeypatch, tmp_path, disk, den=(3.0, 2.0), kitchen=None):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, **({"scan": kitchen} if kitchen else {}))
    _trace(ms, "Den", *_DEN)
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(*den))], pick="Den")
    return h, conn, mdl, ms, cal


def _by(p: dict) -> dict:
    return {r["room"]: r for r in p["rooms_used"]}


def test_two_rooms_that_agree_confirm_the_stretch_and_correct_together(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert [(r["room"], r["scan_id"], r["primary"], r["used"]) for r in p["rooms_used"]] == [("Kitchen", "s1", True, True), ("Den", "s2", False, True)]
    assert p["joint"] == {"rooms": 2, "agree": True, "worst": None, "disagree": []}
    assert p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=1e-3) and p["fit"]["how"] == "measured"
    assert p["fit"]["size"]["rooms"] == 2 and p["fit"]["size"]["agree"] is True and p["fit"]["size"]["stretch"] == pytest.approx(1.0625, abs=1e-3), \
        "drawn 6 % too tall for its width: confirmed by two rooms"
    den = _by(p)["Den"]
    assert den["scan"] == "Den scan" and den["scan_m"] == pytest.approx([3.0, 2.0], abs=1e-3) and den["factor"] == pytest.approx([0.85, 0.8], abs=1e-3)
    assert den["stretch"] is True and den["disagrees"] is False and den["apart_pct"] == pytest.approx([0.0, 0.0], abs=0.1)
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([8.5, 6.4], abs=0.01), out
    led = mdl.data[S.LEDGER]["n1"]
    assert [(r["scan_id"], r["room"], r["used"]) for r in led["rooms"]] == [("s1", "Kitchen", True), ("s2", "Den", True)], "one ledger, both rooms"
    s2 = mdl.map_transform("s2")
    assert (s2["origin_x_m"], s2["origin_y_m"], s2["scale_x_m"], s2["scale_y_m"]) == pytest.approx((0.45 + 8.5 * 0.55, 0.5 + 6.4 * 0.6, 3.0, 2.0), abs=0.005), \
        "the den's scan laid on the den, its size its own"
    assert math.cos(s2["rotation_rad"]) > 0.999
    assert _preview(h, conn)["already"] is True
    assert _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")["undo"]["map_id"] == "n1", "the den's scan says it corrected the plan too"
    back = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert back["ok"] is True and back["left_as_is"] == 0, back
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_two_rooms_that_disagree_are_named_and_one_is_left_out_only_by_its_tick(monkeypatch, tmp_path, disk):  # noqa: F811
    """The den scanned 2.3 m deep where the plan's stretch says 2.0: it says the plan is drawn 8 % too wide, the kitchen
    6 % too tall. Neither is dropped for the owner: both are said, and the tick leaves one out."""
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk, den=(3.0, 2.3))
    p = _preview(h, conn)
    assert p["joint"]["agree"] is False and p["joint"]["disagree"] == ["Kitchen", "Den"] and p["joint"]["worst"] is None, p["joint"]
    by = _by(p)
    assert by["Den"]["used"] is True and by["Den"]["disagrees"] is True and by["Den"]["size"]["stretch"] == pytest.approx(0.85 / 0.92, abs=1e-3)
    assert by["Kitchen"]["size"]["stretch"] == pytest.approx(1.0625, abs=1e-3) and by["Den"]["apart_pct"][1] == pytest.approx(13.9, abs=0.3)
    assert p["fit"]["size"]["agree"] is False and p["fit"]["size"]["rooms"] == 2
    assert p["fit"]["factor"][1] != pytest.approx(0.8, abs=0.01), "both used until the owner says otherwise"
    q = _preview(h, conn, map_id="n1", room="Kitchen", leave_out=["Den"])
    by = _by(q)
    assert by["Den"]["used"] is False and by["Den"]["factor"] == pytest.approx([0.85, 0.92], abs=1e-3), "left out, and still said"
    assert q["joint"] == {"rooms": 1, "agree": True, "worst": None, "disagree": []} and q["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=1e-3)
    s2 = json.dumps(mdl.map_transform("s2"), sort_keys=True)
    out = _apply(h, conn, outline="rectangle", leave_out=["Den"])
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([8.5, 6.4], abs=0.01), out
    assert [(r["room"], r["used"]) for r in mdl.data[S.LEDGER]["n1"]["rooms"]] == [("Kitchen", True), ("Den", False)]
    assert json.dumps(mdl.map_transform("s2"), sort_keys=True) == s2, "a room left out: its scan is not moved"
    assert _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")["undo"] is None, "nor did it correct the plan"


def test_three_rooms_name_the_one_off_the_most(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk, den=(3.0, 2.3))
    _trace(ms, "Study", 0.1, 0.6, 0.1 + 2.0 / 8.5, 0.6 + 3.0 / 6.4)
    _scan(ms, mdl, "s3", "Study scan", [("Study", _RECT(2.0, 3.0))], created="2026-12-18", pick="Study")
    p = _preview(h, conn)
    assert p["joint"]["worst"] == "Den" and "Den" in p["joint"]["disagree"] and p["joint"]["rooms"] == 3, p["joint"]


_UNEVEN = {"scale_x_m": 11.4, "scale_y_m": 10.64}       # n1 truly 10 x 8 m: 14 % too big across, 33 % too big down
_K = (0.1, 0.125, 0.424, 0.5)                          # a near-square kitchen, 3.24 x 3.0 m truly


def _uneven(monkeypatch, tmp_path, disk, kitchen=(3.24, 3.0)):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(*kitchen))
    mdl.data["map_transforms"]["n1"].update(_UNEVEN)
    ms.get_map("n1")["room_bounds"]["Kitchen"]["points"] = [[_K[0], _K[1]], [_K[2], _K[1]], [_K[2], _K[3]], [_K[0], _K[3]]]
    return h, conn, mdl, ms, cal


def test_a_near_square_room_takes_the_way_an_elongated_one_says(monkeypatch, tmp_path, disk):  # noqa: F811
    """Alone, the near-square kitchen could lie either way, so the owner is asked. With the den scanned (4.5 x 2.0 m: it
    can lie only one way, and says the plan is drawn 17 % too tall), the kitchen's way is the one that agrees: no
    question, the plan corrected to its true 10 x 8 m."""
    h, conn, mdl, ms, cal = _uneven(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", 0.5, 0.5625, 0.95, 0.8125)
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(4.5, 2.0))], pick="Den")
    p = _preview(h, conn)
    assert "which_way" not in p and "ways" not in p, "the rooms together say which way"
    assert p["fit"]["factor"] == pytest.approx([1 / 1.14, 1 / 1.33], abs=0.002) and p["joint"]["agree"] is True and p["joint"]["rooms"] == 2
    assert p["fit"]["size"]["stretch"] == pytest.approx(1.1667, abs=0.002)
    alone = _preview(h, conn, map_id="n1", room="Kitchen", leave_out=["Den"])
    assert alone["which_way"] is True and len(alone["ways"]) == 2, "the den unticked: the kitchen alone can't say, and asks"
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([10.0, 8.0], abs=0.02), out


def test_two_near_square_rooms_still_ask(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _uneven(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", 0.55, 0.5, 0.88, 0.8875)                    # 3.3 x 3.1 m truly
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.3, 3.1))], pick="Den")
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert p["which_way"] is True and p["turn"] is None and [w["turn"] for w in p["ways"]] == [False, True]
    laid, turned = p["ways"]
    assert laid["factor"] == pytest.approx([1 / 1.14, 1 / 1.33], abs=0.002) and turned["factor"][0] == pytest.approx(turned["factor"][1], abs=0.002)
    assert laid["size"]["rooms"] == 2 and laid["size"]["agree"] is True, "each way the two rooms agree: they can't say which"
    assert _apply(h, conn, outline="rectangle")["code"] == "which_way" and json.loads(_everything(h, mdl, ms, cal)) == before
    out = _apply(h, conn, outline="rectangle", turn=False)
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([10.0, 8.0], abs=0.02), out
    assert mdl.data[S.LEDGER]["n1"]["turn"] is False


def test_the_rooms_of_one_scan_lie_one_way_round_together(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two near-square rooms, 3.24 x 3.0 m each. As two scans they can't say which way they lie (each way they agree);
    scanned together, in one frame, the den falls on the den only one way round: no question."""
    h, conn, mdl, ms, cal = _uneven(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", 0.55, 0.5, 0.874, 0.875)                    # 3.24 x 3.0 m truly, from (5.5, 4.0)
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.24, 3.0))], pick="Den")
    assert _preview(h, conn)["which_way"] is True, "as two scans: asked"
    ms.data["maps"] = [m for m in ms.data["maps"] if m["id"] not in ("s1", "s2")]
    den = [[x + 4.5, y + 3.0] for x, y in _RECT(3.24, 3.0)]
    _scan(ms, mdl, "s1", "Kitchen scan", [("Kitchen", _RECT(3.24, 3.0)), (None, den)])
    p = _preview(h, conn)
    assert "which_way" not in p, p.get("ways")
    assert [(r["room"], r["scan_id"], r["orient"]) for r in p["rooms_used"]] == [("Kitchen", "s1", 0), ("Den", "s1", 0)], "one scan, one way"
    assert p["fit"]["factor"] == pytest.approx([1 / 1.14, 1 / 1.33], abs=0.002) and p["joint"] == {"rooms": 2, "agree": True, "worst": None, "disagree": []}
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([10.0, 8.0], abs=0.02), out
    st, corner = mdl.map_transform("s1"), FT.placement_metres(mdl.map_transform("n1"), _K[0], _K[1])
    assert (st["origin_x_m"], st["origin_y_m"]) == pytest.approx(corner, abs=0.02) and math.cos(st["rotation_rad"]) > 0.999, \
        "laid so both its rooms fall on theirs, not a half turn round"


def test_a_later_scan_checks_a_correction_already_made(monkeypatch, tmp_path, disk):  # noqa: F811
    """The plan corrected from the kitchen; a den scanned later checks it. 6 % short, it says the plan is still drawn
    6 % too tall, and the two rooms disagree; 1.5 % off, it "agrees within 2 %". Either way the two rooms together are
    offered as a new correction, through the same backup, ledger and Undo."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", *_DEN)
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    corrected = json.loads(_everything(h, mdl, ms, cal))
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.0, 2.0 * 0.94))])
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")
    c = p["check"]
    assert c["agrees"] is False and c["off_pct"] == pytest.approx(6.2, abs=0.1) and c["size"]["stretched"] is True and c["size"]["stretch"] > 1, c
    assert p["joint"]["agree"] is False and p["joint"]["disagree"] == ["Den", "Kitchen"]
    ms.data["maps"] = [m for m in ms.data["maps"] if m["id"] != "s2"]
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.0, 2.0 * 0.985))])
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")
    assert (p["map_id"], p["room"]) == ("n1", "Den")
    assert p["check"]["agrees"] is True and p["check"]["off_pct"] == pytest.approx(1.5, abs=0.1) and p["check"]["from"] == ["Kitchen scan"], p["check"]
    assert [(r["room"], r["scan_id"]) for r in p["rooms_used"]] == [("Den", "s2"), ("Kitchen", "s1")], "the kitchen, from the plan's correction"
    assert p["already"] is False and p["joint"]["agree"] is True
    assert p["fit"]["factor"] == pytest.approx([0.997, 0.997], abs=0.001), "together 0.6 % apart across and down: one scale, a little smaller"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s2", map_id="n1", room="Den", outline="rectangle")
    assert out["ok"] is True, out
    assert {r["scan_id"] for r in mdl.data[S.LEDGER]["n1"]["rooms"]} == {"s1", "s2"}
    assert "check" not in _call(S.ws_scan_correct_preview, h, conn, scan_id="s2"), "a correction it made is not checked against itself"
    back = _call(S.ws_scan_correct_undo, h, conn, map_id="n1")
    assert back["ok"] is True and back["left_as_is"] == 0, back
    now = json.loads(_everything(h, mdl, ms, cal))
    now["maps"]["maps"] = [m for m in now["maps"]["maps"] if m["id"] != "s2"]
    now["model"]["map_transforms"].pop("s2")
    led = corrected["model"].pop(S.LEDGER)
    assert S.LEDGER not in now["model"] and led["n1"]["scan_id"] == "s1", "one Undo: the plan's last correction's"
    assert now == corrected, [k for k in corrected if now[k] != corrected[k]]


def test_across_and_down_within_three_percent_together_are_one_scale(monkeypatch, tmp_path, disk):  # noqa: F811
    """The kitchen alone says 3.7 % between across and down (two scales); with the den, which says none, the rooms
    together say 1.8 %: one scale, the plan's size alone."""
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk, den=(3.0, 2.125), kitchen=_RECT(3.4, 2.46))
    p = _preview(h, conn)
    assert p["fit"]["factor"][0] == p["fit"]["factor"][1] and p["fit"]["size"]["stretched"] is False and p["joint"]["agree"] is True
    alone = _preview(h, conn, map_id="n1", room="Kitchen", leave_out=["Den"])
    assert alone["fit"]["factor"] == pytest.approx([0.85, 0.82], abs=1e-3) and alone["fit"]["how"] == "measured"


def test_a_room_alone_is_corrected_as_it_always_was(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    p = _preview(h, conn)
    assert not {"rooms_used", "joint", "check"} & set(p) and p["fit"]["size"]["rooms"] == 1 and p["fit"]["factor"] == [0.85, 0.8]
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.0, 2.0))])
    assert "rooms_used" not in _preview(h, conn), "a scan of a room not traced on the plan doesn't bear on it"


def test_no_room_ticked_is_refused(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk)
    p = _preview(h, conn, map_id="n1", room="Kitchen", leave_out=["Kitchen", "Den"])
    assert p["ok"] is False and p["code"] == "no_rooms_used"


@pytest.mark.parametrize("name,room", [("Den closet", "Closet"), ("Den", "Den"), ("Den scan", None)], ids=["den-closet", "den", "den-scan"])
def test_an_unplaced_scan_never_joins_a_correction_by_its_name(monkeypatch, tmp_path, disk, name, room):  # noqa: F811
    """Review 2026-12-22 B6: an unplaced scan named "Den closet" (a 0.9 x 1.6 m closet) joined the kitchen's correction
    as the Den, by name only, and took the plan from right to about 8 % wrong. A name says nothing of which room a scan
    measured: with nothing tying it to a room (no pick at its upload, no placement, no correction made from it), the
    kitchen corrects the plan alone, and the scan is offered to the owner to place, by its name."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", *_DEN)
    _scan(ms, mdl, "s9", name, [(room, _RECT(0.9, 1.6))])
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn)
    assert "rooms_used" not in p and p["fit"]["factor"] == [0.85, 0.8], p.get("rooms_used")
    assert p["unplaced"] == [{"scan_id": "s9", "scan": name}]
    out = _apply(h, conn, outline="rectangle")
    assert out["ok"] is True and out["plan_m"]["new"] == pytest.approx([8.5, 6.4], abs=0.01), out
    assert [r["scan_id"] for r in mdl.data[S.LEDGER]["n1"].get("rooms") or [{"scan_id": "s1"}]] == ["s1"]
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    assert json.loads(_everything(h, mdl, ms, cal)) == before


def test_a_scan_placed_in_a_room_joins_whatever_its_name(monkeypatch, tmp_path, disk):  # noqa: F811
    """The same rule from the other side: where a scan is says which room it measured. The den's scan, named for
    nothing, placed over the den as the plan draws it now, joins as the Den and confirms the kitchen's correction; it is
    no longer offered to place."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _trace(ms, "Den", *_DEN)
    _scan(ms, mdl, "s2", "Scan 7", [(None, _RECT(3.0, 2.0))])
    mdl.data["map_transforms"]["s2"].update(origin_x_m=10 * _DEN[0] + 0.2, origin_y_m=8 * _DEN[1] + 0.2)
    p = _preview(h, conn)
    assert [(r["room"], r["scan_id"], r["scan"]) for r in p["rooms_used"]] == [("Kitchen", "s1", "Kitchen scan"), ("Den", "s2", "Scan 7")]
    assert p["joint"]["agree"] is True and p["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=1e-3) and "unplaced" not in p


# ═══ a whole floor, after review (2026-12-21) ═══════════════════════════════════
# The floor fixture of tests/test_scan_open_outline.py (n1 traces the kitchen, g1 the dining room beside it; one scan),
# imported where it is used: that file imports this one.

def _floor_house(monkeypatch, tmp_path, disk, rooms=None):  # noqa: F811
    from tests.test_scan_open_outline import _floor
    return _floor(monkeypatch, tmp_path, disk, rooms=rooms)


def _square_floor(monkeypatch, tmp_path, disk):  # noqa: F811
    """The kitchen on n1 at [1, 1]-[3, 4.8] of the house, the dining room on g1 (moved to start at x = 3) beside it at
    [3, 1]-[5, 4.8]: together 4 x 3.8 m as drawn, near square; one scan round both, 3.4 x 3.6 m."""
    from tests.test_scan_correct_pick import _room
    h, conn, mdl, ms, cal = _floor_house(monkeypatch, tmp_path, disk, rooms=[(None, _RECT(3.4, 3.6))])
    mdl.data["map_transforms"]["g1"]["origin_x_m"] = 3.0
    _trace(ms, "Kitchen", 0.1, 0.125, 0.3, 0.6)
    _trace(ms, "Dining", 0.0, 1 / 4.8, 2 / 6.4, 1.0, plan="g1")
    _room(h, "Kitchen", [[1, 1], [3, 1], [3, 4.8], [1, 4.8]])
    _room(h, "Dining", [[3, 1], [5, 1], [5, 4.8], [3, 4.8]])
    return h, conn, mdl, ms, cal


def test_a_near_square_floor_is_asked_which_way_round_as_one_room_is(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review B3: rooms together on two plans, near square, fit both ways round (as laid, one scale 0.897; turned a
    quarter, 0.85 across and 0.947 down). Neither is taken for the owner: both ways are said, the correction waits for
    his pick, and the way he picks goes to every plan."""
    h, conn, mdl, ms, cal = _square_floor(monkeypatch, tmp_path, disk)
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["floor"]["mode"] == "together", p
    assert p["which_way"] is True and p["turn"] is None and [w["turn"] for w in p["ways"]] == [False, True], p.get("ways")
    laid, turned = p["ways"]
    assert laid["factor"] == pytest.approx([0.897, 0.897], abs=0.002) and turned["factor"] == pytest.approx([0.85, 0.947], abs=0.002)
    assert all(w["overlay"]["drawn"] and w["overlay"]["scanned"] for w in p["ways"]), "each way drawn on the first plan's picture"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
    assert out["code"] == "which_way" and json.loads(_everything(h, mdl, ms, cal)) == before, out
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", turn=True)
    assert q["which_way"] is False and q["turn"] is True and q["fit"]["factor"] == pytest.approx([0.85, 0.947], abs=0.002)
    by = {r["map_id"]: r for r in q["floor"]["plans"]}
    assert by["g1"]["factor"] == pytest.approx([0.85, 0.947], abs=0.002), "the way picked, every plan"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", turn=True)
    assert out["ok"] is True, out
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"]] == pytest.approx([8.5, 8.0 * 3.6 / 3.8], abs=0.02)
    assert mdl.data[S.LEDGER]["n1"]["turn"] is True, "kept with the correction, as one room's"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="g1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


def test_a_floor_corrected_together_judges_each_plans_stretch_on_its_own_picture(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review C3. The floor's factors (85 % across, 80 % down) leave a metre 6 % more of a square-pixelled picture one
    way: nothing said of the floor as a whole. But on g1, whose metre already takes 15 % less of its picture across than
    down, they would leave 25 %: said, naming g1. The other way round: a floor stretched 31 % (85 %, 65 %) squares two
    pictures whose metre takes 31 % more of them across than down: no warning, where the floor as a whole said one."""
    h, conn, mdl, ms, cal = _floor_house(monkeypatch, tmp_path, disk)
    ms.get_map("g1")["image"]["width"] = 544
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["floor"]["mode"] == "together", p
    w = p.get("warning") or {}
    assert w.get("code") == "stretch" and "it would stretch " + ms.get_map("g1")["name"] + ":" in w["message"] and "25%" in w["message"], w
    ms.get_map("g1")["image"]["width"] = 640
    assert "warning" not in _call(S.ws_scan_correct_preview, h, conn, scan_id="s3"), "square pixels: nothing to say"
    ms.data["maps"] = [m for m in ms.data["maps"] if m["id"] != "s3"]
    _scan(ms, mdl, "s3", "Floor scan", [(None, _RECT(5.95, 1.95))])
    ms.get_map("s3")["scan"]["room_pick"] = ["Kitchen", "Dining"]
    ms.get_map("n1")["image"]["width"], ms.get_map("g1")["image"]["width"] = 1308, 837
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["fit"]["factor"] == pytest.approx([0.85, 0.65], abs=0.01) and "warning" not in p, p.get("warning")


def _floor_plans(g1_turn_deg: float) -> list[dict]:
    """n1 as in the floor fixture (10 x 8 m, the kitchen at [1, 1]-[5, 4] of the house), and a plan of the dining room
    beside it at [5, 1]-[8, 4], its picture turned `g1_turn_deg` on the floor (square pixels either way)."""
    from custom_components.padspan_ha import fabric_truth
    n1 = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 10.0, "scale_y_m": 8.0, "rotation_rad": 0.0}
    a = math.radians(g1_turn_deg)
    g1 = {"origin_x_m": 0.0, "origin_y_m": 0.0, "scale_x_m": 4.8, "scale_y_m": 6.4, "rotation_rad": a}
    at = fabric_truth.placement_metres(g1, 0.5, 0.5)
    g1.update(origin_x_m=6.5 - at[0], origin_y_m=2.5 - at[1])             # its picture's middle on the dining room's
    dining = [[5, 1], [8, 1], [8, 4], [5, 4]]
    return [{"map_id": "n1", "t": n1, "img": (1000, 800), "traced": [[[0.1, 0.125], [0.5, 0.125], [0.5, 0.5], [0.1, 0.5]]], "used": True},
            {"map_id": "g1", "t": g1, "img": (480, 640), "traced": [[list(S._frac(g1, p)) for p in dining]], "used": True}]  # noqa: SLF001


@pytest.mark.parametrize("deg", [90.0, -90.0, 180.0, 88.0])
def test_a_plan_turned_a_quarter_on_the_floor_takes_the_floors_two_factors_on_its_own_axes(deg):
    """Review C4: "corrected together, by the same amount" holds for a plan turned a quarter (or half) turn on the floor:
    its across runs along the floor's down, so it takes the floor's down factor across. Only a plan turned off the
    floor's axes takes one scale, and says so (`turned`)."""
    geo = S._floor_geometry(_floor_plans(deg), [(0, _RECT(5.95, 2.4))], 0)  # noqa: SLF001
    assert geo["mode"] == "together" and geo["whole"]["factor"] == pytest.approx([0.85, 0.8], abs=0.005)
    g1 = geo["plans"]["g1"]
    quarter = round(deg / 90) % 2
    assert g1["fit"]["factor"] == pytest.approx([0.8, 0.85] if quarter else [0.85, 0.8], abs=0.005) and g1["turned"] is False, g1["fit"]["factor"]
    assert g1["match"] > 0.95 and geo["plans"]["n1"]["fit"]["factor"] == pytest.approx([0.85, 0.8], abs=0.005)
    off = S._floor_geometry(_floor_plans(deg + 10), [(0, _RECT(5.95, 2.4))], 0)["plans"]["g1"]  # noqa: SLF001
    assert off["turned"] is True and off["fit"]["factor"][0] == pytest.approx(off["fit"]["factor"][1]), "off the axes: one scale"


def test_a_floors_rooms_and_each_plans_moves_are_worked_out_off_the_event_loop(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review C5: the rooms under a placed scan (each drawn on a 10 cm grid) and each plan's moves (every item against
    every room of the floor) are worked out in the executor, never on the event loop."""
    from custom_components.padspan_ha import plan_carry as PC
    from custom_components.padspan_ha import roomplan_import as RP
    h, conn, mdl, ms, cal = _floor_house(monkeypatch, tmp_path, disk)
    ran, inside = [], []
    real = h.async_add_executor_job

    async def ex(fn, *args):
        ran.append(getattr(fn, "__name__", ""))
        inside.append(True)
        try:
            return await real(fn, *args)
        finally:
            inside.pop()
    h.async_add_executor_job = ex
    fill, moves = RP._fill, PC.moves_between  # noqa: SLF001

    def fill_guarded(*a, **k):
        assert inside, "rooms drawn on a grid on the event loop"
        return fill(*a, **k)

    def moves_guarded(*a, **k):
        assert inside, "a plan's moves worked out on the event loop"
        return moves(*a, **k)
    monkeypatch.setattr(RP, "_fill", fill_guarded)
    monkeypatch.setattr(PC, "moves_between", moves_guarded)
    ms.get_map("s3")["scan"]["room_pick"] = None
    mdl.data["map_transforms"]["s3"].update({"origin_x_m": 1.525, "origin_y_m": 1.3})      # placed where it truly lies
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["room"] == "Kitchen + Dining" and sum(p["changes"].values()) > 0, p
    assert {"_rooms_under", "_floor_geometry", "_floor_moves"} <= set(ran), ran
