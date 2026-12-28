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
