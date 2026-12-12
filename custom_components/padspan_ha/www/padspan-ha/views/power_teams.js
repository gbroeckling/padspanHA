// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Settings → Atlas → Power teams (power_team.py): a wall dimmer or switch and
// the smart bulbs it feeds, run as one light. Here a team is made, changed
// and removed; the whole list is saved at once (padspan_ha/power_teams_set,
// an administrator's). Nothing is saved until Save is pressed. Imports
// nothing but zigbee_twins.js: settings.js hands in its ctx and el (and the
// Advanced smart lighting add-on's price: the day's light is its).

// The same Zigbee device in ZHA and Zigbee2MQTT (zigbee_twins.js): the lists leave the
// duplicate copy out, unless a team has it. Optional: missing, every copy is offered.
const TW = await import(`./zigbee_twins.js${new URL(import.meta.url).search}`).catch(() => null);

const COLOUR = new Set(["color_temp", "hs", "xy", "rgb", "rgbw", "rgbww"]);
/** The numbers of the day's light, in the order shown: [key, words, unit]. */
export const CURVE_ROWS = [
  ["max_brightness", "Brightest, by day", "%"], ["min_brightness", "Dimmest, at midnight", "%"],
  ["max_kelvin", "Coolest, at noon", "K"], ["min_kelvin", "Warmest, at sunrise and sunset", "K"],
  ["sleep_brightness", "Sleep: brightness", "%"], ["sleep_kelvin", "Sleep: colour", "K"],
];
// The lights that share a team's colour and keep their own on and off (power_team.py ColourLight), and the plug or switch
// that feeds each, when there is one.
const ONLY_WHY = "Lights in the same room with their own on and off: lamps on a plug, say. While one is on it shows the team's colour "
  + "(the day's, or one you picked), whether or not the team is on. The team never switches it. Pick the plug or switch that powers it, "
  + "if there is one, and its colour is set as it comes back on.";
const PHASE = { off: "Off", starting: "Starting its bulbs…", ready: "On", failed: "On, but not every bulb answered" };

/** What can power a team (a light or a switch) and what can be its bulb (a light that has colour), from the states. */
export function choices(states){
  const out = { power: [], bulbs: [] };
  for (const eid of Object.keys(states || {}).sort()) {
    const st = states[eid], a = (st && st.attributes) || {};
    if (a.padspan_power_team) continue;                      // a team's own light is neither
    const name = a.friendly_name ? `${a.friendly_name} (${eid})` : eid;
    if (eid.startsWith("light.") || eid.startsWith("switch.")) out.power.push([eid, name]);
    if (eid.startsWith("light.") && (a.supported_color_modes || []).some(m => COLOUR.has(m))) out.bulbs.push([eid, name]);
  }
  return out;
}

// onOffer / onBuy: the usage report's add-on funnel (settings.js): Advanced smart lighting offered here, its link opened.
export function powerTeamsSection(ctx, el, { lightingPrice = "", addonsUrl = "", onOffer = null, onBuy = null } = {}){
  const box = el("div", { "data-focus-part": "power_teams", style: "margin-top:14px;padding-top:12px;border-top:1px solid #1e3a2a" });
  box.appendChild(el("div", { style: "font-weight:600;font-size:14px;color:#e2e8f0;margin-bottom:4px" }, "💡 Power teams"));
  box.appendChild(el("div", { style: "font-size:11px;color:#94a3b8;line-height:1.5;margin-bottom:8px" },
    "Smart colour bulbs in sockets fed by a wall dimmer or switch. A team makes them one light in Home Assistant: turning it on puts the power on at full, " +
    "waits for the bulbs to start, then sets their brightness and colour. Turning it off cuts the power. The wall button still works, and a dimmer held " +
    "to a level at the wall sets how bright the bulbs go. With “Follow the day” the light is cool and bright at midday, warm in the evening and dim at night. " +
    "Lights that always have power (LED strings on their own supply) can be a team with no power source: they then switch and change colour as one, " +
    "and one of them switched by an automation takes the others with it."));
  const body = el("div"), note = el("div", { style: "font-size:11px;color:#94a3b8;margin-top:6px" });
  box.appendChild(body);
  box.appendChild(note);
  const admin = !!(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin);
  let teams = [], live = {}, defaults = {}, limits = {};
  // Advanced smart lighting here (power_teams_get "lighting"): teams are made and changed only then (lockedBox).
  let lighting = true;
  // Edits on this screen not saved yet, and the "Use the Zigbee2MQTT one" lines drawn now. The button saves at once
  // and reads the teams again, which would replace those edits: while there are any, it waits and says why.
  let dirty = false, twinLines = [];
  const holdTwin = (w) => {
    const b = w.querySelector("button");
    if (b) b.disabled = dirty;
    let why = w.querySelector("[data-twin-wait]");
    if (dirty && !why) { why = el("span", { "data-twin-wait": "1", style: "color:#94a3b8" }, "Save or discard your changes first"); w.appendChild(why); }
    if (why) why.hidden = !dirty;
  };
  const edited = () => { if (!dirty) { dirty = true; twinLines.forEach(holdTwin); } };
  const pick = choices((ctx.hass && ctx.hass.states) || {});
  const say = (text, bad) => { note.textContent = text; note.style.color = bad ? "#fca5a5" : "#94a3b8"; };

  // A row is laid out by its own display, which `hidden` alone does not beat.
  const showRow = (n, on) => { n.hidden = !on; n.style.display = on ? "flex" : "none"; };
  function teamBox(t, i){
    const b = el("div", { "data-team": String(i), style: "border:1px solid #1e3a2a;border-radius:8px;padding:8px 10px;margin-top:8px" });
    const row = (label, node) => b.appendChild(el("div", { style: "display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin-top:6px" },
      [el("span", { style: "color:#cbd5e1;font-size:13px;min-width:130px" }, label), node]));     // returns the row
    const name = el("input", { type: "text", class: "input", value: t.name || "", placeholder: "Bedroom lights", maxlength: "60" });
    name.addEventListener("input", () => { t.name = name.value; });
    row("Name", name);
    const sel = document.createElement("select");
    sel.className = "select"; sel.style.maxWidth = "100%";
    sel.appendChild(el("option", { value: "" }, "None: these lights always have power"));
    // A Zigbee device's duplicate copy is left out, unless this team has it: then it is said, with the kept one a tap away.
    const st = (ctx.hass && ctx.hass.states) || {}, dup = (eid) => !!(TW && TW.duplicateOf(eid, ctx.state && ctx.state.settings));
    const power = pick.power.filter(([eid]) => eid === t.power || !dup(eid));
    for (const [eid, words] of power) sel.appendChild(el("option", { value: eid }, words));
    sel.value = t.power || "";
    // What off does (power_team.py `off`): turn the bulbs off and leave the power on (on again at once, in the day's
    // colour), or cut the power. Only with a power source: lights that always have power are switched themselves.
    const off = document.createElement("select");
    off.className = "select"; off.setAttribute("data-off", "1");
    off.appendChild(el("option", { value: "bulbs" }, "Turns the bulbs off, power stays on"));
    off.appendChild(el("option", { value: "power" }, "Cuts the power"));
    off.value = t.off === "bulbs" ? "bulbs" : "power";
    off.addEventListener("change", () => { t.off = off.value; });
    sel.addEventListener("change", () => { t.power = sel.value; showRow(offRow, !!sel.value); });
    row("Power from", sel);
    const hidPower = TW && TW.hiddenNoteEl(pick.power.length - power.length);
    if (hidPower) b.appendChild(hidPower);
    const powerTwin = TW && TW.duplicateWarningEl(t.power || "", ctx.state && ctx.state.settings, st, (use) => useKept(t.power, use));
    if (powerTwin) { twinLines.push(powerTwin); holdTwin(powerTwin); }
    if (powerTwin) b.appendChild(powerTwin);
    const offRow = row("Off", off);
    showRow(offRow, !!t.power);
    const listStyle = "max-height:150px;overflow:auto;border:1px solid #1e3a2a;border-radius:6px;padding:4px 8px;min-width:240px";
    const list = el("div", { style: listStyle }), onlyList = el("div", { style: listStyle.replace("150px", "260px") }), onlyRow = [];
    const inTeam = (eid) => (t.bulbs || []).includes(eid), only = (eid) => (t.colour_only || []).find(c => c.light === eid);
    const bulbs = pick.bulbs.filter(([eid]) => inTeam(eid) || only(eid) || !dup(eid));
    const tick = (data, on, words, change) => {
      const cb = el("input", { type: "checkbox", ...data });
      cb.checked = on;
      cb.addEventListener("change", () => { change(cb.checked); edited(); drawLights(); });
      return el("label", { style: "display:flex;align-items:center;gap:6px;font-size:12px;color:#e2e8f0;cursor:pointer" }, [cb, el("span", {}, words)]);
    };
    // Each light is in the team one way: a bulb it switches, or a light that only shares its colour. Ticked in one list,
    // it leaves the other.
    function drawLights(){
      const at = [list, onlyList].map(n => n.scrollTop || 0);          // ticking one far down a long list stays there
      for (const n of [list, onlyList]) while (n.firstChild) n.removeChild(n.firstChild);
      if (!pick.bulbs.length) list.appendChild(el("div", { style: "font-size:12px;color:#94a3b8" }, "No colour lights found in Home Assistant yet."));
      for (const [eid, words] of bulbs) {
        if (!only(eid)) list.appendChild(tick({ "data-bulb": eid }, inTeam(eid), words, (on) => { t.bulbs = on ? [...(t.bulbs || []), eid] : (t.bulbs || []).filter(x => x !== eid); }));
        if (inTeam(eid)) continue;
        const c = only(eid);
        onlyList.appendChild(tick({ "data-colour-only": eid }, !!c, words, (on) => {
          t.colour_only = on ? [...(t.colour_only || []), { light: eid, power: "" }] : (t.colour_only || []).filter(x => x.light !== eid);
        }));
        if (!c) continue;
        const feed = document.createElement("select");
        feed.className = "select"; feed.setAttribute("data-colour-power", eid);
        feed.style.cssText = "flex:1;width:auto;min-width:150px;max-width:100%;margin:0;padding:4px 8px;font-size:12px";
        feed.appendChild(el("option", { value: "" }, "Always has power"));
        for (const [p, w] of pick.power) if (p !== eid && (p === c.power || !dup(p))) feed.appendChild(el("option", { value: p }, w));
        feed.value = c.power || "";
        feed.addEventListener("change", () => { c.power = feed.value; edited(); });
        onlyList.appendChild(el("div", { style: "display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin:2px 0 6px 22px;font-size:12px;color:#94a3b8" }, [el("span", {}, "Powered by"), feed]));
      }
      for (const n of onlyRow) showRow(n, !!(t.colour_only || []).length);
      [list, onlyList].forEach((n, i) => { n.scrollTop = at[i]; });
    }
    row("Its bulbs", list);
    const hidBulbs = TW && TW.hiddenNoteEl(pick.bulbs.length - bulbs.length);
    if (hidBulbs) b.appendChild(hidBulbs);
    for (const eid of [...(t.bulbs || []), ...(t.colour_only || []).flatMap(c => [c.light, c.power])].filter(Boolean)) {
      const w = TW && TW.duplicateWarningEl(eid, ctx.state && ctx.state.settings, st, (use) => useKept(eid, use));
      if (w) { twinLines.push(w); holdTwin(w); }
      if (w) b.appendChild(w);
    }
    row("Same colour, own on and off", onlyList);
    b.appendChild(el("div", { style: "font-size:11px;color:#94a3b8;margin-top:4px;line-height:1.45" }, ONLY_WHY));
    const bright = el("input", { type: "checkbox", "data-colour-brightness": "1" });
    bright.checked = t.colour_brightness === true;
    bright.addEventListener("change", () => { t.colour_brightness = bright.checked; });
    onlyRow.push(row("They follow the day's brightness too", bright));
    drawLights();
    const day = el("input", { type: "checkbox", "data-adaptive": "1" });
    day.checked = t.adaptive !== false;
    const curve = el("div", { style: "display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:4px 14px;margin-top:6px" });
    curve.hidden = !day.checked;
    day.addEventListener("change", () => { t.adaptive = day.checked; curve.hidden = !day.checked; });
    row("Follow the day", day);
    t.curve = { ...defaults, ...(t.curve || {}) };
    for (const [key, words, unit] of CURVE_ROWS) {
      const [lo, hi] = limits[key] || [1, 9000];
      const inp = el("input", { type: "number", class: "input", min: String(lo), max: String(hi), step: unit === "K" ? "50" : "1", value: String(t.curve[key]), "data-curve": key, style: "width:90px;box-sizing:content-box" });
      inp.addEventListener("change", () => { const v = Number(inp.value); if (Number.isFinite(v)) t.curve[key] = Math.max(lo, Math.min(hi, Math.round(v))); inp.value = String(t.curve[key]); });
      curve.appendChild(el("label", { style: "display:flex;align-items:center;justify-content:space-between;gap:8px;font-size:12px;color:#cbd5e1" }, [el("span", {}, words), el("span", {}, [inp, ` ${unit}`])]));
    }
    b.appendChild(curve);
    const l = t.id ? live[t.id] : null;
    if (l) {
      const missing = (l.missing || []).length ? ` No answer from: ${l.missing.join(", ")}.` : "";
      b.appendChild(el("div", { style: `font-size:11px;margin-top:6px;color:${l.phase === "failed" ? "#fbbf24" : "#94a3b8"}` }, `Now: ${PHASE[l.phase] || l.phase}.${missing}`));
    }
    const rm = el("button", { type: "button", class: "btn inline", "data-remove": "1", style: "margin-top:8px;font-size:12px" }, "Remove this team");
    rm.addEventListener("click", () => { edited(); teams.splice(i, 1); draw(); say("Removed here. Press Save to keep it."); });
    b.appendChild(rm);
    // Any change typed, picked or ticked in the team is an unsaved edit.
    for (const n of b.querySelectorAll("input")) { n.addEventListener("input", edited); n.addEventListener("change", edited); }
    for (const n of b.querySelectorAll("select")) n.addEventListener("change", edited);
    return b;
  }

  // "Use the Zigbee2MQTT one": the kept bulb or switch takes the duplicate's place in every team, and everywhere
  // else PadSpan keeps it (zigbee_twins.js useTwin), saved at once; the teams are read again.
  function useKept(eid, use){
    if (dirty) return;
    TW.useTwin(ctx.actions.wsCall, eid, use)
      .then((r) => { if (r && r.settings && ctx.state) ctx.state.settings = r.settings; return ctx.actions.wsCall("padspan_ha/power_teams_get", {}); })
      .then((r) => { take(r); say(TW.usedNow(((((ctx.hass && ctx.hass.states) || {})[use] || {}).attributes || {}).friendly_name || use)); },
            (e) => say(TW.useFailed(ctx.helpers && ctx.helpers.errorText ? ctx.helpers.errorText(e) : String((e && e.message) || e)), true));
  }
  // Without Advanced smart lighting (PadSpan Pro, the add-on or a Bright key): the teams already made, as they are, and
  // no way to make, change or remove one (power_teams_set refuses it). They keep switching as one light each.
  function lockedBox(t){
    const l = t.id ? live[t.id] : null;
    return el("div", { "data-team": t.id || "", style: "border:1px solid #1e3a2a;border-radius:8px;padding:8px 10px;margin-top:6px;font-size:12px;color:#cbd5e1" }, [
      el("div", { style: "font-weight:600;color:#e2e8f0" }, t.name || "A team"),
      el("div", { style: "color:#94a3b8;margin-top:2px" }, (t.power ? `Power: ${t.power}. ` : "No power source. ") + `Bulbs: ${(t.bulbs || []).join(", ") || "none"}.`
        + ((t.colour_only || []).length ? ` Same colour, own on and off: ${t.colour_only.map(c => c.light).join(", ")}.` : "")
        + (l ? ` Now: ${PHASE[l.phase] || l.phase}.` : "")),
    ]);
  }
  function draw(){
    twinLines = [];
    while (body.firstChild) body.removeChild(body.firstChild);
    if (!lighting) {
      teams.forEach((t) => body.appendChild(lockedBox(t)));
      body.appendChild(el("div", { "data-team-lighting": "locked", style: "font-size:11px;color:#94a3b8;margin-top:8px;line-height:1.5" },
        "Power teams are part of the Advanced smart lighting add-on" + (lightingPrice ? ` (${lightingPrice})` : "")
        + ", with PadSpan Pro: making, changing and removing a team, following the day, Sleep and the wake-up."
        + (teams.length ? " The teams already made keep switching: on, off, dimming, the power and each bulb." : "")));
      if (typeof onOffer === "function") onOffer();
      if (addonsUrl) {
        const get = el("a", { "data-team-lighting": "offer", href: addonsUrl, target: "_blank", rel: "noopener",
          style: "display:inline-block;margin-top:6px;font-size:12px;font-weight:700;color:#fbbf24" }, "Get Advanced smart lighting");
        if (typeof onBuy === "function") get.addEventListener("click", () => onBuy());
        body.appendChild(get);
      }
      return;
    }
    if (!teams.length) body.appendChild(el("div", { style: "font-size:12px;color:#94a3b8" }, "No team yet."));
    teams.forEach((t, i) => body.appendChild(teamBox(t, i)));
    if (!admin) { body.appendChild(el("div", { style: "font-size:11px;color:#94a3b8;margin-top:6px" }, "An administrator makes and changes teams.")); return; }
    const add = el("button", { type: "button", class: "btn inline", "data-add": "1", style: "margin-top:8px" }, "+ Add a team");
    add.addEventListener("click", () => { edited(); teams.push({ name: "", power: "", bulbs: [], off: "bulbs", adaptive: true, curve: { ...defaults } }); draw(); });
    const save = el("button", { type: "button", class: "btn", "data-save": "1", style: "margin:8px 0 0 8px" }, "Save");
    save.addEventListener("click", async () => {
      try {
        take(await ctx.actions.wsCall("padspan_ha/power_teams_set", { teams }));
        say(teams.length ? "Saved. Each team is now a light in Home Assistant, under its name: give it its room there, then place it on the map." : "Saved.");
      } catch (e) { say("Could not save: " + String((e && e.message) || e), true); }
    });
    body.appendChild(el("div", {}, [add, save]));
  }
  function take(r){
    dirty = false;                                  // what the teams are now, as read or as saved
    teams = JSON.parse(JSON.stringify((r && r.teams) || []));
    live = (r && r.live) || {}; defaults = (r && r.defaults) || {}; limits = (r && r.limits) || {};
    lighting = !(r && r.lighting === false);
    draw();
  }
  // Read only when asked for: Settings draws this page often, and most houses have no team.
  const open = el("button", { type: "button", class: "btn inline", "data-open": "1" }, "Show power teams");
  open.addEventListener("click", () => {
    open.remove();
    Promise.resolve(ctx.actions.wsCall("padspan_ha/power_teams_get", {})).then(take, (e) => say("Could not read the teams: " + String((e && e.message) || e), true));
  });
  body.appendChild(open);
  return box;
}
