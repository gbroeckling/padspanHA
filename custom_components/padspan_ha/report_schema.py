# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
# See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
"""What the opt-in usage report may carry: one declaration, one check.

Every key the report can hold, at every level, is declared here with the kind
of value it may hold: a count, a number, a yes/no, one word of a closed list,
a fixed shape (a version, the day), or a map or list of those. `prune` walks a
report against the declaration and leaves out anything not declared or not of
its declared kind, the smallest part each time (that value, or that key), and
says which paths it left out; the rest goes. Free text can never pass: no kind
here takes a string that is not on a closed list or of a fixed shape made of
digits, and a value left out is gone, never shortened. `check` is the strict
form (ValueError for the first part that would be left out), for the builders'
`fits` and the tests.

telemetry.make_shareable prunes every report before it is sent and the Preview
a house can see (the owner, 2026-12-28: "Drop that field only: send the rest of
the report, leave out the undeclared field, and note it in Diagnostics");
its search for address and key shapes stays beside it as a second net, which
can only leave out more.

A new field is declared here, with its words taken from the module that makes
them, or it is left out. tests/test_report_schema.py builds full reports and
fails on any path not declared.

The kinds are plain classes (they import only quiet_errors). The declaration's
words live in the modules that own them, so the tree is built on first use
(`declaration()`), after every module is loaded.
"""
from __future__ import annotations

import math
import pkgutil
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from .quiet_errors import note as _quiet_error


# ── the kinds ────────────────────────────────────────────────────────────────

# What prune gives for a part left out.
DROP = object()


class Kind:
    """A kind of value. check() raises ValueError naming the path; prune() gives the value as the declaration takes
    it (DROP for none of it), adding (path, why) to `out` for each part left out."""

    def check(self, v: Any, path: str) -> None:
        raise NotImplementedError

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        try:
            self.check(v, path)
        except ValueError as err:
            out.append((path, str(err)))
            return DROP
        return v

    def fits(self, v: Any) -> bool:
        try:
            self.check(v, "")
        except ValueError:
            return False
        return True

    def child(self, key: Any) -> "Kind | None":
        """The declared kind under `key` (a dict key or a list index), None if nothing is declared there."""
        return None

    def paths(self, prefix: str) -> Iterable[tuple[str, "Kind"]]:
        """(path, kind) for this value and everything declared under it."""
        yield prefix, self

    def describe(self) -> str:
        return type(self).__name__.lower()


def _p(path: str) -> str:
    return path or "the report"


class _Parts(Kind):
    """A kind made of parts: check is prune that leaves nothing out."""

    def check(self, v: Any, path: str) -> None:
        out: list[tuple[str, str]] = []
        self.prune(v, path, out)
        if out:
            raise ValueError(out[0][1])


class _Count(Kind):
    def __init__(self, top: int | None = None, low: int = 0) -> None:
        self.top, self.low = top, low

    def check(self, v: Any, path: str) -> None:
        if isinstance(v, bool) or not isinstance(v, int) or v < self.low or (self.top is not None and v > self.top):
            raise ValueError(f"not a count in {_p(path)}")

    def describe(self) -> str:
        return "count" + (f" {self.low}-{self.top}" if self.top is not None else f" from {self.low}" if self.low else "")


class _Number(Kind):
    def __init__(self, signed: bool = False) -> None:
        self.signed = signed

    def check(self, v: Any, path: str) -> None:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (v < 0 and not self.signed):
            raise ValueError(f"not a number in {_p(path)}" if self.signed else f"not a count in {_p(path)}")

    def describe(self) -> str:
        return "number" if self.signed else "number from 0"


class _Bool(Kind):
    def check(self, v: Any, path: str) -> None:
        if not isinstance(v, bool):
            raise ValueError(f"not a yes/no in {_p(path)}")

    def describe(self) -> str:
        return "yes/no"


class _On(Kind):
    """True only: a switch sent only while it is on."""

    def check(self, v: Any, path: str) -> None:
        if v is not True:
            raise ValueError(f"{_p(path)} is only ever true")

    def describe(self) -> str:
        return "true"


class _Null(Kind):
    def check(self, v: Any, path: str) -> None:
        if v is not None:
            raise ValueError(f"{_p(path)} is always null")

    def describe(self) -> str:
        return "null"


COUNT = _Count()
NUMBER = _Number()              # finite, 0 or more (two significant figures, hours, megabytes)
SIGNED = _Number(signed=True)   # finite, any sign (a Showcase preset's hardness)
BOOL = _Bool()
ON = _On()
NULL = _Null()


def count(top: int | None = None, low: int = 0) -> Kind:
    return _Count(top, low)


class Maybe(_Parts):
    """None, or the kind."""

    def __init__(self, kind: Kind) -> None:
        self.kind = kind

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        return None if v is None else self.kind.prune(v, path, out)

    def child(self, key: Any) -> Kind | None:
        return self.kind.child(key)

    def paths(self, prefix: str) -> Iterable[tuple[str, Kind]]:
        yield prefix, self
        for p, k in self.kind.paths(prefix):
            if p != prefix:
                yield p, k

    def describe(self) -> str:
        return f"{self.kind.describe()} or null"


class Words(Kind):
    """One word of a closed list. `vocab` is the list, or a test that holds a closed list (the usage words: the
    union of every family's frozenset, telemetry.event_allowed)."""

    def __init__(self, vocab: Iterable[str] | Callable[[str], bool], name: str = "") -> None:
        if callable(vocab):
            self._test: Callable[[str], bool] = vocab
            self.words: frozenset[str] | None = None
        else:
            self.words = frozenset(vocab)
            if not all(isinstance(w, str) for w in self.words):
                raise TypeError("a word list holds words")
            self._test = self.words.__contains__
        self.name = name

    def has(self, w: Any) -> bool:
        return isinstance(w, str) and bool(self._test(w))

    def check(self, v: Any, path: str) -> None:
        if not self.has(v):
            raise ValueError(f"{_p(path)} not in the vocabulary")

    def describe(self) -> str:
        if self.words is None:
            return f"one of the {self.name}" if self.name else "a listed word"
        return "one of " + ", ".join(f"`{w}`" for w in sorted(self.words))


class Shape(Kind):
    """A string of one fixed shape made of digits and set marks (the day, a version): never text."""

    def __init__(self, pattern: str, name: str) -> None:
        self.rx, self.name = re.compile(pattern), name

    def check(self, v: Any, path: str) -> None:
        if not isinstance(v, str) or not self.rx.fullmatch(v):
            raise ValueError(f"{_p(path)} is not {self.name}")

    def describe(self) -> str:
        return self.name


def _drop(out: list[tuple[str, str]], path: str, why: str) -> Any:
    out.append((path, why))
    return DROP


class Fields(_Parts):
    """A map with its keys fixed: each key has its own kind, and no other key may be there. A key not declared, or
    whose value is not of its kind, is left out alone; the map itself only when what is left breaks its own rule
    (a key it needs, or empty where it may not be)."""

    def __init__(self, fields: dict[str, Kind], *, required: Iterable[str] = (), nonempty: bool = False) -> None:
        self.fields, self.required, self.nonempty = dict(fields), tuple(required), nonempty

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        if not isinstance(v, dict):
            return _drop(out, path, f"{_p(path)} is not a dict")
        kept: dict[str, Any] = {}
        for k, x in v.items():
            kind = self.fields.get(k) if isinstance(k, str) else None
            sub = f"{path}.{str(k)[:32]}" if path else str(k)[:32]
            if kind is None:
                _drop(out, sub, "unexpected top-level key: " + str(k)[:32] if not path
                      else f"unexpected key in {path}: {str(k)[:32]}")
                continue
            got = kind.prune(x, f"{path}.{k}" if path else k, out)
            if got is not DROP:
                kept[k] = got
        if self.nonempty and not kept:
            return _drop(out, path, f"{_p(path)} is empty")
        for k in self.required:
            if k not in kept:
                return _drop(out, path, f"{_p(path)} has no {k}")
        return kept

    def child(self, key: Any) -> Kind | None:
        return self.fields.get(key) if isinstance(key, str) else None

    def paths(self, prefix: str) -> Iterable[tuple[str, Kind]]:
        yield prefix, self
        for k, kind in self.fields.items():
            yield from kind.paths(f"{prefix}.{k}" if prefix else k)

    def describe(self) -> str:
        return "map"


class Map(_Parts):
    """A map whose keys are words of one closed list, each with a value of one kind."""

    def __init__(self, keys: Words, values: Kind, *, max_len: int | None = None, nonempty: bool = False) -> None:
        self.keys, self.values, self.max_len, self.nonempty = keys, values, max_len, nonempty

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        if not isinstance(v, dict):
            return _drop(out, path, f"{_p(path)} is not a dict")
        if self.max_len is not None and len(v) > self.max_len:
            return _drop(out, path, f"{_p(path)} is too long")
        kept: dict[str, Any] = {}
        for k, x in v.items():
            if not self.keys.has(k):
                _drop(out, f"{path}.{str(k)[:32]}", f"unexpected key in {_p(path)}: {str(k)[:32]}")
                continue
            got = self.values.prune(x, f"{path}.{k}" if path else str(k), out)
            if got is not DROP:
                kept[k] = got
        if self.nonempty and not kept:
            return _drop(out, path, f"{_p(path)} is empty")
        return kept

    def child(self, key: Any) -> Kind | None:
        return self.values if self.keys.has(key) else None

    def paths(self, prefix: str) -> Iterable[tuple[str, Kind]]:
        yield prefix, self
        if self.keys.words is not None:
            for w in sorted(self.keys.words):
                yield from self.values.paths(f"{prefix}.{w}")
        else:
            yield from self.values.paths(f"{prefix}.<{self.keys.name or 'word'}>")

    def describe(self) -> str:
        return "map of " + self.keys.describe()


class ListOf(_Parts):
    """A list of values of one kind."""

    def __init__(self, item: Kind, *, max_len: int | None = None, unique: bool = False, nonempty: bool = False) -> None:
        self.item, self.max_len, self.unique, self.nonempty = item, max_len, unique, nonempty

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        if not isinstance(v, list):
            return _drop(out, path, f"{_p(path)} is not a list")
        if self.max_len is not None and len(v) > self.max_len:
            return _drop(out, path, f"{_p(path)} is too long")
        kept = [got for i, x in enumerate(v) if (got := self.item.prune(x, f"{path}[{i}]", out)) is not DROP]
        if self.nonempty and not kept:
            return _drop(out, path, f"{_p(path)} is empty")
        if self.unique and len({repr(x) for x in kept}) != len(kept):
            return _drop(out, path, f"{_p(path)} repeats a value")
        return kept

    def child(self, key: Any) -> Kind | None:
        return self.item if isinstance(key, int) and not isinstance(key, bool) else None

    def paths(self, prefix: str) -> Iterable[tuple[str, Kind]]:
        yield prefix, self
        for p, k in self.item.paths(prefix + "[]"):
            yield p, k

    def describe(self) -> str:
        return "list"


class Rule(_Parts):
    """A kind, and a rule between its parts (a minute count no longer than its window), read on what the kind kept.
    The rule can only leave out more: the whole value, when it is broken."""

    def __init__(self, kind: Kind, test: Callable[[Any], Any], why: str) -> None:
        self.kind, self.test, self.why = kind, test, why

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        got = self.kind.prune(v, path, out)
        if got is DROP:
            return DROP
        try:
            ok = self.test(got)
        except ValueError as err:
            return _drop(out, path, str(err))
        except Exception:  # noqa: BLE001 — a rule that can't say: left out, never a failed send
            _quiet_error("report_schema:rule")
            ok = False
        return _drop(out, path, f"{_p(path)} {self.why}") if ok is False else got

    def child(self, key: Any) -> Kind | None:
        return self.kind.child(key)

    def paths(self, prefix: str) -> Iterable[tuple[str, Kind]]:
        yield from self.kind.paths(prefix)

    def describe(self) -> str:
        return self.kind.describe()


class Lazy(_Parts):
    """A kind built on first use (its words live in a module that imports this one)."""

    def __init__(self, build: Callable[[], Kind]) -> None:
        self._build, self._kind = build, None

    @property
    def kind(self) -> Kind:
        if self._kind is None:
            self._kind = self._build()
        return self._kind

    def prune(self, v: Any, path: str, out: list[tuple[str, str]]) -> Any:
        return self.kind.prune(v, path, out)

    def child(self, key: Any) -> Kind | None:
        return self.kind.child(key)

    def paths(self, prefix: str) -> Iterable[tuple[str, Kind]]:
        yield from self.kind.paths(prefix)

    def describe(self) -> str:
        return self.kind.describe()


def _words_by_key(table: dict[str, Iterable[str]], **kw: Any) -> Fields:
    """{key: its words} as Fields: each key one word of its own list."""
    return Fields({k: Words(v) for k, v in table.items()}, **kw)


def _counts(*keys: str, **kw: Any) -> Fields:
    return Fields({k: COUNT for k in keys}, **kw)


# ── the declaration ─────────────────────────────────────────────────────────

# The report's top-level keys (server/telemetry.php accepts exactly these; tests hold the two equal).
TOP_KEYS: tuple[str, ...] = (
    "schema", "install_id", "day", "version", "edition", "tier", "ha_version", "python", "env", "features", "usage",
    "health", "errors", "presets", "country", "language", "licence_group", "addons",
)


# PadSpan's own module names, as the log counts cut them (ws_common._RingLogHandler: 32 letters), for errors' keys.
# Listed here, when this module is imported: Home Assistant imports an integration in its executor, and this module
# comes in with it (telemetry imports it). The report is built and pruned on the event loop, where listing a folder
# is a blocking call Home Assistant logs as a bug (0.38.382: "Detected blocking call to listdir").
_MODULES = frozenset(m.name[:32] for m in pkgutil.iter_modules([str(Path(__file__).parent)]))


def _log_words() -> Words:
    """errors' keys: "LEVEL:module", as ws_common._RingLogHandler counts them: a level from WARNING up, and the first
    part of the logger's name below the package, which is one of PadSpan's own module names (every module logs as
    getLogger(__name__)), or ws_common.PACKAGE_LOGGER for the package's own logger (__init__.py)."""
    import logging  # noqa: PLC0415
    from .ws_common import PACKAGE_LOGGER  # noqa: PLC0415
    mods = frozenset({PACKAGE_LOGGER, *_MODULES})
    levels = tuple(logging.getLevelName(n) for n in (logging.WARNING, logging.ERROR, logging.CRITICAL))

    def ok(w: str) -> bool:
        level, sep, mod = w.partition(":")
        return bool(sep) and level in levels and mod in mods
    return Words(ok, "warning levels with one of PadSpan's module names")


def _env() -> Kind:
    from . import telemetry as T  # noqa: PLC0415
    from . import energy, ripple  # noqa: PLC0415
    from .alert_recipients import WAIT_WORDS  # noqa: PLC0415
    from .ai_wizard import MAPPING_WORDS  # noqa: PLC0415
    from .findmy import TYPE_KEYS  # noqa: PLC0415
    from .guest_tags import REPORT_WORDS as GUEST_WORDS  # noqa: PLC0415
    from .heldout import BETTER_WORDS, COUNT_BUCKETS, MEDIAN_BUCKETS, ROOM_BUCKETS  # noqa: PLC0415
    from .materials import CLASSES as WALL_KINDS  # noqa: PLC0415
    from .onboarding import PURPOSE_ASK_WORDS, PURPOSE_KEYS, purpose_keys  # noqa: PLC0415
    from .report_context import STORE_WORDS, USED_IN_KEYS  # noqa: PLC0415
    from .room_graph import KINDS as LINK_KINDS  # noqa: PLC0415
    from .room_walk import CHANGE_WORDS, WALKS_BUCKETS  # noqa: PLC0415
    from .settings_store import SECURITY_ASK_WORDS  # noqa: PLC0415
    from .setup_checks import STAIR_SHAPES, STAIR_STYLES  # noqa: PLC0415
    from .vacation_mode import REPORT_WORDS as VACATION_WORDS  # noqa: PLC0415
    from .ws_common import NAME_FROM  # noqa: PLC0415

    findmy_types = Words(TYPE_KEYS.values())
    walls = Map(Words((*WALL_KINDS, "open")), COUNT)
    # The room scans counted apart too (telemetry.PLAN_SCAN_COUNTS: their places, captures, scans that won't line up and
    # places off the plan, each a band).
    plan_keys = Words({*T.PLAN_SOURCES, *(f"{s}_n" for s in T.PLAN_SOURCES), *T.PLAN_SCAN_COUNTS})
    return Fields({
        "scanners": COUNT,
        "scanner_kinds": _counts("ip_known", "espresense", "tasmota", "other"),
        "scanner_types": Map(Words((*T.RECEIVER_TYPES, "espresense", "tasmota")), COUNT),
        "scanner_names": Map(Words(NAME_FROM), COUNT),
        "scanner_floors": COUNT,
        "scanner_state": _counts("lost", "disabled", "excluded"),
        "scan_modes": _counts(*T.SCAN_MODES),
        "scan_modes_requested": _counts(*T.SCAN_MODES),
        "floors": COUNT,
        "rooms": COUNT,
        "placed_lights": COUNT,
        "placed_by_domain": _counts(*T.PLACED_DOMAINS),
        "temp_fresh": Maybe(Fields({**{k: COUNT for k in ("n", "changed", "updated", "reported", "has_lr")},
                                    "age": Map(Words(T.TEMP_AGES), COUNT)})),
        "emergency_count": count(low=1),
        "light_type_overrides_by_kind": Map(Words(T.LIGHT_OVERRIDE_WORDS), COUNT),
        "walls": COUNT,
        "maps": COUNT,
        "maps_www": _counts("moved", "left"),
        "scanner_positions": COUNT,
        "beacon_positions": COUNT,
        "calibration_points": COUNT,
        "calibration_auto_points": COUNT,
        "calibration_no_floor": COUNT,
        "floors_with_height": COUNT,
        "rooms_with_height": COUNT,
        "wall_classes": walls,
        "linked_walls": walls,
        "inverted_walls": COUNT,
        "nested_rooms": COUNT,
        "outdoor_rooms": Map(Words(("open", "covered")), COUNT),
        "scanners_with_z": COUNT,
        "irks": COUNT,
        "followed": COUNT,
        "findmy": Fields({"on_air": Map(findmy_types, COUNT), "separated": Map(findmy_types, COUNT),
                          "tracked": Map(findmy_types, COUNT), "tracked_live": COUNT, "tracked_carried": COUNT}),
        "object_history_days": Maybe(NUMBER),
        "ble_max_age_s": COUNT,
        "objects_total": COUNT,
        "objects_identified": COUNT,
        "objects_by_kind": Map(Words(T.OBJECT_KIND_WORDS), COUNT),
        "object_detail": Map(Words(T.OBJECT_DETAIL_KEYS), COUNT),
        "integrations": _counts(*T.REPORTED_INTEGRATIONS),
        "hw": Fields({"cpus": count(T.HW_MAX_CPUS), **{k: Words(v) for k, v in T.HW_VALUES.items()}}),
        "channel": Words(T.CHANNEL_WORDS),
        "split_levels": _counts("raised", "sunk"),
        "room_surfaces": _counts("pavers_2ft"),
        "stairs": _counts("total", "ai_kept", "within", "imported", "room_guess",
                          *(f"shape_{s}" for s in STAIR_SHAPES), *(f"style_{s}" for s in STAIR_STYLES)),
        "radars_linked": COUNT,
        "alerts_waiting": Words(WAIT_WORDS),
        "alert_counts": Fields({**{k: COUNT for k in ("total", "update_placed", "update_none", "update_unused", "owner",
                                                      "owner_none", "waiting", "unseen", "chosen_before", "set_back")},
                                "house_saved": BOOL}),
        "phone_tag_waiting": Words(T.PHONE_TAG_BANDS),
        "parked_things": COUNT,
        "quiet_hidden": Words(T.QUIET_HIDDEN_BUCKETS),
        "heldout": _words_by_key({"knn_room": ROOM_BUCKETS, "sp_room": ROOM_BUCKETS, "knn_med": MEDIAN_BUCKETS,
                                  "sp_med": MEDIAN_BUCKETS, "better": BETTER_WORDS, "untest": COUNT_BUCKETS,
                                  "disagree": COUNT_BUCKETS, "knn_unplaced": COUNT_BUCKETS, "sp_unplaced": COUNT_BUCKETS}),
        "location_truth": _words_by_key({"by": ("robovac", "spots"), "floor": ROOM_BUCKETS, "room": ROOM_BUCKETS}),
        "room_walk": _words_by_key({"walks": WALKS_BUCKETS, "change": CHANGE_WORDS}),
        "room_connections": _words_by_key({**{k: COUNT_BUCKETS for k in (*LINK_KINDS, "derived", "owner", "edited", "off")},
                                           "test": ("better", "kept", "too_few"), "before": ROOM_BUCKETS,
                                           "after": ROOM_BUCKETS}),
        "install_age": Words(T.INSTALL_AGE_WORDS),
        "heard_from": Words(T.HEARD_WORDS),
        "purpose": Rule(ListOf(Words(PURPOSE_KEYS), nonempty=True), lambda pp: purpose_keys(pp) == pp,
                        "is not the purpose keys in their order"),
        "purpose_ask": Words(PURPOSE_ASK_WORDS),
        "security_ask": Words(SECURITY_ASK_WORDS),
        "store": Words(STORE_WORDS),
        "used_in": Map(Words(USED_IN_KEYS), COUNT),
        "guest": _words_by_key(GUEST_WORDS),
        "presence_cfg": _words_by_key(T.PRESENCE_CFG_WORDS),
        "plans": Rule(Map(plan_keys, Words({*T.PLAN_STAGES, *T.PLAN_COUNT_WORDS}), nonempty=True),
                      lambda pl: all((v in T.PLAN_COUNT_WORDS) if k.endswith("_n") else (v in T.PLAN_STAGES)
                                     for k, v in pl.items()), "pairs a plan with the wrong kind of word"),
        "ai": _words_by_key({"task": T.AI_TASK_WORDS, "claude": T.PLAN_BUILD_UNLOCK, "claude_available": ("yes",)},
                            nonempty=True),
        "mapping": _words_by_key(MAPPING_WORDS, required=("stuck",)),
        "vacation": _words_by_key(VACATION_WORDS),
        "energy": Fields({**{k: count(energy.REPORT_CAP) for k in energy.REPORT_KEYS},
                          **{k: BOOL for k in ("house", "spikes")}, "on": ON}, required=("on",)),
        "ripple": Map(Words(ripple.REPORT_KEYS), COUNT, nonempty=True),
        "power_teams": Fields({**{k: COUNT for k in T.POWER_TEAM_COUNTS},
                               **{k: Map(Words(v), COUNT) for k, v in T.POWER_TEAM_WORDS.items()}}, nonempty=True),
        "screens": ListOf(ListOf(Words(T.SCREEN_WORDS), max_len=T._SCREEN_WORDS_MAX), max_len=T.SCREENS_LISTED),
        "top_screen": Rule(_counts(*T.TOP_SCREEN_KEYS, required=T.TOP_SCREEN_KEYS),
                           lambda ts: ts["min"] <= ts["window_min"] and ts["min_7_23"] <= ts["window_min_7_23"],
                           "is not four minute counts"),
    })


def _health() -> Kind:
    from . import telemetry as T  # noqa: PLC0415
    from . import quiet_errors  # noqa: PLC0415
    from .private_ble_resolver import PrivateBLEResolver  # noqa: PLC0415

    sources = Words(PrivateBLEResolver.IDENTITY_SOURCES)
    perf = Fields({
        "samples": NUMBER,
        "over": Map(Words(T.PERF_OVER), NUMBER),
        **{name: Fields({s: Maybe(NUMBER) for s in stats}) for name, (_metric, stats) in T.PERF_METRICS.items()},
    })
    counts = ("rpas_seen", "rpas_resolved", "resolver_errors", "irk_devices_resolving", "irks_total", "irks_silent",
              "outside_now", "positioned_now", "maps_geometry_faulted", "geometry_fault_unreadable",
              "geometry_fault_unplaced", "room_footprint_undersized", "room_footprint_oversized", "maps_divergent",
              "radios_ambiguous", "radios_unresolved", "radios_matched_partial", "radios_shelly_mac",
              "radios_area_via", "rooms_overlap", "plans_out_of_shape", "cal_points_phantom_room_n",
              "pinned_movers_n", "entity_dup_n", "irk_capture_boards", "usage_dropped")
    flags = ("crypto_ok", "ble_callback_active", "ble_diag_ok", "has_any_identity", "coverage_floor_active",
             "geometry_no_world_frame", "has_metre_anchor", "floors_all_default", "scanner_z_uniform",
             "forensics_paused_licence")
    return Fields({
        **{k: COUNT for k in counts},
        **{k: BOOL for k in flags},
        "irks_by_source": Map(sources, COUNT),
        "irks_resolving_by_source": Map(sources, COUNT),
        "placed_by": _counts("points", "receivers", "map", "floor_split"),
        "uptime": Words(T.UPTIME_WORDS),
        "stack_desync": NULL,
        "calibration_points_vanished": ON,
        "maps_vanished": ON,
        "device_ids": _counts("devices", "ids", "most", "over_10", "same_name"),
        "phones": Lazy(_phones),
        "perf": perf,
        "runs": Map(Words(T.RUNS_KEYS), NUMBER),
        "quiet_errors": Map(Words({*quiet_errors.SITES, quiet_errors.REPORT_MORE}), COUNT,
                            max_len=quiet_errors.REPORT_SITES + 1),
    })


def _phones() -> Kind:
    """health.phones (phone_report.py): kinds, ways and words from that module; phone_report.check's rules between
    the parts (no iPhone on a fixed address, no more heard than there are) ride as a Rule."""
    from . import phone_report as P  # noqa: PLC0415
    kinds = Words(P.KINDS)
    gate = Fields({s: (NUMBER if s in ("hours", "silent_hours") else count(100) if s in ("fresh", "room", "guess", "other")
                       else COUNT) for s in P.GATE_STATS})
    way = Fields({s: (gate if s in P.GATES else COUNT) for s in P.WAY_STATS})
    addr = Fields({s: (Map(Words(P.SPAN_BUCKETS), COUNT) if s == "spans" else COUNT) for s in P.ADDR_STATS})
    shape = Fields({
        "hours": NUMBER,
        "more": COUNT,
        "misnamed": COUNT,
        "app": Map(Words({*P.KINDS, *(f"{x}_bt_set" for x in P.KINDS), *(f"{x}_bt_heard" for x in P.KINDS)}), COUNT),
        "air": Map(Words(("apple", "own")), COUNT),
        "ways": Map(kinds, Map(Words(P.WAYS), way)),
        "addr": Map(kinds, Map(Words(P.GATES), addr)),
    })
    return Rule(shape, P.check, "breaks the phones' report's rules")


def _features() -> Kind:
    from . import telemetry as T  # noqa: PLC0415
    from .ws_settings import _AUTOMORPH_STYLES, CPU_MODES, DATA_MODES, THEME_PALETTES  # noqa: PLC0415
    # The settings reported by value (telemetry._FEATURE_ENUMS), each one word of what its setter keeps it to.
    enums = {"data_mode": DATA_MODES, "cpu_mode": CPU_MODES, "lights_automorph_style": _AUTOMORPH_STYLES,
             "theme_palette": THEME_PALETTES}
    if set(enums) != set(T._FEATURE_ENUMS):
        raise RuntimeError("telemetry._FEATURE_ENUMS and the report's declaration differ")
    return Fields({
        **{k: BOOL for k in T._FEATURE_FLAGS},
        **{w: ON for w in T._FEATURE_ON_ONLY.values()},
        **{k: ListOf(Words(v), unique=True) for k, v in T.OVERVIEW_SET.items()},
        "auto_points": Words(T.AUTO_POINTS_WORDS),
        **{k: Words(v) for k, v in enums.items()},
    })


def _presets() -> Kind:
    """A Showcase preset's values (telemetry._PRESET_VALUE_KEYS), as ws_settings' preset sanitizer keeps them; never
    its name."""
    from . import telemetry as T  # noqa: PLC0415
    from .ws_settings import _AUTOMORPH_STYLES, _SHOWCASE_THEMES  # noqa: PLC0415
    kinds: dict[str, Kind] = {"lights_showcase_theme": Words(_SHOWCASE_THEMES),
                              "lights_automorph_style": Words(_AUTOMORPH_STYLES),
                              "lights_automorph_room_pct": count(100), "lights_automorph_subtlety": count(100),
                              "lights_automorph_hardness": count(100, low=-100)}
    return ListOf(Fields({k: kinds.get(k, BOOL) for k in T._PRESET_VALUE_KEYS}), max_len=T._PRESET_SHARE_CAP)


def _addons() -> Kind:
    """addons (addon_report.py): its words; addon_report.check's rules between the parts ride as a Rule."""
    from . import addon_report as A  # noqa: PLC0415
    cap = count(A.CAP)
    words = lambda allowed: ListOf(Words(allowed), unique=True)  # noqa: E731
    market = Fields({
        **{k: cap for k in A.MARKET_COUNTS},
        "audio": Map(Words(A.AUDIO_SYSTEMS), cap),
        "vacuum_by": Map(Words(A.VACUUM_SYSTEMS), cap),
        "c4": Fields({"os": Words(A.C4_OS_WORDS), "entry": Words(A.C4_ENTRY_WORDS), "local": ON},
                     required=("os", "entry")),
        "wifi": Words(A.WIFI_WORDS),
        "history": Words(A.HISTORY_WORDS),
        "plans": words(A.PLAN_WORDS),
        "roomplan": ON,
        "valetudo": ON,
    })
    shape = Fields({
        "licence": Words(A.LICENCE_WORDS),
        "held": Map(Words(A.ADDONS), Words(A.DAYS_WORDS)),
        "kept": ON,
        "was": Words(A.LICENCE_WORDS),
        "moved": words(A.MOVED_WORDS),
        "used": words(A.USED_WORDS),
        "market": market,
    }, required=("licence",))
    return Rule(shape, A.check, "breaks the add-ons' rules")


def _usage_words() -> Words:
    from . import telemetry as T  # noqa: PLC0415
    return Words(T.usage_word, "registered report words (telemetry.event_allowed)")


@lru_cache(maxsize=1)
def declaration() -> Fields:
    """The whole report, declared."""
    from . import telemetry as T  # noqa: PLC0415
    from .licence import TIERS  # noqa: PLC0415
    top: dict[str, Kind] = {
        "schema": count(T.SCHEMA, T.SCHEMA),
        # The anonymous id (a UUID, by design), or "" before one is minted.
        "install_id": Shape(T._UUID_RE.pattern.replace(r"\b", "").join(("(?:", ")?")), "a UUID"),
        "day": Shape(r"\d{4}-\d{2}-\d{2}", "a day"),
        "version": Shape(r"\d{1,3}\.\d{1,3}\.\d{1,4}", "a PadSpan version"),
        "edition": Words(("full", "bright")),
        "tier": Words(TIERS),
        "ha_version": Shape(r"(?:\d{1,4}\.\d{1,2}\.\d{1,3}(?:b\d{1,3}|\.dev\d{0,14})?)?", "a Home Assistant version"),
        "python": Shape(r"\d\.\d{1,2}", "a Python version"),
        "env": Lazy(_env),
        "features": Lazy(_features),
        "usage": Lazy(lambda: Map(_usage_words(), COUNT)),
        "health": Lazy(_health),
        "errors": Lazy(lambda: Map(_log_words(), COUNT)),
        "presets": Lazy(_presets),
        "country": Shape(T._COUNTRY_RE.pattern, "a two-letter country code"),
        "language": Shape(T._LANGUAGE_RE.pattern, "a language tag"),
        "licence_group": Shape(T._GROUP_RE.pattern, "a group code"),
        "addons": Lazy(_addons),
    }
    assert tuple(top) == TOP_KEYS
    return Fields(top)


def build_all() -> int:
    """Every part of the declaration built (each Lazy part imports the modules its words live in), how many parts.
    Run once in the executor at setup (__init__.async_setup_entry): the declaration is cached, so no first build,
    with its imports reading files, ever happens on the event loop (review of 0.38.383, C3)."""
    return sum(1 for _ in declaration().paths(""))


def prune(report: Any) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    """(the report as the declaration takes it, [(path, why)] for each part left out). Each part not declared, or not
    of its declared kind, is left out: the smallest part, that value or that key. A report that is not a map at all
    gives {}."""
    out: list[tuple[str, str]] = []
    got = declaration().prune(report, "", out)
    return ({} if got is DROP else got), out


def check(report: Any) -> None:
    """The strict form: ValueError for the first part `prune` would leave out (the builders' fits, and the tests)."""
    declaration().check(report, "")


def kind_at(path: str | Iterable[Any]) -> Kind | None:
    """The kind declared at a path ("env.hw.cpus", or its parts; a list index is an int), None where nothing is."""
    parts = path.split(".") if isinstance(path, str) else list(path)
    kind: Kind | None = declaration()
    for part in parts:
        if kind is None:
            return None
        kind = kind.child(part)
    return kind


def fits(path: str | Iterable[Any], value: Any) -> bool:
    """Whether `value` may go at `path`: the builders ask this of a value read from a setting or a store, and
    leave out one that may not, so a stale word never refuses the whole report."""
    kind = kind_at(path)
    return kind is not None and kind.fits(value)
