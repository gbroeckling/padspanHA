"""Scans of one place, fix round 5d (the independent review of round 5c and the three merges, 2026-12-28: B-1 to B-4,
C-1, C-2, C-5). Made-up scans only (no real house's data):
  - B-1  the free-space test: two scans agree only where neither's walls stand in the floor the other saw open (never by
         how near their walls come); a rescan its upload placed 2 m along its room is laid where it lies, one sofa and
         four walls, never a metre off; a whole floor's scan, an L, a U, a room by its closets and one by its hall still
         line up, either order
  - B-2  a place of one scan off the plan has no room links whatever its upload's fit said; a plan traced on the outer
         walls' outer lines reads an end room's scan placed right as on the plan
  - B-3  the scan the owner lined up by hand last is where its place stands: an older scan its upload placed turned round
         is lined up on it (one set of furniture) and laid on it by itself at the update's pass, after a backup, with
         Undo, the calibration points on it drawn again (C-1) and never moved; a scan a correction placed is the
         owner's (only offered); a line-up by hand (fabric_map_reanchor) is kept on its plan; a place's walls for
         "looks complete" are those a scan measured; a group that won't line up draws no second set over its place
  - C-2  a records' save that fails is answered in the card's words
  - C-5  a place whose re-place by itself fails after its backup is tried at REPLACE_TRIES starts at most, never at every start
"""
from __future__ import annotations

import json
import math

import pytest

from custom_components.padspan_ha import fabric_truth
from custom_components.padspan_ha.const import MAPS_STORE_KEY
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_fabric as WF
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
from tests.test_scan_history import _box, _place_scan
from tests.test_scan_places import _as_before_this_version, _b64, _living_house, _upload_living, _x_span
from tests.test_scan_places_round3 import _T12, _rec, _snap

_ID = (0.0, (0.0, 0.0), (0.0, 0.0))


def _rect(x0, y0, x1, y1):
    P = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return [[P[i - 1], P[i]] for i in range(4)]


def _ring(P):
    return [[list(P[i - 1]), list(P[i])] for i in range(len(P))]


def _side(lines, **wall):
    return SH._side([{"line": q, **wall} for q in lines], [])


# ═══ B-1: the free-space test ═══════════════════════════════════════════════════

def test_the_free_space_test_refuses_a_wall_standing_where_the_other_scan_saw_open_floor_and_nothing_else():
    """A 4 x 3 m room (the floor it saw open: what its walls enclose, 0.6 m in from them). A wall straight across its floor
    refuses the line-up, however near the rest lie; a wall beside its own (a closet's front, a wall moved: the place's
    matching asks), a stray 0.8 m piece, a traced outline's edge (a line a plan's outline closed across an opening) and a
    loft's railing high over the floor don't."""
    room = _rect(0.0, 0.0, 4.0, 3.0)
    here = lambda extra, **w: SH.free_space(_side(room), SH._side([{"line": q} for q in room] + [{"line": q, **w} for q in extra], []))(*_ID)  # noqa: E731
    assert here([]) is True
    assert here([[[2.0, 0.0], [2.0, 3.0]]]) is False, "a wall across the floor the room's scan saw open"
    assert here([[[0.4, 0.0], [0.4, 3.0]]]) is True, "beside its west wall: the matching's to ask"
    assert here([[[2.0, 1.0], [2.0, 1.8]]]) is True, "a stray piece shorter than FREE_CONFLICT_M"
    assert here([[[2.0, 0.0], [2.0, 3.0]]], traced=True) is True, "an outline's edge is no wall"
    assert here([[[2.0, 0.0], [2.0, 3.0]]], foot=2.45) is True, "a railing at the lofts' underside stands on no floor"
    # Either way round: the room's own walls standing in the other's open floor refuse it too.
    big = _rect(-3.0, -3.0, 7.0, 6.0)
    assert SH.free_space(_side(big), _side(room))(*_ID) is False and SH.free_space(_side(room), _side(big))(*_ID) is False


def test_a_rescan_its_upload_placed_2_m_along_its_room_is_laid_where_it_lies_never_a_metre_off():
    """The review's case: a 7.3 x 10.2 m living room and its sofa, scanned twice, the second scan placed by its upload 2 m
    east. Its 1 m window ended a metre short, two of its walls across the first scan's open floor: refused there, it is
    looked for wide and laid where it lies (2 m), one sofa and four walls; with a 1.5 m nook beside the room, the place
    covers the living room alone. (6c2a70ede merged it a metre off: two sofas, six walls, and the nook as well.)"""
    for rooms in ({"Living": ("main", _box(1.0, 0.0, 8.3, 10.2))},
                  {"Living": ("main", _box(1.0, 0.0, 8.3, 10.2)), "Nook": ("main", _box(8.3, 0.0, 9.8, 10.2))}):
        one = _rec(1, 1.0, 0.0, 7.3, 10.2, objects=[("sofa", (2.0, 1.0, 4.0, 2.0))])
        two = _rec(2, 3.0, 0.0, 7.3, 10.2, objects=[("sofa", (4.0, 1.0, 6.0, 2.0))])
        (p,) = SH.places_of(_snap([one, two], rooms))
        assert [o["c"] for o in p["objects"]] == ["sofa"] and len(p["walls"]) == 4, (len(p["objects"]), len(p["walls"]))
        assert p["rooms"] == ["Living"] and all(m["lined_up"] for m in p["members"])
        every = SH._records_of(_snap([one, two], rooms))
        row = SH.place_model(_snap([one, two], rooms), every[0], every)["scans"][1]
        assert row["shift_m"] == pytest.approx(2.0, abs=0.05) and abs(row["turn_deg"]) < 0.5


_TH = 0.12


@pytest.mark.parametrize("shape", ["l", "u", "closets", "hall"])
def test_a_room_and_a_scan_of_it_with_its_neighbours_line_up_either_order(shape):
    """Each room scanned on its own, and with what is beside it (both faces of the wall between, _TH apart): an L with its
    notch a room of its own, a U with its notch, a room with two 0.6 m closets along it, a room beside a hall. Lined up
    either order, nothing moved: the neighbours' walls stand outside the room's floor, and the room's walls on theirs."""
    h = _TH
    if shape == "l":
        room = _ring([(0, 0), (6, 0), (6, 3), (3, 3), (3, 5), (0, 5)])
        more = _rect(3 + h, 3 + h, 6, 5)
    elif shape == "u":
        room = _ring([(0, 0), (6, 0), (6, 5), (4, 5), (4, 2), (2, 2), (2, 5), (0, 5)])
        more = _rect(2 + h, 2 + h, 4 - h, 5)
    elif shape == "closets":
        room = _rect(0, 0, 5, 4)
        more = _rect(0, 4 + h, 2.5, 4.6 + h) + _rect(2.5 + h, 4 + h, 5, 4.6 + h)
    else:
        room = _rect(0, 0, 4, 3)
        more = _rect(4 + h, -1, 5.2 + h, 6)
    for first, then in ((room, room + more), (room + more, room)):
        m = SH.build_place([_place_scan(1, first, day="2026-12-01"), _place_scan(2, then, day="2026-12-20")])
        row = m["scans"][1]
        assert row["lined_up"] is True and row["moved_m"] < 0.05, (shape, row)


# ═══ B-2: off the plan, and a plan traced on its outer walls ═══════════════════

def test_a_place_of_one_scan_off_the_plan_has_no_room_links_whatever_its_upload_said():
    """Its upload dropped it 4.3 m and 1.9 m off its room: drawn lighter and no room link, fitted by its upload or not
    (6c2a70ede kept the link where the upload said fit: that fit is what dropped it there)."""
    rooms = {"Living": ("main", _box(1.0, 0.0, 8.3, 10.2)), "Nook": ("main", _box(8.3, 0.0, 10.3, 10.2))}
    for fit in (True, False):
        snap = _snap([_rec(1, 5.3, 2.0, 7.3, 10.0, objects=[("table", (7.3, 3.0, 8.5, 3.8))])], rooms)
        snap["maps"]["s1"]["fit"] = fit
        snap["maps"]["s1"]["plan"] = {"passages": [{"a": [0.4, 0.5], "b": [0.4, 0.55], "confirm": False}], "furniture": []}
        (p,) = SH.places_of(snap)
        assert p["off_plan"] is True and p["passages"] == [] and WM.scan_passages_m([p]) == [], fit


def test_a_plan_traced_on_its_outer_walls_reads_an_end_rooms_scan_placed_right_as_on_the_plan():
    """The end room is drawn on the outer walls' outer lines, 0.4 m outside its inside faces on three sides, and on its
    inner face where the hall is beside it. Its scan, placed right, measures the inside faces: it lies on the plan (not
    drawn lighter, its room link kept). Drawn further out than any outer wall is thick, it isn't. (6c2a70ede read the first
    off the plan.)"""
    rooms = {"End": ("main", _box(0.0, 0.0, 5.0, 4.4)), "Hall": ("main", _box(5.0 + _TH, 0.0, 8.0, 4.4))}
    right = _rec(1, 0.4, 0.4, 4.6, 3.6, objects=[("table", (1.0, 1.0, 2.0, 2.0))])
    snap = _snap([right], rooms)
    snap["maps"]["s1"]["plan"] = {"passages": [{"a": [0.25, 0.3], "b": [0.25, 0.35], "confirm": False}], "furniture": []}
    (p,) = SH.places_of(snap)
    assert p["off_plan"] is False and p["not_lined_up"] is False and len(p["passages"]) == 1, p["plan_agree"]
    assert not any(o.get("not_lined_up") for o in p["objects"])
    far = {"End": ("main", _box(-0.4, -0.4, 5.0, 4.8)), "Hall": rooms["Hall"]}        # drawn 0.8 m out: more than any outer wall
    assert SH.places_of(_snap([right], far))[0]["off_plan"] is True


# ═══ B-3: the owner's line-up is where the place stands ════════════════════════

_L = [(6, 3), (14, 3), (14, 6), (10, 6), (10, 9), (6, 9)]
_FLIP = {**_T12, "origin_x_m": 20.0, "origin_y_m": 12.0, "rotation_rad": math.pi}   # the picture half turned about its middle


def _l_rec(i, placement):
    """A scan of an L-shaped room on a 20 x 12 m picture, a sofa in its arm, its record's placement as added `placement`."""
    f = lambda x, y: [round(x / 20, 5), round(y / 12, 5)]  # noqa: E731
    rec = _rec(i, 0.0, 0.0, 1.0, 1.0, objects=[("sofa", (7.0, 7.0, 9.0, 8.0))])
    rec["s3"] = {**rec["s3"], "walls": [{"w": f(*_L[k - 1]) + f(*_L[k]), "foot": 0.0, "top": 2.5, "q": "high"} for k in range(len(_L))]}
    rec["outlines"] = [[f(*p) for p in _L]]
    rec["placement"] = dict(placement)
    return rec


def _owner_and_turned():
    """The older scan placed by its upload half turned (its plan where its record says), the newer lined up by the owner
    since (its upload put it 0.5 m east; he moved it back on the room): both of one L-shaped room."""
    old = _l_rec(1, _FLIP)
    new = _l_rec(2, {**_T12, "origin_x_m": 0.5})
    snap = _snap([old, new], {"L": ("main", [list(p) for p in _L])})
    snap["t"]["s1"] = dict(_FLIP)
    return snap


def test_the_scan_the_owner_lined_up_is_where_its_place_stands_and_the_older_one_is_laid_on_it():
    """The owner's line-up anchors the place (6c2a70ede anchored the oldest, placed half turned by its upload, and left his
    line-up out as not lined up). The older one is looked for wide, lined up half turned with no other way round that
    fits as well, one sofa drawn; its re-place lays it on his line-up, offered (round 5e: his line-up here is told only by
    its placement, no line-up of his kept on it, and a half turn is past the room fit's limits), his own plan never
    moved."""
    snap = _owner_and_turned()
    every = SH._records_of(snap)
    model = SH.place_model(snap, every[0], every)
    assert model["anchor"] == "imp_2" and model["moves"]["imp_2"] == _ID
    old = next(r for r in model["scans"] if r["id"] == "imp_1")
    assert old["lined_up"] is True and abs(abs(old["turn_deg"]) - 180) < 1 and old["flip"] is True and old["ambiguous"] is False, old
    (p,) = SH.places_of(snap)
    assert [o["c"] for o in p["objects"]] == ["sofa"] and p["anchor"] == "s2"
    rp = model["replace"]
    assert rp["state"] == "suggest" and rp["fit"]["onto"] == "s2" and [w["map_id"] for w in rp["writes"]] == ["s1"]
    assert fabric_truth.placement_disagreement_m(rp["writes"][0]["after"], _T12) < 0.03, "laid where the owner's scan stands"


def test_a_scan_a_correction_placed_is_the_owners_and_is_only_offered_its_line_up():
    """A scan read from its plan (added before records were kept), its upload's placement kept nowhere: where a correction
    that stands placed it (scan_correct's ledger: the scan it was made from, or one it moved laying another's rooms), or
    a line-up by hand is kept on its plan (HAND_LINEUP), it reads lined up by hand (6c2a70ede read it as placed by its
    upload): never moved by itself; laid on a newer line-up of the owner only on press."""
    rec = {"id": "old_s1", "backfilled": True, "placement": dict(_T12), "placement_known": False}
    assert SH._placed(rec, {"fit": True}, dict(_T12)) == "upload"
    assert SH._placed(rec, {"fit": True, "hand_at": "2026-12-28T04:41:28Z"}, dict(_T12)) == "hand"
    assert SH._placed(rec, {"fit": True, "carried_at": "2026-12-28T04:41:28Z"}, dict(_T12)) == "hand"
    known = {"id": "imp_1", "placement": dict(_T12)}
    assert SH._placed(known, {"fit": True, "hand_at": "2026-12-28T04:41:28Z"}, dict(_T12)) == "upload", "put back where its upload had it"
    ledger = {"plan_a": {"scan_id": "c1", "at": "2026-12-28T04:41:28Z", "placements": {"plan": {}, "scan": {}, "scan:s1": {}}},
              "c9": {"scan_id": "c9", "at": "2026-12-29T01:00:00Z", "placements": {"plan": {}}},
              "plan_b": {"with": "plan_a"}}
    from types import SimpleNamespace
    got = SH._placed_by_corrections(SimpleNamespace(data={"scan_corrections": ledger}, map_transform=lambda mid: None))
    assert got == {"c1": {"own": ("2026-12-28T04:41:28Z", False)}, "s1": {"side": "2026-12-28T04:41:28Z"},
                   "c9": {"own": ("2026-12-29T01:00:00Z", False)}}
    snap = _owner_and_turned()
    snap["maps"]["s1"]["hand_at"] = "2026-12-01T10:00:00Z"            # the older one placed by a correction since
    snap["stored"]["imp_1"]["placement"] = {**_FLIP, "origin_x_m": 19.0}
    every = SH._records_of(snap)
    rp = SH.place_model(snap, every[0], every)["replace"]
    assert rp["state"] == "suggest" and rp["writes"][0]["upload"] is False


def test_a_line_up_by_hand_is_kept_on_its_scan_plan(monkeypatch, tmp_path, disk):  # noqa: F811
    """fabric_map_reanchor (Mapping's Align editor, the iPhone app's line-up page) on a room scan's plan keeps the owner's
    line-up (scan.hand_lineup: when, where it left the plan, where the plan stood before), saved; on a drawn plan it
    writes nothing of it. (6c2a70ede kept nothing: a scan read from its plan read as placed by its upload after his
    line-up.)"""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    t = mdl.map_transform(sid)
    out = _call(WF.ws_fabric_map_reanchor, h, conn, map_id=sid, origin_x_m=t["origin_x_m"] + 0.3, origin_y_m=t["origin_y_m"], rotation_rad=t["rotation_rad"])
    assert out.get("ok") is True, out
    hl = ms.get_map(sid)["scan"][SH.HAND_LINEUP]
    assert isinstance(hl["at"], str) and fabric_truth.placement_disagreement_m(SH._pose_t(hl["pose"]), mdl.map_transform(sid)) < 0.002
    assert fabric_truth.placement_disagreement_m(SH._pose_t(hl["before"]), t) < 0.002
    saved = json.loads((tmp_path / ".storage" / MAPS_STORE_KEY).read_text(encoding="utf-8"))["data"]["maps"]
    assert next(m for m in saved if m["id"] == sid)["scan"][SH.HAND_LINEUP] == hl, "saved"
    assert _run(SH.async_mark_lined_up(h, "n1", None)) is False and "scan" not in (ms.get_map("n1") or {})


def test_the_updates_pass_lays_the_older_scan_on_the_owners_line_up_after_a_backup_with_undo(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two scans of the living room; the owner then lines up the newer by hand (0.3 m east). At the update's pass the
    older one, placed by its upload, is laid on his line-up after one backup: his plan never moves, the calibration point
    on the older plan keeps its metres and is drawn where the plan now puts them (C-1); Undo puts it back."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    a = _upload_living(h, conn, room="Living")
    b = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=_b64(w=9.25), name="", room="Living")["map"]["id"]
    t = mdl.map_transform(b)
    assert _call(WF.ws_fabric_map_reanchor, h, conn, map_id=b, origin_x_m=t["origin_x_m"] + 0.3, origin_y_m=t["origin_y_m"],
                 rotation_rad=t["rotation_rad"]).get("ok") is True
    pid = _as_before_this_version(h, mdl, a)
    x, y = fabric_truth.placement_metres(mdl.map_transform(a), 0.5, 0.5)
    fx, fy = mdl.metres_to_map_frac(x, y, a)
    cal.data.setdefault("points", []).append({"id": "cp_scan", "label": "Phone", "room": "Living", "map_id": a, "floor_id": "main", "x_m": x, "y_m": y,
                                              "x_frac": fx, "y_frac": fy, "scanner_readings": {"AA:BB": -60}, "collected_at": "2026-01-01T00:00:00+00:00"})
    (la, ha), (lb, hb), n = _x_span(mdl, a), _x_span(mdl, b), len(_backups(tmp_path))
    got = _run(SH.async_replace_after_update(h))
    assert got["replaced"] == 1 and len(_backups(tmp_path)) == n + 1, got
    assert _x_span(mdl, b) == (lb, hb), "the owner's line-up never moves"
    la2, ha2 = _x_span(mdl, a)
    assert la2 - la == pytest.approx(0.3, abs=0.04) and ha2 - ha == pytest.approx(0.3, abs=0.04)
    (entry,) = SH._hist(h).data[SH.PLACES][pid]["replaced"]
    assert entry["onto"] == b and entry["onto_by"] == "owner" and [m["map_id"] for m in entry["members"]] == [a] and entry["how"] == "automatic"
    cp = next(p for p in cal.data["points"] if p["id"] == "cp_scan")
    assert (cp["x_m"], cp["y_m"]) == (x, y), "calibration metres never move"
    assert [cp["x_frac"], cp["y_frac"]] == pytest.approx(list(mdl.metres_to_map_frac(x, y, a)), abs=1e-4), "drawn where the plan now puts them"
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=a)
    assert pv["replace"]["undo"]["shown"] and pv["replace"]["ledger"][-1]["onto"] == b and pv["replace"]["ledger"][-1]["onto_by"] == "owner"
    u = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=a, shown=pv["replace"]["undo"]["shown"])
    assert u == {"ok": True, "put_back": 1} and _x_span(mdl, a) == pytest.approx((la, ha), abs=0.002) and _x_span(mdl, b) == (lb, hb)


def test_a_place_is_seen_whole_by_the_walls_a_scan_measured_never_a_traced_outlines_edge():
    """An older scan read from its plan (its walls its outline's edges, `traced`: one closed across the opening to the
    hall) and a newer scan that measured the room whole, open along its north side to the hall: the newer looks complete in the
    room by the walls a scan measured (the traced line across the opening is no wall it could have seen), so the chair
    only the older saw is gone ("If they look complete the new one wins"). (6c2a70ede counted the traced line, and drew
    the chair.)"""
    room = _box(0.0, 0.0, 6.0, 4.0)
    measured = [[[0.0, 0.0], [6.0, 0.0]], [[6.0, 0.0], [6.0, 4.0]], [[0.0, 4.0], [0.0, 0.0]]]   # open along its north side to the hall
    traced = _rect(0.0, 0.0, 6.0, 4.0)
    old = _place_scan(1, traced, heights={"traced": True}, day="2026-12-01", outlines=[{"poly": room}],
                      objects=[{"c": "chair", "poly": _box(4.0, 1.0, 4.6, 1.6)}, {"c": "sofa", "poly": _box(1.0, 1.0, 3.0, 2.0)}])
    new = _place_scan(2, measured, heights={"foot": 0.0, "top": 2.5}, day="2026-12-28", outlines=[{"poly": room}], floors=[{"poly": room, "h": 0.0}],
                      objects=[{"c": "sofa", "poly": _box(1.0, 1.0, 3.0, 2.0)}])
    m = SH.build_place([old, new], drawn={"Room": room})
    assert [o["c"] for o in m["objects"]] == ["sofa"] and [g["c"] for g in m["objects_gone"]] == ["chair"], m["objects_gone"]


def test_a_group_that_wont_line_up_draws_no_second_set_over_its_place():
    """A later scan set down wrong by its upload, that won't line up with its place: heard apart, not lined up; its pieces
    standing on the place are no second set over the place's own (left out), one standing elsewhere is drawn lighter.
    (6c2a70ede drew both.)"""
    one = _rec(1, 0.0, 0.0, 4.0, 3.0, objects=[("table", (1.0, 1.0, 2.0, 2.0))])
    bad = _rec(2, 2.0, 0.5, 6.0, 2.0, objects=[("sofa", (5.0, 1.0, 7.0, 2.0)), ("table", (2.6, 1.0, 3.6, 2.0))])
    got = SH.places_of(_snap([one, bad], {}))
    main, = [p for p in got if not p.get("apart_of")]
    apart, = [p for p in got if p.get("apart_of")]
    assert [o["c"] for o in main["objects"]] == ["table"] and apart["not_lined_up"] is True
    assert [o["c"] for o in apart["objects"]] == ["sofa"] and apart["objects"][0]["not_lined_up"] is True


# ═══ C-2 and C-5 ═══════════════════════════════════════════════════════════════

def test_a_records_save_that_fails_is_answered_in_the_cards_words(monkeypatch):
    """Keep as drawn, a Keep's Undo, a scan left out and a change answered put memory back and raise SaveFailed: the
    command answers "not_saved" (6c2a70ede let it out as an unhandled error)."""
    from unittest.mock import MagicMock
    conn = MagicMock()

    async def work():
        raise SH.SaveFailed("no")
    _run(SH._answer(conn, {"id": 3}, work))
    res = conn.send_result.call_args[0][1]
    assert res["ok"] is False and res["code"] == "not_saved" and res["message"] == SH.NOT_SAVED_MESSAGE


def test_a_place_whose_re_place_by_itself_failed_is_not_tried_again_at_every_start(monkeypatch, tmp_path, disk):  # noqa: F811
    """Its re-place fails after its backup (put back whole): looked at again at the next start, REPLACE_TRIES starts at
    most, each with its backup; then looked at for good, its marker "failed", and the next start takes no backup and
    tries nothing by itself (6c2a70ede kept the pass open: a backup and a try at every start); its card still offers it."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    pid = _as_before_this_version(h, mdl, sid)

    async def fail(*a, **k):
        raise SH.Refused("failed", "no")
    monkeypatch.setattr(SH, "_write_replace", fail)
    n = len(_backups(tmp_path))
    for k in range(1, SH.REPLACE_TRIES + 1):
        assert _run(SH.async_replace_after_update(h))["replaced"] == 0 and len(_backups(tmp_path)) == n + k
    assert SH._hist(h).data[SH.PLACES][pid]["once"]["state"] == "failed" and SH._hist(h).data.get(SH.REPLACE_PASS)
    assert _run(SH.async_replace_after_update(h))["replaced"] == 0 and len(_backups(tmp_path)) == n + SH.REPLACE_TRIES, "no backup after"
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    assert pv["replace"]["state"] in ("auto", "suggest") and pv["replace"]["shown"]
