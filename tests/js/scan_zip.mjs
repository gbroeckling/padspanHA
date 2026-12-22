// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A Full Dataset ZIP read in the browser (views/scan_zip.js), on zips made here: one shaped as OpenPlan3D's real export
// (stored, a manifest.json first naming each file by its original path, camera frames, the scan as payload/file_N.json:
// nothing named room.json); a deflated one with folder/room.json; one in ZIP64 form; a USDZ-like zip with no scan; a
// file that is no zip; a scan past the limit (said plainly); a dataset with no scan, or cut short (said plainly); a scan
// larger than one upload, of numbers as a real scan is (sent packed, read back whole; too large even packed: said); a
// browser with no "deflate-raw" either way (stored where that fits, else said plainly). Only the scan comes back, as a
// zip of its room.json (byte for byte, or without RoomPlan's coreModel where it has one); the rest goes on as picked.
// Never counted here: the server counts a dataset once, when its scan is made.
//
// usage: scan_zip.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...] }

import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { crc32, deflateRawSync } from "node:zlib";

const WWW = process.argv[2];
const SZ = await import(pathToFileURL(join(WWW, "views", "scan_zip.js")).href);
const failures = [], cases = {};
const check = (name, ok, detail) => { cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

/** A zip of [name, bytes, deflate?], its central directory after; `zip64`: the ZIP64 end records, the sizes in its extra. */
function zip(entries, zip64 = false) {
  const local = [], central = [];
  let off = 0;
  for (const [name, data, deflate] of entries) {
    const nm = Buffer.from(name), body = deflate ? deflateRawSync(data) : Buffer.from(data), crc = crc32(data);
    const lh = Buffer.alloc(30);
    lh.writeUInt32LE(0x04034b50, 0); lh.writeUInt16LE(20, 4); lh.writeUInt16LE(deflate ? 8 : 0, 8); lh.writeUInt32LE(crc, 14);
    lh.writeUInt32LE(body.length, 18); lh.writeUInt32LE(data.length, 22); lh.writeUInt16LE(nm.length, 26);
    local.push(lh, nm, body);
    const extra = zip64 ? Buffer.alloc(28) : Buffer.alloc(0);
    if (zip64) { extra.writeUInt16LE(1, 0); extra.writeUInt16LE(24, 2); extra.writeBigUInt64LE(BigInt(data.length), 4); extra.writeBigUInt64LE(BigInt(body.length), 12); extra.writeBigUInt64LE(BigInt(off), 20); }
    const ch = Buffer.alloc(46);
    ch.writeUInt32LE(0x02014b50, 0); ch.writeUInt16LE(45, 4); ch.writeUInt16LE(20, 6); ch.writeUInt16LE(deflate ? 8 : 0, 10); ch.writeUInt32LE(crc, 16);
    ch.writeUInt32LE(zip64 ? 0xffffffff : body.length, 20); ch.writeUInt32LE(zip64 ? 0xffffffff : data.length, 24);
    ch.writeUInt16LE(nm.length, 28); ch.writeUInt16LE(extra.length, 30); ch.writeUInt32LE(zip64 ? 0xffffffff : off, 42);
    central.push(ch, nm, extra);
    off += 30 + nm.length + body.length;
  }
  const cd = Buffer.concat(central), tail = [];
  if (zip64) {
    const rec = Buffer.alloc(56);
    rec.writeUInt32LE(0x06064b50, 0); rec.writeBigUInt64LE(44n, 4); rec.writeBigUInt64LE(BigInt(entries.length), 24); rec.writeBigUInt64LE(BigInt(entries.length), 32);
    rec.writeBigUInt64LE(BigInt(cd.length), 40); rec.writeBigUInt64LE(BigInt(off), 48);
    const loc = Buffer.alloc(20);
    loc.writeUInt32LE(0x07064b50, 0); loc.writeBigUInt64LE(BigInt(off + cd.length), 8); loc.writeUInt32LE(1, 16);
    tail.push(rec, loc);
  }
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(zip64 ? 0xffff : entries.length, 8); end.writeUInt16LE(zip64 ? 0xffff : entries.length, 10);
  end.writeUInt32LE(zip64 ? 0xffffffff : cd.length, 12); end.writeUInt32LE(zip64 ? 0xffffffff : off, 16);
  return new File([Buffer.concat([...local, cd, ...tail, end])], "Scan-2026-12-21.zip");
}

const SCAN = Buffer.from(JSON.stringify({ walls: [{ identifier: "W1", category: { wall: {} }, dimensions: [4, 2.5, 0],
  transform: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 2, -0.2, 0, 1] }], floors: [], version: 2 }));
const FRAMES = [["payload/file_00000.heic", Buffer.alloc(2000, 7), "frame_00000.heic", "frame-image"],
  ["payload/file_00001.json", Buffer.from('{"t": 1}'), "frame_00000.json", "frame-metadata"],
  ["payload/file_00002.json", SCAN, "room.json", "original-geometry-json"],
  ["payload/file_00003.usdz", Buffer.from("PK model"), "room.usdz", "original-geometry-model"]];
const MANIFEST = Buffer.from(JSON.stringify({ archiveProfile: "stored-zip-v1", format: "openplan3d-scan", version: 1,
  files: FRAMES.map(([a, b, o, r]) => ({ archivePath: a, byteCount: b.length, originalPath: o, role: r })) }));
/** The room.json a zip sent holds, read back as the server reads it (by that name). */
const inner = async (f) => {
  if (!(f instanceof File) || f.type !== "application/zip") return null;
  const list = await SZ.members(f), m = list && list.find(x => x.name === "room.json");
  const u8 = m && await SZ.read(f, m);
  return u8 ? Buffer.from(u8) : null;
};
const same = async (f, want) => { const b = await inner(f); return !!b && Buffer.compare(b, want) === 0; };
const REAL = () => zip([["manifest.json", MANIFEST], ...FRAMES.map(([a, b]) => [a, b])]);

{
  const f = await SZ.scanOf(REAL());
  check("The real export's shape: the scan the manifest names as room.json, byte for byte, sent as a zip of its room.json",
    await same(f, SCAN) && f.name === "Scan-2026-12-21.zip" && f.type === "application/zip", f && f.name);
}
check("A deflated zip with a folder's room.json: inflated", await same(await SZ.scanOf(zip([["Scan-2026-12-21/session.json", Buffer.from("{}"), true], ["Scan-2026-12-21/room.json", SCAN, true]])), SCAN));
check("ZIP64 directory: read the same", await same(await SZ.scanOf(zip([["manifest.json", MANIFEST], ...FRAMES.map(([a, b]) => [a, b])], true)), SCAN));
check("A USDZ-like zip with no scan in it goes on as picked", (await SZ.scanOf(zip([["Room.usda", Buffer.from("#usda 1.0")], ["assets/Wall1.usda", Buffer.from("#usda")]]))) === null);
check("A file that is no zip goes on as picked", (await SZ.scanOf(new File([Buffer.from('{"walls": []}')], "room.json"))) === null);
{
  const doc = { ...JSON.parse(SCAN), coreModel: "Q".repeat(50_000), rooms: [{ walls: [], coreModel: "R".repeat(1000) }] };
  const f = await SZ.scanOf(zip([["room.json", Buffer.from(JSON.stringify(doc))]]));
  const back = await inner(f), got = back && JSON.parse(back.toString("utf-8"));
  check("RoomPlan's coreModel (never read) is left out, at the top and in a structure's rooms; the rest as it was",
    !!got && !("coreModel" in got) && !("coreModel" in got.rooms[0]) && JSON.stringify(got.walls) === JSON.stringify(doc.walls) && back.length < 1000, back && back.length);
}
{
  const big = Buffer.alloc(SZ.JSON_MAX + 10, 32);
  const r1 = await SZ.scanOf(zip([["room.json", big]])), r2 = await SZ.scanOf(zip([["room.json", big, true]]));
  check("A scan past the reader's limit is said too large, plainly (stored)", !!r1 && /8\.0 MB: too large to send/.test(r1.refused || ""), r1);
  check("...and deflated", !!r2 && /too large to send/.test(r2.refused || ""), r2);
}
{
  const r = await SZ.scanOf(zip([["manifest.json", Buffer.from(JSON.stringify({ files: [{ archivePath: "payload/file_00000.heic", originalPath: "frame_00000.heic" }] }))],
    ["payload/file_00000.heic", Buffer.alloc(100, 1)]]));
  check("A dataset whose scan is missing is said so, not taken for a 3D photo model", !!r && /no room scan .* can read/.test(r.refused || ""), r);
}
{
  const whole = Buffer.from(await REAL().arrayBuffer()), cut = (b) => new File([b.subarray(0, Math.floor(b.length * 0.6))], "Scan-2026-12-21.zip");
  const r = await SZ.scanOf(cut(whole));
  check("A dataset ZIP cut short (its directory lost) is said damaged, not taken for a 3D photo model", !!r && /no room scan .* can read/.test(r.refused || ""), r);
  const usdz = Buffer.from(await zip([["Room.usda", Buffer.alloc(4000, 35)], ["assets/Wall1.usda", Buffer.from("#usda")]]).arrayBuffer());
  check("...a USDZ cut short goes on as picked (the server says what it is)", (await SZ.scanOf(cut(usdz))) === null);
}
// A RoomPlan JSON is numbers: a scan of many walls, each with its own transform and identifier (a seeded draw, so the
// same every run), packs to about a quarter, as the real one's does, not to nothing as repeated text would; walls of
// many polygon corners, nearly all digits, to under half.
let seed = 12345;
const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
const hex = (n) => Array.from({ length: n }, () => "0123456789ABCDEF"[Math.floor(rnd() * 16)]).join("");
const wallsUpTo = (bytes, corners = 0) => {
  const walls = [];
  let n = 0;
  while (n < bytes) {
    const a = rnd() * 6.283185307179586, c = Math.cos(a), sn = Math.sin(a);
    const w = { category: { wall: {} }, confidence: { high: {} }, dimensions: [0.5 + rnd() * 6, 2.3 + rnd() * 0.4, 0], identifier: `${hex(8)}-${hex(4)}-${hex(4)}-${hex(4)}-${hex(12)}`,
      parentIdentifier: null, polygonCorners: Array.from({ length: corners }, () => [rnd() * 10 - 5, rnd() * 3 - 1.5, 0]), story: 0, transform: [c, 0, -sn, 0, 0, 1, 0, 0, sn, 0, c, 0, rnd() * 30 - 15, rnd() * 0.2 - 1.3, rnd() * 30 - 15, 1] };
    walls.push(w);
    n += JSON.stringify(w).length + 1;
  }
  return walls;
};
const LARGE_WALLS = wallsUpTo(SZ.UPLOAD_MAX + 400_000);
const LARGE = Buffer.from(JSON.stringify({ walls: LARGE_WALLS, floors: [], doors: [], windows: [], openings: [], objects: [], sections: [], version: 2, story: 0 }));
const withScan = (scan) => zip([["manifest.json", MANIFEST], ...FRAMES.map(([a, b]) => [a, b === SCAN ? scan : b])]);
const packed = await SZ.scanOf(withScan(LARGE));
check("A scan of real numbers larger than one upload is sent packed, under the limit, and reads back whole",
  !!packed && packed.name === "Scan-2026-12-21.zip" && packed.size <= SZ.UPLOAD_MAX && await same(packed, LARGE), packed && (packed.size || packed.refused));
const packedB64 = packed && !packed.refused ? Buffer.from(await packed.arrayBuffer()).toString("base64") : null;
{
  const huge = Buffer.from(JSON.stringify({ walls: wallsUpTo(SZ.JSON_MAX - 300_000, 40), floors: [], version: 2 }));
  const r = await SZ.scanOf(withScan(huge));
  check("Under the reader's limit but too large for one upload even packed: said so, plainly", !!r && /too large to send, even packed/.test(r.refused || ""), r && (r.size || r.refused));
}
{
  const bad = Buffer.from(JSON.stringify({ files: [{ archivePath: "payload/nowhere.json", originalPath: "room.json", role: "original-geometry-json" }] }));
  check("A manifest naming a file the zip lacks: a room.json by name instead", await same(await SZ.scanOf(zip([["manifest.json", bad], ["x/room.json", SCAN]])), SCAN));
}
// A browser too old for "deflate-raw": none at all, or one that knows only gzip.
{
  const CS = globalThis.CompressionStream, DS = globalThis.DecompressionStream;
  class GzipOnly { constructor(f) { if (f !== "gzip") throw new TypeError("Unsupported compression format"); } }
  try {
    globalThis.CompressionStream = undefined;
    const small = await SZ.scanOf(REAL());
    check("No CompressionStream: a scan that fits stored is sent stored, whole", await same(small, SCAN), small);
    const r = await SZ.scanOf(withScan(LARGE));
    check("...one that would need packing: the browser is said too old, not the scan too large", !!r && /browser is too old/.test(r.refused || ""), r);
    globalThis.CompressionStream = GzipOnly; globalThis.DecompressionStream = GzipOnly;
    const d = await SZ.scanOf(zip([["Scan-2026-12-21/room.json", SCAN, true]]));
    check("No \"deflate-raw\" to inflate a deflated scan: the browser is said too old, not taken for a 3D photo model", !!d && /browser is too old/.test(d.refused || ""), d);
    globalThis.DecompressionStream = undefined;
    check("...nor any DecompressionStream: the same", /browser is too old/.test(((await SZ.scanOf(zip([["room.json", SCAN, true]]))) || {}).refused || ""));
  } finally {
    globalThis.CompressionStream = CS; globalThis.DecompressionStream = DS;
  }
}

console.log(JSON.stringify({ cases, failures, packed: packedB64, packed_walls: LARGE_WALLS.length }));
