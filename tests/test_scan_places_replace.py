"""Scans of one place: the re-place over every room a place covers, held safe (2026-12-27 review of the scans-of-one-place
work; the owner's picks: "Re-place by itself" after a backup, over every room it covers, with Undo; "a scan lined up by hand
is never moved: it gets a suggestion"; room shapes "Offer it; you press Take").

Held here, each over made-up scans only (no real house's data):
  - a restored PadSpan backup never re-places by itself (the update's pass is done once, a restore says so)
  - a re-place settles a place where it stands: never into the room next door, never a place half on each of two rooms,
    never a move that leaves less than half of it where it stood
  - a scan whose upload's placement isn't known for certain (no record, its plan keeping no pose of it) only gets a
    suggestion; one lined up by hand since, told by that pose, too
  - a place is on its plan's floor now: a plan moved to another floor takes its place, pieces and links with it
  - a place re-placed once is offered again when a later scan makes it cover more, its earlier Undo kept (the card:
    tests/js/scan_next.mjs)
  - never turned more than 15 degrees all told (the placing's turn and the walls' settling together)
  - Undo is all or nothing: one cut short lays back what it had put back, and can be pressed again
  - one place that can't be built never stops the update's pass for the others, nor breaks floor stacking
  - a re-place's ledger entry is written before any member moves: one stopped part way is finished at the next start,
    or undone whole
  - places joined keep each standing re-place's Undo; an Undo marks its own entry, never another's
  - a place over several rooms offers each room its part of the scans' outline, each with its own Take and Undo
"""
from __future__ import annotations

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
from tests.test_scan_history import _box
from tests.test_scan_places import _as_before_this_version, _living_house, _upload_living, _x_span


def _restore(h, tmp_path, conn, backup_id):
    """A backup restored as the panel restores one: every store it holds ticked (manage.js sends them as store_keys)."""
    from custom_components.padspan_ha import ws_backup as WB
    keys = list(next(b for b in _backups(tmp_path) if b["id"] == backup_id)["stores"])
    return _call(WB.ws_store_backup_restore, h, conn, backup_id=backup_id, store_keys=keys)


# ═══ A1: a restored backup never re-places by itself ══════════════════════════

def test_restoring_the_passs_own_backup_or_one_from_before_the_update_never_re_places_by_itself(monkeypatch, tmp_path, disk):  # noqa: F811
    from custom_components.padspan_ha import ws_backup as WB
    from custom_components.padspan_ha.ws_common import _ALL_STORE_KEYS
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    _as_before_this_version(h, mdl, sid)
    lo, hi = _x_span(mdl, sid)
    before_update = _run(WB._auto_backup(h, "A full backup from before the update", list(_ALL_STORE_KEYS)))
    assert before_update
    assert _run(SH.async_replace_after_update(h))["replaced"] == 1
    moved = _x_span(mdl, sid)
    assert moved[0] - lo == pytest.approx(1.0, abs=0.08)
    own = next(b["id"] for b in _backups(tmp_path) if b["note"].startswith("Before placing room scans over every room they cover"))
    for bk in (own, before_update):
        assert _restore(h, tmp_path, conn, bk)["restored"] >= 1
        assert _x_span(mdl, sid) == pytest.approx((lo, hi), abs=0.002), "the restore put the scan back where it stood"
        got = _run(SH.async_replace_after_update(h))           # the next start
        assert got["replaced"] == 0 and _x_span(mdl, sid) == pytest.approx((lo, hi), abs=0.002), bk
        rp = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["replace"]
        assert rp["state"] in ("auto", "suggest") and rp["shown"], "its card still offers it: the owner presses"


# ═══ A2: a re-place settles a place where it stands, never in another room ═════

def _closet_scan():
    """A 4 x 4 m room scanned with an undrawn closet behind it poking 15 % out (1 m deep, 2.4 m wide)."""
    S = [[0.0, 0.0], [4.0, 0.0], [4.0, 4.0], [3.4, 4.0], [3.4, 5.0], [1.0, 5.0], [1.0, 4.0], [0.0, 4.0]]
    return S, [[S[i - 1], S[i]] for i in range(len(S))]


@pytest.mark.parametrize("gap", [0.15, 0.25])
def test_a_scan_standing_on_its_room_is_never_moved_into_the_identical_room_next_door(gap):
    """The scan stands exactly on room A; room B beside it (a wall's thickness away) is the same size. Its closet pokes
    out, so it is looked at, but nothing better stands where it is: never laid on B 4 m away, by itself or suggested."""
    S, walls = _closet_scan()
    drawn = {"A": _box(0, 0, 4, 4), "B": _box(4 + gap, 0, 8 + gap, 4)}
    fit = SH.replace_fit([S], walls, [], drawn, [])
    assert fit is None or ("A" in fit["rooms"] and fit["shift_m"] < 1.0), fit
    assert fit is None or fit["score"] < fit["before"] + SH.REPLACE_CLEAR, "nothing clearly better than where it stands"
    model = {"id": "p", "anchor": "s1", "outlines": [S], "rooms": ["A"], "walls": [{"line": w} for w in walls], "openings": [],
             "scans": [{"id": "s1"}], "moves": {"s1": (0.0, (0.0, 0.0), (0.0, 0.0))},
             "members": [{"id": "s1", "map_id": "m1", "placed": "upload", "known": True, "dropped": False, "rooms": ["A"],
                          "t": {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": 0.0, "scale_x_m": 5.0, "scale_y_m": 6.0}}]}
    plan = SH.replace_plan(model, drawn, [], {})
    assert plan["pokes"] >= SH.OUTSIDE_SHARE and plan["state"] == "fits" and plan["writes"] == [], plan


def test_a_scan_standing_half_on_each_of_two_rooms_is_neithers_by_itself():
    """Half on room A, half on room B (it covers neither 60 %): laid over either fits as well, so neither is its fit."""
    S = _box(2.075, 0, 6.075, 4)
    drawn = {"A": _box(0, 0, 4, 4), "B": _box(4.15, 0, 8.15, 4)}
    assert SH.replace_fit([S], [[S[i - 1], S[i]] for i in range(4)], [], drawn, []) is None


def test_whatever_the_placing_proposes_a_re_place_keeps_half_the_place_where_it_stood(monkeypatch):
    """A backstop under the rooms' rule: a move that leaves less than REPLACE_KEEP of the place on where it stood carries
    it off (to another room's place), and is never a re-place."""
    S, walls = _closet_scan()
    drawn = {"A": _box(0, 0, 4, 4)}
    far = {"origin_x_m": 3.0, "origin_y_m": 0.0, "rotation_rad": 0.0}
    monkeypatch.setattr(SH.RP, "_place_picked", lambda *a, **k: dict(far))
    monkeypatch.setattr(SH, "fit_lines", lambda *a, **k: None)
    assert SH.replace_fit([S], walls, [], drawn, []) is None
    far["origin_x_m"] = 0.4                                     # a settling: most of it stays where it stood
    assert SH.replace_fit([S], walls, [], drawn, [])["shift_m"] == pytest.approx(0.4, abs=0.01)


# ═══ A3: a scan whose upload placement isn't known for certain only gets a suggestion ═══

def _without_record(h, ms, sid, pose=None):
    """The scan as one uploaded before records were kept (or whose record was trimmed past RECORDS_MAX): its plan alone,
    read as it is (backfilled); `pose`: where its upload left it, as a scan with stairs or lofts keeps it on its plan."""
    from tests.test_scan_history import _recs
    for rid in [k for k, r in _recs(h).items() if r["map_id"] == sid]:
        _recs(h).pop(rid)
    h.data[SH.DOMAIN][SH.DATA_SCAN_HISTORY].data[SH.PLACES].clear()
    sc = ms.get_map(sid)["scan"]
    sc.pop("stairs_pose", None)
    sc.pop("lofts_pose", None)
    if pose is not None:
        sc["stairs_pose"] = pose


@pytest.mark.parametrize("case", ["unknown", "hand", "upload"])
def test_a_scan_with_no_record_is_never_moved_by_itself_unless_its_plan_keeps_where_its_upload_left_it(monkeypatch, tmp_path, disk, case):  # noqa: F811
    """No record: where its upload put it is known only from its plan's own pose (a scan with stairs or lofts keeps one).
    None kept: a suggestion. Kept, and the scan moved off it since: lined up by hand, a suggestion. Kept and still there:
    placed by its upload for certain, re-placed by itself."""
    from custom_components.padspan_ha import scan_lofts as SL
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    t = mdl.map_transform(sid)
    _without_record(h, ms, sid, pose=None if case == "unknown" else SL.pose(t))
    if case == "hand":                                           # lined up by hand since: 3 cm along
        mdl.data["map_transforms"][sid] = {**t, "origin_x_m": t["origin_x_m"] + 0.03}
    lo, hi = _x_span(mdl, sid)
    got = _run(SH.async_replace_after_update(h))
    if case == "upload":
        assert got["replaced"] == 1 and _x_span(mdl, sid)[0] - lo == pytest.approx(1.0, abs=0.08), "placed by its upload for certain"
        return
    assert got == {"replaced": 0, "suggested": 1, "looked": 1} and _x_span(mdl, sid) == (lo, hi)
    rp = _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["replace"]
    assert rp["state"] == "suggest" and rp["fit"]["rooms"] == ["Living", "Nook"] and rp["shown"]


# ═══ B4: a place is on its plan's floor now ═══════════════════════════════════

def test_a_scan_plan_moved_to_another_floor_takes_its_place_furniture_and_links_with_it(monkeypatch, tmp_path, disk):  # noqa: F811
    """The record says the floor it was added to; the plan may have moved since. The place is on the plan's floor now:
    listed there, its pieces and links drawn there, and never re-placed against the old floor's rooms."""
    from custom_components.padspan_ha import ws_house3d_import as HI
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    _as_before_this_version(h, mdl, sid)
    _run(ms.async_update_map(sid, floor_id="upstairs"))
    lo, hi = _x_span(mdl, sid)
    (p,) = _run(SH.places_now(h))
    assert p["floor_id"] == "upstairs" and p["rooms"] == [] and p["replace"]["state"] == "fits", p["replace"]
    assert [x["id"] for x in _run(SH.places_now(h, "upstairs"))] == [p["id"]] and _run(SH.places_now(h, "main")) == []
    assert {x["floor_id"] for x in HI.scan_pieces_of([p]).values()} <= {"upstairs"}
    assert _run(SH.async_replace_after_update(h))["replaced"] == 0 and _x_span(mdl, sid) == (lo, hi)


# ═══ B5: a place re-placed once is re-placed again when a later scan makes it cover more ═══

_T = {"origin_x_m": -1.5, "origin_y_m": -0.4, "rotation_rad": 0.0, "scale_x_m": 10.3, "scale_y_m": 11.0}


def _poking_place(dec, S=None):
    """A 9.3 x 10 m place standing centred on the 7.3 m living room (a metre into the nook and a metre out the other side;
    or standing as `S`), every member placed by its upload for certain, with the place's answers `dec`."""
    S = S or _box(-1.0, 0.1, 8.3, 10.1)
    model = {"id": "p", "anchor": "s1", "outlines": [S], "rooms": ["Living"], "walls": [{"line": [S[i - 1], S[i]]} for i in range(4)],
             "openings": [], "scans": [{"id": "s1"}], "moves": {"s1": (0.0, (0.0, 0.0), (0.0, 0.0))},
             "members": [{"id": "s1", "map_id": "m1", "placed": "upload", "known": True, "dropped": False, "rooms": ["Living"], "t": dict(_T)}]}
    drawn = {"Living": _box(0, 0, 7.3, 10.2), "Nook": _box(7.3, 0, 9.3, 10.2)}
    return SH.replace_plan(model, drawn, [], dec)


def test_a_place_re_placed_once_is_re_placed_again_when_it_covers_more_and_keeps_its_undo():
    """Its last re-place laid it on the living room alone; a later scan made it a metre wider each way: it wants the nook
    too, so it is offered (by itself at that upload: "auto"), and the earlier re-place's Undo stays."""
    live = {"at": "2026-12-27T10:00:00Z", "how": "upload", "rooms_before": [], "rooms_after": ["Living"], "members": [{"map_id": "m1", "before": dict(_T), "after": dict(_T)}]}
    plan = _poking_place({"rooms": ["Living"], "replaced": [live], "once": {"at": "x", "by": "upload"}})
    assert plan["state"] == "auto" and plan["fit"]["rooms"] == ["Living", "Nook"] and plan["writes"] and plan["shown"], plan
    assert plan["undo"] and plan["undo"]["shown"], "the earlier re-place keeps its Undo"
    # Standing over both already, placed on both: nothing more to cover; it stands re-placed, with its Undo, as before.
    done = _poking_place({"rooms": ["Living", "Nook"], "replaced": [{**live, "rooms_after": ["Living", "Nook"]}]}, _box(0.0, 0.1, 9.3, 10.1))
    assert done["state"] == "replaced" and done["writes"] == [] and done["undo"]["shown"]


# ═══ C: never turned more than 15 degrees, all told ════════════════════════════

def test_a_re_place_never_turns_a_place_more_than_15_degrees_all_told(monkeypatch):
    """The several-room placing turns it 14 degrees (within its 15) and the walls' settling 3 more: 17 in all, past what a
    re-place may ever turn. The settling's extra turn is not taken; the placing's own is."""
    import math
    A = _box(0, 0, 4, 4)
    S = [SH.moved(p, math.radians(-17), (0.0, 0.0), (0.0, 0.0)) for p in A]
    walls = [[S[i - 1], S[i]] for i in range(4)]
    monkeypatch.setattr(SH.RP, "_place_picked", lambda *a, **k: {"origin_x_m": 0.0, "origin_y_m": 0.0, "rotation_rad": math.radians(14)})
    monkeypatch.setattr(SH, "fit_lines", lambda *a, **k: {"turn": math.radians(3), "about": [0.0, 0.0], "shift": [0.0, 0.0], "doors": 0})
    fit = SH.replace_fit([S], walls, [], {"A": A}, [])
    assert fit is not None and abs(fit["turn_deg"]) <= math.degrees(SH.RP.PLACE_TURN) + 1e-6, fit


# ═══ C: Undo is all or nothing ═════════════════════════════════════════════════

def _replaced_pair(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two captures of the living room uploaded the old way round (placed on the living room alone; the second adds no
    room, so its upload re-places nothing): the update's pass re-places their place over the living room and the nook,
    both together."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    first = _upload_living(h, conn, room="Living")
    lo = _x_span(mdl, first)
    second = _upload_living(h, conn, room="Living", w=9.33)
    assert _x_span(mdl, first) == lo
    _as_before_this_version(h, mdl, first)
    assert _run(SH.async_replace_after_update(h))["replaced"] == 1
    assert _x_span(mdl, first)[0] - lo[0] == pytest.approx(1.0, abs=0.08)
    return h, conn, mdl, ms, first, second


def test_an_undo_cut_short_lays_back_what_it_had_put_back_and_can_be_pressed_again(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, first, second = _replaced_pair(monkeypatch, tmp_path, disk)
    after = {s: _x_span(mdl, s) for s in (first, second)}
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    real, calls = mdl.async_put_map_placement, []

    async def fails_second(map_id, record, note, exact=False):
        calls.append(map_id)
        if len(calls) == 2:
            raise OSError("disk full")
        return await real(map_id, record, note, exact=exact)
    monkeypatch.setattr(mdl, "async_put_map_placement", fails_second)
    try:
        r = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=shown)
    except OSError:
        r = None
    assert r is not None and r.get("ok") is False and r["code"] == "undo_failed", r
    assert {s: _x_span(mdl, s) for s in (first, second)} == pytest.approx(after, abs=0.002), "all or nothing: both stand as the re-place left them"
    monkeypatch.setattr(mdl, "async_put_map_placement", real)
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"] == shown, "its Undo still offered, unchanged"
    u = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=shown)
    assert u == {"ok": True, "put_back": 2}


# ═══ C: one broken place never stops the pass, nor floor stacking ═════════════

def test_one_place_that_cant_be_built_never_stops_the_pass_for_the_others(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _scan as kitchen_scan
    from tests.test_scan_history import _upload
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    kitchen = _upload(h, conn, kitchen_scan())["map"]["id"]
    sid = _upload_living(h, conn, room="Living")
    _as_before_this_version(h, mdl, sid)
    places = h.data[SH.DOMAIN][SH.DATA_SCAN_HISTORY].data[SH.PLACES]
    for k in places:
        places[k] = {x: v for x, v in places[k].items() if x != "once"}
    lo, _hi = _x_span(mdl, sid)
    real = SH.place_model

    def broken(snap, rec, every, only=None):
        if rec.get("map_id") == kitchen:
            raise ValueError("a record this version can't read")
        return real(snap, rec, every, only)
    monkeypatch.setattr(SH, "place_model", broken)
    got = _run(SH.async_replace_after_update(h))
    assert got["replaced"] == 1 and _x_span(mdl, sid)[0] - lo == pytest.approx(1.0, abs=0.08), got
    assert SH.REPLACE_PASS not in h.data[SH.DOMAIN][SH.DATA_SCAN_HISTORY].data, "a place left: the pass looks again at the next start"
    monkeypatch.setattr(SH, "place_model", real)
    assert _run(SH.async_replace_after_update(h))["looked"] == 1 and SH.REPLACE_PASS in h.data[SH.DOMAIN][SH.DATA_SCAN_HISTORY].data


def test_a_place_that_cant_be_built_never_breaks_floor_stacking(monkeypatch):
    from custom_components.padspan_ha import floor_stack as FS
    from tests.test_scan_places_readers import _rec, _snap
    levels = [{"id": "story_0", "n": 1}, {"id": "story_1", "n": 2}]
    r = _rec(1, 0.0)
    r.update(level=levels[0], levels=levels, other_storeys=[{**levels[1], "walls": [[0.0, 0.0, 0.2, 0.0]]}])
    inp = {"floors": [{"id": "main", "name": "Main", "storey": 0}, {"id": "upper", "name": "Upper", "storey": 1}], "rooms": [], "snap": _snap([r])}

    def broken(*a, **k):
        raise ValueError("a place this version can't build")
    monkeypatch.setattr(SH, "places_of", broken)
    main = next(f for f in FS.floors_of(inp) if f["id"] == "main")
    assert [s["map_id"] for s in main["scans"]] == ["s1"], "each record votes on its own"


# ═══ C: a stop between two members' writes leaves a re-place to finish or put back ═══

class _Stop(BaseException):
    """Home Assistant stopped mid-write: nothing after it runs, no handler sees it."""


def _cut_between_members(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two captures of the living room placed on it alone (the second's upload re-place held back), their place's pass
    stopped after the first member's write."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)

    async def held(*a, **k):
        return None
    monkeypatch.setattr(SH, "_replace_at_upload", held)
    first = _upload_living(h, conn, room="Living")
    second = _upload_living(h, conn, room="Living", w=9.33)
    pid = _as_before_this_version(h, mdl, first)
    was = {s: _x_span(mdl, s) for s in (first, second)}
    real, calls = mdl.async_put_map_placement, []

    async def stops_second(map_id, record, note, exact=False):
        calls.append(map_id)
        if len(calls) == 2:
            raise _Stop()
        return await real(map_id, record, note, exact=exact)
    monkeypatch.setattr(mdl, "async_put_map_placement", stops_second)
    with pytest.raises(_Stop):
        _run(SH.async_replace_after_update(h))
    monkeypatch.setattr(mdl, "async_put_map_placement", real)
    return h, conn, mdl, pid, first, second, was


def test_a_re_place_stopped_between_members_is_in_its_ledger_and_the_next_start_finishes_it(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, pid, first, second, was = _cut_between_members(monkeypatch, tmp_path, disk)
    led = SH._hist(h).data[SH.PLACES][pid].get("replaced") or []
    assert led and {m["map_id"] for m in led[-1]["members"]} == {first, second}, "the ledger entry is written before any member moves"
    assert _x_span(mdl, second) == was[second], "the stop came before the second member's write"
    _run(SH.async_replace_after_update(h))                      # the next start
    assert all(_x_span(mdl, s)[0] - was[s][0] == pytest.approx(1.0, abs=0.08) for s in (first, second)), "finished: both moved together"
    entry = SH._hist(h).data[SH.PLACES][pid]["replaced"][-1]
    assert not entry.get("pending") and not entry.get("undone")
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    assert _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=shown) == {"ok": True, "put_back": 2}
    assert {s: _x_span(mdl, s) for s in (first, second)} == pytest.approx(was, abs=0.002)


def test_a_re_place_stopped_between_members_can_be_undone_whole(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, pid, first, second, was = _cut_between_members(monkeypatch, tmp_path, disk)
    shown = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]["undo"]["shown"]
    u = _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=shown)
    assert u == {"ok": True, "put_back": 1}, u
    assert {s: _x_span(mdl, s) for s in (first, second)} == pytest.approx(was, abs=0.002), "both stand where they stood"


# ═══ C: places joined keep each live re-place's Undo ═══════════════════════════

def test_a_place_joined_with_one_whose_last_re_place_was_undone_keeps_its_own_undo(monkeypatch, tmp_path, disk):  # noqa: F811
    """Two places joined by a later scan: their ledgers together in time order. The other place's re-place, undone and
    dated after this one's, must not take this one's Undo away; its Undo undoes this one's, and leaves the other's as
    it was."""
    import copy
    h, conn, mdl, ms, first, second = _replaced_pair(monkeypatch, tmp_path, disk)
    pid = next(p["id"] for p in _run(SH.places_now(h)) if p["members"][0]["map_id"] == first)
    dec = SH._hist(h).data[SH.PLACES][pid]
    mine = dec["replaced"][-1]
    theirs = {"at": "2099-01-01T00:00:00+00:00", "how": "upload", "backup_id": "bk_x", "rooms_before": ["Den"], "rooms_after": ["Den", "Hall"],
              "members": [{"map_id": "a_plan_deleted_since", "before": {}, "after": {}, "note": None}], "undone": {"at": "2099-01-02T00:00:00+00:00"}}
    SH._hist(h).data[SH.PLACES][pid] = {**dec, "replaced": [mine, copy.deepcopy(theirs)]}
    rp = _call(SH.ws_scan_rescan_preview, h, conn, map_id=first)["replace"]
    assert rp["undo"] and rp["undo"]["shown"] == SH.shown_token(SH._what_undo_writes(pid, mine)), rp
    assert _call(SH.ws_scan_place_replace_undo, h, conn, map_id=first, shown=rp["undo"]["shown"]) == {"ok": True, "put_back": 2}
    led = SH._hist(h).data[SH.PLACES][pid]["replaced"]
    assert led[0]["undone"] and led[1] == theirs, "this one's undone, the other's left as it was"


# ═══ F2: a place over several rooms offers each room its part, with its own Take and Undo ═══

def test_a_place_over_several_rooms_offers_each_room_its_part_each_with_its_own_take_and_undo(monkeypatch, tmp_path, disk):  # noqa: F811
    """The owner's pick, "Offer it; you press Take": a place covering the living room and the nook offers each room the
    scans' outline there (what lies in it, and beyond its drawn walls where the scans saw further; the line between the
    two where they are drawn to meet). Take changes that room alone, after a backup; Undo puts it back."""
    import json
    h, conn, mdl, ms, first, second = _replaced_pair(monkeypatch, tmp_path, disk)
    pv = _call(SH.ws_scan_rescan_preview, h, conn, map_id=second)
    rows = {r["room"]: r for r in pv["rooms"]}
    assert set(rows) == {"Living", "Nook"} and all(r["can_take"] and r["shown"] and "why" not in r for r in rows.values()), pv["rooms"]
    assert rows["Living"]["area_new"] == pytest.approx(73.0, abs=1.0) and rows["Nook"]["area_new"] == pytest.approx(20.0, abs=0.8)
    nook = json.dumps(mdl.room_geometry_m()["Nook"]["points_m"])
    out = _call(SH.ws_scan_rescan_take, h, conn, map_id=second, room="Living", shown=rows["Living"]["shown"])
    assert out["ok"] is True and out["backup_id"], out
    P = mdl.room_geometry_m()["Living"]["points_m"]
    xs, ys = [p[0] for p in P], [p[1] for p in P]
    assert min(xs) == pytest.approx(10.0, abs=0.1) and max(xs) == pytest.approx(17.3, abs=0.06), "the line between the two stays where it is drawn"
    assert max(ys) - min(ys) == pytest.approx(10.0, abs=0.1), "its walls where the scans have them"
    assert json.dumps(mdl.room_geometry_m()["Nook"]["points_m"]) == nook, "only the room pressed changes"
    rows = {r["room"]: r for r in _call(SH.ws_scan_rescan_preview, h, conn, map_id=second)["rooms"]}
    assert rows["Living"]["state"] == "taken" and rows["Nook"]["state"] == "open" and rows["Nook"]["can_take"]
    assert _call(SH.ws_scan_rescan_undo, h, conn, map_id=second, room="Living")["ok"] is True
    assert mdl.room_geometry_m()["Living"]["points_m"] == [[10, 1], [17.3, 1], [17.3, 11.2], [10, 11.2]] or \
        json.dumps(mdl.room_geometry_m()["Living"]["points_m"]) == json.dumps([[10.0, 1.0], [17.3, 1.0], [17.3, 11.2], [10.0, 11.2]])


def test_a_rooms_part_is_what_lies_in_it_and_beyond_its_drawn_walls_never_in_another_drawn_room():
    """Pure: the fused outline of a place over two rooms, one of them drawn 0.3 m short of the scanned wall, a third
    room it pokes into drawn beside: each covered room's part; the third's ground is nobody's."""
    U = _box(0.0, 0.0, 9.0, 4.0)
    rooms = {"A": _box(0.0, 0.0, 5.0, 4.0), "B": _box(5.0, 0.0, 8.7, 4.0)}
    others = [_box(8.85, -2.0, 12.0, 6.0)]
    parts = SH.room_parts(U, rooms, others)
    assert set(parts) == {"A", "B"}
    a, b = parts["A"], parts["B"]
    assert SH._area(a) == pytest.approx(20.0, abs=0.3) and max(p[0] for p in a) == pytest.approx(5.0, abs=0.03)
    assert min(p[0] for p in b) == pytest.approx(5.0, abs=0.03) and max(p[0] for p in b) == pytest.approx(8.85, abs=0.06), \
        "B reaches the scanned wall, not into the drawn room beside it"
