"""Scans of one place, fix round 3 (an independent re-check, 2026-12-27; the owner's picks: "Re-place by itself" after a
backup with Undo, a scan lined up by hand never moved, a restored backup never re-placing by itself; "If they look
complete the new one wins"; room shapes "Offer it; you press Take"). Each held here over made-up scans only (no real
house's data):
  - A-1  an upload re-places its place by itself only where that scan made the place cover a room it didn't: a place
         standing where a restored backup put it is never re-placed by a later scan that adds nothing
  - B-1  two captures' piece within 0.6 m is one piece (the walls' furniture-test file: tests/test_scan_places_fusion.py)
  - B-2  a scan of a place whose plan is on another floor is heard apart there, never laid on this floor's rooms, never
         written by this floor's re-place, and listed on its own floor
  - B-3  one place whose model can't be built never empties every reader
  - C    an Undo stopped between members is finished at the next start (or by pressing it again); a member whose write
         began before a step of it failed is put back too, by a re-place and by an Undo; a re-place that failed, put
         everything back and couldn't save that is never finished at the next start; a floor's move carries the re-place
         ledger; a member lined up by hand stays the owner's after a pressed re-place; Place it moves every scan of the
         place, one that won't line up too; a room the scans saw less than 60 % of is never offered a shrunken outline,
         and no undrawn hall joins a room; a passage's link id is its own, never its place in the list; the Library
         row's rooms are the standing re-place's
"""
from __future__ import annotations

import copy

import pytest

from custom_components.padspan_ha import fabric_truth
from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import ws_house3d_import as HI
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
from tests.test_scan_history import _box, _counts, _place_scan, _square
from tests.test_scan_places import _as_before_this_version, _living_house, _spans_near, _upload_living, _x_span
from tests.test_scan_places_replace import _replaced_pair, _restore


class _Stop(BaseException):
    """Home Assistant stopped mid-write: nothing after it runs, no handler sees it."""


# ═══ made-up records, as the snapshot holds them (pure) ═════════════════════════

_T12 = {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 20.0, "scale_y_m": 12.0, "shear_rad": 0.0}


def _rec(i, x0, y0, w, d, *, rooms=("Living",), place="imp_1", objects=()):
    """A made-up record of a w x d m room at (x0, y0) (fractions of a 20 x 12 m picture), its plan "s<i>"."""
    f = lambda x, y: [round(x / 20, 5), round(y / 12, 5)]  # noqa: E731
    P = [(x0, y0), (x0 + w, y0), (x0 + w, y0 + d), (x0, y0 + d)]
    walls = [{"w": f(*P[k - 1]) + f(*P[k]), "foot": 0.0, "top": 2.5, "q": "high"} for k in range(4)]
    return {"id": f"imp_{i}", "map_id": f"s{i}", "at": f"2026-12-0{i}T00:00:00Z", "name": f"Scan {i}", "file": "json", "app": "RoomPlan", "sha": f"sha{i}",
            "floor_id": "main", "level": None, "levels": [], "rooms": list(rooms), "placement": dict(_T12), "outlines": [[f(*p) for p in P]],
            "s3": {"walls": walls, "doors": [], "openings": [], "floors": [], "sections": [],
                   "objects": [{"c": c, "p": [f(*p) for p in _box(*box)], "b": 0.0, "h": 0.75, "q": "high"} for c, box in objects]},
            "rescan_of": None, "corrected": [], "place": place}


def _snap(recs, rooms, floors=None):
    """The snapshot places_of reads: every plan placed by its upload (fit), on "main" unless `floors` says."""
    return {"stored": {r["id"]: r for r in recs}, "places": {}, "t": {r["map_id"]: dict(_T12) for r in recs}, "cache": {}, "doors": {},
            "maps": {r["map_id"]: {"id": r["map_id"], "kind": "scan", "name": r["name"], "floor_id": (floors or {}).get(r["map_id"], "main"), "fit": True,
                                   "traced": [], "lofts": 0, "scan": None, "plan": {"passages": [], "furniture": []}, "answers": {"stairs": [], "lofts": []}}
                     for r in recs},
            "rooms": {n: {"floor": fl, "points": P} for n, (fl, P) in rooms.items()}}


# The 9.3 x 10 m place of tests/test_scan_places.py, standing centred on the 7.3 m living room (a metre into the nook and a
# metre out the other side), a metre east so it lies on the picture.
_ROOMS = {"Living": ("main", _box(1.0, 0.0, 8.3, 10.2)), "Nook": ("main", _box(8.3, 0.0, 10.3, 10.2)),
          "Loft": ("upper", _box(1.0, 0.0, 8.3, 10.2)), "Den": ("upper", _box(8.3, 0.0, 10.3, 10.2))}


# ═══ A-1: an upload re-places only where it adds a room ═════════════════════════

def test_a_later_scan_that_adds_no_room_never_re_places_a_place_a_restored_backup_put_back(monkeypatch, tmp_path, disk):  # noqa: F811
    """The update's pass re-placed the living room's scan over the living room and the nook; the owner restored the
    pass's own backup (the scan back on the living room alone). A later scan of the living room, placed the same way,
    covers no room the place didn't: its upload never re-places the place by itself (the release note: "A PadSpan
    backup you restore never re-places anything by itself"). Its card still offers the re-place, for the owner to press."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    first = _upload_living(h, conn, room="Living")
    _as_before_this_version(h, mdl, first)
    lo = _x_span(mdl, first)
    assert _run(SH.async_replace_after_update(h))["replaced"] == 1
    own = next(b["id"] for b in _backups(tmp_path) if b["note"].startswith("Before placing room scans over every room they cover"))
    assert _restore(h, tmp_path, conn, own)["restored"] >= 1
    assert _x_span(mdl, first) == pytest.approx(lo, abs=0.002)
    second = _upload_living(h, conn, room="Living", w=9.33)
    assert _x_span(mdl, first) == pytest.approx(lo, abs=0.002) and not _counts(h).get("replaced_upload"), "nothing moved by itself"
    (p,) = [p for p in _run(SH.places_now(h)) if not p.get("apart_of")]
    assert {m["map_id"] for m in p["members"]} == {first, second} and p["rooms"] == ["Living"]
    assert p["replace"]["state"] in ("auto", "suggest") and p["replace"]["shown"], "its card offers it"


def test_adds_room_is_the_place_with_the_new_scan_against_the_place_without_it():
    """Pure: the newer scan reaches 1.3 m into the nook (65 % of it): it adds the nook. One that reaches no further than
    the first adds nothing."""
    first = _rec(1, 0.0, 0.1, 9.3, 10.0)
    for w, adds in ((9.9, True), (9.3, False)):
        newer = _rec(2, 0.0, 0.1, w, 10.0)
        snap = _snap([first, newer], {k: v for k, v in _ROOMS.items() if v[0] == "main"})
        every = SH._records_of(snap)
        rec = next(r for r in every if r["id"] == "imp_2")
        model = SH.place_model(snap, rec, every)
        assert SH._adds_room(snap, every, rec, model) is adds, (w, model["rooms"])


# ═══ B-1: one piece, never two ═════════════════════════════════════════════════

def _chair(x, y=1.0, **kw):
    return {"c": "chair", "poly": _box(x - 0.2, y - 0.2, x + 0.2, y + 0.2), "b": 0.0, "h": 0.9, **kw}


def test_a_newer_capture_not_complete_there_draws_each_piece_once_whatever_its_scatter():
    """The owner's symptom: a newer capture that saw only part of the room, each of its pieces 20 to 40 cm off the
    older's (a phone scan's ordinary scatter on a box): each piece drawn once, where the older capture, which saw the
    room whole, saw it (round 4: the owner's "If they look complete the new one wins")."""
    room = [{"poly": _box(0, 0, 4, 3)}]
    old = SH.build_place([_place_scan(1, _square(), outlines=room, objects=[_chair(0.8), _chair(2.0, 2.0), _chair(3.2)], day="2026-12-01")])
    assert len(old["objects"]) == 3
    newer = _place_scan(2, _square()[:2], outlines=[{"poly": _box(0, 0, 4, 1.5)}], objects=[_chair(1.05), _chair(2.3, 2.1), _chair(3.5, 1.2)],
                        day="2026-12-20")
    m = SH.build_place([_place_scan(1, _square(), outlines=room, objects=[_chair(0.8), _chair(2.0, 2.0), _chair(3.2)], day="2026-12-01"), newer])
    assert len(m["objects"]) == 3 and all(x["captures"] == 2 for x in m["objects"]), m["objects"]
    assert sorted(round(SH._centre(x["poly"])[0], 2) for x in m["objects"]) == [0.8, 2.0, 3.2]


# ═══ B-2: a member on another floor ════════════════════════════════════════════

def test_a_scan_of_the_place_whose_plan_is_on_another_floor_is_heard_there_and_never_re_placed_with_this_floors():
    """Two files of one capture; one plan moved upstairs by mistake. The place on the main floor is the other alone: its
    re-place over the living room and the nook writes it alone, never the plan upstairs against the main floor's rooms.
    The one upstairs is heard there, on its own: its table drawn upstairs, listed when upstairs is asked."""
    table = [("table", (3.0, 3.0, 4.2, 3.8))]
    recs = [_rec(1, 0.0, 0.1, 9.3, 10.0, objects=table), _rec(2, 0.0, 0.1, 9.3, 10.0, objects=table)]
    snap = _snap(recs, _ROOMS, floors={"s2": "upper"})
    got = SH.places_of(snap)
    main = [p for p in got if not p.get("apart_of")]
    up = [p for p in got if p.get("apart_of")]
    assert [(p["floor_id"], [m["map_id"] for m in p["members"]]) for p in main] == [("main", ["s1"])], main
    assert [(p["floor_id"], [m["map_id"] for m in p["members"]], p["apart_of"]) for p in up] == [("upper", ["s2"], "imp_1")], up
    assert [p["id"] for p in SH.places_of(snap, "upper")] == [up[0]["id"]] and [p["id"] for p in SH.places_of(snap, "main")] == [main[0]["id"]]
    assert sorted(x["floor_id"] for x in HI.scan_pieces_of(got).values()) == ["main", "upper"], "each file's table on the floor its plan is on"
    every = SH._records_of(snap)
    model = SH.place_model(snap, every[0], every)
    assert model["away"] == ["imp_2"] and model["replace"]["state"] == "auto" and model["replace"]["fit"]["rooms"] == ["Living", "Nook"]
    assert [w["map_id"] for w in model["replace"]["writes"]] == ["s1"], "never the plan upstairs"
    # The card of the one upstairs reads its floor's model: no re-place of its own.
    assert SH._place_of(snap, every, "s2")[1]["replace"] is None


# ═══ B-3: one broken place never empties every reader ═════════════════════════

def test_one_place_that_cant_be_built_leaves_every_other_place_read(monkeypatch):
    recs = [_rec(1, 0.0, 0.1, 4.0, 3.0), _rec(2, 12.0, 0.1, 4.0, 3.0, rooms=("Den",), place="imp_2", objects=[("sofa", (13.0, 1.0, 15.0, 2.0))])]
    snap = _snap(recs, {})
    real = SH.place_model

    def broken(snap, rec, every, only=None):
        if (rec.get("place") or rec["id"]) == "imp_1":
            raise ValueError("a record this version can't read")
        return real(snap, rec, every, only)
    monkeypatch.setattr(SH, "place_model", broken)
    got = SH.places_of(snap)
    assert [p["id"] for p in got] == ["imp_2"]
    assert [p["recipe"]["kind"] for p in HI.scan_pieces_of(got).values()] == ["sofa"], "Furniture from scans still drawn"


# ═══ C: an Undo stopped between members ═══════════════════════════════════════

def _undo_stopped_between_members(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, first, second = _replaced_pair(monkeypatch, tmp_path, disk)
    pid = next(p["id"] for p in _run(SH.places_now(h)) if p["members"][0]["map_id"] == first)
    entry = SH._hist(h).data[SH.PLACES][pid]["replaced"][-1]
    was = {m["map_id"]: [fabric_truth.placement_metres(m["before"], f, 0.5)[0] for f in (0.0, 1.0)] for m in entry["members"]}
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    real, calls = mdl.async_put_map_placement, []

    async def stops_second(map_id, record, note, exact=False):
        calls.append(map_id)
        if len(calls) == 2:
            raise _Stop()
        return await real(map_id, record, note, exact=exact)
    monkeypatch.setattr(mdl, "async_put_map_placement", stops_second)
    with pytest.raises(_Stop):
        _run(SH.replace_undo(h, first, shown))
    monkeypatch.setattr(mdl, "async_put_map_placement", real)
    return h, conn, mdl, pid, first, second, {k: tuple(sorted(v)) for k, v in was.items()}


def test_an_undo_stopped_between_members_is_finished_at_the_next_start(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, pid, first, second, was = _undo_stopped_between_members(monkeypatch, tmp_path, disk)
    assert SH._hist(h).data[SH.PLACES][pid]["replaced"][-1].get("undoing"), "marked before any member went back"
    assert _x_span(mdl, first) == pytest.approx(was[first], abs=0.002) and _x_span(mdl, second) != pytest.approx(was[second], abs=0.002)
    _run(SH.async_replace_after_update(h))                      # the next start
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, was), "finished: both back where they stood"
    entry = SH._hist(h).data[SH.PLACES][pid]["replaced"][-1]
    assert entry.get("undone") and not entry.get("undoing")


def test_an_undo_stopped_between_members_can_be_pressed_again(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, pid, first, second, was = _undo_stopped_between_members(monkeypatch, tmp_path, disk)
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    assert _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=shown) == {"ok": True, "put_back": 1}, "never refused as moved"
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, was)


# ═══ C: a member whose write began is put back too ═════════════════════════════

def _held_pair(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two captures of the living room placed on it alone (no upload re-places them), their place never looked at by
    the update."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    real = SH._replace_at_upload

    async def held(*a, **k):
        return None
    monkeypatch.setattr(SH, "_replace_at_upload", held)
    first = _upload_living(h, conn, room="Living")
    second = _upload_living(h, conn, room="Living", w=9.33)
    monkeypatch.setattr(SH, "_replace_at_upload", real)
    pid = _as_before_this_version(h, mdl, first)
    return h, conn, mdl, ms, pid, first, second


def test_a_re_place_failing_after_a_members_placement_went_in_puts_that_member_back(monkeypatch, tmp_path, disk):  # noqa: F811
    """The first member's placement is written, then the plan's own fractions can't be derived again: the re-place fails
    and says what was written was put back. The first member is among it, never left where the re-place laid it."""
    h, conn, mdl, ms, pid, first, second = _held_pair(monkeypatch, tmp_path, disk)
    was = {s: _x_span(mdl, s) for s in (first, second)}
    real, calls = mdl.async_rederive_map_fracs, []

    async def fails_first(map_id, plan):
        calls.append(map_id)
        if len(calls) == 1:
            raise OSError("disk full")
        return await real(map_id, plan)
    monkeypatch.setattr(mdl, "async_rederive_map_fracs", fails_first)
    assert _run(SH.async_replace_after_update(h))["replaced"] == 0
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, was), "both stand where they stood"
    assert not (SH._hist(h).data[SH.PLACES].get(pid) or {}).get("replaced")


def test_an_undo_failing_after_a_members_put_back_went_in_lays_that_member_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, first, second = _replaced_pair(monkeypatch, tmp_path, disk)
    after = {s: _x_span(mdl, s) for s in (first, second)}
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    real, calls = mdl.async_rederive_map_fracs, []

    async def fails_first(map_id, plan):
        calls.append(map_id)
        if len(calls) == 1:
            raise OSError("disk full")
        return await real(map_id, plan)
    monkeypatch.setattr(mdl, "async_rederive_map_fracs", fails_first)
    r = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=shown)
    assert r.get("ok") is False and r["code"] == "undo_failed", r
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, after), "all or nothing: both where the re-place had them"


# ═══ C: a failed re-place whose put-back couldn't be saved ═════════════════════

def test_a_failed_re_place_whose_put_back_couldnt_be_saved_is_never_finished_at_the_next_start(monkeypatch, tmp_path, disk):  # noqa: F811
    """Pressed: the second member's write fails, the first is put back, the owner told nothing changed; the save that
    takes the pending entry back off the file fails too. At the next start (the records read from the file again) the
    entry is pending with no member moved: it never happened, and is dropped, never finished."""
    h, conn, mdl, ms, pid, first, second = _held_pair(monkeypatch, tmp_path, disk)
    hs = SH._hist(h)
    hs.data[SH.REPLACE_PASS] = {"at": "x", "by": "update"}          # the pass done: only the press re-places
    _run(hs.async_save())
    was = {s: _x_span(mdl, s) for s in (first, second)}
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]
    real_put, real_save, failed = mdl.async_put_map_placement, hs.async_save, []

    async def fails_second(map_id, record, note, exact=False):
        if not exact and map_id == second:
            failed.append(map_id)
            raise OSError("disk full")
        return await real_put(map_id, record, note, exact=exact)

    async def save_fails_after():
        if failed and len(failed) == 1:
            failed.append("save")
            raise OSError("disk full")
        return await real_save()
    monkeypatch.setattr(mdl, "async_put_map_placement", fails_second)
    monkeypatch.setattr(hs, "async_save", save_fails_after)
    r = _call(SH.ws_scan_place_replace, h, conn, map_id=first, shown=pv["shown"])
    assert r.get("ok") is False and r["code"] == "failed", r
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, was)
    monkeypatch.setattr(mdl, "async_put_map_placement", real_put)
    monkeypatch.setattr(hs, "async_save", real_save)
    _run(hs.async_load())                                        # a restart: the file still says pending
    assert (hs.data[SH.PLACES][pid]["replaced"] or [{}])[-1].get("pending")
    _run(SH.async_replace_after_update(h))                       # the next start
    assert _spans_near({s: _x_span(mdl, s) for s in (first, second)}, was), "never finished after the owner was told nothing changed"
    assert not hs.data[SH.PLACES][pid].get("replaced") and not hs.data[SH.PLACES][pid].get("once")
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["shown"], "still offered"


# ═══ C: a pressed re-place leaves a scan lined up by hand the owner's ═══════════

def test_after_a_pressed_re_place_a_scan_lined_up_by_hand_is_still_the_owners(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    pid = _as_before_this_version(h, mdl, sid)
    t = mdl.map_transform(sid)
    mdl.data["map_transforms"][sid] = {**t, "origin_x_m": t["origin_x_m"] + 0.03}          # the owner's nudge
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["replace"]
    assert pv["state"] == "suggest"
    assert _call(SH.ws_scan_place_replace, h, conn, map_id=sid, shown=pv["shown"])["ok"] is True
    (m,) = SH._hist(h).data[SH.PLACES][pid]["replaced"][-1]["members"]
    assert m["upload"] is False
    (p,) = _run(SH.places_now(h))
    assert p["members"][0]["placed"] == "hand", "the owner's still: never placed by its upload for a later re-place by itself"


# ═══ C: Place it moves every scan of the place ═════════════════════════════════

_T = {"origin_x_m": -1.5, "origin_y_m": -0.4, "rotation_rad": 0.0, "scale_x_m": 10.3, "scale_y_m": 11.0}


def test_place_it_moves_every_scan_of_the_place_one_that_wont_line_up_too():
    """A place of two scans, the second not lined up with the first: the card says every scan of the place moves
    together, so the second moves with it, by the fit alone (it keeps where it stands to the rest); a suggestion, never
    by itself. One the owner left out stays."""
    S = _box(-1.0, 0.1, 8.3, 10.1)
    t2 = {**_T, "origin_y_m": 3.0}
    member = lambda i, t, **kw: {"id": f"s{i}", "map_id": f"m{i}", "placed": "upload", "known": True, "dropped": False, "rooms": ["Living"], "t": dict(t), **kw}  # noqa: E731
    model = {"id": "p", "anchor": "s1", "outlines": [S], "rooms": ["Living"], "walls": [{"line": [S[i - 1], S[i]]} for i in range(4)],
             "openings": [], "scans": [{"id": "s1"}, {"id": "s2", "left_out": "not_lined_up"}, {"id": "s3"}],
             "moves": {"s1": (0.0, (0.0, 0.0), (0.0, 0.0))},
             "members": [member(1, _T), member(2, t2), member(3, _T, dropped=True)]}
    drawn = {"Living": _box(0, 0, 7.3, 10.2), "Nook": _box(7.3, 0, 9.3, 10.2)}
    plan = SH.replace_plan(model, drawn, [], {})
    assert plan["state"] == "suggest" and [w["map_id"] for w in plan["writes"]] == ["m1", "m2"], plan["writes"]
    w1, w2 = plan["writes"]
    d1 = fabric_truth.placement_metres(w1["after"], 0.0, 0.0)[0] - fabric_truth.placement_metres(w1["before"], 0.0, 0.0)[0]
    d2 = fabric_truth.placement_metres(w2["after"], 0.0, 0.0)[0] - fabric_truth.placement_metres(w2["before"], 0.0, 0.0)[0]
    assert d1 == pytest.approx(1.0, abs=0.06) and d2 == pytest.approx(d1, abs=0.01), "together, by the same move"


# ═══ C: a room the scans saw half of; an undrawn hall ══════════════════════════

def test_a_room_the_scans_saw_less_than_60_percent_of_is_never_offered_a_shrunken_outline():
    """A 9 x 4 m scan over room A (5 m, all of it) and room B (7 m, 4 m of it: 57 %): A is offered its part, B is not
    (its part would be a shrunken room)."""
    rec = _rec(1, 0.0, 0.0, 9.0, 4.0, rooms=("A", "B"))
    snap = _snap([rec], {"A": ("main", _box(0.0, 0.0, 5.0, 4.0)), "B": ("main", _box(5.0, 0.0, 12.0, 4.0))})
    rows = {r["room"]: r for r in SH._work(snap, "s1")["rooms"]}
    assert "outline_m" in rows["A"] and SH._area(rows["A"]["outline_m"]) == pytest.approx(20.0, abs=0.3)
    assert "outline_m" not in rows["B"] and rows["B"]["why"] == "part", rows["B"]


def test_no_undrawn_hall_joins_a_room_beside_it():
    """Pure: the place covers rooms A and B, and runs 3 m on beyond B's drawn wall down a hall nobody drew. B's part
    reaches its scanned wall, a wall's error past where it is drawn, never down the hall."""
    U = [[0.0, 0.0], [8.7, 0.0], [8.7, 1.0], [11.7, 1.0], [11.7, 2.4], [8.7, 2.4], [8.7, 4.0], [0.0, 4.0]]
    rooms = {"A": _box(0.0, 0.0, 5.0, 4.0), "B": _box(5.0, 0.0, 8.4, 4.0)}
    parts = SH.room_parts(U, rooms, [])
    assert max(p[0] for p in parts["B"]) <= 8.4 + SH.WALL_FAR_M + 0.06, parts["B"]
    assert SH._area(parts["B"]) == pytest.approx(3.7 * 4.0 + 0.3 * 1.4, abs=0.35), "its scanned wall, 30 cm past the drawn one; the hall nobody's"


# ═══ C: a passage's link id is its own ═════════════════════════════════════════

def test_a_passages_link_id_never_moves_to_another_doorway_when_a_scan_is_left_out():
    """Scan 1 saw the back doorway; scan 2 saw the front one, then the back. Built with both, then with scan 1 left out:
    an id names one doorway in both, never the back doorway's link handed to the front one."""
    back = {"line": [[4.0, 1.0], [4.0, 2.0]], "confirm": False}
    front = {"line": [[0.0, 1.0], [0.0, 2.0]], "confirm": False}
    walls = [list(map(list, q)) for q in _square()]
    s1 = _place_scan(1, walls, passages=[back], day="2026-12-01")
    s2 = _place_scan(2, walls, passages=[front, {**back, "line": [[4.0, 1.02], [4.0, 2.02]]}], day="2026-12-20")
    seen: dict[str, set] = {}
    for scans in ([s1, s2], [{**s1, "dropped": True}, s2]):
        m = SH.build_place(scans)
        entry = SH._place_now({**m, "id": "imp_1", "floor_id": "main", "members": [], "gone": [], "replace": None})
        assert len(entry["passages"]) == 2
        for q in entry["passages"]:
            seen.setdefault(q["id"], set()).add("back" if q["a"][0] > 2 else "front")
    assert all(len(v) == 1 for v in seen.values()), seen


# ═══ C: the Library row says the standing re-place's rooms ═════════════════════

def test_the_rows_re_place_rooms_are_the_standing_ones_not_the_last_entrys(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two places joined: the other's undone re-place, dated after this one's standing one, is last in the ledger. The
    row says the standing one's rooms, as its Undo undoes it."""
    h, conn, mdl, ms, first, second = _replaced_pair(monkeypatch, tmp_path, disk)
    pid = next(p["id"] for p in _run(SH.places_now(h)) if p["members"][0]["map_id"] == first)
    dec = SH._hist(h).data[SH.PLACES][pid]
    theirs = {"at": "2099-01-01T00:00:00+00:00", "how": "upload", "backup_id": "bk_x", "rooms_before": ["Den"], "rooms_after": ["Den", "Hall"],
              "members": [{"map_id": "a_plan_deleted_since", "before": {}, "after": {}, "note": None}], "undone": {"at": "2099-01-02T00:00:00+00:00"}}
    SH._hist(h).data[SH.PLACES][pid] = {**dec, "replaced": [dec["replaced"][-1], copy.deepcopy(theirs)]}
    row = _call(SH.ws_scan_history, h, conn)["scans"][first]
    assert row["replace"] == {"state": "replaced", "rooms": ["Living", "Nook"]}, row


# ═══ C: a floor's move carries the re-place ledger ═════════════════════════════

def test_a_floors_move_carries_the_re_place_ledger_so_its_undo_works_and_the_place_stays_padspans(monkeypatch, tmp_path, disk):  # noqa: F811
    """The upper floor's scan was re-placed 10 cm east (its upload left it at 1.3, the re-place at 1.4), then the floor
    is moved 40 cm west. The re-place's ledger moves with it: the scan still reads as PadSpan's, never lined up by hand,
    and its Undo puts it 10 cm back west in the new frame. The floor's own Undo puts the ledger back as it was."""
    from tests.test_floor_stack import _move, _undo
    from tests.test_floor_stack_carry import _T_S1
    from tests.test_floor_stack_carry import _house as carry_house
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    hs = SH._hist(h)
    hs.data[SH.KEY]["imp_00000002"] = {**hs.data[SH.KEY]["imp_00000002"], "placement": {**_T_S1, "origin_x_m": 1.3}}
    entry = {"at": "2026-12-27T10:00:00Z", "how": "automatic", "backup_id": "bk_y", "rooms_before": ["Office"], "rooms_after": ["Office"],
             "members": [{"map_id": "s1", "before": {**_T_S1, "origin_x_m": 1.3}, "after": dict(_T_S1), "note": None, "upload": True}]}
    hs.data[SH.PLACES]["imp_00000002"] = {"rooms": ["Office"], "replaced": [entry], "once": {"at": "x", "by": "update"}}
    original = copy.deepcopy(hs.data[SH.PLACES]["imp_00000002"])
    placed = lambda: next(m for p in _run(SH.places_now(h)) for m in p["members"] if m["map_id"] == "s1")["placed"]  # noqa: E731
    assert placed() == "upload"
    assert _move(h, conn, floor_id="upper")["ok"] is True
    assert mdl.map_transform("s1")["origin_x_m"] == pytest.approx(1.0, abs=0.03)
    moved = hs.data[SH.PLACES]["imp_00000002"]["replaced"][0]["members"][0]
    assert SH._stands(mdl.map_transform("s1"), moved["after"]) and moved["before"]["origin_x_m"] == pytest.approx(0.9, abs=0.03)
    assert placed() == "upload", "still where PadSpan's re-place put it, never lined up by hand"
    assert _undo(h, conn, floor_id="upper")["ok"] is True
    assert hs.data[SH.PLACES]["imp_00000002"] == original, "the floor's Undo puts the ledger back"
    assert _move(h, conn, floor_id="upper")["ok"] is True
    live = hs.data[SH.PLACES]["imp_00000002"]["replaced"][0]
    shown = SH.shown_token(SH._what_undo_writes("imp_00000002", live))
    assert _call(SH.ws_scan_place_replace_undo, h, conn, map_id="s1", shown=shown) == {"ok": True, "put_back": 1}
    assert mdl.map_transform("s1")["origin_x_m"] == pytest.approx(0.9, abs=0.03)
