"""The usage report's one list of what it may carry (report_schema.py).

Before 2026-12-27 the report refused only values shaped like an address, an id or an email: below the top-level keys,
a new field carrying "Nicole bedroom" would have gone (the week review's finding, run by the reviewer). Now every key
at every level is declared with the kind of value it may hold, and the check refuses anything else. These tests hold:
  * the reviewer's case, and free text in every declared place, is refused;
  * every path a full report carries, and every key build_payload writes, is declared;
  * a value read from a setting or a store that the list does not take is left out by the builder, never sent and
    never the reason a whole report is refused;
  * the receiver's top-level keys and the server summary's reads agree with the declaration.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import json
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from custom_components.padspan_ha import report_schema as RS
from custom_components.padspan_ha import telemetry as T
from custom_components.padspan_ha.const import DATA_SETTINGS, DOMAIN
from tests.test_telemetry import _busy_day, _findmy_house, _hass

ROOT = Path(__file__).resolve().parents[1]
FREE_TEXT = ("Nicole bedroom", "Garage door opener", "Kitchen speaker", "Jordan's Office")


def _paths(node, parts=()):
    """Every concrete path in a report, as parts (a list index is an int)."""
    yield parts
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _paths(v, parts + (k,))
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _paths(v, parts + (i,))


def _rich_house():
    """The stand-in house with Find My on the air and followed, a struggling Pi's day measured, a quiet error fired,
    a word of every family counted and a log line or two: as much of the report as one house gives."""
    from custom_components.padspan_ha import quiet_errors as Q
    from custom_components.padspan_ha import ws_common
    h = _findmy_house()
    _busy_day(h)
    Q.note("snapshot:areas", ValueError("Kitchen"))
    for name, v in sorted(vars(T).items()):
        if name.endswith("_EVENTS") and isinstance(v, (set, frozenset)):
            for w in sorted(v)[:3]:
                T.bump(h, w)
    ws_common._log_handler = ws_common._RingLogHandler()
    ws_common._log_handler.counts = {"WARNING:telemetry": 2, "ERROR:findmy": 1}
    return h


@pytest.fixture
def report():
    from custom_components.padspan_ha import ws_common
    old = ws_common._log_handler
    try:
        p = T.build_payload(_rich_house())
    finally:
        ws_common._log_handler = old
    return json.loads(json.dumps(p))


# ── what is refused ─────────────────────────────────────────────────────────

_CASES = {
    # The reviewer's: a section nobody declared, with a room and a device in it; and a free-text health value.
    "new-section": lambda p: p["env"].__setitem__("some_new_section", {"room": "Nicole bedroom", "device": "Garage door opener"}),
    "new-health-value": lambda p: p["health"].__setitem__("another", "Kitchen speaker"),
    # A person's name and a room in declared places.
    "count-as-text": lambda p: p["env"].__setitem__("scanners", "Nicole bedroom"),
    "word-as-text": lambda p: p["env"].__setitem__("store", "Nicole bedroom"),
    "map-key-as-name": lambda p: p["env"].__setitem__("objects_by_kind", {"Nicole": 1}),
    "feature-word": lambda p: p["features"].__setitem__("data_mode", "Nicole"),
    "usage-word": lambda p: p["usage"].__setitem__("Nicole bedroom", 1),
    "log-module": lambda p: p["errors"].__setitem__("WARNING:Nicole bedroom", 1),
    "preset-theme": lambda p: p["presets"].append({"lights_showcase_theme": "Nicole bedroom"}),
    "nested-key": lambda p: p["env"]["findmy"]["on_air"].__setitem__("Nicole's AirTag", 1),
    "list-word": lambda p: p["env"].__setitem__("purpose", ["Nicole bedroom"]),
    "top-level": lambda p: p.__setitem__("note", 1),
}


@pytest.mark.parametrize("case", sorted(_CASES), ids=sorted(_CASES))
def test_a_field_carrying_a_name_or_a_room_is_refused(report, case):
    T.assert_shareable(report)
    _CASES[case](report)
    with pytest.raises(ValueError):
        T.assert_shareable(report)
    with pytest.raises(ValueError):
        RS.check(report)


def test_free_text_never_fits_any_declared_place():
    """The property, over the whole declaration: no place takes a name or a room, whatever its kind."""
    leaves = [(path, kind) for path, kind in RS.declaration().paths("")
              if not isinstance(kind, (RS.Fields, RS.Map, RS.ListOf, RS.Lazy, RS.Maybe, RS.Rule))]
    assert len(leaves) > 400, f"{len(leaves)} declared values: too few for the whole report"
    for path, kind in leaves:
        for text in FREE_TEXT:
            assert not kind.fits(text), f"{path} takes {text!r}"
    # and no map takes a name as a key
    for path, kind in RS.declaration().paths(""):
        if isinstance(kind, RS.Map):
            assert not any(kind.keys.has(t) for t in FREE_TEXT), path


# ── everything a report carries is declared ─────────────────────────────────

def test_every_path_a_full_report_carries_is_declared(report):
    undeclared = sorted(".".join(map(str, p)) for p in _paths(report) if p and RS.kind_at(p) is None)
    assert not undeclared, f"declare these in report_schema.py: {undeclared}"
    RS.check(report)
    T.assert_shareable(report)
    for section in ("findmy", "hw", "object_detail", "scanner_types", "integrations"):
        assert section in report["env"], section
    assert {"perf", "quiet_errors"} <= set(report["health"]) and report["usage"] and report["errors"]


def test_every_key_build_payload_writes_is_declared():
    """Read from the source, so a branch no test house reaches is held too: each literal key build_payload puts in
    the report, env, health or features is declared."""
    src = (ROOT / "custom_components" / "padspan_ha" / "telemetry.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "build_payload")
    where = {"payload": (), "env": ("env",), "health": ("health",), "features": ("features",)}
    found: set[tuple[str, ...]] = set()

    def literal_keys(d: ast.Dict, at: tuple[str, ...]):
        for k, v in zip(d.keys, d.values):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                found.add(at + (k.value,))
            elif k is None and isinstance(v, (ast.Dict, ast.IfExp)):
                for d2 in ([v] if isinstance(v, ast.Dict) else [v.body, v.orelse]):
                    if isinstance(d2, ast.Dict):
                        literal_keys(d2, at)
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and len(n.targets) == 1:
            t = n.targets[0]
            if isinstance(t, ast.Name) and t.id in where and isinstance(n.value, ast.Dict):
                literal_keys(n.value, where[t.id])
            if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in where
                    and isinstance(t.slice, ast.Constant) and isinstance(t.slice.value, str)):
                found.add(where[t.value.id] + (t.slice.value,))
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "setdefault"
                and isinstance(n.func.value, ast.Name) and n.func.value.id in where and n.args
                and isinstance(n.args[0], ast.Constant)):
            found.add(where[n.func.value.id] + (n.args[0].value,))
    assert len(found) > 120, f"the scan found {len(found)} keys: too few to mean anything"
    undeclared = sorted(".".join(p) for p in found if RS.kind_at(p) is None)
    assert not undeclared, f"declare these in report_schema.py: {undeclared}"


def test_the_removal_report_and_the_preview_pass_the_same_check():
    RS.check({"schema": T.SCHEMA, "install_id": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "day": "2026-12-27",
              "version": T.BUILD_VERSION, "usage": {"integration_removed": 1}})
    p = T.build_payload(_hass())
    p["install_id"] = ""            # the Preview checks a house not opted in with no id
    T.assert_shareable(p)


def test_the_receiver_takes_exactly_the_declared_top_level_keys():
    php = ROOT / "server" / "telemetry.php"
    if not php.exists():
        pytest.skip("no server/ in this tree")
    allowed = re.search(r"\$allowed = array\(([^)]*)\)", php.read_text(encoding="utf-8")).group(1)
    assert set(re.findall(r"'([a-z_]+)'", allowed)) == set(RS.TOP_KEYS) == T._TOP_KEYS


# ── what a builder reads from a setting or a store ──────────────────────────

def test_a_value_the_list_does_not_take_is_left_out_never_sent_and_never_refuses_the_report():
    h = _hass()
    s = h.data[DOMAIN][DATA_SETTINGS].data
    s.update({"data_mode": "Nicole bedroom", "cpu_mode": "shared", "lights_automorph_style": "circuit",
              "theme_palette": "graphite", "light_type_overrides": {"light.a": "wled", "light.b": "Nicole's lamp"}})
    s["lights_showcase_presets"] = [{"name": "x", "values": {
        "lights_showcase": True, "lights_showcase_theme": "Nicole bedroom", "lights_automorph_room_pct": "40",
        "lights_automorph_hardness": -10, "lights_isolux": "yes"}}]
    snap = h.data[DOMAIN]["snapshot_cache"][1]
    snap["objects"]["list"] += [
        {"kind": "Nicole's tag", "address": "x"},
        {"kind": "ble", "address": "y", "company_name": "Acme", "maker_source": "Nicole", "name_source": "Kitchen",
         "best_name": "Kitchen speaker", "address_kind": "Garage"},
    ]
    p = T.build_payload(h)
    T.assert_shareable(p)
    text = json.dumps(p)
    for word in ("Nicole", "Kitchen", "Garage", "circuit"):
        assert word not in text, word
    f = p["features"]
    assert "data_mode" not in f and "lights_automorph_style" not in f, "a word its setter no longer gives is left out"
    assert f["cpu_mode"] == "shared" and f["theme_palette"] == "graphite", "the setters' words still go"
    assert p["env"]["light_type_overrides_by_kind"] == {"wled": 1, "other": 1}
    assert p["env"]["objects_by_kind"] == {"ibeacon": 1, "ble": 2, "other": 1}
    assert p["presets"] == [{"lights_showcase": True, "lights_automorph_hardness": -10}]
    od = p["env"]["object_detail"]
    assert od["maker"] == 1 and not any(k.startswith(("maker_", "name_", "addr_")) for k in od), od


# ── the module checks read the same list ────────────────────────────────────

def test_energy_and_ripple_read_the_declaration():
    from custom_components.padspan_ha import energy as E, ripple as R
    good = {"on": True, "rooms": 2, "devices": 3, "issues": 0, "house": True, "spikes": False}
    assert E.report_ok(good) and not E.report_ok({**good, "rooms": "Kitchen"}) and not E.report_ok({**good, "on": False})
    assert R.report_ok({"rooms": 1}) and not R.report_ok({}) and not R.report_ok({"Kitchen": 1})


# ── the server's summary reads only what is declared ────────────────────────

def _sample(kind, words_for_usage):
    """A value of each kind, every declared key present: the report as full as the declaration allows."""
    if isinstance(kind, (RS.Lazy, RS.Rule, RS.Maybe)):
        return _sample(kind.kind, words_for_usage)
    if isinstance(kind, RS.Fields):
        return {k: _sample(v, words_for_usage) for k, v in kind.fields.items()}
    if isinstance(kind, RS.Map):
        keys = sorted(kind.keys.words) if kind.keys.words is not None else words_for_usage
        return {k: _sample(kind.values, words_for_usage) for k in keys if kind.keys.has(k)}
    if isinstance(kind, RS.ListOf):
        return [_sample(kind.item, words_for_usage)]
    if isinstance(kind, RS.Words):
        return sorted(kind.words)[0] if kind.words else ""
    if isinstance(kind, (RS._Bool, RS._On)):
        return True
    if isinstance(kind, RS._Null):
        return None
    if isinstance(kind, RS.Shape):
        return {"a UUID": "8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f60", "a day": "2026-12-27",
                "a PadSpan version": T.BUILD_VERSION, "a Home Assistant version": "2026.12.2",
                "a Python version": "3.12", "a two-letter country code": "CA", "a language tag": "en",
                "a group code": "0123456789abcdef"}[kind.name]
    return 1


class _Reads(dict):
    """A report that writes down every key the summary reads from it (get, [], in), by its path."""

    def __init__(self, d, path, log):
        super().__init__()
        self._path, self._log = path, log
        for k, v in d.items():
            dict.__setitem__(self, k, _wrap(v, path + (k,), log))

    def get(self, k, default=None):
        self._log.add(self._path + (k,))
        return dict.get(self, k, default)

    def __getitem__(self, k):
        self._log.add(self._path + (k,))
        return dict.__getitem__(self, k)

    def __contains__(self, k):
        self._log.add(self._path + (k,))
        return dict.__contains__(self, k)


def _wrap(v, path, log):
    if isinstance(v, dict):
        return _Reads(v, path, log)
    if isinstance(v, list):
        return [_wrap(x, path + (0,), log) for x in v]
    return v


def test_the_server_summary_reads_only_declared_paths(monkeypatch):
    script = ROOT / "server" / "telemetry_summary.py"
    if not script.exists():
        pytest.skip("no server/ in this tree")
    spec = importlib.util.spec_from_file_location("telemetry_summary_reads", script)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    words = sorted({w for k, v in vars(T).items() if k.endswith("_EVENTS") and isinstance(v, (set, frozenset))
                    for w in v if isinstance(w, str) and T.usage_word(w)})
    full = _sample(RS.declaration(), words)
    full["errors"] = {"WARNING:telemetry": 2, "ERROR:findmy": 1}
    log: set[tuple] = set()
    reports = []
    for i, channel in enumerate(("beta", "stable")):
        r = json.loads(json.dumps(full))
        r["install_id"] = f"8f0d0f7e-2c8f-4c8a-9d1c-0f2c3d4e5f6{i}"
        r["env"]["channel"] = channel
        reports.append(_wrap(r, (), log))
    rows = {(r["install_id"], "2026-12-27"): r for r in reports}
    monkeypatch.setattr(S, "load", lambda d, days: (rows, reports))
    monkeypatch.setattr(S, "new_installs_section", lambda d, today: [])
    monkeypatch.setattr(sys, "argv", ["telemetry_summary.py", str(ROOT)])
    with redirect_stdout(io.StringIO()):
        S.main()
    read = {p for p in log if p}
    assert len(read) > 300, f"the summary read {len(read)} paths: too few to mean anything"
    undeclared = sorted(".".join(map(str, p)) for p in read if RS.kind_at(p) is None)
    assert not undeclared, f"the summary reads what the report never carries: {undeclared}"
