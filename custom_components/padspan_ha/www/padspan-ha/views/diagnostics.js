// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
/**
 * Diagnostics view — compact JSON dump of UI and backend state.
 * Only includes labelled / confirmed / recently-seen devices to keep
 * the output small enough to paste into a chat or AI conversation.
 */

// Monitor → Export for support's rules: whose devices are "mine", and phones'
// identity keys (IRKs) left out of anything meant to be sent.
const { _isMine, hideIrks } = await import(`./monitor.js${new URL(import.meta.url).search}`);
// Where the report goes: hello@traks.ca, or a GitHub issue.
const { SUPPORT_MAIL, ISSUES_NEW_URL } = await import(`./editions.js${new URL(import.meta.url).search}`);
// The screen's words in the panel's language (views/i18n.js; English is the
// key). The report itself stays as it is: it goes to support.
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`);
// A big crowd's strangers not heard for 15 minutes, asked for when this screen opens (views/held_objects.js).
const HELD = await import(`./held_objects.js${new URL(import.meta.url).search}`);

// Errors PadSpan handled quietly (quiet_errors.py), asked for at most every 30 s.
let _quietCache = null;
let _quietFetchTs = 0;
const _QUIET_TTL_MS = 30000;

export function render(ctx){
  const { el } = ctx.helpers;
  const root = el("section",{id:"diagnostics"});
  root.className = ctx.state.view==="diagnostics" ? "" : "hidden";

  // ── Build a trimmed snapshot: only devices with a label, confirmation,
  //    or an identified name, and only those seen in the last 24 hours.
  const MAX_AGE_S = 86400;
  const snap = ctx.state.live && ctx.state.live.snapshot;
  let trimmedSnap = null;
  let totalDevices = 0;
  let includedDevices = 0;
  if (snap && typeof snap === "object") {
    trimmedSnap = {};
    // The devices are the snapshot's objects.list. (This loop went over the
    // snapshot's own top-level keys, rooms, ble, objects and so on, so the
    // report counted those as "devices" and listed almost none.)
    const list = (snap.objects && Array.isArray(snap.objects.list)) ? snap.objects.list : [];
    totalDevices = HELD.totalCount(snap.objects, list.length);   // with a big crowd's held strangers, as before
    for (const d of list) {
      if (!d || typeof d !== "object") continue;
      const k = d.key || d.address || d.entity_id;
      if (!k) continue;
      // The person's own devices only: named by them, linked to Home
      // Assistant, or a phone known by its key (monitor.js _isMine). "A name
      // or a room" let everything in: the server names every Bluetooth object
      // (its address when nothing else) and gives every heard one the room of
      // its loudest receiver, so the report held every passing device
      // (thousands on a busy street, built again on every 5 s update).
      if (!_isMine(d)) continue;
      // Skip very stale entries: the freshest age the object or its sources
      // report is over 24 h. Nothing reported (an entity) is kept.
      const ages = [d.age_s, ...(Array.isArray(d.sources) ? d.sources.map(s => s && s.age_s) : [])]
        .filter(a => typeof a === "number" && Number.isFinite(a));
      if (ages.length && Math.min(...ages) > MAX_AGE_S) continue;
      // Compact: strip all_addresses if huge (e.g. Pixel phone with 200+ MACs)
      const copy = Object.assign({}, d);
      if (copy.all_addresses && copy.all_addresses.length > 10) {
        copy.all_addresses = copy.all_addresses.slice(0, 5);
        copy._addr_truncated = true;
      }
      // Trim sources to top 6 by RSSI
      if (copy.sources && copy.sources.length > 6) {
        copy.sources = copy.sources
          .slice()
          .sort((a, b) => (b.rssi || -999) - (a.rssi || -999))
          .slice(0, 6);
        copy._sources_truncated = true;
      }
      trimmedSnap[k] = copy;
      includedDevices++;
    }
  }

  const payload = {
    ui: {
      version: ctx.state.version,
      buildId: ctx.state.buildId,
      view: ctx.state.view,
      dataMode: ctx.state.dataMode,
      timing: ctx.state.timing,
      wsCounts: ctx.state.wsCounts,
    },
    backend: {
      versionInfo: ctx.state.versionInfo,
      status: ctx.state.status,
      roomTagMap: ctx.state.roomTagMap,
      maps: ctx.state.maps.list,
    },
    snapshot: {
      _summary: `${includedDevices} of ${totalDevices} devices (labelled/confirmed/known phones, seen <24h)`,
      devices: trimmedSnap,
    },
    autoDiagnostics: ctx.state.diag,
  };

  const text = hideIrks(JSON.stringify(payload, null, 2));

  // Use a textarea so manual select/copy always works (even on http:// where
  // navigator.clipboard is often blocked).
  const ta = el("textarea", {
    class: "mono",
    style: "width:100%;height:420px;resize:vertical;white-space:pre;overflow:auto;",
    readonly: true,
  });
  ta.value = text;

  const selectAll = ()=>{
    ta.focus();
    ta.select();
  };

  const btnSelect = el("button",{class:"btn"}, t("Select All"));
  btnSelect.addEventListener("click", ()=>{
    selectAll();
    ctx.toast(t("Selected. Press Ctrl/Cmd+C to copy."));
  });

  const btnDownload = el("button",{class:"btn"}, t("Download Report"));
  btnDownload.addEventListener("click", ()=>{
    const ts = new Date().toISOString().replace(/[:.]/g,"-").slice(0,19);
    const blob = new Blob([text], {type:"application/json"});
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `padspan-diag-${ts}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    ctx.toast(t("Downloaded diagnostic report."));
  });

  // The report onto the clipboard: true if it got there.
  const copyReport = async ()=>{
    // Try modern clipboard first (works on https:// or localhost)
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (e) {}

    // Fallback: hidden textarea on document.body (bypasses HA shadow DOM)
    try {
      const tmp = document.createElement("textarea");
      tmp.value = text;
      tmp.setAttribute("readonly", "");
      tmp.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
      document.body.appendChild(tmp);
      tmp.focus();
      tmp.select();
      const ok = document.execCommand && document.execCommand("copy");
      document.body.removeChild(tmp);
      if (ok) return true;
    } catch (e2) {}
    return false;
  };

  const btnCopy = el("button",{class:"btn"}, t("Copy"));
  btnCopy.addEventListener("click", async ()=>{
    if (await copyReport()) { ctx.toast(t("Copied diagnostics.")); return; }
    // Last resort: select in the visible textarea
    selectAll();
    ctx.toast(t("Auto-copy blocked. Text selected — press Ctrl+C."), true);
  });

  // "Email support" and "Open an issue" (2026-11-21): the same report, copied
  // first, and the email or the new issue opened to paste it into. Links, so
  // the browser opens them the way it opens any mail or web link.
  const sendTo = (label, href, pasted, attr)=>{
    const a = el("a",{class:"btn","data-diag-send":attr,href,target:"_blank",rel:"noopener noreferrer",style:"text-decoration:none"}, label);
    a.addEventListener("click", async ()=>{
      if (await copyReport()) ctx.toast(pasted);
      else { selectAll(); ctx.toast(t("Auto-copy blocked. The report is selected: press Ctrl+C, then paste it."), true); }
    });
    return a;
  };
  const btnMail = sendTo(t("Email support"), SUPPORT_MAIL, t("Report copied: paste it into the email."), "mail");
  const btnIssue = sendTo(t("Open an issue"), ISSUES_NEW_URL, t("Report copied: paste it into the issue, and remove personal details first: issues are public."), "issue");

  const sizeKb = Math.round(text.length / 1024);
  root.appendChild(el("div",{class:"grid grid-wide"},[
    el("div",{class:"card"},[
      el("div",{style:"display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"},[
        el("div",{},[
          el("div",{style:"display:flex;align-items:center;gap:8px"},[
            el("div",{style:"font-weight:700"}, t("Diagnostics")),
            ctx.helpers.helpBtn("diagnostics"),
          ]),
          el("div",{class:"muted"}, t("{n} devices · {kb} KB — when something breaks, email it to hello@traks.ca or attach it to a GitHub issue (issues are public: remove personal details first)", { n: includedDevices, kb: sizeKb })),
          el("div",{class:"muted","data-diag-privacy":"",style:"margin-top:4px"},
            t("It names your rooms, floor plans and devices, with their Bluetooth addresses, so look it over before you send it. Phones' identity keys (IRKs) are left out.")),
        ]),
        el("div",{style:"display:flex;gap:8px;align-items:center;flex-wrap:wrap"},[ btnSelect, btnCopy, btnDownload, btnMail, btnIssue ])
      ]),
      ta,
    ]),

    el("div",{class:"card"},[
      el("div",{style:"font-weight:700"}, t("Install Verification")),
      el("div",{class:"muted"}, t("If UI/Backend versions differ, HA is serving an older install or cached JS.")),
      el("div",{class:"mono"}, t("UI: v{version} • build {build}", { version: ctx.state.version, build: ctx.state.buildId })),
      el("div",{class:"mono"}, t("Backend: {info}", { info: ctx.state.versionInfo ? JSON.stringify(ctx.state.versionInfo) : t("unknown") })),
      el("div",{class:"muted", style:"margin-top:8px"}, t("If backend version differs from UI, you likely have multiple installs (HACS + manual, or multiple custom_components copies). Remove duplicates and restart HA.")),
    ]),
  ]));

  // ── Errors PadSpan handled quietly ──────────────────────────────────────
  // For an administrator only, and never in the report above: an error's
  // text can name rooms and devices, so it stays on this screen.
  if (ctx.hass && ctx.hass.user && ctx.hass.user.is_admin) {
    const quiet = el("div",{class:"card","data-quiet-errors":"",style:"margin-top:12px"});
    root.appendChild(quiet);
    _fetchAndRenderQuiet(ctx, quiet);
  }

  return root;
}

async function _fetchAndRenderQuiet(ctx, card) {
  // Sample mode shows a sample house; these are the real one's, so they are not asked for
  // (the website demo is its own house: panel.js _sampleGateOn).
  if (ctx.state.dataMode === "sample" && !(ctx.hass && ctx.hass.padspan_demo === true)) { _renderQuiet(ctx, card, null, t("Not shown in Sample mode. Switch to Live to see your own.")); return; }
  if (_quietCache && (Date.now() - _quietFetchTs) < _QUIET_TTL_MS) { _renderQuiet(ctx, card, _quietCache); return; }
  _renderQuiet(ctx, card, null);
  try {
    const res = await ctx.actions.callWS({ type: "padspan_ha/quiet_errors" });
    _quietCache = (res && Array.isArray(res.sites)) ? res.sites : [];
    _quietFetchTs = Date.now();
    _renderQuiet(ctx, card, _quietCache);
  } catch (err) {
    _renderQuiet(ctx, card, null, t("Could not read them: {why}", { why: ctx.helpers.errorText ? ctx.helpers.errorText(err) : String((err && err.message) || err) }));
  }
}

// sites: null while loading, else [{site, count, type, text, at}] busiest first
// (a site that only counts has no error kept: type "" and at null).
function _renderQuiet(ctx, card, sites, failed) {
  const { el } = ctx.helpers;
  card.innerHTML = "";
  card.appendChild(el("div",{style:"font-weight:700"}, t("Errors PadSpan handled quietly")));
  card.appendChild(el("div",{class:"muted"},
    t("When one part of PadSpan fails, the rest carries on and nothing is written to the log. Each line is a place in the code where that has happened since Home Assistant started: how many times, and the last error. Many are harmless, such as a feature that is not set up. Only administrators see this, and it is not in the report above, because an error can name your rooms and devices.")));
  if (failed || !sites) {
    card.appendChild(el("div",{class:"muted",style:"margin-top:8px"}, failed || t("Loading…")));
    return;
  }
  if (!sites.length) {
    card.appendChild(el("div",{style:"margin-top:8px"}, t("None since Home Assistant started.")));
  } else {
    const tbl = el("div",{style:"display:grid;grid-template-columns:auto auto 1fr auto;gap:4px 10px;font-size:11px;align-items:start;margin-top:8px"});
    for (const h of [t("Where"),t("Count"),t("Last error"),t("When")]) {
      tbl.appendChild(el("div",{style:"font-weight:600;color:#94a3b8;font-size:10px;text-transform:uppercase"}, h));
    }
    for (const s of sites) {
      tbl.appendChild(el("div",{style:"font-family:monospace"}, String(s.site)));
      tbl.appendChild(el("div",{style:"text-align:right"}, String(s.count)));
      tbl.appendChild(el("div",{style:"overflow-wrap:anywhere"}, s.type ? `${s.type}: ${s.text}` : t("counted only")));
      tbl.appendChild(el("div",{class:"muted"}, s.at ? new Date(s.at * 1000).toLocaleString() : "—"));
    }
    card.appendChild(tbl);
  }
  const again = el("button",{class:"btn",style:"margin-top:12px;width:auto;padding:6px 16px"}, t("Check again"));
  again.addEventListener("click", () => { _quietCache = null; _fetchAndRenderQuiet(ctx, card); });
  card.appendChild(again);
}
