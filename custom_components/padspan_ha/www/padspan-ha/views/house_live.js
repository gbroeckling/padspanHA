// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Every open screen reads the house again when any device has saved it (house_rev.py).
//
// The backend's revision moves after every save of what the screens draw the house from: the 3D house, the plans and
// their scans, the placements and the floors, the rooms' outlines. Each page subscribes once (padspan_ha/house_rev,
// through push_subscription.js sharedSubscription, which subscribes again after a reconnect), and hands each push to
// sawPush. The first revision a page hears is what it opened with; once it hears another, and about 2 s have passed
// with no newer one (a scan's upload saves several times), the page is told once (a hidden page once it is shown
// again), by two window events:
//   padspan-ha-house3d-changed  the 3D file's readers read it again (live_aboard.js, atlas_aboard.js), as after
//                               Settings → Remove all furniture; an open Edit follows it as it does then
//   padspan-ha-house-changed    the panels read the model and the plans again (panel.js, lights_panel.js)
// Each reader draws again only when what it read differs from what it shows, so the screen that saved, which already
// shows it, draws nothing twice. Reading never saves, so nothing here can start another round.

export const FILE_CHANGED = "padspan-ha-house3d-changed";
export const HOUSE_CHANGED = "padspan-ha-house-changed";
// The quiet a burst of saves must end in, and the longest any change waits however the saves keep coming.
export const WAIT_MS = 2000, LONGEST_MS = 10000;

/** A revision watch: saw(rev) with each revision heard; `fire` runs once a changed revision has been followed by
 *  `wait` ms of quiet (never later than `longest` after the first change). Returns { saw, pending }. */
export function houseWatch(fire, wait = WAIT_MS, longest = LONGEST_MS){
  let seen = null, timer = null, since = 0;
  const saw = (rev) => {
    if (typeof rev !== "string" || !rev) return false;
    if (seen === null) { seen = rev; return false; }          // what the page opened with
    if (rev === seen) return false;
    seen = rev;
    const now = Date.now();
    if (!timer) since = now;
    clearTimeout(timer);
    timer = setTimeout(() => { timer = null; fire(); }, Math.max(0, Math.min(wait, since + longest - now)));
    return true;
  };
  return { saw, pending: () => timer !== null };
}

function _tell(){
  for (const name of [FILE_CHANGED, HOUSE_CHANGED]) {
    try { window.dispatchEvent(new Event(name)); } catch (_) { /* no page */ }
  }
}
// A page nobody can see (a phone's tab in the background, a screen turned off) is told when it is shown again, once
// however many saves came meanwhile: Live Aboard rebuilding in a hidden tab is work for no one.
let _held = false;
function _tellWhenShown(){
  const doc = typeof document !== "undefined" ? document : null;
  if (!doc || doc.visibilityState !== "hidden" || typeof doc.addEventListener !== "function") { _tell(); return; }
  if (_held) return;
  _held = true;
  const shown = () => {
    if (doc.visibilityState === "hidden") return;
    doc.removeEventListener("visibilitychange", shown);
    _held = false;
    _tell();
  };
  doc.addEventListener("visibilitychange", shown);
}
const _page = houseWatch(_tellWhenShown);
/** The page's one watch: sharedSubscription(conn, { type: "padspan_ha/house_rev" }, sawPush) (a message of its own
 *  each time: the library writes its id into it). */
export const sawPush = (m) => _page.saw(m && m.rev);
