# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""THE near-field rule (2026-12-21, the Radio verifier): was a reading taken right at its own receiver?

A phone held against a receiver is heard at about -35 dB from a few centimetres away. Every distance law clamps a
distance that small (the signal map at 0.5 m, the fits at 0.3 m), so such a reading makes its receiver look far louder
than it is, and phones are pushed away from it on a floor with few readings. It is contact, not distance.

Narrow on purpose, so a house without verifier checks reads every reading as before: a reading is contact only where
the point says the phone was held at that receiver (the verifier's receiver_check), or where the point's own height
and the receiver's are both known and the two lie within CONTACT_M of each other in 3D. A point with no height of its
own (every Pin & Listen point) is never contact by its place: the distance laws carry it at the usual carry height, as
they always did. Pure Python, no Home Assistant import: calibration_store and signal_map both read it."""

from __future__ import annotations

import math
from typing import Any

CONTACT_M = 0.3


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def receiver_at(pos: Any) -> tuple[float, float, str, float | None] | None:
    """(x_m, y_m, floor_id, height above its floor or None) of a receiver from its fabric place (scanner_positions_m's
    entry), or None where it has no place."""
    if not isinstance(pos, dict) or not all(isinstance(pos.get(k), (int, float)) for k in ("x_m", "y_m")):
        return None
    z = pos.get("z_m")
    return (float(pos["x_m"]), float(pos["y_m"]), str(pos.get("floor_id") or ""), float(z) if _num(z) else None)


def contact(place: Any, source: Any, at: tuple | None = None) -> bool:
    """Was this reading of `source` taken right at that receiver? place: a point (or a radio_model visit or a signal
    map square, its height "h"); at: the receiver (receiver_at), None for what the place itself says. True where the
    place says the phone was held at that receiver (the verifier's receiver_check: so even after the receiver is
    moved), or, the place's height and the receiver's both known, the two lie on one floor within CONTACT_M in 3D."""
    if not isinstance(place, dict):
        return False
    rc = place.get("receiver_check")
    if isinstance(rc, dict) and rc.get("source") and str(rc["source"]) == str(source):
        return True
    if at is None or at[3] is None or str(place.get("floor_id") or "") != str(at[2] or ""):
        return False
    x, y, h = place.get("x_m"), place.get("y_m"), place.get("device_height_m", place.get("h"))
    if not (_num(x) and _num(y) and _num(h)):
        return False
    return math.dist((float(x), float(y), float(h)), (at[0], at[1], at[3])) <= CONTACT_M


def distance_point(p: Any, ats: dict[str, tuple] | None = None) -> Any:
    """THE point as any model or score reads it (the week's review, 2026-12-22: "left out of every model" held only for
    the models that each called contact()): its readings taken right at their receiver (contact) left out. The very same
    dict where it has none, so a house without verifier checks reads exactly what it did; else a copy, the stored point
    never changed. ats: {receiver: receiver_at(its place)}; None, only what the point itself says (its check)."""
    if not isinstance(p, dict):
        return p
    rs = p.get("scanner_readings") or ()
    keep = [r for r in rs if not (isinstance(r, dict) and r.get("source")
                                  and contact(p, r["source"], (ats or {}).get(str(r["source"]))))]
    return p if len(keep) == len(rs) else {**p, "scanner_readings": keep}


def distance_points(points: Any, ats: dict[str, tuple] | None = None) -> list:
    """distance_point of each point."""
    return [distance_point(p, ats) for p in points or ()]
