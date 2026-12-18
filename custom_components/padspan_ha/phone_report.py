# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""How the house's phones are followed, and how well: the opt-in report's
health.phones (2026-12-18).

The owner's question: does any way of following an iPhone work, other than its
key (an IRK, mostly from irk-capture)? The report already says how many keys a
house has and whether each matched anything (health.irks_*), but not which keys
are iPhones, how an iPhone with no key is followed, or how well any way works
from day to day. This answers that per house, in words and numbers only, and
counts every way by the same rules, so a key and an address compare fairly.

WHAT IT SENDS (health.phones; only while the report is on)
==========================================================
  hours  hours this window counted, to a tenth. The counts are saved with the
         report's own counters (telemetry._persist_counters) every few
         minutes; a restart loses the time Home Assistant was down and what was
         counted since the last save (at most REFRESH_S and two minutes more:
         the report's counters have no save at stop).
  app    the Home Assistant Companion app's devices, by kind; of each kind, how
         many have a Bluetooth way tied to them at any time in the window
         (<kind>_bt_set) and how many of those a way heard (<kind>_bt_heard).
  air    Apple devices heard in the last minute sending Apple's Nearby Info, and
         how many of them are the house's own. Nearby Info is sent by an iPhone,
         an iPad, a Watch and a Mac alike, and nothing else Apple sends names the
         model (device_detail.py: a table that tried called one device an iPad
         all night and an iPhone at 08:09), so this is "an Apple device", never
         "an iPhone". Neighbours' and passers-by's are on the air too.
  ways   {kind: {way: ...}}: every phone, watch or tablet PadSpan followed at
         any time in the window, by what it is (KINDS) and how it is followed
         (WAYS). A phone followed two ways counts once under each. A way over
         Bluetooth says:
           n       how many (a device someone's only by a Home Assistant link
                   stops being claimed a minute after it is last heard; it is
                   still counted to the window's end, its silence as a key's)
           untied  of them, how many no explicit link ties to a Companion app
                   phone (below): they may be one of the app's phones counted
                   again under gps or person; never guessed by name
           home    counted only while Home Assistant says its person is home,
                   from the phone's own location tracker first, else the
                   person's other location or router trackers, all agreeing.
                   Never a tracker that hears Bluetooth (PadSpan's, Private BLE
                   Device's, Bermuda's, ESPresense's): those say not_home
                   exactly when Bluetooth misses the phone.
           day     counted all day, for those no such tracker can say about.
         Each of home and day: n (devices heard in the window), hours
         (device-hours, to a tenth), fresh (% of polls with a reading from the
         last FRESH_S), room (% of polls PadSpan placed it in the house:
         presence_rules.placed_in_house, the engine's own rule), gaps (times
         unheard for over GAP_S), for a phone followed by an address guess (%
         of polls only MAC Rotation Bridging's guess had it; never counted as
         heard); and silent / silent_hours: devices counted in it and never
         heard at all in the window, and their device-hours, for every way
         alike, kept out of the shares (how often a way never worked, beside
         how well it worked when it did). Another integration's tracker has no
         age: its fresh is left out, its room is its reading.
         For a phone followed by an address (addr), heard is what the owner
         sees: its own address heard, or, after a name link carried its name
         to a new address (label_follow.py), that address heard. Its room is
         the engine's, which follows the first address only.
  addr   {kind: {home|day: ...}} for phones followed by an address that
         rotates (no key): how long each followed address was heard, from when
         it was first heard to when it was last heard, as counts in
         SPAN_BUCKETS over the whole window (`spans`); and each change to a new
         address carried by PadSpan's name links (`carried`) or by MAC Rotation
         Bridging (`bridged`), or by nothing (`lost`: quiet for LOST_S while
         counted, nothing carrying it on). The same address heard again after a
         silence is the same span; an address it has left is never followed
         again. Going out closes the address's span (how long it was heard
         while home), never as a loss. The guessing merges never carry a
         followed device (merge_guard.py).
  misnamed  fixed or public addresses whose name says iPhone, iPad or Apple
         Watch: those only ever send rotating ones, so it is some other device.
  more   (kind, way) rows left out when there were more than ROWS_MAX, iPhones
         kept first.

A TIE says which phone a thing is, and only an explicit link makes one: a key
saved from that phone (its record's device_id, PadSpan's own tie); the Private
BLE Device's own Home Assistant device, and a device reached through it
(via_device); the Companion app's beacon UUID; a thing on the same Home
Assistant device; and, for whose it is, a person's configured trackers (the
thing's own tracker, PadSpan's for it, or one it is linked to). Names never tie
anything to anything: with no explicit link a thing is counted on its own, by
its own kind and way, and said untied.

THE KIND comes from the Companion app's model ("iPhone16,2"; apple_models.py)
when the thing is tied to the app; else what its broadcast says outright
(device_detail.what_it_is: Microsoft's device type "iPhone", "iPad" or "Android
device"; Apple's Nearby Info only "an Apple device", narrowed by an Apple word
in its name); else, the last resort, a kind word in its name or label
("iPhone", "iPad", "Apple Watch", "MacBook", "Pixel", "Galaxy" ..., never a
person's name); else unknown. A key's kind can come from what the object
history kept, and a track keeps the kind it had while its object is missing,
across window starts and restarts. Names and models are read in Home
Assistant only to pick the word; they never leave it. A plain address, beacon
or tracker entity whose kind can't be told is not taken for a phone at all.

THE WAY: key_<source> (an IRK, its source as PrivateBLEResolver labels it),
key_bermuda / key_espresense / key_integration (another integration's room
tracker for a phone it follows by a key: linked to a key's object, on or
reached through a Private BLE Device's device, or an Apple device placed by an
integration that hears Bluetooth, which can follow one only by its key), app
(the Companion app's BLE Transmitter iBeacon; Android's, as far as anyone
knows, which is the point of counting it), beacon (another iBeacon from a
phone), addr / addr_fixed (an address followed or named by hand, rotating, or
fixed or public), findmy (Find My, followed across its address changes),
entity (another integration's room tracker with no key), person (a Companion
app phone no Bluetooth way is tied to, whose person carries something PadSpan
follows), gps (a Companion app phone with only its own tracker), none (a
Companion app phone with no tracker at all).

Never a name, an address, a key, a person, a room or a model string. check()
refuses any key or word not on these lists, and any number that is not a count
or is impossible; a refused section is dropped alone (checked_section), never
the report.
"""

from __future__ import annotations

import hashlib
import math
import re
import time
from datetime import datetime
from typing import Any, Callable

from .const import DATA_OBJECT_HISTORY, DATA_OBJECTS, DATA_SETTINGS, DOMAIN
from .private_ble_resolver import PrivateBLEResolver
from .quiet_errors import COUNTS as _QUIET_COUNTS, note as _quiet_error

KINDS: tuple[str, ...] = ("iphone", "ipad", "apple_watch", "other_apple", "android", "unknown")
_APPLE_KINDS = frozenset({"iphone", "ipad", "apple_watch", "other_apple"})
KEY_WAYS: tuple[str, ...] = tuple(f"key_{s}" for s in PrivateBLEResolver.IDENTITY_SOURCES)
INTEGRATION_KEY_WAYS: tuple[str, ...] = ("key_bermuda", "key_espresense", "key_integration")
BT_WAYS: tuple[str, ...] = (*KEY_WAYS, *INTEGRATION_KEY_WAYS, "app", "beacon", "addr", "addr_fixed", "findmy",
                            "entity")
OTHER_WAYS: tuple[str, ...] = ("person", "gps", "none")
WAYS: tuple[str, ...] = (*BT_WAYS, *OTHER_WAYS)
GATES: tuple[str, ...] = ("home", "day")
WAY_STATS: tuple[str, ...] = ("n", "untied", *GATES)
GATE_STATS: tuple[str, ...] = ("n", "hours", "fresh", "room", "gaps", "guess", "silent", "silent_hours")
ADDR_STATS: tuple[str, ...] = ("spans", "carried", "bridged", "lost")
SPAN_BUCKETS: tuple[str, ...] = ("lt5m", "5_15m", "15_30m", "30_60m", "1_4h", "4h_up")
_SPAN_EDGES_MIN = (5, 15, 30, 60, 240)

FRESH_S = 60.0       # a reading this young is a fresh one
GAP_S = 600.0        # unheard this long is a gap
LOST_S = 1800.0      # a followed address quiet this long while counted, nothing carrying it on, is lost
REFRESH_S = 300.0    # who is followed, and how, worked out again this often
MAX_DT_S = 60.0      # a poll counts for this much of the clock at most: a stall or a restart is not counted time
ROWS_MAX = 12        # (kind, way) rows a report carries at most, iPhones first
_LEFT_KEPT = 16      # addresses a device has left that are remembered, the newest

_DATA = "_phone_report"
_DATA_WINDOW = "_phone_report_window"

# One row's counts: polls, polls whose age is known, fresh ones, placed ones, gaps, seconds, bridging's guesses.
_POLLS, _AGED, _FRESH, _PLACED, _GAPS, _SECS, _GUESS = range(7)
_ROW_LEN = 7

# Trackers that may say whether a person is home: a location's or a router's (Home Assistant's own
# source_type), never one that hears Bluetooth.
_GATE_SOURCES = frozenset({"gps", "router"})
_BT_PLATFORMS = frozenset({DOMAIN, "private_ble_device", "bermuda", "ibeacon", "bluetooth_le_tracker",
                           "bluetooth_tracker", "mqtt_room", "espresense", "ble_monitor", "theengs", "room_assistant"})
# Integrations that place a device in a room by hearing its Bluetooth (ESPresense's through MQTT, as mqtt_room
# sensors or the Companion's mqtt trackers): an Apple device's address rotates, so they follow one only by its key.
_BT_ROOM_PLATFORMS = frozenset({"bermuda", "private_ble_device", "mqtt_room", "mqtt", "espresense"})

# Kind words in a name: the last resort for what a device is, never for whose. Read in Home Assistant only.
_ACCESSORY = re.compile(r"\b(?:air ?pods|buds|beats|air ?tag|tile|smart ?tag|keys?|tag|beacon|headphones?|earbuds?)\b")
_KIND_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ipad", re.compile(r"\bipad")),
    ("iphone", re.compile(r"\biphone")),
    # Phone names, not makers' alone: a Samsung TV or a Xiaomi thermometer is no phone.
    ("android", re.compile(r"\b(?:android|pixel|galaxy|oneplus|redmi|poco|motorola|moto|huawei|"
                           r"oppo|realme|xperia|fairphone|wear ?os)\b")),
    ("apple_watch", re.compile(r"\bapple ?watch\b")),
    ("other_apple", re.compile(r"\b(?:macbook|imac|mac ?mini|mac ?studio|ipod|vision ?pro)\b")),
)
_WATCH = re.compile(r"\bwatch\b")
_ANDROID_MAKERS = frozenset({"google", "samsung", "oneplus", "xiaomi", "motorola", "huawei", "honor", "oppo",
                             "vivo", "realme", "nokia", "hmd global", "sony", "fairphone", "nothing", "asus", "lge"})
_APPLE_OS = frozenset({"ios", "ipados", "macos", "watchos", "visionos"})


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _dev_id(key: str) -> str:
    """A followed device's id in the window: never sent, and the counters file
    keeps this, not the device's address or key."""
    return hashlib.sha256(str(key).encode()).hexdigest()[:12]


# ── what a device is ────────────────────────────────────────────────────────

def app_kind(model: Any, manufacturer: Any, os_name: Any) -> str:
    """The kind of a Companion app device, from what the app registered."""
    m, mf, os_ = str(model or "").strip(), str(manufacturer or "").strip().lower(), str(os_name or "").strip().lower()
    if m.startswith("iPhone"):
        return "iphone"
    if m.startswith("iPad"):
        return "ipad"
    if m.startswith("Watch") or os_ == "watchos":
        return "apple_watch"
    if mf == "apple" or os_ in _APPLE_OS:
        return "other_apple"
    if os_ == "android" or mf in _ANDROID_MAKERS:
        return "android"
    return "unknown"


def kind_from_words(text: Any, keyed: bool = False) -> str | None:
    """A kind from kind words in a name, or None. `keyed`: a device with a key
    of its own, where a plain "watch" is an Apple Watch (an Android watch says
    so). Keys, a tag, earbuds: no phone, None."""
    t = str(text or "").lower()
    if not t or _ACCESSORY.search(t):
        return None
    for kind, rx in _KIND_WORDS:
        if rx.search(t):
            return kind
    if keyed and _WATCH.search(t):
        return "apple_watch"
    return None


def _what(obj: dict[str, Any]) -> str | None:
    w = obj.get("what_it_is")
    if w or not obj.get("manufacturer_data"):
        return w or None
    try:
        from .device_detail import what_it_is  # noqa: PLC0415
        return what_it_is(obj, False)[0]
    except Exception:  # noqa: BLE001 — a broadcast that can't be read says nothing
        _quiet_error("phone_report:what")
        return None


def own_kind(obj: dict[str, Any], names: list[str], keyed: bool = False) -> str:
    """What a device is by itself: its broadcast when it says outright; Nearby
    Info's "an Apple device", narrowed by an Apple kind word in its name; else,
    the last resort, a kind word in its name; else unknown."""
    what = _what(obj)
    if what in ("iPhone", "iPad", "Android device"):
        return {"iPhone": "iphone", "iPad": "ipad", "Android device": "android"}[what]
    word = next((k for k in (kind_from_words(n, keyed) for n in names) if k), None)
    if what == "Apple device":
        return word if word in _APPLE_KINDS else "other_apple"
    return word or "unknown"


def _names_of(obj: dict[str, Any], *more: Any) -> list[str]:
    """Its names, a label first; never one that is only an address. For its kind words only."""
    from .device_detail import clean_name  # noqa: PLC0415
    out = [obj.get(k) for k in ("user_label", "private_ble_name", "best_name", "ble_name", "name")]
    return [n for n in (clean_name(m) for m in [*more, *out]) if n]


# ── who is whose: explicit links only ───────────────────────────────────────

class _App:
    """One Companion app device: its kind, its trackers (and of them the ones
    that may say home), and the text its BLE Transmitter sensors send (to match
    an iBeacon key)."""
    __slots__ = ("device_id", "kind", "trackers", "own", "sent")

    def __init__(self, device_id: str, kind: str) -> None:
        self.device_id, self.kind = device_id, kind
        self.trackers: list[str] = []
        self.own: list[str] = []
        self.sent: list[str] = []


def _gate_ok(hass: Any, reg: Any, eid: str) -> bool:
    """May this tracker say whether someone is home: a location's or a router's,
    by its own source_type, and not one that hears Bluetooth."""
    entry = reg.async_get(eid) if reg is not None else None
    if getattr(entry, "platform", None) in _BT_PLATFORMS:
        return False
    st = hass.states.get(eid)
    return (getattr(st, "attributes", None) or {}).get("source_type") in _GATE_SOURCES


def _apps(hass: Any, reg: Any, devices: list[Any]) -> list[_App]:
    from .util import ha_device_config_entries  # noqa: PLC0415
    entries = {e.entry_id: (getattr(e, "data", None) or {}) for e in hass.config_entries.async_entries("mobile_app")}
    if not entries:
        return []
    apps: dict[str, _App] = {}
    for dev in devices:
        mine = [entries[e] for e in ha_device_config_entries(dev) if e in entries]
        if not mine:
            continue
        data = mine[0]
        apps[dev.id] = _App(dev.id, app_kind(getattr(dev, "model", None) or data.get("model"),
                                             getattr(dev, "manufacturer", None) or data.get("manufacturer"),
                                             data.get("os_name")))
    for e in reg.entities.values():
        app = apps.get(getattr(e, "device_id", None) or "")
        if app is None or getattr(e, "platform", None) != "mobile_app":
            continue
        eid = str(e.entity_id)
        if eid.startswith("device_tracker.") and getattr(e, "disabled_by", None) is None:
            app.trackers.append(eid)
            if _gate_ok(hass, reg, eid):
                app.own.append(eid)
        elif eid.startswith("sensor.") and "ble_transmitter" in eid:
            s = hass.states.get(eid)
            if s is not None:
                app.sent.append(" ".join([str(s.state)] + [str(v) for v in (s.attributes or {}).values()])
                                .lower().replace("-", ""))
    return list(apps.values())


class _Person:
    __slots__ = ("entity_id", "all_trackers", "gate")

    def __init__(self, entity_id: str, all_trackers: set[str], gate: list[str]) -> None:
        self.entity_id, self.all_trackers, self.gate = entity_id, all_trackers, gate


def _people(hass: Any, reg: Any) -> list[_Person]:
    """Each person: their configured trackers (whose a thing is), and the ones that may say home."""
    out = []
    for st in sorted(hass.states.async_all("person"), key=lambda s: s.entity_id):
        attrs = getattr(st, "attributes", None) or {}
        trackers = {str(t) for t in (attrs.get("device_trackers") or [])}
        if attrs.get("source"):
            trackers.add(str(attrs["source"]))
        out.append(_Person(st.entity_id, trackers, sorted(t for t in trackers if _gate_ok(hass, reg, t))))
    return out


def _person_of(people: list[_Person], app: _App | None, linked: set[str]) -> _Person | None:
    """The one person whose configured trackers include the app device's, else
    one the thing itself is linked to (its own tracker, PadSpan's for it, or an
    entity it is linked with). Two, or none: nobody."""
    for mine in ((set(app.trackers) if app is not None else set()), linked):
        hits = [p for p in people if mine & p.all_trackers]
        if hits:
            return hits[0] if len(hits) == 1 else None
    return None


# ── who is followed, and how ────────────────────────────────────────────────

class Track:
    """One followed device: its result key, kind and way; the app device and
    person explicitly tied to it; the phone's own trackers that may say home,
    then its person's; the address a rotating one is followed by; whether it is
    another integration's tracker; and a key's Private BLE Device entry."""
    __slots__ = ("key", "kind", "way", "own", "people", "root", "app", "person", "dev", "entity", "entry")

    def __init__(self, key: str, kind: str, way: str, app: _App | None, person: _Person | None,
                 root: str = "", entity: bool = False, entry: str = "") -> None:
        self.key, self.kind, self.way, self.root, self.app, self.person = key, kind, way, root, app, person
        self.entity, self.entry = entity, entry
        self.own: list[str] = list(app.own) if app else []
        self.people: list[str] = [t for t in (person.gate if person else ()) if t not in self.own]
        self.dev = _dev_id(key)

    @property
    def gate(self) -> str:
        return "home" if self.own or self.people else "day"

    @property
    def row(self) -> str:
        return f"{self.kind}/{self.way}/{self.gate}"


class Known:
    """What classify() worked out: the Bluetooth ways by result key, the
    Companion app devices and the people (for the rows of the app's phones no
    way is tied to: _app_rows), how many fixed addresses were named for an
    iPhone, iPad or Watch (which never send one), and the home zones."""

    def __init__(self) -> None:
        self.tracks: dict[str, Track] = {}
        self.apps: list[_App] = []
        self.people: list[_Person] = []
        self.misnamed = 0
        self.zones: dict[str, bool] = {}


def _norm_key(raw: Any) -> str:
    """A followed or labelled key in the result's own form, or "" for one that
    can't be a device's (a key with no shape PadSpan lists)."""
    k = str(raw or "").strip()
    u = k.upper()
    if u.startswith("BLE:"):
        u = u[4:]
    if len(u) == 17 and u.count(":") == 5:
        return f"ble:{u}"
    if u.startswith("IBEACON:"):
        return "ibeacon:" + k[8:].lower()
    if u.startswith("ENTITY:"):
        return k
    return ""


def _address_way(obj: dict[str, Any], address: str) -> str:
    """addr for an address that rotates, addr_fixed for a fixed or public one,
    or one no radio has typed that is not rotating-shaped."""
    from .device_detail import address_kind  # noqa: PLC0415
    from .label_follow import may_rotate  # noqa: PLC0415
    said = address_kind({**obj, "address": address})
    if said is None:
        return "addr" if may_rotate(address, obj.get("address_type")) else "addr_fixed"
    return "addr" if said == "rotating" else "addr_fixed"


def _platform(reg: Any, obj: dict[str, Any]) -> str:
    return str(getattr(reg.async_get(str(obj.get("entity_id") or "")), "platform", "") or "") if reg is not None else ""


def _integration_way(reg: Any, obj: dict[str, Any]) -> str:
    platform = _platform(reg, obj)
    return "key_bermuda" if platform == "bermuda" else (
        "key_espresense" if platform in ("mqtt_room", "mqtt") or "espresense" in platform else "key_integration")


def _ha_device_of(reg: Any, obj: dict[str, Any]) -> str:
    """The Home Assistant device a thing is on: an entity's own, or the one its
    address is a connection of."""
    if obj.get("entity_id") and reg is not None:
        return str(getattr(reg.async_get(str(obj["entity_id"])), "device_id", None) or "")
    dev = obj.get("device")
    return str(dev.get("device_id") or "") if isinstance(dev, dict) else ""


def _pbd_entries_of(device_id: str, devices: dict[str, Any], pbd_entries: set[str]) -> set[str]:
    """The Private BLE Device entries of a Home Assistant device, or of the one it is reached through (via_device)."""
    from .util import ha_device_config_entries  # noqa: PLC0415
    dev = devices.get(device_id)
    if dev is None or not pbd_entries:
        return set()
    found = ha_device_config_entries(dev) & pbd_entries
    via = devices.get(getattr(dev, "via_device_id", None) or "")
    return found | (ha_device_config_entries(via) & pbd_entries if via is not None else set())


def _safe_uid(key: str) -> str:
    return key.replace(":", "_").replace(" ", "_").replace("/", "_")


def classify(hass: Any, objects: Any, is_identified: Callable[[str], bool] | None = None,
             kinds: dict[str, str] | None = None) -> Known:
    """Who is followed and how, from the stores and this poll's objects. Every
    key the resolver holds counts, heard or not; so does every followed or
    labelled key, and every object the engine treats as someone's. Only a
    phone, watch or tablet is kept. `kinds`: the kinds the window remembers,
    kept for a thing whose object is missing now."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    objects = objects if isinstance(objects, dict) else {}
    kinds = kinds or {}
    dom = hass.data.get(DOMAIN, {})
    settings = getattr(dom.get(DATA_SETTINGS), "data", None) or {}
    known = Known()
    try:
        reg = er.async_get(hass)
    except Exception:  # noqa: BLE001 — no registry yet: nothing is tied or gated
        _quiet_error("phone_report:registry")
        reg = None
    devices: dict[str, Any] = {}
    if reg is not None:
        try:
            from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
            from .util import ha_devices  # noqa: PLC0415
            devices = {d.id: d for d in ha_devices(dr.async_get(hass))}
            known.apps = _apps(hass, reg, list(devices.values()))
        except Exception:  # noqa: BLE001 — no app devices read
            _quiet_error("phone_report:apps")
        try:
            known.people = _people(hass, reg)
        except Exception:  # noqa: BLE001 — no persons read: nobody is gated by home
            _quiet_error("phone_report:people")
    try:
        from .presence_rules import home_zones  # noqa: PLC0415
        known.zones = home_zones(hass.states.async_all("zone"))
    except Exception:  # noqa: BLE001
        _quiet_error("phone_report:zones")
    labels: dict[str, Any] = {}
    try:
        store = dom.get(DATA_OBJECTS)
        labels = store.all() if store is not None else {}
    except Exception:  # noqa: BLE001
        _quiet_error("phone_report:labels")
    labels = labels if isinstance(labels, dict) else {}
    by_upper = {str(k).upper(): k for k in objects}
    history = dom.get(DATA_OBJECT_HISTORY) if isinstance(dom.get(DATA_OBJECT_HISTORY), dict) else {}
    ties = {"irk:" + str(r.get("irk_hex") or "").lower(): str(r.get("device_id"))
            for r in settings.get("irk_devices") or () if isinstance(r, dict) and r.get("device_id")}
    by_app = {a.device_id: a for a in known.apps}
    pbd_entries = {e.entry_id for e in hass.config_entries.async_entries("private_ble_device")}
    # PadSpan's own tracker for a thing (device_tracker.py's unique_id), and a Private BLE Device entry's trackers.
    own_trackers: dict[str, str] = {}
    by_entry: dict[str, list[str]] = {}
    for e in (reg.entities.values() if reg is not None else ()):
        eid = str(e.entity_id)
        if not eid.startswith("device_tracker."):
            continue
        if getattr(e, "platform", None) == DOMAIN and getattr(e, "unique_id", None):
            own_trackers[str(e.unique_id)] = eid
        if getattr(e, "config_entry_id", None) in pbd_entries:
            by_entry.setdefault(e.config_entry_id, []).append(eid)

    def obj_of(key: str) -> dict[str, Any]:
        obj = objects.get(key)
        return obj if isinstance(obj, dict) else (history.get(key) if isinstance(history.get(key), dict) else {})

    def linked(key: str, obj: dict[str, Any], *more: Any) -> set[str]:
        stable = key if str(key).lower().startswith(("irk:", "ibeacon:", "entity:")) else str(
            obj.get("padspan_id") or obj.get("canonical_id") or key)
        mine = {str(e) for e in (obj.get("linked_entities") or ()) if e} | {str(e) for e in more if e}
        if obj.get("entity_id"):
            mine.add(str(obj["entity_id"]))
        tracker = own_trackers.get(f"{DOMAIN}__{_safe_uid(stable)}__tracker")
        return mine | ({tracker} if tracker else set())

    def kept_kind(key: str, kind: str, app: _App | None) -> str:
        """The app's model is the kind of what is tied to it; else, with its object missing now, the kind the
        window remembers."""
        if app is not None:
            return app.kind
        remembered = kinds.get(_dev_id(key))
        return remembered if remembered in KINDS and key not in objects else kind

    def add(key: str, kind: str, way: str, app: _App | None, obj: dict[str, Any], root: str = "", entry: str = "",
            more: Any = (), person: _Person | None = None) -> Track:
        if person is None:
            person = _person_of(known.people, app, linked(key, obj, *more))
        t = known.tracks[key] = Track(key, kept_kind(key, kind, app), way, app, person, root,
                                      entity=obj.get("kind") == "entity" or str(key).lower().startswith("entity:"),
                                      entry=entry)
        return t

    # 1. Every key the resolver holds, tied to an app device only by the key's own record (saved from that phone).
    keyed: dict[str, Track] = {}
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        res = _resolvers.get(id(hass))
        for cid, src, name, entry_id in (res.identities() if res is not None else ()):
            if not cid:
                continue
            key = by_upper.get(cid.upper(), cid)
            obj = obj_of(key)
            label = labels.get(cid.upper()) if isinstance(labels.get(cid.upper()), dict) else {}
            app = by_app.get(ties.get(cid, ""))
            keyed[cid.lower()] = add(key, own_kind(obj, _names_of(obj, label.get("label"), name), keyed=True),
                                     f"key_{src}", app, obj, entry=entry_id, more=by_entry.get(entry_id, ()))
    except Exception:  # noqa: BLE001 — keys not read: none counted
        _quiet_error("phone_report:keys")
    by_pbd_entry = {t.entry: t for t in keyed.values() if t.entry}

    # 2. Followed and labelled keys, and the objects the engine treats as someone's.
    claimed = [_norm_key(k) for k in (settings.get("followed_addrs") or [])]
    claimed += [_norm_key(k) for k, v in labels.items() if isinstance(v, dict) and v.get("label")]
    for key, obj in objects.items():
        if not isinstance(obj, dict) or str(key).lower().startswith("irk:"):
            continue
        try:
            mine = is_identified(key) if is_identified is not None else bool(
                obj.get("user_label") or obj.get("identified"))
        except Exception:  # noqa: BLE001
            _quiet_error("phone_report:identified")
            mine = False
        if mine:
            claimed.append(str(key))
    for raw in dict.fromkeys(c for c in claimed if c):
        key = by_upper.get(raw.upper(), raw)
        if key in known.tracks:
            continue
        obj = obj_of(key)
        k = str(key).lower()
        label = labels.get(str(key).upper()) or labels.get(str(key)[4:].upper() if k.startswith("ble:") else "") or {}
        names = _names_of(obj, label.get("label") if isinstance(label, dict) else "")
        ha_dev = _ha_device_of(reg, obj)
        app = by_app.get(ha_dev)                      # a thing on the app's own device
        if obj.get("findmy"):
            way = "findmy"
        elif k.startswith("ibeacon:"):
            uuid = k.split(":")[1].replace("-", "") if k.count(":") >= 3 else ""
            hits = [a for a in known.apps if len(uuid) == 32 and any(uuid in s for s in a.sent)]
            if len(hits) == 1:
                app = hits[0]                          # the app's own beacon
            way = "app" if hits else "beacon"
        elif k.startswith("ble:"):
            way = _address_way(obj, str(key)[4:].upper())
        elif obj.get("kind") == "entity" or k.startswith("entity:"):
            way = "entity"
        else:
            continue
        kind = own_kind(obj, names)
        if way == "entity":
            # Another integration following a phone by a key is a key way: linked to a key's own object, on or
            # reached through a Private BLE Device's device (the key's phone and person then), or an Apple device
            # placed by an integration that hears Bluetooth, which can follow one only by its key.
            entries = _pbd_entries_of(ha_dev, devices, pbd_entries)
            key_t = keyed.get(str(obj.get("canonical_id") or "").lower()) or next(
                (by_pbd_entry[e] for e in sorted(entries) if e in by_pbd_entry), None)
            if key_t is not None or entries or (_platform(reg, obj) in _BT_ROOM_PLATFORMS and kind in _APPLE_KINDS):
                add(key, key_t.kind if key_t else (own_kind(obj, names, keyed=True) if entries else kind),
                    _integration_way(reg, obj), key_t.app if key_t else app, obj,
                    person=key_t.person if key_t else None)
                continue
        if kept_kind(key, kind, app) == "unknown" and way != "app":
            continue          # nothing says it is a phone: a tag, a beacon, a light
        if way == "addr_fixed" and kept_kind(key, kind, app) in ("iphone", "ipad", "apple_watch"):
            known.misnamed += 1               # they only ever send rotating addresses: not that device
            continue
        add(key, kind, way, app, obj, root=str(key)[4:].upper() if way == "addr" else "")
    return known


def _app_rows(known: Known, tracks: dict[str, Track], heard_devs: set[str]) -> tuple[dict[str, int], dict[str, int]]:
    """The Companion app's devices by kind, and of each how many a Bluetooth way
    followed in the window is tied to (_bt_set) and how many of those a way
    heard (_bt_heard); and the rows of those no way is tied to ("kind/way" ->
    n): person when their person carries something PadSpan follows, gps with a
    tracker of their own, else none. From every track of the window, so a
    phone heard earlier is never also counted as gps."""
    by_app: dict[str, list[str]] = {}
    carried: set[str] = set()
    for t in tracks.values():
        if t.app is not None:
            by_app.setdefault(t.app.device_id, []).append(t.dev)
        if t.person is not None:
            carried.add(t.person.entity_id)
    app: dict[str, int] = {}
    others: dict[str, int] = {}
    for a in known.apps:
        app[a.kind] = app.get(a.kind, 0) + 1
        devs = by_app.get(a.device_id)
        if devs:
            app[f"{a.kind}_bt_set"] = app.get(f"{a.kind}_bt_set", 0) + 1
            if any(d in heard_devs for d in devs):
                app[f"{a.kind}_bt_heard"] = app.get(f"{a.kind}_bt_heard", 0) + 1
            continue
        person = _person_of(known.people, a, set())
        way = "person" if person is not None and person.entity_id in carried else "gps" if a.trackers else "none"
        others[f"{a.kind}/{way}"] = others.get(f"{a.kind}/{way}", 0) + 1
    return app, others


# ── the window ──────────────────────────────────────────────────────────────

def _row_ok(c: Any) -> bool:
    """Seven counts that can be: none negative, none more than it is part of."""
    return (isinstance(c, list) and len(c) == _ROW_LEN and all(_num(v) and v >= 0 for v in c)
            and c[_AGED] <= c[_POLLS] and c[_FRESH] <= c[_AGED] and c[_PLACED] <= c[_POLLS]
            and c[_GAPS] <= c[_POLLS] and c[_GUESS] <= c[_POLLS])


def _row_key_ok(k: Any) -> bool:
    kind, way, gate = (str(k).split("/") + ["", "", ""])[:3]
    return kind in KINDS and way in BT_WAYS and gate in GATES and str(k).count("/") == 2


def _kind_gate_ok(k: Any) -> bool:
    kind, _, gate = str(k).partition("/")
    return kind in KINDS and gate in GATES


_ID_RE = re.compile(r"[0-9a-f]{12}")


class Window:
    """What the report counts between two sends. Numbers and short local ids
    only, so it saves in the report's counters file and adds up again after a
    restart. A device's polls wait in `pending` until it is first heard in the
    window, anywhere; then all of them count, whatever row (kind, gate) they
    were in. One never heard is reported apart, as silent devices and their
    hours, beside the shares of those heard. `kinds` remembers each device's
    kind, across window starts and restarts."""

    def __init__(self) -> None:
        self.secs = 0.0
        self.rows: dict[str, list[float]] = {}                  # "kind/way/gate" -> counts of devices heard
        self.pending: dict[str, dict[str, list[float]]] = {}    # device id -> {row: counts}, until it is heard
        self.heard: dict[str, set[str]] = {}                    # row -> ids of heard devices counted in it
        self.heard_devs: set[str] = set()                       # every device heard in the window
        self.addr: dict[str, list[int]] = {}                    # "kind/gate" -> carried, bridged, lost
        self.spans: dict[str, dict[str, int]] = {}              # "kind/gate" -> {span bucket: n}
        self.kinds: dict[str, str] = {}                         # device id -> its kind, kept

    def _settle(self, dev: str) -> None:
        """A device heard: whatever waits for it counts now, in the rows it was counted in."""
        for row, c in self.pending.pop(dev, {}).items():
            mine = self.rows.setdefault(row, [0.0] * _ROW_LEN)
            for i, v in enumerate(c):
                mine[i] += v
            self.heard.setdefault(row, set()).add(dev)

    def cell(self, row: str, dev: str, heard: bool) -> list[float]:
        """The counts one poll of `dev` adds to: the row's once it has been heard
        in the window, else its pending ones."""
        if heard and dev not in self.heard_devs:
            self.heard_devs.add(dev)
            self._settle(dev)
        if dev in self.heard_devs:
            self.heard.setdefault(row, set()).add(dev)
            return self.rows.setdefault(row, [0.0] * _ROW_LEN)
        return self.pending.setdefault(dev, {}).setdefault(row, [0.0] * _ROW_LEN)

    def chain(self, kind: str, gate: str) -> list[int]:
        return self.addr.setdefault(f"{kind}/{gate}", [0, 0, 0])

    def add_span(self, kind: str, gate: str, seconds: float) -> None:
        b = self.spans.setdefault(f"{kind}/{gate}", {})
        word = span_bucket(max(0.0, seconds) / 60.0)
        b[word] = b.get(word, 0) + 1

    def empty(self) -> bool:
        return not (self.secs or self.rows or self.pending or self.addr or self.spans)

    def valid(self) -> bool:
        return (all(_row_key_ok(k) and _row_ok(c) for k, c in self.rows.items())
                and all(_row_key_ok(k) and _row_ok(c) for p in self.pending.values() for k, c in p.items()))

    def merge(self, other: "Window") -> None:
        """A send that failed, or the last run's: its window goes under this one.
        Every waiting poll of a device heard in either window counts."""
        self.secs += other.secs
        for k, c in other.rows.items():
            mine = self.rows.setdefault(k, [0.0] * _ROW_LEN)
            for i, v in enumerate(c):
                mine[i] += v
        for dev, rows in other.pending.items():
            for k, c in rows.items():
                into = self.pending.setdefault(dev, {}).setdefault(k, [0.0] * _ROW_LEN)
                for i, v in enumerate(c):
                    into[i] += v
        for k, ids in other.heard.items():
            self.heard.setdefault(k, set()).update(ids)
        self.heard_devs |= other.heard_devs
        for dev in list(self.pending):
            if dev in self.heard_devs:
                self._settle(dev)
        for k, c in other.addr.items():
            mine_a = self.addr.setdefault(k, [0, 0, 0])
            for i, v in enumerate(c):
                mine_a[i] += v
        for k, b in other.spans.items():
            mine_b = self.spans.setdefault(k, {})
            for word, n in b.items():
                mine_b[word] = mine_b.get(word, 0) + n
        self.kinds = {**other.kinds, **self.kinds}

    def to_state(self) -> dict[str, Any]:
        return {"secs": round(self.secs, 1),
                "rows": {k: [round(v, 1) for v in c] for k, c in self.rows.items()},
                "pending": {d: {k: [round(v, 1) for v in c] for k, c in p.items()} for d, p in self.pending.items()},
                "heard": {k: sorted(ids) for k, ids in self.heard.items()},
                "heard_devs": sorted(self.heard_devs),
                "addr": {k: list(c) for k, c in self.addr.items()},
                "spans": {k: dict(b) for k, b in self.spans.items()},
                "kinds": dict(self.kinds)}

    @classmethod
    def from_state(cls, raw: Any) -> "Window":
        """What the last run saved: words on the lists, counts that can be. A row
        with impossible numbers (fresh above the polls whose age was known,
        placed above the polls) means the file can't be trusted: all of it goes."""
        w = cls()
        if not isinstance(raw, dict):
            return w
        if _num(raw.get("secs")) and raw["secs"] >= 0:
            w.secs = float(raw["secs"])
        for k, c in _dict(raw.get("rows")).items():
            if _row_key_ok(k):
                w.rows[str(k)] = [float(v) for v in c] if isinstance(c, list) else c
        for d, p in _dict(raw.get("pending")).items():
            if isinstance(d, str) and _ID_RE.fullmatch(d):
                w.pending[d] = {str(k): ([float(v) for v in c] if isinstance(c, list) else c)
                                for k, c in _dict(p).items() if _row_key_ok(k)}
        for k, ids in _dict(raw.get("heard")).items():
            if _row_key_ok(k) and isinstance(ids, list):
                w.heard[str(k)] = {i for i in ids if isinstance(i, str) and _ID_RE.fullmatch(i)}
        hd = raw.get("heard_devs")
        w.heard_devs = ({i for i in hd if isinstance(i, str) and _ID_RE.fullmatch(i)} if isinstance(hd, list)
                        else set().union(*w.heard.values()) if w.heard else set())
        for k, c in _dict(raw.get("addr")).items():
            if _kind_gate_ok(k) and isinstance(c, list) and len(c) == 3 and all(
                    isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in c):
                w.addr[str(k)] = list(c)
        for k, b in _dict(raw.get("spans")).items():
            if _kind_gate_ok(k):
                w.spans[str(k)] = {word: n for word, n in _dict(b).items()
                                   if word in SPAN_BUCKETS and isinstance(n, int) and not isinstance(n, bool) and n > 0}
        w.kinds = {d: k for d, k in _dict(raw.get("kinds")).items()
                   if isinstance(d, str) and _ID_RE.fullmatch(d) and k in KINDS}
        try:
            if not w.valid():
                raise ValueError("impossible counts")
        except (TypeError, ValueError):
            _quiet_error("phone_report:restore")
            return cls()
        for dev in list(w.pending):
            if dev in w.heard_devs:
                w._settle(dev)
        return w


def _dict(v: Any) -> dict:
    return v if isinstance(v, dict) else {}


def window(hass: Any) -> Window:
    dom = hass.data.setdefault(DOMAIN, {})
    w = dom.get(_DATA_WINDOW)
    if not isinstance(w, Window):
        w = dom[_DATA_WINDOW] = Window()
    return w


def take_window(hass: Any) -> Window:
    """The window so far, and a new one (a send) that keeps the devices' kinds.
    The caller holds what it took: two sends at once each hold their own, and
    give_back_window puts back only a send's that failed."""
    w = window(hass)
    new = Window()
    new.kinds = dict(w.kinds)
    hass.data[DOMAIN][_DATA_WINDOW] = new
    return w


def give_back_window(hass: Any, w: Any) -> None:
    if isinstance(w, Window):
        window(hass).merge(w)


def reset_window(hass: Any) -> None:
    """Opt-in, or a refused section: start again from nothing."""
    dom = hass.data.setdefault(DOMAIN, {})
    dom[_DATA_WINDOW] = Window()
    c = dom.get(_DATA)
    if isinstance(c, _Counter):
        c.devs.clear()
        c.last = None


def saved(hass: Any) -> dict[str, Any] | None:
    """The window as the counters file keeps it, or None when there is nothing."""
    w = hass.data.get(DOMAIN, {}).get(_DATA_WINDOW)
    return w.to_state() if isinstance(w, Window) and not w.empty() else None


def restore(hass: Any, raw: Any) -> None:
    """At start: the last run's window under this one."""
    try:
        window(hass).merge(Window.from_state(raw))
    except Exception:  # noqa: BLE001 — a bad file starts the window empty
        _quiet_error("phone_report:restore_merge")


# ── each poll ───────────────────────────────────────────────────────────────

class _Dev:
    """One followed device's clocks, in memory only. For a phone followed by an
    address: the address it is on now, the ones it has left (never followed
    again: a stale one heard again can't stretch the next one's span), when the
    one it is on was first and last heard, and whether its own address was
    timed."""
    __slots__ = ("heard", "gap", "away", "addr", "left", "addr_start", "addr_last", "root_timed")

    def __init__(self) -> None:
        self.heard: float | None = None
        self.gap = False
        self.away = False
        self.addr: str | None = None
        self.left: list[str] = []
        self.addr_start: float | None = None
        self.addr_last: float | None = None
        self.root_timed = False


def _first_seen(obj: Any) -> float | None:
    raw = obj.get("first_seen") if isinstance(obj, dict) else None
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw).timestamp()
        except ValueError:
            return None
    return float(raw) if _num(raw) else None


def _link_heard(t: Track, links: Any) -> tuple[float, str] | None:
    """For a phone followed by an address that a name link carried to a new one:
    when that address was last heard, and the address; None with no link."""
    if links is None or not t.root:
        return None
    path = ((getattr(links, "links", None) or {}).get(t.root) or {}).get("path") or []
    if not path or not isinstance(path[-1], dict) or not path[-1].get("a"):
        return None
    try:
        last = links.last_heard(t.root)
    except Exception:  # noqa: BLE001 — an older LabelLinks: the linked address isn't watched
        _quiet_error("phone_report:last_heard")
        return None
    return (float(last), str(path[-1]["a"]).upper()) if _num(last) else None


class _Counter:
    """Who is followed (refreshed every REFRESH_S) and each one's clocks."""

    def __init__(self) -> None:
        self.known: Known | None = None
        self.refreshed = 0.0
        self.failed = False
        self.away_s = 300.0
        self.last: float | None = None
        self.devs: dict[str, _Dev] = {}
        self.window: Window | None = None      # the window the tracks were followed in

    def refresh(self, hass: Any, result: dict[str, Any], is_identified: Callable[[str], bool] | None,
                w: Window) -> None:
        """Who is followed now. A device followed earlier in this window stays
        followed to its end, though nothing claims it now (a device that is
        someone's only by a Home Assistant link stops being so a minute after it
        is last heard): its silence counts as a key's does. A device keeps the
        kind the window remembers while its object is missing."""
        from .presence_rules import away_timeout_s  # noqa: PLC0415
        new = classify(hass, result, is_identified, w.kinds)
        if self.known is not None and self.window is w:
            for key, t in self.known.tracks.items():
                new.tracks.setdefault(key, t)
        for key, t in new.tracks.items():
            if key in result or t.dev not in w.kinds:
                w.kinds[t.dev] = t.kind
        self.known, self.window = new, w
        self.away_s = away_timeout_s(hass)
        self.devs = {k: d for k, d in self.devs.items() if k in new.tracks}

    def home(self, hass: Any, t: Track) -> bool | None:
        """The phone's own trackers first; only when none of them can say, its
        person's others, and those only when they all agree."""
        from .presence_rules import tracker_is_home  # noqa: PLC0415
        zones = self.known.zones if self.known else {}
        for trackers in (t.own, t.people):
            says = [v for v in (tracker_is_home(hass.states.get(e), zones) for e in trackers) if v is not None]
            if says:
                return True if all(says) else False if not any(says) else None
        return None

    def count(self, hass: Any, w: Window, t: Track, obj: Any, alt: Any, dt: float, now: float, wall: float,
              links: Any) -> None:
        """One poll of one device. `alt`: for a phone followed by an address, the
        object MAC Rotation Bridging guessed it onto (keyed by that address)."""
        dev = self.devs.get(t.key)
        if dev is None:
            dev = self.devs[t.key] = _Dev()
        gate = t.gate
        if gate == "home" and self.home(hass, t) is not True:
            # Out, or nobody can say: nothing counted, and its clocks start again when it is back. The address it
            # was on closes as a span (how long it was heard while home), never as a loss.
            dev.away = True
            if t.way == "addr" and dev.addr_start is not None and dev.addr_last is not None:
                w.add_span(t.kind, gate, dev.addr_last - dev.addr_start)
            dev.addr = dev.addr_start = dev.addr_last = None
            return
        if dev.away:
            dev.away, dev.heard, dev.gap = False, now, False
        obj = obj if isinstance(obj, dict) else None
        alt = alt if isinstance(alt, dict) and alt.get("bridge_match") else None
        age = obj.get("age_s") if obj is not None else None
        link = _link_heard(t, links) if t.way == "addr" else None
        placed = self.placed(obj)
        if t.entity:
            heard = placed            # another integration's tracker: its room is its reading, and it has no age
        else:
            # What the owner sees: its own address heard, or the one a name link carried its name to.
            heard = (_num(age) and age <= FRESH_S) or (link is not None and wall - link[0] <= FRESH_S)
        c = w.cell(t.row, t.dev, heard)
        c[_POLLS] += 1
        c[_SECS] += dt
        if not t.entity:
            c[_AGED] += 1
            c[_FRESH] += heard
        c[_PLACED] += placed
        if not heard and alt is not None and _num(alt.get("age_s")) and alt["age_s"] <= FRESH_S:
            c[_GUESS] += 1                              # only the bridge's guess had it: never heard
        if heard or dev.heard is None:
            dev.heard, dev.gap = now, False
        elif not dev.gap and now - dev.heard > GAP_S:
            dev.gap = True
            c[_GAPS] += 1
        if t.way == "addr":
            self.chain(w, t, obj, alt, dev, wall, link, links)

    def placed(self, obj: dict[str, Any] | None) -> bool:
        if obj is None:
            return False
        from .presence_rules import _NOT_ROOMS, place_name, placed_in_house  # noqa: PLC0415
        if obj.get("kind") == "entity":
            return not obj.get("missing") and place_name(obj.get("room")) not in _NOT_ROOMS
        return placed_in_house(obj, self.away_s)

    @staticmethod
    def chain(w: Window, t: Track, obj: dict[str, Any] | None, alt: dict[str, Any] | None, dev: _Dev, wall: float,
              link: tuple[float, str] | None, links: Any) -> None:
        """A phone followed by a rotating address, with no key: the address it is
        on now (its own, the one a name link carried it to, or the one MAC
        Rotation Bridging guessed: whichever was heard last), how long each was
        heard, from when it was first heard, and each change to a new one,
        carried by which, or lost. The same address back after a silence is the
        same span; only quiet for LOST_S while counted is lost. An address it
        has left is never followed again."""
        heard: list[tuple[float, str, str]] = []           # (when last heard, the address, carried by)
        if obj is not None and _num(obj.get("age_s")):
            heard.append((wall - float(obj["age_s"]), t.root, ""))
        if link is not None:
            heard.append((link[0], link[1], "link"))
        if alt is not None and _num(alt.get("age_s")) and alt.get("address"):
            heard.append((wall - float(alt["age_s"]), str(alt["address"]).upper(), "bridge"))
        heard = [h for h in heard if h[1] not in dev.left]
        best = max(heard) if heard else None
        if best is not None and wall - best[0] <= FRESH_S:
            ts, addr, by = best

            def first_heard() -> float:
                if by == "link":
                    f = (getattr(links, "first_heard", None) or {}).get(addr)
                    if _num(f) and f <= ts:
                        return float(f)
                if not by and not dev.root_timed:
                    dev.root_timed = True
                    f = _first_seen(obj)
                    if f is not None and f <= ts:
                        return f
                return ts
            if dev.addr is None:
                dev.addr_start = first_heard()      # the first address watched, or watched again after a loss
            elif addr != dev.addr:
                c = w.chain(t.kind, t.gate)
                if by == "link":
                    c[0] += 1
                elif by == "bridge":
                    c[1] += 1
                if dev.addr_start is not None and dev.addr_last is not None:
                    w.add_span(t.kind, t.gate, dev.addr_last - dev.addr_start)
                dev.left = (dev.left + [dev.addr])[-_LEFT_KEPT:]
                dev.addr_start = first_heard()
            dev.addr, dev.addr_last = addr, ts
        elif dev.addr is not None and dev.addr_last is not None and wall - dev.addr_last > LOST_S:
            w.chain(t.kind, t.gate)[2] += 1
            if dev.addr_start is not None:
                w.add_span(t.kind, t.gate, dev.addr_last - dev.addr_start)
            dev.left = (dev.left + [dev.addr])[-_LEFT_KEPT:]
            dev.addr = dev.addr_start = dev.addr_last = None


def note_poll(hass: Any, result: Any, is_identified: Callable[[str], bool] | None = None,
              now: float | None = None, wall: float | None = None) -> None:
    """One poll's counts, from presence_coordinator after every poll; nothing
    while the report is off. A few whole numbers per followed phone, each on
    its own (one that fails stops no other); who is followed, and how, is
    worked out again every REFRESH_S, and a failure waits for the next refresh.
    Never raises."""
    try:
        from .telemetry import _persist_counters, enabled  # noqa: PLC0415
        if not isinstance(result, dict) or not enabled(hass):
            return
        now = time.monotonic() if now is None else now
        wall = time.time() if wall is None else wall
        dom = hass.data.setdefault(DOMAIN, {})
        c = dom.get(_DATA)
        if not isinstance(c, _Counter):
            c = dom[_DATA] = _Counter()
        w = window(hass)
        if c.known is None and now - c.refreshed < REFRESH_S and c.failed:
            return                            # who is followed could not be worked out: again at the next refresh
        if c.known is None or now - c.refreshed >= REFRESH_S or now < c.refreshed:
            c.refreshed = now                 # a failure waits for the next refresh too, never every poll
            try:
                c.refresh(hass, result, is_identified, w)
                c.failed = False
            except Exception:
                _QUIET_COUNTS["phone_report:classify"] += 1
                c.failed = True
                if c.known is None:
                    return
            if c.last is not None:
                _persist_counters(hass)       # within two minutes, with the usage counters
        dt = 0.0 if c.last is None else max(0.0, min(MAX_DT_S, now - c.last))
        c.last = now
        w.secs += dt
        links = dom.get("label_links")
        for key, t in c.known.tracks.items():
            try:
                c.count(hass, w, t, result.get(key), result.get(t.root) if t.root else None, dt, now, wall, links)
            except Exception:
                _QUIET_COUNTS["phone_report:count"] += 1
    except Exception:
        _QUIET_COUNTS["phone_report:note_poll"] += 1


# ── the report ──────────────────────────────────────────────────────────────

def _pct5(part: float, whole: float) -> int:
    """A share as a whole percent, to the nearest 5."""
    return int(5 * round(20.0 * part / whole)) if whole else 0


def span_bucket(minutes: float) -> str:
    for edge, word in zip(_SPAN_EDGES_MIN, SPAN_BUCKETS):
        if minutes < edge:
            return word
    return SPAN_BUCKETS[-1]


def air(advertisements: Any) -> dict[str, int]:
    """Apple devices heard in the last FRESH_S sending Nearby Info (or calling
    themselves an iPhone or iPad in Microsoft's broadcast), each address once,
    and how many of them are the house's own. Zeros left out."""
    from .device_detail import what_it_is  # noqa: PLC0415
    seen: dict[str, bool] = {}
    for a in advertisements or ():
        if not isinstance(a, dict):
            continue
        age, addr = a.get("age_s"), str(a.get("address") or "").upper()
        if not addr or addr in seen or not _num(age) or age > FRESH_S:
            continue
        md = a.get("manufacturer_data")
        if not isinstance(md, dict) or not md:
            continue
        if what_it_is({"manufacturer_data": md}, False)[0] not in ("Apple device", "iPhone", "iPad"):
            continue
        x = a.get("_xref") if isinstance(a.get("_xref"), dict) else {}
        seen[addr] = bool(x.get("identified") or x.get("user_label") or x.get("kind") == "private_ble")
    out = {"apple": len(seen), "own": sum(seen.values())}
    return {k: v for k, v in out.items() if v}


def _gate_stats(c: list[float], devices: int, way: str) -> dict[str, Any]:
    out: dict[str, Any] = {"n": devices, "hours": round(c[_SECS] / 3600.0, 1)}
    if c[_AGED]:
        out["fresh"] = _pct5(c[_FRESH], c[_AGED])
    out["room"] = _pct5(c[_PLACED], c[_POLLS])
    out["gaps"] = int(c[_GAPS])
    if way == "addr" and c[_GUESS]:
        out["guess"] = _pct5(c[_GUESS], c[_POLLS])
    return out


# The order rows are kept in when there are more than ROWS_MAX: iPhones first, they are the question.
_KIND_ORDER = ("iphone", "ipad", "apple_watch", "android", "other_apple", "unknown")


def section(hass: Any, w: Window, objects: Any, advertisements: Any = None,
            is_identified: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """health.phones. An empty one is "counted, none here". Raises ValueError
    for a window whose counts can't be (checked_section drops it). Everything
    followed at any time in the window counts, not only what is followed now."""
    if not w.valid():
        raise ValueError("health.phones: impossible counts in the window")
    known = classify(hass, objects, is_identified, w.kinds)
    tracks = dict(known.tracks)
    c_ = hass.data.get(DOMAIN, {}).get(_DATA)
    if isinstance(c_, _Counter) and c_.known is not None and c_.window is w:
        for key, t in c_.known.tracks.items():      # followed earlier in this window, claimed or not now
            tracks.setdefault(key, t)
    app, others = _app_rows(known, tracks, w.heard_devs)
    ways: dict[str, dict[str, dict[str, Any]]] = {}
    for t in tracks.values():
        r = ways.setdefault(t.kind, {}).setdefault(t.way, {"n": 0})
        r["n"] += 1
        if t.app is None:
            r["untied"] = r.get("untied", 0) + 1
    for k, n in others.items():
        kind, _, way = k.partition("/")
        ways.setdefault(kind, {}).setdefault(way, {"n": 0})["n"] += n
    for k, c in w.rows.items():
        kind, way, gate = k.split("/")
        if c[_POLLS]:
            ways.setdefault(kind, {}).setdefault(way, {"n": 0})[gate] = _gate_stats(c, len(w.heard.get(k, ())), way)
    # Counted and never heard in the window: their own figure, beside the shares of those heard.
    for rows in w.pending.values():
        for k, c in rows.items():
            if not c[_POLLS]:
                continue
            kind, way, gate = k.split("/")
            g = ways.setdefault(kind, {}).setdefault(way, {"n": 0}).setdefault(gate, {})
            g["silent"] = g.get("silent", 0) + 1
            g["silent_hours"] = round(g.get("silent_hours", 0.0) + c[_SECS] / 3600.0, 1)
    flat = sorted(((kind, way, r) for kind, by_way in ways.items() for way, r in by_way.items()),
                  key=lambda x: (_KIND_ORDER.index(x[0]) if x[0] in _KIND_ORDER else len(_KIND_ORDER),
                                 -x[2]["n"], -sum(x[2].get(g, {}).get("hours", 0) for g in GATES), x[1]))
    out: dict[str, Any] = {}
    if w.secs:
        out["hours"] = round(w.secs / 3600.0, 1)
    if app:
        out["app"] = dict(sorted(app.items()))
    try:
        found = air(advertisements)
        if found:
            out["air"] = found
    except Exception:  # noqa: BLE001 — the rest goes without it
        _quiet_error("phone_report:air")
    kept: dict[str, dict[str, dict[str, Any]]] = {}
    for kind, way, r in flat[:ROWS_MAX]:
        kept.setdefault(kind, {})[way] = {s: r[s] for s in WAY_STATS if s in r}
    if kept:
        out["ways"] = kept
    if len(flat) > ROWS_MAX:
        out["more"] = len(flat) - ROWS_MAX
    addr: dict[str, dict[str, dict[str, Any]]] = {}
    for k in sorted(set(w.addr) | set(w.spans)):
        kind, _, gate = k.partition("/")
        c = w.addr.get(k, [0, 0, 0])
        d: dict[str, Any] = {"carried": c[0], "bridged": c[1], "lost": c[2]}
        if w.spans.get(k):
            d["spans"] = {b: w.spans[k][b] for b in SPAN_BUCKETS if w.spans[k].get(b)}
        addr.setdefault(kind, {})[gate] = d
    if addr:
        out["addr"] = addr
    if known.misnamed:
        out["misnamed"] = known.misnamed
    return out


def checked_section(hass: Any, w: Window, objects: Any, advertisements: Any = None,
                    is_identified: Callable[[str], bool] | None = None) -> dict[str, Any] | None:
    """section(), checked. One that fails check(), or a window whose counts
    can't be, is left out and its window started again: one bad count never
    stops the report."""
    try:
        out = section(hass, w, objects, advertisements, is_identified)
        check(out)
        return out
    except ValueError:
        _quiet_error("phone_report:refused")
        reset_window(hass)
        return None


def check(phones: Any) -> None:
    """Refuse anything in health.phones that is not on the lists: keys, kinds,
    ways and words from this module, every number a count (hours a number),
    shares 0-100, and no row that can't be (an iPhone, iPad or Watch on a fixed
    address)."""
    def count(v: Any, path: str, top: int | None = None) -> None:
        if isinstance(v, bool) or not isinstance(v, int) or v < 0 or (top is not None and v > top):
            raise ValueError(f"not a count in health.phones{path}")

    def hours(v: Any, path: str) -> None:
        if not _num(v) or v < 0:
            raise ValueError(f"not a number of hours in health.phones{path}")

    def words(d: Any, allowed: Any, path: str) -> dict:
        if not isinstance(d, dict) or not all(k in allowed for k in d):
            raise ValueError(f"health.phones{path} not in the vocabulary")
        return d

    if not isinstance(phones, dict):
        raise ValueError("health.phones is not a dict")
    for k, v in phones.items():
        if k == "hours":
            hours(v, ".hours")
        elif k in ("more", "misnamed"):
            count(v, f".{k}")
        elif k == "app":
            allowed = {*KINDS, *(f"{x}_bt_set" for x in KINDS), *(f"{x}_bt_heard" for x in KINDS)}
            for kk, n in words(v, allowed, ".app").items():
                count(n, f".app.{kk}")
        elif k == "air":
            for kk, n in words(v, ("apple", "own"), ".air").items():
                count(n, f".air.{kk}")
        elif k == "ways":
            for kind, by_way in words(v, KINDS, ".ways").items():
                for way, stats in words(by_way, WAYS, f".ways.{kind}").items():
                    if way == "addr_fixed" and kind in ("iphone", "ipad", "apple_watch"):
                        raise ValueError("health.phones: an iPhone, iPad or Watch never sends a fixed address")
                    for s, x in words(stats, WAY_STATS, f".ways.{kind}.{way}").items():
                        if s in GATES:
                            for gs, n in words(x, GATE_STATS, f".ways.{kind}.{way}.{s}").items():
                                if gs in ("hours", "silent_hours"):
                                    hours(n, f".ways.{kind}.{way}.{s}.{gs}")
                                else:
                                    count(n, f".ways.{kind}.{way}.{s}.{gs}",
                                          100 if gs in ("fresh", "room", "guess") else None)
                        else:
                            count(x, f".ways.{kind}.{way}.{s}")
        elif k == "addr":
            for kind, by_gate in words(v, KINDS, ".addr").items():
                for gate, d in words(by_gate, GATES, f".addr.{kind}").items():
                    for s, x in words(d, ADDR_STATS, f".addr.{kind}.{gate}").items():
                        if s == "spans":
                            for b, n in words(x, SPAN_BUCKETS, f".addr.{kind}.{gate}.spans").items():
                                count(n, f".addr.{kind}.{gate}.spans.{b}")
                        else:
                            count(x, f".addr.{kind}.{gate}.{s}")
        else:
            raise ValueError(f"unexpected key in health.phones: {str(k)[:32]}")
