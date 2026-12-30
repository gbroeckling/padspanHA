#!/usr/bin/env python
"""Build the key reader's firmware for the installer on padspan.traks.ca/guides/iphone-key-reader/.

    python scripts/build_key_reader.py                  # all four chips
    python scripts/build_key_reader.py --chip esp32c3   # one chip

WHY THIS EXISTS
An iPhone or Apple Watch is recognised by its key (the IRK), and the easy way to
read the key is irk-capture (github.com/DerekSeaman/irk-capture) on an ESP32.
Until now that meant installing ESPHome and writing YAML. The guide page installs
a ready-made firmware from the browser instead, with ESP Web Tools, and this
script makes that firmware: one build per chip, from the public configs in
site/guides/iphone-key-reader/firmware/<chip>.factory.yaml (which take in
<chip>.yaml and add the update check). For each chip it copies two images:

  firmware/<chip>/firmware.factory.bin   the whole flash, for the page's installer
  firmware/<chip>/firmware.ota.bin       the app alone, for the update Home Assistant offers

and writes firmware/manifest.json: its name and version, and per chip the OTA
image's path and MD5. A board reads the manifest on the main branch
(raw.githubusercontent.com) and offers an update when its version differs from
the board's own (esphome.project.version), so updates go out once a new version
reaches main. Commit the eight .bin files and the manifest with the configs they
were built from.

It runs where ESPHome builds (a Linux machine with internet access: ESPHome
fetches irk-capture v1.8.2 and the ESP-IDF toolchain), with exactly ESPHome
2026.12.3, the version this firmware was built and checked with. Any other
version is refused before anything is built:

    pip install esphome==2026.12.3

Each chip builds in its own folder under build/key-reader/ (ignored by git), so
the four builds don't overwrite each other. A built image whose header names
another chip is refused rather than copied. Building only some chips is refused
after a version change, so the manifest never names a version that some chips'
images aren't.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "site" / "guides" / "iphone-key-reader" / "firmware"
WORK = ROOT / "build" / "key-reader"
ESPHOME_VERSION = "2026.12.3"
# irk-capture's release: both refs and esphome.project.version in each <chip>.yaml, and the manifest's version.
# Only ever move it forward. A board installed from the page reads manifest.json on the main branch and offers an
# update whenever the manifest's version differs from its own (ESPHome compares the two strings for equality, not
# order), so an older version here would be offered as an "update" too. Updates go out when this reaches main.
IRK_VERSION = "1.8.2"
RELEASE_URL = f"https://github.com/DerekSeaman/irk-capture/releases/tag/v{IRK_VERSION}"
SUMMARY = (f"irk-capture {IRK_VERSION}: advertising stays off when you turn it off, Bluetooth recovers when it "
           "never starts, and the firmware is smaller.")
MANIFEST = FIRMWARE / "manifest.json"
# chip -> (where the bootloader image starts in firmware.factory.bin, the chip id in its header).
# The ESP-IDF image header: byte 0 is 0xE9, bytes 12-13 the chip id (little-endian). firmware.ota.bin is the app
# image alone, with the same header at offset 0.
CHIPS = {"esp32": (0x1000, 0x0000), "esp32c3": (0x0, 0x0005), "esp32s3": (0x0, 0x0009), "esp32c6": (0x0, 0x000D)}


def output_path(chip: str) -> pathlib.Path:
    """Where firmware/manifest.json expects this chip's factory image (the page's installer)."""
    return FIRMWARE / chip / "firmware.factory.bin"


def ota_output_path(chip: str) -> pathlib.Path:
    """Where firmware/manifest.json expects this chip's OTA image (the update in Home Assistant)."""
    return FIRMWARE / chip / "firmware.ota.bin"


def esphome_version() -> str:
    """The installed ESPHome's version, "" when there is none."""
    try:
        r = subprocess.run(["esphome", "version"], capture_output=True, text=True, timeout=120)
    except OSError:
        return ""
    m = re.search(r"Version:\s*(\S+)", r.stdout + r.stderr)
    return m.group(1) if m else ""


def image_problem(chip: str, data: bytes, ota: bool = False) -> str | None:
    """None when data is a factory image (or, with ota, an OTA image) for this chip."""
    start, chip_id = CHIPS[chip]
    start = 0 if ota else start
    head = data[start:start + 16]
    if len(head) < 16 or head[0] != 0xE9:
        return f"no ESP image at offset {start:#x}"
    found = int.from_bytes(head[12:14], "little")
    return None if found == chip_id else f"the image is for chip id {found:#x}, not {chip} ({chip_id:#x})"


def _one(chip: str, roots: list[pathlib.Path], name: str) -> pathlib.Path:
    built = [p for r in roots if r.is_dir() for p in r.rglob(name)]
    if len(built) != 1:
        raise SystemExit(f"{chip}: expected one {name} under {', '.join(map(str, roots))}, found {len(built)}")
    return built[0]


def build(chip: str) -> str:
    """Build one chip, copy its two images, and return the OTA image's MD5."""
    work = WORK / chip
    work.mkdir(parents=True, exist_ok=True)
    for name in (f"{chip}.yaml", f"{chip}.factory.yaml"):    # the factory file takes in the chip's file
        shutil.copyfile(FIRMWARE / name, work / name)
    config = work / f"{chip}.factory.yaml"
    print(f"\n=== {chip}: esphome compile {config.relative_to(ROOT).as_posix()} ===\n", flush=True)
    if subprocess.run(["esphome", "compile", str(config)]).returncode != 0:
        raise SystemExit(f"{chip}: esphome compile failed (above); nothing was copied for it")
    roots = [work / ".esphome"] + ([pathlib.Path(os.environ["ESPHOME_DATA_DIR"])]
                                   if os.environ.get("ESPHOME_DATA_DIR") else [])
    images = {}
    for name, ota, out in (("firmware.factory.bin", False, output_path(chip)),
                           ("firmware.ota.bin", True, ota_output_path(chip))):
        found = _one(chip, roots, name)
        data = found.read_bytes()
        problem = image_problem(chip, data, ota=ota)
        if problem:
            raise SystemExit(f"{chip}: {found}: {problem}; nothing was copied for it")
        images[out] = data
    for out, data in images.items():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        print(f"  {chip}: {len(data):,} bytes -> {out.relative_to(ROOT).as_posix()}")
    return hashlib.md5(images[ota_output_path(chip)]).hexdigest()


def manifest_name() -> str:
    return f"IRK Capture (irk-capture {IRK_VERSION}, ESPHome {ESPHOME_VERSION})"


def write_manifest(md5s: dict[str, str]) -> None:
    """The manifest's name and version, and each built chip's OTA image."""
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    m["name"], m["version"] = manifest_name(), IRK_VERSION
    for b in m["builds"]:
        chip = pathlib.PurePosixPath(b["parts"][0]["path"]).parts[0]
        if chip in md5s:
            b["ota"] = {"path": ota_output_path(chip).relative_to(FIRMWARE).as_posix(), "md5": md5s[chip],
                        "summary": SUMMARY, "release_url": RELEASE_URL}
    MANIFEST.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"  manifest.json: version {IRK_VERSION}, {len(md5s)} OTA image(s)")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=f"Build the key reader firmware (irk-capture v{IRK_VERSION}) for each chip with ESPHome "
                    f"{ESPHOME_VERSION}, put each chip's firmware.factory.bin and firmware.ota.bin where the "
                    "installer's manifest expects them, and write the manifest's version and MD5s.")
    ap.add_argument("--chip", choices=sorted(CHIPS), action="append",
                    help="build only this chip (may be given more than once); default: all four")
    args = ap.parse_args(argv)
    have = esphome_version()
    if have != ESPHOME_VERSION:
        raise SystemExit(f"ESPHome {ESPHOME_VERSION} is needed, found {have or 'none'}: "
                         f"pip install esphome=={ESPHOME_VERSION}")
    chips = sorted(set(args.chip or CHIPS), key=list(CHIPS).index)
    if len(chips) < len(CHIPS) and json.loads(MANIFEST.read_text(encoding="utf-8")).get("version") != IRK_VERSION:
        raise SystemExit(f"The manifest isn't at {IRK_VERSION} yet: build all four chips, so every chip's image "
                         "is the version the manifest names")
    md5s = {chip: build(chip) for chip in chips}
    write_manifest(md5s)
    print(f"\n{len(md5s)} chip(s) ready. Commit the images and manifest.json with the configs they were built from.")


if __name__ == "__main__":
    main(sys.argv[1:])
