"""Scans of one place: one combined model (2026-12-27, the owner: "The double scanned livingroom needs better logic so a
double scan is smart enough to choose the best info from both scans and improve the overall accuracy"; his picks:
"Re-place by itself", "If they look complete the new one wins").

Held here, each as a rule over made-up scans (no real house data, no names):
  - RoomPlan's confidence kept on each new record's details, and what each capture's word weighs (weight_of)
  - two captures that agree within the scans' error are their weighted mean; beyond it, a change for the owner
  - two files of one capture are one voice, each attribute from the file that measured it
  - an unsure detail (one capture, weight 0.3 or less) is marked, never left out
  - furniture: the newest capture that looks complete in a room part decides it; one that doesn't only adds
  - the rooms a place covers worked out where it stands (the one rule a whole floor's correction asks too)
  - several-room placing: a 9.3 x 10 m scan placed on a 7.3 x 10.2 m room is laid over that room and its neighbour
  - the update's re-place: once, only after a backup confirmed written, with Undo, never a scan lined up by hand
    (its card suggests it, the same re-place on press); an upload that makes the place cover more rooms re-places it
  - places_now: every place once, fused, in the house's metres; the backup carries the new data
"""
from __future__ import annotations

import base64
import copy
import json
import math

import pytest

from custom_components.padspan_ha import fabric_truth
from custom_components.padspan_ha import roomplan_import as RP
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
from tests.test_roomplan_import import _bytes, _room
from tests.test_scan_history import _attached, _box, _counts, _house, _place_scan, _recs, _square


# ═══ confidence and weights ═══════════════════════════════════════════════════

def test_roomplans_confidence_is_kept_on_each_new_records_details_and_weighs_each_word():
    from custom_components.padspan_ha import plan_file_import as PF
    doc = _room()
    for i, k in enumerate(("walls", "doors", "windows", "floors", "objects")):
        for j, e in enumerate(doc[k]):
            e["identifier"] = f"00000000-0000-0000-{i:04d}-{j:012d}"
    doc["walls"][0]["confidence"] = {"low": {}}
    doc["windows"][0]["confidence"] = {"medium": {}}
    doc["objects"][0]["confidence"] = {"bogus": {}}             # not RoomPlan's word: none said
    raw = _bytes(doc)
    p = PF.parse_plan_file(raw)
    rec = SH.build_record(raw=raw, parsed=p, frame=RP.plan_frame(p), map_id="s1", name="", floor_id="main", rooms=[], placement=None)
    d = rec["s3"]
    assert sorted(w.get("q") for w in d["walls"]) == ["high", "high", "high", "low"]
    assert {o["kind"]: o.get("q") for o in d["openings"]} == {"door": "high", "window": "medium"}
    assert d["floors"][0]["q"] == "high" and "q" not in d["objects"][0] and d["doors"][0]["q"] == "high"
    assert [SH.weight_of({"q": q}) for q in ("high", "medium", "low")] == [1.0, 0.6, 0.3]
    assert SH.weight_of({}) == SH.NO_Q_WEIGHT == 0.6, "measured, none said (a USDZ, a DXF's walls, a record from before)"
    assert SH.weight_of({"g": 1}) == SH.GUESSED_WEIGHT == 0.3, "an object whose kind and height were guessed"
    old = {"s3": {"walls": [{"w": [0, 0, 1, 0]}]}}             # a record made before: read as no confidence, never rewritten
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 4.0, "scale_y_m": 3.0}
    assert "q" not in SH._house_details(old, t)["walls"][0] and old == {"s3": {"walls": [{"w": [0, 0, 1, 0]}]}}


# ═══ fusion ═══════════════════════════════════════════════════════════════════

def _walls_q(lines, q=None, foot=0.0, top=2.5):
    return [{"line": [list(a), list(b)], "foot": foot, "top": top, **({"q": q} if q else {})} for a, b in lines]


def _scan(i, walls, **more):
    s = _place_scan(i, [], **more)
    s["details"]["walls"] = walls
    return s


def _back(m):
    """The model's back wall (the one along y = 3)."""
    return next(x for x in m["walls"] if abs(x["line"][0][1] - x["line"][1][1]) < 0.01 and x["line"][0][1] > 2)


def test_two_agreeing_captures_average_to_a_weighted_mean():
    """The back wall said 6 cm apart (within AGREE_M): a weighted mean, high counting 1.0 and medium 0.6; its top too.
    The door's ends, sill and head the same way; its kind the heaviest's."""
    line = SH._fuse_line([([[0, 3.0], [4, 3.0]], 1.0), ([[4.2, 3.06], [-0.1, 3.06]], 0.6)])
    assert [c for p in line for c in p] == pytest.approx([-0.1, 3.0225, 4.2, 3.0225], abs=0.001), \
        "direction and place weighted, the stretch the union, laid the way the heaviest runs"
    a = _scan(1, _walls_q(_square(), "high"), day="2026-12-01", openings=[{"line": [[1.0, 0.0], [1.9, 0.0]], "kind": "door", "sill": 0.0, "head": 2.0, "q": "high"}])
    back = [[[4.0, 3.06], [0.0, 3.06]]]
    b = _scan(2, _walls_q(_square()[:3], "medium") + _walls_q(back, "medium", top=2.56), day="2026-12-20",
              openings=[{"line": [[1.06, 0.0], [1.96, 0.0]], "kind": "door", "sill": 0.0, "head": 2.06, "q": "medium"}])
    m = SH.build_place([a, b])
    assert m["changes"] == []
    w = _back(m)
    assert w["line"][0][1] == pytest.approx(3.0 + 0.06 * 0.6 / 1.6, abs=0.004) and w["top"] == pytest.approx(2.5 + 0.06 * 0.6 / 1.6, abs=0.004)
    assert w["seen_by"] == ["s1", "s2"] and w["captures"] == 2 and w["weight"] == 1.6 and w["unsure"] is False
    (door,) = m["openings"]
    assert door["line"][0][0] == pytest.approx(1.0225, abs=0.004) and door["head"] == pytest.approx(2.0225, abs=0.004) and door["kind"] == "door"
    far = SH.build_place([a, _scan(2, _walls_q(_square()[:3]) + _walls_q(back, top=2.9), day="2026-12-20")])
    assert _back(far)["top"] == 2.9, "tops further apart than AGREE_M: the highest"


def test_captures_that_disagree_beyond_the_scans_error_give_a_change_not_a_mean():
    a = _scan(1, _walls_q(_square()), day="2026-12-01")
    for off in (0.12, 0.25):
        b = _scan(2, _walls_q(_square()[:3] + [[[4.0, 3.0 + off], [0.0, 3.0 + off]]]), day="2026-12-20")
        m = SH.build_place([a, b])
        (c,) = m["changes"]
        assert c["kind"] == "wall_moved" and c["by_m"] == pytest.approx(off) and any(x["line"][0][1] == 3.0 for x in m["walls"]), off
    # A piece at a seam, the same scan lying on the known wall elsewhere: a piece of that wall, no change, never averaged in.
    seam = _scan(2, _walls_q(_square()[:3] + [[[4.0, 3.02], [1.5, 3.02]], [[1.4, 3.12], [0.0, 3.12]]]), day="2026-12-20")
    m = SH.build_place([a, seam])
    assert m["changes"] == [] and _back(m)["line"][0][1] == pytest.approx(3.01, abs=0.003)


def test_two_files_of_one_capture_are_one_voice_each_attribute_from_the_file_that_measured_it():
    """A DXF (walls with no heights, a door with no sill, a piece whose kind was guessed) and the RoomPlan JSON of the same
    scan (heights, sill and head, the piece measured, confidence): one capture, whichever came first."""
    dxf = _scan(1, [{"line": [list(a), list(b)]} for a, b in _square()], openings=[{"line": [[1.0, 0.0], [1.9, 0.0]], "kind": "door"}],
                objects=[{"c": "furniture", "poly": _box(1.5, 1.0, 2.7, 1.8), "b": 0.0, "h": 0.75, "g": 1}])
    js = _scan(2, _walls_q(_square(), "high", top=2.42), openings=[{"line": [[1.0, 0.0], [1.9, 0.0]], "kind": "door", "sill": 0.0, "head": 2.03, "q": "high"}],
               objects=[{"c": "table", "poly": _box(1.5, 1.0, 2.7, 1.8), "b": 0.0, "h": 0.74, "q": "low"}])
    for order in ([dxf, js], [js, dxf]):
        m = SH.build_place([{**s, "id": f"s{i}"} for i, s in enumerate(order, 1)])
        assert m["scans"][1]["same_capture_as"] == "s1"
        assert all(w["captures"] == 1 and w["top"] == 2.42 and w["weight"] == 1.0 for w in m["walls"]), m["walls"]
        (door,) = m["openings"]
        assert door["head"] == 2.03 and door["captures"] == 1 and door["weight"] == 1.0
        (piece,) = m["objects"]
        assert piece["c"] == "table" and piece["h"] == 0.74 and "g" not in piece and piece["captures"] == 1, "the measured kind, never two boxes"
        assert piece["unsure"] is True, "RoomPlan said low, and no other capture saw it"


def test_an_unsure_detail_is_one_captures_low_word_and_a_second_capture_makes_it_sure():
    low = {"c": "chair", "poly": _box(1, 1, 1.5, 1.5), "b": 0.0, "h": 0.9, "q": "low"}
    one = SH.build_place([_scan(1, _walls_q(_square()), objects=[low])])
    assert one["objects"][0]["unsure"] is True and one["objects"][0]["weight"] == 0.3
    assert SH.build_place([_scan(1, _walls_q(_square()), objects=[{**low, "q": "medium"}])])["objects"][0]["unsure"] is False
    two = SH.build_place([_scan(1, _walls_q(_square()), objects=[low], day="2026-12-01"),
                          _scan(2, _walls_q(_square()), objects=[{**low, "poly": _box(1.04, 1, 1.54, 1.52), "q": "medium"}], day="2026-12-20")])
    (chair,) = two["objects"]
    assert chair["unsure"] is False and chair["captures"] == 2 and chair["weight"] == 0.9
    assert SH._centre(chair["poly"])[0] == pytest.approx(1.25 + 0.04 * 0.6 / 0.9, abs=0.01), "its middle a weighted mean"
    # Sizes 45 % apart: never a mean. The newer capture's footprint where it looks complete there (it saw the room's
    # walls and floor), else the older one stays (the owner's rule, "If they look complete the new one wins").
    room = [{"poly": _box(0, 0, 4, 3)}]
    for outlines, want in ((room, _box(1, 1, 1.9, 1.5)), (None, _box(1, 1, 1.5, 1.5))):
        big = SH.build_place([_scan(1, _walls_q(_square()), objects=[low], day="2026-12-01", outlines=room),
                              _scan(2, _walls_q(_square()), objects=[{**low, "poly": _box(1, 1, 1.9, 1.5), "q": "high"}], day="2026-12-20",
                                    **({"outlines": outlines} if outlines else {}))])
        assert big["objects"][0]["poly"] == want, outlines


# ═══ furniture: "If they look complete the new one wins" ══════════════════════

def _two_rooms():
    """A 4 x 3 m room and a 3 x 3 m one beside it, drawn; scans of both together."""
    return {"Front": _box(0, 0, 4, 3), "Back": _box(4, 0, 7, 3)}


def _floor_walls(x1=7.0):
    P = _box(0, 0, x1, 3)
    return [[P[i - 1], P[i]] for i in range(4)] + [[[4.0, 0.0], [4.0, 1.0]], [[4.0, 2.2], [4.0, 3.0]]]


def test_furniture_the_newest_complete_capture_of_each_room_part_decides_and_an_incomplete_one_only_adds():
    sofa = {"c": "sofa", "poly": _box(0.5, 0.5, 2.5, 1.4), "b": 0.0, "h": 0.8}
    bed = {"c": "bed", "poly": _box(4.5, 0.5, 6.5, 2.0), "b": 0.0, "h": 0.5}
    lamp = {"c": "storage", "poly": _box(3.0, 2.2, 3.6, 2.7), "b": 0.0, "h": 1.0}
    whole = [{"poly": _box(0, 0, 7, 3)}]
    old = _scan(1, _walls_q(_floor_walls()), outlines=whole, objects=[sofa, bed, lamp], day="2026-12-01")
    # The newer scan saw the front room whole (its walls and floor there) and only a corner of the back: the lamp is
    # gone from the front (it saw that part whole and the lamp wasn't there), the sofa it saw stands combined, and the
    # bed in the back stays (it didn't see the back whole).
    front = _scan(2, _walls_q([[[0.0, 0.0], [4.4, 0.0]], [[4.4, 3.0], [0.0, 3.0]], [[0.0, 3.0], [0.0, 0.0]]] + _floor_walls()[4:]),
                  outlines=[{"poly": _box(0, 0, 4.4, 3)}],
                  objects=[{**sofa, "poly": _box(0.52, 0.5, 2.52, 1.4)}], day="2026-12-20")
    m = SH.build_place([old, front], drawn=_two_rooms())
    assert m["rooms"] == ["Front", "Back"]
    kinds = {x["c"]: x for x in m["objects"]}
    assert set(kinds) == {"sofa", "bed"} and kinds["sofa"]["captures"] == 2 and kinds["sofa"]["part"] == "Front" and kinds["bed"]["part"] == "Back"
    assert m["objects_gone"] == [{"uid": "s1#2", "c": "storage", "part": "Front", "by": "s2"}]
    assert m["changes"] == [], "furniture is never asked about"
    # Turned round: the newer scan is the one that saw only part; it removes nothing anywhere.
    part = _scan(2, _walls_q(_floor_walls()[1:3]), outlines=[{"poly": _box(4.2, 0, 7, 3)}], objects=[], day="2026-12-20")
    assert {x["c"] for x in SH.build_place([old, part], drawn=_two_rooms())["objects"]} == {"sofa", "bed", "storage"}


def test_looks_complete_needs_both_the_walls_and_the_floor():
    walls = [[list(a), list(b)] for a, b in _square()]
    whole = [_box(0, 0, 4, 3)]
    assert SH.looks_complete({"walls": walls, "outlines": whole}, walls, None, whole)
    assert not SH.looks_complete({"walls": walls[:2], "outlines": whole}, walls, None, whole), "half its walls"
    assert not SH.looks_complete({"walls": walls, "outlines": [_box(0, 0, 2, 3)]}, walls, None, whole), "half its floor"
    assert not SH.looks_complete({"walls": walls}, walls, None, whole), "no floor or outline at all"
    assert SH.looks_complete({"walls": walls, "floors": [_box(0, 0, 3.6, 3)]}, walls, _box(0, 0, 4, 3), whole), "90 % of the room"


# ═══ the rooms a place covers, and a part outside them ════════════════════════

def test_the_rooms_a_scan_covers_is_one_rule_for_a_place_and_a_floors_correction():
    from custom_components.padspan_ha import scan_correct as SC
    drawn = {"A": _box(0, 0, 4, 3), "B": _box(4, 0, 8, 3), "C": _box(8, 0, 9, 3)}
    laid = [_box(-0.2, 0, 6.5, 3)]
    assert RP.rooms_covered(laid, drawn) == ["A", "B"], "B 62 % inside, C not at all"
    assert RP.rooms_covered([_box(0, 0, 5.9, 3)], drawn) == ["A"], "B under half inside"
    assert SC._rooms_under(laid, drawn) == ["A", "B"] and SC.FLOOR_INSIDE == RP.ROOM_COVERED == 0.6


def test_a_part_that_fits_no_drawn_room_is_marked_outside_never_drawn_as_fitting():
    P = _box(0, 0, 7, 3)
    walls = [[P[i - 1], P[i]] for i in range(4)]
    sc = _scan(1, _walls_q(walls), outlines=[{"poly": P}], objects=[{"c": "table", "poly": _box(5.5, 1, 6.5, 2), "b": 0, "h": 0.75},
                                                                   {"c": "sofa", "poly": _box(0.5, 0.5, 2.5, 1.4), "b": 0, "h": 0.8}],
               sections=[{"l": "Dining room", "at": [6.0, 1.5]}, {"l": "Living room", "at": [2.0, 1.5]}])
    m = SH.build_place([sc], drawn={"Front": _box(0, 0, 4, 3)})
    table = next(x for x in m["objects"] if x["c"] == "table")
    assert table.get("outside") is True and not next(x for x in m["objects"] if x["c"] == "sofa").get("outside")
    assert m["outside"]["objects"] == 1 and m["outside"]["walls"] >= 1 and m["outside"]["labels"] == ["Dining room"] and m["outside"]["at"][0] > 4.3


# ═══ several-room placing: the re-place's fit ═════════════════════════════════

_LIVING = {"Living": _box(0, 0, 7.3, 10.2), "Nook": _box(7.3, 0, 9.3, 10.2), "Entry": _box(-3.0, 0, 0, 3.0)}


def test_a_9_3_by_10_scan_placed_on_a_7_3_by_10_2_room_is_laid_over_that_room_and_its_neighbour():
    """An older version fitted one room at a time: the scan sits centred on the living room, poking a metre into the
    nook and a metre out the other side (into the entry). Its fit, by the several-room placing, is over both rooms
    together, clearly better; never turned."""
    S = _box(-1.0, 0.1, 8.3, 10.1)
    walls = [[S[i - 1], S[i]] for i in range(4)]
    fit = SH.replace_fit([S], walls, [], _LIVING, [])
    assert fit["rooms"] == ["Living", "Nook"] and fit["score"] > 0.95 and fit["score"] >= fit["before"] + SH.REPLACE_CLEAR
    assert abs(fit["turn_deg"]) < 0.5 and fit["shift_m"] == pytest.approx(1.0, abs=0.06)
    moved = [SH.moved(p, *fit["move"]) for p in S]
    assert min(p[0] for p in moved) == pytest.approx(0.0, abs=0.06) and max(p[0] for p in moved) == pytest.approx(9.3, abs=0.06)
    assert SH.pokes_out([S], {"Living": _LIVING["Living"]}) > SH.OUTSIDE_SHARE
    assert SH.pokes_out([[SH.moved(p, *fit["move"]) for p in S]], {k: _LIVING[k] for k in ("Living", "Nook")}) < 0.05
    placed_right = _box(0.0, 0.1, 9.3, 10.1)
    again = SH.replace_fit([placed_right], [[placed_right[i - 1], placed_right[i]] for i in range(4)], [], _LIVING, [])
    assert again["score"] < again["before"] + SH.REPLACE_CLEAR, "already over both: nothing clearly better"


# ═══ the update's re-place, on a made-up house ════════════════════════════════

def _b64(w=9.3, d=10.0) -> str:
    doc = _room(0.0, 0.0, w, d)
    for i, k in enumerate(("walls", "doors", "windows", "floors", "objects")):
        for j, e in enumerate(doc[k]):
            e["identifier"] = f"00000000-0000-0000-{i:04d}-{j:012d}{int(w * 100) % 10}"[:36]
    return base64.b64encode(_bytes(doc)).decode("ascii")


def _living_house(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_house3d_store import _run
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    for name, P in (("Living", [[10, 1], [17.3, 1], [17.3, 11.2], [10, 11.2]]), ("Nook", [[17.3, 1], [19.3, 1], [19.3, 11.2], [17.3, 11.2]])):
        _run(mdl.fabric.async_correct_room("main", name, {"type": "poly", "points_m": P}))
    return h, conn, mdl, ms, cal


def _upload_living(h, conn, **kw):
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(**{k: kw.pop(k) for k in ("w", "d") if k in kw}), name="", **kw)
    assert out["ok"] is True, out
    return out["map"]["id"]


def _as_before_this_version(h, mdl, sid):
    """A scan placed by an older version: placed on the living room alone (its upload's placement), its place never looked
    at by the update."""
    rid, rec = next((k, r) for k, r in _recs(h).items() if r["map_id"] == sid)
    _recs(h)[rid] = {**rec, "rooms": ["Living"]}
    places = h.data[SH.DOMAIN][SH.DATA_SCAN_HISTORY].data[SH.PLACES]
    pid = rec.get("place") or rid
    places[pid] = {k: v for k, v in (places.get(pid) or {}).items() if k != "once"}
    return pid


def _x_span(mdl, sid):
    t = mdl.map_transform(sid)
    xs = [fabric_truth.placement_metres(t, f, 0.5)[0] for f in (0.0, 1.0)]
    return min(xs), max(xs)


def _spans_near(got, want, abs_m=0.002):
    """Every plan's span (_x_span) within abs_m of the one wanted, at both ends, and the same plans: pytest.approx takes
    no mapping whose values are tuples (pytest 9.2 refuses it; 9.0 compared them only for exact equality)."""
    return set(got) == set(want) and all(got[k] == pytest.approx(want[k], abs=abs_m) for k in want)


def test_the_updates_re_place_runs_once_after_its_backup_with_undo_and_moves_nothing_else(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_house3d_store import _run
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")                 # picked into the living room alone: centred on it
    pid = _as_before_this_version(h, mdl, sid)
    lo, hi = _x_span(mdl, sid)
    attached, rooms, n = _attached(mdl, cal), json.dumps(mdl.room_geometry_m(), sort_keys=True), len(_backups(tmp_path))
    # No backup, no re-place: nothing moves, the place isn't marked, the next start tries again.
    import custom_components.padspan_ha.ws_backup as WB
    real = WB._auto_backup

    async def no_backup(*a, **k):
        return None
    monkeypatch.setattr(WB, "_auto_backup", no_backup)
    assert _run(SH.async_replace_after_update(h))["replaced"] == 0
    assert _x_span(mdl, sid) == (lo, hi) and not SH._stored(SH._hist(h)) is None and "once" not in (SH._hist(h).data[SH.PLACES].get(pid) or {})
    assert _counts(h)["replace_waits"] == 1
    monkeypatch.setattr(WB, "_auto_backup", real)
    got = _run(SH.async_replace_after_update(h))
    assert got["replaced"] == 1 and len(_backups(tmp_path)) == n + 1 and _counts(h)["replaced_auto"] == 1
    lo2, hi2 = _x_span(mdl, sid)
    # The picture runs half a metre past the walls each way: the walls now from 10 to 19.3, over both rooms.
    assert lo2 - lo == pytest.approx(1.0, abs=0.08) and lo2 == pytest.approx(9.5, abs=0.08) and hi2 == pytest.approx(19.8, abs=0.08)
    dec = SH._hist(h).data[SH.PLACES][pid]
    (entry,) = dec["replaced"]
    assert entry["how"] == "automatic" and entry["rooms_before"] == ["Living"] and entry["rooms_after"] == ["Living", "Nook"] and dec["once"]
    assert dec["rooms"] == ["Living", "Nook"] and entry["members"][0]["map_id"] == sid and entry["backup_id"]
    assert _attached(mdl, cal) == attached and json.dumps(mdl.room_geometry_m(), sort_keys=True) == rooms, \
        "calibration points, receivers, lights, signal walls, beacons and room outlines stay"
    assert _run(SH.async_replace_after_update(h))["replaced"] == 0, "once"
    # Undo: the card's token, every member put back; never re-placed by itself again.
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    assert pv["replace"]["state"] == "replaced" and pv["replace"]["undo"]["shown"]
    assert _call(SH.ws_scan_place_replace_undo, h, conn, map_id=sid)["code"] == "old_page"
    u = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=sid, shown=pv["replace"]["undo"]["shown"])
    assert u == {"ok": True, "put_back": 1} and _x_span(mdl, sid) == pytest.approx((lo, hi), abs=0.002)
    assert SH._hist(h).data[SH.PLACES][pid]["replaced"][0]["undone"] and SH._hist(h).data[SH.PLACES][pid]["rooms"] == ["Living"]
    assert _run(SH.async_replace_after_update(h))["replaced"] == 0 and _x_span(mdl, sid) == pytest.approx((lo, hi), abs=0.002)
    assert _counts(h)["replace_undone"] == 1
    # After the Undo the card still offers it (a suggestion is no repeat by itself).
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    assert pv["replace"]["state"] in ("auto", "suggest") and pv["replace"]["shown"]


def test_a_scan_lined_up_by_hand_is_never_moved_by_itself_its_card_suggests_it(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_house3d_store import _run
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    _as_before_this_version(h, mdl, sid)
    mdl.data["map_transforms"][sid] = {**mdl.map_transform(sid), "origin_x_m": mdl.map_transform(sid)["origin_x_m"] + 0.03}   # the owner's nudge
    lo, hi = _x_span(mdl, sid)
    got = _run(SH.async_replace_after_update(h))
    assert got == {"replaced": 0, "suggested": 1, "looked": 1} and _x_span(mdl, sid) == (lo, hi)
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    rp = pv["replace"]
    assert rp["state"] == "suggest" and rp["rooms"] == ["Living"] and rp["fit"]["rooms"] == ["Living", "Nook"] and _counts(h)["replace_suggested"] == 1
    assert _call(SH.ws_scan_place_replace, h, conn, map_id=sid, shown="0" * 16)["code"] == "changed"
    out = _call(SH.ws_scan_place_replace, h, conn, map_id=sid, shown=rp["shown"])
    assert out["ok"] is True and out["rooms"] == ["Living", "Nook"] and _x_span(mdl, sid)[0] == pytest.approx(9.5, abs=0.08)
    assert _counts(h)["replaced_pressed"] == 1
    # Moved since (by hand): Undo says so and does nothing.
    t = mdl.map_transform(sid)
    mdl.data["map_transforms"][sid] = {**t, "origin_y_m": t["origin_y_m"] + 0.2}
    undo = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["replace"]["undo"]["shown"]
    r = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=sid, shown=undo)
    assert r["code"] == "moved_since" and mdl.map_transform(sid)["origin_y_m"] == pytest.approx(t["origin_y_m"] + 0.2)
    assert _counts(h)["replace_undo_refused"] == 1


def test_an_upload_that_makes_its_place_cover_more_rooms_re_places_the_place_both_captures_together(monkeypatch, tmp_path, disk):  # noqa: F811
    """The first capture, placed on the living room alone, reaches a metre into the nook (half of it: not covered). A
    second capture of the room, 30 cm wider, lines up on the first by its door and reaches further: the place now covers
    the nook too, so its upload re-places the place over both, every capture together."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    first = _upload_living(h, conn, room="Living")
    lo, _hi = _x_span(mdl, first)
    assert _places(h)[0]["rooms"] == ["Living"]
    second = _upload_living(h, conn, room="Living", w=9.6)         # another capture, placed the same way
    assert _counts(h).get("replaced_upload") == 1
    assert _x_span(mdl, first)[0] - lo == pytest.approx(1.0, abs=0.08) and abs(_x_span(mdl, second)[0] - _x_span(mdl, first)[0]) < 0.05, \
        "every member follows the anchor: the files of one place stand together"
    (place,) = [p for p in _places(h) if p["members"][0]["map_id"] == first]
    assert place["replace"]["state"] == "replaced" and place["replace"]["ledger"][0]["how"] == "upload" and place["counts"]["captures"] == 2


# ═══ places_now ═══════════════════════════════════════════════════════════════

def _places(h, floor=None):
    from tests.test_house3d_store import _run
    return _run(SH.places_now(h, floor))


def test_places_now_answers_every_place_once_fused_in_the_houses_metres(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _scan as kitchen_scan
    from tests.test_scan_history import _upload
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _upload(h, conn, kitchen_scan())["map"]["id"]
    b = _upload(h, conn, kitchen_scan())["map"]["id"]             # the same capture again (a twin): one voice
    c = _upload(h, conn, kitchen_scan(4.04))["map"]["id"]         # another capture, 4 cm wider
    (p,) = _places(h)
    assert [m["map_id"] for m in p["members"]] == [a, b, c] and p["anchor"] == a and p["floor_id"] == "main" and p["rooms"] == ["Kitchen"]
    assert p["counts"] == {"files": 3, "captures": 2, "twins": 1, "seen_by_2": p["counts"]["seen_by_2"], "unsure": 0, "beyond": 0} and p["counts"]["seen_by_2"] >= 4
    assert [len(x["files"]) for x in p["captures"]] == [2, 1]
    (table,) = p["objects"]
    assert table["c"] == "table" and table["captures"] == 2 and table["id"].startswith(p["id"] + ":") and table["part"] == "Kitchen"
    assert table["size_m"] == pytest.approx([1.2, 0.8], abs=0.05) and table["guessed"] is False
    xs = [q[0] for w in p["walls"] for q in (w["a"], w["b"])]
    assert min(xs) == pytest.approx(1.0, abs=0.1) and max(xs) == pytest.approx(5.0, abs=0.1), "in the house's metres, where the plans stand"
    assert p["replace"]["state"] == "fits" and p["lofts"] == [] and p["outside"]["objects"] == 0
    assert _places(h, "upstairs") == [] and len(_places(h, "main")) == 1
    # Cheap to ask again: the same models, from the place cache.
    cache = h.data[SH.DOMAIN][SH._CACHE]
    n = len(cache)
    _places(h)
    assert len(cache) == n


def test_the_new_data_rides_in_the_padspan_backup_as_scan_places_does(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import ws_common
    from custom_components.padspan_ha.const import DATA_SCAN_HISTORY, SCAN_HISTORY_STORE_KEY
    assert ws_common._DATA_KEY_MAP[SCAN_HISTORY_STORE_KEY] == DATA_SCAN_HISTORY and SCAN_HISTORY_STORE_KEY in ws_common._ALL_STORE_KEYS
    assert set(SH.REPLACE_BACKUP_KEYS) >= {SCAN_HISTORY_STORE_KEY}
    st = SH.ScanHistoryStore.__new__(SH.ScanHistoryStore)
    entry = {"rooms": ["A"], "replaced": [{"at": "x", "members": []}], "once": {"at": "x", "by": "update"}, "dropped": []}
    st.data = {SH.KEY: {}, SH.PLACES: {"imp_1": copy.deepcopy(entry), "bad": 3}}
    assert st.data[SH.PLACES] == {"imp_1": entry}, "a restore takes the place's rooms, ledger and marker whole"
