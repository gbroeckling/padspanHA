// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Wall screens, in one place for both pages (panel.js and the sidebar Atlas,
// lights_panel.js): what counts as a wall screen, what a wall does when the
// backend is a newer build, and wall mode itself (?kiosk=1) once a page has
// decided it is a wall. They were two copies, held equal by a test; one copy
// now, so the panel's Overview can take the Atlas's wall mode as it is.
//
// No imports: both pages load this file without a fallback (the build check
// and the screen's report need it), so nothing it needs may fail to load. Wall
// mode's numbers (views/wall_scale.js, optional) come in from the page.

// ── What kind of screen this is ─────────────────────────────────────────────

// What to do when the backend isn't the build this page loaded. An open
// page keeps running the JS it loaded, so a wall screen left on through an
// update ran the old UI against the new backend until someone reloaded it
// (the Atlas had no build check at all until 2026-10-19). Build ids are
// YYYYMMDDTHHMMSSZ, so they compare as times. A newer backend is an update:
// a wall screen reloads itself, once per build (a reload that didn't help
// must not loop). An older one is a page newer than the running backend:
// files updated, HA not restarted yet (or a downgrade).
export function staleBuildAction(pageBuild, backendBuild, kiosk, reloadedFor){
  if(!pageBuild || !backendBuild || pageBuild === backendBuild) return null;
  const newer = backendBuild > pageBuild;
  return { newer, reload: newer && !!kiosk && reloadedFor !== backendBuild };
}
// A wall screen: ?kiosk=1, or a window that fills the screen (Chrome
// --kiosk, a full-screen tablet), which nobody is there to press Reload on.
// The same test trial_offer.js newTabOk makes, the other way round.
export function wallScreen(kiosk, win = globalThis){
  if(kiosk) return true;
  try {
    const s = win.screen;
    return !!(s && win.innerWidth >= s.width - 1 && win.innerHeight >= s.height - 1);
  } catch(e) { return false; }
}
// The last time anybody touched this screen. A full-screen window may be a
// tablet somebody is using (or a desktop at F11), so it reloads itself only
// after two minutes with nobody at it; ?kiosk=1 reloads straight away.
let _lastInputAt = Date.now();
for (const ev of ["pointerdown", "keydown", "wheel", "touchstart"]) {
  try { globalThis.addEventListener(ev, () => { _lastInputAt = Date.now(); }, { capture: true, passive: true }); } catch(e) {}
}
export function untouchedFor(ms){
  return Date.now() - _lastInputAt >= ms;
}
// What kind of screen this is, for the opt-in report (wall_screen:*): does
// the full-screen rule above find real wall screens, or desktops at F11?
export function screenKind(kiosk, win = globalThis){
  if(kiosk) return "kiosk";
  if(!wallScreen(false, win)) return "windowed";
  return untouchedFor(120000) ? "fullscreen_idle" : "fullscreen_used";
}
// How a self-reload went, for the opt-in report (wall_reload:*). The page
// that reloaded wrote "<panel>:<kiosk|fullscreen>" beside padspan_reloaded_for;
// the page that comes back is the build it went for, or still the old one.
export function reloadOutcome(panel, pageBuild, reloadedFor, how){
  if(!how || !reloadedFor || !how.startsWith(panel + ":")) return null;
  if(reloadedFor === pageBuild) return how.slice(panel.length + 1);
  return reloadedFor > pageBuild ? "stuck" : null;
}

// ── Wall mode ───────────────────────────────────────────────────────────────

/** Wall mode on `host`, the page's custom element. The page decides whether
 *  it is a wall (its link, tier and layout), sets data-wall on itself and
 *  keeps the CSS keyed on it; this does the rest: the --wall-ui, --wall-px and
 *  --wall-ctl scales on the host, the turn (data-wall-rotate), the controls'
 *  30 s fade (data-wall-active), Wake Lock, night dimming (Fully Kiosk's with
 *  it), the burn-in shift and showing each floor in turn.
 *
 *  opts:
 *    walls     views/wall_scale.js
 *    params()  the wall's settings and its link's, as the page's tier allows them
 *    hass()    Home Assistant's object (the sun, for night dimming)
 *    faded     the selector of the controls that fade while nobody is at the wall
 *    view()    the map's view ({wallStops, focusIdx}); render() draws it again
 *
 *  -> { on(), off(), night(), shift(), cycle(), disconnect(), ui, px, fit, awake } */
export function createWallMode(host, opts){
  const WALLS = opts.walls;
  // The scale the wall runs at (--wall-ui), how much bigger the drawing is
  // than on 1080p (--wall-px), and whether it was sized for the room or the screen.
  let ui, px, fit;
  let wakeFn = null, tapFn = null, tapAt = 0, idleTimer = null, resizeFn = null;
  let wakeLock = null, wakeVis = null;
  let shiftTimer = null, cycleTimer = null, cycleS;
  let fullyDay = null, fullyAt = null, motionHook;

  const size = ()=>{
    const p = opts.params();
    // A screen hung on its side whose TV can't turn its picture
    // (?wall_rotate=90|270): the page turns itself, and is sized for the
    // picture as it hangs (width and height swapped).
    const rot = p.rotate || 0;
    if(rot) host.setAttribute("data-wall-rotate", String(rot)); else host.removeAttribute("data-wall-rotate");
    const W = rot ? window.innerHeight : window.innerWidth, H = rot ? window.innerWidth : window.innerHeight;
    const s = WALLS.wallScale(W, H, { ...p, dpr: window.devicePixelRatio || 1 });
    host.style.setProperty("--wall-ui", String(s));
    // How much bigger the drawing itself is than on 1080p, either way up: the rain goes with it.
    px = Math.max(1, WALLS.screenRatio ? WALLS.screenRatio(W, H) : Math.min(W / 1920, H / 1080));
    host.style.setProperty("--wall-px", String(Math.round(px * 100) / 100));
    // The buttons stop at finger size (wall_scale.js controlScale).
    host.style.setProperty("--wall-ctl", String(WALLS.controlScale(s, p.inches, W, H, window.devicePixelRatio || 1)));
    ui = s;
    fit = p.inches > 0 ? "room" : "auto";
  };

  // The page has just set data-wall: size it, and everything a wall does.
  function on(){
    size();
    night();
    shift();
    cycle();
    // Someone at the wall: its floating controls show for 30 s after the
    // last touch, mouse move or key, then fade (the page's CSS).
    if(!wakeFn){
      // Only a real touch, mouse or key counts: the panel's keep-alive (panel.js _startKeepAlive) dispatches
      // synthetic pointer events every 30 s to keep Home Assistant's idle overlay away, and they kept the
      // Overview's wall awake for good (2026-12-13). Called with no event, it is the wall coming on.
      const wake = (e)=>{
        if(e && e.isTrusted === false) return;
        host.setAttribute("data-wall-active", "");
        clearTimeout(idleTimer);
        idleTimer = setTimeout(()=>host.removeAttribute("data-wall-active"), 30000);
      };
      wakeFn = wake;
      for(const ev of ["pointerdown", "pointermove", "keydown", "wheel"]) window.addEventListener(ev, wake, { passive: true });
      // The first touch on a faded wall brings the controls back, and where
      // it lands on one of them (hidden, so it would reach whatever is under
      // it: a light, the 3D house) it does nothing else. Anywhere else (the
      // rail, a light, the map, all still showing) it works as a tap. A mouse
      // has already woken it by moving.
      const onFaded = (x, y)=>[...(host.shadowRoot ? host.shadowRoot.querySelectorAll(opts.faded) : [])].some(el=>{
        const r = el.getBoundingClientRect();
        return r.width > 0 && x >= r.left - 8 && x <= r.right + 8 && y >= r.top - 8 && y <= r.bottom + 8;
      });
      tapFn = (e)=>{
        if(e.type === "pointerdown"){
          if(host.hasAttribute("data-wall-active")) return;
          wake();
          if(!onFaded(e.clientX, e.clientY)) return;
          e.stopPropagation(); e.preventDefault();
          tapAt = Date.now();
        } else if(Date.now() - (tapAt || 0) < 800){
          e.stopPropagation(); e.preventDefault();
        }
      };
      window.addEventListener("pointerdown", tapFn, true);
      window.addEventListener("click", tapFn, true);
      wake();
    }
    if(!resizeFn){ resizeFn = size; window.addEventListener("resize", size); }
    // Keep the screen on (Wake Lock): a wall nobody touches must not go to
    // sleep. Only on HTTPS or localhost; elsewhere the browser's own setting
    // decides, as before. Asked again when the page is shown again.
    const ask = ()=>{
      if(!navigator.wakeLock || document.visibilityState !== "visible" || (wakeLock && !wakeLock.released)) return;
      navigator.wakeLock.request("screen").then(l=>{ wakeLock = l; }).catch(()=>{});
    };
    ask();
    if(!wakeVis){ wakeVis = ask; document.addEventListener("visibilitychange", ask); }
  }

  // Night dimming on a wall: after sunset the whole picture is that much
  // darker (an overlay: cheaper than a filter over a 3D view). Asked at every
  // build, so it follows the sun with the poll.
  function night(){
    const r = host.shadowRoot;
    if(!r) return;
    const p = host.hasAttribute("data-wall") ? opts.params() : null;
    const dim = p ? p.dim : 0;
    const isNight = opts.hass()?.states?.["sun.sun"]?.state === "below_horizon";
    // While the dim is on, and only where the wall asks for it (wall_night_low_fps, off unless set): the 3D
    // view's moving things (rain, fans, pulses) draw about 10 times a second (live_aboard.js reads this).
    if(p && p.lowFps && dim > 0 && isNight) host.setAttribute("data-wall-low-fps", ""); else host.removeAttribute("data-wall-low-fps");
    let d = r.querySelector("#wallDim");
    // Inside Fully Kiosk, with "Use Fully Kiosk" on: the screen itself is
    // turned down (its backlight, darker than any overlay), and its motion
    // detection turns a sleeping screen back on.
    const fully = p && p.fully ? fullyOf() : null;
    fullyMotion(fully);
    if(fully){
      if(d) d.remove();
      try {
        if(dim > 0 && isNight){
          if(fullyDay == null) fullyDay = Number(fully.getScreenBrightness());
          const want = WALLS.fullyBrightness(fullyDay, dim);
          if(want !== fullyAt){ fully.setScreenBrightness(want); fullyAt = want; }
        } else fullyRestore();
      } catch(_) {}
      return;
    }
    fullyRestore();
    if(!(dim > 0 && isNight)){ if(d) d.remove(); return; }
    if(!d){
      d = document.createElement("div"); d.id = "wallDim";
      d.style.cssText = "position:fixed;left:0;top:0;right:0;bottom:0;background:#000;pointer-events:none;z-index:2147483000;transition:opacity 4s";
      r.appendChild(d);
    }
    d.style.opacity = String(dim);
  }
  // Fully Kiosk Browser's JavaScript interface, when this page runs in it
  // (and its "Enable JavaScript Interface" is on); null anywhere else.
  function fullyOf(){
    const f = typeof window !== "undefined" ? window.fully : null;
    return f && typeof f.setScreenBrightness === "function" && typeof f.getScreenBrightness === "function" ? f : null;
  }
  // The day's brightness back, after a night turned Fully's screen down.
  function fullyRestore(){
    if(fullyDay == null) return;
    const f = fullyOf();
    try { if(f) f.setScreenBrightness(fullyDay > 0 ? Math.round(fullyDay) : -1); } catch(_) {}
    fullyDay = null; fullyAt = null;
  }
  // Fully's motion detection (its camera; on in Fully's own settings): motion
  // in front of a wall whose screen is off turns it back on. Fully keeps a
  // binding for the page's life, so it is made once and asks this hook.
  function fullyMotion(fully){
    if(!fully || typeof fully.bind !== "function"){
      if(window.__padspanWallMotion === motionHook) window.__padspanWallMotion = null;
      return;
    }
    if(!motionHook){
      motionHook = ()=>{
        const f = fullyOf();
        try { if(f && typeof f.getScreenOn === "function" && !f.getScreenOn()) f.turnScreenOn(); } catch(_) {}
      };
    }
    window.__padspanWallMotion = motionHook;
    if(!window.__padspanWallMotionBound){
      try { fully.bind("onMotion", "window.__padspanWallMotion && window.__padspanWallMotion()"); window.__padspanWallMotionBound = true; } catch(_) {}
    }
  }

  // A wall nobody is touching can show its floors in turn, every
  // wall_floor_cycle_s seconds (off unless set): All, then each floor
  // (lights_map.js view.wallStops). It waits while someone uses the wall
  // (its controls are showing) and while the page is hidden.
  function cycle(){
    const s = host.hasAttribute("data-wall") ? opts.params().cycle : 0;
    if(s === cycleS) return;
    if(cycleTimer){ clearInterval(cycleTimer); cycleTimer = null; }
    cycleS = s;
    if(!s) return;
    cycleTimer = setInterval(()=>{
      if(host.hasAttribute("data-wall-active") || document.visibilityState === "hidden") return;
      const view = opts.view();
      const next = WALLS.nextFloorStop(view.wallStops, view.focusIdx);
      if(next == null || next === view.focusIdx) return;
      view.focusIdx = next;
      opts.render();
    }, s * 1000);
  }

  // Against burn-in on an OLED wall: the picture moves a couple of pixels
  // round a small square, one step every three minutes, so no edge stays lit
  // on the same pixels for hours. Off unless asked for.
  function shift(){
    const on = host.hasAttribute("data-wall") && opts.params().shift;
    // Everything the page draws: #content, and Live Aboard's full screen,
    // which moves its view out to the top of the page (paintCover). The
    // `translate` property, not transform: it adds to theirs. Never the card layer (lights_panel.js [data-ps-cards]):
    // moved, it would hold its cards' fixed boxes to its own empty one.
    const moveAll = (x, y)=>{
      for(const el of (host.shadowRoot ? host.shadowRoot.children : [])){
        if(el.tagName !== "STYLE" && el.id !== "wallDim" && !(el.hasAttribute && el.hasAttribute("data-ps-cards"))) el.style.translate = x || y ? `${x}px ${y}px` : "";
      }
    };
    if(!on){
      if(shiftTimer){ clearInterval(shiftTimer); shiftTimer = null; moveAll(0, 0); }
      return;
    }
    if(shiftTimer) return;
    const orbit = [[0,0],[2,0],[2,2],[0,2],[-2,2],[-2,0],[-2,-2],[0,-2],[2,-2]];
    let i = 0;
    shiftTimer = setInterval(()=>{
      i = (i + 1) % orbit.length;
      moveAll(orbit[i][0], orbit[i][1]);
    }, 180000);
  }

  // What a wall set up on the window and the host, undone.
  function off(){
    if(resizeFn){ window.removeEventListener("resize", resizeFn); resizeFn = null; }
    if(wakeFn){
      for(const ev of ["pointerdown", "pointermove", "keydown", "wheel"]) window.removeEventListener(ev, wakeFn);
      window.removeEventListener("pointerdown", tapFn, true);
      window.removeEventListener("click", tapFn, true);
      wakeFn = null; tapFn = null; clearTimeout(idleTimer);
    }
    if(wakeVis){ document.removeEventListener("visibilitychange", wakeVis); wakeVis = null; }
    if(wakeLock){ try { wakeLock.release(); } catch(_) {} wakeLock = null; }
    host.style.removeProperty("--wall-ui");
    host.style.removeProperty("--wall-ctl");
    host.style.removeProperty("--wall-px");
    host.removeAttribute("data-wall-active");
    ui = 1;
  }

  // The page has left the document: its timers, Fully's screen and motion
  // hook, then everything off() undoes.
  function disconnect(){
    if(shiftTimer){ clearInterval(shiftTimer); shiftTimer = null; }
    if(cycleTimer){ clearInterval(cycleTimer); cycleTimer = null; cycleS = 0; }
    fullyRestore();
    if(window.__padspanWallMotion === motionHook) window.__padspanWallMotion = null;
    off();
  }

  return {
    on, off, night, shift, cycle, disconnect,
    get ui(){ return ui; },
    get px(){ return px; },
    get fit(){ return fit; },
    // Whether Wake Lock is keeping the screen on (it needs HTTPS or localhost).
    get awake(){ return !!(wakeLock && !wakeLock.released); },
  };
}
