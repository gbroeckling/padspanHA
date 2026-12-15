// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Tone mapping for the 3D house: which materials go through it (lit surfaces
// only; names, chips, glows, rings and the weather keep their exact colours),
// for the Studio look (live_aboard_studio.js) and Classic's roll-off
// (2026-12-13), which the view makes while its colours are Classic's. No
// three.js of its own: the view hands it in.

/** Lit surfaces keep tone mapping; everything else in the scene (names, chips,
 *  glows, rings, the weather) is kept out of it, so its colours are exactly the
 *  view's own. The scene is walked only when something came into it (three's
 *  childadded, watched on every object) or after again(); each material is seen
 *  once. dispose() puts every material back and takes the watchers off. */
export function createToneKeeper(scene){
  const touched = new Set();
  let due = true;
  const onAdded = (e) => { due = true; if (e.child) e.child.traverse(watch); };
  function watch(ob){ if (!ob.hasEventListener("childadded", onAdded)) ob.addEventListener("childadded", onAdded); }
  scene.traverse(watch);
  return {
    keep(){
      if (!due) return;
      due = false;
      scene.traverse((ob) => {
        const ms = ob.material ? (Array.isArray(ob.material) ? ob.material : [ob.material]) : [];
        for (const m of ms) {
          if (!m || touched.has(m)) continue;
          touched.add(m);
          if (m.isMeshStandardMaterial || m.isMeshLambertMaterial || m.isMeshPhongMaterial) continue;
          if (m.toneMapped) { m.toneMapped = false; m.needsUpdate = true; m.userData.studioTone = true; }
        }
      });
    },
    again(){ touched.clear(); due = true; },
    dispose(){
      scene.traverse((ob) => {
        ob.removeEventListener("childadded", onAdded);
        const ms = ob.material ? (Array.isArray(ob.material) ? ob.material : [ob.material]) : [];
        for (const m of ms) if (m && m.userData && m.userData.studioTone) { m.toneMapped = true; m.needsUpdate = true; delete m.userData.studioTone; }
      });
      touched.clear();
    },
  };
}

// Classic's light: Neutral tone mapping, as Studio's. Its shoulder rolls lit
// surfaces off toward white instead of clipping flat (a white wall in full sun,
// a floor under a bright lamp); its toe deepens the darks a little, so the
// house reads with more contrast (the owner's pick, 2026-12-13, over a curve
// that left the darks alone). Names, chips and glows are kept out of it (createToneKeeper).
export const CLASSIC_ROLLOFF = Object.freeze({ exposure: 1.06 });

/** Classic's roll-off over a view: o { THREE, renderer, scene }. prepare() just
 *  before a draw (new materials kept out of tone mapping); dispose() puts the
 *  renderer and every material back. Returns { prepare(), state(), dispose() }. */
export function createRollOff(o){
  const { THREE, renderer, scene } = o;
  const before = { toneMapping: renderer.toneMapping, exposure: renderer.toneMappingExposure };
  const keeper = createToneKeeper(scene);
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.toneMappingExposure = CLASSIC_ROLLOFF.exposure;
  return {
    prepare(){ keeper.keep(); },
    state(){ return { on: renderer.toneMapping === THREE.NeutralToneMapping, exposure: renderer.toneMappingExposure }; },
    dispose(){
      keeper.dispose();
      renderer.toneMapping = before.toneMapping;
      renderer.toneMappingExposure = before.exposure;
    },
  };
}
