// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A backend push subscription (padspan_ha/motion_reconnects) that survives a
// Home Assistant restart on a page that stays open, like a wall kiosk.
//
// The frontend keeps ONE Connection object across reconnects, so "subscribe
// again when hass.connection changes" never fires after a restart. The
// library's own automatic re-subscribe (resubscribe: true) reaches HA before
// PadSpan has registered its commands (HA serves the websocket from stage 0,
// custom integrations load in stage 2): HA answers unknown_command, the
// library drops the subscription, and nothing retries. So this subscribes
// with resubscribe: false, subscribes again on every "ready" (each
// reconnect), and retries a refused subscribe with a backoff until PadSpan
// has loaded.

const RETRY_MS = 5000, RETRY_MAX_MS = 60000;

/** Keep `msg` subscribed on `conn`, calling `onMessage` with each push.
 *  Returns stop(). */
export function keepSubscribed(conn, msg, onMessage) {
  let stopped = false, gen = 0, unsub = null, timer = null, delay = RETRY_MS;
  const drop = (u) => { try { Promise.resolve(u && u()).catch(() => {}); } catch (_) { /* socket gone */ } };
  const attempt = () => {
    if (stopped) return;
    clearTimeout(timer); timer = null;
    const my = ++gen;
    conn.subscribeMessage(onMessage, msg, { resubscribe: false }).then(
      (u) => {
        // A newer attempt (a reconnect) superseded this one: one live subscription only.
        if (stopped || my !== gen) { drop(u); return; }
        unsub = u; delay = RETRY_MS;
      },
      () => {
        if (stopped || my !== gen) return;
        timer = setTimeout(attempt, delay);
        delay = Math.min(delay * 2, RETRY_MAX_MS);
      });
  };
  // The old subscription died with the old socket: nothing to unsubscribe.
  const onReady = () => { unsub = null; delay = RETRY_MS; attempt(); };
  conn.addEventListener("ready", onReady);
  attempt();
  return () => {
    stopped = true; clearTimeout(timer);
    conn.removeEventListener("ready", onReady);
    drop(unsub); unsub = null;
  };
}

// One subscription a page, however many of its views want it (padspan_ha/sensor_reports: the panel and the Atlas it
// embeds on the Overview each asked for their own, and the server computes for each subscriber). Per connection and
// command type: the first to join subscribes (keepSubscribed), a later one is handed the last push at once, the last
// to leave unsubscribes. Nothing is left behind once every view has let go.
const _shared = new Map();                 // connection -> Map(type -> {stop, listeners: Set, last})
/** Join the page's one subscription to `msg` on `conn`, `onMessage` called with each push (and the last one at once).
 *  Returns leave(). */
export function sharedSubscription(conn, msg, onMessage) {
  let byType = _shared.get(conn);
  if (!byType) _shared.set(conn, byType = new Map());
  let s = byType.get(msg.type);
  if (!s) {
    const fresh = { listeners: new Set(), last: undefined, stop: null };
    fresh.stop = keepSubscribed(conn, msg, (m) => { fresh.last = m; for (const fn of [...fresh.listeners]) { try { fn(m); } catch (_) { /* one view's */ } } });
    byType.set(msg.type, s = fresh);
  }
  // Each join its own entry, whatever function it hands in: two views of a page may hand the same one (the panel and
  // the Atlas its Overview embeds both hand house_live.js's sawPush), and in a Set that was one entry, so the first to
  // leave stopped the page's subscription for the other.
  const mine = (m) => onMessage(m);
  if (s.last !== undefined) {
    const last = s.last;
    Promise.resolve().then(() => { if (s.listeners.has(mine)) mine(last); });
  }
  s.listeners.add(mine);
  let left = false;
  return () => {
    if (left) return;
    left = true;
    s.listeners.delete(mine);
    if (s.listeners.size) return;
    s.stop();
    // Only this subscription's own entry: one made since (a join after it was stopped) stays.
    if (byType.get(msg.type) === s) byType.delete(msg.type);
    if (!byType.size && _shared.get(conn) === byType) _shared.delete(conn);
  };
}
