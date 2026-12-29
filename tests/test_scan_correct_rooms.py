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
from tests.test_scan_correct import _apply, _apply_any, _everything, _house, _preview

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
    assert p["placing"]["left"] == [{"scan_id": "s2", "scan": "Den scan"}] and p["placing"]["others"] == [], "named on the card: not placed yet"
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
    assert (s2["origin_x_m"], s2["origin_y_m"], s2["rotation_rad"], s2["scale_x_m"], s2["scale_y_m"]) == (0.0, 0.0, 0.0, 3.0, 2.0), \
        "the den's scan, placed nowhere and tied to the den only by its pick, is left for its own press (never laid by the kitchen's)"
    assert led["left"] == ["s2"] and "scan:s2" not in led["placements"]
    assert _preview(h, conn)["already"] is True
    u = _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")["undo"]
    assert u["map_id"] == "n1" and u["placed"] == "left", "the den's scan says it corrected the plan too, and was left where it was"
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
    out = _apply_any(h, conn, scan_id="s2", map_id="n1", room="Den", outline="rectangle")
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


# ═══ where a scan lies (review 2026-12-29: another room's correction laid a placed scan again, half round) ═══════
# Where a scan lies is decided once, by its upload's placing or the owner's line-up: a correction carries a placed scan
# with the plan (its turn kept, its middle to where the plan now puts the picture's spot under it), lays afresh only the
# scan pressed where it does not yet lie on its room (a tie in how it lies asked, never picked), and leaves an unplaced
# scan of another room for its own press. The ledger says which, for each scan; one Undo puts every one back.

# A lounge beside n1's kitchen, truly 3.6 x 5.2 m, traced at n1's wrong scale (10 x 8 m given, 8.5 x 6.4 true).
_LOUNGE = (0.54, 0.1, 0.54 + 3.6 / 0.85 / 10, 0.1 + 5.2 / 0.8 / 8)
# One outline round the lounge and a 1.4 x 2.6 m strip of hall: an L, bigger than the traced lounge (the shape of a
# living room and kitchen scanned as one outline, matched to one traced room).
_LOUNGE_AND_HALL = [[0, 0], [5.0, 0], [5.0, 5.2], [1.4, 5.2], [1.4, 2.6], [0, 2.6]]
_TURNS = [0, 1, 2, 3]
_TURN_IDS = ["as_laid", "quarter", "half", "three_quarters"]


def _placed(mdl, sid: str, turn: float, at_own: tuple, at_house: tuple) -> None:
    """A scan as its upload placed it: the spot `at_own` of its own metres at `at_house`, turned `turn`."""
    st, c, s = mdl.map_transform(sid), math.cos(turn), math.sin(turn)
    st.update(origin_x_m=at_house[0] - (at_own[0] * c - at_own[1] * s), origin_y_m=at_house[1] - (at_own[0] * s + at_own[1] * c),
              rotation_rad=turn)


def _middle_m(ms, mdl, sid: str) -> tuple:
    """The middle of a scan's room outline where it lies in the house."""
    _, rooms, big = S._scan_rooms(ms, mdl, sid)  # noqa: SLF001
    t = mdl.map_transform(sid)
    return S._middle([FT.placement_metres(t, x / t["scale_x_m"], y / t["scale_y_m"]) for x, y in rooms[big][1]])  # noqa: SLF001


def _same_turn(a: float, b: float) -> bool:
    return math.cos(a - b) > math.cos(math.radians(0.01))


def _lounge_house(monkeypatch, tmp_path, disk, k: int):  # noqa: F811
    """The kitchen's house, the lounge traced beside it, and its scan (the L) placed by its upload with its lounge part on
    the traced lounge, turned k quarter turns."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _trace(ms, "Lounge", *_LOUNGE)
    _scan(ms, mdl, "s3", "Lounge and hall scan", [(None, _LOUNGE_AND_HALL)])
    x0, y0, x1, y1 = _LOUNGE
    _placed(mdl, "s3", k * math.pi / 2, (1.4 + 1.8, 2.6), ((x0 + x1) * 5, (y0 + y1) * 4))
    return h, conn, mdl, ms, cal


@pytest.mark.parametrize("k", _TURNS, ids=_TURN_IDS)
def test_another_rooms_correction_carries_a_placed_scan_and_never_lays_it_again(monkeypatch, tmp_path, disk, k):  # noqa: F811
    """A scan that bears on the plan by where it lies keeps where it lies: the kitchen's correction carries it with the
    plan (its middle to where the plan now puts the spot of the picture under it), its turn kept exactly, at every
    quarter turn its upload laid it. Never turned, never centred on a room it only partly covers (the owner's house,
    2026-12-27: a scan of the living room and kitchen in one outline, joined to the Laundry's correction, was laid half
    round and 15 m off). The ledger says it was carried, and one Undo puts every record back."""
    h, conn, mdl, ms, cal = _lounge_house(monkeypatch, tmp_path, disk, k)
    before = json.loads(_everything(h, mdl, ms, cal))
    turn0, mid0 = mdl.map_transform("s3")["rotation_rad"], _middle_m(ms, mdl, "s3")
    spot = S._frac(mdl.map_transform("n1"), mid0)  # noqa: SLF001
    p = _preview(h, conn)
    assert "s3" in [r["scan_id"] for r in p["rooms_used"]], "it bears on the plan, by where it lies"
    assert _apply(h, conn, outline="rectangle", accept_warning=True)["ok"] is True
    st = mdl.map_transform("s3")
    assert _same_turn(st["rotation_rad"], turn0), "its turn is kept"
    to = FT.placement_metres(mdl.map_transform("n1"), *spot)
    assert _middle_m(ms, mdl, "s3") == pytest.approx(to, abs=0.002), "carried with the plan, not laid again"
    assert math.dist(mid0, to) > 0.05, "the plan moved under it: carried, not merely left"
    led = mdl.data[S.LEDGER]["n1"]
    assert led["placements"]["scan:s3"]["why"] == "carried" and led["placements"]["scan"]["why"] == "laid"
    said = [o for o in p["placing"]["others"] if o["scan_id"] == "s3"]
    assert said and said[0]["moved_m"] == pytest.approx(math.dist(mid0, to), abs=0.002), "the card says how far it moves"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


@pytest.mark.parametrize("k", [0, 2], ids=["as_laid", "half"])
def test_the_pressed_scan_keeps_the_way_its_upload_laid_it(monkeypatch, tmp_path, disk, k):  # noqa: F811
    """A rectangle fits its room either way round alike. Its upload laid it on its room one way (by the house's doors,
    or the owner's answer); the correction changes the plan's size, never which wall the scan's door is on: it is
    carried, its turn kept, and nothing is asked."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(3.4, 2.4))
    _placed(mdl, "s1", k * math.pi / 2, (1.7, 1.2), (3.0, 2.5))
    mid0 = _middle_m(ms, mdl, "s1")
    spot = S._frac(mdl.map_transform("n1"), mid0)  # noqa: SLF001
    p = _preview(h, conn)
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", room="Kitchen", outline="rectangle")["ok"] is True, \
        "nothing asked: no way round to pick"
    assert _same_turn(mdl.map_transform("s1")["rotation_rad"], k * math.pi / 2), "its turn is kept"
    assert _middle_m(ms, mdl, "s1") == pytest.approx(FT.placement_metres(mdl.map_transform("n1"), *spot), abs=0.002), "carried with the plan"
    assert "which_lay" not in p and p["placing"]["scan"]["why"] == "carried", p.get("placing")
    assert mdl.data[S.LEDGER]["n1"]["placements"]["scan"]["why"] == "carried"
    assert _call(S.ws_scan_correct_preview, h, conn, scan_id="s1")["undo"]["placed"] == "carried"


def test_a_scan_laid_afresh_asks_which_way_round_where_ways_tie(monkeypatch, tmp_path, disk):  # noqa: F811
    """Not placed, the scan pressed is laid on its room by the fit. A rectangle covers it as well either way round, so
    the fit can't say which wall its door is on: both ways are shown (each drawn, with where the scan's own picture
    would lie) and the correction waits for the owner's pick, which it then takes."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(3.4, 2.4))
    before = json.loads(_everything(h, mdl, ms, cal))
    p = _preview(h, conn, map_id="n1", room="Kitchen", outline="rectangle")
    assert p["which_lay"] is True and p["lay"] is None and p["placing"]["scan"]["why"] == "laid"
    assert [w["lay"] for w in p["lays"]] == [0, 2] and all(w["match"] >= p["lays"][0]["match"] - S.TIE for w in p["lays"])
    for w in p["lays"]:
        ov = w["overlay"]
        assert len(ov["drawn"]) == 4 and len(ov["scanned"]) == 4 and len(ov["picture"]) == 3, ov
    tl = [w["overlay"]["picture"][0] for w in p["lays"]]
    assert math.dist(*tl) > 0.2, "the scan's picture lies another way round in each"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", room="Kitchen", outline="rectangle")
    assert out["ok"] is False and out["code"] == "which_way" and out["why"] == "which_lay", out
    assert json.loads(_everything(h, mdl, ms, cal)) == before, "nothing done until he picks"
    assert _preview(h, conn, map_id="n1", room="Kitchen", outline="rectangle", lay=2)["which_lay"] is False
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", room="Kitchen", outline="rectangle", lay=2)["ok"] is True
    st = mdl.map_transform("s1")
    assert math.cos(st["rotation_rad"]) < -0.9999 and (st["origin_x_m"], st["origin_y_m"]) == pytest.approx((4.7, 3.7), abs=0.002), \
        "laid the way he picked: half round, on the room"
    led = mdl.data[S.LEDGER]["n1"]
    assert led["placements"]["scan"]["why"] == "laid" and led["lay"] == 2
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    assert json.loads(_everything(h, mdl, ms, cal)) == before


@pytest.mark.parametrize("joined", [False, True], ids=["alone", "with_another_scan"])
@pytest.mark.parametrize("i", [0, 1], ids=["first_way", "second_way"])
def test_the_owners_pick_of_how_the_scan_lies_is_the_way_it_is_written(monkeypatch, tmp_path, disk, joined, i):  # noqa: F811
    """Review 2026-12-29 A1: with another scan joining the correction (the lounge's, placed on its room), his pick of how
    his scan lies was replaced by the fit's first try, while the ledger kept his pick. His pick is the one value every
    later step reads: the card draws it, the scan is written so, the ledger says it; alone or with other scans, each way."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(3.4, 2.4))
    if joined:
        _trace(ms, "Lounge", *_LOUNGE)
        _scan(ms, mdl, "s3", "Lounge and hall scan", [(None, _LOUNGE_AND_HALL)])
        x0, y0, x1, y1 = _LOUNGE
        _placed(mdl, "s3", 0.0, (3.2, 2.6), ((x0 + x1) * 5, (y0 + y1) * 4))
    kw = {"map_id": "n1", "room": "Kitchen", "outline": "rectangle"}
    p = _preview(h, conn, **kw)
    assert bool(p.get("rooms_used")) is joined and p["which_lay"] is True and len(p["lays"]) == 2, p.get("lays")
    way = p["lays"][i]
    q = _preview(h, conn, **kw, lay=way["lay"])
    assert q["which_lay"] is False and q["lay"] == way["lay"]
    assert q["overlay"]["scanned"] == way["overlay"]["scanned"], "the card draws the way he picked"
    n1 = dict(mdl.map_transform("n1"))             # the card draws on the plan as it stands before the press
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", **kw, lay=way["lay"], accept_warning=True)["ok"] is True
    st = mdl.map_transform("s1")
    corners = [[round(v, 4) for v in S._frac(n1, FT.placement_metres(st, *c))] for c in ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0))]  # noqa: SLF001
    assert all(math.dist(a, b) < 0.002 for a, b in zip(corners, way["overlay"]["picture"])), (corners, way["overlay"]["picture"])
    assert mdl.data[S.LEDGER]["n1"]["lay"] == way["lay"]


@pytest.mark.parametrize("k", [1, 3], ids=["quarter", "three_quarters"])
def test_a_scan_a_quarter_off_its_long_room_is_not_carried_off_it(monkeypatch, tmp_path, disk, k):  # noqa: F811
    """Review 2026-12-29 B4: the kitchen (3.4 x 2.4 m) placed over its room with its long side down, where the room's long
    side runs across. It covers half the room, but no plan corrected from it can have it lie that way round: carried, it
    would stay a quarter turn off the room the plan is corrected to. So it doesn't lie on its room yet: its press lays
    it, the plan and the scan agreeing, and the tie in how it lies (its door on which long wall) is asked."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk, scan=_RECT(3.4, 2.4))
    _placed(mdl, "s1", k * math.pi / 2, (1.7, 1.2), (3.0, 2.5))
    p = _preview(h, conn, map_id="n1", room="Kitchen", outline="rectangle")
    assert p["placing"]["scan"]["why"] == "laid" and p["which_lay"] is True, p.get("placing")
    assert abs(abs(p["placing"]["scan"]["turned_deg"]) - 90) < 0.5, "the card is told it turns (recheck C-a)"
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    assert abs(math.cos(mdl.map_transform("s1")["rotation_rad"] - k * math.pi / 2)) < 0.01, "turned a quarter onto its room"
    assert S.overlap(_scan_m(mdl, "s1", _RECT(3.4, 2.4)), _room_m(ms, mdl)) > 0.95, "the scan and the corrected room agree"


def _bay_mid(P: list) -> tuple:
    """The middle of a bay's outer edge: the two corners furthest from the outline's middle."""
    c = S._middle(P)  # noqa: SLF001
    far = sorted(P, key=lambda q: -math.dist(q, c))[:2]
    return ((far[0][0] + far[1][0]) / 2, (far[0][1] + far[1][1]) / 2)


@pytest.mark.parametrize("outline", ["scanned", "rectangle"])
@pytest.mark.parametrize("k", [0, 2], ids=["as_laid", "half"])
def test_a_carried_scan_is_drawn_and_given_to_its_room_where_it_is_written(monkeypatch, tmp_path, disk, k, outline):  # noqa: F811
    """Review 2026-12-29 B3: the kitchen's scan, its bay on one long wall, placed on its room by its upload with the bay
    north or south: carried, it keeps that wall. The card draws it there, and the room's outline taken from it ("as
    scanned", or its rectangle) is the scan where it is written, never the fit's own try with the bay on the other wall."""
    from tests.test_scan_correct import _BAY
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _placed(mdl, "s1", k * math.pi / 2, (1.7, 1.2), (3.0, 2.5))
    t0 = dict(mdl.map_transform("n1"))
    p = _preview(h, conn, map_id="n1", room="Kitchen", outline=outline)
    assert p["placing"]["scan"]["why"] == "carried"
    bay0 = _bay_mid(_scan_m(mdl, "s1", _BAY))
    drawn = [FT.placement_metres(t0, *f) for f in p["overlay"]["scanned"]]
    assert math.dist(_bay_mid(drawn), bay0) < 0.2, "the card draws the bay where the scan has it"
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", room="Kitchen", outline=outline)["ok"] is True
    scan, room = _scan_m(mdl, "s1", _BAY), _room_m(ms, mdl)
    if outline == "scanned":
        assert math.dist(_bay_mid(room), _bay_mid(scan)) < 0.02, "the room takes its bay from the scan as written"
    assert S.overlap(scan, room) > (0.98 if outline == "scanned" else 0.9), "the room's outline is the scan where it lies"


def _room_m(ms, mdl, room: str = "Kitchen", plan: str = "n1") -> list:
    return S._on_plan(mdl.map_transform(plan), ms.get_map(plan)["room_bounds"][room]["points"])  # noqa: SLF001


def _scan_m(mdl, sid: str, P: list) -> list:
    st = mdl.map_transform(sid)
    return [FT.placement_metres(st, x / st["scale_x_m"], y / st["scale_y_m"]) for x, y in P]


@pytest.mark.parametrize("joined", [False, True], ids=["alone", "with_another_room"])
@pytest.mark.parametrize("k", _TURNS, ids=_TURN_IDS)
def test_a_placed_scan_says_which_way_round_it_lies_and_his_answer_turns_it(monkeypatch, tmp_path, disk, k, joined):  # noqa: F811
    """Review 2026-12-29 B4: the near-square kitchen (3.24 x 3.0 m) on a plan off unevenly fits either way round, and each
    way gives the plan another size. Placed on its room, the scan already says which way round it lies: that way is taken
    (said, not asked), the plan corrected so, the scan carried, the two agreeing. His other answer is his press: the plan
    corrected that way and the scan turned with it, never left a quarter turn off the room he said. Alone, and with the
    den's near-square room beside it (the rooms together can't say either)."""
    h, conn, mdl, ms, cal = _uneven(monkeypatch, tmp_path, disk)
    if joined:
        _trace(ms, "Den", 0.55, 0.5, 0.88, 0.8875)                # 3.3 x 3.1 m truly
        _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.3, 3.1))], pick="Den")
    _placed(mdl, "s1", k * math.pi / 2, (1.62, 1.5), ((_K[0] + _K[2]) / 2 * 11.4, (_K[1] + _K[3]) / 2 * 10.64))
    p = _preview(h, conn, map_id="n1", room="Kitchen", outline="drawn")
    assert bool(p.get("rooms_used")) is joined
    assert p["which_way"] is False and p["turn_placed"] is True and p["turn"] is (k % 2 == 1), (p.get("which_way"), p.get("turn"))
    as_laid = [1 / 1.14, 1 / 1.33] if k % 2 == 0 else [3.0 / 3.6936, 3.24 / 3.99]
    assert p["fit"]["factor"] == pytest.approx(as_laid, abs=0.003), "the plan corrected the way the scan lies"
    assert p["placing"]["scan"]["why"] == "carried"
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", room="Kitchen", outline="drawn")["ok"] is True
    assert _same_turn(mdl.map_transform("s1")["rotation_rad"], k * math.pi / 2), "carried, its turn kept"
    assert S.overlap(_scan_m(mdl, "s1", _RECT(3.24, 3.0)), _room_m(ms, mdl)) > 0.95, "the scan and the corrected room agree"
    assert "turn" not in mdl.data[S.LEDGER]["n1"], "not an answer of his"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    out = _apply_any(h, conn, scan_id="s1", map_id="n1", room="Kitchen", outline="drawn", turn=not p["turn"])
    assert out["ok"] is True, out
    assert out["plan_m"]["new"] != pytest.approx(p["fit"]["plan_m"]["new"], abs=0.05), "corrected the way he said"
    st = mdl.map_transform("s1")
    assert abs(math.cos(st["rotation_rad"] - k * math.pi / 2)) < 0.01, "turned a quarter with his answer"
    assert S.overlap(_scan_m(mdl, "s1", _RECT(3.24, 3.0)), _room_m(ms, mdl)) > 0.95, "the scan and the corrected room agree"
    led = mdl.data[S.LEDGER]["n1"]
    assert led["turn"] is (not p["turn"]) and led["placements"]["scan"]["why"] == "laid"


def test_a_scan_whose_shape_says_how_it_lies_is_laid_with_no_question(monkeypatch, tmp_path, disk):  # noqa: F811
    """The kitchen traced with its bay, as the scan has it: only one way round covers it, so nothing is asked."""
    from tests.test_scan_correct import _BAY
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    ms.get_map("n1")["room_bounds"]["Kitchen"]["points"] = [[round(0.1 + x / 0.85 / 10, 5), round(0.125 + y / 0.8 / 8, 5)] for x, y in _BAY]
    p = _preview(h, conn, map_id="n1", room="Kitchen", outline="scanned")
    assert "which_lay" not in p and "lays" not in p and p["placing"]["scan"]["why"] == "laid", p.get("lays")


def test_an_unplaced_scan_of_another_room_is_left_for_its_own_press_and_listed(monkeypatch, tmp_path, disk):  # noqa: F811
    """The den's scan, its room picked at its upload but placed nowhere, says the den's size, and the kitchen's
    correction uses it; it never lays it (nor decides its way round): it is left where it is, named on the card as not
    placed yet, and its own press then lays it. A placed scan beside it is carried; each is said and kept in the ledger."""
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk)
    _trace(ms, "Lounge", *_LOUNGE)
    _scan(ms, mdl, "s3", "Lounge and hall scan", [(None, _LOUNGE_AND_HALL)])
    x0, y0, x1, y1 = _LOUNGE
    _placed(mdl, "s3", 0.0, (3.2, 2.6), ((x0 + x1) * 5, (y0 + y1) * 4))
    den0 = json.dumps(mdl.map_transform("s2"), sort_keys=True)
    p = _preview(h, conn)
    assert p["placing"]["left"] == [{"scan_id": "s2", "scan": "Den scan"}]
    assert [o["scan_id"] for o in p["placing"]["others"]] == ["s3"]
    assert _apply(h, conn, outline="rectangle", accept_warning=True)["ok"] is True
    led = mdl.data[S.LEDGER]["n1"]
    assert json.dumps(mdl.map_transform("s2"), sort_keys=True) == den0 and led["left"] == ["s2"]
    assert {k: v.get("why") for k, v in led["placements"].items()} == {"plan": None, "scan": "laid", "scan:s3": "carried"}
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")
    assert q["undo"]["placed"] == "left" and q["placing"]["scan"]["why"] == "laid"
    out = _apply_any(h, conn, scan_id="s2", map_id="n1", room="Den")
    assert out["ok"] is True and out["placed"]["room"] == "Den", ("its own press lays it", out)


def test_a_line_up_on_a_plan_already_right_places_the_scan_alone(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-29 B5: lining the scan up by hand on a drawn plan that already has its size was refused as "already
    the size". His line-up still says where the scan lies: only the scan goes there (its own backup, ledger with his
    line-up, Undo), the plan and everything on it staying."""
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    assert _apply(h, conn, outline="rectangle", lay=0)["ok"] is True
    before = json.loads(_everything(h, mdl, ms, cal))
    turn0 = mdl.map_transform("s1")["rotation_rad"]
    hand = {"with": "n1", "overlay": {"factor": [1.0, 1.0], "turn_rad": math.pi, "at": [0.3, 0.3125]}}
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s1", hand=hand)
    assert p["already"] is True and p["placing"]["scan"]["why"] == "lined up", p.get("placing")
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s1", map_id="n1", hand=hand)
    assert out["ok"] is True and out["moved"] == {} and abs(abs(out["placed"]["turned_deg"]) - 180.0) < 0.5, out
    assert math.cos(mdl.map_transform("s1")["rotation_rad"] - turn0) < -0.9999, "where he lined it up: half round"
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now["model"]["map_transforms"]["n1"] == before["model"]["map_transforms"]["n1"] and now["fabric"] == before["fabric"], "nothing else moves"
    led = mdl.data[S.LEDGER]["s1"]
    assert led["placements"]["plan"]["why"] == "lined up" and led["hand"]["with"] == "n1" and "overlay" in led["hand"]
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="s1")["ok"] is True
    assert json.loads(_everything(h, mdl, ms, cal)) == before


def test_a_left_scan_is_placed_by_its_own_press_once_the_plan_is_right(monkeypatch, tmp_path, disk):  # noqa: F811
    """Review 2026-12-29 B5: the den's scan, left by the kitchen's correction, could not be placed: once the plan was
    right its own press was refused as "already the size". Placing a scan is its own act, never a size correction: its
    tie in how it lies is asked, then only the scan moves, laid on the den, with its own backup, ledger and Undo; the plan
    and everything on it stay. Placed, a second press has nothing to do."""
    h, conn, mdl, ms, cal = _two_rooms(monkeypatch, tmp_path, disk)
    assert _apply(h, conn, outline="rectangle")["ok"] is True and mdl.data[S.LEDGER]["n1"]["left"] == ["s2"]
    before = json.loads(_everything(h, mdl, ms, cal))
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")
    assert q["already"] is True and q["placing"]["scan"]["why"] == "laid" and q["which_lay"] is True, q.get("placing")
    kw = {"scan_id": "s2", "map_id": "n1", "room": "Den"}
    out = _call(S.ws_scan_correct_apply, h, conn, **kw)
    assert out["code"] == "which_way" and out["why"] == "which_lay" and json.loads(_everything(h, mdl, ms, cal)) == before, out
    way = q["lays"][-1]
    out = _call(S.ws_scan_correct_apply, h, conn, **kw, lay=way["lay"])
    assert out["ok"] is True and out["moved"] == {} and out["placed"]["room"] == "Den" and out["placed"]["moved_m"] is None, out
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now["model"]["map_transforms"]["n1"] == before["model"]["map_transforms"]["n1"], "the plan stays"
    assert {k: v for k, v in now["cal"].items()} == before["cal"] and now["fabric"] == before["fabric"], "nothing else moves"
    den = S._on_plan(mdl.map_transform("n1"), ms.get_map("n1")["room_bounds"]["Den"]["points"])  # noqa: SLF001
    assert S.overlap(_scan_m(mdl, "s2", _RECT(3.0, 2.0)), den) > 0.95, "laid on the den"
    led = mdl.data[S.LEDGER]["s2"]
    assert led["placements"]["plan"]["why"] == "laid" and led["on"] == "n1" and led["room"] == "Den" and led["lay"] == way["lay"]
    q2 = _call(S.ws_scan_correct_preview, h, conn, scan_id="s2")
    assert q2["undo"]["placed_on"] == "Den" and q2["undo"]["placed"] == "laid" and q2["placing"]["scan"]["why"] == "carried"
    from custom_components.padspan_ha import scan_history as SH
    rows = SH._ledger_rows(mdl, ms, "s2")  # noqa: SLF001
    assert [r["map_id"] for r in rows] == ["n1"], ("the kitchen's correction it helped, never itself: placed (recheck C-c)", rows)
    assert _call(S.ws_scan_correct_apply, h, conn, **kw)["code"] == "already", "placed: nothing more to do"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id=q2["undo"]["map_id"])["ok"] is True
    assert json.loads(_everything(h, mdl, ms, cal)) == before


def _lounge_records(h, mdl, ids: tuple) -> None:
    """Each lounge scan's record (scan_history), as its upload kept it: its walls and outline (the L) in fractions of its
    picture, its placement as added, one place (the first's). Two captures (one 4 cm off along a wall)."""
    from custom_components.padspan_ha import scan_history as SH
    from custom_components.padspan_ha.const import DATA_SCAN_HISTORY, DOMAIN
    recs = {}
    for i, sid in enumerate(ids):
        t = mdl.map_transform(sid)
        f = lambda x, y, t=t: [round(x / t["scale_x_m"], 5), round(y / t["scale_y_m"], 5)]  # noqa: E731
        P = [(x, y + (0.04 if i and y == 0 else 0.0)) for x, y in _LOUNGE_AND_HALL]
        walls = [{"w": f(*P[j - 1]) + f(*P[j]), "foot": 0.0, "top": 2.5, "q": "high"} for j in range(len(P))]
        recs[f"imp_{sid}"] = {"id": f"imp_{sid}", "map_id": sid, "at": f"2026-12-2{i}T00:00:00Z", "name": sid, "file": "json", "app": "RoomPlan",
                              "sha": f"sha_{sid}", "floor_id": "main", "level": None, "levels": [], "rooms": ["Lounge"],
                              "placement": {k: t[k] for k in ("origin_x_m", "origin_y_m", "scale_x_m", "scale_y_m", "rotation_rad")},
                              "outlines": [[f(*p) for p in P]], "s3": {"walls": walls, "doors": [], "openings": [], "floors": [], "sections": [], "objects": []},
                              "rescan_of": None, "corrected": [], "place": f"imp_{ids[0]}"}
    hs = SH.ScanHistoryStore(h)
    hs.data = {SH.KEY: recs, "scan_places": {}}
    h.data[DOMAIN][DATA_SCAN_HISTORY] = hs


@pytest.mark.parametrize("k", [0, 2], ids=["as_laid", "half"])
def test_scans_of_one_place_keep_their_place_when_one_is_carried(monkeypatch, tmp_path, disk, k):  # noqa: F811
    """Two captures of the lounge, one place (scan_history's), both placed on the traced lounge. The kitchen's correction
    hears the place's newest that matches a room and carries it with the plan, the other left as it stood: the place still
    holds both, each lined up on the other, none heard apart. (That half holds whatever the correction did: scan_history
    looks wide for a scan a correction moved and lines it up again, review 2026-12-29 C1. What tells a carry from a lay
    is the ledger's `why`.)"""
    from custom_components.padspan_ha import scan_history as SH
    from tests.test_house3d_store import _run
    h, conn, mdl, ms, cal = _lounge_house(monkeypatch, tmp_path, disk, k)
    _scan(ms, mdl, "s4", "Lounge and hall scan, again", [(None, _LOUNGE_AND_HALL)], created="2026-12-18")
    mdl.data["map_transforms"]["s4"].update({kk: mdl.map_transform("s3")[kk] for kk in ("origin_x_m", "origin_y_m", "rotation_rad")})
    _lounge_records(h, mdl, ("s4", "s3"))
    lounge = lambda: [q for q in _run(SH.places_now(h, "main")) if {m["map_id"] for m in q["members"]} & {"s3", "s4"}]  # noqa: E731
    (place,) = lounge()
    assert sorted(m["map_id"] for m in place["members"]) == ["s3", "s4"] and all(m["lined_up"] for m in place["members"]), place["members"]
    p = _preview(h, conn)
    joined = [r["scan_id"] for r in p["rooms_used"] if r["scan_id"] in ("s3", "s4")]
    assert len(joined) == 1, "one lounge scan bears on the plan"
    assert _apply(h, conn, outline="rectangle", accept_warning=True)["ok"] is True
    assert mdl.data[S.LEDGER]["n1"]["placements"]["scan:" + joined[0]]["why"] == "carried"
    places = lounge()
    assert [sorted(m["map_id"] for m in q["members"]) for q in places] == [["s3", "s4"]] and not any(q.get("apart_of") for q in places), places
    assert all(m["lined_up"] and not m.get("left_out") for m in places[0]["members"]), places[0]["members"]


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
    out = _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn")
    assert out["code"] == "which_way" and json.loads(_everything(h, mdl, ms, cal)) == before, out
    q = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3", turn=True)
    assert q["which_way"] is False and q["turn"] is True and q["fit"]["factor"] == pytest.approx([0.85, 0.947], abs=0.002)
    by = {r["map_id"]: r for r in q["floor"]["plans"]}
    assert by["g1"]["factor"] == pytest.approx([0.85, 0.947], abs=0.002), "the way picked, every plan"
    out = _apply_any(h, conn, scan_id="s3", map_id="n1", room="Kitchen + Dining", outline="drawn", turn=True)
    assert out["ok"] is True, out
    t = mdl.map_transform("n1")
    assert [t["scale_x_m"], t["scale_y_m"]] == pytest.approx([8.5, 8.0 * 3.6 / 3.8], abs=0.02)
    assert mdl.data[S.LEDGER]["n1"]["turn"] is True, "kept with the correction, as one room's"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="g1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


@pytest.mark.parametrize("k", _TURNS, ids=_TURN_IDS)
def test_a_near_square_floors_placed_scan_says_which_way_round_it_lies(monkeypatch, tmp_path, disk, k):  # noqa: F811
    """Review 2026-12-29 B1 and B4 on a whole floor: placed on the rooms together, the scan says which way round they lie,
    so that way is taken (said, not asked), every plan corrected so and the scan carried, its turn kept."""
    h, conn, mdl, ms, cal = _square_floor(monkeypatch, tmp_path, disk)
    _placed(mdl, "s3", k * math.pi / 2, (1.7, 1.8), (3.0, 2.9))
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["floor"]["mode"] == "together", p
    assert p["which_way"] is False and p["turn_placed"] is True and p["turn"] is (k % 2 == 0), (p.get("which_way"), p.get("turn"))
    assert p["fit"]["factor"] == pytest.approx([0.85, 0.947] if k % 2 == 0 else [0.897, 0.897], abs=0.003)
    assert p["placing"]["scan"]["why"] == "carried"
    assert _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", accept_warning=True)["ok"] is True
    assert _same_turn(mdl.map_transform("s3")["rotation_rad"], k * math.pi / 2)
    assert "turn" not in mdl.data[S.LEDGER]["n1"]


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


@pytest.mark.parametrize("k", [0, 2], ids=["as_laid", "half"])
def test_a_whole_floors_placed_scan_is_carried_with_the_floor_its_turn_kept(monkeypatch, tmp_path, disk, k):  # noqa: F811
    """A scan round the kitchen and the dining room (on two plans), nothing picked, placed where it truly lies: its rooms
    are found by where it lies, and the floor's correction carries it (its middle to the plans' same picture spot), its
    turn kept, either way round its upload laid it; never laid again on the rooms, nothing asked."""
    h, conn, mdl, ms, cal = _floor_house(monkeypatch, tmp_path, disk)
    ms.get_map("s3")["scan"]["room_pick"] = None
    mid = (1.525 + 5.95 / 2, 1.3 + 2.4 / 2)
    _placed(mdl, "s3", k * math.pi / 2, (5.95 / 2, 2.4 / 2), mid)
    before = json.loads(_everything(h, mdl, ms, cal))
    turn0, mid0 = mdl.map_transform("s3")["rotation_rad"], _middle_m(ms, mdl, "s3")
    spot = S._frac(mdl.map_transform("n1"), mid0)  # noqa: SLF001
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s3")
    assert p["ok"] is True and p["floor"]["mode"] == "together" and p["which_lay"] is False and p["placing"]["scan"]["why"] == "carried", p
    assert p["lay_placed"] is True and len(p["lays"]) == 2, "its half turn shown, its own way picked (recheck 2026-12-29 A-1)"
    out = _call(S.ws_scan_correct_apply, h, conn, scan_id="s3", map_id="n1", room=p["room"], outline="drawn", accept_warning=True)
    assert out["ok"] is True, out
    assert _same_turn(mdl.map_transform("s3")["rotation_rad"], turn0), "its turn is kept"
    assert _middle_m(ms, mdl, "s3") == pytest.approx(FT.placement_metres(mdl.map_transform("n1"), *spot), abs=0.002), "carried with the floor"
    assert mdl.data[S.LEDGER]["n1"]["placements"]["scan"]["why"] == "carried"
    assert _call(S.ws_scan_correct_undo, h, conn, map_id="n1")["ok"] is True
    now = json.loads(_everything(h, mdl, ms, cal))
    assert now == before, [k for k in before if now[k] != before[k]]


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
