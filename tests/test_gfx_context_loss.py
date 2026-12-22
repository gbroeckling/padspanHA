# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""A lost WebGL context, then restored: the whole 3D scene comes back.

Graphics review 2026-12-05, stage 0, test 2 (90-proposal.md section 5). It gates item 4 ("3D heals
itself", beta G4): a lost context used to drop the view to the flat Atlas until a reload (audit 10,
E1, reproduced twice). Since G4 the view keeps its slot while the context is lost, draws nothing,
and draws again once the browser gives it back (views/live_aboard.js start(): onLost, onRestored;
three.js uploads the scene again by itself).

In a real browser (tools/live_aboard_harness, the fixture house), on one floor so its room names show
as labels: the view counted (the drawn things by kind, the lights, the names, the fixtures, the walls,
a frame's draws) and its picture taken; ``WEBGL_lose_context.loseContext()``, and a second later the
view still there (not failed, its canvas in the page, waiting); then ``restoreContext()`` and the
sidebar's poll, as the reviewers did; then, within 12 s, the view must be drawing again (not failed,
its context live, its canvas in the page), with the same census and the same picture within the
reference margin (gfx_shots.py). A machine without a GPU able to draw it skips; the suite's CI has
no browser. What happens when the context never comes back (the flat Atlas at a poll 15 s on, the view made
afresh on a later poll) is held by tests/js/live_aboard_card.mjs (heal).
"""

from __future__ import annotations

import io
import time

from tests.gfx_browser import gfx, gfx_browser  # noqa: F401  (the shared browser fixtures)

QUERY = "quality=high&sky=sunny&smoke=0"


def _back(gfx, pg, timeout: float = 12.0) -> dict:
    """Poll as the sidebar does (every 5 s) until the view draws again or the time is up. → its state."""
    G = gfx.G
    deadline, next_poll, st = time.monotonic() + timeout, 0.0, {}
    while time.monotonic() < deadline:
        if time.monotonic() >= next_poll:
            G.poll(pg, {})
            next_poll = time.monotonic() + 5
        st = G.state(pg, "const t = s._state(); return {failed: t.failed || null, frames: t.frames, gl: !!t.gl,"
                         " lost: t.gl ? t.gl.isContextLost() : null, canvas: !!(t.canvas && t.canvas.isConnected)};")
        if not st["failed"] and st["gl"] and not st["lost"] and st["canvas"]:
            return st
        time.sleep(0.25)
    return st


def test_the_whole_scene_comes_back_after_a_lost_context(gfx):
    from PIL import Image  # noqa: PLC0415
    import gfx_shots  # noqa: PLC0415  (tools/live_aboard_harness, on the path through gfx)

    G = gfx.G
    pg, errors = gfx.open_3d(QUERY, want="high")
    G.quiet(pg)
    G.hook(pg)
    G.settle(pg)
    assert pg.evaluate(gfx_shots.VIEWS["floor"][2]), "no Main floor to show"   # one floor: its names drawn as labels
    G.settle(pg)
    before, picture = G.census(pg), G.grab(pg)
    assert before["meshes"] and before["fixtures"] and before["lights"] and before["names"] and before["sprites"], before

    assert G.lose_context(pg), "no WEBGL_lose_context on the view's context"
    time.sleep(1.0)
    waiting = G.state(pg, "const t = s._state(); return {failed: t.failed || null, lost: t.lost, canvas: !!(t.canvas && t.canvas.isConnected)};")
    assert waiting == {"failed": None, "lost": True, "canvas": True}, f"the view gave up instead of waiting for its context: {waiting}"
    assert G.restore_context(pg) == "ok"
    st = _back(gfx, pg)
    assert not st.get("failed") and st.get("gl") and not st.get("lost") and st.get("canvas"), \
        f"the view did not come back after the context was restored: {st}"

    G.hook(pg)                                   # the renderer, possibly a new one
    G.settle(pg)
    after = G.census(pg)
    assert after == before, f"the scene came back different: before {before}, after {after}"
    got = G.grab(pg)
    verdict = gfx_shots.compare(Image.open(io.BytesIO(picture)), Image.open(io.BytesIO(got)))
    assert verdict["ok"], f"the picture after the restore is not the one before: {verdict}"
    assert not [e for e in errors if "Context Lost" not in e and "Context Restored" not in e], errors
