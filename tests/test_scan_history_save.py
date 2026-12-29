# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The room scans' records say when a save didn't reach the disk (scan_history.ScanHistoryStore.async_save).

It went through SafeStore, which knows (the file must hold what Home Assistant wrote), but the answer was dropped: a
re-place wrote its ledger entry "first", the save failed, and its members moved all the same, with no entry on the
disk for its Undo or for the next start to finish it. Now a failed save raises SaveFailed, and each caller handles it:

  - a re-place whose entry can't be saved moves nothing; one whose entry can't be kept as done puts every member back,
    and the update's pass looks at that place again at the next start (Home Assistant's start goes on: __init__);
  - a floor's move whose records can't be saved is put back whole, the plans' placements too, though the put-back's
    own save of the records fails as well;
  - a room's Undo after a Take, its house put back, stands (memory says so and the next save writes it); an Undo of
    "Keep as drawn", which changed nothing else, leaves memory as the file is.
"""
from __future__ import annotations

import copy

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_house_rev import _h
from tests.test_plan_build import _call
from tests.test_scan_places import _as_before_this_version, _living_house, _upload_living, _x_span


def _records(monkeypatch, h) -> dict:
    """The records' file, made to stop taking saves as Home Assistant's Store fails a write (it logs it and returns):
    set ctl["fail"] to "all", or to the numbers of the saves that fail counted from now (1 = the next), or None. ctl["n"]:
    the saves made."""
    raw = SH._hist(h).store._store              # the Store SafeStore wraps
    real, ctl = raw.async_save, {"fail": None, "n": 0}

    async def save(data):
        ctl["n"] += 1
        if ctl["fail"] == "all" or (ctl["fail"] and ctl["n"] in ctl["fail"]):
            return None
        return await real(data)
    monkeypatch.setattr(raw, "async_save", save)
    return ctl


@pytest.mark.parametrize("how", ["swallowed", "raised"])
def test_a_save_that_does_not_reach_the_disk_raises(tmp_path, disk, how):  # noqa: F811
    disk.root = tmp_path
    st = SH.ScanHistoryStore(_h())
    st.data = {SH.KEY: {"imp_1": {"id": "imp_1"}}}
    _run(st.async_save())
    assert disk.writes == ["padspan_ha.scan_history"]
    disk.fail.append(how)
    with pytest.raises(SH.SaveFailed):
        _run(st.async_save())


def test_a_re_place_whose_ledger_entry_cant_be_saved_moves_nothing(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    pid = _as_before_this_version(h, mdl, sid)
    lo = _x_span(mdl, sid)
    ctl = _records(monkeypatch, h)
    ctl["fail"] = "all"
    with pytest.raises(SH.SaveFailed):              # the pass's own last save; the start goes on (__init__: non-fatal)
        _run(SH.async_replace_after_update(h))
    assert _x_span(mdl, sid) == lo, "its entry wasn't on the disk, so no member moved"
    hs = SH._hist(h)
    assert not hs.data[SH.PLACES].get(pid, {}).get("replaced") and SH.REPLACE_PASS not in hs.data
    ctl["fail"] = None                              # the file takes saves again: the next start re-places it
    assert _run(SH.async_replace_after_update(h))["replaced"] == 1
    assert _x_span(mdl, sid)[0] - lo[0] == pytest.approx(1.0, abs=0.08)


def test_a_re_place_whose_entry_cant_be_kept_as_done_puts_every_member_back(monkeypatch, tmp_path, disk):  # noqa: F811
    h, conn, mdl, ms, cal = _living_house(monkeypatch, tmp_path, disk)
    sid = _upload_living(h, conn, room="Living")
    pid = _as_before_this_version(h, mdl, sid)
    lo = _x_span(mdl, sid)
    ctl = _records(monkeypatch, h)
    ctl["fail"] = {2}                               # the entry written pending, its member moved, then kept as done
    got = _run(SH.async_replace_after_update(h))
    assert ctl["n"] >= 3, "the put-back saved the place as it was"
    assert got["replaced"] == 0 and _x_span(mdl, sid) == pytest.approx(lo, abs=0.002), got
    hs = SH._hist(h)
    assert not hs.data[SH.PLACES].get(pid, {}).get("replaced") and SH.REPLACE_PASS not in hs.data, "looked at again next start"
    assert _run(SH.async_replace_after_update(h))["replaced"] == 1


def test_a_floors_move_whose_records_cant_be_saved_is_put_back_whole(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_floor_stack import _move
    from tests.test_floor_stack_carry import _house as carry_house
    from tests.test_floor_stack_carry import _state
    h, conn, mdl, ms, cal = carry_house(monkeypatch, tmp_path, disk)
    before = _state(h, mdl, ms, cal)
    _records(monkeypatch, h)["fail"] = "all"        # the move's save of the records, and its put-back's
    out = _move(h, conn, floor_id="upper")
    assert out["ok"] is False and out["code"] == "failed", out
    assert _state(h, mdl, ms, cal) == before, "every store put back, the plans' placements too"


def test_a_rooms_undo_after_a_take_stands_and_one_of_keep_as_drawn_stays_as_the_file_is(monkeypatch, tmp_path, disk):  # noqa: F811
    from tests.test_scan_history import _house, _scan, _take, _upload
    h, conn, mdl, ms, cal = _house(monkeypatch, tmp_path, disk)
    _upload(h, conn, _scan())
    sid = _upload(h, conn, _scan(4.3, back_door=True))["map"]["id"]
    was = copy.deepcopy(mdl.room_geometry_m()["Kitchen"]["points_m"])
    assert _take(h, conn, sid, room="Kitchen")["ok"] is True
    ctl = _records(monkeypatch, h)
    ctl["fail"] = "all"
    u = _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen")
    assert u["ok"] is True and u["left_as_is"] == 0, u
    assert [c for p in mdl.room_geometry_m()["Kitchen"]["points_m"] for c in p] == pytest.approx([c for p in was for c in p], abs=1e-3)
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["rooms"][0]["state"] == "open"
    ctl["fail"] = None
    assert _call(SH.ws_scan_rescan_keep, h, conn, map_id=sid, room="Kitchen") == {"ok": True}
    ctl["fail"] = "all"
    # Said in the card's words (review 2026-12-28 C-2: it reached Home Assistant as an unhandled error).
    u = _call(SH.ws_scan_rescan_undo, h, conn, map_id=sid, room="Kitchen")
    assert u["ok"] is False and u["code"] == "not_saved", u
    assert _call(SH.ws_scan_rescan_preview, h, conn, map_id=sid)["rooms"][0]["state"] == "kept_drawn", "memory as the file is"
