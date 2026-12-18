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
         many have a Bluetooth way set up (<kind>_bt_set) and how many of those
         a way actually heard in the window (<kind>_bt_heard).
  air    Apple devices heard in the last minute sending Apple's Nearby Info, and
         how many of them are the house's own. Nearby Info is sent by an iPhone,
         an iPad, a Watch and a Mac alike, and nothing else Apple sends names the
         model (device_detail.py: a table that tried called one device an iPad
         all night and an iPhone at 08:09), so this is "an Apple device", never
         "an iPhone". Neighbours' and passers-by's are on the air too.
  ways   {kind: {way: ...}}: every phone, watch or tablet PadSpan knows of, by
         what it is (KINDS) and how it is followed (WAYS). A phone followed two
         ways counts once under each. A way over Bluetooth says:
           n      how many are set up now, and every one followed earlier in
                  the window (a device someone's only by a Home Assistant link
                  stops being claimed a minute after it is last heard; it is
                  still counted, its silence as a key's is)
           home   counted only while Home Assistant says its person is home,
                  from the phone's own location tracker first, else the
                  person's other location or router trackers, all agreeing.
                  Never a tracker that hears Bluetooth (PadSpan's, Private BLE
                  Device's, Bermuda's, ESPresense's): those say not_home exactly
                  when Bluetooth misses the phone.
           day    counted all day, for those no such tracker can say about.
         Each of home and day: n (devices heard in it), hours (device-hours, to
         a tenth), fresh (% of polls with a reading from the last FRESH_S), room
         (% of polls PadSpan placed it in the house: presence_rules.
         placed_in_house, the engine's own rule), gaps (times unheard for over
         GAP_S), and for a phone followed by an address, guess (% of polls only
         MAC Rotation Bridging's guess had it; never counted as heard); and
         silent / silent_hours: devices counted in it and never heard at all in
         the window, and their device-hours, for every way alike, kept out of
         the shares (they say how often a way never worked, the shares how well
         it worked when it did). Another integration's tracker has no age: its
         fresh is left out, its room is its reading.
  addr   {kind: {home|day: ...}} for phones followed by an address that
         rotates (no key): how long each followed address was heard, from when
         it was first heard to when it was last heard, as counts in
         SPAN_BUCKETS over the whole window (`spans`); and each change to a new
         address carried by PadSpan's name links (`carried`, label_follow.py)
         or by MAC Rotation Bridging (`bridged`), or by nothing (`lost`: quiet
         for LOST_S while counted, nothing carrying it on). The same address
         heard again after a silence is the same span; an address it has left
         is never followed again. Going out closes the address's span (how
         long it was heard while home), never as a loss. The guessing merges
         never carry a followed device (merge_guard.py).
  superseded  addresses someone followed or named for a phone that has a key
         now: set up, but not a way of their own.
  misnamed  fixed or public addresses named for an iPhone, iPad or Apple Watch:
         those only ever send rotating ones, so it is some other device.
  more   (kind, way) rows left out when there were more than ROWS_MAX.

THE KIND comes from the Companion app's model ("iPhone16,2"; apple_models.py)
when the device is tied to the app, else what its broadcast says outright
(device_detail.what_it_is: Microsoft's device type, "iPhone", "iPad" or
"Android device"), else words in its name or label ("iPhone", "iPad", "Apple
Watch", "Pixel", "Galaxy" ...), else Nearby Info's "Apple device"
(other_apple). The app's kind never overrides a clear kind of the device's own.
Names and models are read in Home Assistant only to pick the word; they never
leave it. A plain address, beacon or tracker entity whose kind can't be told is
not taken for a phone at all.

A TIE to the Companion app's device: a key saved from that phone (its record's
device_id), the app's own beacon UUID, or a confident name match (ties_to):
what the names say comes first (keys, a tag, a MacBook or a watch is never an
iPhone), and a name must be the app device's whole name, saying whose, or name
a device of the app's kind for the same owner ("Alex's iPhone" for an iPhone
app device called "Alex"); an owner's name alone ties nothing, nor does a bare
"iPhone" or "Pixel 8". Unsure is no tie, and an app phone that may be one
PadSpan follows untied gets no row of its own: never counted twice.

AN INTEGRATION'S ROOM TRACKER (Bermuda, ESPresense, Private BLE Device) for a
phone with a key is a key way: tied to the key by name or app, on (or reached
through, via_device) a Private BLE Device's device, or an Apple device at all:
an integration that hears Bluetooth can follow one only by its key.

THE WAY: key_<source> (an IRK, its source as PrivateBLEResolver labels it),
key_bermuda / key_espresense / key_integration (another integration's room
tracker for a phone it follows by the same key), app (the Companion app's BLE
Transmitter iBeacon; Android's, as far as anyone knows, which is the point of
counting it), beacon (another iBeacon from a phone), addr / addr_fixed (an
address followed or named by hand, rotating, or fixed or public), findmy (Find
My, followed across its address changes), entity (another integration's room
tracker with no key), person (a Companion app phone PadSpan does not hear, whose
person carries something PadSpan follows), gps (a Companion app phone with only
its own tracker), none (a Companion app phone with no tracker at all).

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
from functools import lru_cache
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
WAY_STATS: tuple[str, ...] = ("n", *GATES)
GATE_STATS: tuple[str, ...] = ("n", "hours", "fresh", "room", "gaps", "guess", "silent", "silent_hours")
ADDR_STATS: tuple[str, ...] = ("spans", "carried", "bridged", "lost")
SPAN_BUCKETS: tuple[str, ...] = ("lt5m", "5_15m", "15_30m", "30_60m", "1_4h", "4h_up")
_SPAN_EDGES_MIN = (5, 15, 30, 60, 240)

FRESH_S = 60.0       # a reading this young is a fresh one
GAP_S = 600.0        # unheard this long is a gap
LOST_S = 1800.0      # a followed address quiet this long while counted, nothing carrying it on, is lost
REFRESH_S = 300.0    # who is followed, and how, worked out again this often
MAX_DT_S = 60.0      # a poll counts for this much of the clock at most: a stall or a restart is not counted time
ROWS_MAX = 12        # (kind, way) rows a report carries at most, the most devices first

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

# Words in a name that say what a device is. Read in Home Assistant only.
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
# Words that never say whose a device is: kinds, models, defaults, and what integrations add.
_GENERIC_WORDS = frozenset({"iphone", "ipad", "ipod", "apple", "watch", "pixel", "galaxy", "phone", "mobile",
                            "android", "pro", "max", "plus", "mini", "ultra", "se", "air", "fold", "flip", "note",
                            "my", "the", "new", "old", "area", "tracker", "device", "ble", "bluetooth", "s", "e"})
_MODEL_WORD = re.compile(r"[a-z]{0,2}\d+[a-z]{0,2}")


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
    """A kind from words in a name, or None. `keyed`: a device with a key of its
    own, where a plain "watch" is an Apple Watch (an Android watch says so)."""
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
    """What the device says it is itself: its broadcast outright, else its
    name's words, else Nearby Info's Apple."""
    what = _what(obj)
    if what in ("iPhone", "iPad", "Android device"):
        return {"iPhone": "iphone", "iPad": "ipad", "Android device": "android"}[what]
    for n in names:
        k = kind_from_words(n, keyed)
        if k:
            return k
    return "other_apple" if what == "Apple device" else "unknown"


def said_kind(names: Any) -> str | None:
    """What its names say a device is, for a tie: a kind by their words (a plain
    "watch" is a watch, a MacBook a computer), "accessory" for keys, a tag or
    earbuds; None when they say nothing."""
    for n in names or ():
        t = str(n or "").lower()
        if _ACCESSORY.search(t):
            return "accessory"
        k = kind_from_words(t, keyed=True)
        if k:
            return k
    return None


def kinds_agree(own: str, app_k: str, names: Any = ()) -> bool:
    """May a device be a Companion app phone of `app_k`? What its names say
    decides first (keys, a tag, a MacBook or a watch is never an iPhone); with
    names that say nothing, its own kind, Nearby Info's Apple agreeing with
    any Apple kind."""
    said = said_kind(names)
    if said is not None:
        return said == app_k
    return own in ("unknown", app_k) or (own == "other_apple" and app_k in _APPLE_KINDS)


def object_kind(obj: dict[str, Any], names: list[str], app_k: str | None = None, keyed: bool = False) -> str:
    """The kind of something PadSpan follows: its Companion app device's when
    the two agree, else its own. The app never overrides a clear kind."""
    own = own_kind(obj, names, keyed)
    return app_k if app_k and kinds_agree(own, app_k, names) else own


def _names_of(obj: dict[str, Any], *more: Any) -> list[str]:
    """Its names, a label first; never one that is only an address."""
    from .device_detail import clean_name  # noqa: PLC0415
    out = [obj.get(k) for k in ("user_label", "private_ble_name", "best_name", "ble_name", "name")]
    return [n for n in (clean_name(m) for m in [*more, *out]) if n]


@lru_cache(maxsize=4096)
def _words(name: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[a-z0-9]+", name.lower().replace("’", "'").replace("'s", " ")))


@lru_cache(maxsize=4096)
def _owners(name: str) -> frozenset[str]:
    """The words of a name that may say whose it is: no kind, model or default."""
    return frozenset(w for w in _words(name) if w not in _GENERIC_WORDS and not _MODEL_WORD.fullmatch(w))


def same_phone_name(a: Any, b: Any) -> bool:
    """Two names for one phone, confidently: the same words, or the shorter's
    words a whole run of the longer's; and each says whose (a word that is no
    kind, model or default). "Alex's iPhone" and "Alex iPhone 15" are one; a
    bare "iPhone" or "Pixel 8" is nobody's in particular."""
    a, b = str(a or ""), str(b or "")
    if not (_owners(a) & _owners(b)):
        return False                      # no word in common that says whose: never one phone
    short, long_ = sorted((_words(a), _words(b)), key=len)
    if len("".join(short)) < 4:
        return False
    return any(long_[i:i + len(short)] == short for i in range(len(long_) - len(short) + 1))


# ── who is whose ────────────────────────────────────────────────────────────

class _App:
    """One Companion app device: its kind, its trackers (and of them the ones
    that may say home), the text its BLE Transmitter sensors send (to match an
    iBeacon key) and its name."""
    __slots__ = ("device_id", "kind", "trackers", "own", "sent", "name")

    def __init__(self, device_id: str, kind: str, name: str) -> None:
        self.device_id, self.kind, self.name = device_id, kind, name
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
                                             data.get("os_name")),
                            str(getattr(dev, "name_by_user", None) or getattr(dev, "name", None)
                                or data.get("device_name") or ""))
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


def ties_to(app: _App, names: list[str], own: str) -> bool:
    """Does a name confidently say this device is the Companion app's `app`: its
    kind agrees (names first), and a name is the app device's whole name (one
    that says whose), or names a device of the app's kind for the same owner
    ("Alex's iPhone 15" for an iPhone app device called "Alex"). An owner's
    name alone ties nothing: "Alex's keys" is no iPhone."""
    mine = _owners(str(app.name or ""))
    near = [n for n in names if _owners(n) & mine]          # no word in common that says whose: no tie, cheaply
    if not near or not kinds_agree(own, app.kind, names):
        return False
    whole = _words(app.name)
    return any(_words(n) == whole or (kind_from_words(n, keyed=True) == app.kind and same_phone_name(app.name, n))
               for n in near)


def _app_named(apps: list[_App], names: list[str], own: str) -> _App | None:
    """The one Companion app device a name confidently ties this to; None for
    none, two, or any doubt."""
    hits = [a for a in apps if ties_to(a, names, own)]
    return hits[0] if len(hits) == 1 else None


class _Person:
    __slots__ = ("all_trackers", "gate", "names")

    def __init__(self, all_trackers: set[str], gate: list[str], names: set[str]) -> None:
        self.all_trackers, self.gate, self.names = all_trackers, gate, names


def _people(hass: Any, reg: Any) -> list[_Person]:
    """Each person: all their trackers (whose a thing is), and the ones that may say home."""
    from .presence_rules import person_identity  # noqa: PLC0415
    out = []
    for st in sorted(hass.states.async_all("person"), key=lambda s: s.entity_id):
        trackers, names = person_identity(hass, st)
        out.append(_Person(set(trackers), sorted(t for t in trackers if _gate_ok(hass, reg, t)), names))
    return out


def _person_of(people: list[_Person], app: _App | None, obj: dict[str, Any], names: list[str]) -> _Person | None:
    from .presence_rules import device_is_theirs  # noqa: PLC0415
    if app is not None:
        hits = [p for p in people if set(app.trackers) & p.all_trackers]
        return hits[0] if len(hits) == 1 else None
    shown = {"user_label": names[0] if names else "", "linked_entities": obj.get("linked_entities"),
             "entity_id": obj.get("entity_id")}
    hits = [p for p in people if device_is_theirs(shown, p.all_trackers, p.names)]
    return hits[0] if len(hits) == 1 else None


# ── who is followed, and how ────────────────────────────────────────────────

class Track:
    """One followed device: its result key, kind and way; the phone's own
    trackers that may say home, then its person's; and the address a rotating
    one is followed by."""
    __slots__ = ("key", "kind", "way", "own", "people", "root", "app", "person", "names", "dev", "entity", "entry")

    def __init__(self, key: str, kind: str, way: str, app: _App | None, person: _Person | None,
                 names: list[str], root: str = "", entity: bool = False, entry: str = "") -> None:
        self.key, self.kind, self.way, self.root, self.app, self.person, self.names = (
            key, kind, way, root, app, person, names)
        self.entity, self.entry = entity, entry        # another integration's tracker; a key's Private BLE Device entry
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
    """Everything classify() worked out: the Bluetooth ways (by result key), the
    Companion app devices PadSpan does not hear ("kind/way" -> n), the app's
    devices, how many addresses a key superseded, how many fixed addresses were
    named for an iPhone, iPad or Watch (which never send one), and the home
    zones."""

    def __init__(self) -> None:
        self.tracks: dict[str, Track] = {}
        self.others: dict[str, int] = {}
        self.apps: list[tuple[_App, list[str]]] = []      # each app device, and the ids of its tracks
        self.superseded = 0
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


def _keyed_entity(reg: Any, obj: dict[str, Any], devices: dict[str, Any], pbd_entries: set[str]) -> tuple[bool, set[str]]:
    """Is this room tracker another integration's for a phone followed by a key:
    linked to a key's own object, or on a Private BLE Device's device or a
    device reached through one (via_device). And those devices' Private BLE
    Device entries, to find the key."""
    if str(obj.get("canonical_id") or "").lower().startswith("irk:"):
        return True, set()
    entry = reg.async_get(str(obj.get("entity_id") or ""))
    dev = devices.get(getattr(entry, "device_id", None) or "") if pbd_entries else None
    if dev is None:
        return False, set()
    from .util import ha_device_config_entries  # noqa: PLC0415
    found = ha_device_config_entries(dev) & pbd_entries
    via = devices.get(getattr(dev, "via_device_id", None) or "")
    if via is not None:
        found |= ha_device_config_entries(via) & pbd_entries
    return bool(found), found


# Integrations that place a device in a room by hearing its Bluetooth: an Apple device's rotates, so they
# can follow one only by its key.
_BT_ROOM_PLATFORMS = frozenset({"bermuda", "private_ble_device", "mqtt_room", "espresense"})


def classify(hass: Any, objects: Any, is_identified: Callable[[str], bool] | None = None) -> Known:
    """Who is followed and how, from the stores and this poll's objects. Every
    key the resolver holds counts, heard or not; so does every followed or
    labelled key, and every object the engine treats as someone's. Only a
    phone, watch or tablet is kept, and one phone is not counted twice."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    objects = objects if isinstance(objects, dict) else {}
    dom = hass.data.get(DOMAIN, {})
    settings = getattr(dom.get(DATA_SETTINGS), "data", None) or {}
    known = Known()
    try:
        reg = er.async_get(hass)
    except Exception:  # noqa: BLE001 — no registry yet: nothing is tied or gated
        _quiet_error("phone_report:registry")
        reg = None
    apps: list[_App] = []
    people: list[_Person] = []
    devices: dict[str, Any] = {}
    if reg is not None:
        try:
            from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
            from .util import ha_devices  # noqa: PLC0415
            devices = {d.id: d for d in ha_devices(dr.async_get(hass))}
            apps = _apps(hass, reg, list(devices.values()))
        except Exception:  # noqa: BLE001 — no app devices read
            _quiet_error("phone_report:apps")
        try:
            people = _people(hass, reg)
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
    by_id = {a.device_id: a for a in apps}
    pbd_entries = {e.entry_id for e in hass.config_entries.async_entries("private_ble_device")}

    def add(key: str, kind: str, way: str, app: _App | None, obj: dict[str, Any], names: list[str],
            root: str = "", entry: str = "", person: _Person | None = None) -> None:
        person = person if person is not None else _person_of(people, app, obj, names)
        known.tracks[key] = Track(key, kind, way, app, person, names, root,
                                  entity=obj.get("kind") == "entity" or str(key).lower().startswith("entity:"),
                                  entry=entry)

    # 1. Every key the resolver holds. A Private BLE Device key's own trackers (its config entry's) say whose it
    # is whether or not it is heard now; the live object's links only while it is.
    keyed: list[Track] = []
    by_entry: dict[str, list[str]] = {}
    for e in (reg.entities.values() if reg is not None and pbd_entries else ()):
        if getattr(e, "config_entry_id", None) in pbd_entries and str(e.entity_id).startswith("device_tracker."):
            by_entry.setdefault(e.config_entry_id, []).append(str(e.entity_id))
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        res = _resolvers.get(id(hass))
        for cid, src, name, entry_id in (res.identities() if res is not None else ()):
            if not cid:
                continue
            key = by_upper.get(cid.upper(), cid)
            obj = objects.get(key) if isinstance(objects.get(key), dict) else {}
            if by_entry.get(entry_id):
                obj = {**obj, "linked_entities": sorted({*(obj.get("linked_entities") or ()), *by_entry[entry_id]})}
            label = labels.get(cid.upper()) if isinstance(labels.get(cid.upper()), dict) else {}
            names = _names_of(obj, label.get("label"), name)
            own = own_kind(obj, names, keyed=True)
            tied = by_id.get(ties.get(cid, ""))           # saved from that phone: the owner's own tie
            app = tied or _app_named(apps, names, own)
            add(key, app.kind if tied else object_kind(obj, names, app.kind if app else None, keyed=True),
                f"key_{src}", app, obj, names, entry=entry_id)
            keyed.append(known.tracks[key])
    except Exception:  # noqa: BLE001 — keys not read: none counted
        _quiet_error("phone_report:keys")

    by_pbd_entry = {t.entry: t for t in keyed if t.entry}

    def key_for(names: list[str], app: _App | None) -> Track | None:
        """The key that follows the phone these names or this app device are, if one does."""
        for t in keyed:
            if (app is not None and t.app is app) or any(same_phone_name(a, b) for a in names for b in t.names):
                return t
        return None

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
    known_owners = frozenset().union(*(_owners(a.name) for a in apps), *(_owners(n) for t in keyed for n in t.names))
    for raw in dict.fromkeys(c for c in claimed if c):
        key = by_upper.get(raw.upper(), raw)
        if key in known.tracks:
            continue
        obj = objects.get(key)
        obj = obj if isinstance(obj, dict) else (history.get(key) if isinstance(history.get(key), dict) else {})
        k = str(key).lower()
        label = labels.get(str(key).upper()) or labels.get(str(key)[4:].upper() if k.startswith("ble:") else "") or {}
        names = _names_of(obj, label.get("label") if isinstance(label, dict) else "")
        app = None
        if obj.get("findmy"):
            way = "findmy"
        elif k.startswith("ibeacon:"):
            uuid = k.split(":")[1].replace("-", "") if k.count(":") >= 3 else ""
            hits = [a for a in apps if len(uuid) == 32 and any(uuid in s for s in a.sent)]
            app = hits[0] if len(hits) == 1 else None
            way = "app" if hits else "beacon"
        elif k.startswith("ble:"):
            way = _address_way(obj, str(key)[4:].upper())
        elif obj.get("kind") == "entity" or k.startswith("entity:"):
            way = "entity"
        else:
            continue
        own = own_kind(obj, names)
        if own == "unknown" and way not in ("app", "entity") and not any(_owners(n) & known_owners for n in names):
            continue          # no kind of its own, and no name an app's or a key's could be: no phone
        if app is None:
            app = _app_named(apps, names, own)
        same = key_for(names, app) if way in ("entity", "addr", "addr_fixed") else None
        if way == "entity":
            # Another integration following a phone by its key is a key way, and the key's phone where it is known:
            # one tied to the key by name or app; one on (or reached through) a Private BLE Device's device; or an
            # Apple device placed by an integration that hears Bluetooth, which can follow one only by its key.
            keyed_e, entries = _keyed_entity(reg, obj, devices, pbd_entries) if reg is not None else (False, set())
            same = same or next((by_pbd_entry[e] for e in sorted(entries) if e in by_pbd_entry), None)
            plain = object_kind(obj, names, app.kind if app else None)
            if same is not None or keyed_e or (_platform(reg, obj) in _BT_ROOM_PLATFORMS and plain in _APPLE_KINDS):
                add(key, same.kind if same else (object_kind(obj, names, app.kind if app else None, keyed=True)
                                                 if keyed_e else plain),
                    _integration_way(reg, obj), same.app if same else app, obj, names,
                    person=same.person if same else None)
                continue
        # The app's own beacon is the app's phone (its UUID says so); anything else keeps a clear kind of its own.
        kind = app.kind if way == "app" and app else object_kind(obj, names, app.kind if app else None)
        if kind == "unknown" and way != "app":
            continue          # nothing says it is a phone: a tag, a beacon, a light
        if way == "addr_fixed" and kind in ("iphone", "ipad", "apple_watch"):
            known.misnamed += 1               # they only ever send rotating addresses: not that device
            continue
        if same is not None:
            known.superseded += 1             # an address for a phone with a key now: a leftover
            continue
        add(key, kind, way, app, obj, names, root=str(key)[4:].upper() if way == "addr" else "")

    # 3. The Companion app's devices, and those PadSpan does not hear.
    unknown_whose = [t for t in known.tracks.values() if t.app is None]
    carries = {id(t.person) for t in known.tracks.values() if t.person is not None}
    for a in apps:
        mine = [t.dev for t in known.tracks.values() if t.app is a]
        known.apps.append((a, mine))
        if mine:
            continue
        person = _person_of(people, a, {}, [])
        # A followed thing tied to no app device that may be this phone: no row of its own, never counted twice.
        if any(kinds_agree(t.kind, a.kind) and ((person is not None and t.person is person)
                                                or any(_shares_owner(a.name, n) for n in t.names))
               for t in unknown_whose):
            continue
        way = "person" if person is not None and id(person) in carries else "gps" if a.trackers else "none"
        known.others[f"{a.kind}/{way}"] = known.others.get(f"{a.kind}/{way}", 0) + 1
    return known


def _shares_owner(a: Any, b: Any) -> bool:
    """Do two names share a word that says whose (for doubt, not for a tie)?"""
    return any(len(w) >= 3 for w in _owners(str(a or "")) & _owners(str(b or "")))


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


class Window:
    """What the report counts between two sends. Numbers and short local ids
    only, so it saves in the report's counters file and adds up again after a
    restart. A device's polls wait in `pending` until it is first heard in the
    window; one never heard is reported apart, as silent devices and their
    hours, beside the shares of those heard."""

    def __init__(self) -> None:
        self.secs = 0.0
        self.rows: dict[str, list[float]] = {}                  # "kind/way/gate" -> counts, devices heard
        self.pending: dict[str, dict[str, list[float]]] = {}    # device id -> {row: counts}, until heard
        self.heard: dict[str, set[str]] = {}                    # row -> device ids heard in it
        self.addr: dict[str, list[int]] = {}                    # "kind/gate" -> carried, bridged, lost
        self.spans: dict[str, dict[str, int]] = {}              # "kind/gate" -> {span bucket: n}

    def cell(self, row: str, dev: str, heard: bool) -> list[float]:
        """The counts one poll of `dev` adds to: the row's once it has been heard
        in the window (its waiting polls moved in then), else its pending ones."""
        seen = self.heard.setdefault(row, set())
        if heard and dev not in seen:
            seen.add(dev)
            waiting = self.pending.get(dev, {}).pop(row, None)
            if dev in self.pending and not self.pending[dev]:
                del self.pending[dev]
            mine = self.rows.setdefault(row, [0.0] * _ROW_LEN)
            for i, v in enumerate(waiting or ()):
                mine[i] += v
        if dev in seen:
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
        """A send that failed, or the last run's: its window goes under this one."""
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
        # Heard in either window: whatever waits for it, in both, counts now.
        for dev in list(self.pending):
            for k in list(self.pending[dev]):
                if dev in self.heard.get(k, ()):
                    mine = self.rows.setdefault(k, [0.0] * _ROW_LEN)
                    for i, v in enumerate(self.pending[dev].pop(k)):
                        mine[i] += v
            if not self.pending[dev]:
                del self.pending[dev]
        for k, c in other.addr.items():
            mine_a = self.addr.setdefault(k, [0, 0, 0])
            for i, v in enumerate(c):
                mine_a[i] += v
        for k, b in other.spans.items():
            mine_b = self.spans.setdefault(k, {})
            for word, n in b.items():
                mine_b[word] = mine_b.get(word, 0) + n

    def to_state(self) -> dict[str, Any]:
        return {"secs": round(self.secs, 1),
                "rows": {k: [round(v, 1) for v in c] for k, c in self.rows.items()},
                "pending": {d: {k: [round(v, 1) for v in c] for k, c in p.items()} for d, p in self.pending.items()},
                "heard": {k: sorted(ids) for k, ids in self.heard.items()},
                "addr": {k: list(c) for k, c in self.addr.items()},
                "spans": {k: dict(b) for k, b in self.spans.items()}}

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
            if isinstance(d, str) and re.fullmatch(r"[0-9a-f]{12}", d):
                w.pending[d] = {str(k): ([float(v) for v in c] if isinstance(c, list) else c)
                                for k, c in _dict(p).items() if _row_key_ok(k)}
        for k, ids in _dict(raw.get("heard")).items():
            if _row_key_ok(k) and isinstance(ids, list):
                w.heard[str(k)] = {i for i in ids if isinstance(i, str) and re.fullmatch(r"[0-9a-f]{12}", i)}
        for k, c in _dict(raw.get("addr")).items():
            if _kind_gate_ok(k) and isinstance(c, list) and len(c) == 3 and all(
                    isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in c):
                w.addr[str(k)] = list(c)
        for k, b in _dict(raw.get("spans")).items():
            if _kind_gate_ok(k):
                w.spans[str(k)] = {word: n for word, n in _dict(b).items()
                                   if word in SPAN_BUCKETS and isinstance(n, int) and not isinstance(n, bool) and n > 0}
        try:
            if not w.valid():
                raise ValueError("impossible counts")
        except (TypeError, ValueError):
            _quiet_error("phone_report:restore")
            return cls()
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
    """The window so far, and a new one (a send). The caller holds what it took:
    two sends at once each hold their own, and give_back_window puts back only
    a send's that failed."""
    w = window(hass)
    hass.data[DOMAIN][_DATA_WINDOW] = Window()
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

_LEFT_KEPT = 16     # addresses a device has left that are remembered, the newest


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
        is last heard): its silence counts as a key's does. A device whose
        object is missing now keeps the kind it had."""
        from .presence_rules import away_timeout_s  # noqa: PLC0415
        new = classify(hass, result, is_identified)
        old = self.known.tracks if self.known is not None and self.window is w else {}
        for key, t in old.items():
            if key not in new.tracks:
                new.tracks[key] = t
            elif key not in result and new.tracks[key].kind != t.kind:
                new.tracks[key] = Track(key, t.kind, new.tracks[key].way, new.tracks[key].app, new.tracks[key].person,
                                        new.tracks[key].names, new.tracks[key].root, new.tracks[key].entity,
                                        new.tracks[key].entry)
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
        fresh = _num(age) and age <= FRESH_S
        placed = self.placed(obj)
        entity = t.entity                             # another integration's tracker: its room is its reading,
        heard = placed if entity else fresh           # and it has no age, there or not
        c = w.cell(t.row, t.dev, heard)
        c[_POLLS] += 1
        c[_SECS] += dt
        if not entity and (obj is None or _num(age)):
            c[_AGED] += 1
            c[_FRESH] += fresh
        c[_PLACED] += placed
        if not fresh and alt is not None and _num(alt.get("age_s")) and alt["age_s"] <= FRESH_S:
            c[_GUESS] += 1                              # only the bridge's guess had it: never heard
        if heard or dev.heard is None:
            dev.heard, dev.gap = now, False
        elif not dev.gap and now - dev.heard > GAP_S:
            dev.gap = True
            c[_GAPS] += 1
        if t.way == "addr":
            self.chain(w, t, obj, alt, dev, wall, links)

    def placed(self, obj: dict[str, Any] | None) -> bool:
        if obj is None:
            return False
        from .presence_rules import _NOT_ROOMS, place_name, placed_in_house  # noqa: PLC0415
        if obj.get("kind") == "entity":
            return not obj.get("missing") and place_name(obj.get("room")) not in _NOT_ROOMS
        return placed_in_house(obj, self.away_s)

    @staticmethod
    def chain(w: Window, t: Track, obj: dict[str, Any] | None, alt: dict[str, Any] | None, dev: _Dev, wall: float,
              links: Any) -> None:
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
        link = (getattr(links, "links", None) or {}).get(t.root) if links is not None else None
        path = (link or {}).get("path") or []
        if path and isinstance(path[-1], dict) and path[-1].get("a"):
            try:
                last = links.last_heard(t.root)
            except Exception:  # noqa: BLE001 — an older LabelLinks: the linked address isn't watched
                _quiet_error("phone_report:last_heard")
                last = None
            if _num(last):
                heard.append((float(last), str(path[-1]["a"]).upper(), "link"))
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
    while the report is off. A few whole numbers per followed phone; who is
    followed, and how, is worked out again every REFRESH_S. Never raises."""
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
            c.count(hass, w, t, result.get(key), result.get(t.root) if t.root else None, dt, now, wall, links)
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
    for a window whose counts can't be (checked_section drops it)."""
    if not w.valid():
        raise ValueError("health.phones: impossible counts in the window")
    known = classify(hass, objects, is_identified)
    c_ = hass.data.get(DOMAIN, {}).get(_DATA)
    if isinstance(c_, _Counter) and c_.known is not None and c_.window is w:
        for key, t in c_.known.tracks.items():      # followed earlier in this window, claimed or not now
            known.tracks.setdefault(key, t)
    heard_any = set().union(*w.heard.values()) if w.heard else set()
    ways: dict[str, dict[str, dict[str, Any]]] = {}
    for t in known.tracks.values():
        ways.setdefault(t.kind, {}).setdefault(t.way, {"n": 0})["n"] += 1
    for k, n in known.others.items():
        kind, _, way = k.partition("/")
        ways.setdefault(kind, {}).setdefault(way, {"n": 0})["n"] += n
    for k, c in w.rows.items():
        kind, way, gate = k.split("/")
        if c[_POLLS]:
            ways.setdefault(kind, {}).setdefault(way, {"n": 0})[gate] = _gate_stats(c, len(w.heard.get(k, ())), way)
    # Counted and never heard in the window: their own figure, beside the shares of those heard.
    for dev, rows in w.pending.items():
        if dev in heard_any:
            continue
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
    app: dict[str, int] = {}
    for a, devs in known.apps:
        app[a.kind] = app.get(a.kind, 0) + 1
        if devs:
            app[f"{a.kind}_bt_set"] = app.get(f"{a.kind}_bt_set", 0) + 1
            if any(d in heard_any for d in devs):
                app[f"{a.kind}_bt_heard"] = app.get(f"{a.kind}_bt_heard", 0) + 1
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
    if known.superseded:
        out["superseded"] = known.superseded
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
    shares 0-100."""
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
        elif k in ("more", "superseded", "misnamed"):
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
                                    hours(n, f".ways.{kind}.{way}.{s}.hours")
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
