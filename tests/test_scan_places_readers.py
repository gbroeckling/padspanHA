"""Scans of one place, every reader (2026-12-27, the owner: "The double scanned livingroom needs better logic so a double
scan is smart enough to choose the best info from both scans and improve the overall accuracy"). Each reader of what
room scans show asks the place's fused model (scan_history.places_now), so two files of one capture (a twin) and two
captures of one room never both draw, count or vote. One test a reader, over made-up scans only (no real house's data):
  - the 3D house's and the Atlas's "Furniture from scans" (ws_house3d_import.scan_pieces): one box a piece, unsure ones
    and ones outside the drawn rooms marked to draw lighter, a piece facing the way the scans saw it, a measured height
    beating a guessed one; a scan that won't line up with its place heard once where it stands
  - the rooms' connections (ws_maps.scan_passages_m): one link a passage of a place
  - the stairs and the lofts a scan shows: one flight, one loft a place, offered on one card
  - a plan's correction: a twin never checks its own capture
  - floor stacking and the storeys an upload remembers: one vote, one voice a capture
  - the usage report: places, captures and files counted apart
  - the Library row: a place's re-place said on it
(Furnish's guess and Size to the scan read the same pieces: tests/js/live_aboard_furnish.mjs; the flat Atlas's lighter
drawing: tests/js/atlas_gets_la.mjs; the card: tests/js/scan_next.mjs.)
"""
from __future__ import annotations

import base64
import copy
import json
import math

import pytest

from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_house3d_import as HI
from custom_components.padspan_ha import ws_maps as WM
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_roomplan_import import _bytes, _room
from tests.test_scan_history import _box, _house, _place_scan, _recs, _square


def _b64(w=4.0, low=False, stairs=False, pad="") -> str:
    """A made-up RoomPlan scan of a w x 3 m kitchen with its table (RoomPlan "low" about it where `low`), and a flight of
    stairs where `stairs`; `pad`: trailing bytes, another file of the same capture (another sha, the same geometry)."""
    doc = _room(0.0, 0.0, w, 3.0)
    if low:
        doc["objects"][0]["confidence"] = {"low": {}}
    if stairs:
        doc["objects"].append({**copy.deepcopy(doc["objects"][0]), "category": {"stairs": {}}, "dimensions": [1.0, 2.7, 2.6]})
        doc["objects"][-1]["transform"] = list(doc["objects"][-1]["transform"])
        doc["objects"][-1]["transform"][12] = w - 0.7
        doc["objects"][-1].pop("confidence", None)
    for i, k in enumerate(("walls", "doors", "windows", "floors", "objects")):
        for j, e in enumerate(doc[k]):
            e["identifier"] = f"00000000-0000-0000-{i:04d}-{j:012d}"
    return base64.b64encode(_bytes(doc) + pad.encode()).decode("ascii")


def _up(h, conn, b64, room="Kitchen", kind=None):
    """A scan uploaded; `kind`: the file kind its record says (another file of the same capture is another kind: its
    USDZ beside its JSON, scan_history._one_session), as a USDZ of the same scan would be read."""
    out = _call(WM.ws_maps_scan_create, h, conn, floor_id="main", file_base64=b64, name="", room=room)
    assert out["ok"] is True, out
    if kind:
        for rid, r in list(_recs(h).items()):
            if r["map_id"] == out["map"]["id"]:
                _recs(h)[rid] = {**r, "file": kind}
    return out["map"]["id"]


def _places(h, floor=None):
    return _run(SH.places_now(h, floor))


# ═══ the 3D house's and the Atlas's furniture from scans ══════════════════════

def test_furniture_from_scans_draws_each_piece_once_twins_and_captures_alike(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _up(h, conn, _b64(low=True))
    first = _run(HI.scan_pieces(h))
    (pid,) = first
    assert first[pid]["scan_seen"] == {"captures": 1, "unsure": True}, "RoomPlan was unsure of it, and no other capture saw it: lighter"
    _up(h, conn, _b64(low=True, pad=" "), kind="usdz")          # the same capture's other file: one voice, still one box
    twin = _run(HI.scan_pieces(h))
    assert list(twin) == [pid] and twin[pid]["scan_seen"] == {"captures": 1, "unsure": True}
    _up(h, conn, _b64(4.04))                                   # another capture of the room, 4 cm wider: one box, now sure
    both = _run(HI.scan_pieces(h))
    assert list(both) == [pid], "its id is its place's and its detail's: the same box, stable as scans come"
    assert both[pid]["scan_seen"] == {"captures": 2} and both[pid]["recipe"]["kind"] == "table" and both[pid]["floor_id"] == "main"
    (p,) = _places(h)
    assert p["counts"] == {"files": 3, "captures": 2, "twins": 1, "seen_by_2": p["counts"]["seen_by_2"], "unsure": 0, "beyond": 0}
    assert [m["map_id"] for m in p["members"]][0] == a


def test_a_fused_piece_faces_the_way_its_scans_saw_it_and_a_measured_height_beats_a_guessed_one():
    """A sofa's footprint runs from its back left corner along its width first: fused, it still does (its back where the
    scans saw it, never turned round by a box's symmetry); a DXF's guessed height loses to a captured one."""
    def sofa(cx, w, d, turn_deg, **kw):
        t = math.radians(turn_deg)
        return {"c": "sofa", "poly": SH._box_poly(cx, 2.0, w, d, t), "b": 0.0, "h": 0.8, **kw}
    # Facing south (its first side running west: 180 degrees), seen twice a few centimetres apart.
    obs = [{**sofa(2.0, 2.2, 0.9, 180.0, q="high"), "_w": 1.0, "_n": 0}, {**sofa(2.03, 2.25, 0.92, 179.0, q="medium"), "_w": 0.6, "_n": 1}]
    got = SH._fuse_object(obs)
    face = math.degrees(SH._facing(got["poly"]))
    assert abs(((face - 180.0 + 180) % 360) - 180) < 2.0, face
    assert math.dist(got["poly"][0], got["poly"][1]) == pytest.approx(2.22, abs=0.03), "its width along its first side"
    guessed = [{**sofa(2.0, 2.2, 0.9, 0.0, g=1), "h": 0.85, "_w": 0.3, "_n": 0}, {**sofa(2.0, 2.2, 0.9, 0.0, q="low"), "h": 0.72, "_w": 0.3, "_n": 1}]
    assert SH._fuse_object(guessed)["h"] == 0.72, "the captured height, never averaged with a guess"
    p = {"objects": [{"id": "imp_1:imp_1#0", "c": "sofa", "at": [2.0, 2.0], "size_m": [2.2, 0.9], "turn_deg": 180.0, "h": 0.8, "captures": 2}]}
    (piece,) = HI.scan_pieces_of([{"floor_id": "main", **p}]).values()
    assert piece["rotation"] == 180.0 and piece["recipe"]["width_m"] == 2.2 and piece["recipe"]["kind"] == "sofa"


def _rec(i, x0, *, rooms=("Hall",), objects=(), at="2026-12-0%dT00:00:00Z"):
    """A made-up record of a 4 x 3 m room at x0 (fractions of a 20 x 10 m picture), its plan "s<i>"."""
    f = lambda x, y: [round(x / 20, 4), round(y / 10, 4)]  # noqa: E731
    P = [(x0, 0.0), (x0 + 4, 0.0), (x0 + 4, 3.0), (x0, 3.0)]
    walls = [{"w": f(*P[k - 1]) + f(*P[k]), "foot": 0.0, "top": 2.5} for k in range(4)]
    return {"id": f"imp_{i}", "map_id": f"s{i}", "at": at % i, "name": f"Scan {i}", "file": "json", "app": "RoomPlan", "sha": f"sha{i}",
            "floor_id": "main", "level": None, "levels": [], "rooms": list(rooms), "placement": _T, "outlines": [[f(*p) for p in P]],
            "s3": {"walls": walls, "doors": [], "openings": [], "floors": [], "sections": [],
                   "objects": [{"c": c, "p": [f(*p) for p in _box(*box)], "b": 0.0, "h": 0.75} for c, box in objects]},
            "rescan_of": None, "corrected": [], "place": "imp_1"}


_T = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 20.0, "scale_y_m": 10.0, "shear_rad": 0.0}


def _snap(recs, rooms=None, fit=False):
    return {"stored": {r["id"]: r for r in recs}, "places": {}, "t": {r["map_id"]: dict(_T) for r in recs}, "cache": {}, "doors": {},
            "maps": {r["map_id"]: {"id": r["map_id"], "kind": "scan", "name": r["name"], "floor_id": "main", "fit": fit, "traced": [], "lofts": 0,
                                   "scan": None, "plan": {"passages": [], "furniture": []}, "answers": {"stairs": [], "lofts": []}} for r in recs},
            "rooms": rooms if rooms is not None else {}}


def test_a_scan_that_wont_line_up_with_its_place_is_heard_once_where_it_stands():
    """Two scans picked into one room name, each placed by its upload, twelve metres apart (the second meets nothing of
    the first where it stands): never merged where it happens to stand, and never lost either: heard in an entry of its
    own, its sofa drawn once, where its plan stands."""
    one = _rec(1, 0.0, objects=[("table", (1.0, 1.0, 2.0, 2.0))])
    far = _rec(2, 12.0, objects=[("sofa", (13.0, 1.0, 15.0, 2.0))])
    got = SH.places_of(_snap([one, far], fit=True))
    assert [p.get("apart_of") for p in got] == [None, "imp_1"]
    assert [m["left_out"] for m in got[0]["members"]] == [None, "apart"] and got[1]["id"] == "imp_1+imp_2"
    pieces = HI.scan_pieces_of(got)
    assert sorted(p["recipe"]["kind"] for p in pieces.values()) == ["sofa", "table"]
    sofa = next(p for p in pieces.values() if p["recipe"]["kind"] == "sofa")
    assert sofa["x_m"] == pytest.approx(14.0, abs=0.01), "where its plan stands"
    assert SH.counts_of(got) == {"places": 1, "captures": 2, "files": 2, "not_lined_up": 0, "off_plan": 0}
    dropped = _snap([one, far], fit=True)
    dropped["places"] = {"imp_1": {"dropped": ["imp_2"]}}
    assert len(SH.places_of(dropped)) == 1, "one the owner left out of its place is heard nowhere"


def test_a_piece_outside_every_drawn_room_is_marked_to_draw_lighter():
    got = SH.places_of(_snap([_rec(1, 0.0, objects=[("table", (1.0, 1.0, 2.0, 2.0)), ("sofa", (3.6, 1.0, 3.9, 2.0))])],
                             rooms={"Hall": {"floor": "main", "points": [[0, 0], [2.5, 0], [2.5, 3], [0, 3]]}}))
    seen = {p["recipe"]["kind"]: p["scan_seen"] for p in HI.scan_pieces_of(got).values()}
    assert seen == {"table": {"captures": 1}, "sofa": {"captures": 1, "outside": True}}


# ═══ the rooms' connections ═══════════════════════════════════════════════════

def _entry(scans, pid="imp_1"):
    m = SH.build_place(scans)
    return SH._place_now({**m, "id": pid, "floor_id": "main", "members": [], "gone": [], "replace": None})


def test_a_passage_two_files_or_two_captures_saw_is_one_link():
    door = {"line": [[4.0, 1.0], [4.0, 2.0]], "confirm": False}
    a = _place_scan(1, [list(map(list, q)) for q in _square()], passages=[door], day="2026-12-01")
    twin = _place_scan(2, [list(map(list, q)) for q in _square()], passages=[door], day="2026-12-01")
    other = _place_scan(3, [list(map(list, q)) for q in _square()], passages=[{**door, "line": [[4.0, 1.03], [4.0, 2.04]]}], day="2026-12-20")
    for scans in ([a, twin], [a, other], [a, twin, other]):
        got = WM.scan_passages_m([_entry(scans)])
        assert len(got) == 1, [len(scans), got]
        (lk,) = got
        assert lk["ref"] == "imp_1:s1#p0" and lk["floor_id"] == "main" and lk["confirm"] is False, "its id from the place and the passage's own name"


# ═══ stairs and lofts: one flight, one loft a place ═══════════════════════════

def test_one_flight_a_place_is_offered_on_one_card_twins_and_captures_alike(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import scan_stairs as SS
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _up(h, conn, _b64(stairs=True))
    b = _up(h, conn, _b64(stairs=True, pad=" "), kind="usdz")  # the same capture's other file
    c = _up(h, conn, _b64(4.04, stairs=True))                   # another capture of the room
    rows = {m: _call(SS.ws_scan_stairs_preview, h, conn, map_id=m)["stairs"] for m in (a, b, c)}
    assert all(len(r) == 1 for r in rows.values()), rows
    speakers = [m for m, r in rows.items() if "same" not in r[0]]
    assert speakers == [c], "the newest scan's card offers it"
    assert rows[a][0]["same"] == {"map_id": c, "n": 1, "name": ms.get_map(c)["name"]} and rows[b][0]["same"]["map_id"] == c
    refused = _call(SS.ws_scan_stairs_keep, h, conn, map_id=a, stairs=1)
    assert refused["ok"] is False and refused["code"] == "same_place" and refused["same"]["map_id"] == c
    assert _call(SS.ws_scan_stairs_not, h, conn, map_id=b, stairs=1)["code"] == "same_place"
    # Answered on one card, that one speaks for the place from then on (the owner's answer stands).
    assert _call(SS.ws_scan_stairs_not, h, conn, map_id=c, stairs=1)["ok"] is True
    assert _call(SS.ws_scan_stairs_preview, h, conn, map_id=a)["stairs"][0]["same"]["map_id"] == c
    # A Keep on the speaker lays the place's flight: every capture of it fused.
    assert _call(SS.ws_scan_stairs_undo, h, conn, map_id=c, stairs=1)["ok"] is True
    heard, flights = _run(SH.answers_now(h, c, "main", "stairs"))
    fused = flights[heard[1]["flight"]]
    assert fused["captures"] == 2 and fused["h"] == pytest.approx(2.7, abs=0.01)


def test_one_loft_a_place_is_offered_on_one_card(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import scan_lofts as SL
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _up(h, conn, _b64())
    b = _up(h, conn, _b64(pad=" "))
    loft = {"n": 1, "outline": [[0.2, 0.2], [0.6, 0.2], [0.6, 0.6], [0.2, 0.6]], "floor_m": 2.4, "edges": [], "over": None, "confidence": "high",
            "evidence": ["raised_floor"], "area_m2": 3.0, "state": "open"}
    for m in (a, b):
        ms.get_map(m)["scan"]["lofts"] = [copy.deepcopy(loft)]
    pa = _call(SL.ws_scan_lofts_preview, h, conn, map_id=a)["lofts"][0]
    pb = _call(SL.ws_scan_lofts_preview, h, conn, map_id=b)["lofts"][0]
    assert pa["same"]["map_id"] == b and "same" not in pb, (pa, pb)
    assert _call(SL.ws_scan_lofts_keep, h, conn, map_id=a, loft=1)["code"] == "same_place"
    assert _call(SL.ws_scan_lofts_not, h, conn, map_id=a, loft=1)["code"] == "same_place"
    assert _call(SL.ws_scan_lofts_not, h, conn, map_id=b, loft=1)["ok"] is True


def test_the_answers_rule_the_answered_one_speaks_else_the_newest():
    """Pure (_answers): each plan's flights and lofts laid on the model; one speaks a group."""
    t = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 10.0, "scale_y_m": 10.0}
    sq = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]]
    snap = {"maps": {f"s{i}": {"answers": {"stairs": [], "lofts": [{"n": 1, "state": st, "outline": sq}]}} for i, st in ((1, "open"), (2, "open"), (3, "open"))}}
    model = {"members": [{"id": f"imp_{i}", "map_id": f"s{i}", "t": t} for i in (1, 2, 3)], "moves": {f"imp_{i}": (0.0, (0.0, 0.0), (0.0, 0.0)) for i in (1, 2, 3)},
             "objects": []}
    rows = SH._answers(snap, model)["lofts"]
    assert [(x["map_id"], x["speaker"]) for x in rows] == [("s1", False), ("s2", False), ("s3", True)] and all(x["with"] == {"map_id": "s3", "n": 1} for x in rows)
    snap["maps"]["s1"]["answers"]["lofts"][0]["state"] = "kept"
    rows = SH._answers(snap, model)["lofts"]
    assert [x["speaker"] for x in rows] == [True, False, False] and rows[2]["with"] == {"map_id": "s1", "n": 1}


# ═══ a plan's correction ══════════════════════════════════════════════════════

def test_a_twin_never_checks_its_own_capture_a_correction_needs_another(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import scan_correct as S
    from tests.test_scan_correct import _apply
    from tests.test_scan_correct import _house as correct_house
    h, conn, mdl, ms, cal = correct_house(monkeypatch, tmp_path, disk)
    assert _apply(h, conn, outline="rectangle")["ok"] is True
    twin = copy.deepcopy(ms.get_map("s1"))
    twin.update(id="s1c", name="Kitchen scan, its DXF")
    ms.data["maps"].append(twin)
    mdl.data["map_transforms"]["s1c"] = copy.deepcopy(mdl.data["map_transforms"]["s1"])
    p = _call(S.ws_scan_correct_preview, h, conn, scan_id="s1c", map_id="n1", room="Kitchen")
    assert p.get("check") is None, "the same capture says the same again: no check of the correction made from it"
    assert all(r["scan_id"] != "s1" for r in p.get("rooms_used") or []), "nor another room bearing on the plan"


# ═══ floor stacking and the storeys an upload remembers ═══════════════════════

def test_floor_stacking_hears_one_vote_a_capture():
    from custom_components.padspan_ha import floor_stack as FS
    levels = [{"id": "story_0", "n": 1}, {"id": "story_1", "n": 2}]
    recs = []
    for i, pad in ((1, 0.0), (2, 0.0)):                        # two files of one capture: the same walls to the millimetre,
        r = _rec(i, pad, at="2026-12-01T00:0%d:00Z")            # added a minute apart (one session's pair: a JSON and its USDZ)
        r.update(level=levels[0], levels=levels, other_storeys=[{**levels[1], "walls": [[0.0, 0.0, 0.2, 0.0]]}], file="json" if i == 1 else "usdz")
        recs.append(r)
    inp = {"floors": [{"id": "main", "name": "Main", "storey": 0}, {"id": "upper", "name": "Upper", "storey": 1}], "rooms": [], "snap": _snap(recs)}
    main = next(f for f in FS.floors_of(inp) if f["id"] == "main")
    assert [s["map_id"] for s in main["scans"]] == ["s2"], "one vote: the capture's newest file"
    other = _rec(3, 0.0, at="2026-12-0%dT00:00:00Z")
    other["s3"]["walls"][0]["w"] = [0.0, 0.004, 0.2, 0.004]     # another capture: 4 cm off along one wall
    other.update(level=levels[0], levels=levels, other_storeys=[{**levels[1], "walls": [[0.0, 0.0, 0.2, 0.0]]}])
    inp["snap"] = _snap([*recs, other])
    main = next(f for f in FS.floors_of(inp) if f["id"] == "main")
    assert sorted(s["map_id"] for s in main["scans"]) == ["s2", "s3"], "another capture is another vote"


def test_the_storeys_an_upload_remembers_are_one_voice_a_capture(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    a = _up(h, conn, _b64())
    b = _up(h, conn, _b64(pad=" "), kind="usdz")
    mdl.data["floors"] = [{"id": "main", "name": "Main", "level": 0}, {"id": "upper", "name": "Upper", "level": 1}]
    levels = [{"id": "story_0", "n": 1, "name": "Storey 1", "elevation_m": 0.0}, {"id": "story_1", "n": 2, "name": "Storey 2", "elevation_m": 2.8}]
    for rid, r in list(_recs(h).items()):
        # The JSON knows both storeys; its USDZ, read with fewer, only the one drawn.
        _recs(h)[rid] = {**r, "level": levels[0], "levels": levels if r["map_id"] == a else []}
    sha_b = next(r["sha"] for r in _recs(h).values() if r["map_id"] == b)
    alone = SH.storey_links(h)
    assert alone[sha_b] == {"story_0": "main"}
    voices = SH.voices_of(_places(h))
    assert voices[a]["capture"] == voices[b]["capture"]
    assert SH.storey_links(h, voices)[sha_b] == {"story_0": "main", "story_1": "upper"}, "what either file says is said for both"


# ═══ the usage report, and the Library row ════════════════════════════════════

def test_the_report_counts_places_captures_and_files_apart(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import telemetry as T
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _up(h, conn, _b64())
    _up(h, conn, _b64(pad=" "), kind="usdz")
    _up(h, conn, _b64(4.04))
    _run(T.ensure_scan_places(h))
    assert h.data[SH.DOMAIN][SH.PLACES_COUNTS] == {"places": 1, "captures": 2, "files": 3, "not_lined_up": 0, "off_plan": 0}
    plans = T.build_payload(h)["env"]["plans"]
    assert (plans["scan_n"], plans["scan_captures_n"], plans["scan_places_n"]) == ("2_3", "2_3", "1")
    T.assert_shareable(T.build_payload(h))
    bad = T.build_payload(h)
    bad["env"]["plans"]["scan_rooms_n"] = "1"
    with pytest.raises(ValueError):
        T.assert_shareable(bad)
    assert T.plan_sources([{"id": "s", "kind": "scan", "floor_id": "main"}], {}, {"places": 0, "captures": 0}) == {"scan": "unscaled", "scan_n": "1"}


def test_a_scan_row_says_its_places_re_place_suggested_or_done(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_places import _as_before_this_version, _living_house, _upload_living
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    _as_before_this_version(h, mdl, sid)
    t = mdl.map_transform(sid)
    mdl.data["map_transforms"][sid] = {**t, "origin_x_m": t["origin_x_m"] + 0.03}         # lined up by hand: suggested only
    row = _call(SH.ws_scan_history, h, conn)["scans"][sid]
    assert row["replace"] == {"state": "suggest", "rooms": ["Living", "Nook"]}
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)
    assert _call(SH.ws_scan_place_replace, h, conn, map_id=sid, shown=pv["replace"]["shown"])["ok"] is True
    assert _call(SH.ws_scan_history, h, conn)["scans"][sid]["replace"] == {"state": "replaced", "rooms": ["Living", "Nook"]}
    assert json.dumps(_call(SH.ws_scan_history, h, conn)).count("replace") >= 1


def test_the_place_cache_keeps_one_model_a_place_as_every_reader_asks():
    """Every reader asks places_now (the 3D house at each read): a place's model built again, its scans moved, replaces
    its own older one, so the cache holds the house's places, never their past."""
    snap = _snap([_rec(1, 0.0), _rec(2, 0.0, rooms=("Den",), at="2026-12-0%dT01:00:00Z")])
    snap["stored"]["imp_2"]["place"] = "imp_2"
    SH.places_of(snap)
    assert len(snap["cache"]) == 2
    for dx in (0.5, 1.0, 1.5):
        snap["t"]["s1"] = {**_T, "origin_x_m": dx}
        SH.places_of(snap)
        assert len(snap["cache"]) == 2, dx
