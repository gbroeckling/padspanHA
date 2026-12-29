// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
// ── Bluetooth View ──────────────────────────────────────────────────────────
// Main Bluetooth diagnostics page with four sub-tabs:
//   - Visualization: SVG scanner→device graph showing which scanners hear which devices
//   - Monitor: Scrollable advertisement list with detail panel, enrichment badges, tagging
//   - Scanners: Left/right split — scanner list + per-scanner device table
//   - ESPHome Configs: Static YAML config library for setting up ESP32 BLE scanners
//
// Data flow: snapshot.ble provides radios[] (scanners) and advertisements[] (recent BLE ads).
// Each advertisement carries _xref (cross-reference to tracked objects) from the backend.
// The view also pulls snapshot.objects for richer display names and identification status.

// The iPhone setup path (#69), behind iphone_irk_guide; query inherited from
// our own module URL so the ?b= cache-buster propagates.
// If it can't load, the page goes on as it always was (the guide reads as off).
const { deviceName, deviceWhat, listWhat, addressBadge, serviceWords, serviceHow, fillHowKnown } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// renderCaptureSteps: the IRK Capture ESP32's steps in the phone wizard. personPicker and linkKey: a saved key's
// name and whose it is, the one way every save does it.
const { iphoneGuideOn, isApplePhone, renderIphonePath, renderCaptureSteps, phoneConsent, personPicker, linkKey, linkFailedText, irkAdd, alreadyText } =
  await import(`./iphone_irk.js${new URL(import.meta.url).search}`)
    .catch(() => ({ iphoneGuideOn: () => false, isApplePhone: () => false, renderIphonePath: () => {}, renderCaptureSteps: () => {}, phoneConsent: () => "",
                    personPicker: () => document.createElement("select"), linkKey: async () => [], linkFailedText: () => "",
                    irkAdd: (ctx, msg) => ctx.actions.wsCall("padspan_ha/irk_add", msg), alreadyText: () => "" }));
// The panel's words in its language (views/i18n.js; English is the key). So far
// the phone wizard ("Track your phone"), one of the first-run screens.
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`);
const { switchedOffLines } = await import(`./switched_off.js${new URL(import.meta.url).search}`);
// Basic's focused views (views/focus.js): Setup's "Track your phone or watch" opens just the phone wizard.
const FOCUS = await import(`./focus.js${new URL(import.meta.url).search}`);
// A big crowd's strangers not heard for 15 minutes, for an advert's "Full object details".
const HELD = await import(`./held_objects.js${new URL(import.meta.url).search}`);

// ── The shared display vocabulary ───────────────────────────────────────────
// Four things this view says over and over — a chip, a signal reading, an age,
// an empty state. They used to be written out inline at each call site with
// their own hex colours and font sizes, which is why the same concept looked
// different in three places. One definition each, styled by styles.css
// (the #bluetooth block).

// Signal strength, as a four-bar meter plus the number. -55 and better is
// four bars; every 10 dB below that drops one. Anything at or under -90 keeps
// one bar rather than none, because a device that IS heard should never draw
// as silence.
export function sigLevel(rssi) {
  const v = Number(rssi);
  if (!isFinite(v)) return 0;
  if (v >= -55) return 4;
  if (v >= -70) return 3;
  if (v >= -82) return 2;
  return 1;
}

function sigEl(el, rssi, opts) {
  const v = Number(rssi);
  const lvl = sigLevel(rssi);
  const bars = el("span", { class: "bt-bars", "data-level": String(lvl) },
    [el("i", {}), el("i", {}), el("i", {}), el("i", {})]);
  const txt = isFinite(v) ? `${v} dBm` : "— dBm";
  const wrap = el("span", { class: `bt-sig s-${lvl}`, title: (opts && opts.title) || t("Signal {level}", { level: txt }) },
    [bars, el("span", { class: "bt-dbm" }, txt)]);
  return wrap;
}

// One relative-time formatter. There were two, character-identical, one in
// each sub-tab; a third would have been written the next time.
// "Find the one in my hand": what got louder at one receiver since Start.
// base: {ADDR: rssi} when Start was pressed; ads: one row per address now.
// An address not heard at Start counts from -100. Strongest jump first; only
// jumps of HOLD_MIN_JUMP dB that now read at least HOLD_MIN_RSSI are kept
// (a device held against a receiver reads well above that).
export const HOLD_MIN_JUMP = 10, HOLD_MIN_RSSI = -70, HOLD_MAX = 15, HOLD_HEARD_RSSI = -85;
// mode "quieter" (Ben Hines' saucepan, 2026-10-16): the device hidden in a
// metal bin or pan drops away. Anything heard at HOLD_HEARD_RSSI or better at
// Start that fell HOLD_MIN_JUMP dB, or went silent (counted from -100).
export function holdNearRank(base, ads, mode = "louder") {
  const out = [];
  if (mode === "quieter") {
    const now = {};
    for (const a of ads || []) {
      const addr = String(a.address || "").toUpperCase();
      if (addr && Number.isFinite(a.rssi)) now[addr] = a;
    }
    for (const [addr, was] of Object.entries(base || {})) {
      if (!Number.isFinite(was) || was < HOLD_HEARD_RSSI) continue;
      const a = now[addr];
      const cur = a ? a.rssi : -100;
      const drop = was - cur;
      if (drop >= HOLD_MIN_JUMP) out.push({ ad: a || { address: addr, rssi: null }, jump: -drop, gone: !a });
    }
    out.sort((x, y) => (x.jump - y.jump));
    return out.slice(0, HOLD_MAX);
  }
  for (const a of ads || []) {
    const addr = String(a.address || "").toUpperCase();
    if (!addr || !Number.isFinite(a.rssi)) continue;
    const was = Number.isFinite(base && base[addr]) ? base[addr] : -100;
    const jump = a.rssi - was;
    if (jump >= HOLD_MIN_JUMP && a.rssi >= HOLD_MIN_RSSI) out.push({ ad: a, jump, fresh: !(base && addr in base) });
  }
  out.sort((x, y) => (y.jump - x.jump) || (y.ad.rssi - x.ad.rssi));
  return out.slice(0, HOLD_MAX);
}

export function btAgo(sec) {
  const v = Number(sec);
  if (!isFinite(v)) return "\u2014";
  if (v < 1) return t("just now");
  if (v < 60) return `${Math.round(v)}s`;
  const m = Math.floor(v / 60);
  if (m < 60) return `${m}m ${Math.round(v - m * 60)}s`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ${m % 60}m`;
  const d = Math.floor(h / 24);
  return `${d}d ${h % 24}h`;
}

// A chip. tone ∈ good | ok | bad | info | violet | accent | mono | sid | quiet
// How a device's maker is known (ble_enrichment.enrich_object, apply_address_maker).
// The words in the panel's language: functions, read when drawn.
const MAKER_HOW = () => ({
  company_id: t("From the company number in its broadcast"),
  espresense: t("From ESPresense's id for this device"),
  address: t("From the built-in list of address makers. A receiver confirmed this address is fixed"),
});
const MAKER_GUESS_HOW = () => t("From the built-in list of address makers. No receiver has confirmed this address is fixed, so a random address could match by chance");

function chip(el, text, tone, title) {
  return el("span", { class: "bt-chip" + (tone ? " " + tone : ""), ...(title ? { title } : {}) }, String(text));
}

// An empty state that says WHY it is empty and what to do about it — the old
// ones were a bold line and a grey line in a card.
// Quiet mode on: a small muted "N hidden (quiet mode)" beside a tracked count,
// so a device missing from the list is explained. null when off or none hidden.
export function quietHiddenNote(el, quietOn, hidden) {
  if (!quietOn || !(hidden > 0)) return null;
  return el("span", { class: "muted", style: "font-size:11px;color:#64748b;white-space:nowrap" }, t("{n} hidden (quiet mode)", { n: hidden }));
}

function emptyState(el, mark, title, hint) {
  return el("div", { class: "bt-empty" }, [
    el("div", { class: "bt-empty-mark" }, mark),
    el("div", { class: "bt-empty-title" }, title),
    el("div", { class: "bt-empty-hint" }, hint),
  ]);
}

// Add an IRK the way the backend now insists on: it is saved only if it
// resolves something on the air, or if the person explicitly saves it
// unverified (the phone is away). A value that is really a beacon UUID is
// refused with the beacon named — there is no override for that, because
// no amount of waiting will make a UUID resolve an address.
//   msgEl   — where the outcome is written
//   after() — called once something was saved
//   via     — "irk_capture" for a key from an irk-capture ESP32 (kept on the
//             key, so the usage report counts those apart)
// extra: { device_id, follow } for a phone's own key, from the steps its row's Setup opened (iphone_irk.js), so its row
// reads tracked and the map follows it. after(r) is awaited: the button comes back once the name and person are saved.
async function _addIrk(ctx, name, irk, msgEl, after, force = false, via = "", extra = {}) {
  const { el } = ctx.helpers;
  msgEl.textContent = force ? t("Saving unverified…") : t("Checking against live traffic…");
  msgEl.style.color = "var(--bt-dim)";
  try {
    const r = await irkAdd(ctx, { name, irk_hex: irk, force, ...(via ? { via } : {}), ...(extra || {}) });
    msgEl.style.color = "var(--bt-good)";
    msgEl.textContent = r.already ? alreadyText(r, r.name || name) : r.verified
      ? tn(r.matched_count, "✓ Saved “{name}” — it resolves 1 rotating address right now.", "✓ Saved “{name}” — it resolves {n} rotating addresses right now.", { name })
      : t("✓ Saved “{name}” unverified — it will resolve when the phone is here and awake.", { name });
    if (after) await after(r);
    return true;
  } catch (e) {
    const code = e && e.code;
    msgEl.textContent = "";
    if (code === "unverified") {
      msgEl.style.color = "var(--bt-ok)";
      msgEl.appendChild(document.createTextNode((e.message || t("No live match.")) + " "));
      const btn = el("button", { class: "btn tiny bt-btn-accent", style: "margin-left:6px" }, t("Save unverified"));
      btn.addEventListener("click", (ev) => { ev.stopPropagation(); btn.disabled = true; _addIrk(ctx, name, irk, msgEl, after, true, via, extra); });
      msgEl.appendChild(btn);
    } else {
      // not_an_irk, duplicate, tied_elsewhere, invalid, \u2026 \u2014 the message says what and why
      msgEl.style.color = "var(--bt-bad)";
      msgEl.textContent = (e && e.message) || String(e);
      // A key PadSpan already has, pasted in the steps a phone's row opened: tied only if the person says so.
      if (code === "duplicate" && extra && extra.device_id && !extra.tie) {
        const tie = el("button", { class: "btn tiny bt-btn-accent", "data-capture": "tie", style: "margin-left:6px" }, t("It's this phone's key"));
        tie.addEventListener("click", (ev) => { ev.stopPropagation(); tie.disabled = true; _addIrk(ctx, name, irk, msgEl, after, force, via, { ...extra, tie: true }); });
        msgEl.appendChild(tie);
      }
    }
    return false;
  }
}

export function render(ctx) {
  const { el } = ctx.helpers;

  // ── Extract BLE data from the live snapshot ───────────────────────────────
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
  // Basic, from Setup's phone step: only the phone wizard (the IRK Manager while it loads), under the bar back.
  const _focus = FOCUS.focusFor(ctx.state, "bluetooth");
  if (_focus) {
    const panel = renderIrkPanel(ctx, snap);
    return el("div", { id: "bluetooth" }, [FOCUS.focusBar(ctx, _focus), FOCUS.pickPart(panel, _focus.part) || panel]);
  }
  const isLive = ctx.state.dataMode === "live";
  const ble = snap && snap.ble ? snap.ble : { radios: [], advertisements: [], diag: { ok: true, errors: [] } };

  // Build an address→object index from the same objects model used by the Objects view,
  // so identified/unidentified status is consistent across both views.
  const objModel = snap && snap.objects ? snap.objects : null;
  const objIndex = new Map();
  if (objModel && Array.isArray(objModel.list)) {
    for (const o of objModel.list) {
      if (o && o.address) objIndex.set(String(o.address).toUpperCase(), o);
    }
    // A merged object's other addresses too — a Find My tag's object keeps
    // the address it was named by, and its live one is only here (round 9).
    for (const o of objModel.list) {
      for (const a of (o && o.all_addresses) || []) {
        const k = String(a).toUpperCase();
        if (!objIndex.has(k)) objIndex.set(k, o);
      }
    }
  }

  // ── Persistent view state ─────────────────────────────────────────────────
  // Stored on ctx.state so values survive the 5-second poll re-render cycle.
  if (!ctx.state.btTab) ctx.state.btTab = "visualization";
  if (ctx.state.btFilter == null) ctx.state.btFilter = "";
  if (!ctx.state.btSource) ctx.state.btSource = "all";
  if (!ctx.state.btMax) ctx.state.btMax = 200;

  const radios = Array.isArray(ble.radios) ? ble.radios : [];
  const adsAll = Array.isArray(ble.advertisements) ? ble.advertisements : [];
  const diag = ble.diag || { ok: true, errors: [] };

  // ── Filter + paginate advertisements ──────────────────────────────────────
  // Apply source selector and free-text search across all relevant fields
  // (name, address, source, company, services, cross-ref label/room/kind).
  const filter = String(ctx.state.btFilter || "").trim().toLowerCase();
  const sourceSel = ctx.state.btSource || "all";
  const maxItems = Math.max(10, Math.min(1000, Number(ctx.state.btMax || 200)));

  const ads = adsAll
    .filter(a => {
      if (!a) return false;
      if (sourceSel !== "all" && String(a.source || "") !== sourceSel) return false;
      if (!filter) return true;
      // Concatenate all searchable fields into one haystack string for substring match
      const xr = a._xref || {};
      const _o = objIndex.get(String(a.address || "").toUpperCase()) || a;
      const hay = `${_o.best_name || ""} ${_o.what_it_is || ""} ${a.name || ""} ${a.address || ""} ${a.source || ""} ${a.company_name || ""} ${a.device_type || ""} ${a.auto_class || ""} ${(a.service_names||[]).join(" ")} ${xr.label || ""} ${xr.kind || ""} ${xr.room || ""} ${xr.canonical_id || ""} ${xr.ibeacon_uuid || ""}`.toLowerCase();
      return hay.includes(filter);
    })
    .slice(0, maxItems);

  // Deduplicated scanner source names for the source dropdown filter
  const sources = ["all", ...Array.from(new Set(radios.map(r => String(r.source || "")).filter(Boolean))).sort()];

  // ── Sub-tab switcher ──────────────────────────────────────────────────────
  const tabButton = (id, label) =>
    el(
      "button",
      {
        class: "tab" + (ctx.state.btTab === id ? " active" : ""),
        role: "tab",
        "aria-selected": ctx.state.btTab === id ? "true" : "false",
        onclick: () => {
          ctx.state.btTab = id;
          if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("tab:bluetooth/" + id);
          ctx.actions.renderRooms();
        },
      },
      label
    );

  // ── Page header + the stat strip ───────────────────────────────────────────
  // A stat is a number and its name. `link` makes one clickable (the IRK
  // count opens its manager); `zero` greys a number that is nothing, so a
  // row of stats reads at a glance instead of demanding six comparisons.
  const stat = (num, label, opts = {}) => {
    const n = Number(num) || 0;
    const cls = "bt-stat" + (opts.link ? " link" : "") + (opts.tone ? " tone-" + opts.tone : "")
      + (!n && !opts.tone ? " zero" : "");
    const d = el("div", { class: cls, ...(opts.title ? { title: opts.title } : {}) }, [
      el("div", { class: "bt-stat-num" }, String(num)),
      el("div", { class: "bt-stat-lbl" }, label),
    ]);
    if (opts.link) {
      d.setAttribute("role", "button");
      d.setAttribute("tabindex", "0");
      const go = () => { ctx.state.btTab = opts.link; ctx.actions.renderRooms(); };
      d.addEventListener("click", go);
      d.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
    }
    return d;
  };
  const _res = (snap?.objects?.summary?.resolver) || {};
  const header = el("div", { class: "bt-head" }, [
    el("div", { style: "min-width:220px;flex:1" }, [
      el("div", { style: "display:flex;align-items:center;gap:8px" }, [
        el("div", { class: "h1" }, t("Bluetooth")),
        ctx.helpers.helpBtn("bluetooth_overview"),
      ]),
      el("div", { class: "bt-head-sub" },
        t("Every scanner this install can see, and every advertisement they have heard recently.")),
      ctx.helpers.radioDataNote ? ctx.helpers.radioDataNote() : null,
    ]),
    el("div", { class: "bt-kpis" }, [
      stat(radios.length, t("Scanners"), { title: t("BLE scanners reporting to this install") }),
      // Active vs passive. ACTIVE transmits — it sends SCAN_REQ and reads the
      // SCAN_RSP that comes back; PASSIVE only listens. Read from `scan_mode`,
      // which bleak-esphome sets from the proxy's own firmware state report.
      // "auto" is shown separately rather than folded in: HA promotes an auto
      // scanner to active in short windows, so it is neither one nor the other.
      stat(_scanModeLabel(radios), t("Active / passive"),
        { title: t("Active radios transmit scan requests and read the replies; passive radios only listen. Set per device in Settings → Devices & Services → ESPHome → Configure → Bluetooth scanning mode.") }),
      stat(adsAll.length, t("Recent ads"), { title: t("Advertisements in the current window") }),
      stat(diag.unique_cached || 0, t("Unique MACs"), { title: t("Distinct addresses cached") }),
      stat(_res.irk_devices || 0, t("Private BLE IRKs"),
        { link: "irk_panel", title: t("Open the IRK Manager") }),
      stat(_res.resolved || 0, t("RPAs resolved"),
        { title: t("Rotating addresses matched to a registered IRK") }),
      stat((snap?.objects?.summary?.ibeacon) || 0, "iBeacons"),
    ]),
  ]);

  // ── BLE health diagnostics ─────────────────────────────────────────────────
  // callback_active: whether bluetooth.async_register_callback() succeeded in HA.
  // resolver: private BLE (IRK) resolution status from the objects model.
  const _resolverDiag = (snap?.objects?.summary?.resolver) || {};
  const _resolverErrors = _resolverDiag.errors || [];
  const _callbackOk = diag.callback_active !== false;

  // ── Private BLE status card ─────────────────────────────────────────────────
  const _irkCount = _resolverDiag.irk_devices || 0;
  const _rpaCount = _resolverDiag.rpa_count || 0;
  const _resolvedCount = _resolverDiag.resolved || 0;
  const _privateBleCount = (snap?.objects?.summary?.private_ble) || 0;

  // ── Private BLE clickable card ──────────────────────────────────────────────
  // Expandable card showing IRK device status. Color-coded:
  //   green  = IRKs loaded and resolving RPAs
  //   amber  = RPAs detected but no IRKs configured (unresolvable)
  //   slate  = no rotating-MAC devices detected yet
  if (!ctx.state._pbleExpanded) ctx.state._pbleExpanded = false;
  if (!ctx.state._pbleStatus)   ctx.state._pbleStatus = null;

  let privateBleCard = null;
  const _tone = _irkCount > 0 ? "good" : _rpaCount > 0 ? "ok" : "";

  // Summary line (always shown)
  let _summaryText;
  if (_irkCount > 0) {
    _summaryText = "Private BLE: " + tn(_irkCount, "1 IRK loaded", "{n} IRKs loaded") + " • " + tn(_resolvedCount, "1 address resolved", "{n} addresses resolved") + " • " + tn(_privateBleCount, "1 device tracked", "{n} devices tracked");
  } else if (_rpaCount > 0) {
    _summaryText = tn(_rpaCount, "1 rotating-MAC device detected but unresolvable — no IRKs configured", "{n} rotating-MAC devices detected but unresolvable — no IRKs configured");
  } else {
    _summaryText = t("Private BLE: no rotating-MAC devices detected yet");
  }

  // A status dot, not an emoji: the state is the colour, and the colour is the
  // same three tones the whole view uses.
  privateBleCard = el("div", { class: "bt-notice" + (_tone ? " " + _tone : ""), style: "cursor:pointer" });

  const _unmatched = _rpaCount - _resolvedCount;
  const _pbleHdr = el("div", { style: "display:flex;align-items:flex-start;gap:10px;width:100%" }, [
    el("span", { class: "bt-notice-mark" }, ""),
    el("div", { class: "bt-notice-body" }, [
      el("div", { class: "bt-notice-title" }, _summaryText),
      _rpaCount > _resolvedCount && _irkCount > 0
        ? el("div", { class: "bt-notice-sub" }, tn(_unmatched, "1 further RPA seen that matches no registered IRK", "{n} further RPAs seen that match no registered IRK"))
        : null,
    ].filter(Boolean)),
    el("span", { class: "bt-notice-more" }, ctx.state._pbleExpanded ? "▾ " + t("details") : "▸ " + t("details")),
  ]);
  privateBleCard.appendChild(_pbleHdr);

  // Toggle expand/collapse; lazy-fetch private BLE status on first expand
  _pbleHdr.addEventListener("click", () => {
    ctx.state._pbleExpanded = !ctx.state._pbleExpanded;
    if (ctx.state._pbleExpanded && !ctx.state._pbleStatus) {
      ctx.actions.wsCall("padspan_ha/private_ble_status").then(res => {
        ctx.state._pbleStatus = res;
        ctx.actions.renderRooms();
      }).catch(e => console.error("pble status:", e));
    }
    ctx.actions.renderRooms();
  });

  // Expanded detail panel
  if (ctx.state._pbleExpanded) {
    const detail = el("div", { style: "margin-top:11px;padding-top:10px;border-top:1px solid var(--bt-line);width:100%" });

    const st = ctx.state._pbleStatus;
    if (!st) {
      detail.appendChild(el("div", { class: "muted" }, t("Loading status\u2026")));
    } else {
      // ── Integration status ──
      const intRow = el("div", { class: "bt-chips", style: "margin-bottom:10px;gap:5px" }, [
        // has_private_ble_integration is whether Home Assistant has any Private BLE Device entry, not whether it is installed.
        chip(el, st.has_private_ble_integration
              ? t("Private BLE Device entries in Home Assistant")
              : t("No Private BLE Device entries in Home Assistant"),
             st.has_private_ble_integration ? "good" : "bad"),
        chip(el, t("{n} BLE addresses seen", { n: st.total_ble_addresses || 0 }), "quiet"),
        chip(el, t("{n} rotating (RPA)", { n: st.rpa_count || 0 }), st.rpa_count ? "info" : "quiet"),
      ]);
      detail.appendChild(intRow);

      // ── Mobile apps ──
      if (st.mobile_apps && st.mobile_apps.length > 0) {
        const maRow = el("div", { style: "font-size:12px;margin-bottom:10px" });
        maRow.appendChild(el("span", { class: "bt-mini-lbl" }, t("Companion apps ")));
        maRow.appendChild(el("span", { class: "muted" }, st.mobile_apps.join(", ")));
        detail.appendChild(maRow);
      }

      // ── Registered devices table ──
      if (st.devices && st.devices.length > 0) {
        detail.appendChild(el("div", { class: "bt-kv-title", style: "margin-top:0" },
          t("Registered IRK devices ({n})", { n: st.devices.length })));
        const tbl = el("table", { class: "table" });
        const thead = el("tr", {});
        for (const h of [t("Name"), t("Canonical ID"), t("Source")]) thead.appendChild(el("th", {}, h));
        tbl.appendChild(el("thead", {}, thead));
        const tb = el("tbody");
        for (const d of st.devices) {
          const tr = el("tr", {});
          tr.appendChild(el("td", { style: "font-weight:700" }, d.name || "?"));
          tr.appendChild(el("td", { class: "bt-adv-sub", style: "white-space:normal;word-break:break-all" }, d.canonical_id || ""));
          tr.appendChild(el("td", { class: "muted" }, d.source || ""));
          tb.appendChild(tr);
        }
        tbl.appendChild(tb);
        detail.appendChild(tbl);
      } else {
        detail.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:8px" },
          t("No IRK registered. Phones and watches change their address every ~15 minutes; without the key, each change looks like a new device.")));
      }

      // ── Add IRK form (always available) ──
      const irkForm = el("div", { style: "background:var(--bt-inset);border:1px solid var(--bt-line);border-radius:10px;padding:12px;margin-top:10px" });
      irkForm.appendChild(el("div", { class: "bt-kv-title", style: "margin-top:0" }, t("Add an IRK")));
      irkForm.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:9px;line-height:1.55" },
        t("Paste the key of an iPhone or Apple Watch. Accepts hex (32 chars), base64, or colon-separated format.") + " "
        + t("Android phones need no key: the Companion app's BLE Transmitter tells PadSpan which phone it is.")));

      const irkInputRow = el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap" });
      const irkNameInput = el("input", {
        class: "input", type: "text", placeholder: t("Device name — e.g. Alice's Pixel"),
        style: "width:190px;box-sizing:content-box",
      });
      const irkValueInput = el("input", {
        class: "input", type: "text", placeholder: t("IRK (hex or base64)"),
        style: "width:270px;box-sizing:content-box;font-family:ui-monospace,SFMono-Regular,Consolas,monospace",
      });
      // Whose it is (optional): the key goes to that person's things, as every save does (iphone_irk.js linkKey).
      const irkPersonSel = personPicker(ctx, "", { "data-irk-card": "person" });
      const irkAddBtn = el("button", { class: "btn inline" }, t("Add"));
      const irkMsg = el("div", { "data-irk-card": "msg", style: "font-size:12px;margin-top:5px;min-height:16px;width:100%" });
      if (ctx.state._pbleAddNote) { irkMsg.textContent = ctx.state._pbleAddNote.text; irkMsg.style.color = ctx.state._pbleAddNote.bad ? "var(--bt-ok)" : "var(--bt-good)"; }

      // Submit IRK to backend — accepts hex (32 chars), base64, or colon-separated
      irkAddBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const name = irkNameInput.value.trim();
        const irk = irkValueInput.value.trim();
        if (!name || !irk) { irkMsg.textContent = t("Enter both a name and an IRK"); irkMsg.style.color = "var(--bt-ok)"; return; }
        const person = irkPersonSel.value || "";
        ctx.state._pbleAddNote = null;
        irkAddBtn.disabled = true; irkAddBtn.textContent = t("Adding\u2026");
        await _addIrk(ctx, name, irk, irkMsg, async (r) => {
          irkNameInput.value = ""; irkValueInput.value = ""; irkPersonSel.value = "";
          const why = r && r.canonical_id ? linkFailedText(await linkKey(ctx, r.canonical_id, name, person, "card")) : "";
          if (why) { irkMsg.textContent += " " + why; irkMsg.style.color = "var(--bt-ok)"; }
          ctx.state._pbleAddNote = { text: irkMsg.textContent, bad: !!why };      // the redraw a second later keeps it
          // Refresh status after a short delay to let the backend register the new IRK
          ctx.state._pbleStatus = null;
          setTimeout(() => {
            ctx.actions.wsCall("padspan_ha/private_ble_status").then(res => {
              ctx.state._pbleStatus = res;
              ctx.actions.renderRooms();
            });
          }, 1000);
        });
        irkAddBtn.disabled = false; irkAddBtn.textContent = t("Add");
      });

      irkInputRow.appendChild(irkNameInput);
      irkInputRow.appendChild(irkValueInput);
      irkInputRow.appendChild(irkPersonSel);
      irkInputRow.appendChild(irkAddBtn);
      irkInputRow.appendChild(irkMsg);
      irkForm.appendChild(irkInputRow);

      // Remove buttons for PadSpan-managed IRKs
      if (st.devices && st.devices.length > 0) {
        const padspanDevs = st.devices.filter(d => d.source === "padspan");
        if (padspanDevs.length > 0) {
          const rmDiv = el("div", { style: "margin-top:10px" });
          rmDiv.appendChild(el("div", { class: "bt-mini-lbl", style: "display:block;margin-bottom:5px" }, t("PadSpan-managed IRKs")));
          for (const d of padspanDevs) {
            const rmRow = el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:3px" });
            rmRow.appendChild(el("span", { style: "font-size:12px;font-weight:600" }, d.name));
            rmRow.appendChild(el("span", { class: "bt-adv-sub" }, (d.canonical_id || "").substring(0, 20) + "\u2026"));
            const rmBtn = el("button", { class: "btn tiny bt-btn-danger" }, t("Remove"));
            rmBtn.addEventListener("click", async (ev) => {
              ev.stopPropagation();
              if (!confirm(t("Remove IRK for {name}?", { name: d.name }))) return;
              const hex = (d.canonical_id || "").replace("irk:", "");
              await ctx.actions.wsCall("padspan_ha/irk_remove", { irk_hex: hex });
              ctx.state._pbleStatus = null;
              ctx.actions.wsCall("padspan_ha/private_ble_status").then(res => { ctx.state._pbleStatus = res; ctx.actions.renderRooms(); });
            });
            rmRow.appendChild(rmBtn);
            rmDiv.appendChild(rmRow);
          }
          irkForm.appendChild(rmDiv);
        }
      }

      detail.appendChild(irkForm);

      // ── How to find IRK ──
      detail.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-top:10px;line-height:1.6" }, [
        el("div", { class: "bt-kv-title", style: "margin-top:0;border:none;padding:0" }, t("Where to find the IRK")),
        el("div", {}, t("Android: no key needed. Switch on the Companion app's BLE Transmitter (Settings \u2192 Companion App \u2192 Manage Sensors) and track the phone from Overview \u2192 Track Your Phone.")),
        el("div", {}, [
          el("span", {}, t("Apple: IRK is shared via Bluetooth pairing. ")),
          el("a", { href: "https://community.home-assistant.io/t/private-ble-device-apple-devices/546810", target: "_blank", rel: "noopener", class: "bt-link" }, t("Apple IRK guide")),
        ]),
      ]));

      // ── Resolver errors ──
      if (st.error) {
        detail.appendChild(el("div", { class: "bt-note bad", style: "margin-top:8px;font-size:12px" }, t("Error: {why}", { why: st.error })));
      }

      // ── Refresh button ──
      const refreshBtn = el("button", { class: "btn inline", style: "margin-top:10px" }, t("Refresh status"));
      refreshBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        ctx.state._pbleStatus = null;
        ctx.actions.wsCall("padspan_ha/private_ble_status").then(res => {
          ctx.state._pbleStatus = res;
          ctx.actions.renderRooms();
        });
        ctx.actions.renderRooms();
      });
      detail.appendChild(refreshBtn);
    }
    privateBleCard.style.flexWrap = "wrap";
    privateBleCard.appendChild(detail);
  }

  // ── BLE health warning cards ────────────────────────────────────────────────
  // diagCard: shown when ble.diag.ok is false (e.g. HA Bluetooth integration missing)
  const diagCard =
    diag && (diag.ok === false || (diag.errors && diag.errors.length))
      ? el("div", { class: "bt-notice bad", style: "flex-wrap:wrap" }, [
          el("span", { class: "bt-notice-mark" }, ""),
          el("div", { class: "bt-notice-body" }, [
            el("div", { class: "bt-notice-title" }, t("The Bluetooth feed looks unhealthy")),
            el("div", { class: "bt-notice-sub" },
              t("Usually the HA Bluetooth integration is not enabled, or the scanner API callback failed. The page still renders; the data may be empty.")),
          ]),
          el("pre", { class: "pre", style: "width:100%;margin:8px 0 0" }, JSON.stringify(diag, null, 2)),
        ])
      : null;

  // bleDiagCard: shown when the BLE callback failed or private BLE resolver has errors
  const bleDiagCard = (!_callbackOk || _resolverErrors.length)
    ? el("div", { class: "bt-notice ok", style: "flex-wrap:wrap" }, [
        el("span", { class: "bt-notice-mark" }, ""),
        el("div", { class: "bt-notice-body" }, [
          !_callbackOk ? el("div", {}, [
            el("div", { class: "bt-notice-title" }, t("BLE callback not active")),
            el("div", { class: "bt-notice-sub" }, t("No live advertisements are arriving — only what HA already discovered. bluetooth.async_register_callback() failed; the HA log will say why.")),
          ]) : null,
          _resolverErrors.length ? el("div", { style: _callbackOk ? "" : "margin-top:8px" }, [
            el("div", { class: "bt-notice-title" }, t("Private BLE resolver errors")),
          ]) : null,
        ].filter(Boolean)),
        _resolverErrors.length ? el("pre", { class: "pre", style: "width:100%;margin:8px 0 0" }, _resolverErrors.join("\n")) : null,
      ].filter(Boolean))
    : null;

  // A segmented control rather than five loose pills: they are one choice.
  const tabs = el("div", { class: "bt-seg", role: "tablist" }, [
    tabButton("visualization", t("Visualisation")),
    tabButton("monitor", t("Advertisements")),
    tabButton("scanners", t("Scanners")),
    tabButton("irk_panel", t("IRK Manager")),
    tabButton("esphome_configs", t("ESPHome Configs")),
  ]);

  // ── Search / source / max-rows controls ────────────────────────────────────
  // Shared filter bar used by all sub-tabs except ESPHome Configs.
  const controls = el("div", { class: "bt-controls" }, [
    el("div", { class: "field", style: "flex:2;min-width:160px" }, [
      el("div", { class: "label" }, t("Search")),
      el("input", {
        class: "input",
        placeholder: t("Name, address or scanner…"),
        value: ctx.state.btFilter,
        oninput: e => {
          ctx.state.btFilter = e.target.value;
          ctx.actions.renderRooms();
        },
      }),
    ]),
    el("div", { class: "field", style: "flex:1;min-width:140px" }, [
      el("div", { class: "label" }, t("Source")),
      el(
        "select",
        {
          class: "select",
          onchange: e => {
            ctx.state.btSource = e.target.value;
            ctx.actions.renderRooms();
          },
        },
        sources.map(s => el("option", { value: s, ...(s === sourceSel ? { selected: "selected" } : {}) }, s === "all" ? t("All scanners") : s))
      ),
    ]),
    el("div", { class: "field", style: "flex:0 0 90px" }, [
      el("div", { class: "label" }, t("Max rows")),
      el("input", {
        class: "input",
        type: "number",
        min: 10,
        max: 1000,
        value: String(ctx.state.btMax),
        oninput: e => {
          ctx.state.btMax = e.target.value;
          ctx.actions.renderRooms();
        },
      }),
    ]),
  ]);

  // ── Tab routing ────────────────────────────────────────────────────────────
  // ESPHome Configs tab is 100% static — cache the DOM to avoid flickering
  // expanded YAML blocks during the 5-second poll re-render cycle.
  if (ctx.state.btTab === "esphome_configs") {
    if (ctx.state._esphomeFullDom) return ctx.state._esphomeFullDom;
    const body = renderEsphomeConfigs(ctx);
    const out = el("div", { id: "bluetooth" }, [header, privateBleCard, diagCard, bleDiagCard, tabs, body]);
    ctx.state._esphomeFullDom = out;
    return out;
  }
  // Clear the cache when leaving the tab so it rebuilds on re-entry
  ctx.state._esphomeFullDom = null;
  ctx.state._esphomeConfigsDom = null;

  let body = null;
  if (ctx.state.btTab === "irk_panel") {
    body = renderIrkPanel(ctx, snap);
    const out = el("div", { id: "bluetooth" }, [header, privateBleCard, diagCard, bleDiagCard, tabs, body]);
    return out;
  } else if (ctx.state.btTab === "scanners") {
    body = renderScanners(ctx, radios, sources, adsAll);
  } else if (ctx.state.btTab === "monitor") {
    body = renderMonitor(ctx, ads, radios, objIndex);
  } else {
    body = renderVisualization(ctx, radios, ads, objIndex);
  }

  const out = el("div", { id: "bluetooth" }, [header, privateBleCard, diagCard, bleDiagCard, tabs, controls, body]);
  return out;
}

// ── Scanners Sub-Tab ────────────────────────────────────────────────────────
// Two-column layout: left panel lists all BLE scanners (ESPHome proxies,
// HA Bluetooth adapters), right panel shows devices heard by the selected scanner.
// Each scanner row includes: short ID pill, name, room, metadata, RSSI offset
// control, and a two-step "Reset radio" button (to prevent accidental data loss).
/** "3 / 15" — active over passive, with auto called out when present.
 *  Matches the same split shown on Overview; both read `scan_mode`, which is
 *  the proxy's own firmware-reported mode, not a stored setting. */
function _scanModeLabel(radios) {
  const of = (r) => String((r && r.scan_mode) || "").toLowerCase();
  const a = radios.filter(r => of(r) === "active").length;
  const p = radios.filter(r => of(r) === "passive").length;
  const au = radios.filter(r => of(r) === "auto").length;
  return au ? `${a} / ${p} / ${au}` : `${a} / ${p}`;
}


function renderScanners(ctx, radios, sources, adsAll) {
  const { el, radioShortId } = ctx.helpers;
  const snap = (ctx.state.live && ctx.state.live.snapshot) || null;
  const scannerOffsets = (snap && snap.scanner_offsets) || (ctx.state.settings && ctx.state.settings.scanner_offsets) || {};
  // Sources masked out of positioning (issue #59) — a mask, never a delete.
  const excludedSrcs = new Set(
    Array.isArray(ctx.state.settings?.excluded_scanners) ? ctx.state.settings.excluded_scanners : []);

  if (!radios.length) {
    return emptyState(el, "\u25CC", t("No scanners reported"),
      t("If you expected scanners, check that Settings \u2192 Devices & services \u2192 Bluetooth is enabled in Home Assistant, and that your ESPHome proxies are online."));
  }

  const row = r => {
    const src  = String(r.source || "");
    const name = String(r.display_name || r.name || "");
    const sid  = radioShortId ? radioShortId(src) : "";
    const meta = [];
    if (r.adapter) meta.push(`adapter: ${r.adapter}`);
    { const _ss = ctx.helpers.scannerStatus; if(_ss){ const ss = _ss(r, adsAll); meta.push(`status: ${ss.label}`); } else if(r.scanning != null){ meta.push(`scanning: ${r.scanning ? "yes" : "no"}`); } }
    if (r.connectable != null) meta.push(`connectable: ${r.connectable ? "yes" : "no"}`);

    const nameRow = el("div", { style: "display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-width:0" }, [
      sid ? chip(el, sid, "sid", (name ? name + " \u00b7 " : "") + src) : null,
      el("div", { class: "bt-scanner-name" }, name || src || t("Scanner")),
      r.lost     ? chip(el, t("lost"), "ok", t("Not heard from recently")) : null,
      r.disabled ? chip(el, t("disabled"), "violet") : null,
      excludedSrcs.has(src)
        ? chip(el, t("excluded"), "quiet",
               t("Masked out of positioning — its readings are ignored, but nothing it recorded has been deleted"))
        : null,
    ].filter(Boolean));

      // Per-scanner RSSI offset control — compensates for hardware differences.
    // Positive offset = scanner reads weaker than reality; negative = reads stronger.
    // Persisted via padspan_ha/scanner_offset_set WS call, applied during model inference.
    // The same -20..+20 dB as Settings → Tracking → Receivers and the
    // Receivers page. A stored offset outside it (the server takes ±50, and
    // 1 m Reference Calibration writes what it measures) is shown as it is and
    // saved as it is if Set is pressed unchanged; only a new value is held in.
    const currentOffset = Number(scannerOffsets[src] || 0);
    const offsetInput = el("input", {
      type: "number", min: "-20", max: "20", step: "1",
      value: String(currentOffset),
      title: t("RSSI offset in dBm — positive = scanner reads weaker than reality; negative = reads stronger"),
      "aria-label": t("RSSI offset in dBm"),
    });
    const offsetSaveBtn = el("button", { class: "btn tiny" }, t("Set"));
    offsetSaveBtn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const typed = parseFloat(offsetInput.value) || 0;
      const v = typed === currentOffset ? typed : Math.max(-20, Math.min(20, typed));
      try {
        await ctx.actions.scannerOffsetSet(src, v);
        ctx.toast(t("Offset for {name}: {db} dBm", { name: name || src, db: `${v > 0 ? "+" : ""}${v}` }));
      } catch(e) { ctx.toast(t("Failed to save offset"), true); }
    });
    const offsetRow = el("div", { style: "display:flex;align-items:center;gap:4px;margin-top:3px" }, [
      el("span", { class: "muted", style: "font-size:10px" }, t("RSSI offset:")),
      offsetInput,
      el("span", { class: "muted", style: "font-size:10px" }, "dBm"),
      offsetSaveBtn,
      currentOffset !== 0 ? el("span", { class: "badge", style: "font-size:10px;background:#1a3a2a;color:#52b788" }, t("{db} dBm active", { db: `${currentOffset > 0 ? "+" : ""}${currentOffset}` })) : null,
    ].filter(Boolean));

    // ── Exclude from positioning (issue #59) ────────────────────────────────
    // For a receiver that physically moves: its readings are actively
    // misleading rather than merely absent (an offline scanner already
    // contributes nothing on its own). Masking is fully reversible — nothing
    // it recorded is deleted, so Include restores it exactly.
    const isExcluded = excludedSrcs.has(src);
    const exclBtn = el("button", {
      class: "btn tiny" + (isExcluded ? " bt-btn-accent" : ""),
      title: isExcluded
        ? t("Let this receiver influence positioning again")
        : t("Ignore this receiver everywhere: no room votes, no RSSI influence, no new calibration readings, and the model retrains without it. Nothing stored is deleted."),
    }, isExcluded ? t("Include") : t("Exclude"));
    exclBtn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      exclBtn.disabled = true;
      const next = new Set(excludedSrcs);
      if (isExcluded) next.delete(src); else next.add(src);
      try {
        await ctx.actions.settingsSet({ excluded_scanners: [...next] });
        ctx.toast(isExcluded
          ? t("{name} is back in positioning", { name: name || src })
          : t("{name} excluded — stored data kept, model retraining", { name: name || src }));
      } catch(e) {
        ctx.toast(t("Could not change exclusion"), true);
        exclBtn.disabled = false;
      }
    });
    const exclRow = el("div", { style: "display:flex;align-items:center;gap:6px" }, [
      exclBtn,
      isExcluded ? el("span", { class: "bt-mini-lbl" }, t("ignored \u00b7 data kept")) : null,
    ].filter(Boolean));

    // ── Minimum signal (opt-in; presence_rules.scanner_floors) ────────────
    // Readings weaker than this, at THIS receiver, are ignored by positioning
    // and the occupancy count only: the lists here, Forensics, Traceback and
    // calibration still get everything. Off (no floor) unless chosen.
    const floors = (ctx.state.settings && ctx.state.settings.scanner_min_rssi) || {};
    const curFloor = typeof floors[src] === "number" ? floors[src] : null;
    const floorSel = el("select", { class: "select", style: "font-size:11px;padding:1px 4px;max-width:120px",
      title: t("Ignore anything this receiver hears weaker than this, for positioning and the occupancy count only. For a receiver on an outside wall or floor that hears the street or the neighbours. Off: everything counts.") });
    for (const [v, label] of [["", t("Min signal: off")], ...["-95", "-90", "-85", "-80", "-75", "-70"].map(n => [n, t("Ignore < {n}", { n })])]) {
      const o = el("option", { value: v }, label);
      if ((curFloor === null && v === "") || String(curFloor) === v) o.selected = true;
      floorSel.appendChild(o);
    }
    if (curFloor !== null && ![-95, -90, -85, -80, -75, -70].includes(curFloor)) {
      const o = el("option", { value: String(curFloor) }, t("Ignore < {n}", { n: curFloor })); o.selected = true; floorSel.appendChild(o);
    }
    floorSel.addEventListener("click", (ev) => ev.stopPropagation());
    floorSel.addEventListener("change", async (ev) => {
      ev.stopPropagation();
      const next = { ...floors };
      if (floorSel.value === "") delete next[src]; else next[src] = Number(floorSel.value);
      try {
        await ctx.actions.settingsSet({ scanner_min_rssi: next });
        ctx.toast(floorSel.value === "" ? t("{name}: every reading counts again", { name: name || src })
          : t("{name}: readings weaker than {db} dBm are ignored for positioning", { name: name || src, db: floorSel.value }));
      } catch (e) { ctx.toast(t("Could not save the minimum signal"), true); }
    });

    // Reset radio button — two-step confirmation to prevent accidental data loss.
    // First click shows "Erase all data? [Yes, reset] [No]"; second click executes.
    // Clears calibration readings, map placements, fingerprints, and offsets for this radio.
    const resetWrap = document.createElement("div");
    resetWrap.style.cssText = "display:flex;align-items:center;gap:4px";
    const makeResetBtn = () => {
      resetWrap.innerHTML = "";
      const rb = document.createElement("button");
      rb.className = "btn tiny bt-btn-danger";
      rb.textContent = t("Reset");
      rb.title = t("Clear all stored data for this radio (calibration, placement, offsets, fingerprints)");
      rb.addEventListener("click", (ev) => {
        ev.stopPropagation();
        resetWrap.innerHTML = "";
        const lbl2 = document.createElement("span");
        lbl2.className = "bt-mini-lbl";
        lbl2.style.color = "var(--bt-bad)";
        lbl2.textContent = t("Erase all data?");
        const yesBtn = document.createElement("button");
        yesBtn.className = "btn tiny bt-btn-danger";
        yesBtn.textContent = t("Yes, reset");
        const noBtn = document.createElement("button");
        noBtn.className = "btn tiny";
        noBtn.textContent = t("No");
        yesBtn.addEventListener("click", async (ev2) => {
          ev2.stopPropagation();
          resetWrap.innerHTML = "";
          const spin = document.createElement("span");
          spin.className = "bt-mini-lbl";
          spin.textContent = t("Resetting…");
          resetWrap.appendChild(spin);
          try {
            const res = await ctx.actions.radioReset(src);
            const sm = res?.summary || {};
            const parts = [];
            if (sm.maps?.receivers_removed) parts.push(t("{n} placement(s)", { n: sm.maps.receivers_removed }));
            if (sm.calibration?.readings_removed) parts.push(t("{n} cal reading(s)", { n: sm.calibration.readings_removed }));
            if (sm.adaptive?.room_pairs_removed) parts.push(t("{n} fingerprint(s)", { n: sm.adaptive.room_pairs_removed }));
            if (sm.settings?.offset_cleared) parts.push(t("offset cleared"));
            ctx.toast(parts.length ? t("Radio reset: {what}", { what: parts.join(", ") }) : t("Radio reset"));
            ctx.actions.renderRooms();
          } catch (e) {
            ctx.toast(t("Reset failed: {why}", { why: ctx.helpers.errorText(e) }), true);
            makeResetBtn();
          }
        });
        noBtn.addEventListener("click", (ev2) => {
          ev2.stopPropagation();
          makeResetBtn();
        });
        resetWrap.appendChild(lbl2);
        resetWrap.appendChild(yesBtn);
        resetWrap.appendChild(noBtn);
      });
      resetWrap.appendChild(rb);
    };
    makeResetBtn();

    // Relearn button — shift stored RSSI readings after antenna upgrade/downgrade.
    // Two-step flow: click → dB gain input + confirm; applies shift to all calibration data.
    const relearnWrap = document.createElement("div");
    relearnWrap.style.cssText = "display:flex;align-items:center;gap:4px";
    const makeRelearnBtn = () => {
      relearnWrap.innerHTML = "";
      const rb = document.createElement("button");
      rb.className = "btn tiny bt-btn-info";
      rb.textContent = t("Relearn");
      rb.title = t("Adjust calibration data after antenna upgrade/downgrade — shifts stored RSSI by a dB gain");
      rb.addEventListener("click", (ev) => {
        ev.stopPropagation();
        relearnWrap.innerHTML = "";
        const lbl = document.createElement("span");
        lbl.className = "bt-mini-lbl";
        lbl.style.color = "#7dd3fc";
        lbl.textContent = t("dB gain");
        const inp = document.createElement("input");
        inp.type = "number"; inp.min = "-30"; inp.max = "30"; inp.step = "1"; inp.value = "3";
        inp.setAttribute("aria-label", t("dB gain"));
        inp.title = t("Positive = antenna upgrade (stronger signal); Negative = downgrade (weaker)");
        const helpTxt = document.createElement("span");
        helpTxt.className = "bt-mini-lbl";
        helpTxt.textContent = t("+ upgrade / − downgrade");
        const applyBtn = document.createElement("button");
        applyBtn.className = "btn tiny bt-btn-info";
        applyBtn.textContent = t("Apply");
        const cancelBtn = document.createElement("button");
        cancelBtn.className = "btn tiny";
        cancelBtn.textContent = t("Cancel");
        applyBtn.addEventListener("click", async (ev2) => {
          ev2.stopPropagation();
          const gain = Math.max(-30, Math.min(30, parseFloat(inp.value) || 0));
          if (gain === 0) { ctx.toast(t("Gain must be non-zero"), true); return; }
          relearnWrap.innerHTML = "";
          const spin = document.createElement("span");
          spin.className = "bt-mini-lbl";
          spin.textContent = t("Relearning…");
          relearnWrap.appendChild(spin);
          try {
            const res = await ctx.actions.calibrationRelearnRadio(src, gain);
            ctx.toast(t("Relearned {name}: {db} dB — {n} point(s) updated", { name: name || src, db: `${gain > 0 ? "+" : ""}${gain}`, n: res.updated_points }));
            makeRelearnBtn();
            ctx.actions.renderRooms();
          } catch (e) {
            ctx.toast(t("Relearn failed: {why}", { why: ctx.helpers.errorText(e) }), true);
            makeRelearnBtn();
          }
        });
        cancelBtn.addEventListener("click", (ev2) => {
          ev2.stopPropagation();
          makeRelearnBtn();
        });
        relearnWrap.appendChild(lbl);
        relearnWrap.appendChild(inp);
        relearnWrap.appendChild(helpTxt);
        relearnWrap.appendChild(applyBtn);
        relearnWrap.appendChild(cancelBtn);
      });
      relearnWrap.appendChild(rb);
    };
    makeRelearnBtn();

    // Scanner health badge (Phase 3: per-scanner reliability)
    const _sh = (snap && snap.scanner_health && snap.scanner_health[src]) || null;
    let healthBadge = null;
    if (_sh && _sh.polls >= 6) {
      const rel = _sh.reliability;
      const pct = _sh.agree_pct;
      const hColor = rel >= 0.9 ? "var(--bt-good)" : rel >= 0.7 ? "var(--bt-ok)" : "var(--bt-bad)";
      const hLabel = rel >= 0.9 ? t("Reliable") : rel >= 0.7 ? t("Fair") : t("Unreliable");
      // Agreement is a proportion, so it is drawn as one: a filled track says
      // "how much" at a glance, and the numbers stay for the people who want them.
      healthBadge = el("div", { class: "bt-health", title:
        t("How often this scanner agrees with the consensus room. Low agreement means placement, antenna or offset needs attention.") }, [
        el("span", { class: "bt-health-dot", style: `background:${hColor}` }, ""),
        el("span", { style: `color:${hColor};font-weight:700` }, hLabel),
        el("span", { class: "bt-health-track" },
          el("span", { class: "bt-health-fill", style: `width:${Math.max(0, Math.min(100, pct))}%;background:${hColor}` }, "")),
        el("span", { class: "muted", style: "font-variant-numeric:tabular-nums" },
          t("{pct}% agreement · weight {w} · {n} polls", { pct, w: rel, n: _sh.polls })),
      ]);
    }

    const subParts = [
      r.area_name ? chip(el, r.area_name, "accent") : null,
      r.ip ? chip(el, r.ip, "mono quiet", t("IP address")) : null,
      r.ssid ? chip(el, r.ssid, "quiet", t("WiFi network")) : null,
      r.wifi_signal != null ? chip(el, `${r.wifi_signal} dBm`, "quiet", t("WiFi signal")) : null,
    ].filter(Boolean);

    // Compact controls row: offset + relearn + reset on ONE line
    const ctrlRow = el("div", { class: "bt-mini" }, [
      // Offset inline
      el("span", { class: "bt-mini-lbl" }, t("Offset")),
      offsetInput,
      offsetSaveBtn,
      currentOffset !== 0
        ? chip(el, `${currentOffset > 0 ? "+" : ""}${currentOffset} dBm`, "accent", t("Offset in effect"))
        : null,
      // Relearn + Reset as compact buttons on same line
      relearnWrap,
      resetWrap,
      exclRow,
      floorSel,
    ].filter(Boolean));
    // Remove margin-top from relearn/reset since they're inline now
    relearnWrap.style.cssText = "display:flex;align-items:center;gap:4px";
    resetWrap.style.cssText = "display:flex;align-items:center;gap:4px";
    exclRow.style.marginTop = "0";

    const div = el("div", { class: "bt-scanner-row" + (r.lost || r.disabled ? " warn" : "") }, [
      el("div", { class: "bt-scanner-main", style: "min-width:0" }, [
        // Line 1: identity — short ID, name, state, room, network
        el("div", { style: "display:flex;align-items:center;gap:5px;flex-wrap:wrap;min-width:0" }, [
          ...nameRow.childNodes,
          ...subParts,
        ].filter(Boolean)),
        // Line 2: the source id and the adapter facts, in one quiet mono line
        el("div", { class: "bt-scanner-src", style: "margin-top:2px" },
          [src || "", meta.join(" \u00b7 ")].filter(Boolean).join("  \u2502  ")),
        // Line 3 (optional): how much this scanner is trusted
        healthBadge,
        // Line 4: this scanner's own controls
        ctrlRow,
        // Excluded for days and still heard: the reminder, for an administrator
        switchedOffLines(ctx, src),
      ].filter(Boolean)),
    ]);
    div.style.cursor = "pointer";
    div.title = t("Click to see devices heard by this scanner");
    return div;
  };

  // ── Right panel: objects heard by selected scanner ──────────────────────────
  // Default to first scanner; selection persists across re-renders via ctx.state.
  if (!ctx.state._scannerSel && radios.length) ctx.state._scannerSel = radios[0].source || "";
  const selSrc = ctx.state._scannerSel || "";

  // Build the left-side scanner list with click-to-select behavior.
  // Selected scanner gets a green left border highlight.
  // Clicks on buttons/inputs (offset, reset) are excluded from selection.
  const scannerListEl = el("div", { class: "bt-list list-scroll", style: "max-height:78vh" });
  for (const r of radios) {
    const rowEl = row(r);
    const src = String(r.source || "");
    // A class, so the selected state is one rule in the stylesheet (an accent
    // rail down the left edge) instead of a style string appended at runtime.
    if (src === selSrc) rowEl.classList.add("is-selected");
    rowEl.addEventListener("click", (ev) => {
      if (ev.target.tagName === "BUTTON" || ev.target.tagName === "INPUT") return;
      ev.stopPropagation(); ev.preventDefault();
      ctx.state._scannerSel = src;
      ctx.actions.renderRooms();
    });
    scannerListEl.appendChild(rowEl);
  }

  // Build objects list for selected scanner from raw advertisements
  const objModel = snap && snap.objects ? snap.objects : null;
  const allObjects = objModel && Array.isArray(objModel.list) ? objModel.list : [];

  // Index objects by address for enrichment
  const objByAddr = new Map();
  for (const o of allObjects) {
    if (o.address) objByAddr.set(String(o.address).toUpperCase(), o);
    for (const a of (o.all_addresses || [])) { if (a) objByAddr.set(String(a).toUpperCase(), o); }
    if (o.label_link) objByAddr.set(String(o.label_link.address).toUpperCase(), o);
  }

  // Find all ads from the selected scanner, then dedup by address keeping the
  // strongest RSSI. This gives a "what can this scanner see right now?" view.
  const scannerAds = adsAll.filter(a => String(a.source || "") === selSrc);
  const addrMap = new Map();
  for (const a of scannerAds) {
    const addr = (a.address || "").toUpperCase();
    if (!addr) continue;
    const prev = addrMap.get(addr);
    if (!prev || (a.rssi || -200) > (prev.rssi || -200)) addrMap.set(addr, a);
  }
  const uniqueAds = [...addrMap.values()].sort((a, b) => (b.rssi || -200) - (a.rssi || -200));

  // One relative-time formatter for the whole view (top of this file).
  const fmtAgo = btAgo;

  // Quiet mode: only show devices the user has labeled, identified, or is following.
  // Hides the flood of unknown BLE advertisements for a cleaner view.
  const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
  const _filteredAds = _quietMode
    ? uniqueAds.filter(a => {
        const addr = (a.address || "").toUpperCase();
        const obj = objByAddr.get(addr);
        if (obj && (obj.user_label || obj.identified)) return true;
        if (ctx.actions.followedHas && ctx.actions.followedHas(addr)) return true;
        return false;
      })
    : uniqueAds;

  // Find the one in my hand: a baseline of this receiver's readings at Start,
  // then what jumped since. Fresh ads only (a device just held up is fresh).
  const hold = ctx.state._holdNear && ctx.state._holdNear.src === selSrc ? ctx.state._holdNear : null;
  const freshAds = uniqueAds.filter(a => (a.age_s ?? 0) <= 30);
  const holdMode = ctx.state._holdMode === "quieter" ? "quieter" : "louder";
  const holdRows = hold ? holdNearRank(hold.base, freshAds, hold.mode || "louder") : null;
  if (hold && holdRows.length && !hold.found) {
    hold.found = true;
    if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("hold_near_found");
  }
  const startHold = () => {
    const base = {};
    for (const a of freshAds) base[String(a.address || "").toUpperCase()] = a.rssi;
    ctx.state._holdNear = { src: selSrc, at: Date.now(), base, mode: holdMode };
    if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("hold_near_started");
    ctx.actions.renderRooms();
  };
  const stopHold = () => { ctx.state._holdNear = null; ctx.actions.renderRooms(); };
  const tagAddrOf = (obj, addr) => !obj ? addr
    : obj.kind === "private_ble" ? (obj.canonical_id || addr)
    : obj.kind === "ibeacon" ? (obj.key || addr) : addr;

  const detailCard = el("div", { class: "bt-panel", style: "max-height:80vh;overflow-y:auto" });
  const selRadio = radios.find(r => String(r.source || "") === selSrc);
  const selName = selRadio ? (selRadio.display_name || selRadio.name || selSrc) : selSrc;
  const _sid = ctx.helpers.radioShortId ? ctx.helpers.radioShortId(selSrc) : "";
  detailCard.appendChild(el("div", { class: "bt-panel-head" }, [
    _sid ? chip(el, _sid, "sid", selSrc) : null,
    el("div", { class: "bt-panel-title", style: "font-size:14px" }, selName),
    el("div", { class: "bt-panel-sub" }, t("Everything this scanner can hear, strongest first.")),
    chip(el, `${_filteredAds.length} ${_quietMode ? "tracked" : "devices"}`, "quiet"),
    quietHiddenNote(el, _quietMode, uniqueAds.length - _filteredAds.length),
  ].filter(Boolean)));

  const holdBox = el("div", { class: "bt-hold", style: "margin:6px 0 10px;padding:8px 10px;border-radius:8px;background:rgba(82,183,136,.08);font-size:12px;line-height:1.45" });
  if (!hold) {
    const modeBtn = (m, label) => el("button", { class: "btn tiny" + (holdMode === m ? " bt-btn-accent" : ""), "aria-pressed": String(holdMode === m),
      onclick: () => { ctx.state._holdMode = m; ctx.actions.renderRooms(); } }, label);
    holdBox.appendChild(el("div", {}, [
      el("b", {}, t("Find the one in your hand. ")),
      holdMode === "louder"
        ? t("Hold the device a few metres from this receiver and press Start. Then hold it right against the receiver for about 20 seconds (press a button on it if it has one). Whatever got louder comes up here, ready to tag.")
        : t("Keep the device near this receiver and press Start. Then hide it in a metal bin or a saucepan with a lid for about 20 seconds. Whatever went quiet comes up here, ready to tag. Good for checking a guess too."),
    ]));
    holdBox.appendChild(el("div", { style: "margin-top:6px;display:flex;gap:6px;align-items:center;flex-wrap:wrap" }, [
      el("span", { style: "color:#94a3b8" }, t("Find what got:")), modeBtn("louder", t("Louder")), modeBtn("quieter", t("Quieter")),
      el("button", { class: "btn tiny", onclick: startHold, style: "margin-left:6px" }, t("Start")),
    ]));
  } else {
    const secs = Math.round((Date.now() - hold.at) / 1000);
    holdBox.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap" }, [
      el("b", {}, holdRows.length ? (hold.mode === "quieter" ? t("Went quiet since Start:") : t("Got louder since Start:"))
        : (secs < 20 ? t("Listening… {s} s", { s: secs }) : (hold.mode === "quieter" ? t("Nothing went quiet yet") : t("Nothing got louder yet")))),
      el("button", { class: "btn tiny", onclick: startHold }, t("Start again")),
      el("button", { class: "btn tiny", onclick: stopHold }, t("Done")),
    ]));
    for (const r of holdRows) {
      const addr = String(r.ad.address || "").toUpperCase();
      const obj = objByAddr.get(addr);
      const label = obj ? deviceName(obj, addr) : deviceName(r.ad, addr);
      holdBox.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-top:4px" }, [
        el("span", { style: "flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" }, label),
        el("span", { style: "color:#52b788;white-space:nowrap" }, r.gone ? t("gone quiet") : r.fresh ? t("new") : `${r.jump > 0 ? "+" : ""}${Math.round(r.jump)} dB`),
        r.ad.rssi != null ? sigEl(el, r.ad.rssi) : null,
        el("button", { class: "btn tiny", onclick: () => {
          if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("hold_near_tagged");
          ctx.actions.tagObjectPrompt(tagAddrOf(obj, addr), obj && obj.user_label || "");
        } },
          obj && obj.user_label ? t("Relabel") : t("Tag")),
      ]));
    }
    if (!holdRows.length && secs >= 20) {
      holdBox.appendChild(el("div", { style: "margin-top:4px;color:#94a3b8" },
        t("Readings here are smoothed over about 15 seconds, so give it a little longer. Most TV and air-conditioner remotes are infrared and send no Bluetooth at all, so they never show up.")));
    }
  }
  detailCard.appendChild(holdBox);

  if (!_filteredAds.length) {
    detailCard.appendChild(emptyState(el, "\u25CC",
      _quietMode ? t("No tracked devices here") : t("Nothing heard yet"),
      _quietMode
        ? t("Quiet mode only shows devices you have labelled, identified or followed.")
        : t("This scanner has not reported an advertisement in the current window.")));
  } else {
    const tbody = el("tbody");
    for (const a of _filteredAds) {
      const addr = (a.address || "").toUpperCase();
      const obj = objByAddr.get(addr);
      const displayName = obj ? deviceName(obj, addr) : deviceName(a, addr);
      // A Find My tag carried across address changes (findmy.py) is not an
      // IRK phone, whatever its merged kind says.
      const kindLabel = obj ? (obj.findmy ? "Find My" : obj.kind === "private_ble" ? "Private BLE" : obj.kind === "ibeacon" ? "iBeacon" : obj.identified ? "BLE" : "BLE?") : "";
      const kindTone = obj ? (obj.kind === "private_ble" ? "info" : obj.kind === "ibeacon" ? "ok"
                            : obj.identified ? "violet" : "quiet") : "quiet";

      const tr = el("tr", { style: "cursor:pointer" }, [
        el("td", { style: "max-width:220px" }, [
          el("div", { class: "bt-adv-name" }, displayName),
          displayName !== addr ? el("div", { class: "bt-adv-sub" }, addr) : null,
        ].filter(Boolean)),
        el("td", {}, kindLabel ? chip(el, kindLabel, kindTone) : ""),
        // The same meter the advertisement rows use — one reading of "signal"
        // across the view, instead of a percentage bar here and a pill there.
        el("td", { style: "white-space:nowrap" }, sigEl(el, a.rssi)),
        el("td", { class: "bt-age", style: "text-align:left" }, fmtAgo(a.age_s)),
      ]);
      if (obj) {
        tr.addEventListener("click", () => ctx.actions.showObjectDetail(obj));
      }
      tbody.appendChild(tr);
    }
    detailCard.appendChild(el("table", { class: "table" }, [
      el("thead", {}, el("tr", {}, [el("th",{},t("Device")), el("th",{},t("Kind")), el("th",{},t("Signal")), el("th",{},t("Age"))])),
      tbody,
    ]));
  }

  return el("div", { class: "grid-2" }, [
    el("div", { class: "bt-panel" }, [
      el("div", { class: "bt-panel-head" }, [
        el("div", { class: "bt-panel-title" }, t("Scanners")),
        el("div", { class: "bt-panel-sub" }, t("Pick one to see what it hears. Each row carries that scanner's own controls.")),
        chip(el, `${radios.length}`, "quiet"),
        ctx.actions.openReceivers && (!ctx.actions.canOpen || ctx.actions.canOpen("receivers")) ? el("button", { class: "btn tiny", "data-all-receivers": "bluetooth", onclick: () => ctx.actions.openReceivers() }, t("All receivers")) : null,
      ].filter(Boolean)),
      scannerListEl,
    ]),
    detailCard,
  ]);
}

// ── Advertisement Monitor Sub-Tab ────────────────────────────────────────────
// Two-column layout: left panel is a scrollable list of recently seen BLE
// advertisements with enrichment badges (kind, company, services, connectable).
// Right panel shows full detail for the selected advertisement including
// identity, signal info, manufacturer data, service UUIDs, iBeacon fields,
// and a raw JSON toggle. Clicking a row selects it; clicking the Tag button
// opens the label prompt for object tracking.
function renderMonitor(ctx, ads, radios, objIndex) {
  const { el } = ctx.helpers;
  const _rsid = ctx.helpers.radioShortId || (() => "");

  const selected = ctx.state.btSelectedAddr || null;

  if (!ads.length) {
    return emptyState(el, "\u25CC", t("No advertisements in this window"),
      t("Widen Max rows, clear the filters, or give the scanners a moment — BLE devices advertise every few seconds."));
  }

  // ── Display helpers ────────────────────────────────────────────────────────
  // Signal, age and every badge come from the shared vocabulary at the top of
  // this file, so an advertisement here and the same device in the Scanners
  // table read identically.
  const ageText = btAgo;

  // Object kind — one tone each, from the chip palette.
  const kindBadge = kind => {
    if (kind === "findmy")      return chip(el, "Find My", "info");
    if (kind === "entity")      return chip(el, t("entity"), "good");
    if (kind === "private_ble") return chip(el, "private BLE", "info");
    if (kind === "ibeacon")     return chip(el, "iBeacon", "ok");
    if (kind === "ble")         return chip(el, "BLE", "violet");
    return null;
  };

  // ── Advertisement row renderer ──────────────────────────────────────────────
  // Each row shows: display name, sub-line (address, scanner short ID, room),
  // enrichment badges (kind, company, device type, connectable, services),
  // RSSI pill, age, and a Tag/Relabel button.

  const row = a => {
    const addr = a.address || "";
    const src = a.source || "";
    const xr = a._xref || {};  // Backend cross-reference: label, kind, room, canonical_id, etc.
    const obj = addr ? objIndex.get(String(addr).toUpperCase()) : null;
    const userLabel = xr.user_label || (obj && obj.user_label) || "";
    const displayName = deviceName(obj || a, addr || t("Unknown"));
    const sid = _rsid(src);  // Short scanner ID (e.g. "S1") for compact display

    // Enrichment badges (inline, compact)
    const badges = [];
    if (xr.kind)          badges.push(kindBadge(xr.findmy ? "findmy" : xr.kind));
    if (a.company_name)   badges.push(chip(el, a.company_name, "info", MAKER_HOW()[(obj || a).maker_source] || MAKER_HOW().company_id));
    else if (a.service_owner) badges.push(chip(el, serviceWords(a), "quiet", serviceHow()));
    else if (a.maker_guess) badges.push(chip(el, t("Probably {maker}", { maker: a.maker_guess }), "quiet", MAKER_GUESS_HOW()));
    if (listWhat(obj || a)) badges.push(chip(el, listWhat(obj || a), "violet"));
    badges.push(addressBadge(el, obj || a));
    if (a.connectable)    badges.push(chip(el, t("connectable"), "good", t("This device accepts connections")));

    // Service names (max 3, then a count)
    const svcNames = a.service_names || (obj && obj.service_names) || [];
    for (let i = 0; i < Math.min(3, svcNames.length); i++) {
      badges.push(chip(el, svcNames[i], "accent"));
    }
    if (svcNames.length > 3) {
      badges.push(chip(el, `+${svcNames.length - 3}`, "quiet", svcNames.slice(3).join(", ")));
    }

    // Sub-line: address • scanner • room. The scanner is a short ID chip on the
    // name line now, so it is not repeated here as raw text.
    const subParts = [];
    if (addr) subParts.push(addr);
    if (xr.room) subParts.push(xr.room);
    if (xr.canonical_id) subParts.push(xr.findmy ? t("Find My tag, carried across address changes") : t("IRK-resolved"));
    if (xr.ibeacon_uuid) subParts.push("iBeacon");

    // Use stable identifier for tagging — private BLE uses canonical_id (IRK-derived),
    // iBeacon uses the UUID/major/minor key, because MAC addresses rotate for these types.
    const tagAddr = xr.kind === "private_ble" ? (xr.canonical_id || addr)
                  : xr.kind === "ibeacon"     ? (xr.key || addr)
                  : addr;
    const tagBtn = el("button", { class: "btn tiny" }, userLabel ? t("Relabel") : t("Tag"));
    tagBtn.addEventListener("click", e => { e.stopPropagation(); ctx.actions.tagObjectPrompt(tagAddr, userLabel); });

    const mainDiv = el("div", { class: "bt-adv-main", style: "min-width:0;flex:1" }, [
      el("div", { style: "display:flex;align-items:center;gap:6px;min-width:0" }, [
        sid ? chip(el, sid, "sid", t("Heard by {scanner}", { scanner: src })) : null,
        el("div", { class: "bt-adv-name" }, displayName),
      ].filter(Boolean)),
      el("div", { class: "bt-adv-sub" }, subParts.join(" \u00b7 ")),
    ]);
    if (badges.length) {
      mainDiv.appendChild(el("div", { class: "bt-chips" }, badges.filter(Boolean)));
    }

    return el("div", {
      class: "bt-adv-row" + (selected === addr ? " active" : ""),
      style: "display:flex;justify-content:space-between;align-items:center;gap:10px;cursor:pointer",
      onclick: () => { ctx.state.btSelectedAddr = selected === addr ? null : addr; ctx.actions.renderRooms(); },
    }, [
      mainDiv,
      el("div", { class: "bt-adv-right" }, [
        sigEl(el, a.rssi),
        el("span", { class: "bt-age", title: t("Last heard") }, ageText(a.age_s)),
        tagBtn,
      ]),
    ]);
  };

  // ── Detail panel (right column) ────────────────────────────────────────────
  // Shows full inspection of the selected advertisement: identity, signal,
  // manufacturer data, service UUIDs/data, iBeacon fields, and raw JSON toggle.
  const details = (() => {
    if (!selected) return null;
    const a = ads.find(x => x && String(x.address || "") === selected) || null;
    if (!a) return null;
    const xr = a._xref || {};
    const obj = objIndex.get(selected.toUpperCase()) || null;
    const card = el("div", { class: "bt-panel" });

    // Header: the name, its kind, and how strongly it is being heard right now
    const hdrName = deviceName(obj || a, selected);
    card.appendChild(el("div", { style: "display:flex;align-items:center;gap:10px;flex-wrap:wrap" }, [
      el("div", { style: "font-size:15px;font-weight:800;letter-spacing:-.01em;flex:1;min-width:0;word-break:break-word" }, hdrName),
      sigEl(el, a.rssi),
    ]));
    if (xr.kind) card.appendChild(el("div", { class: "bt-chips" }, [kindBadge(xr.findmy ? "findmy" : xr.kind)]));
    const _nameLines = obj && ctx.actions.labelLines ? ctx.actions.labelLines(obj) : null;
    if (_nameLines) card.appendChild(_nameLines);
    // A Find My tag carried onto this address by MAC Rotation Bridging: if
    // it's the wrong tag, undo that link here (round 9 — otherwise it lasted
    // days).
    // Only on the row of the address the tag uses NOW — that is the one
    // an unlink refuses (round 10: shown on any of its rows, it refused the
    // live address while the person looked at another).
    if (obj && obj.findmy && obj.key && obj.current_address
        && String(obj.current_address).toUpperCase() === String(selected).toUpperCase()
        && ctx.actions && ctx.actions.wsCall) {
      card.appendChild(el("div", { style: "margin:6px 0 2px" }, [el("button", {
        class: "btn inline", style: "font-size:12px",
        title: t("PadSpan linked this address to the tag when its last one stopped. If this is a different tag, undo it."),
        onclick: async () => {
          if (typeof confirm === "function" && !confirm(t("Is this not {name}? PadSpan will stop treating this address as {name} and won't link it to it again.", { name: hdrName }))) return;
          try {
            await ctx.actions.wsCall("padspan_ha/findmy_unlink", { key: obj.key, address: selected });
            if (ctx.toast) ctx.toast(t("Unlinked — this address is its own device again"));
          } catch (e) { if (ctx.toast) ctx.toast(t("Couldn't unlink: {why}", { why: ctx.helpers.errorText(e) }), true); }
        },
      }, t("Not {name}? Unlink", { name: hdrName }))]));
    }

    // Section helper — a titled definition list, empty values skipped.
    // Addresses, UUIDs and hex get the mono treatment so they can be READ.
    const _MONO = /address|uuid|id$|ID$|data|key|major|minor/;
    const section = (title, rows) => {
      const s = el("div", {});
      s.appendChild(el("div", { class: "bt-kv-title" }, title));
      const dl = el("dl", { class: "bt-kv" });
      for (const [k, v, mono] of rows) {
        if (v === null || v === undefined || v === "") continue;
        dl.appendChild(el("dt", {}, k));
        dl.appendChild(el("dd", { class: (mono || _MONO.test(k)) ? "mono-val" : "" }, v.nodeType ? v : String(v)));
      }
      s.appendChild(dl);
      return s;
    };

    // Identity
    const idRows = [
      [t("Address"), a.address],
      [t("Broadcast name"), (a.name && a.name !== a.address && a.name) || "\u2014"],
      [t("User Label"), xr.user_label || (obj?.user_label) || "\u2014"],
      [t("Object Kind"), xr.kind || t("untracked")],
    ];
    if (xr.canonical_id) idRows.push([t("Canonical ID"), xr.canonical_id, true]);
    if (xr.entity_id)    idRows.push([t("HA Entity"), xr.entity_id]);
    if (xr.all_addresses && xr.all_addresses.length > 1) {
      idRows.push([t("All Addresses"), xr.all_addresses.join(", ")]);
    }
    if (xr.room) idRows.push([t("Room"), xr.room]);
    card.appendChild(section(t("Identity"), idRows));

    // Signal
    const sigRows = [
      ["RSSI", a.rssi != null ? `${a.rssi} dBm` : "\u2014"],
      [t("TX Power"), a.tx_power != null ? `${a.tx_power} dBm` : "\u2014"],
      [t("Age"), ageText(a.age_s)],
      [t("Scanner"), (_rsid(a.source) ? _rsid(a.source) + " " : "") + (a.source || "\u2014")],
      [t("Connectable"), a.connectable === true ? t("Yes") : a.connectable === false ? t("No") : t("Unknown")],
    ];
    card.appendChild(section(t("Signal"), sigRows));

    // Manufacturer
    const md = a.manufacturer_data || {};
    const mdKeys = Object.keys(md);
    if (mdKeys.length || a.company_name || a.service_owner || a.maker_guess || deviceWhat(obj || a)) {
      const howEl = el("span", {}, "\u2014");
      if ((obj || a).how_known || (obj || a).best_name) fillHowKnown(howEl, obj || a, ctx.actions.wsCall);
      const mfRows = [
        [t("Company"), a.company_name || (a.maker_guess ? t("Probably {maker}", { maker: a.maker_guess }) : "\u2014")],
        [t("Service"), serviceWords(a) || "\u2014"],
        [t("What it is"), deviceWhat(obj || a) || "\u2014"],
        [t("How we know"), howEl],
      ];
      for (const cid of mdKeys) {
        mfRows.push([t("Manuf ID {id}", { id: cid }), md[cid]]);
      }
      card.appendChild(section(t("Manufacturer"), mfRows));
    }

    // Services
    const svcUuids = a.service_uuids || [];
    const svcMap = a.service_uuid_map || {};
    if (svcUuids.length) {
      const svcRows = svcUuids.map(u => [u, svcMap[u] || t("Unknown service")]);
      card.appendChild(section(t("Services ({n})", { n: svcUuids.length }), svcRows));
    }

    // Service data
    const sd = a.service_data || {};
    const sdKeys = Object.keys(sd);
    if (sdKeys.length) {
      const sdRows = sdKeys.map(k => [svcMap[k] || k, sd[k]]);
      card.appendChild(section(t("Service Data"), sdRows));
    }

    // iBeacon
    if (xr.ibeacon_uuid) {
      card.appendChild(section("iBeacon", [
        ["UUID", xr.ibeacon_uuid],
        ["Major", xr.ibeacon_major],
        ["Minor", xr.ibeacon_minor],
      ]));
    }

    // Raw JSON (collapsible)
    const rawToggle = el("button", { class: "btn tiny", style: "margin-top:12px" }, t("Show raw JSON"));
    const rawPre = el("pre", { class: "pre", style: "display:none;margin-top:6px" }, JSON.stringify(a, null, 2));
    rawToggle.addEventListener("click", () => {
      const vis = rawPre.style.display !== "none";
      rawPre.style.display = vis ? "none" : "block";
      rawToggle.textContent = vis ? t("Show raw JSON") : t("Hide raw JSON");
    });
    card.appendChild(rawToggle);
    card.appendChild(rawPre);

    // Link to full object detail modal if this address is in the tracked objects list
    const snap = ctx.state.live?.snapshot;
    let matchedObj = (snap?.objects?.list||[]).find(o =>
      o.address && o.address.toUpperCase() === selected.toUpperCase()
    );
    // A big crowd: an advert of a device the update leaves out (its link names
    // it): the held ones asked for once this visit, the view drawn again with them.
    if (!matchedObj && xr.key && HELD.holdsOld(snap?.objects)) {
      const withOld = HELD.withHeld(ctx, snap.objects, null, { always: true, opening: "bluetooth:" + ctx.state._viewVisit });
      matchedObj = (withOld.list || []).find(o => o.key === xr.key);
    }
    if (matchedObj) {
      card.appendChild(el("button", { class: "btn inline", style: "margin-top:8px",
        onclick: () => ctx.actions.showObjectDetail(matchedObj)
      }, t("Full object details")));
    }

    return card;
  })();

  // Quiet mode: filter ad list to only tracked/identified devices
  const _qm = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
  const _monitorAds = _qm
    ? ads.filter(a => {
        const addr = String(a.address || "").toUpperCase();
        const xr = a._xref || {};
        const obj = addr ? objIndex.get(addr) : null;
        if (xr.label || (obj && (obj.user_label || obj.identified))) return true;
        if (ctx.actions.followedHas && ctx.actions.followedHas(addr)) return true;
        return false;
      })
    : ads;

  return el("div", { class: "grid-2" }, [
    el("div", { class: "bt-panel" }, [
      el("div", { class: "bt-panel-head" }, [
        el("div", { class: "bt-panel-title" }, t("Advertisements")),
        el("div", { class: "bt-panel-sub" }, _qm
          ? t("Tracked devices only — quiet mode is on. Click a row to inspect it.")
          : t("Click a row to inspect it: decoded manufacturer, services and any tracked object it belongs to.")),
        el("span", { class: "bt-chip quiet" }, t("{n} shown", { n: _monitorAds.length })),
        quietHiddenNote(el, _qm, ads.length - _monitorAds.length),
      ]),
      _monitorAds.length
        ? el("div", { class: "bt-list bt-adv-list list-scroll" }, _monitorAds.map(row))
        : emptyState(el, "\u25CC", t("Nothing matches"),
            _qm ? t("Quiet mode hides everything untracked. Turn it off in the top bar to see the rest.")
                : t("No advertisement matches the current search and scanner filter.")),
    ]),
    details || el("div", { class: "bt-panel" }, [
      el("div", { class: "bt-panel-head" }, [el("div", { class: "bt-panel-title" }, t("Details"))]),
      emptyState(el, "\u2190", t("Nothing selected"),
        t("Pick an advertisement on the left to see its identity, signal, manufacturer data and services.")),
    ]),
  ]);
}

// The "Who hears what" graph is drawn at the width it is shown at, one unit to
// one screen pixel, so its text is the page's own size on a phone and on a
// wide screen alike (it used to be a fixed 920 units stretched to fit: 4 px
// text on a phone, 19 px on a wide monitor). _vizW is the width it was last
// shown at and _vizFont the page's font there; a render draws with those
// first, and again only if the page then turns out to be different.
const VIZ_LABEL_PX = 11;                              // styles.css: #bluetooth .bt-viz-label
let _vizW = 920;
let _vizFont = "Inter,system-ui,Arial,sans-serif";    // styles.css :host, until the graph is on the page
let _vizG = null;
function _vizTextW(text) {
  _vizG = _vizG || document.createElement("canvas").getContext("2d");
  _vizG.font = `${VIZ_LABEL_PX}px ${_vizFont}`;
  return _vizG.measureText(text).width;
}
// The text, cut with an ellipsis only if it is wider than maxW pixels.
function _vizFit(text, maxW) {
  if (_vizTextW(text) <= maxW + 0.5) return text;
  let lo = 0, hi = text.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (_vizTextW(text.slice(0, mid) + "\u2026") <= maxW) lo = mid; else hi = mid - 1;
  }
  return text.slice(0, lo).trimEnd() + "\u2026";
}

// ── Visualization Sub-Tab ────────────────────────────────────────────────────
// Renders an SVG bipartite graph: scanners on the left, devices on the right,
// with lines connecting each device to the scanner that reported it.
//
// Layout (left to right):
//   [Scanner labels]  (circle)────line────(circle)  [Device labels]
//
// Lines are color-coded by RSSI strength (good/ok/bad). Labels are rendered
// as clickable blue text with underlines — clicking a scanner opens the scanner
// detail modal, clicking a device opens the object detail modal.
//
// SVG is built as an innerHTML string (not createElement) because
// document.createElement in HTML namespace produces invisible SVG elements
// in HA WebViews. Event delegation on the wrapper div handles clicks by
// walking up from the click target to find the nearest <g data-type="...">.
function renderVisualization(ctx, radios, ads, objIndex) {
  const { el } = ctx.helpers;

  if (!radios.length && !ads.length) {
    return emptyState(el, "\u25CC", t("Nothing to draw yet"),
      t("Waiting for the scanner list and the first advertisements. If this stays empty, the Health tab will say why."));
  }

  // ── SVG coordinate system ─────────────────────────────────────────────────
  // The height depends on the device count, never on the width. The two
  // columns of dots get their x from the width, in draw() below.
  const pad = 24;

  // Deduplicated sorted scanner source IDs, with index for positional lookups
  const srcs = Array.from(new Set(radios.map(r => String(r.source || "")).filter(Boolean))).sort();
  const srcIndex = new Map(srcs.map((s, i) => [s, i]));

  // Exclude scanner-to-scanner detections — scanners advertising to each other
  // would create noise in the device column without adding useful information.
  const _isScanner = ctx.helpers.isScanner || (() => false);
  const filteredAds = ads.filter(a => {
    const addr = String(a.address || "").toUpperCase();
    return !_isScanner({address: addr, name: a.name || ""});
  });

  // Group devices by source. Quiet mode drops untracked devices here, before
  // each scanner's list is cut to its 24 strongest, so a tracked device ranked
  // past 24 in a busy house still shows and the block has no gaps.
  const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
  const bySrc = {};
  for (const a of filteredAds) {
    if (_quietMode) {
      const addr = String(a.address || a.name || "");
      const obj = objIndex.get(addr.toUpperCase());
      if ((!obj || (!obj.user_label && !obj.identified)) && !(ctx.actions.followedHas && ctx.actions.followedHas(addr))) continue;
    }
    const src = String(a.source || "");
    if (!bySrc[src]) bySrc[src] = [];
    bySrc[src].push(a);
  }

  // ── Dynamic SVG height calculation ─────────────────────────────────────────
  // 16px per device row, minimum 460px, must also fit all scanners at 20px apart.
  const DEV_ROW_H = 16;
  const totalDevCount = Object.values(bySrc).reduce((sum, arr) => sum + Math.min(arr.length, 24), 0);
  const scannerMinH = srcs.length * 20 + pad * 2 + 40;
  let h = Math.max(460, totalDevCount * DEV_ROW_H + pad * 3 + 30, scannerMinH);

  // ── Scanner node placement (left column) ───────────────────────────────────
  // Initial pass: evenly spaced. After devices are placed, scanners are
  // repositioned to the vertical center of their device cluster for visual clarity.
  const _vizSid = ctx.helpers.radioShortId || (() => "");
  const scannerNodes = srcs.map((src, i) => {
    const y = pad + 20 + (i + 1) * ((h - pad * 2 - 20) / (srcs.length + 1));
    const sid = _vizSid(src);
    const _r = radios.find(r => String(r.source || "") === src);
    const name = _r?.display_name || _r?.name || src;
    return { id: src, label: (sid ? "[" + sid + "] " : "") + name, x: 0, y };
  });

  // ── Device node placement (right column) ───────────────────────────────────
  // Devices are placed vertically near their reporting scanner (centered on
  // the scanner's Y position), capped at 24 per scanner to prevent overflow.
  // Rich labels include: user label or name, room, and RSSI in parentheses.
  const deviceNodes = [];
  for (const src of Object.keys(bySrc)) {
    const sIdx = srcIndex.has(src) ? srcIndex.get(src) : -1;
    // A scanner that dropped out of radios[] but still has stale recent ads
    // has sIdx -1 — fall through to the neutral position rather than
    // aliasing to scannerNodes[0], which would wrongly cluster its devices
    // under the first scanner.
    const base = (sIdx >= 0 ? scannerNodes[sIdx] : null) || { y: h / 2 };
    const list = bySrc[src].slice(0, 24);
    const blockH = list.length * DEV_ROW_H;
    const startY = base.y - blockH / 2;
    for (let i = 0; i < list.length; i++) {
      const a = list[i];
      const addr = String(a.address || a.name || `${src}-${i}`);
      const obj = objIndex.get(addr.toUpperCase());
      // Build a rich label: prefer user_label > object name > ad name > address
      let devLabel = "";
      if (obj) {
        devLabel = deviceName(obj, a.name || addr);
        const room = obj.room || a.area_name || "";
        if (room) devLabel += ` · ${room}`;
      } else {
        devLabel = deviceName(a, addr);
        if (a.area_name) devLabel += ` · ${a.area_name}`;
      }
      if (a.rssi != null) devLabel += ` (${a.rssi})`;
      deviceNodes.push({
        id: addr,
        label: devLabel,
        x: 0,
        y: startY + i * DEV_ROW_H,
        src,
        rssi: a.rssi,
      });
    }
  }

  // ── Overlap resolution ─────────────────────────────────────────────────────
  // Sort devices by Y, then push overlapping nodes apart to ensure minimum gap.
  // If the column overflows the bottom, shift the entire block up; if the top
  // overflows after shifting, clamp and accept that we need more height.
  deviceNodes.sort((a, b) => a.y - b.y);
  const MIN_GAP = DEV_ROW_H;
  for (let i = 1; i < deviceNodes.length; i++) {
    const gap = deviceNodes[i].y - deviceNodes[i - 1].y;
    if (gap < MIN_GAP) deviceNodes[i].y = deviceNodes[i - 1].y + MIN_GAP;
  }
  // If devices overflow the bottom, shift entire column up as a block
  if (deviceNodes.length) {
    const lastDevY = deviceNodes[deviceNodes.length - 1].y;
    const maxDevY = h - pad - 10;
    if (lastDevY > maxDevY) {
      const shift = lastDevY - maxDevY;
      for (const d of deviceNodes) d.y -= shift;
    }
    // If top overflows after shifting, clamp top and accept that we need more height
    const topMin = pad + 20;
    if (deviceNodes[0].y < topMin) {
      const shift = topMin - deviceNodes[0].y;
      for (const d of deviceNodes) d.y += shift;
    }
  }

  // Reposition each scanner to the vertical center of its device cluster —
  // this makes the connecting lines fan out symmetrically from the scanner node.
  for (const sn of scannerNodes) {
    const myDevs = deviceNodes.filter(d => d.src === sn.id);
    if (myDevs.length) {
      const minY = Math.min(...myDevs.map(d => d.y));
      const maxY = Math.max(...myDevs.map(d => d.y));
      sn.y = (minY + maxY) / 2;
    }
  }
  // Resolve scanner overlaps (minimum 20px apart — matches label font size)
  const SCAN_GAP = 20;
  scannerNodes.sort((a, b) => a.y - b.y);
  for (let i = 1; i < scannerNodes.length; i++) {
    if (scannerNodes[i].y - scannerNodes[i - 1].y < SCAN_GAP) {
      const oldY = scannerNodes[i].y;
      scannerNodes[i].y = scannerNodes[i - 1].y + SCAN_GAP;
      // Move this scanner's device cluster by the same amount, or the
      // centering pass above is undone and the connecting lines no longer
      // fan out symmetrically from the (now-shifted) scanner node.
      const delta = scannerNodes[i].y - oldY;
      for (const d of deviceNodes) {
        if (d.src === scannerNodes[i].id) d.y += delta;
      }
    }
  }
  // If scanners overflow the bottom, shift them all up as a block
  if (scannerNodes.length) {
    const lastY = scannerNodes[scannerNodes.length - 1].y;
    const maxY = h - pad - 10;
    if (lastY > maxY) {
      const shift = lastY - maxY;
      for (const sn of scannerNodes) sn.y -= shift;
    }
    // Clamp top edge
    const topMin = pad + 20;
    if (scannerNodes[0].y < topMin) {
      const shift = topMin - scannerNodes[0].y;
      for (const sn of scannerNodes) sn.y += shift;
    }
  }

  // Moving a scanner's devices along with it (above) can drop them onto the
  // next scanner's: one more pass keeps every device a row from the one above,
  // so no two labels are drawn over each other.
  deviceNodes.sort((a, b) => a.y - b.y);
  for (let i = 1; i < deviceNodes.length; i++) {
    if (deviceNodes[i].y - deviceNodes[i - 1].y < MIN_GAP) deviceNodes[i].y = deviceNodes[i - 1].y + MIN_GAP;
  }

  // Expand SVG height if nodes extend beyond the initial estimate
  const allYs = [...deviceNodes.map(d => d.y), ...scannerNodes.map(s => s.y)];
  if (allYs.length) {
    const neededH = Math.max(...allYs) + pad + 20;
    if (neededH > h) h = neededH;
  }

  // RSSI CSS class for line color: good (green), ok (amber), bad (red).
  // Derived from the shared sigLevel() cut-points (-55/-70/-82) rather than
  // its own, so a given dBm reads as the same strength here and in the
  // Scanners table's bar meter instead of two different scales disagreeing.
  const rssiClass = rssi => {
    const lvl = sigLevel(rssi);
    if (!lvl) return "rssi-unk";
    if (lvl >= 3) return "rssi-good";
    if (lvl === 2) return "rssi-ok";
    return "rssi-bad";
  };

  // ── Click handlers ──────────────────────────────────────────────────────────
  // Store callbacks keyed by index. After innerHTML parse, we attach click
  // listeners directly to each <g> via querySelectorAll — no event delegation
  // or node.id lookup needed. This avoids SVGAnimatedString issues in WebViews
  // where node.id on SVG elements may return an object instead of a string.
  const _scannerClicks = [];  // index → callback
  const _deviceClicks = [];   // index → callback

  // ── Where the columns go, for a graph w pixels wide ────────────────────────
  // Each label column is as wide as its longest label when there is room. The
  // dots stay where they have always been (35% and 65% across) unless a label
  // needs more than that leaves; a label is cut only when the two columns and
  // the shortest lines worth drawing do not fit side by side.
  const S_GAP = 12, D_GAP = 10;            // a label to the centre of its dot
  const columns = (w) => {
    const sNeed = Math.max(0, ...scannerNodes.map(n => _vizTextW(n.label)));
    const dNeed = Math.max(0, ...deviceNodes.map(n => _vizTextW(n.label)));
    const padX = w < 560 ? 8 : pad;
    const minLine = Math.max(40, Math.round(w * 0.12));
    const avail = Math.max(0, w - 2 * padX - S_GAP - D_GAP - minLine);
    let sW = Math.min(sNeed, avail / 2);
    const dW = Math.min(dNeed, avail - sW);
    sW = Math.min(sNeed, avail - dW);
    const sx0 = Math.round(w * 324 / 920);
    let sx = Math.max(sx0, Math.ceil(padX + sW + S_GAP));
    let dx = Math.min(w - sx0, Math.floor(w - padX - dW - D_GAP));
    if (dx - sx < minLine) { if (sx > sx0) dx = sx + minLine; else sx = dx - minLine; }
    return { padX, sx, dx, sMax: sx - S_GAP - padX, dMax: w - padX - dx - D_GAP };
  };

  // ── SVG rendering (innerHTML string approach) ─────────────────────────────
  // Must use innerHTML, not document.createElement, because SVG elements
  // created in the HTML namespace are invisible in HA's WebView.
  // Embedded <style> provides hover effects: labels turn teal, circles glow.
  const draw = (w) => {
    const { padX, sx, dx, sMax, dMax } = columns(w);
    for (const sn of scannerNodes) sn.x = sx;
    for (const d of deviceNodes) d.x = dx;
    let s = `<svg class="bt-viz" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">`;
    // Only the cursor and the hover reaction live here; every colour is in
    // styles.css (#bluetooth .bt-viz-*), so the graph cannot drift from the
    // rest of the view — the two used to disagree about what a label looks like.
    s += `<style>.bt-viz-click{cursor:pointer}`
      + `.bt-viz-click:hover text.bt-viz-label{fill:#5eead4}`
      + `.bt-viz-click:hover circle{opacity:.85;stroke:#5eead4;stroke-width:2}</style>`;

    // Lines first (back layer) — RSSI-colored connections between scanner and device circles
    for (const d of deviceNodes) {
      const sn = scannerNodes.find(n => n.id === d.src);
      if (!sn) continue;
      const rc = rssiClass(d.rssi);
      s += `<line x1="${sn.x + 10}" y1="${sn.y}" x2="${d.x - 10}" y2="${d.y}" class="bt-viz-line ${rc}"/>`;
    }

    // ── Scanner nodes + labels (left column) ───────────────────────────────────
    // Labels are right-aligned just before the circle (text-anchor:end) so the
    // gap matches the device side (~10px between text edge and circle edge).
    for (let si = 0; si < scannerNodes.length; si++) {
      const sn = scannerNodes[si];
      const textX = sn.x - 12;  // 12px left of circle centre (7r + 5px gap)
      const lblText = _vizFit(sn.label, sMax);
      s += `<g data-vs="${si}" class="bt-viz-click" style="cursor:pointer">`;
      s += `<rect x="${padX}" y="${sn.y - 12}" width="${sn.x + 12 - padX}" height="24" fill="rgba(0,0,0,0)" pointer-events="all"/>`;
      s += `<circle cx="${sn.x}" cy="${sn.y}" r="7" class="bt-viz-node scanner" pointer-events="all"/>`;
      s += `<text x="${textX}" y="${sn.y}" class="bt-viz-label" text-anchor="end" dominant-baseline="middle" pointer-events="all">${_escSvg(lblText)}</text>`;
      s += `</g>`;
      _scannerClicks[si] = () => {
        const radio = radios.find(r => String(r.source || "") === sn.id);
        if (radio) {
          ctx.actions.showScannerDetail(radio);
        } else {
          // Fallback: construct a minimal scanner object from available data
          ctx.actions.showScannerDetail({ source: sn.id, name: sn.label.replace(/^\[\w+\]\s*/, "") });
        }
      };
    }

    // ── Device nodes + labels (right column) ───────────────────────────────────
    for (let di = 0; di < deviceNodes.length; di++) {
      const d = deviceNodes[di];
      const rc = rssiClass(d.rssi);
      s += `<g data-vd="${di}" class="bt-viz-click" style="cursor:pointer">`;
      s += `<rect x="${d.x - 8}" y="${d.y - 9}" width="${w - padX - d.x + 8}" height="18" fill="rgba(0,0,0,0)" pointer-events="all"/>`;
      s += `<circle cx="${d.x}" cy="${d.y}" r="5" class="bt-viz-node device ${rc}" pointer-events="all"/>`;
      s += `<text x="${d.x + 10}" y="${d.y}" class="bt-viz-label" font-size="11" text-anchor="start" dominant-baseline="middle" pointer-events="all">${_escSvg(_vizFit(d.label, dMax))}</text>`;
      s += `</g>`;
      _deviceClicks[di] = () => {
        const obj = objIndex.get(d.id.toUpperCase());
        if (obj) {
          ctx.actions.showObjectDetail(obj);
        } else {
          const ad = ads.find(a => String(a.address || "") === d.id || String(a.name || "") === d.id);
          if (ad) {
            ctx.actions.showObjectDetail({
              address: ad.address || d.id,
              name: ad.name || ad.address || d.id,
              kind: "ble",
              room: ad.area_name || "",
              rssi: ad.rssi,
              source: ad.source || "",
            });
          }
        }
      };
    }

    // Column titles at the top of the SVG
    s += `<text x="${sx - S_GAP}" y="${pad}" class="bt-viz-title" text-anchor="end" dominant-baseline="middle">${_escSvg(t("Scanners"))}</text>`;
    s += `<text x="${dx + D_GAP}" y="${pad}" class="bt-viz-title" text-anchor="start" dominant-baseline="middle">${_escSvg(t("Devices"))}</text>`;

    return s + `</svg>`;
  };

  const svgWrap = document.createElement("div");
  const paint = () => {
    svgWrap.innerHTML = draw(_vizW);

    // ── Click handlers: use requestAnimationFrame to attach AFTER DOM render ────
    // All previous attempts to attach clicks during render failed because SVG
    // elements parsed via innerHTML may not be fully queryable until the next
    // frame. We schedule attachment to run after the browser has processed the DOM.
    requestAnimationFrame(() => {
      try {
        // Try querySelectorAll first (works in most browsers)
        const gEls = svgWrap.querySelectorAll("g[data-vs], g[data-vd]");
        if (gEls.length > 0) {
          gEls.forEach(g => {
            const vs = g.getAttribute("data-vs");
            const vd = g.getAttribute("data-vd");
            if (vs != null) {
              const idx = parseInt(vs, 10);
              if (_scannerClicks[idx]) g.addEventListener("click", (e) => { e.stopPropagation(); _scannerClicks[idx](); });
            }
            if (vd != null) {
              const idx = parseInt(vd, 10);
              if (_deviceClicks[idx]) g.addEventListener("click", (e) => { e.stopPropagation(); _deviceClicks[idx](); });
            }
          });
        } else {
          // Fallback: walk ALL elements manually
          const all = svgWrap.getElementsByTagName("*");
          for (let i = 0; i < all.length; i++) {
            const el = all[i];
            let vs = null, vd = null;
            try { vs = el.getAttribute("data-vs"); } catch(_){}
            try { vd = el.getAttribute("data-vd"); } catch(_){}
            if (vs != null && vs !== "") {
              const idx = parseInt(String(vs), 10);
              if (!isNaN(idx) && _scannerClicks[idx]) {
                el.addEventListener("click", (e) => { e.stopPropagation(); _scannerClicks[idx](); });
              }
            }
            if (vd != null && vd !== "") {
              const idx = parseInt(String(vd), 10);
              if (!isNaN(idx) && _deviceClicks[idx]) {
                el.addEventListener("click", (e) => { e.stopPropagation(); _deviceClicks[idx](); });
              }
            }
          }
        }
      } catch(err) { console.warn("PadSpan: BT viz click attach failed", err); }
    });
  };
  paint();
  // Drawn again when the page turns out to be a different width (or font) from
  // the last one: the first time the view opens, and when the window changes
  // size. The height does not depend on the width, so this settles at once.
  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(() => {
      if (!svgWrap.isConnected) { ro.disconnect(); return; }
      const cw = Math.round(svgWrap.clientWidth);
      const font = getComputedStyle(svgWrap).fontFamily || _vizFont;
      if (!cw || (cw === _vizW && font === _vizFont)) return;
      _vizW = cw;
      _vizFont = font;
      paint();
    });
    ro.observe(svgWrap);
  }

  return el("div", { class: "bt-panel" }, [
    el("div", { class: "bt-panel-head" }, [
      el("div", { class: "bt-panel-title" }, t("Who hears what")),
      el("div", { class: "bt-panel-sub" },
        t("Each line is one scanner hearing one device; its colour is how strongly. Click either end for details.")),
      el("span", { class: "bt-chip quiet" }, `${scannerNodes.length} \u00d7 ${deviceNodes.length}`),
    ]),
    svgWrap,
    el("div", { class: "muted", style: "margin-top:10px;font-size:12px" },
      t("Narrow it with the scanner and search filters above.")),
  ]);
}

// ── ESPHome Config Library ─────────────────────────────────────────────────────
// Static array of optimized ESPHome YAML configurations for each ESP32 variant.
// Each entry has: full standalone YAML, a "minimal" snippet for adding to existing
// configs, chip/connection metadata, and human-readable notes.
// Ordered by recommendation: S3 Ethernet (best) → C6 WiFi → S3 WiFi → Minimal → C3 (budget, with an external antenna),
// then the key reader for iPhones (irk-capture), which is not a scanner.

const ESPHOME_CONFIGS = [
  {
    id: "s3_ethernet",
    chip: "ESP32-S3",
    connection: "Ethernet",
    get badge() { return t("Maximum performance"); },
    badgeColor: "#06b6d4",
    get description() { return t("Dual-core S3 with wired Ethernet. No WiFi means the radio is 100% available for BLE. Highest possible scan duty at 93.75%. Best for dedicated scanner deployments."); },
    get notes() {
      return [
        t("Scan duty 93.75% (300 ms window / 320 ms interval) — the maximum"),
        t("No WiFi contention — the BLE radio has the full RF budget"),
        t("Ethernet: rock-solid connection, no WiFi dropouts"),
        t("Adjust the ethernet: section for your board (W5500, LAN8720, etc.)"),
      ];
    },
    yaml: `# PadSpan — ESP32-S3 Ethernet Scanner (maximum performance)
# Scan duty 93.75%. No WiFi = BLE radio has full RF budget.
# Adjust ethernet platform/pins for your board (W5500 SPI shown below).

esphome:
  name: padspan-s3-eth
  friendly_name: "PadSpan S3 Ethernet"

esp32:
  board: esp32-s3-devkitc-1
  framework:
    type: esp-idf

# ── Ethernet (W5500 SPI example — adjust pins for your board) ──────
ethernet:
  type: W5500
  clk_pin: GPIO12
  mosi_pin: GPIO11
  miso_pin: GPIO13
  cs_pin: GPIO10
  interrupt_pin: GPIO14
  reset_pin: GPIO15

api:
  encryption:
    key: !secret api_key

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 300ms                 # 93.75% duty — maximum scan coverage
    active: false
    continuous: true

bluetooth_proxy:
  active: false

# ── Diagnostic sensors ──────────────────────────────────────────────
sensor:
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: ethernet_info
    ip_address:
      name: "IP Address"`,
    minimal: `# ── Add to your existing ESP32-S3 Ethernet ESPHome config ──────────
# Paste these sections into your YAML. If you already have sensor:
# or text_sensor: sections, merge the entries under the existing key.

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 300ms                 # 93.75% — max duty (no WiFi contention)
    active: false
    continuous: true

bluetooth_proxy:
  active: false

sensor:
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: ethernet_info
    ip_address:
      name: "IP Address"`,
  },
  {
    id: "c6_wifi",
    chip: "ESP32-C6",
    connection: "WiFi 6",
    badge: "BLE 5.3 + Wi-Fi 6",
    badgeColor: "#8b5cf6",
    get description() { return t("Single-core RISC-V with BLE 5.3 and Wi-Fi 6 (802.11ax). Better coexistence than C3 but still single-core — same scan duty limits apply."); },
    get notes() {
      return [
        t("Scan duty ~31% (100 ms window / 320 ms interval)"),
        t("Wi-Fi 6 improves coexistence vs C3, but single-core still limits duty"),
        t("BLE 5.3 hardware — ESPHome does not yet expose Coded PHY scanning"),
      ];
    },
    yaml: `# PadSpan — ESP32-C6 WiFi 6 Scanner (optimised)
# Scan duty ~31%. Wi-Fi 6 + BLE 5.3 hardware, single-core RISC-V.

esphome:
  name: padspan-c6-wifi
  friendly_name: "PadSpan C6 WiFi"

esp32:
  board: esp32-c6-devkitc-1
  framework:
    type: esp-idf

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  power_save_mode: LIGHT
  output_power: 20dB
  fast_connect: true

api:
  encryption:
    key: !secret api_key
  on_client_connected:
    - esp32_ble_tracker.start_scan:
        continuous: true
  on_client_disconnected:
    - esp32_ble_tracker.stop_scan:

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms                 # ~31% duty — single-core safe
    active: false

bluetooth_proxy:
  active: false

# ── Diagnostic sensors ──────────────────────────────────────────────
sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"
    bssid:
      name: "WiFi BSSID"
    mac_address:
      name: "MAC Address"`,
    minimal: `# ── Add to your existing ESP32-C6 ESPHome config ──────────────────
# Paste these sections. Single-core: add the on_client_connected
# block under your existing api: key to gate BLE on API connection.
# If you already have sensor:/text_sensor: sections, merge entries.

# Add under your existing api: section:
#  on_client_connected:
#    - esp32_ble_tracker.start_scan:
#        continuous: true
#  on_client_disconnected:
#    - esp32_ble_tracker.stop_scan:

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms                 # ~31% duty — single-core safe
    active: false

bluetooth_proxy:
  active: false

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"
    bssid:
      name: "WiFi BSSID"
    mac_address:
      name: "MAC Address"`,
  },
  {
    id: "s3_wifi",
    chip: "ESP32-S3",
    connection: "WiFi",
    get badge() { return t("Dual-core — best WiFi"); },
    badgeColor: "#10b981",
    get description() { return t("Dual-core Xtensa with PSRAM. BLE runs on core 1 while WiFi runs on core 0, so continuous scanning is safe. Best general-purpose WiFi scanner."); },
    get notes() {
      return [
        t("Scan duty ~31% (100 ms window / 320 ms interval) — WiFi still needs airtime"),
        t("Dual-core: BLE and WiFi run on separate cores — no watchdog risk"),
        t("continuous: true is safe on S3 (not on C3/C6)"),
        t("PSRAM available — handles large advertisement caches"),
      ];
    },
    yaml: `# PadSpan — ESP32-S3 WiFi Scanner (optimised)
# Dual-core: BLE on core 1, WiFi on core 0. Best WiFi scanner.

esphome:
  name: padspan-s3-wifi
  friendly_name: "PadSpan S3 WiFi"

esp32:
  board: esp32-s3-devkitc-1
  framework:
    type: esp-idf

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  power_save_mode: LIGHT
  output_power: 20dB
  fast_connect: true

api:
  encryption:
    key: !secret api_key

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms                 # ~31% — WiFi still needs airtime
    active: false
    continuous: true              # safe on dual-core S3

bluetooth_proxy:
  active: false

# ── Diagnostic sensors ──────────────────────────────────────────────
sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"
    bssid:
      name: "WiFi BSSID"
    mac_address:
      name: "MAC Address"`,
    minimal: `# ── Add to your existing ESP32-S3 WiFi ESPHome config ─────────────
# Paste these sections into your YAML. If you already have sensor:
# or text_sensor: sections, merge the entries under the existing key.

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms                 # ~31% — WiFi still needs airtime
    active: false
    continuous: true              # safe on dual-core S3

bluetooth_proxy:
  active: false

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"
    bssid:
      name: "WiFi BSSID"
    mac_address:
      name: "MAC Address"`,
  },
  {
    id: "passive_minimal",
    get chip() { return t("Any ESP32"); },
    connection: "WiFi",
    get badge() { return t("Minimal / passive"); },
    badgeColor: "#94a3b8",
    get description() { return t("A stripped-down passive-only scanner that works on any ESP32 variant. Good starting point if you are unsure which board you have."); },
    get notes() {
      return [
        t("Works on C3, C6, S3, and original ESP32"),
        t("Passive scanning only — less accurate name resolution but lower power"),
        t("Conservative 31% duty cycle — safe for any chip"),
      ];
    },
    yaml: `# PadSpan — Minimal Passive Scanner (any ESP32)
# Conservative settings that work on every ESP32 variant.

esphome:
  name: padspan-scanner
  friendly_name: "PadSpan Scanner"

esp32:
  board: esp32dev                 # change to your board
  framework:
    type: esp-idf

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  power_save_mode: LIGHT
  fast_connect: true

api:
  encryption:
    key: !secret api_key

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms
    active: false
    continuous: true

bluetooth_proxy:
  active: false

# ── Diagnostic sensors ──────────────────────────────────────────────
sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"`,
    minimal: `# ── Add to any existing ESP32 ESPHome config ─────────────────────
# Paste these sections into your YAML. Works on any ESP32 variant.
# If you already have sensor:/text_sensor: sections, merge entries.

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms
    active: false
    continuous: true

bluetooth_proxy:
  active: false

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"`,
  },
  {
    id: "c3_wifi",
    chip: "ESP32-C3",
    connection: "WiFi",
    get badge() { return t("Budget — with an external antenna"); },
    badgeColor: "#f59e0b",
    get description() { return t("Single-core RISC-V. BLE and WiFi share the same core and radio, so scan duty is lower than on an S3. With a full-size external antenna it still did room-level tracking well in testing (the third of the three boards that worked, see Training). The cheapest good choice; an S3 or C6 is better where you can."); },
    get notes() {
      return [
        t("Scan duty ~31% nominal, but WiFi interruptions drop real duty to ~20-25%"),
        t("Single-core — BLE scanning blocks WiFi, causing missed advertisements"),
        t("Watchdog reset risk under heavy WiFi traffic — requires API-gated workaround"),
        t("Put C3 boards in low-priority rooms (hallways, garage) where missed readings matter less"),
      ];
    },
    yaml: `# PadSpan — ESP32-C3 WiFi Scanner
# NOT RECOMMENDED for new purchases. Use S3 or C6 instead.
# Single-core: BLE and WiFi compete for the same core and radio.
# This config gates scanning on API connection to prevent watchdog resets.

esphome:
  name: padspan-c3-wifi
  friendly_name: "PadSpan C3 WiFi"

esp32:
  board: esp32-c3-devkitm-1
  framework:
    type: esp-idf

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  power_save_mode: LIGHT
  output_power: 20dB
  fast_connect: true

api:
  encryption:
    key: !secret api_key
  on_client_connected:
    - esp32_ble_tracker.start_scan:
        continuous: true
  on_client_disconnected:
    - esp32_ble_tracker.stop_scan:

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms                 # ~31% duty — safe for single-core WiFi
    active: false

bluetooth_proxy:
  active: false

# ── Diagnostic sensors (PadSpan reads these automatically) ──────────
sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"
    bssid:
      name: "WiFi BSSID"
    mac_address:
      name: "MAC Address"`,
    minimal: `# ── Add to your existing ESP32-C3 ESPHome config ─────────────────
# Paste these sections. Single-core: add the on_client_connected
# block under your existing api: key to gate BLE on API connection.
# If you already have sensor:/text_sensor: sections, merge entries.

# Add under your existing api: section:
#  on_client_connected:
#    - esp32_ble_tracker.start_scan:
#        continuous: true
#  on_client_disconnected:
#    - esp32_ble_tracker.stop_scan:

esp32_ble_tracker:
  scan_parameters:
    interval: 320ms
    window: 100ms                 # ~31% duty — single-core safe
    active: false

bluetooth_proxy:
  active: false

sensor:
  - platform: wifi_signal
    name: "WiFi Signal"
    update_interval: 30s
  - platform: internal_temperature
    name: "CPU Temperature"
    update_interval: 60s
  - platform: uptime
    name: "Uptime"
    update_interval: 60s

text_sensor:
  - platform: wifi_info
    ip_address:
      name: "IP Address"
    ssid:
      name: "WiFi SSID"
    bssid:
      name: "WiFi BSSID"
    mac_address:
      name: "MAC Address"`,
  },
  // The key reader (2026-12-13): not a scanner. An iPhone or Apple Watch hands
  // over its key once, when it pairs with an ESP32 running Derek Seaman's
  // irk-capture (MIT licence). Pinned to a release, as the package and the
  // component it pulls must match (its README: both refs together).
  {
    id: "irk_capture",
    get chip() { return t("Any ESP32"); },
    get connection() { return t("Key reader for iPhones"); },
    get badge() { return t("Not a scanner"); },
    badgeColor: "#c4b5fd",
    get description() { return t("Turns a spare ESP32 into the key reader an iPhone or Apple Watch pairs with once, so PadSpan can follow it through its rotating addresses. Built on irk-capture by Derek Seaman (MIT licence), pinned to its v1.8.2 release."); },
    get notes() {
      return [
        t("It can't be a Bluetooth proxy at the same time: use a spare board, or flash one for a while and flash its proxy config back afterwards"),
        t("It starts as a keyboard (“Logitech K380”). Before pairing an iPhone or Apple Watch, set its BLE Profile to Heart Sensor on its page in Home Assistant; then the iPhone shows it as “IRK Capture”"),
        t("The key shows in Home Assistant as its IRK sensor. Then in PadSpan: Overview → Track Your Phone → Setup on the iPhone's row"),
        t("Needs ESPHome 2026.12 or newer and the ESP-IDF framework. Set board to yours, and fill in the secrets as in the other configs"),
      ];
    },
    link: { href: "https://github.com/DerekSeaman/irk-capture", get text() { return t("irk-capture on GitHub (Derek Seaman, MIT licence) →"); } },
    yaml: `# PadSpan — key reader for iPhones and Apple Watches (not a scanner)
# Built on irk-capture by Derek Seaman, MIT licence:
#   https://github.com/DerekSeaman/irk-capture
# Pinned to v1.8.2: the package and the component it pulls must match,
# so change both v1.8.2 lines together. Needs ESPHome 2026.12 or newer.
# It can't be a Bluetooth proxy at the same time. It starts as a keyboard
# ("Logitech K380"): before pairing an iPhone or Apple Watch, set its
# BLE Profile to Heart Sensor in Home Assistant; then it shows up as
# "IRK Capture".

esphome:
  name: padspan-key-reader
  friendly_name: "PadSpan Key Reader"
  min_version: 2026.12.0

esp32:
  board: esp32dev               # or esp32-c3-devkitm-1, esp32-s3-devkitc-1, esp32-c6-devkitc-1
  framework:
    type: esp-idf

api:
  encryption:
    key: !secret api_key

ota:
  - platform: esphome
    password: !secret ota_password

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
  ap:
    ssid: "PadSpan Key Reader"
    password: !secret ap_password

captive_portal:

# No esp32_ble_tracker:, bluetooth_proxy: or esp32_improv: here:
# irk_capture runs Bluetooth itself.
packages:
  device:
    url: https://github.com/DerekSeaman/irk-capture
    ref: v1.8.2
    file: ESPHome Devices/irk-capture-base.yaml

substitutions:
  irk_component_ref: v1.8.2`,
  },
];

// ── IRK Manager Panel ────────────────────────────────────────────────────────
// Comprehensive control panel for Private BLE (IRK) device management.
// Provides: device table, add/validate/auto-detect, unresolved RPAs, companion
// app status, and diagnostics.

function renderIrkPanel(ctx, snap) {
  const { el, esc } = ctx.helpers;
  const wrap = el("div", { style: "margin-top:12px" });

  // ── Lazy-load status on first render ──
  if (!ctx.state._irkPanelStatus && !ctx.state._irkPanelLoading) {
    ctx.state._irkPanelLoading = true;
    ctx.actions.wsCall("padspan_ha/private_ble_status").then(res => {
      ctx.state._irkPanelStatus = res || {};
      ctx.state._irkPanelLoading = false;
      ctx.actions.renderRooms();
    }).catch((e) => {
      console.warn("[IRK Manager] Failed to load status:", e);
      ctx.state._irkPanelStatus = { _error: String(e) };
      ctx.state._irkPanelLoading = false;
      ctx.actions.renderRooms();
    });
  }

  if (ctx.state._irkPanelLoading) {
    wrap.appendChild(el("div", { class: "muted", style: "padding:20px" }, t("Loading IRK status\u2026")));
    return wrap;
  }

  const st = ctx.state._irkPanelStatus || {};
  const devices = st.devices || [];
  const rpaCount = st.rpa_count || 0;
  const totalBle = st.total_ble_addresses || 0;
  const mobileApps = st.mobile_apps || [];
  const hasIntegration = st.has_private_ble_integration;

  // ── The five numbers, in the view's own stat component ──
  // Tone carries the meaning: unresolved RPAs are amber only while there ARE
  // any, and a zero greys itself out rather than shouting.
  const kpiRow = el("div", { class: "bt-kpis", style: "margin-bottom:14px" });
  const kpi = (num, label, tone) => el("div", {
    class: "bt-stat" + (tone ? " tone-" + tone : "") + (!Number(num) ? " zero" : ""),
  }, [
    el("div", { class: "bt-stat-num" }, String(num)),
    el("div", { class: "bt-stat-lbl" }, label),
  ]);
  const _resolverSummary = (snap?.objects?.summary?.resolver) || {};
  const _actualResolved = _resolverSummary.resolved || 0;
  const _unresolved = Math.max(0, rpaCount - _actualResolved);
  kpiRow.appendChild(kpi(devices.length, t("IRKs registered"), devices.length ? "good" : "ok"));
  kpiRow.appendChild(kpi(rpaCount, t("Rotating MACs"), rpaCount ? "info" : ""));
  kpiRow.appendChild(kpi(_actualResolved, t("Resolved"), _actualResolved ? "good" : "ok"));
  kpiRow.appendChild(kpi(_unresolved, t("Unresolved RPAs"), _unresolved ? "ok" : ""));
  kpiRow.appendChild(kpi(totalBle, t("Total BLE MACs")));
  wrap.appendChild(kpiRow);

  // ── Integration status ──
  const intCard = el("div", { class: "bt-notice " + (hasIntegration ? "good" : "ok") }, [
    el("span", { class: "bt-notice-mark" }, ""),
    el("div", { class: "bt-notice-body" }, [
      el("div", { class: "bt-notice-title" }, hasIntegration
        ? t("Private BLE Device entries in Home Assistant")
        : t("No Private BLE Device entries in Home Assistant")),
      mobileApps.length
        ? el("div", { class: "bt-notice-sub" }, t("Companion apps: {list}", { list: mobileApps.join(", ") }))
        : null,
    ].filter(Boolean)),
  ]);
  wrap.appendChild(intCard);

  // ── Registered Devices Table ──
  const devCard = el("div", { class: "bt-panel", style: "margin-bottom:12px" });
  devCard.appendChild(el("div", { class: "bt-panel-head" }, [
    el("div", { class: "bt-panel-title" }, t("Registered IRK devices")),
    el("div", { class: "bt-panel-sub" }, t("Each key here lets PadSpan follow one device through its rotating addresses.")),
    el("span", { class: "bt-chip quiet" }, String(devices.length)),
  ]));

  if (devices.length) {
    // Where a key came from is a category, so it wears a chip in the tone of
    // that category — the five hand-picked hexes were the same five ideas.
    const srcTone = { padspan: "violet", private_ble_device: "good", mobile_app: "info",
                      bluetooth_bond: "ok" };
    const tbl = el("table", { class: "table" });
    const thead = el("tr", {});
    for (const h of [t("Name"), t("Source"), t("Canonical ID"), ""]) thead.appendChild(el("th", {}, h));
    tbl.appendChild(el("thead", {}, thead));
    const tb = el("tbody");

    for (const d of devices) {
      const tr = el("tr", {});
      tr.appendChild(el("td", { style: "font-weight:700" }, d.name || t("Unknown")));
      tr.appendChild(el("td", {}, chip(el, d.source || "unknown", srcTone[d.source] || "quiet")));
      tr.appendChild(el("td", { class: "bt-adv-sub", style: "white-space:normal;word-break:break-all" }, d.canonical_id || ""));

      // Delete button — different behavior based on source
      const tdAct = el("td", { style: "white-space:nowrap;text-align:right" });
      if (d.source === "padspan") {
        const rmBtn = el("button", { class: "btn tiny bt-btn-danger" }, t("Remove"));
        rmBtn.addEventListener("click", async () => {
          if (!confirm(t("Remove IRK for \"{name}\"?", { name: d.name }))) return;
          const hex = (d.canonical_id || "").replace("irk:", "");
          try {
            await ctx.actions.wsCall("padspan_ha/irk_remove", { irk_hex: hex });
            ctx.state._irkPanelStatus = null;
            ctx.actions.renderRooms();
          } catch(e) { ctx.toast(t("Remove failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
        });
        tdAct.appendChild(rmBtn);
      } else if (d.source === "private_ble_device" && d.entry_id) {
        const rmBtn = el("button", { class: "btn tiny bt-btn-danger" }, t("Delete"));
        rmBtn.addEventListener("click", async () => {
          if (!confirm(t("Delete \"{name}\" from Home Assistant? This removes the Private BLE Device integration entry itself — the device disappears from HA, not just from PadSpan.", { name: d.name }))) return;
          if (!confirm(t("Are you sure? \"{name}\" will be deleted from Home Assistant. You would need its IRK to re-add it.", { name: d.name }))) return;
          try {
            await ctx.actions.wsCall("padspan_ha/private_ble_delete_irk", { entry_id: d.entry_id });
            ctx.state._irkPanelStatus = null;
            ctx.actions.renderRooms();
          } catch(e) { ctx.toast(t("Delete failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
        });
        tdAct.appendChild(rmBtn);
      } else {
        tdAct.appendChild(el("span", { class: "bt-mini-lbl" }, d.source === "bluetooth_bond" ? t("System") : t("HA-managed")));
      }
      tr.appendChild(tdAct);
      tb.appendChild(tr);
    }
    tbl.appendChild(tb);
    devCard.appendChild(tbl);
  } else {
    devCard.appendChild(emptyState(el, "\u25CC", t("No IRKs registered"),
      t("Without one, a phone that rotates its address looks like a new device every fifteen minutes. Add a key below.")));
  }
  wrap.appendChild(devCard);

  // ── Add IRK Form ──
  const addCard = el("div", { class: "bt-panel", style: "margin-bottom:12px" });
  addCard.appendChild(el("div", { class: "bt-panel-head" }, [
    el("div", { class: "bt-panel-title" }, t("Add an IRK")),
    el("div", { class: "bt-panel-sub" },
      t("Paste the key of an iPhone or Apple Watch — hex, base64, colon-separated or irk:-prefixed all work. PadSpan checks it against live traffic before saving it. Android phones need no key.")),
  ]));
  addCard.appendChild(el("div", { class: "bt-note", style: "margin-bottom:10px" }, [
    t("Capturing an IRK from a phone or watch needs the ESPHome IRK Capture tool:") + " ",
    el("a", { href: "https://github.com/DerekSeaman/irk-capture", target: "_blank", rel: "noopener noreferrer", class: "bt-link" }, "github.com/DerekSeaman/irk-capture"),
  ]));

  const nameInp = el("input", {
    class: "input", type: "text", placeholder: t("Device name \u2014 e.g. Alice's Pixel"),
    style: "width:100%;box-sizing:border-box",
  });
  // Whose it is: the key goes to that person's things, as the phone wizard's does (iphone_irk.js linkKey).
  const personSel = personPicker(ctx, "", { "data-irk-add": "person", style: "margin-top:6px" });
  const irkInp = el("input", {
    class: "input", type: "text", placeholder: t("IRK (hex, base64 or colon-separated)"),
    style: "width:100%;box-sizing:border-box;margin-top:6px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace",
  });
  const addMsg = el("div", { "data-irk-add": "msg", style: "font-size:12px;margin-top:7px;min-height:16px" });
  if (ctx.state._irkAddNote) { addMsg.textContent = ctx.state._irkAddNote.text; addMsg.style.color = ctx.state._irkAddNote.bad ? "var(--bt-ok)" : "var(--bt-good)"; }

  const btnRow = el("div", { style: "display:flex;gap:8px;margin-top:10px;flex-wrap:wrap;align-items:center" });
  // "Add & Validate" was full width because .btn is; it is one action among
  // three, so it sizes like one.
  const addBtn = el("button", { class: "btn inline" }, t("Add & validate"));
  const validateBtn = el("button", { class: "btn inline" }, t("Test only"));
  const autoDetectBtn = el("button", { class: "btn inline bt-btn-info", style: "margin-left:auto" }, t("Auto-detect IRKs"));
  // The keys Auto-detect found on irk-capture ESP32s. One of them added from
  // the box as it is (not edited to another key) is saved as one, so the
  // usage report counts it with the phone wizard's.
  let captureKeys = new Set();

  // Add & validate — the backend does the validating and refuses what
  // cannot work; the flow only has to show what it said and offer the one
  // legitimate override (the phone is not here).
  addBtn.addEventListener("click", async () => {
    const irk = irkInp.value.trim();
    const name = nameInp.value.trim() || "PadSpan Device";
    const person = personSel.value || "";
    if (!irk) { addMsg.textContent = t("Paste an IRK first"); addMsg.style.color = "var(--bt-bad)"; return; }
    ctx.state._irkAddNote = null;
    addBtn.disabled = true; addBtn.textContent = t("Checking\u2026");
    await _addIrk(ctx, name, irk, addMsg, async (r) => {
      nameInp.value = ""; irkInp.value = ""; personSel.value = "";
      const why = r && r.canonical_id ? linkFailedText(await linkKey(ctx, r.canonical_id, name, person, "manager")) : "";
      if (why) { addMsg.textContent += " " + why; addMsg.style.color = "var(--bt-ok)"; }
      // The redraw below keeps it (a new Add, or another screen, clears it); a part not saved looks like one.
      ctx.state._irkAddNote = { text: addMsg.textContent, bad: !!why };
      ctx.state._irkPanelStatus = null;
      setTimeout(() => ctx.actions.renderRooms(), 500);
    }, false, captureKeys.has(irk.toLowerCase()) ? "irk_capture" : "");
    addBtn.disabled = false; addBtn.textContent = t("Add & validate");
  });

  // Test Only handler
  validateBtn.addEventListener("click", async () => {
    const irk = irkInp.value.trim();
    if (!irk) { addMsg.textContent = t("Paste an IRK first"); addMsg.style.color = "var(--bt-bad)"; return; }
    validateBtn.disabled = true; validateBtn.textContent = t("Testing…");
    addMsg.textContent = ""; addMsg.style.color = "var(--bt-dim)";
    try {
      const vRes = await ctx.actions.wsCall("padspan_ha/irk_validate", { irk_hex: irk });
      if (vRes && vRes.matched_count > 0) {
        addMsg.style.color = "var(--bt-good)";
        const fmt = vRes.matched_format ? ` (format: ${vRes.matched_format})` : "";
        addMsg.textContent = "✓ " + tn(vRes.matched_count, "Valid! Matched {n} rotating address{fmt}. Addresses: {list}", "Valid! Matched {n} rotating addresses{fmt}. Addresses: {list}", { fmt, list: (vRes.matched_addresses || []).slice(0, 5).join(", ") });
      } else if (vRes && vRes.not_an_irk) {
        addMsg.style.color = "var(--bt-bad)";
        addMsg.textContent = vRes.not_an_irk;
      } else {
        addMsg.style.color = "var(--bt-ok)";
        addMsg.textContent = t("No match found. {rpas} RPAs tested. {tries} format variants tried. Device may be off/out of range.", { rpas: vRes.rpa_count || 0, tries: vRes.candidates_tried || 0 });
      }
    } catch(e) {
      addMsg.style.color = "var(--bt-bad)";
      addMsg.textContent = e && e.message ? ctx.helpers.errorText(e) : t("Invalid IRK format");
    }
    validateBtn.disabled = false; validateBtn.textContent = t("Test Only");
  });

  // Auto-Detect handler
  autoDetectBtn.addEventListener("click", async () => {
    autoDetectBtn.disabled = true; autoDetectBtn.textContent = t("Scanning…");
    addMsg.textContent = ""; addMsg.style.color = "var(--bt-dim)";
    try {
      const res = await ctx.actions.wsCall("padspan_ha/irk_auto_detect", {});
      const found = res.found || [];
      captureKeys = new Set(found.filter(f => f.source === "irk_capture").map(f => String(f.irk_hex || "").toLowerCase()));
      if (found.length === 0) {
        addMsg.style.color = "var(--bt-ok)";
        // Both places were looked in: the irk-capture ESP32s in Home Assistant, and this Home Assistant's own bonds.
        addMsg.textContent = t("No keys found: no irk-capture ESP32 in Home Assistant holds one ({boards} looked at), and this Home Assistant has no Bluetooth bonds with one ({rpas} rotating addresses tested).",
          { boards: (res.capture_devices || []).length, rpas: res.rpa_count || 0 });
      } else {
        // Show found IRKs
        addMsg.style.color = "var(--bt-good)";
        const newOnes = found.filter(f => !f.already_registered);
        const verified = found.filter(f => f.verified);
        addMsg.textContent = tn(found.length, "Found {n} IRK: {fresh} new, {ok} verified against live RPAs.", "Found {n} IRKs: {fresh} new, {ok} verified against live RPAs.", { fresh: newOnes.length, ok: verified.length });

        // Auto-add verified new ones — silently, no confirmation prompt. Safe
        // because "verified" already means the backend matched it against a
        // live rotating address (the same bar _addIrk's own manual flow
        // requires before it will save without the explicit "unverified"
        // override); an unverified find is left for the person to add by
        // hand instead, exactly like the manual Add & Validate path.
        // A key from an irk-capture ESP32 is never saved here: its name is
        // the ESP32's, not the phone's or watch's. It goes in the box above,
        // to be named and added.
        const bonds = newOnes.filter(f => f.source !== "irk_capture");
        for (const f of bonds) {
          if (f.verified) {
            try {
              await ctx.actions.wsCall("padspan_ha/irk_add", { name: f.name || "Auto-detected", irk_hex: f.irk_hex });
            } catch(_e) {}
          }
        }
        if (bonds.some(f => f.verified)) {
          addMsg.textContent += " " + t("Verified IRKs saved automatically.");
          ctx.state._irkPanelStatus = null;
          setTimeout(() => ctx.actions.renderRooms(), 500);
        }
        const captured = newOnes.find(f => f.source === "irk_capture");
        if (captured) {
          if (!irkInp.value.trim()) irkInp.value = captured.irk_hex;
          addMsg.textContent += " " + t("The key from “{name}” is in the box above: type the name of the iPhone or watch it came from, then press {add}.", { name: captured.name, add: t("Add & validate") });
        }
      }
    } catch(e) {
      addMsg.style.color = "var(--bt-bad)";
      addMsg.textContent = e && e.message ? ctx.helpers.errorText(e) : t("Auto-detect failed");
    }
    autoDetectBtn.disabled = false; autoDetectBtn.textContent = t("Auto-Detect IRKs");
  });

  btnRow.appendChild(addBtn);
  btnRow.appendChild(validateBtn);
  btnRow.appendChild(autoDetectBtn);
  addCard.appendChild(nameInp);
  addCard.appendChild(personSel);
  addCard.appendChild(irkInp);
  addCard.appendChild(btnRow);
  addCard.appendChild(addMsg);
  wrap.appendChild(addCard);

  // ── Phone Setup Wizard ──
  // Guided setup flow for adding phones. Only shows when phone_wizard_enabled setting is on.
  const _wizSettings = ctx.state.settings || {};
  const _iphoneOn = iphoneGuideOn(_wizSettings);
  // ctx.state._iphoneSetup: an iPhone row's Setup on the Overview sent them here (iphone_irk.js openIphoneSetup).
  if (_wizSettings.phone_wizard_enabled || _iphoneOn || ctx.state._iphoneSetup) {
    const wizCard = el("div", { class: "bt-panel", style: "margin-bottom:12px", "data-focus-part": "phone_wizard" });
    wizCard.appendChild(el("div", { class: "bt-panel-head" }, [
      el("div", { class: "bt-panel-title" }, t("Track your phone")),
      el("div", { class: "bt-panel-sub" }, (t("Three ways in, depending on what you have.") + " " + phoneConsent()).trim()),
      el("span", { class: "bt-chip ok" }, t("wizard")),
    ]));

    // One shape for the three paths, so they read as alternatives rather than
    // three differently-coloured cards.
    const _path = (title, tone) => {
      const d = el("div", { style: "padding:11px 12px;background:var(--bt-inset);border:1px solid var(--bt-line);border-radius:10px;margin-bottom:8px" });
      d.appendChild(el("div", { style: `font-weight:700;font-size:13px;color:var(--bt-${tone});margin-bottom:5px` }, title));
      return d;
    };

    // Path A — IRK Capture ESP32: name and person first, iPhone or Apple
    // Watch, save, remove the pairing, a new identity before the next device
    // (iphone_irk.js renderCaptureSteps). Saved through _addIrk, so the same
    // live check as Add & validate.
    const pathA = _path(t("I have an IRK Capture ESP32"), "info");
    pathA.setAttribute("data-focus-part", "iphone_capture");     // Basic: an iPhone row's Setup shows only this (focus.js)
    renderCaptureSteps(ctx, pathA, (name, irk, msgEl, after, via, extra) => _addIrk(ctx, name, irk, msgEl, after, false, via, extra));
    wizCard.appendChild(pathA);
    if (ctx.state._iphoneSetupScroll) {
      ctx.state._iphoneSetupScroll = false;
      setTimeout(() => { if (pathA.scrollIntoView) pathA.scrollIntoView({ block: "start", behavior: "smooth" }); }, 0);
    }

    // Path B — Android
    const pathB = _path(t("I have an Android phone"), "good");
    pathB.appendChild(el("div", { class: "muted", style: "font-size:12px;line-height:1.55" },
      t("The easiest way to track an Android phone: Install the HA Companion App \u2192 Settings \u2192 Companion app \u2192 Manage sensors \u2192 BLE Transmitter \u2192 Enable.") + " " +
      t("Your phone will broadcast an iBeacon signal that PadSpan tracks automatically. No IRK needed.") + " " +
      t("In the same place, set Transmit power to High and Advertise mode to Low latency: out of the box it sends too weakly to be heard well.")));
    // Then the Overview's Track Your Phone card names and follows it, so PadSpan knows it is yours (and Setup's phone
    // step is done): opened there, already unfolded.
    const trackRow = el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px" }, [
      el("span", { class: "muted", style: "font-size:12px;line-height:1.55;flex:1 1 200px" },
        t("Then press Track beside it on the Overview's Track Your Phone card, so PadSpan knows it is yours.")),
    ]);
    const trackBtn = el("button", { class: "btn inline", "data-phone-wizard": "track-android" }, t("Track it on the Overview →"));
    trackBtn.addEventListener("click", () => { ctx.state._trackPhoneOpen = true; ctx.actions.showView("overview"); });
    trackRow.appendChild(trackBtn);
    pathB.appendChild(trackRow);
    wizCard.appendChild(pathB);

    // Path C — iPhone. With the iPhone setup path on: the IRK steps and a
    // check, and never the Android-only BLE Transmitter.
    const pathC = _path(t("I have an iPhone"), "ok");
    if (_iphoneOn) {
      renderIphonePath(ctx, pathC, mobileApps.filter(n => isApplePhone({ name: n })));
    } else {
      pathC.appendChild(el("div", { class: "muted", style: "font-size:12px;line-height:1.55;margin-bottom:6px" },
        t("For iPhone tracking you need the IRK (Identity Resolving Key). The easiest method is the IRK Capture ESP32 tool.") + " " +
        t("Alternative: if you have a Mac, extract the IRK from Keychain Access.")));
      const irkLink = el("a", {
        href: "https://github.com/DerekSeaman/irk-capture",
        target: "_blank",
        rel: "noopener noreferrer",
        class: "bt-link",
        style: "font-size:12px",
      }, "github.com/DerekSeaman/irk-capture");
      pathC.appendChild(irkLink);
    }
    wizCard.appendChild(pathC);

    wrap.appendChild(wizCard);
  }

  // ── Companion App IRK Status ──
  if (mobileApps.length || devices.some(d => d.source === "mobile_app")) {
    const compCard = el("div", { class: "bt-panel", style: "margin-bottom:12px" });
    compCard.appendChild(el("div", { class: "bt-panel-head" }, [
      el("div", { class: "bt-panel-title" }, t("Companion apps")),
    ]));

    const appDevices = devices.filter(d => d.source === "mobile_app");
    if (appDevices.length) {
      compCard.appendChild(el("div", { class: "bt-note good" },
        tn(appDevices.length, "{n} companion app with an IRK: {list}", "{n} companion apps with an IRK: {list}", { list: appDevices.map(d => d.name).join(", ") })));
    }
    const appsWithoutIrk = mobileApps.filter(name => !appDevices.some(d => d.name === name));
    if (appsWithoutIrk.length) {
      compCard.appendChild(el("div", { class: "bt-note ok" },
        tn(appsWithoutIrk.length, "{n} companion app without one: {list}", "{n} companion apps without one: {list}", { list: appsWithoutIrk.join(", ") })));
      compCard.appendChild(el("div", { class: "muted", style: "font-size:12px;line-height:1.6;margin-top:8px" },
        t("Android phones don't need one: the Companion app's BLE Transmitter sends a fixed ID instead (track the phone from Overview → Track Your Phone). The iPhone app doesn't show its key: get it once from a Mac or an irk-capture ESP32.")));
    }
    wrap.appendChild(compCard);
  }

  // ── Troubleshooting Card ──
  const troubleCard = el("div", { class: "bt-panel", style: "margin-bottom:12px" });
  troubleCard.appendChild(el("div", { class: "bt-panel-head" }, [
    el("div", { class: "bt-panel-title" }, t("How this install is doing")),
  ]));
  const issues = [];
  if (devices.length === 0 && rpaCount > 0) {
    issues.push({ tone: "ok", text: t("{n} rotating addresses are being heard and no IRK is registered. Those are phones and watches, and without their key they cannot be told apart.", { n: rpaCount }) });
  }
  if (!hasIntegration) {
    issues.push({ tone: "", text: t("Home Assistant has no Private BLE Device entries. PadSpan resolves the keys it holds on its own; a Private BLE Device entry adds a Home Assistant device you can automate on.") });
  }
  if (devices.length > 0 && rpaCount === 0) {
    issues.push({ tone: "ok", text: t("IRKs are registered but nothing rotating is being heard. Check that the scanners are online and the devices are in range.") });
  }
  if (issues.length === 0) {
    issues.push({ tone: "good", text: t("Everything is working: the keys are loaded and rotating addresses are resolving.") });
  }
  const issueList = el("div", { class: "bt-notes" });
  for (const iss of issues) {
    issueList.appendChild(el("div", { class: "bt-note" + (iss.tone ? " " + iss.tone : "") }, iss.text));
  }
  troubleCard.appendChild(issueList);

  // Quick reference
  troubleCard.appendChild(el("div", { style: "margin-top:12px;padding-top:9px;border-top:1px solid var(--bt-line)" }, [
    el("div", { class: "bt-kv-title", style: "margin-top:0;border:none;padding:0" }, t("Where to find an IRK")),
    el("dl", { class: "bt-kv" }, [
      el("dt", {}, t("Android")),
      el("dd", {}, t("None needed: the Companion app's BLE Transmitter (Overview \u2192 Track Your Phone)")),
      el("dt", {}, t("iPhone / iPad")),
      el("dd", {}, t("On a Mac: sudo defaults read /private/var/root/Library/Preferences/com.apple.bluetoothd.plist")),
      el("dt", {}, t("Linux bonds")),
      el("dd", {}, t("Found for you by Auto-detect, above")),
      el("dt", {}, t("Anything else")),
      el("dd", {}, t("Pair it with an ESP32 running irk-capture; the key shows in Home Assistant as that ESP32's IRK sensor")),
    ]),
  ]));
  wrap.appendChild(troubleCard);

  // ── Refresh button ──
  const refreshBtn = el("button", { class: "btn inline", style: "margin-bottom:12px" }, t("Refresh status"));
  refreshBtn.addEventListener("click", () => {
    ctx.state._irkPanelStatus = null;
    ctx.state._irkPanelLoading = false;
    ctx.actions.renderRooms();
  });
  wrap.appendChild(refreshBtn);

  return wrap;
}


// ── ESPHome Configs Sub-Tab ──────────────────────────────────────────────────
// Renders the full ESPHome config library: intro card, hardware recommendations
// (with auto-expiry dates), chip comparison table, per-config cards with
// expandable YAML (full and minimal variants), and a tips card.
// The entire DOM is cached because this tab has no dynamic data.
function renderEsphomeConfigs(ctx) {
  // Cache the entire config library DOM — it's 100% static content.
  // Without this, the 5s poll cycle rebuilds the DOM and flickers expanded YAML.
  if (ctx.state._esphomeConfigsDom) return ctx.state._esphomeConfigsDom;

  const { el } = ctx.helpers;

  // Floating copy-to-clipboard icon for code blocks.
  // Placed top-right of the code container. Shows a checkmark for 1.5s after successful copy.
  function _makeCodeCopyIcon(text) {
    const btn = document.createElement("button");
    btn.title = t("Copy to clipboard");
    btn.style.cssText = "position:absolute;top:8px;right:8px;background:rgba(255,255,255,.055);border:1px solid rgba(120,190,155,.28);border-radius:8px;padding:5px 6px;cursor:pointer;opacity:0.55;transition:opacity .15s ease,border-color .15s ease;display:flex;align-items:center;justify-content:center;z-index:1";
    btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="rgba(226,240,232,.6)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
    btn.addEventListener("mouseenter", () => { btn.style.opacity = "1"; });
    btn.addEventListener("mouseleave", () => { if (btn.dataset.copied !== "1") btn.style.opacity = "0.55"; });
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      navigator.clipboard.writeText(text).then(() => {
        btn.dataset.copied = "1";
        btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#8ee5b4" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
        btn.style.opacity = "1";
        btn.style.borderColor = "rgba(82,183,136,.75)";
        setTimeout(() => {
          btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="rgba(226,240,232,.6)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
          btn.style.opacity = "0.55";
          btn.style.borderColor = "rgba(120,190,155,.28)";
          delete btn.dataset.copied;
        }, 1500);
      }).catch(() => {});
    });
    return btn;
  }

  // Intro card
  const intro = el("div", { class: "bt-panel" }, [
    el("div", { class: "bt-panel-head" }, [
      el("div", { class: "bt-panel-title" }, t("ESPHome config library")),
    ]),
    el("div", { class: "muted", style: "line-height:1.6;font-size:12px" },
      t("Optimised ESPHome YAML for every ESP32 variant PadSpan supports. Each config includes the diagnostic sensors PadSpan reads automatically (IP address, WiFi signal, SSID, temperature, uptime). Copy the YAML into your ESPHome device configuration, adjust wifi/api secrets, and flash.")
    ),
    el("div", { style: "margin-top:10px;display:flex;gap:12px;flex-wrap:wrap" }, [
      el("div", { style: "flex:1;min-width:200px;background:var(--bt-inset);border:1px solid var(--bt-line);border-radius:10px;padding:11px 13px" }, [
        el("div", { class: "bt-kv-title", style: "margin:0 0 5px;border:none;padding:0" }, t("Scan parameters")),
        el("div", { class: "muted", style: "font-size:11px;line-height:1.5" },
          t("interval and window must be multiples of 0.625 ms (one BLE time slot). 320 ms interval is the standard. WiFi scanners: window = 100 ms (31% duty). Ethernet scanners: window = 300 ms (93.75% duty).")
        ),
      ]),
      el("div", { style: "flex:1;min-width:200px;background:var(--bt-inset);border:1px solid var(--bt-line);border-radius:10px;padding:11px 13px" }, [
        el("div", { class: "bt-kv-title", style: "margin:0 0 5px;border:none;padding:0" }, t("Why passive scanning")),
        el("div", { class: "muted", style: "font-size:11px;line-height:1.5" },
          t("active: false means the scanner only listens — it never sends scan requests. This reduces RF contention, saves power, and is all PadSpan needs for RSSI-based presence. Active scanning is only needed if you want to connect to BLE devices.")
        ),
      ]),
    ]),
  ]);

  // ── External antenna recommendation card ───────────────────────────────────
  // Auto-expires September 10, 2026 — hardware recommendations go stale.
  const _antExpiry = new Date("2026-09-10T00:00:00Z").getTime();
  const antennaCard = Date.now() < _antExpiry ? el("div", { class: "bt-panel", style: "border-color:rgba(251,191,36,.34);background:rgba(251,191,36,.045)" }, [
    el("div", { style: "display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap" }, [
      el("div", {}, [
        el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:4px" }, [
          el("span", { style: "font-weight:800;font-size:15px;color:var(--bt-ok)" }, "An external antenna is the biggest single upgrade"),
          el("span", { class: "bt-chip ok" }, "#1 upgrade"),
        ]),
        el("div", { class: "muted", style: "font-size:12px;line-height:1.7;max-width:650px" },
          "Adding an external antenna to your ESP32 scanner is the most impactful upgrade you can make. " +
          "The tiny PCB antennas on most boards have limited range and are easily blocked by enclosures. " +
          "An external antenna dramatically improves RSSI consistency, range, and positioning accuracy — " +
          "often doubling effective coverage per scanner."
        ),
      ]),
    ]),
    el("div", { class: "bt-notes" }, [
      el("div", { class: "bt-note" }, "Look for boards with an IPEX/U.FL connector (most ESP32-S3 and ESP32 boards have one)"),
      el("div", { class: "bt-note" }, "A simple 2.4 GHz antenna with IPEX connector is all you need — no soldering required"),
      el("div", { class: "bt-note ok" }, "Connector types (IPEX, U.FL) vary between boards — verify your board's connector before ordering"),
      el("div", { class: "bt-note" }, "Any 2.4 GHz antenna with the connector your board uses will do"),
    ]),
  ]) : null;

  // ── Recommended hardware card (ESP32-S3 Ethernet) ──────────────────────────
  // Auto-expires July 10, 2026. Includes a tested YAML config with show/copy buttons.
  const _recExpiry = new Date("2026-07-10T00:00:00Z").getTime();
  const recCard = Date.now() < _recExpiry ? (() => {
    const _recYaml = `esphome:
  name: ble-white3dprintedbox
  friendly_name: BLE-white3dprintedBOX
  min_version: 2025.11.0
  name_add_mac_suffix: false

esp32:
  variant: esp32s3
  framework:
    type: esp-idf

# ── Ethernet (W5500 over SPI) ──────────────────────────────
ethernet:
  type: W5500
  clk_pin: GPIO7
  mosi_pin: GPIO9
  miso_pin: GPIO8
  cs_pin: GPIO2
  interrupt_pin: GPIO10

# ── Home Assistant API ─────────────────────────────────────
api:
  encryption:
    key: "YOUR_KEY_HERE"

# ── OTA Updates ────────────────────────────────────────────
ota:
  - platform: esphome
    password: "YOUR_PASSWORD_HERE"

# ── Logging ────────────────────────────────────────────────
logger:
  level: WARN

# ── BLE Configuration ─────────────────────────────────────
esp32_ble:
  max_connections: 4

esp32_ble_tracker:
  scan_parameters:
    interval: 1100ms
    window: 1100ms
    active: true

# ── Bluetooth Proxy ───────────────────────────────────────
bluetooth_proxy:
  active: true
  connection_slots: 4

# ── Diagnostic Sensors ─────────────────────────────────────
sensor:
  - platform: uptime
    name: "Uptime"
    update_interval: 60s
    entity_category: diagnostic

  - platform: internal_temperature
    name: "ESP32 Temperature"
    update_interval: 60s
    entity_category: diagnostic

text_sensor:
  - platform: ethernet_info
    ip_address:
      name: "IP Address"
      entity_category: diagnostic

  - platform: version
    name: "ESPHome Version"
    entity_category: diagnostic

binary_sensor:
  - platform: status
    name: "Status"
    entity_category: diagnostic

# ── Control Buttons ────────────────────────────────────────
button:
  - platform: restart
    name: "Restart"
    entity_category: config

  - platform: safe_mode
    name: "Safe Mode Boot"
    entity_category: config

  - platform: factory_reset
    name: "Factory Reset"
    entity_category: config`;

    const yamlPre = document.createElement("pre");
    yamlPre.className = "pre";
    yamlPre.className = "pre tall";
    yamlPre.style.cssText = "margin-top:10px;tab-size:2;display:none";
    yamlPre.textContent = _recYaml;

    // Wrap pre in container with floating copy icon
    const _recPreWrap = document.createElement("div");
    _recPreWrap.style.cssText = "position:relative;display:none";
    const _recCopyIcon = _makeCodeCopyIcon(_recYaml);
    _recPreWrap.appendChild(yamlPre);
    _recPreWrap.appendChild(_recCopyIcon);
    yamlPre.style.display = "block"; // always visible inside wrapper
    yamlPre.style.marginTop = "0";

    const showBtn = el("button", { class: "btn tiny", style: "font-size:11px" }, "Show YAML");
    showBtn.addEventListener("click", () => {
      const show = _recPreWrap.style.display === "none";
      _recPreWrap.style.display = show ? "block" : "none";
      showBtn.textContent = show ? "Hide YAML" : "Show YAML";
    });
    const copyBtn = el("button", { class: "btn tiny", style: "font-size:11px" }, "Copy");
    copyBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(_recYaml).then(() => {
        copyBtn.textContent = "Copied!";
        setTimeout(() => { copyBtn.textContent = "Copy"; }, 1500);
      }).catch(() => {
        _recPreWrap.style.display = "block";
        showBtn.textContent = "Hide YAML";
        copyBtn.textContent = "Copy manually";
        setTimeout(() => { copyBtn.textContent = "Copy"; }, 2000);
      });
    });


    return el("div", { class: "bt-panel", style: "border-color:rgba(82,183,136,.4);background:rgba(82,183,136,.05)" }, [
      el("div", { style: "display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap" }, [
        el("div", {}, [
          el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:4px" }, [
            el("span", { style: "font-weight:800;font-size:14px;color:#8ee5b4" }, "Recommended: ESP32-S3 Ethernet board"),
            el("span", { class: "bt-chip good" }, "tested"),
          ]),
          el("div", { class: "muted", style: "font-size:12px;line-height:1.6;max-width:600px" },
            "ESP32-S3 with W5500 Ethernet in a compact 3D-printed case. Wired connection means zero WiFi contention — the BLE radio runs at full duty. " +
            "Any ESP32-S3 board with a W5500 Ethernet chip works the same way. Check its pins against the config below before flashing."
          ),
        ]),
        el("div", { style: "display:flex;gap:6px;flex-shrink:0;flex-wrap:wrap" }, [showBtn, copyBtn]),
      ]),
      el("div", { class: "bt-notes" }, [
        el("div", { class: "bt-note" }, "ESP32-S3 + W5500 Ethernet — no WiFi needed, maximum BLE scan duty"),
        el("div", { class: "bt-note" }, "Active scanning with Bluetooth Proxy enabled (4 connection slots)"),
        el("div", { class: "bt-note" }, "Replace API key and OTA password with your own values before flashing"),
      ]),
      _recPreWrap,
    ]);
  })() : null;

  // ── IRK Capture Tool card ──────────────────────────────────────────────────
  const irkCaptureCard = el("div", { class: "bt-panel", style: "border-color:rgba(196,181,253,.3);background:rgba(196,181,253,.045)" }, [
    el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:4px" }, [
      el("span", { style: "font-weight:800;font-size:14px;color:var(--bt-violet)" }, t("IRK Capture tool")),
      el("span", { class: "bt-chip violet" }, t("community project")),
    ]),
    el("div", { class: "muted", style: "font-size:12px;line-height:1.6;max-width:700px;margin-bottom:8px" },
      t("Phones and watches rotate their BLE MAC address every ~15 minutes, making them hard to track. An IRK (Identity Resolving Key) lets PadSpan see through the rotation and track each device by name. This ESPHome package captures IRKs by briefly pairing with an iPhone or Apple Watch \u2014 flash a spare ESP32, add it to Home Assistant, pair, and save the key in Bluetooth \u2192 IRK Manager.")
    ),
    el("div", { class: "bt-notes" }, [
      el("div", { class: "bt-note" }, t("For iPhones and Apple Watches. Not for Android phones: they don't keep sending this key in the background; track them with the Companion app's BLE Transmitter")),
      el("div", { class: "bt-note" }, t("Flash any spare ESP32 \u2014 only needed once per device, then reflash back to scanner duty")),
      el("div", { class: "bt-note ok" }, t("Third-party community project \u2014 not maintained by PadSpan")),
    ]),
    (() => {
      const linkBtn = document.createElement("a");
      linkBtn.href = "https://github.com/DerekSeaman/irk-capture";
      linkBtn.target = "_blank";
      linkBtn.rel = "noopener noreferrer";
      linkBtn.className = "btn tiny";
      linkBtn.style.cssText = "text-decoration:none;display:inline-flex;align-items:center;gap:4px;margin-top:10px;color:var(--bt-violet);border-color:rgba(196,181,253,.4);background:rgba(196,181,253,.1)";
      linkBtn.textContent = t("View on GitHub \u2192");
      return linkBtn;
    })(),
  ]);

  // ── Chip comparison table ──────────────────────────────────────────────────
  // Auto-expires March 10, 2028 (hardware recs go stale).
  const _chipExpiry = new Date("2028-03-10T00:00:00Z").getTime();
  const chipTable = Date.now() < _chipExpiry ? el("div", { class: "bt-panel" }, [
    el("div", { class: "bt-panel-head" }, [
      el("div", { class: "bt-panel-title" }, t("Which chip")),
      el("div", { class: "bt-panel-sub" }, t("Scan duty is what decides how much a scanner actually hears.")),
    ]),
    (() => {
      const wrap = document.createElement("div");
      wrap.style.cssText = "overflow-x:auto";
      // The shared table style; the only inline colour left is the verdict,
      // and it comes from the same three tone tokens as everything else.
      const _g = "color:var(--bt-good)", _o = "color:var(--bt-ok)",
            _b = "color:var(--bt-bad)", _v = "color:var(--bt-violet)";
      wrap.innerHTML = `<table class="table">
        <thead><tr>
          <th>${_escSvg(t("Chip"))}</th><th>${_escSvg(t("Cores"))}</th><th>BLE</th><th>WiFi</th><th>${_escSvg(t("Max scan duty"))}</th><th>${_escSvg(t("Best for"))}</th>
        </tr></thead>
        <tbody>
          <tr><td style="font-weight:700;${_g}">ESP32-S3</td><td style="${_g}">2 (Xtensa)</td><td>5.0</td><td>4 (b/g/n)</td><td style="${_g}">~31% WiFi / 93.75% Eth</td><td style="${_g};font-weight:700">${_escSvg(t("Best overall"))}</td></tr>
          <tr><td style="font-weight:700">ESP32-C6</td><td>1 (RISC-V)</td><td style="${_v}">5.3</td><td style="${_v}">6 (ax)</td><td style="${_o}">~31%</td><td>${_escSvg(t("Future-proof, Wi-Fi 6"))}</td></tr>
          <tr><td style="font-weight:700">${_escSvg(t("ESP32 (original)"))}</td><td>2 (Xtensa)</td><td>4.2</td><td>4 (b/g/n)</td><td style="${_o}">~31%</td><td>${_escSvg(t("Legacy installs"))}</td></tr>
          <tr><td style="font-weight:700;${_b}">ESP32-C3</td><td>1 (RISC-V)</td><td>5.0</td><td>4 (b/g/n)</td><td style="${_b}">~20-25%</td><td style="${_b}">${_escSvg(t("Not recommended \u2014 existing installs only"))}</td></tr>
        </tbody>
      </table>`;
      return wrap;
    })(),
  ]) : null;

  // ── Per-config expandable cards ─────────────────────────────────────────────
  // Each card has two YAML variants (full + minimal "add to existing"), only one
  // visible at a time. Copy button copies whichever is currently expanded.
  const configCards = ESPHOME_CONFIGS.map(cfg => {
    const expandedFull = ctx.state[`_cfgExpand_${cfg.id}`] || false;
    const expandedMin  = ctx.state[`_cfgMinimal_${cfg.id}`] || false;

    const toggleBtn = el("button", { class: "btn tiny", style: "font-size:11px" }, expandedFull ? t("Hide YAML") : t("Full YAML"));
    const minimalBtn = cfg.minimal
      ? el("button", { class: "btn tiny bt-btn-accent" }, expandedMin ? t("Hide Minimal") : t("Add to Existing"))
      : null;
    const copyBtn = el("button", { class: "btn tiny", style: "font-size:11px" }, t("Copy"));

    const headerRow = el("div", { style: "display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap" }, [
      el("div", {}, [
        el("div", { style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:4px" }, [
          el("span", { style: "font-weight:700;font-size:14px" }, `${cfg.chip} — ${cfg.connection}`),
          // The badge colour is data on the config, so it rides in as a
          // custom property rather than a second chip vocabulary.
          el("span", { class: "bt-chip", style: `color:${cfg.badgeColor};border-color:${cfg.badgeColor}55;background:${cfg.badgeColor}14` }, cfg.badge),
        ]),
        el("div", { class: "muted", style: "font-size:12px;line-height:1.5;max-width:600px" }, cfg.description),
      ]),
      el("div", { style: "display:flex;gap:6px;flex-shrink:0;flex-wrap:wrap" }, [minimalBtn, toggleBtn, copyBtn].filter(Boolean)),
    ]);

    const notesList = el("div", { class: "bt-notes" },
      cfg.notes.map(n => el("div", { class: "bt-note" }, n)));
    // A config built on someone else's project links to it and says whose it is.
    if (cfg.link) notesList.appendChild(el("div", { class: "bt-note" },
      el("a", { href: cfg.link.href, target: "_blank", rel: "noopener noreferrer", class: "bt-link", "data-esphome-config-link": cfg.id }, cfg.link.text)));

    const yamlPre = document.createElement("pre");
    yamlPre.className = "pre";
    yamlPre.className = "pre tall";
    yamlPre.style.cssText = "tab-size:2";
    yamlPre.textContent = cfg.yaml;

    // Wrap full YAML pre with floating copy icon
    const yamlWrap = document.createElement("div");
    yamlWrap.style.cssText = "position:relative;margin-top:10px;display:" + (expandedFull ? "block" : "none");
    yamlWrap.appendChild(yamlPre);
    yamlWrap.appendChild(_makeCodeCopyIcon(cfg.yaml));

    const minPre = document.createElement("pre");
    let minWrap = null;
    if (cfg.minimal) {
      minPre.className = "pre";
      minPre.style.cssText = "font-size:11px;max-height:500px;overflow:auto;white-space:pre;tab-size:2;border:1px solid #52b78830";
      minPre.textContent = cfg.minimal;

      // Wrap minimal pre with floating copy icon
      minWrap = document.createElement("div");
      minWrap.style.cssText = "position:relative;margin-top:10px;display:" + (expandedMin ? "block" : "none");
      minWrap.appendChild(minPre);
      minWrap.appendChild(_makeCodeCopyIcon(cfg.minimal));
    }

    // Mutual exclusion: only one YAML panel (full or minimal) can be open at a time
    toggleBtn.addEventListener("click", () => {
      const show = !ctx.state[`_cfgExpand_${cfg.id}`];
      ctx.state[`_cfgExpand_${cfg.id}`] = show;
      ctx.state[`_cfgMinimal_${cfg.id}`] = false;
      yamlWrap.style.display = show ? "block" : "none";
      if (minWrap) minWrap.style.display = "none";
      toggleBtn.textContent = show ? t("Hide YAML") : t("Full YAML");
      if (minimalBtn) minimalBtn.textContent = t("Add to Existing");
    });

    if (minimalBtn) {
      minimalBtn.addEventListener("click", () => {
        const show = !ctx.state[`_cfgMinimal_${cfg.id}`];
        ctx.state[`_cfgMinimal_${cfg.id}`] = show;
        ctx.state[`_cfgExpand_${cfg.id}`] = false;
        if (minWrap) minWrap.style.display = show ? "block" : "none";
        yamlWrap.style.display = "none";
        minimalBtn.textContent = show ? t("Hide Minimal") : t("Add to Existing");
        toggleBtn.textContent = t("Full YAML");
      });
    }

    // Copy whichever YAML variant is currently visible; falls back to selecting text
    // in the pre element if clipboard API is unavailable (e.g. insecure context).
    copyBtn.addEventListener("click", () => {
      const text = ctx.state[`_cfgMinimal_${cfg.id}`] ? cfg.minimal : cfg.yaml;
      navigator.clipboard.writeText(text).then(() => {
        copyBtn.textContent = t("Copied!");
        setTimeout(() => { copyBtn.textContent = t("Copy"); }, 1500);
      }).catch(() => {
        const target = ctx.state[`_cfgMinimal_${cfg.id}`] ? (minWrap || yamlWrap) : yamlWrap;
        target.style.display = "block";
        const pre = target.querySelector("pre");
        const range = document.createRange();
        range.selectNodeContents(pre);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        copyBtn.textContent = t("Select failed — copy manually");
        setTimeout(() => { copyBtn.textContent = t("Copy"); }, 2000);
      });
    });

    return el("div", { class: "card", style: "border:1px solid #1a2e22" }, [headerRow, notesList, minWrap, yamlWrap].filter(Boolean));
  });

  // Tips card at the bottom
  const tips = el("div", { class: "bt-panel" }, [
    el("div", { style: "font-weight:700;margin-bottom:6px" }, t("Tips for Best Results")),
    el("div", { class: "muted", style: "display:flex;flex-direction:column;gap:6px;font-size:12px;line-height:1.55" }, [
      el("div", {}, t("1. Use Ethernet S3 boards for dedicated rooms — 3x the scan coverage of WiFi scanners.")),
      el("div", {}, t("2. Place scanners at chest height (1.2 m) for best RSSI consistency with carried devices.")),
      el("div", {}, t("3. After flashing, check Bluetooth → Scanners tab — PadSpan shows IP, WiFi signal, and SSID automatically from these configs.")),
      el("div", {}, t("4. The diagnostic sensors (IP, signal, temp) appear in HA as entities and PadSpan reads them with zero extra setup.")),
      el("div", {}, t("5. For Ethernet boards: adjust the ethernet: section pins to match your specific board (W5500, LAN8720, etc).")),
      el("div", {}, t("6. All configs use active: false (passive scanning). PadSpan only needs RSSI — active scanning adds no benefit and wastes airtime.")),
    ]),
  ]);

  const result = el("div", {}, [intro, antennaCard, recCard, irkCaptureCard, chipTable, ...configCards, tips].filter(Boolean));
  ctx.state._esphomeConfigsDom = result;
  return result;
}

// ── SVG text escaping ───────────────────────────────────────────────────────
// Escape HTML entities for safe inclusion in SVG innerHTML strings.
// Required because labels may contain user-supplied text (device names, etc.).
function _escSvg(s) {
  return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
