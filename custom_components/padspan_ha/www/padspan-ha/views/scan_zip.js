// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A scanning app's Full Dataset ZIP, read in the browser (2026-12-21). OpenPlan3D's real export is hundreds of MB (every
// camera frame beside the scan), far past what one websocket message carries (rough_plan.js SCAN_MAX_BYTES), while the
// scan itself, its RoomPlan JSON, is a few hundred KB. So only the zip's directory and that one file are read
// (File.slice: nothing else of the file is loaded), and only the JSON is sent, as if it had been picked.
// The scan is the file the zip's manifest.json names as room.json ({archivePath "payload/file_01357.json", originalPath
// "room.json", role "original-geometry-json"}: the real archive names nothing room.json), else a member named room.json
// (the largest); a stored member is sliced as it is, a deflated one inflated (DecompressionStream "deflate-raw"), never
// past JSON_MAX. Any other zip (a USDZ, a model) goes on as it was picked. roomplan_import.parse_zip reads a zip the same
// way on the server, for a Full Dataset ZIP small enough to be sent whole.

export const JSON_MAX = 8_000_000;          // roomplan_import.ROOM_JSON_MAX: no scan's JSON (nor its manifest) is larger
export const SCAN_ROLE = "original-geometry-json";
const TAIL = 65_557;                        // the end of central directory record, and the longest comment after it
const CD_MAX = 64_000_000;                  // a central directory larger than this is no scan's

const u16 = (b, o) => b[o] | (b[o + 1] << 8);
const u32 = (b, o) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;
const u64 = (b, o) => u32(b, o) + u32(b, o + 4) * 2 ** 32;
const bytes = async (blob, a, b) => new Uint8Array(await blob.slice(a, b).arrayBuffer());
const base = (n) => String(n || "").replace(/\\/g, "/").split("/").pop().toLowerCase();

/** The zip's members from its central directory, [{name, method, csize, size, offset}], or null for no zip. */
export async function members(file) {
  const n = Number(file && file.size) || 0;
  if (n < 22) return null;
  const tail = await bytes(file, Math.max(0, n - TAIL), n), at = Math.max(0, n - TAIL);
  let e = -1;
  for (let i = tail.length - 22; i >= 0; i--) if (u32(tail, i) === 0x06054b50) { e = i; break; }
  if (e < 0) return null;
  let count = u16(tail, e + 10), cdSize = u32(tail, e + 12), cdOff = u32(tail, e + 16);
  if (count === 0xffff || cdSize === 0xffffffff || cdOff === 0xffffffff) {           // ZIP64: its own end record
    const l = e - 20;
    if (l < 0 || u32(tail, l) !== 0x07064b50) return null;
    const recOff = u64(tail, l + 8), rec = await bytes(file, recOff, recOff + 56);
    if (rec.length < 56 || u32(rec, 0) !== 0x06064b50) return null;
    count = u64(rec, 32); cdSize = u64(rec, 40); cdOff = u64(rec, 48);
  }
  if (cdOff + cdSize > at + e || cdSize > CD_MAX) return null;
  const cd = await bytes(file, cdOff, cdOff + cdSize), dec = new TextDecoder(), out = [];
  for (let p = 0; p + 46 <= cd.length && out.length < count;) {
    if (u32(cd, p) !== 0x02014b50) return null;
    const nl = u16(cd, p + 28), xl = u16(cd, p + 30), cl = u16(cd, p + 32);
    const m = { name: dec.decode(cd.subarray(p + 46, p + 46 + nl)), method: u16(cd, p + 10), csize: u32(cd, p + 20), size: u32(cd, p + 24), offset: u32(cd, p + 42) };
    for (let x = p + 46 + nl; x + 4 <= p + 46 + nl + xl; x += 4 + u16(cd, x + 2)) {
      if (u16(cd, x) !== 1) continue;                                                  // ZIP64's sizes and offset
      let q = x + 4;
      if (m.size === 0xffffffff) { m.size = u64(cd, q); q += 8; }
      if (m.csize === 0xffffffff) { m.csize = u64(cd, q); q += 8; }
      if (m.offset === 0xffffffff) m.offset = u64(cd, q);
    }
    out.push(m);
    p += 46 + nl + xl + cl;
  }
  return out;
}

/** One member's bytes, or null: stored as it is, deflated inflated; never more than `max`. */
export async function read(file, m, max = JSON_MAX) {
  if (!m || m.size > max) return null;
  const h = await bytes(file, m.offset, m.offset + 30);
  if (h.length < 30 || u32(h, 0) !== 0x04034b50) return null;
  const start = m.offset + 30 + u16(h, 26) + u16(h, 28), raw = file.slice(start, start + m.csize);
  if (m.method === 0) return m.csize <= max ? new Uint8Array(await raw.arrayBuffer()) : null;
  if (m.method !== 8 || typeof DecompressionStream === "undefined") return null;
  const reader = raw.stream().pipeThrough(new DecompressionStream("deflate-raw")).getReader(), parts = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    got += value.length;
    if (got > max) { try { await reader.cancel(); } catch (_) { /* gone */ } return null; }
    parts.push(value);
  }
  const out = new Uint8Array(got);
  let o = 0;
  for (const v of parts) { out.set(v, o); o += v.length; }
  return out;
}

/** The member holding the scan: the one the manifest names as room.json (its own role first), else one named room.json. */
export async function scanMember(file, list) {
  const man = list.find(m => m.name.toLowerCase() === "manifest.json");
  if (man) {
    try {
      const doc = JSON.parse(new TextDecoder().decode(await read(file, man)));
      const files = (doc && Array.isArray(doc.files) ? doc.files : []).filter(f => f && typeof f.archivePath === "string" && base(f.originalPath) === "room.json");
      const pick = files.find(f => f.role === SCAN_ROLE) || files[0];
      const m = pick && list.find(x => x.name === pick.archivePath);
      if (m) return m;
    } catch (_) { /* no manifest to go by: by name */ }
  }
  return list.filter(m => base(m.name) === "room.json").sort((a, b) => b.size - a.size)[0] || null;
}

/** The scan in a Full Dataset ZIP as a file of its own (its RoomPlan JSON, named after the zip), or null: not a zip, or no
 *  scan in it, and the file goes on as it was picked. `ctx`, when given, counts it (telemetry scan_lofts:dataset). */
export async function scanOf(file, ctx = null) {
  try {
    if (!file || !(Number(file.size) >= 22)) return null;
    const sig = await bytes(file, 0, 4);
    if (u32(sig, 0) !== 0x04034b50) return null;
    const list = await members(file);
    const m = list && await scanMember(file, list);
    const json = m && await read(file, m);
    if (!json) return null;
    if (ctx && ctx.state && ctx.state.dataMode === "live" && ctx.actions && ctx.actions.telemetryEvent) {
      try { ctx.actions.telemetryEvent("scan_lofts:dataset"); } catch (_) { /* the report never stops a scan */ }
    }
    return new File([json], String(file.name || "scan").replace(/\.[^.]+$/, "") + ".json", { type: "application/json" });
  } catch (_) {
    return null;
  }
}
