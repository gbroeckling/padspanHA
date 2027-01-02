// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * Install Base — the developer's view of what the opt-in reports add up to.
 *
 * Dev menu only, PadSpan Pro, and the server admits only a key on its
 * developer list (server/stats.php). Everything drawn here is a count over
 * other people's installs; the only per-install handle is the first eight
 * characters of a random id.
 *
 * Laid out like a survey report (State of JS): numbered sections, each with
 * a big title and one line saying what it counts, then a card per chart.
 * Bars are one hue (the panel's forest green), thin, with the share at the
 * tip and the count at the end; where a denominator exists the bar is a share
 * of it on a 0–100% scale, so bar lengths are comparable across cards. Every
 * chart has a Table toggle, so no value is reachable only by hovering.
 * Two measures never share an axis: pinging installs and reporting installs
 * are two small charts, not one with two scales.
 */

// The PIN sits in public source, so it's a casual lock; the server's developer-key check is the real gate.
const PIN = "4525";
const PIN_KEY = "padspan_installbase_unlocked";
let _unlocked = false;        // survives the 5 s re-render even when sessionStorage is blocked

const SVG_NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs = {}, children = []) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  for (const c of children) n.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
  return n;
}

let _cache = null;            // last stats payload, so a re-render is not a refetch
let _cacheMode = null;        // the data mode it was read in (Sample mode answers its own)
let _loading = false, _error = null;
let _stamp = "";              // "generated …" line, so a re-render keeps it
const _tables = new Set();    // cards showing their table instead of the chart (kept across re-renders)
// Sections open (the rest fold to one line with their headline) and lists
// showing every row, both kept across re-renders. Summary first, the rest on
// demand: only Reach and Needs attention start open.
const _open = new Set(["Reach", "Needs attention"]);
const _more = new Set();
const SHORT = 6;              // a ranked list shows its top SHORT until "Show all"
const SHORT_ROWS = 8;         // a long table shows its first SHORT_ROWS until "Show all"

function isUnlocked() {
  if (_unlocked) return true;
  try { return sessionStorage.getItem(PIN_KEY) === "1"; } catch (_) { return false; }
}

export function render(ctx) {
  const { el } = ctx.helpers;
  const root = el("section", { id: "installbase" });
  if (_cacheMode !== ctx.state.dataMode) { _cacheMode = ctx.state.dataMode; _cache = null; _error = null; _stamp = ""; }
  root.appendChild(styleEl());
  if (!isUnlocked()) {
    root.appendChild(pinGate(el, () => {
      root.replaceChildren(styleEl());
      renderUnlocked(ctx, root);
    }));
    return root;
  }
  renderUnlocked(ctx, root);
  return root;
}

function pinGate(el, onUnlock) {
  const input = el("input", {
    type: "password", inputmode: "numeric", autocomplete: "off", maxlength: "12",
    class: "ib-pin-input", "aria-label": "PIN", placeholder: "PIN",
  });
  const msg = el("div", { class: "ib-pin-msg", role: "status" }, "");
  const form = el("form", { class: "ib-pin" }, [
    el("div", { class: "ib-kicker" }, "Developer view"),
    el("div", { class: "ib-pin-title" }, "Install Base is locked"),
    el("div", { class: "ib-pin-sub" }, "Enter the PIN to see the opt-in report totals."),
    el("div", { class: "ib-pin-row" }, [input, el("button", { type: "submit", class: "ib-pin-btn" }, "Unlock")]),
    msg,
  ]);
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (input.value === PIN) {
      _unlocked = true;
      try { sessionStorage.setItem(PIN_KEY, "1"); } catch (_) { /* blocked: asked again after a reload */ }
      onUnlock();
      return;
    }
    input.value = "";
    msg.textContent = "Wrong PIN";
    input.focus();
  });
  setTimeout(() => { try { input.focus(); } catch (_) { /**/ } }, 0);
  return el("div", { class: "ib-pin-wrap" }, [form]);
}

function renderUnlocked(ctx, root) {
  const { el, helpBtn } = ctx.helpers;
  const settings = ctx.state.settings || {};

  root.appendChild(el("header", { class: "ib-hero" }, [
    el("div", { class: "ib-kicker" }, "PadSpan opt-in reports"),
    el("div", { class: "ib-title-row" }, [el("h1", { class: "ib-h1" }, "Install Base"), helpBtn("installbase")]),
    el("p", { class: "ib-lede" }, "What the usage reports add up to, from installs that turned the report on (Settings → Tracking). Every figure is a count across homes; nothing here says who or where anyone is. Hover a row to see the report's own name for it."),
  ]));

  if (String(settings.tier || "") !== "pro") {
    root.appendChild(el("div", { class: "card" }, [
      el("div", { class: "h2" }, "PadSpan Pro"),
      el("div", { class: "muted" }, "The install-base dashboard presents your licence key to the stats server, and the server admits only keys on its developer list. Without a key there is nothing to present."),
    ]));
    return root;
  }

  const status = el("span", { class: "ib-status" }, _stamp);
  const refresh = el("button", { class: "btn inline" }, "Refresh");
  refresh.addEventListener("click", () => load(true));
  root.appendChild(el("div", { class: "ib-toolbar" }, [refresh, status]));
  const body = el("div");
  root.appendChild(body);

  const load = async (fresh) => {
    if (_loading) return;
    _loading = true; _error = null;
    status.textContent = fresh ? "Fetching…" : "Loading…";
    try {
      const r = await ctx.actions.wsCall("padspan_ha/install_base", fresh ? { fresh: true } : {});
      _cache = r.stats;
      _stamp = (r.cached ? "cached · " : "") + "generated " + String(_cache.generated || "").replace("T", " ").slice(0, 16) + " UTC";
      status.textContent = _stamp;
    } catch (e) {
      _error = (e && (e.message || e.code)) ? String(e.message || e.code) : "failed";
      status.textContent = "";
    }
    _loading = false;
    draw();
  };

  const draw = () => {
    body.innerHTML = "";
    if (_error) {
      body.appendChild(el("div", { class: "card warn" }, [
        el("div", { class: "h2" }, "Not available"),
        el("div", { class: "muted" }, _error),
      ]));
      return;
    }
    if (!_cache) { body.appendChild(el("div", { class: "muted" }, "Loading…")); return; }
    const s = _cache;
    const ins = s.installs || {}, pg = s.pings || {};
    const dist = s.dist || {};
    // The distributions, features and table come from every install's latest
    // report in the whole spool, not only the window: divided by the window's
    // count they read over 100%. Their own total is the base for their shares.
    const n = Object.values(dist.version || {}).reduce((a, b) => a + (Number(b) || 0), 0) || ins.reporting_window || 1;
    const W = s.window_days;
    const sections = [];
    // A section folds to one line: its number, title and headline (the few
    // figures that matter); open, its explanation and cards.
    const section = (title, lede, children, headline = "") => {
      const num = String(sections.length + 1).padStart(2, "0");
      const sec = el("details", { class: "ib-sec", ...(_open.has(title) ? { open: "" } : {}) }, [
        el("summary", { class: "ib-sec-head" }, [
          el("span", { class: "ib-chev", "aria-hidden": "true" }, "▸"),
          el("span", { class: "ib-num" }, num), el("h2", { class: "ib-h" }, title),
          headline ? el("span", { class: "ib-headline" }, headline) : null,
        ]),
        el("div", { class: "ib-sec-body" }, [lede ? el("p", { class: "ib-lede" }, lede) : null, ...children]),
      ]);
      sec.addEventListener("toggle", () => { if (sec.open) _open.add(title); else _open.delete(title); });
      sections.push([num, title, sec, headline]);
      return sec;
    };
    const top = (map, field = null) => {
      let best = null;
      // "?" and "–" (not known) never lead a headline.
      for (const [k, v] of Object.entries(map || {})) { const x = Number(field ? v && v[field] : v) || 0; if (k !== "?" && k !== "–" && (!best || x > best[1])) best = [k, x]; }
      return best;
    };
    const grid = (cards, wide) => el("div", { class: "ib-grid" + (wide ? " ib-grid-wide" : "") }, cards);
    const jump = (title) => {
      const hit = sections.find(x => x[1] === title);
      if (!hit) return;
      hit[2].open = true;
      hit[2].scrollIntoView({ behavior: "smooth", block: "start" });
    };

    // ── 01 reach ──────────────────────────────────────────────────────────
    // Today's figure is the honest one: a caller is a distinct IP, and IPv6
    // privacy addresses rotate, so the 30-day figure counts some installs
    // more than once.
    const _days = s.per_day || [];
    const homesYesterday = _days.length > 1 ? _days[_days.length - 2].pings : null;
    const tiles = el("div", { class: "ib-tiles" }, [
      // Homes running: the last FULL day's update checks, by address (a
      // home's address rarely changes within a day). The 30-day figure counts
      // addresses, which rotate, so one home shows up many times: never homes
      // (2026-10-29: read as "1,600 homes" when about 400 run PadSpan).
      tile(el, "Homes running", homesYesterday ?? "–", `different homes that checked for an update yesterday, opted in or not · ${fmt(pg.distinct_today ?? 0)} so far today`),
      tile(el, "Active", ins.active ?? 0, `sent a usage report in the last ${s.active_days} days`),
      tile(el, "Ever reported", ins.lifetime ?? 0, "installs that have ever sent a usage report"),
      tile(el, "New", ins.new_window ?? 0, `first report in the last ${W} days`),
      tile(el, "Gone quiet", ins.lapsed ?? 0, `no report for ${s.lapsed_days}+ days`),
      tile(el, "Pro", ins.pro ?? 0, `on a Pro licence · Bright (Atlas only) ${fmt(ins.bright ?? 0)}`),
    ]);
    const hero = el("div", { class: "ib-card ib-herofig" }, [
      el("div", { class: "ib-tile-label" }, "Installs sharing a report"),
      el("div", { class: "ib-herofig-value" }, fmt(ins.reporting_window ?? 0)),
      el("div", { class: "ib-tile-sub" }, `turned the usage report on and sent one in the last ${W} days.`),
    ]);
    const days = s.per_day || [];
    section("Reach", "How many homes run PadSpan. Every install checks for updates (a ping), which is how all of them are counted; only the ones that turned the usage report on say anything more.", [
      el("div", { class: "ib-figs" }, [hero, tiles]),
      grid([
        columnCard(el, "Homes running, per day", "Different homes that checked for an update that day (all installs, opted in or not)", days, d => d.pings, d => d.day),
        columnCard(el, "Installs reporting, per day", "Installs that sent a usage report that day (opted in only)", days, d => d.installs, d => d.day),
      ], true),
    ], `${fmt(homesYesterday ?? 0)} homes running · ${fmt(ins.reporting_window ?? 0)} sharing a report · ${fmt(ins.new_window ?? 0)} new · ${fmt(ins.lapsed ?? 0)} gone quiet`);

    // ── needs attention ──
    // What a reader should look at first, worked out from the numbers below:
    // a setup problem in a fifth of homes or more, warnings and errors, the 3D
    // view falling back, how many run the newest PadSpan. Each opens its section.
    const att = [];
    const flagN = (k) => Number((s.flags || {})[k]) || 0;
    const many = (x, one, more) => `${fmt(x)} ${Number(x) === 1 ? one : more}`;
    for (const k of Object.keys(s.flags || {}).sort((a, b) => flagN(b) - flagN(a))) {
      if (flagN(k) / n >= 0.2) att.push({ sev: /crypto|callback|faulted|desync|silent/.test(k) ? "bad" : "warn", text: word("flag", k),
                                          fig: `${many(flagN(k), "home", "homes")} · ${pctOf(flagN(k), n)}`, go: "Health", name: k });
    }
    const sumOf = (m, f) => Object.values(m || {}).reduce((a, v) => a + (Number(f ? v && v[f] : v) || 0), 0);
    const maxOf = (m, f) => Math.max(0, ...Object.values(m || {}).map(v => Number(v && v[f]) || 0));
    const logLines = sumOf(s.errors, "lines");
    if (logLines) att.push({ sev: "warn", text: "Warnings PadSpan wrote to the Home Assistant log", fig: `${many(logLines, "line", "lines")} · up to ${many(maxOf(s.errors, "installs"), "home", "homes")}`, go: "Usage" });
    const uiErr = sumOf(s.ui_errors);
    if (uiErr) att.push({ sev: "warn", text: "Errors caught in the PadSpan panel", fig: many(uiErr, "error", "errors"), go: "Usage" });
    const fb = Object.fromEntries(Object.entries(s.usage || {}).filter(([k]) => /^house3d_fallback/.test(k)));
    if (Object.keys(fb).length) att.push({ sev: "warn", text: "The 3D house couldn't show, and the flat Atlas did instead", fig: `${many(sumOf(fb, "count"), "time", "times")} · up to ${many(maxOf(fb, "installs"), "home", "homes")}`, go: "Usage" });
    if (ins.lapsed) att.push({ sev: "info", text: `Installs gone quiet (no report for ${s.lapsed_days}+ days)`, fig: fmt(ins.lapsed), go: "Installs" });
    const semver = (v) => String(v).split(".").map(Number);
    const vers = Object.keys(dist.version || {}).filter(v => /^\d+(\.\d+)*$/.test(v))
      .sort((a, b) => { const x = semver(a), y = semver(b); for (let i = 0; i < Math.max(x.length, y.length); i++) if ((y[i] || 0) !== (x[i] || 0)) return (y[i] || 0) - (x[i] || 0); return 0; });
    if (vers.length) att.push({ sev: "info", text: `On the newest PadSpan that reports (${vers[0]})`, fig: `${fmt(dist.version[vers[0]])} · ${pctOf(dist.version[vers[0]], n)}`, go: "Versions" });
    const nBad = att.filter(a => a.sev === "bad").length, nWarn = att.filter(a => a.sev === "warn").length;
    const attList = el("div", { class: "ib-att" }, att.length ? att.map(a => {
      const row = el("button", { class: `ib-att-row ib-att-${a.sev}`, type: "button", title: `Open ${a.go}` + (a.name ? `\nreport name: ${a.name}` : "") }, [
        el("span", { class: "ib-att-dot", "aria-hidden": "true" }),
        el("span", { class: "ib-att-text" }, a.text),
        el("span", { class: "ib-att-fig" }, a.fig),
        el("span", { class: "ib-att-go", "aria-hidden": "true" }, "→"),
      ]);
      row.addEventListener("click", () => jump(a.go));
      return row;
    }) : [el("div", { class: "ib-ok" }, "✓ Nothing stands out")]);
    section("Needs attention", "", [attList],
      nBad || nWarn ? [nBad ? `${nBad} serious` : null, nWarn ? `${nWarn} to look at` : null].filter(Boolean).join(" · ") : "nothing stands out");

    // ── new installs ──────────────────────────────────────────────────────
    const ni = s.new_installs;
    if (ni && (ni.weeks || []).length) {
      const fr = (h, of) => (of ? `${h}/${of}` : "–");
      const st = ni.stages || {};
      const stageWords = ["none", "map", "rooms", "receivers", "calibrated"];
      section("New installs", "Do new people stick with it? Each install is counted in the week it first sent a report. \"Brand new\" means that first report came from an install under a week old, not an old one that just turned reporting on (known from PadSpan 0.38.173; – before). \"Still here\" means it reported in the last 2 days. Day 7 and day 30 count only installs old enough to have got there.", [
        grid([
          cardShell(el, "By the week they started", "New installs that week, and how many are still running PadSpan", () =>
            dataTable(el, ["week of", "new", "brand new", "still here", "still at day 7", "still at day 30", "only 1 report"],
              ni.weeks.slice().reverse().map(w => [w.week, w.new, fr(w.really_new, w.age_known), w.still, fr(w.d7, w.d7_of), fr(w.d30, w.d30_of), w.one]), "weeks")),
          cardShell(el, "How far they got with setup", "New installs from the last 30 days, by the furthest setup step they reached", () =>
            dataTable(el, ["", ...stageWords.map(w => word("stage", w))],
              [["still here", ...stageWords.map(w => (st.still || {})[w] || 0)],
               ["stopped reporting", ...stageWords.map(w => (st.quiet || {})[w] || 0)]])),
        ], true),
        cardShell(el, `Stopped reporting (${(ni.quiet || []).length})`, "Started in the last 60 days, then nothing for 7+ days: where each one stopped", () =>
          dataTable(el, ["install", "first report", "last report", "days reported", "version", "got as far as", "age at first report"],
            (ni.quiet || []).map(q => [q.id, q.first, q.last, q.days, q.version, word("stage", q.stage), q.age || "–"]), "quiet")),
      ], (() => {
        const w4 = ni.weeks.slice(-4), nNew = w4.reduce((a, w) => a + (Number(w.new) || 0), 0), still = w4.reduce((a, w) => a + (Number(w.still) || 0), 0);
        return `${fmt(nNew)} new in the last 4 weeks · ${fmt(still)} of them still here · ${fmt((ni.quiet || []).length)} stopped`;
      })());
    }

    // ── getting to a map ──────────────────────────────────────────────────
    // env.mapping, sent only by a home with a plan whose setup isn't finished
    // (or that used the AI helper), from each install's latest report (stats.php
    // fields); env.ai's Claude words come from the same homes. The Plans tool's
    // walls are the window's usage counts.
    const fenv = (s.fields && s.fields.env) || {};
    const mpv = (fenv.mapping || {}).values || {}, aiv = (fenv.ai || {}).values || {};
    const only = (vals, ...fs) => Object.fromEntries(Object.entries(vals).filter(([k]) => fs.includes(k.split(":")[0])));
    if (Object.keys(mpv).length) {
      const nMap = (fenv.mapping || {}).installs || 0, stuckBy = only(mpv, "stuck"), lead = top(stuckBy);
      const walls = Object.fromEntries(Object.entries(s.usage || {}).filter(([k]) => /^(plans_tool|plans_tab|plans_floor|plan_build_stop_ui|plans_tool_go):/.test(k)));
      const wiz = Object.fromEntries(Object.entries(s.usage || {}).filter(([k]) => /^(ai_wizard[a-z_]*|plan_build_rooms_(offered|saved)|plan_build_name|plan_build_unmatched_areas|plan_build_scale[a-z_]*):/.test(k)));
      section("Getting to a map", "Homes that added a floor plan but haven't finished setting up, from each install's latest report: the step each is stuck at, how old its plan is, and what the AI helper's rule (Let Claude draw your rooms) would say to it. Homes that finished setup don't send this.", [
        grid([
          barCard(el, { title: "Where they are stuck", ask: "The first setup step not done yet", map: stuckBy, total: nMap, kind: "mapping" }),
          barCard(el, { title: "How old their plan is", ask: "Days since the first plan was added", map: only(mpv, "plan_age"), total: nMap, kind: "mapping", ranked: false }),
          barCard(el, { title: "The AI helper's rule says", ask: "Why the helper would or wouldn't be offered to each", map: only(mpv, "wizard"), total: nMap, limit: 15, kind: "mapping" }),
          barCard(el, { title: "The AI helper", ask: "Where each home is with it", map: only(mpv, "wizard_state", "wizard_done_age"), total: nMap, limit: 20, kind: "mapping" }),
          barCard(el, { title: "Claude, in these homes", ask: "Whether Claude can read their plans, whatever Settings → AI says", map: only(aiv, "claude", "claude_available"), total: nMap, kind: "mapping" }),
          pairCard(el, `The Plans tool (${W} days)`, "Opened, tabs, floors picked, and where it stopped on screen", walls, "count", 12, "usage"),
          pairCard(el, `The AI rooms helper (${W} days)`, "Offered, opened, each step reached, how it ended, why it stopped, and Claude's readiness", wiz, "count", 30, "usage"),
        ]),
      ], `${fmt(nMap)} homes still setting up` + (lead ? ` · most: ${word("mapping", lead[0])}` : ""));
    }

    // ── add-ons ───────────────────────────────────────────────────────────
    // The report's `addons` (addon_report.py), added up by stats.php from each
    // install's latest report (s.addons), and the funnel's events over the
    // window (telemetry.ADDON_EVENTS, in s.usage with every other event).
    const ao = s.addons || {};
    const aUse = Object.fromEntries(Object.entries(s.usage || {}).filter(([k]) => /^addon_/.test(k)));
    if (ao.installs || Object.keys(aUse).length) {
      const nA = ao.installs || 0, lic = ao.licence || {}, held = ao.held || {}, c4 = ao.c4 || {};
      const aw = (kind, k) => word("addons", `${kind}:${k}`);
      const pre = (kind, map) => Object.fromEntries(Object.entries(map || {}).map(([k, v]) => [`${kind}:${k}`, v]));
      const total = (map) => Object.values(map || {}).reduce((t, v) => t + (Number(v) || 0), 0);
      const u = (k, f = "count") => Number((aUse[k] || {})[f]) || 0;
      const both = (k) => (u(k) ? `${fmt(u(k))} · ${fmt(u(k, "installs"))}` : "–");
      const pick = (re) => Object.fromEntries(Object.entries(aUse).filter(([k]) => re.test(k)));
      const order = Object.keys(W_ADDONS.addon), places = Object.keys(W_ADDONS.place), days = Object.keys(W_ADDONS.days);
      // Not sold yet (the feed's not_sold: an add-on before its moment, licence.ADDON_ON_SALE_FROM): everyone's; one
      // with no moment yet (not_on_sale, licence.NOT_ON_SALE: OS 2 Local for Control4) is Pro's, never everyone's.
      const notSold = (a) => Array.isArray(ao.not_sold) && ao.not_sold.includes(a);
      const proOnly = (a) => Array.isArray(ao.not_on_sale) && ao.not_on_sale.includes(a);
      const onPro = Object.entries(lic).reduce((t, [k, v]) => t + (/^pro_/.test(k) ? Number(v) || 0 : 0), 0);
      const gained = total(Object.fromEntries(Object.entries(pick(/^addon_gained:/)).map(([k, v]) => [k, v.count])));
      // Offers and buy clicks per add-on and place: whatever the window's events name.
      const funnel = [...new Set(Object.keys(pick(/^addon_(offer|buy):/)).map(k => k.split(":").slice(1).join(":")))]
        .map(pa => pa.split(":"))
        .sort((x, y) => (order.indexOf(x[1]) - order.indexOf(y[1])) || (places.indexOf(x[0]) - places.indexOf(y[0])))
        .map(([p, a]) => {
          const o = `addon_offer:${p}:${a}`, b = `addon_buy:${p}:${a}`;
          return [`${aw("addon", a)} · ${aw("place", p)}`, both(o), both(b), u(o) && (u(b) || W_ADDON_BUY_PLACES.includes(p)) ? pctOf(u(b), u(o)) : "–"];
        });
      const changes = [...new Set([...Object.keys(ao.was || {}), ...Object.keys(ao.changes || {})])]
        .map(k => [k.split(">").map(w => aw("licence", w)).join(" → "), Number((ao.was || {})[k]) || 0, Number((ao.changes || {})[k]) || 0])
        .sort((x, y) => (y[2] - x[2]) || (y[1] - x[1]));
      const gainedIn = Object.keys(W_ADDONS.sale).filter(w => u(`addon_gained_in:${w}`));
      const gainedInAll = gainedIn.reduce((t, w) => t + u(`addon_gained_in:${w}`), 0);
      const reach = Object.entries(ao.reach || {}).sort((x, y) => order.indexOf(x[0]) - order.indexOf(y[0]));
      const c4n = total(c4);
      const market = [
        ...Object.entries(ao.market || {}).map(([k, v]) => [aw("market", k), fmt(v.installs), fmt(v.sum)]),
        ...Object.entries(ao.audio || {}).sort((x, y) => y[1].installs - x[1].installs).map(([k, v]) => [`${aw("audio", k)} audio players`, fmt(v.installs), fmt(v.sum)]),
        ...Object.entries(ao.wifi || {}).map(([k, v]) => [aw("wifi", k), fmt(v), "–"]),
        ...Object.entries(ao.plans || {}).map(([k, v]) => [`a plan from ${aw("plans", k)}`, fmt(v), "–"]),
        ...(ao.roomplan ? [["the RoomPlan import on", fmt(ao.roomplan), "–"]] : []),
        ...(ao.valetudo ? [["a vacuum on Valetudo", fmt(ao.valetudo), "–"]] : []),
        ...Object.keys(W_ADDONS.history).filter(k => (ao.history || {})[k]).map(k => [aw("history", k), fmt(ao.history[k]), "–"]),
      ];
      section("Add-ons", `The add-ons: the licence each install runs on and the add-ons its key carries (each install's latest report), what was offered, clicked and bought over the last ${W} days, whether the people on an add-on use it, and who could use each one. Older PadSpan sends none of it.`, [
        grid([
          barCard(el, { title: "Licence", ask: "The licence each install runs on (installs that say)", map: pre("licence", lic), total: nA, kind: "addons" }),
          cardShell(el, "Add-on keys, by time left", `Installs whose add-on key carries each add-on, by how long it has left · ${fmt(ao.kept || 0)} on Pro over a kept add-on key (a trial or a Pro invite's year)`, () => {
            const rows = order.filter(a => held[a]).map(a => [aw("addon", a), fmt(total(held[a])), ...days.map(d => fmt(held[a][d] || 0))]);
            return rows.length ? dataTable(el, ["", "installs", ...days.map(d => aw("days", d))], rows) : empty(el);
          }),
          cardShell(el, "Licence changes", "Installs whose licence changed: on the latest report (since the one before), and across the reports kept", () =>
            (changes.length ? dataTable(el, ["", "latest report", "reports kept"], changes.map(([k, w, c]) => [k, fmt(w), fmt(c)]), "addon_changes") : empty(el))),
          cardShell(el, `Offers and buy clicks (${W} days)`, "Each add-on where it was offered, its link to the site opened (times · installs), and clicks per offer", () =>
            (funnel.length ? dataTable(el, ["", "offers", "buy clicks", "per offer"], funnel, "addon_funnel") : empty(el))),
          pairCard(el, `Keys entered (${W} days)`, "Keys typed into the licence card, and how each went", pick(/^addon_key:/), "count", 12, "usage"),
          pairCard(el, `Add-ons gained (${W} days)`, "A key that newly carries an add-on, by add-on", pick(/^addon_gained:/), "count", 12, "usage"),
          kvCard(el, `The sale (${W} days)`, "The Overview's sale card, and when add-ons were gained against the sale", [
            ["Sale card shown", u("addon_sale_card:shown"), null],
            ["  ↳ its link opened", u("addon_sale_card:clicked"), u("addon_sale_card:shown")],
            ["  ↳ No thanks", u("addon_sale_card:dismissed"), u("addon_sale_card:shown")],
            ...gainedIn.map(w => [`Add-ons gained ${aw("sale", w)}`, u(`addon_gained_in:${w}`), gainedInAll]),
          ]),
          ...(Object.keys(ao.refused || {}).length ? [kvCard(el, `Wanted, not bought (${W} days)`, "Installs a feature turned away for want of the add-on, and how many still go without it (no add-on key carrying it, not on Pro)",
            Object.entries(ao.refused).sort((x, y) => y[1].installs - x[1].installs).flatMap(([a, v]) => [
              [`${aw("addon", a)}: offered where refused`, v.installs, nA], ["  ↳ still without it", v.without, v.installs]]))] : []),
          ...(Object.keys(ao.on_it || {}).length ? [kvCard(el, `Used by the people on it (${W} days)`, "Of the installs on each add-on (its key carries it, or Pro), how many used it",
            order.filter(a => ao.on_it[a]).map(a => [notSold(a) ? `${aw("addon", a)} (not sold yet: ${proOnly(a) ? "Pro includes it" : "everyone"})` : aw("addon", a), (ao.used || {})[a] || 0, ao.on_it[a]]))] : []),
          ...(Object.keys(ao.moved || {}).length ? [kvCard(el, "Moved from free", "Installs that had each feature in use when it moved into an add-on, and how many are on that add-on now",
            Object.entries(ao.moved).flatMap(([w, v]) => [[`${aw("moved", w)} → ${aw("addon", v.into)}`, v.installs, nA],
              ...(notSold(v.into) ? [["  ↳ not sold yet", "–", null]] : [[`  ↳ holding ${aw("addon", v.into)}`, v.holds, v.installs], ["  ↳ on Pro", v.pro, v.installs]])]))] : []),
          ...(reach.length ? [kvCard(el, "Who could use each add-on", "Installs with something an add-on is for (an alarm panel or opener, audio players, UniFi, sensors, WLED, a plan …), and of them already on it",
            reach.flatMap(([a, v]) => [[aw("addon", a), v.installs, nA], notSold(a) ? ["  ↳ not sold yet", "–", null] : ["  ↳ already on it", v.on_it, v.installs]]))] : []),
          ...(market.length ? [cardShell(el, "What those homes have", "Installs with each, and the devices in them (counted to 99 a home)", () =>
            dataTable(el, ["", "installs", "devices"], market, "addon_market"))] : []),
          ...(c4n ? [kvCard(el, "Control4", "Homes with Control4: the controller's OS, whether Home Assistant's own Control4 is running, and the local-token override", [
            ["Homes with Control4", c4n, nA],
            ["  ↳ the OS 2 Local market: OS 2, its Control4 not running or on the local override", ao.c4_os2_local || 0, c4n],
            ["  ↳ the local-token override installed", ao.c4_local || 0, c4n],
            ...Object.entries(c4).sort((x, y) => y[1] - x[1]).map(([k, v]) => { const [os, st] = k.split(":"); return [`  ↳ OS ${aw("c4_os", os)}, ${aw("c4_entry", st)}`, v, c4n]; }),
          ])] : []),
        ]),
      ], `${fmt(lic.addon || 0)} installs on an add-on, ${fmt(onPro)} on Pro` + (gained ? ` · ${fmt(gained)} add-ons gained in ${W} days` : ""));
    }

    // ── 02 versions ───────────────────────────────────────────────────────
    section("Versions", `What people run, from each install's latest report. Percentages on this page are of the ${fmt(n)} installs that have ever sent a report, unless a card says otherwise.`, [
      grid([
        barCard(el, { title: "PadSpan version", ask: "Which PadSpan each install runs", map: dist.version, total: n }),
        barCard(el, { title: "Home Assistant version", ask: "Which Home Assistant each install runs", map: dist.ha_version, total: n }),
        barCard(el, { title: "Licence", ask: "Free, Pro, or Bright (the Atlas-only edition)", map: dist.tier, total: n, kind: "tier" }),
        barCard(el, { title: "Country", ask: "The country set in Home Assistant (? = not set, or PadSpan older than 0.38.148)", map: dist.country, total: n }),
        barCard(el, { title: "Language", ask: "Home Assistant's language (? = PadSpan older than 0.38.148)", map: dist.language, total: n }),
        barCard(el, { title: "Versions running (by address)", ask: `Addresses that checked for an update in ${W} days, by the version they run: addresses change, so a home can count more than once; read it for the mix of versions, not for how many (– = too old to say)`, map: pg.by_version, total: pg.distinct_window || 1, unit: "addresses", limit: 8 }),
      ]),
    ], (() => {
      const v = top(dist.version), h = top(dist.ha_version), c = top(dist.country);
      return [v && `most on PadSpan ${v[0]} (${pctOf(v[1], n)})`, h && `HA ${h[0]} (${pctOf(h[1], n)})`, c && `most in ${c[0]}`].filter(Boolean).join(" · ");
    })());

    // ── 03 homes ──────────────────────────────────────────────────────────
    const homeCards = [barCard(el, { title: "Other Home Assistant add-ons", ask: "Installs that also run each of these", map: s.integrations, total: n, kind: "integration" })];
    for (const [k, label, ask] of [["scanners", "Bluetooth receivers", "Bluetooth receivers (proxies) in the house"], ["floors", "Floors", "Floors in Home Assistant"], ["rooms", "Rooms", "Rooms (areas) in Home Assistant"],
                                   ["maps", "Floor plans", "Floor plans added in PadSpan"], ["calibration_points", "Calibration points", "Spots measured during calibration"],
                                   ["irks", "Phone keys", "iPhones and others added by their key (IRK), so they can be followed"], ["walls", "Walls", "Walls drawn on the plans"],
                                   ["placed_lights", "Lights on the map", "Lights placed on a floor plan"], ["objects_total", "Devices seen", "Bluetooth devices PadSpan has seen (most are neighbours' and passers-by)"]]) {
      homeCards.push(barCard(el, { title: label, ask: `${ask}, grouped (≤ 4 means up to 4)`, map: orderBuckets(dist[k]), total: n, ranked: false }));
    }
    // Nested in env, so stats.php's fold has added them up (s.fields).
    const envSums = (k) => (((s.fields || {}).env || {})[k] || {}).sums || {};
    const rTypes = envSums("scanner_types");
    if (Object.keys(rTypes).length) {
      homeCards.push(barCard(el, { title: "What the receivers are", ask: "Every receiver, by what kind of device it is. Says who passes on an address type or a full broadcast", map: rTypes, total: Object.values(rTypes).reduce((a, b) => a + (Number(b) || 0), 0), unit: "receivers", kind: "receiver" }));
    }
    const detail = envSums("object_detail");
    if (detail.total) {
      homeCards.push(kvCard(el, "How much devices say about themselves", "Bluetooth devices across all homes that have each of these", [
        ["A real name", detail.named || 0, detail.total],
        ["A maker", detail.maker || 0, detail.total],
        ["  ↳ from the company number in its broadcast", detail.maker_company_id || 0, detail.total],
                ["  ↳ from ESPresense's id", detail.maker_espresense || 0, detail.total],
        ["  ↳ from the address list, address confirmed", detail.maker_address || 0, detail.total],
        ["  ↳ from the address list, \"probably\"", detail.maker_guess || 0, detail.total],
        ["No maker, uses a company's service", detail.maker_service_uuid || 0, detail.total],
        ["A type (what it is)", detail.type || 0, detail.total],
      ]));
    }
    const most = (k) => { const t = top(dist[k]); return t ? t[0].replace("<=", "≤").replace(">=", "≥") : "?"; };
    section("Homes", "How big the houses are and what else runs in them, from each install's latest report. Numbers are grouped, never exact.", [grid(homeCards)],
      `most have ${most("rooms")} rooms · ${most("scanners")} receivers · ${most("floors")} floors`);

    // ── 04 radios ─────────────────────────────────────────────────────────
    // HA 2026.6 changed the default for every ESPHome proxy from active to
    // auto, overriding what each device's own firmware asked for. Most people
    // will not have noticed. Two different questions, so two different counts:
    // how much of the fleet sits in each mode (radios), and how many people
    // deliberately chose one (installs). `requested` is the choice; `mode` is
    // the momentary state, and an auto scanner reads passive nearly always.
    const smi = s.scan_mode_installs || {};
    if (Object.keys(s.scan_modes_requested || {}).length || Object.keys(smi).length) {
      const radios = (m) => Object.values(m || {}).reduce((a, b) => a + (Number(b) || 0), 0);
      const nWith = (smi.any_active || 0) + (smi.all_auto || 0) + (smi.any_passive_pinned || 0);
      const kids = [grid([
        barCard(el, { title: "How receivers are set to scan", ask: "Every receiver, by the scan mode it was set to", map: s.scan_modes_requested, total: radios(s.scan_modes_requested), unit: "receivers", kind: "scan" }),
        barCard(el, { title: "How receivers are scanning now", ask: "Every receiver, by what it was doing when the report was sent", map: s.scan_modes, total: radios(s.scan_modes), unit: "receivers", kind: "scan" }),
        kvCard(el, "Who chose a scan mode (installs)", "Installs, by what they set on purpose", [
          ["Set at least one receiver to Active", smi.any_active || 0, n],
          ["Set at least one receiver to Passive", smi.any_passive_pinned || 0, n],
          ["Left every receiver on Auto", smi.all_auto || 0, n],
          ["PadSpan too old to say", smi.no_data || 0, n],
        ]),
      ])];
      if (nWith) {
        kids.push(el("div", { class: "ib-callout" }, [
          el("span", { class: "ib-callout-fig" }, `${Math.round(100 * (smi.all_auto || 0) / nWith)}%`),
          el("span", {}, "of installs that can say have left every receiver on Auto. That's Home Assistant's default since 2026.6: it mostly just listens, and only asks devices to answer for short spells."),
        ]));
      }
      section("Receivers", "How the Bluetooth receivers listen. Active asks devices to answer (faster, more readings); passive only listens. Counted per receiver, and per install for what people chose.", kids,
        nWith ? `${Math.round(100 * (smi.all_auto || 0) / nWith)}% left every receiver on Auto` : "");
    }

    // ── 05 health ─────────────────────────────────────────────────────────
    const idn = s.identity || {}, geo = s.geometry || {};
    section("Health", "What's going wrong in people's setups. A problem is counted only where the install's PadSpan is new enough to check it, so zero means none found among those that can say.", [
      grid([
        flagsCard(el, s.flags || {}, n),
        kvCard(el, "Following phones", "Phones added by their key (IRK), and Home Assistant's Private BLE Device", [
          ["Installs with phone keys added", idn.with_irks, n],
          ["…recognising a phone with them", idn.resolving, idn.with_irks],
          ["…whose keys never match anything", idn.silent, idn.with_irks],
          ["Installs using Private BLE Device", idn.private_ble_device, n],
          ["Installs with an irk-capture ESP32", idn.capture_installs, n],
          ["Phone keys saved from an irk-capture ESP32", idn.capture_keys, null],
          ["…recognising a phone", idn.capture_keys_resolving, idn.capture_keys],
        ]),
        kvCard(el, "Floor plans and heights", "Whether the plans and floors are set up well enough to place devices", [
          ["Homes with more than one floor", geo.multi_floor, n],
          ["A plan's shape or scale doesn't add up", geo.faulted, n],
          ["The plan used for scale is itself wrong", geo.anchor_faulted, n],
          ["No plan has a real-world scale", `${fmt(geo.no_anchor ?? 0)} of ${fmt(geo.no_anchor_known ?? 0)} that can say`, null],
          ["Floors left at the default height", geo.floors_default, n],
          ["Every receiver at the same height", geo.z_uniform, n],
          ["Calibration points with no floor", geo.cal_no_floor, n],
        ]),
      ]),
    ], (() => {
      const ks = Object.keys(s.flags || {}).sort((a, b) => flagN(b) - flagN(a));
      return ks.length ? `${ks.length} kinds of problem · the most common: ${word("flag", ks[0])} (${pctOf(flagN(ks[0]), n)})` : "no problems found";
    })());

    // ── 06 usage ──────────────────────────────────────────────────────────
    const ad = s.adoption || {};
    const tok = s.type_override_kinds || {};
    // The AI Task people chose for photos (env.ai, 0.38.187): local or cloud.
    const aiMap = s.ai || {};
    // The Overview card's two kinds of row: settings changed (counted per
    // install) and what each screen showed (counted per screen, homes with 2+).
    const ovMap = s.overview || {};
    const ovSettings = Object.fromEntries(Object.entries(ovMap).filter(([k]) => !/^screens?(_listed)?:/.test(k)));
    const ovScreens = Object.fromEntries(Object.entries(ovMap).filter(([k]) => /^screens?(_listed)?:/.test(k)));
    // Things people did, things PadSpan did by itself, and what the panel saw of its screen.
    const _auto = /^(irk_resolved|irk_unresolved_rpa|irk_cache_cleared|scan_mode_flip|lost_and_found|tagged_(arrived|departed)|findmy_|label_link_(linked|asked|held|old_back|wrong_after_undo|capped)|mqtt_publish_failed|proxy_rate_drops|vacation_resumed|bermuda_history_purged|merge_addresses_capped|merge_nrpa_kept_apart|nrpa_history_(purged|dropped)|nrpa_espresense_pruned|shared_beacon_|beacon_address_change_|poll_skipped_busy|poll_loop_moved_off|house3d_fallback|map_placement_refused|weather_note|weather_source|weather_shown|wall_reload|view_link|ui_error_while|leak_skipped_|alarm_still_wet_kept)/;
    const _screen = /^(client_|wall_screen:|overview_shown:|house3d_wall_draw:|overview_live:|atlas_poll:|house3d_(context_restored|retry|frame|quality|rebuild|ambient)\b)/;
    // And what PadSpan's positioning and its own checks did by themselves (the opt-in made complete, 2026-12-25).
    const _autoMore = /^(held_readings|room_connections:(held|better|kept|too_few)|closed_doors|floor_unsure|floor_loss|heights:|stairs:|room_rules|wall_fix|linked_doors|parked_outside|radar_distance|team_switch|robot_dwell|id_rename|house_notice|cal_backup|nonadmin_trimmed|lidar_walk:ended_)/;
    const usePeople = {}, useAuto = {}, useScreen = {};
    for (const [k, v] of Object.entries(s.usage || {})) (_screen.test(k) ? useScreen : (_auto.test(k) || _autoMore.test(k)) ? useAuto : usePeople)[k] = v;
    section("Usage", `What people actually use, over the last ${W} days. The first number is how many times; the person icon is how many installs.`, [
      grid([
        pairCard(el, `Tabs opened (${W} days)`, "Which parts of PadSpan people open", s.tabs, "count", 12, "tab"),
        pairCard(el, `Things people did (${W} days)`, "Actions, wizard steps and offers seen", usePeople, "count", 15, "usage"),
        pairCard(el, `What PadSpan did by itself (${W} days)`, "Background work: recognising phones, tidying, receivers changing mode, arrivals", useAuto, "count", 15, "usage"),
        pairCard(el, `The screens it runs on (${W} days)`, "What the panel noticed about each browser: smoothness, memory, screen size", useScreen, "count", 15, "usage"),
        barCard(el, { title: "Settings switched on", ask: "Installs with each setting on (some are on by default)", map: s.features, total: n, limit: 40, kind: "feature" }),
        ...(Object.keys(ovSettings).length ? [barCard(el, { title: "Overview and Atlas: changed from default", ask: "Installs that changed how the Overview, Atlas or 3D house looks", map: ovSettings, total: n, limit: 40, kind: "overview" })] : []),
        ...(Object.keys(ovScreens).length ? [barCard(el, { title: "Screens, in homes with two or more", ask: "Each screen PadSpan is open on, by what it is and what it shows (counted per screen)", map: ovScreens, unit: "screens", limit: 40, kind: "overview" })] : []),
        ...(Object.keys(aiMap).length ? [barCard(el, { title: "AI chosen for photos", ask: "Installs that picked an AI Task in Settings → AI, by where it runs", map: aiMap, total: n,
          kind: "ai" })] : []),
        kvCard(el, "Extra things placed on the map (installs)", "Installs that placed or used at least one", [
          ["Placed a motion sensor", ad.motion_sensors, n],
          ["Placed a temperature sensor", ad.temp_sensors, n],
          ["Placed a fan", ad.fans, n],
          ["Changed what kind of light something is (Pro)", ad.type_overrides, n],
          ...Object.keys(tok).sort().map(k => [`  ↳ as a ${k === "wled" ? "WLED strip" : k}`, tok[k], null]),
        ]),
        ...((s.stairs && s.stairs.installs) ? [kvCard(el, "Stairs in the 3D house", "Homes with stairs in Live Aboard, and what kind", [
          ["Homes with stairs", s.stairs.installs, n],
          ["Stairs in all", s.stairs.total, null],
          ["  ↳ read off a plan by AI, still there", s.stairs.ai_kept, s.stairs.total],
          ["  ↳ a few steps within one floor", s.stairs.within, s.stairs.total],
        ])] : []),
        ...(Object.keys(s.usage || {}).some(k => /^stairs_/.test(k)) ? [pairCard(el, "Stairs at work (page loads)", "Each time Live Aboard drew a house with stairs: whether they land in a room, what they reach, their shapes and styles",
          Object.fromEntries(Object.entries(s.usage || {}).filter(([k]) => /^stairs_/.test(k))), "count", 12, "usage")] : []),
        ...(s.fixes ? [kvCard(el, "Recent fixes at work (installs)", "Homes where a fix from the last betas made a difference", [
          ["A Shelly's scanner found by its MAC (0.38.175)", s.fixes.shelly_mac, n],
          ["A scanner's room taken from its Shelly (0.38.176)", s.fixes.shelly_area_via, n],
          ["Forensics on", s.fixes.forensics_on, n],
          ["  ↳ paused: the licence no longer reaches Pro (0.38.191)", s.fixes.forensics_paused_licence, s.fixes.forensics_on],
        ])] : []),
        pairCard(el, "Warnings in the Home Assistant log", "Warning lines PadSpan wrote, by the part of PadSpan that wrote them", s.errors, "lines", 12, "module"),
        barCard(el, { title: "Panel errors, by where", ask: "Errors the PadSpan panel caught: by the file that threw on 0.38.85 and later, by the open tab before that (when any error on the page counted)", map: s.ui_errors, unit: "errors", limit: 12, kind: "view" }),
      ]),
    ], (() => {
      const t = top(s.tabs, "count"), a = top(usePeople, "count");
      return [t && `most opened: ${word("tab", t[0])}`, a && `most done: ${word("usage", a[0])}`].filter(Boolean).join(" · ");
    })());

    // ── everything else in the reports ────────────────────────────────────
    // Every env/health field the cards above don't show (stats.php fields),
    // one row each: what it is, how many homes sent it, and what they said.
    // A field added to the report later turns up here by itself.
    const shownElsewhere = new Set(["scanners", "floors", "rooms", "maps", "calibration_points", "irks", "walls", "placed_lights",
      "objects_total", "object_detail", "device_ids", "integrations", "scanner_kinds", "scanner_types", "scan_modes", "scan_modes_requested", "scan_mode_installs", "ai", "screens", "mapping",
      "stairs", "calibration_no_floor", "install_age", "setup_stage", "country", "language",
      "crypto_ok", "ble_callback_active", "ble_diag_ok", "maps_geometry_faulted", "geometry_anchor_faulted", "stack_desync", "irks_silent",
      "has_metre_anchor", "floors_all_default", "scanner_z_uniform", "radios_ambiguous", "radios_unresolved", "calibration_points_vanished",
      "maps_vanished", "rooms_overlap", "plans_out_of_shape", "radios_shelly_mac", "radios_area_via", "forensics_paused_licence", "irk_devices_resolving"]);
    const fieldRows = [];
    for (const [sec, map] of Object.entries((s.fields) || {})) {
      for (const [k, f] of Object.entries(map || {})) {
        if (shownElsewhere.has(k) || !f || !f.installs) continue;
        const bits = [];
        if (f.above_zero || f.sum) bits.push(`above zero in ${fmt(f.above_zero)} · sum ${fmt(Math.round(f.sum * 10) / 10)}`);
        const vals = Object.entries(f.values || {}), sums = Object.entries(f.sums || {});
        if (vals.length) bits.push(vals.slice(0, 6).map(([v, c]) => `${W_FIELD_VALUE[`${k}.${v}`] || v} ${fmt(c)}`).join(" · ") + (vals.length > 6 ? ` · +${vals.length - 6}` : ""));
        if (sums.length) bits.push(sums.slice(0, 6).map(([v, c]) => `${v} Σ${fmt(Math.round(c * 10) / 10)}`).join(" · ") + (sums.length > 6 ? ` · +${sums.length - 6}` : ""));
        fieldRows.push([word("field", k), sec, fmt(f.installs), bits.join("  |  ") || "–", `${sec}.${k}`]);
      }
    }
    fieldRows.sort((a, b) => Number(String(b[2]).replace(/\D/g, "")) - Number(String(a[2]).replace(/\D/g, "")));
    if (fieldRows.length) {
      const q = el("input", { class: "ib-filter", type: "search", placeholder: "Filter fields…", "aria-label": "Filter fields" });
      const holder = el("div");
      const paint = () => {
        const f = String(q.value || "").trim().toLowerCase();
        const hit = f ? fieldRows.filter(r => r.join(" ").toLowerCase().includes(f)) : fieldRows;
        holder.replaceChildren(dataTable(el, ["field", "part", "homes", "what they said"], hit.map(r => [r[0] + "  ·  " + r[4], r[1], r[2], r[3]]), "fields"));
      };
      q.addEventListener("input", paint);
      paint();
      section("Everything else in the reports", "Every other field in the usage reports, from each install's latest report: how many homes sent it, and what they said (counts of each answer, sums, or how many were above zero). New fields appear here by themselves.",
        [el("div", { class: "ib-card" }, [el("div", { class: "ib-card-head" }, [el("div", { class: "ib-card-title" }, `Fields (${fieldRows.length})`), q]), holder])],
        `${fmt(fieldRows.length)} more fields`);
    }

    // ── 07 installs ───────────────────────────────────────────────────────
    const rows = s.table || [];
    section("Installs", `One row per install that has sent a report, latest first. The install column is the start of a random id: it says nothing about who or where.`, [
      installsTable(el, rows),
      el("div", { class: "ib-note" },
        `Reports kept from ${s.spool_first_day || "?"}; update checks from ${pg.first_day || "?"}. Hover a column name for what it means.`),
    ], `${fmt(rows.length)} installs · ${fmt(rows.filter(r => r.flags && r.flags.length).length)} with a setup problem`);

    // section chips: jump within the page
    const nav = el("nav", { class: "ib-nav" });
    for (const [num, title] of sections) {
      const chip = el("button", { class: "ib-chip", type: "button" }, [el("b", {}, num), title]);
      chip.addEventListener("click", () => jump(title));
      nav.appendChild(chip);
    }
    // Open or close every section at once.
    const all = (on) => { for (const [, , sec] of sections) sec.open = on; };
    const bOpen = el("button", { class: "ib-chip ib-chip-act", type: "button" }, "Open all");
    const bClose = el("button", { class: "ib-chip ib-chip-act", type: "button" }, "Close all");
    bOpen.addEventListener("click", () => all(true));
    bClose.addEventListener("click", () => all(false));
    nav.append(el("span", { class: "ib-nav-gap" }), bOpen, bClose);
    body.appendChild(nav);
    for (const [, , sec] of sections) body.appendChild(sec);
  };

  draw();
  if (!_cache) load(false);
  return root;
}

// ── Words: what each report name means, for the person reading the page ─────
// The report's own names (setting keys, event names, module names) stay in
// each row's hover text; the row itself says what it is in plain words.
// A name missing here is shown tidied up (underscores to spaces), never blank.
const W_FEATURE = {
  beacon_profiling_enabled: "Beacon profiling (learns fixed beacons)",
  ha_entity_tracker_enabled: "Home Assistant: a tracker per device",
  update_check_enabled: "Checks for PadSpan updates",
  vendor_lookup_enabled: "Looks up device makers online",
  ha_entity_area_enabled: "Home Assistant: a room sensor per device",
  ha_entity_distance_enabled: "Home Assistant: a distance sensor per device",
  "auto_points:kept": "Takes points from pinned beacons (as it always did: nobody chose it)",
  "auto_points:was_default": "Takes points from pinned beacons (an older version, on by default)",
  "auto_points:on": "Takes points from pinned beacons (somebody switched it on)",
  "auto_points:off": "Points from pinned beacons switched off",
  "auto_points:waiting": "Points from pinned beacons waiting for a choice, none taken",
  ha_entity_scanner_distance_enabled: "Home Assistant: distance to each receiver",
  lights_panel_enabled: "Atlas in the Home Assistant sidebar",
  panels_admin_only: "Only administrators see PadSpan",
  onboarding_completed: "Finished the first-run setup",
  apple_auto_classify: "Sorts Apple devices by type",
  radio_map_enabled: "Radio Map tab",
  walk_to_identify_enabled: "Spots who just walked in",
  mac_rotation_bridging: "Follows phones whose address changes",
  phone_wizard_enabled: "Phone setup wizard",
  quiet_mode: "Quiet mode (hides unnamed devices)",
  forensics_enabled: "Forensics (Pro)",
  adaptive_floor_detection: "Learns how much each floor blocks signal",
  distortion_map_enabled: "Signal distortion map tab",
  bermuda_ignore: "Ignores Bermuda's data",
  overview_2d_mode: "Overview drawn flat (2D)",
  ha_entity_occupancy_enabled: "Home Assistant: a sensor per room that says if it's occupied",
  tags_room_events_enabled: "Tags: an event on each room change",
  rssi_capture_enabled: "Records raw signal for replay",
  aggressive_ble_reseed: "Re-reads Bluetooth every 5 s (passive proxies)",
  espresense_mqtt_enabled: "ESPresense receivers over MQTT",
  lights_show_beacons: "Atlas shows beacons",
  overview_persistent_pins: "Overview keeps device pins shown",
  mqtt_publish_enabled: "Publishes rooms to MQTT",
  overview_show_outdoor: "Overview shows the outdoors",
  overview_show_walls: "Overview draws walls",
  tags_nfc_identify_enabled: "Tags: identify by NFC tap",
  tags_phone_autolink_enabled: "Tags: an NFC tap starts tracking a phone",
  low_memory_mode: "Low-memory mode (2 GB machines)",
  lights_showcase: "Atlas presentation look",
  lights_hide_device_codes: "Atlas hides device codes",
  lights_hide_untouched: "Atlas draws only lights that were set up",
  lights_automorph_enabled: "Atlas room-alignment glow",
  lights_fit_rooms: "Atlas keeps each light inside its room",
  lights_isolux: "Atlas light-spread contours",
  light_theme: "Light colour theme",
  atlas_3d_enabled: "3D house (Live Aboard)",
  overview_atlas: "Atlas as the Overview",
  room_reason: "Says why a device is in its room",
  room_hold: "Holds the room through a short gap",
  pick_better: "Picks the better of two room guesses (positioning)",
  unsure: "Marks a device unsure instead of guessing",
  floor_loss: "Counts a floor only where there is one (positioning)", room_heights: "Uses room raises and device heights (positioning)",
  stairs_gate: "The stairs as the way between floors (positioning)",
  innermost_room: "A room drawn inside another wins (positioning)", outdoor_rooms: "Decks and patios count as outdoors (positioning)",
  wall_materials: "Learns what each kind of wall costs (positioning)",
  live_colours: "Atlas lights in their live colours", alert_pulse: "Atlas pulses rooms with an alert",
  heatmap: "Atlas heat map", subzones: "Zones inside rooms", plan_scan_import: "Imports a phone room scan",
  wall_fully: "Wall screen: Fully Kiosk support", wall_floor_cycle: "Wall screen: cycles through floors",
  wall_night_low_fps: "Wall screen: calmer 3D at night",
  director: "3D house: camera flies to events", scale: "Optimize for several wall screens",
  ai_backup: "AI: a backup AI Task is set",
  ai_plans: "AI map-building research is on (experimental)",
  guest_tags: "Guest tags", room_walk: "Calibration: Walk a room", day_theme: "Day colour theme (Pro)", units_feet: "Lengths in feet and inches",
  fusion: "Combines position and signal for the room",
  room_connections: "Room connections: the room vote reads which rooms you can walk between",
  closed_doors: "Closed doors are walls: a door read shut is a wall for the room vote (with room connections)",
  parked_outside: "Parked things outside show as Outside",
  held_readings: "Held readings count in all of positioning",
  tasmota_ble_enabled: "Tasmota Bluetooth receivers",
  occupancy_hybrid_enabled: "Occupancy from motion + Bluetooth",
  enhanced_security: "Enhanced security",
};
const W_TAB = {
  overview: "Overview", maps: "Maps", calibration: "Calibration", follow: "Follow", purelive: "Live Tracker",
  settings: "Settings", manage: "Manage", training: "Training", devices: "Devices", occupancy: "Occupancy",
  health: "Health", bluetooth: "Bluetooth", monitor: "Monitor", traceback: "Traceback", presence: "Presence",
  qa: "QA", rooms: "Rooms", receivers: "Receivers", installbase: "Install Base (this page)", wifi: "Wi-Fi coverage", sandbox: "Sandbox", forensics: "Forensics", insights: "Insights",
  "maps/edit": "Maps › Edit", "maps/rooms": "Maps › Rooms", "maps/stack": "Maps › Floor stack",
  "maps/library": "Maps › Library", "maps/upload": "Maps › Upload a plan", "maps/lights": "Maps › Lights",
  "maps/export": "Maps › Export", "maps/help": "Maps › Help",
  "bluetooth/scanners": "Bluetooth › Receivers", "bluetooth/monitor": "Bluetooth › Monitor",
  "bluetooth/irk_panel": "Bluetooth › Phone keys", "bluetooth/esphome_configs": "Bluetooth › ESPHome configs",
  "bluetooth/visualization": "Bluetooth › Visualisation",
};
const W_FLAG = {
  floors_all_default: "Floors left at the default height (multi-floor homes)",
  scanner_z_uniform: "Every receiver at the same height (multi-floor homes)",
  no_metre_anchor: "No map has a real-world scale (metres)",
  irks_silent: "Phone keys added that never match a phone",
  geometry_faulted: "A map's shape or scale doesn't add up",
  radios_ambiguous: "Two receivers' names overlap, so one can't be matched",
  calibration_no_floor: "Calibration points with no floor",
  radios_unresolved: "A receiver with no Home Assistant device",
  rooms_overlap: "Rooms on one floor drawn over each other",
  plans_out_of_shape: "Plans placed wider or narrower than their picture",
};
const W_INTEGRATION = {
  bluetooth: "Bluetooth", mobile_app: "Home Assistant phone app", mqtt: "MQTT", ibeacon: "iBeacon tracker",
  esphome: "ESPHome", bermuda: "Bermuda", private_ble_device: "Private BLE Device",
};
const W_RECEIVER = {
  esphome: "ESPHome proxy", shelly: "Shelly", ha_adapter: "Home Assistant's own adapter", ruuvi: "Ruuvi gateway",
  espresense: "ESPresense", tasmota: "Tasmota", other: "Something else",
};
const W_MODULE = {
  ws_notify: "Notifications", __init__: "Start-up", ws_calibration: "Calibration",
  ws_companion: "Phone app (Companion)", device_registry: "Home Assistant device list",
};
const W_VIEW = { overview: "Overview", calibration: "Calibration", sandbox: "Sandbox", devices: "Devices" };
const W_STAGE = {
  none: "Nothing set up", map: "Added a floor plan", rooms: "Drew rooms",
  receivers: "Placed receivers", calibrated: "Calibrated",
};
const W_TIER = { "full/free": "Free", "full/pro": "Pro", "full/bright": "Bright (Atlas only)" };
const W_SCAN = { active: "Active (asks devices to answer)", passive: "Passive (only listens)", auto: "Auto (HA decides)", unknown: "Not known" };
const W_OVERVIEW = {
  "ov_house:gap_tight": "Overview: floors stacked closer together",
  "ov_house:gap_wide": "Overview: floors spread further apart",
  "ov_house:gap_custom": "Overview: floor spacing changed a little",
  "ov_house:offset": "Overview: floors shifted sideways",
  "ov_house:one_floor": "Overview: opens on one floor, not all",
  "ov_house:trails": "Overview: movement trails on",
  "ov_atlas:zoom_lt1": "Atlas: zoomed out",
  "ov_atlas:zoom_1_2": "Atlas: zoomed in (up to 2×)",
  "ov_atlas:zoom_gt2": "Atlas: zoomed in past 2×",
  "ov_atlas:classic": "Atlas: kept the old layout",
  "ov_atlas:no_emergency": "Atlas: emergency button hidden",
  "ov_atlas:no_weather": "Atlas: weather off",
  "ov_atlas:weather_lt1": "Atlas: weather toned down",
  "ov_atlas:weather_gt1": "Atlas: weather turned up",
  "ov_atlas:reading_2h": "Atlas: readings shown 2 hours",
  "ov_atlas:reading_4h": "Atlas: readings shown 4 hours",
  "ov_atlas:reading_6h": "Atlas: readings shown 6 hours",
  "ov_3d:q_low": "3D house: low quality",
  "ov_3d:q_high": "3D house: high quality",
  "ov_3d:people": "3D house: people shown",
  "ov_3d:tags": "3D house: tags shown",
  "ov_3d:library": "3D house: furniture library",
  "ov_3d:contrast": "3D house: stronger contrast",
  "ov_3d:no_weather": "3D house: weather off",
  "ov_3d:look_own": "3D house: own colours",
  "ov_3d:look_studio": "3D house: studio look",
  "below_pro:overview_atlas": "Atlas as Overview switched on without Pro",
  "below_pro:atlas_3d_enabled": "3D house switched on without Pro",
};
// What one screen showed or is (screen:<word>, homes with two or more screens).
const W_SCREEN = {
  house: "Overview: the house drawing", house_empty: "Overview: house with no floors yet",
  floor_plan: "Overview: a floor plan", room_grid: "Overview: a grid of rooms", flat: "Overview: flat (2D)",
  atlas: "Overview: the Atlas", atlas_3d: "Overview: the 3D house", basic: "Overview in Basic mode",
  res_lt720: "Smaller than 720p", res_720: "720p screen", res_1080: "1080p screen", res_1440: "1440p screen",
  res_4k: "4K screen", res_5k_up: "5K or bigger screen",
  kind_phone: "A phone", kind_tablet: "A tablet", kind_desktop: "A computer", kind_large: "A big screen or TV",
  panel_kiosk: "Panel as a wall screen (kiosk link)", panel_fullscreen_idle: "Panel full screen, left alone (a wall)",
  panel_fullscreen_used: "Panel full screen, in use", panel_windowed: "Panel in a window",
  atlaspage_kiosk: "Sidebar Atlas as a wall screen (kiosk link)", atlaspage_fullscreen_idle: "Sidebar Atlas full screen, left alone",
  atlaspage_fullscreen_used: "Sidebar Atlas full screen, in use", atlaspage_windowed: "Sidebar Atlas in a window",
};
const W_VIEWS_PERF = { atlas: "the Atlas", sim: "the 3D house", other: "other tabs" };
const W_BUCKET = {
  lt10: "under 10 fps", "10_24": "10–24 fps", "24_45": "24–45 fps", "45up": "45 fps or more",
  lt128m: "under 128 MB", "128_256m": "128–256 MB", "256_512m": "256–512 MB", "512m_1g": "512 MB–1 GB", "1g_up": "over 1 GB",
};
const W_DEV = {
  mem_lt1g: "Device memory: under 1 GB", mem_1g: "Device memory: 1 GB", mem_2g: "Device memory: 2 GB",
  mem_4g: "Device memory: 4 GB", mem_8g_up: "Device memory: 8 GB or more", mem_unknown: "Device memory: browser won't say",
  cores_1_2: "Processor: 1–2 cores", cores_3_4: "Processor: 3–4 cores", cores_5_8: "Processor: 5–8 cores",
  cores_9_up: "Processor: 9+ cores", cores_unknown: "Processor: browser won't say",
  webgl2_yes: "3D graphics supported", webgl2_no: "No 3D graphics (WebGL 2)",
  touch_yes: "Touch screen", touch_no: "No touch screen",
  lastrep_yes: "Sensor freshness reaches the panel", lastrep_no: "Sensor freshness doesn't reach the panel",
  engine_chromium: "Browser engine: Chromium (Chrome, Edge, HA app on Android)", engine_webkit: "Browser engine: WebKit (Safari, any iPhone or iPad browser)",
  engine_gecko: "Browser engine: Gecko (Firefox)",
  gpu_intel: "Graphics chip: Intel", gpu_amd: "Graphics chip: AMD", gpu_nvidia: "Graphics chip: NVIDIA", gpu_apple: "Graphics chip: Apple",
  gpu_mali: "Graphics chip: Arm Mali", gpu_adreno: "Graphics chip: Qualcomm Adreno",
  gpu_software: "Graphics chip: none (drawn by the processor)", gpu_other: "Graphics chip: another maker",
};
// The graphics review's words (2026-12-22, telemetry.py CLIENT_PAGES, CLIENT_BUSY, CLIENT_LOAD, GFX_FIX_EVENTS).
const W_PAGE = {
  overview_house: "the Overview's house drawing", overview_flat: "the Overview's flat map", overview_grid: "the Overview's room grid",
  purelive: "Live Tracker", training: "Training", traceback: "Traceback", calibration: "Calibration",
  atlas_flat: "the flat Atlas", atlas_3d: "the 3D house", mapping: "Mapping", other: "other tabs",
  overview: "the Overview",
};
const W_BUSY = { lt10: "under 10 %", "10_30": "10–30 %", "30_60": "30–60 %", "60up": "60 % or more" };
const W_LIVE_FORM = { house: "Overview's house drawing", flat: "Overview's flat map", room_grid: "Overview's room grid", purelive: "Live Tracker's map" };
const W_GFX_MS = { lt17: "under 17 ms", "17_34": "17–34 ms", "34_67": "34–67 ms", "67up": "67 ms or more",
  lt20: "under 20 ms", "20_50": "20–50 ms", "50_100": "50–100 ms", "100up": "100 ms or more",
  lt100: "under 100 ms", "100_250": "100–250 ms", "250_500": "250–500 ms", "500up": "500 ms or more" };
const W_GFX_TIME = { lt1: "under 1", "1_3": "1–3", "3_6": "3–6", "6up": "6 or more", "1_10": "1–10", "10_60": "10–60", "60up": "60 or more" };
const W_CLIENT_SCREEN = {
  ...Object.fromEntries(Object.entries(W_SCREEN).filter(([k]) => /^(res|kind)_/.test(k))),
  orient_land: "Landscape", orient_port: "Portrait",
  dpr_1: "Standard pixel density", dpr_1_5: "1.5× pixel density", dpr_2: "2× (high-DPI) screen", dpr_3_up: "3× or more (phone-class) screen",
  screens_1: "One monitor", screens_2up: "Two or more monitors", screens_unknown: "Monitors: browser won't say",
};
const W_SURFACE = {
  atlas: "the Atlas", busy_times: "Busy times", locate: "Locate", maps: "Maps", milestone: "a setup milestone",
  settings: "Settings", sidebar: "the sidebar", update_banner: "the update banner", overview: "the Overview",
  ai_wizard: "Let Claude draw your rooms",
};
// Add data via plans (telemetry.PLAN_AI_EVENTS, experimental): the kinds it suggests.
const W_PLAN_KIND = { stairs: "stairs", railing: "a railing hint", light: "a light" };
// Live Aboard's ⋯ list: each line's plain name (views/live_aboard_show.js SHOW_ITEMS).
const W_SHOW_LINE = {
  lights: "lights", glow: "light glow", strips: "LED strips", fans: "ceiling fans", scenes: "the scene row", light_taps: "tap a light to switch it", light_buttons: "lights as buttons", room_switch: "rooms as light switches", motion_sensors: "motion sensors",
  motion_rooms: "motion in rooms", motion_reach: "motion reach", readouts: "temperature and air", room_climate: "thermostats", doors: "doors", windows: "windows",
  covers: "garage doors and gates", locks: "locks", room_shades: "shades", railings: "railings", radios: "receivers", tags: "beacons and tags", people: "people",
  trails: "trails", codes: "device codes", furniture: "furniture", devices: "devices in furniture", scan_furniture: "furniture from scans", stairs: "stairs",
  room_names: "room names", room_outlines: "room outlines", room_row: "room chips along the top", floor_outlines: "floor outlines", other_floors: "other floors, faded", edgecut: "Edgecut", puzzle: "Puzzle pieces", room_controls: "audio", robot_vacuum: "robovac card", robot_button: "robovac button", emergency_button: "emergency lighting button", glass_walls: "glass walls", roof: "the roof",
  rain: "rain and snow", theme: "theme colours", forest: "forest trees", energy: "energy", ripple_links: "Ripple's radio links",
  visitors: "visitors card",
};
const W_EVENT = {
  stale_receivers_listed: "Opened the stale-receiver list (Mapping › Line up floors)",
  status_dot_open: "Opened Health from the top bar's status dot",
  nonadmin_trimmed: "Answered someone who is not an administrator without signal readings or device addresses (Enhanced security)",
  receivers_page_edit: "Saved a height or signal adjustment on the Receivers page",
  preview_open: "Opened Preview a finished house (the sample house)", preview_back: "Went back to their own house from the preview",
  ai_backup_used: "AI read by the backup AI Task (the main one was away)", ai_backup_failed: "The backup AI Task failed too",
  leak_skipped_rain_entity: "Leak alarm skipped: the Atlas's rain sensor got wet", leak_skipped_weather_platform: "Leak alarm skipped: a weather station's rain sensor got wet",
  leak_not_sensor_set: "Marked a sensor \"Not a leak sensor\"",
  leak_not_sensor_undo: "Counted a sensor as a leak sensor again",
  leak_count_anyway_set: "Counted a sensor PadSpan had left out (a rain sensor) as a leak sensor",
  leak_count_anyway_undo: "Gave a sensor back to PadSpan's own rule (Back to automatic)", alarm_still_wet_kept: "An alarm kept past its 2 days: the sensor still read wet",
  backup_created: "Made a backup", beacon_tune_saved: "Saved a beacon position (Beacon Tune)",
  bermuda_history_purged: "Cleared Bermuda's old history", calibration_point_added: "Added a calibration point",
  merge_addresses_capped: "Kept a merged device to its freshest addresses (a crowd on one name)",
  merge_nrpa_kept_apart: "Kept throwaway (non-resolvable) addresses out of a merge",
  nrpa_history_purged: "Cleared throwaway (non-resolvable) addresses an earlier version kept in the history",
  nrpa_history_dropped: "Removed throwaway (non-resolvable) addresses from the history",
  nrpa_espresense_pruned: "Let go of throwaway (non-resolvable) addresses ESPresense still held",
  shared_beacon_told_apart: "Told beacons apart that send the same iBeacon id",
  beacon_address_change_kept_one: "Kept a device one while its address changed",
  "stay_put:held": "Still things stay: held a move back, the signal had not changed",
  "stay_put:corrected": "Still things stay: put a resting device on another floor",
  "stay_put:gap_kept": "Still things stay: kept a device where it was after a gap",
  "radar_distance:placed": "Radar distance: started placing the one person in its room (seen while a screen is open)",
  "radar_distance:crowd": "Radar distance: not used, two or more people in its room (seen while a screen is open)",
  "parked_outside:area": "Parked things outside: moved a chosen thing to the outdoor area",
  "parked_outside:no_room": "Parked things outside: moved a chosen thing to no room (no outdoor area)",
  "alert_sent:old_rule": "Follow alerts sent by the old rule (waiting for the update's save)",
  "alert_sent:places": "Follow alerts sent to their saved places",
  "alert_sent:nobody": "Follow alerts sent to nobody: no place chosen",
  "alert_places:backup_sent": "Alarms sent to the places in Settings: the alerts failed to load",
  "alert_places:saved_now": "Where alerts go saved by an administrator's Save now, not by settling",
  "alert_places:share_removed": "An alert's share of the alarms removed (its Remove)",
  "held_readings:floor": "Held readings: a held reading decided a device's floor",
  "held_readings:room": "Held readings: a held reading decided a device's room",
  "held_readings:back": "Held readings: a hold ended with the receiver hearing the device again",
  "held_readings:elsewhere": "Held readings: a hold ended with the device heard elsewhere (a move seen)",
  "held_readings:bound": "Held readings: a hold ended at its time limit (a move maybe shown late)",
  "floor_choice:better": "Floor choice: the house's own test says it is better",
  "floor_choice:kept": "Floor choice: no better here, so not used",
  "floor_choice:too_few": "Floor choice: too few spots to test",
  // The drawn house's shape in positioning (house_shape.py, 2026-12-21), each only while its choice is on.
  "floor_loss:better": "Floor loss where a floor is: the house's own test says it is better",
  "floor_loss:kept": "Floor loss where a floor is: no better here, so not used",
  "floor_loss:too_few": "Floor loss where a floor is: too few spots to test",
  "floor_loss:rooms_down": "Floor loss where a floor is: rooms right went down in the test",
  "floor_loss:rooms_same": "Floor loss where a floor is: rooms right about the same in the test",
  "floor_loss:rooms_up": "Floor loss where a floor is: rooms right went up in the test",
  "floor_loss:db_lt4": "Floor loss where a floor is: a floor takes under 4 dB here",
  "floor_loss:db_4_7": "Floor loss where a floor is: a floor takes 4 to 7 dB here",
  "floor_loss:db_7_10": "Floor loss where a floor is: a floor takes 7 to 10 dB here",
  "floor_loss:db_ge10": "Floor loss where a floor is: a floor takes 10 dB or more here",
  "heights:better": "Room raises and device heights: the house's own test says it is better",
  "heights:kept": "Room raises and device heights: no better here, so not used",
  "heights:too_few": "Room raises and device heights: too few spots to test",
  "heights:rooms_down": "Room raises and device heights: rooms right went down in the test",
  "heights:rooms_same": "Room raises and device heights: rooms right about the same in the test",
  "heights:rooms_up": "Room raises and device heights: rooms right went up in the test",
  "stairs:better": "Stairs between floors: the robovac's cleans say it is better",
  "stairs:kept": "Stairs between floors: no better here, so not used",
  "stairs:too_few": "Stairs between floors: too few robovac polls to test",
  "stairs:robovac_down": "Stairs between floors: the robovac on its true floor less often with it",
  "stairs:robovac_same": "Stairs between floors: the robovac on its true floor as often with it",
  "stairs:robovac_up": "Stairs between floors: the robovac on its true floor more often with it",
  "stairs:held": "Stairs between floors: held a floor change back, away from the stairs",
  "stairs:at_stairs": "Stairs between floors: let a floor change through at the stairs",
  "stairs:lasting": "Stairs between floors: let a floor change through once it had held",
  "room_rules:innermost_on": "A room drawn inside another wins: a day it was on",
  "room_rules:innermost_decided": "A room drawn inside another wins: a day it named a room the first drawn would not have",
  "room_rules:outdoor_on": "Decks and patios count as outdoors: a day it was on, in a house with one",
  "room_rules:outdoor_attributed": "Decks and patios count as outdoors: a receiver out there named where a device outside was",
  "room_rules:walls_used": "Wall materials: a day the learnt correction placed devices",
  "wall_fix:better": "Wall materials: the house's own test says the correction is better",
  "wall_fix:kept": "Wall materials: no better here, so the walls stay as drawn",
  "wall_fix:too_few": "Wall materials: too few spots to test",
  "wall_fix:no_walls": "Wall materials: too few readings cross a wall to learn",
  "linked_doors:door_open_nonmetal": "A linked door not of metal read open, so it cost nothing (days)",
  "linked_doors:window_open_nonmetal": "A linked window not of metal read open, so it cost nothing (days)",
  "linked_doors:door_inverted": "A linked door whose sensor reads backwards, read the right way round (days)",
  "linked_doors:window_inverted": "A linked window whose sensor reads backwards, read the right way round (days)",
  "linked_doors:door_cover_open": "A door linked to a cover (an opener) read open (days)",
  "linked_doors:window_cover_open": "A window linked to a cover read open (days)",
  "room_connections:better": "Room connections: the house's own test says they make rooms better",
  "room_connections:kept": "Room connections: no better here, so not used",
  "room_connections:too_few": "Room connections: too few spots to test",
  "room_connections:held_far": "Room connections: held back a move between rooms not next to each other (another room between, or no way known)",
  "room_connections:held_see": "Room connections: held back a move between rooms only seen into (a loft), or too far apart to walk in the time",
  "room_connections:add": "Room connections: the owner added a link between two rooms",
  "room_connections:add_divider": "Room connections: the owner added an open-plan divider",
  "room_connections:set": "Room connections: the owner turned a link on or off or changed its kind",
  "room_connections:remove": "Room connections: the owner removed a link",
  "room_connections:reset": "Room connections: the owner put a changed link back to what PadSpan worked out",
  "adaptive:moved": "Adaptive learning: learned a move between rooms",
  "adaptive:flicker": "Adaptive learning: told a flicker from a move",
  "adaptive:held_back": "Adaptive learning: held back in a room often wrong (days)",
  "radio_check:named_two": "Receivers doubted by two tests (days)",
  "radio_check:named_strong": "Receivers doubted by one very strong test (days)",
  "radio_check:one_test": "Receivers only one test doubted, not named (days)",
  "location_line:shown": "Location checks line shown", "location_line:go": "Location checks line: its button pressed",
  "location_line:hidden": "Location checks line hidden for 7 days",
  "switched_off:shown": "Switched-off receiver reminder shown", "switched_off:back_on": "Switched-off receiver turned back on",
  "switched_off:keep_off": "Switched-off receiver kept off",
  "auto_points_card:shown": "Told about the points PadSpan took itself", "auto_points_card:stop": "Stopped PadSpan taking points itself",
  "auto_points_card:keep": "Left PadSpan taking points itself",
  "aged_points:none": "Calibration points: all taken with today's receivers", "aged_points:some": "Calibration points: some taken with other receivers",
  "aged_points:half_up": "Calibration points: half or more taken with other receivers",
  "closed_doors:held": "Closed doors are walls: a shut door turned a move between rooms from next door to far (once per device, door and closing)",
  "closed_doors:not_alone": "Closed doors are walls: a day a door with a sensor had another way beside it, so shutting it changes nothing (days)",
  "floor_unsure:placed": "Floor unsure: the house's own devices with a spot, a poll each (with the signal map)",
  "floor_unsure:unmeasured": "Floor unsure: of those, shown in a room under or over rooms the signal map never measured whose floor's receivers hear them as well, a poll each",
  "floor_unsure:changed": "Floor unsure: each time that came or went for one of them (how steady it is)",
  "robot_dwell:clean_stops_0": "A clean with no beacon stop", "robot_dwell:clean_stops_1_3": "A clean with 1 to 3 beacon stops",
  "robot_dwell:clean_stops_4_8": "A clean with 4 to 8 beacon stops", "robot_dwell:clean_stops_9_up": "A clean with 9 or more beacon stops",
  "robot_dwell:clean_points_0": "A clean that added no calibration point", "robot_dwell:clean_points_1_5": "A clean that added 1 to 5 calibration points",
  "robot_dwell:clean_points_6_20": "A clean that added 6 to 20 calibration points", "robot_dwell:clean_points_21_up": "A clean that added 21 or more calibration points",
  "robot_dwell:clean_no_level": "A clean whose readings add nothing: no level picked",
  "robot_dwell:earlier_looked": "Looked at earlier cleans: some had points to give", "robot_dwell:earlier_none": "Looked at earlier cleans: none had points to give",
  "robot_dwell:earlier_points_0": "An earlier clean added: no points", "robot_dwell:earlier_points_1_5": "An earlier clean added: 1 to 5 points",
  "robot_dwell:earlier_points_6_20": "An earlier clean added: 6 to 20 points", "robot_dwell:earlier_points_21_up": "An earlier clean added: 21 or more points",
  "robot_dwell:link_refused": "A clean's beacon readings kept out: recorded on the map as it lined up before a floor's move",
  "robot_dwell:take_back_not_backed_up": "A clean's points found not good taken out with no backup (none could be made)",
  poll_skipped_busy: "Skipped an update: the last one was still running",
  poll_loop_moved_off: "Moved the per-device work off Home Assistant's loop after a slow update",
  client_screen_seen: "Screens seen", companion_tx_sent: "Phone app set to broadcast (setup wizard)",
  findmy_linked: "Find My tag linked to its owner", findmy_linked_slow: "Find My tag linked, but slowly",
  findmy_missed_ambiguous: "Find My tag not linked: two possible owners",
  findmy_missed_elsewhere: "Find My tag not linked: owner elsewhere",
  findmy_missed_no_candidate: "Find My tag not linked: no owner nearby",
  findmy_back_on_day_key: "Find My tag back on its daily key",
  findmy_moved_back: "Find My tag went back to an earlier address",
  findmy_moved_back_addrs: "Links undone when a Find My tag went back",
  label_link_linked: "A name moved to a device's new address, on screen",
  label_link_asked: "Asked whether a new address is a named device",
  label_link_held: "Held a question back: one a day for each device, none for a week after a No",
  label_link_yes: "Answered yes: same device", label_link_no: "Answered no: a different device",
  label_link_undone: "Undid a name's move to a new address",
  label_link_wrong_after_undo: "An undone move proved wrong: both addresses heard at once",
  label_link_old_back: "A name went back by itself: the old address came back",
  label_link_capped: "A very large home reached the cap on a name's search, so it waited a turn",
  forensics_query: "Ran a Forensics search", free_pro_card_shown: "Saw the free-Pro card",
  getting_started_shown: "Saw the Getting Started card", house3d_opened: "Opened the 3D house", house3d_scan_size: "Furnish: a piece sized to a room scan's", house3d_scan_fill: "Furnish: a room filled with a room scan's guess",
  "house3d_look:classic": "Live Aboard: picked Classic as a screen's look", "house3d_look:studio": "Live Aboard: picked Studio as a screen's look",
  "house3d_look:theme": "Live Aboard: picked a Showcase theme as a screen's look", "house3d_look:sun": "Live Aboard: turned on By the sun (a look after sunset)",
  "house3d_rooms:list": "Live Aboard: went to a room from Rooms ▾", "house3d_rooms:chip": "Live Aboard: went to a room from a room chip",
  house3d_room_set: "Furnish: placed a room set",
  "house3d_finish:drawn": "Live Aboard: drew a house with floors or walls chosen in Furnish",
  "house3d_finish:floor:wood": "Furnish: a room's floor set to wood", "house3d_finish:floor:light_wood": "Furnish: a room's floor set to light wood",
  "house3d_finish:floor:tile": "Furnish: a room's floor set to tile", "house3d_finish:floor:stone": "Furnish: a room's floor set to stone",
  "house3d_finish:floor:carpet": "Furnish: a room's floor set to carpet", "house3d_finish:floor:concrete": "Furnish: a room's floor set to concrete",
  "house3d_finish:wall": "Furnish: a room's wall colour chosen", "house3d_finish:one_wall": "Furnish: one wall given a colour of its own",
  "house3d_finish:outside": "Furnish: a floor's outside wall colour chosen",
  "house3d_walk:start": "Live Aboard: started a walk-through", "house3d_walk:keys": "Live Aboard: walked with the keys",
  "house3d_walk:stick": "Live Aboard: walked with the on-screen stick", "house3d_walk:drag": "Live Aboard: looked round by dragging, walking",
  "house3d_walk:stairs": "Live Aboard: walked up or down the stairs to another floor",
  // "Where your house is" (telemetry.HOUSE3D_COMPASS_EVENTS, 2026-12-22): the card a hold on the compass opens.
  "house3d_compass:opened": "Live Aboard: opened Where your house is (a hold on the compass)",
  "house3d_compass:north_saved": "Live Aboard: saved north from Where your house is",
  "house3d_compass:copied": "Live Aboard: copied Home Assistant's latitude and longitude",
  "house3d_compass:go_ha": "Live Aboard: went to Home Assistant's General settings (its home location)",
  "house3d_compass:go_bridge": "Live Aboard: went to Settings → Tracking → GPS Bridge",
  // Live Aboard's bottom bar and How it works (telemetry.HOUSE3D_BAR_EVENTS, 2026-12-24): each button, one word each.
  "house3d_bar:cut": "Live Aboard bar: Walls Cut", "house3d_bar:up": "Live Aboard bar: Walls Up", "house3d_bar:down": "Live Aboard bar: Walls Down",
  "house3d_bar:glass": "Live Aboard bar: Walls Glass", "house3d_bar:roof": "Live Aboard bar: Roof (Auto or Off)",
  "house3d_bar:floor_up": "Live Aboard bar: ▲ the floor above", "house3d_bar:floor": "Live Aboard bar: the floor's name (its sheet)",
  "house3d_bar:floor_down": "Live Aboard bar: ▼ the floor below", "house3d_bar:all": "Live Aboard bar: All floors",
  "house3d_bar:explode": "Live Aboard bar: ⇕ Explode", "house3d_bar:walk": "Live Aboard bar: Walk",
  "house3d_bar:iso": "Live Aboard bar: Iso", "house3d_bar:top": "Live Aboard bar: Top", "house3d_bar:turn": "Live Aboard bar: ⟳ 90°",
  "house3d_bar:fit": "Live Aboard bar: Fit", "house3d_bar:views": "Live Aboard bar: Views ▾ opened",
  "house3d_bar:walls_menu": "Live Aboard bar (narrow): Walls ▾ opened", "house3d_bar:view_menu": "Live Aboard bar (narrow): View ▾ opened",
  "house3d_bar:full": "Live Aboard bar: full screen", "house3d_bar:plan_3d": "Live Aboard bar (Furnish, narrow): 3D",
  "house3d_bar:plan": "Live Aboard bar (Furnish, narrow): Plan",
  "house3d_help:views:wall": "Live Aboard: How it works from Views ▾, on a wall", "house3d_help:views:touch": "Live Aboard: How it works from Views ▾, by touch",
  "house3d_help:views:mouse": "Live Aboard: How it works from Views ▾, with a mouse", "house3d_help:show:wall": "Live Aboard: How it works from the ⋯ list, on a wall",
  "house3d_help:show:touch": "Live Aboard: How it works from the ⋯ list, by touch", "house3d_help:show:mouse": "Live Aboard: How it works from the ⋯ list, with a mouse",
  "house3d_help:homes:wall": "Live Aboard: How it works from This screen (regrouped Atlas), on a wall", "house3d_help:homes:touch": "Live Aboard: How it works from This screen (regrouped Atlas), by touch",
  "house3d_help:homes:mouse": "Live Aboard: How it works from This screen (regrouped Atlas), with a mouse",
  "house3d_wall_draw:high": "Wall: every pixel, always",
  "house3d_wall_draw:high_still": "Wall: every pixel, less while moving",
  "house3d_wall_draw:high_capped": "Wall: about 1440p, always",
  "house3d_wall_draw:low": "Wall: Low quality",
  "house3d_fallback:context_lost": "3D house fell back: the browser dropped 3D graphics",
  "house3d_fallback:load": "3D house fell back: its files didn't load",
  house3d_context_restored: "3D house: graphics given back after the browser took them",
  "ui_error_kind:patch": "Panel error: a live map's update threw and was caught (its dots stood still)",
  irk_added: "Added a phone key (IRK)", irk_cache_cleared: "Phone keys reloaded after a change",
  irk_resolved: "A phone's changing address recognised", irk_unresolved_rpa: "A changing address no key recognised",
  irk_validate: "Checked a phone key", light_placed: "Placed a light", lights_tour_opened: "Opened the Atlas tour",
  lights_tour_completed: "Finished the Atlas tour", lights_tour_dismissed_early: "Left the Atlas tour early",
  lost_and_found_pruned: "Old unknown devices tidied away", map_placement_committed: "Placed a floor plan",
  map_placement_refused: "A floor plan placement was refused", mqtt_publish_failed: "MQTT publish failed",
  point_align_applied: "Lined up a map by points", pro_invite_later: "Free Pro year: chose Later",
  scan_mode_flip_auto: "A receiver switched to auto scanning", scan_mode_flip_pinned: "A receiver's scan mode pinned",
  tagged_arrived: "Tagged device arrived home", tagged_departed: "Tagged device left home",
  vacation_resumed: "Vacation Mode resumed after a restart", wall_placed: "Drew a wall", wall_removed: "Removed a wall",
  vacation_rule_max_lights: "Vacation Mode held a light back (most lights on at once)", vacation_anchor_on: "Vacation Mode kept an evening light on",
  vacation_rule_max_on: "Vacation Mode turned a light off (longest on)",
  setup_done: "Finished the guided Setup", vacation_preview: "Looked at the Vacation Mode preview", vacation_preview_empty: "Vacation Mode preview had nothing to show",
  companion_ids_unreadable: "A phone's beacon ID couldn't be read", device_identity_refused: "A device key already belonged to another device",
  "view_link:kept": "A ?view= link opened its tab", "view_link:forensics_off": "A ?view= link went to the menu (Forensics off)",
  "view_link:edition": "A ?view= link went to the menu (not in this edition)",
  "ha_sidebar:hidden": "Hid Home Assistant's sidebar", "ha_sidebar:shown": "Brought the sidebar back",
  "weather_note:warning_ignored": "Weather: a leak sensor chosen as the warning, ignored",
  "weather_note:sensor_overruled": "Weather: a wet rain sensor under clear sky, ignored",
  "weather_note:sensor_stale": "Weather: a rain sensor that stopped reporting, ignored",
  "weather_note:sensor_stuck": "Weather: a rain sensor stuck on wet, ignored",
  wizard_calib_step_setup: "Calibration wizard: setup", wizard_calib_step_model: "Calibration wizard: house model",
  wizard_calib_step_roam: "Calibration wizard: walk around", wizard_calib_step_tune: "Calibration wizard: tune",
  wizard_calib_step_finish: "Calibration wizard: finished", wizard_calib_exited_early: "Calibration wizard: left early",
  wizard_maps_step_upload: "Maps wizard: upload a plan", wizard_maps_step_scale: "Maps wizard: set the scale",
  wizard_maps_step_rooms: "Maps wizard: rooms", wizard_maps_step_scanners: "Maps wizard: receivers",
  wizard_maps_step_finish: "Maps wizard: finished", wizard_maps_exited_early: "Maps wizard: left early", wizard_maps_step_floors: "Maps wizard: floor heights",
  wizard_tiers_step_free: "Editions tour: Free", wizard_tiers_step_ladder: "Editions tour: compare",
  wizard_tiers_step_upgrade: "Editions tour: upgrade", wizard_tiers_completed: "Editions tour: finished",
  wizard_la_opened: "3D house setup: opened", wizard_la_finished: "3D house setup: finished",
  menu_more_tools_open: "Opened More tools in the menu",
  cal_results_opened: "Opened Calibration Results",
  // A floor Calibration could put no point on: the word's meaning changed on 2026-12-22, so each is named for its own.
  calib_floor_unmeasured: "Calibration: a floor plan with no scale yet (older versions)",
  calib_floor_no_rooms: "Calibration: a floor with no rooms and no plan with a scale",
  rooms_page_edit: "Rooms page: a colour, ceiling height or split level saved",
};
// The walls' learnt correction by class, in bands of dB (telemetry.WALL_FIX_CLASSES and WALL_FIX_BANDS hold the same).
for (const [c, cw] of [["interior", "inside walls"], ["exterior", "outside walls"], ["glass", "glass"], ["masonry", "brick and concrete"],
                       ["metal", "metal"], ["other", "walls with their own number"]]) {
  for (const [b, bw] of [["down_big", "4 dB or more below"], ["down", "1 to 4 dB below"], ["flat", "within 1 dB of"], ["up", "1 to 4 dB above"],
                         ["up_big", "4 dB or more above"]]) {
    W_EVENT[`wall_fix:${c}_${b}`] = `Wall materials: ${cw} learnt ${bw} what was drawn`;
  }
}
// The opt-in made complete for the stable after 0.38.360 (2026-12-25; telemetry.py OPTIN_COMPLETE_EVENTS): their words.
Object.assign(W_EVENT, {
  "atlas_layout_src:house": "Atlas: a page on the house's own layout setting", "atlas_layout_src:link": "Atlas: a page on the screen's own ?layout= link",
  "overview_turn:pressed": "Overview: ⟳ 90° pressed", "overview_turn:opened_turned": "Overview: opened turned, as the browser kept it",
  "overview_turn:tracker_turned": "Live Tracker: drawn turned with the Overview",
  "key_reader:armed": "Key reader: Add a phone pressed", "key_reader:offer": "Key reader: a phone's key offered, not heard on the air now",
  "key_reader:offer_verified": "Key reader: a key offered, heard on the air now",
  "key_reader:offer_refused_not_armed": "Key reader: a key refused, PadSpan was not waiting",
  "key_reader:offer_refused_invalid": "Key reader: a key refused, unreadable", "key_reader:offer_refused_not_an_irk": "Key reader: a key refused, a beacon's id",
  "key_reader:saved": "Key reader: a key saved", "key_reader:saved_again": "Key reader: a key PadSpan already had, saved again",
  "key_reader:save_backup_failed": "Key reader: a save refused, the backup failed", "key_reader:save_refused": "Key reader: a save refused by the key store",
  "key_reader:person_new": "Key reader: a Home Assistant person made", "key_reader:tracker_now": "Key reader: the person's tracker given at once",
  "key_reader:tracker_later": "Key reader: the tracker left for when the phone is heard", "key_reader:tracker_none": "Key reader: no tracker given",
  "key_reader:tracker_given": "Key reader: a tracker left for later, given",
  "key_reader:board_armed": "Key reader board: armed", "key_reader:board_refused_offline": "Key reader board: refused, it was offline",
  "key_reader:board_profile_set": "Key reader board: profile set to Heart Sensor", "key_reader:board_advertising_on": "Key reader board: advertising turned on",
  "key_reader:board_identity_refreshed": "Key reader board: a new identity given",
  "key_reader:board_offer": "Key reader board: a key offered, not heard on the air now", "key_reader:board_offer_verified": "Key reader board: a key offered, heard on the air now",
  "key_reader:board_no_irk": "Key reader board: a phone paired without sharing its key", "key_reader:board_problem": "Key reader board: a call to the board failed",
  "key_reader:board_restored": "Key reader board: what PadSpan changed put back",
  "key_reader:board_stop_put_back": "Key reader board: a put-back as Home Assistant stopped", "key_reader:board_stop_cut": "Key reader board: a put-back cut short as Home Assistant stopped",
  "key_reader:pasted_offer": "Pasted key: offered", "key_reader:pasted_offer_keychain": "Pasted key: offered from the Mac's Keychain text",
  "key_reader:pasted_refused": "Pasted key: refused",
  "app_page:opened": "iPhone app: its page opened",
  "lidar_walk:started": "Walk for true positions: started", "lidar_walk:start_refused_no_scan": "Walk: start refused, not a room scan",
  "lidar_walk:start_refused_not_placed": "Walk: start refused, the scan not placed", "lidar_walk:start_refused_line_up_here": "Walk: start refused, the scan moved to another floor and not lined up there",
  "lidar_walk:stop_refused_line_up_here": "Walk: Stop refused, the scan moved to another floor and not lined up there", "lidar_walk:start_refused_unknown_device": "Walk: start refused, the phone not heard",
  "lidar_walk:saved_1_5": "Walk saved: 1 to 5 points", "lidar_walk:saved_6_20": "Walk saved: 6 to 20 points", "lidar_walk:saved_21_up": "Walk saved: 21 points or more",
  "lidar_walk:saved_none": "Walk saved: no point", "lidar_walk:off_floor": "Walk saved: some places left out, off the scan's floor",
  "lidar_walk:stop_refused_not_ready": "Walk: Stop refused, PadSpan loading", "lidar_walk:stop_refused_not_placed": "Walk: Stop refused, the scan not placed",
  "lidar_walk:stop_refused_no_scan": "Walk: Stop refused, the scan gone", "lidar_walk:backup_failed": "Walk: Stop refused, the backup failed",
  "lidar_walk:ended_silent": "Walk ended unsaved: the app silent an hour", "lidar_walk:ended_replaced": "Walk ended unsaved: a new walk of the same phone",
  "lidar_walk:ended_failed": "Walk ended: its save failed partway", "lidar_walk:arkit_read": "iPhone app: a scan's placement read again",
  "robot_cleanup:walk_removed": "Cleanup card: a LiDAR walk removed",
  "cal_backup:refused": "A press refused: calibration's backup could not be made", "cal_backup:map_delete_refused": "A map's delete refused: no backup",
  "cal_backup:undo_refused": "A robovac's Undo refused: no backup", "cal_backup:map_delete_not_loaded": "A map's delete refused: calibration still loading",
  "robot_dwell:signal_cut_tag_off": "A clean whose tag came off: its signal map cut at the last reading with it on",
  "robot_dwell:dock_left_out": "...and its dock readings left out", "robot_dwell:begun_under_alarm": "A clean begun under the fell-off alarm: counted from back on",
  "phone_tags:replaced": "Old phone tags replaced at the update (tags, once)", "id_rename:renamed": "Phones' entities moved off ids made from their key", "id_rename:aside": "Phones' entities set aside (the id was taken)",
  "id_rename:devices": "Devices changed by that move",
  // Words that showed tidied before (the audit's C1).
  "preset_bar:set_empty": "Preset bar: Whole house Set found nothing to remember",
  "preset_bar:refused:set": "Preset bar refused: Whole house Set", "preset_bar:refused:delete": "Preset bar refused: Whole house Delete",
  "preset_bar:refused:apply": "Preset bar refused: Whole house Apply", "preset_bar:refused:vacation": "Preset bar refused: Vacation Mode",
  "preset_bar:refused:look_apply": "Preset bar refused: a look's Apply", "preset_bar:refused:look_save": "Preset bar refused: a look's Save current",
  "preset_bar:refused:look_delete": "Preset bar refused: a look's Delete",
  "overview_ui:alarm_pill": "Overview: the phone's alarm pill opened", "overview_ui:flat_zoom_wheel": "Overview: Flat map zoomed by the wheel",
  "overview_ui:flat_zoom_pinch": "Overview: Flat map zoomed by a pinch", "overview_ui:flat_zoom_keys": "Overview: Flat map zoomed by keys",
  "overview_ui:flat_zoom_button": "Overview: Flat map zoomed by a button", "overview_ui:flat_place_position": "Overview: a Flat-map device placed by its position",
  "overview_ui:flat_place_room": "Overview: a Flat-map device placed by its room",
  "house3d_names:laid": "Live Aboard: names laid out", "house3d_names:grouped": "Live Aboard: a chip for names on each other",
  "house3d_names:opened": "Live Aboard: a names chip opened", "house3d_names:crowded": "Live Aboard: names that could not all be kept apart",
  "house3d_rest:bars_back": "Live Aboard: a wall back at rest with its bars",
  "team_switch:off_kept": "Power team: someone else's off left standing", "team_switch:bulb_left_off": "Power team: a bulb turned off by hand left off",
  "reading_reported:shown": "A steady temperature shown: its sensor still reports",
});
for (const [k, kw] of [["alarm", "An alarm's notice"], ["robovac", "The robovac's beacon notice"], ["vacation", "Vacation Mode's notice"]]) {
  for (const [r, rw] of [["sent", "reached a target"], ["shown", "shown only in Home Assistant at first"], ["none", "shown nowhere"], ["later", "waited for the start"]]) {
    W_EVENT[`house_notice:${k}:${r}`] = `${kw} ${rw}`;
  }
}
// Whether Claude can read plans (plan_ai.unlock_event): plan_build_unlock and env.ai.claude.
const W_UNLOCK = { opus: "Claude Opus (unlocked)", fable: "Claude Fable (unlocked)", other: "another Claude tier (unlocked)", not_anthropic: "not Anthropic's integration (locked)", below_opus_5_5: "below Opus 5.5 (locked)", unknown_model: "model unknown (locked)", sources_disagree: "model names disagree (locked)", no_ai_task: "no AI Task (locked)" };
// Getting to a map (env.mapping, ai_wizard.py): each field's words, and env.ai's Claude words beside them.
const W_WIZARD_STEP = { intro: "the intro", trial: "the trial", connect: "Connect Claude", consent: "the consent", scale_read: "reading the scale",
  scale_check: "checking the scale", scale_guided: "measuring the scale", floor_pick: "picking a floor", rooms_read: "reading the rooms",
  rooms_check: "checking the rooms", saved: "the rooms saved", next_floor: "the next floor", handoff: "the hand-off" };
const W_MAPPING = {
  stuck: { plan_no_rooms: "a plan, no rooms drawn", rooms_no_receivers: "rooms, no receivers placed", receivers_no_calibration: "receivers, not calibrated", none: "set up (used the AI helper)" },
  plan_age: { lt1d: "plan under a day old", "1_7d": "plan 1–7 days old", "8_30d": "plan 8–30 days old", "31_90d": "plan 31–90 days old", gt90d: "plan over 90 days old" },
  wizard: { not_admin: "not an administrator", not_live: "Sample mode, not their own house", wall_screen: "a wall screen", edition: "Bright (Atlas only)",
    has_rooms: "has rooms already", no_plan: "no plan inside the house", age_unknown: "plan's age not known", plan_too_new: "plan under 7 days old", not_struggled: "hasn't yet left the scale or rooms step unfinished",
    dismissed: "said don't ask again", undone: "took the helper's rooms back", snoozed: "said not now", tool_used: "already used Line up or Rooms from plans",
    no_pro_path: "no Pro and no trial left", no_scale: "plan has no scale yet", offer: "would be offered the helper" },
  wizard_state: { never: "helper never shown", offered: "helper shown", opened: "helper opened", finished: "finished the helper", dismissed: "said don't ask again",
    snoozed: "said not now", undone: "took the helper's rooms back" },
  wizard_done_age: { lt7d: "finished under 7 days ago", "7_30d": "finished 7–30 days ago", gt30d: "finished over 30 days ago" },
  claude: Object.fromEntries(Object.entries(W_UNLOCK).map(([k, v]) => [k, `Claude: ${v}`])),
  claude_available: { yes: "a usable Claude set up but not chosen" },
};
// The AI rooms helper's own counts (telemetry.AI_WIZARD_EVENTS).
const W_WIZ_SURFACE = { overview: "the Overview card", getting_started: "Getting started", setup: "Setup", maps_wizard: "the Mapping wizard", plans_tool: "the Plans tool" };
const W_WIZ_OUTCOME = { finished: "rooms saved", dismissed: "don't ask again", snoozed: "not now", came_back: "came back to it", undone: "rooms taken back",
  area_created: "a Home Assistant area added", area_failed: "a Home Assistant area couldn't be added",
  with_rooms: "opened again on a house with rooms (the next floor, or a read left part-way)", after_undo: "opened again after its Undo",
  edits_back: "came back to a rooms list with the person's changes kept", zoomed: "zoomed the plan to measure",
  struggled_later: "Setup's scale or rooms step met again on a later visit, unfinished (Setup and the Mapping wizard offer the helper from now)",
  struggled_left: "back on Setup after opening its scale or rooms step, unfinished (Setup and the Mapping wizard offer the helper from now)",
  undo_from_setup: "rooms taken back from Setup's Draw the rooms row", undo_from_settings: "rooms taken back from Settings → AI",
  undo_next_again: "after its Undo, tried again", undo_next_by_hand: "after its Undo, drew the rooms by hand" };
const W_WIZ_FAIL = { no_credit: "out of credit", unreachable: "Claude couldn't be reached", out_of_time: "stopped part-way", bad_answer: "answers not usable",
  refusal: "Claude declined", no_media: "media folder", daily_cap: "ten readings a day", backup_failed: "no safety backup", changed_since: "plan or rooms changed" };
const W_WIZ_AI = { no_ai_task: "no AI Task", not_anthropic: "not Anthropic's integration", below_opus_5_5: "below Opus 5.5", unknown_model: "model unknown",
  sources_disagree: "model names disagree", available_unchosen: "a usable Claude not chosen", ok: "ready", chosen: "chose a usable Claude",
  check_again: "pressed Check again", became_ok: "became ready" };
const W_WIZ_LINK = { guide: "the guide", console: "the Anthropic Console", ha_add: "add Anthropic in Home Assistant", ha_anthropic: "the Anthropic integration",
  ha_areas: "Home Assistant's Areas" };
const W_WIZ_CHECK = { ok: "passed", no_credit: "the Anthropic account is out of credit", unreachable: "Claude couldn't be reached", no_media: "media folder", error: "another error (went on)", not_ready: "no usable AI Task" };
const W_WIZ_SCALE_NOTICE = { shown: "shown", checked: "the person checked the scale", dismissed: "the person said the scale is right", elsewhere: "sent to Mapping's Measure (things in metres sit on the scale)", reprojected: "the rooms redrawn at the new scale (no new read)" };
const W_WIZ_SCALE_SIGN = { rooms: "room sizes for their names", printed: "a printed measurement Claude read" };
const W_ROOMS_BAND = { "0": "no rooms", "1": "1 room", "2_3": "2–3 rooms", "4_6": "4–6 rooms", "7_12": "7–12 rooms", gt12: "over 12 rooms" };
const W_NAME_SOURCE = { area_exact: "after a Home Assistant area (same name)", area_abbrev: "after a Home Assistant area (abbreviated)",
  printed: "as printed on the plan", typed: "by typing", picked_area: "by picking an area" };
const W_SCALE_PATH = { printed_checked: "printed measurements Claude read, across and down agreeing (offered with Yes picked)",
  printed_unchecked: "a printed measurement Claude read but couldn't double-check (the person measures first)",
  none_found: "no printed measurement Claude could read", guided: "one measurement by the person", already_set: "the plan had a scale already",
  reused: "Claude's earlier reading of the same plan offered again (no new read)" };
const W_SCALE_CHECK = { yes: "the person said yes", corrected: "the person corrected the number", guided_instead: "the person measured something themselves instead",
  looked: "the person looked at a reading Claude couldn't double-check" };
const W_SCALE_TAKEN = { measured: "the person's own line", used_reading: "Claude's double-checked reading (Use it)", asked_claude: "the person asked Claude to look (a paid read)" };
const W_SCALE_AXES = { two: "across and down", one: "one direction", none: "none" };
const W_SCALE_SAVE = { done: "saved", already_placed: "refused, the plan had a scale already", points_on_plan: "refused, calibration spots on the plan",
  plan_changed: "refused, the plan picture changed", no_picture_size: "refused, the plan picture has no size on record", backup_failed: "refused, no safety backup", floor_unknown: "refused, floor not known" };
const W_SCALE_UNDO = { done: "taken back", changed_since: "refused, something added since", failed: "failed" };
const W_SCALE_PCT = { lt1: "under 1 %", "1_3": "1–3 %", "3_10": "3–10 %", gt10: "over 10 %" };
const W_GS_STEP = { upload: "add a floor plan", scale: "set the scale", floors: "floor heights", rooms: "draw rooms", scanners: "place receivers",
                    phone: "track a phone or watch", calibrate: "calibrate", positioned: "see devices placed" };
const W_WEATHER = { still: "nothing falling", light_rain: "light rain", heavy_rain: "heavy rain", light_snow: "light snow",
                    heavy_snow: "heavy snow", condition: "the weather's condition", rain_sensor: "a rain sensor", none: "no weather source" };
const W_WALL_KIND = { kiosk: "as a wall screen (kiosk link)", fullscreen_idle: "full screen, left alone (a wall)",
                      fullscreen_used: "full screen, in use", windowed: "in a window", fullscreen: "full screen", stuck: "stuck on the old version" };

// Add-ons (addon_report.py, telemetry.ADDON_EVENTS; the Add-ons section): word("addons", "<list>:<word>").
// The places whose offer links to the site (telemetry.ADDON_BUY_PLACES): their clicks per offer, even at none.
const W_ADDON_BUY_PLACES = ["licence_card", "power_teams", "team_card", "c4local_card"];
const W_ADDONS = {
  addon: { audio: "Audio", alarm: "Alarm & security", wifi: "Wi-Fi coverage", climate: "Climate & air quality", timetravel: "Full house activity",
    vacation: "Vacation Mode & presets", looks: "Looks pack", forensics: "Forensics", insights: "Presence insights",
    maps: "Advanced map creation", lighting: "Advanced smart lighting", vacuum: "Robot vacuum", energy: "Energy",
    c4local: "OS 2 Local for Control4" },
  licence: { free: "Free", trial: "Pro trial", pro_year: "Pro, a year", pro_pass: "Pro, a two-year pass", pro_life: "Pro for life",
    pro_tester: "Pro, a tester's or a free year", bright: "Bright (Atlas only)", addon: "An add-on key", lapsed_trial: "Trial ended",
    lapsed_pro: "Pro ended", lapsed_bright: "Bright ended", lapsed_addon: "Add-on key ended" },
  days: { gt365: "over a year", "91_365": "3–12 months", "30_90": "1–3 months", lt30: "under 30 days", grace: "in its grace",
    ended: "ended", unknown: "not known" },
  place: { licence_card: "the licence card", busy_times: "Busy Times", locate: "Locate", door_openers: "the doors and openers card",
    emergency_test: "the emergency lights test", themes: "Themes", showcase: "Showcase", forensics: "Forensics",
    power_teams: "Settings' power teams", team_card: "a power team's card", light_design: "the Atlas builder's light design tools (WLED strips, shapes …)",
    vacuum_import: "importing the robovac's map", features: "Settings → Features",
    c4local_card: "OS 2 Local for Control4's card (Settings, the Overview)" },
  key: { entered: "a key entered", addon: "an add-on key", pro: "a Pro key", pro_from_addon: "a Pro key where an add-on key was",
    needs_update: "PadSpan too old for the key", invalid: "not a valid key", refused: "refused for another reason" },
  sale: { before: "before the sale", sale_w1: "in the sale's week 1", sale_w2: "in the sale's week 2", sale_w3: "in the sale's week 3",
    sale_w4: "in the sale's week 4", sale_w5: "in the sale's week 5", sale_w6: "in the sale's week 6", after: "after the sale" },
  card: { shown: "shown", clicked: "its link opened", dismissed: "No thanks" },
  moved: { emergency_test: "The emergency lights test", power_teams: "Power teams", circadian: "Lights following the day",
    lidar: "A LiDAR room scan", robot_vacuum: "The robovac's features" },
  market: { alarm: "alarm panels", garage: "garage openers", gate: "gate openers", emergency: "emergency lights",
    temp: "temperature sensors", humidity: "humidity sensors", co2: "CO₂ sensors", wled: "WLED devices", teams: "power teams",
    colour_bulbs: "colour bulbs", vacuum: "robovacs" },
  audio: { control4: "Control4", crestron: "Crestron", savant: "Savant", russound: "Russound", nuvo: "NuVo", monoprice: "Monoprice",
    xantech: "Xantech", triad: "Triad", denon: "Denon", yamaha: "Yamaha", anthem: "Anthem", sonos: "Sonos", heos: "HEOS",
    music_assistant: "Music Assistant", cast: "Google Cast", bluesound: "Bluesound", linkplay: "LinkPlay", wiim: "WiiM",
    squeezebox: "Squeezebox", snapcast: "Snapcast", bang_olufsen: "Bang & Olufsen" },
  c4_os: { 2: "2", 3: "3", other: "another", unknown: "not known" },
  c4_entry: { loaded: "running", setup_error: "failed to set up", setup_retry: "retrying its setup", not_loaded: "not loaded",
    other: "another state" },
  wifi: { utopia: "UniFi Utopia", unifi: "UniFi Network" },
  history: { none: "no history kept", lt7d: "under 7 days of history", "7_13d": "7–13 days of history", "14_30d": "14–30 days of history",
    gt30d: "over 30 days of history" },
  plans: { picture: "a picture", sketch: "a sketch", blank: "a blank floor", scan: "a LiDAR scan" },
};

function tidy(k) {
  const s = String(k).replace(/[_:/]+/g, " ").trim();
  return s ? s[0].toUpperCase() + s.slice(1) : String(k);
}

/** What a report name means, in words. `kind` says which list it comes from. */
// What each report field is, for "Everything else in the reports" (a field
// missing here shows its own name, tidied).
const W_FIELD = {
  beacon_positions: "Beacons placed on a plan", scanner_positions: "Receivers placed on a plan",
  ble_max_age_s: "Oldest advert the live view takes (s)", object_history_days: "Days an unknown device stays in history",
  calibration_auto_points: "Calibration points PadSpan added itself", coverage_floor_active: "A weakest-signal floor is set",
  floors_with_height: "Floors given a real height", rooms_with_height: "Rooms given their own height", scanners_with_z: "Receivers given a mounting height",
  wall_classes: "Signal walls, by kind", linked_walls: "Doors and windows linked to a sensor, by kind",
  inverted_walls: "Linked doors and windows whose sensor reads backwards", nested_rooms: "Rooms drawn inside another room", outdoor_rooms: "Decks and patios on the house's floors, open or covered",
  geometry_fault_unplaced: "Plans with no placement", geometry_fault_unreadable: "Plans whose placement can't be read",
  geometry_no_world_frame: "Placements on disk but no scale to draw them", maps_divergent: "Plans whose two room records disagree",
  room_footprint_oversized: "Rooms bigger than their plan", room_footprint_undersized: "Rooms smaller than their plan",
  guest: "Guest tags", vacation: "Vacation Mode", room_walk: "Calibration: Walk a room", heldout: "Held-out accuracy (calibration)",
  room_connections: "Room connections: links by kind, derived or the owner's, and the house's own test",
  has_any_identity: "Any phone identity set up", irks_total: "Phone keys in all", irks_by_source: "Phone keys, by where they came from",
  irks_resolving_by_source: "Phone keys that work, by where they came from", irk_capture_boards: "irk-capture ESP32s in Home Assistant", rpas_seen: "Rotating Bluetooth addresses on the air",
  rpas_resolved: "Rotating addresses recognised", resolver_errors: "Phone-key errors", followed: "Devices followed",
  findmy: "Find My tags on the air", objects_by_kind: "Devices, by kind", outside_now: "Followed devices outside now",
  positioned_now: "Followed devices placed on the map now", placed_by: "What placed them: points, receivers, the signal map; floor_split: points and receivers on different floors", presence_cfg: "Room timing changed from the default",
  quiet_hidden: "Share hidden by quiet mode", scanner_floors: "Receivers with a minimum signal set",
  scanner_names: "Where receivers' names come from", scanner_state: "Receivers lost, off or left out",
  radars_linked: "Radars linked to a distance (Mapping, Sub-zones)",
  parked_things: "Things chosen as parked things (Parked things outside on)",
  alerts_waiting: "Alerts on Auto-detect not saved yet: why (still sent by the old rule)",
  alert_counts: "How the update saved the alerts on Auto-detect: how many, with a place or none, picked by the owner, still waiting, a target chosen outside this version's form (before the update or in an older PadSpan since), set back to Auto-detect",
  phone_tag_waiting: "Automations or scripts still naming an old phone tag (now, in bands)",
  split_levels: "Split levels (rooms raised or sunk)", room_surfaces: "Outdoor spaces paved with grey 2 ft tiles",
  temp_fresh: "Temperature sensors reporting on time",
  hw: "The machine Home Assistant runs on", maps_www: "Plans moved out of the public folder",
  cal_points_phantom_room_n: "Calibration points in a room that isn't there", entity_dup_n: "PadSpan entities duplicated (_2, _3…)",
  pinned_movers_n: "Followed devices pinned in place", usage_dropped: "Usage counts left out to fit the report",
  perf: "How hard PadSpan works the machine", runs: "PadSpan's background jobs",
};
// A field's value in words, where its own word is not plain ("field.value").
const W_FIELD_VALUE = {
  "vacation.source:last_week": "plays last week", "vacation.source:month": "monthly average",
};
function word(kind, k) {
  const key = String(k);
  const [a, b, c] = key.split(":");
  switch (kind) {
    case "feature": return W_FEATURE[key] || tidy(key.replace(/_enabled$/, ""));
    case "field": return W_FIELD[key] || tidy(key);
    case "tab": return W_TAB[key] || tidy(key);
    case "flag": return W_FLAG[key] || tidy(key);
    case "integration": return W_INTEGRATION[key] || tidy(key);
    case "receiver": return W_RECEIVER[key] || tidy(key);
    case "module": return W_MODULE[b || a] ? `${W_MODULE[b || a]}${b && a !== "WARNING" ? ` (${a.toLowerCase()})` : ""}` : tidy(b || a);
    case "view": return W_VIEW[key] || W_TAB[key] || tidy(key);
    case "stage": return W_STAGE[key] || tidy(key);
    case "tier": return W_TIER[key] || tidy(key);
    case "scan": return W_SCAN[key] || tidy(key);
    case "addons": return (W_ADDONS[a] || {})[b] || tidy(b ?? key);
    case "mapping":
      if (a === "wizard_state" && String(b).startsWith("left_")) return `left the helper at ${W_WIZARD_STEP[String(b).slice(5)] || String(b).slice(5)}`;
      return (W_MAPPING[a] || {})[b] || tidy(key);
    case "ai": return { local: "Local (stays in the house)", cloud: "Cloud (leaves the house)", unknown: "Another AI integration",
                        unready: "Chosen, but not ready" }[key] || tidy(key);
    case "overview":
      if (W_OVERVIEW[key]) return W_OVERVIEW[key];
      if (a === "screen") return W_SCREEN[b] || tidy(b);
      if (a === "screens_listed") return `Homes listing ${b} screens`;
      return tidy(key);
    case "usage": {
      if (W_EVENT[key]) return W_EVENT[key];
      if (a === "client_fps") return `Smoothness on ${W_VIEWS_PERF[b] || b}: ${W_BUCKET[c] || c}`;
      if (a === "client_heap") return `Browser memory on ${W_VIEWS_PERF[b] || b}: ${W_BUCKET[c] || c}`;
      if (a === "client_dev") return W_DEV[b] || tidy(b);
      if (a === "client_fps_view") return `Smoothness on ${W_PAGE[b] || b}: ${W_BUCKET[c] || c}`;
      if (a === "client_busy") return `Main thread busy on ${W_PAGE[b] || b}: ${W_BUSY[c] || c}`;
      if (a === "client_load") return `${W_PAGE[b] || b} first drawn in ${W_GFX_TIME[c] || c} s`;
      if (a === "overview_live") return `A poll moved a marker on the ${W_LIVE_FORM[b] || b}`;
      if (a === "atlas_poll") return `Atlas poll (${b === "3d" ? "3D" : "flat"}), each minute's median: ${W_GFX_MS[c] || c}`;
      if (a === "house3d_retry") return `3D house tried again after ${{ context_lost: "losing its graphics", slow_gpu: "being too slow", load: "its files failed" }[b] || b}: ${{ ok: "it worked", fail: "it failed" }[c] || c}`;
      if (a === "house3d_frame") return `3D house, median frame of a drawing run: ${W_GFX_MS[b] || b}`;
      if (a === "house3d_quality") return `3D house quality Auto chose: ${{ high_fast: "High (frames of 20 ms or less)", high: "High", low: "Low", flat: "the flat Atlas" }[b] || b}`;
      if (a === "house3d_rebuild") return `3D house rebuilt, its longest block: ${W_GFX_MS[b] || b}`;
      if (a === "house3d_ambient") return `3D house ${{ rain: "rain", snow: "snow", fan: "fans", people: "walking people", pulse: "motion pulses" }[b] || b} kept moving for ${W_GFX_TIME[c] || c} min`;
      if (a === "client_screen") return W_CLIENT_SCREEN[b] || tidy(b);
      if (a === "overview_shown") return (W_SCREEN[b] || tidy(b)) + " (drawn)";
      if (a === "trial_offer_shown") return `Free trial offered on ${W_SURFACE[b] || b}`;
      if (a === "trial_started") return `Free trial started from ${W_SURFACE[b] || b}`;
      if (a === "trial_failed") return `Free trial failed to start (${W_SURFACE[b] || b})`;
      if (a === "pro_invite_shown") return `Free Pro year offered on ${W_SURFACE[b] || b}`;
      if (a === "getting_started_step") return `Getting Started: ${W_GS_STEP[b] || b}`;
      if (a === "weather_shown") return `Atlas weather shown: ${W_WEATHER[b] || b}`;
      if (a === "weather_source") return `Atlas weather from ${W_WEATHER[b] || b}`;
      if (a === "wall_screen") return `${b === "atlas" ? "Sidebar Atlas" : "Panel"} ${W_WALL_KIND[c] || c}`;
      if (a === "wall_reload") return `${b === "atlas" ? "Sidebar Atlas" : "Panel"} reloaded itself after an update (${W_WALL_KIND[c] || c})`;
      if (a === "ui_error_while") return `Panel error while in ${W_TAB[b] || b}`;
      if (a === "first_room") return `First room drawn (${b === "lt15m" ? "within 15 min" : b})`;
      if (a === "photo_read") return { ok: "AI read a photo", no_ai_task: "AI photo refused: no AI Task set up",
                                        bad_answer: "AI answered with nothing usable", error: "AI photo read failed" }[b] || tidy(key);
      if (a === "stair_read") return { found: "AI found stairs on a floor plan", none: "AI found no stairs on a plan",
                                        bad_answer: "AI's stair answer unreadable", error: "AI stair read failed",
                                        no_ai_task: "AI stair read refused: no AI Task" }[b] || tidy(key);
      if (a === "stair_box") return { kept: "AI stair box kept as a staircase", dropped: "AI stair box dropped (not a staircase's size)",
                                       past_edge: "AI stair box ran past the picture (answered in another frame)" }[b] || tidy(key);
      if (a === "open_edge") return { tap: "Open edges: a stretch tapped open", all: "Open edges: a whole room opened",
                                       replaced: "Open edges: a signal wall replaced by an open edge",
                                       removed: "Open edges: a room's open edges taken back" }[b] || tidy(key);
      if (a === "rail_stamped") return { glass: "Open edge from before: its railing made its own setting",
                                          none: "Open edge from before: no railing made its own setting" }[b] || tidy(key);
      if (a === "plan_ai_session") return `Plan AI session ${{ started: "started", done: "finished", no_read: "read nothing (no answer on any plan)", cancelled: "cancelled", failed: "failed", out_of_time: "ran out of time" }[b] || b}`;
      if (a === "plan_ai_no_read") return `Plan AI session read nothing: ${{ no_media: "the media folder couldn't take the plan", no_picture: "the plans' pictures wouldn't open", unreachable: "the AI couldn't be reached", timeout: "no answer in time", bad_answer: "nothing usable in the answers" }[b] || b}`;
      if (a === "plan_ai_budget_cut") return `Plan AI's time ran out during ${{ tiles: "the light tiles", light_crop: "the lights' second looks", whole: "the whole-plan reads", crop: "the second looks", railing: "the railing questions" }[b] || b}`;
      if (a === "plan_ai_cancel_why") return `Plan AI session cut short: ${{ user: "cancelled by the person", switch_off: "the switch went off", house3d_off: "Live Aboard went off",
        licence: "the licence lapsed", plan_gone: "a plan was removed", plan_changed: "a plan moved", restart: "Home Assistant restarted" }[b] || b}`;
      if (a === "plan_ai_model") return `Plan AI read by a ${{ local: "local", cloud: "cloud", unknown: "(unknown where)" }[b] || b} AI`;
      if (a === "plan_ai_frame") return `Plan AI answered in a ${{ probed: "measured (Ollama)", named: "named" }[b] || b} picture frame`;
      if (a === "plan_ai_plans") return `Plan AI session over ${{ "1": "1 plan", "2_3": "2–3 plans", "4_6": "4–6 plans", gt6: "over 6 plans" }[b] || b}`;
      if (a === "plan_ai_reads") return `Plan AI session of ${{ "1_5": "1–5", "6_15": "6–15", "16_40": "16–40", gt40: "over 40" }[b] || b} reads`;
      if (a === "plan_ai_read_secs") return `Plan AI took ${{ lt5: "under 5 s", "5_15": "5–15 s", "15_45": "15–45 s", gt45: "over 45 s" }[b] || b} to answer one read`;
      if (a === "plan_ai_error") return `Plan AI read failed: ${{ no_ai_task: "no AI Task set up", bad_answer: "nothing usable in the answer", timeout: "no answer in time",
        unreachable: "the AI couldn't be reached", no_media: "the media folder couldn't take the plan", no_picture: "a plan's picture wouldn't open", budget: "the session's time ran out", suspect_frame: "answered 0–1000 (position unsure)" }[b] || b}`;
      if (a === "plan_ai_crop") return `Plan AI second look ${{ kept: "kept a find where it was", placed: "placed a find from its crop", dropped: "dropped a find (not there)", light_kept: "kept a light where it was", light_placed: "placed a light from its crop", light_dropped: "dropped a light (not there)" }[b] || b}`;
      if (a === "plan_ai_fixtures") return `Plan AI plan said to draw light fixtures: ${{ yes: "yes", no: "no", unsure: "not sure" }[b] || b}`;
      if (a === "plan_ai_tiles") return `Plan AI session with lights asked for read ${{ none: "no tiles", "1_9": "1–9 tiles", "10_27": "10–27 tiles", gt27: "over 27 tiles" }[b] || b}`;
      if (a === "plan_ai_suggested") return `Plan AI suggested ${W_PLAN_KIND[b] || b}`;
      if (a === "plan_ai_duplicate") return `Plan AI found ${W_PLAN_KIND[b] || b} already in the house`;
      if (a === "plan_ai_verdict") { const i = String(b).lastIndexOf("_"), k = String(b).slice(0, i), v = String(b).slice(i + 1);
        return `Plan AI ${W_PLAN_KIND[k] || k} marked ${{ failure: "wrong", later: "later", right: "right", settled: "gone with its stair", new: "new (kept)", correction: "a correction (kept)" }[v] || v}`; }
      if (a === "plan_ai_taken_back") { const i = String(b).lastIndexOf("_"), k = String(b).slice(0, i), v = String(b).slice(i + 1);
        return `Plan AI ${W_PLAN_KIND[k] || k} verdict taken back (${{ failure: "wrong", later: "later", right: "right", settled: "gone with its stair" }[v] || v})`; }
      if (a === "plan_ai_failure_why") { const i = String(b).indexOf("_"), k = String(b).slice(0, i), w = String(b).slice(i + 1);
        return `Plan AI ${W_PLAN_KIND[k] || k} wrong because: ${{ wrong_place: "wrong place", nothing_there: "nothing there", already_here: "already here", wrong_kind: "wrong kind", cant_tell: "can't tell" }[w] || w}`; }
      if (a === "plan_ai_held") return `Plan AI position held as coarse (${{ frame: "picture size unknown", eye: "plan placed by eye" }[b] || b})`;
      if (a === "plan_ai_correction_target") return `Plan AI correction aimed at ${b === "hand" ? "a hand-placed" : "an AI-placed"} stair`;
      if (a === "plan_ai_correction_taken") return `Plan AI correction taken on ${b === "hand" ? "a hand-placed" : "an AI-placed"} stair`;
      if (a === "plan_ai_stacked") return `Plan AI stacked stairwell ${b === "offered" ? "offered" : "taken"}`;
      if (a === "plan_ai_moved_after_accept") return `Plan AI ${W_PLAN_KIND[b] || b} kept, then moved over 30 cm before Save`;
      if (a === "plan_ai_missing_added") return `Plan AI ${W_PLAN_KIND[b] || b} added by hand after the what's-missing pass`;
      if (a === "plan_ai_rail_side") return `Plan AI railing kept on ${b === "ai" ? "the side the AI said" : "a side the person chose"}`;
      if (a === "plan_ai_commit") return `Plan AI keep ${{ done: "written", rev_mismatch: "refused: the list had changed", already_committed: "refused: already kept", changed_since: "refused: a target changed since",
        not_open: "refused: item no longer open", stair_first: "refused: railing before its stair", invalid: "refused: not a valid item", backup_failed: "stopped: no safety backup", save_failed: "stopped: the write failed" }[b] || b}`;
      if (a === "plan_ai_undo") return `Plan AI undo: ${{ batch: "a batch taken back", put_back: "an undo put back", item_skipped: "an item left, changed since", stairs: "a stair taken back", railing: "a railing taken back", light: "a light's kind taken back", already_undone: "refused: already undone", save_failed: "stopped: the write failed" }[b] || b}`;
      // The AI credit tracker (ai_usage.py, experimental): every feature's AI reads.
      if (a === "ai_reads_kind") return `AI read sent for ${{ photo: "a photo", stairs: "the stair finder", plans: "Add data via plans", plan_build: "the plan line-up", other: "something else" }[b] || b}`;
      if (a === "ai_reads_maker") return `AI read sent to ${{ claude: "Claude (Anthropic)", openai: "OpenAI", google: "Google", ollama: "Ollama (local)", other: "another AI" }[b] || b}`;
      if (a === "ai_reads_fail") return `AI read stopped: ${{ unreachable: "the AI couldn't be reached", no_credit: "out of credit", timeout: "no answer in time", refusal: "the AI declined",
        bad_answer: "an answer PadSpan couldn't use", no_ai: "no AI Task that can do it", no_fallback: "stopped, no other AI is used", no_media: "the media folder couldn't take the picture", error: "another error" }[b] || b}`;
      if (a === "ai_reads_month") return `AI reads last month: ${{ "0": "none", "1_20": "1–20", "21_100": "21–100", "101_500": "101–500", gt500: "over 500" }[b] || b}`;
      if (a === "ai_credit_month") return `AI credit used last month (estimate): ${{ none: "no priced Claude model", lt1: "under $1", "1_5": "$1–5", "5_20": "$5–20", "20_50": "$20–50", gt50: "over $50" }[b] || b}`;
      if (a === "ai_credit_warn") return `AI credit warning ${{ set_50: "set to 50 %", set_75: "set to 75 %", set_90: "set to 90 %", off: "turned off", fired: "shown" }[b] || b}`;
      // Build from plans: plan line-up (experimental; telemetry.PLAN_BUILD_EVENTS). Values of the run families carry the stage (s1 = line up).
      const pbStage = (v) => String(v).replace(/^s\d_/, "");
      const pbJob = (v) => (String(v).startsWith("s0_") ? "AI rooms helper scale read (experimental)" : "Plan line-up (experimental)");
      // The Plans tool's walls (telemetry.PLANS_TOOL_EVENTS): counted in the panel, the server never sees them.
      if (a === "plans_tool") return "Plans tool opened (Live Aboard → Edit)";
      if (a === "plans_tab") return `Plans tool: chose ${{ add: "Add data via plans", lineup: "Line up plans", rooms: "Rooms from plans" }[b] || b}`;
      if (a === "plans_floor") return `Plans tool: picked a floor in ${{ s1: "Line up plans", s2: "Rooms from plans" }[b] || b}`;
      if (a === "plan_build_stop_ui") return `Plans tool stopped on screen: ${{ s2_not_placed: "Rooms from plans on a floor with no plan placed", s1_no_plans: "Line up plans with no floor that has a plan",
        no_tabs_locked: "no Line up or Rooms tabs, Claude can't read plans here", no_tabs_off: "no Line up or Rooms tabs, Build from plans is off" }[b] || b}`;
      if (a === "plans_tool_go") return `Plans tool: tapped ${{ measure: "Measure this plan (Mapping)", helper: "Let Claude draw the rooms", settings: "Open Settings → AI" }[b] || b}`;
      // Let Claude draw your rooms (telemetry.AI_WIZARD_EVENTS; ai_wizard.py, views/ai_wizard.js).
      if (a === "ai_wizard_offered") return `AI rooms helper offered on ${W_WIZ_SURFACE[b] || b}`;
      if (a === "ai_wizard_opened") return `AI rooms helper opened from ${W_WIZ_SURFACE[b] || b}`;
      if (a === "ai_wizard_step") return `AI rooms helper reached ${W_WIZARD_STEP[b] || b}`;
      if (a === "ai_wizard_left") return `AI rooms helper left at ${W_WIZARD_STEP[b] || b}`;
      if (a === "ai_wizard") return `AI rooms helper: ${W_WIZ_OUTCOME[b] || b}`;
      if (a === "ai_wizard_fail") return `AI rooms helper stopped: ${W_WIZ_FAIL[b] || b}`;
      if (a === "ai_wizard_ai") return `AI rooms helper, Claude: ${W_WIZ_AI[b] || b}`;
      if (a === "ai_wizard_link") return `AI rooms helper link tapped: ${W_WIZ_LINK[b] || b}`;
      if (a === "ai_wizard_check") return `AI rooms helper's account check before measuring: ${W_WIZ_CHECK[b] || b}`;
      if (a === "ai_wizard_scale_notice") return `AI rooms helper, "the scale looks wrong": ${W_WIZ_SCALE_NOTICE[b] || b}`;
      if (a === "ai_wizard_scale_sign") return `AI rooms helper, "the scale looks wrong" shown on: ${W_WIZ_SCALE_SIGN[b] || b}`;
      if (a === "ai_wizard_switch") return "AI rooms helper turned on AI map-building and Build from plans";
      if (a === "plan_build_rooms_offered") return `AI rooms helper offered ${W_ROOMS_BAND[b] || b}`;
      if (a === "plan_build_rooms_saved") return `AI rooms helper saved ${W_ROOMS_BAND[b] || b}`;
      if (a === "plan_build_name") return `AI rooms helper room named ${W_NAME_SOURCE[b] || b}`;
      if (a === "plan_build_scale") return `AI rooms helper plan scale: ${W_SCALE_PATH[b] || b}`;
      if (a === "plan_build_scale_save") return `AI rooms helper plan scale save: ${W_SCALE_SAVE[b] || b}`;
      if (a === "plan_build_scale_undo") return `AI rooms helper plan scale undo: ${W_SCALE_UNDO[b] || b}`;
      if (a === "plan_build_scale_check") return `AI rooms helper, Claude's printed measurement: ${W_SCALE_CHECK[b] || b}`;
      if (a === "plan_build_scale_taken") return `AI rooms helper plan scale made from: ${W_SCALE_TAKEN[b] || b}`;
      if (a === "plan_build_scale_fix") return `AI rooms helper, a corrected number differed from Claude's by ${W_SCALE_PCT[b] || b}`;
      if (a === "plan_build_scale_axes") return `AI rooms helper, printed measurements read: ${W_SCALE_AXES[b] || b}`;
      if (a === "plan_build_scale_stretch") return `AI rooms helper, plan picture across and down disagree by ${W_SCALE_PCT[b] || b}`;
      if (a === "plan_build_scale_remeasured") return `Plan the AI rooms helper scaled, measured again by hand: scale moved ${W_SCALE_PCT[b] || b}`;
      if (a === "plan_build_unmatched_areas") return `AI rooms helper save left ${W_ROOMS_BAND[b] || b} Home Assistant areas without a room`;
      if (a === "plan_build_setting") return `Plan line-up (experimental) setting ${{ shown: "shown (Claude qualifies)", on: "turned on", off: "turned off" }[b] || b}`;
      if (a === "plan_build_unlock") return `Plan line-up (experimental) AI: ${W_UNLOCK[b] || b}`;
      if (a === "plan_build_run") return `${pbJob(b)} run: ${{ started: "started", finished: "finished", needs_help: "needed help", resumed: "resumed", cancelled: "cancelled", failed: "failed", out_of_time: "ran out of time", no_credit: "out of credit", abandoned: "abandoned", read_again: "a room read again" }[pbStage(b)] || b}`;
      if (a === "plan_build_run_secs") return `${pbJob(b)} run took ${{ lt1m: "under 1 min", "1_3m": "1–3 min", "3_10m": "3–10 min", gt10m: "over 10 min" }[pbStage(b)] || b}`;
      if (a === "plan_build_plans") return `Plan line-up (experimental) over ${{ "1": "1 plan", "2_3": "2–3 plans", "4_6": "4–6 plans", gt6: "over 6 plans" }[b] || b}`;
      if (a === "plan_build_credit_run") return `${pbJob(b)} run cost (estimate) ${{ lt0_10: "under $0.10", "0_10_0_50": "$0.10–0.50", "0_50_2": "$0.50–2", gt2: "over $2" }[pbStage(b)] || b}`;
      if (a === "plan_build_read") return `${pbJob(b)} read: ${{ plan: "a whole plan", dimension: "one dimension line", retry: "a retry", reused: "a whole plan reused (no read)" }[pbStage(b)] || b}`;
      if (a === "plan_build_read_fail") return `${pbJob(b)} read failed: ${{ timeout: "no answer in time", refusal: "the AI declined", bad_answer: "nothing usable", unreachable: "couldn't be reached", no_credit: "out of credit", no_media: "media folder", suspect_frame: "positions off the drawing", backup_used: "backup used (a bug)" }[pbStage(b)] || b}`;
      if (a === "plan_build_read_secs") return `Plan line-up (experimental) read took ${{ lt5: "under 5 s", "5_15": "5–15 s", "15_45": "15–45 s", gt45: "over 45 s" }[b] || b}`;
      if (a === "plan_build_anchor") return `Plan line-up (experimental) floor's anchor: ${{ gauge: "the measured plan", evidence: "a plan agreeing with its own dimensions", none: "none" }[b] || b}`;
      if (a === "plan_build_dims") return `Plan line-up (experimental) printed dimensions on an axis: ${{ agree: "two or more agree", disagree: "disagree", single: "one reading", none: "none", parse_mismatch: "PadSpan and Claude read it differently" }[b] || b}`;
      if (a === "plan_build_fit") return `Plan line-up (experimental) fit: ${{ lt70: "match under 0.70", "70_85": "match 0.70–0.85", "85_95": "match 0.85–0.95", ge95: "match 0.95 or more", ratio_disagree: "match and dimensions disagree" }[b] || b}`;
      if (a === "plan_build_seed") return `Plan line-up (experimental) fit started from ${{ stairs: "the stairs", search: "a search", taps: "the person's taps" }[b] || b}`;
      if (a === "plan_build_fit_secs") return `Plan line-up (experimental) fit took ${{ lt5: "under 5 s", "5_20": "5–20 s", "20_60": "20–60 s", capped: "the 60 s cap" }[b] || b}`;
      if (a === "plan_build_shape_err") return `Plan line-up (experimental) plan squeezed ${{ lt1: "under 1 %", "1_3": "1–3 %", "3_10": "3–10 %", gt10: "over 10 %" }[b] || b}`;
      if (a === "plan_build_refile") return `Plan line-up (experimental) refile ${{ suggested: "suggested", by_hand: "asked by hand", refused_drawn: "refused (things drawn on it)", accepted: "saved", wrong: "marked wrong", undone: "undone" }[b] || b}`;
      if (a === "plan_build_help") return `Plan line-up (experimental) help: ${{ dimension_shown: "a dimension to confirm", dimension_yes: "confirmed", dimension_typed: "typed", dimension_skipped: "skipped", taps_shown: "corners to tap", taps_done: "tapped", taps_skipped: "taps skipped", gave_up: "past the limit" }[b] || b}`;
      if (a === "plan_build_item") { const k = ["anchor_scale", "place", "refile", "room", "space", "door", "window", "stairs"].find(x => String(b).startsWith(x + "_")) || "", v = k ? String(b).slice(k.length + 1) : String(b);
        return `${["room", "space", "door", "window", "stairs"].includes(k) ? "Rooms from plans" : "Plan line-up"} (experimental) ${{ place: "placement", refile: "refile", anchor_scale: "anchor's own scale", room: "room", space: "extra space", door: "door", window: "window", stairs: "stairs" }[k] || k} ${{ shown: "shown", maybe: "shown as a maybe (one read)", accepted: "saved", accepted_group: "saved with its floor's group", not_now: "not now", wrong: "marked wrong", undone: "undone", stale: "changed since" }[v] || v}`; }
      if (a === "plan_build_heldout") return `Rooms from plans (experimental) room score on the calibration spots at a save: ${{ up: "up", same: "the same", down: "down", unscored: "too few spots to judge" }[b] || b}`;
      if (a === "plan_build_agree") return `Rooms from plans (experimental) a room: ${{ ready: "two reads agreed", differ: "two reads differed", apart: "parts didn't join", spots_out: "some calibration spots would fall outside", two_of_three: "read again: two of three agreed", three_differ: "read again: all three differed" }[b] || b}`;
      if (a === "plan_build_merge") return `Rooms from plans (experimental) merge: ${{ into_room: "a space into a room", together: "spaces together", new_room: "a space added as a new room", separated: "a merge taken back" }[b] || b}`;
      if (a === "plan_build_wrong_why") return `Plan line-up (experimental) wrong: ${{ wrong_match: "wrong match", wrong_scale: "wrong scale", wrong_floor: "wrong floor", cant_tell: "can't tell" }[b] || b}`;
      if (a === "plan_build_move") { const [s, ...r] = String(b).split("_"); return `Plan line-up (experimental) ${s === "accepted" ? "saved" : "proposal"} moves a corner ${{ lt0_3: "under 0.3 m", "0_3_1": "0.3–1 m", "1_3": "1–3 m", gt3: "over 3 m" }[r.join("_")] || b}`; }
      if (a === "plan_build_scale_change") { const [s, ...r] = String(b).split("_"); return `Plan line-up (experimental) ${s === "accepted" ? "saved" : "proposal"} changes scale ${{ lt1: "under 1 %", "1_3": "1–3 %", "3_10": "3–10 %", gt10: "over 10 %" }[r.join("_")] || b}`; }
      if (a === "plan_build_flags") return `Plan line-up (experimental) proposal would shift ${{ calibration: "calibration points", device: "devices drawn on it", room_trace: "traced rooms" }[b] || b}`;
      if (a === "plan_build_flag_move") return `Plan line-up (experimental) a calibration click would land ${{ lt0_3: "under 0.3 m", "0_3_1": "0.3–1 m", "1_3": "1–3 m", gt3: "over 3 m" }[b] || b} away`;
      if (a === "plan_build_stop") return `Plan line-up (experimental) stopped: ${{ locked: "no qualifying AI", unreachable: "Claude unreachable", no_credit: "out of credit", out_of_time: "out of time", no_media: "media folder", help_unanswered: "a question waiting", help_limit: "past the question limit", refile_refused: "refile refused (things on it)", measured_plan_protected: "the measured plan is protected", anchor_error: "the anchor off its own dimensions", no_anchor: "no anchor on the floor", no_metre_scale: "no metre scale yet", not_placed: "a plan not placed", fit_rejected: "fit not accepted", cancelled: "cancelled", abandoned: "abandoned", group_refused: "group accept refused", preflight_blocked: "calibration preflight", backup_failed: "backup failed", undo_failed: "undo failed", changed_while_saving: "changed in Mapping while saving", floor_gone: "refile to a floor since removed", plan_changed: "a plan changed while read", ai_changed: "the AI Task changed", restart: "a restart mid-read", bad_answer: "answers unusable", refusal: "Claude declined", error: "an unexpected error", anchor_after_fit: "anchor scale after plans fitted to it", save_stands: "a save cut short left standing", undo_stands: "an undo cut short left standing", room_gate: "room score gate", rooms_changed: "rooms: changed since read", name_taken: "rooms: name taken" }[b] || b}`;
      if (a === "plan_build_stress") return `Plan line-up (experimental) stress: ${{ repeat: "the same stop twice in a run", help_over: "help past its limit", resumes: "Resume more than twice", quick_abandon: "left within a minute of a stop" }[b] || b}`;
      if (a === "plan_build_wait") return `Plan line-up (experimental) the person waited ${{ lt1m: "under 1 min", "1_10m": "1–10 min", "10_60m": "10–60 min", gt1h: "over an hour" }[b] || b} at a stop`;
      if (a === "plan_build_commit") return `Plan line-up (experimental) save: ${{ done: "written", changed_since: "refused: changed since", points_out_of_range: "refused: calibration preflight", measured_plan_protected: "refused: the measured plan", refile_refused: "refused: refile of a plan with things on it", group_refused: "refused: group with effects", backup_failed: "stopped: no safety backup", save_failed: "stopped: the write failed", rolled_back: "put back after a failed write", anchor_after_fit: "refused: plans already lined up to the anchor" }[b] || b}`;
      if (a === "plan_build_preflight") return `Plan line-up (experimental) calibration preflight ${{ checked: "run", blocked: "blocked a save" }[b] || b}`;
      if (a === "plan_build_undo") return `Plan line-up (experimental) undo: ${{ session: "a session taken back", item_skipped: "a plan left, moved since", failed: "failed, nothing changed" }[b] || b}`;
      if (a === "plan_build_settled") return `Plan line-up (experimental) a save cut short (restart) was ${{ finished: "finished", put_back: "put back", stood: "left standing (couldn't be put back)" }[b] || b}`;
      if (key === "plan_ai_stale") return "Plan AI item changed since it was read (stale)";
      if (key === "plan_ai_light_unmatched") return "Plan AI fixture symbol with no placed light (not an AI failure)";
      if (key === "plan_ai_tiles_slow") return "Plan AI light tiles skipped: its first read took over 45 s";
      if (key === "plan_ai_no_floor") return "Plan AI find left out: no floor for it to climb from";
      if (a === "photo_subject") return `AI read a photo of ${{ furniture: "furniture", tag: "a tag", scanner: "a receiver", person: "a person" }[b] || b}`;
      if (a === "photo_quick") return { ok: "AI photo read quickly (a quick look, then its kind)",
                                         fallback: "AI photo needed the full read (the quick look wasn't sure)" }[b] || tidy(key);
      if (a === "photo_secs") return `AI took ${{ lt5: "under 5 s", "5_15": "5–15 s", "15_45": "15–45 s", gt45: "over 45 s" }[b] || b} to answer`;
      if (a === "stairs_outcome") return { all_ok: "Stairs: every flight lands in a room", some_landing: "Stairs: one lands in no room (check where)",
                                            some_nofloor: "Stairs: one has no floor above to reach" }[b] || tidy(key);
      if (a === "stairs_reach") return { split_level: "Stairs: one reaches a raised or sunken room", within: "Stairs: a few steps within one floor" }[b] || tidy(key);
      if (a === "stairs_shape") return `Stairs shaped ${{ straight: "straight", l: "L", u: "U", l2: "with two landings", l3: "with three landings" }[b] || b}`;
      if (a === "stairs_style") return `Stairs: ${{ closed: "closed", open: "open risers", treads: "treads only", floating: "floating (on a spine)" }[b] || b}`;
      if (a === "stair_secs") return `AI took ${{ lt5: "under 5 s", "5_15": "5–15 s", "15_45": "15–45 s", gt45: "over 45 s" }[b] || b} to read a floor plan`;
      if (a === "house3d_show") {
        // Live Aboard's ⋯ list, "Show on this screen" (views/live_aboard_show.js).
        const line = W_SHOW_LINE[c] || tidy(c || "");
        if (b === "opened") return c === "flat" ? "Atlas: opened Show on this screen (⋯) on the flat Map" : "Live Aboard: opened Show on this screen (⋯)";
        if (b === "reset") return "Live Aboard: Show on this screen put back to the house's defaults";
        if (b === "hide") return `Live Aboard: hid ${line} on a screen`;
        if (b === "show") return `Live Aboard: showed ${line} again on a screen`;
        if (b === "setup_seen") return `Live Aboard: saw "${line} isn't set up yet"`;
        if (b === "setup_go") return `Live Aboard: followed "set it up" for ${line}`;
        if (b === "permission") return `Live Aboard: sent to where ${c === "tags" ? "tags" : "people"} are turned on for the house`;
        if (b === "light_tap") return c === "failed" ? "Live Aboard: a tapped light could not be switched" : "Live Aboard: switched a light with a tap";
        // The scene row (views/scene_row.js), under the flat Atlas and in Live Aboard.
        const sk = c === "preset" ? "a Whole house preset" : "a Home Assistant scene";
        if (b === "scene_row") return `Scene row shown ${c === "aboard" ? "in Live Aboard" : "under the Atlas"}`;
        if (b === "scene_run") return `Scene row: ran ${sk}`;
        if (b === "scene_off") return `Scene row: turned off ${sk}`;
        if (b === "scene_new") return `Opened Home Assistant's new scene editor (${{ row: "from the scene row", show: "from Live Aboard's ⋯ list", settings: "from Settings → Atlas" }[c] || c})`;
        if (b === "scene_edit") return { scene: "Scene row: opened a scene in Home Assistant's editor", yaml: "Scene row: opened the scene list for a scene made outside the editor",
                                         preset: "Scene row: opened a Whole house preset to edit" }[c] || tidy(key);
        return tidy(key);
      }
      // The "graphics switched off" line (telemetry.HOUSE3D_GFX_OFF, 2026-12-20): a browser that drew Live Aboard before, no WebGL2 now.
      if (a === "house3d_gfx_off") return `3D house: "graphics switched off" ${{ shown: "shown", back_auto: "gone by itself (graphics back on a reload)",
        back_tap: "gone after a tap (graphics back)" }[b] || b}`;
      if (a === "house3d_fallback_size") return `3D house fell back, in a house of ${{ lt20: "under 20", "20_60": "20–60", "60_150": "60–150", gt150: "over 150" }[b] || b} rooms`;
      if (a === "tip_shown" || a === "tip_opened" || a === "tip_hidden") {
        const tip = { floor_heights: "floor heights", receiver_heights: "receiver heights", scale: "a real-world scale", plan_shape: "a plan placed out of shape", all: "all of them" }[b] || b;
        return `Accuracy tip ${{ tip_shown: "shown", tip_opened: "followed to its fix", tip_hidden: "hidden" }[a]}: ${tip}`;
      }
      if (a === "cal_results_action") return `Calibration Results: ${{ scale: "went to measure a floor plan", start: "started calibrating", receiver_heights: "went to receiver heights",
        floor_heights: "went to floor heights", compute: "went to work out the accuracy", room_empty: "went to add points in an empty room",
        room_weak: "went to add points in a weak room", stale: "walked the house again", matrix: "opened Accuracy by spot", guided: "opened Guided calibration" }[b] || b}`;
      // Calibration → Radio verifier (telemetry.RADIO_VERIFY_EVENTS, 2026-12-21): each check's verdict and what was done there.
      if (a === "radio_verify") return `Radio verifier: ${{ verified: "verified", double: "double verified", louder: "another receiver louder",
        few: "too few readings, checked again", deaf: "deaf (others heard the phone)", unheard: "the phone heard by no receiver", too_close: "too close to call",
        wrong_radio_swapped: "a wrong radio at the dot: two dots swapped", wrong_radio_misplaced: "a wrong radio at the dot: its own dot elsewhere",
        wrong_radio_unplaced: "a wrong radio at the dot: not on that floor's plan", disabled: "a receiver disabled", reenabled: "a receiver re-enabled",
        nudged: "a dot nudged", moved: "a dot moved in receiver placement", check_removed: "a check removed", swapped: "two dots swapped",
        moved_here: "a dot moved to where the phone found it", placed_here: "a receiver placed where the phone found it",
        taken_off: "a receiver taken off the plan, its dot shared", undone: "an Undo" }[b] || b}`;
      if (a === "starter_house") return `Rough house from Home Assistant's rooms: ${{ offered: "offered (Setup or an empty Mapping)", previewed: "its preview shown",
        nothing: "nothing to make (every floor has a plan or rooms)", made: "made", no_floor: "areas with no floor put on one", reshape: "\"reshape here\" pressed on its note",
        upload: "\"upload a plan\" pressed on its note", replaced: "a box replaced by a traced room", rooms_1: "made with 1 room", rooms_2_3: "made with 2 to 3 rooms",
        rooms_4_6: "made with 4 to 6 rooms", rooms_7_12: "made with 7 to 12 rooms", rooms_gt12: "made with over 12 rooms" }[b] || b}`;
      if (a === "fit_suggest") return b === "shown" ? "Align: a suggested fit shown" : "Align: no fit to suggest";
      if (a === "plan_carry") return `A moved plan: ${{ offered: "its line shown (things still where it stood)", opened: "the list of what could move opened", moved: "the ticked moved with the plan",
        dismissed: "left where they are", refused: "a move refused (no backup)", moved_rooms: "rooms moved with it", moved_receivers: "receivers moved with it",
        moved_points: "calibration points moved with it", moved_devices: "lights and sensors moved with it",
        moved_walls: "signal walls moved with it", moved_beacons: "fixed beacons moved with it", moved_zones: "sub-zones moved with it", moved_furniture: "Live Aboard furniture moved with it",
        held_back_receivers: "a move that held back a receiver another plan of the floor reaches (the 2026-12-20 rule)" }[b] || b}`;
      // A room scan corrects its floor's plan (telemetry.SCAN_CORRECT_EVENTS, 2026-12-20): the panel's words once per check opened,
      // the server's on each correction made and each Undo; bands, never a size.
      if (a === "scan_correct") return `Room scan correction: ${{ previewed: "a check shown (how far off the plan is)",
        way_asked: "\"which way round\" asked (the room could lie either way)", way_as_is: "...picked as laid", way_turned: "...picked turned a quarter",
        warning_poor_match: "a warning shown: the scan and the traced room share too little", warning_stretch: "a warning shown: the room picked would stretch the plan",
        warning_not_this_room: "a warning shown: it would stretch the plan (maybe another room)",
        refused_not_loaded: "refused: a store failed to load at the start", refused_not_ready: "refused: PadSpan still loading", refused_not_scan: "refused: not a room scan, or one with no size",
        refused_not_the_room: "refused: the scan's outline isn't its room (an old import)", refused_no_room: "refused: no room traced it could be",
        refused_no_plan: "refused: no plan of the floor picked", refused_no_scale: "refused: the plan has no scale yet",
        refused_measured: "refused: a measured map (the robovac's or a scan) can't be resized", refused_no_fit: "refused: the scan and the room too different",
        refused_size: "refused: a typed length unreadable", refused_hand: "refused: a line-up that couldn't be read",
        refused_hand_size: "refused: a line-up stretching the plan over four times", refused_hand_empty: "refused: corrected before lining up",
        refused_no_map: "refused: the map to line up with isn't on the floor", refused_close: "refused: tie points too close together",
        refused_no_rooms_used: "refused: every room unticked", refused_which_way: "refused: the way round not picked",
        refused_already: "refused: the plan already has that size", refused_pick_outline: "refused: no outline chosen",
        refused_backup_failed: "refused: the safety backup failed", refused_failed: "refused: the correction failed and was put back",
        refused_no_outline: "refused: the scan has no room outline (lined up by hand instead)", plan_unticked: "a plan unticked (a whole floor's scan)",
        check_agrees: "a later scan agrees with the correction", check_differs: "a later scan says the plan is still off",
        note_shown: "\"This plan's size looks wrong\" shown", note_hidden: "...its Hide pressed",
        hand_opened: "the line-up by hand opened", hand_overlay: "...laid over the plan", hand_points: "...by tie points",
        hand_with_plan: "...with a plan", hand_with_robovac: "...with the robovac's map", hand_with_scan: "...with another room scan",
        check_point: "a tie point made check-only", mirror: "the robovac's map mirrored to tap on", room_unticked: "a room unticked (several rooms)",
        applied_fit: "corrected by the automatic fit", applied_points: "corrected by tie points", applied_overlay: "corrected by laying it over the plan",
        placed: "the scan placed on a measured map (no size changed)", anyway_poor_match: "\"Correct it anyway\" past a poor match",
        anyway_stretch: "\"Correct it anyway\" past a stretch (the room picked)", anyway_not_this_room: "\"Correct it anyway\" past a stretch (maybe another room)",
        pick_used: "corrected from the room picked at upload", pick_several: "...from several rooms picked together (one scan of them all)",
        plans_each: "a whole floor's scan: its plans corrected each by its own rooms", plans_together: "a whole floor's scan: its plans corrected together (one outline round them)", rooms_joint: "corrected from several rooms together",
        rooms_1: "...learnt from 1 room", rooms_2: "...from 2 rooms", rooms_3up: "...from 3 rooms or more",
        size_lt5: "the plan's size was under 5% off", size_5_15: "...5-15% off", size_15_30: "...15-30% off", size_gt30: "...over 30% off",
        stretch_lt3: "its proportions under 3% off", stretch_3_10: "...3-10% off", stretch_gt10: "...over 10% off",
        match_lt85: "the scan shared under 85% of the traced room", match_85_95: "...85-95%", match_gt95: "...over 95%",
        miss_lt10: "the worst tie point under 10 cm off", miss_10_30: "...10-30 cm off", miss_gt30: "...over 30 cm off",
        undone: "a correction undone", undone_within_day: "...within a day of it (it didn't hold)",
        undo_refused: "an Undo refused: the plan moved or measured since" }[b] || b}`;
      // A scan's room read from its walls, and scans of several rooms (telemetry.SCAN_OUTLINE_EVENTS, 2026-12-21).
      if (a === "scan_outline") return `A room scan's outline: ${{ closed_across: "closed across an open passage (no wall, no door there)", gaps: "...each passage closed across",
        open_gap: "left open: a gap wider than a doorway", open_stray: "left open: more walls outside it than a room has", open_walls: "left open: its walls run round no room",
        picked_several: "several rooms picked for one scan (\"This scan covers\")", placed_several: "a scan placed over several rooms together",
        whole_floor: "a whole floor's scan (its rooms on several plans of the floor)" }[b] || b}`;
      // A scan's furniture guessed as boxes (a DXF's pieces; telemetry.SCAN_GUESS_EVENTS, 2026-12-20), and whether the
      // boxes placed in the 3D house held (2026-12-22).
      if (a === "scan_guess") return b === "scan" ? "A room scan brought furniture guessed as boxes"
        : { placed: "A box from a scan's guess placed in the 3D house (saved)", changed: "...later changed in kind or size",
            removed: "...later removed as it was guessed" }[b]
        || `A box guessed from a room scan: ${{ bed: "a bed", table: "a table", chair: "a chair", storage: "storage", sofa: "a sofa", other: "a plain box (other)" }[b] || b}`;
      // Lofts a room scan shows (telemetry.SCAN_LOFTS_EVENTS, 2026-12-21): at the upload, then the card's Keep and Not a loft.
      if (a === "scan_lofts") return `Room scan lofts: ${{ dataset: "a Full Dataset ZIP read (its room.json)", found_1: "a scan with 1 loft found",
        found_2: "a scan with 2 lofts found", found_3up: "a scan with 3 lofts or more found", hint: "a scan hinting at a loft it couldn't outline (none found)",
        nothing_found: "a scan whose heights were read and showed no loft",
        kept: "a loft kept (Keep)", kept_high: "...one the finder was sure of (its floor scanned)", kept_medium: "...one cut along its railings",
        not_a_loft: "a loft set aside (Not a loft)", not_a_loft_high: "...one the finder was sure of", not_a_loft_medium: "...one cut along its railings",
        undone: "a kept loft undone", refused_not_lined_up: "Keep refused: the scan not lined up yet", refused_no_floor: "Keep refused: no floor at the loft's height",
        refused_name: "Keep refused: the name already a room's", refused_backup_failed: "Keep refused: the safety backup failed",
        refused_failed: "Keep refused: it failed and was put back" }[b] || b}`;
      // More of each RoomPlan file, a scan's stairs, scan history and the floor-stacking check (2026-12-21).
      if (a === "scan_storey") return `A room scan's storeys: ${{ asked: "a scan of several storeys asked which is this floor", drawn: "a storey of such a scan drawn",
        picked: "...the storey picked when asked", linked: "...known from the same file drawn on another floor", others_matched: "its other storeys matched to floors",
        curve_arc: "a curved wall drawn as its arc", curve_chord: "a curved wall left as its chord (its arc couldn't be placed)",
        labels_named: "a scan whose room labels name rooms of the floor", label_used: "a scanned outline taken by its label" }[b] || b}`;
      if (a === "scan_stairs") return `Stairs a room scan shows: ${{ found: "a scan with stairs", kept: "stairs kept in the 3D house", not_stairs: "set aside (Not stairs)",
        undone: "a Keep undone", refused_not_lined_up: "Keep refused: the scan not lined up yet", refused_no_floor: "Keep refused: no floor where they lead",
        refused_off: "Keep refused: Live Aboard off", refused_not_allowed: "Keep refused: no Pro or Advanced map creation",
        refused_already: "Keep refused: already in the 3D house", refused_backup_failed: "Keep refused: the safety backup failed",
        refused_failed: "Keep refused: it failed and was put back" }[b] || b}`;
      if (a === "scan_history") return `Scan history: ${{ record: "a scan's record kept", rescan: "a later scan of a place scanned before",
        place_2: "...the place now 2 captures (scanning sessions)", place_3_5: "...3 to 5 captures", place_6up: "...6 captures or more", same_capture: "...one capture exported twice (counted once)",
        added_walls: "...it added walls", added_tops: "...it added wall tops", added_openings: "...it added doors or windows", added_stairs: "...it added stairs",
        added_furniture: "...it added furniture", added_floors: "...it added floor surfaces", added_lofts: "...lofts found from the scans together",
        compared: "a place's card opened", lined_up: "...the scan lined up on the known walls", not_lined_up: "...not lined up on them",
        changes_shown: "...changes shown", change_accepted: "a change accepted (the later scan wins)", change_kept: "a change kept as it was",
        change_asked: "a change asked again", dropped: "a scan left out of its place", restored: "a scan put back",
        taken: "a room's outline taken from a scan", kept_drawn: "a room kept as drawn", undone: "an answer undone",
        refused_no_outline: "a take refused: no outline of that room alone", refused_backup_failed: "refused: the safety backup failed",
        refused_failed: "a take refused: it failed and was put back", left_out_not_lined_up: "a later scan left out: it wouldn't line up",
        left_out_apart: "a later scan left out: it met no wall known yet", turn_asked: "a take asked first: it turns the plan",
        taken_turned: "...taken turned", refused_not_lined_up: "a take refused: the scan isn't lined up",
        refused_changed: "a take refused: the card changed since", refused_old_page: "a take refused: the page is from before an update",
        seen_by_2: "details two scans or more saw, counted at a later scan (count)", unsure: "details one scan saw and was unsure of, counted at a later scan (count)",
        replaced_auto: "a scan's place moved over every room it covers, or its scans laid on the one the owner lined up by hand, by itself once after the update", replaced_upload: "...by itself when a new scan made it cover more rooms",
        replaced_pressed: "...when its card's suggestion was pressed", replace_suggested: "the card suggested moving a scan over every room it covers, or onto the one the owner lined up by hand",
        replace_undone: "a scan's place put back where it was (Undo)", replace_undo_refused: "that Undo refused: a scan of the place was moved since",
        replace_waits: "that move waited: its safety backup couldn't be made", refused_nothing: "a press refused: nothing left to move" }[b] || b}`;
      if (a === "floor_stack") return `Floor stacking: ${{ seen_offset: "a floor said to sit off the one below (page loads)", seen_lined_up: "the floors said to line up (page loads)",
        seen_unsure: "the check unsure (page loads)", seen_none: "nothing to check by (page loads)", moved: "a floor moved", moved_by_scan: "...as a scan of both storeys said",
        moved_by_stairs: "...as the stairwells said", moved_by_outline: "...as the outside walls said", shift_lt20: "...by under 20 cm", shift_20_50: "...by 20 to 50 cm",
        shift_gt50: "...by over 50 cm", turned: "...turned too", moved_warned: "...after a warning", undone: "a move undone",
        undo_refused: "an Undo refused (a plan moved again since)", refused_nothing: "a move refused: nothing to move",
        refused_backup_failed: "a move refused: the safety backup failed", refused_failed: "a move refused: it failed and was put back",
        refused_changed: "a move or Undo refused: the card changed since", refused_old_page: "a move or Undo refused: the page is from before an update" }[b] || b}`;
      if (a === "rough_plan") return `No floor plan: ${{ opened: "the ways to get one opened", have: "\"a drawing you already have\" opened", scan: "the LiDAR room scan opened",
        vacuum: "the robovac's map opened", sketch: "\"draw it yourself\" opened", blank: "the blank floor opened", walk: "the phone's walk-through started",
        sketch_upload: "\"I have my sketch\" pressed", scan_made: "a plan drawn from a room scan", scan_refused: "a scan file refused",
        blank_made: "a blank floor made", blank_refused: "a blank floor's size refused",
        seen: "the button shown on an upload screen", walk_link: "the walk-through opened from its address", walk_2: "the walk-through's 2nd screen (the app)",
        walk_3: "the walk-through's 3rd screen (the house ready)", walk_4: "the walk-through's 4th screen (scanning)", walk_5: "the walk-through's 5th screen (saving the file)",
        walk_6: "the walk-through's last screen (the file asked for)", walk_closed: "the walk-through closed before the end", walk_done: "the walk-through finished: a plan drawn",
        walk_again: "the walk-through gone round again for another floor", walk_lidar_yes: "the walk-through named a phone with LiDAR", walk_lidar_no: "the walk-through named a phone without LiDAR",
        walk_lidar_unknown: "the walk-through named a phone it couldn't tell", walk_other_ways: "\"Other ways to get a plan\" pressed in the walk-through",
        phone_first: "\"Scan this room with your iPhone\" shown first (an iPhone or iPad, its person's has LiDAR)", phone_first_go: "\"Scan this room with your iPhone\" pressed",
        walk_resumed: "the walk-through picked up on its file screen, back from scanning", scan_refused_size: "a scan refused: too large", scan_refused_unreadable: "a scan refused: the file wouldn't open",
        scan_refused_not_scan: "a scan refused: it opened, but held no room scan", scan_refused_empty: "a scan refused: no walls to draw",
        scan_refused_room: "a scan refused: the room picked isn't drawn on that floor", scan_refused_rooms: "a scan refused: a room picked for a scan of several rooms", scan_refused_apart: "a scan refused: rooms picked for it that don't touch", scan_room_picked: "a scan made with its room picked (\"Which room is it?\")", scan_room_asked: "\"Which room is this?\" asked after the file was picked (its label, or a near tie)", scan_room_tie: "...asked because two rooms fit about as well",
        scan_refused_no_unit: "a scan refused: a plan file with no unit (a DXF, or an Easy Floorplan card with no doors), its width typeable only as a plan file",
        scan_usdz: "a scan read from a USDZ", scan_json: "a scan read from RoomPlan JSON", scan_dxf: "a scan read from a DXF (OpenPlan3D's export)", scan_walls_1_4: "a scan of 1 to 4 walls (one room)", scan_walls_5_12: "a scan of 5 to 12 walls",
        scan_walls_13_30: "a scan of 13 to 30 walls (a floor)", scan_walls_gt30: "a scan of over 30 walls", scan_named: "a scan whose rooms the phone had named",
        scan_phone: "a scan given from a phone or tablet", scan_snap: "a room corner landed on a scanned wall end",
        scan_room_used: "a scanned outline taken as a room's outline", scan_placed: "a scan placed on the drawn room it fits", scan_placed_both: "a scan placed, its outline fitting both ways round", scan_placed_picked: "a scan put into the room picked for it",
        scan_unplaced: "a scan that couldn't be matched to the floor's rooms", scan_size_differs: "a drawn room over a tenth off the scan's measured size",
        file: "\"import a plan from another app\" opened", file_made: "a plan drawn from another app's file", file_easy_floorplan: "a plan read from Easy Floorplan YAML",
        file_dxf: "a plan read from a DXF", file_floorplanner: "a plan read from Floorplanner FML", file_doors_scale: "a file's scale taken from its doors (no unit, no width typed)",
        file_unit_slip: "a plan file that looked drawn in feet or inches (said, with a press to read it so)", file_unit_fixed: "...read in that unit on the press",
        file_sc: "\"Read it from Spatial Context\" pressed", file_sc_failed: "Spatial Context couldn't be read, or had no floor traced", file_spatial_context: "a plan drawn from Spatial Context's layout",
        scan_unit_slip: "a scan file that looked drawn in feet or inches", scan_unit_fixed: "...read in that unit on the press",
        file_skipped: "a file with something left out", file_levels: "a file with several floors: which one asked", file_refused: "a plan file refused",
        file_refused_size: "a plan file refused: too large", file_refused_need_size: "a plan file refused: no unit and no width typed",
        file_refused_unreadable: "a plan file refused: not a plan file it reads", file_refused_empty: "a plan file refused: nothing to draw",
        file_room_named: "a room given the outline the file names after it" }[b] || b}`;
      if (a === "wizard_draw") return `Drawing rooms: ${{ name: "a room's name pressed above the plan (Setup Wizard)", no_room: "the plan clicked with no room chosen",
        kept: "rooms or receivers saved by the Setup Wizard without Save Layout" }[b] || b}`;
      if (a === "plan_upload") return `Mapping → Upload: ${{ sketch: "uploaded as their own sketch, not to scale", picked: "a picture picked", no_file: "Upload pressed with no picture", ok: "uploaded", bad_picture: "the picture couldn't be read", pdf: "a PDF read and drawn as a picture", bad_pdf: "a PDF that couldn't be read",
        too_large: "the picture was too large", failed: "the upload failed" }[b] || b}`;
      if (a === "scale_nudge") return `After an upload, "Set this plan's scale now": ${{ shown: "shown", first_end: "the first end tapped", both_ends: "both ends down", typed: "a length typed", refused: "a Save refused", not_to_scale: "\"This picture isn't to scale\" pressed", per_axis: "saved with each direction its own scale (a sketch)", measured_one: "saved with one length", measured_two: "saved with two lengths", later: "Later pressed", reminder_measure: "the \"No scale yet\" line's Measure pressed",
        via_upload: "a first scale saved after an upload", via_setup: "a first scale saved from Setup", via_getting_started: "a first scale saved from Getting started",
        via_wizard: "a first scale saved in the Setup Wizard", via_reminder: "a first scale saved from a \"No scale yet\" line",
        via_plans: "a first scale saved from the Plans tool", via_stack: "a first scale saved from Line up floors" }[b] || b}`;
      if (a === "setup_next") return `Setup: "Next" pressed, on to the ${{ rooms: "rooms", floors: "floor heights", receivers: "receivers", phone: "phone or watch", calibration: "calibration" }[b] || b} step`;
      if (a === "setup_receivers_rooms") return `Setup: "Put my receivers in their rooms" ${{ pressed: "pressed", undone: "undone" }[b] || b}`;
      if (a === "setup_receivers_placed") return `Setup: "Put my receivers in their rooms" placed ${W_ROOMS_BAND[b] ? W_ROOMS_BAND[b].replace("room", "receiver") : b}`;
      if (a === "setup_step" || a === "setup_skip") {
        const step = { plan: "floor plan", scale: "scale", floors: "floors and heights", rooms: "rooms", receivers: "receivers", phone: "phone or watch", calibration: "calibration" }[b] || b;
        return `Setup: ${a === "setup_step" ? "reached" : "skipped"} the ${step} step`;
      }
      if (a === "proxy_rate_drops") return `A receiver's reading rate dropped (${b} a day)`;
      // Add-ons (telemetry.ADDON_EVENTS).
      if (a === "addon_offer") return `Add-on offered: ${W_ADDONS.addon[c] || c} on ${W_ADDONS.place[b] || b}`;
      if (a === "addon_buy") return `Add-on's site opened: ${W_ADDONS.addon[c] || c}, from ${W_ADDONS.place[b] || b}`;
      if (a === "addon_key") return `Licence card: ${W_ADDONS.key[b] || b}`;
      if (a === "addon_gained") return `Add-on gained: ${W_ADDONS.addon[b] || b}`;
      if (a === "addon_gained_in") return `An add-on gained ${W_ADDONS.sale[b] || b}`;
      if (a === "addon_sale_card") return `The Overview's sale card: ${W_ADDONS.card[b] || b}`;
      if (a === "addon_used") return `Used ${W_ADDONS.addon[b] || b}`;
      return tidy(key);
    }
  }
  return tidy(key);
}

// ── pieces ───────────────────────────────────────────────────────────────────

function fmt(v) {
  const x = Number(v);
  return Number.isFinite(x) && String(v).trim() !== "" ? x.toLocaleString() : String(v ?? "");
}

function pctOf(v, total) {
  if (!total) return null;
  const p = 100 * (Number(v) || 0) / total;
  return p > 0 && p < 1 ? "<1%" : `${Math.round(p)}%`;
}

function orderBuckets(map) {
  // "<= 2", "<= 4", "> 32" sort numerically, not as strings
  if (!map) return map;
  const keys = Object.keys(map).sort((a, b) => {
    const na = parseFloat(a.replace(/[^\d.-]/g, "")), nb = parseFloat(b.replace(/[^\d.-]/g, ""));
    if (a.startsWith(">") !== b.startsWith(">")) return a.startsWith(">") ? 1 : -1;
    return na - nb;
  });
  const out = {};
  for (const k of keys) out[k] = map[k];
  return out;
}

const PERSON = () => svg("svg", { viewBox: "0 0 16 16", "aria-hidden": "true" }, [
  svg("circle", { cx: 8, cy: 5, r: 2.8 }),
  svg("path", { d: "M2.6 14c.7-2.9 2.8-4.4 5.4-4.4s4.7 1.5 5.4 4.4" }),
]);

function tile(el, label, value, sub) {
  return el("div", { class: "ib-card ib-tile" }, [
    el("div", { class: "ib-tile-label" }, label),
    el("div", { class: "ib-tile-value" }, fmt(value)),
    sub ? el("div", { class: "ib-tile-sub" }, sub) : null,
  ]);
}

/** A card: title, Table/Chart toggle, the question pill, then the chart or its table. */
function cardShell(el, title, ask, chart, table) {
  const head = el("div", { class: "ib-card-head" }, [el("div", { class: "ib-card-title" }, title)]);
  const body = el("div");
  const card = el("div", { class: "ib-card" }, [head, ask ? el("div", { class: "ib-q" }, ask) : null, body]);
  if (!table) { body.appendChild(chart()); return card; }
  const btn = el("button", { class: "ib-toggle", type: "button" });
  const paint = () => {
    const on = _tables.has(title);
    btn.textContent = on ? "Chart" : "Table";
    btn.setAttribute("aria-pressed", String(on));
    body.replaceChildren(on ? table() : chart());
  };
  btn.addEventListener("click", () => { if (_tables.has(title)) _tables.delete(title); else _tables.add(title); paint(); });
  head.appendChild(btn);
  paint();
  return card;
}

function empty(el) { return el("div", { class: "ib-empty" }, "–"); }

/** `build(limit)` drawn with the first `short` of `count` rows, and under it
 *  a "Show all" that draws every row (kept per `key` across re-renders). */
function expandable(el, key, count, short, build) {
  const out = el("div");
  const paint = () => {
    const all = _more.has(key) || count <= short;
    const kids = [build(all ? count : short)];
    if (count > short) {
      const b = el("button", { class: "ib-more", type: "button", "aria-expanded": String(all) }, all ? "Show fewer ▴" : `Show all ${fmt(count)} ▾`);
      b.addEventListener("click", () => { if (_more.has(key)) _more.delete(key); else _more.add(key); paint(); });
      kids.push(b);
    }
    out.replaceChildren(...kids);
  };
  paint();
  return out;
}

/** A table; with `key`, a long one shows its first SHORT_ROWS until "Show all". */
function dataTable(el, cols, rows, key = null) {
  const draw = (limit) => {
    const t = el("table", { class: "ib-table" });
    t.appendChild(el("tr", {}, cols.map((c, i) => el("th", { class: i ? "num" : "" }, c))));
    for (const r of rows.slice(0, limit)) t.appendChild(el("tr", {}, r.map((v, i) => el("td", { class: i ? "num" : "" }, String(v)))));
    return el("div", { class: "ib-scroll" }, [t]);
  };
  return key ? expandable(el, "rows:" + key, rows.length, SHORT_ROWS, draw) : draw(rows.length);
}

/**
 * Horizontal bars, one hue. With a total, each bar is a share of it on a
 * fixed 0–100% scale (gridlines at quarters) and the share sits at the tip;
 * without one, bars scale to the largest value and only counts are shown.
 * `ranked` numbers the rows (a list sorted by count); bucketed distributions
 * keep their natural order and go unnumbered.
 */
function barCard(el, { title, ask, map, total = null, unit = "installs", limit = 10, ranked = true, kind = null }) {
  const name = (k) => kind ? word(kind, k) : k;
  const entries = Object.entries(map || {}).map(([k, v]) => [k, Number(v) || 0]);
  if (ranked) entries.sort((a, b) => b[1] - a[1]);
  const person = unit === "installs";
  // A ranked list shows its top few; a grouped one (sizes) is short and shows whole.
  const short = ranked ? Math.min(limit, SHORT) : entries.length;
  const chart = () => expandable(el, title, entries.length, short, (limit) => {
    if (!entries.length) return empty(el);
    const shown = entries.slice(0, limit);
    const max = Math.max(...shown.map(e => e[1]), 1);
    const scale = total || max;
    const cw = Math.max(...shown.map(e => fmt(e[1]).length)) + (person ? 4 : 2);
    const cols = `${ranked ? "18px " : ""}minmax(90px,48%) minmax(0,1fr) ${cw}ch`;
    const wrap = el("div", { class: "ib-rows" + (total ? " ib-scaled" : ""), style: `--ib-cols:${cols}` });
    shown.forEach(([k, v], i) => {
      const w = Math.min(100, (v / scale) * 100);
      const p = total ? pctOf(v, total) : null;
      const inside = p && w >= 70;
      const fill = el("div", { class: "ib-fill", style: `width:${w.toFixed(2)}%${v > 0 ? ";min-width:2px" : ""}` },
        inside ? [el("span", { class: "ib-pct-in" }, p)] : []);
      const hover = (total ? `${name(k)}: ${fmt(v)} of ${fmt(total)} ${unit} (${p})` : `${name(k)}: ${fmt(v)} ${unit}`) + (kind ? `\nreport name: ${k}` : "");
      wrap.appendChild(el("div", { class: "ib-row", title: hover }, [
        ranked ? el("span", { class: "ib-rank" }, String(i + 1)) : null,
        el("span", { class: "ib-label" }, name(k)),
        el("div", { class: "ib-track" }, [fill, p && !inside ? el("span", { class: "ib-pct" }, p) : null]),
        el("span", { class: "ib-count" }, [person ? PERSON() : null, fmt(v)]),
      ]));
    });
    if (total) {
      wrap.appendChild(el("div", { class: "ib-axis" }, [
        ranked ? el("span") : null, el("span"),
        el("div", { class: "ib-axis-track" }, ["0%", "25%", "50%", "75%", "100%"].map((t, i) => el("span", { style: `left:${i * 25}%` }, t))),
        el("span"),
      ]));
    }
    const foot = [el("span", { class: "ib-foot-item" }, total ? [person ? PERSON() : null, `${fmt(total)} ${unit}`] : `${unit} · scaled to the largest`)];
    return el("div", {}, [wrap, el("div", { class: "ib-foot" }, foot)]);
  });
  const table = entries.length ? () => dataTable(el, total ? ["", unit, "share"] : ["", unit],
    entries.map(([k, v]) => total ? [name(k), fmt(v), pctOf(v, total)] : [name(k), fmt(v)])) : null;
  return cardShell(el, title, ask, chart, table);
}

/** Bars for values shaped {count|lines, installs}: events, with the installs that produced them. */
function pairCard(el, title, ask, map, field, limit = 12, kind = null) {
  const name = (k) => kind ? word(kind, k) : k;
  const what = field === "lines" ? "lines" : "times";
  const entries = Object.entries(map || {}).map(([k, v]) => [k, Number(v && v[field]) || 0, Number(v && v.installs) || 0]);
  entries.sort((a, b) => b[1] - a[1]);
  const chart = () => expandable(el, title, entries.length, Math.min(limit, SHORT), (limit) => {
    if (!entries.length) return empty(el);
    const shown = entries.slice(0, limit);
    const max = Math.max(...shown.map(e => e[1]), 1);
    const cw = Math.max(...shown.map(e => (fmt(e[1]) + fmt(e[2])).length)) + 6;
    const wrap = el("div", { class: "ib-rows", style: `--ib-cols:18px minmax(90px,48%) minmax(0,1fr) ${cw}ch` });
    shown.forEach(([k, v, inst], i) => {
      const w = (v / max) * 100;
      wrap.appendChild(el("div", { class: "ib-row", title: `${name(k)}: ${fmt(v)} ${what} from ${fmt(inst)} installs` + (kind ? `\nreport name: ${k}` : "") }, [
        el("span", { class: "ib-rank" }, String(i + 1)),
        el("span", { class: "ib-label" }, name(k)),
        el("div", { class: "ib-track" }, [el("div", { class: "ib-fill", style: `width:${w.toFixed(2)}%${v > 0 ? ";min-width:2px" : ""}` })]),
        el("span", { class: "ib-count" }, [fmt(v), el("span", { class: "ib-sep" }, "·"), PERSON(), fmt(inst)]),
      ]));
    });
    const foot = [el("span", { class: "ib-foot-item" }, `${what} · bars scaled to the largest`)];
    return el("div", {}, [wrap, el("div", { class: "ib-foot" }, foot)]);
  });
  const table = entries.length ? () => dataTable(el, ["", what, "installs"], entries.map(([k, v, inst]) => [name(k), fmt(v), fmt(inst)])) : null;
  return cardShell(el, title, ask, chart, table);
}

/** Label · value · share. `of` is the denominator for the share (null: none). */
function kvCard(el, title, ask, triples) {
  return cardShell(el, title, ask, () => el("div", { class: "ib-kv" }, triples.map(([k, v, of]) => {
    const p = typeof v === "number" || v == null ? pctOf(v ?? 0, of) : null;
    return el("div", { class: "ib-kv-row" }, [
      el("span", { class: "ib-kv-label" }, k),
      el("span", { class: "ib-kv-value" }, fmt(v ?? 0)),
      el("span", { class: "ib-kv-pct" }, p || ""),
    ]);
  })));
}

function flagsCard(el, flags, n) {
  const keys = Object.keys(flags);
  return cardShell(el, "Problems found (installs)", "Installs where a setup check found something wrong", () => {
    if (!keys.length) return el("div", { class: "ib-ok" }, "✓ none found among installs that can check");
    return el("div", { class: "ib-kv" }, keys.map(k => {
      const sev = /crypto|callback|faulted|desync|silent/.test(k) ? "bad" : "warn";
      return el("div", { class: "ib-kv-row" }, [
        el("span", { class: "ib-kv-label ib-flag" }, [
          el("span", { class: `ib-sev ib-sev-${sev}`, title: sev === "bad" ? "serious" : "warning" }, sev === "bad" ? "✖" : "⚠"),
          el("span", { title: `report name: ${k}` }, word("flag", k)),
        ]),
        el("span", { class: "ib-kv-value" }, fmt(flags[k])),
        el("span", { class: "ib-kv-pct" }, pctOf(flags[k], n) || ""),
      ]);
    }));
  });
}

function installsTable(el, rows) {
  const card = el("div", { class: "ib-card" }, [
    el("div", { class: "ib-card-head" }, [el("div", { class: "ib-card-title" }, `Installs (${rows.length})`)]),
  ]);
  const t = el("table", { class: "ib-table ib-installs" });
  const cols = ["id", "first", "last", "days", "stage", "version", "ha", "tier", "scanners", "floors", "rooms", "maps", "cal", "irks", "irks_resolving", "objects", "identified", "pbd", "uptime", "flags"];
  const numeric = new Set(["days", "scanners", "floors", "rooms", "maps", "cal", "irks", "irks_resolving", "objects", "identified"]);
  const HEAD = {
    id: ["install", "The start of a random id. Says nothing about who or where."],
    first: ["first report", "Day of the first usage report"], last: ["last report", "Day of the latest usage report"],
    days: ["days", "Days it has sent a report"], stage: ["setup", "The furthest setup step reached"],
    version: ["PadSpan", "PadSpan version"], ha: ["HA", "Home Assistant version"], tier: ["licence", "Free, Pro or Bright"],
    scanners: ["receivers", "Bluetooth receivers"], floors: ["floors", "Floors"], rooms: ["rooms", "Rooms"],
    maps: ["plans", "Floor plans"], cal: ["cal. points", "Calibration points"], irks: ["phone keys", "Phones added by their key (IRK)"],
    irks_resolving: ["keys working", "Phone keys that recognised a phone"], objects: ["devices seen", "Bluetooth devices PadSpan holds"],
    identified: ["named", "Devices given a name or identified"], pbd: ["Private BLE", "Home Assistant Private BLE Device entries (+Bermuda: Bermuda also runs)"],
    uptime: ["up for", "Time since Home Assistant last started"], flags: ["problems", "Setup checks that found something wrong"],
  };
  const headRow = el("tr", {}, cols.map(c => el("th", { class: numeric.has(c) ? "num" : "", title: (HEAD[c] || [c, ""])[1] }, (HEAD[c] || [c])[0])));
  const trs = [];
  for (const r of rows) {
    const tr = el("tr");
    for (const c of cols) {
      let v = r[c];
      if (c === "flags") v = (v || []).map(f => word("flag", f)).join("; ") || "–";
      if (c === "stage") v = v ? word("stage", v) : "–";
      if (c === "tier") v = word("tier", v);
      if (c === "pbd") v = r.bermuda ? `${v} +Bermuda` : String(v);
      const cls = [numeric.has(c) ? "num" : "", c === "id" ? "mono" : "", c === "flags" && r.flags && r.flags.length ? "ib-flagged" : ""].filter(Boolean).join(" ");
      tr.appendChild(el("td", { class: cls }, numeric.has(c) ? fmt(v ?? "") : String(v ?? "")));
    }
    trs.push(tr);
  }
  // A filter over every column (an id, a version, a problem), then the first
  // SHORT_ROWS of what matches until "Show all".
  const q = el("input", { class: "ib-filter", type: "search", placeholder: "Filter: an id, a version, a problem…", "aria-label": "Filter installs" });
  const holder = el("div");
  const paint = () => {
    const f = String(q.value || "").trim().toLowerCase();
    const hit = f ? trs.filter(tr => tr.textContent.toLowerCase().includes(f)) : trs;
    holder.replaceChildren(expandable(el, "rows:installs", hit.length, SHORT_ROWS, (limit) => {
      t.replaceChildren(headRow, ...hit.slice(0, limit));
      return el("div", { class: "ib-scroll" }, [t]);
    }));
  };
  q.addEventListener("input", paint);
  card.querySelector(".ib-card-head").appendChild(q);
  paint();
  card.appendChild(holder);
  return card;
}

/** A single-series column chart with a hover tooltip, plus a table view. */
function columnCard(el, title, ask, data, yOf, labelOf) {
  const chart = () => {
    // Narrower viewBox on a phone so the 9px axis text stays about 9px once scaled.
    const W = (typeof window !== "undefined" && window.innerWidth < 720) ? 340 : 520;
    const H = 150, PL = 30, PB = 20, PT = 10, PR = 6;
    const wrap = el("div", { class: "ib-cols-chart" });
    const vals = data.map(yOf).map(v => Number(v) || 0);
    if (!vals.length) return empty(el);
    const max = Math.max(...vals, 1);
    const plotW = W - PL - PR, plotH = H - PT - PB;
    const slot = plotW / Math.max(data.length, 1);
    const bw = Math.max(2, Math.min(24, slot - 2));
    const g = svg("svg", { viewBox: `0 0 ${W} ${H}`, width: "100%", style: "display:block;overflow:visible" });
    // recessive grid: three hairlines
    for (const f of [0, 0.5, 1]) {
      const y = PT + plotH - f * plotH;
      g.appendChild(svg("line", { x1: PL, x2: W - PR, y1: y, y2: y, style: "stroke:var(--ib-grid)", "stroke-width": 1 }));
      g.appendChild(svg("text", { x: PL - 6, y: y + 3, "text-anchor": "end", "font-size": 9, style: "fill:var(--ib-ink3)" }, Math.round(max * f).toLocaleString()));
    }
    const tip = el("div", { class: "ib-tip" });
    // The last entry is always today (stats.php builds per_day oldest-first,
    // today last) and is still accumulating for the rest of the Pacific day —
    // plotted as an equal bar next to finished days, a normal mid-day dip here
    // reads as a cliff. Dimmed + labelled so it isn't compared 1:1 with a
    // completed day at a glance.
    const todayIdx = data.length - 1;
    data.forEach((d, i) => {
      const isToday = i === todayIdx;
      const v = vals[i];
      const x = PL + i * slot + (slot - bw) / 2;
      const h = Math.max(Math.round((v / max) * plotH), v > 0 ? 2 : 0);
      const y = PT + plotH - h;
      const r = Math.min(4, h, bw / 2);
      // 4px rounded data-end, square at the baseline
      const bar = svg("path", {
        d: h ? `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + bw - r}Q${x + bw},${y} ${x + bw},${y + r}V${y + h}Z` : "",
        style: "fill:var(--ib-accent)", opacity: isToday ? 0.45 : 1,
      });
      // hit target bigger than the mark
      const hit = svg("rect", { x: PL + i * slot, y: PT, width: slot, height: plotH, fill: "transparent" });
      hit.addEventListener("mouseenter", () => {
        tip.textContent = isToday ? `${labelOf(d)} · ${v.toLocaleString()} so far (today, still counting)` : `${labelOf(d)} · ${v.toLocaleString()}`;
        tip.style.display = "block";
        // Compute against the chart's actual rendered width (not the viewBox's
        // width) and clamp so a narrow single-column layout can't push the
        // tooltip past either edge of the card.
        const rect = g.getBoundingClientRect();
        const wrapRect = wrap.getBoundingClientRect();
        const scale = rect.width / W;
        const centre = (rect.left - wrapRect.left) + (x + bw / 2) * scale;
        const leftPx = Math.max(0, Math.min(wrapRect.width - tip.offsetWidth, centre - tip.offsetWidth / 2));
        tip.style.left = `${leftPx.toFixed(1)}px`;
        bar.style.fill = "var(--ib-ink)";
      });
      hit.addEventListener("mouseleave", () => { tip.style.display = "none"; bar.style.fill = "var(--ib-accent)"; });
      g.appendChild(bar); g.appendChild(hit);
      if (i === 0 || i === data.length - 1 || i === Math.floor(data.length / 2)) {
        const anchor = i === 0 ? "start" : i === data.length - 1 ? "end" : "middle";
        const tx = anchor === "start" ? x : anchor === "end" ? x + bw : x + bw / 2;
        g.appendChild(svg("text", { x: tx, y: H - 5, "text-anchor": anchor, "font-size": 9, style: "fill:var(--ib-ink3)" }, String(labelOf(d)).slice(5) + (isToday ? " (today)" : "")));
      }
    });
    wrap.appendChild(g);
    wrap.appendChild(tip);
    const last = vals.length > 1 ? vals[vals.length - 2] : null;
    return el("div", {}, [wrap, el("div", { class: "ib-foot" }, [
      el("span", { class: "ib-foot-item" }, `peak ${max.toLocaleString()}`),
      last != null ? el("span", { class: "ib-foot-item" }, `yesterday ${last.toLocaleString()}`) : null,
      el("span", { class: "ib-foot-item" }, "today dimmed, still counting"),
    ])]);
  };
  const table = data.length ? () => dataTable(el, ["day", "count"],
    data.map((d, i) => [labelOf(d) + (i === data.length - 1 ? " (today, so far)" : ""), fmt(yOf(d) ?? 0)]).reverse()) : null;
  return cardShell(el, title, ask, chart, table);
}

function styleEl() {
  const st = document.createElement("style");
  st.textContent = `
#installbase{--ib-ink:#e8f0ea;--ib-ink2:rgba(226,240,232,.66);--ib-ink3:rgba(226,240,232,.44);--ib-line:#1b3526;
  --ib-grid:rgba(120,190,155,.15);--ib-stripe:rgba(120,190,155,.045);--ib-surface:#0f1a12;--ib-accent:#45a878;
  --ib-warn:#fbbf24;--ib-bad:#f87171;--ib-mono:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
  max-width:1280px;margin:0 auto;padding:0 0 40px;color:var(--ib-ink)}
#installbase *{box-sizing:border-box}
#installbase .ib-kicker{font:600 11px/1 var(--ib-mono);letter-spacing:.14em;text-transform:uppercase;color:var(--ib-accent)}
#installbase .ib-hero{padding:14px 0 4px}
#installbase .ib-title-row{display:flex;align-items:center;gap:12px;margin-top:10px}
#installbase .ib-h1{margin:0;font-size:clamp(32px,6vw,54px);line-height:.95;font-weight:800;letter-spacing:-.015em;text-transform:uppercase}
#installbase .ib-lede{margin:10px 0 0;max-width:76ch;font-size:13px;line-height:1.65;color:var(--ib-ink2)}
#installbase .ib-toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:16px 0 0}
#installbase .ib-status{font-size:11px;color:var(--ib-ink3)}
#installbase .ib-nav{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 0;padding:8px 0;border-bottom:1px solid var(--ib-line);position:sticky;top:0;z-index:5;background:var(--bg,#0a150e)}
#installbase .ib-nav-gap{flex:1}
#installbase .ib-chip-act{border-style:solid;color:var(--ib-ink3)}
#installbase .ib-chip{width:auto;margin:0;background:transparent;border:1px dashed rgba(120,190,155,.38);border-radius:999px;padding:5px 11px;color:var(--ib-ink2);font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;cursor:pointer}
#installbase .ib-chip b{font-family:var(--ib-mono);color:var(--ib-accent);margin-right:6px}
#installbase .ib-chip:hover{color:var(--ib-ink);border-style:solid;background:rgba(120,190,155,.08)}
#installbase .ib-sec{margin:0;border-bottom:1px solid var(--ib-line);scroll-margin-top:52px}
#installbase .ib-sec-head{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 12px;padding:14px 4px;cursor:pointer;list-style:none;border-radius:8px}
#installbase .ib-sec-head::-webkit-details-marker{display:none}
#installbase .ib-sec-head:hover{background:rgba(120,190,155,.06)}
#installbase .ib-sec-head:focus-visible{outline:2px solid var(--ib-accent);outline-offset:2px}
#installbase .ib-chev{color:var(--ib-accent);font-size:12px;width:12px;display:inline-block;transition:transform .15s}
#installbase .ib-sec[open] > .ib-sec-head .ib-chev{transform:rotate(90deg)}
#installbase .ib-num{font:700 12px/1 var(--ib-mono);color:var(--ib-accent)}
#installbase .ib-h{margin:0;font-size:18px;line-height:1.1;font-weight:800;letter-spacing:.01em;text-transform:uppercase}
#installbase .ib-headline{font-size:12px;color:var(--ib-ink2);font-variant-numeric:tabular-nums}
#installbase .ib-sec-body{padding:0 0 22px}
#installbase .ib-sec-body > .ib-lede{margin-top:0;font-size:12px;color:var(--ib-ink3)}
#installbase .ib-att{display:flex;flex-direction:column;gap:4px;margin-top:4px}
#installbase .ib-att-row{display:grid;grid-template-columns:10px minmax(0,1fr) auto 14px;gap:10px;align-items:center;width:100%;margin:0;padding:8px 12px;border-radius:10px;border:1px solid var(--ib-line);background:var(--ib-surface);color:var(--ib-ink);font-size:13px;text-align:left;cursor:pointer}
#installbase .ib-att-row:hover{border-color:var(--ib-accent)}
#installbase .ib-att-dot{width:8px;height:8px;border-radius:50%;background:var(--ib-ink3)}
#installbase .ib-att-bad .ib-att-dot{background:var(--ib-bad)}
#installbase .ib-att-warn .ib-att-dot{background:var(--ib-warn)}
#installbase .ib-att-info .ib-att-dot{background:var(--ib-accent)}
#installbase .ib-att-fig{color:var(--ib-ink2);font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap}
#installbase .ib-att-go{color:var(--ib-ink3)}
#installbase .ib-more{width:auto;margin:8px 0 0;padding:4px 12px;border-radius:999px;background:transparent;border:1px solid var(--ib-line);color:var(--ib-accent);font-size:11px;font-weight:600;cursor:pointer}
#installbase .ib-more:hover{border-color:var(--ib-accent)}
#installbase .ib-filter{width:min(100%,260px);margin:0;padding:5px 10px;border-radius:8px;border:1px solid var(--ib-line);background:#0a150e;color:var(--ib-ink);font-size:12px}
#installbase .ib-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr));gap:12px;margin-top:12px}
#installbase .ib-grid-wide{grid-template-columns:repeat(auto-fill,minmax(min(100%,460px),1fr))}
#installbase .ib-card{background:var(--ib-surface);border:1px solid var(--ib-line);border-radius:12px;padding:12px 14px 10px;min-width:0;position:relative}
#installbase .ib-card-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
#installbase .ib-card-title{font-size:14px;font-weight:700;color:var(--ib-ink);min-width:0}
#installbase .ib-toggle{width:auto;margin:0;padding:3px 10px;border-radius:999px;background:transparent;border:1px solid var(--ib-line);color:var(--ib-ink2);font-size:10px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;cursor:pointer;flex-shrink:0}
#installbase .ib-toggle:hover{border-color:var(--ib-accent);color:var(--ib-ink)}
#installbase .ib-toggle[aria-pressed="true"]{border-color:var(--ib-accent);color:var(--ib-ink);background:rgba(69,168,120,.12)}
#installbase .ib-q{margin:4px 0 8px;font-size:11px;line-height:1.4;color:var(--ib-ink3)}
#installbase .ib-rows{display:flex;flex-direction:column}
#installbase .ib-row,#installbase .ib-axis{display:grid;grid-template-columns:var(--ib-cols);column-gap:10px;align-items:center;padding:0 6px;font-size:12px}
#installbase .ib-row{min-height:26px;border-radius:6px}
#installbase .ib-row:nth-child(odd){background:var(--ib-stripe)}
#installbase .ib-row:hover{background:rgba(120,190,155,.13)}
#installbase .ib-rank{color:var(--ib-ink3);font:500 11px/1 var(--ib-mono);text-align:right}
#installbase .ib-label{color:var(--ib-ink);line-height:1.3;padding:5px 0;overflow-wrap:anywhere}
#installbase .ib-track{align-self:stretch;display:flex;align-items:center;min-width:0}
#installbase .ib-scaled .ib-track{background:linear-gradient(90deg,var(--ib-grid) 1px,transparent 1px) 0 0/25% 100% repeat-x;box-shadow:inset -1px 0 0 var(--ib-grid)}
#installbase .ib-fill{position:relative;height:14px;background:var(--ib-accent);border-radius:0 4px 4px 0}
#installbase .ib-pct{margin-left:6px;font-size:10px;font-weight:600;color:var(--ib-ink2);font-variant-numeric:tabular-nums;white-space:nowrap}
#installbase .ib-pct-in{position:absolute;right:6px;top:50%;transform:translateY(-50%);font-size:10px;font-weight:700;color:#06200f;font-variant-numeric:tabular-nums}
#installbase .ib-count{display:inline-flex;align-items:center;justify-content:flex-end;gap:4px;color:var(--ib-ink2);font-size:11px;font-variant-numeric:tabular-nums;white-space:nowrap}
#installbase .ib-count svg,#installbase .ib-foot-item svg{width:12px;height:12px;stroke:currentColor;fill:none;stroke-width:1.5;flex-shrink:0}
#installbase .ib-sep{color:var(--ib-ink3);margin:0 2px}
#installbase .ib-axis{height:18px}
#installbase .ib-axis-track{position:relative;height:100%}
#installbase .ib-axis-track span{position:absolute;top:5px;transform:translateX(-50%);font-size:9px;color:var(--ib-ink3);font-variant-numeric:tabular-nums}
#installbase .ib-axis-track span:first-child{transform:none}
#installbase .ib-axis-track span:last-child{transform:translateX(-100%)}
#installbase .ib-foot{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;margin-top:10px;padding-top:10px;border-top:1px solid var(--ib-grid);font-size:10px;color:var(--ib-ink3)}
#installbase .ib-foot-item{display:inline-flex;align-items:center;gap:4px}
#installbase .ib-empty{padding:10px 0;color:var(--ib-ink3)}
#installbase .ib-ok{padding:6px 0;font-size:12px;color:var(--ib-ink2)}
#installbase .ib-kv{display:flex;flex-direction:column}
#installbase .ib-kv-row{display:grid;grid-template-columns:minmax(0,1fr) auto 40px;gap:10px;align-items:center;min-height:28px;padding:0 6px;border-radius:6px;font-size:12px}
#installbase .ib-kv-row:nth-child(odd){background:var(--ib-stripe)}
#installbase .ib-kv-label{color:var(--ib-ink);white-space:pre-wrap;min-width:0}
#installbase .ib-kv-value{color:var(--ib-ink);font-weight:600;font-variant-numeric:tabular-nums;text-align:right}
#installbase .ib-kv-pct{color:var(--ib-ink3);font-size:10px;font-variant-numeric:tabular-nums;text-align:right}
#installbase .ib-flag{display:flex;align-items:center;gap:8px;font-size:12px}
#installbase .ib-sev{font-weight:700;width:14px;text-align:center;font-family:inherit}
#installbase .ib-sev-warn{color:var(--ib-warn)}
#installbase .ib-sev-bad{color:var(--ib-bad)}
#installbase .ib-figs{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2.2fr);gap:12px;margin-top:8px}
#installbase .ib-herofig{display:flex;flex-direction:column;justify-content:center;background:linear-gradient(160deg,rgba(69,168,120,.16),rgba(15,26,18,1) 70%);border-color:rgba(69,168,120,.35)}
#installbase .ib-herofig-value{font-size:48px;line-height:1;font-weight:800;letter-spacing:-.02em;margin:6px 0 8px;color:var(--ib-ink)}
#installbase .ib-tiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
#installbase .ib-tile{padding:10px 12px}
#installbase .ib-tile-label{font-size:11px;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--ib-ink2)}
#installbase .ib-tile-value{font-size:24px;line-height:1.1;font-weight:700;margin-top:4px;color:var(--ib-ink)}
#installbase .ib-tile-sub{font-size:10px;line-height:1.45;margin-top:4px;color:var(--ib-ink3)}
#installbase .ib-cols-chart{position:relative}
#installbase .ib-tip{position:absolute;top:-6px;display:none;pointer-events:none;background:#0a150e;border:1px solid var(--ib-line);border-radius:8px;padding:5px 9px;font-size:11px;color:var(--ib-ink);white-space:nowrap;box-shadow:0 6px 18px rgba(0,0,0,.4)}
#installbase .ib-callout{display:flex;align-items:baseline;gap:12px;margin-top:14px;padding:14px 16px;border:1px dashed rgba(120,190,155,.38);border-radius:14px;font-size:13px;line-height:1.5;color:var(--ib-ink2)}
#installbase .ib-callout-fig{font-size:30px;font-weight:800;color:var(--ib-ink);flex-shrink:0}
#installbase .ib-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;max-width:100%}
#installbase .ib-table{width:100%;border-collapse:collapse;font-size:11px}
#installbase .ib-table th{text-align:left;padding:6px 8px;color:var(--ib-ink3);font-weight:600;letter-spacing:.04em;text-transform:uppercase;font-size:9px;border-bottom:1px solid var(--ib-line);white-space:nowrap}
#installbase .ib-table td{padding:6px 8px;border-bottom:1px solid var(--ib-grid);white-space:nowrap;color:var(--ib-ink)}
#installbase .ib-table tr:nth-child(even) td{background:var(--ib-stripe)}
#installbase .ib-table .num{text-align:right;font-variant-numeric:tabular-nums}
#installbase .ib-table .mono{font-family:var(--ib-mono);color:var(--ib-accent)}
#installbase .ib-table .ib-flagged{color:var(--ib-warn)}
#installbase .ib-installs{margin-top:10px}
#installbase .ib-note{margin-top:10px;font-size:10px;color:var(--ib-ink3)}
#installbase .ib-pin-wrap{display:flex;justify-content:center;padding:12vh 0 40px}
#installbase .ib-pin{width:min(100%,320px);background:var(--ib-surface);border:1px solid var(--ib-line);border-radius:16px;padding:22px 20px;text-align:center}
#installbase .ib-pin-title{margin-top:10px;font-size:18px;font-weight:800;text-transform:uppercase;letter-spacing:-.005em}
#installbase .ib-pin-sub{margin-top:6px;font-size:12px;color:var(--ib-ink2)}
#installbase .ib-pin-row{display:flex;gap:8px;margin-top:16px}
#installbase .ib-pin-input{flex:1;min-width:0;margin:0;padding:9px 12px;border-radius:10px;border:1px solid #2d6a4f;background:#0a150e;color:var(--ib-ink);font-size:16px;letter-spacing:.3em;text-align:center}
#installbase .ib-pin-input:focus{outline:2px solid var(--ib-accent);outline-offset:1px}
#installbase .ib-pin-btn{width:auto;margin:0;padding:9px 14px;border-radius:10px;border:1px solid var(--ib-accent);background:rgba(69,168,120,.18);color:var(--ib-ink);font-weight:700;cursor:pointer}
#installbase .ib-pin-btn:hover{background:rgba(69,168,120,.3)}
#installbase .ib-pin-msg{min-height:16px;margin-top:10px;font-size:12px;color:var(--ib-bad)}
@media (max-width:720px){
  #installbase .ib-figs{grid-template-columns:minmax(0,1fr)}
  #installbase .ib-tiles{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  #installbase .ib-herofig-value{font-size:52px}
  #installbase .ib-card{padding:14px 12px 10px}
  #installbase .ib-headline{flex-basis:100%;padding-left:24px}
  #installbase .ib-axis-track span:nth-child(2n){display:none}
}`;
  return st;
}
