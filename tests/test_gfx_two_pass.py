# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""No see-through surface drawn twice outside a short approved list (a ratchet).

Graphics review 2026-12-05, stage 0, test 3 (90-proposal.md section 5; audit 10, E3). It gates item 5
("3D diet", beta G5), part (a): three.js r170 draws every material that is transparent and
``side: DoubleSide`` twice (back faces, then front faces) unless ``forceSinglePass`` is set, and
rebuilds its parameters twice a frame; the reviewers counted 41 such materials on the owner's house
and measured the garbage and draws they cost. ``forceSinglePass`` draws them once, same look.

In a real browser (tools/live_aboard_harness, the fixture house, with floor finishes, on High and on
Low): every such material in the scene, keyed by what tells them apart in the code, against APPROVED,
today's set. A new one, or more of one, fails: it joins the list only by a decision. Fewer fails
too, asking for APPROVED to shrink, so G5's gain is locked in. The same trick done by hand (one
geometry drawn by a BackSide and a FrontSide transparent mesh) must stay at none. The suite's CI has
no browser, so this runs on a developer's machine.
"""

from __future__ import annotations

import time

from tests.gfx_browser import gfx, gfx_browser  # noqa: F401  (the shared browser fixtures)

# Key: material, blending, texture, vertex colours, polygon offset, object, geometry (gfx_harness.TWO_PASS).
# Count: distinct materials on the fixture house (3 floors, 7 lights, 5 rooms with a temperature).
APPROVED = {
    # The plumb ring under each light (live_aboard.js makePlumb).
    "MeshBasicMaterial normal nomap novc po-2,-6 Mesh RingGeometry": 7,
    # Each floor's room outlines (live_aboard.js edgeRibbons' edgeMat).
    "MeshBasicMaterial normal nomap vc po-2,-6 Mesh BufferGeometry": 3,
    # Each floor's contact shade (live_aboard.js, shared.aoTex).
    "MeshBasicMaterial normal map novc po-1,-2 Mesh BufferGeometry": 3,
    # The lamps' pools and washes (live_aboard.js shared.poolMat / washMats, additive).
    "MeshBasicMaterial additive map novc po-1,-4 InstancedMesh PlaneGeometry": 1,
    # The heat map's room tints (live_aboard.js, HEAT_A), one per room with a temperature.
    "MeshBasicMaterial normal nomap novc po-1,-2 Mesh ShapeGeometry": 5,
    # Floor finishes chosen in Furnish (live_aboard.js finishMat; paving's pavingMat has the same key).
    "MeshLambertMaterial normal map novc po-1,-3 Mesh BufferGeometry": 3,
    # The storey shell that fades (live_aboard_storey.js): High's, and Low's. It writes depth; the
    # auditor asked for a look before it goes single-pass.
    "MeshStandardMaterial normal nomap vc nopo Mesh BufferGeometry": 1,
    "MeshLambertMaterial normal nomap vc nopo Mesh BufferGeometry": 1,
}
PAGES = ["quality=high&finish=1&look=own", "quality=low&finish=1&look=own"]


def test_no_new_see_through_surface_is_drawn_twice(gfx):
    seen: dict[str, int] = {}
    by_hand = 0
    for query in PAGES:
        pg, errors = gfx.open_3d(query)
        try:
            for _ in range(2):                   # twice, a beat apart: what is built a moment late counts too
                time.sleep(1.0)
                got = gfx.G.two_pass(pg)
                for k, n in got["materials"].items():
                    seen[k] = max(seen.get(k, 0), n)
                by_hand = max(by_hand, got["byHand"])
            assert not errors, errors
        finally:
            pg.context.close()
    new = {k: n for k, n in seen.items() if n > APPROVED.get(k, 0)}
    assert not new, (f"see-through surfaces drawn twice that are not approved: {new}. Give them "
                     "forceSinglePass: true (planar or additive: the same look, drawn once), or add them to APPROVED by decision")
    fewer = {k: (APPROVED[k], seen.get(k, 0)) for k in APPROVED if seen.get(k, 0) < APPROVED[k]}
    assert not fewer, f"fewer drawn twice than approved (approved, now): {fewer}. Shrink APPROVED to lock the gain in"
    assert by_hand == 0, f"{by_hand} geometries drawn twice by hand (a BackSide and a FrontSide transparent mesh)"
