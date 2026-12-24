// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A card that holds unsaved work, left without a choice made (a tap beside it, Escape, its ✕, Done, the screen going
// to Map): it asks first, the same three things everywhere: Save, Discard, Keep editing. Live Aboard's editor asked
// (live_aboard_edit.js); the figure card (figure_card.js, hold a person) threw every change away on a tap beside it,
// though it knew it had changes (the review of 2026-12-24). One rule, here, for both and for any card after them.
//
//   holdUnsaved(dirty, ask, go)    leaving: with nothing unsaved (dirty() false) false, and the caller goes on; with
//                                  something, ask(go) and true: the card asks, and runs go once saved or discarded.
//   unsavedChoices({save, discard, keep})   the three answers, in order, each {key, text, title, act}: the card
//                                  draws them with its own buttons.
//   holdPage(who, on)              while anything holds unsaved work, the browser's own "Leave this page?" asks before
//                                  a reload or a closed tab (beforeunload): an hour of Edit or Furnish was lost to a
//                                  reload without a word. One listener, added when the first holds and gone when the
//                                  last lets go (saved or discarded). A wall has no Edit, so it never holds.
//
// Its words are group aboard2. Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`)).catch(() => ({ t: _fill }));

/** Leaving a card: false with nothing unsaved (go on); true once it asks (`ask(go)`: go runs after Save or Discard). */
export function holdUnsaved(dirty, ask, go){
  if (!dirty()) return false;
  ask(go);
  return true;
}

const _holding = new Set();
function _askBeforeLeaving(e){
  e.preventDefault();
  e.returnValue = "";                       // the browser's own words: a page cannot set them
  return "";
}
/** `who` holds unsaved work (on) or no longer does: the page asks before it goes while anything holds some. */
export function holdPage(who, on){
  const had = _holding.size > 0;
  if (on) _holding.add(who); else _holding.delete(who);
  const has = _holding.size > 0;
  if (has === had || typeof window === "undefined" || typeof window.addEventListener !== "function") return;
  if (has) window.addEventListener("beforeunload", _askBeforeLeaving);
  else window.removeEventListener("beforeunload", _askBeforeLeaving);
}
/** Does anything hold unsaved work now (the page asks before it goes)? */
export const pageHeld = () => _holding.size > 0;

/** The three answers to "not saved yet", in order: Save (then go on), Discard (then go on), Keep editing. */
export function unsavedChoices({ save, discard, keep }){
  return [
    { key: "save", text: t("Save"), title: t("Save them, then go on"), act: save },
    { key: "discard", text: t("Discard"), title: t("Throw them away, then go on"), act: discard },
    { key: "keep", text: t("Keep editing"), title: t("Stay here"), act: keep },
  ];
}
