"""The graphics checks' browser, pages and probes (graphics review, stage 0, 2026-12-05).

The six checks the review asks for before any graphics change (tests/test_gfx_*.py) drive a real
browser through this module, and gfx_shots.py makes the reference pictures with it. Fictional houses
only: the harness's fixture house (tools/demo/fixture.js, through index.html) and the public demo's
estate (tools/demo, the real panel over a fake Home Assistant). Nothing here reaches a real house.

  * serve(): the repository (or a built demo, build_demo()) on a free 127.0.0.1 port, in a thread.
  * launch(): Chrome on the machine's own GPU (PADSPAN_HARNESS_BROWSER picks another channel). The
    harness's other checks use Edge with SwiftShader on Windows (browser.py); there the fixture house
    only just makes Low and never High, and the shadows and reference pictures need High. A machine
    whose GPU cannot draw High skips those checks and says so.
  * open_3d() / ready_3d(): the harness page and Live Aboard drawing; Unavailable(reason) when this
    machine can't (no WebGL, a GPU too slow), AssertionError when the view itself fails.
  * hook(): the view's renderer, scene and camera, caught from three.js's own Object3D.onBeforeRender
    (the module instance the view loaded), and its render wrapped so a check can take the next frame
    as drawn (grab) or that frame next to the same frame with the shadows drawn again (shadow_pair),
    and hold the shadow map as it is (freeze).
  * poll() / quiet(): the sidebar's poll with states changed (index.html __poll); the house at rest
    (no fan, motion long ago, no alarm), so nothing moves and pictures repeat.
  * two_pass(), census(), lose_context() / restore_context(): what the scene holds.
  * open_demo() / nav(), busy_ms_per_s(), endless_animations(), RAF / raf_per_s(), LISTENERS /
    listeners(), trace_animations(), cpu_ms(): the speed check's pages and measures.

Playwright for Python is needed (pip install playwright). The suite's CI does not install it, so the
browser checks skip there.
"""

from __future__ import annotations

import base64
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PAGE = "tools/live_aboard_harness/index.html"
THREE = "../../custom_components/padspan_ha/www/padspan-ha/vendor/three/three.module.min.js"
# Live Aboard's slot, as the harness's other checks reach it (browser.py SLOT).
SLOT = ("const LA = await import('../../custom_components/padspan_ha/www/padspan-ha/views/live_aboard.js');"
        " const s = LA.liveAboardSlot('atlas');")


class Unavailable(Exception):
    """This machine can't run the check (no browser, no WebGL, a GPU too slow for High): a skip, with why."""


# ── serving ───────────────────────────────────────────────────────────────────

class _Quiet(http.server.SimpleHTTPRequestHandler):
    """serve.py's handler: /favicon.ico is 204, so the only 404s are real; nothing logged. HTTP/1.1, so a
    page's ~60 modules share a few kept-alive connections (one connection each ran Windows out of socket
    buffers, net::ERR_NO_BUFFER_SPACE, with several browsers at once)."""

    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, *args):
        pass


def serve(directory: Path = ROOT):
    """Serve `directory` on a free port. → (base URL ending in /, stop())."""
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(directory)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def stop():
        httpd.shutdown()
        httpd.server_close()
    return f"http://127.0.0.1:{httpd.server_address[1]}/", stop


def build_demo() -> tuple[Path, callable]:
    """The public demo built from this checkout into a temporary folder. → (folder, remove())."""
    sys.path.insert(0, str(ROOT / "tools" / "demo"))
    from build import build  # noqa: PLC0415  (tools/demo/build.py)
    tmp = Path(tempfile.mkdtemp(prefix="padspan-gfx-demo-"))
    return build(tmp / "dist"), lambda: shutil.rmtree(tmp, ignore_errors=True)


# ── the browser ───────────────────────────────────────────────────────────────

def start():
    """Playwright started. → its handle (stop() it). The checks call this, not Playwright itself, so the
    suite imports Playwright only through tools/ (as the harness's pw_*.py do) and skips without it."""
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    return sync_playwright().start()


def launch(p):
    """Chrome (else Edge) on this machine's GPU, headless. Raises Unavailable when neither starts."""
    want = os.environ.get("PADSPAN_HARNESS_BROWSER", "").strip()
    tried = []
    for ch in ([want] if want else ["chrome", "msedge"]):
        try:
            return p.chromium.launch(channel=None if ch == "chromium" else ch, headless=True, args=["--ignore-gpu-blocklist"])
        except Exception as e:  # noqa: BLE001 — not installed, or won't start here
            tried.append(f"{ch}: {str(e).splitlines()[0][:120]}")
    raise Unavailable("no browser for the graphics checks (" + "; ".join(tried) + ")")


# ── the 3D view ───────────────────────────────────────────────────────────────

def open_3d(browser, base: str, query: str, viewport=(960, 640), reduced_motion: str = "no-preference", init: str | None = None):
    """A new page on the harness with `query` (index.html's options), `init` run before the page's own
    scripts (RAF, LISTENERS). → (page, errors list)."""
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, device_scale_factor=1,
                              locale="en-US", reduced_motion=reduced_motion)
    if init:
        ctx.add_init_script(script=init)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    pg.on("console", lambda m: errors.append(m.type + ": " + m.text[:300])
          if m.type == "error" or "WebGLProgram" in m.text or "Shader Error" in m.text else None)
    pg.goto(base + PAGE + "?" + query)
    return pg, errors


def state(pg, js: str = "return s._state();"):
    """Run `js` with the slot `s` in scope; its return value."""
    return pg.evaluate(f"async () => {{ {SLOT} {js} }}")


# Failures that say "this machine", not "this code": the checks skip on them.
MACHINE = ("slow_gpu", "no_webgl")


def ready_3d(pg, timeout: float = 30.0, want: str | None = None) -> dict:
    """Wait for the 3D view to draw with its quality decided. want="high": High, else Unavailable.
    A GPU too slow or no WebGL is Unavailable (a skip); any other failure is the code's (AssertionError)."""
    deadline = time.monotonic() + timeout
    st: dict = {}
    while time.monotonic() < deadline:
        try:
            st = state(pg, "const t = s._state(); return {failed: t.failed || null, profile: t.profile || null, "
                           "measuring: !!t.measuring, frames: t.frames || 0, measured: t.measured};")
        except Exception:  # noqa: BLE001 — the page is still loading its modules
            st = {}
        if st.get("failed") in MACHINE:
            raise Unavailable(f"Live Aboard didn't start on this machine: {st['failed']} (measured {st.get('measured')})")
        if st.get("failed"):
            raise AssertionError(f"Live Aboard failed: {st['failed']}")
        if st.get("profile") and not st.get("measuring") and st.get("frames", 0) > 0:
            if want and st["profile"] != want:
                raise Unavailable(f"this GPU draws {st['profile']}, not {want} (measured {st.get('measured')})")
            return st
        time.sleep(0.2)
    raise Unavailable(f"no 3D view after {timeout:.0f} s ({st or 'no state'})")


# Catch the renderer, scene and camera the view draws with, and wrap its render once:
# window.__gfx.want = {kind, res} makes the next frame answer res with what it drew. G.freeze(on) holds
# the shadow map as it is (autoUpdate and needsUpdate both ignored) until G.freeze(false); a shadow
# pair still draws its second frame with the shadows redrawn.
HOOK = f"""async () => {{
  const T = await import('{THREE}');
  const G = window.__gfx || (window.__gfx = {{}});
  G.R = null;
  const P = T.Object3D.prototype, o = P.onBeforeRender;
  P.onBeforeRender = function (r, sc, cam) {{ G.R = r; G.S = sc; G.C = cam; P.onBeforeRender = o; }};
  {SLOT}
  const c = s._state().cam;
  for (let i = 0; i < 40 && !G.R; i++) {{ s._look(c.theta, c.phi, c.target, c.radius); await new Promise(r => setTimeout(r, 50)); }}
  if (!G.R) {{ P.onBeforeRender = o; return 'nothing drawn'; }}
  if (G.R.getContext() !== s._state().gl) return 'another renderer';
  if (!G.R.__gfxWrapped) {{
    const R = G.R, r0 = R.render, sm = R.shadowMap;
    const read = (gl) => {{ const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight, px = new Uint8Array(w * h * 4);
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px); return {{ w, h, px }}; }};
    const diff = (a, b, tol) => {{ let n = 0, sum = 0;
      for (let i = 0; i < a.px.length; i += 4) {{ let m = 0; for (let k = 0; k < 3; k++) {{ const d = Math.abs(a.px[i + k] - b.px[i + k]); sum += d; if (d > m) m = d; }} if (m > tol) n++; }}
      return {{ w: a.w, h: a.h, over: n, share: n / (a.w * a.h), mean: sum / (a.w * a.h * 3) }}; }};
    G.freeze = (on) => {{
      if (on && !G.frozen) {{
        let au = sm.autoUpdate, nu = sm.needsUpdate;
        Object.defineProperty(sm, 'autoUpdate', {{ configurable: true, get: () => (G.frozen ? false : au), set: (v) => {{ au = v; }} }});
        Object.defineProperty(sm, 'needsUpdate', {{ configurable: true, get: () => (G.frozen ? !!G.force : nu), set: (v) => {{ if (!G.frozen || G.force) nu = v; }} }});
        G.frozen = true;
      }} else if (!on && G.frozen) {{
        G.frozen = false;
        const au = sm.autoUpdate; delete sm.autoUpdate; delete sm.needsUpdate;
        sm.autoUpdate = au; sm.needsUpdate = true;     // what the view asked for while held is lost: drawn again once
      }}
      return !!G.frozen;
    }};
    R.render = function (sc, cam) {{
      r0.call(this, sc, cam);
      const w = G.want;
      if (!w || sc !== G.S) return;
      G.want = null;
      const gl = this.getContext();
      if (w.kind === 'png') {{ w.res(this.domElement.toDataURL('image/png')); return; }}
      // The frame as drawn, then the same frame with the shadow map drawn again: equal unless a shadow was stale.
      const a = read(gl);
      G.force = true; sm.needsUpdate = true; r0.call(this, sc, cam); G.force = false;
      const b = read(gl);
      w.res(diff(a, b, w.tol));
    }};
    R.__gfxWrapped = true;
  }}
  return 'ok';
}}"""

# The next frame, drawn through the view's own frame() (a camera "move" to where it is).
_NEXT = f"""async (want) => {{ {SLOT}
  const G = window.__gfx; if (!G || !G.R) return null;
  const got = new Promise(res => {{ G.want = {{ ...want, res }}; }});
  const c = s._state().cam; s._look(c.theta, c.phi, c.target, c.radius);
  return await Promise.race([got, new Promise(r => setTimeout(() => r(null), 5000))]);
}}"""


def hook(pg) -> None:
    """(Again) catch the view's renderer and scene; after a rebuild or a new renderer, call it again."""
    got = pg.evaluate(HOOK)
    if got != "ok":
        raise AssertionError(f"couldn't reach the view's renderer: {got}")


def grab(pg) -> bytes:
    """The next frame the view draws, as PNG bytes (the canvas alone: no labels in the page over it)."""
    url = pg.evaluate(_NEXT, {"kind": "png"})
    if not url:
        raise AssertionError("the view drew no frame to grab")
    return base64.b64decode(url.split(",", 1)[1])


def shadow_pair(pg, tol: int = 8) -> dict:
    """The next frame as the view draws it, against the same frame with the shadow map drawn again.
    → {w, h, over (pixels apart by more than tol in a channel), share, mean}: 0 over unless a shadow was stale."""
    out = pg.evaluate(_NEXT, {"kind": "shadow", "tol": tol})
    if not out:
        raise AssertionError("the view drew no frame to compare")
    return out


def freeze(pg, on: bool) -> None:
    """Hold the shadow map as it is (on), or let the view draw it again (off; redrawn once then)."""
    pg.evaluate("(on) => window.__gfx.freeze(on)", on)


def settle(pg, timeout: float = 15.0, quiet_ms: int = 800) -> dict:
    """Wait until no flight, nothing moving by itself and no frame for quiet_ms. → its state."""
    deadline = time.monotonic() + timeout
    last, since = None, time.monotonic()
    st = {}
    while time.monotonic() < deadline:
        st = state(pg, "const t = s._state(); return {frames: t.frames, flying: t.screen.flying, liveMs: t.liveMs, failed: t.failed || null};")
        if st["failed"]:
            raise AssertionError(f"Live Aboard failed: {st['failed']}")
        if st["frames"] != last or st["flying"]:
            last, since = st["frames"], time.monotonic()
        elif time.monotonic() - since >= quiet_ms / 1000 and not st["liveMs"]:
            return st
        time.sleep(0.1)
    raise AssertionError(f"the view never came to rest in {timeout:.0f} s: {st}")


def _ago(minutes: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()


def poll(pg, changes: dict) -> None:
    """The sidebar's poll with `changes` ({entity_id: state, or None to remove}) applied (index.html __poll)."""
    pg.evaluate("(ch) => window.__poll(ch)", changes)


def quiet(pg) -> None:
    """The house at rest, then a poll: every fan off, every motion sensor and alarm (smoke, gas, leak) clear
    for two days, so no ring, ripple, pulse or recency colour moves and a picture repeats whenever taken."""
    pg.evaluate("""(stale) => {
      const ch = {};
      for (const [eid, st] of Object.entries(window.__states)) {
        const a = st.attributes || {};
        if (eid.startsWith("fan.")) ch[eid] = { ...st, state: "off" };
        else if (eid.startsWith("binary_sensor.") && ["motion", "smoke", "gas", "carbon_monoxide", "moisture"].includes(a.device_class))
          ch[eid] = { ...st, state: "off", last_changed: stale, last_updated: stale, last_reported: stale };
      }
      window.__poll(ch);
    }""", _ago(2 * 24 * 60))


# ── what the scene holds ──────────────────────────────────────────────────────

# Materials three.js draws twice (transparent, DoubleSide, not forceSinglePass: r170 draws the back faces,
# then the front ones, and rebuilds the material's parameters twice a frame), one entry per material,
# keyed by what tells them apart in the code; and the same trick done by hand (one geometry drawn by two
# transparent meshes, BackSide and FrontSide).
TWO_PASS = """() => { const S = window.__gfx.S, out = {}, seen = new Set(), sides = new Map();
  S.traverse(o => {
    if (!(o.isMesh || o.isPoints || o.isLine || o.isSprite)) return;
    for (const m of [].concat(o.material || [])) {
      if (m.transparent && o.geometry && (m.side === 0 || m.side === 1)) { const k = sides.get(o.geometry) || new Set(); k.add(m.side); sides.set(o.geometry, k); }
      if (!(m.transparent && m.side === 2 && !m.forceSinglePass) || seen.has(m)) continue;
      seen.add(m);
      const k = [m.type, m.blending === 2 ? 'additive' : 'normal', m.map ? 'map' : 'nomap', m.vertexColors ? 'vc' : 'novc',
                 m.polygonOffset ? 'po' + m.polygonOffsetFactor + ',' + m.polygonOffsetUnits : 'nopo',
                 o.isInstancedMesh ? 'InstancedMesh' : o.type, o.geometry ? o.geometry.type : '-'].join(' ');
      out[k] = (out[k] || 0) + 1;
    }
  });
  let byHand = 0; for (const k of sides.values()) if (k.size === 2) byHand++;
  return { materials: out, byHand };
}"""


def two_pass(pg) -> dict:
    """{materials: {descriptor: count}, byHand: n} for the scene the view draws now."""
    return pg.evaluate(TWO_PASS)


# What must come back after a lost context: the drawn things by kind, the lights, the names and the
# fixtures as the view counts them, and the draws of a frame.
CENSUS = f"""async () => {{ {SLOT}
  const G = window.__gfx, S = G.S, t = s._state(), n = {{ meshes: 0, instanced: 0, instances: 0, sprites: 0, points: 0, lines: 0 }}, lights = {{}};
  S.traverseVisible(o => {{
    if (o.isInstancedMesh) {{ n.instanced++; n.instances += o.count; }} else if (o.isMesh) n.meshes++;
    if (o.isSprite) n.sprites++; if (o.isPoints) n.points++; if (o.isLine) n.lines++;
    if (o.isLight) lights[o.type] = (lights[o.type] || 0) + (o.intensity > 0 ? 1 : 0);
  }});
  return {{ ...n, lights, fixtures: t.lights, walls: t.walls, floors: t.floors, names: t.names.filter(x => x.shown).length,
           chips: t.chips.length, lamps: t.lamps.length, profile: t.profile, calls: G.R.info.render.calls }};
}}"""


def census(pg) -> dict:
    return pg.evaluate(CENSUS)


def lose_context(pg) -> bool:
    """WEBGL_lose_context.loseContext() on the view's own context; the extension is kept for restore_context."""
    return state(pg, "const gl = s._state().gl; window.__gfxLose = gl && gl.getExtension('WEBGL_lose_context');"
                     " if (!window.__gfxLose) return false; window.__gfxLose.loseContext(); return true;")


def restore_context(pg) -> str:
    """WEBGL_lose_context.restoreContext() through the extension lose_context used."""
    return pg.evaluate("() => { try { window.__gfxLose.restoreContext(); return 'ok'; } catch (e) { return String(e); } }")


# ── the panel's pages (the public demo: the real panel over a fake Home Assistant, a fictional house) ──

def open_demo(browser, base: str, query: str, viewport=(1600, 900), reduced_motion: str = "no-preference", init: str | None = None):
    """A new page on the built demo (`?page=panel&view=overview`, `?page=atlas` ...), ready. → (page, errors)."""
    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, locale="en-US", reduced_motion=reduced_motion)
    if init:
        ctx.add_init_script(script=init)
    pg = ctx.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda e: errors.append("pageerror " + str(e)[:300]))
    pg.goto(base + "index.html?" + query)
    pg.wait_for_selector("html[data-demo-ready]", timeout=30000)
    return pg, errors


def nav(pg, label: str) -> None:
    """Press the panel's menu entry `label` (Overview, Live Tracker, Training ...)."""
    ok = pg.evaluate("""(n) => { const b = [...window.__demo.app.shadowRoot.querySelectorAll('button')].find(b => b.textContent.trim() === n);
      if (b) b.click(); return !!b; }""", label)
    if not ok:
        raise AssertionError(f"no menu entry {label!r}")


def busy_ms_per_s(pg, seconds: float = 3.0, windows: int = 3) -> float:
    """Main-thread busy time (Chrome's TaskDuration), in ms per second: the quietest of `windows` windows,
    so another program's burst on a shared machine doesn't count against the page."""
    cdp = pg.context.new_cdp_session(pg)
    cdp.send("Performance.enable")

    def metrics():
        return {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
    best = None
    for _ in range(windows):
        a = metrics()
        pg.wait_for_timeout(int(seconds * 1000))
        b = metrics()
        v = (b["TaskDuration"] - a["TaskDuration"]) / (b["Timestamp"] - a["Timestamp"]) * 1000
        best = v if best is None else min(best, v)
    cdp.detach()
    return round(best, 1)


# Endless animations running in the page now, its shadow roots included: SMIL loops
# (repeatCount="indefinite") in a drawn, unpaused SVG, and CSS or Web animations with infinite iterations.
ENDLESS = """() => {
  const roots = [document], walk = (r) => { for (const e of r.querySelectorAll('*')) if (e.shadowRoot) { roots.push(e.shadowRoot); walk(e.shadowRoot); } };
  walk(document);
  const smil = {}, css = {};
  for (const r of roots) for (const a of r.querySelectorAll('animate,animateTransform,animateMotion,set')) {
    if (a.getAttribute('repeatCount') !== 'indefinite') continue;
    const svg = a.ownerSVGElement;
    if (!svg || !svg.getClientRects().length || (svg.animationsPaused && svg.animationsPaused())) continue;
    const k = a.tagName + ' ' + (a.getAttribute('attributeName') || a.getAttribute('type') || '') + ' on ' + a.parentElement.tagName;
    smil[k] = (smil[k] || 0) + 1;
  }
  for (const r of roots) for (const an of (r.getAnimations ? r.getAnimations() : [])) {
    const t = an.effect && an.effect.getComputedTiming();
    if (!t || t.iterations !== Infinity || an.playState !== 'running') continue;
    const k = an.animationName || an.id || an.constructor.name;
    css[k] = (css[k] || 0) + 1;
  }
  return { smil, css };
}"""


def endless_animations(pg) -> dict:
    return pg.evaluate(ENDLESS)


# Counts the requestAnimationFrame callbacks the page runs (an init script, so it sees them all): a loop
# drawn by script (three.js's frames, a canvas) that ENDLESS can't see. window.__gfxRaf() → the count.
RAF = """(() => { let n = 0; const raf = window.requestAnimationFrame;
  window.requestAnimationFrame = function (cb) { return raf.call(window, (t) => { n++; return cb(t); }); };
  window.__gfxRaf = () => n; })();"""


def raf_per_s(pg, seconds: float = 3.0, windows: int = 3) -> float:
    """requestAnimationFrame callbacks a second (RAF must be the page's init script): the quietest of
    `windows` windows. A page at rest runs about none; an endless loop runs one a frame (60 a second)."""
    best = None
    for _ in range(windows):
        a = pg.evaluate("() => window.__gfxRaf()")
        pg.wait_for_timeout(int(seconds * 1000))
        v = (pg.evaluate("() => window.__gfxRaf()") - a) / seconds
        best = v if best is None else min(best, v)
    return round(best, 1)


# Counts the listeners on window and document as the page adds and removes them (an init script, so it
# sees them all from the start). A listener leaves the count when it is removed, when its {signal} aborts
# and, for {once}, after it has run (as the browser drops it). window.__gfxListeners() → {total, by:
# {"window:mousemove": n, ...}}.
LISTENERS = """(() => {
  const live = new Map(), add = EventTarget.prototype.addEventListener, rem = EventTarget.prototype.removeEventListener;
  const name = (t) => (t === window ? 'window' : t === document ? 'document' : null);
  const capOf = (o) => (typeof o === 'boolean' ? o : !!(o && o.capture));
  EventTarget.prototype.addEventListener = function (type, fn, o) {
    const n = name(this), sig = o && typeof o === 'object' ? o.signal : null, r = add.call(this, type, fn, o);
    if (n && fn && !(sig && sig.aborted)) {
      const k = n + ':' + type + ':' + capOf(o), s = live.get(k) || new Set();
      if (!s.has(fn)) {
        live.set(k, s.add(fn));
        const drop = () => s.delete(fn);
        if (sig) add.call(sig, 'abort', drop, { once: true });
        // Runs after fn (added after it, same phase); the browser drops a {once} listener as it runs.
        if (o && typeof o === 'object' && o.once) add.call(this, type, drop, { once: true, capture: capOf(o), signal: sig || undefined });
      }
    }
    return r;
  };
  EventTarget.prototype.removeEventListener = function (type, fn, o) {
    const n = name(this); if (n && fn) { const s = live.get(n + ':' + type + ':' + capOf(o)); if (s) s.delete(fn); }
    return rem.call(this, type, fn, o);
  };
  window.__gfxListeners = () => { const by = {}; let total = 0;
    for (const [k, s] of live) if (s.size && !k.includes('__playwright')) { const key = k.replace(/:(true|false)$/, ''); by[key] = (by[key] || 0) + s.size; total += s.size; }
    return { total, by }; };
})();"""


def listeners(pg) -> dict:
    return pg.evaluate("() => window.__gfxListeners()")


def cpu_ms(pg, ms: int, names) -> dict:
    """The page's CPU time inside each named function (its own and its callees', counted once per sample) over
    the next `ms` milliseconds, from a sampling profile (0.1 ms). → {name: ms}. A function that never ran is 0."""
    cdp = pg.context.new_cdp_session(pg)
    try:
        cdp.send("Profiler.enable")
        cdp.send("Profiler.setSamplingInterval", {"interval": 100})
        cdp.send("Profiler.start")
        pg.wait_for_timeout(ms)
        prof = cdp.send("Profiler.stop")["profile"]
    finally:
        cdp.detach()
    nodes = {n["id"]: n for n in prof["nodes"]}
    parent = {c: n["id"] for n in prof["nodes"] for c in n.get("children", [])}
    tot = dict.fromkeys(names, 0)
    for s, d in zip(prof["samples"], prof["timeDeltas"]):
        seen, nid = set(), s
        while nid in nodes:
            f = nodes[nid]["callFrame"]["functionName"]
            if f in tot and f not in seen:
                tot[f] += d
                seen.add(f)
            nid = parent.get(nid)
    return {k: round(v / 1000, 1) for k, v in tot.items()}


def trace_animations(browser, pg, action) -> list[dict]:
    """The animations started while `action()` runs, and whether each runs on the compositor (Chrome's
    blink.animations trace: compositeFailed set means the main thread runs it). → [{name, node, composited, why}]."""
    browser.start_tracing(page=pg, categories=["blink.animations", "devtools.timeline"])
    try:
        action()
    finally:
        raw = browser.stop_tracing()
    ev = json.loads(raw)
    ev = ev["traceEvents"] if isinstance(ev, dict) else ev
    # Chrome reuses a trace id once its animation has ended (an "e" event), so each "b" starts a new
    # animation and the "n" events after it, until its "e", are that one's (keyed by id alone, a
    # button's colour transition and a later map blink were one record, failing together).
    ev = sorted((e for e in ev if e.get("name") == "Animation"), key=lambda e: e.get("ts", 0))
    out: list[dict] = []
    live: dict = {}
    for e in ev:
        key = json.dumps(e.get("id2") or e.get("id"))
        d = (e.get("args") or {}).get("data") or {}
        if e.get("ph") == "b":
            live[key] = {"name": d.get("displayName") or d.get("name"), "node": d.get("nodeName"), "composited": True, "why": []}
            out.append(live[key])
        elif key in live and d.get("compositeFailed"):
            live[key]["composited"] = False
            live[key]["why"] = d.get("unsupportedProperties") or [f"compositeFailed {d['compositeFailed']}"]
        if e.get("ph") == "e":
            live.pop(key, None)
    return [a for a in out if a["name"]]
