"""Scans of one place, fix round 5e (the re-check of round 5d, 2026-12-29: A-1, B-1, B-2, C-1). Made-up scans only (no
real house's data); the snapshots are made by scan_history's own _snapshot from made-up stores, so a correction's
ledger and a line-up kept on a plan are read as a house's are:
  - A-1  a scan read from its plan whose upload's placement nobody kept is never laid on a line-up by itself, whatever
         its plan's fit flag says: it is offered
  - B-1  a place is laid on a scan by itself only where the owner placed that scan himself and it stands there still (his
         line-up kept on it, or a correction made from it), and only within the room fit's limits (a turn of 4° at most,
         half its floor kept where it stood); a scan a correction only moved laying another's rooms anchors nothing
  - B-2  a wall one scan measured and the other missed refuses no line-up unless it cuts across the floor the other saw
         open (from one side of it to another) or closes round part of it, never one along the other's outline's edge;
         two scans the owner placed himself line up where his line-ups put them, the free-space test never asked again
  - C-1  a line-up by hand is kept only where the plan moved, and is gone where the plan was put back where it stood
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.padspan_ha import scan_history as SH
from custom_components.padspan_ha import scan_lofts as SL
from custom_components.padspan_ha import ws_fabric as WF
from custom_components.padspan_ha.const import DATA_HOUSE3D, DATA_MAPS, DATA_MODEL, DATA_SCAN_HISTORY, DOMAIN
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_scan_history import _box, _place_scan
from tests.test_scan_places import _living_house, _upload_living
from tests.test_scan_places_round3 import _T12, _rec
from tests.test_scan_places_round5d import _FLIP, _L, _l_rec, _rect


# ═══ made-up stores, read by scan_history's own snapshot ═════════════════════════

class _Maps:
    def __init__(self, maps):
        self.data = {"maps": maps}

    def list_maps(self):
        return self.data["maps"]

    def get_map(self, mid):
        return next((m for m in self.data["maps"] if m["id"] == mid), None)


class _Model:
    def __init__(self, t, rooms, ledger):
        self.data = {"map_transforms": t, "scan_corrections": ledger}
        self._rooms = rooms

    def map_transform(self, mid):
        return self.data["map_transforms"].get(mid)

    def room_geometry_m(self):
        return {n: {"floor_id": "main", "points_m": P} for n, P in self._rooms.items()}


_F = lambda x, y: [round(x / 20, 5), round(y / 12, 5)]  # noqa: E731


def _plan(mid, scan=None):
    """A scan plan on "main" (its upload fitted it), its room's outline on its picture where it has no record."""
    sc = {"placed": {"fit": True}, "passages": [], "furniture": [], "rooms": [], **(scan or {})}
    return {"id": mid, "kind": "scan", "name": mid, "floor_id": "main", "scan": sc}


def _snap(recs, plans, t, rooms, ledger=None):
    hs = SH.ScanHistoryStore.__new__(SH.ScanHistoryStore)
    hs.data = {"scan_imports": {r["id"]: r for r in recs}, "scan_places": {}}
    h = SimpleNamespace(data={DOMAIN: {DATA_MAPS: _Maps(plans), DATA_MODEL: _Model(t, rooms, ledger or {}), DATA_SCAN_HISTORY: hs,
                                       DATA_HOUSE3D: SimpleNamespace(data={})}})
    return SH._snapshot(h, rooms=True)


def _replace(snap):
    every = SH._records_of(snap)
    return SH.place_model(snap, every[0], every)


def _owners(t, before):
    """The owner's line-up of a plan, as fabric_map_reanchor keeps it: where it left it, where it stood before."""
    return {SH.HAND_LINEUP: {"at": "2026-12-29T01:00:00Z", "pose": SL.pose(t), "before": SL.pose(before)}}


# ═══ A-1 ═══════════════════════════════════════════════════════════════════════

def test_a_scan_read_from_its_plan_is_never_laid_on_a_line_up_by_itself_whatever_its_fit_flag_says():
    """s1 was added before records were kept: its plan's room outline, its upload's fit flag, no pose of its upload. It
    stands 0.4 m east of the room (its upload's, or a line-up of his an older version never kept: nobody can tell).
    imp_2 of the same room, which the owner lined up by hand (kept on its plan). s1 is offered, never moved by itself
    (151dc1c4e moved it by itself on the fit flag)."""
    t1 = {**_T12, "origin_x_m": 0.4}
    new = {**_l_rec(2, {**_T12, "origin_x_m": 0.5}), "place": "old_s1"}
    plans = [_plan("s1", {"rooms": [{"points": [_F(*p) for p in _L]}], "room_pick": "L"}), _plan("s2", _owners(_T12, {**_T12, "origin_x_m": 0.5}))]
    snap = _snap([new], plans, {"s1": t1, "s2": dict(_T12)}, {"L": [list(p) for p in _L]})
    model = _replace(snap)
    rp = model["replace"]
    assert rp["state"] == "suggest" and [(w["map_id"], w["upload"]) for w in rp["writes"]] == [("s1", False)], rp["state"]
    assert model["anchor"] == "imp_2" and model["anchored_by"] == "owner"


# ═══ B-1 ═══════════════════════════════════════════════════════════════════════

def test_a_scan_a_correction_only_moved_is_never_what_a_place_is_carried_onto():
    """The re-check's case: s1, read from its plan, turned half round by another room's correction (laying s1's rooms on
    theirs: "scan:s1" in that correction's ledger); imp_2 of the same L-shaped room placed right by its upload. s1 is the
    owner's to move (never moved by itself), but nothing is carried onto it by itself (151dc1c4e carried imp_2 10 m and
    turned it half round onto it at the first start)."""
    right = {**_l_rec(2, _T12), "place": "old_s1"}
    plans = [_plan("s1", {"rooms": [{"points": [_F(*p) for p in _L]}], "room_pick": "L"}), _plan("s2")]
    ledger = {"plan_laundry": {"scan_id": "s9", "at": "2026-12-27T19:00:00Z", "placements": {"plan": {}, "scan": {}, "scan:s1": {}}}}
    snap = _snap([right], plans, {"s1": dict(_FLIP), "s2": dict(_T12)}, {"L": [list(p) for p in _L]}, ledger)
    model = _replace(snap)
    rp = model["replace"]
    assert rp["state"] != "auto", (rp["state"], [w["map_id"] for w in rp["writes"]])
    assert snap["maps"]["s1"].get("carried_at") and not snap["maps"]["s1"].get("owner") and model.get("anchored_by") is None


def test_a_place_is_laid_on_the_owners_line_up_by_itself_only_within_the_room_fits_limits():
    """imp_2, lined up by the owner himself (kept on its plan, standing there). A scan its upload placed 0.3 m off is laid
    on it by itself; one its upload placed half turned, or 2.5 m along a 4 m room (less than half its floor kept where it
    stood), is offered (151dc1c4e laid both by itself). One lined up on a scan placed by hand some way PadSpan didn't keep
    (no line-up of his kept) is offered too."""
    def case(t_old, rooms_box, w=4.0, d=3.0, owner=True):
        old = _rec(1, 2.0, 2.0, w, d)
        old["placement"] = dict(t_old)
        new = _rec(2, 2.0, 2.0, w, d)
        new["placement"] = {**_T12, "origin_x_m": 0.5}
        plans = [_plan("s1"), _plan("s2", _owners(_T12, new["placement"]) if owner else None)]
        return _replace(_snap([old, new], plans, {"s1": dict(t_old), "s2": dict(_T12)}, {"R": rooms_box}))["replace"]
    room = _box(2.0, 2.0, 6.0, 5.0)
    near = case({**_T12, "origin_x_m": 0.3}, room)
    assert near["state"] == "auto" and near["fit"]["onto"] == "s2" and [w["map_id"] for w in near["writes"]] == ["s1"], near
    far = case({**_T12, "origin_x_m": 2.5}, room)
    assert far["state"] == "suggest" and [w["map_id"] for w in far["writes"]] == ["s1"], far
    assert case({**_T12, "origin_x_m": 0.3}, room, owner=False)["state"] == "suggest", "his line-up not kept: offered"
    # Half turned: the L-shaped room, the older scan its upload placed half turned.
    old, new = _l_rec(1, _FLIP), _l_rec(2, {**_T12, "origin_x_m": 0.5})
    turned = _replace(_snap([old, new], [_plan("s1"), _plan("s2", _owners(_T12, new["placement"]))], {"s1": dict(_FLIP), "s2": dict(_T12)},
                            {"L": [list(p) for p in _L]}))["replace"]
    assert turned["state"] == "suggest" and turned["fit"]["onto"] == "s2", turned["state"]


# ═══ B-2 ═══════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("reach", [1.2, 1.6, 2.5])
def test_a_wall_one_scan_measured_and_the_other_missed_refuses_no_line_up(reach):
    """The re-check's case: a 6 x 4 m room scanned twice, the second placed 0.27 m off by its upload; the first also
    measured a partition from the south wall, reaching `reach` past the 0.6 m by its walls (glass, a half wall, a railing on
    the floor). It reaches into
    the floor the second saw open and cuts nothing: lined up either order, the partition a wall one scan saw (151dc1c4e
    left the second out, either order)."""
    room = _rect(0.0, 0.0, 6.0, 4.0)
    part = [[[3.0, 0.0], [3.0, SH.FREE_WALL_M + reach]]]
    moved = [[[a[0] + 0.27, a[1]], [b[0] + 0.27, b[1]]] for a, b in room]
    for first, then in ((room + part, moved), (moved, room + part)):
        m = SH.build_place([_place_scan(1, first, day="2026-12-01"), _place_scan(2, then, day="2026-12-20")])
        assert m["scans"][1]["lined_up"] is True and len(m["walls"]) == 5, (reach, m["scans"][1], len(m["walls"]))


def test_a_wall_along_the_others_outline_where_it_has_no_wall_refuses_no_line_up():
    """The first scan saw the room open along its north side to the hall (its outline closed there); the second measured
    a wall there (glass), 10 cm in. It lies along the first's outline's edge, where the first stopped looking: lined up
    (151dc1c4e refused it)."""
    first = _place_scan(1, [[[0.0, 0.0], [6.0, 0.0]], [[6.0, 0.0], [6.0, 4.0]], [[0.0, 4.0], [0.0, 0.0]]], outlines=[{"poly": _box(0.0, 0.0, 6.0, 4.0)}])
    second = _place_scan(2, _rect(0.0, 0.0, 6.0, 3.9), outlines=[{"poly": _box(0.0, 0.0, 6.0, 3.9)}])
    m = SH.build_place([first, second])
    assert m["scans"][1]["lined_up"] is True, m["scans"][1]


def test_two_scans_the_owner_placed_himself_line_up_where_he_put_them():
    """A scan of half a room closed by a wall where it stopped, and one of the whole room, both lined up by the owner
    himself: the half room's closing wall runs across the floor the whole room's scan saw open, and the free-space test
    is never asked of a scan he placed himself: lined up where his line-ups put them, the newer standing (151dc1c4e left
    the older out, and a line-up by hand couldn't get it in)."""
    whole = _place_scan(1, _rect(0.0, 0.0, 6.0, 4.0), placed="hand")
    half = _place_scan(2, _rect(0.0, 0.0, 3.0, 4.0), placed="hand")
    whole.update(owner=True, hand_at="2026-12-29T01:00:00Z")
    half.update(owner=True, hand_at="2026-12-28T01:00:00Z")
    m = SH.build_place([half, whole])
    assert m["anchor"] == "s1" and m["anchored_by"] == "owner" and next(r for r in m["scans"] if r["id"] == "s2")["lined_up"] is True
    # Placed by its upload instead, the half room is judged, and refused.
    half.update(owner=False, placed="upload")
    m = SH.build_place([half, whole])
    assert next(r for r in m["scans"] if r["id"] == "s2").get("left_out") == "not_lined_up"


# ═══ C-1 ═══════════════════════════════════════════════════════════════════════

def test_a_line_up_by_hand_is_kept_only_where_the_plan_moved_and_gone_when_it_is_put_back(monkeypatch, tmp_path, disk):  # noqa: F811
    """An Align editor Save that moved nothing keeps no line-up; one that moved the plan keeps it; the iPhone app's own
    Undo (the plan put back where the line-up found it) takes it away (151dc1c4e kept one on every Save)."""
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    t = dict(mdl.map_transform(sid))
    go = lambda dx: _call(WF.ws_fabric_map_reanchor, h, conn, map_id=sid, origin_x_m=t["origin_x_m"] + dx, origin_y_m=t["origin_y_m"],  # noqa: E731
                          rotation_rad=t["rotation_rad"])
    assert go(0.0).get("ok") is True and SH.HAND_LINEUP not in ms.get_map(sid)["scan"], "nothing moved"
    assert go(0.3).get("ok") is True and SH.HAND_LINEUP in ms.get_map(sid)["scan"]
    assert go(0.0).get("ok") is True and SH.HAND_LINEUP not in ms.get_map(sid)["scan"], "put back: his line-up is gone"
