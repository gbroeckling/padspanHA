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
site/guides/iphone-key-reader/firmware/<chip>.yaml, each chip's
firmware.factory.bin copied to firmware/<chip>/firmware.factory.bin, where
firmware/manifest.json (and so the installer) looks for it. Commit the four
.bin files with the configs they were built from.

It runs where ESPHome builds (a Linux machine with internet access: ESPHome
fetches irk-capture v1.7.12 and the ESP-IDF toolchain), with exactly ESPHome
2026.11.2, the version irk-capture was tested with. Any other version is refused
before anything is built:

    pip install esphome==2026.11.2

Each chip builds in its own folder under build/key-reader/ (ignored by git), so
the four builds don't overwrite each other. A built image whose header names
another chip is refused rather than copied.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "site" / "guides" / "iphone-key-reader" / "firmware"
WORK = ROOT / "build" / "key-reader"
ESPHOME_VERSION = "2026.11.2"
# chip -> (where the bootloader image starts in firmware.factory.bin, the chip id in its header).
# The ESP-IDF image header: byte 0 is 0xE9, bytes 12-13 the chip id (little-endian).
CHIPS = {"esp32": (0x1000, 0x0000), "esp32c3": (0x0, 0x0005), "esp32s3": (0x0, 0x0009), "esp32c6": (0x0, 0x000D)}


def output_path(chip: str) -> pathlib.Path:
    """Where firmware/manifest.json expects this chip's firmware."""
    return FIRMWARE / chip / "firmware.factory.bin"


def esphome_version() -> str:
    """The installed ESPHome's version, "" when there is none."""
    try:
        r = subprocess.run(["esphome", "version"], capture_output=True, text=True, timeout=120)
    except OSError:
        return ""
    m = re.search(r"Version:\s*(\S+)", r.stdout + r.stderr)
    return m.group(1) if m else ""


def image_problem(chip: str, data: bytes) -> str | None:
    """None when data is a factory image for this chip."""
    start, chip_id = CHIPS[chip]
    head = data[start:start + 16]
    if len(head) < 16 or head[0] != 0xE9:
        return f"no ESP image at offset {start:#x}"
    found = int.from_bytes(head[12:14], "little")
    return None if found == chip_id else f"the image is for chip id {found:#x}, not {chip} ({chip_id:#x})"


def build(chip: str) -> pathlib.Path:
    work = WORK / chip
    work.mkdir(parents=True, exist_ok=True)
    config = work / f"{chip}.yaml"
    shutil.copyfile(FIRMWARE / f"{chip}.yaml", config)
    print(f"\n=== {chip}: esphome compile {config.relative_to(ROOT).as_posix()} ===\n", flush=True)
    if subprocess.run(["esphome", "compile", str(config)]).returncode != 0:
        raise SystemExit(f"{chip}: esphome compile failed (above); nothing was copied for it")
    roots = [work / ".esphome"] + ([pathlib.Path(os.environ["ESPHOME_DATA_DIR"])]
                                   if os.environ.get("ESPHOME_DATA_DIR") else [])
    built = [p for r in roots if r.is_dir() for p in r.rglob("firmware.factory.bin")]
    if len(built) != 1:
        raise SystemExit(f"{chip}: expected one firmware.factory.bin under {', '.join(map(str, roots))}, "
                         f"found {len(built)}")
    data = built[0].read_bytes()
    problem = image_problem(chip, data)
    if problem:
        raise SystemExit(f"{chip}: {built[0]}: {problem}; nothing was copied for it")
    out = output_path(chip)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"  {chip}: {len(data):,} bytes -> {out.relative_to(ROOT).as_posix()}")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description="Build the key reader firmware (irk-capture v1.7.12) for each chip with ESPHome "
                    f"{ESPHOME_VERSION} and put each firmware.factory.bin where the installer's manifest expects it.")
    ap.add_argument("--chip", choices=sorted(CHIPS), action="append",
                    help="build only this chip (may be given more than once); default: all four")
    args = ap.parse_args(argv)
    have = esphome_version()
    if have != ESPHOME_VERSION:
        raise SystemExit(f"ESPHome {ESPHOME_VERSION} is needed, found {have or 'none'}: "
                         f"pip install esphome=={ESPHOME_VERSION}")
    done = [build(chip) for chip in (args.chip or list(CHIPS))]
    print(f"\n{len(done)} firmware image(s) ready. Commit them with the configs they were built from.")


if __name__ == "__main__":
    main(sys.argv[1:])
