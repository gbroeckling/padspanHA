"""Scans of one place, fix round 5 (a live check on a test Home Assistant and a re-check of round 4, 2026-12-28). Each held
here over made-up scans only (no real house's data):
  - F1   a scan that meets its place and won't line up with it (no line, or its walls there mostly lying on nothing of
         the place's, REG_AGREE) takes no part in the place: heard apart where it stands, its pieces drawn lighter as not
         lined up, no room link from it, nothing moved by itself; a place of one capture must lie on the plan instead
  - F2   two files are one capture only where where they came from says they may be (_one_session), and their
         geometry confirms it: two good scans of one room added days apart are two captures
  - F3   one plan is one file: a record read from a plan never stands beside the upload's own record of it, and an
         upload never keeps one
  - R-B  a scan nobody fitted stays not placed when its plan moves to another floor (the LiDAR walk's gate)
  - R-C  a third capture's piece pairs with the nearest place a capture saw the known piece, never twice
"""
from __future__ import annotations

from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_house3d_import as HI
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_plan_build import _call
from tests.test_scan_history import _box, _place_scan, _recs, _square
from tests.test_scan_places_round3 import _ROOMS, _T12, _rec, _snap


# ═══ F1: a scan that won't line up takes no part in its place ═════════════════════

def test_a_rescan_that_meets_its_place_and_wont_line_up_is_drawn_apart_as_not_lined_up():
    """The place: a 4 x 3 m room. A later scan of it, set down wrong by its upload, a 6 x 2 m outline across it: it meets
    the place and lines up with none of it. It takes no part in the place (its sofa is not the place's), is heard where
    it stands with its pieces drawn lighter as not lined up and no room link, and the place is never moved by itself
    for it. (Round 5c's re-check: set down by hand it would be the owner's line-up, and the place would stand on it:
    tests/test_scan_places_round5d.py.)"""
    one = _rec(1, 0.0, 0.0, 4.0, 3.0, objects=[("table", (1.0, 1.0, 2.0, 2.0))])
    bad = _rec(2, 2.0, 0.5, 6.0, 2.0, objects=[("sofa", (5.0, 1.0, 7.0, 2.0))])
    snap = _snap([one, bad], {})
    snap["maps"]["s2"]["plan"] = {"passages": [{"a": [0.3, 0.05], "b": [0.35, 0.05], "confirm": False}], "furniture": []}
    got = SH.places_of(snap)
    main, = [p for p in got if not p.get("apart_of")]
    apart, = [p for p in got if p.get("apart_of")]
    assert [m["left_out"] for m in main["members"]] == [None, "not_lined_up"] and [o["c"] for o in main["objects"]] == ["table"]
    assert main["not_lined_up"] is False and apart["not_lined_up"] is True and apart["passages"] == []
    assert all(o["unsure"] and o["not_lined_up"] for o in apart["objects"])
    seen = {p["recipe"]["kind"]: p["scan_seen"] for p in HI.scan_pieces_of(got).values()}
    assert seen["sofa"].get("not_lined_up") is True and seen["sofa"].get("unsure") is True and "not_lined_up" not in seen["table"]


def test_a_scan_whose_walls_mostly_lie_on_nothing_of_the_place_is_not_lined_up():
    """A floor's scan dropped over the room where its own walls cross the room's floor: the room's four walls lie on
    lines of it (the smaller side agrees), but most of its walls there lie on nothing of the room's. Not lined up: left
    out, never merged where it was dropped. Laid over the room where none of its walls cross it, it lines up. (Round 5's
    own case, restored as round 5 wrote it after round 5c had moved its walls off the room's: the free-space test refuses
    it, walls standing where the room's scan saw open floor, whatever their nearness says.)"""
    room = [[list(a), list(b)] for a, b in _square(0.0, 0.0, 4.0, 3.0)]
    grid = [[[x, -3.0], [x, 6.0]] for x in (0.0, 4.0, 8.0)] + [[[-4.0, y], [8.0, y]] for y in (0.0, 3.0, 6.0)]
    crossing = [[[x, 0.0], [x, 3.0]] for x in (1.0, 2.0, 3.0)] + [[[0.0, 1.5], [4.0, 1.5]]]
    a = _place_scan(1, room)
    m = SH.build_place([a, _place_scan(2, grid + crossing)])
    assert m["scans"][1].get("left_out") == "not_lined_up" and "s2" not in m["moves"], m["scans"][1]
    m = SH.build_place([a, _place_scan(2, grid)])
    assert m["scans"][1]["lined_up"] is True


def test_a_place_of_one_capture_must_lie_on_the_plan():
    """A scan alone in its place, its upload having dropped it 4.3 m and 1.9 m off its room: no other scan to agree with, so the
    plan must. Its walls lie on none of the drawn rooms' edges: it is drawn lighter as not lined up, its card says to line
    it up, and it is never re-placed by itself. Standing on its room, it is the place as before."""
    rooms = {"Living": ("main", _box(1.0, 0.0, 8.3, 10.2)), "Nook": ("main", _box(8.3, 0.0, 10.3, 10.2))}
    for x0, y0, off in ((5.3, 2.0, True), (1.0, 0.1, False)):
        snap = _snap([_rec(1, x0, y0, 7.3, 10.0, objects=[("table", (x0 + 2, 3.0, x0 + 3.2, 3.8))])], rooms)
        every = SH._records_of(snap)
        model = SH.place_model(snap, every[0], every)
        assert model["off_plan"] is off, (x0, model["plan_agree"])
        (p,) = SH.places_of(snap)
        assert p["not_lined_up"] is off and all(bool(o.get("not_lined_up")) is off for o in p["objects"])
        if off:
            assert model["replace"]["state"] != "auto", model["replace"]
    assert SH.plan_agreement([[[0.0, 0.0], [1.0, 0.0]]], {}) is None


def test_the_scan_furniture_of_a_place_not_lined_up_says_so_to_the_views():
    """Pure: a piece from a scan not lined up says so in scan_seen, beside unsure (the views draw it lighter)."""
    p = {"floor_id": "main", "objects": [{"id": "imp_1:imp_1#0", "c": "sofa", "at": [2.0, 2.0], "size_m": [2.2, 0.9], "turn_deg": 0.0, "h": 0.8,
                                         "captures": 1, "unsure": True, "not_lined_up": True}]}
    (piece,) = HI.scan_pieces_of([p]).values()
    assert piece["scan_seen"] == {"captures": 1, "unsure": True, "not_lined_up": True}
    assert WM.scan_passages_m([{"floor_id": "main", "passages": [], "not_lined_up": True}]) == []


# ═══ F2: a capture is one by where its files came from ═════════════════════════

def _captures(recs):
    snap = _snap(recs, {})
    (p,) = SH.places_of(snap)
    return [sorted(c["map_ids"]) for c in p["captures"]]


def test_two_good_scans_of_one_room_added_days_apart_are_two_captures_whatever_their_walls_say():
    """Two scans of one room whose walls lie on each other to the millimetre: added two days apart they are two captures
    (the later a rescan); a DXF and a JSON added a minute apart, one session's pair, one (two JSONs a minute apart, a
    quick rescan, two: round 5c); the same file twice, one; one added since records were kept and one read from its
    plan, never one."""
    def pair(at1, at2, **two):
        a, b = _rec(1, 0.0, 0.0, 4.0, 3.0), _rec(2, 0.0, 0.0, 4.0, 3.0)
        a["at"], b["at"] = at1, at2
        b.update(two)
        return [a, b]
    assert _captures(pair("2026-12-21T10:00:00Z", "2026-12-23T10:00:00Z", file="dxf")) == [["s1"], ["s2"]]
    assert _captures(pair("2026-12-21T10:00:00Z", "2026-12-21T10:01:00Z", file="dxf")) == [["s1", "s2"]]
    assert _captures(pair("2026-12-21T10:00:00Z", "2026-12-25T10:00:00Z", sha="sha1")) == [["s1", "s2"]], "the same file"
    a, b = pair(None, "2026-12-28T20:47:00Z")
    a.update(backfilled=True)
    assert _captures([a, b]) == [["s1"], ["s2"]], "a rescan is a new capture of a place scanned before records"


# ═══ F3: one plan, one file ═════════════════════════════════════════════════════

def test_a_record_read_from_a_plan_never_stands_beside_the_uploads_own_record_of_it():
    """A plan with its upload's record, and a record read from the same plan kept beside it (as an earlier version kept
    one): one file, the upload's; the other is not read, and stays stored as it was."""
    real = _rec(1, 0.0, 0.0, 4.0, 3.0)
    twin = {**_rec(1, 0.0, 0.0, 4.0, 3.0), "id": "old_s1", "backfilled": True, "at": None, "sha": None}
    snap = _snap([real], {})
    snap["stored"]["old_s1"] = twin
    every = SH._records_of(snap)
    assert [r["id"] for r in every] == ["imp_1"]
    (p,) = SH.places_of(snap)
    assert p["counts"]["files"] == 1 and "old_s1" in snap["stored"]


def test_an_upload_never_keeps_a_record_read_from_its_own_plan(monkeypatch, tmp_path, disk):  # noqa: F811
    """A kitchen scanned before records were kept (its plan only), then a new scan of it uploaded: the upload keeps the
    older scan's record read from its plan (its place outlives the plan), and its own record, never a second one read
    from its own plan."""
    from tests.test_scan_history import _house, _upload
    from tests.test_scan_history import _scan as kitchen_scan
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    first = _upload(h, conn, kitchen_scan())["map"]["id"]
    for rid in [k for k, r in _recs(h).items() if r["map_id"] == first]:
        _recs(h).pop(rid)                                       # as from before records were kept
    second = _upload(h, conn, kitchen_scan(4.04))["map"]["id"]
    mine = [r for r in _recs(h).values() if r["map_id"] == second]
    assert [r.get("backfilled", False) for r in mine] == [False], [r["id"] for r in mine]
    assert any(r["map_id"] == first and r.get("backfilled") for r in _recs(h).values()), "the older scan's kept, as before"


# ═══ R-B: a scan nobody fitted stays not placed ═══════════════════════════════

def test_a_scan_nobody_fitted_stays_not_placed_when_its_plan_moves_to_another_floor(monkeypatch, tmp_path, disk):  # noqa: F811
    """Its upload fitted it nowhere; its plan is then moved to another floor. Nobody fitted or lined it up: the walk's
    gate stays shut (no LiDAR calibration through a placement nobody made). A fitted one moved is placed by its upload,
    not known for certain there."""
    from custom_components.padspan_ha import lidar_walk as LW
    from tests.test_lidar_walk import PHONE, _walk_house
    rec = {"id": "imp_1", "placement": dict(_T12), "floor_id": "main"}
    assert SH._placed(rec, {"fit": False, "floor_id": "upper"}, dict(_T12)) is False
    assert SH._placed(rec, {"fit": True, "floor_id": "upper"}, dict(_T12)) == "upload"
    assert SH._upload_known(rec, {"fit": True, "floor_id": "upper"}) is False and SH._upload_known(rec, {"fit": True, "floor_id": "main"}) is True
    h, conn, mdl, ms, cal, up = _walk_house(monkeypatch, tmp_path, disk)
    m = ms.get_map(up["map"]["id"])
    m["scan"]["placed"] = {"fit": False}
    m["floor_id"] = "upper"
    assert _call(LW.ws_walk_start, h, conn, map_id=up["map"]["id"], device_id=PHONE)["error"] == "not_placed"


# ═══ R-C: a third capture's piece, once ═══════════════════════════════════════

def _chair(x, y=1.0, **kw):
    return {"c": "chair", "poly": _box(x - 0.2, y - 0.2, x + 0.2, y + 0.2), "b": 0.0, "h": 0.9, **kw}


def test_a_third_captures_piece_pairs_with_where_a_capture_saw_it_never_stands_twice():
    """A saw the chair at 1.0 m, B (the whole room) at 1.5, C (part of the room) at 1.9: 0.4 m from where B saw it, 0.9
    from A. One chair, seen by all three, where B saw it (the newest that saw the room whole)."""
    room = [{"poly": _box(0, 0, 4, 3)}]
    a = _place_scan(1, _square(), outlines=room, objects=[_chair(1.0)], day="2026-12-01")
    b = _place_scan(2, _square(), outlines=room, objects=[_chair(1.5)], day="2026-12-10")
    c = _place_scan(3, _square()[:2], outlines=[{"poly": _box(0, 0, 4, 1.5)}], objects=[_chair(1.9)], day="2026-12-20")
    (chair,) = SH.build_place([a, b, c])["objects"]
    assert sorted(chair["seen_by"]) == ["s1", "s2", "s3"] and round(SH._centre(chair["poly"])[0], 2) == 1.5

