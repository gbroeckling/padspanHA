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


def _scan(ms, mdl, sid: str, name: str, rooms: list, created: str = "2026-12-19") -> None:
    """A room scan as ws_maps_scan_create stores it, of one room or several in one frame: rooms [(name, outline in
    metres)], its picture its rooms' extent, not placed in the house."""
    across = max(p[0] for _, P in rooms for p in P)
    down = max(p[1] for _, P in rooms for p in P)
    fr = lambda P: [[round(x / across, 6), round(y / down, 6)] for x, y in P]  # noqa: E731
    ms.data["maps"].append({"id": sid, "name": name, "kind": "scan", "floor_id": "main", "created": created,
                            "image": {"filename": sid + ".png", "width": 400, "height": 300}, "room_bounds": {}, "receivers": [], "beacons": [],
                            "lights": [], "scan": {"rooms": [{"name": n, "points": fr(P)} for n, P in rooms],
                                                   "corners": fr([p for _, P in rooms for p in P])}})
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
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(*den))])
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
    _scan(ms, mdl, "s3", "Study scan", [("Study", _RECT(2.0, 3.0))], created="2026-12-18")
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
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(4.5, 2.0))])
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
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.3, 3.1))])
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
    _scan(ms, mdl, "s2", "Den scan", [("Den", _RECT(3.24, 3.0))])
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
