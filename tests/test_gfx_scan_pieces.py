# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A room scan's furniture in the real 3D view (2026-12-27, scans of one place made one model): each fused piece drawn
once, and one the scans were unsure of drawn lighter (see-through copies of its own materials), never left out, on the
harness's fictional house (tools/live_aboard_harness/index.html scan=1). Skipped without Playwright, Chrome or a GPU."""

from __future__ import annotations

import time

from tests.gfx_browser import gfx, gfx_browser  # noqa: F401  (the fixtures)

TICK = "localStorage.setItem('padspan_la3d_show_atlas', JSON.stringify({ scan_furniture: true }));"
PIECES = """async () => {
  const S = window.__gfx.S, out = {};
  S.traverse(o => {
    const id = o.userData && o.userData.pieceId;
    if (!id || !String(id).startsWith("scan_")) return;
    const mats = [];
    o.traverse(m => { if (m.isMesh && m.material) for (const x of [].concat(m.material)) mats.push([!!x.transparent, x.opacity, !!x.depthWrite]); });
    (out[id] = out[id] || []).push(mats);
  });
  return out;
}"""


def test_a_scans_pieces_draw_once_and_an_unsure_one_lighter(gfx):  # noqa: F811
    pg, errors = gfx.open_3d("scan=1&quality=low", init=TICK)
    try:
        got = {}
        for _ in range(20):                                    # the file and its scan pieces arrive a beat after the view
            got = pg.evaluate(PIECES)
            if len(got) == 2:
                break
            time.sleep(0.5)
        assert sorted(got) == ["scan_imp_1_imp_1_0", "scan_imp_1_imp_1_1"], got
        assert all(len(v) == 1 for v in got.values()), "each piece drawn once"
        sure, unsure = got["scan_imp_1_imp_1_0"][0], got["scan_imp_1_imp_1_1"][0]
        assert sure and all(op >= 0.99 or tr is False for tr, op, _dw in sure), sure
        assert unsure and all(tr and op <= 0.41 and not dw for tr, op, dw in unsure), unsure
        assert not errors, errors
    finally:
        pg.context.close()
