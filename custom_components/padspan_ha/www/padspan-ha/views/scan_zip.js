// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// A scanning app's Full Dataset ZIP, read in the browser (2026-12-21). OpenPlan3D's real export is hundreds of MB (every
// camera frame beside the scan), far past what one websocket message carries (rough_plan.js SCAN_MAX_BYTES), while the
// scan itself, its RoomPlan JSON, is a few hundred KB. So only the zip's directory and that one file are read
// (File.slice: nothing else of the file is loaded), and only the scan is sent.
// The scan is the file the zip's manifest.json names as room.json ({archivePath "payload/file_01357.json", originalPath
// "room.json", role "original-geometry-json"}: the real archive names nothing room.json), else a member named room.json
// (the largest); a stored member is sliced as it is, a deflated one inflated (DecompressionStream "deflate-raw"), never
// past JSON_MAX. Any other zip (a USDZ, a model) goes on as it was picked. roomplan_import.parse_zip reads a zip the same
// way on the server, for a Full Dataset ZIP small enough to be sent whole.
// What is sent is a zip of the scan's one room.json without RoomPlan's coreModel (its own model of the room, most of a
// real room.json, which PadSpan never reads): deflated where the browser can (CompressionStream "deflate-raw"), stored
// where it can't. The server reads it as a Full Dataset ZIP (parse_zip: "dataset") and counts it once, when the scan is
// made (scan_lofts.count_import): never twice, never for a send asked again. So two limits hold: its room.json at most
// JSON_MAX as it lies in the dataset (what is read), and the zip sent, lean and packed, at most UPLOAD_MAX (what one
// upload takes, rough_plan.js SCAN_MAX_BYTES). A RoomPlan JSON packs to about a quarter, so where the browser deflates
// the first is the one met; where it can only store, the second. Said plainly, each in its own words and never as the
// "export the room scan itself, not a 3D photo model" of a file that isn't a scan: a dataset whose scan can't be read
// (no room.json, a damaged or cut-short zip), a browser too old to inflate it (or to pack one too large to go stored),
// a scan too large.

const V = new URL(import.meta.url).search;
const { t } = await import(`./i18n.js${V}`);

export const JSON_MAX = 8_000_000;          // roomplan_import.ROOM_JSON_MAX: no scan's JSON (nor its manifest) is larger
export const UPLOAD_MAX = 2_800_000;        // rough_plan.js SCAN_MAX_BYTES: what one upload takes (ws_maps.SCAN_MAX_B64)
export const SCAN_ROLE = "original-geometry-json";
const TAIL = 65_557;                        // the end of central directory record, and the longest comment after it
const CD_MAX = 64_000_000;                  // a central directory larger than this is no scan's

const u16 = (b, o) => b[o] | (b[o + 1] << 8);
const u32 = (b, o) => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;
const u64 = (b, o) => u32(b, o) + u32(b, o + 4) * 2 ** 32;
const bytes = async (blob, a, b) => new Uint8Array(await blob.slice(a, b).arrayBuffer());
const base = (n) => String(n || "").replace(/\\/g, "/").split("/").pop().toLowerCase();
/** Whether this browser has a (De)CompressionStream that does "deflate-raw" (older ones have none, or only gzip). */
const can = (C) => { try { return typeof C === "function" && !!new C("deflate-raw"); } catch (_) { return false; } };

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
  if (m.method !== 8 || !can(globalThis.DecompressionStream)) return null;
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

/** The member holding the scan: the one the manifest names as room.json (its own role first), else one named room.json;
 *  and whether the zip is a scanning app's dataset at all (a manifest listing its files' original paths, or a room.json). */
export async function scanMember(file, list) {
  const man = list.find(m => m.name.toLowerCase() === "manifest.json");
  let dataset = list.some(m => base(m.name) === "room.json");
  if (man) {
    try {
      const doc = JSON.parse(new TextDecoder().decode(await read(file, man)));
      const listed = doc && Array.isArray(doc.files) ? doc.files.filter(f => f && typeof f.archivePath === "string") : [];
      if (listed.some(f => typeof f.originalPath === "string")) dataset = true;
      const files = listed.filter(f => base(f.originalPath) === "room.json");
      const pick = files.find(f => f.role === SCAN_ROLE) || files[0];
      const m = pick && list.find(x => x.name === pick.archivePath);
      if (m) return { m, dataset: true };
    } catch (_) { /* no manifest to go by: by name */ }
  }
  return { m: list.filter(m => base(m.name) === "room.json").sort((a, b) => b.size - a.size)[0] || null, dataset };
}

let CRC = null;
const crc32 = (u8) => {
  if (!CRC) {
    CRC = new Uint32Array(256);
    for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; CRC[n] = c >>> 0; }
  }
  let c = 0xffffffff;
  for (let i = 0; i < u8.length; i++) c = CRC[(c ^ u8[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
};

/** The scan's JSON without RoomPlan's coreModel (at its top and in each of a structure's rooms): its bytes as they are
 *  where it has none, or isn't JSON (the server says what is wrong with it). */
export function lean(u8) {
  let doc;
  try { doc = JSON.parse(new TextDecoder().decode(u8)); } catch (_) { return u8; }
  const parts = doc && typeof doc === "object" ? [doc, ...(Array.isArray(doc.rooms) ? doc.rooms : [])] : [];
  const has = parts.filter(p => p && typeof p === "object" && Object.prototype.hasOwnProperty.call(p, "coreModel"));
  if (!has.length) return u8;
  for (const p of has) delete p.coreModel;
  return new TextEncoder().encode(JSON.stringify(doc));
}

/** A zip of one room.json holding `json` (the server's parse_zip reads it by that name): deflated where the browser
 *  can, stored where it can't. */
export async function pack(json) {
  const deflate = can(globalThis.CompressionStream);
  const body = deflate ? new Uint8Array(await new Response(new Blob([json]).stream().pipeThrough(new CompressionStream("deflate-raw"))).arrayBuffer()) : json;
  const name = new TextEncoder().encode("room.json"), crc = crc32(json), method = deflate ? 8 : 0;
  const head = (sig, n) => { const b = new Uint8Array(n), d = new DataView(b.buffer); d.setUint32(0, sig, true); return [b, d]; };
  const [lh, l] = head(0x04034b50, 30);
  l.setUint16(4, 20, true); l.setUint16(8, method, true); l.setUint32(14, crc, true); l.setUint32(18, body.length, true);
  l.setUint32(22, json.length, true); l.setUint16(26, name.length, true);
  const [ch, c] = head(0x02014b50, 46);
  c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(10, method, true); c.setUint32(16, crc, true); c.setUint32(20, body.length, true);
  c.setUint32(24, json.length, true); c.setUint16(28, name.length, true);
  const [eh, e] = head(0x06054b50, 22);
  const cdOff = 30 + name.length + body.length;
  e.setUint16(8, 1, true); e.setUint16(10, 1, true); e.setUint32(12, 46 + name.length, true); e.setUint32(16, cdOff, true);
  return new Blob([lh, name, body, ch, name, eh]);
}

const TOO_BIG = (bytes) => t("The scan in this ZIP is {mb} MB: too large to send, even packed. Scan fewer rooms at a time.",
  { mb: (bytes / 1e6).toFixed(1) });
const UNREADABLE = () => t("This ZIP holds no room scan PadSpan can read: its room.json is missing or damaged. In OpenPlan3D, export the Full Dataset ZIP again, or the scan as USDZ.");
const OLD_BROWSER = () => t("This browser is too old to unpack and send the scan in this ZIP. Open PadSpan in a current Chrome, Edge, Firefox or Safari and pick the ZIP again, or export the scan from OpenPlan3D as USDZ.");

/** The scan in a Full Dataset ZIP as a file of its own: a zip of its lean room.json (see above), named after the
 *  dataset; {refused: words} for a dataset whose scan can't be read or sent; null for a file that is no zip or no
 *  dataset, which goes on as it was picked. */
export async function scanOf(file) {
  let dataset = false;
  try {
    if (!file || !(Number(file.size) >= 22)) return null;
    const sig = await bytes(file, 0, 30);
    if (u32(sig, 0) !== 0x04034b50) return null;
    const list = await members(file);
    if (!list) {         // no directory: cut short or damaged. A dataset all the same where its first member says so
      const first = base(new TextDecoder().decode(await bytes(file, 30, 30 + u16(sig, 26))));   // (the real one's: its manifest)
      return first === "manifest.json" || first === "room.json" ? { refused: UNREADABLE() } : null;
    }
    const found = await scanMember(file, list), m = found.m;
    dataset = found.dataset;
    if (!m) return dataset ? { refused: UNREADABLE() } : null;
    if (m.size > JSON_MAX) return { refused: TOO_BIG(m.size) };
    if (m.method === 8 && !can(globalThis.DecompressionStream)) return { refused: OLD_BROWSER() };
    const raw = await read(file, m);
    if (!raw) return { refused: UNREADABLE() };
    const json = lean(raw), packed = await pack(json);
    const stem = String(file.name || "scan").replace(/\.[^.]+$/, "");
    if (packed.size <= UPLOAD_MAX) return new File([packed], stem + ".zip", { type: "application/zip" });
    return { refused: can(globalThis.CompressionStream) ? TOO_BIG(json.length) : OLD_BROWSER() };
  } catch (_) {
    return dataset ? { refused: UNREADABLE() } : null;
  }
}
