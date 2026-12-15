// Fictional people who walk, for the harness (index.html?people=1&walkers=1):
// four people with figures (three lifelike, each dressed differently, and one
// simple) who go from spot to spot, a step on with every read of the live
// snapshot. Nobody here is real.
//
// walkersFixture(q, MODEL, STATES, FILE) adds their person entities to STATES
// and their figures to FILE (the 3D file the page loads), and answers
// {carries (settings.atlas_3d_carries: each one's phone), snapshot() (the next
// read)}. On the fixture house they walk its main floor; with dump=<dir> (a
// real house's map) they walk between the middles of the rooms on the floor
// with the most rooms (wfloor=<floor id> picks another).

const WALKERS = [
  ["ana", "Ana", { style: "lifelike", height_m: 1.66, build: "slim", hair: "long", top: "tee", bottom: "shorts", colors: { top: "#c2452d", bottom: "#d8c9a3", hair: "#6b4423", shoes: "#f2f2f2" } },
    [[2.5, 2], [8, 3], [8, 8], [2.5, 8]]],
  ["ben", "Ben", { style: "lifelike", height_m: 1.84, build: "broad", top: "jacket", bottom: "trousers", beard: true, colors: { top: "#3d4a3a", bottom: "#5a6472" } },
    [[9.5, 1.2], [6, 4.8], [9.5, 4.8]]],
  ["cleo", "Cleo", { style: "lifelike", height_m: 1.2, hair: "bun", top: "hoodie", bottom: "skirt", colors: { top: "#7a4fa3", bottom: "#22262b", skin: "#8d5a3b", hair: "#1c1410", shoes: "#d43d3d" } },
    [[1.5, 7], [3.8, 9], [3.8, 7]]],
  ["dan", "Dan", { style: "simple", height_m: 1.75 }, [[6.5, 7], [10, 9]]],
];
const inPoly = (x, y, pts) => {
  let c = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const a = pts[i], b = pts[j];
    if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
  }
  return c;
};

export function walkersFixture(q, MODEL, STATES, FILE){
  const geo = MODEL.room_geometry_m || {};
  let floor = "main";
  const walkers = WALKERS.map(w => ({ id: w[0], name: w[1], params: w[2], path: w[3] }));
  if (q.get("dump")) {
    const rooms = Object.values(geo).filter(r => r && Array.isArray(r.points_m) && r.points_m.length >= 3 && !String(r.floor_id).startsWith("__"));
    const count = {};
    for (const r of rooms) count[r.floor_id] = (count[r.floor_id] || 0) + 1;
    floor = q.get("wfloor") || Object.keys(count).sort((a, b) => count[b] - count[a])[0];
    const mids = rooms.filter(r => r.floor_id === floor)
      .map(r => [r.points_m.reduce((n, p) => n + p[0], 0) / r.points_m.length, r.points_m.reduce((n, p) => n + p[1], 0) / r.points_m.length]);
    walkers.forEach((w, i) => { w.path = [0, 1, 2].map(k => mids[(i * 2 + k) % mids.length]); });
  }
  const roomAt = (x, y) => { const e = Object.entries(geo).find(([, r]) => r.floor_id === floor && Array.isArray(r.points_m) && inPoly(x, y, r.points_m)); return e ? e[0] : ""; };
  FILE.figures = { ...(FILE.figures || {}), ...Object.fromEntries(walkers.map(w => ["person." + w.id, { params: w.params, origin: "build" }])) };
  for (const w of walkers) {
    STATES["person." + w.id] = { entity_id: "person." + w.id, state: "home", attributes: { friendly_name: w.name }, last_changed: new Date(Date.now() - 3600e3).toISOString() };
  }
  let reads = 0;
  return {
    carries: Object.fromEntries(walkers.map(w => ["person." + w.id, ["ble:" + w.id]])),
    snapshot(){
      const n = reads++;
      return { objects: { list: walkers.map(w => {
        const [x, y] = w.path[n % w.path.length];
        return { key: "ble:" + w.id, kind: "ble", user_label: `${w.name}'s phone`, x_m: x, y_m: y, floor_id: floor, room: roomAt(x, y), age_s: 1, knn_confidence: 0.8, sources: [] };
      }) } };
    },
  };
}
