// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The Atlas regrouped: five homes (the interface review of 2026-12-24, its proposal; the owner's pick of 2026-12-24:
// a new arrangement behind the layout switch, off for every house, tried on his house first). Every control of the
// Atlas and of Live Aboard is one of five kinds, and each kind has one home:
//
//   the map's edge  which floor, Flat or 3D, − Fit +, Go to ▾; in 3D also Walls ▾ and the camera's angles
//   Layers          everything that decides what is drawn: ready-made sets, show only one kind, the lines in groups
//   Scenes          what changes the house now: Vacation Mode, scenes, whole-house presets
//   Announce        speak in a room (as the rail's 📢 always did)
//   This screen     what a tap does, the cards and buttons, the look, the layout of the picture, full screen, hiding
//                   the controls, How it works, and the doors out (whole-house settings, editing, PadSpan)
//
// This file draws the arrangement only. Every action is the host's (lights_map.js hands them in: the same functions the
// rail and classic layouts call, and Live Aboard's own through its slot), every tick is a line of the per-screen list
// (the 3D view's ⋯ list module: the same keys, kept where they always were), and nothing here is kept but plain words on the
// host's view (which panel is open, the rail hidden): never a node (a card the poll drops leaves nothing behind).
// Loaded only where a screen shows this arrangement (lights_map.js host.layoutHomes); off, it is never asked for.
// Asked for again after a failed download under its own address with &retry=n (lights_map.js homesModule): the panel's
// words it asks for under the page's stamp (_shared), the one copy the page holds (lights_map.js has it at load).
// Its words are its own (i18n.js within, entries "homes|English"): what it draws and what the host builds for it ask for
// them first, so an old layout's control with the same English keeps its word.
// i18n context: homes
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const I18N = await import(`./i18n.js${_shared}`);
const own = (fn) => (typeof fn === "function" ? (...a) => I18N.within("homes", () => fn(...a)) : fn);
const t = own(I18N.t);
/** The host as this file uses it: what builds words (the lists, the rows, the menus, a panel's parts) runs with this
 *  layout's words; the presses (a floor, a set, a tick) do not, so what they draw elsewhere keeps its own. */
const ownWords = (o, names) => (o ? Object.assign({ ...o }, ...names.map(n => ({ [n]: own(o[n]) }))) : o);
const withExtra = (o) => (o && o.extra ? { ...o, extra: ownWords(o.extra, Object.keys(o.extra)) } : o);
const ownHost = (h) => ({
  ...ownWords(h, ["floors", "go", "menuRows"]),
  la3d: ownWords(h.la3d, ["why"]),
  walls: own(() => ownWords(h.walls(), ["items"])),
  layers: own(() => withExtra(ownWords(h.layers(), ["row", "tip"]))),
  scenes: own(() => ownWords(h.scenes(), ["vacation", "tiles"])),
  screen: own(() => withExtra(ownWords(h.screen(), ["row"]))),
});

/** The homes on the rail, in order: [name, words, icon path]. Announce only where the house has it. */
export const HOMES = [
  ["layers", () => t("Layers"), "M-13,-4 L0,-11 13,-4 0,3Z M-13,3 L0,10 13,3"],
  ["scenes", () => t("Scenes"), "M0,-12 3.5,-3.5 12,-3 5.5,2.5 7.5,11 0,6.5 -7.5,11 -5.5,2.5 -12,-3 -3.5,-3.5Z"],
  ["announce", () => t("Announce"), "M-11,-4 -4,-4 7,-11 7,11 -4,4 -11,4Z"],
  ["screen", () => t("This screen"), "M-13,-10 H13 V6 H-13Z M-6,11 H6"],
];
/** The opt-in report's words (telemetry.py ATLAS_HOMES_EVENTS holds the same): a home opened by its rail button, a set
 *  picked. Closed lists, never a name. */
export const HOME_NAMES = HOMES.map(h => h[0]);
export const SET_NAMES = ["everyday", "lights", "comfort", "security", "cleaning", "everything"];

/** Each line the panels draw, in its home: [home, group]. The ONE list (the panels draw from it, homes-mapping.md's
 *  table of lines is held to it, and tests/test_atlas_homes.py walks the old layouts' lines and buttons against it):
 *  every line of the per-screen list (its SHOW_ITEMS, the key unchanged) and the lines the host adds beside it
 *  (OWN_LINES). Glass walls and the roof are Walls ▾ on the map's edge (3D). */
export const LINE_HOMES = {
  lights: ["layers", "lights"], glow: ["layers", "lights"], strips: ["layers", "lights"], fans: ["layers", "lights"],
  motion_sensors: ["layers", "sensors"], motion_rooms: ["layers", "sensors"], motion_reach: ["layers", "sensors"],
  readouts: ["layers", "sensors"], ripple_links: ["layers", "sensors"], alarms: ["layers", "sensors"],
  doors: ["layers", "openings"], windows: ["layers", "openings"], covers: ["layers", "openings"], locks: ["layers", "openings"],
  railings: ["layers", "openings"],
  people: ["layers", "people"], tags: ["layers", "people"], radios: ["layers", "people"], trails: ["layers", "people"],
  codes: ["layers", "people"],
  furniture: ["layers", "house"], devices: ["layers", "house"], stairs: ["layers", "house"], scan_furniture: ["layers", "house"],
  room_names: ["layers", "house"], room_outlines: ["layers", "house"],
  rain: ["layers", "weather"],
  light_taps: ["screen", "taps"], light_buttons: ["screen", "taps"], room_switch: ["screen", "taps"],
  scenes: ["screen", "cards"], room_controls: ["screen", "cards"], energy: ["screen", "cards"], room_climate: ["screen", "cards"],
  room_shades: ["screen", "cards"], robot_vacuum: ["screen", "cards"], robot_button: ["screen", "cards"],
  emergency_button: ["screen", "cards"], visitors: ["screen", "cards"], room_row: ["screen", "cards"],
  theme: ["screen", "look"], forest: ["screen", "look"], floor_outlines: ["screen", "look"],
  edgecut: ["screen", "layout"], puzzle: ["screen", "layout"], other_floors: ["screen", "layout"], explode: ["screen", "layout"],
  glass_walls: ["edge", "walls"], roof: ["edge", "walls"],
};
/** The lines the host adds beside the per-screen list's: Live Aboard's ⇕ Explode (its own pref, padspan_la3d_explode). */
export const OWN_LINES = ["explode"];
/** The groups of each panel, in order. */
export const GROUPS = {
  layers: [["lights", () => t("Lights")], ["sensors", () => t("Motion and sensors")], ["openings", () => t("Doors, windows and locks")],
           ["people", () => t("People and tags")], ["house", () => t("The house")], ["weather", () => t("Weather")]],
  screen: [["taps", () => t("What a tap does")], ["cards", () => t("Cards and buttons")], ["look", () => t("Look")],
           ["layout", () => t("Layout of the picture")]],
};
/** The lines a set writes (Layers' drawing lines): every one, so a set reads the same in flat and in 3D. */
export const SET_KEYS = ["lights", "glow", "strips", "fans", "motion_sensors", "motion_rooms", "motion_reach", "readouts",
  "ripple_links", "doors", "windows", "covers", "locks", "railings", "people", "tags", "radios", "codes", "furniture",
  "devices", "stairs", "scan_furniture", "room_names", "room_outlines", "rain"];
const ON = (keys) => Object.fromEntries(SET_KEYS.map(k => [k, keys.includes(k)]));
/** The ready-made sets: {name: {lines: {key: on} | null (every line at its default), heat: "off" | "first"}}.
 *  Everyday is what a screen nobody changed shows (every line at its default, the heat map off). */
export const SETS = {
  everyday: { words: () => t("Everyday"), about: () => t("Every line as the house's settings say"), lines: null, heat: "off" },
  lights: { words: () => t("Lights"), about: () => t("Lights, doors, windows and furniture, no sensors"), heat: "off",
    lines: ON(["lights", "glow", "strips", "fans", "doors", "windows", "railings", "people", "codes", "furniture", "devices", "stairs", "room_names",
      "room_outlines", "rain"]) },
  comfort: { words: () => t("Comfort"), about: () => t("Lights and temperatures, with the heat map"), heat: "first",
    lines: ON(["lights", "strips", "fans", "readouts", "doors", "windows", "railings", "people", "furniture", "devices", "stairs", "room_names",
      "room_outlines", "rain"]) },
  security: { words: () => t("Security"), about: () => t("Motion, doors, windows, locks, people and tags"), heat: "off",
    lines: ON(["lights", "motion_sensors", "motion_rooms", "motion_reach", "ripple_links", "doors", "windows", "covers", "locks", "railings", "people",
      "tags", "radios", "stairs", "room_names", "room_outlines", "rain"]) },
  cleaning: { words: () => t("For cleaning"), about: () => t("Rooms, doors and furniture (from scans too), people and tags"), heat: "off",
    lines: ON(["lights", "doors", "railings", "people", "tags", "furniture", "stairs", "scan_furniture", "room_names", "room_outlines"]) },
  everything: { words: () => t("Everything"), about: () => t("Every line on, with the heat map"), heat: "first", lines: ON(SET_KEYS) },
};
/** This screen's own lines, kept beside the sets (review C-2: a set wiped them with no way back): "My own" brings them
 *  back; the opt-in report's word for it is atlas_set:own. */
export const OWN = "own";
export const OWN_WORDS = { words: () => t("My own"), about: () => t("Your own lines on this screen, kept when you pick a set") };

const CSS = `
.lv-mapcard.lv-homes{--lv-rail-w:84px;--lv-rail-h:72px}
:host([data-touch]) .lv-mapcard.lv-homes{--lv-rail-w:88px;--lv-rail-h:76px}
.lv-mapcard.lv-homes.lv-homes-hidden > .lv-stage,.lv-mapcard.lv-homes.lv-homes-hidden > .la3d{width:100%;margin-left:0}
.lv-mapcard.lv-homes .lv-alone-anchor > .lv-alone-full,.lv-mapcard.lv-homes .lv-alone-anchor > .lv-alone-solo{display:none!important}
.lv-homes-rail{gap:8px;padding:10px 0}
.lv-homes-rail > .lv-railbtn{width:calc(var(--lv-rail-w) - 12px);min-height:56px;gap:4px;padding:6px 2px}
:host([data-touch]) .lv-mapcard.lv-display.lv-homes .lv-homes-rail > .lv-railbtn.lv-railbtn,:host([data-wall]) .lv-mapcard.lv-display.lv-homes .lv-homes-rail > .lv-railbtn.lv-railbtn{min-height:64px}
.lv-homes-rail .lv-railicon svg{display:block;width:22px;height:22px}
.lv-homes-rail .lv-railword{font-size:12px;line-height:1.15}
.lv-homes-rail:not(.hidden) > .lv-homes-show{display:none}
/* Hidden, the one way back (› Controls) is finger-sized (the rail layout's is 32 px), under Live Aboard's compass. */
.lv-mapcard.lv-homes > .lv-homes-rail.hidden{padding-top:72px}
:host .lv-mapcard.lv-display.lv-homes > .lv-homes-rail.hidden > .lv-railbtn.lv-homes-show{width:48px;height:48px;min-width:48px;min-height:48px}
:host([data-touch]) .lv-mapcard.lv-display.lv-homes > .lv-homes-rail.hidden > .lv-railbtn.lv-homes-show,:host([data-wall]) .lv-mapcard.lv-display.lv-homes > .lv-homes-rail.hidden > .lv-railbtn.lv-homes-show{width:56px;height:56px;min-width:56px;min-height:56px}
.lv-homes-edge,.lv-homes-foot,.lv-homes-panel,.lv-homes-menu{font:13px/1.3 system-ui,"Segoe UI",Roboto,sans-serif;color:#e2e8f0;box-sizing:border-box}
.lv-homes-edge{position:absolute;right:12px;top:100px;z-index:6;width:156px;display:flex;flex-direction:column;gap:8px}
/* The reset weighs nothing (:where), so each control's own class (its size, its look) wins over it. */
:where(.lv-homes-edge,.lv-homes-foot,.lv-homes-panel,.lv-homes-menu) button{all:unset;box-sizing:border-box;cursor:pointer}
.lv-homes-box{border-radius:14px;background:rgba(6,14,9,.9);border:1px solid rgba(120,190,155,.26);box-shadow:0 6px 18px rgba(0,0,0,.4);overflow:hidden}
.lv-homes-floors{display:flex;flex-direction:column;padding:4px}
.lv-homes-floor{display:flex;align-items:center;gap:8px;min-height:44px;padding:0 8px;border-radius:10px;font-weight:600;font-size:14px}
.lv-homes-floor[aria-pressed="true"]{background:rgba(45,106,79,.92)}
.lv-homes-floor:hover,.lv-homes-floor:focus-visible{background:rgba(82,183,136,.16)}
.lv-homes-floor[aria-pressed="true"]:hover{background:rgba(45,106,79,.92)}
.lv-homes-fb{flex:none;width:26px;height:26px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;font-weight:800;font-size:14px;color:#08110d}
.lv-homes-fn{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.lv-homes-floor .lv-dot{position:static;flex:none;font-size:12px;min-width:20px;height:20px;line-height:20px;padding:0 5px;box-sizing:border-box;text-align:center;border-radius:10px}
.lv-homes-all{justify-content:center;color:#b9d3c6}
.lv-homes-seg,.lv-homes-mseg{display:flex;gap:0;padding:3px}
:is(.lv-homes-seg,.lv-homes-mseg) > button{flex:1;min-height:44px;min-width:44px;display:flex;align-items:center;justify-content:center;border-radius:10px;font-weight:700;font-size:14px;color:#b9d3c6}
:is(.lv-homes-seg,.lv-homes-mseg) > button[aria-pressed="true"]{background:rgba(45,106,79,.92);color:#fff}
.lv-homes-seg > button[aria-disabled="true"]{opacity:.45}
:is(.lv-homes-seg,.lv-homes-mseg) > button:is(:hover,:focus-visible){background:rgba(82,183,136,.16)}
:is(.lv-homes-seg,.lv-homes-mseg) > button + button{margin-left:8px}
.lv-homes-zoom > button:first-child,.lv-homes-zoom > button:last-child{font-size:22px;font-weight:600;color:#e2e8f0}
/* − Fit +: 4 px between, so a language's Fit (Ajuster) keeps its button's 44 px and more. */
.lv-homes-zoom > button + button{margin-left:4px}
.lv-homes-why{padding:6px 10px 8px;font-size:12px;line-height:1.3;color:#cbd5e1}
.lv-homes-btn{display:flex;align-items:center;justify-content:center;gap:6px;min-height:44px;width:100%;padding:0 14px;font-weight:700;font-size:14px}
.lv-homes-btn:hover,.lv-homes-btn:focus-visible,.lv-homes-btn[aria-expanded="true"]{background:rgba(45,106,79,.6)}
.lv-homes-foot{position:absolute;left:0;bottom:0;z-index:6;display:flex;gap:8px;align-items:stretch}
.lv-homes-foot .lv-homes-seg > button{padding:0 12px;white-space:nowrap}
.lv-homes-panel{position:absolute;left:var(--lv-rail-w);top:0;bottom:0;z-index:7;width:min(470px,calc(100% - var(--lv-rail-w) - 190px));
  min-width:260px;display:flex;flex-direction:column;background:#060e09;border-right:1px solid rgba(120,190,155,.3);
  box-shadow:12px 0 32px rgba(0,0,0,.5)}
.lv-homes-head{display:flex;align-items:center;gap:10px;padding:10px 8px 8px 16px;border-bottom:1px solid rgba(120,190,155,.16)}
.lv-homes-head b{font-size:20px;font-weight:700}
.lv-homes-head span{flex:1;text-align:right;color:#8fb3a2;font-size:12px}
.lv-homes-x{min-width:44px;height:44px;border-radius:10px;text-align:center;line-height:44px;font-size:18px;color:#94a3b8}
.lv-homes-x:hover,.lv-homes-x:focus-visible{background:rgba(255,255,255,.08);color:#e2e8f0}
.lv-homes-body{flex:1 1 auto;min-height:0;overflow:auto;padding:4px 12px 10px;overscroll-behavior:contain;-webkit-overflow-scrolling:touch}
.lv-homes-sec{padding:10px 0 2px}
.lv-homes-sec > i{display:flex;align-items:baseline;gap:8px;font-style:normal;padding:4px 4px 6px;font-size:12px;font-weight:700;letter-spacing:.06em;
  text-transform:uppercase;color:#8fb3a2}
.lv-homes-sec > i > small{margin-left:auto;font-size:12px;font-weight:600;letter-spacing:0;text-transform:none}
.lv-homes-chips{display:flex;flex-wrap:wrap;gap:8px;padding:0 2px}
.lv-homes-chip{min-height:44px;display:inline-flex;align-items:center;gap:6px;padding:0 14px;border-radius:22px;font-weight:600;font-size:14px;
  background:#13221c;border:1px solid #2a4038}
.lv-homes-chip[aria-pressed="true"]{background:#1f5c47;border-color:#3ecfa0}
.lv-homes-chip .lv-chipn{font-size:12px;opacity:.8}
.lv-homes-row{display:flex;align-items:flex-start;gap:8px;border-radius:10px}
.lv-homes-row:hover{background:rgba(82,183,136,.08)}
.lv-homes-tick{flex:1;min-width:0;display:flex;align-items:center;gap:12px;min-height:48px;padding:4px 6px;border-radius:10px}
.lv-homes-tick:focus-visible{outline:2px solid #52b788}
.lv-homes-box2{flex:none;width:24px;height:24px;border-radius:6px;border:2px solid #64748b;box-sizing:border-box;display:flex;align-items:center;
  justify-content:center;font:900 15px/1 system-ui,sans-serif;color:#071008}
.lv-homes-tick[aria-checked="true"] .lv-homes-box2{background:#52b788;border-color:#52b788}
.lv-homes-tick[aria-checked="true"] .lv-homes-box2::before{content:"✓"}
.lv-homes-tick[aria-disabled="true"]{cursor:default}
.lv-homes-tick[aria-disabled="true"] .lv-homes-box2{background:#3f5a4b;border-color:#3f5a4b}
.lv-homes-tick.lv-homes-not .lv-homes-box2{background:none;border:2px dashed #475569}
.lv-homes-name{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px;font-weight:600;font-size:15px}
.lv-homes-tick[aria-checked="false"] .lv-homes-name{color:#a6b8b0}
.lv-homes-where{font-size:12px;font-weight:700;color:#7dd3fc;padding:1px 6px;border-radius:6px;border:1px solid rgba(125,211,252,.35)}
.lv-homes-hint{display:block;font-size:12px;line-height:1.35;color:#94a3b8;margin-top:2px}
.lv-homes-link{flex:none;min-height:44px;min-width:44px;display:inline-flex;align-items:center;justify-content:center;padding:0 8px;border-radius:8px;
  font-size:12px;font-weight:700;color:#7dd3fc;white-space:nowrap}
.lv-homes-link:hover,.lv-homes-link:focus-visible{background:rgba(125,211,252,.12)}
.lv-homes-setup{margin:-2px 6px 6px 42px;padding:6px 6px 6px 10px;border-radius:9px;background:rgba(251,191,36,.08);border:1px solid rgba(251,191,36,.28);
  font-size:12px;color:#fde68a;display:flex;align-items:center;gap:8px}
.lv-homes-setup span{flex:1;min-width:0}
.lv-homes-setup button{flex:none;min-height:44px;padding:0 12px;border-radius:8px;font-weight:700;color:#071008;background:#fbbf24;display:inline-flex;align-items:center}
.lv-homes-state{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-height:44px;padding:4px 6px;font-size:13px;color:#cbd5e1}
.lv-homes-state b{color:#e2e8f0}
.lv-homes-act{min-height:44px;display:inline-flex;align-items:center;padding:0 14px;border-radius:10px;font-weight:700;font-size:14px;
  background:rgba(82,183,136,.14);border:1px solid rgba(82,183,136,.4)}
.lv-homes-act:hover,.lv-homes-act:focus-visible{background:rgba(82,183,136,.26)}
.lv-homes-act[aria-disabled="true"]{opacity:.45;cursor:default}
.lv-homes-acts{display:flex;flex-wrap:wrap;gap:8px;padding:6px 2px}
.lv-homes-door{display:flex;align-items:center;min-height:44px;padding:0 6px;border-radius:10px;font-weight:600;font-size:14px;color:#7dd3fc}
.lv-homes-door:hover,.lv-homes-door:focus-visible{background:rgba(125,211,252,.1)}
.lv-homes-note{padding:4px 6px;font-size:12px;color:#94a3b8;line-height:1.4}
.lv-homes-reach{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px;margin:6px 2px 2px;padding:6px 8px;border-radius:8px;font-size:12px;line-height:1.4;
  color:#fde68a;background:rgba(251,191,36,.08);border:1px solid rgba(251,191,36,.28)}
.lv-homes-reach b{font-weight:800;letter-spacing:.02em}
.lv-homes-tip{margin:8px 0 2px;padding:8px 10px;border-radius:10px;background:rgba(82,183,136,.08);border:1px solid rgba(82,183,136,.25);
  font-size:13px;line-height:1.4;color:#cbd5e1;display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.lv-homes-tip > span{flex:1 1 240px;min-width:0}
.lv-homes-tip b{color:#8ee5b4}
.lv-homes-tip button{min-height:44px;display:inline-flex;align-items:center;padding:0 12px;border-radius:8px;font-weight:700;color:#94a3b8}
.lv-homes-tip .lv-homes-tipgo{color:#071008;background:#52b788}
.lv-homes-row.lv-homes-point{outline:2px solid #52b788;outline-offset:-2px}
.lv-homes-foot2{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:8px 12px 10px;border-top:1px solid rgba(120,190,155,.18)}
.lv-homes-panel .lv-presetbar{margin:4px 0;padding:6px 0;border:none;background:none;flex-wrap:wrap}
.lv-homes-panel :is(.lv-act,.lv-select,input.lv-preset-name){min-height:44px;font-size:13px;box-sizing:border-box}
.lv-homes-panel .lv-ctrlgroup{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:4px 0}
.lv-homes-panel :is(.lv-lbl,.lv-val,.lv-status){font-size:12px}
.lv-homes-panel .psc-row,.lv-homes-panel .psc-tiles{position:static}
.lv-homes-menu{position:fixed;z-index:8;min-width:200px;max-width:min(340px,calc(100% - 24px));overflow:auto;padding:6px;border-radius:12px;
  background:rgba(6,14,9,.97);border:1px solid rgba(120,190,155,.3);box-shadow:0 12px 32px rgba(0,0,0,.55)}
.lv-homes-menu hr{border:none;border-top:1px solid rgba(120,190,155,.18);margin:4px 2px}
.lv-homes-mrow{display:flex;gap:8px}
.lv-homes-mrow > button:first-child{flex:1;min-width:0;display:flex;align-items:center;gap:8px;min-height:44px;padding:0 10px;border-radius:9px;font-size:14px}
.lv-homes-mrow > button:first-child:hover,.lv-homes-mrow > button:first-child:focus-visible{background:rgba(82,183,136,.16)}
.lv-homes-mrow > button[aria-checked="true"]{background:rgba(45,106,79,.85)}
.lv-homes-msw{flex:none;width:18px;height:18px;border-radius:5px;border:1px solid rgba(255,255,255,.25)}
.lv-homes-mx{min-width:44px;min-height:44px;display:inline-flex;align-items:center;justify-content:center;border-radius:9px;color:#94a3b8}
.lv-homes-mhead{padding:8px 10px 2px;font-size:12px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:#8fb3a2}
.lv-homes-mnote{padding:4px 10px;font-size:12px;color:#94a3b8}
/* Full screen (the flat map's, atlas_screen.js, or Live Aboard's cover): the rail, the edge, the foot row and a panel are
   laid over the box it covers by place() (fullPlace), on every form; a menu is over every cover. */
.lv-homes-menu{z-index:49}
:host([data-wall]) .lv-homes-edge,:host([data-wall]) .lv-homes-foot,:host([data-wall]) .lv-homes-panel,:host([data-wall]) .lv-homes-menu{zoom:var(--wall-ctl,var(--wall-ui,1))}
@media(max-width:600px){
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-rail:not(.hidden){position:relative;inset:auto;width:auto;height:var(--lv-rail-h);flex-direction:row;
    justify-content:space-around;padding:4px 4px;border-right:none;border-top:1px solid rgba(120,190,155,.18);overflow:visible}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-rail:not(.hidden) > .lv-railbtn{flex:1;width:auto;min-width:44px;min-height:calc(var(--lv-rail-h) - 8px)}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-rail.hidden{position:absolute;left:0;bottom:var(--lv-homes-foot,0px);top:auto}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-stage,.lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .la3d{width:100%;margin-left:0}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-panel{left:0;right:auto;top:auto;bottom:var(--lv-homes-sheet-b,0px);width:auto;min-width:0;
    max-height:var(--lv-homes-sheet-h,70%);border-right:none;border-top:1px solid rgba(120,190,155,.3);border-radius:16px 16px 0 0;box-shadow:0 -12px 32px rgba(0,0,0,.5)}
  /* A phone: the map's right is the alarm dial's and the robovac button's (72 px each on a map about 420 px tall) and
     its left has the floor badges, so the edge is a row in the card's flow under the map, above the rail's row: the
     floors folded into one button, Flat | 3D, − Fit +, Go to. Nothing of it lies over the map. */
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge{position:relative;inset:auto;top:auto!important;width:auto;flex-direction:row;
    flex-wrap:nowrap;justify-content:space-between;align-items:center;gap:6px;padding:6px 6px;z-index:auto}
  /* One row (the review's Choice 7: Go to ▾ wrapped alone onto a second): the boxes as tight as their 44 px targets
     let them be (and on a narrow phone, below). */
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge > .lv-homes-box{flex:none}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge :is(.lv-homes-floors,.lv-homes-seg){padding:0}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge .lv-homes-btn{padding:0 8px;width:auto;white-space:nowrap}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge .lv-homes-seg > button{white-space:nowrap;padding:0 6px}
  /* Any phone from 360 px, in every language: one row wherever it fits (the owner's pick), its boxes 2 px apart and the
     floor's button giving way first (its name cut short, never under 44 px); only what still does not fit takes a
     second row, and then two even rows (the floors and Flat | 3D, then − Fit + and Go to ▾: place() marks it
     lv-homes-two), never one button alone. The words and the 44 px targets stay. */
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge{gap:2px;padding:6px 2px}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge > .lv-homes-floors{flex:0 1 auto;min-width:44px;overflow:hidden}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge .lv-homes-floors > .lv-homes-floor{max-width:100%;min-width:44px;overflow:hidden}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge.lv-homes-two{flex-wrap:wrap;justify-content:space-evenly;row-gap:6px}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge.lv-homes-two::after{content:"";flex-basis:100%;order:1}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge.lv-homes-two > :is(.lv-homes-zbox,.lv-homes-gbox){order:2}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-edge .lv-homes-floor{min-width:44px;justify-content:center;padding:0 6px;gap:4px}
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .lv-homes-foot{position:relative;inset:auto;justify-content:center;padding:0 6px 6px;z-index:auto}
  /* Live Aboard leaves room for the rail layout's row on a phone (its .lv-rail ~ .la3d rule); here the rows come after
     the view, so the same room is left for them (the edge's row and the rail's, as measured: --lv-homes-rows). */
  .lv-mapcard.lv-display.lv-homes:not(.lv-wall) > .la3d{width:100%;margin-left:0;height:calc(100vh - 175px - var(--lv-homes-rows, 136px))}
  .lv-homes-floor{font-size:13px;gap:6px;padding:0 6px}
}`;

const SVG_NS = "http://www.w3.org/2000/svg";
/** The rail's icon: a small path drawn in the button's own colour. */
function iconOf(doc, d){
  const span = doc.createElement("span");
  span.className = "lv-railicon";
  span.setAttribute("aria-hidden", "true");
  const svg = doc.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "-14 -14 28 28");
  const p = doc.createElementNS(SVG_NS, "path");
  p.setAttribute("d", d);
  for (const [k, v] of [["fill", "none"], ["stroke", "currentColor"], ["stroke-width", "2.4"], ["stroke-linejoin", "round"]]) p.setAttribute(k, v);
  svg.appendChild(p);
  span.appendChild(svg);
  return span;
}

/** Long lists fold (review C-4: lists grouped at about eight). In a list of a menu's items (Go to ▾'s rooms, This
 *  screen's looks), a group under its head with more than FOLD rows shows as one row with its head, how many and the
 *  one picked in it ("▸ Showcase themes · Forest (14)"); a tap opens it in place, its rows under it, and closes it again.
 *  open: the heads opened (a Set of their words), toggle(head). Returns {items, folds: [{head, open}] in order}. */
export const FOLD = 8;
export function foldItems(items, open, toggle){
  const list = items || [], out = [], folds = [];
  for (let i = 0; i < list.length;) {
    const it = list[i];
    if (!it || !it.head) { out.push(it); i++; continue; }
    let j = i + 1;
    while (j < list.length && list[j] && !list[j].head) j++;            // its rows: to the next head or line
    const rows = list.slice(i + 1, j), n = rows.filter(r => r && !r.note && !r.head).length;
    i = j;
    if (n <= FOLD) { out.push(it, ...rows); continue; }
    const on = open.has(it.head), pick = rows.find(r => r && r.on && r.text);
    out.push({ text: `${on ? "▾" : "▸"} ${it.head}${!on && pick ? ` · ${pick.text}` : ""} (${n})`, act: () => toggle(it.head), data: "homes-fold" });
    folds.push({ head: it.head, open: on });
    if (on) out.push(...rows);
  }
  return { items: out, folds };
}
/** After menuRows drew foldItems' rows into `box`: each fold row says it opens and closes (aria-expanded). */
export function markFolds(box, folds){
  const rows = box && typeof box.querySelectorAll === "function" ? box.querySelectorAll("[data-homes-fold]") : [];
  [...rows].forEach((b, i) => { const f = folds[i]; if (f) { b.setAttribute("aria-expanded", String(f.open)); b.setAttribute("data-homes-fold", f.head); } });
}
/** The heads opened in this card's lists (plain words on the host's view, kept across a redraw), and the press that opens
 *  or closes one. */
export function foldsOf(view){
  const open = new Set(Array.isArray(view.homesFolds) ? view.homesFolds : []);
  return { open, toggle: (head) => { if (open.has(head)) open.delete(head); else open.add(head); view.homesFolds = [...open]; } };
}

/** Does every line set `name` names read as it says (Everyday: no line changed), the heat map too? */
export function setReads(name, over, resolved, heat, firstHeat){
  const s = SETS[name];
  if (!s || (heat || null) !== (s.heat === "first" ? firstHeat || null : null)) return false;
  if (s.lines === null) return !SET_KEYS.some(k => over && typeof over[k] === "boolean");
  return SET_KEYS.every(k => !!resolved[k] === s.lines[k]);
}
/** The current set: the first whose lines read as it says, else null. */
export function setNow(over, resolved, heat, firstHeat){
  return SET_NAMES.find(name => setReads(name, over, resolved, heat, firstHeat)) || null;
}

/**
 * The arrangement on `card` (the map card, lights_map.js), drawn from `h`, the host's:
 *   el, doc, view (the persistent view: .homes the open panel, .railHidden), wall, phone(), count(name),
 *   announce: null | fn, floors() → null | {items: [{idx, n, name, color, dot}] top first, at}, pickFloor(idx),
 *   la3d: null | {on(), why(), pick(on), retry()}, zoom: {out(), fit(), in(), pct()},
 *   go() → menu items, walls() → null | {label, items}, camera() → null | {tilted(), top(), turn()},
 *   layers() → {sets, kinds, heat, groups, reset}, scenes() → {vacation, tiles, house}, screen() → {...},
 *   freePlace(self, w, h, area, places), menu(anchor, items) (optional: Live Aboard's own)
 * Returns {paint(h), open(name), close(), get isOpen, dispose()}.
 */
export function mountHomes(card, h0){
  let h = ownHost(h0);
  const doc = card.ownerDocument || document;
  const d = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined && text !== null) n.textContent = String(text); return n; };
  const btn = (cls, text, onclick, title) => {
    const b = d("button", cls, text);
    b.type = "button";
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    if (onclick) b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); onclick(e); });
    return b;
  };
  const style = d("style");
  style.textContent = CSS;
  card.appendChild(style);
  card.classList.add("lv-homes");

  // ── the rail: four homes with their words ───────────────────────────────
  const rail = d("div", "lv-rail lv-homes-rail" + (h.view.railHidden ? " hidden" : ""));
  rail.setAttribute("data-homes-rail", "");
  const railBtns = [];
  for (const [name, words, path] of HOMES) {
    if (name === "announce" && !h.announce) continue;
    const b = btn("lv-railbtn", null, () => press(name), words());
    b.setAttribute("data-home", name);
    b.removeAttribute("aria-label");
    b.append(iconOf(doc, path), d("span", "lv-railword", words()));
    if (name !== "announce") b.setAttribute("aria-haspopup", "dialog");
    railBtns.push(b);
    rail.appendChild(b);
  }
  // Hidden (This screen → Hide the controls): one button brings them back, the rail's own hidden form.
  const show = btn("lv-railbtn lv-homes-show", null, () => hide(false), t("Show the controls"));
  show.append(d("span", "lv-railicon", "›"), d("span", "lv-railword", t("Controls")));
  rail.appendChild(show);

  // ── the map's edge ───────────────────────────────────────────────────────
  // Before the rail in the card: on a phone both are rows in the card's flow under the map (the edge, then the rail).
  const edge = d("div", "lv-homes-edge");
  edge.setAttribute("data-homes-edge", "");
  const foot = d("div", "lv-homes-foot");
  foot.setAttribute("data-homes-foot", "");
  card.appendChild(edge);
  card.appendChild(foot);
  card.appendChild(rail);

  let panel = null, panelName = null, menu = null, menuFrom = null, off = null, compact = false, compactAt = false;
  const stop = (e) => { if (e && e.stopPropagation) e.stopPropagation(); };
  for (const n of [rail, edge, foot]) for (const ev of ["pointerdown", "pointerup", "wheel", "dblclick"]) n.addEventListener(ev, stop);
  // A press in progress on any control of the arrangement is never swallowed by a repaint: while a finger or the mouse
  // is down on one, a repaint asked for (the poll, Live Aboard) waits, and comes once the press has landed (its click).
  let pressing = false, owed = false, pressTimer = null;
  const ours = (e) => { const path = e.composedPath ? e.composedPath() : []; return [rail, edge, foot, panel, menu].some(n => n && path.includes(n)); };
  const pressEnd = () => {
    clearTimeout(pressTimer); pressTimer = null;
    if (!pressing) return;
    pressing = false;
    if (owed) { owed = false; paint(); }
  };
  card.addEventListener("pointerdown", (e) => {
    if (!ours(e)) return;
    pressing = true;
    clearTimeout(pressTimer);
    pressTimer = setTimeout(pressEnd, 1500);                 // a press with no click (a drag away): let go anyway
  }, true);
  // After the click's own handlers (they may draw the panel themselves): a moment later.
  card.addEventListener("click", () => { if (pressing) setTimeout(pressEnd, 0); }, true);
  card.addEventListener("pointercancel", () => { if (pressing) setTimeout(pressEnd, 0); }, true);

  // ── the keyboard (review C-8) ─────────────────────────────────────────────
  // Tab goes in the order things stand on a desk or a wall: the rail, an open panel, the map and what stands on it (its
  // round buttons, the scene row), the edge's column, the foot row; Shift+Tab back. Each in the page's own order inside.
  // The card's own markup order stays (the rail is drawn after the map: the rail layout's rules key on that); a phone,
  // whose rows stand under the map in that same order, goes by it.
  const FOCUSABLE = "button,[href],input,select,textarea,[tabindex]";
  function focusables(root){
    if (!root || typeof root.querySelectorAll !== "function") return [];
    return [...root.querySelectorAll(FOCUSABLE)].filter(n => n.getAttribute("tabindex") !== "-1" && !n.disabled
      && (typeof n.getClientRects !== "function" || n.getClientRects().length > 0));
  }
  // A control in a panel by what it is, not where it stands: the element naming it (its line, set, kind, press, door,
  // fold or tip; ✕ and Back to house defaults by their own), and which of its keys (a line's tick or its link).
  const KEYED = ["data-line", "data-setup", "data-set", "data-kind", "data-homes-act", "data-homes-door", "data-homes-fold", "data-homes-tip-act"];
  function focusKey(root){
    const a = focusedNow();
    if (!a || !root.contains(a) || typeof a.closest !== "function") return null;
    if (a._psKey) return { own: a._psKey };
    if (a.closest(".lv-homes-foot2")) return { own: "foot2", i: focusables(a.closest(".lv-homes-foot2")).indexOf(a) };
    const by = a.closest(KEYED.map(k => `[${k}]`).join(","));
    if (!by || !root.contains(by)) return null;
    const attr = KEYED.find(k => by.hasAttribute(k));
    return { attr, val: by.getAttribute(attr), i: by === a ? -1 : focusables(by).indexOf(a) };
  }
  // Never a text field on a screen with no keyboard of its own (a wall, a phone): its keyboard would rise over the map.
  const touchOnly = () => !!h.wall || (typeof matchMedia === "function" && matchMedia("(any-hover: none)").matches);
  function refocus(root, k){
    let to = null;
    if (k.own === "close") to = [...root.querySelectorAll(".lv-homes-x")][0] || null;
    else if (k.own === "foot2") { const f = root.querySelector(".lv-homes-foot2"); to = f ? focusables(f)[k.i] || null : null; }
    else {
      const by = [...root.querySelectorAll(`[${k.attr}]`)].find(n => n.getAttribute(k.attr) === k.val);
      to = by ? (k.i < 0 ? by : focusables(by)[k.i] || null) : null;
    }
    if (!to || !to.focus || (/^(INPUT|TEXTAREA|SELECT)$/.test(to.tagName) && touchOnly())) return;
    to.focus({ preventScroll: true });
  }
  function focusedNow(){
    const rn = card.getRootNode ? card.getRootNode() : null;
    return (rn && rn.activeElement) || doc.activeElement || null;
  }
  function tabOrder(){
    const mine = [rail, panel, edge, foot, menu].filter(Boolean);
    const onMap = focusables(card).filter(n => !mine.some(x => x.contains(n)));
    return [...focusables(rail), ...(panel ? focusables(panel) : []), ...onMap, ...focusables(edge), ...focusables(foot)];
  }
  card.addEventListener("keydown", (e) => {
    if (e.key !== "Tab" || e.altKey || e.ctrlKey || e.metaKey || h.phone()) return;
    const cur = focusedNow();
    if (menu && menu.contains(cur)) return;                            // a menu: the page's own way through it
    const order = tabOrder(), i = order.indexOf(cur);
    if (i < 0) return;
    const next = order[i + (e.shiftKey ? -1 : 1)];
    if (next) { e.preventDefault(); next.focus(); return; }
    // Out of the card: from its last key in the page's order (or its first, going back), the page's own Tab carries on.
    const all = focusables(card), edgeKey = e.shiftKey ? all[0] : all[all.length - 1];
    if (edgeKey && edgeKey !== cur) edgeKey.focus();
  });
  // Coming in from the page: the rail first (Shift+Tab from after the card: the last of the order).
  card.addEventListener("focusin", (e) => {
    const from = e.relatedTarget;
    if (!from || card.contains(from) || h.phone() || typeof from.compareDocumentPosition !== "function") return;
    if (!(e.target && typeof e.target.matches === "function" && e.target.matches(":focus-visible"))) return;   // a click, not the keyboard
    const order = tabOrder();
    if (!order.length || e.target === order[0] || e.target === order[order.length - 1]) return;
    const before = (from.compareDocumentPosition(card) & 4) !== 0;      // the card follows what had the keyboard
    const to = before ? order[0] : order[order.length - 1];
    if (to && to !== e.target) to.focus();
  });

  function hide(on){
    h.view.railHidden = !!on;
    if (on) close();
    paint();
  }
  function press(name){
    if (name === "announce") { closeAll(); if (h.announce) h.announce(); h.count("atlas_home:announce"); return; }
    if (panelName === name) { close(); return; }
    open(name, true);
  }
  // ── a panel beside the rail (from the bottom on a phone) ────────────────
  let panelKey = null, tipNow = null;
  // What a panel shows, as words: drawn again only when that changed (its own presses draw it at once).
  const keyOf = (name) => {
    const src = name === "layers" ? h.layers() : name === "scenes" ? h.scenes() : h.screen();
    const node = (v) => !!(v && typeof v === "object" && (v.nodeType !== undefined || "parentNode" in v));
    return JSON.stringify(src, (k, v) => (typeof v === "function" || node(v) || k === "tip" ? undefined : v));
  };
  function open(name, byHand = false){
    closeMenu();
    if (!["layers", "scenes", "screen"].includes(name)) return false;
    panelName = name;
    h.view.homes = name;
    if (byHand) h.count(`atlas_home:${name}`);
    // The feature tip, as the ⋯ list has it: asked once each time Layers opens (never on a wall: the host hands none).
    if (name === "layers") {
      const L = h.layers();
      try { tipNow = typeof L.tip === "function" ? L.tip([...L.rows, ...h.screen().rows].map(r => r.key)) : null; } catch (_) { tipNow = null; }
    }
    drawPanel();
    listen();
    return true;
  }
  function close(){
    closeMenu();
    if (panel && panel.parentNode) panel.parentNode.removeChild(panel);
    panel = null; panelName = null;
    h.view.homes = null;
    if (off) { off(); off = null; }
    paintRail();
    place();
  }
  function closeAll(){ close(); }
  function listen(){
    if (off) return;
    const win = doc.defaultView || (typeof window !== "undefined" ? window : null);
    if (!win || !win.addEventListener) return;
    const away = (e) => {
      const path = e.composedPath ? e.composedPath() : [];
      if (menu && !path.includes(menu) && !path.includes(menuFrom)) closeMenu();
      if (panel && !path.includes(panel) && !path.includes(rail) && !(menu && path.includes(menu)) && !path.includes(edge) && !path.includes(foot)) close();
    };
    // Escape puts away what is open, the menu first, and gives the keyboard back the button that opened it (review C-8).
    const esc = (e) => {
      if (e.key !== "Escape") return;
      if (menu) { const from = menuFrom; closeMenu(); if (from && from.isConnected && from.focus) from.focus(); return; }
      if (!panel) return;
      const from = railBtns.find(b => b.getAttribute("data-home") === panelName);
      close();
      if (from && from.focus) from.focus();
    };
    win.addEventListener("pointerdown", away, true);
    win.addEventListener("keydown", esc);
    // A wall's idle fade (wall_mode.js takes data-wall-active off the page) puts the open panel and menu away, as Live
    // Aboard's own cards go (review D-4: a panel left open covered 37 % of the house). Watched only while one is open.
    const rn = card.getRootNode ? card.getRootNode() : null, host = rn && rn.host;
    const mo = h.wall && host && host.hasAttribute && typeof MutationObserver === "function"
      ? new MutationObserver(() => { if (!host.hasAttribute("data-wall-active")) closeAll(); }) : null;
    if (mo) mo.observe(host, { attributes: true, attributeFilter: ["data-wall-active"] });
    off = () => { win.removeEventListener("pointerdown", away, true); win.removeEventListener("keydown", esc); if (mo) mo.disconnect(); };
  }
  function drawPanel(){
    const was = panel ? panel.querySelector(".lv-homes-body") : null, top = was ? was.scrollTop : 0;
    // The key the keyboard was on (a tick pressed by Space draws the panel again): on the same one after (review C-8, B5).
    const had = panel ? focusKey(panel) : null;
    const p = d("div", "lv-homes-panel");
    p.setAttribute("role", "dialog");
    p.setAttribute("data-homes-panel", panelName);
    for (const ev of ["pointerdown", "pointerup", "wheel", "dblclick", "contextmenu"]) p.addEventListener(ev, stop);
    const head = d("div", "lv-homes-head");
    const title = panelName === "layers" ? t("Layers") : panelName === "scenes" ? t("Scenes") : t("This screen");
    p.setAttribute("aria-label", title);
    head.append(d("b", null, title), d("span", null, panelName === "scenes" ? t("For the whole house") : t("Only this screen changes")),
      Object.assign(btn("lv-homes-x", "✕", () => close(), t("Close")), { _psKey: "close" }));
    const body = d("div", "lv-homes-body");
    const footer = d("div", "lv-homes-foot2");
    if (panelName === "layers") layersInto(body, footer);
    else if (panelName === "scenes") scenesInto(body);
    else screenInto(body, footer);
    p.append(head, body, ...(footer.children.length ? [footer] : []));
    if (panel && panel.parentNode) panel.parentNode.replaceChild(p, panel); else card.appendChild(p);
    panel = p;
    panelKey = keyOf(panelName);
    body.scrollTop = top;
    place();
    paintRail();
    if (had) refocus(p, had);
  }
  const sec = (into, words, count) => {
    const s = d("div", "lv-homes-sec");
    const i = d("i", null, words);
    if (count) i.appendChild(d("small", null, count));
    s.appendChild(i);
    into.appendChild(s);
    return s;
  };
  /** One line of the per-screen list, drawn as the ⋯ list draws it (its showRow, which the host hands in: L.row): its
   *  tick and words, where it acts when that is not the view showing ("In 3D", "On the flat map"), its link and its
   *  "not set up" note; people and tags off for the house: the tick does what the note's button does. */
  const ROW_CLS = { row: "lv-homes-row", tick: "lv-homes-tick", box: "lv-homes-box2", name: "lv-homes-name", note: "lv-homes-hint",
    wall: "lv-homes-brief", not: "lv-homes-not", link: "lv-homes-link", setup: "lv-homes-setup" };
  const lineRow = (into, r, L) => {
    const [row, s] = L.row(doc, r, { cls: ROW_CLS, attr: "data-line", role: "checkbox", wall: !!h.wall,
      toggle: (x) => L.toggle(x), setup: (x) => L.setup(x), go: (where, key) => L.go(where, key), canGo: (where) => L.canGo(where),
      close: () => close(), where: (x) => (x.acts ? d("span", "lv-homes-where", x.acts === "3d" ? t("In 3D") : t("On the flat map")) : null) });
    into.appendChild(row);
    if (s) into.appendChild(s);
  };
  // A line the host offers that has no home in LINE_HOMES is never dropped without a word: kept here (and said once in
  // the console), the test holds it at none.
  const unhomed = new Set();
  const linesInto = (into, home, L) => {
    for (const r of L.rows) {
      if (LINE_HOMES[r.key] || unhomed.has(r.key)) continue;
      unhomed.add(r.key);
      console.warn("PadSpan: the regrouped Atlas has no home for the line", r.key);
    }
    for (const [g, words] of GROUPS[home]) {
      const rows = L.rows.filter(r => LINE_HOMES[r.key] && LINE_HOMES[r.key][0] === home && LINE_HOMES[r.key][1] === g);
      const extra = L.extra && L.extra[g] ? L.extra[g] : null;
      if (!rows.length && !extra) continue;
      const s = sec(into, words(), rows.length ? t("{n} of {m}", { n: rows.filter(r => r.on).length, m: rows.length }) : null);
      if (extra) extra(s);
      for (const r of rows) lineRow(s, r, L);
    }
  };
  /** The feature tip's row (views/tips.js menuTip, the host's): Show me points at its line here (in This screen if it
   *  is one of its), or leaves for its place; Not now; Off. */
  function tipInto(body){
    const tp = tipNow;
    if (!tp) return;
    const w = d("div", "lv-homes-tip");
    w.setAttribute("role", "note");
    w.setAttribute("data-homes-tip", tp.id);
    const words = d("span");
    words.append(d("b", null, tp.title + ". "), d("span", null, tp.body));
    w.appendChild(words);
    const act = (label, cls, word, fn) => { const b = btn(cls, label, () => { tipNow = null; fn(); }); b.setAttribute("data-homes-tip-act", word); w.appendChild(b); };
    if (tp.canGo) act(tp.words.go, "lv-homes-tipgo", "go", () => {
      tp.go();
      if (!tp.line) { close(); return; }
      const home = LINE_HOMES[tp.line] ? LINE_HOMES[tp.line][0] : "layers";
      if (home !== panelName && (home === "layers" || home === "screen")) open(home); else drawPanel();
      const row = panel && panel.querySelector(`[data-line="${tp.line}"]`);
      if (row) { row.classList.add("lv-homes-point"); try { row.scrollIntoView({ block: "center" }); } catch (_) { /* in view */ } }
    });
    act(tp.words.notNow, null, "not_now", () => { tp.notNow(); drawPanel(); });
    act(tp.words.off, null, "off", () => { tp.off(); drawPanel(); });
    body.appendChild(w);
  }
  function layersInto(body, footer){
    const L = h.layers();
    tipInto(body);
    // Ready-made sets, and this screen's own lines beside them where it has any (L.own: "My own"); under them, in one
    // line, what the one marked is (each chip's title says it too). The set marked with a line changed since it was
    // picked (L.changed) says so: its name with "(changed)"; pressed, it is the set as defined again.
    const sets = d("div", "lv-homes-chips");
    sets.setAttribute("data-homes-sets", "");
    const marked = [];
    for (const name of [...SET_NAMES, ...(L.own ? [OWN] : [])]) {
      const on = name === OWN ? !!L.own.now : L.setNow === name, S = name === OWN ? OWN_WORDS : SETS[name];
      const W = on && L.changed && name !== OWN
        ? { words: () => t("{set} (changed)", { set: S.words() }), about: () => t("Your changes to this set. Pick it again for the set as it is.") } : S;
      const b = btn("lv-homes-chip", W.words(), () => { L.applySet(name); h.count(`atlas_set:${name}`); drawPanel(); }, W.about());
      b.removeAttribute("aria-label");
      b.setAttribute("data-set", name);
      b.setAttribute("aria-pressed", String(on));
      if (on) marked.push(W);
      sets.appendChild(b);
    }
    const s0 = sec(body, t("Ready-made"));
    s0.appendChild(sets);
    const about = d("div", "lv-homes-note", marked.length ? `${marked[0].words()}: ${marked[0].about()}` : t("Each set writes this screen's lines."));
    about.setAttribute("data-homes-set-about", "");
    s0.appendChild(about);
    // Show only one kind (the class chips' list, lights_map.js classChips: the same chips as ☰'s; the sign on the map
    // says it while one is picked).
    if (L.kinds && L.kinds.length) {
      const k = d("div", "lv-homes-chips");
      k.setAttribute("data-homes-kinds", "");
      for (const c of L.kinds) {
        const b = btn("lv-homes-chip", null, () => { c.pick(); drawPanel(); }, c.title);
        b.removeAttribute("aria-label");
        b.append(d("span", null, c.label), d("span", "lv-chipn", String(c.n)));
        b.setAttribute("data-kind", c.cls);
        b.setAttribute("aria-pressed", String(!!c.on));
        k.appendChild(b);
      }
      sec(body, t("Show only one kind")).appendChild(k);
    }
    linesInto(body, "layers", L);
    footer.appendChild(btn("lv-homes-act", t("Back to house defaults"), () => { L.reset(); drawPanel(); }, t("Show everything as the house's settings say, on this screen")));
  }
  function scenesInto(body){
    const S = h.scenes();
    if (S.vacation) S.vacation(sec(body, t("Vacation Mode")));
    if (S.tiles) sec(body, t("Scenes")).appendChild(typeof S.tiles === "function" ? S.tiles() : S.tiles);
    if (S.house) sec(body, t("Whole house presets")).appendChild(S.house);
    if (!S.vacation && !S.tiles && !S.house) body.appendChild(d("div", "lv-homes-note", t("No lighting scenes yet: a Home Assistant scene with a placed light, or a Whole house preset that lights one floor.")));
  }
  function screenInto(body, footer){
    const T = h.screen();
    const acts = d("div", "lv-homes-acts");
    for (const a of T.actions) {
      // Full screen in or out comes a moment later (the browser's, Live Aboard's cover): placed again as it does.
      const b = btn("lv-homes-act", a.words, () => { if (a.closes !== false) close(); a.act(); settle(); }, a.title || null);
      if (a.title) b.removeAttribute("aria-label");
      b.setAttribute("data-homes-act", a.id);
      acts.appendChild(b);
    }
    // The presses first (Full screen, Hide the controls, How it works), above the lines: in reach without scrolling.
    if (acts.children.length) body.appendChild(acts);
    linesInto(body, "screen", T);
    if (T.doors.length) {
      const s = sec(body, t("Elsewhere"));
      for (const door of T.doors) {
        const b = btn("lv-homes-door" + (door.cls ? " " + door.cls : ""), door.words, () => { close(); door.act(); });
        b.setAttribute("data-homes-door", door.id);
        s.appendChild(b);
      }
    }
    footer.appendChild(btn("lv-homes-act", t("Back to house defaults"), () => { T.reset(); drawPanel(); }, t("Show everything as the house's settings say, on this screen")));
  }

  // ── menus from the edge (Go to ▾, Walls ▾, the floors folded) ───────────
  function closeMenu(){
    if (menu && menu.parentNode) menu.parentNode.removeChild(menu);
    if (menuFrom) menuFrom.setAttribute("aria-expanded", "false");
    menu = null; menuFrom = null;
    if (!panel && off) { off(); off = null; }
  }
  /** items as Live Aboard's own menus take them (lights_map.js menuRows, the host's: one way for every menu). */
  const MENU_CLS = { row: "lv-homes-mrow", head: "lv-homes-mhead", note: "lv-homes-mnote", seg: "lv-homes-mseg", x: "lv-homes-mx", sw: "lv-homes-msw" };
  // refold: the head of a group just opened or closed in it (foldItems): the menu drawn again in place, that row focused.
  function openMenu(anchor, items, side, refold){
    const again = menuFrom === anchor;
    closeMenu();
    if (again && refold === undefined) return;
    const m = d("div", "lv-homes-menu");
    m.setAttribute("role", "menu");
    for (const ev of ["pointerdown", "pointerup", "wheel", "dblclick"]) m.addEventListener(ev, stop);
    const F = foldsOf(h.view), shown = foldItems(items, F.open, (head) => { F.toggle(head); openMenu(anchor, items, side, head); });
    h.menuRows(m, shown.items, { cls: MENU_CLS, pick: (fn) => (e) => { stop(e); closeMenu(); fn(); paint(); } });
    markFolds(m, shown.folds);
    card.appendChild(m);
    menu = m; menuFrom = anchor;
    anchor.setAttribute("aria-expanded", "true");
    placeMenu(m, anchor, side);
    listen();
    if (refold !== undefined) { const b = [...m.querySelectorAll("[data-homes-fold]")].find(x => x.getAttribute("data-homes-fold") === refold); if (b && b.focus) b.focus(); }
  }
  const kOf = () => {
    if (!h.wall || typeof getComputedStyle !== "function") return 1;
    const v = parseFloat(getComputedStyle(card).getPropertyValue("--wall-ctl")) || parseFloat(getComputedStyle(card).getPropertyValue("--wall-ui")) || 1;
    return v > 0 ? v : 1;
  };
  // In the window's coordinates (the menu is fixed: never cut off by the card, over a full-screen view too).
  function placeMenu(m, anchor, side){
    if (typeof anchor.getBoundingClientRect !== "function") return;
    const a = anchor.getBoundingClientRect(), k = kOf(), win = doc.defaultView || {};
    const vw = win.innerWidth || a.right + 400, vh = win.innerHeight || a.bottom + 400;
    if (side === "up") {
      m.style.left = `${Math.max(8, a.left) / k}px`;
      m.style.bottom = `${Math.max(8, vh - a.top + 8) / k}px`;
      m.style.maxHeight = `${Math.max(140, a.top - 16) / k}px`;
    } else {
      // Beside its button, toward the map (left of a column on the right edge, right of one on the left); down from the
      // button's top, or up from its foot where that leaves more room; on a phone's row under the map, up.
      if (h.phone()) {
        // Left of the alarm dial's and the robovac button's column, never over them.
        const round = [rectOf(".lv-emerg-dial"), rectOf('[data-robot-atlas="open-card"]')].filter(Boolean).map(q => q.left);
        const limit = (round.length ? Math.min(...round) : vw - 88) - 8;
        m.style.maxWidth = `${Math.max(180, limit - 8) / k}px`;
        m.style.left = `${Math.max(8, Math.min(a.left, limit - Math.min(m.scrollWidth * k || 200, limit - 8))) / k}px`;
        m.style.bottom = `${Math.max(8, vh - a.top + 8) / k}px`;
        m.style.maxHeight = `${Math.max(140, a.top - 16) / k}px`;
        return;
      }
      if (a.left > vw - a.right) m.style.right = `${Math.max(8, vw - a.left + 8) / k}px`;
      else m.style.left = `${Math.max(8, a.right + 8) / k}px`;
      const down = vh - a.top - 12, up = a.bottom - 8;
      if (down >= m.scrollHeight * k || down >= up) {
        m.style.top = `${Math.max(8, a.top) / k}px`;
        m.style.maxHeight = `${Math.max(160, down) / k}px`;
      } else {
        m.style.bottom = `${Math.max(8, vh - a.bottom) / k}px`;
        m.style.maxHeight = `${Math.max(160, up) / k}px`;
      }
    }
  }

  // ── painting the edge and the rail ───────────────────────────────────────
  function paintRail(){
    rail.classList.toggle("hidden", !!h.view.railHidden);
    card.classList.toggle("lv-homes-hidden", !!h.view.railHidden);
    for (const b of railBtns) {
      const on = b.getAttribute("data-home") === panelName;
      b.classList.toggle("on", on);
      if (b.hasAttribute("aria-haspopup")) b.setAttribute("aria-expanded", String(on));
    }
  }
  function floorsBox(F){
    const box = d("div", "lv-homes-box lv-homes-floors");
    box.setAttribute("data-homes-floors", "");
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", t("Floor"));
    if (compact) {
      const cur = F.items.find(i => i.idx === F.at);
      const b = btn("lv-homes-floor", null, () => openMenu(b, [...F.items.map(i => ({ text: `${i.n} · ${i.name}`, on: i.idx === F.at, act: () => h.pickFloor(i.idx) })),
        { text: t("All floors"), on: F.at === 0, act: () => h.pickFloor(0) }]), t("Floor"));
      b.removeAttribute("aria-label");
      b.setAttribute("aria-haspopup", "menu");
      if (cur) b.appendChild(badge(cur));
      // A phone's narrow column: the badge alone names the floor (its name is in the list); All says so.
      if (!cur || !h.phone()) b.appendChild(d("span", "lv-homes-fn", cur ? cur.name : (h.phone() ? t("All") : t("All floors"))));
      b.appendChild(d("span", null, "▾"));
      box.appendChild(b);
      return box;
    }
    for (const i of F.items) {
      const b = btn("lv-homes-floor", null, () => { h.pickFloor(i.idx); paint(); }, i.title || null);
      b.removeAttribute("aria-label");
      b.setAttribute("data-floor", String(i.idx));
      b.setAttribute("aria-pressed", String(i.idx === F.at));
      b.append(badge(i), d("span", "lv-homes-fn", i.name));
      if (i.dot && (i.dot.on || i.dot.motion)) b.appendChild(d("span", "lv-dot" + (i.dot.motion ? " motion" : ""), i.dot.on ? String(i.dot.on) : ""));
      box.appendChild(b);
    }
    const all = btn("lv-homes-floor lv-homes-all", t("All floors"), () => { h.pickFloor(0); paint(); });
    all.setAttribute("data-floor", "0");
    all.setAttribute("aria-pressed", String(F.at === 0));
    box.appendChild(all);
    return box;
  }
  const badge = (i) => { const b = d("span", "lv-homes-fb", String(i.n)); b.style.background = i.color; b.setAttribute("aria-hidden", "true"); return b; };
  let edgeKey = null;
  function paintEdge(){
    const F = h.floors();
    // Built again only when what it shows changed: a press on a button the poll would replace mid-press is lost.
    const W0 = h.walls(), C0 = h.camera();
    const key = JSON.stringify([F, h.la3d ? [h.la3d.on(), h.la3d.why()] : null, h.zoom.pct(), W0 ? W0.label : null, !!C0, compact, !!h.view.railHidden, h.phone()]);
    if (key === edgeKey && edge.children.length) return;
    edgeKey = key;
    const parts = [];
    if (F) parts.push(floorsBox(F));
    if (h.la3d) {
      const on = h.la3d.on(), why = h.la3d.why();
      const box = d("div", "lv-homes-box");
      const seg = d("div", "lv-homes-seg");
      seg.setAttribute("data-homes-look", "");
      const flat = btn(null, t("Flat"), () => { h.la3d.pick(false); paint(); }, t("The flat map"));
      flat.removeAttribute("aria-label");
      flat.setAttribute("aria-pressed", String(!on));
      const d3 = btn(null, t("3D"), () => { if (!h.la3d.why()) h.la3d.pick(true); else h.la3d.retry(); paint(); }, why || t("Live Aboard: your house in 3D, to turn, pan and zoom"));
      d3.removeAttribute("aria-label");
      d3.setAttribute("aria-pressed", String(on));
      if (why) d3.setAttribute("aria-disabled", "true");
      seg.append(flat, d3);
      box.appendChild(seg);
      if (why) { const w = d("div", "lv-homes-why", why); w.setAttribute("role", "note"); w.addEventListener("click", () => { h.la3d.retry(); paint(); }); box.appendChild(w); }
      parts.push(box);
    }
    const zbox = d("div", "lv-homes-box lv-homes-zbox");
    const z = d("div", "lv-homes-seg lv-homes-zoom");
    z.setAttribute("data-homes-zoom", "");
    const zb = (text, fn, title) => { const b = btn(null, text, () => { fn(); paintSoon(); }, title); return b; };
    z.append(zb("−", h.zoom.out, t("Zoom out")), zb(t("Fit"), h.zoom.fit, `${t("The whole house")} (${h.zoom.pct()})`), zb("+", h.zoom.in, t("Zoom in")));
    zbox.appendChild(z);
    parts.push(zbox);
    const gbox = d("div", "lv-homes-box lv-homes-gbox");
    const g = btn("lv-homes-btn", t("Go to ▾"), () => { if (menuFrom !== g) h.count("ctl:menu:goto"); openMenu(g, h.go(), "left"); }, t("Go to a room, a saved view or the whole house"));
    g.removeAttribute("aria-label");
    g.setAttribute("data-homes-goto", "");
    g.setAttribute("aria-haspopup", "menu");
    gbox.appendChild(g);
    parts.push(gbox);
    // 3D: Walls ▾ and the camera's angles, in a row at the map's foot (on a phone, a row of its own under the view,
    // above the edge's: nothing of the arrangement lies over a 390 px view, whose People and Motion line sits low).
    const W = h.walls(), C = h.camera();
    const fparts = [];
    if (W) {
      const wb = d("div", "lv-homes-box");
      const w = btn("lv-homes-btn", t("Walls: {mode} ▾", { mode: W.label }), () => { if (menuFrom !== w) h.count("ctl:menu:walls"); openMenu(w, W.items(), h.phone() ? "left" : "up"); }, t("Cut, Up, Down or Glass, and the roof"));
      w.removeAttribute("aria-label");
      w.setAttribute("data-homes-walls", "");
      w.setAttribute("aria-haspopup", "menu");
      wb.appendChild(w);
      fparts.push(wb);
    }
    if (C) {
      const cb = d("div", "lv-homes-box");
      const s = d("div", "lv-homes-seg");
      s.setAttribute("data-homes-camera", "");
      s.append(btn(null, t("Tilted"), () => C.tilted(), t("The Atlas's angle")), btn(null, t("Top"), () => C.top(), t("Straight down")),
        btn(null, t("Turn 90°"), () => C.turn(), t("Turn the house a quarter")));
      for (const b of s.children) b.removeAttribute("aria-label");
      cb.appendChild(s);
      fparts.push(cb);
    }
    // The edge's controls in its column (a phone's one row), Walls ▾ and the angles in the foot row on every form.
    edge.replaceChildren(...parts);
    foot.replaceChildren(...fparts);
    foot.style.display = foot.children.length ? "" : "none";
    edge.style.display = h.view.railHidden ? "none" : "";
    if (h.view.railHidden) foot.style.display = "none";
  }
  // ── where things go (measured: the dial, the robovac, the bar under 3D) ──
  const rectOf = (sel) => {
    const n = card.querySelector(sel);
    if (!n || typeof n.getBoundingClientRect !== "function") return null;
    const r = n.getBoundingClientRect();
    return r.width > 0 && r.height > 0 ? r : null;
  };
  function laBox(){
    const rn = card.getRootNode ? card.getRootNode() : null;
    const la = card.querySelector(".la3d") || (rn && rn.querySelector ? rn.querySelector(".la3d") : null);
    if (!la || typeof la.getBoundingClientRect !== "function" || !(h.la3d && h.la3d.on())) return null;
    const r = la.getBoundingClientRect();
    return r.width > 0 && r.height > 0 ? { r, la } : null;
  }
  /** Full screen (review D-5): the box the full-screen view covers, the panel's own (the whole screen in full screen,
   *  the panel's box where a kiosk shows the map alone over it), or null at rest. The flat map's: the card .lv-alone
   *  (atlas_screen.js); Live Aboard's: its view .la3d-cover. */
  function fullBox(){
    const L = laBox();
    if (!card.classList.contains("lv-alone") && !(L && L.la.classList.contains("la3d-cover"))) return null;
    const rn = card.getRootNode ? card.getRootNode() : null, ph = rn && rn.host && rn.host.getBoundingClientRect ? rn.host.getBoundingClientRect() : null;
    const win = doc.defaultView || (typeof window !== "undefined" ? window : {}), vw = win.innerWidth || 0, vh = win.innerHeight || 0;
    if (!ph || !(vw > 0)) return null;
    const left = Math.max(0, ph.left), top = Math.max(0, ph.top);
    return { left, top, right: vw, bottom: vh, width: vw - left, height: vh - top };
  }
  const FULL_KEYS = ["position", "left", "right", "top", "bottom", "width", "height", "maxHeight", "zIndex", "background"];
  let fullWas = false;
  /** One rule for every form: in full screen what the arrangement has is laid over the box (fixed, over the cover and
   *  the alarm dial's layer), as at rest in the card: a column down its left and one at its right on a desk or a wall
   *  (the foot row along its foot), rows at its foot on a phone (the edge's above the rail's, the foot row above
   *  both); a panel beside the rail (a phone's sheet above the rows). Back at rest, the CSS's own places again. */
  function fullPlace(box, k){
    const win = doc.defaultView || (typeof window !== "undefined" ? window : {}), vw = win.innerWidth || box.right, vh = win.innerHeight || box.bottom;
    const set = (n, o, z, zoomed) => {
      if (!n) return;
      const f = zoomed ? k : 1;
      n.style.position = "fixed";
      for (const key of ["left", "right", "top", "bottom", "width", "height", "maxHeight"])
        n.style[key] = o[key] === undefined ? "" : typeof o[key] === "number" ? `${Math.round(o[key] / f)}px` : o[key];
      n.style.zIndex = String(z);
    };
    if (h.phone()) {
      const railH = h.view.railHidden ? 0 : (rail.offsetHeight || 76), edgeH = edge.offsetHeight || 60, footH = foot.style.display === "none" ? 0 : (foot.offsetHeight || 0);
      // In the order they have at rest under the map: the edge, the foot row (3D), the rail; on the page's own ground
      // (the 3D view ends above them, as at rest).
      set(rail, { left: box.left, width: box.width, bottom: vh - box.bottom, top: "auto" }, 47, false);
      set(foot, { left: box.left, width: box.width, bottom: vh - box.bottom + railH, top: "auto" }, 47, true);
      set(edge, { left: box.left, width: box.width, bottom: vh - box.bottom + railH + footH, top: "auto" }, 47, true);
      for (const n of [edge, foot]) n.style.background = "#060e09";
      const rows = railH + edgeH + footH;
      // The robovac's button and the visitors' card stand above the rows (the card's cornerFoot), never under them.
      if (typeof h.rows === "function") h.rows(rows);
      if (panel) {
        const keep = Math.max(88, ...[rectOf(".lv-emerg-dial"), rectOf('[data-robot-atlas="open-card"]')].filter(Boolean).map(q => box.right - q.left)) + 8;
        set(panel, { left: box.left, right: keep, bottom: vh - box.bottom + rows, top: "auto", maxHeight: box.height - rows - 8 }, 48, true);
      }
      return;
    }
    const railW = h.view.railHidden ? 0 : (rail.offsetWidth || 0);
    set(rail, { left: box.left, top: box.top, height: box.height, bottom: "auto" }, 47, false);
    // The foot row: over the cover too, where place() puts it along the view's foot (in the window's coordinates).
    if (foot.style.display !== "none") { foot.style.position = "fixed"; foot.style.zIndex = "47"; }
    const dial = rectOf(".lv-emerg-dial");
    set(edge, { left: "auto", right: vw - box.right + 12, top: Math.max(box.top + 12, dial ? dial.bottom + 12 : 0) }, 47, true);
    if (panel) set(panel, { left: box.left + railW, top: box.top, height: box.height, bottom: "auto" }, 48, true);
  }
  function place(){
    if (!card.isConnected || typeof card.getBoundingClientRect !== "function") return;
    const c0 = card.getBoundingClientRect(), k = kOf();
    if (!(c0.width > 0)) return;
    const vh = (doc.defaultView && doc.defaultView.innerHeight) || c0.bottom;
    const full = fullBox();
    if (full) { fullPlace(full, k); fullWas = true; }
    else if (fullWas) { fullWas = false; for (const n of [rail, edge, foot, panel]) if (n) for (const key of FULL_KEYS) n.style[key] = ""; }
    if ((!full || !h.phone()) && typeof h.rows === "function") h.rows(0);
    // Where things are measured from: the card at rest, the window in full screen (what is laid over the cover is fixed).
    const c = full ? { left: 0, top: 0, right: full.right, bottom: full.bottom, width: full.right, height: full.bottom } : c0;
    const L = laBox();
    const shows = L ? L.r : (rectOf(".lv-stage") || c);
    const bottom = Math.min(shows.bottom, vh, c.bottom);
    const dial = rectOf(".lv-emerg-dial"), robo = rectOf('[data-robot-atlas="open-card"]');
    const top0 = Math.max(shows.top, c.top, 0) + 12;
    // A phone's edge is a row in the card's flow under the map (the CSS), the floors always folded; the 3D view leaves
    // room for it and the rail's row.
    if (h.phone()) {
      if (!full) edge.style.top = "";
      if (!compact) { compact = true; paintEdge(); }
      // One row where it fits; else two even rows (the CSS's lv-homes-two), asked afresh at each place.
      if (edge.classList) {
        edge.classList.remove("lv-homes-two");
        if ((edge.scrollWidth || 0) > (edge.clientWidth || 0) + 1) edge.classList.add("lv-homes-two");
      }
      const rows = `${Math.round((edge.offsetHeight || 0) + (foot.style.display === "none" ? 0 : (foot.offsetHeight || 0)) + (h.view.railHidden ? 0 : (rail.offsetHeight || 0)))}px`;
      if (typeof card.style.setProperty === "function" && card.style.getPropertyValue("--lv-homes-rows") !== rows) card.style.setProperty("--lv-homes-rows", rows);
    }
    const top = h.phone() ? top0 : Math.max(top0, dial ? dial.bottom + 12 : top0);
    const floor = robo && robo.top > top ? robo.top - 8 : bottom - 8;          // 8 px clear of the robovac's button
    if (!h.phone()) {
      if (compact && !compactAt) compact = false;
      if (!full) edge.style.top = `${(top - c.top) / k}px`;
      // The floors folded into one button where the list does not fit between the dial and the robovac.
      const need = edge.scrollHeight || 0;
      const wantCompact = need > 0 && top + need * k > floor;
      if (wantCompact !== compact && !(compact && top + (need + 44 * ((h.floors() || { items: [] }).items.length)) * k <= floor)) {
        compact = wantCompact;
        compactAt = compact;
        paintEdge();
      }
    }
    // The foot row (3D): above Live Aboard's bar (its scene row), left of the robovac, clear of the visitors.
    if (foot.style.display !== "none" && L && !h.phone()) {
      const bar = L.la.querySelector(".la3d-bar"), br = bar && bar.getBoundingClientRect ? bar.getBoundingClientRect() : null;
      const barTop = br && br.height > 0 ? br.top : L.r.bottom - 10;
      const fw = (foot.scrollWidth || 0) * k, fh = (foot.offsetHeight || 52) * k;
      const railR = rectOf("[data-homes-rail]"), panR = panel && !h.phone() && panel.getBoundingClientRect ? panel.getBoundingClientRect() : null;
      // Right of the rail where it is a column down the left (a phone's is a row under the map), and of a panel open beside it.
      const railCol = railR && !h.view.railHidden && railR.height > railR.width ? railR.right : L.r.left;
      const left0 = Math.max(L.r.left, railCol, panR && panR.width > 0 ? panR.right : 0) + 12;
      const y = barTop - 8 - fh;
      // Along the view's foot, then a row higher at a time (a narrow view's People and Motion line sits low): the first
      // place that covers none of the map's controls.
      const places = [];
      for (let row = 0; row < 4; row++) for (let x = left0; x + fw <= L.r.right - 12; x += 16) places.push([x, y - row * (fh + 8)]);
      const at = h.freePlace ? h.freePlace(foot, fw, fh, { left: L.r.left, top: L.r.top, right: L.r.right, bottom: L.r.bottom }, places) : null;
      const p = at || [left0, y];
      foot.style.left = `${(p[0] - c.left) / k}px`;
      foot.style.top = `${(p[1] - c.top) / k}px`;
      foot.style.bottom = "auto";
    }
    if (!full) placePanel();
    freeNow();
  }
  /** What the edge column covers of the flat map's stage (its right, px; 0 on a phone, whose edge is a row under the
   *  map, and while the controls are hidden), told to the host, whose fits leave it free (review C-1). */
  function freeNow(){
    if (typeof h.free !== "function") return;
    const st = rectOf(".lv-stage");
    if (!st) return;
    let r = 0;
    if (!h.phone() && !h.view.railHidden && edge.style.display !== "none" && typeof edge.getBoundingClientRect === "function") {
      const e = edge.getBoundingClientRect();
      if (e.width > 0 && e.height > 0 && e.left < st.right) r = st.right - e.left + 12;
    }
    h.free({ r, w: st.width, h: st.height });
  }
  function placePanel(){
    if (!panel || typeof card.getBoundingClientRect !== "function") return;
    const c = card.getBoundingClientRect();
    if (!(c.width > 0)) return;
    if (!h.phone()) {
      // Beside the rail over the part of the card that is on the screen (a desk's card can be taller than the window).
      panel.style.right = "";
      const vh = (doc.defaultView && doc.defaultView.innerHeight) || c.bottom, k = kOf();
      const top = Math.max(0, -c.top), height = Math.min(c.bottom, vh) - Math.max(c.top, 0);
      if (height > 200 && (top > 0 || c.bottom > vh)) { panel.style.top = `${top / k}px`; panel.style.bottom = "auto"; panel.style.height = `${height / k}px`; }
      else { panel.style.top = ""; panel.style.bottom = ""; panel.style.height = ""; }
      return;
    }
    // A phone: the sheet rises from the map's foot over its left part, clear of the right-hand column (the alarm dial,
    // the edge, the robovac button), above the rail's row.
    const r = rectOf("[data-homes-rail]");
    const round = [rectOf(".lv-emerg-dial"), rectOf('[data-robot-atlas="open-card"]')].filter(Boolean).map(q => q.left);
    const keep = Math.max(round.length ? c.right - Math.min(...round) : 0, 88) + 8;
    panel.style.right = `${Math.round(keep)}px`;
    const e = edge.getBoundingClientRect ? edge.getBoundingClientRect() : null;
    const bars = Math.min(r ? r.top : c.bottom, e && e.height > 0 ? e.top : c.bottom);
    const b = Math.max(0, c.bottom - bars);
    if (typeof card.style.setProperty === "function") {
      card.style.setProperty("--lv-homes-sheet-b", `${Math.round(b)}px`);
      card.style.setProperty("--lv-homes-sheet-h", `${Math.max(200, Math.round(c.height - b - 8))}px`);
    }
  }
  /** Placed again over the next moments (a short series of timers, each let go when it has run): what an action set
   *  off (full screen in or out) lands a moment later. */
  function settle(){ for (const ms of [120, 400, 900, 1600]) setTimeout(() => { if (card.isConnected) place(); }, ms); }
  let placeAsked = false;
  function paintSoon(){
    if (placeAsked) return;
    placeAsked = true;
    const later = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 0);
    later(() => { placeAsked = false; paint(); });
  }
  function paint(next){
    if (next) h = ownHost(next);
    if (pressing) { owed = true; return; }
    paintRail();
    paintEdge();
    if (panel && panelName && keyOf(panelName) !== panelKey) drawPanel();
    place();
  }
  paint();
  if (h.view.homes) open(h.view.homes);
  // Placed again once the card is on the page and as it changes size (no window listener: a card the poll drops
  // leaves nothing behind).
  const later = typeof requestAnimationFrame === "function" ? requestAnimationFrame : (f) => setTimeout(f, 0);
  later(() => {
    place();
    if (!card.isConnected || typeof ResizeObserver !== "function") return;
    const ro = new ResizeObserver(() => { if (!card.isConnected) { ro.disconnect(); return; } place(); });
    ro.observe(card);
  });
  for (const ms of [700, 2000]) setTimeout(() => { if (card.isConnected) place(); }, ms);

  return {
    paint, open: (name) => open(name), close, place, hide,
    get isOpen(){ return !!(panel || menu); },
    get panel(){ return panelName; },
    /** This card leaves the page (a new one comes): its listeners go, the open panel is kept for the next (view.homes). */
    dispose(){ const was = h.view.homes; close(); h.view.homes = was; },
    _state(){ return { panel: panelName, menu: !!menu, compact, hidden: !!h.view.railHidden, unhomed: [...unhomed] }; },
  };
}
