"""Reference pictures of the 3D view, per renderer (graphics review stage 0, test 1).

    python -X utf8 tools/live_aboard_harness/gfx_shots.py [view ...]

Makes (or makes again) this machine's reference pictures of Live Aboard on the fixture house, one per
view in VIEWS (all, or those named), into tests/golden/gfx/<renderer>/ with meta.json saying what drew
them (the WebGL renderer, the browser and its version, the GPU driver's version, the commit).
tests/test_gfx_reference_shots.py compares each view with them within a tight margin (compare()), and
skips on a machine with none. Rendering differs between GPUs, drivers and browsers, so each renderer
keeps its own set; make them on a machine before a graphics change, from the commit before it, never
after it. The folder is named by the renderer alone (the browser's and the driver's versions are only in
meta.json), so a browser or driver update that moves pixels fails the comparison rather than skipping
it: then make them again here from a commit before the graphics change (the failure says which
versions changed).

Each picture is the canvas alone, as the view's own frame drew it (gfx_harness.grab), with the house at
rest (gfx_harness.quiet: no motion, no alarm; the page's fans=0: no fan ever turned, so its blades stand
where they were drawn rather than wherever the fan stopped), so it repeats whenever it is taken. Rain is
drawn as its still picture (the page asks for reduced motion), the one way it holds still.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gfx_harness as G  # noqa: E402

GOLDEN = G.ROOT / "tests" / "golden" / "gfx"
VIEWPORT = (960, 640)
_FLOOR = """() => { const b = [...document.querySelectorAll('button')].find(b => (b.title || '').startsWith('Only this floor') && b.textContent.trim().startsWith('Main'));
  if (b) b.click(); return !!b; }"""
_EXPLODE = """() => { const b = [...document.querySelectorAll('button')].find(b => (b.title || '').startsWith('Explode'));
  if (b) b.click(); return !!b; }"""
# name: (index.html query, reduced motion, a press in the page before the picture (returns true when done), what it shows)
VIEWS = {
    "house": ("quality=high&sky=sunny&smoke=0&fans=0", "no-preference", None, "the whole house, every floor, by day"),
    "floor": ("quality=high&sky=sunny&smoke=0&fans=0", "no-preference", _FLOOR, "the Main floor alone"),
    "explode": ("quality=high&sky=sunny&smoke=0&fans=0", "no-preference", _EXPLODE, "Explode: the floors pulled apart"),
    "night": ("quality=high&night=1&sky=clear-night&smoke=0&fans=0", "no-preference", None, "the whole house at night"),
    "rain": ("quality=high&sky=rainy&smoke=0&fans=0", "reduce", None, "the whole house in rain (its still picture)"),
}
# The margin: a pixel counts as changed when a channel moved by more than TOL of 255; a view matches
# while at most SHARE of its pixels changed and the mean change stays under MEAN. On one machine the
# same view repeats exactly; a missing shadow, a moved wall or a recoloured surface is far over this.
TOL, SHARE, MEAN = 10, 0.0005, 0.25


def slug(renderer: str, channel: str) -> str:
    """A folder name for a renderer and browser, e.g. 'chrome-angle-amd-amd-radeon-rx-5700-...'."""
    s = re.sub(r"\(0x[0-9a-f]+\)", "", f"{channel} {renderer}".lower())
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:90]


def compare(want, got) -> dict:
    """Two PIL images within the margin? → {ok, size, changed (pixels), share, mean, worst}."""
    from PIL import ImageChops  # noqa: PLC0415
    want, got = want.convert("RGB"), got.convert("RGB")
    if want.size != got.size:
        return {"ok": False, "size": [want.size, got.size]}
    diff = ImageChops.difference(want, got)
    r, g, b = diff.split()
    most = ImageChops.lighter(ImageChops.lighter(r, g), b).histogram()
    n = want.size[0] * want.size[1]
    changed = sum(most[TOL + 1:])
    mean = sum(i * c for ch in (r, g, b) for i, c in enumerate(ch.histogram())) / (n * 3)
    worst = max((i for i, c in enumerate(most) if c), default=0)
    out = {"size": list(want.size), "changed": changed, "share": round(changed / n, 6), "mean": round(mean, 4), "worst": worst}
    out["ok"] = changed / n <= SHARE and mean <= MEAN
    return out


def gpu_driver(browser) -> str:
    """The GPU driver's version as the browser reports it (CDP SystemInfo; the first device is the one in
    use), '' where it can't say."""
    try:
        cdp = browser.new_browser_cdp_session()
        try:
            devices = cdp.send("SystemInfo.getInfo")["gpu"]["devices"]
        finally:
            cdp.detach()
    except Exception:  # noqa: BLE001 — not Chromium, or no such domain: the key just goes without it
        return ""
    return next((d["driverVersion"] for d in devices if d.get("driverVersion")), "")


def renderer_key(pg, browser) -> dict:
    """What drew the view: {renderer (UNMASKED_RENDERER_WEBGL), browser (chrome | edge), version (the
    browser's, in full), driver (the GPU driver's)}."""
    key = G.state(pg, "const gl = s._state().gl, e = gl.getExtension('WEBGL_debug_renderer_info'), ua = navigator.userAgent;"
                      " return { renderer: e ? gl.getParameter(e.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),"
                      " browser: ua.includes('Edg/') ? 'edge' : 'chrome' };")
    return {**key, "version": browser.version, "driver": gpu_driver(browser)}


def shoot(browser, base: str, view: str) -> tuple[bytes, dict, list[str]]:
    """One view's picture. → (PNG bytes, what drew it (renderer_key), page errors). Raises
    G.Unavailable on a machine that can't draw it on High."""
    query, motion, press, _ = VIEWS[view]
    pg, errors = G.open_3d(browser, base, query, viewport=VIEWPORT, reduced_motion=motion)
    try:
        G.ready_3d(pg, want="high")
        G.quiet(pg)
        G.hook(pg)
        G.settle(pg)
        if press:
            assert pg.evaluate(press), f"{view}: nothing to press"
            G.settle(pg)
        return G.grab(pg), renderer_key(pg, browser), errors
    finally:
        pg.context.close()


def folder(key: dict) -> Path:
    """This renderer's reference pictures: tests/golden/gfx/<browser>-<renderer>/."""
    return GOLDEN / slug(key["renderer"], key["browser"])


def main(argv: list[str]) -> int:
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    views = argv or list(VIEWS)
    unknown = [v for v in views if v not in VIEWS]
    if unknown:
        print(f"no such view: {unknown}; views: {list(VIEWS)}")
        return 2
    base, stop = G.serve()
    try:
        with sync_playwright() as p:
            browser = G.launch(p)
            try:
                made, key = [], None
                for view in views:
                    png, key, errors = shoot(browser, base, view)
                    if errors:
                        print(f"{view}: page errors {errors[:3]}")
                        return 1
                    out = folder(key)
                    out.mkdir(parents=True, exist_ok=True)
                    (out / f"{view}.png").write_bytes(png)
                    made.append(view)
                    print(f"{view}: {(out / (view + '.png')).relative_to(G.ROOT)} ({len(png) // 1024} KB)")
                meta_file = folder(key) / "meta.json"
                meta = json.loads(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}
                commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=G.ROOT, capture_output=True, text=True).stdout.strip()
                meta.update({**key, "viewport": list(VIEWPORT), "margin": {"tol": TOL, "share": SHARE, "mean": MEAN}})
                today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                meta.setdefault("views", {}).update({v: {"made": today, "commit": commit, "shows": VIEWS[v][3]} for v in made})
                meta_file.write_text(json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            finally:
                browser.close()
    except G.Unavailable as e:
        print(f"can't make them here: {e}")
        return 1
    finally:
        stop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
