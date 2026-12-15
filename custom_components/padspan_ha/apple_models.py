# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Which iPhones and iPads have a LiDAR sensor, by the model identifier the
Home Assistant Companion app registers ("iPhone18,3"; the mobile_app device's
`model`). The one table: the room-scan walk-through (views/rough_plan.js)
asks the server (ws_companion.ws_my_apple_devices) and says it up front when
the phone in hand can't scan a room.

`lidar(model)` is True, False, or None. False only for an identifier known
to have none: every iPhone before iPhone13,3 (the iPhone 12 Pro was the first
iPhone with LiDAR), every iPad before iPad8,9 (the 2020 iPad Pro was the
first iPad with it), every iPod, and the later models listed below. Anything
else (a newer identifier than this table, a typo, a Mac) is None, and the
walk-through keeps its question.
"""

from __future__ import annotations

import re

# Identifier -> the name Apple sells it under. Checked against the published
# identifier lists, 2026-12-13.
LIDAR: dict[str, str] = {
    "iPhone13,3": "iPhone 12 Pro", "iPhone13,4": "iPhone 12 Pro Max",
    "iPhone14,2": "iPhone 13 Pro", "iPhone14,3": "iPhone 13 Pro Max",
    "iPhone15,2": "iPhone 14 Pro", "iPhone15,3": "iPhone 14 Pro Max",
    "iPhone16,1": "iPhone 15 Pro", "iPhone16,2": "iPhone 15 Pro Max",
    "iPhone17,1": "iPhone 16 Pro", "iPhone17,2": "iPhone 16 Pro Max",
    "iPhone18,1": "iPhone 17 Pro", "iPhone18,2": "iPhone 17 Pro Max",
    **{f"iPad8,{i}": "iPad Pro (2020)" for i in range(9, 13)},
    **{f"iPad13,{i}": "iPad Pro (2021)" for i in range(4, 12)},
    **{f"iPad14,{i}": "iPad Pro (2022)" for i in range(3, 7)},
    **{f"iPad16,{i}": "iPad Pro (2024)" for i in range(3, 7)},
}
NO_LIDAR: dict[str, str] = {
    "iPhone12,1": "iPhone 11", "iPhone12,3": "iPhone 11 Pro", "iPhone12,5": "iPhone 11 Pro Max",
    "iPhone12,8": "iPhone SE (2nd generation)",
    "iPhone13,1": "iPhone 12 mini", "iPhone13,2": "iPhone 12",
    "iPhone14,4": "iPhone 13 mini", "iPhone14,5": "iPhone 13", "iPhone14,6": "iPhone SE (3rd generation)",
    "iPhone14,7": "iPhone 14", "iPhone14,8": "iPhone 14 Plus",
    "iPhone15,4": "iPhone 15", "iPhone15,5": "iPhone 15 Plus",
    "iPhone17,3": "iPhone 16", "iPhone17,4": "iPhone 16 Plus", "iPhone17,5": "iPhone 16e",
    "iPhone18,3": "iPhone 17", "iPhone18,4": "iPhone Air", "iPhone18,5": "iPhone 17e",
    **{f"iPad8,{i}": "iPad Pro (2018)" for i in range(1, 9)},
    "iPad11,1": "iPad mini (5th generation)", "iPad11,2": "iPad mini (5th generation)",
    "iPad11,3": "iPad Air (3rd generation)", "iPad11,4": "iPad Air (3rd generation)",
    "iPad11,6": "iPad (8th generation)", "iPad11,7": "iPad (8th generation)",
    "iPad12,1": "iPad (9th generation)", "iPad12,2": "iPad (9th generation)",
    "iPad13,1": "iPad Air (4th generation)", "iPad13,2": "iPad Air (4th generation)",
    "iPad13,16": "iPad Air (5th generation)", "iPad13,17": "iPad Air (5th generation)",
    "iPad13,18": "iPad (10th generation)", "iPad13,19": "iPad (10th generation)",
    "iPad14,1": "iPad mini (6th generation)", "iPad14,2": "iPad mini (6th generation)",
    **{f"iPad14,{i}": "iPad Air (M2)" for i in range(8, 12)},
    **{f"iPad15,{i}": "iPad Air (M3)" for i in range(3, 7)},
    "iPad15,7": "iPad (A16)", "iPad15,8": "iPad (A16)",
    "iPad16,1": "iPad mini (A17 Pro)", "iPad16,2": "iPad mini (A17 Pro)",
    **{f"iPad16,{i}": "iPad Air (M4)" for i in range(8, 12)},
}
assert not set(LIDAR) & set(NO_LIDAR)

_ID = re.compile(r"(iPhone|iPad|iPod)(\d+),(\d+)")


def lidar(model: str | None) -> bool | None:
    """True / False for an identifier known either way, else None."""
    m = _ID.fullmatch(str(model or "").strip())
    if not m:
        return None
    ident = m.group(0)
    if ident in LIDAR:
        return True
    if ident in NO_LIDAR:
        return False
    kind, major, minor = m.group(1), int(m.group(2)), int(m.group(3))
    if kind == "iPod":
        return False
    if kind == "iPhone" and major <= 12:
        return False
    if kind == "iPad" and (major <= 7 or (major == 8 and minor <= 8)):
        return False
    return None


def marketing_name(model: str | None) -> str:
    """The name it is sold under, where this table has it; else ""."""
    m = str(model or "").strip()
    return LIDAR.get(m) or NO_LIDAR.get(m) or ""


def is_apple_handheld(model: str | None) -> bool:
    """An iPhone, iPad or iPod identifier (not a Mac or a watch)."""
    return bool(_ID.fullmatch(str(model or "").strip()))
