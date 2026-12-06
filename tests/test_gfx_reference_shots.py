# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Reference pictures of the 3D view: each view still matches, within a tight margin.

Graphics review 2026-12-05, stage 0, test 1 (90-proposal.md section 5). It gates item 5 ("3D diet":
see-through surfaces drawn once, shadows redrawn only on a change, fewer name tests) and item 7
("floor switch without a freeze": surfaces kept until the new house is built), both in beta G5, and
both promise the same look: these pictures must still match after them.

In a real browser (tools/live_aboard_harness, the fixture house at rest, on High): the whole house,
the Main floor alone, Explode, night and rain (rain's still picture), each the canvas as the view's
own frame drew it, against tests/golden/gfx/<renderer>/ (tools/live_aboard_harness/gfx_shots.py makes
them, and says the margin). Rendering differs between GPUs, drivers and browsers, so each renderer has
its own set; a machine with none skips, naming its renderer and the script. A browser or GPU driver update
that moves pixels fails here (the failure names the versions that changed since meta.json): make the
references again from a commit before the graphics change. The suite's CI has no browser, so this runs
on a developer's machine.
"""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path

import pytest

from tests.gfx_browser import gfx, gfx_browser  # noqa: F401  (the shared browser fixtures)

VIEWS = ["house", "floor", "explode", "night", "rain"]


@pytest.fixture(scope="module")
def shots(gfx):
    import gfx_shots  # noqa: PLC0415  (tools/live_aboard_harness, on the path through gfx)
    return gfx_shots


def test_the_views_are_the_ones_the_review_asked_for(shots):
    """Several views: whole house, one floor, Explode, night, rain (section 5, test 1)."""
    assert list(shots.VIEWS) == VIEWS
    assert shots.SHARE <= 0.001 and shots.MEAN <= 0.5 and shots.TOL <= 16, "the margin must stay tight"


@pytest.mark.parametrize("view", VIEWS)
def test_the_view_matches_its_reference(gfx, shots, view):
    from PIL import Image  # noqa: PLC0415
    try:
        png, key, errors = shots.shoot(gfx.browser, gfx.base, view)
    except gfx.G.Unavailable as e:
        pytest.skip(str(e))
    assert not errors, errors
    ref_dir = shots.folder(key)
    ref = ref_dir / f"{view}.png"
    if not ref.is_file():
        pytest.skip(f"no reference picture of {view!r} for {key['browser']} on {key['renderer']}: make this machine's "
                    f"with python -X utf8 tools/live_aboard_harness/gfx_shots.py (from the commit before a graphics change)")
    verdict = shots.compare(Image.open(ref), Image.open(io.BytesIO(png)))
    if not verdict["ok"]:
        out = Path(tempfile.gettempdir()) / f"padspan-gfx-{view}.png"
        out.write_bytes(png)
        meta = json.loads((ref_dir / "meta.json").read_text(encoding="utf-8")) if (ref_dir / "meta.json").is_file() else {}
        changed = [f"{what} {meta.get(k) or '?'} -> {key.get(k) or '?'}" for k, what in (("version", "browser"), ("driver", "GPU driver"))
                   if meta.get(k) != key.get(k)]
        note = (f" Since the references were made: {'; '.join(changed)}." if changed else
                " The browser and the GPU driver are the versions that made the references, so the code changed the picture.")
        pytest.fail(f"{view}: {verdict}; this frame is in {out}.{note} If only the browser or the driver changed, make the "
                    "references again with python -X utf8 tools/live_aboard_harness/gfx_shots.py from a commit before the graphics change.")
