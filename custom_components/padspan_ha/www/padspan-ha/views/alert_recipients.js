// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Who an alert tells (alert_recipients.py, 2026-12-25): the places the owner chose, one row each, a notify target and,
// if it is a mail service, the address it mails. Nothing is picked when an alert is sent: "Auto-detect" is gone, and
// an alert on it before the update was saved with where it went then, which the rows show with a line saying so.
// Shared by Follow's Movement Alerts, Manage → Events and Settings' alarms (one way to show and choose them).
//
//   alertRecipients(cfg)        the rows a saved alert has, [[target, address]], read as the server reads them
//   keepRows(cfg, rows)         the rows being edited, kept on the open form's alert until Save
//   recipientRows(el, ctx, opt) the editor: {node, rows()}. opt: {rows, picked (the rows PadSpan picked at the update,
//                               or none), unused (an address typed before and never told), nobody (the words for no
//                               row), onChange(rows)}. ctx: {state, ws} (state caches the notify targets)
//   noticePlaces(el, ctx, settings, save)   Settings' "Where alarms go": the house's notices' places, with Save
//   testedWords(r)              the Test's answer (padspan_ha/notify_test with recipients) in words
//
// Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: _fill }));

const _pair = (p) => (Array.isArray(p) && p.length === 2 ? [String(p[0] || "").trim(), String(p[1] || "").trim()] : null);
const _same = (a, b) => JSON.stringify(a || []) === JSON.stringify(b || []);

/** The rows a saved alert has: its list, unless an older PadSpan changed its one target since; else that target. */
export function alertRecipients(cfg) {
  if (!cfg || typeof cfg !== "object") return [];
  const old = [String(cfg.notify_service || "").trim(), String(cfg.email || "").trim()];
  const list = Array.isArray(cfg.recipients) ? cfg.recipients.map(_pair).filter((p) => p && (p[0] || p[1])) : [];
  if (list.length && _same(_pair(cfg.recipients_of), old)) return list;
  return old[0] ? [old] : [];
}

/** The rows being edited, kept on the open form's alert so a redraw before Save shows them (alertRecipients reads them
 *  back); Save sends them and the server writes the rest. */
export function keepRows(cfg, rows) {
  cfg.recipients = rows;
  cfg.recipients_of = [String(cfg.notify_service || "").trim(), String(cfg.email || "").trim()];
}

/** One place, in words: the target, and the address it mails. */
const placeName = ([target, address]) => (address ? t("{target}, to {address}", { target, address }) : target);

/** The editor of an alert's places. */
export function recipientRows(el, ctx, opt) {
  const node = el("div", { "data-recipients": "", style: "display:flex;flex-direction:column;gap:6px" });
  let rows = (opt.rows || []).map((p) => [...p]);
  if (!rows.length) rows.push(["", ""]);
  const state = ctx.state || {};
  const filled = () => rows.filter((p) => p[0] || p[1]).map((p) => [p[0].trim(), p[1].trim()]);
  const changed = () => { if (opt.onChange) opt.onChange(filled()); draw(); };

  function row(p, i) {
    const sel = el("select", { class: "input", style: "max-width:220px", "data-recipient-target": String(i) });
    sel.appendChild(el("option", { value: "" }, t("Pick where to send")));
    const list = Array.isArray(state._notifyServices) ? state._notifyServices : [];
    for (const svc of list) sel.appendChild(el("option", { value: svc }, svc));
    // A saved target that is not in the list (renamed or removed, or not read yet): shown and kept.
    if (p[0] && !list.includes(p[0])) sel.appendChild(el("option", { value: p[0] }, list.length ? t("{name} (not found)", { name: p[0] }) : p[0]));
    sel.value = p[0];
    sel.addEventListener("change", () => { rows[i][0] = sel.value; changed(); });
    const addr = el("input", { class: "input", type: "email", placeholder: t("Address it mails (optional)"), value: p[1], style: "max-width:220px",
      "data-recipient-address": String(i) });
    addr.addEventListener("change", () => { rows[i][1] = addr.value; changed(); });
    addr.addEventListener("input", () => { rows[i][1] = addr.value; if (opt.onChange) opt.onChange(filled()); });
    const kids = [sel, addr];
    if (rows.length > 1 || p[0] || p[1]) {
      const rm = el("button", { class: "btn tiny", style: "font-size:11px;padding:1px 8px" }, t("Remove"));
      rm.addEventListener("click", () => { rows.splice(i, 1); if (!rows.length) rows.push(["", ""]); changed(); });
      kids.push(rm);
    }
    return el("div", { style: "display:flex;flex-wrap:wrap;gap:6px;align-items:center" }, kids);
  }

  function draw() {
    node.replaceChildren();
    rows.forEach((p, i) => node.appendChild(row(p, i)));
    const more = el("button", { class: "btn tiny", style: "align-self:flex-start;font-size:11px;padding:1px 8px" }, t("Add another place"));
    more.addEventListener("click", () => { rows.push(["", ""]); draw(); });
    node.appendChild(more);
    const now = filled();
    const note = (text, colour) => node.appendChild(el("div", { style: `font-size:11px;line-height:1.4;color:${colour}` }, text));
    if (!now.some((p) => p[0])) {
      note(opt.nobody || t("Nobody gets these alerts until you pick where to send them."), "#fbbf24");
      const offered = state._notifySuggested;
      if (offered) {
        const use = el("button", { class: "btn tiny", style: "align-self:flex-start;font-size:11px;padding:1px 8px" }, t("Use {target}", { target: offered }));
        use.addEventListener("click", () => { rows = [[offered, ""]]; changed(); });
        node.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;font-size:11px;color:#94a3b8" },
          [el("span", {}, t("{target} is the one Auto-detect used.", { target: offered })), use]));
      }
    } else {
      note(t("Goes to: {places}.", { places: now.filter((p) => p[0]).map(placeName).join("; ") }), "#94a3b8");
    }
    if (opt.picked && opt.picked.length && _same(now, opt.picked)) {
      note(t("PadSpan picked this when it was updated: it is where these went until then. You can change it."), "#94a3b8");
    }
    if (opt.unused) {
      note(t("{address} was typed here before, but nothing in your Home Assistant could mail it, so it never got these.", { address: opt.unused }), "#94a3b8");
    }
  }

  draw();
  if (!Array.isArray(state._notifyServices) || state._notifySuggested === undefined) {
    Promise.resolve().then(() => ctx.ws({ type: "padspan_ha/notify_services_list" })).then((r) => {
      state._notifyServices = (r && r.services) || [];
      state._notifySuggested = (r && r.suggested) || "";
      draw();
    }, () => {});          // not cached as "no targets": a failed read is tried again at the next drawing
  }
  return { node, rows: filled };
}

/** Settings' "Where alarms go", under the alarm notification's switch: the house's notices' places (settings
 *  notice_targets), with Save. save(patch) sends settings_set and answers its result or throws. */
export function noticePlaces(el, ctx, settings, save) {
  const box = el("div", { "data-settings": "notice-targets", style: "margin:8px 0 0 24px;display:flex;flex-direction:column;gap:6px" });
  box.appendChild(el("div", { style: "font-weight:600;color:#e2e8f0;font-size:13px" }, t("Where alarms go")));
  box.appendChild(el("div", { style: "font-size:11px;color:#94a3b8" },
    t("Leak, smoke, gas and CO alarms, the robovac's beacon notice and Vacation Mode turned off go to these places.")));
  const places = recipientRows(el, ctx, {
    rows: Array.isArray(settings.notice_targets) ? settings.notice_targets : [], picked: settings.notice_targets_at_update,
    nobody: t("Nobody is chosen, so they show only in Home Assistant's own notifications. Pick where to send them."),
  });
  box.appendChild(places.node);
  const status = el("span", { style: "font-size:11px" });
  const btn = el("button", { class: "btn tiny", style: "font-size:11px;padding:2px 10px" }, t("Save"));
  btn.addEventListener("click", async () => {
    status.textContent = ""; status.style.color = "";
    try {
      await save({ notice_targets: places.rows() });
      status.textContent = t("Saved"); status.style.color = "#52b788";
    } catch (e) {
      status.textContent = ctx.errorText ? ctx.errorText(e) : String((e && e.message) || e); status.style.color = "#f87171";
    }
  });
  box.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center" }, [btn, status]));
  return box;
}

/** The Test's answer, {results: [{target, address, sent, code}]}, in words. */
export function testedWords(r) {
  const res = (r && Array.isArray(r.results)) ? r.results : [];
  const sent = res.filter((x) => x.sent).map((x) => placeName([x.target, x.address]));
  const why = res.filter((x) => !x.sent).map((x) => {
    const code = x.code;
    if (code === "unavailable") return t("{target} is unavailable now, so it did not get the test.", { target: x.target });
    if (code === "not_found") return t("{target} was not found in Home Assistant (renamed or removed?).", { target: x.target });
    if (code === "not_allowed") return t("{target} is not a notification target.", { target: x.target });
    return t("{target} did not take the test.", { target: x.target });
  });
  return [sent.length ? t("Test sent to {places}.", { places: sent.join("; ") }) : t("Nobody got the test."), ...why].join(" ");
}
