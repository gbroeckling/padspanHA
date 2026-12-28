"""Scans of one place: the re-place over every room a place covers, held safe (2026-12-27 review of the scans-of-one-place
work; the owner's picks: "Re-place by itself" after a backup, over every room it covers, with Undo; "a scan lined up by hand
is never moved: it gets a suggestion"; room shapes "Offer it; you press Take").

Held here, each over made-up scans only (no real house's data):
  - a restored PadSpan backup never re-places by itself (the update's pass is done once, a restore says so)
"""
from __future__ import annotations

import pytest

from custom_components.padspan_ha import scan_history as SH
from tests.test_house3d_edit import disk  # noqa: F401  (the on-disk store fixture)
from tests.test_house3d_store import _run
from tests.test_plan_build import _call
from tests.test_plan_build_write import _backups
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
