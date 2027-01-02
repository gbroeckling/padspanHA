# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""Websocket handlers for occupancy estimation.

The number is PEOPLE in the building, never devices. A person is counted
once, however many things they carry and however many HA entities point at
their phone. Evidence, strongest first:

  1. Known people — HA ``person.*`` entities that are home (the shared rule,
     presence_rules.person_home: "home", a room PadSpan knows, a zone at
     home, or "unknown" with a device of theirs placed in the house),
     deduplicated by the device_tracker behind them (two persons on one
     phone = one person), plus IRK-resolved phones PadSpan tracks itself.
     Placed in a room when a PadSpan object is theirs (linked to their
     tracker, or labelled with the tracker's name).
  2. Phone-class emitters nobody claims — rotating (RPA) addresses whose
     advert says "phone or watch in a pocket" (Apple continuity Nearby Info /
     Handoff / …, or a wearable maker), heard strongly by two or more
     scanners. Clustered by RSSI fingerprint so a phone plus its watch plus
     its last rotation is one person. Known people who are not placed by a
     PadSpan object absorb these first; the rest are unknown people.
  3. Occupancy / presence sensors and recent motion, by room, from
     ``device_class`` — a room with a person-shaped signal and nobody placed
     in it is one more person unless an unplaced known person explains it.

Labelled things — keys, beacons, boxes, vehicles — are never people. They
are reported so the user can see what was seen and not counted.

Split out of websocket.py; registration stays there.
"""

from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .ble_enrichment import decode_apple_subtype, lookup_service_uuid
from .bluetooth_live import get_bluetooth_live
from .const import DATA_MODEL, DATA_SETTINGS, DOMAIN, NOT_LOADED_MESSAGE
from .presence_rules import (
    away_timeout_s, below_floor, device_is_theirs, home_context, is_away, is_outdoor_floor, person_home,
    person_identity,
)
from .perf_sampler import record_duration
from .ripple import KEPT_OUT as _RIPPLE_KEPT_OUT, ROOM as _RIPPLE_ROOM, kinds as _ripple_kinds
from .ws_common import admin_if_enhanced_security, trim_if_enhanced_security, _is_rpa_addr, name_text
from .quiet_errors import note as _quiet_error

_LOGGER = logging.getLogger(__name__)

# ── Gates ───────────────────────────────────────────────────────────────────
INSIDE_RSSI = -75.0        # dBm — weaker than this everywhere = outside the building
MIN_SCANNERS = 2           # one scanner only = wall bleed or a neighbour
PHONE_AD_MAX_AGE_S = 120   # a rotating address is "here" this long after its last advert;
                           # phones rotate every ~15 min, so the old address is a ghost
                           # for at most two minutes
MOTION_RECENT_S = 120      # motion that cleared this recently still says "someone"
MOTION_STUCK_S = 3600      # motion held 'on' this long is a stuck input, not a person
DEFAULT_CLUSTER_THRESH = 8.0  # dBm RMS — the clustering threshold itself; devices
                               # carried together typically differ by < 5 dBm, and
                               # this sits above that figure for measurement-noise headroom

# Apple continuity subtypes only a phone / watch / tablet in someone's hand
# or pocket sends. AirPlay, HomeKit, AirPods, iBeacon and Find My are fixed
# hardware, accessories or tags — never a person on their own.
PHONE_CLASS_APPLE = frozenset({
    "Nearby Info", "Nearby Action", "Handoff", "Hotspot",
    "Wi-Fi Join", "Wi-Fi Settings", "Siri", "AirDrop", "Magic Switch",
})
# Wearable makers whose watches and bands rotate their address like a phone, by
# their Bluetooth SIG company number: Garmin, Polar (2), Oura (2), Withings.
# Fitbit has no number under its own name in SIG's list, so it isn't here.
PHONE_CLASS_COMPANIES = frozenset({0x0087, 0x006B, 0x00D1, 0x02B2, 0x0304, 0x03FF})
# The numbers the old hand-made table called Garmin, Fitbit, Polar, Oura and
# Withings: really SiRF, yikes, GN Hearing, Logitech and Physical Enterprises.
# Only for the opt-in report's count of what the correction moved.
_OLD_PHONE_CLASS_COMPANIES = frozenset({0x0050, 0x0161, 0x0089, 0x01DA, 0x0189})
PERSON_SENSOR_CLASSES = ("occupancy", "presence", "motion")


# ── HA registry lookups (kept small so tests can replace them) ──────────────

def _entity_area_name(hass: HomeAssistant, entity_id: str) -> str | None:
    """The HA area an entity sits in — its own, else its device's."""
    try:
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import device_registry as dr
        from homeassistant.helpers import entity_registry as er
        ent = er.async_get(hass).async_get(entity_id)
        if ent is None:
            return None
        area_id = ent.area_id
        if not area_id and ent.device_id:
            dev = dr.async_get(hass).async_get(ent.device_id)
            area_id = dev.area_id if dev else None
        if not area_id:
            return None
        area = ar.async_get(hass).async_get_area(area_id)
        return area.name if area else None
    except Exception as err:  # registries missing in tests / early boot
        _quiet_error("ws_occupancy:entity_area_name")
        _LOGGER.debug("area lookup for %s failed: %s", entity_id, err)
        return None


def _match_room(name: str | None, room_names: dict[str, str]) -> str | None:
    """A room name from the fabric, matched case-insensitively."""
    key = (name or "").strip().lower()
    return room_names.get(key) if key else None


def _sensor_room(hass: HomeAssistant, state: Any, room_names: dict[str, str]) -> str | None:
    """Which room a binary_sensor speaks for: its HA area, spelled as the fabric spells it.

    The area is HA's own statement of where the sensor is — a sensor in the
    wrong area is fixed in HA, not guessed from its name here.
    """
    area = _entity_area_name(hass, state.entity_id)
    return _match_room(area, room_names) or area or None


# ── Evidence ────────────────────────────────────────────────────────────────

def _known_people(hass: HomeAssistant, objects: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """HA persons that are home, one entry per phone behind them.

    Home is the one shared rule (presence_rules.person_home): "home", a room
    PadSpan knows (a person linked to PadSpan's own tracker reads the room), a
    zone at home, or "unknown" while one of their devices among `objects` (the
    ones PadSpan sees now; None: the engine's own) is placed in the house.
    """
    people: list[dict[str, Any]] = []
    ctx = home_context(hass, objects)
    for st in hass.states.async_all("person"):
        if not person_home(hass, st, ctx):
            continue
        attrs = st.attributes or {}
        trackers, names = person_identity(hass, st)
        name = str(attrs.get("friendly_name") or st.entity_id)
        # Same tracker = same phone = same person, however many person.*
        # entities point at it (person.remote and person.pixel both on the
        # Pixel is one person).
        dup = next((p for p in people if p["trackers"] & trackers), None) if trackers else None
        if dup is not None:
            dup["aliases"].append(name)
            dup["trackers"] |= trackers
            continue
        people.append({
            "name": name, "entity_id": st.entity_id, "trackers": trackers,
            "match_names": names, "aliases": [], "room": None, "via": "person entity",
        })
    return people


def _seen_objects(hass: HomeAssistant, pc_data: dict[str, Any]) -> list[dict[str, Any]]:
    """PadSpan objects that carry an identity (label, IRK, HA entity) and are not away.

    "Away" is the one shared rule (presence_rules.is_away at the configured
    timeout), the same one the map and the device_tracker use.
    """
    timeout = away_timeout_s(hass)
    out = []
    for key, obj in pc_data.items():
        if not isinstance(obj, dict) or str(key).startswith("__"):
            continue
        if is_away(obj, timeout):
            continue
        if obj.get("user_label") or obj.get("kind") in ("private_ble", "entity"):
            out.append(obj)
    return out


def _obj_key(obj: dict[str, Any]) -> str:
    """A PadSpan object's own key: who a phone is, for the day's count
    (visitor_log.py keeps a known person by it, not by the name shown)."""
    return str(obj.get("key") or obj.get("canonical_id") or obj.get("padspan_id") or "")


def _claim_objects(people: list[dict[str, Any]], objects: list[dict[str, Any]]) -> None:
    """Place known people in rooms through the PadSpan objects that are theirs."""
    for person in people:
        for obj in objects:
            if obj.get("_claimed"):
                continue
            if device_is_theirs(obj, person["trackers"], person["match_names"]):
                obj["_claimed"] = True
                person.setdefault("keys", set()).add(_obj_key(obj))
                person["room"] = obj.get("room") or None
                person["via"] = f"{obj.get('user_label') or obj.get('name') or 'phone'} (PadSpan)"
                break


def _irk_phones(objects: list[dict[str, Any]], people: list[dict[str, Any]],
                carries: dict[str, Any] | None = None) -> None:
    """IRK-resolved phones are known people too; match to a person, else add one.

    The person is the one it was picked for (settings.atlas_3d_carries, set
    when its key is captured with a person chosen, or in Live Aboard's People
    & devices; a thing picked for two people is the first's by id, as there),
    else the person whose name it carries.
    """
    owner_of: dict[str, str] = {}
    if isinstance(carries, dict):
        for pid in sorted(carries):
            for k in carries[pid] if isinstance(carries[pid], list) else []:
                owner_of.setdefault(str(k).lower(), pid)
    for obj in objects:
        if obj.get("kind") != "private_ble" or obj.get("_claimed"):
            continue
        # A phone, not everything shaped like one: a Find My tag (findmy.py)
        # and a tag bridged across an address change are private_ble too,
        # and each counted as another person in the house.
        if obj.get("findmy") or obj.get("bridge_match"):
            continue
        name = str(obj.get("user_label") or obj.get("name") or "").strip()
        pid = owner_of.get(str(obj.get("key") or "").lower()) or owner_of.get(str(obj.get("canonical_id") or "").lower())
        owner = next((p for p in people if pid and p["entity_id"] == pid), None)
        if owner is None and name:
            owner = next((p for p in people if name.lower() in p["match_names"]), None)
        obj["_claimed"] = True
        if owner is not None:
            owner.setdefault("keys", set()).add(_obj_key(obj))
            if owner["room"] is None:
                owner["room"] = obj.get("room") or None
                owner["via"] = f"{name} (IRK)"
            continue
        people.append({
            "name": name or "Phone", "entity_id": "", "trackers": set(),
            "match_names": {name.lower()}, "aliases": [], "room": obj.get("room") or None,
            "via": f"{name or 'phone'} (IRK)", "keys": {_obj_key(obj)},
        })


def _phone_class(manuf: dict[str, Any], service_uuids: list[Any],
                 companies: frozenset[int] = PHONE_CLASS_COMPANIES) -> bool:
    """Does this advert come from something a person carries?"""
    apple = manuf.get("76") if "76" in manuf else manuf.get(76)
    if apple is not None:
        return decode_apple_subtype(apple) in PHONE_CLASS_APPLE
    for key in manuf:
        try:
            if int(key) in companies:
                return True
        except (TypeError, ValueError):
            continue
    return any(lookup_service_uuid(str(u)) == "Heart Rate" for u in (service_uuids or []))


def _phone_candidates(ads: list[dict[str, Any]], claimed_addrs: set[str],
                      floors: dict[str, float] | None = None,
                      shift: dict[str, int] | None = None,
                      companies: frozenset[int] = PHONE_CLASS_COMPANIES) -> dict[str, dict[str, float]]:
    """Rotating addresses that look like a phone or watch inside the building.

    Returns {address: {scanner: best_rssi}}. The locally-administered bit is
    not consulted — it is a random bit inside a rotating address. A local
    name disqualifies: a phone's rotating adverts are anonymous, a named
    rotating emitter is a Mac, a TV or a public OUI that merely looks rotating.
    `shift`, if given, gets how many addresses count now that the old company
    numbers missed ("gained") and how many they counted that don't now ("lost").
    `companies` is whose numbers count as a wearable's.
    """
    by_addr: dict[str, dict[str, Any]] = {}
    for ad in ads:
        addr = str(ad.get("address") or "").upper()
        if not addr or addr in claimed_addrs or not _is_rpa_addr(addr):
            continue
        entry = by_addr.setdefault(addr, {"fp": {}, "manuf": {}, "svc": [], "named": False})
        src = str(ad.get("source") or "")
        rssi = ad.get("rssi")
        # A receiver's minimum signal (opt-in, presence_rules.scanner_floors):
        # weaker than that, it doesn't count that phone as heard.
        if floors and below_floor(floors, src, rssi):
            rssi = None
        if src and rssi is not None:
            entry["fp"][src] = max(entry["fp"].get(src, -999.0), float(rssi))
        name = str(ad.get("name") or "").strip()
        if name and name.upper() != addr:
            entry["named"] = True
        if not entry["manuf"] and ad.get("manufacturer_data"):
            entry["manuf"] = dict(ad["manufacturer_data"])
        if not entry["svc"] and ad.get("service_uuids"):
            entry["svc"] = list(ad["service_uuids"])
    out: dict[str, dict[str, float]] = {}
    for addr, entry in by_addr.items():
        fp = entry["fp"]
        if entry["named"] or len(fp) < MIN_SCANNERS or max(fp.values()) < INSIDE_RSSI:
            continue
        phone = _phone_class(entry["manuf"], entry["svc"], companies)
        if shift is not None and phone != _phone_class(entry["manuf"], entry["svc"], _OLD_PHONE_CLASS_COMPANIES):
            shift["gained" if phone else "lost"] += 1
        if not phone:
            continue
        out[addr] = fp
    return out


def _fp_distance(fp1: dict[str, float], fp2: dict[str, float]) -> float:
    """RMS dBm gap between two per-scanner fingerprints; an unshared scanner counts 20 dBm."""
    shared = set(fp1) & set(fp2)
    all_srcs = set(fp1) | set(fp2)
    if not all_srcs:
        return 999.0
    sum_sq = sum((fp1[s] - fp2[s]) ** 2 for s in shared)
    sum_sq += (len(all_srcs) - len(shared)) * (20.0 ** 2)
    return (sum_sq / len(all_srcs)) ** 0.5


def _cluster(fps: dict[str, dict[str, float]], thresh: float) -> list[list[str]]:
    """Greedy average-linkage merge until every pair is further apart than thresh.

    Each pairwise distance is computed once and clusters keep the SUM of
    their cross distances, updated on a merge (sum(i+j, k) = sum(i, k) +
    sum(j, k)) - the same merges as recomputing every pair each round, which
    was roughly cubic in fingerprint distances and took 2.5 s for 150
    addresses on HA's event loop.
    """
    addrs = list(fps)
    n = len(addrs)
    members: list[list[int]] = [[i] for i in range(n)]
    sums: list[list[float]] = [[0.0] * n for _ in range(n)]
    for a in range(n):
        for b in range(a + 1, n):
            d = _fp_distance(fps[addrs[a]], fps[addrs[b]])
            sums[a][b] = sums[b][a] = d
    alive = list(range(n))
    while len(alive) > 1:
        best = (thresh, -1, -1)
        for x in range(len(alive)):
            ci = alive[x]
            ni = len(members[ci])
            row = sums[ci]
            for y in range(x + 1, len(alive)):
                cj = alive[y]
                avg = row[cj] / (ni * len(members[cj]))
                if avg < best[0]:
                    best = (avg, ci, cj)
        if best[1] < 0:
            break
        ci, cj = best[1], best[2]
        for ck in alive:
            if ck not in (ci, cj):
                sums[ci][ck] = sums[ck][ci] = sums[ci][ck] + sums[cj][ck]
        members[ci].extend(members[cj])
        alive.remove(cj)
    return [[addrs[i] for i in members[c]] for c in alive]


def _sensor_rooms(hass: HomeAssistant, room_names: dict[str, str], room_floor: dict[str, str]) -> dict[str, Any]:
    """Rooms with a person-shaped sensor signal, from device_class, indoors only.

    Ripple (ripple.py, while PadSpan reads it): a room's sensor is motion
    whatever its device class; a switch's or a line's is kept out, as it may
    be someone in another room.
    """
    occupancy: list[str] = []
    motion: list[str] = []
    stuck: list[str] = []
    now = time.time()
    ripple_kinds = _ripple_kinds(hass)
    for st in hass.states.async_all("binary_sensor"):
        dc = (st.attributes or {}).get("device_class")
        if dc not in PERSON_SENSOR_CLASSES or st.state not in ("on", "off"):
            continue
        ripple = ripple_kinds.get(st.entity_id)
        if ripple in _RIPPLE_KEPT_OUT:
            continue
        if ripple == _RIPPLE_ROOM:
            dc = "motion"
        room = _sensor_room(hass, st, room_names)
        if not room or is_outdoor_floor(room_floor.get(room)) or is_outdoor_floor(room):
            continue
        changed = getattr(st, "last_changed", None)
        held = (now - changed.timestamp()) if changed is not None else 0.0
        if dc == "motion":
            if st.state == "on" and held > MOTION_STUCK_S:
                stuck.append(st.entity_id)
                continue
            if (st.state == "on" or held <= MOTION_RECENT_S) and room not in motion:
                motion.append(room)
        elif st.state == "on" and room not in occupancy:
            occupancy.append(room)
    return {"occupancy_rooms": occupancy, "motion_rooms": motion, "stuck_sensors": stuck}


# ── Accuracy, from confirmed headcounts ─────────────────────────────────────

def _accuracy_stats(observations: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Summarize estimate-vs-actual error over a set of training observations."""
    # A count of how many came in all (visitor_log.py) is not a moment's headcount: the estimate then was another number.
    errors = [
        o["estimated"] - o["actual"]
        for o in observations
        if o.get("estimated") is not None and o.get("actual") is not None and not o.get("came")
    ]
    n = len(errors)
    if not n:
        return None
    exact = sum(1 for e in errors if e == 0)
    within_one = sum(1 for e in errors if abs(e) <= 1)
    return {
        "observations": n,
        "exact_match_pct": round(100 * exact / n, 1),
        "within_one_pct": round(100 * within_one / n, 1),
        "mean_abs_error": round(sum(abs(e) for e in errors) / n, 2),
        # Signed mean error: positive = estimator tends to over-count,
        # negative = tends to under-count.
        "bias": round(sum(errors) / n, 2),
    }


def _training_accuracy(training: list[dict[str, Any]]) -> dict[str, Any]:
    """All-time accuracy plus a recent-20 window, so a trend is visible
    (whether tuning is actually improving the estimate over time) rather than
    only ever showing one flat lifetime number."""
    return {
        "overall": _accuracy_stats(training),
        "recent": _accuracy_stats(training[-20:]) if len(training) > 20 else None,
    }


def _real_counts(training: Any) -> tuple[list[tuple[float, int, bool, bool]], tuple[float, float] | None]:
    """The real counts the owner recorded for the whole house (Record the real
    count; one for a room is not a headcount of the house) as the day's count
    takes them (visitor_log.summary): [(unix, people, came, scales)], came for
    how many came in all, scales for a count of how many are here that may
    scale the count (an administrator's, not cleared since: ws_occupancy_scale_clear);
    and the scale kept with the latest such count that gave one, (scale, unix)."""
    counts: list[tuple[float, int, bool, bool]] = []
    kept = None
    for obs in training if isinstance(training, list) else []:
        try:
            # One for a room is no headcount of the house; a member's is kept for the accuracy card only (anyone
            # may record one while Enhanced security is off, and "500 here" floored the day for 24 hours).
            if not isinstance(obs, dict) or obs.get("room") or obs.get("by_admin") is False:
                continue
            ts = datetime.fromisoformat(str(obs["ts"])).timestamp()
            scales = obs.get("by_admin") is True and not obs.get("cleared")
            counts.append((ts, int(obs["actual"]), bool(obs.get("came")), scales))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        sc = obs.get("scale")
        if scales and isinstance(sc, (int, float)) and not isinstance(sc, bool) and math.isfinite(sc) and sc > 0 \
                and (kept is None or ts >= kept[1]):
            kept = (float(sc), ts)
    return counts, kept


# ── The estimate ────────────────────────────────────────────────────────────

def _fuse(clusters: list[dict[str, Any]], people: list[dict[str, Any]], sensed: dict[str, Any]) -> dict[str, Any]:
    """The count from phones, known people and sensed rooms (step 4 below, whose
    comment says why). Places the people it assumes, in `people` itself."""
    known = len(people)
    bodies: list[dict[str, Any]] = []
    for c in clusters:
        body = next((b for b in bodies if c["room"] and b["room"] == c["room"]), None)
        if body is None:
            bodies.append({"room": c["room"], "addresses": list(c["addresses"]), "explained": False})
        else:
            body["addresses"].extend(c["addresses"])
    unplaced = [p for p in people if not p["room"]]

    def _assume(room: str | None, via: str) -> None:
        # A room named after someone is theirs first ("Jordan's Office").
        words = {w for w in (room or "").lower().replace("'s", "").split() if len(w) >= 3}
        owner = next((p for p in unplaced if any(w in words for w in p["name"].lower().split())), unplaced[0])
        unplaced.remove(owner)
        owner["room"], owner["via"], owner["assumed"] = room, via, True

    for body in bodies:
        if body["room"] and any(p["room"] == body["room"] for p in people):
            body["explained"] = True
        elif unplaced:
            _assume(body["room"], "unclaimed phone nearby (assumed)")
            body["explained"] = True
    unknown_phones = [b for b in bodies if not b["explained"]]

    placed_rooms = {p["room"] for p in people if p["room"]} | {b["room"] for b in unknown_phones if b["room"]}
    unaccounted = [r for r in sensed["occupancy_rooms"] if r not in placed_rooms]
    for r in list(unaccounted):
        if not unplaced:
            break
        _assume(r, "occupancy sensor (assumed)")
        unaccounted.remove(r)
    firm = known + len(unknown_phones)
    floor = len(sensed["occupancy_rooms"]) or (1 if sensed["motion_rooms"] else 0)
    return {"bodies": bodies, "unknown_phones": unknown_phones, "unaccounted": unaccounted,
            "placed_rooms": placed_rooms, "firm": firm, "floor": floor, "estimate": max(firm, floor)}


async def compute_occupancy_estimate(hass: HomeAssistant) -> dict[str, Any]:
    """People in the building: known people, unclaimed phones, sensed rooms.

    Called by the WS handler and by the occupancy sensor coordinator.
    """
    _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    _sd = (_st.data if _st else {}) or {}
    hybrid = bool(_sd.get("occupancy_hybrid_enabled", True))
    thresh = float(_sd.get("occupancy_cluster_threshold", DEFAULT_CLUSTER_THRESH))
    training = _sd.get("occupancy_training") or []

    # Fabric: scanner → room, room → floor, and the room names to match against.
    source_to_room: dict[str, str] = {}
    room_floor: dict[str, str] = {}
    mdl = hass.data.get(DOMAIN, {}).get(DATA_MODEL)
    if mdl:
        source_to_room, source_to_floor = mdl.get_scanner_mappings()
        for src, room in source_to_room.items():
            if src in source_to_floor:
                room_floor.setdefault(room, source_to_floor[src])
    room_names = {r.lower(): r for r in source_to_room.values()}

    pc = hass.data.get(DOMAIN, {}).get("presence_coordinator")
    pc_data = (pc.data or {}) if pc else {}
    objects = [dict(o) for o in _seen_objects(hass, pc_data)]

    # 1. Known people.
    people = _known_people(hass, objects) if hybrid else []
    _claim_objects(people, objects)
    _irk_phones(objects, people, _sd.get("atlas_3d_carries"))

    # 2. Unclaimed phones on the air.
    claimed_addrs: set[str] = set()
    for obj in objects:
        for a in [obj.get("address")] + list(obj.get("all_addresses") or []):
            if a:
                claimed_addrs.add(str(a).upper())
    bl = get_bluetooth_live(hass)
    ads = (bl.get_snapshot(max_ads=10000, max_age_s=PHONE_AD_MAX_AGE_S).get("advertisements") or []) if bl else []
    from .presence_rules import scanner_floors  # noqa: PLC0415
    _st_fl = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    _shift = {"gained": 0, "lost": 0}
    fps = _phone_candidates(ads, claimed_addrs, scanner_floors((_st_fl.data if _st_fl else {}) or {}), _shift)
    # The opt-in report: how the corrected wearable numbers move the count. A
    # house they don't touch reports nothing.
    if _shift["gained"]:
        record_duration(hass, "occ_wear_gain", float(_shift["gained"]))
    if _shift["lost"]:
        record_duration(hass, "occ_wear_lost", float(_shift["lost"]))

    def _clusters_of(prints: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
        out = []
        for members in _cluster(prints, thresh):
            strongest = max(members, key=lambda a: max(prints[a].values()))
            best_src = max(prints[strongest], key=lambda s: prints[strongest][s])
            out.append({"addresses": members, "room": source_to_room.get(best_src) or None})
        return out

    clusters = _clusters_of(fps)

    # 3. Sensed rooms.
    sensed = _sensor_rooms(hass, room_names, room_floor) if hybrid else {
        "occupancy_rooms": [], "motion_rooms": [], "stuck_sensors": []}

    # The opt-in report: whether the correction moved the estimate, not just its
    # addresses. Worked out again with the old numbers only where they differ.
    if _shift["gained"] or _shift["lost"]:
        _old_fps = _phone_candidates(ads, claimed_addrs, scanner_floors((_st_fl.data if _st_fl else {}) or {}),
                                     None, _OLD_PHONE_CLASS_COMPANIES)
        _moved = _fuse(clusters, [dict(p) for p in people], sensed)["estimate"] \
            - _fuse(_clusters_of(_old_fps), [dict(p) for p in people], sensed)["estimate"]
        if _moved > 0:
            record_duration(hass, "occ_wear_more", float(_moved))
        elif _moved < 0:
            record_duration(hass, "occ_wear_fewer", float(-_moved))

    # 4. Fuse.
    #    A phone body is one person per room, however many rotating addresses
    #    sit there — a phone and its watch, or a phone across a rotation. A
    #    known person placed in that room owns it; a known person who is home
    #    but not placed is assumed to be it; what is left is an unknown
    #    person, and that is firm evidence.
    #    Occupancy is a floor: every occupied room needs a body, but the bodies
    #    are the people already counted, wherever a weak beacon put them —
    #    the first deploy added a person for every occupied room and said 4
    #    with 2 home. Motion attributes, and floors an otherwise empty count.
    #    While Count different people over the day is on (visitor_log.py),
    #    the count is its own instead: the devices heard at once less the
    #    house's own level, each beyond its noise standing for the scale's
    #    people (what is known of phones at a party, or a real count).
    #    A room's bodies merged a crowd into one person a room. Without its
    #    day of history there is no house's own level to take off, and a
    #    count of devices would add the household's own iPads, Macs and
    #    watches to every quiet house, so with it off the rooms stay.
    known = len(people)
    _fused = _fuse(clusters, people, sensed)
    bodies, unknown_phones, unaccounted = _fused["bodies"], _fused["unknown_phones"], _fused["unaccounted"]
    placed_rooms, firm, estimate = _fused["placed_rooms"], _fused["firm"], _fused["estimate"]
    low = firm
    high = firm + len(unaccounted)

    # The day's count (visitor_log.py): who this estimate counted and the
    # rotating addresses it weighed, each with when it was last heard. Its own
    # failure never costs the count now: the rooms' one stays.
    visitors = None
    try:
        from .visitor_log import get_visitor_log  # noqa: PLC0415
        vlog = get_visitor_log(hass)
        if vlog is not None:
            now = time.time()
            heard: dict[str, float] = {}
            for ad in ads:
                addr = str(ad.get("address") or "").upper()
                age = ad.get("age_s")
                if addr in fps and isinstance(age, (int, float)):
                    heard[addr] = max(heard.get(addr, 0.0), now - float(age))
            counts, kept = _real_counts(training)
            vlog.note(people, fps, heard, now, claimed_addrs, headcounts=counts, kept=kept, own_count=False)
            visitors = vlog.summary(now, counts, kept)
            if visitors is not None:
                # A sensed room nobody is placed in is still somebody (the floor).
                estimate = max(visitors["building"], _fused["floor"])
                low = min(estimate, visitors["building_low"])
                high = max(estimate, visitors["building_high"]) + len(unaccounted)
                vlog.keep_building(now, estimate)
            from .visitor_log import note_building  # noqa: PLC0415
            note_building(hass, estimate, visitors, now, vlog.timeline(now, counts))
    except Exception as err:
        _quiet_error("ws_occupancy:visitor_log")
        _LOGGER.debug("visitor log failed: %s", err)
    unknown = estimate - known
    crowd = bool(visitors) and estimate > known

    if not hybrid or known == 0:
        confidence = "low"
    elif not unknown_phones and not unaccounted and not crowd and all(p["room"] and not p.get("assumed") for p in people):
        confidence = "high"
    else:
        confidence = "medium"

    # Who was counted, by where the evidence sits.
    counted: list[dict[str, Any]] = [
        {"name": p["name"], "kind": "known", "room": p["room"], "via": p["via"],
         "aliases": p["aliases"], "assumed": bool(p.get("assumed"))} for p in people]
    for b in unknown_phones:
        counted.append({"name": "Unknown phone", "kind": "unknown", "room": b["room"],
                        "via": f"{len(b['addresses'])} rotating address{'es' if len(b['addresses']) != 1 else ''}"})
    # The rooms' own sensed people: the day's count (while on) is no room's.
    slots = _fused["estimate"] - firm
    for r in unaccounted + [m for m in sensed["motion_rooms"] if m not in placed_rooms and m not in unaccounted]:
        if slots <= 0:
            break
        counted.append({"name": "Someone", "kind": "unknown", "room": r,
                        "via": "occupancy sensor" if r in sensed["occupancy_rooms"] else "motion"})
        slots -= 1

    # Rooms: evidence per room, not a second headcount.
    rooms: dict[str, dict[str, Any]] = {}
    def _room(name: str) -> dict[str, Any]:
        return rooms.setdefault(name, {"room": name, "people": [], "phones": 0, "occupancy": False, "motion": False})
    for p in people:
        if p["room"]:
            _room(p["room"])["people"].append(p["name"])
    for c in clusters:
        if c["room"]:
            _room(c["room"])["phones"] += 1
    for r in sensed["occupancy_rooms"]:
        _room(r)["occupancy"] = True
    for r in sensed["motion_rooms"]:
        _room(r)["motion"] = True

    # BLE-vs-sensor agreement (gap #14, best-in-class roadmap): every room
    # in `rooms` already has SOME evidence (a room with none is never added
    # by _room() above), so "none" never appears here — only whether the
    # two evidence FAMILIES (BLE placement vs. HA occupancy/motion sensors)
    # independently agree there is someone, or only one of them says so.
    # A visualisation reads this directly; nothing here changes what the
    # positioning pipeline itself does with a room.
    for r in rooms.values():
        has_ble = bool(r["people"]) or r["phones"] > 0
        has_sensor = r["occupancy"] or r["motion"]
        r["agreement"] = "agree" if has_ble and has_sensor \
            else "ble_only" if has_ble else "sensor_only"

    # Things seen and not counted — one line per physical thing.
    things: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for obj in objects:
        if obj.get("_claimed"):
            continue
        ident = str(obj.get("padspan_id") or obj.get("user_label") or obj.get("key"))
        if ident in seen_ids:
            continue
        seen_ids.add(ident)
        things.append({"label": obj.get("best_name") or obj.get("user_label") or obj.get("name") or obj.get("key"),
                       "kind": obj.get("kind"), "room": obj.get("room") or None})

    # For the opt-in report (0.38.133; a no-op while it is off): how many
    # Unknown phones each estimate counts, and its confidence (0 low, 1
    # medium, 2 high) — whether phones through a shared wall are common.
    record_duration(hass, "occ_unk", float(len(unknown_phones)))
    record_duration(hass, "occ_conf", {"low": 0.0, "medium": 1.0, "high": 2.0}.get(confidence, 0.0))

    return {
        "total_estimate": estimate,
        "total_low": low,
        "total_high": high,
        "confidence": confidence,
        "known": known,
        "unknown": unknown,
        "people": counted,
        "rooms": sorted(rooms.values(), key=lambda r: r["room"]),
        "evidence": {
            "persons_home": [p["name"] for p in people],
            "persons_unlocated": [p["name"] for p in people if not p["room"] or p.get("assumed")],
            "phone_clusters": len(bodies),
            "phone_addresses": len(fps),
            "occupancy_rooms": sensed["occupancy_rooms"],
            "motion_rooms": sensed["motion_rooms"],
            "unaccounted_rooms": unaccounted,
            "stuck_sensors": sensed["stuck_sensors"],
            "things_seen": things,
        },
        "visitors_24h": visitors,
        "hybrid_enabled": hybrid,
        "cluster_threshold": thresh,
        "training_count": len(training),
        "accuracy": _training_accuracy(training),
    }


@websocket_api.websocket_command({"type": "padspan_ha/occupancy_estimate"})
@websocket_api.async_response
@trim_if_enhanced_security
async def ws_occupancy_estimate(hass: HomeAssistant, connection, msg) -> None:
    """WS wrapper for occupancy estimation."""
    result = await compute_occupancy_estimate(hass)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    "type": "padspan_ha/occupancy_train",
    # A headcount: a whole number a home can hold. A number past 64 bits would
    # be kept in the settings, which could then never be saved again.
    vol.Required("actual_count"): vol.All(vol.Coerce(int), vol.Range(min=0, max=1000)),
    vol.Optional("room"): vol.All(name_text, vol.Length(max=120)),
    # How many came in all, for the day's count (visitor_log.py), not how many are here now.
    vol.Optional("came"): bool,
})
@websocket_api.async_response
@admin_if_enhanced_security
async def ws_occupancy_train(hass: HomeAssistant, connection, msg) -> None:
    """Record an actual headcount beside what the estimator said at the time:
    how many are here now, or (came, the whole house) how many came in all,
    beside the day's upper end. While Count different people over the day is
    on, the scale an administrator's count of how many are here gives the
    day's count is kept with it: it scales the next event once this one has
    left the day, until a newer one does or it is cleared (a count of how many
    came never scales, nor anyone else's: visitor_log.py). The answer says
    whether it scales (scale_note: "scales"; "few", too few heard beyond the
    house's own then; "low", no more than the known people and the house's
    noise already make; "none", no minute of the log near it; "admin"; "off",
    counting off)."""
    _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not _st:
        connection.send_error(msg["id"], "no_settings", NOT_LOADED_MESSAGE)
        return

    est = await compute_occupancy_estimate(hass)
    room = (msg.get("room") or "").strip()
    came = bool(msg.get("came")) and not room
    observation = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "actual": int(msg["actual_count"]),
        "room": room,
        "estimated": (est.get("visitors_24h") or {}).get("up_to") if came else est["total_estimate"],
        "low": est["total_low"],
        "high": est["total_high"],
        "known": est["known"],
        "unknown": est["unknown"],
    }
    if came:
        observation["came"] = True
    admin = getattr(getattr(connection, "user", None), "is_admin", False) is True
    if not room:
        observation["by_admin"] = admin
    training = list(_st.data.get("occupancy_training") or [])
    note = None
    if not room and not came:
        from .visitor_log import get_visitor_log  # noqa: PLC0415
        vlog = get_visitor_log(hass)
        note = "off" if vlog is None else "admin" if not admin else "none"
        try:
            counts, kept = _real_counts(training + [observation])
            day = vlog.summary(time.time(), counts, kept) if vlog is not None and admin else None
            at = datetime.fromisoformat(observation["ts"]).timestamp()
            if day and day["scale_by"] == "count" and day["scale_at"] is not None and abs(day["scale_at"] - at) < 1.0:
                observation["scale"] = day["scale"]
                note = "scales"
            elif day and day.get("scale_refused"):
                note = day["scale_refused"]
        except Exception as err:
            _quiet_error("ws_occupancy:train_scale")
            _LOGGER.debug("count's scale not kept: %s", err)
    training.append(observation)
    if len(training) > 100:
        training = training[-100:]
    _st.data["occupancy_training"] = training
    await _st.store.async_save(_st.data)

    from .visitor_log import SCALE_MIN_DEVICES  # noqa: PLC0415
    connection.send_result(msg["id"], {"ok": True, "observation": observation, "total_observations": len(training),
                                       "scale_note": note, "scale_min_devices": SCALE_MIN_DEVICES})


@websocket_api.websocket_command({"type": "padspan_ha/occupancy_scale_clear"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_occupancy_scale_clear(hass: HomeAssistant, connection, msg) -> None:
    """Each phone or watch heard stands for the default number of people again
    (visitor_log.SCALE): no count recorded so far scales the count, kept or in
    the day. An administrator's, as only theirs sets it. The counts stay, for
    the accuracy card and the day's lower end."""
    _st = hass.data.get(DOMAIN, {}).get(DATA_SETTINGS)
    if not _st:
        connection.send_error(msg["id"], "no_settings", NOT_LOADED_MESSAGE)
        return
    training = [dict(o) if isinstance(o, dict) else o for o in (_st.data.get("occupancy_training") or [])]
    cleared = 0
    for obs in training:
        if isinstance(obs, dict) and not obs.get("room") and not obs.get("cleared"):
            cleared += "scale" in obs
            obs.pop("scale", None)
            obs["cleared"] = True
    _st.data["occupancy_training"] = training
    await _st.store.async_save(_st.data)
    connection.send_result(msg["id"], {"ok": True, "cleared": cleared})
