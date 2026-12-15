# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""The real browser the graphics checks share (tests/test_gfx_*.py, graphics review stage 0).

Fixtures (a test module imports the ones it uses, and ``gfx_browser`` with them):
  * ``gfx_browser``: Playwright and the browser, one a module, shared by the two below;
  * ``gfx``: tools/live_aboard_harness/gfx_harness.py as ``gfx.G``, a browser on this machine's GPU
    (``gfx.browser``) and the repository served for the harness page (``gfx.base``);
  * ``gfx_demo``: the same browser, with the public demo built from this checkout and served
    (``gfx_demo.base``): the real panel over a fake Home Assistant and a fictional house.

Each skips, saying why, where it can't run: no tools/ (a Bright tree), no Playwright for Python (the
suite's CI installs only requirements_test.txt), no Chrome or Edge, no GPU good enough for the view.
``open_3d`` turns gfx_harness.Unavailable (this machine, not the code) into a skip as well.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_TOOLS = Path(__file__).resolve().parents[1] / "tools" / "live_aboard_harness"


def harness():
    if not (_TOOLS / "gfx_harness.py").is_file():
        pytest.skip("no tools/ in this tree (a Bright build)")
    pytest.importorskip("playwright.sync_api", reason="Playwright for Python is not installed (pip install playwright)")
    if str(_TOOLS) not in sys.path:
        sys.path.insert(0, str(_TOOLS))
    import gfx_harness  # noqa: PLC0415
    return gfx_harness


@pytest.fixture(scope="module")
def gfx_browser():
    """(gfx_harness, the browser): one Playwright a module, which gfx and gfx_demo share (Playwright's sync
    API can't run twice at once in a process)."""
    G = harness()
    p = G.start()
    try:
        browser = G.launch(p)
    except G.Unavailable as e:
        p.stop()
        pytest.skip(str(e))
    try:
        yield G, browser
    finally:
        browser.close()
        p.stop()


@pytest.fixture(scope="module")
def gfx(gfx_browser):
    G, browser = gfx_browser
    base, stop = G.serve()
    ns = SimpleNamespace(G=G, browser=browser, base=base)

    def open_3d(query: str, want: str | None = None, **kw):
        """The harness page with `query`, Live Aboard drawing (want="high": High), its renderer caught."""
        pg, errors = G.open_3d(browser, base, query, **kw)
        try:
            G.ready_3d(pg, want=want)
        except G.Unavailable as e:
            pg.context.close()
            pytest.skip(str(e))
        G.hook(pg)
        return pg, errors
    ns.open_3d = open_3d
    try:
        yield ns
    finally:
        stop()


@pytest.fixture(scope="module")
def gfx_demo(gfx_browser):
    G, browser = gfx_browser
    dist, remove = G.build_demo()
    base, stop = G.serve(dist)
    try:
        yield SimpleNamespace(G=G, browser=browser, base=base)
    finally:
        stop()
        remove()
