"""Scans of one place, fix round 4 (an independent re-check, 2026-12-28; the owner's picks: "Re-place by itself" after a
backup with Undo, a scan lined up by hand never moved, a restored backup never re-placing by itself; "If they look
complete the new one wins"). Each held here over made-up scans only (no real house's data):
  - B-A  a place's floor is the floor its scans were added to while a plan of it is still there, never its oldest
         file's; a scan whose plan was moved to another floor is no longer where its upload put it for certain: its
         place gets the suggestion, never a move by itself (round 5: never made "hand" by it either, see
         tests/test_scan_places_round5.py)
  - B-B  a DXF's box whose kind was only guessed is a piece of another kind only where their sizes agree (a guessed
         chair's box never takes a table)
  - C-A  an Undo pressed again after one stopped part way keeps the first one's list of what it puts back
  - C-B  a backup restored on this version marks each place it brings back, so a round trip to 0.38.380 (which drops
         the house's word) never lets the update's pass re-place them
  - C-C  where two captures disagree on a piece, the newer one's footprint stands only where that capture looks
         complete there; else the older piece stays
"""
from __future__ import annotations

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_scan_history import _box, _place_scan, _square
from tests.test_scan_places import _as_before_this_version, _living_house, _spans_near, _upload_living, _x_span
from tests.test_scan_places_replace import _restore
from tests.test_scan_places_round3 import _ROOMS, _Stop, _rec, _snap, _undo_stopped_between_members


# ═══ B-A: a place's floor, and a plan moved to another floor ══════════════════════

def test_the_older_file_of_a_capture_moved_upstairs_never_takes_the_place_or_its_re_place_with_it():
    """The DXF and the JSON of one capture, the older DXF's plan moved upstairs by mistake. The place stays on the floor
    its scans were added to, where the JSON still is: its re-place over the living room and the nook writes the JSON
    alone, and the update's pass never moves the DXF over the rooms upstairs. The DXF, heard apart upstairs, is no
    longer where its upload put it."""
    table = [("table", (3.0, 3.0, 4.2, 3.8))]
    recs = [_rec(1, 0.0, 0.1, 9.3, 10.0, objects=table), _rec(2, 0.0, 0.1, 9.3, 10.0, objects=table)]
    snap = _snap(recs, _ROOMS, floors={"s1": "upper"})
    every = SH._records_of(snap)
    model = SH.place_model(snap, every[0], every)
    assert model["floor_id"] == "main" and [m["map_id"] for m in model["members"]] == ["s2"] and model["away"] == ["imp_1"]
    assert model["replace"]["state"] == "auto" and model["replace"]["fit"]["rooms"] == ["Living", "Nook"]
    assert [w["map_id"] for w in model["replace"]["writes"]] == ["s2"]
    passes = SH._update_plans(snap)[0]
    assert [(pid, [w["map_id"] for w in p.get("writes") or []]) for pid, p in passes] == [("imp_1", ["s2"])], "never the plan upstairs"
    up = SH._place_of(snap, every, "s1")[1]
    assert up["floor_id"] == "upper" and up["replace"] is None and [(m["placed"], m["known"]) for m in up["members"]] == [("upload", False)]
    assert SH._place_of(snap, every, "s2")[1]["replace"]["state"] == "auto"


def test_a_scan_whose_plan_was_moved_to_another_floor_gets_the_suggestion_never_a_move_by_itself():
    """A scan added to the main floor, its plan moved upstairs since (rooms drawn there too): it is the owner's, never
    where its upload put it, so its place over the rooms upstairs is suggested, never done by the update's pass."""
    snap = _snap([_rec(1, 0.0, 0.1, 9.3, 10.0)], _ROOMS, floors={"s1": "upper"})
    every = SH._records_of(snap)
    model = SH.place_model(snap, every[0], every)
    assert model["floor_id"] == "upper" and model["members"][0]["known"] is False
    assert model["replace"]["state"] == "suggest" and model["replace"]["fit"]["rooms"] == ["Loft", "Den"], model["replace"]
    assert [p.get("state") for _pid, p in SH._update_plans(snap)[0]] == ["suggest"]
    # Its plan back on the floor it was added to: placed by its upload again, as before.
    snap = _snap([_rec(1, 0.0, 0.1, 9.3, 10.0)], _ROOMS)
    every = SH._records_of(snap)
    assert SH.place_model(snap, every[0], every)["replace"]["state"] == "auto"


# ═══ B-B: a guessed kind never takes a piece of another size ═══════════════════

def _o(c, cx, cy, w, d, **kw):
    return {"c": c, "poly": _box(cx - w / 2, cy - d / 2, cx + w / 2, cy + d / 2), "b": 0.0, "h": 0.75, **kw}


def test_a_dxfs_guessed_boxes_pair_with_pieces_of_their_own_size_never_swap_a_table_and_a_chair():
    """The older RoomPlan capture: a 1.6 x 0.9 table and a 0.45 m chair beside it. The newer DXF alone (its kinds
    guessed): the chair's box 25 cm off the chair (and 20 cm from the table's middle), the table's 30 cm off. Each box
    is its own piece's: never a 0.45 m "table" and a 1.6 m "chair"."""
    room = [{"poly": _box(0, 0, 4, 3)}]
    a = _place_scan(1, _square(), outlines=room, objects=[_o("table", 2.0, 1.5, 1.6, 0.9, q="high"), _o("chair", 2.0, 1.05, 0.45, 0.45, q="high")],
                    day="2026-12-01")
    b = _place_scan(2, _square()[:2], outlines=[{"poly": _box(0, 0, 4, 1.5)}],
                    objects=[_o("chair", 2.0, 1.3, 0.45, 0.45, g=True), _o("table", 2.3, 1.55, 1.6, 0.9, g=True)], day="2026-12-20")
    m = SH.build_place([a, b])
    got = {x["c"]: SH._box_of(x["poly"]) for x in m["objects"]}
    assert len(m["objects"]) == 2 and set(got) == {"table", "chair"}, m["objects"]
    assert sorted(round(v, 2) for v in got["table"][2:4]) == [0.9, 1.6] and sorted(round(v, 2) for v in got["chair"][2:4]) == [0.45, 0.45]
    assert all(x["captures"] == 2 for x in m["objects"])
    # A guessed box of a piece's own size, turned a quarter, is still that piece.
    c = _place_scan(2, _square()[:2], outlines=[{"poly": _box(0, 0, 4, 1.5)}], objects=[_o("storage", 2.2, 1.6, 0.9, 1.6, g=True)], day="2026-12-20")
    m = SH.build_place([a, c])
    assert sorted(x["c"] for x in m["objects"]) == ["chair", "table"] and next(x for x in m["objects"] if x["c"] == "table")["captures"] == 2


# ═══ C-A: an Undo pressed again keeps the first one's list ═════════════════════

def test_an_undo_stopped_twice_is_still_finished_whole_at_the_next_start(monkeypatch, tmp_path, disk):  # noqa: F811
    """The first Undo stopped after putting one member back; pressed again, it stopped before its first write. The next
    start finishes it whole (every member back, the entry undone), never a place half undone whose Undo is refused."""
    h, conn, mdl, pid, first, second, was = _undo_stopped_between_members(monkeypatch, tmp_path, disk)
    hs = SH._hist(h)
    listed = hs.data[SH.PLACES][pid]["replaced"][-1]["undoing"]["members"]
    assert sorted(listed) == sorted([first, second])
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    real = mdl.async_put_map_placement

    async def stops(map_id, record, note, exact=False):
        raise _Stop()
    monkeypatch.setattr(mdl, "async_put_map_placement", stops)
    with pytest.raises(_Stop):
        _run(SH.replace_undo(h, first, shown))
    monkeypatch.setattr(mdl, "async_put_map_placement", real)
    assert sorted(hs.data[SH.PLACES][pid]["replaced"][-1]["undoing"]["members"]) == sorted(listed), "the first press's list stands"
    _run(hs.async_load())                                        # a restart: read from the file
    _run(SH.async_replace_after_update(h))                       # the next start
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, was), "both back where they stood"
    e = hs.data[SH.PLACES][pid]["replaced"][-1]
    assert e.get("undone") and not e.get("undoing")


# ═══ C-B: a backup restored on this version survives a round trip ════════════

def test_a_backup_restored_here_is_never_re_placed_by_itself_after_a_round_trip_to_0_38_380(monkeypatch, tmp_path, disk):  # noqa: F811
    """A backup from before the update, restored on this version: the house's word that the pass is done is written,
    and each place it brought back gets its own mark too. 0.38.380 drops the house's word at its next save (its store
    keeps only the records and each place's entry); back on this version, the pass still never re-places them."""
    from custom_components.padspan_ha import ws_backup as WB
    from custom_components.padspan_ha.ws_common import _ALL_STORE_KEYS
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    pid = _as_before_this_version(h, mdl, sid)
    lo = _x_span(mdl, sid)
    bk = _run(WB._auto_backup(h, "A full backup from before the update", list(_ALL_STORE_KEYS)))
    assert bk and _restore(h, tmp_path, conn, bk)["restored"] >= 1
    hs = SH._hist(h)
    assert hs.data[SH.REPLACE_PASS]["by"] == "restore" and hs.data[SH.PLACES][pid]["once"]["by"] == "restore"
    hs.data.pop(SH.REPLACE_PASS)                                 # 0.38.380's next save of the records' store
    _run(hs.async_save())
    _run(hs.async_load())
    got = _run(SH.async_replace_after_update(h))                 # this version's next start
    assert got["replaced"] == 0 and _x_span(mdl, sid) == pytest.approx(lo, abs=0.002), got
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["replace"]["shown"], "its card still offers it"


# ═══ C-C: the newer footprint only from a capture that looks complete ═════════

def test_a_partial_newer_scan_never_lays_its_half_seen_sofa_over_the_whole_one():
    """The older capture saw the room whole and its 2.2 m sofa; the newer saw half the room and 1.4 m of the sofa. The
    sofa stays the older's whole 2.2 m (the newer doesn't look complete there). Where the newer saw the room whole too,
    its sofa stands as it saw it (a shorter sofa now): "If they look complete the new one wins"."""
    room = [{"poly": _box(0, 0, 4, 3)}]
    sofa = {"c": "sofa", "poly": _box(0.5, 0.5, 2.7, 1.4), "b": 0.0, "h": 0.8, "q": "high"}
    old = _place_scan(1, _square(), outlines=room, objects=[sofa], day="2026-12-01")
    half = {**sofa, "poly": _box(0.5, 0.5, 1.9, 1.4)}
    newer = _place_scan(2, _square()[:2] + [[[0.0, 3.0], [0.0, 0.0]]], outlines=[{"poly": _box(0, 0, 2.0, 3)}], objects=[half], day="2026-12-20")
    (piece,) = SH.build_place([old, newer])["objects"]
    assert piece["poly"] == sofa["poly"] and piece["captures"] == 2, piece
    whole = _place_scan(2, _square(), outlines=room, objects=[half], day="2026-12-20")
    (piece,) = SH.build_place([old, whole])["objects"]
    assert piece["poly"] == half["poly"]
