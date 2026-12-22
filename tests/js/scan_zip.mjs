// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// A Full Dataset ZIP read in the browser (views/scan_zip.js), on zips made here: one shaped as OpenPlan3D's real export
// (stored, a manifest.json first naming each file by its original path, camera frames, the scan as payload/file_N.json:
// nothing named room.json); a deflated one with folder/room.json; one in ZIP64 form; a USDZ-like zip with no scan; a
// file that is no zip; a scan past the limit (said plainly); a dataset with no scan (said plainly); a scan larger than one
// upload (sent packed, as a zip of its room.json, and read back whole). Only the scan comes back, as a file of its own,
// byte for byte; the rest goes on as picked. Counted once (scan_lofts:dataset) where a context is given, in live data only.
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
const same = async (f, want) => !!f && Buffer.compare(Buffer.from(await f.arrayBuffer()), want) === 0;
const told = [];
const ctx = (mode = "live") => ({ state: { dataMode: mode }, actions: { telemetryEvent: (n) => told.push(n) } });

{
  const f = await SZ.scanOf(zip([["manifest.json", MANIFEST], ...FRAMES.map(([a, b]) => [a, b])]), ctx());
  check("The real export's shape: the scan the manifest names as room.json, byte for byte, as a .json file",
    await same(f, SCAN) && f.name === "Scan-2026-12-21.json" && f.type === "application/json", f && f.name);
  check("Counted once, as a Full Dataset ZIP read", JSON.stringify(told) === JSON.stringify(["scan_lofts:dataset"]), told);
}
{
  const f = await SZ.scanOf(zip([["Scan-2026-12-21/session.json", Buffer.from("{}"), true], ["Scan-2026-12-21/room.json", SCAN, true]]), ctx("sample"));
  check("A deflated zip with a folder's room.json: inflated", await same(f, SCAN));
  check("Not counted outside live data", told.length === 1, told);
}
check("ZIP64 directory: read the same", await same(await SZ.scanOf(zip([["manifest.json", MANIFEST], ...FRAMES.map(([a, b]) => [a, b])], true)), SCAN));
check("A USDZ-like zip with no scan in it goes on as picked", (await SZ.scanOf(zip([["Room.usda", Buffer.from("#usda 1.0")], ["assets/Wall1.usda", Buffer.from("#usda")]]))) === null);
check("A file that is no zip goes on as picked", (await SZ.scanOf(new File([Buffer.from('{"walls": []}')], "room.json"))) === null);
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
// Larger than one upload, under the reader's limit: packed as a zip of its room.json, read back byte for byte (the
// server reads it the same way: test_scan_lofts.py parses `packed`).
const LARGE = Buffer.from(JSON.stringify({ ...JSON.parse(SCAN), note: "x".repeat(SZ.UPLOAD_MAX + 1000) }));
const packed = await SZ.scanOf(zip([["manifest.json", MANIFEST], ...FRAMES.map(([a, b]) => [a, b === SCAN ? LARGE : b])]));
const back = packed && !packed.refused && await SZ.read(packed, (await SZ.scanMember(packed, await SZ.members(packed))).m);
check("A scan larger than one upload is sent packed, under the limit, and reads back whole",
  !!packed && packed.name === "Scan-2026-12-21.zip" && packed.size <= SZ.UPLOAD_MAX && !!back && Buffer.compare(Buffer.from(back), LARGE) === 0, packed && packed.size);
const packedB64 = packed && !packed.refused ? Buffer.from(await packed.arrayBuffer()).toString("base64") : null;
{
  const bad = Buffer.from(JSON.stringify({ files: [{ archivePath: "payload/nowhere.json", originalPath: "room.json", role: "original-geometry-json" }] }));
  check("A manifest naming a file the zip lacks: a room.json by name instead", await same(await SZ.scanOf(zip([["manifest.json", bad], ["x/room.json", SCAN]])), SCAN));
}

console.log(JSON.stringify({ cases, failures, packed: packedB64 }));
