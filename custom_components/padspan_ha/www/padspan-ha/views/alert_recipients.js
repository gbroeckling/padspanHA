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
//   placesN(cfg)                how many places it goes to, as this person may know it (a member while Enhanced
//                               security is on is sent the count alone, follow_alert_get's _places_n)
//   waiting(cfg)                on Auto-detect and the house not saved yet: it goes where it went before until it is
//   waitWords(list, where, editor)   what a house not saved yet waits for, in words, and what ends it (an alert, the
//                               alarms); to someone who may not save the alert, who can end it
//   keepRows(cfg, rows)         the rows being edited, kept on the open form's alert until Save
//   isAlert(cfg)                a stored value is an alert (one that is not is listed in Manage only to delete)
//   alertOf(stored)             the alert as every form reads it: each field it reads of the type it reads it as, one
//                               of another type left out (its default); null for a stored value that is not an alert
//   alertsRead(state), readingAlerts(el, title, state)   no alert form until follow_alert_get has answered: the card
//                               says they are being read, or why the read fails
//   shownState(cfg)             what the form showed, for its Test (places_state)
//   savedAs(state, addr, r)     after a Save, the alert as stored replaces the form's; justSaved(state, addr) once after
//   recipientRows(el, ctx, opt) the editor: {node, rows()}. opt: {rows, picked (the rows PadSpan picked at the update,
//                               or none), unused (an address typed before and never told; unusedAs: it as one
//                               mailbox, "" when it is not one address, for the reason; unusedBoxes: the mailboxes
//                               the rows must tell for the line to go, as the server reads them: follow_alert_get's
//                               _unused_one_address and _unused_mailboxes; unusedCanMail: whether something here can
//                               mail that one address now, its _unused_can_mail; reachedBy: for each mailbox, the
//                               targets that mail it by their own list, its _unused_reached_by), savedNow (the update's save was an
//                               administrator's Save now: the server's saved_now), nobody (the words for no
//                               row; "" for none), waiting, now (a waiting alert's _places_now: what the update's save
//                               would keep if it ran now), alarms (notice_places: what the house's alarms take from an
//                               alert while its rows are the ones PadSpan picked), removeAlarms(stops?) and removed(r)
//                               (a Remove beside that line: alarmRemove), roomNever, onChange(rows), mayChange (false:
//                               this person may not save the alert, mayChange(ctx): no place, no control, only how
//                               many places, `count`, the forms' placesN, and that an administrator sets them)}. ctx: {state, ws} (state caches
//                               the notify targets). A row is a target, or an address alone (mailed by a mail service)
//   mayChange(ctx)              this person may change the alerts (not a member while Enhanced security is on)
//   noticePlaces(el, ctx, settings, save)   Settings' "Where alarms go": the house's notices' places, with Save; while
//                               the house waits, Save now (shown by name first)
//   testedWords(r)              the Test's answer (padspan_ha/notify_test with recipients) in words
//
// Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));

const _pair = (p) => (Array.isArray(p) && p.length === 2 ? [String(p[0] || "").trim(), String(p[1] || "").trim()] : null);
const _same = (a, b) => JSON.stringify(a || []) === JSON.stringify(b || []);

const _old = (cfg) => [String(cfg.notify_service || "").trim(), String(cfg.email || "").trim()];
const _decided = (cfg) => !!cfg && typeof cfg === "object" && Array.isArray(cfg.recipients) && _same(_pair(cfg.recipients_of), _old(cfg));

/** The rows a saved alert has: its list (saved by the owner or at the update, empty for nobody), unless an older
 *  PadSpan changed its one target since; else that target. */
export function alertRecipients(cfg) {
  if (!cfg || typeof cfg !== "object") return [];
  if (_decided(cfg)) return cfg.recipients.map(_pair).filter((p) => p && (p[0] || p[1]));
  const old = _old(cfg);
  return old[0] ? [old] : [];
}

/** How many places an alert goes to, as this person may know it: the server's count for someone it sends no place
 *  (follow_alert_get's _places_n: a member while Enhanced security is on, member_answers.py), else its rows. */
export function placesN(cfg) {
  return cfg && typeof cfg._places_n === "number" ? cfg._places_n : alertRecipients(cfg).length;
}

/** On Auto-detect from before the update, and the house not saved yet: it goes where v0.38.374 sent it until it is
 *  (the server says so: _places_state "waiting"; "nobody" once the house is saved and nobody was picked). */
export function waiting(cfg) {
  return !!cfg && typeof cfg === "object" && cfg._places_state === "waiting";
}

/** What a house not saved yet waits for, [[word, what]] (alert_recipients.py waiting_for), in words, and what ends it.
 *  where: "alert" (an alert's form) or "alarms" (Settings' Where alarms go, an administrator's). editor: whether this
 *  person may save the alert (mayChange); anyone else is told who can pick its places, not to. */
export function waitWords(list, where, editor = true) {
  const out = [];
  const names = (word) => (list || []).filter((w) => w[0] === word && w[1]).map((w) => w[1]).join(", ");
  if ((list || []).some((w) => w[0] === "starting" || w[0] === "loading")) out.push(t("PadSpan waits for Home Assistant to finish starting."));
  if (names("integration")) out.push(t("It waits for {names} to load in Home Assistant (Settings → Devices & services): fix it there, or disable it there if you don't use it.", { names: names("integration") }));
  if (names("mailbox")) out.push(t("It waits for {names}, which is unavailable: fix it, or disable it if you don't use it.", { names: names("mailbox") }));
  if (names("changing")) out.push(t("Who it would pick keeps changing between two readings: {names}.", { names: names("changing") }));
  // A member is told the reason without names (an entity's id can hold an address): an administrator sees them.
  const nameless = (list || []).some((w) => ["integration", "mailbox", "changing"].includes(w[0]) && !w[1]);
  if (nameless) out.push(t("It waits for something in Home Assistant an administrator can fix; Settings names it for them."));
  out.push(where === "alarms"
    ? t("Until then the places you add below are told as well as the automatic pick, not instead of it. Giving your Follow alerts their places changes where alarms go at once.")
    : editor ? t("Or pick this alert's places: they are used at once, and the automatic pick no longer gets it.")
      : t("An administrator can pick this alert's places: they are used at once."));
  return out.join(" ");
}

/** The rows being edited, kept on the open form's alert so a redraw before Save shows them (alertRecipients reads them
 *  back); Save sends them and the server writes the rest. */
export function keepRows(cfg, rows) {
  cfg.recipients = rows;
  cfg.recipients_of = [String(cfg.notify_service || "").trim(), String(cfg.email || "").trim()];
}

/** Whether a stored value is an alert (a dict, as every reader on the server asks): follow_alert_get answers one that
 *  is not (a damaged or hand-edited file) as it is, which no form is drawn from and Manage lists only to delete. */
export function isAlert(cfg) {
  return !!cfg && typeof cfg === "object" && !Array.isArray(cfg);
}

// The fields the forms read of an alert, by the type they read each as (a list, a text, the server's _places_now).
const _list = Array.isArray;
const _text = (v) => typeof v === "string";
const _bool = (v) => typeof v === "boolean";
const _placesNow = (v) => isAlert(v) && (v.alert == null || _list(v.alert)) && (v.alarms == null || _list(v.alarms));
const _FIELDS = { watch_rooms: _list, recipients: _list, recipients_of: _list, picked_at_update: _list, notice_places: _list,
                  notify_service: _text, email: _text, address_not_used: _text, _unused_one_address: _text, _label: _text,
                  _unused_mailboxes: (v) => _list(v) && v.every(_text), _places_state: _text, saved_now: _bool, _unused_can_mail: _bool,
                  _unused_reached_by: (v) => isAlert(v) && Object.values(v).every((l) => _list(l) && l.every(_text)),
                  _places_now: _placesNow, _places_n: (v) => Number.isInteger(v) && v >= 0 };

/** The alert as the forms read it (Follow's and Manage's, one way): each field they read, of the type they read it as,
 *  as alert_recipients.py reads stored fields through their types. A field of another type (a hand-edited file) is
 *  left out, so it is shown as its default (no rooms ticked: all rooms) and a Save writes what was shown: one bad field
 *  costs that field, never the form or the list. The stored alert itself when nothing is off (the form keeps its edits
 *  on it, as ever); a copy without the odd fields otherwise; null for a value that is not an alert (isAlert). */
export function alertOf(stored) {
  if (!isAlert(stored)) return null;
  const odd = Object.keys(_FIELDS).filter((k) => stored[k] != null && !_FIELDS[k](stored[k]));
  if (!odd.length) return stored;
  const out = { ...stored };
  for (const k of odd) delete out[k];
  return out;
}

/** Whether the Follow alerts have been read (follow_alert_get answered): until then no alert form is drawn. */
export function alertsRead(state) {
  return !!state && !!state.followAlertConfig && typeof state.followAlertConfig === "object";
}

/** The card shown in place of the alerts until they are read, as the panel's read stands (panel.js _loadAlertConfigs,
 *  which reads them again by itself): still being read; or the read failing (state.followAlertReadError), in the
 *  server's own words and what to do. A load that failed at this start (restart, ui_error.js refusedRead) has words
 *  that say what to do themselves, and no try again helps it; any other error's do not say it. */
export function readingAlerts(el, title, state) {
  const failed = state && state.followAlertReadError;
  const lines = !failed ? [t("Reading your alerts. They show here once PadSpan has loaded them.")]
    : [t("Your alerts could not be read: {why}", { why: failed.why }),
       ...(failed.restart ? []
         : [t("PadSpan tries again every minute. If this stays, restart Home Assistant and look for PadSpan in its log.")])];
  return el("div", { class: "card", "data-alerts-reading": "", ...(failed ? { "data-alerts-failed": "" } : {}) }, [
    el("div", { style: "font-weight:700;font-size:14px;margin-bottom:4px" }, title),
    ...lines.map((line) => el("div", { class: "muted", style: "font-size:12px" }, line)),
  ]);
}

/** What the form showed, sent with its Test as the save sends it in the config: its _places_state, which decides what
 *  no rows means (alert_recipients.py left_as_stored). */
export function shownState(cfg) {
  return cfg && typeof cfg._places_state === "string" ? { places_state: cfg._places_state } : {};
}

/** After a Save: the alert as the server stored it (the save's answer, as follow_alert_get shows it) replaces the
 *  form's, and the caller draws the form again from it (true). A form left as it was drawn would show places that are
 *  no longer so, and send its old state with the next Save. */
export function savedAs(state, addr, r) {
  // One alert's answer is not the house's read: with none read (the house changed meanwhile) it starts none.
  if (!r || !r.config || typeof r.config !== "object" || !alertsRead(state)) return false;
  state.followAlertConfig[addr] = r.config;
  state._alertSaved = addr;
  return true;
}

/** The form drawn again after its Save: true once, so it says it was saved. */
export function justSaved(state, addr) {
  if (!state || state._alertSaved !== addr) return false;
  state._alertSaved = null;
  return true;
}

// Names Home Assistant shows for targets (notify_services_list labels) and the targets that mail an address they are
// told (mail_targets), when known; set by whoever read them last.
let _labels = {}, _mailers = null;
const _named = (target) => (_labels[target] ? t("{name} ({target})", { name: _labels[target], target }) : target);

/** One place, in words: a target (by its name where Home Assistant has one); an address, mailed by a mail service; a
 *  target told an address, or, for one that mails no address (a phone), the target alone: the address is not used. */
const placeName = ([target, address]) => (!target ? t("{address} by mail", { address })
  : !address ? _named(target)
  : (_mailers && !_mailers.includes(target)) ? t("{target} (the address beside it is not used)", { target: _named(target) })
  : t("{target}, to {address}", { target: _named(target), address }));
const _learn = (r) => { if (r && r.labels) _labels = r.labels; if (r && Array.isArray(r.mail_targets)) _mailers = r.mail_targets; };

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
    const addr = el("input", { class: "input", type: "email", placeholder: t("or an email address"), value: p[1], style: "max-width:220px",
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
    // Whether this person may save the alert (the forms' mayChange, the save's own permission): only they get the
    // places, the rows to edit, every instruction and every control (Use); anyone else reads how many places and who
    // sets them.
    const editor = opt.mayChange !== false;
    const now = filled();
    const note = (text, colour) => node.appendChild(el("div", { style: `font-size:11px;line-height:1.4;color:${colour}` }, text));
    if (!editor) {
      // Read only (the owner's choice, 2026-12-28): what the alert does, not where it goes. How many places it goes
      // to (the server's count, follow_alert_get's _places_n; a member while Enhanced security is on is sent no
      // place at all, member_answers.py), and that an administrator sets them; a waiting alert's line names none.
      const n = typeof opt.count === "number" ? opt.count : now.length;
      if (opt.waiting && !n) {
        note(t("Until PadSpan saves where this alert goes, once Home Assistant has finished setting up, it goes where Auto-detect sent it.")
          + " " + waitWords(state._notifyWaiting, "alert", false), "#fbbf24");
      } else if (n) {
        note(tn(n, "Goes to {n} place. An administrator sets where it goes.", "Goes to {n} places. An administrator sets where it goes."), "#94a3b8");
      } else {
        note(t("An administrator has not picked where it goes yet."), "#fbbf24");
      }
      return;
    }
    rows.forEach((p, i) => node.appendChild(row(p, i)));
    const more = el("button", { class: "btn tiny", style: "align-self:flex-start;font-size:11px;padding:1px 8px" }, t("Add another place"));
    more.addEventListener("click", () => { rows.push(["", ""]); draw(); });
    node.appendChild(more);
    // What the house's alarms take from this alert beyond its own places, said in the words both forms use; with
    // `remove`, a Remove beside it (alarmRemove).
    const alarmsToo = (alert, alarms, remove) => {
      const more = (alarms || []).filter((p) => !alert.some((a) => _same(a, p)));
      if (!more.length) return;
      const words = t("Alarms go to {places} through this alert.", { places: more.map(placeName).join("; ") });
      if (!remove) { note(words, "#e2e8f0"); return; }
      node.appendChild(alarmRemove(el, words, opt.removeAlarms, opt.removed));
    };
    if (opt.waiting && !now.length) {
      // What the update's save would keep: shown, not rows, so a Save with no rows changes nothing about its places
      // (alert_recipients.left_as_stored).
      const auto = opt.now || {}, alert = auto.alert || [];
      if (alert.length) note(t("PadSpan will save {places} as its places: the automatic pick.", { places: alert.map(placeName).join("; ") }), "#e2e8f0");
      alarmsToo(alert, auto.alarms);
      note(t("Until PadSpan saves where this alert goes, once Home Assistant has finished setting up, it goes where Auto-detect sent it.")
        + " " + waitWords(state._notifyWaiting, "alert"), "#fbbf24");
    } else if (!now.length) {
      if (opt.nobody !== "") {
        note(opt.nobody || t("Nobody gets these alerts until you pick where to send them."), "#fbbf24");
      }
      const offered = state._notifySuggested;
      if (offered && opt.nobody !== "") {
        const use = el("button", { class: "btn tiny", style: "align-self:flex-start;font-size:11px;padding:1px 8px" }, t("Use {target}", { target: offered }));
        use.addEventListener("click", () => { rows = [[offered, ""]]; changed(); });
        node.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;font-size:11px;color:#94a3b8" },
          [el("span", {}, t("Auto-detect would pick {target} now.", { target: offered })), use]));
      }
    } else {
      note(t("Goes to: {places}.", { places: now.map(placeName).join("; ") }), "#94a3b8");
      if (opt.roomNever) {
        note(t("Its room changes were never sent: nobody to tell for them. Save to send them to these places too."), "#fbbf24");
      }
    }
    // Which way the house was saved decides what is true of the past (the server's saved_now): settled by itself, the
    // places are where these went until then; saved on an administrator's Save now, they are what PadSpan could pick
    // at that moment, whatever the house was still waiting for then (an integration, a mailbox, a changing pick, or
    // only the settle's second look), so the words name no reason.
    if (opt.picked && opt.picked.length && _same(now, opt.picked)) {
      note(opt.savedNow
        ? t("PadSpan saved this when an administrator pressed Save now: what it could pick at that moment.")
        : t("PadSpan picked this when it was updated: it is where these went until then. You can change it."), "#94a3b8");
    }
    // Saved at the update and not changed since: the alarms still take what they took from it then (notice_places),
    // also when it has no place of its own (alert_recipients._from_follow).
    // Remove only here: while an alert waits its line describes the automatic pick, which picking its places ends.
    if (!(opt.waiting && !now.length) && Array.isArray(opt.picked) && _same(now, opt.picked)) {
      alarmsToo(now, opt.alarms, typeof opt.removeAlarms === "function");
    }
    // An address nothing here could mail at the update (alert_recipients.work_out), until the owner's rows answer
    // it: a Save with rows drops the mark once every mailbox found in the text is told by one of them
    // (with_recipients, by alert_recipients.unused_told), and the form hides the line as the rows tell them, by the
    // server's own reading (unusedBoxes, its _unused_mailboxes). A row's address is read as that rule reads one
    // (trimmed, in lower case); one that is not an address can never equal a mailbox. Text with no mailbox in it (a
    // word) no row can tell: its line stays until the owner's Save of rows, which drops the mark. The reason is the
    // server's too (unusedAs): one address nothing here could mail, or text that is not one email address. Without
    // the server's reading (an older answer) the line is not drawn: nothing true is known to say. One address says
    // only what is true now, whichever way the house was saved and whatever reached it before (the server does not
    // know that): typed here, not among the places, how to add it; and, while the server said nothing here can mail
    // it (unusedCanMail, its _unused_can_mail: alert_recipients.can_mail), that this save is refused until something
    // can. An older answer without it says nothing about it.
    const as = typeof opt.unusedAs === "string" ? opt.unusedAs : null;
    const boxes = Array.isArray(opt.unusedBoxes) ? opt.unusedBoxes : null;
    // Whether the rows reach a mailbox, by the server's one rule (alert_recipients.row_reaches) on what it gave:
    // a row naming it, or a row with no address whose target mails it by its own list (reachedBy, _unused_reached_by).
    const reachedBy = (opt.reachedBy && typeof opt.reachedBy === "object") ? opt.reachedBy : {};
    const told = (box) => now.some((p) => (p[1] ? p[1].trim().toLowerCase() === box
      : Array.isArray(reachedBy[box]) && reachedBy[box].includes(p[0])));
    if (opt.unused && as !== null && boxes && !(boxes.length && boxes.every(told))) {
      note(!as
        ? t("{address} was typed here before, but it is not one email address, so it never got these.", { address: opt.unused })
        : [t("{address} was typed here before. It is not among this alert's places.", { address: opt.unused }),
           t("To send these to it, add it on a row of its own and save."),
           ...(opt.unusedCanMail === false ? [t("Nothing in your Home Assistant can mail it now, so that save is refused until something can.")] : [])].join(" "),
        "#94a3b8");
    }
  }

  draw();
  if (!Array.isArray(state._notifyServices) || state._notifySuggested === undefined) {
    Promise.resolve().then(() => ctx.ws({ type: "padspan_ha/notify_services_list" })).then((r) => {
      state._notifyServices = (r && r.services) || [];
      state._notifySuggested = (r && r.suggested) || "";
      state._notifyWaiting = (r && r.waiting) || [];
      _learn(r);
      draw();
    }, () => {});          // not cached as "no targets": a failed read is tried again at the next drawing
  }
  return { node, rows: filled };
}

/** Whether this person may change the house's alerts: anyone, unless Enhanced security is on and they are not an
 *  administrator (ws_common.admin_if_enhanced_security, as saving an alert). A control they may not use is not drawn. */
export function mayChange(ctx) {
  const st = ctx && ctx.state && ctx.state.settings;
  return !(st && st.enhanced_security === true && !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin));
}

/** "Alarms go to ... through this alert" with its Remove (an owner's choice): Remove asks the server who
 *  would stop being told and where the house's alarms would go afterwards (ask(), padspan_ha/follow_alert_alarms_remove)
 *  and shows that; "Yes, remove" sends back the places it named (ask(stops)), and the server removes only those. Its
 *  answer goes to done(r) (the form is drawn again from the alert as stored); a changed share is shown again. */
function alarmRemove(el, words, ask, done) {
  const box = el("div", { "data-alarm-share": "", style: "display:flex;flex-direction:column;gap:4px;font-size:11px;line-height:1.4" });
  const say = (text, colour) => box.appendChild(el("div", { style: `color:${colour || "#e2e8f0"}` }, text));
  const btn = (word, onClick) => { const b = el("button", { class: "btn tiny", style: "font-size:11px;padding:1px 8px" }, word); b.addEventListener("click", onClick); return b; };
  const fail = (e) => say(String((e && e.message) || e), "#f87171");
  // The line is a line of its own, as the form's other lines; Remove sits beside it, not in its words.
  const plain = () => {
    box.replaceChildren(el("div", { style: "display:flex;flex-wrap:wrap;gap:8px;align-items:center;color:#e2e8f0" }, [
      el("div", {}, words), btn(t("Remove"), () => Promise.resolve().then(() => ask()).then((r) => confirm(r && r.share, false), fail))]));
  };
  const confirm = (share, changed) => {
    plain();
    if (!share) { say(t("This alert gives the alarms nothing more to remove."), "#94a3b8"); return; }
    if (changed) say(t("What this alert gives the alarms changed. Look again."), "#fbbf24");
    const names = (list) => list.map(placeName).join("; ");
    say(t("Alarms will no longer go to {places} through this alert.", { places: names(share.stops) }));
    // What the press changes for the house's alarms, as the server worked it out (alert_recipients.py alarm_share):
    // who is no longer told at all, who is still told and why, and who is newly told. Never "nobody is added".
    const some = (k) => (Array.isArray(share[k]) && share[k].length ? share[k] : null);
    if (some("gone")) say(t("No longer told of alarms at all: {places}.", { places: names(share.gone) }));
    if (some("still_kept")) say(t("Still told of alarms, as the place PadSpan kept at the update for when no Follow alert gives one: {places}.", { places: names(share.still_kept) }));
    if (some("still_other")) say(t("Still told of alarms another way: {places}.", { places: names(share.still_other) }));
    if (some("new_kept")) say(t("Newly told of alarms, as the place PadSpan kept at the update for when no Follow alert gives one: {places}.", { places: names(share.new_kept) }), "#fbbf24");
    if (some("new_other")) say(t("Newly told of alarms: {places}. Alarms take the places of five alerts at most, and another alert takes this one's turn.", { places: names(share.new_other) }), "#fbbf24");
    const after = Array.isArray(share.after) ? share.after : null;
    if (!after && share.adds_someone) say(t("After this, alarms also go to a place they did not go to before."), "#fbbf24");
    if (after && after.length) say(t("After this, alarms go to {places}.", { places: names(after) }));
    else if (!after && share.after_someone) say(t("After this, alarms still go to other places chosen in PadSpan."));
    else say(t("After this, nobody is told of alarms: they will show only in Home Assistant's own notifications. Pick where to send them in Settings."), "#f87171");
    box.appendChild(el("div", { style: "display:flex;gap:8px" }, [
      btn(t("Yes, remove"), () => Promise.resolve().then(() => ask(share.stops)).then((r) => {
        if (r && r.removed) { if (done) done(r); return; }
        confirm(r && r.share, !!(r && r.changed));
      }, fail)),
      btn(t("No"), plain)]));
  };
  plain();
  return box;
}

/** Settings' "Where alarms go", under the alarm notification's switch: the places the Follow alerts give the house's
 *  notices (they follow the Follow alerts), the one PadSpan saved at the update for a house whose Follow alerts give
 *  none (Remove), and the places an administrator added (Change, then rows and Save). It asks the server nothing when
 *  it is drawn: what it shows came with the settings (settings._notices, read by settings_get) and is kept in
 *  ctx.state._noticeView; it asks again only when the person changes something (Show, Change, Save, Remove).
 *  ctx.isAdmin: anyone else is told who sets it, and nothing more. save(patch) sends settings_set or throws. */
export function noticePlaces(el, ctx, settings, save) {
  const box = el("div", { "data-settings": "notice-targets", style: "margin:8px 0 0 24px;display:flex;flex-direction:column;gap:6px" });
  const state = ctx.state || {};
  const line = (text, colour) => box.appendChild(el("div", { style: `font-size:11px;line-height:1.4;color:${colour || "#94a3b8"}` }, text));
  const head = () => box.appendChild(el("div", { style: "font-weight:600;color:#e2e8f0;font-size:13px" }, t("Where alarms go")));
  if (!ctx.isAdmin) {
    head();
    line(t("An administrator chooses where alarms go."));
    return box;
  }
  if (settings && settings._notices) state._noticeView = settings._notices;
  // preview: Save now's list, as the server gave it (alert_recipients.py save_now_preview); changed: it is a new list
  // because what would be saved changed since the last one was shown.
  let view = state._noticeView || null, editing = false, preview = null, changed = false;
  if (view) _learn(view);
  const status = el("span", { style: "font-size:11px" });
  const say = (ok, text) => { status.textContent = text; status.style.color = ok ? "#52b788" : "#f87171"; };
  const put = async (patch) => {
    try { await save(patch); say(true, t("Saved")); return true; }
    catch (e) { say(false, ctx.errorText ? ctx.errorText(e) : String((e && e.message) || e)); return false; }
  };
  const button = (word, onClick) => { const b = el("button", { class: "btn tiny", style: "font-size:11px;padding:1px 8px;align-self:flex-start" }, word); b.addEventListener("click", onClick); return b; };
  const read = () => Promise.resolve().then(() => ctx.ws({ type: "padspan_ha/notify_services_list" })).then((r) => {
    state._notifyServices = (r && r.services) || [];
    state._notifySuggested = (r && r.suggested) || "";
    state._notifyWaiting = (r && r.waiting) || [];
    _learn(r);
    if (r && r.notices) { view = state._noticeView = r.notices; _learn(view); }
    draw();
  }, () => { say(false, t("Where they go could not be read. Try again.")); });
  // Save now (an owner's choice): the first press asks what the update's save would write now and shows
  // it by name; "Save these places" sends back what was shown (seen), and the server saves only that. Its answer is
  // drawn: saved (the places as now saved), or a new list when what would be saved changed meanwhile.
  const took = (r) => {
    if (r && r.saved) {
      preview = null; changed = false;
      if (r.notices) { view = state._noticeView = r.notices; _learn(view); }
      draw(); say(true, t("Saved"));
      return;
    }
    preview = (r && r.preview) || null; changed = !!(r && r.changed);
    if (preview) _learn(preview);
    draw();
  };
  const ask = (extra) => Promise.resolve().then(() => ctx.ws({ type: "padspan_ha/alert_places_save_now", ...extra })).then(took,
    (e) => { draw(); say(false, ctx.errorText ? ctx.errorText(e) : String((e && e.message) || e)); });
  function saveNow() {
    if (!preview) { box.appendChild(button(t("Save now"), () => ask({}))); return; }
    const p = preview, names = (list) => list.map(placeName).join("; ");
    if (changed) line(t("What PadSpan would save changed since you looked. This is the new list."), "#fbbf24");
    // The truth of saving now (alert_recipients.py save_now_preview): what it picks at this moment, with what is not
    // loaded left out, named as the waiting line names it. Waiting may give other places; saving now keeps this for good.
    const missing = (word) => (p.waiting || []).filter((w) => w[0] === word && w[1]).map((w) => w[1]).join(", ");
    line(t("If you save now, PadSpan saves these places as it picks them now, and keeps them:"), "#e2e8f0");
    if (missing("integration")) line(t("Not loaded in Home Assistant yet, so any place it gives is left out: {names}. If you wait until it loads, PadSpan may save other places.", { names: missing("integration") }), "#fbbf24");
    if (missing("mailbox")) line(t("Unavailable now, so an address it would mail is left out: {names}.", { names: missing("mailbox") }), "#fbbf24");
    if (missing("changing")) line(t("Who PadSpan would pick keeps changing between two readings: {names}. Saving now keeps the pick of this moment.", { names: missing("changing") }), "#fbbf24");
    const alarms = p.alarms || [];
    line(alarms.length ? t("Alarms: {places}.", { places: names(alarms) })
      : t("Alarms: nobody. They would show only in Home Assistant's own notifications."), alarms.length ? "#e2e8f0" : "#f87171");
    if ((p.fallback || []).length) line(t("For alarms while your Follow alerts have no place: {places}.", { places: names(p.fallback) }));
    for (const a of p.alerts || []) {
      line(a.places.length ? t("{name}: {places}.", { name: a.name, places: names(a.places) })
        : t("{name}: no place. It would tell nobody until you pick one.", { name: a.name }), a.places.length ? "#e2e8f0" : "#fbbf24");
      if ((a.alarms || []).length) line(t("Alarms also go to {places} through it.", { places: names(a.alarms) }));
      if (a.unused) line(t("{address} was typed for it, but nothing in your Home Assistant can mail it now. Saved now, it would get neither this alert nor the alarms.", { address: a.unused }), "#fbbf24");
    }
    box.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center" }, [
      button(t("Save these places"), () => ask({ seen: p.seen })),
      button(t("Cancel"), () => { preview = null; changed = false; draw(); })]));
  }
  function draw() {
    box.replaceChildren();
    head();
    line(t("Leak, smoke, gas and CO alarms and the robovac's beacon notice go to these places. Vacation Mode turned off goes to the same, but never to the one PadSpan picked."));
    // Not read yet, or PadSpan's alerts not loaded yet. Once their load has failed (view.failed) the server knows where
    // alarms go until Home Assistant is restarted: the places saved here (alert_recipients.py backup_places).
    if (!view || (view.follow === null && !(view.failed && Array.isArray(view.backup)))) {
      line(t("Reading where they go..."));
      box.appendChild(button(t("Show where they go"), read));
      box.appendChild(status);
      return;
    }
    const failed = view.follow === null;
    const follow = view.follow || [], fallback = view.fallback, added = view.added || [];
    if (failed) {
      const backup = view.backup;
      line(backup.length ? t("PadSpan could not load your alerts. Until Home Assistant is restarted, alarms go to these places: {places}.", { places: backup.map(placeName).join("; ") })
        : t("PadSpan could not load your alerts. Until Home Assistant is restarted, alarms show only in Home Assistant's own notifications and on the red banner. Add a place below to send them there."), "#f87171");
    } else {
      line(follow.length ? t("From your Follow alerts (they follow what you choose there): {places}.", { places: follow.map(placeName).join("; ") })
        : t("Your Follow alerts have no place to send to."));
    }
    if (fallback === null) {
      // Not saved yet. With its alerts not loaded for this run, nothing is waited for: the line above says it all.
      if (!failed) {
        line(t("PadSpan saves where they go once Home Assistant has finished setting up. Until then they go where they went before, and to the places added below."), "#fbbf24");
        line(waitWords(view.waiting, "alarms"), "#fbbf24");
        if (view.can_save_now === true) saveNow();
      }
    } else if (fallback.length) {
      // While the alerts failed to load, where alarms go is these places, worked out by the server: read again.
      const rm = button(t("Remove"), async () => { if (await put({ notice_fallback: [] })) { view.fallback = []; if (failed) read(); else draw(); } });
      box.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center;font-size:11px;color:#94a3b8" }, [
        // While the alerts failed to load it is used whatever the Follow alerts give (backup_places): said so.
        el("span", {}, failed
          ? t("PadSpan picked this when it was updated: {places}. Until Home Assistant is restarted, alarms go there too.", { places: fallback.map(placeName).join("; ") })
          : t("PadSpan picked this when it was updated, for alarms while your Follow alerts have no place: {places}.", { places: fallback.map(placeName).join("; ") })), rm]));
    }
    if (!failed && !follow.length && !(fallback || []).length && !added.length && fallback !== null) {
      line(t("Nobody is chosen, so they show only in Home Assistant's own notifications. Pick where to send them."), "#fbbf24");
    }
    if (!editing) {
      line(added.length ? t("Also sent to: {places}.", { places: added.map(placeName).join("; ") }) : t("No other place is added."), "#e2e8f0");
      box.appendChild(button(t("Change"), () => { editing = true; draw(); }));
      box.appendChild(status);
      return;
    }
    line(t("Also send them to:"), "#e2e8f0");
    const rows = recipientRows(el, ctx, { rows: added, nobody: "" });
    box.appendChild(rows.node);
    const btn = button(t("Save"), async () => { if (await put({ notice_targets: rows.rows() })) { view.added = rows.rows(); editing = false; if (failed) read(); else draw(); } });
    box.appendChild(el("div", { style: "display:flex;gap:8px;align-items:center" }, [btn, status]));
  }
  draw();
  return box;
}

/** The Test's answer, {results: [{target, address, sent, code, same_as (the earlier row that told its device)}]}, in
 *  words. */
export function testedWords(r) {
  const res = (r && Array.isArray(r.results)) ? r.results : [];
  // A row that reaches the same device as an earlier one was not called: that device got the test once
  // (presence_coordinator.one_send), and the row says so instead of "sent".
  const same = (x) => Array.isArray(x.same_as) && x.same_as.length === 2;
  const sent = res.filter((x) => x.sent && !same(x)).map((x) => placeName([x.target, x.address]));
  const once = res.filter((x) => x.sent && same(x)).map((x) => t("{place} is the same as {other}, so it got the test once.",
    { place: placeName([x.target, x.address]), other: placeName(x.same_as) }));
  const why = res.filter((x) => !x.sent).map((x) => {
    const code = x.code;
    if (code === "no_carrier") return t("Nothing in your Home Assistant could mail {address}.", { address: x.address });
    if (code === "unavailable") return t("{target} is unavailable now, so it did not get the test.", { target: x.target });
    if (code === "not_found") return t("{target} was not found in Home Assistant (renamed or removed?).", { target: x.target });
    if (code === "not_allowed") return t("{target} is not a notification target.", { target: x.target });
    return t("{target} did not take the test.", { target: x.target || x.address });
  });
  const said = [sent.length ? t("Test sent to {places}.", { places: sent.join("; ") }) : t("Nobody got the test."), ...once, ...why];
  // An alert still on Auto-detect, the house not saved yet: the test went where the alert goes now.
  if (r && r.automatic) said.unshift(t("Until PadSpan saves this alert's places it goes where Auto-detect sends it, and so did the test."));
  return said.join(" ");
}
