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
from day to day. This answers that per house, in words and numbers only.

WHAT IT SENDS (health.phones; only while the report is on)
==========================================================
  hours  how many hours this window counted. The counts are kept in the
         report's counters file (telemetry._persist_counters), so a restart
         leaves a gap of its own length, no more.
  app    the Home Assistant Companion app's devices, by kind, and of each kind
         how many PadSpan follows over Bluetooth (<kind>_bt).
  air    Apple devices heard in the last minute sending Apple's Nearby Info, and
         how many of them are the house's own. Nearby Info is sent by an iPhone,
         an iPad, a Watch and a Mac alike, and nothing else Apple sends names the
         model (device_detail.py: a table that tried called one device an iPad
         all night and an iPhone at 08:09), so this is "an Apple device", never
         "an iPhone". Neighbours' and passers-by's are on the air too.
  ways   {kind: {way: ...}}: every phone, watch or tablet PadSpan knows of, by
         what it is (KINDS) and how it is followed (WAYS). A phone followed two
         ways counts once under each. For a Bluetooth way, how well, over the
         window, from a few whole-number counts each poll:
           n      how many there are now
           hours  device-hours counted
           fresh  % of polls with a reading from the last FRESH_S
           room   % of polls PadSpan placed it in the house
                  (presence_rules.placed_in_house, the engine's own rule)
           gaps   times it went unheard for over GAP_S
           home   how many of them were counted only while their person was
                  home: by the phone's own Home Assistant tracker, else their
                  person's other trackers, never PadSpan's own (which would be
                  the thing measured). Without one, every poll counts.
  addr   phones followed by an address that rotates (no key): how long a
         followed address was heard before it went quiet (the median, in
         SPAN_BUCKETS, and `spans`, how many), and how many changes to a new
         address were carried by PadSpan's name links (`carried`,
         label_follow.py) or by MAC Rotation Bridging while it is on
         (`bridged`, snapshot_builder.py), and how many by nothing (`lost`).
         The guessing merges never carry a followed device (merge_guard.py), so
         those two are the only ways one moves. The address way's own fresh and
         room count the bridged object as the phone too: that is what the map
         shows.
  more   rows left out when there were more than ROWS_MAX.

THE KIND comes from the Companion app's model ("iPhone16,2"; apple_models.py),
else what the broadcast says it is (device_detail.what_it_is: Microsoft's
"iPhone", "iPad" or "Android device"), else words in its name or label
("iPhone", "iPad", "Apple Watch", "Pixel", "Galaxy" ...), else Nearby Info's
"Apple device" (other_apple). Names and models are read in Home Assistant only
to pick the word; they never leave it. A plain address, beacon or tracker
entity whose kind can't be told is not taken for a phone at all.

THE WAY: key_<source> (an IRK, its source as PrivateBLEResolver labels it), app
(the Companion app's BLE Transmitter iBeacon; Android's, as far as anyone
knows, which is the point of counting it), beacon (another iBeacon from a
phone), addr / addr_fixed (an address followed or named by hand, rotating or
fixed), findmy (Find My, followed across its address changes), entity (another
integration's room tracker: Bermuda, ESPresense), person (a Companion app phone
PadSpan does not hear, whose person carries something PadSpan follows), gps (a
Companion app phone with only its own tracker, GPS and zones), none (a
Companion app phone with no tracker at all).

Never a name, an address, a key, a person, a room or a model string. check()
refuses any key or word not on these lists, and any number that is not a count.
"""

from __future__ import annotations

import math
import re
import time
from datetime import datetime
from typing import Any, Callable

from .const import DATA_OBJECT_HISTORY, DATA_OBJECTS, DATA_SETTINGS, DOMAIN
from .private_ble_resolver import PrivateBLEResolver
from .quiet_errors import COUNTS as _QUIET_COUNTS, note as _quiet_error

KINDS: tuple[str, ...] = ("iphone", "ipad", "apple_watch", "other_apple", "android", "unknown")
KEY_WAYS: tuple[str, ...] = tuple(f"key_{s}" for s in PrivateBLEResolver.IDENTITY_SOURCES)
BT_WAYS: tuple[str, ...] = (*KEY_WAYS, "app", "beacon", "addr", "addr_fixed", "findmy", "entity")
OTHER_WAYS: tuple[str, ...] = ("person", "gps", "none")
WAYS: tuple[str, ...] = (*BT_WAYS, *OTHER_WAYS)
ROW_STATS: tuple[str, ...] = ("n", "hours", "fresh", "room", "gaps", "home")
SPAN_BUCKETS: tuple[str, ...] = ("lt5m", "5_15m", "15_30m", "30_60m", "1_4h", "4h_up")
_SPAN_EDGES_MIN = (5, 15, 30, 60, 240)

FRESH_S = 60.0       # a reading this young is a fresh one
GAP_S = 600.0        # unheard this long is a gap
REFRESH_S = 300.0    # who is followed, and how, worked out again this often
MAX_DT_S = 60.0      # a poll counts for this much of the clock at most: a stall or a restart is not counted time
ROWS_MAX = 12        # rows a report carries at most, the most devices first
SPANS_KEPT = 64      # spans a window keeps (the newest)

_DATA = "_phone_report"
_DATA_WINDOW = "_phone_report_window"
_DATA_TAKEN = "_phone_report_taken"

# One row's counts: polls, polls whose age is known, fresh ones, placed ones, gaps, seconds.
_POLLS, _AGED, _FRESH, _PLACED, _GAPS, _SECS = range(6)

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


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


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


def object_kind(obj: dict[str, Any], names: list[str], app_k: str | None = None, keyed: bool = False) -> str:
    """The kind of something PadSpan follows: its Companion app device's, else
    what its broadcast says, else its name's words, else Nearby Info's Apple."""
    if app_k:
        return app_k
    what = _what(obj)
    if what in ("iPhone", "iPad", "Android device"):
        return {"iPhone": "iphone", "iPad": "ipad", "Android device": "android"}[what]
    for n in names:
        k = kind_from_words(n, keyed)
        if k:
            return k
    if what == "Apple device":
        return "other_apple"
    return "unknown"


def _names_of(obj: dict[str, Any], *more: Any) -> list[str]:
    out = [str(obj.get(k) or "") for k in ("user_label", "private_ble_name", "best_name", "ble_name", "name")]
    return [n for n in [*(str(m or "") for m in more), *out] if n]


# ── who is whose ────────────────────────────────────────────────────────────

class _App:
    """One Companion app device: its kind, its own device trackers, the text its
    BLE Transmitter sensors send (to match an iBeacon key) and its name."""
    __slots__ = ("device_id", "kind", "trackers", "sent", "name")

    def __init__(self, device_id: str, kind: str, name: str) -> None:
        self.device_id, self.kind, self.name = device_id, kind, name
        self.trackers: list[str] = []
        self.sent: list[str] = []


def _apps(hass: Any) -> list[_App]:
    from homeassistant.helpers import device_registry as dr, entity_registry as er  # noqa: PLC0415
    from .util import ha_device_config_entries, ha_devices  # noqa: PLC0415
    entries = {e.entry_id: (getattr(e, "data", None) or {}) for e in hass.config_entries.async_entries("mobile_app")}
    if not entries:
        return []
    apps: dict[str, _App] = {}
    for dev in ha_devices(dr.async_get(hass)):
        mine = [entries[e] for e in ha_device_config_entries(dev) if e in entries]
        if not mine:
            continue
        data = mine[0]
        apps[dev.id] = _App(dev.id, app_kind(getattr(dev, "model", None) or data.get("model"),
                                             getattr(dev, "manufacturer", None) or data.get("manufacturer"),
                                             data.get("os_name")),
                            str(getattr(dev, "name_by_user", None) or getattr(dev, "name", None)
                                or data.get("device_name") or ""))
    for e in er.async_get(hass).entities.values():
        app = apps.get(getattr(e, "device_id", None) or "")
        if app is None or getattr(e, "platform", None) != "mobile_app":
            continue
        eid = str(e.entity_id)
        if eid.startswith("device_tracker.") and getattr(e, "disabled_by", None) is None:
            app.trackers.append(eid)
        elif eid.startswith("sensor.") and "ble_transmitter" in eid:
            s = hass.states.get(eid)
            if s is not None:
                app.sent.append(" ".join([str(s.state)] + [str(v) for v in (s.attributes or {}).values()])
                                .lower().replace("-", ""))
    return list(apps.values())


def _app_named(apps: list[_App], name: Any) -> _App | None:
    """The one Companion app device whose name holds this name or is held by it
    (the rule ws_companion's key match has always had); None for none or two."""
    n = str(name or "").strip().lower()
    if len(n) < 3:
        return None
    hits = [a for a in apps if a.name and (a.name.lower() in n or n in a.name.lower())]
    return hits[0] if len(hits) == 1 else None


class _Person:
    __slots__ = ("trackers", "all_trackers", "names")

    def __init__(self, trackers: list[str], all_trackers: set[str], names: set[str]) -> None:
        self.trackers, self.all_trackers, self.names = trackers, all_trackers, names


def _people(hass: Any) -> list[_Person]:
    """Each person, with their trackers other than PadSpan's own."""
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
    from .presence_rules import person_identity  # noqa: PLC0415
    reg = er.async_get(hass)
    out = []
    for st in sorted(hass.states.async_all("person"), key=lambda s: s.entity_id):
        trackers, names = person_identity(hass, st)
        theirs = sorted(t for t in trackers
                        if getattr(reg.async_get(t), "platform", None) != DOMAIN)
        out.append(_Person(theirs, set(trackers), names))
    return out


def _person_of(people: list[_Person], app: _App | None, obj: dict[str, Any], names: list[str]) -> _Person | None:
    from .presence_rules import device_is_theirs  # noqa: PLC0415
    if app is not None:
        for p in people:
            if set(app.trackers) & p.all_trackers:
                return p
    shown = {"user_label": names[0] if names else "", "linked_entities": obj.get("linked_entities"),
             "entity_id": obj.get("entity_id")}
    hits = [p for p in people if device_is_theirs(shown, p.all_trackers, p.names)]
    return hits[0] if len(hits) == 1 else None


# ── who is followed, and how ────────────────────────────────────────────────

class Track:
    """One followed device: its result key, kind, way, the trackers that say
    whether its person is home, and the address a rotating one is followed by."""
    __slots__ = ("key", "kind", "way", "trackers", "root", "app", "person")

    def __init__(self, key: str, kind: str, way: str, trackers: list[str], root: str = "",
                 app: _App | None = None, person: _Person | None = None) -> None:
        self.key, self.kind, self.way, self.trackers, self.root = key, kind, way, trackers, root
        self.app, self.person = app, person


class Known:
    """Everything classify() worked out: the Bluetooth ways (by result key), the
    Companion app devices PadSpan does not hear ("kind/way" -> n), the app's
    devices by kind, and the zones that are not home (for the trackers)."""

    def __init__(self) -> None:
        self.tracks: dict[str, Track] = {}
        self.others: dict[str, int] = {}
        self.app: dict[str, int] = {}
        self.away_zones: set[str] = set()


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


def _away_zones(hass: Any) -> set[str]:
    out = set()
    for z in hass.states.async_all("zone"):
        eid = str(getattr(z, "entity_id", "") or "")
        if eid == "zone.home":
            continue
        name = (getattr(z, "attributes", None) or {}).get("friendly_name") or eid.split(".", 1)[-1]
        out.add(str(name).strip().lower())
    return out


def classify(hass: Any, objects: Any, is_identified: Callable[[str], bool] | None = None) -> Known:
    """Who is followed and how, from the stores and this poll's objects. Every
    key the resolver holds counts, heard or not (a key that never matches is the
    failure worth seeing); so does every followed or labelled key, and every
    object the engine treats as someone's. Only a phone, watch or tablet is kept."""
    objects = objects if isinstance(objects, dict) else {}
    dom = hass.data.get(DOMAIN, {})
    settings = getattr(dom.get(DATA_SETTINGS), "data", None) or {}
    known = Known()
    try:
        apps = _apps(hass)
    except Exception:  # noqa: BLE001 — no registry yet: no app devices
        _quiet_error("phone_report:apps")
        apps = []
    try:
        people = _people(hass)
    except Exception:  # noqa: BLE001 — no persons read: nobody is gated by home
        _quiet_error("phone_report:people")
        people = []
    try:
        known.away_zones = _away_zones(hass)
    except Exception:  # noqa: BLE001
        _quiet_error("phone_report:zones")
    by_upper = {str(k).upper(): k for k in objects}
    history = dom.get(DATA_OBJECT_HISTORY) if isinstance(dom.get(DATA_OBJECT_HISTORY), dict) else {}
    ties = {"irk:" + str(r.get("irk_hex") or "").lower(): str(r.get("device_id"))
            for r in settings.get("irk_devices") or () if isinstance(r, dict) and r.get("device_id")}
    by_id = {a.device_id: a for a in apps}

    def add(key: str, kind: str, way: str, app: _App | None, obj: dict[str, Any], names: list[str],
            root: str = "") -> None:
        person = _person_of(people, app, obj, names)
        trackers = list(dict.fromkeys([*(app.trackers if app else ()), *(person.trackers if person else ())]))
        known.tracks[key] = Track(key, kind, way, trackers, root, app, person)

    labels: dict[str, Any] = {}
    try:
        store = dom.get(DATA_OBJECTS)
        labels = store.all() if store is not None else {}
    except Exception:  # noqa: BLE001
        _quiet_error("phone_report:labels")
    labels = labels if isinstance(labels, dict) else {}

    # 1. Every key the resolver holds.
    try:
        from .private_ble_resolver import _resolvers  # noqa: PLC0415
        res = _resolvers.get(id(hass))
        for cid, src, name in (res.identities() if res is not None else ()):
            if not cid:
                continue
            key = by_upper.get(cid.upper(), cid)
            obj = objects.get(key) if isinstance(objects.get(key), dict) else {}
            app = by_id.get(ties.get(cid, "")) or _app_named(apps, name)
            label = labels.get(cid.upper()) if isinstance(labels.get(cid.upper()), dict) else {}
            names = _names_of(obj, label.get("label"), name)
            add(key, object_kind(obj, names, app.kind if app else None, keyed=True), f"key_{src}", app, obj, names)
    except Exception:  # noqa: BLE001 — keys not read: none counted
        _quiet_error("phone_report:keys")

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
            from .device_detail import address_kind  # noqa: PLC0415
            way = "addr_fixed" if address_kind({**obj, "address": str(key)[4:]}) == "fixed" else "addr"
        elif obj.get("kind") == "entity" or k.startswith("entity:"):
            way = "entity"
        else:
            continue
        if app is None:
            app = next((a for a in (_app_named(apps, n) for n in names) if a), None)
        kind = object_kind(obj, names, app.kind if app else None)
        if kind == "unknown" and way != "app":
            continue          # nothing says it is a phone: a tag, a beacon, a light
        add(key, kind, way, app, obj, names, root=str(key)[4:].upper() if way == "addr" else "")

    # 3. The Companion app's devices PadSpan does not hear.
    heard = {id(t.app) for t in known.tracks.values() if t.app is not None}
    carries = {id(t.person) for t in known.tracks.values() if t.person is not None}
    for a in apps:
        known.app[a.kind] = known.app.get(a.kind, 0) + 1
        if id(a) in heard:
            known.app[f"{a.kind}_bt"] = known.app.get(f"{a.kind}_bt", 0) + 1
            continue
        person = _person_of(people, a, {}, [])
        way = "person" if person is not None and id(person) in carries else "gps" if a.trackers else "none"
        known.others[f"{a.kind}/{way}"] = known.others.get(f"{a.kind}/{way}", 0) + 1
    return known


# ── the window ──────────────────────────────────────────────────────────────

class Window:
    """What the report counts between two sends. Numbers only, so it saves in
    the report's counters file and adds up again after a restart."""

    def __init__(self) -> None:
        self.secs = 0.0
        self.rows: dict[str, list[float]] = {}     # "kind/way" -> polls, aged, fresh, placed, gaps, seconds
        self.spans: list[float] = []               # minutes a followed address was heard before it went quiet
        self.carried = 0                           # address changes a name link carried (label_follow.py)
        self.bridged = 0                           # ... MAC Rotation Bridging carried (snapshot_builder.py)
        self.lost = 0                              # ... nothing carried

    def row(self, kind: str, way: str) -> list[float]:
        return self.rows.setdefault(f"{kind}/{way}", [0, 0, 0, 0, 0, 0.0])

    def add_span(self, seconds: float) -> None:
        self.spans = (self.spans + [max(0.0, seconds) / 60.0])[-SPANS_KEPT:]

    def empty(self) -> bool:
        return not (self.secs or self.rows or self.spans or self.carried or self.bridged or self.lost)

    def merge(self, other: "Window") -> None:
        """A send that failed: its window goes back under this one."""
        self.secs += other.secs
        for k, c in other.rows.items():
            mine = self.rows.setdefault(k, [0, 0, 0, 0, 0, 0.0])
            for i, v in enumerate(c):
                mine[i] += v
        self.spans = (other.spans + self.spans)[-SPANS_KEPT:]
        self.carried += other.carried
        self.bridged += other.bridged
        self.lost += other.lost

    def to_state(self) -> dict[str, Any]:
        return {"secs": round(self.secs, 1), "rows": {k: [round(v, 1) for v in c] for k, c in self.rows.items()},
                "spans": [round(s, 1) for s in self.spans], "carried": self.carried, "bridged": self.bridged,
                "lost": self.lost}

    @classmethod
    def from_state(cls, raw: Any) -> "Window":
        """What the last run saved, kinds and ways on the lists only, counts only."""
        w = cls()
        if not isinstance(raw, dict):
            return w
        if _num(raw.get("secs")) and raw["secs"] >= 0:
            w.secs = float(raw["secs"])
        for k, c in (raw.get("rows") if isinstance(raw.get("rows"), dict) else {}).items():
            kind, _, way = str(k).partition("/")
            if kind in KINDS and way in BT_WAYS and isinstance(c, list) and len(c) == 6 \
                    and all(_num(v) and v >= 0 for v in c):
                w.rows[f"{kind}/{way}"] = [float(v) for v in c]
        spans = raw.get("spans")
        w.spans = [float(s) for s in (spans if isinstance(spans, list) else []) if _num(s) and s >= 0][-SPANS_KEPT:]
        for k in ("carried", "bridged", "lost"):
            v = raw.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                setattr(w, k, v)
        return w


def window(hass: Any) -> Window:
    dom = hass.data.setdefault(DOMAIN, {})
    w = dom.get(_DATA_WINDOW)
    if not isinstance(w, Window):
        w = dom[_DATA_WINDOW] = Window()
    return w


def take_window(hass: Any) -> Window:
    """The window so far, and a new one (a send). Kept aside until the send is
    accepted (give_back_window puts it back if not)."""
    w = window(hass)
    dom = hass.data[DOMAIN]
    dom[_DATA_WINDOW] = Window()
    dom[_DATA_TAKEN] = w
    return w


def give_back_window(hass: Any) -> None:
    w = hass.data.setdefault(DOMAIN, {}).pop(_DATA_TAKEN, None)
    if isinstance(w, Window):
        window(hass).merge(w)


def reset_window(hass: Any) -> None:
    """Opt-in: nothing counted before the person said yes goes."""
    dom = hass.data.setdefault(DOMAIN, {})
    dom[_DATA_WINDOW] = Window()
    dom.pop(_DATA_TAKEN, None)
    t = dom.get(_DATA)
    if isinstance(t, _Counter):
        t.devs.clear()
        t.last = None


def saved(hass: Any) -> dict[str, Any] | None:
    """The window as the counters file keeps it, or None when there is nothing."""
    w = hass.data.get(DOMAIN, {}).get(_DATA_WINDOW)
    return w.to_state() if isinstance(w, Window) and not w.empty() else None


def restore(hass: Any, raw: Any) -> None:
    """At start: the last run's window under this one."""
    try:
        window(hass).merge(Window.from_state(raw))
    except Exception:  # noqa: BLE001 — a bad file starts the window empty
        _quiet_error("phone_report:restore")


# ── each poll ───────────────────────────────────────────────────────────────

class _Dev:
    """One followed device's clocks, in memory only. For a phone followed by an
    address: the address it is on now, the ones it has been on, and when the one
    it is on was first and last heard."""
    __slots__ = ("heard", "gap", "away", "addr", "seen", "addr_start", "addr_last", "chain_gap")

    def __init__(self) -> None:
        self.heard: float | None = None
        self.gap = False
        self.away = False
        self.addr: str | None = None
        self.seen: list[str] = []
        self.addr_start: float | None = None
        self.addr_last: float | None = None
        self.chain_gap = False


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
        self.away_s = 300.0
        self.last: float | None = None
        self.devs: dict[str, _Dev] = {}

    def home(self, hass: Any, trackers: list[str], away_zones: set[str]) -> bool | None:
        """True when a tracker says home; False when one says away (not_home, or
        a zone that is not home) and none says home; None when none can say."""
        if not trackers:
            return None
        away = False
        for t in trackers:
            s = getattr(hass.states.get(t), "state", None)
            if s == "home":
                return True
            if isinstance(s, str) and (s == "not_home" or s.strip().lower() in away_zones):
                away = True
        return False if away else None

    def count(self, hass: Any, w: Window, t: Track, obj: Any, alt: Any, dt: float, now: float, wall: float,
              links: Any) -> None:
        """One poll of one device. `alt`: for a phone followed by an address, the
        object MAC Rotation Bridging carries it on (keyed by that address), if any."""
        dev = self.devs.get(t.key)
        if dev is None:
            dev = self.devs[t.key] = _Dev()
        home = self.home(hass, t.trackers, self.known.away_zones if self.known else set())
        if home is False:
            # Away: nothing counted, and an address heard before is no longer watched.
            dev.away = True
            dev.addr_start = dev.addr_last = None
            dev.chain_gap = True
            return
        if dev.away:
            dev.away, dev.heard, dev.gap = False, now, False      # back: the clock starts again
        row = w.row(t.kind, t.way)
        row[_POLLS] += 1
        row[_SECS] += dt
        obj = obj if isinstance(obj, dict) else None
        alt = alt if isinstance(alt, dict) and alt.get("bridge_match") else None
        ages = [float(o["age_s"]) for o in (obj, alt) if o is not None and _num(o.get("age_s"))]
        fresh = any(a <= FRESH_S for a in ages)
        placed = self.placed(obj) or self.placed(alt)
        if t.way == "entity":
            heard = placed               # another integration's tracker: its room is its reading
        else:
            heard = fresh
            if ages or (obj is None and alt is None):
                row[_AGED] += 1
                row[_FRESH] += fresh
        row[_PLACED] += placed
        if heard or dev.heard is None:
            dev.heard, dev.gap = now, False
        elif not dev.gap and now - dev.heard > GAP_S:
            dev.gap = True
            row[_GAPS] += 1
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
        Rotation Bridging did: whichever was heard last), how long each was
        heard, and each change to a new one, carried by which, or lost. Only what
        was seen: an address that went quiet while its person was out, or before
        this run, is not counted, nor a change it came back on."""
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
        best = max(heard) if heard else None
        if best is not None and wall - best[0] <= FRESH_S:
            ts, addr, by = best
            if dev.addr is None or dev.chain_gap:
                # The first address this run (heard since it was first seen), or heard again after a gap.
                first = _first_seen(obj) if addr == t.root and dev.addr is None else None
                dev.addr_start = first if first is not None and first <= ts else ts
            elif addr != dev.addr and addr not in dev.seen:
                if by == "link":
                    w.carried += 1
                elif by == "bridge":
                    w.bridged += 1
                if dev.addr_start is not None and dev.addr_last is not None:
                    w.add_span(dev.addr_last - dev.addr_start)
                dev.addr_start = ts
            if addr not in dev.seen:
                dev.seen = (dev.seen + [addr])[-SPANS_KEPT:]
            dev.addr, dev.addr_last, dev.chain_gap = addr, ts, False
        elif dev.addr_last is not None and not dev.chain_gap and wall - dev.addr_last > GAP_S:
            dev.chain_gap = True
            w.lost += 1
            w.add_span(dev.addr_last - (dev.addr_start if dev.addr_start is not None else dev.addr_last))
            dev.addr_start = dev.addr_last = None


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
        if c.known is None or now - c.refreshed >= REFRESH_S or now < c.refreshed:
            from .presence_rules import away_timeout_s  # noqa: PLC0415
            c.known = classify(hass, result, is_identified)
            c.refreshed = now
            c.away_s = away_timeout_s(hass)
            c.devs = {k: d for k, d in c.devs.items() if k in c.known.tracks}
            if c.last is not None:
                _persist_counters(hass)       # within two minutes, with the usage counters
        dt = 0.0 if c.last is None else max(0.0, min(MAX_DT_S, now - c.last))
        c.last = now
        w = window(hass)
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


def section(hass: Any, w: Window, objects: Any, advertisements: Any = None,
            is_identified: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """health.phones. An empty one is "counted, none here"."""
    known = classify(hass, objects, is_identified)
    rows: dict[str, dict[str, int]] = {}
    for t in known.tracks.values():
        r = rows.setdefault(f"{t.kind}/{t.way}", {"n": 0})
        r["n"] += 1
        if t.trackers:
            r["home"] = r.get("home", 0) + 1
    for k, n in known.others.items():
        rows.setdefault(k, {"n": 0})["n"] += n
    for k, c in w.rows.items():
        r = rows.setdefault(k, {"n": 0})
        if c[_POLLS]:
            r["hours"] = int(round(c[_SECS] / 3600.0))
            if c[_AGED]:
                r["fresh"] = _pct5(c[_FRESH], c[_AGED])
            r["room"] = _pct5(c[_PLACED], c[_POLLS])
            r["gaps"] = int(c[_GAPS])
    order = sorted(rows, key=lambda k: (-rows[k]["n"], -rows[k].get("hours", 0), k))
    out: dict[str, Any] = {}
    if w.secs:
        out["hours"] = int(round(w.secs / 3600.0))
    if known.app:
        out["app"] = dict(sorted(known.app.items()))
    try:
        found = air(advertisements)
        if found:
            out["air"] = found
    except Exception:  # noqa: BLE001 — the rest goes without it
        _quiet_error("phone_report:air")
    ways: dict[str, dict[str, dict[str, int]]] = {}
    for k in order[:ROWS_MAX]:
        kind, _, way = k.partition("/")
        ways.setdefault(kind, {})[way] = {s: rows[k][s] for s in ROW_STATS if s in rows[k]}
    if ways:
        out["ways"] = ways
    if len(order) > ROWS_MAX:
        out["more"] = len(order) - ROWS_MAX
    if w.spans or w.carried or w.bridged or w.lost:
        addr: dict[str, Any] = {"spans": len(w.spans), "carried": w.carried, "bridged": w.bridged, "lost": w.lost}
        if w.spans:
            s = sorted(w.spans)
            mid = len(s) // 2
            addr["span"] = span_bucket(s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2.0)
        out["addr"] = addr
    return out


def check(phones: Any) -> None:
    """Refuse anything in health.phones that is not on the lists: keys, kinds,
    ways and span words from this module, every number a count, shares 0-100."""
    def count(v: Any, path: str, top: int | None = None) -> None:
        if isinstance(v, bool) or not isinstance(v, int) or v < 0 or (top is not None and v > top):
            raise ValueError(f"not a count in health.phones{path}")

    if not isinstance(phones, dict):
        raise ValueError("health.phones is not a dict")
    for k, v in phones.items():
        if k in ("hours", "more"):
            count(v, f".{k}")
        elif k == "app":
            if not isinstance(v, dict) or not all(
                    kk in KINDS or (kk.endswith("_bt") and kk[:-3] in KINDS) for kk in v):
                raise ValueError("health.phones.app not in the vocabulary")
            for kk, n in v.items():
                count(n, f".app.{kk}")
        elif k == "air":
            if not isinstance(v, dict) or not set(v) <= {"apple", "own"}:
                raise ValueError("health.phones.air not in the vocabulary")
            for kk, n in v.items():
                count(n, f".air.{kk}")
        elif k == "ways":
            if not isinstance(v, dict):
                raise ValueError("health.phones.ways is not a dict")
            for kind, by_way in v.items():
                if kind not in KINDS or not isinstance(by_way, dict):
                    raise ValueError("health.phones.ways not in the vocabulary")
                for way, stats in by_way.items():
                    if way not in WAYS or not isinstance(stats, dict) or not set(stats) <= set(ROW_STATS):
                        raise ValueError("health.phones.ways not in the vocabulary")
                    for s, n in stats.items():
                        count(n, f".ways.{kind}.{way}.{s}", 100 if s in ("fresh", "room") else None)
        elif k == "addr":
            if not isinstance(v, dict) or not set(v) <= {"spans", "span", "carried", "bridged", "lost"}:
                raise ValueError("health.phones.addr not in the vocabulary")
            for kk, n in v.items():
                if kk == "span":
                    if n not in SPAN_BUCKETS:
                        raise ValueError("health.phones.addr.span not in the vocabulary")
                else:
                    count(n, f".addr.{kk}")
        else:
            raise ValueError(f"unexpected key in health.phones: {str(k)[:32]}")
